"""Bounded PostgreSQL and BigQuery transport adapters for graph snapshots.

Both adapters accept a governed :class:`QueryRequest` whose parameters appear as
``:name`` placeholders and normalize them on the SQLGlot AST (``$N`` for
PostgreSQL, ``@name`` for BigQuery). Authorization happens before this boundary;
freshness, source kind and engine budgets are enforced here again and fail closed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from typing import Any

from asyncpg import exceptions as pg_errors
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import traverse_scope

from parrot.bots.database.toolkits.postgres import PostgresToolkit
from parrot.datacatalog.models import TRUSTED_INTERNAL
from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
    ColumnFact,
    ColumnRef,
    ConnectionSpec,
    Evidence,
    ExecutionResult,
    FacetStatus,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryRequest,
    RelationRecord,
    SamplePolicy,
    TableNode,
    TableRef,
    encode_column_id,
    encode_table_id,
)

_CATALOG_PAGE_SIZE = 100
_CURSOR_PREFETCH = 10
_BASE_TABLE = "BASE TABLE"
_PG_KINDS = (
    "CASE c.relkind WHEN 'r' THEN 'BASE TABLE' WHEN 'p' THEN 'BASE TABLE' WHEN 'v' THEN 'VIEW' "
    "WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'OTHER' END"
)
_PG_RELATION_SELECT = (
    f"SELECT n.nspname AS schema_name, c.relname AS table_name, {_PG_KINDS} AS object_kind, "
    "obj_description(c.oid, 'pg_class') AS comment, c.oid::text AS oid, c.relfilenode::text AS relfilenode "
    "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') "
)
_PG_ENUMERATE = (
    _PG_RELATION_SELECT + "AND n.nspname = ANY($1) AND (n.nspname, c.relname) > ($2, $3) "
    "ORDER BY n.nspname, c.relname LIMIT $4"
)
_PG_RESOLVE = _PG_RELATION_SELECT + "AND n.nspname = $1 AND c.relname = $2"
_PG_VALIDATED = (
    "SELECT con.conname AS constraint_name, con.convalidated AS validated "
    "FROM pg_catalog.pg_constraint con "
    "JOIN pg_catalog.pg_class c ON c.oid = con.conrelid "
    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
    "WHERE con.contype = 'f' AND n.nspname = $1 AND c.relname = $2"
)
_BQ_KINDS = {
    "TABLE": _BASE_TABLE,
    "VIEW": "VIEW",
    "MATERIALIZED_VIEW": "MATERIALIZED VIEW",
    "EXTERNAL": "EXTERNAL TABLE",
}
_BQ_TYPES = {
    "string": "STRING",
    "int64": "INT64",
    "float64": "FLOAT64",
    "bool": "BOOL",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
    "numeric": "NUMERIC",
}
_BQ_UNSAFE = re.compile(r"[`\\\x00-\x1f]")


def _value(row: Any, key: str, default: Any = None) -> Any:
    """Read one value from an asyncpg record or a mapping."""
    if row is None:
        return default
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def _quote_identifier(value: str) -> str:
    """Render one host-derived PostgreSQL identifier without interpolation risk."""
    return '"' + value.replace('"', '""') + '"'


def _stable_hash(value: Any) -> str:
    """Return a deterministic digest for catalog freshness comparisons."""
    payload = json.dumps(value, default=str, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _json_size(value: Any) -> int:
    """Estimate the JSON payload bytes released for one value."""
    return len(json.dumps(value, default=str, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _assert_request(connection: ConnectionSpec, request: QueryRequest, expected: GraphSnapshot) -> None:
    """Deny requests or snapshots from another connection, revision or generation."""
    if request.connection_id != connection.connection_id or expected.connection_id != connection.connection_id:
        raise GraphError("stale_context", "The request and snapshot must use this connection.")
    if (
        request.generation != connection.generation
        or expected.generation != connection.generation
        or request.revision != expected.revision
    ):
        raise GraphError("stale_context", "The request does not match the current graph snapshot.")


def _normalize_sql(request: QueryRequest, dialect: str) -> tuple[exp.Select, tuple[Any, ...]]:
    """Parse one SELECT and rewrite its ``:name`` placeholders for the engine on the AST."""
    try:
        statements = [statement for statement in parse(request.sql, read=dialect) if statement is not None]
    except SqlglotError:
        raise GraphError("unsupported_sql", "The query could not be parsed.") from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise GraphError("unsupported_sql", "Only a single SELECT statement is executable.")
    tree = statements[0]
    if dialect == "postgres":
        # Resolve names the way the server will: unquoted identifiers fold to lower case.
        tree = normalize_identifiers(tree, dialect=dialect)
    if tree.find(exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock, exp.TableSample, exp.Version):
        raise GraphError("unsupported_sql", "The query contains a forbidden clause.")
    if any(alias.columns for alias in tree.find_all(exp.TableAlias)):
        raise GraphError("unsupported_sql", "Alias column lists are not executable.")
    if tree.find(exp.Parameter, exp.SessionParameter):
        raise GraphError("invalid_parameter", "Parameters must use named ':name' placeholders.")
    names = [parameter.name for parameter in request.parameters]
    placeholders = list(tree.find_all(exp.Placeholder))
    used = {placeholder.this for placeholder in placeholders}
    if len(set(names)) != len(names) or used != set(names):
        raise GraphError("invalid_parameter", "Declared parameters must match the query placeholders exactly.")
    for placeholder in placeholders:
        name = placeholder.this
        target = exp.Literal.number(names.index(name) + 1) if dialect == "postgres" else exp.Var(this=name)
        placeholder.replace(exp.Parameter(this=target))
    return tree, tuple(parameter.value for parameter in request.parameters)


def _referenced_tables(
    tree: exp.Select, connection: ConnectionSpec, expected: GraphSnapshot, dialect: str
) -> list[TableNode]:
    """Resolve every physical source to a scalar base table of the snapshot, or deny."""
    try:
        for scope in traverse_scope(tree):
            for source in scope.sources.values():
                if isinstance(source, exp.Table) and not source.db:
                    raise GraphError("unsupported_source", "Every physical source must be schema-qualified.")
    except SqlglotError:
        raise GraphError("unsupported_sql", "The query sources could not be resolved.") from None
    ctes = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    known = {(table.ref.schema_name, table.ref.table): table for table in expected.tables}
    found: dict[str, TableNode] = {}
    for source in list(tree.find_all(exp.Table)):
        if not source.db:
            if source.name in ctes and not source.catalog:
                continue
            raise GraphError("unsupported_source", "Every physical source must be schema-qualified.")
        table = known.get((source.db, source.name))
        if (
            table is None
            or (source.catalog and source.catalog != connection.database)
            or source.db not in connection.schemas
            or table.ref.database != connection.database
            or table.object_kind != _BASE_TABLE
        ):
            raise GraphError("unsupported_source", "The query reads a source that cannot be executed.")
        if dialect == "bigquery" and not source.catalog:
            source.set("catalog", exp.to_identifier(connection.database, quoted=True))
        found[table.node_id] = table
    return sorted(found.values(), key=lambda item: (item.ref.schema_name, item.ref.table))


def _sample_plan(
    connection: ConnectionSpec, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess
) -> list[tuple[TableNode, list[str]]]:
    """Validate every requested sample column against grants and scalar snapshot facts."""
    if access is None or connection.connection_id not in access.connection_ids:
        raise GraphError("access_denied", "The subject cannot access this connection.")
    if snapshot.connection_id != connection.connection_id or snapshot.generation != connection.generation:
        raise GraphError("stale_context", "The sample snapshot does not match this connection.")
    tables = {table.ref: table for table in snapshot.tables}
    requested: dict[TableRef, list[str]] = {}
    for column in policy.columns:
        grant = access.table_grants.get(encode_table_id(column.table), {}).get(encode_column_id(column))
        if grant is None or not grant.project or not grant.sample:
            raise GraphError("sampling_denied", "The subject cannot sample the requested columns.")
        table = tables.get(column.table)
        if table is None or table.object_kind != _BASE_TABLE or column.table.database != connection.database:
            raise GraphError("unsupported_source", "Samples require a base table of this snapshot.")
        facts = {fact.ref.path: fact for fact in table.columns}
        fact = facts.get(column.path)
        if len(column.path) != 1 or fact is None or fact.data_type.startswith(("ARRAY", "RECORD", "STRUCT")):
            raise GraphError("unsupported_source", "Samples require known scalar columns.")
        requested.setdefault(column.table, []).append(column.path[0])
    return [(tables[reference], columns) for reference, columns in requested.items()]


def _bounded_samples(execution: ExecutionResult, budget: int) -> tuple[list[dict[str, Any]], int]:
    """Convert result rows to mappings without exceeding the remaining sample byte budget."""
    rows: list[dict[str, Any]] = []
    for row in execution.rows:
        candidate = dict(zip(execution.columns, row, strict=True))
        size = _json_size(candidate)
        if size > budget:
            break
        rows.append(candidate)
        budget -= size
    return rows, budget


def _relation(
    source: TableNode,
    target: TableRef,
    source_columns: tuple[str, ...],
    target_columns: tuple[str, ...],
    *,
    enforced: bool,
    detail: str,
) -> RelationRecord:
    """Build one declared-key relation with ordered column pairs."""
    identity = _stable_hash((source.node_id, encode_table_id(target), source_columns, target_columns))
    keys = [source.primary_keys, *source.unique_keys]
    unique_source = any({ref.path[0] for ref in key} == set(source_columns) for key in keys if key)
    return RelationRecord(
        relation_id=f"relation:v1:{identity}",
        source=source.ref,
        target=target,
        kind="declared-key",
        column_pairs=tuple(
            (ColumnRef(table=source.ref, path=(left,)), ColumnRef(table=target, path=(right,)))
            for left, right in zip(source_columns, target_columns, strict=True)
        ),
        confidence=1.0,
        evidence=(Evidence(kind="constraint", source_refs=(source.node_id,), detail=detail),),
        state="eligible",
        cardinality="one-to-one" if unique_source else "many-to-one",
        enforced=enforced,
    )


class PgGraphAdapter:
    """Compose ``PostgresToolkit`` privately for bounded graph operations."""

    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Configure a read-only toolkit without connecting or exposing its tools."""
        if connection.driver != "pg":
            raise GraphError("invalid_config", "The PostgreSQL adapter requires a pg connection.")
        dsn = os.environ.get(connection.credentials_env)
        if not dsn:
            raise GraphError("invalid_config", "The configured database credentials are unavailable.")
        self.connection = connection
        self.limits = limits
        self.logger = logging.getLogger(__name__)
        self._toolkit = PostgresToolkit(
            dsn=dsn,
            allowed_schemas=list(connection.schemas),
            primary_schema=connection.schemas[0],
            read_only=True,
            data_catalog=TRUSTED_INTERNAL,
        )
        # The unpooled asyncdb connection is replaced on every acquire, so sessions must not overlap.
        self._lock = asyncio.Lock()
        self._closed = False

    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Enumerate configured schemas with bounded keyset pagination and facets.

        A targeted scan never claims a complete schema, so it cannot prove deletions.
        """
        self._assert_open()
        target_refs = self._validate_targets(targets)
        try:
            async with self._lock:
                self._assert_open()
                await self._toolkit.start()
                async with self._toolkit._acquire_asyncdb_connection() as raw:
                    # Catalog text (types, defaults) depends on search_path: scan under the same
                    # path execution verifies with. The unpooled session is discarded afterwards.
                    await raw.execute("SELECT pg_catalog.set_config('search_path', $1, false)", "pg_catalog")
                    await self._assert_database(raw)
                    return await self._scan(raw, target_refs)
        except GraphError:
            raise
        except Exception as exc:
            self.logger.warning("PostgreSQL catalog scan failed: %s", type(exc).__name__)
            raise GraphError("catalog_read_failed", "The PostgreSQL catalog could not be read.") from None

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Execute a governed query in one read-only transaction between two freshness checks."""
        self._assert_open()
        _assert_request(self.connection, request, expected)
        tree, values = _normalize_sql(request, "postgres")
        tables = _referenced_tables(tree, self.connection, expected, "postgres")
        sql = tree.sql(dialect="postgres")
        started = time.perf_counter()
        try:
            columns, rows, truncated = await asyncio.wait_for(
                self._execute_session(sql, values, tables), timeout=self.limits.timeout_seconds
            )
        except GraphError:
            raise
        except (asyncio.TimeoutError, pg_errors.QueryCanceledError, pg_errors.LockNotAvailableError):
            raise GraphError("execution_timeout", "The query exceeded its time budget.") from None
        except (pg_errors.UndefinedTableError, pg_errors.UndefinedColumnError):
            raise GraphError("schema_changed", "A referenced object is no longer available.") from None
        except pg_errors.InsufficientPrivilegeError:
            raise GraphError("access_denied", "The database role cannot read a referenced object.") from None
        except Exception as exc:
            self.logger.warning("PostgreSQL execution failed: %s", type(exc).__name__)
            raise GraphError("query_failed", "The PostgreSQL query failed.") from None
        return ExecutionResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            revision=expected.revision,
            generation=expected.generation,
            duration_ms=(time.perf_counter() - started) * 1000,
            remote_state="complete",
        )

    async def sample(
        self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess
    ) -> dict[str, list[dict[str, Any]]]:
        """Return only explicitly granted scalar columns, or perform no I/O when disabled."""
        if not policy.enabled:
            return {}
        self._assert_open()
        result: dict[str, list[dict[str, Any]]] = {}
        budget = policy.max_bytes
        for table, columns in _sample_plan(self.connection, snapshot, policy, access):
            sql = (
                f"SELECT {', '.join(_quote_identifier(column) for column in columns)} "
                f"FROM {_quote_identifier(table.ref.schema_name)}.{_quote_identifier(table.ref.table)} "
                f"LIMIT {min(policy.max_rows, self.limits.max_rows)}"
            )
            execution = await self.execute(
                QueryRequest(
                    connection_id=self.connection.connection_id,
                    sql=sql,
                    revision=snapshot.revision,
                    generation=snapshot.generation,
                ),
                snapshot,
            )
            result[table.node_id], budget = _bounded_samples(execution, budget)
        return result

    async def close(self) -> None:
        """Release only the privately composed toolkit; repeated calls are safe."""
        async with self._lock:
            if self._closed:
                return
            self._closed = True
            await self._toolkit.stop()

    def _assert_open(self) -> None:
        """Reject use after close."""
        if self._closed:
            raise GraphError("adapter_closed", "The adapter is closed.")

    def _validate_targets(self, targets: tuple[TableRef, ...] | None) -> set[TableRef] | None:
        """Require every target to belong to this connection configuration."""
        if targets is None:
            return None
        checked = set(targets)
        for target in checked:
            if (
                target.connection_id != self.connection.connection_id
                or target.driver != "pg"
                or target.database != self.connection.database
                or target.schema_name not in self.connection.schemas
            ):
                raise GraphError("invalid_config", "A target is outside this connection configuration.")
        if len(checked) > self.limits.max_tables:
            raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
        return checked

    async def _assert_database(self, raw: Any) -> None:
        """Require the live session to point at the configured database."""
        if await raw.fetchval("SELECT current_database()") != self.connection.database:
            raise GraphError("invalid_config", "The credentials point at a different database.")

    def _reference(self, schema: str, table: str) -> TableRef:
        """Build a table identity in this connection partition."""
        return TableRef(
            connection_id=self.connection.connection_id,
            driver="pg",
            database=self.connection.database,
            schema_name=schema,
            table=table,
        )

    async def _scan(self, raw: Any, targets: set[TableRef] | None) -> CatalogScan:
        """Read table facts and declared keys on one session."""
        failures: dict[str, str] = {}
        complete = set(self.connection.schemas) if targets is None else set()
        if targets is None:
            rows = await self._enumerate_tables(raw)
        else:
            rows = []
            for target in sorted(targets, key=lambda item: (item.schema_name, item.table)):
                row = await raw.fetchrow(_PG_RESOLVE, target.schema_name, target.table)
                if row is None:
                    failures[encode_table_id(target)] = "object_not_found"
                else:
                    rows.append(row)
        tables: list[TableNode] = []
        foreign_keys: dict[str, list[tuple[Any, ...]]] = {}
        for row in rows:
            reference = self._reference(_value(row, "schema_name"), _value(row, "table_name"))
            try:
                node, keys = await self._read_pg_table(
                    raw, reference, _value(row, "object_kind"), _value(row, "comment")
                )
            except GraphError as exc:
                if exc.code != "catalog_read_failed":
                    raise
                failures[encode_table_id(reference)] = "catalog_read_failed"
                complete.discard(reference.schema_name)
                continue
            tables.append(node)
            foreign_keys[node.node_id] = keys
            if any(facet.state == "failed" for facet in node.facets.values()):
                failures[f"{node.node_id}:facets"] = "catalog_read_failed"
                complete.discard(reference.schema_name)
        # A key may target a table this pass did not scan; the service decides whether that target is known.
        relations = [
            _relation(
                table,
                self._reference(schema, name),
                source_columns,
                target_columns,
                enforced=validated,
                detail="PostgreSQL foreign-key catalog entry.",
            )
            for table in tables
            for schema, name, source_columns, target_columns, validated in foreign_keys[table.node_id]
            if schema in self.connection.schemas
        ]
        return CatalogScan(
            connection_id=self.connection.connection_id,
            generation=self.connection.generation,
            tables=tuple(tables),
            relations=tuple(sorted(relations, key=lambda item: item.relation_id)),
            enumerated_schemas=tuple(self.connection.schemas),
            complete_schemas=tuple(schema for schema in self.connection.schemas if schema in complete),
            failures=failures,
        )

    async def _enumerate_tables(self, raw: Any) -> list[Any]:
        """Page through every relation of the configured schemas up to the hard cap."""
        rows: list[Any] = []
        after = ("", "")
        while True:
            page = await raw.fetch(_PG_ENUMERATE, list(self.connection.schemas), *after, _CATALOG_PAGE_SIZE)
            rows.extend(page)
            if len(rows) > self.limits.max_tables:
                raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
            if len(page) < _CATALOG_PAGE_SIZE:
                return rows
            after = (_value(page[-1], "schema_name"), _value(page[-1], "table_name"))

    async def _facet(self, raw: Any, query: str, parameters: tuple[Any, ...]) -> list[Any] | None:
        """Run one catalog query, returning None when the facet cannot be read."""
        try:
            return list(await raw.fetch(query, *parameters))
        except Exception as exc:  # noqa: BLE001 - catalog permissions must stay observable
            self.logger.warning("PostgreSQL catalog facet failed: %s", type(exc).__name__)
            return None

    async def _read_pg_table(
        self, raw: Any, reference: TableRef, object_kind: str, comment: str | None
    ) -> tuple[TableNode, list[tuple[Any, ...]]]:
        """Read one relation's facets and its ordered foreign keys."""
        name = (reference.schema_name, reference.table)
        column_rows = await self._facet(raw, *self._toolkit._get_columns_query(*name))
        if column_rows is None:
            raise GraphError("catalog_read_failed", "Required column metadata is unavailable.")
        if len(column_rows) > self.limits.max_columns_per_table:
            raise GraphError("catalog_limit_exceeded", "The configured column limit was exceeded.")
        columns = tuple(
            ColumnFact(
                ref=ColumnRef(table=reference, path=(_value(record, "column_name"),)),
                data_type=str(_value(record, "data_type")),
                nullable=_value(record, "is_nullable") in ("YES", True),
                ordinal=int(_value(record, "ordinal_position")),
                comment=_value(record, "column_comment"),
                default=_value(record, "column_default"),
            )
            for record in column_rows
        )
        primary_rows = await self._facet(raw, *self._toolkit._get_primary_keys_query(*name))
        unique_rows = await self._facet(raw, *self._toolkit._get_unique_constraints_query(*name))
        foreign_rows = await self._facet(raw, *self._toolkit._get_foreign_keys_query(*name))
        validated_rows = await self._facet(raw, _PG_VALIDATED, name)
        if validated_rows is None:
            foreign_rows = None
        primary = tuple(
            ColumnRef(table=reference, path=(_value(record, "column_name"),)) for record in primary_rows or ()
        )
        grouped: dict[str, list[ColumnRef]] = {}
        for record in unique_rows or ():
            grouped.setdefault(_value(record, "constraint_name"), []).append(
                ColumnRef(table=reference, path=(_value(record, "column_name"),))
            )
        unique = tuple(tuple(grouped[key]) for key in sorted(grouped))
        validated = {
            _value(record, "constraint_name"): bool(_value(record, "validated")) for record in validated_rows or ()
        }
        keys: list[tuple[Any, ...]] = []
        for record in sorted(foreign_rows or (), key=lambda item: str(_value(item, "constraint_name"))):
            source_columns = tuple(_value(record, "referencing_columns") or ())
            target_columns = tuple(_value(record, "referenced_columns") or ())
            if not source_columns or len(source_columns) != len(target_columns):
                foreign_rows = None
                keys = []
                break
            keys.append(
                (
                    _value(record, "referenced_schema"),
                    _value(record, "referenced_table"),
                    source_columns,
                    target_columns,
                    validated.get(_value(record, "constraint_name"), False),
                )
            )
        results = {"columns": column_rows, "primary_keys": primary_rows, "unique_keys": unique_rows}
        results["foreign_keys"] = foreign_rows
        facets = {
            key: (
                FacetStatus(state="failed", reason="catalog_read_failed")
                if rows is None
                else FacetStatus(state="verified")
            )
            for key, rows in results.items()
        }
        structural_hash = _stable_hash(
            [
                object_kind,
                # Comments feed descriptions and inference, so an edit must count as a structural change.
                [(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default, c.comment) for c in columns],
                [ref.path for ref in primary],
                [[ref.path for ref in key] for key in unique],
                keys,
                sorted(key for key, facet in facets.items() if facet.state == "failed"),
                comment,
            ]
        )
        node = TableNode(
            ref=reference,
            node_id=encode_table_id(reference),
            object_kind=object_kind,
            columns=columns,
            primary_keys=primary,
            unique_keys=unique,
            facets=facets,
            structural_hash=structural_hash,
            comment=comment,
            description="",
            category_ids=(),
            enrichment_state="pending",
        )
        return node, keys

    async def _live_signature(self, raw: Any, tables: list[TableNode]) -> list[tuple[str, str, str]]:
        """Re-introspect referenced tables and require them to match the snapshot."""
        signature: list[tuple[str, str, str]] = []
        for table in tables:
            row = await raw.fetchrow(_PG_RESOLVE, table.ref.schema_name, table.ref.table)
            if row is None or _value(row, "object_kind") != _BASE_TABLE:
                raise GraphError("schema_changed", "A referenced table is missing or changed kind.")
            try:
                live, _keys = await self._read_pg_table(raw, table.ref, _BASE_TABLE, _value(row, "comment"))
            except GraphError:
                raise GraphError("freshness_unavailable", "Live metadata could not be verified.") from None
            if any(facet.state == "failed" for facet in live.facets.values()):
                raise GraphError("freshness_unavailable", "Live metadata could not be verified.")
            if live.structural_hash != table.structural_hash:
                raise GraphError("schema_changed", "The catalog no longer matches the graph snapshot.")
            signature.append((str(_value(row, "oid")), str(_value(row, "relfilenode")), live.structural_hash))
        return signature

    async def _execute_session(
        self, sql: str, values: tuple[Any, ...], tables: list[TableNode]
    ) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:
        """Lock, verify, read and verify again inside one READ COMMITTED READ ONLY session."""
        if self._lock.locked():
            # One unpooled session per adapter: waiting would only turn saturation into a timeout.
            raise GraphError("capacity_exceeded", "The connection has no free execution capacity.")
        async with self._lock:
            self._assert_open()
            await self._toolkit.start()
            async with self._toolkit._acquire_asyncdb_connection() as raw:
                async with raw.transaction(isolation="read_committed", readonly=True):
                    milliseconds = f"{self.limits.timeout_seconds * 1000}ms"
                    await raw.execute("SELECT pg_catalog.set_config('search_path', $1, true)", "pg_catalog")
                    await raw.execute("SELECT pg_catalog.set_config('statement_timeout', $1, true)", milliseconds)
                    await raw.execute("SELECT pg_catalog.set_config('lock_timeout', $1, true)", milliseconds)
                    await self._assert_database(raw)
                    for table in tables:
                        target = f"{_quote_identifier(table.ref.schema_name)}.{_quote_identifier(table.ref.table)}"
                        try:
                            await raw.execute(f"LOCK TABLE {target} IN ACCESS SHARE MODE")
                        except pg_errors.UndefinedTableError:
                            raise GraphError("schema_changed", "A referenced table is missing.") from None
                    before = await self._live_signature(raw, tables)
                    result = await self._read_pg_rows(raw, sql, values)
                    if await self._live_signature(raw, tables) != before:
                        raise GraphError("schema_changed", "The catalog changed during query execution.")
                    return result

    async def _read_pg_rows(
        self, raw: Any, sql: str, values: tuple[Any, ...]
    ) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:
        """Page a prepared statement through a cursor; pages never outgrow the remaining row and byte budget."""
        statement = await raw.prepare(sql)
        columns = tuple(attribute.name for attribute in statement.get_attributes())
        rows: list[tuple[Any, ...]] = []
        released = 0
        largest = 0
        cursor = await statement.cursor(*values)
        while True:
            if not rows:
                # Nothing is known about row size yet, so the first page holds exactly one row.
                page = 1
            else:
                rows_left = self.limits.max_rows - len(rows)
                budget_left = self.limits.max_result_bytes - released
                # +1 fetches the row that proves truncation without buffering past either cap.
                page = max(1, min(rows_left + 1, _CURSOR_PREFETCH, budget_left // largest + 1))
            records = await cursor.fetch(page)
            for record in records:
                row = tuple(record.values())
                size = _json_size(row)
                if len(rows) >= self.limits.max_rows or released + size > self.limits.max_result_bytes:
                    return columns, tuple(rows), True
                rows.append(row)
                released += size
                largest = max(largest, size)
            if len(records) < page:
                return columns, tuple(rows), False


class BigQueryGraphAdapter:
    """Use GoogleClient BigQuery v2 calls with explicit job and result budgets.

    Freshness is preflight plus postflight over ``tables.get``; BigQuery offers no
    atomic precondition, so a DDL change fully reverted between checks is invisible.
    """

    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Validate BigQuery-only requirements without loading the optional client."""
        if connection.driver != "bigquery":
            raise GraphError("invalid_config", "The BigQuery adapter requires a bigquery connection.")
        if not connection.billing_project or not connection.location or limits.max_bytes_billed is None:
            raise GraphError("invalid_config", "BigQuery requires billing project, location, and byte budget.")
        self.connection = connection
        self.limits = limits
        self.logger = logging.getLogger(__name__)
        self._client_instance: Any | None = None
        # Unreconciled jobs keep their capacity slot: job id -> submission time.
        self._pending_jobs: dict[str, float] = {}
        self._active: set[str] = set()
        self._closed = False

    @property
    def _client(self) -> Any:
        """Create GoogleClient only when a BigQuery operation actually needs it."""
        if self._client_instance is None:
            credentials = os.environ.get(self.connection.credentials_env)
            if not credentials:
                raise GraphError("invalid_config", "The configured Google credentials are unavailable.")
            from parrot.interfaces.google import GoogleClient

            try:
                self._client_instance = GoogleClient(
                    credentials=credentials, scopes=["https://www.googleapis.com/auth/bigquery"]
                )
            except Exception as exc:
                self.logger.warning("BigQuery client configuration failed: %s", type(exc).__name__)
                raise GraphError("invalid_config", "The configured Google credentials are invalid.") from None
        return self._client_instance

    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Enumerate configured datasets through paginated raw BigQuery responses.

        A targeted scan never claims a complete dataset, so it cannot prove deletions.
        """
        self._assert_open()
        target_refs = self._validate_targets(targets)
        failures: dict[str, str] = {}
        complete: set[str] = set()
        references: list[TableRef] = []
        if target_refs is not None:
            references = sorted(target_refs, key=lambda item: (item.schema_name, item.table))
        else:
            for dataset in self.connection.schemas:
                try:
                    names = await self._list_tables(dataset, self.limits.max_tables - len(references))
                except GraphError:
                    raise
                except Exception as exc:  # noqa: BLE001 - one unreadable dataset must not abort the others
                    self.logger.warning("BigQuery dataset listing failed: %s", type(exc).__name__)
                    failures[f"dataset:{dataset}"] = "catalog_read_failed"
                    continue
                complete.add(dataset)
                references.extend(self._reference(dataset, name) for name in names)
        tables: list[TableNode] = []
        foreign_keys: dict[str, list[tuple[Any, ...]]] = {}
        for reference in references:
            try:
                raw = await self._get_table(reference)
                node, keys, _etag = self._bq_table(reference, raw)
            except GraphError:
                raise
            except Exception as exc:  # noqa: BLE001 - per-object permissions must stay observable
                self.logger.warning("BigQuery table read failed: %s", type(exc).__name__)
                missing = self._status(exc) == 404
                failures[encode_table_id(reference)] = "object_not_found" if missing else "catalog_read_failed"
                complete.discard(reference.schema_name)
                continue
            tables.append(node)
            foreign_keys[node.node_id] = keys
        # A key may target a table this pass did not scan; the service decides whether that target is known.
        relations = [
            _relation(
                table,
                target,
                source_columns,
                target_columns,
                enforced=False,
                detail="BigQuery declared foreign key (not enforced).",
            )
            for table in tables
            for target, source_columns, target_columns in foreign_keys[table.node_id]
            if target.schema_name in self.connection.schemas
        ]
        return CatalogScan(
            connection_id=self.connection.connection_id,
            generation=self.connection.generation,
            tables=tuple(tables),
            relations=tuple(sorted(relations, key=lambda item: item.relation_id)),
            enumerated_schemas=tuple(self.connection.schemas),
            complete_schemas=tuple(schema for schema in self.connection.schemas if schema in complete),
            failures=failures,
        )

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Preflight, dry-run, recheck, submit one named job, read pages and postflight."""
        self._assert_open()
        _assert_request(self.connection, request, expected)
        tree, _values = _normalize_sql(request, "bigquery")
        tables = _referenced_tables(tree, self.connection, expected, "bigquery")
        sql = tree.sql(dialect="bigquery")
        await self._reconcile_pending()
        if len(set(self._pending_jobs) | self._active) >= self.limits.max_concurrency:
            raise GraphError("capacity_exceeded", "The BigQuery connection has no free execution capacity.")
        job_id = f"graph-{uuid.uuid4().hex}"
        self._active.add(job_id)
        started = time.perf_counter()
        try:
            columns, rows, truncated = await asyncio.wait_for(
                self._run_job(request, sql, job_id, tables), timeout=self.limits.timeout_seconds
            )
        except asyncio.CancelledError:
            await asyncio.shield(self._cancel(job_id))
            raise
        except asyncio.TimeoutError:
            await self._abort(job_id)
            raise GraphError("execution_timeout", "The query exceeded its time budget.") from None
        except GraphError:
            await self._abort(job_id)
            raise
        except Exception as exc:
            self.logger.warning("BigQuery execution failed: %s", type(exc).__name__)
            await self._abort(job_id)
            raise GraphError("query_failed", "The BigQuery query failed.") from None
        finally:
            self._active.discard(job_id)
        return ExecutionResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            revision=expected.revision,
            generation=expected.generation,
            duration_ms=(time.perf_counter() - started) * 1000,
            job_id=job_id,
            remote_state="complete",
        )

    async def sample(
        self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess
    ) -> dict[str, list[dict[str, Any]]]:
        """Sample only explicit scalar columns after exact host grants."""
        if not policy.enabled:
            return {}
        self._assert_open()
        output: dict[str, list[dict[str, Any]]] = {}
        budget = policy.max_bytes
        for table, columns in _sample_plan(self.connection, snapshot, policy, access):
            parts = (table.ref.database, table.ref.schema_name, table.ref.table)
            if any(_BQ_UNSAFE.search(name) for name in (*parts, *columns)):
                raise GraphError("unsupported_source", "An identifier cannot be safely quoted.")
            sql = (
                f"SELECT {', '.join(f'`{column}`' for column in columns)} "
                f"FROM {'.'.join(f'`{part}`' for part in parts)} "
                f"LIMIT {min(policy.max_rows, self.limits.max_rows)}"
            )
            execution = await self.execute(
                QueryRequest(
                    connection_id=self.connection.connection_id,
                    sql=sql,
                    revision=snapshot.revision,
                    generation=snapshot.generation,
                ),
                snapshot,
            )
            output[table.node_id], budget = _bounded_samples(execution, budget)
        return output

    async def close(self) -> None:
        """Cancel owned jobs and close the client.

        Raises:
            GraphError: ``cancel_unconfirmed`` while a job's final state is unknown;
                the client is retained and calling ``close`` again retries.
        """
        self._closed = True
        for job_id in tuple(self._pending_jobs):
            await self._cancel(job_id)
        if self._pending_jobs:
            job_id = sorted(self._pending_jobs)[0]
            raise GraphError("cancel_unconfirmed", "A BigQuery job is unreconciled.", details={"job_id": job_id})
        client, self._client_instance = self._client_instance, None
        if client is not None:
            await client.close()

    async def _call(self, api_name: str, method_chain: str, **kwargs: Any) -> Any:
        """Issue one deadline-bounded BigQuery v2 request."""
        call = self._client.execute_api_call("bigquery", api_name, method_chain, version="v2", **kwargs)
        return await asyncio.wait_for(call, timeout=self.limits.timeout_seconds)

    async def _job_call(self, method: str, job_id: str, **kwargs: Any) -> Any:
        """Call a ``jobs`` method for one host-generated job id."""
        return await self._call(
            "jobs",
            method,
            projectId=self.connection.billing_project,
            jobId=job_id,
            location=self.connection.location,
            **kwargs,
        )

    @staticmethod
    def _status(exc: BaseException) -> int | None:
        """Return the HTTP status carried by an aiogoogle error, when present."""
        return getattr(getattr(exc, "res", None), "status_code", None)

    def _reference(self, dataset: str, table: str) -> TableRef:
        """Build a table identity in this connection partition."""
        return TableRef(
            connection_id=self.connection.connection_id,
            driver="bigquery",
            database=self.connection.database,
            schema_name=dataset,
            table=table,
        )

    async def _list_tables(self, dataset: str, remaining: int) -> list[str]:
        """Follow every ``tables.list`` page without exceeding the catalog cap."""
        names: list[str] = []
        token: str | None = None
        seen: set[str] = set()
        while True:
            page_arguments = {"pageToken": token} if token else {}
            response = await self._call(
                "tables",
                "list",
                projectId=self.connection.database,
                datasetId=dataset,
                maxResults=_CATALOG_PAGE_SIZE,
                **page_arguments,
            )
            page = response.get("tables", [])
            if not isinstance(page, list):
                raise GraphError("catalog_read_failed", "The BigQuery catalog response is malformed.")
            for entry in page:
                name = entry.get("tableReference", {}).get("tableId")
                if not isinstance(name, str):
                    raise GraphError("catalog_read_failed", "The BigQuery catalog response is malformed.")
                names.append(name)
            if len(names) > remaining:
                raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
            token = response.get("nextPageToken")
            if not token:
                return names
            if token in seen:
                raise GraphError("catalog_read_failed", "The BigQuery catalog pagination does not advance.")
            seen.add(token)

    async def _get_table(self, reference: TableRef) -> Any:
        """Fetch one table resource."""
        return await self._call(
            "tables",
            "get",
            projectId=self.connection.database,
            datasetId=reference.schema_name,
            tableId=reference.table,
        )

    def _bq_columns(self, reference: TableRef, fields: Any, prefix: tuple[str, ...], columns: list[ColumnFact]) -> None:
        """Flatten the schema, including nested paths, under the hard column cap."""
        if not isinstance(fields, list):
            raise GraphError("catalog_read_failed", "The BigQuery schema response is malformed.")
        for field in fields:
            if not isinstance(field, dict) or not isinstance(field.get("name"), str):
                raise GraphError("catalog_read_failed", "The BigQuery schema response is malformed.")
            path = (*prefix, field["name"])
            data_type = str(field.get("type", "UNKNOWN"))
            mode = field.get("mode", "NULLABLE")
            if len(columns) >= self.limits.max_columns_per_table:
                raise GraphError("catalog_limit_exceeded", "The configured column limit was exceeded.")
            columns.append(
                ColumnFact(
                    ref=ColumnRef(table=reference, path=path),
                    data_type=f"ARRAY<{data_type}>" if mode == "REPEATED" else data_type,
                    nullable=mode != "REQUIRED",
                    ordinal=len(columns) + 1,
                    comment=field.get("description"),
                    default=field.get("defaultValueExpression"),
                )
            )
            if "fields" in field:
                self._bq_columns(reference, field["fields"], path, columns)

    def _bq_table(self, reference: TableRef, raw: Any) -> tuple[TableNode, list[tuple[Any, ...]], str]:
        """Translate a table resource into facts, declared foreign keys and its etag."""
        columns: list[ColumnFact] = []
        self._bq_columns(reference, raw.get("schema", {}).get("fields", []), (), columns)
        object_kind = _BQ_KINDS.get(str(raw.get("type")), str(raw.get("type", "UNKNOWN")))
        constraints = raw.get("tableConstraints", {})
        primary_names = constraints.get("primaryKey", {}).get("columns", [])
        primary = tuple(ColumnRef(table=reference, path=(name,)) for name in primary_names)
        keys: list[tuple[Any, ...]] = []
        for foreign in constraints.get("foreignKeys", []):
            target = foreign.get("referencedTable", {})
            references = foreign.get("columnReferences", [])
            source_columns = tuple(item["referencingColumn"] for item in references)
            target_columns = tuple(item["referencedColumn"] for item in references)
            if not references or target.get("projectId") != self.connection.database:
                continue
            keys.append((self._reference(target["datasetId"], target["tableId"]), source_columns, target_columns))
        structural_hash = _stable_hash(
            [
                object_kind,
                # Comments feed descriptions and inference, so an edit must count as a structural change.
                [(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default, c.comment) for c in columns],
                [ref.path for ref in primary],
                [(encode_table_id(target), source, destination) for target, source, destination in keys],
                raw.get("description"),
            ]
        )
        node = TableNode(
            ref=reference,
            node_id=encode_table_id(reference),
            object_kind=object_kind,
            columns=tuple(columns),
            primary_keys=primary,
            unique_keys=(),
            facets={
                "columns": FacetStatus(state="verified"),
                "primary_keys": FacetStatus(state="verified"),
                "unique_keys": FacetStatus(state="unsupported", reason="bigquery_unique_constraints_unavailable"),
                "foreign_keys": FacetStatus(state="verified"),
            },
            structural_hash=structural_hash,
            comment=raw.get("description"),
            description="",
            category_ids=(),
            enrichment_state="pending",
        )
        return node, keys, str(raw.get("etag", ""))

    async def _signature(self, tables: list[TableNode]) -> list[tuple[str, str]]:
        """Require live metadata to match the snapshot and return the observed etags."""
        signature: list[tuple[str, str]] = []
        for table in tables:
            try:
                node, _keys, etag = self._bq_table(table.ref, await self._get_table(table.ref))
            except Exception as exc:
                if self._status(exc) == 404:
                    raise GraphError("schema_changed", "A referenced table is missing.") from None
                self.logger.warning("BigQuery freshness check failed: %s", type(exc).__name__)
                raise GraphError("freshness_unavailable", "Live metadata could not be verified.") from None
            if node.structural_hash != table.structural_hash or node.object_kind != _BASE_TABLE or not etag:
                raise GraphError("schema_changed", "The catalog no longer matches the graph snapshot.")
            signature.append((table.node_id, etag))
        return signature

    async def _require_unchanged(self, tables: list[TableNode], before: list[tuple[str, str]]) -> None:
        """Discard the operation when any referenced table changed since preflight."""
        if await self._signature(tables) != before:
            raise GraphError("schema_changed", "The catalog changed during query execution.")

    async def _run_job(
        self, request: QueryRequest, sql: str, job_id: str, tables: list[TableNode]
    ) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:
        """Drive one job from preflight to postflight."""
        before = await self._signature(tables)
        dry_run = await self._call(
            "jobs",
            "insert",
            projectId=self.connection.billing_project,
            json=self._job_body(request, sql, job_id, dry_run=True),
        )
        statistics = dry_run.get("statistics", {})
        processed = statistics.get("query", {}).get("totalBytesProcessed", statistics.get("totalBytesProcessed"))
        if processed is None or int(processed) > self.limits.max_bytes_billed:
            raise GraphError("budget_exceeded", "The query cannot be proven to fit the BigQuery byte budget.")
        await self._require_unchanged(tables, before)
        await self._submit(self._job_body(request, sql, job_id, dry_run=False), job_id)
        await self._wait_done(job_id)
        result = await self._read_results(job_id)
        await self._require_unchanged(tables, before)
        return result

    async def _submit(self, body: dict[str, Any], job_id: str) -> None:
        """Insert once; reconcile an uncertain submission through the same job id."""
        self._pending_jobs[job_id] = time.monotonic()
        try:
            await self._call("jobs", "insert", projectId=self.connection.billing_project, json=body)
        except Exception as exc:
            if self._status(exc) in {400, 401, 403, 404}:
                # A definitive rejection created no job.
                self._pending_jobs.pop(job_id, None)
                raise
            await self._job_call("get", job_id)

    async def _wait_done(self, job_id: str) -> None:
        """Poll with backoff until the job is DONE; the caller's deadline bounds the loop."""
        delay = 0.05
        while True:
            job = await self._job_call("get", job_id)
            status = job.get("status", {})
            if status.get("state") == "DONE":
                self._pending_jobs.pop(job_id, None)
                if status.get("errorResult"):
                    raise GraphError("query_failed", "The BigQuery job failed.")
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, 1.0)

    async def _read_results(self, job_id: str) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:
        """Follow result pages under the row and byte caps."""
        columns: tuple[str, ...] = ()
        rows: list[tuple[Any, ...]] = []
        released = 0
        token: str | None = None
        while True:
            page_arguments: dict[str, Any] = {"pageToken": token} if token else {}
            response = await self._job_call(
                "getQueryResults",
                job_id,
                maxResults=min(self.limits.max_rows + 1 - len(rows), _CATALOG_PAGE_SIZE),
                **page_arguments,
            )
            if response.get("jobComplete") is not True:
                await asyncio.sleep(0.05)
                continue
            columns = columns or tuple(field.get("name", "") for field in response.get("schema", {}).get("fields", []))
            for row in response.get("rows", []):
                values = tuple(field.get("v") for field in row.get("f", []))
                size = _json_size(values)
                if len(rows) >= self.limits.max_rows or released + size > self.limits.max_result_bytes:
                    return columns, tuple(rows), True
                rows.append(values)
                released += size
            next_token = response.get("pageToken")
            if not next_token:
                total = int(response.get("totalRows", len(rows)))
                return columns, tuple(rows), total > len(rows)
            if next_token == token:
                raise GraphError("query_failed", "The BigQuery result pagination does not advance.")
            token = next_token

    def _job_body(self, request: QueryRequest, sql: str, job_id: str, *, dry_run: bool) -> dict[str, Any]:
        """Build the only job configuration this adapter ever submits."""
        parameters = []
        for parameter in request.parameters:
            value = parameter.value
            if isinstance(value, bool):
                wire: dict[str, str] = {"value": "true" if value else "false"}
            elif value is None:
                wire = {}
            else:
                wire = {"value": value.isoformat() if hasattr(value, "isoformat") else str(value)}
            parameters.append(
                {"name": parameter.name, "parameterType": {"type": _BQ_TYPES[parameter.type]}, "parameterValue": wire}
            )
        return {
            "jobReference": {
                "projectId": self.connection.billing_project,
                "jobId": job_id,
                "location": self.connection.location,
            },
            "configuration": {
                "jobTimeoutMs": str(self.limits.timeout_seconds * 1000),
                "dryRun": dry_run,
                "query": {
                    "query": sql,
                    "useLegacySql": False,
                    "parameterMode": "NAMED",
                    "queryParameters": parameters,
                    "maximumBytesBilled": str(self.limits.max_bytes_billed),
                },
            },
        }

    async def _abort(self, job_id: str) -> None:
        """Cancel an unfinished job and report honestly when its state stays unknown."""
        if not await self._cancel(job_id):
            raise GraphError(
                "cancel_unconfirmed",
                "The BigQuery job state could not be confirmed.",
                details={"job_id": job_id},
            ) from None

    async def _cancel(self, job_id: str) -> bool:
        """Request cancellation, then confirm a final state with bounded polling."""
        if job_id not in self._pending_jobs:
            return True
        try:
            await asyncio.wait_for(self._cancel_and_confirm(job_id), timeout=min(self.limits.timeout_seconds, 5))
        except Exception as exc:  # noqa: BLE001 - an unknown remote state keeps the slot held
            self.logger.warning("BigQuery cancellation unconfirmed: %s", type(exc).__name__)
        return job_id not in self._pending_jobs

    async def _cancel_and_confirm(self, job_id: str) -> None:
        """Send ``jobs.cancel`` and wait for DONE; an acknowledgement alone is not final."""
        response = await self._job_call("cancel", job_id)
        job = response.get("job", {})
        delay = 0.05
        while job.get("status", {}).get("state") != "DONE":
            await asyncio.sleep(delay)
            delay = min(delay * 2, 1.0)
            job = await self._job_call("get", job_id)
        self._pending_jobs.pop(job_id, None)

    async def _reconcile_pending(self) -> None:
        """Release slots of earlier jobs only once their final state is known."""
        for job_id, submitted in tuple(self._pending_jobs.items()):
            if job_id in self._active:
                continue
            try:
                job = await self._job_call("get", job_id)
            except Exception as exc:  # noqa: BLE001 - keep the slot while the state is unknown
                # A job still absent well past jobTimeoutMs cannot be running.
                if self._status(exc) == 404 and time.monotonic() - submitted > self.limits.timeout_seconds * 2:
                    self._pending_jobs.pop(job_id, None)
                continue
            if job.get("status", {}).get("state") == "DONE":
                self._pending_jobs.pop(job_id, None)

    def _validate_targets(self, targets: tuple[TableRef, ...] | None) -> set[TableRef] | None:
        """Require every target to belong to this connection configuration."""
        if targets is None:
            return None
        checked = set(targets)
        for target in checked:
            if (
                target.connection_id != self.connection.connection_id
                or target.driver != "bigquery"
                or target.database != self.connection.database
                or target.schema_name not in self.connection.schemas
            ):
                raise GraphError("invalid_config", "A target is outside this connection configuration.")
        if len(checked) > self.limits.max_tables:
            raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
        return checked

    def _assert_open(self) -> None:
        """Reject use after close."""
        if self._closed:
            raise GraphError("adapter_closed", "The adapter is closed.")


# shortcut: execute only scalar base tables; inventory other objects and deny execution.
