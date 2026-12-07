"""Behavioral tests for bounded graph database adapters."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator

import googleapiclient
import pytest
from aiogoogle.resource import GoogleAPI
from asyncpg import exceptions as pg_errors

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
    ColumnGrant,
    ColumnRef,
    ConnectionSpec,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryRequest,
    SamplePolicy,
    TableRef,
    encode_column_id,
    encode_table_id,
)

_DISCOVERY = Path(googleapiclient.__file__).parent / "discovery_cache" / "documents" / "bigquery.v2.json"


def _limits(**overrides: Any) -> GraphLimits:
    """Create compact host-owned limits for adapter tests."""
    values: dict[str, Any] = {
        "max_tables": 40,
        "max_columns_per_table": 10,
        "max_candidates_per_table": 10,
        "max_context_tables": 10,
        "max_hops": 3,
        "max_context_chars": 1000,
        "max_rows": 2,
        "max_result_bytes": 100,
        "timeout_seconds": 2,
        "max_concurrency": 1,
        "max_llm_calls": 1,
        "max_llm_output_tokens": 10,
        "max_bytes_billed": 50,
    }
    values.update(overrides)
    return GraphLimits(**values)


def _pg_spec() -> ConnectionSpec:
    return ConnectionSpec(
        connection_id="pg",
        driver="pg",
        database="db",
        schemas=("public", "other"),
        credentials_env="TEST_PG_DSN",
        generation=1,
    )


def _bq_spec(schemas: tuple[str, ...] = ("d1",)) -> ConnectionSpec:
    return ConnectionSpec(
        connection_id="bq",
        driver="bigquery",
        database="project",
        schemas=schemas,
        credentials_env="TEST_BQ_CREDS",
        generation=1,
        billing_project="billing",
        location="EU",
    )


def _snapshot(connection: ConnectionSpec, scan: CatalogScan | None = None) -> GraphSnapshot:
    """Return a snapshot built from scanned facts, or an empty one."""
    return GraphSnapshot(
        connection_id=connection.connection_id,
        generation=connection.generation,
        revision=1,
        tables=scan.tables if scan else (),
        relations=scan.relations if scan else (),
        categories=(),
        communities=(),
        taxonomy_version="test",
        enrichment_digest="test",
        failed_objects={},
    )


class _Context:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *args: Any) -> None:
        return None


class _Cursor:
    """Asyncpg-shaped cursor double that records each requested page size."""

    def __init__(self, connection: "_PgConnection", records: list[dict[str, Any]]) -> None:
        self.connection = connection
        self.records = records

    async def fetch(self, count: int) -> list[dict[str, Any]]:
        self.connection.pages.append(count)
        page, self.records = self.records[:count], self.records[count:]
        return page


class _Statement:
    """Prepared-statement double returning the connection's configured rows."""

    def __init__(self, connection: "_PgConnection") -> None:
        self.connection = connection

    def get_attributes(self) -> tuple[Any, ...]:
        return (SimpleNamespace(name="number"),)

    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        """Record the bound values and return an awaitable cursor, as asyncpg does inside a transaction."""
        self.connection.calls.append(("cursor", args))
        if self.connection.drift_on_read:
            self.connection.data_type = "text"
        records = [{"number": number} for number in self.connection.numbers]

        async def _open() -> _Cursor:
            return _Cursor(self.connection, records)

        return _open()


class _PgConnection:
    """Asyncpg-shaped catalog and execution double."""

    def __init__(self, tables: tuple[tuple[str, str, str], ...]) -> None:
        self.tables = {(schema, name): kind for schema, name, kind in tables}
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.data_type = "integer"
        self.drift_on_read = False
        self.deny_primary = False
        self.comment: str | None = None
        self.column_comment: str | None = None
        self.pages: list[int] = []
        self.numbers: list[Any] = [1, 2, 3]

    def transaction(self, **kwargs: Any) -> _Context:
        self.calls.append(("transaction", (kwargs,)))
        return _Context()

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append((sql, args))

    async def fetchval(self, sql: str) -> str:
        return "db"

    def _row(self, schema: str, name: str) -> dict[str, Any]:
        return {
            "schema_name": schema,
            "table_name": name,
            "object_kind": self.tables[(schema, name)],
            "comment": self.comment,
            "oid": "1",
            "relfilenode": "2",
        }

    async def fetchrow(self, sql: str, schema: str, name: str) -> dict[str, Any] | None:
        return self._row(schema, name) if (schema, name) in self.tables else None

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if "(n.nspname, c.relname) >" in sql:
            schemas, after_schema, after_table, limit = args
            keys = sorted(k for k in self.tables if k[0] in schemas and k > (after_schema, after_table))
            return [self._row(*key) for key in keys[:limit]]
        if "format_type" in sql:
            return [
                {
                    "column_name": name,
                    "data_type": self.data_type,
                    "is_nullable": "NO",
                    "ordinal_position": index,
                    "column_comment": self.column_comment,
                }
                for index, name in enumerate(("a", "b"), start=1)
            ]
        if "con.contype = 'p'" in sql:
            if self.deny_primary and args[1] == "t000":
                raise PermissionError("denied")
            return [{"column_name": "a"}, {"column_name": "b"}]
        if "referencing_columns" in sql:
            if args[1] != "t001":
                return []
            return [
                {
                    "constraint_name": "fk",
                    "referencing_columns": ["b", "a"],
                    "referenced_schema": "other",
                    "referenced_table": "parent",
                    "referenced_columns": ["a", "b"],
                }
            ]
        if "convalidated" in sql:
            return [{"constraint_name": "fk", "validated": False}]
        return []

    async def prepare(self, sql: str) -> _Statement:
        self.calls.append(("prepare", (sql,)))
        return _Statement(self)


class _PgToolkit:
    """Keep the real catalog query builders but replace the connection boundary."""

    def __init__(self, real: Any, connection: _PgConnection) -> None:
        self.real = real
        self.connection = connection
        self.started = 0
        self.stopped = 0
        self.acquired = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)

    async def start(self) -> None:
        self.started += 1

    async def stop(self) -> None:
        self.stopped += 1

    @asynccontextmanager
    async def _acquire_asyncdb_connection(self) -> AsyncIterator[_PgConnection]:
        self.acquired += 1
        yield self.connection


def _pg(monkeypatch: pytest.MonkeyPatch, tables: tuple[tuple[str, str, str], ...]) -> tuple[Any, Any, Any]:
    monkeypatch.setenv("TEST_PG_DSN", "postgresql://test")
    adapter = PgGraphAdapter(_pg_spec(), _limits())
    raw = _PgConnection(tables)
    toolkit = _PgToolkit(adapter._toolkit, raw)
    adapter._toolkit = toolkit
    return adapter, raw, toolkit


class _Http404(Exception):
    res = SimpleNamespace(status_code=404)


class _BigQueryClient:
    """Raw BigQuery protocol double using the discovery document's response shapes."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.closed = 0
        self.etag = "e1"
        self.state = "DONE"
        self.cancel_state = "DONE"
        self.polled = asyncio.Event()
        self.pages = [{"rows": [{"f": [{"v": "42"}]}]}]
        self.description: str | None = None

    async def execute_api_call(
        self, service: str, resource: str, method: str, version: str | None = None, **kwargs: Any
    ) -> Any:
        assert (service, version) == ("bigquery", "v2")
        # Every request must be constructible against the real discovery document.
        api = GoogleAPI(json.loads(_DISCOVERY.read_text()))
        request = getattr(getattr(api, resource), method)(validate=True, **kwargs)
        if "json" in kwargs:
            assert request.json == kwargs["json"]
            assert "query=" not in request.url
        self.calls.append((resource, method, kwargs))
        if (resource, method) == ("tables", "list"):
            if kwargs["datasetId"] == "empty":
                return {"kind": "bigquery#tableList", "totalItems": 0}
            if "pageToken" not in kwargs:
                return {"tables": [{"tableReference": {"tableId": "one"}}], "nextPageToken": "next"}
            return {"tables": [{"tableReference": {"tableId": "two"}}]}
        if (resource, method) == ("tables", "get"):
            foreign = [
                {
                    "referencedTable": {"projectId": "project", "datasetId": "d1", "tableId": "one"},
                    "columnReferences": [{"referencingColumn": "id", "referencedColumn": "id"}],
                }
            ]
            constraints: dict[str, Any] = {"primaryKey": {"columns": ["id"]}}
            if kwargs["tableId"] == "two":
                constraints["foreignKeys"] = foreign
            return {
                "type": "TABLE",
                "etag": self.etag,
                "schema": {
                    "fields": [
                        {"name": "id", "type": "INT64", "mode": "REQUIRED"},
                        {"name": "profile", "type": "RECORD", "fields": [{"name": "public", "type": "STRING"}]},
                    ]
                },
                "tableConstraints": constraints,
                **({"description": self.description} if self.description is not None else {}),
            }
        if method == "insert":
            body = kwargs["json"]
            if body["configuration"]["dryRun"]:
                return {"statistics": {"query": {"totalBytesProcessed": "4"}}}
            return {"jobReference": body["jobReference"]}
        if method == "get":
            self.polled.set()
            return {"status": {"state": self.state}}
        if method == "getQueryResults":
            index = int(kwargs.get("pageToken", "0"))
            page = {"jobComplete": True, "schema": {"fields": [{"name": "answer"}]}, **self.pages[index]}
            if index + 1 < len(self.pages):
                page["pageToken"] = str(index + 1)
            return page
        if method == "cancel":
            return {"kind": "bigquery#jobCancelResponse", "job": {"status": {"state": self.cancel_state}}}
        raise AssertionError((resource, method, kwargs))

    async def close(self) -> None:
        self.closed += 1


def _bq(client: _BigQueryClient, schemas: tuple[str, ...] = ("d1",), **limits: Any) -> BigQueryGraphAdapter:
    adapter = BigQueryGraphAdapter(_bq_spec(schemas), _limits(**limits))
    adapter._client_instance = client
    return adapter


def _bq_request(sql: str = "SELECT id AS answer FROM d1.one WHERE id = :answer") -> QueryRequest:
    return QueryRequest(
        connection_id="bq",
        sql=sql,
        parameters=({"name": "answer", "type": "int64", "value": 42},),
        revision=1,
        generation=1,
    )


async def _code(awaitable: Any) -> str:
    with pytest.raises(GraphError) as caught:
        await awaitable
    return caught.value.code


@pytest.mark.asyncio
async def test_complete_catalog_and_facets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keyset pages, composite keys, failed facets, targets and caps stay distinct."""
    tables = tuple(("public", f"t{index:03d}", "BASE TABLE") for index in range(25)) + (
        ("other", "parent", "BASE TABLE"),
        ("other", "report", "VIEW"),
    )
    adapter, raw, _toolkit = _pg(monkeypatch, tables)
    raw.deny_primary = True
    scan = await adapter.scan()

    assert len(scan.tables) == 27
    assert scan.complete_schemas == ("other",)
    failed = next(table for table in scan.tables if table.ref.table == "t000")
    assert failed.facets["primary_keys"].state == "failed"
    relation = scan.relations[0]
    assert [(left.path[0], right.path[0]) for left, right in relation.column_pairs] == [("b", "a"), ("a", "b")]
    assert relation.enforced is False and relation.cardinality == "one-to-one"

    missing = TableRef(connection_id="pg", driver="pg", database="db", schema_name="public", table="nope")
    targeted = await adapter.scan((missing, scan.tables[0].ref))
    assert targeted.complete_schemas == ()
    assert targeted.failures[encode_table_id(missing)] == "object_not_found"
    assert [table.object_kind for table in targeted.tables] == ["BASE TABLE"]

    capped, _raw, _ = _pg(monkeypatch, tables)
    capped.limits = _limits(max_columns_per_table=1)
    assert await _code(capped.scan()) == "catalog_limit_exceeded"

    client = _BigQueryClient()
    bq = await _bq(client, ("d1", "empty")).scan()
    assert [table.ref.table for table in bq.tables] == ["one", "two"]
    assert bq.complete_schemas == ("d1", "empty")
    assert len(bq.relations) == 1 and bq.relations[0].enforced is False
    assert ("profile", "public") in {column.ref.path for column in bq.tables[0].columns}
    assert (await _bq(client).scan((bq.tables[0].ref,))).complete_schemas == ()


@pytest.mark.asyncio
async def test_targeted_scans_keep_keys_to_unscanned_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    """A targeted scan records keys whose target is configured but not scanned in this pass."""
    adapter, _raw, _toolkit = _pg(monkeypatch, (("public", "t001", "BASE TABLE"), ("other", "parent", "BASE TABLE")))
    source = TableRef(connection_id="pg", driver="pg", database="db", schema_name="public", table="t001")
    scan = await adapter.scan((source,))

    assert [table.ref.table for table in scan.tables] == ["t001"]
    assert [(item.source.table, item.target.schema_name, item.target.table) for item in scan.relations] == [
        ("t001", "other", "parent")
    ]

    two = TableRef(connection_id="bq", driver="bigquery", database="project", schema_name="d1", table="two")
    bq = await _bq(_BigQueryClient()).scan((two,))
    assert [table.ref.table for table in bq.tables] == ["two"]
    assert [(item.source.table, item.target.table) for item in bq.relations] == [("two", "one")]


@pytest.mark.asyncio
async def test_comments_change_the_structural_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Table and column comments are part of the structural hash on both engines."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t001", "BASE TABLE"),))
    target = (TableRef(connection_id="pg", driver="pg", database="db", schema_name="public", table="t001"),)
    plain = (await adapter.scan(target)).tables[0].structural_hash
    raw.comment = "Orders placed by customers."
    table_comment = (await adapter.scan(target)).tables[0].structural_hash
    raw.column_comment = "Order key."
    column_comment = (await adapter.scan(target)).tables[0].structural_hash
    assert len({plain, table_comment, column_comment}) == 3

    client = _BigQueryClient()
    one = (TableRef(connection_id="bq", driver="bigquery", database="project", schema_name="d1", table="one"),)
    before = (await _bq(client).scan(one)).tables[0].structural_hash
    client.description = "Customer master."
    assert (await _bq(client).scan(one)).tables[0].structural_hash != before


@pytest.mark.asyncio
async def test_pg_same_session_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Locks, timeouts, both freshness checks and the cursor share one bounded session."""
    adapter, raw, toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"), ("public", "v", "VIEW")))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    raw.calls.clear()
    toolkit.acquired = 0

    def request(sql: str, **overrides: Any) -> QueryRequest:
        values: dict[str, Any] = {
            "connection_id": "pg",
            "sql": sql,
            "parameters": ({"name": "value", "type": "int64", "value": 9},),
            "revision": 1,
            "generation": 1,
        }
        values.update(overrides)
        return QueryRequest(**values)

    sql = "SELECT a::text FROM public.t /* :zz */ WHERE a = :value -- it's :c"
    result = await adapter.execute(request(sql), snapshot)

    assert result.rows == ((1,), (2,)) and result.truncated is True and result.columns == ("number",)
    assert toolkit.acquired == 1
    assert raw.calls[0] == ("transaction", ({"isolation": "read_committed", "readonly": True},))
    statements = [call[0] for call in raw.calls]
    assert any("'statement_timeout', $1" in item for item in statements)
    assert any("'lock_timeout', $1" in item for item in statements)
    assert 'LOCK TABLE "public"."t" IN ACCESS SHARE MODE' in statements
    prepared = next(call[1][0] for call in raw.calls if call[0] == "prepare")
    assert "$1" in prepared and ":value" not in prepared
    assert ("cursor", (9,)) in raw.calls

    assert await _code(adapter.execute(request("SELECT :value FROM public.v"), snapshot)) == "unsupported_source"
    assert await _code(adapter.execute(request("SELECT :value FROM pg_authid"), snapshot)) == "unsupported_source"
    assert await _code(adapter.execute(request("SELECT 1 FROM public.t"), snapshot)) == "invalid_parameter"
    assert await _code(adapter.execute(request(sql, generation=2), snapshot)) == "stale_context"

    folded = await adapter.execute(request("SELECT a FROM PUBLIC.T WHERE a = :value"), snapshot)
    assert folded.row_count == 2
    shadow = 'WITH "PG_USER" AS (SELECT :value) SELECT * FROM PG_USER'
    assert await _code(adapter.execute(request(shadow), snapshot)) == "unsupported_source"

    raw.drift_on_read = True
    assert await _code(adapter.execute(request(sql), snapshot)) == "schema_changed"
    raw.drift_on_read = False
    assert await _code(adapter.execute(request(sql), snapshot)) == "schema_changed"
    del raw.tables[("public", "t")]
    assert await _code(adapter.execute(request(sql), snapshot)) == "schema_changed"


class _DeniedPgConnection(_PgConnection):
    """Connection double whose role lacks SELECT on every table it is asked to lock."""

    async def execute(self, sql: str, *args: Any) -> None:
        await super().execute(sql, *args)
        if sql.startswith("LOCK TABLE"):
            raise pg_errors.InsufficientPrivilegeError("permission denied for table t")


@pytest.mark.asyncio
async def test_pg_busy_session_rejects_and_grant_denial_maps(monkeypatch: pytest.MonkeyPatch) -> None:
    """A busy session rejects at once without opening a statement; a privilege error maps to access_denied."""
    adapter, raw, toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"),))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    query = QueryRequest(connection_id="pg", sql="SELECT a FROM public.t", revision=1, generation=1)
    raw.calls.clear()

    async with adapter._lock:
        assert await _code(adapter.execute(query, snapshot)) == "capacity_exceeded"
    assert raw.calls == []
    assert (await adapter.execute(query, snapshot)).rows == ((1,), (2,))

    toolkit.connection = _DeniedPgConnection((("public", "t", "BASE TABLE"),))
    assert await _code(adapter.execute(query, snapshot)) == "access_denied"
    assert not any(call[0] == "prepare" for call in toolkit.connection.calls)


@pytest.mark.asyncio
async def test_pg_pages_follow_the_byte_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first page holds one row; later pages never outgrow the remaining row and byte budget."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"),))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    query = QueryRequest(connection_id="pg", sql="SELECT a FROM public.t", revision=1, generation=1)

    # Every row "[1nn]" is 5 bytes. After the first row 35 bytes are left: room for 7 rows plus one probe row,
    # so the second page asks for 8, releases 7 and withholds the probe — 8 rows fill the 40-byte budget exactly.
    adapter.limits = _limits(max_rows=50, max_result_bytes=40)
    raw.numbers = list(range(100, 130))
    result = await adapter.execute(query, snapshot)
    assert raw.pages == [1, 8]
    assert result.rows == tuple((number,) for number in range(100, 108)) and result.truncated is True

    # A short result: the prefetch constant caps the second page and nothing is withheld.
    adapter.limits = _limits(max_rows=50, max_result_bytes=1000)
    raw.numbers, raw.pages = [1, 2, 3], []
    result = await adapter.execute(query, snapshot)
    assert raw.pages == [1, 10]
    assert result.rows == ((1,), (2,), (3,)) and result.truncated is False

    # Exactly max_rows rows exist: the extra probe row finds nothing, so the result is not truncated.
    adapter.limits = _limits(max_rows=2, max_result_bytes=1000)
    raw.numbers, raw.pages = [1, 2], []
    result = await adapter.execute(query, snapshot)
    assert raw.pages == [1, 2]
    assert result.rows == ((1,), (2,)) and result.truncated is False


@pytest.mark.asyncio
async def test_bigquery_job_contract() -> None:
    """The real request shape carries named parameters, budgets, pages and freshness."""
    client = _BigQueryClient()
    client.pages = [{"rows": [{"f": [{"v": "1"}]}]}, {"rows": [{"f": [{"v": "2"}]}], "totalRows": "1000"}]
    adapter = _bq(client)
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    client.calls.clear()

    result = await adapter.execute(_bq_request(), snapshot)

    assert result.rows == (("1",), ("2",)) and result.truncated is True
    inserts = [kwargs["json"] for _resource, method, kwargs in client.calls if method == "insert"]
    query = inserts[1]["configuration"]["query"]
    assert "@answer" in query["query"] and "`project`" in query["query"]
    assert inserts[1]["jobReference"]["location"] == "EU"
    assert query["maximumBytesBilled"] == "50" and query["parameterMode"] == "NAMED"
    assert query["queryParameters"] == [
        {"name": "answer", "parameterType": {"type": "INT64"}, "parameterValue": {"value": "42"}}
    ]
    order = [method for resource, method, _ in client.calls if resource == "tables" or method == "insert"]
    assert order == ["get", "insert", "get", "insert", "get"]

    client.etag = "e2"
    original = client.execute_api_call

    async def drift(service: str, resource: str, method: str, **kwargs: Any) -> Any:
        response = await original(service, resource, method, **kwargs)
        if method == "getQueryResults":
            client.etag = "e3"
        return response

    client.execute_api_call = drift  # type: ignore[method-assign]
    assert await _code(adapter.execute(_bq_request(), snapshot)) == "schema_changed"


@pytest.mark.asyncio
async def test_disabled_sampling_and_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sampling is scoped and disabled by default; unknown cancellation holds capacity."""
    pg, raw, toolkit = _pg(monkeypatch, ())
    assert await pg.sample(_snapshot(pg.connection), SamplePolicy(max_rows=1, max_bytes=10), None) == {}  # type: ignore[arg-type]
    assert toolkit.started == 0
    await pg.close()
    await pg.close()
    assert toolkit.stopped == 1

    client = _BigQueryClient()
    adapter = _bq(client, timeout_seconds=1)
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    nested = ColumnRef(table=snapshot.tables[0].ref, path=("profile", "public"))
    access = GraphAccess(
        subject_id="s",
        policy_revision="p",
        connection_ids=frozenset({"bq"}),
        table_grants={snapshot.tables[0].node_id: {encode_column_id(nested): ColumnGrant(project=True, sample=True)}},
        allowed_functions=frozenset(),
    )
    policy = SamplePolicy(enabled=True, columns=(nested,), max_rows=1, max_bytes=100)
    assert await _code(adapter.sample(snapshot, policy, access)) == "unsupported_source"

    client.state = "RUNNING"
    client.cancel_state = "RUNNING"
    assert await _code(adapter.execute(_bq_request(), snapshot)) == "cancel_unconfirmed"
    assert len(adapter._pending_jobs) == 1
    assert await _code(adapter.execute(_bq_request(), snapshot)) == "capacity_exceeded"
    assert await _code(adapter.close()) == "cancel_unconfirmed"
    assert client.closed == 0
    client.state = "DONE"
    await adapter.close()
    await adapter.close()
    assert client.closed == 1 and not adapter._pending_jobs

    running = _BigQueryClient()
    other = _bq(running)
    fresh = _snapshot(other.connection, await other.scan())
    running.state = "RUNNING"
    task = asyncio.create_task(other.execute(_bq_request(), fresh))
    await asyncio.wait_for(running.polled.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert any(method == "cancel" for _, method, _ in running.calls)
    assert not other._pending_jobs


async def test_pg_scan_and_execution_share_search_path_and_deny_alias_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catalog text is read under the verification search_path; alias column lists are refused."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"),))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    sql, args = raw.calls[0]
    assert "set_config('search_path'" in sql and args == ("pg_catalog",)

    raw.calls.clear()
    request = QueryRequest(connection_id="pg", sql="SELECT x.a FROM public.t AS x(b, a)", revision=1, generation=1)
    assert await _code(adapter.execute(request, snapshot)) == "unsupported_sql"
    assert raw.calls == []


async def test_adapter_denies_table_sample_and_time_travel(monkeypatch: pytest.MonkeyPatch) -> None:
    """The adapter refuses sampling and time travel on its own, before any session."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"),))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    raw.calls.clear()
    for sql in (
        "SELECT a FROM public.t TABLESAMPLE SYSTEM (10)",
        "SELECT a FROM public.t FOR SYSTEM_TIME AS OF '2024-01-01'",
    ):
        request = QueryRequest(connection_id="pg", sql=sql, revision=1, generation=1)
        assert await _code(adapter.execute(request, snapshot)) == "unsupported_sql"
    assert raw.calls == []
