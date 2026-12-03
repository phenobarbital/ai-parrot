"""Authorized retrieval, SQL validation, and graph query execution."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from sqlglot import exp, parse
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
_SAFE_BINARY = (
    exp.Add,
    exp.And,
    exp.Div,
    exp.EQ,
    exp.GT,
    exp.GTE,
    exp.LT,
    exp.LTE,
    exp.Mod,
    exp.Mul,
    exp.NEQ,
    exp.Or,
    exp.Sub,
)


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
        self._closed = False

    async def context(self, request: RetrievalRequest) -> GraphContext:
        """Reauthorize a filtered snapshot; never build a graph on first use."""
        self._assert_open()
        access = await self._access()
        await self.retriever.retrieve(request, access)
        retrieval_access = await self._access()
        self._same_principal(access, retrieval_access)
        context = await self.retriever.retrieve(request, retrieval_access)
        release_access = await self._access()
        self._same_principal(retrieval_access, release_access)
        if release_access != retrieval_access:
            context = await self.retriever.retrieve(request, release_access)
        if context.connection_id is not None:
            connection = self._connection(context.connection_id)
            if context.generation != connection.generation:
                raise GraphError("stale_context", "The retrieved graph generation is stale.")
        return context

    async def describe(self, table_id: str) -> TableNode:
        """Reauthorize structure and return no sampled data."""
        self._assert_open()
        access = await self._access()
        await self.retriever.describe(table_id, access)
        final_access = await self._access()
        self._same_principal(access, final_access)
        table_ref = decode_table_id(table_id)
        if table_ref.connection_id not in final_access.connection_ids:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        before = await self.store.read_graph(table_ref.connection_id)
        table = await self.retriever.describe(table_id, final_access)
        connection = self._connection(table.ref.connection_id)
        snapshot = await self.store.read_graph(connection.connection_id)
        if (
            before.connection_id != snapshot.connection_id
            or before.revision != snapshot.revision
            or snapshot.generation != connection.generation
        ):
            raise GraphError("stale_context", "The described graph generation is stale.")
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
        report, _snapshot = await self._validate_or_raise(request, initial_access)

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
            _report, current = await self._validate_or_raise(request, release_access)
        except GraphError as exc:
            if exc.code == "stale_context":
                raise GraphError("schema_changed", "Freshness changed before query data could be released.") from None
            raise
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
        """Close owned adapters while preserving uncertain remote-job evidence."""
        if self._closed:
            return
        for adapter in self._adapters.values():
            await adapter.close()
        self._closed = True

    async def _validate_or_raise(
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
        safe_sql = self._expand_stars(request.sql, dialect, snapshot, access)
        try:
            analysis = analyze_sql(safe_sql, dialect=dialect, schema=schema)
        except SqlAnalysisError as exc:
            raise GraphError(exc.code, str(exc)) from None
        self._check_ast(analysis, request, access)
        lookup = self._column_lookup(snapshot, connection)
        references = self._authorize_lineage(analysis, access, lookup)
        self._check_sources(analysis, snapshot, connection, access)
        self._check_joins(analysis, snapshot, connection, schema)

        # The generic renderer preserves the public ``:name`` placeholder contract;
        # adapters perform the final engine-specific placeholder normalization.
        normalized_sql = analysis.tree.sql()
        return (
            ValidationReport(
                valid=True,
                code="ok",
                message="Query is valid for the current authorized graph snapshot.",
                normalized_sql=normalized_sql,
                references=references,
                output_columns=tuple(analysis.outputs),
                revision=snapshot.revision,
                generation=snapshot.generation,
                limits=self.limits,
            ),
            snapshot,
        )

    def _check_ast(self, analysis: SqlAnalysis, request: QueryRequest, access: GraphAccess) -> None:
        """Deny unsupported statement shapes, functions, types, operators, and parameters."""
        tree = analysis.tree
        if _DENIED_NODES and tree.find(*_DENIED_NODES) is not None:
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL operation.")
        if tree.args.get("with_") is not None and tree.args["with_"].args.get("recursive"):
            raise GraphError("unsupported_sql", "Recursive queries are not supported.")
        if tree.find(exp.Into, exp.Lock, exp.Lateral, exp.Pivot, exp.Unnest) is not None:
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL source or clause.")

        names = [parameter.name for parameter in request.parameters]
        placeholders = [placeholder.name for placeholder in tree.find_all(exp.Placeholder)]
        if len(names) != len(set(names)) or set(names) != set(placeholders):
            raise GraphError("invalid_parameter", "Declared parameters must match named placeholders exactly.")
        if tree.find(exp.Parameter, exp.SessionParameter) is not None:
            raise GraphError("invalid_parameter", "Only named ':name' placeholders are supported.")

        for function in tree.find_all(exp.Func):
            if isinstance(function, (exp.Binary, exp.Cast, exp.Case)):
                continue
            name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
            if not name or name.lower() not in {item.lower() for item in access.allowed_functions}:
                raise GraphError("function_denied", "The query uses a function that is not authorized.")
        for cast in tree.find_all(exp.Cast, exp.TryCast):
            target = cast.args.get("to")
            type_name = target.sql().upper().split("(", maxsplit=1)[0] if target is not None else ""
            if type_name not in _SAFE_TYPES:
                raise GraphError("unsupported_sql", "The query uses an unsupported cast type.")
        for binary in tree.find_all(exp.Binary):
            if not isinstance(binary, _SAFE_BINARY):
                raise GraphError("unsupported_sql", "The query uses an unsupported operator.")

    def _authorize_lineage(
        self,
        analysis: SqlAnalysis,
        access: GraphAccess,
        lookup: dict[tuple[tuple[str, ...], tuple[str, ...]], ColumnRef],
    ) -> tuple[ColumnRef, ...]:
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
        return tuple(references[key] for key in sorted(references))

    def _check_sources(
        self,
        analysis: SqlAnalysis,
        snapshot: GraphSnapshot,
        connection: ConnectionSpec,
        access: GraphAccess,
    ) -> None:
        """Require configured scalar base tables and at least one grant for COUNT(*)."""
        known = {(table.ref.schema_name, table.ref.table): table for table in snapshot.tables}
        physical = []
        ctes = {cte.alias_or_name for cte in analysis.tree.find_all(exp.CTE)}
        for source in analysis.tree.find_all(exp.Table):
            if not source.db and source.name in ctes:
                continue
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
        analysis: SqlAnalysis,
        snapshot: GraphSnapshot,
        connection: ConnectionSpec,
        schema: dict[str, Any],
    ) -> None:
        """Require every explicit join equality to cover one complete eligible relation."""
        joins = list(analysis.tree.find_all(exp.Join))
        if not joins:
            return
        relations = tuple(relation for relation in snapshot.relations if self._eligible_relation(relation))
        source_lineage = self._source_lineage(analysis.tree, schema, connection, snapshot)
        for join in joins:
            if join.args.get("on") is None or join.args.get("using") is not None:
                raise GraphError("join_unverified", "Every join requires an explicit evidenced ON clause.")
            if str(join.args.get("side") or "").upper() not in {"", "LEFT"}:
                raise GraphError("unsupported_sql", "Only INNER and LEFT joins are supported.")
            if str(join.args.get("kind") or "").upper() not in {"", "INNER"}:
                raise GraphError("unsupported_sql", "CROSS and NATURAL joins are not supported.")
            equalities = self._equality_pairs(join.args["on"], source_lineage)
            right_alias = join.this.alias_or_name
            right_columns = {reference for (alias, _name), reference in source_lineage.items() if alias == right_alias}
            matched = any(
                self._relation_pairs(relation).issubset(equalities)
                and any(reference in right_columns for pair in relation.column_pairs for reference in pair)
                for relation in relations
            )
            if not equalities or not matched:
                raise GraphError("join_unverified", "A join does not match a complete eligible relation.")

    def _expand_stars(
        self,
        sql: str,
        dialect: str,
        snapshot: GraphSnapshot,
        access: GraphAccess,
    ) -> str:
        """Expand stars to project-authorized columns before qualification or execution."""
        try:
            statements = [statement for statement in parse(sql, read=dialect) if statement is not None]
        except Exception:
            raise GraphError("unsupported_sql", "The query could not be parsed safely.") from None
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            return sql
        tree = statements[0]
        root = build_scope(tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query has no resolvable scope.")
        tables = {(table.ref.schema_name, table.ref.table): table for table in snapshot.tables}
        changed_any = False
        for scope in reversed(list(root.traverse())):
            replacements: list[exp.Expression] = []
            changed = False
            sources = self._projectable_sources(scope, tables, access)
            for selection in scope.expression.expressions:
                if isinstance(selection, exp.Star):
                    changed = True
                    replacements.extend(column for columns in sources.values() for column in columns)
                elif isinstance(selection, exp.Column) and selection.is_star:
                    changed = True
                    replacements.extend(sources.get(selection.table, ()))
                else:
                    replacements.append(selection)
            if changed:
                changed_any = True
                if not replacements:
                    raise GraphError("projection_denied", "A star projection has no authorized columns.")
                scope.expression.set("expressions", [selection.copy() for selection in replacements])
        return tree.sql() if changed_any else sql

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
                    exp.column(column.ref.path[0], table=alias, quoted=True)
                    for column in table.columns
                    if len(column.ref.path) == 1
                    and (grant := grants.get(encode_column_id(column.ref))) is not None
                    and grant.project
                )
            elif isinstance(source, Scope):
                result[alias] = tuple(
                    exp.column(selection.alias_or_name, table=alias, quoted=True)
                    for selection in source.expression.selects
                    if selection.alias_or_name
                )
        return result

    def _source_lineage(
        self,
        tree: exp.Expression,
        schema: dict[str, Any],
        connection: ConnectionSpec,
        snapshot: GraphSnapshot,
    ) -> dict[tuple[str, str], ColumnRef]:
        """Map qualified source columns, including one or more nonrecursive CTE projections."""
        mapping: dict[tuple[str, str], ColumnRef] = {}
        tables = {(table.ref.schema_name, table.ref.table): table for table in snapshot.tables}
        cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
        for source in tree.find_all(exp.Table):
            if not source.db and source.name in cte_names:
                continue
            table = tables.get((source.db, source.name))
            if table is None:
                continue
            alias = source.alias_or_name
            for column in table.columns:
                if len(column.ref.path) == 1:
                    mapping[alias, column.ref.path[0]] = column.ref
        dialect = "postgres" if connection.driver == "pg" else "bigquery"
        for cte in tree.find_all(exp.CTE):
            try:
                output = analyze_sql(cte.this.sql(dialect=dialect), dialect=dialect, schema=schema).outputs
            except SqlAnalysisError:
                continue
            for name, dependencies in output.items():
                if len(dependencies) != 1:
                    continue
                use = dependencies[0]
                reference = self._column_lookup(snapshot, connection).get((use.table_parts, use.column_path))
                if reference is not None:
                    mapping[cte.alias_or_name, name] = reference
        return mapping

    @staticmethod
    def _equality_pairs(
        condition: exp.Expression,
        source_lineage: dict[tuple[str, str], ColumnRef],
    ) -> set[frozenset[ColumnRef]]:
        """Resolve direct equality predicates to unordered physical column pairs."""
        pairs: set[frozenset[ColumnRef]] = set()
        for equality in condition.find_all(exp.EQ):
            if not isinstance(equality.left, exp.Column) or not isinstance(equality.right, exp.Column):
                continue
            left = source_lineage.get((equality.left.table, equality.left.name))
            right = source_lineage.get((equality.right.table, equality.right.name))
            if left is not None and right is not None and left.table != right.table:
                pairs.add(frozenset((left, right)))
        return pairs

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
        """Create a sanitized non-authorizing validation result."""
        connection = self._connections.get(request.connection_id)
        generation = connection.generation if connection is not None else request.generation
        return ValidationReport(
            valid=False,
            code=code,
            message=message,
            normalized_sql=None,
            references=(),
            output_columns=(),
            revision=request.revision,
            generation=generation,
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

    @staticmethod
    def _same_principal(before: GraphAccess, after: GraphAccess) -> None:
        """Treat a changed identity or policy generation as a stale request."""
        if before.subject_id != after.subject_id or before.policy_revision != after.policy_revision:
            raise GraphError("stale_context", "Authorization changed during the operation.")

    def _adapter(self, connection: ConnectionSpec) -> PgGraphAdapter | BigQueryGraphAdapter:
        """Lazily create one adapter per connection so capacity state is shared."""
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
        if self._closed:
            raise GraphError("adapter_closed", "The graph runtime is closed.")


# shortcut: execute scalar base tables only; deny unsupported lineage rather than bypass it.
