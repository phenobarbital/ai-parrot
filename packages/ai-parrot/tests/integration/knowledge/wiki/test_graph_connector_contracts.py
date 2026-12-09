"""Opt-in connector contracts for the graph database adapters.

Live PostgreSQL verification requires GRAPH_DATABASE_TEST_PG_DSN with CREATEDB
privileges and GRAPH_DATABASE_REQUIRE_PG=1. The public_scratch fixture creates
and drops its own unique ``graph_sp_`` database; use a designated test
PostgreSQL service, never a shared or production one.

Run from the repository (or feature worktree) root with the worktree sources on
the path, exporting the DSN without echoing it::

    export GRAPH_DATABASE_REQUIRE_PG=1
    export GRAPH_DATABASE_TEST_PG_DSN=...   # designated test server
    PYTHONPATH=packages/ai-parrot/src pytest \\
        packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py::test_postgres_search_path_pin_qualifies_public_types_and_defaults \\
        -vv -rs --junitxml=artifacts/logs/FEAT-1000/postgres-search-path.xml \\
        2>&1 | tee artifacts/logs/FEAT-1000/postgres-search-path.log

The run counts as evidence only when it reports one passed and zero skipped;
a skip (no DSN, opt-in off) is not a pass. Retain the sanitized log and JUnit
under ``artifacts/logs/FEAT-1000/``.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any, AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import (
    ConnectionSpec,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryRequest,
)


def _limits() -> GraphLimits:
    """Provide explicit, small budgets for connector contract tests."""
    return GraphLimits(
        max_tables=20,
        max_columns_per_table=20,
        max_candidates_per_table=10,
        max_context_tables=10,
        max_hops=3,
        max_context_chars=1000,
        max_rows=2,
        max_result_bytes=1024,
        timeout_seconds=5,
        max_concurrency=1,
        max_llm_calls=1,
        max_llm_output_tokens=10,
        max_bytes_billed=1024,
    )


def _snapshot(connection: ConnectionSpec, tables: tuple = (), relations: tuple = ()) -> GraphSnapshot:
    """Build a snapshot for execution against the scanned facts."""
    return GraphSnapshot(
        connection_id=connection.connection_id,
        generation=connection.generation,
        revision=1,
        tables=tables,
        relations=relations,
        categories=(),
        communities=(),
        taxonomy_version="test",
        enrichment_digest="test",
        failed_objects={},
    )


@pytest_asyncio.fixture
async def disposable(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Any, str, ConnectionSpec]]:
    """Create a test-owned schema (and a read-only role when permitted), then drop both."""
    dsn = os.environ.get("GRAPH_DATABASE_TEST_PG_DSN")
    if not dsn:
        if os.environ.get("GRAPH_DATABASE_REQUIRE_PG"):
            pytest.fail("GRAPH_DATABASE_REQUIRE_PG is set but GRAPH_DATABASE_TEST_PG_DSN is missing.")
        pytest.skip("GRAPH_DATABASE_TEST_PG_DSN is required for the disposable PostgreSQL contract target")
    admin = await asyncpg.connect(dsn)
    suffix = uuid.uuid4().hex[:12]
    schema, role = f"graph_t_{suffix}", f"graph_r_{suffix}"
    role_created = False
    try:
        await admin.execute(f"CREATE SCHEMA {schema}")
        await admin.execute(f"CREATE TABLE {schema}.parent (id integer PRIMARY KEY)")
        await admin.execute(
            f"CREATE TABLE {schema}.child (id bigint PRIMARY KEY, parent_id integer REFERENCES {schema}.parent(id))"
        )
        await admin.execute(f"CREATE VIEW {schema}.report AS SELECT id FROM {schema}.parent")
        await admin.execute(f"INSERT INTO {schema}.parent VALUES (1), (2), (3)")
        query_dsn = dsn
        parts = urlsplit(dsn)
        try:
            await admin.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{suffix}'")
            role_created = True
            await admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
            await admin.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {role}")
            if parts.hostname:
                netloc = f"{role}:{suffix}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
                query_dsn = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
        except asyncpg.InsufficientPrivilegeError:
            pass
        monkeypatch.setenv("GRAPH_TEST_QUERY_DSN", query_dsn)
        connection = ConnectionSpec(
            connection_id="graph-test-pg",
            driver="pg",
            database=await admin.fetchval("SELECT current_database()"),
            schemas=(schema,),
            credentials_env="GRAPH_TEST_QUERY_DSN",
            generation=1,
        )
        yield admin, schema, connection
    finally:
        await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        if role_created:
            await admin.execute(f"DROP OWNED BY {role}")
            await admin.execute(f"DROP ROLE {role}")
        await admin.close()


@pytest.mark.asyncio
async def test_postgres_real_catalog_and_readonly_execution(disposable: tuple[Any, str, ConnectionSpec]) -> None:
    """Scan and query a disposable schema through the production boundary."""
    _admin, schema, connection = disposable
    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        assert {table.ref.table: table.object_kind for table in scan.tables} == {
            "child": "BASE TABLE",
            "parent": "BASE TABLE",
            "report": "VIEW",
        }
        assert len(scan.relations) == 1 and scan.relations[0].enforced is True
        result = await adapter.execute(
            QueryRequest(
                connection_id=connection.connection_id,
                sql=f"SELECT id FROM {schema}.parent WHERE id >= :low ORDER BY id",
                parameters=({"name": "low", "type": "int64", "value": 1},),
                revision=1,
                generation=1,
            ),
            _snapshot(connection, scan.tables, scan.relations),
        )
        assert result.rows == ((1,), (2,)) and result.truncated is True and result.columns == ("id",)
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_postgres_drift_interleavings(disposable: tuple[Any, str, ConnectionSpec]) -> None:
    """DDL committed after the scan discards the execution."""
    admin, schema, connection = disposable
    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        snapshot = _snapshot(connection, scan.tables, scan.relations)
        request = QueryRequest(
            connection_id=connection.connection_id, sql=f"SELECT id FROM {schema}.parent", revision=1, generation=1
        )
        await admin.execute(f"ALTER TABLE {schema}.parent ADD COLUMN note text")
        with pytest.raises(GraphError) as caught:
            await adapter.execute(request, snapshot)
        assert caught.value.code == "schema_changed"
        await admin.execute(f"DROP TABLE {schema}.parent CASCADE")
        with pytest.raises(GraphError) as caught:
            await adapter.execute(request, snapshot)
        assert caught.value.code == "schema_changed"
    finally:
        await adapter.close()


async def _roles(admin: Any) -> tuple[str, str]:
    """Return the admin role and the role behind ``GRAPH_TEST_QUERY_DSN`` (equal when no role could be created)."""
    query = await asyncpg.connect(os.environ["GRAPH_TEST_QUERY_DSN"])
    try:
        return await admin.fetchval("SELECT current_user"), await query.fetchval("SELECT current_user")
    finally:
        await query.close()


@pytest.mark.asyncio
async def test_postgres_lock_wait_and_saturation(disposable: tuple[Any, str, ConnectionSpec]) -> None:
    """A lock wait ends in execution_timeout, a request arriving meanwhile is rejected, and the session recovers."""
    admin, schema, connection = disposable
    adapter = PgGraphAdapter(connection, _limits().model_copy(update={"timeout_seconds": 1}))
    blocker = admin.transaction()
    blocking = False
    waiting: asyncio.Task[Any] | None = None
    try:
        scan = await adapter.scan()
        snapshot = _snapshot(connection, scan.tables, scan.relations)
        request = QueryRequest(
            connection_id=connection.connection_id,
            sql=f"SELECT id FROM {schema}.parent ORDER BY id",
            revision=1,
            generation=1,
        )
        await blocker.start()
        blocking = True
        await admin.execute(f"LOCK TABLE {schema}.parent IN ACCESS EXCLUSIVE MODE")

        waiting = asyncio.create_task(adapter.execute(request, snapshot))
        for _ in range(200):
            if adapter._lock.locked():
                break
            await asyncio.sleep(0.01)
        assert adapter._lock.locked()
        with pytest.raises(GraphError) as busy:
            await adapter.execute(request, snapshot)
        assert busy.value.code == "capacity_exceeded"
        with pytest.raises(GraphError) as waited:
            await waiting
        assert waited.value.code == "execution_timeout"

        await blocker.rollback()
        blocking = False
        assert (await adapter.execute(request, snapshot)).rows == ((1,), (2,))
    finally:
        if blocking:
            await blocker.rollback()
        if waiting is not None and not waiting.done():
            waiting.cancel()
        if waiting is not None:
            await asyncio.gather(waiting, return_exceptions=True)
        await adapter.close()


@pytest.mark.asyncio
async def test_postgres_revoked_grant_maps_to_access_denied(disposable: tuple[Any, str, ConnectionSpec]) -> None:
    """A table whose SELECT grant was revoked after the scan fails with access_denied, not query_failed."""
    admin, schema, connection = disposable
    admin_role, query_role = await _roles(admin)
    if query_role == admin_role:
        pytest.skip("The disposable target could not create a separate query role.")
    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        snapshot = _snapshot(connection, scan.tables, scan.relations)
        await admin.execute(f"REVOKE SELECT ON {schema}.parent FROM {query_role}")
        with pytest.raises(GraphError) as denied:
            await adapter.execute(
                QueryRequest(
                    connection_id=connection.connection_id,
                    sql=f"SELECT id FROM {schema}.parent",
                    revision=1,
                    generation=1,
                ),
                snapshot,
            )
        assert denied.value.code == "access_denied"
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_postgres_byte_cap_truncates(disposable: tuple[Any, str, ConnectionSpec]) -> None:
    """Rows that would cross max_result_bytes are withheld and the result is marked truncated."""
    admin, schema, connection = disposable
    await admin.execute(f"CREATE TABLE {schema}.blob (id integer PRIMARY KEY, payload text)")
    await admin.execute(f"INSERT INTO {schema}.blob SELECT n, repeat('x', 600) FROM generate_series(1, 3) AS n")
    admin_role, query_role = await _roles(admin)
    if query_role != admin_role:
        await admin.execute(f"GRANT SELECT ON {schema}.blob TO {query_role}")
    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        result = await adapter.execute(
            QueryRequest(
                connection_id=connection.connection_id,
                sql=f"SELECT id, payload FROM {schema}.blob ORDER BY id",
                revision=1,
                generation=1,
            ),
            _snapshot(connection, scan.tables, scan.relations),
        )
        # Each row is ~606 JSON bytes against a 1024-byte budget: the second row is withheld before max_rows (2).
        assert [row[0] for row in result.rows] == [1] and result.truncated is True
    finally:
        await adapter.close()


class _UncertainBigQueryClient:
    """Protocol double that makes job submission uncertain but reconcilable."""

    def __init__(self) -> None:
        self.insert_calls = 0
        self.job_id = ""

    async def execute_api_call(
        self, service: str, resource: str, method: str, version: str | None = None, **kwargs: Any
    ) -> Any:
        assert (service, resource, version) == ("bigquery", "jobs", "v2")
        if method == "insert":
            body = kwargs["json"]
            self.job_id = body["jobReference"]["jobId"]
            self.insert_calls += 1
            if body["configuration"]["dryRun"]:
                return {"statistics": {"query": {"totalBytesProcessed": "1"}}}
            raise OSError("simulated uncertain transport")
        if method == "get":
            return {"status": {"state": "DONE"}}
        if method == "getQueryResults":
            return {"jobComplete": True, "schema": {"fields": []}, "totalRows": "0"}
        raise AssertionError((resource, method, kwargs))

    async def close(self) -> None:
        """Match the GoogleClient close contract."""


@pytest.mark.asyncio
async def test_bigquery_paginated_transport_and_cancel() -> None:
    """An uncertain insert is reconciled using one stable job id, never a duplicate submit."""
    connection = ConnectionSpec(
        connection_id="bq",
        driver="bigquery",
        database="project",
        schemas=("dataset",),
        credentials_env="GRAPH_DATABASE_TEST_BQ_CREDS",
        generation=1,
        billing_project="billing",
        location="EU",
    )
    adapter = BigQueryGraphAdapter(connection, _limits())
    client = _UncertainBigQueryClient()
    adapter._client_instance = client
    result = await adapter.execute(
        QueryRequest(connection_id="bq", sql="SELECT 1", revision=1, generation=1), _snapshot(connection)
    )
    assert result.remote_state == "complete"
    assert result.job_id == client.job_id
    assert client.insert_calls == 2
    await adapter.close()


@pytest_asyncio.fixture
async def public_scratch(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Any, ConnectionSpec]]:
    """Create a scratch database whose user type and serial live in public, on the default search_path."""
    dsn = os.environ.get("GRAPH_DATABASE_TEST_PG_DSN")
    required = bool(os.environ.get("GRAPH_DATABASE_REQUIRE_PG"))
    if not dsn:
        if required:
            pytest.fail("GRAPH_DATABASE_REQUIRE_PG is set but GRAPH_DATABASE_TEST_PG_DSN is missing.")
        pytest.skip("GRAPH_DATABASE_TEST_PG_DSN is required for the public-schema PostgreSQL contract target")
    name = f"graph_sp_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(dsn)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    except asyncpg.InsufficientPrivilegeError:
        await admin.close()
        if required:
            pytest.fail("GRAPH_DATABASE_REQUIRE_PG is set but the DSN cannot create a scratch database.")
        pytest.skip("The PostgreSQL contract DSN cannot create a scratch database")
    scratch_dsn = urlunsplit(urlsplit(dsn)._replace(path=f"/{name}"))
    scratch = None
    try:
        scratch = await asyncpg.connect(scratch_dsn)
        await scratch.execute("CREATE TYPE public.mood AS ENUM ('ok', 'bad')")
        await scratch.execute(
            "CREATE TABLE public.items (id serial PRIMARY KEY, mood public.mood NOT NULL DEFAULT 'ok')"
        )
        monkeypatch.setenv("GRAPH_TEST_QUERY_DSN", scratch_dsn)
        connection = ConnectionSpec(
            connection_id="graph-test-pg-public",
            driver="pg",
            database=name,
            schemas=("public",),
            credentials_env="GRAPH_TEST_QUERY_DSN",
            generation=1,
        )
        yield scratch, connection
    finally:
        if scratch is not None:
            await scratch.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()


_CATALOG_TEXT = (
    "SELECT format_type(a.atttypid, a.atttypmod), pg_get_expr(d.adbin, d.adrelid) "
    "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
    "WHERE a.attrelid = 'public.items'::regclass AND a.attname = $1"
)


@pytest.mark.asyncio
async def test_postgres_search_path_pin_qualifies_public_types_and_defaults(
    public_scratch: tuple[Any, ConnectionSpec],
) -> None:
    """Scans render public types and sequences schema-qualified, and execution after the scan sees no drift."""
    scratch, connection = public_scratch
    # Control: the default search_path renders both unqualified, so a missing pin would be visible.
    mood_type, _mood_default = await scratch.fetchrow(_CATALOG_TEXT, "mood")
    _id_type, id_default = await scratch.fetchrow(_CATALOG_TEXT, "id")
    assert mood_type == "mood" and "public." not in id_default

    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        items = next(table for table in scan.tables if table.ref.table == "items")
        columns = {column.ref.path[0]: column for column in items.columns}
        assert columns["mood"].data_type == "public.mood"
        assert "public.items_id_seq" in (columns["id"].default or "")
        # Execution re-reads the catalog; any difference from the scanned text raises GraphError("schema_changed").
        result = await adapter.execute(
            QueryRequest(
                connection_id=connection.connection_id,
                sql="SELECT id FROM public.items",
                revision=1,
                generation=1,
            ),
            _snapshot(connection, scan.tables, scan.relations),
        )
        assert result.columns == ("id",)
    finally:
        await adapter.close()
