"""Focused FEAT-988 acceptance tests for DatabaseToolkit caller binding and SQLToolkit gating."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.database.agent import DatabaseAgent
from parrot.bots.database.cache import CachePartition
from parrot.bots.database.models import Completeness, QueryExecutionResponse, TableMetadata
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
