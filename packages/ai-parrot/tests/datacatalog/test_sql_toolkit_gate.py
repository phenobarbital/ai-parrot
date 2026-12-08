"""Focused FEAT-988 acceptance tests for DatabaseToolkit caller binding and SQLToolkit gating."""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.database.agent import DatabaseAgent
from parrot.bots.database.cache import CachePartition
from parrot.bots.database.models import Completeness, QueryExecutionResponse, TableMetadata
from parrot.bots.database.toolkits.documentdb import DocumentDBToolkit
from parrot.bots.database.toolkits.elastic import ElasticToolkit
from parrot.bots.database.toolkits.influx import InfluxDBToolkit
from parrot.bots.database.toolkits.postgres import PostgresToolkit
from parrot.bots.database.toolkits.sql import SQLToolkit
from parrot.datacatalog.caller import bind_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import (
    CatalogAccessDenied,
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    TRUSTED_INTERNAL,
)
from parrot.datacatalog.store import InMemoryCatalogStore


def _pctx(user_id: str, *programs: str) -> PermissionContext:
    """Build a real PermissionContext with session program membership."""
    session = UserSession(
        user_id=user_id,
        tenant_id=programs[0] if len(programs) == 1 else user_id,
        roles=frozenset({"analyst"}),
        metadata={"programs": list(programs)},
    )
    return PermissionContext(session=session)


def _table_entry(
    name: str,
    table: str,
    *,
    tenant: str | None = None,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    category: str = "finance",
    driver: str = "pg",
    connection_env: str | None = None,
    tenant_key: str | None = None,
) -> CatalogEntry:
    """Create a validated table catalog entry without embedded secrets."""
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": category,
            "confidentiality": confidentiality,
            "payload": {
                "kind": "table",
                "name": name,
                "table": table,
                "driver": driver,
            },
            "connection_env": connection_env,
            "tenant_key": tenant_key,
        }
    )


def _meta(
    schema: str,
    table: str,
    *,
    columns: list[dict[str, object]] | None = None,
    foreign_keys: list[dict[str, str]] | None = None,
) -> TableMetadata:
    """Build FULL-completeness TableMetadata for cache and DB fakes."""
    return TableMetadata(
        schema=schema,
        tablename=table,
        table_type="BASE TABLE",
        full_name=f"{schema}.{table}",
        completeness=Completeness.FULL,
        columns=columns
        or [
            {"name": "id", "type": "integer", "nullable": False},
            {"name": "amount", "type": "numeric", "nullable": True},
        ],
        foreign_keys=foreign_keys or [],
        source="information_schema",
    )


async def _make_catalog(*entries: CatalogEntry, grant: CatalogGrant | None = None) -> DataCatalog:
    """Persist entries into an InMemoryCatalogStore and return a DataCatalog."""
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    return DataCatalog(store, grant=grant)


@pytest.fixture(autouse=True)
def _reset_caller_context() -> None:
    """Ensure every test starts and ends with an anonymous caller binding."""
    bind_caller(None)
    yield
    bind_caller(None)


@pytest.mark.asyncio
async def test_execute_query_table_gate() -> None:
    """execute_query gates tables, qualifies unqualified names, injects RLS, and returns QueryExecutionResponse."""
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
        _table_entry(
            "sales",
            "public.sales",
            tenant=None,
            tenant_key="program_slug",
            confidentiality=Confidentiality.INTERNAL,
        ),
        _table_entry("hisense_ledger", "public.ledger", tenant="hisense", confidentiality=Confidentiality.INTERNAL),
        _table_entry("other_conn", "public.other_conn", tenant="epson", connection_env="ANALYTICS_DSN"),
    )
    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=catalog,
        catalog_connection=None,
    )
    executed_sql: list[str] = []

    async def fake_run_query(query: str, limit: int = 1000, timeout: int = 30) -> list[dict[str, object]]:
        executed_sql.append(query)
        return [{"id": 1}]

    toolkit._run_query = fake_run_query  # type: ignore[method-assign]
    bind_caller(_pctx("alice", "epson"))

    # Qualified allowed table succeeds.
    ok = await toolkit.execute_query("SELECT * FROM public.orders")
    assert isinstance(ok, QueryExecutionResponse)
    assert ok.success is True
    assert ok.row_count == 1
    assert executed_sql[-1] == "SELECT * FROM public.orders"

    # Unqualified table is qualified against primary_schema before authorization and execution.
    unqual = await toolkit.execute_query("SELECT * FROM orders")
    assert isinstance(unqual, QueryExecutionResponse)
    assert unqual.success is True
    assert executed_sql[-1] == "SELECT * FROM public.orders"

    # Global template table with unqualified name is qualified and has tenant predicate injected.
    tpl = await toolkit.execute_query("SELECT * FROM sales")
    assert isinstance(tpl, QueryExecutionResponse)
    assert tpl.success is True
    assert "public.sales" in executed_sql[-1]
    assert "program_slug IN ('epson')" in executed_sql[-1]

    # Denied table (another tenant), wrong connection, and unparseable SQL must not touch backend.
    calls_before_denials = len(executed_sql)
    for denied_sql, forbidden_token in (
        ("SELECT * FROM public.ledger", "ledger"),
        ("SELECT * FROM public.other_conn", "other_conn"),
        ("SELECT * FROM public.unknown_table", "unknown_table"),
        ("SELECT * FROM [", "["),
        ("SELECT * FROM public.orders; SELECT * FROM public.ledger", "ledger"),
    ):
        denied = await toolkit.execute_query(denied_sql)
        assert isinstance(denied, QueryExecutionResponse)
        assert denied.success is False
        assert denied.row_count == 0
        assert denied.error_message
        assert forbidden_token not in denied.error_message
    assert len(executed_sql) == calls_before_denials


@pytest.mark.asyncio
async def test_search_schema_filtered_after_cache() -> None:
    """Shared cache metadata warmed by one caller is never observable by another caller."""
    catalog = await _make_catalog(
        _table_entry("epson_orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
        _table_entry("hisense_secret", "public.secret", tenant="hisense", confidentiality=Confidentiality.INTERNAL),
        _table_entry("regions", "public.regions", tenant=None, confidentiality=Confidentiality.PUBLIC),
    )
    shared_cache = CachePartition("shared-test")
    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        cache_partition=shared_cache,
        data_catalog=catalog,
    )

    orders_meta = _meta("public", "orders")
    secret_meta = _meta("public", "secret")
    regions_meta = _meta("public", "regions")

    db_search_calls: list[str] = []
    introspect_calls: list[tuple[str, str]] = []

    async def fake_search_db(search_term: str, schema_name: str | None = None, limit: int = 10) -> list[TableMetadata]:
        db_search_calls.append(search_term)
        hits = [orders_meta, secret_meta, regions_meta]
        for meta in hits:
            await shared_cache.store_table_metadata(meta)
        return hits

    async def fake_introspect(schema: str, table: str) -> TableMetadata | None:
        introspect_calls.append((schema, table))
        lookup = {
            ("public", "orders"): orders_meta,
            ("public", "secret"): secret_meta,
            ("public", "regions"): regions_meta,
        }
        return lookup.get((schema, table))

    toolkit._search_in_database = fake_search_db  # type: ignore[method-assign]
    toolkit._introspect_table_full = fake_introspect  # type: ignore[method-assign]

    # Caller 1 (hisense) warms the shared cache with public.secret and public.regions.
    bind_caller(_pctx("hisense_user", "hisense"))
    hisense_search = await toolkit.search_schema("public", limit=10)
    assert {(m.schema, m.tablename) for m in hisense_search} == {("public", "secret"), ("public", "regions")}
    assert await toolkit.describe_table("public", "secret") is not None

    # Shared cache contains caller-independent metadata for public.secret.
    assert await shared_cache.get("public", "secret", required=Completeness.FULL) is not None

    # Caller 2 (epson) cannot see public.secret through search_schema (even from cache-only hits),
    # describe_table, or generate_query.
    bind_caller(_pctx("epson_user", "epson"))
    introspect_calls.clear()

    # Pure cache hit path: DB returns nothing, shared_cache still holds public.secret and public.orders.
    toolkit._search_in_database = AsyncMock(return_value=[])  # type: ignore[method-assign]
    epson_cache_only = await toolkit.search_schema("secret", limit=10)
    assert epson_cache_only == []

    toolkit._search_in_database = fake_search_db  # type: ignore[method-assign]
    epson_search = await toolkit.search_schema("secret", limit=10)
    assert all(m.tablename != "secret" for m in epson_search)
    assert {(m.schema, m.tablename) for m in epson_search} <= {("public", "orders"), ("public", "regions")}

    # Even though public.secret is hot in shared_cache, describe_table returns None and never introspects DB.
    assert await toolkit.describe_table("public", "secret") is None
    assert introspect_calls == []

    # generate_query drops hidden target_tables without leaking schema or columns.
    gen_hidden = await toolkit.generate_query("inspect secret", target_tables=["public.secret"])
    assert "no tables resolved" in gen_hidden
    assert "public.secret" not in gen_hidden

    # generate_query on visible table works normally.
    gen_visible = await toolkit.generate_query("show orders", target_tables=["public.orders"])
    assert "FROM public.orders" in gen_visible
    assert "public.secret" not in gen_visible

    # Anonymous caller with empty view on a restricted catalog triggers zero DB search calls.
    restricted_catalog = await _make_catalog(
        _table_entry("epson_orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
    )
    restricted_tk = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        cache_partition=shared_cache,
        data_catalog=restricted_catalog,
    )
    restricted_db_mock = AsyncMock(return_value=[orders_meta])
    restricted_tk._search_in_database = restricted_db_mock  # type: ignore[method-assign]
    bind_caller(None)
    assert await restricted_tk.search_schema("orders") == []
    restricted_db_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_explain_validate_execute_sql_gated() -> None:
    """execute_query, explain_query, and validate_query all enforce the same connection-scoped SQL gate."""
    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "sales",
            "public.sales",
            tenant=None,
            tenant_key="program_slug",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "secret",
            "public.secret",
            tenant="hisense",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "other_db_orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="OTHER_DSN",
        ),
    )
    cache = CachePartition("validate-test")
    await cache.store_table_metadata(_meta("public", "orders"))
    await cache.store_table_metadata(_meta("public", "sales"))
    await cache.store_table_metadata(_meta("public", "secret"))

    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        cache_partition=cache,
        data_catalog=catalog,
        catalog_connection="PRIMARY_DSN",
    )

    executed_asyncdb: list[str] = []

    async def fake_execute_asyncdb(
        sql: str,
        params: tuple = (),
        limit: int = 1000,
        timeout: int = 30,
    ) -> tuple[list[dict[str, object]], None]:
        executed_asyncdb.append(sql)
        return [{"QUERY PLAN": "Seq Scan"}], None

    toolkit._execute_asyncdb = fake_execute_asyncdb  # type: ignore[method-assign]
    bind_caller(_pctx("alice", "epson"))

    # Allowed explain_query qualifies unqualified table and injects RLS for template.
    plan = await toolkit.explain_query("SELECT * FROM sales")
    assert "Seq Scan" in plan
    assert "public.sales" in executed_asyncdb[-1]
    assert "program_slug IN ('epson')" in executed_asyncdb[-1]

    # Allowed validate_query succeeds and resolves cached metadata.
    valid_res = await toolkit.validate_query("SELECT * FROM orders")
    assert valid_res["valid"] is True
    assert valid_res["errors"] == []
    assert valid_res["referenced_tables"] == ["public.orders"]
    assert valid_res["sql"] == "SELECT * FROM public.orders"

    # Denied explain_query / validate_query / execute_query must not touch backend or cache.
    cache_spy = AsyncMock(wraps=cache.get_table_metadata)
    cache.get_table_metadata = cache_spy  # type: ignore[method-assign]
    calls_before = len(executed_asyncdb)

    for bad_sql in (
        "SELECT * FROM public.secret",
        "SELECT * FROM secret",
        "SELECT * FROM [",
        "DELETE FROM public.orders WHERE id = 1",
    ):
        explain_out = await toolkit.explain_query(bad_sql)
        assert explain_out.startswith("EXPLAIN failed:")
        assert "secret" not in explain_out

        val_out = await toolkit.validate_query(bad_sql)
        assert val_out["valid"] is False
        assert val_out["referenced_tables"] == []
        assert val_out["errors"]
        assert "secret" not in val_out["errors"][0]

        exec_out = await toolkit.execute_query(bad_sql)
        assert isinstance(exec_out, QueryExecutionResponse)
        assert exec_out.success is False
        assert exec_out.error_message
        assert "secret" not in exec_out.error_message

    assert len(executed_asyncdb) == calls_before
    cache_spy.assert_not_awaited()

    # Toolkit bound to a mismatched connection denies public.orders even for epson.
    other_conn_tk = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=catalog,
        catalog_connection="UNMATCHED_DSN",
    )
    other_run = AsyncMock(return_value=[])
    other_conn_tk._run_query = other_run  # type: ignore[method-assign]
    denied_conn = await other_conn_tk.execute_query("SELECT * FROM public.orders")
    assert isinstance(denied_conn, QueryExecutionResponse)
    assert denied_conn.success is False
    other_run.assert_not_awaited()

    # Toolkit with a different driver (bigquery vs pg entry) also denies public.orders.
    bq_tk = SQLToolkit(
        dsn="bigquery://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        database_type="bigquery",
        data_catalog=catalog,
        catalog_connection="PRIMARY_DSN",
    )
    bq_run = AsyncMock(return_value=[])
    bq_tk._run_query = bq_run  # type: ignore[method-assign]
    denied_driver = await bq_tk.execute_query("SELECT * FROM public.orders")
    assert isinstance(denied_driver, QueryExecutionResponse)
    assert denied_driver.success is False
    bq_run.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_catalog_denies_and_trusted_passes() -> None:
    """Default data_catalog=None denies every surface; TRUSTED_INTERNAL preserves legacy behavior."""
    denied_tk = SQLToolkit(dsn="postgresql://unused", allowed_schemas=["public"], primary_schema="public")
    run_mock = AsyncMock(return_value=[{"ok": 1}])
    exec_mock = AsyncMock(return_value=([{"QUERY PLAN": "ok"}], None))
    search_mock = AsyncMock(return_value=[_meta("public", "orders")])
    introspect_mock = AsyncMock(return_value=_meta("public", "orders"))
    denied_tk._run_query = run_mock  # type: ignore[method-assign]
    denied_tk._execute_asyncdb = exec_mock  # type: ignore[method-assign]
    denied_tk._search_in_database = search_mock  # type: ignore[method-assign]
    denied_tk._introspect_table_full = introspect_mock  # type: ignore[method-assign]

    exec_resp = await denied_tk.execute_query("SELECT * FROM public.orders")
    assert isinstance(exec_resp, QueryExecutionResponse)
    assert exec_resp.success is False
    assert "no data catalog configured" in (exec_resp.error_message or "")

    explain_resp = await denied_tk.explain_query("SELECT * FROM public.orders")
    assert explain_resp.startswith("EXPLAIN failed:")
    assert "no data catalog configured" in explain_resp

    val_resp = await denied_tk.validate_query("SELECT * FROM public.orders")
    assert val_resp["valid"] is False
    assert val_resp["referenced_tables"] == []

    with pytest.raises(CatalogAccessDenied):
        await denied_tk.search_schema("orders")
    with pytest.raises(CatalogAccessDenied):
        await denied_tk.describe_table("public", "orders")
    with pytest.raises(CatalogAccessDenied):
        await denied_tk.generate_query("show orders", target_tables=["public.orders"])

    run_mock.assert_not_awaited()
    exec_mock.assert_not_awaited()
    search_mock.assert_not_awaited()
    introspect_mock.assert_not_awaited()

    # Invalid catalog configuration fails before exposing any tools.
    with pytest.raises(ValueError):
        SQLToolkit(dsn="postgresql://unused", data_catalog={"not_a_grant_field": True})

    # TRUSTED_INTERNAL bypasses the catalog gate across all surfaces.
    trusted_tk = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=TRUSTED_INTERNAL,
    )
    trusted_tk._run_query = AsyncMock(return_value=[{"id": 42}])  # type: ignore[method-assign]
    trusted_tk._execute_asyncdb = AsyncMock(return_value=([{"QUERY PLAN": "Index Scan"}], None))  # type: ignore[method-assign]
    trusted_tk._search_in_database = AsyncMock(return_value=[_meta("public", "orders")])  # type: ignore[method-assign]
    trusted_tk._introspect_table_full = AsyncMock(return_value=_meta("public", "orders"))  # type: ignore[method-assign]

    trusted_exec = await trusted_tk.execute_query("SELECT * FROM public.orders")
    assert isinstance(trusted_exec, QueryExecutionResponse)
    assert trusted_exec.success is True
    assert "Index Scan" in await trusted_tk.explain_query("SELECT * FROM public.orders")
    assert (await trusted_tk.validate_query("SELECT * FROM public.orders"))["valid"] is True
    assert len(await trusted_tk.search_schema("orders")) == 1
    assert await trusted_tk.describe_table("public", "orders") is not None


@pytest.mark.asyncio
async def test_direct_call_equals_tool_call_and_caller_isolation() -> None:
    """ToolkitTool._execute binds caller via _pre_execute and matches direct calls with no retained caller state."""
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
        _table_entry("regions", "public.regions", tenant=None, confidentiality=Confidentiality.PUBLIC),
    )
    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=catalog,
    )
    toolkit._run_query = AsyncMock(return_value=[{"ok": 1}])  # type: ignore[method-assign]

    tools = {tool.name: tool for tool in toolkit.get_tools()}
    exec_tool = tools["db_execute_query"]

    epson_ctx = _pctx("alice", "epson")

    # Authenticated tool call reaches epson table.
    tool_ok = await exec_tool.execute(query="SELECT * FROM public.orders", _permission_context=epson_ctx)
    assert tool_ok.status == "success"
    assert isinstance(tool_ok.result, QueryExecutionResponse)
    assert tool_ok.result.success is True

    # Direct call with the same bound caller gives the identical decision.
    bind_caller(epson_ctx)
    direct_ok = await toolkit.execute_query("SELECT * FROM public.orders")
    assert isinstance(direct_ok, QueryExecutionResponse)
    assert direct_ok.success is True

    # Subsequent anonymous tool call MUST rebind caller to None (no stale epson access).
    tool_anon_denied = await exec_tool.execute(query="SELECT * FROM public.orders", _permission_context=None)
    assert tool_anon_denied.status == "success"
    assert isinstance(tool_anon_denied.result, QueryExecutionResponse)
    assert tool_anon_denied.result.success is False

    # Direct call after anonymous binding also denies private table and allows public table.
    direct_anon_denied = await toolkit.execute_query("SELECT * FROM public.orders")
    assert isinstance(direct_anon_denied, QueryExecutionResponse)
    assert direct_anon_denied.success is False

    tool_anon_public = await exec_tool.execute(query="SELECT * FROM public.regions", _permission_context=None)
    assert tool_anon_public.status == "success"
    assert isinstance(tool_anon_public.result, QueryExecutionResponse)
    assert tool_anon_public.result.success is True


@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """A tool-path caller cannot reuse a previous direct caller's catalog view."""
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
        _table_entry("ledger", "public.ledger", tenant="hisense", confidentiality=Confidentiality.INTERNAL),
    )
    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=catalog,
    )
    run_query = AsyncMock(return_value=[{"id": 1}])
    toolkit._run_query = run_query  # type: ignore[method-assign]

    bind_caller(_pctx("epson-user", "epson"))
    direct = await toolkit.execute_query("SELECT * FROM public.orders")
    assert isinstance(direct, QueryExecutionResponse)
    assert direct.success is True

    execute_tool = {tool.name: tool for tool in toolkit.get_tools()}["db_execute_query"]
    denied = await execute_tool.execute(
        query="SELECT * FROM public.orders",
        _permission_context=_pctx("hisense-user", "hisense"),
    )
    assert denied.status == "success"
    assert isinstance(denied.result, QueryExecutionResponse)
    assert denied.result.success is False
    run_query.assert_awaited_once_with("SELECT * FROM public.orders", limit=1000, timeout=30)


@pytest.mark.asyncio
async def test_unqualified_cte_safety_and_fk_filtering() -> None:
    """CTEs are not misqualified, self-referencing/nested CTE bypasses fail closed, and hidden FKs are omitted."""
    catalog = await _make_catalog(
        _table_entry("orders", "sales.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
    )
    plane_cache = CachePartition("fk-test")
    plane_cache.plane = MagicMock()  # enables FK join-path block in generate_query
    orders_with_fks = _meta(
        "sales",
        "orders",
        foreign_keys=[
            {
                "column": "parent_id",
                "ref_schema": "sales",
                "ref_table": "orders",
                "ref_column": "id",
            },
            {
                "column": "secret_user_id",
                "ref_schema": "auth",
                "ref_table": "users",
                "ref_column": "id",
            },
        ],
    )
    await plane_cache.store_table_metadata(orders_with_fks)

    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["sales"],
        primary_schema="sales",
        cache_partition=plane_cache,
        data_catalog=catalog,
    )
    executed: list[str] = []

    async def fake_run(query: str, limit: int = 1000, timeout: int = 30) -> list[dict[str, object]]:
        executed.append(query)
        return []

    toolkit._run_query = fake_run  # type: ignore[method-assign]
    bind_caller(_pctx("alice", "epson"))

    # Valid CTE referencing unqualified physical table succeeds and leaves CTE alias unqualified.
    cte_ok = await toolkit.execute_query("WITH recent AS (SELECT * FROM orders) SELECT * FROM recent")
    assert isinstance(cte_ok, QueryExecutionResponse)
    assert cte_ok.success is True
    assert "sales.orders" in executed[-1]
    assert "sales.recent" not in executed[-1]

    # Non-recursive self-named CTE bypass and nested WITH bypass are denied without backend I/O.
    before = len(executed)
    for bypass in (
        "WITH secret AS (SELECT * FROM secret) SELECT * FROM secret, orders",
        "SELECT * FROM (WITH secret AS (SELECT 1) SELECT * FROM secret) a, secret, orders",
    ):
        resp = await toolkit.execute_query(bypass)
        assert isinstance(resp, QueryExecutionResponse)
        assert resp.success is False
    assert len(executed) == before

    # generate_query emits FK join path to visible table only, never hidden auth.users.
    gen = await toolkit.generate_query("join orders", target_tables=["orders"])
    assert "JOIN PATHS: sales.orders.parent_id -> sales.orders.id" in gen
    assert "auth.users" not in gen


@pytest.mark.asyncio
async def test_prompt_discovery_and_system_prompt_respect_catalog() -> None:
    """AC 29: DatabaseAgent.create_system_prompt injects no uncatalogued tables; toolkit discovery is filtered."""
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
        _table_entry("secret", "public.secret", tenant="hisense", confidentiality=Confidentiality.INTERNAL),
    )
    toolkit = SQLToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        data_catalog=catalog,
    )
    toolkit._search_in_database = AsyncMock(  # type: ignore[method-assign]
        return_value=[_meta("public", "orders"), _meta("public", "secret")]
    )
    toolkit._introspect_table_full = AsyncMock(side_effect=lambda s, t: _meta(s, t))  # type: ignore[method-assign]

    bind_caller(_pctx("alice", "epson"))
    discovered = await toolkit.search_schema("public")
    discovered_names = [f"{m.schema}.{m.tablename}" for m in discovered]
    assert discovered_names == ["public.orders"]

    # Build system prompt via DatabaseAgent.create_system_prompt with filtered toolkit context.
    agent = DatabaseAgent.__new__(DatabaseAgent)
    builder = MagicMock()
    builder.build = MagicMock(
        side_effect=lambda ctx: f"PROMPT:{ctx.get('schema_summary', '')}:{ctx.get('user_context', '')}"
    )
    agent._prompt_builder = builder

    prompt = await DatabaseAgent.create_system_prompt(
        agent,
        schema_summary=f"Active schemas: {', '.join(toolkit.allowed_schemas)}",
        user_context=await toolkit.generate_query("show orders"),
    )
    assert "public.orders" in prompt
    assert "public.secret" not in prompt


async def test_discovery_does_not_match_case_variant_relations() -> None:
    """A quoted mixed-case relation is a different table and stays hidden."""
    catalog = await _make_catalog(_table_entry("orders", "public.orders"))
    toolkit = SQLToolkit(
        dsn="postgresql://unused", allowed_schemas=["public"], primary_schema="public", data_catalog=catalog
    )
    introspect_mock = AsyncMock(return_value=_meta("public", "Orders"))
    toolkit._introspect_table_full = introspect_mock  # type: ignore[method-assign]
    toolkit._search_in_database = AsyncMock(return_value=[_meta("public", "Orders")])  # type: ignore[method-assign]

    assert await toolkit.describe_table("public", '"Orders"') is None
    introspect_mock.assert_not_awaited()
    assert await toolkit.search_schema("orders") == []


def _crud_meta(
    schema: str,
    table: str,
    *,
    columns: list[dict[str, object]] | None = None,
    primary_keys: list[str] | None = None,
) -> TableMetadata:
    """Build FULL-completeness TableMetadata with PKs for PostgresToolkit CRUD tests."""
    return TableMetadata(
        schema=schema,
        tablename=table,
        table_type="BASE TABLE",
        full_name=f"{schema}.{table}",
        completeness=Completeness.FULL,
        columns=columns
        or [
            {"name": "id", "type": "integer", "nullable": False},
            {"name": "amount", "type": "integer", "nullable": True},
        ],
        primary_keys=primary_keys if primary_keys is not None else ["id"],
        foreign_keys=[],
        source="pg_catalog",
    )


def _fake_pg_conn(
    *,
    fetch_return: list[dict[str, object]] | None = None,
    fetchrow_return: dict[str, object] | None = None,
) -> MagicMock:
    """Build a mock asyncpg connection recording execute/fetch/fetchrow calls."""
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="OK")
    conn.fetch = AsyncMock(return_value=fetch_return if fetch_return is not None else [{"id": 1}])
    conn.fetchrow = AsyncMock(return_value=fetchrow_return if fetchrow_return is not None else {"id": 1})
    return conn


def _fake_nonsql_connection(query_result: object) -> MagicMock:
    """Build an asyncdb-shaped mock connection whose context manager returns a query spy."""
    driver_conn = MagicMock()
    driver_conn.query = AsyncMock(return_value=(query_result, None))

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=driver_conn)
    cm.__aexit__ = AsyncMock(return_value=None)

    wrapper = MagicMock()
    wrapper.connection = AsyncMock(return_value=cm)
    wrapper._driver_conn = driver_conn
    return wrapper


@pytest.mark.asyncio
async def test_crud_tools_respect_view() -> None:
    """AC 26, 28: Postgres CRUD tools intersect whitelist and catalog view and never call DB on denial."""
    assert not inspect.iscoroutinefunction(PostgresToolkit._resolve_table)

    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "secret",
            "public.secret",
            tenant="hisense",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "other_conn",
            "public.other_conn",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="ANALYTICS_DSN",
        ),
        _table_entry(
            "regions",
            "public.regions",
            tenant=None,
            confidentiality=Confidentiality.PUBLIC,
            connection_env="PRIMARY_DSN",
        ),
    )

    cache = CachePartition("pg-crud-view")
    await cache.store_table_metadata(_crud_meta("public", "orders"))
    await cache.store_table_metadata(_crud_meta("public", "secret"))
    await cache.store_table_metadata(_crud_meta("public", "other_conn"))
    await cache.store_table_metadata(_crud_meta("public", "regions"))

    toolkit = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.orders", "public.secret", "public.other_conn"],
        read_only=False,
        cache_partition=cache,
        data_catalog=catalog,
        catalog_connection="PRIMARY_DSN",
    )
    tx_conn = _fake_pg_conn()
    acquire_spy = MagicMock(side_effect=AssertionError("Pool acquire must not run when conn is supplied or denied"))
    toolkit._acquire_asyncdb_connection = acquire_spy  # type: ignore[method-assign]

    bind_caller(_pctx("alice", "epson"))

    # Allowed table succeeds across all 5 CRUD primitives, preserving identifiers, bound args, and conn.
    ins = await toolkit.insert_row("public.orders", {"id": 1, "amount": 50}, returning=["id"], conn=tx_conn)
    assert ins == {"id": 1}
    ins_sql, *ins_args = tx_conn.fetchrow.call_args.args
    assert ins_sql == 'INSERT INTO "public"."orders" ("id", "amount") VALUES ($1, $2) RETURNING "id"'
    assert ins_args == [1, 50]

    ups = await toolkit.upsert_row("orders", {"id": 1, "amount": 60}, returning=["id"], conn=tx_conn)
    assert ups == {"id": 1}
    ups_sql, *ups_args = tx_conn.fetchrow.call_args.args
    assert 'INSERT INTO "public"."orders"' in ups_sql
    assert 'ON CONFLICT ("id") DO UPDATE SET "amount" = EXCLUDED."amount"' in ups_sql
    assert ups_args == [1, 60]

    upd = await toolkit.update_row("public.orders", {"amount": 75}, where={"id": 1}, returning=["id"], conn=tx_conn)
    assert upd == {"id": 1}
    upd_sql, *upd_args = tx_conn.fetchrow.call_args.args
    assert upd_sql == 'UPDATE "public"."orders" SET "amount" = $1 WHERE "id" = $2 RETURNING "id"'
    assert upd_args == [75, 1]

    dele = await toolkit.delete_row("public.orders", where={"id": 1}, returning=["id"], conn=tx_conn)
    assert dele == {"id": 1}
    del_sql, *del_args = tx_conn.fetchrow.call_args.args
    assert del_sql == 'DELETE FROM "public"."orders" WHERE "id" = $1 RETURNING "id"'
    assert del_args == [1]

    rows = await toolkit.select_rows("public.orders", where={"id": 1}, conn=tx_conn)
    assert rows == [{"id": 1}]
    sel_sql, *sel_args = tx_conn.fetch.call_args.args
    assert sel_sql == 'SELECT * FROM "public"."orders" WHERE "id" = $1'
    assert sel_args == [1]

    # Wrapped ToolkitTool call binds caller via _pre_execute and enforces the same gate.
    pg_tools = {tool.name: tool for tool in toolkit.get_tools()}
    denied_tool_res = await pg_tools["db_select_rows"].execute(
        table="public.orders",
        _permission_context=None,
    )
    assert denied_tool_res.status == "error"
    bind_caller(_pctx("alice", "epson"))

    # Reset call counts before verifying denials never touch the DB client.
    tx_conn.execute.reset_mock()
    tx_conn.fetch.reset_mock()
    tx_conn.fetchrow.reset_mock()

    # Tables outside the view (other tenant, other connection, unknown, quoted mixed-case, 3-part) are denied.
    for denied_table, forbidden_token in (
        ("public.secret", "secret"),
        ("public.other_conn", "other_conn"),
        ("public.unknown_tbl", "unknown_tbl"),
        ('public."Orders"', "Orders"),
        ('"Orders"', "Orders"),
        ("mydb.public.orders", "mydb"),
    ):
        for call in (
            toolkit.insert_row(denied_table, {"id": 1, "amount": 10}, conn=tx_conn),
            toolkit.upsert_row(denied_table, {"id": 1, "amount": 10}, conn=tx_conn),
            toolkit.update_row(denied_table, {"amount": 10}, where={"id": 1}, conn=tx_conn),
            toolkit.delete_row(denied_table, where={"id": 1}, conn=tx_conn),
            toolkit.select_rows(denied_table, where={"id": 1}, conn=tx_conn),
        ):
            with pytest.raises(CatalogAccessDenied) as exc_info:
                await call
            assert forbidden_token not in str(exc_info.value)

    # Whitelist intersection: table is in view (public.regions) but NOT in self.tables -> ValueError
    # without disclosing hidden whitelist entries like public.secret.
    with pytest.raises(ValueError) as wl_exc:
        await toolkit.select_rows("public.regions", conn=tx_conn)
    assert "public.secret" not in str(wl_exc.value)
    assert "public.other_conn" not in str(wl_exc.value)

    # Real metadata name case-variant mismatch is denied even if _resolve_table returns it.
    toolkit._resolve_table = MagicMock(return_value=("public", "orders", _crud_meta("public", "Orders")))  # type: ignore[method-assign]
    with pytest.raises(CatalogAccessDenied):
        await toolkit.select_rows("public.orders", conn=tx_conn)

    tx_conn.execute.assert_not_awaited()
    tx_conn.fetch.assert_not_awaited()
    tx_conn.fetchrow.assert_not_awaited()

    # Default data_catalog=None denies all 5 CRUD tools and execute_sql before touching DB.
    no_cat_tk = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.orders"],
        read_only=False,
        cache_partition=cache,
    )
    for call in (
        no_cat_tk.insert_row("public.orders", {"id": 1, "amount": 10}, conn=tx_conn),
        no_cat_tk.upsert_row("public.orders", {"id": 1, "amount": 10}, conn=tx_conn),
        no_cat_tk.update_row("public.orders", {"amount": 10}, where={"id": 1}, conn=tx_conn),
        no_cat_tk.delete_row("public.orders", where={"id": 1}, conn=tx_conn),
        no_cat_tk.select_rows("public.orders", conn=tx_conn),
        no_cat_tk.execute_sql("SELECT * FROM public.orders", conn=tx_conn),
    ):
        with pytest.raises(CatalogAccessDenied):
            await call

    tx_conn.execute.assert_not_awaited()
    tx_conn.fetch.assert_not_awaited()
    tx_conn.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_postgres_crud_global_template_tenant_enforcement() -> None:
    """Global-template CRUD forces effective tenant on data/predicates and denies conflicting values."""
    sales_entry = _table_entry(
        "sales",
        "public.sales",
        tenant=None,
        tenant_key="program_slug",
        confidentiality=Confidentiality.INTERNAL,
    )
    catalog = await _make_catalog(sales_entry)

    sales_meta = _crud_meta(
        "public",
        "sales",
        columns=[
            {"name": "id", "type": "integer", "nullable": False},
            {"name": "amount", "type": "integer", "nullable": True},
            {"name": "program_slug", "type": "text", "nullable": False},
        ],
        primary_keys=["id"],
    )
    cache = CachePartition("pg-crud-template")
    await cache.store_table_metadata(sales_meta)

    toolkit = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.sales"],
        read_only=False,
        cache_partition=cache,
        data_catalog=catalog,
    )
    tx_conn = _fake_pg_conn()

    # Single effective tenant (epson): tenant is enforced on every CRUD operation.
    bind_caller(_pctx("alice", "epson"))

    caller_payload = {"id": 1, "amount": 100}
    await toolkit.insert_row("public.sales", caller_payload, returning=["id", "program_slug"], conn=tx_conn)
    assert "program_slug" not in caller_payload  # caller dict not mutated
    ins_sql, *ins_args = tx_conn.fetchrow.call_args.args
    assert '"program_slug"' in ins_sql
    assert ins_args == [1, 100, "epson"]

    # Upsert fallback SELECT also enforces tenant when RETURNING yields empty row.
    tx_conn.fetchrow = AsyncMock(return_value=None)
    tx_conn.fetch = AsyncMock(return_value=[{"id": 1, "program_slug": "epson"}])
    # A conflict target without the tenant column could overwrite another tenant's row.
    with pytest.raises(CatalogAccessDenied, match="conflict_cols"):
        await toolkit.upsert_row("public.sales", {"id": 1, "amount": 120}, conn=tx_conn)
    tx_conn.fetchrow.assert_not_awaited()
    ups_res = await toolkit.upsert_row(
        "public.sales",
        {"id": 1, "amount": 120},
        conflict_cols=["id", "program_slug"],
        returning=["id", "program_slug"],
        conn=tx_conn,
    )
    assert ups_res == {"id": 1, "program_slug": "epson"}
    ups_sql, *ups_args = tx_conn.fetchrow.call_args.args
    assert '"program_slug"' in ups_sql
    assert ups_args == [1, 120, "epson"]
    fb_sql, *fb_args = tx_conn.fetch.call_args.args
    assert fb_sql == 'SELECT "id", "program_slug" FROM "public"."sales" WHERE "id" = $1 AND "program_slug" = $2 LIMIT 1'
    assert fb_args == [1, "epson"]

    tx_conn.fetchrow = AsyncMock(return_value={"id": 1})
    await toolkit.update_row("public.sales", {"amount": 200}, where={"id": 1}, returning=["id"], conn=tx_conn)
    upd_sql, *upd_args = tx_conn.fetchrow.call_args.args
    assert upd_sql == 'UPDATE "public"."sales" SET "amount" = $1 WHERE "id" = $2 AND "program_slug" = $3 RETURNING "id"'
    assert upd_args == [200, 1, "epson"]

    await toolkit.delete_row("public.sales", where={"id": 1}, returning=["id"], conn=tx_conn)
    del_sql, *del_args = tx_conn.fetchrow.call_args.args
    assert del_sql == 'DELETE FROM "public"."sales" WHERE "id" = $1 AND "program_slug" = $2 RETURNING "id"'
    assert del_args == [1, "epson"]

    await toolkit.select_rows("public.sales", where={"id": 1}, conn=tx_conn)
    sel_sql, *sel_args = tx_conn.fetch.call_args.args
    assert sel_sql == 'SELECT * FROM "public"."sales" WHERE "id" = $1 AND "program_slug" = $2'
    assert sel_args == [1, "epson"]

    # Conflicting supplied tenant values (including None) are denied across all 5 CRUD operations.
    tx_conn.execute.reset_mock()
    tx_conn.fetch.reset_mock()
    tx_conn.fetchrow.reset_mock()
    for bad_call in (
        toolkit.insert_row("public.sales", {"id": 2, "amount": 10, "program_slug": "hisense"}, conn=tx_conn),
        toolkit.insert_row("public.sales", {"id": 2, "amount": 10, "program_slug": None}, conn=tx_conn),
        toolkit.upsert_row("public.sales", {"id": 2, "amount": 10, "program_slug": "hisense"}, conn=tx_conn),
        toolkit.update_row("public.sales", {"amount": 10, "program_slug": "hisense"}, where={"id": 1}, conn=tx_conn),
        toolkit.update_row("public.sales", {"amount": 10}, where={"id": 1, "program_slug": "hisense"}, conn=tx_conn),
        toolkit.delete_row("public.sales", where={"id": 1, "program_slug": "hisense"}, conn=tx_conn),
        toolkit.select_rows("public.sales", where={"program_slug": "hisense"}, conn=tx_conn),
        toolkit.select_rows("public.sales", where={"program_slug": None}, conn=tx_conn),
    ):
        with pytest.raises(CatalogAccessDenied):
            await bad_call
    tx_conn.execute.assert_not_awaited()
    tx_conn.fetch.assert_not_awaited()
    tx_conn.fetchrow.assert_not_awaited()

    # Multi-tenant caller without active tenant: writes are denied; select_rows filters with ANY($N).
    bind_caller(_pctx("bob", "epson", "hisense"))
    for write_call in (
        toolkit.insert_row("public.sales", {"id": 3, "amount": 10}, conn=tx_conn),
        toolkit.upsert_row("public.sales", {"id": 3, "amount": 10}, conn=tx_conn),
        toolkit.update_row("public.sales", {"amount": 10}, where={"id": 3}, conn=tx_conn),
        toolkit.delete_row("public.sales", where={"id": 3}, conn=tx_conn),
    ):
        with pytest.raises(CatalogAccessDenied):
            await write_call
    tx_conn.execute.assert_not_awaited()
    tx_conn.fetchrow.assert_not_awaited()

    await toolkit.select_rows("public.sales", where={"amount": 10}, order_by=["id DESC"], limit=5, conn=tx_conn)
    mt_sql, *mt_args = tx_conn.fetch.call_args.args
    assert (
        mt_sql
        == 'SELECT * FROM "public"."sales" WHERE "amount" = $1 AND "program_slug" = ANY($2) ORDER BY "id" DESC LIMIT 5'
    )
    assert mt_args == [10, ["epson", "hisense"]]

    await toolkit.select_rows("public.sales", conn=tx_conn)
    mt_all_sql, *mt_all_args = tx_conn.fetch.call_args.args
    assert mt_all_sql == 'SELECT * FROM "public"."sales" WHERE "program_slug" = ANY($1)'
    assert mt_all_args == [["epson", "hisense"]]

    with pytest.raises(CatalogAccessDenied):
        await toolkit.select_rows("public.sales", where={"program_slug": "other"}, conn=tx_conn)

    # Narrowing bob via CatalogGrant(tenant="epson") enables single-tenant writes and blocks hisense.
    narrow_catalog = await _make_catalog(sales_entry, grant=CatalogGrant(tenant="epson"))
    narrow_tk = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.sales"],
        read_only=False,
        cache_partition=cache,
        data_catalog=narrow_catalog,
    )
    await narrow_tk.insert_row("public.sales", {"id": 4, "amount": 40}, returning=["id"], conn=tx_conn)
    _, *narrow_args = tx_conn.fetchrow.call_args.args
    assert narrow_args == [4, 40, "epson"]
    with pytest.raises(CatalogAccessDenied):
        await narrow_tk.select_rows("public.sales", where={"program_slug": "hisense"}, conn=tx_conn)


@pytest.mark.asyncio
async def test_postgres_execute_sql_gate_and_trusted_transaction() -> None:
    """AC 23: execute_sql uses read-only _gate_sql while CRUD uses table auth; TRUSTED_INTERNAL preserves DML/tx."""
    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "sales",
            "public.sales",
            tenant=None,
            tenant_key="program_slug",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
        _table_entry(
            "secret",
            "public.secret",
            tenant="hisense",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="PRIMARY_DSN",
        ),
    )
    cache = CachePartition("pg-exec-sql")
    await cache.store_table_metadata(_crud_meta("public", "orders"))

    toolkit = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.orders"],
        read_only=False,
        cache_partition=cache,
        data_catalog=catalog,
        catalog_connection="PRIMARY_DSN",
    )
    tx_conn = _fake_pg_conn(fetch_return=[{"id": 7}], fetchrow_return={"id": 7})
    bind_caller(_pctx("alice", "epson"))

    # Parameterized SELECT preserves params, conn, returning, and single_row.
    rows = await toolkit.execute_sql(
        "SELECT id FROM orders WHERE id = $1",
        params=(7,),
        conn=tx_conn,
        returning=True,
        single_row=False,
    )
    assert rows == [{"id": 7}]
    assert tx_conn.fetch.call_args.args == ("SELECT id FROM public.orders WHERE id = $1", 7)

    row = await toolkit.execute_sql(
        "SELECT id FROM public.orders WHERE id = $1",
        params=(7,),
        conn=tx_conn,
        returning=True,
        single_row=True,
    )
    assert row == {"id": 7}
    assert tx_conn.fetchrow.call_args.args == ("SELECT id FROM public.orders WHERE id = $1", 7)

    # Global template SELECT through execute_sql gets tenant predicate injected.
    await toolkit.execute_sql("SELECT * FROM sales", conn=tx_conn)
    tpl_sql = tx_conn.fetch.call_args.args[0]
    assert "public.sales" in tpl_sql
    assert "program_slug IN ('epson')" in tpl_sql

    # Read-only SQL gate denies hidden tables, unparseable SQL, AND DML in execute_sql without calling conn.
    tx_conn.execute.reset_mock()
    tx_conn.fetch.reset_mock()
    tx_conn.fetchrow.reset_mock()
    for bad_sql in (
        "SELECT * FROM public.secret",
        "SELECT * FROM [",
        "INSERT INTO public.orders (id, amount) VALUES ($1, $2)",
        "UPDATE public.orders SET amount = $1 WHERE id = $2",
        "DELETE FROM public.orders WHERE id = $1",
    ):
        with pytest.raises(CatalogAccessDenied):
            await toolkit.execute_sql(bad_sql, params=(1, 10), conn=tx_conn, returning=False)

    tx_conn.execute.assert_not_awaited()
    tx_conn.fetch.assert_not_awaited()
    tx_conn.fetchrow.assert_not_awaited()

    # Contrast: explicit CRUD insert_row on the SAME catalog-gated toolkit succeeds via table authorization.
    crud_res = await toolkit.insert_row("public.orders", {"id": 7, "amount": 99}, returning=["id"], conn=tx_conn)
    assert crud_res == {"id": 7}

    # TRUSTED_INTERNAL preserves raw DML execute_sql and transaction conn unchanged.
    trusted_tk = PostgresToolkit(
        dsn="postgresql://unused",
        allowed_schemas=["public"],
        primary_schema="public",
        tables=["public.orders"],
        read_only=False,
        cache_partition=cache,
        data_catalog=TRUSTED_INTERNAL,
    )
    tx_conn.execute.reset_mock()
    dml_res = await trusted_tk.execute_sql(
        "INSERT INTO public.orders (id, amount) VALUES ($1, $2)",
        params=(9, 42),
        conn=tx_conn,
        returning=False,
    )
    assert dml_res == {"status": "ok"}
    assert tx_conn.execute.call_args.args == ("INSERT INTO public.orders (id, amount) VALUES ($1, $2)", 9, 42)


@pytest.mark.asyncio
async def test_non_sql_toolkits_denied() -> None:
    """AC 27: InfluxDB, Elastic, and DocumentDB deny unless TRUSTED_INTERNAL and never touch DB/cache."""
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.PUBLIC),
    )
    bind_caller(_pctx("alice", "epson"))

    for label, catalog_arg in (("none", None), ("catalog", catalog)):
        cache = CachePartition(f"nonsql-{label}")
        cache_spy = AsyncMock(return_value=[_meta("default", "leaked")])
        cache.search_similar_tables = cache_spy  # type: ignore[method-assign]

        influx = InfluxDBToolkit(dsn="http://unused", cache_partition=cache, data_catalog=catalog_arg)
        influx._connection = _fake_nonsql_connection([{"_value": "cpu"}])

        elastic = ElasticToolkit(dsn="http://unused", cache_partition=cache, data_catalog=catalog_arg)
        elastic._connection = _fake_nonsql_connection({"hits": {"hits": [{"_source": {"a": 1}}]}})

        docdb = DocumentDBToolkit(dsn="mongodb://unused", cache_partition=cache, data_catalog=catalog_arg)
        docdb._connection = _fake_nonsql_connection([{"name": "events"}])

        calls = [
            influx.execute_query('from(bucket: "b")'),
            influx.search_schema("cpu"),
            influx.search_measurements("cpu"),
            influx.execute_flux_query('from(bucket: "b")'),
            influx.explore_buckets(),
            influx.generate_flux_query("cpu load"),
            elastic.execute_query('{"query": {"match_all": {}}}'),
            elastic.search_schema("logs"),
            elastic.search_indices("logs"),
            elastic.run_aggregation("logs", '{"aggs": {}}'),
            elastic.generate_dsl_query("error logs"),
            docdb.execute_query('{"find": "events"}'),
            docdb.search_schema("events"),
            docdb.search_collections("events"),
            docdb.explore_collection("events"),
            docdb.generate_mql_query("recent events"),
        ]
        for coro in calls:
            with pytest.raises(CatalogAccessDenied) as exc_info:
                await coro
            if catalog_arg is not None:
                assert "not yet a catalogued source" in str(exc_info.value)

        cache_spy.assert_not_awaited()
        influx._connection.connection.assert_not_awaited()
        elastic._connection.connection.assert_not_awaited()
        docdb._connection.connection.assert_not_awaited()

    # TRUSTED_INTERNAL passes through to driver normally on all three toolkits.
    trusted_influx = InfluxDBToolkit(dsn="http://unused", data_catalog=TRUSTED_INTERNAL)
    trusted_influx._connection = _fake_nonsql_connection([{"_value": "cpu"}])
    assert (await trusted_influx.execute_query('from(bucket: "b")')).success is True
    assert len(await trusted_influx.search_schema("cpu")) == 1

    trusted_elastic = ElasticToolkit(dsn="http://unused", data_catalog=TRUSTED_INTERNAL)
    trusted_elastic._connection = _fake_nonsql_connection({"hits": {"hits": [{"_source": {"a": 1}}]}})
    assert (await trusted_elastic.execute_query('{"query": {"match_all": {}}}')).success is True
    trusted_elastic._connection = _fake_nonsql_connection([{"index": "logs-1"}])
    assert len(await trusted_elastic.search_schema("logs")) == 1

    trusted_docdb = DocumentDBToolkit(dsn="mongodb://unused", data_catalog=TRUSTED_INTERNAL)
    trusted_docdb._connection = _fake_nonsql_connection([{"name": "events"}])
    assert (await trusted_docdb.execute_query('{"find": "events"}')).success is True
    assert len(await trusted_docdb.search_schema("events")) == 1


@pytest.mark.asyncio
async def test_trusted_internal_construction_sites() -> None:
    """AC 44: declared trusted construction sites pass TRUSTED_INTERNAL and preserve caller-supplied toolkits."""
    import asyncio
    import os
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    from parrot.bots.database.toolkits.bigquery import BigQueryToolkit
    from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter
    from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits
    from parrot.knowledge.wiki.schema.models import SchemaSourceConfig
    from parrot.knowledge.wiki.schema.producers.live import introspect, toolkit_for
    from parrot.semantic.accounting.toolkit import AccountingToolkit
    from parrot.semantic.errors import SemanticAccessError
    from parrot.semantic.toolkit import SemanticLayerToolkit
    from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit
    from parrot_tools.navigator.toolkit import NavigatorToolkit

    # 1. PgGraphAdapter builds a read-only PostgresToolkit exempted via TRUSTED_INTERNAL.
    limits = GraphLimits(
        max_tables=10,
        max_columns_per_table=50,
        max_candidates_per_table=5,
        max_context_tables=5,
        max_hops=2,
        max_context_chars=4096,
        max_rows=100,
        max_result_bytes=65536,
        timeout_seconds=5,
        max_concurrency=2,
        max_llm_calls=4,
        max_llm_output_tokens=1024,
    )
    conn_spec = ConnectionSpec(
        connection_id="graph-pg",
        driver="pg",
        database="appdb",
        schemas=("public", "analytics"),
        credentials_env="TEST_PG_GRAPH_DSN",
        generation=1,
    )
    with patch.dict(os.environ, {"TEST_PG_GRAPH_DSN": "postgresql://unused@localhost/appdb"}):
        adapter = PgGraphAdapter(conn_spec, limits)
    assert isinstance(adapter._toolkit, PostgresToolkit)
    assert adapter._toolkit.data_catalog is TRUSTED_INTERNAL
    assert adapter._toolkit.read_only is True
    assert adapter._toolkit.allowed_schemas == ["public", "analytics"]
    assert adapter._toolkit.primary_schema == "public"
    assert await adapter._toolkit._catalog_view() is None

    # 2. Schema producer toolkit_for passes TRUSTED_INTERNAL for every dialect and preserves kwargs.
    for dialect, expected_cls in (
        ("postgres", PostgresToolkit),
        ("postgresql", PostgresToolkit),
        ("bigquery", BigQueryToolkit),
        ("mysql", SQLToolkit),
    ):
        cfg = SchemaSourceConfig(
            alias=f"src-{dialect}",
            dialect=dialect,
            dsn_env="TEST_SCHEMA_DSN",
            allowed_schemas=["public", "reporting"],
            tables=["public.orders"],
        )
        schema_tk = toolkit_for(cfg, "postgresql://unused@localhost/appdb")
        assert isinstance(schema_tk, expected_cls)
        assert schema_tk.data_catalog is TRUSTED_INTERNAL
        assert schema_tk.read_only is True
        assert schema_tk.allowed_schemas == ["public", "reporting"]
        assert schema_tk.primary_schema == "public"
        assert schema_tk.tables == ["public.orders"]
        assert await schema_tk._catalog_view() is None

    # introspect preserves a caller-injected toolkit unchanged (a default-deny toolkit stays denied without DB I/O).
    denied_injected_sql = SQLToolkit(dsn="postgresql://unused", allowed_schemas=["public"], primary_schema="public")
    search_spy = AsyncMock(return_value=[_meta("public", "orders")])
    introspect_spy = AsyncMock(return_value=_meta("public", "orders"))
    denied_injected_sql._search_in_database = search_spy  # type: ignore[method-assign]
    denied_injected_sql._introspect_table_full = introspect_spy  # type: ignore[method-assign]
    pg_cfg = SchemaSourceConfig(
        alias="src-pg",
        dialect="postgres",
        dsn_env="TEST_SCHEMA_DSN",
        allowed_schemas=["public"],
        tables=["public.orders"],
    )
    records, failed = await introspect(pg_cfg, "postgresql://unused", toolkit=denied_injected_sql)
    assert records == []
    assert "public.orders" in failed
    assert "CatalogAccessDenied" in failed["public.orders"]
    search_spy.assert_not_awaited()
    introspect_spy.assert_not_awaited()

    # 3. NavigatorToolkit passes TRUSTED_INTERNAL to PostgresToolkit and preserves read_only=False + tables.
    nav_cache = CachePartition("nav-trusted-test")
    await nav_cache.store_table_metadata(
        _crud_meta(
            "auth",
            "programs",
            columns=[
                {"name": "program_id", "type": "integer", "nullable": False},
                {"name": "program_slug", "type": "text", "nullable": False},
            ],
            primary_keys=["program_id"],
        )
    )
    nav = NavigatorToolkit(dsn="postgresql://unused", user_id=1, cache_partition=nav_cache)
    assert isinstance(nav, PostgresToolkit)
    assert nav.data_catalog is TRUSTED_INTERNAL
    assert nav.read_only is False
    assert nav.tables == NavigatorToolkit._NAVIGATOR_TABLES
    assert await nav._catalog_view() is None

    nav_conn = _fake_pg_conn(fetch_return=[{"program_id": 1, "program_slug": "epson"}])
    nav_rows = await nav.select_rows("auth.programs", where={"program_slug": "epson"}, conn=nav_conn)
    assert nav_rows == [{"program_id": 1, "program_slug": "epson"}]
    nav_conn.fetch.assert_awaited_once()
    nav_sql_rows = await nav.execute_sql("SELECT 1", conn=nav_conn, returning=True)
    assert nav_sql_rows == [{"program_id": 1, "program_slug": "epson"}]

    # 4 & 5. SemanticLayerToolkit and AccountingToolkit pass TRUSTED_INTERNAL only to default DatabaseQueryToolkit,
    # preserve caller-injected toolkits unchanged, and retain their existing governance pipeline.
    catalog = await _make_catalog(
        _table_entry("orders", "public.orders", tenant="epson", confidentiality=Confidentiality.INTERNAL),
    )
    injected_denied_dq = DatabaseQueryToolkit()
    injected_gated_dq = DatabaseQueryToolkit(data_catalog=catalog)
    denied_source_spy = MagicMock()
    injected_denied_dq.get_source = denied_source_spy  # type: ignore[method-assign]

    with TemporaryDirectory() as tmp_dir:
        models_dir = Path(tmp_dir)
        (models_dir / "orders.yml").write_text(
            (
                "models:\n"
                "  - name: orders\n"
                "    table: public.orders\n"
                "    columns: {id: INTEGER, amount: DECIMAL}\n"
                "    primary_key: [id]\n"
                "    dimensions:\n"
                "      - {name: order_id, kind: categorical, column: id}\n"
                "    metrics:\n"
                "      - {name: revenue, agg: sum, column: amount}\n"
                "    relationships: []\n"
            ),
            encoding="utf-8",
        )
        (models_dir / "orders.policy.yaml").write_text(
            "governed: true\n"
            "connection: semantic_test\n"
            "roles:\n"
            "  analyst: {metrics: [revenue], dimensions: [order_id], usage: [public.orders.id]}\n",
            encoding="utf-8",
        )
        fake_dataplane_guard = MagicMock()

        sl_default = SemanticLayerToolkit(
            models_dir=models_dir,
            dialect="duckdb",
            dataplane_guard=fake_dataplane_guard,
        )
        assert isinstance(sl_default._executor.toolkit, DatabaseQueryToolkit)
        assert sl_default._executor.toolkit.data_catalog is TRUSTED_INTERNAL
        assert await sl_default._executor.toolkit._gate("pg", "SELECT 1", None) == ("SELECT 1", None)
        # Existing governance pipeline stays intact and fails closed without a trusted semantic context.
        assert sl_default._pipeline is not None
        with pytest.raises(SemanticAccessError) as sl_err:
            await sl_default.list_models()
        assert sl_err.value.code == "context_required"

        sl_injected = SemanticLayerToolkit(
            models_dir=models_dir,
            dialect="duckdb",
            dataplane_guard=fake_dataplane_guard,
            database_toolkit=injected_denied_dq,
        )
        assert sl_injected._executor.toolkit is injected_denied_dq
        assert sl_injected._executor.toolkit.data_catalog is None
        with pytest.raises(CatalogAccessDenied):
            await sl_injected._executor.toolkit.execute_database_query("pg", "SELECT * FROM public.orders")
        denied_source_spy.assert_not_called()

        sl_gated = SemanticLayerToolkit(
            models_dir=models_dir,
            dialect="duckdb",
            dataplane_guard=fake_dataplane_guard,
            database_toolkit=injected_gated_dq,
        )
        assert sl_gated._executor.toolkit is injected_gated_dq
        assert sl_gated._executor.toolkit.data_catalog is catalog

        acct_default = AccountingToolkit(models_dir=models_dir, snapshot_manifests={})
        assert isinstance(acct_default._database.executor.toolkit, DatabaseQueryToolkit)
        assert acct_default._database.executor.toolkit.data_catalog is TRUSTED_INTERNAL
        assert await acct_default._database.executor.toolkit._gate("pg", "SELECT 1", None) == ("SELECT 1", None)

        acct_injected = AccountingToolkit(
            models_dir=models_dir,
            snapshot_manifests={},
            database_toolkit=injected_denied_dq,
        )
        assert acct_injected._database.executor.toolkit is injected_denied_dq
        assert acct_injected._database.executor.toolkit.data_catalog is None
        with pytest.raises(CatalogAccessDenied):
            await acct_injected._database.executor.toolkit.execute_database_query("pg", "SELECT * FROM public.orders")
        denied_source_spy.assert_not_called()

        acct_gated = AccountingToolkit(
            models_dir=models_dir,
            snapshot_manifests={},
            database_toolkit=injected_gated_dq,
        )
        assert acct_gated._database.executor.toolkit is injected_gated_dq
        assert acct_gated._database.executor.toolkit.data_catalog is catalog

    # Concurrent trusted and catalog-gated checks remain isolated.
    gated_sql = SQLToolkit(
        dsn="postgresql://unused", allowed_schemas=["public"], primary_schema="public", data_catalog=catalog
    )
    bind_caller(_pctx("alice", "epson"))
    trusted_view_a, trusted_view_b, gated_view = await asyncio.gather(
        adapter._toolkit._catalog_view(),
        nav._catalog_view(),
        gated_sql._catalog_view(),
    )
    assert trusted_view_a is None
    assert trusted_view_b is None
    assert gated_view is not None
    assert "public.orders" in gated_view.tables(driver="pg", connection_env=None)


def test_trusted_internal_exemption_sites_and_no_config_deserialization() -> None:
    """AC 44-45: only the 5 declared production sites pass TRUSTED_INTERNAL; config cannot deserialize it."""
    import ast
    from pathlib import Path

    from pydantic import ValidationError

    from parrot.tools.dataset_manager.config import DatasetManagerConfig
    from parrot_tools.querysource.config import QuerysourceToolkitConfig

    # Configuration models and DataCatalog.from_config never accept or deserialize TRUSTED_INTERNAL.
    for bad_value in (TRUSTED_INTERNAL, "TRUSTED_INTERNAL", {"trusted_internal": True}):
        with pytest.raises((ValidationError, ValueError, TypeError)):
            DataCatalog.from_config(bad_value)  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            DatasetManagerConfig.model_validate({"data_catalog": bad_value})
        with pytest.raises(ValidationError):
            QuerysourceToolkitConfig.model_validate({"data_catalog": bad_value})

    # AC 45: AST scan across every production source file under packages/*/src.
    repo_root = Path(__file__).resolve().parents[4]
    assert (repo_root / "packages").is_dir()

    def _is_trusted_name(node: ast.AST) -> bool:
        return (isinstance(node, ast.Name) and node.id == "TRUSTED_INTERNAL") or (
            isinstance(node, ast.Attribute) and node.attr == "TRUSTED_INTERNAL"
        )

    construction_sites: set[str] = set()
    for py_file in sorted(repo_root.glob("packages/*/src/**/*.py")):
        source = py_file.read_text(encoding="utf-8")
        if "TRUSTED_INTERNAL" not in source:
            continue
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(repo_root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if any(_is_trusted_name(kw.value) for kw in node.keywords) or any(
                    _is_trusted_name(arg) for arg in node.args
                ):
                    construction_sites.add(rel)
            elif isinstance(node, ast.Dict):
                for key, val in zip(node.keys, node.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value == "data_catalog" and _is_trusted_name(val):
                        construction_sites.add(rel)

    assert construction_sites == {
        "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py",
        "packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py",
        "packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py",
        "packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py",
        "packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py",
    }


@pytest.mark.asyncio
async def test_search_schema_finds_visible_tables_behind_hidden_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hidden top hits must not crowd the caller's tables out of a limited search."""
    from types import SimpleNamespace

    from parrot.bots.database.toolkits.sql import SQLToolkit

    tables = [SimpleNamespace(schema="public", tablename=f"hidden_{i}", completeness=1) for i in range(30)]
    tables.append(SimpleNamespace(schema="public", tablename="sales", completeness=1))

    async def _allowed(self):
        return {"public.sales"}

    async def _search(self, term, schema_name, limit):
        return tables[:limit]

    monkeypatch.setattr(SQLToolkit, "_allowed_catalog_tables", _allowed)
    monkeypatch.setattr(SQLToolkit, "_search_in_database", _search)
    toolkit = SQLToolkit.__new__(SQLToolkit)
    toolkit.allowed_schemas = ["public"]
    toolkit.cache_partition = None

    found = await SQLToolkit.search_schema(toolkit, "s", limit=5)

    assert [m.tablename for m in found] == ["sales"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query_raw", "cond_definition", "allowed"),
    [
        ("SELECT * FROM s.t", None, True),
        ("SELECT {fields} FROM s.t {where_cond}", None, True),
        ("SELECT {fields} FROM s.t {where_cond}", {"company_id": "string"}, False),
        ("SELECT * FROM s.t WHERE a=1 OR b=2", None, False),
        ("SELECT * FROM s.t WHERE a=1", None, True),
        ("SELECT a FROM s.t UNION SELECT a FROM s.u", None, False),
        ("SELECT * FROM s.t -- note", None, False),
    ],
)
async def test_forced_filter_must_survive_rendering(query_raw, cond_definition, allowed) -> None:
    """A tenant filter that the rendered statement drops or narrows is refused."""
    from querysource.models import QueryModel

    from parrot.datacatalog.confine import assert_filters_applied

    definition = QueryModel(
        query_slug="s", program_slug="p", provider="db", query_raw=query_raw, cond_definition=cond_definition or {}
    )
    forced = {"company_id": "acme"}
    if allowed:
        await assert_filters_applied(definition, forced, forced)
    else:
        with pytest.raises(CatalogAccessDenied):
            await assert_filters_applied(definition, forced, forced)
