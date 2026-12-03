"""Bounded PostgreSQL and BigQuery transport adapters for graph snapshots."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from parrot.bots.database.toolkits.postgres import PostgresToolkit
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


def _value(row: Any, key: str, default: Any = None) -> Any:
    """Read one value from an asyncpg record or a mapping-shaped double."""
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, default)


def _quote_identifier(value: str) -> str:
    """Render one host-derived PostgreSQL identifier without interpolation risk."""
    return '"' + value.replace('"', '""') + '"'


def _stable_hash(value: Any) -> str:
    """Return a deterministic digest for catalog freshness comparisons."""
    payload = json.dumps(value, default=str, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row_size(row: tuple[Any, ...]) -> int:
    """Estimate the JSON payload bytes released for one result row."""
    return len(json.dumps(row, default=str, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _parameter_values(request: QueryRequest) -> tuple[Any, ...]:
    """Return typed values in declared parameter order."""
    return tuple(parameter.value for parameter in request.parameters)


def _pg_sql_and_parameters(request: QueryRequest) -> tuple[str, tuple[Any, ...]]:
    """Convert governed named placeholders to asyncpg positional placeholders.

    This deliberately only performs token replacement. SQL authorization and
    parsing happen before this boundary in the graph runtime.
    """
    values = _parameter_values(request)
    names = {parameter.name: index + 1 for index, parameter in enumerate(request.parameters)}
    output: list[str] = []
    index = 0
    quote: str | None = None
    while index < len(request.sql):
        char = request.sql[index]
        if quote is not None:
            output.append(char)
            if char == quote:
                if index + 1 < len(request.sql) and request.sql[index + 1] == quote:
                    output.append(quote)
                    index += 1
                else:
                    quote = None
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            output.append(char)
            index += 1
            continue
        if (
            char == ":"
            and index + 1 < len(request.sql)
            and (request.sql[index + 1].isalpha() or request.sql[index + 1] == "_")
        ):
            end = index + 2
            while end < len(request.sql) and (request.sql[end].isalnum() or request.sql[end] == "_"):
                end += 1
            name = request.sql[index + 1 : end]
            if name not in names:
                raise GraphError("parameter_missing", "The query references an undeclared parameter.")
            output.append(f"${names[name]}")
            index = end
            continue
        output.append(char)
        index += 1
    return "".join(output), values


class PgGraphAdapter:
    """Compose ``PostgresToolkit`` privately for bounded graph operations."""

    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Configure a read-only toolkit without connecting or exposing its tools."""
        if connection.driver != "pg":
            raise GraphError("invalid_driver", "The PostgreSQL adapter requires a pg connection.")
        dsn = os.environ.get(connection.credentials_env)
        if not dsn:
            raise GraphError("credentials_missing", "The configured database credentials are unavailable.")
        self.connection = connection
        self.limits = limits
        self._toolkit = PostgresToolkit(
            dsn=dsn,
            allowed_schemas=list(connection.schemas),
            primary_schema=connection.schemas[0],
            read_only=True,
        )
        self._closed = False

    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Enumerate configured schemas with bounded keyset pagination and facets."""
        self._assert_open()
        target_refs = self._validate_targets(targets)
        await self._toolkit.start()
        failures: dict[str, str] = {}
        tables: list[TableNode] = []
        relations: list[RelationRecord] = []
        complete_schemas = set(self.connection.schemas)
        async with self._toolkit._acquire_asyncdb_connection() as raw:
            rows = await self._enumerate_tables(raw, target_refs)
            for row in rows:
                reference = TableRef(
                    connection_id=self.connection.connection_id,
                    driver="pg",
                    database=self.connection.database,
                    schema_name=_value(row, "schema_name"),
                    table=_value(row, "table_name"),
                )
                try:
                    tables.append(
                        await self._read_pg_table(
                            raw, reference, _value(row, "object_kind", "BASE TABLE"), _value(row, "comment")
                        )
                    )
                except Exception:  # catalog permissions must stay observable
                    failures[encode_table_id(reference)] = "catalog_read_failed"
                    complete_schemas.discard(reference.schema_name)
            table_by_ref = {table.ref: table for table in tables}
            for table in tables:
                if table.facets["foreign_keys"].state != "verified":
                    continue
                try:
                    query, parameters = self._toolkit._get_foreign_keys_query(table.ref.schema_name, table.ref.table)
                    for foreign_key in await raw.fetch(query, *parameters):
                        target = TableRef(
                            connection_id=self.connection.connection_id,
                            driver="pg",
                            database=self.connection.database,
                            schema_name=_value(foreign_key, "referenced_schema"),
                            table=_value(foreign_key, "referenced_table"),
                        )
                        if target not in table_by_ref:
                            continue
                        source_columns = tuple(_value(foreign_key, "referencing_columns", ()))
                        target_columns = tuple(_value(foreign_key, "referenced_columns", ()))
                        if len(source_columns) != len(target_columns) or not source_columns:
                            continue
                        pairs = tuple(
                            (ColumnRef(table=table.ref, path=(source,)), ColumnRef(table=target, path=(target_column,)))
                            for source, target_column in zip(source_columns, target_columns)
                        )
                        relation_id = _stable_hash(
                            (encode_table_id(table.ref), encode_table_id(target), source_columns, target_columns)
                        )
                        relations.append(
                            RelationRecord(
                                relation_id=f"relation:v1:{relation_id}",
                                source=table.ref,
                                target=target,
                                kind="declared-key",
                                column_pairs=pairs,
                                confidence=1.0,
                                evidence=(
                                    Evidence(
                                        kind="constraint",
                                        source_refs=(encode_table_id(table.ref),),
                                        detail="PostgreSQL foreign-key catalog entry.",
                                    ),
                                ),
                                state="eligible",
                                cardinality="many-to-one",
                                enforced=True,
                            )
                        )
                except Exception:
                    failures[f"{encode_table_id(table.ref)}:foreign_keys"] = "catalog_read_failed"
                    complete_schemas.discard(table.ref.schema_name)
        return CatalogScan(
            connection_id=self.connection.connection_id,
            generation=self.connection.generation,
            tables=tuple(tables),
            relations=tuple(sorted(relations, key=lambda item: item.relation_id)),
            enumerated_schemas=tuple(self.connection.schemas),
            complete_schemas=tuple(schema for schema in self.connection.schemas if schema in complete_schemas),
            failures=failures,
        )

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Execute a governed query in one read-only transaction and verify freshness."""
        self._assert_request(request, expected)
        self._assert_open()
        await self._toolkit.start()
        sql, values = _pg_sql_and_parameters(request)
        started = time.perf_counter()
        async with self._toolkit._acquire_asyncdb_connection() as raw:
            async with self._readonly_transaction(raw):
                await raw.execute("SELECT set_config('search_path', $1, true)", self._safe_search_path())
                await raw.execute("SET LOCAL statement_timeout = $1", f"{self.limits.timeout_seconds * 1000}ms")
                for table in sorted(expected.tables, key=lambda item: (item.ref.schema_name, item.ref.table)):
                    if table.object_kind == "BASE TABLE":
                        await raw.execute(
                            f"LOCK TABLE {_quote_identifier(table.ref.schema_name)}.{_quote_identifier(table.ref.table)} IN ACCESS SHARE MODE"
                        )
                before = await self._pg_catalog_hash(raw, expected)
                columns, rows, truncated = await self._read_pg_rows(raw, sql, values)
                after = await self._pg_catalog_hash(raw, expected)
                if before != after:
                    raise GraphError("catalog_drift", "The catalog changed during query execution.")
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
        """Return only explicitly granted columns, or perform no I/O when disabled."""
        if not policy.enabled:
            return {}
        if self.connection.connection_id not in access.connection_ids:
            raise GraphError("access_denied", "The subject cannot access this connection.")
        requested: dict[TableRef, list[str]] = {}
        for column in policy.columns:
            table_id = encode_table_id(column.table)
            grant = access.table_grants.get(table_id, {}).get(encode_column_id(column))
            if grant is None or not grant.project or not grant.sample:
                raise GraphError("access_denied", "The subject cannot sample the requested columns.")
            requested.setdefault(column.table, []).append(column.path[0])
        result: dict[str, list[dict[str, Any]]] = {}
        tables = {table.ref: table for table in snapshot.tables}
        for reference, columns in requested.items():
            table = tables.get(reference)
            if table is None or table.object_kind != "BASE TABLE":
                raise GraphError("sample_unsupported", "Samples require a scalar base table.")
            sql = (
                f"SELECT {', '.join(_quote_identifier(column) for column in columns)} "
                f"FROM {_quote_identifier(reference.schema_name)}.{_quote_identifier(reference.table)} "
                f"LIMIT {min(policy.max_rows, self.limits.max_rows)}"
            )
            sample_request = QueryRequest(
                connection_id=self.connection.connection_id,
                sql=sql,
                revision=snapshot.revision,
                generation=snapshot.generation,
            )
            execution = await self.execute(sample_request, snapshot)
            rows: list[dict[str, Any]] = []
            released = 0
            for row in execution.rows:
                candidate = dict(zip(execution.columns, row))
                candidate_size = len(json.dumps(candidate, default=str, ensure_ascii=False).encode("utf-8"))
                if released + candidate_size > policy.max_bytes:
                    break
                rows.append(candidate)
                released += candidate_size
            result[encode_table_id(reference)] = rows
        return result

    async def close(self) -> None:
        """Release only the privately composed toolkit; repeated calls are safe."""
        if self._closed:
            return
        self._closed = True
        await self._toolkit.stop()

    def _assert_open(self) -> None:
        if self._closed:
            raise GraphError("adapter_closed", "The adapter is closed.")

    def _validate_targets(self, targets: tuple[TableRef, ...] | None) -> set[TableRef] | None:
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
                raise GraphError("invalid_target", "A target is outside this connection configuration.")
        return checked

    async def _enumerate_tables(self, raw: Any, targets: set[TableRef] | None) -> list[Any]:
        if targets is not None:
            return [
                {
                    "schema_name": target.schema_name,
                    "table_name": target.table,
                    "object_kind": "BASE TABLE",
                    "comment": None,
                }
                for target in sorted(targets, key=lambda item: (item.schema_name, item.table))
            ]
        rows: list[Any] = []
        after_schema = ""
        after_table = ""
        query = """
            SELECT n.nspname AS schema_name, c.relname AS table_name,
                   CASE c.relkind WHEN 'r' THEN 'BASE TABLE' WHEN 'v' THEN 'VIEW'
                        WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'OTHER' END AS object_kind,
                   obj_description(c.oid) AS comment
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY($1) AND c.relkind IN ('r', 'v', 'm')
              AND (n.nspname, c.relname) > ($2, $3)
            ORDER BY n.nspname, c.relname
            LIMIT $4
        """
        while True:
            page = await raw.fetch(query, list(self.connection.schemas), after_schema, after_table, _CATALOG_PAGE_SIZE)
            if not page:
                break
            rows.extend(page)
            if len(rows) > self.limits.max_tables:
                raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
            after_schema = _value(page[-1], "schema_name")
            after_table = _value(page[-1], "table_name")
            if len(page) < _CATALOG_PAGE_SIZE:
                break
        return rows

    async def _read_pg_table(self, raw: Any, reference: TableRef, object_kind: str, comment: str | None) -> TableNode:
        facets: dict[str, FacetStatus] = {}
        columns: tuple[ColumnFact, ...] = ()
        primary_keys: tuple[ColumnRef, ...] = ()
        unique_keys: tuple[tuple[ColumnRef, ...], ...] = ()
        for name, method in (
            ("columns", self._toolkit._get_columns_query),
            ("primary_keys", self._toolkit._get_primary_keys_query),
            ("unique_keys", self._toolkit._get_unique_constraints_query),
        ):
            try:
                query, parameters = method(reference.schema_name, reference.table)
                records = await raw.fetch(query, *parameters)
                facets[name] = FacetStatus(state="verified")
                if name == "columns":
                    if len(records) > self.limits.max_columns_per_table:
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
                        for record in records
                    )
                elif name == "primary_keys":
                    primary_keys = tuple(
                        ColumnRef(table=reference, path=(_value(record, "column_name"),)) for record in records
                    )
                else:
                    grouped: dict[str, list[ColumnRef]] = {}
                    for record in records:
                        grouped.setdefault(_value(record, "constraint_name"), []).append(
                            ColumnRef(table=reference, path=(_value(record, "column_name"),))
                        )
                    unique_keys = tuple(tuple(grouped[key]) for key in sorted(grouped))
            except GraphError:
                raise
            except Exception:
                facets[name] = FacetStatus(state="failed", reason="catalog_read_failed")
        try:
            query, parameters = self._toolkit._get_foreign_keys_query(reference.schema_name, reference.table)
            await raw.fetch(query, *parameters)
            facets["foreign_keys"] = FacetStatus(state="verified")
        except Exception:
            facets["foreign_keys"] = FacetStatus(state="failed", reason="catalog_read_failed")
        if facets["columns"].state != "verified":
            raise GraphError("catalog_read_failed", "Required column metadata is unavailable.")
        structural_hash = _stable_hash(
            [(column.ref.path, column.data_type, column.nullable, column.ordinal, column.default) for column in columns]
        )
        return TableNode(
            ref=reference,
            node_id=encode_table_id(reference),
            object_kind=object_kind,
            columns=columns,
            primary_keys=primary_keys,
            unique_keys=unique_keys,
            facets=facets,
            structural_hash=structural_hash,
            comment=comment,
            description="",
            category_ids=(),
            enrichment_state="pending",
        )

    @asynccontextmanager
    async def _readonly_transaction(self, raw: Any) -> AsyncIterator[None]:
        transaction = raw.transaction(isolation="read_committed", readonly=True)
        async with transaction:
            yield

    def _safe_search_path(self) -> str:
        return ",".join(_quote_identifier(schema) for schema in self.connection.schemas)

    async def _pg_catalog_hash(self, raw: Any, expected: GraphSnapshot) -> str:
        signature = []
        for table in sorted(expected.tables, key=lambda item: (item.ref.schema_name, item.ref.table)):
            record = await raw.fetchrow(
                """
                SELECT c.oid::text AS oid, c.relfilenode::text AS relfilenode, c.relnatts::text AS relnatts
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = $1 AND c.relname = $2
                """,
                table.ref.schema_name,
                table.ref.table,
            )
            signature.append(
                (
                    table.ref.schema_name,
                    table.ref.table,
                    _value(record, "oid"),
                    _value(record, "relfilenode"),
                    _value(record, "relnatts"),
                )
            )
        return _stable_hash(signature)

    async def _read_pg_rows(
        self, raw: Any, sql: str, values: tuple[Any, ...]
    ) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:
        rows: list[tuple[Any, ...]] = []
        columns: tuple[str, ...] = ()
        released_bytes = 0
        truncated = False
        cursor = raw.cursor(sql, *values, prefetch=min(self.limits.max_rows + 1, _CATALOG_PAGE_SIZE))
        async for record in cursor:
            if not columns:
                columns = tuple(record.keys()) if hasattr(record, "keys") else tuple()
            values_row = tuple(record.values()) if hasattr(record, "values") else tuple(record)
            size = _row_size(values_row)
            if len(rows) >= self.limits.max_rows or released_bytes + size > self.limits.max_result_bytes:
                truncated = True
                break
            rows.append(values_row)
            released_bytes += size
        return columns, tuple(rows), truncated

    def _assert_request(self, request: QueryRequest, expected: GraphSnapshot) -> None:
        if (
            request.connection_id != self.connection.connection_id
            or expected.connection_id != self.connection.connection_id
        ):
            raise GraphError("connection_mismatch", "The request and snapshot must use this connection.")
        if request.generation != expected.generation or request.revision != expected.revision:
            raise GraphError("stale_snapshot", "The request does not match the current graph snapshot.")


class BigQueryGraphAdapter:
    """Use GoogleClient BigQuery v2 calls with explicit job and result budgets."""

    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Validate BigQuery-only requirements without loading the optional client."""
        if connection.driver != "bigquery":
            raise GraphError("invalid_driver", "The BigQuery adapter requires a bigquery connection.")
        if not connection.billing_project or not connection.location or limits.max_bytes_billed is None:
            raise GraphError("invalid_limits", "BigQuery requires billing project, location, and byte budget.")
        self.connection = connection
        self.limits = limits
        self._client_instance: Any | None = None
        self._pending_jobs: set[str] = set()
        self._closed = False

    @property
    def _client(self) -> Any:
        """Create GoogleClient only when a BigQuery operation actually needs it."""
        if self._client_instance is None:
            credentials = os.environ.get(self.connection.credentials_env)
            if not credentials:
                raise GraphError("credentials_missing", "The configured Google credentials are unavailable.")
            from parrot.interfaces.google import GoogleClient

            self._client_instance = GoogleClient(
                credentials=credentials, scopes=["https://www.googleapis.com/auth/bigquery"]
            )
        return self._client_instance

    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Enumerate configured datasets through paginated raw BigQuery responses."""
        self._assert_open()
        target_refs = self._validate_targets(targets)
        failures: dict[str, str] = {}
        tables: list[TableNode] = []
        complete = set(self.connection.schemas)
        datasets = (
            self.connection.schemas
            if target_refs is None
            else tuple(sorted({target.schema_name for target in target_refs}))
        )
        discovered = await self._paginate(
            "datasets", "list", projectId=self.connection.database, maxResults=_CATALOG_PAGE_SIZE
        )
        visible = {item.get("datasetReference", {}).get("datasetId") for item in discovered if isinstance(item, dict)}
        for dataset in datasets:
            if target_refs is None and dataset not in visible:
                failures[f"dataset:{dataset}"] = "catalog_read_failed"
                complete.discard(dataset)
                continue
            entries = (
                [
                    {"tableReference": {"datasetId": target.schema_name, "tableId": target.table}}
                    for target in target_refs
                    if target.schema_name == dataset
                ]
                if target_refs is not None
                else await self._paginate(
                    "tables",
                    "list",
                    projectId=self.connection.database,
                    datasetId=dataset,
                    maxResults=_CATALOG_PAGE_SIZE,
                )
            )
            for entry in entries:
                reference_data = entry.get("tableReference", {})
                table_name = reference_data.get("tableId")
                if not isinstance(table_name, str):
                    continue
                if len(tables) >= self.limits.max_tables:
                    raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
                reference = TableRef(
                    connection_id=self.connection.connection_id,
                    driver="bigquery",
                    database=self.connection.database,
                    schema_name=dataset,
                    table=table_name,
                )
                try:
                    raw = await self._call(
                        "tables", "get", projectId=self.connection.database, datasetId=dataset, tableId=table_name
                    )
                    tables.append(self._bq_table(reference, raw))
                except Exception:
                    failures[encode_table_id(reference)] = "catalog_read_failed"
                    complete.discard(dataset)
        return CatalogScan(
            connection_id=self.connection.connection_id,
            generation=self.connection.generation,
            tables=tuple(tables),
            relations=(),
            enumerated_schemas=tuple(self.connection.schemas),
            complete_schemas=tuple(schema for schema in self.connection.schemas if schema in complete),
            failures=failures,
        )

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Dry-run, submit one named job, poll boundedly, and release only complete data."""
        self._assert_request(request, expected)
        self._assert_open()
        started = time.perf_counter()
        job_id = f"graph-{uuid.uuid4().hex}"
        body = self._job_body(request, job_id, dry_run=True)
        dry_run = await self._call("jobs", "insert", projectId=self.connection.billing_project, body=body)
        processed = int(dry_run.get("statistics", {}).get("query", {}).get("totalBytesProcessed", 0))
        if processed > self.limits.max_bytes_billed:
            raise GraphError("bytes_budget_exceeded", "The query exceeds the configured BigQuery byte budget.")
        body = self._job_body(request, job_id, dry_run=False)
        try:
            await self._call("jobs", "insert", projectId=self.connection.billing_project, body=body)
        except Exception:
            # A transport failure after submission is reconciled using this exact job id.
            try:
                await self._call(
                    "jobs",
                    "get",
                    projectId=self.connection.billing_project,
                    jobId=job_id,
                    location=self.connection.location,
                )
            except Exception as exc:
                self._pending_jobs.add(job_id)
                raise GraphError("submit_unconfirmed", "The submitted BigQuery job could not be reconciled.") from exc
        self._pending_jobs.add(job_id)
        status = await self._poll(job_id)
        if status is None:
            await self._cancel(job_id)
            return ExecutionResult(
                columns=(),
                rows=(),
                row_count=0,
                truncated=False,
                revision=expected.revision,
                generation=expected.generation,
                duration_ms=(time.perf_counter() - started) * 1000,
                job_id=job_id,
                remote_state="unknown",
            )
        errors = status.get("status", {}).get("errorResult")
        if errors:
            self._pending_jobs.discard(job_id)
            raise GraphError("query_failed", "The BigQuery job failed.")
        response = await self._call(
            "jobs",
            "getQueryResults",
            projectId=self.connection.billing_project,
            jobId=job_id,
            location=self.connection.location,
            maxResults=min(self.limits.max_rows + 1, _CATALOG_PAGE_SIZE),
        )
        columns = tuple(field.get("name", "") for field in response.get("schema", {}).get("fields", ()))
        rows: list[tuple[Any, ...]] = []
        released = 0
        truncated = False
        for row in response.get("rows", ()):
            values = tuple(field.get("v") for field in row.get("f", ()))
            size = _row_size(values)
            if len(rows) >= self.limits.max_rows or released + size > self.limits.max_result_bytes:
                truncated = True
                break
            rows.append(values)
            released += size
        self._pending_jobs.discard(job_id)
        return ExecutionResult(
            columns=columns,
            rows=tuple(rows),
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
        """Sample only explicit projected columns after exact host grants."""
        if not policy.enabled:
            return {}
        if self.connection.connection_id not in access.connection_ids:
            raise GraphError("access_denied", "The subject cannot access this connection.")
        groups: dict[TableRef, list[str]] = {}
        for column in policy.columns:
            table_id = encode_table_id(column.table)
            grant = access.table_grants.get(table_id, {}).get(encode_column_id(column))
            if grant is None or not grant.project or not grant.sample:
                raise GraphError("access_denied", "The subject cannot sample the requested columns.")
            groups.setdefault(column.table, []).append(column.path[0])
        output: dict[str, list[dict[str, Any]]] = {}
        for table, columns in groups.items():
            sql = f"SELECT {', '.join(f'`{column}`' for column in columns)} FROM `{table.database}.{table.schema_name}.{table.table}` LIMIT {min(policy.max_rows, self.limits.max_rows)}"
            execution = await self.execute(
                QueryRequest(
                    connection_id=self.connection.connection_id,
                    sql=sql,
                    revision=snapshot.revision,
                    generation=snapshot.generation,
                ),
                snapshot,
            )
            rows: list[dict[str, Any]] = []
            released = 0
            for row in execution.rows:
                value = dict(zip(execution.columns, row))
                size = len(json.dumps(value, default=str, ensure_ascii=False).encode("utf-8"))
                if released + size > policy.max_bytes:
                    break
                rows.append(value)
                released += size
            output[encode_table_id(table)] = rows
        return output

    async def close(self) -> None:
        """Best-effort cancel owned jobs, retaining unknown jobs for later reconciliation."""
        if self._closed:
            return
        for job_id in tuple(self._pending_jobs):
            await self._cancel(job_id)
        self._closed = True
        if self._client_instance is not None:
            await self._client_instance.close()

    async def _call(self, api_name: str, method_chain: str, **kwargs: Any) -> Any:
        return await self._client.execute_api_call("bigquery", api_name, method_chain, version="v2", **kwargs)

    async def _paginate(self, api_name: str, method_chain: str, **kwargs: Any) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        token: str | None = None
        collection = "datasets" if api_name == "datasets" else "tables"
        while True:
            response = await self._call(api_name, method_chain, **kwargs, pageToken=token)
            page = response.get(collection, ())
            if not isinstance(page, list):
                raise GraphError("catalog_protocol_error", "The BigQuery catalog response is malformed.")
            entries.extend(item for item in page if isinstance(item, dict))
            if len(entries) > self.limits.max_tables:
                raise GraphError("catalog_limit_exceeded", "The configured catalog table limit was exceeded.")
            token = response.get("nextPageToken")
            if not token:
                return entries

    def _bq_table(self, reference: TableRef, raw: Any) -> TableNode:
        fields = raw.get("schema", {}).get("fields", ())
        if not isinstance(fields, list) or len(fields) > self.limits.max_columns_per_table:
            raise GraphError("catalog_limit_exceeded", "The configured column limit was exceeded.")
        columns = tuple(
            ColumnFact(
                ref=ColumnRef(table=reference, path=(field["name"],)),
                data_type=str(field.get("type", "UNKNOWN")),
                nullable=field.get("mode", "NULLABLE") != "REQUIRED",
                ordinal=index + 1,
                comment=field.get("description"),
                default=None,
            )
            for index, field in enumerate(fields)
            if isinstance(field, dict) and isinstance(field.get("name"), str)
        )
        constraints = raw.get("tableConstraints", {})
        primary_names = constraints.get("primaryKey", {}).get("columns", ()) if isinstance(constraints, dict) else ()
        primary = tuple(ColumnRef(table=reference, path=(name,)) for name in primary_names if isinstance(name, str))
        return TableNode(
            ref=reference,
            node_id=encode_table_id(reference),
            object_kind=str(raw.get("type", "TABLE")),
            columns=columns,
            primary_keys=primary,
            unique_keys=(),
            facets={
                "columns": FacetStatus(state="verified"),
                "primary_keys": FacetStatus(state="verified"),
                "unique_keys": FacetStatus(state="unsupported", reason="bigquery_unique_constraints_unavailable"),
                "foreign_keys": FacetStatus(state="verified"),
            },
            structural_hash=_stable_hash([(column.ref.path, column.data_type, column.nullable) for column in columns]),
            comment=raw.get("description"),
            description="",
            category_ids=(),
            enrichment_state="pending",
        )

    def _job_body(self, request: QueryRequest, job_id: str, *, dry_run: bool) -> dict[str, Any]:
        parameters = []
        for parameter in request.parameters:
            type_name = {
                "string": "STRING",
                "int64": "INT64",
                "float64": "FLOAT64",
                "bool": "BOOL",
                "date": "DATE",
                "timestamp": "TIMESTAMP",
                "numeric": "NUMERIC",
            }[parameter.type]
            parameters.append(
                {
                    "name": parameter.name,
                    "parameterType": {"type": type_name},
                    "parameterValue": {"value": None if parameter.value is None else str(parameter.value)},
                }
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
                    "query": request.sql,
                    "useLegacySql": False,
                    "parameterMode": "NAMED",
                    "queryParameters": parameters,
                    "maximumBytesBilled": str(self.limits.max_bytes_billed),
                },
            },
        }

    async def _poll(self, job_id: str) -> dict[str, Any] | None:
        for _ in range(self.limits.timeout_seconds):
            status = await self._call(
                "jobs",
                "get",
                projectId=self.connection.billing_project,
                jobId=job_id,
                location=self.connection.location,
            )
            if status.get("status", {}).get("state") == "DONE":
                return status
            await asyncio.sleep(0)
        return None

    async def _cancel(self, job_id: str) -> None:
        try:
            response = await self._call(
                "jobs",
                "cancel",
                projectId=self.connection.billing_project,
                jobId=job_id,
                location=self.connection.location,
            )
            if response.get("jobReference", {}).get("jobId") == job_id:
                self._pending_jobs.discard(job_id)
        except Exception:
            # The remote state remains unknown and capacity stays held in _pending_jobs.
            return

    def _validate_targets(self, targets: tuple[TableRef, ...] | None) -> set[TableRef] | None:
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
                raise GraphError("invalid_target", "A target is outside this connection configuration.")
        return checked

    def _assert_open(self) -> None:
        if self._closed:
            raise GraphError("adapter_closed", "The adapter is closed.")

    def _assert_request(self, request: QueryRequest, expected: GraphSnapshot) -> None:
        if (
            request.connection_id != self.connection.connection_id
            or expected.connection_id != self.connection.connection_id
        ):
            raise GraphError("connection_mismatch", "The request and snapshot must use this connection.")
        if request.generation != expected.generation or request.revision != expected.revision:
            raise GraphError("stale_snapshot", "The request does not match the current graph snapshot.")
