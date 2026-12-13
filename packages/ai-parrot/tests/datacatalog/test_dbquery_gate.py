"""Focused FEAT-988 acceptance tests for DatabaseQueryToolkit catalog gating."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.permission import PermissionContext, UserSession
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
from parrot.tools.databasequery.base import (
    ColumnMeta,
    MetadataResult,
    QueryResult,
    RowResult,
    TableMeta,
    ValidationResult,
)
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit


def _pctx(user_id: str, *programs: str) -> PermissionContext:
    """Build a PermissionContext carrying session program membership."""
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
    """Create a validated table catalog entry without persisted secrets."""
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


async def _make_catalog(*entries: CatalogEntry, grant: CatalogGrant | None = None) -> DataCatalog:
    """Populate an InMemoryCatalogStore and return a DataCatalog."""
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    return DataCatalog(store, grant=grant)


class _RecordingSource:
    """Recording fake AbstractDatabaseSource for verifying allowed and denied I/O."""

    def __init__(
        self,
        driver: str = "pg",
        *,
        default_credentials: dict[str, Any] | None = None,
        metadata_tables: list[TableMeta] | None = None,
    ) -> None:
        self.driver = driver
        self.default_credentials = default_credentials if default_credentials is not None else {"dsn": "pg://default"}
        self.metadata_tables = metadata_tables or []
        self.resolve_calls: list[dict[str, Any] | None] = []
        self.query_calls: list[tuple[dict[str, Any], str, dict[str, Any] | None]] = []
        self.query_row_calls: list[tuple[dict[str, Any], str, dict[str, Any] | None]] = []
        self.validate_calls: list[str] = []
        self.metadata_calls: list[tuple[dict[str, Any], list[str] | None]] = []
        self.test_connection_calls: list[dict[str, Any]] = []
        self.close = AsyncMock()

    async def resolve_credentials(self, credentials: dict[str, Any] | None) -> dict[str, Any]:
        """Record the raw credentials argument and fall back to default credentials when None."""
        self.resolve_calls.append(credentials)
        return credentials if credentials is not None else dict(self.default_credentials)

    async def query(
        self,
        credentials: dict[str, Any],
        sql: str,
        params: dict[str, Any] | None = None,
    ) -> QueryResult:
        """Record query execution and return a deterministic QueryResult."""
        self.query_calls.append((credentials, sql, params))
        return QueryResult(
            driver=self.driver,
            rows=[{"id": 1}],
            row_count=1,
            columns=["id"],
            execution_time_ms=1.0,
        )

    async def query_row(
        self,
        credentials: dict[str, Any],
        sql: str,
        params: dict[str, Any] | None = None,
    ) -> RowResult:
        """Record single-row query execution and return a deterministic RowResult."""
        self.query_row_calls.append((credentials, sql, params))
        return RowResult(
            driver=self.driver,
            row={"id": 1},
            found=True,
            execution_time_ms=1.0,
        )

    async def validate_query(self, query: str) -> ValidationResult:
        """Record syntax validation and return valid=True."""
        self.validate_calls.append(query)
        return ValidationResult(valid=True, dialect="postgres")

    async def get_metadata(
        self,
        credentials: dict[str, Any],
        tables: list[str] | None = None,
    ) -> MetadataResult:
        """Record metadata lookup and return configured tables (including uncatalogued decoys)."""
        self.metadata_calls.append((credentials, tables))
        return MetadataResult(
            driver=self.driver,
            tables=list(self.metadata_tables),
            raw={"secret_leak": "must-not-escape"},
        )

    async def test_connection(self, credentials: dict[str, Any]) -> bool:
        """Record connectivity test and report success."""
        self.test_connection_calls.append(credentials)
        return True

    @property
    def total_io_calls(self) -> int:
        """Total number of backend I/O calls recorded on this source."""
        return (
            len(self.resolve_calls)
            + len(self.query_calls)
            + len(self.query_row_calls)
            + len(self.validate_calls)
            + len(self.metadata_calls)
            + len(self.test_connection_calls)
        )


def _table_meta(schema: str | None, name: str) -> TableMeta:
    """Create a TableMeta fixture with a sample column."""
    return TableMeta(
        name=name,
        schema_name=schema,
        columns=[ColumnMeta(name="id", data_type="integer", primary_key=True)],
    )


@pytest.fixture(autouse=True)
def _reset_caller_context() -> None:
    """Start and end every test with an anonymous caller binding."""
    bind_caller(None)
    yield
    bind_caller(None)


@pytest.mark.asyncio
async def test_dbquery_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC 30-32: enforce credentials, driver, table, connection, RLS, metadata, and test_connection gates."""
    sales_dsn = "postgresql://svc:s3cr3t-sales@db-sales/app"
    analytics_dsn = "postgresql://svc:s3cr3t-analytics@db-analytics/app"
    monkeypatch.setenv("SALES_DSN", sales_dsn)
    monkeypatch.setenv("ANALYTICS_DSN", analytics_dsn)
    monkeypatch.delenv("UNSET_DSN", raising=False)

    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
        _table_entry(
            "customers",
            "public.customers",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
        _table_entry(
            "sales_tpl",
            "public.sales",
            tenant=None,
            tenant_key="program_slug",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
        _table_entry(
            "metrics",
            "public.metrics",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="ANALYTICS_DSN",
        ),
        _table_entry(
            "regions",
            "public.regions",
            tenant=None,
            confidentiality=Confidentiality.PUBLIC,
            connection_env=None,
        ),
        _table_entry(
            "shared_dup_a",
            "public.ambiguous",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
        _table_entry(
            "shared_dup_b",
            "public.ambiguous",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="ANALYTICS_DSN",
        ),
        _table_entry(
            "unset_tbl",
            "public.offline",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="UNSET_DSN",
        ),
        _table_entry(
            "hisense_secret",
            "public.secret_ledger",
            tenant="hisense",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
    )

    source = _RecordingSource(
        "pg",
        metadata_tables=[
            _table_meta("public", "orders"),
            _table_meta("public", "customers"),
            _table_meta("public", "sales"),
            _table_meta("public", "metrics"),
            _table_meta("public", "regions"),
            _table_meta("public", "secret_ledger"),
            _table_meta("public", "Orders"),
            _table_meta("private", "orders"),
        ],
    )
    toolkit = DatabaseQueryToolkit(data_catalog=catalog)
    get_source_spy = MagicMock(return_value=source)
    toolkit.get_source = get_source_spy  # type: ignore[method-assign]

    bind_caller(_pctx("alice", "epson"))

    # 1. AC 30: caller-supplied credentials (non-empty and empty dict) are refused before get_source.
    for bad_creds in ({"dsn": "postgresql://attacker/db"}, {}):
        with pytest.raises(CatalogAccessDenied):
            await toolkit.execute_database_query("pg", "SELECT * FROM public.orders", credentials=bad_creds)
        with pytest.raises(CatalogAccessDenied):
            await toolkit.fetch_database_row("pg", "SELECT * FROM public.orders", credentials=bad_creds)
        with pytest.raises(CatalogAccessDenied):
            await toolkit.get_table_metadata("pg", "public.orders", credentials=bad_creds)
        with pytest.raises(CatalogAccessDenied):
            await toolkit.get_database_metadata("pg", credentials=bad_creds)
    get_source_spy.assert_not_called()
    assert source.total_io_calls == 0

    # 2. AC 31: non-SQL and unknown drivers are refused before get_source on every gated method.
    for bad_driver in ("mongo", "mongodb", "influx", "elastic", "documentdb", "atlas", "unknown_driver"):
        with pytest.raises(CatalogAccessDenied):
            await toolkit.execute_database_query(bad_driver, "SELECT * FROM public.orders")
        with pytest.raises(CatalogAccessDenied):
            await toolkit.fetch_database_row(bad_driver, "SELECT * FROM public.orders")
        with pytest.raises(CatalogAccessDenied):
            await toolkit.validate_query(bad_driver, "SELECT * FROM public.orders")
        with pytest.raises(CatalogAccessDenied):
            await toolkit.get_table_metadata(bad_driver, "public.orders")
        with pytest.raises(CatalogAccessDenied):
            await toolkit.get_database_metadata(bad_driver)
    get_source_spy.assert_not_called()
    assert source.total_io_calls == 0

    # 3. AC 31 & mixed connections: foreign tables, unparseable SQL, DML, mixed connections,
    #    ambiguous multi-connection tables, and unset env vars are all denied before get_source.
    denied_queries = [
        ("SELECT * FROM public.secret_ledger", "secret_ledger"),
        ("SELECT * FROM public.unknown_table", "unknown_table"),
        ("SELECT * FROM public.orders JOIN public.metrics ON public.orders.id = public.metrics.id", "secret"),
        ("SELECT * FROM public.orders JOIN public.regions ON public.orders.id = public.regions.id", "secret"),
        ("SELECT * FROM public.ambiguous", "secret"),
        ("SELECT * FROM public.offline", "s3cr3t"),
        ("SELECT * FROM [", "["),
        ("SELECT * FROM public.orders; SELECT * FROM public.secret_ledger", "secret_ledger"),
        ("DROP TABLE public.orders", "secret"),
        ("DELETE FROM public.orders WHERE id = 1", "secret"),
        ("SELECT 1", "secret"),
    ]
    for bad_sql, forbidden_token in denied_queries:
        for coro in (
            toolkit.execute_database_query("pg", bad_sql),
            toolkit.fetch_database_row("pg", bad_sql),
            toolkit.validate_query("pg", bad_sql),
        ):
            with pytest.raises(CatalogAccessDenied) as exc_info:
                await coro
            assert forbidden_token not in str(exc_info.value)

    # Unset connection_env error names only the variable, never any secret.
    with pytest.raises(CatalogAccessDenied, match="UNSET_DSN"):
        await toolkit.execute_database_query("pg", "SELECT * FROM public.offline")

    # Foreign, ambiguous, and unset-env tables are denied in get_table_metadata without touching source.
    for bad_table in ("public.secret_ledger", "public.ambiguous", "public.offline"):
        with pytest.raises(CatalogAccessDenied) as exc_info:
            await toolkit.get_table_metadata("pg", bad_table)
        assert "secret_ledger" not in str(exc_info.value)

    # test_connection is denied under an active catalog without touching source.
    with pytest.raises(CatalogAccessDenied):
        await toolkit.test_connection("pg")

    get_source_spy.assert_not_called()
    assert source.total_io_calls == 0

    # 4. Allowed single-connection SQL (including driver alias and same-connection join) resolves
    #    server-side DSN from os.environ and applies add_row_limit.
    res = await toolkit.execute_database_query(
        "postgresql",
        "SELECT o.id FROM public.orders o JOIN public.customers c ON o.id = c.id",
        params={"min_id": 5},
        max_rows=50,
    )
    assert isinstance(res, QueryResult)
    assert res.row_count == 1
    assert source.resolve_calls[-1] == {"dsn": sales_dsn}
    last_creds, last_sql, last_params = source.query_calls[-1]
    assert last_creds == {"dsn": sales_dsn}
    assert "LIMIT 50" in last_sql
    assert last_params == {"min_id": 5}

    # Default connection (connection_env=None) passes None to resolve_credentials.
    row_res = await toolkit.fetch_database_row("pg", "SELECT * FROM public.regions", max_rows=1)
    assert isinstance(row_res, RowResult)
    assert row_res.found is True
    assert source.resolve_calls[-1] is None
    assert source.query_row_calls[-1][0] == {"dsn": "pg://default"}
    assert "LIMIT 1" in source.query_row_calls[-1][1]

    # Global template table injects tenant predicate and runs through QueryValidator + add_row_limit.
    tpl_res = await toolkit.execute_database_query("pg", "SELECT * FROM public.sales", max_rows=25)
    assert isinstance(tpl_res, QueryResult)
    tpl_creds, tpl_sql, _ = source.query_calls[-1]
    assert tpl_creds == {"dsn": sales_dsn}
    assert "program_slug IN ('epson')" in tpl_sql
    assert "LIMIT 25" in tpl_sql

    # validate_query passes authorized query to source.validate_query.
    val_res = await toolkit.validate_query("pg", "SELECT * FROM public.sales")
    assert isinstance(val_res, ValidationResult)
    assert val_res.valid is True
    assert "program_slug IN ('epson')" in source.validate_calls[-1]

    # get_table_metadata resolves single connection and exact-filters returned TableMeta.
    tbl_meta = await toolkit.get_table_metadata("pg", "public.orders")
    assert isinstance(tbl_meta, MetadataResult)
    assert [(t.schema_name, t.name) for t in tbl_meta.tables] == [("public", "orders")]
    assert tbl_meta.raw == {}
    assert source.resolve_calls[-1] == {"dsn": sales_dsn}

    # 5. AC 32: get_database_metadata lists only visible view tables, filters out decoys & case variants,
    #    skips unset env vars, and never returns hidden raw metadata.
    db_meta = await toolkit.get_database_metadata("pg")
    assert isinstance(db_meta, MetadataResult)
    assert db_meta.raw == {}
    discovered = {(t.schema_name, t.name) for t in db_meta.tables}
    assert ("public", "secret_ledger") not in discovered
    assert ("public", "Orders") not in discovered
    assert ("private", "orders") not in discovered
    assert discovered == {
        ("public", "orders"),
        ("public", "customers"),
        ("public", "sales"),
        ("public", "metrics"),
        ("public", "regions"),
    }

    # Explicit tables= filter intersects with view; hidden requested tables are omitted.
    subset_meta = await toolkit.get_database_metadata("pg", tables=["public.orders", "public.secret_ledger"])
    assert [(t.schema_name, t.name) for t in subset_meta.tables] == [("public", "orders")]

    # Requesting only a hidden table or calling with an empty view triggers zero source calls.
    calls_before_empty = len(source.metadata_calls)
    hidden_only = await toolkit.get_database_metadata("pg", tables=["public.secret_ledger"])
    assert hidden_only.tables == []
    assert len(source.metadata_calls) == calls_before_empty

    # Requesting only an entry whose connection_env is unset triggers zero source calls.
    unset_only_tk = DatabaseQueryToolkit(data_catalog=catalog)
    unset_spy = MagicMock(return_value=source)
    unset_only_tk.get_source = unset_spy  # type: ignore[method-assign]
    unset_meta = await unset_only_tk.get_database_metadata("pg", tables=["public.offline"])
    assert unset_meta.tables == []
    unset_spy.assert_not_called()

    # Direct _gate(driver, None, None): multi-connection view denies; single-connection view resolves env DSN.
    with pytest.raises(CatalogAccessDenied):
        await toolkit._gate("pg", None, None)

    single_env_catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
    )
    single_tk = DatabaseQueryToolkit(data_catalog=single_env_catalog)
    assert await single_tk._gate("pg", None, None) == (None, {"dsn": sales_dsn})

    # Anonymous caller sees only public entries (public.regions), never epson's INTERNAL tables.
    bind_caller(None)
    anon_meta = await toolkit.get_database_metadata("pg")
    assert [(t.schema_name, t.name) for t in anon_meta.tables] == [("public", "regions")]


@pytest.mark.asyncio
async def test_case_sensitive_relations_not_folded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Quoted mixed-case relations are distinct tables and are never matched by lower-casing."""
    monkeypatch.setenv("SALES_DSN", "postgresql://svc:pw@db/sales")
    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant=None,
            confidentiality=Confidentiality.PUBLIC,
            connection_env="SALES_DSN",
        ),
    )
    source = _RecordingSource(
        "pg",
        metadata_tables=[
            _table_meta("public", "orders"),
            _table_meta("public", "Orders"),
        ],
    )
    toolkit = DatabaseQueryToolkit(data_catalog=catalog)
    get_source_spy = MagicMock(return_value=source)
    toolkit.get_source = get_source_spy  # type: ignore[method-assign]

    # Quoted mixed-case SQL reference is denied before source resolution.
    with pytest.raises(CatalogAccessDenied):
        await toolkit.execute_database_query("pg", 'SELECT * FROM public."Orders"')
    with pytest.raises(CatalogAccessDenied):
        await toolkit.get_table_metadata("pg", "public.Orders")
    with pytest.raises(CatalogAccessDenied):
        await toolkit.get_table_metadata("pg", 'public."Orders"')
    get_source_spy.assert_not_called()

    # Discovery keeps only exact public.orders and drops public.Orders.
    meta = await toolkit.get_database_metadata("pg")
    assert [(t.schema_name, t.name) for t in meta.tables] == [("public", "orders")]


@pytest.mark.asyncio
async def test_no_catalog_denies_and_trusted_preserves_lifecycle() -> None:
    """Default data_catalog=None denies all data calls; TRUSTED_INTERNAL preserves args, DDL guard, and cleanup."""
    denied_tk = DatabaseQueryToolkit()
    denied_source_spy = MagicMock()
    denied_tk.get_source = denied_source_spy  # type: ignore[method-assign]

    for coro in (
        denied_tk.execute_database_query("pg", "SELECT 1"),
        denied_tk.fetch_database_row("pg", "SELECT 1"),
        denied_tk.validate_query("pg", "SELECT 1"),
        denied_tk.get_table_metadata("pg", "public.orders"),
        denied_tk.get_database_metadata("pg"),
        denied_tk.test_connection("pg"),
    ):
        with pytest.raises(CatalogAccessDenied, match="no data catalog configured"):
            await coro
    denied_source_spy.assert_not_called()

    # Invalid catalog config and string spoofing of the sentinel are rejected at construction time.
    with pytest.raises(ValueError):
        DatabaseQueryToolkit(data_catalog={"not_a_grant_field": True})
    with pytest.raises(ValueError):
        DatabaseQueryToolkit(data_catalog="TRUSTED_INTERNAL")

    # Declarative CatalogGrant and dict configs normalize into DataCatalog instances before tool exposure.
    grant_tk = DatabaseQueryToolkit(data_catalog=CatalogGrant(categories=["finance"]))
    assert isinstance(grant_tk.data_catalog, DataCatalog)
    assert grant_tk.data_catalog.grant == CatalogGrant(categories=["finance"])
    dict_tk = DatabaseQueryToolkit(data_catalog={"categories": ["finance"]})
    assert isinstance(dict_tk.data_catalog, DataCatalog)
    assert dict_tk.data_catalog.grant == CatalogGrant(categories=["finance"])

    # TRUSTED_INTERNAL preserves caller credentials, non-SQL drivers, test_connection,
    # QueryValidator DDL/DML checks, and source cleanup lifecycle.
    trusted_tk = DatabaseQueryToolkit(data_catalog=TRUSTED_INTERNAL)
    pg_source = _RecordingSource("pg", metadata_tables=[_table_meta("public", "anything")])
    mongo_source = _RecordingSource("mongo", metadata_tables=[_table_meta(None, "events")])
    trusted_tk._source_cache["pg"] = pg_source  # type: ignore[assignment]
    trusted_tk._source_cache["mongo"] = mongo_source  # type: ignore[assignment]

    explicit_creds = {"dsn": "postgresql://trusted/db"}
    conn_res = await trusted_tk.test_connection("pg", credentials=explicit_creds)
    assert conn_res == {"status": "success"}
    assert pg_source.resolve_calls[-1] == explicit_creds
    assert pg_source.test_connection_calls[-1] == explicit_creds

    exec_res = await trusted_tk.execute_database_query(
        "pg", "SELECT * FROM public.anything", credentials=explicit_creds
    )
    assert isinstance(exec_res, QueryResult)
    assert pg_source.query_calls[-1][0] == explicit_creds

    row_res = await trusted_tk.fetch_database_row("pg", "SELECT * FROM public.anything", credentials=explicit_creds)
    assert isinstance(row_res, RowResult)
    assert pg_source.query_row_calls[-1][0] == explicit_creds

    mongo_res = await trusted_tk.execute_database_query(
        "mongo", '{"status": "active"}', credentials={"host": "mongo.internal"}
    )
    assert isinstance(mongo_res, QueryResult)
    assert mongo_source.query_calls[-1][0] == {"host": "mongo.internal"}

    meta_res = await trusted_tk.get_database_metadata("pg", credentials=explicit_creds)
    assert [(t.schema_name, t.name) for t in meta_res.tables] == [("public", "anything")]

    # Existing QueryValidator DDL/DML safety checks still block destructive queries even when trusted.
    queries_before_ddl = len(pg_source.query_calls)
    rows_before_ddl = len(pg_source.query_row_calls)
    val_before_ddl = len(pg_source.validate_calls)

    ddl_exec = await trusted_tk.execute_database_query("pg", "DROP TABLE users")
    assert isinstance(ddl_exec, ValidationResult)
    assert ddl_exec.valid is False

    ddl_row = await trusted_tk.fetch_database_row("pg", "DELETE FROM users")
    assert isinstance(ddl_row, ValidationResult)
    assert ddl_row.valid is False

    ddl_val = await trusted_tk.validate_query("pg", "INSERT INTO users VALUES (1)")
    assert isinstance(ddl_val, ValidationResult)
    assert ddl_val.valid is False

    assert len(pg_source.query_calls) == queries_before_ddl
    assert len(pg_source.query_row_calls) == rows_before_ddl
    assert len(pg_source.validate_calls) == val_before_ddl

    # Source cleanup closes cached sources and clears cache.
    await trusted_tk.cleanup()
    pg_source.close.assert_awaited_once()
    mongo_source.close.assert_awaited_once()
    assert trusted_tk._source_cache == {}


@pytest.mark.asyncio
async def test_direct_call_equals_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Direct method calls and wrapped ToolkitTool calls enforce the exact same catalog decisions."""
    sales_dsn = "postgresql://svc:pw@db/epson"
    monkeypatch.setenv("SALES_DSN", sales_dsn)

    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
        _table_entry(
            "regions",
            "public.regions",
            tenant=None,
            confidentiality=Confidentiality.PUBLIC,
            connection_env=None,
        ),
        _table_entry(
            "secret",
            "public.secret",
            tenant="hisense",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="SALES_DSN",
        ),
    )
    source = _RecordingSource(
        "pg",
        metadata_tables=[
            _table_meta("public", "orders"),
            _table_meta("public", "regions"),
            _table_meta("public", "secret"),
        ],
    )
    toolkit = DatabaseQueryToolkit(data_catalog=catalog)
    toolkit.get_source = MagicMock(return_value=source)  # type: ignore[method-assign]

    tools = {tool.name: tool for tool in toolkit.get_tools()}
    exec_tool = tools["dq_execute_database_query"]
    row_tool = tools["dq_fetch_database_row"]
    validate_tool = tools["dq_validate_query"]
    table_meta_tool = tools["dq_get_table_metadata"]
    db_meta_tool = tools["dq_get_database_metadata"]
    test_conn_tool = tools["dq_test_connection"]

    epson_ctx = _pctx("alice", "epson")

    # Authenticated epson caller: wrapped tool call and direct call both succeed for public.orders.
    tool_exec_ok = await exec_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        _permission_context=epson_ctx,
    )
    assert tool_exec_ok.status == "success"
    assert isinstance(tool_exec_ok.result, dict)
    assert tool_exec_ok.result["row_count"] == 1
    assert source.query_calls[-1][0] == {"dsn": sales_dsn}

    bind_caller(epson_ctx)
    direct_exec_ok = await toolkit.execute_database_query("pg", "SELECT * FROM public.orders")
    assert isinstance(direct_exec_ok, QueryResult)
    assert direct_exec_ok.row_count == 1

    tool_row_ok = await row_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        _permission_context=epson_ctx,
    )
    assert tool_row_ok.status == "success"
    assert tool_row_ok.result["found"] is True

    tool_val_ok = await validate_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        _permission_context=epson_ctx,
    )
    assert tool_val_ok.status == "success"
    assert tool_val_ok.result["valid"] is True

    tool_tbl_ok = await table_meta_tool.execute(
        driver="pg",
        table="public.orders",
        _permission_context=epson_ctx,
    )
    assert tool_tbl_ok.status == "success"
    assert [t["name"] for t in tool_tbl_ok.result["tables"]] == ["orders"]

    tool_db_meta = await db_meta_tool.execute(driver="pg", _permission_context=epson_ctx)
    assert tool_db_meta.status == "success"
    assert {t["name"] for t in tool_db_meta.result["tables"]} == {"orders", "regions"}

    # Stale caller protection: anonymous tool call after epson rebinds to anonymous,
    # denying private public.orders with zero backend I/O while still allowing public.regions.
    io_before = source.total_io_calls
    tool_anon_denied = await exec_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        _permission_context=None,
    )
    assert tool_anon_denied.status == "error"
    assert source.total_io_calls == io_before

    with pytest.raises(CatalogAccessDenied):
        await toolkit.execute_database_query("pg", "SELECT * FROM public.orders")
    assert source.total_io_calls == io_before

    tool_anon_public = await exec_tool.execute(
        driver="pg",
        query="SELECT * FROM public.regions",
        _permission_context=None,
    )
    assert tool_anon_public.status == "success"

    direct_anon_public = await toolkit.execute_database_query("pg", "SELECT * FROM public.regions")
    assert isinstance(direct_anon_public, QueryResult)

    # Denied paths (credentials, foreign table, non-SQL, test_connection) fail identically on
    # wrapped tool calls and direct calls with zero backend I/O.
    io_before_denials = source.total_io_calls

    tool_creds_denied = await exec_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        credentials={"dsn": "postgresql://attacker/db"},
        _permission_context=epson_ctx,
    )
    assert tool_creds_denied.status == "error"
    bind_caller(epson_ctx)
    with pytest.raises(CatalogAccessDenied):
        await toolkit.execute_database_query(
            "pg",
            "SELECT * FROM public.orders",
            credentials={"dsn": "postgresql://attacker/db"},
        )

    tool_secret_denied = await row_tool.execute(
        driver="pg",
        query="SELECT * FROM public.secret",
        _permission_context=epson_ctx,
    )
    assert tool_secret_denied.status == "error"
    assert "secret" not in (tool_secret_denied.error or "")
    bind_caller(epson_ctx)
    with pytest.raises(CatalogAccessDenied):
        await toolkit.fetch_database_row("pg", "SELECT * FROM public.secret")

    tool_nonsql_denied = await validate_tool.execute(
        driver="mongo",
        query='{"find": "orders"}',
        _permission_context=epson_ctx,
    )
    assert tool_nonsql_denied.status == "error"
    with pytest.raises(CatalogAccessDenied):
        await toolkit.validate_query("mongo", '{"find": "orders"}')

    tool_tbl_denied = await table_meta_tool.execute(
        driver="pg",
        table="public.secret",
        _permission_context=epson_ctx,
    )
    assert tool_tbl_denied.status == "error"
    with pytest.raises(CatalogAccessDenied):
        await toolkit.get_table_metadata("pg", "public.secret")

    tool_conn_denied = await test_conn_tool.execute(driver="pg", _permission_context=epson_ctx)
    assert tool_conn_denied.status == "error"
    with pytest.raises(CatalogAccessDenied):
        await toolkit.test_connection("pg")

    assert source.total_io_calls == io_before_denials


@pytest.mark.asyncio
async def test_cross_path_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    """A wrapped caller cannot reuse a prior direct caller's connection authority."""
    sales_dsn = "postgresql://catalog-user@db/epson"
    monkeypatch.setenv("CROSS_PATH_DSN", sales_dsn)
    catalog = await _make_catalog(
        _table_entry(
            "orders",
            "public.orders",
            tenant="epson",
            confidentiality=Confidentiality.INTERNAL,
            connection_env="CROSS_PATH_DSN",
        )
    )
    source = _RecordingSource("pg")
    toolkit = DatabaseQueryToolkit(data_catalog=catalog)
    toolkit.get_source = MagicMock(return_value=source)  # type: ignore[method-assign]

    bind_caller(_pctx("epson-user", "epson"))
    direct = await toolkit.execute_database_query("pg", "SELECT * FROM public.orders")
    assert isinstance(direct, QueryResult)
    assert source.query_calls[-1][0] == {"dsn": sales_dsn}

    calls_before_denial = source.total_io_calls
    execute_tool = {tool.name: tool for tool in toolkit.get_tools()}["dq_execute_database_query"]
    denied = await execute_tool.execute(
        driver="pg",
        query="SELECT * FROM public.orders",
        _permission_context=_pctx("hisense-user", "hisense"),
    )
    assert denied.status == "error"
    assert source.total_io_calls == calls_before_denial


@pytest.mark.asyncio
async def test_database_query_tool_is_default_deny() -> None:
    """The single-tool form applies the same catalog gate as the toolkit."""
    from parrot.datacatalog.models import CatalogAccessDenied
    from parrot.tools.databasequery.tool import DatabaseQueryTool

    tool = DatabaseQueryTool()
    with pytest.raises(CatalogAccessDenied):
        await tool._catalog_gate("pg", "SELECT * FROM public.sales", None, None)

    gated = DatabaseQueryTool(data_catalog={"names": ["sales"]})
    with pytest.raises(CatalogAccessDenied):
        await gated._catalog_gate("pg", "SELECT * FROM public.sales", None, "postgresql://h/db")
