"""Authorized retrieval, SQL validation, and graph query execution."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from functools import cache
from typing import Any

from sqlglot import exp, parse
from sqlglot.dialects.dialect import Dialect
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import Scope, build_scope

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import (
    ColumnRef,
    ConnectionSpec,
    ExecutionResult,
    GraphAccess,
    GraphContext,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryRequest,
    RelationRecord,
    RetrievalRequest,
    TableNode,
    ValidationReport,
    decode_table_id,
    encode_column_id,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.security.sql_analysis import SqlAnalysis, SqlAnalysisError, analyze_sql

_DENIED_NODES = tuple(
    node
    for name in (
        "Alter",
        "Command",
        "Create",
        "Delete",
        "Drop",
        "Except",
        "Execute",
        "Explain",
        "Insert",
        "Intersect",
        "Lock",
        "Merge",
        "Transaction",
        "Union",
        "Update",
        "Use",
    )
    if (node := getattr(exp, name, None)) is not None
)
# A table reference may carry only these parts; sampling, time travel, ONLY, hints and partitions are refused.
_TABLE_ARGS = frozenset({"this", "db", "catalog", "alias"})
_SAFE_TYPES = frozenset(
    {
        "BIGINT",
        "BOOL",
        "BOOLEAN",
        "CHAR",
        "DATE",
        "DECIMAL",
        "DOUBLE",
        "FLOAT",
        "FLOAT64",
        "INT",
        "INT2",
        "INT4",
        "INT8",
        "INT64",
        "INTEGER",
        "NUMERIC",
        "REAL",
        "SMALLINT",
        "STRING",
        "TEXT",
        "TIMESTAMP",
        "TIMESTAMPTZ",
        "VARCHAR",
    }
)
_SCALAR_COLUMN_TYPES = frozenset(
    {
        "bigint",
        "bignumeric",
        "bool",
        "boolean",
        "bytea",
        "bytes",
        "char",
        "character",
        "character varying",
        "date",
        "datetime",
        "decimal",
        "double precision",
        "float",
        "float4",
        "float64",
        "float8",
        "int",
        "int2",
        "int4",
        "int64",
        "int8",
        "integer",
        "numeric",
        "real",
        "smallint",
        "string",
        "text",
        "time",
        "time with time zone",
        "time without time zone",
        "timestamp",
        "timestamp with time zone",
        "timestamp without time zone",
        "timestamptz",
        "uuid",
        "varchar",
    }
)
_SET_RETURNING = (exp.Explode, exp.GenerateSeries, exp.ExplodingGenerateSeries)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SAFE_BINARY = (
    exp.Add,
    exp.And,
    exp.Div,
    exp.EQ,
    exp.GT,
    exp.GTE,
    exp.ILike,
    exp.Is,
    exp.Like,
    exp.LT,
    exp.LTE,
    exp.Mod,
    exp.Mul,
    exp.NEQ,
    exp.Or,
    exp.Sub,
)


@cache
def _generator_class(dialect: str) -> type:
    """Return the engine SQL generator, keeping the public ``:name`` placeholder form."""
    base = Dialect.get_or_raise(dialect).generator_class

    class _NamedPlaceholderGenerator(base):  # type: ignore[misc, valid-type]
        def placeholder_sql(self, expression: exp.Placeholder) -> str:
            """Render a named placeholder the way adapters parse it."""
            return f":{expression.name}"

    return _NamedPlaceholderGenerator


def _render(node: exp.Expression, dialect: str) -> str:
    """Render one expression in the connection dialect."""
    return _generator_class(dialect)(dialect=dialect).generate(node)


def _conjuncts(condition: exp.Expression) -> list[exp.Expression]:
    """Split a predicate on its top-level AND only, unwrapping parentheses."""
    while isinstance(condition, exp.Paren):
        condition = condition.this
    if isinstance(condition, exp.And):
        return [*_conjuncts(condition.left), *_conjuncts(condition.right)]
    return [condition]


def _subquery_allowed(query: exp.Expression, root: exp.Expression) -> bool:
    """Allow only CTE bodies, derived tables, and scalar subqueries in the root projection."""
    parent = query.parent
    if isinstance(parent, exp.CTE):
        return True
    if not isinstance(parent, exp.Subquery):
        return False
    if isinstance(parent.parent, (exp.From, exp.Join)) and parent.arg_key == "this":
        return True
    node: exp.Expression = parent
    while node.parent is not None and node.parent is not root:
        node = node.parent
        if isinstance(node, (exp.Predicate, exp.In, exp.Any, exp.All, exp.Exists, exp.Query)):
            return False
    return node.parent is root and node.arg_key == "expressions"


class GraphQueryRuntime:
    """Single fail-closed boundary for graph retrieval, validation, and execution."""

    def __init__(
        self,
        store: SchemaStore,
        connections: tuple[ConnectionSpec, ...],
        limits: GraphLimits,
        access_provider: Callable[[], Awaitable[GraphAccess]],
    ) -> None:
        """Configure host-owned connections, limits, and request-local authorization."""
        connection_map = {connection.connection_id: connection for connection in connections}
        if not connections or len(connection_map) != len(connections) or any(not item for item in connection_map):
            raise GraphError("invalid_config", "Graph connections must have unique non-empty identities.")
        if not callable(access_provider):
            raise GraphError("invalid_config", "An authorization provider is required.")
        self.store = store
        self.limits = limits
        self.access_provider = access_provider
        self.retriever = GraphRetriever(store, limits)
        self._connections = connection_map
        self._adapters: dict[str, PgGraphAdapter | BigQueryGraphAdapter] = {}
        self._capacity_locks = {connection_id: asyncio.Lock() for connection_id in connection_map}
        self._active = dict.fromkeys(connection_map, 0)
        self._closing = False
        self._closed = False
        self.logger = logging.getLogger(__name__)

    async def context(self, request: RetrievalRequest) -> GraphContext:
        """Reauthorize a filtered snapshot; never build a graph on first use."""
        self._assert_open()
        access = await self._access()
        context = await self.retriever.retrieve(request, access)
        self._unchanged_access(access, await self._access())
        if context.connection_id is not None:
            connection = self._connection(context.connection_id)
            if context.generation != connection.generation:
                raise GraphError("stale_context", "The retrieved graph generation is stale.")
        return context

    async def describe(self, table_id: str) -> TableNode:
        """Reauthorize structure and return no sampled data."""
        self._assert_open()
        access = await self._access()
        table_ref = decode_table_id(table_id)
        if table_ref.connection_id not in access.connection_ids:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        connection = self._connection(table_ref.connection_id)
        before = await self.store.read_graph(connection.connection_id)
        table = await self.retriever.describe(table_id, access)
        snapshot = await self.store.read_graph(connection.connection_id)
        if before.revision != snapshot.revision or snapshot.generation != connection.generation:
            raise GraphError("stale_context", "The described graph generation is stale.")
        self._unchanged_access(access, await self._access())
        return table

    async def validate(self, request: QueryRequest) -> ValidationReport:
        """Return an informational report; execution always repeats every check."""
        self._assert_open()
        try:
            access = await self._access()
            report, _snapshot = await self._validate_or_raise(request, access)
            return report
        except GraphError as exc:
            return self._invalid_report(request, exc.code, exc.message)

    async def execute(self, request: QueryRequest) -> ExecutionResult:
        """Revalidate policy and freshness before execution and before releasing rows."""
        self._assert_open()
        initial_access = await self._access()
        await self._validate_or_raise(request, initial_access)

        execution_access = await self._access()
        self._same_principal(initial_access, execution_access)
        report, snapshot = await self._validate_or_raise(request, execution_access)
        connection = self._connection(request.connection_id)
        adapter = self._adapter(connection)
        await self._acquire_capacity(connection.connection_id)
        try:
            normalized = request.model_copy(update={"sql": report.normalized_sql})
            result = await adapter.execute(normalized, snapshot)
        finally:
            await self._release_capacity(connection.connection_id)

        release_access = await self._access()
        self._same_principal(execution_access, release_access)
        try:
            release_report, current = await self._validate_or_raise(request, release_access)
        except GraphError as exc:
            if exc.code == "stale_context":
                raise GraphError("schema_changed", "Freshness changed before query data could be released.") from None
            raise
        if (release_report.normalized_sql, release_report.references, release_report.output_columns) != (
            report.normalized_sql,
            report.references,
            report.output_columns,
        ):
            # A narrower grant set would authorize a different query than the one that ran.
            raise GraphError("access_denied", "Authorization changed before query data could be released.")
        if (
            current.revision != snapshot.revision
            or current.generation != snapshot.generation
            or result.revision != snapshot.revision
            or result.generation != snapshot.generation
            or result.remote_state != "complete"
        ):
            raise GraphError("schema_changed", "Freshness changed before query data could be released.")
        return result

    async def close(self) -> None:
        """Stop admitting work, close every owned adapter, and keep uncertain-job evidence retryable."""
        if self._closed:
            return
        self._closing = True
        failures: list[GraphError] = []
        for adapter in list(self._adapters.values()):
            try:
                await adapter.close()
            except GraphError as exc:
                failures.append(exc)
        if failures:
            raise failures[0]
        self._closed = True

    async def _validate_or_raise(
        self,
        request: QueryRequest,
        access: GraphAccess,
    ) -> tuple[ValidationReport, GraphSnapshot]:
        """Apply the complete boundary, turning any analyzer failure into a sanitized denial."""
        try:
            return await self._validate_boundary(request, access)
        except GraphError:
            raise
        except SqlAnalysisError as exc:
            raise GraphError(exc.code, str(exc)) from None
        except Exception as exc:
            self.logger.warning("Graph query analysis failed: %s", type(exc).__name__)
            raise GraphError("unsupported_sql", "The query could not be analyzed safely.") from None

    async def _validate_boundary(
        self,
        request: QueryRequest,
        access: GraphAccess,
    ) -> tuple[ValidationReport, GraphSnapshot]:
        """Apply the complete SQL, lineage, policy, relation, and freshness boundary."""
        connection = self._connection(request.connection_id)
        if connection.connection_id not in access.connection_ids:
            raise GraphError("access_denied", "The subject cannot access this connection.")
        snapshot = await self.store.read_graph(connection.connection_id)
        if (
            request.generation != connection.generation
            or snapshot.generation != connection.generation
            or request.revision != snapshot.revision
        ):
            raise GraphError("stale_context", "The query does not match the current graph snapshot.")

        dialect = "postgres" if connection.driver == "pg" else "bigquery"
        schema = self._schema(snapshot, connection)
        raw = self._parse_subset(request.sql, dialect, connection)
        self._expand_stars(raw, snapshot, access)
        analysis = analyze_sql(_render(raw, dialect), dialect=dialect, schema=schema)
        # The engine text is what runs: reparse it and authorize exactly that.
        normalized_sql = _render(analysis.tree, dialect)
        sent = analyze_sql(normalized_sql, dialect=dialect, schema=schema)
        if (
            sent.uses != analysis.uses
            or sent.outputs != analysis.outputs
            or _render(sent.tree, dialect) != normalized_sql
        ):
            raise GraphError("unsupported_sql", "The query cannot be rendered faithfully for this engine.")
        self._parse_subset(normalized_sql, dialect, connection)
        self._check_ast(sent, request, access, dialect)
        lookup = self._column_lookup(snapshot, connection)
        references = self._authorize_lineage(sent, access, lookup)
        self._authorize_inner_columns(sent.tree, access, lookup)
        self._check_column_types(references, snapshot)
        self._check_sources(sent, snapshot, connection, access)
        self._check_joins(sent.tree, snapshot, lookup)

        return (
            ValidationReport(
                valid=True,
                code="ok",
                message="Query is valid for the current authorized graph snapshot.",
                normalized_sql=normalized_sql,
                references=tuple(references[key] for key in sorted(references)),
                output_columns=tuple(sent.outputs),
                revision=snapshot.revision,
                generation=snapshot.generation,
                limits=self.limits,
            ),
            snapshot,
        )

    @staticmethod
    def _parse_subset(sql: str, dialect: str, connection: ConnectionSpec) -> exp.Select:
        """Parse one SELECT and deny shapes that cannot be proven before qualification."""
        try:
            statements = [statement for statement in parse(sql, read=dialect) if statement is not None]
        except Exception:
            raise GraphError("unsupported_sql", "The query could not be parsed safely.") from None
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            raise GraphError("unsupported_sql", "Exactly one SELECT statement is supported.")
        tree = statements[0]
        if dialect == "postgres":
            tree = normalize_identifiers(tree, dialect=dialect)
        if _DENIED_NODES and tree.find(*_DENIED_NODES) is not None:
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL operation.")
        if tree.find(exp.TableSample, exp.Version) is not None or any(
            value for table in tree.find_all(exp.Table) for key, value in table.args.items() if key not in _TABLE_ARGS
        ):
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL source or clause.")
        if tree.find(exp.UnicodeString) is not None:
            raise GraphError("unsupported_sql", "Unicode escape literals are not supported.")
        # An alias column list renames columns by position, defeating name-based authorization.
        if any(alias.columns for alias in tree.find_all(exp.TableAlias)):
            raise GraphError("unsupported_sql", "Alias column lists are not supported.")
        # EXCEPT/REPLACE/RENAME would be lost when the star is expanded.
        if any(any(star.args.values()) for star in tree.find_all(exp.Star)):
            raise GraphError("unsupported_sql", "Star modifiers are not supported.")
        for join in tree.find_all(exp.Join):
            if join.args.get("using") is not None or str(join.args.get("method") or ""):
                raise GraphError("join_unverified", "USING and NATURAL joins are not supported.")
        if any(query is not tree and not _subquery_allowed(query, tree) for query in tree.find_all(exp.Select)):
            raise GraphError("unsupported_sql", "Subqueries are supported only as sources or output scalars.")
        if any(not _NAME.fullmatch(str(item.this or "")) for item in tree.find_all(exp.Placeholder)):
            raise GraphError("invalid_parameter", "Only named ':name' placeholders are supported.")
        if dialect == "bigquery":
            for table in tree.find_all(exp.Table):
                if table.db and not table.catalog:
                    table.set("catalog", exp.to_identifier(connection.database, quoted=True))
        return tree

    def _check_ast(self, analysis: SqlAnalysis, request: QueryRequest, access: GraphAccess, dialect: str) -> None:
        """Deny unsupported statement shapes, functions, types, operators, and parameters."""
        tree = analysis.tree
        if tree.args.get("with_") is not None and tree.args["with_"].args.get("recursive"):
            raise GraphError("unsupported_sql", "Recursive queries are not supported.")
        if tree.find(exp.Into, exp.Lock, exp.Lateral, exp.Pivot, exp.Unnest, *_SET_RETURNING) is not None:
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL source or clause.")

        names = [parameter.name for parameter in request.parameters]
        placeholders = [placeholder.name for placeholder in tree.find_all(exp.Placeholder)]
        if len(names) != len(set(names)) or set(names) != set(placeholders):
            raise GraphError("invalid_parameter", "Declared parameters must match named placeholders exactly.")
        if tree.find(exp.Parameter, exp.SessionParameter) is not None:
            raise GraphError("invalid_parameter", "Only named ':name' placeholders are supported.")

        allowed = {item.lower() for item in access.allowed_functions}
        for function in tree.find_all(exp.Func):
            if isinstance(function, (exp.Binary, exp.Connector, exp.Cast, exp.Case)):
                continue
            if isinstance(function, exp.If) and isinstance(function.parent, exp.Case):
                continue
            # Authorize the function name the engine will receive, not the parser's canonical name.
            name = _NAME.match(_render(function, dialect))
            if name is None or name.group().lower() not in allowed:
                raise GraphError("function_denied", "The query uses a function that is not authorized.")
        for cast in tree.find_all(exp.Cast, exp.TryCast):
            target = cast.args.get("to")
            type_name = target.sql().upper().split("(", maxsplit=1)[0] if target is not None else ""
            if type_name not in _SAFE_TYPES:
                raise GraphError("unsupported_sql", "The query uses an unsupported cast type.")
        for binary in tree.find_all(exp.Binary):
            if not isinstance(binary, _SAFE_BINARY):
                raise GraphError("unsupported_sql", "The query uses an unsupported operator.")

    @staticmethod
    def _authorize_inner_columns(
        tree: exp.Expression,
        access: GraphAccess,
        lookup: dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef],
    ) -> None:
        """Require ``use`` for every physical column read outside the root projection list."""
        root = build_scope(tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query has no resolvable scope.")
        scopes = {id(scope.expression): scope for scope in root.traverse()}
        shown = {id(column) for projection in tree.expressions for column in projection.find_all(exp.Column)}
        shown -= {
            id(column)
            for projection in tree.expressions
            for query in projection.find_all(exp.Query)
            for column in query.find_all(exp.Column)
        }
        for column in tree.find_all(exp.Column):
            if id(column) in shown or not column.table:
                continue
            scope = scopes.get(id(column.find_ancestor(exp.Query)))
            selected = scope.selected_sources.get(column.table) if scope is not None else None
            if selected is None:
                raise GraphError("unresolved_lineage", "A column source cannot be resolved in its own scope.")
            source = selected[1]
            if not isinstance(source, exp.Table):
                continue
            parts = tuple(part for part in (source.catalog, source.db, source.name) if part)
            reference = lookup.get((parts, (column.name,)))
            if reference is None:
                raise GraphError("unresolved_lineage", "A physical column cannot be resolved safely.")
            grant = access.table_grants.get(encode_table_id(reference.table), {}).get(encode_column_id(reference))
            if grant is None or not grant.use:
                raise GraphError("usage_denied", "A physical column use is not authorized.")

    @staticmethod
    def _check_column_types(references: dict[str, ColumnRef], snapshot: GraphSnapshot) -> None:
        """Deny user-defined, nested, and unknown column types."""
        types = {column.ref: column.data_type for table in snapshot.tables for column in table.columns}
        for reference in references.values():
            declared = " ".join(re.sub(r"\([^)]*\)", " ", types.get(reference, "").lower()).split())
            if declared not in _SCALAR_COLUMN_TYPES:
                raise GraphError("unsupported_sql", "A referenced column has an unsupported type.")

    def _authorize_lineage(
        self,
        analysis: SqlAnalysis,
        access: GraphAccess,
        lookup: dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef],
    ) -> dict[str, ColumnRef]:
        """Authorize internal uses separately from every derived output dependency."""
        references: dict[str, ColumnRef] = {}
        for use in analysis.uses:
            reference = lookup.get((use.table_parts, use.column_path))
            if reference is None:
                raise GraphError("unresolved_lineage", "A physical column cannot be resolved safely.")
            grant = access.table_grants.get(encode_table_id(reference.table), {}).get(encode_column_id(reference))
            if use.context not in {"projection", "derived"} and (grant is None or not grant.use):
                raise GraphError("usage_denied", "A physical column use is not authorized.")
            references[encode_column_id(reference)] = reference
        for dependencies in analysis.outputs.values():
            for use in dependencies:
                reference = lookup.get((use.table_parts, use.column_path))
                if reference is None:
                    raise GraphError("unresolved_lineage", "An output column cannot be resolved safely.")
                grant = access.table_grants.get(encode_table_id(reference.table), {}).get(encode_column_id(reference))
                if grant is None or not grant.project:
                    raise GraphError("projection_denied", "A query output is not authorized.")
                references[encode_column_id(reference)] = reference
        return references

    def _check_sources(
        self,
        analysis: SqlAnalysis,
        snapshot: GraphSnapshot,
        connection: ConnectionSpec,
        access: GraphAccess,
    ) -> None:
        """Resolve CTE references by scope; every other table must be a configured, verified, granted base table."""
        known = {(table.ref.schema_name, table.ref.table): table for table in snapshot.tables}
        physical = []
        root = build_scope(analysis.tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query lineage could not be resolved.")
        scopes = list(root.traverse())
        physical_ids = {
            id(source) for scope in scopes for source in scope.sources.values() if isinstance(source, exp.Table)
        }
        cte_ids = {
            id(node)
            for scope in scopes
            for node, source in scope.selected_sources.values()
            if not isinstance(source, exp.Table)
        }
        for source in analysis.tree.find_all(exp.Table):
            if id(source) in cte_ids and id(source) not in physical_ids:
                continue  # a CTE reference visible in its own scope
            if id(source) not in physical_ids:
                raise GraphError("unsupported_source", "The query reads an unsupported physical source.")
            table = known.get((source.db, source.name))
            if (
                table is None
                or table.object_kind.upper() not in {"BASE TABLE", "TABLE"}
                or source.db not in connection.schemas
                or (source.catalog and source.catalog != connection.database)
            ):
                raise GraphError("unsupported_source", "The query reads an unsupported physical source.")
            if table.facets.get("columns") is None or table.facets["columns"].state != "verified":
                raise GraphError("metadata_incomplete", "A referenced table has incomplete column metadata.")
            grants = access.table_grants.get(table.node_id, {})
            if not any(grant.use or grant.project for grant in grants.values()):
                raise GraphError("access_denied", "The subject cannot access a referenced table.")
            if any(len(column.ref.path) != 1 for column in table.columns):
                raise GraphError("unsupported_source", "Only scalar base-table columns are executable.")
            physical.append(table)
        if not physical:
            raise GraphError("unsupported_source", "A query must read an authorized physical table.")

    def _check_joins(
        self,
        tree: exp.Expression,
        snapshot: GraphSnapshot,
        lookup: dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef],
    ) -> None:
        """Require each joined alias to be constrained to one earlier alias by a complete eligible relation."""
        total = len(list(tree.find_all(exp.Join)))
        if not total:
            return
        root = build_scope(tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query has no resolvable scope.")
        relations = tuple(relation for relation in snapshot.relations if self._eligible_relation(relation))
        aggregated = tree.find(exp.AggFunc) is not None
        checked = 0
        for scope in root.traverse():
            joins = scope.expression.args.get("joins") or []
            if not joins:
                continue
            origin = scope.expression.args.get("from_") or scope.expression.args.get("from")
            if origin is None:
                raise GraphError("join_unverified", "A join has no resolvable left source.")
            earlier = [origin.this.alias_or_name]
            for join in joins:
                checked += 1
                condition = join.args.get("on")
                if condition is None:
                    raise GraphError("join_unverified", "Every join requires an explicit evidenced ON clause.")
                if str(join.args.get("side") or "").upper() not in {"", "LEFT"}:
                    raise GraphError("unsupported_sql", "Only INNER and LEFT joins are supported.")
                if str(join.args.get("kind") or "").upper() not in {"", "INNER"}:
                    raise GraphError("unsupported_sql", "CROSS and NATURAL joins are not supported.")
                alias = join.this.alias_or_name
                pairs: dict[str, set[frozenset[ColumnRef]]] = {}
                for predicate in _conjuncts(condition):
                    if not (
                        isinstance(predicate, exp.EQ)
                        and isinstance(predicate.left, exp.Column)
                        and isinstance(predicate.right, exp.Column)
                    ):
                        continue
                    sides = (predicate.left, predicate.right)
                    for mine, other in (sides, sides[::-1]):
                        if mine.table != alias or other.table not in earlier:
                            continue
                        left = self._join_column(scope, mine.table, mine.name, lookup)
                        right = self._join_column(scope, other.table, other.name, lookup)
                        if left is not None and right is not None:
                            pairs.setdefault(other.table, set()).add(frozenset((left, right)))
                matched = [
                    relation
                    for relation in relations
                    if any(self._relation_pairs(relation) <= found for found in pairs.values())
                ]
                if not matched:
                    raise GraphError("join_unverified", "A join does not match a complete eligible relation.")
                if aggregated and all(item.cardinality in {"unknown", "many-to-many"} for item in matched):
                    raise GraphError(
                        "join_unverified", "Aggregation over unresolved join cardinality needs clarification."
                    )
                earlier.append(alias)
        if checked != total:
            raise GraphError("join_unverified", "A join cannot be attributed to a query scope.")

    @classmethod
    def _join_column(
        cls,
        scope: Scope,
        alias: str,
        name: str,
        lookup: dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef],
    ) -> ColumnRef | None:
        """Follow one alias through bare column projections to its physical column."""
        selected = scope.selected_sources.get(alias)
        if selected is None:
            return None
        source = selected[1]
        if isinstance(source, exp.Table):
            parts = tuple(part for part in (source.catalog, source.db, source.name) if part)
            return lookup.get((parts, (name,)))
        if not isinstance(source, Scope) or not isinstance(source.expression, exp.Select):
            return None
        matches = [item for item in source.expression.selects if item.alias_or_name == name]
        if len(matches) != 1:
            return None
        projection = matches[0].this if isinstance(matches[0], exp.Alias) else matches[0]
        if not isinstance(projection, exp.Column):
            return None
        return cls._join_column(source, projection.table, projection.name, lookup)

    def _expand_stars(self, tree: exp.Select, snapshot: GraphSnapshot, access: GraphAccess) -> None:
        """Expand stars in place to project-authorized columns before qualification."""
        root = build_scope(tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query has no resolvable scope.")
        tables = {(table.ref.schema_name, table.ref.table): table for table in snapshot.tables}
        for scope in list(root.traverse()):
            replacements: list[exp.Expression] = []
            changed = False
            sources = None
            for selection in scope.expression.selects:
                star = isinstance(selection, exp.Star)
                if not star and not (isinstance(selection, exp.Column) and selection.is_star):
                    replacements.append(selection)
                    continue
                changed = True
                sources = sources if sources is not None else self._projectable_sources(scope, tables, access)
                if star:
                    replacements.extend(column for columns in sources.values() for column in columns)
                else:
                    replacements.extend(sources.get(selection.table, ()))
            if changed:
                if not replacements:
                    raise GraphError("projection_denied", "A star projection has no authorized columns.")
                scope.expression.set("expressions", [selection.copy() for selection in replacements])

    @staticmethod
    def _projectable_sources(
        scope: Scope,
        tables: dict[tuple[str, str], TableNode],
        access: GraphAccess,
    ) -> dict[str, tuple[exp.Expression, ...]]:
        """Return safe projections for physical and already-expanded derived sources."""
        result: dict[str, tuple[exp.Expression, ...]] = {}
        for alias, (_node, source) in scope.selected_sources.items():
            if isinstance(source, exp.Table):
                table = tables.get((source.db, source.name))
                if table is None:
                    continue
                grants = access.table_grants.get(table.node_id, {})
                result[alias] = tuple(
                    exp.column(exp.to_identifier(column.ref.path[0], quoted=True), table=alias)
                    for column in table.columns
                    if len(column.ref.path) == 1
                    and (grant := grants.get(encode_column_id(column.ref))) is not None
                    and grant.project
                )
            elif isinstance(source, Scope):
                result[alias] = tuple(
                    exp.column(exp.to_identifier(selection.alias_or_name, quoted=True), table=alias)
                    for selection in source.expression.selects
                    if selection.alias_or_name
                )
        return result

    @staticmethod
    def _relation_pairs(relation: RelationRecord) -> set[frozenset[ColumnRef]]:
        """Return all ordered composite relation pairs as equality requirements."""
        return {frozenset(pair) for pair in relation.column_pairs}

    @staticmethod
    def _eligible_relation(relation: RelationRecord) -> bool:
        """Exclude category-only, ambiguous, stale, and rejected relation records."""
        return (
            relation.state == "eligible"
            and relation.kind in {"declared-key", "inferred-key"}
            and bool(relation.column_pairs)
        )

    @staticmethod
    def _schema(snapshot: GraphSnapshot, connection: ConnectionSpec) -> dict[str, Any]:
        """Build the exact nested SQLGlot schema map for one connection."""
        schemas: dict[str, Any] = {}
        for table in snapshot.tables:
            columns = {column.ref.path[0]: column.data_type for column in table.columns if len(column.ref.path) == 1}
            schemas.setdefault(table.ref.schema_name, {})[table.ref.table] = columns
        return {connection.database: schemas} if connection.driver == "bigquery" else schemas

    @staticmethod
    def _column_lookup(
        snapshot: GraphSnapshot,
        connection: ConnectionSpec,
    ) -> dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef]:
        """Index SQLGlot physical identities without splitting quoted names."""
        lookup = {}
        for table in snapshot.tables:
            parts = (
                (connection.database, table.ref.schema_name, table.ref.table)
                if connection.driver == "bigquery"
                else (table.ref.schema_name, table.ref.table)
            )
            for column in table.columns:
                lookup[parts, column.ref.path] = column.ref
        return lookup

    def _invalid_report(self, request: QueryRequest, code: str, message: str) -> ValidationReport:
        """Create a sanitized non-authorizing result that echoes only caller-supplied freshness."""
        return ValidationReport(
            valid=False,
            code=code,
            message=message,
            normalized_sql=None,
            references=(),
            output_columns=(),
            revision=request.revision,
            generation=request.generation,
            limits=self.limits,
        )

    async def _access(self) -> GraphAccess:
        """Resolve request-local authorization and deny missing or malformed identity."""
        try:
            access = await self.access_provider()
        except Exception:
            raise GraphError("access_denied", "Authorization is unavailable.") from None
        if not isinstance(access, GraphAccess) or not access.subject_id.strip() or not access.policy_revision.strip():
            raise GraphError("access_denied", "Authorization is unavailable.")
        return access

    def _unchanged_access(self, before: GraphAccess, after: GraphAccess) -> None:
        """Discard metadata when any grant changed while it was being read."""
        self._same_principal(before, after)
        if before != after:
            raise GraphError("stale_context", "Authorization changed during the operation.")

    @staticmethod
    def _same_principal(before: GraphAccess, after: GraphAccess) -> None:
        """Treat a changed identity or policy generation as a stale request."""
        if before.subject_id != after.subject_id or before.policy_revision != after.policy_revision:
            raise GraphError("stale_context", "Authorization changed during the operation.")

    def _adapter(self, connection: ConnectionSpec) -> PgGraphAdapter | BigQueryGraphAdapter:
        """Lazily create one adapter per connection so capacity state is shared."""
        self._assert_open()
        adapter = self._adapters.get(connection.connection_id)
        if adapter is None:
            adapter = (
                PgGraphAdapter(connection, self.limits)
                if connection.driver == "pg"
                else BigQueryGraphAdapter(connection, self.limits)
            )
            self._adapters[connection.connection_id] = adapter
        return adapter

    def _connection(self, connection_id: str) -> ConnectionSpec:
        """Resolve one configured connection without disclosing configured alternatives."""
        connection = self._connections.get(connection_id)
        if connection is None:
            raise GraphError("access_denied", "The requested graph connection is unavailable.")
        return connection

    async def _acquire_capacity(self, connection_id: str) -> None:
        """Acquire immediately or reject; never create an unbounded waiter queue."""
        async with self._capacity_locks[connection_id]:
            if self._active[connection_id] >= self.limits.max_concurrency:
                raise GraphError("capacity_exceeded", "The connection has no free execution capacity.")
            self._active[connection_id] += 1

    async def _release_capacity(self, connection_id: str) -> None:
        """Release only the current request's local execution slot."""
        async with self._capacity_locks[connection_id]:
            self._active[connection_id] = max(0, self._active[connection_id] - 1)

    def _assert_open(self) -> None:
        """Reject operations after resources close."""
        if self._closing or self._closed:
            raise GraphError("adapter_closed", "The graph runtime is closed.")


# shortcut: execute scalar base tables only; deny unsupported lineage rather than bypass it.
