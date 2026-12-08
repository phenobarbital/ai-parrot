"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.datacatalog.catalog import CatalogView, DataCatalog, set_default_clearance_resolver
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.models import CatalogAccessDenied, CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore


def _table_entry(
    name: str,
    table: str,
    *,
    tenant: str | None = None,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    category: str = "finance",
    driver: str = "pg",
    connection_env: str | None = "CATALOG_TEST_DSN",
    tenant_key: str | None = None,
    active: bool = True,
    metadata: dict[str, object] | None = None,
) -> CatalogEntry:
    """Build a validated table entry without credentials."""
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
                "permanent_filter": {"active": True},
                "metadata": metadata,
            },
            "connection_env": connection_env,
            "tenant_key": tenant_key,
            "is_active": active,
        }
    )


def _slug_entry(
    name: str,
    slug: str,
    *,
    tenant: str | None = None,
    source_tenant: str | None = None,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    category: str = "sales",
    tenant_key: str | None = None,
    active: bool = True,
) -> CatalogEntry:
    """Build a validated query-slug entry."""
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": category,
            "confidentiality": confidentiality,
            "payload": {"kind": "query_slug", "name": name, "slug": slug},
            "source_tenant": source_tenant,
            "tenant_key": tenant_key,
            "is_active": active,
        }
    )


async def _saved_store(*entries: CatalogEntry) -> InMemoryCatalogStore:
    """Persist independent copies of entries in the contract store."""
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    return store


@pytest.mark.asyncio
async def test_view_grant_tenant_clearance_intersection() -> None:
    """The view applies grant, membership, clearance, and active filters together."""
    visible = _slug_entry("epson_sales", "epson_sales", tenant="epson", category="finance")
    confidential = _slug_entry(
        "hisense_sales",
        "hisense_sales",
        tenant="hisense",
        category="finance",
        confidentiality=Confidentiality.CONFIDENTIAL,
    )
    other_tenant = _slug_entry("other_sales", "other_sales", tenant="other", category="finance")
    wrong_grant = _slug_entry("marketing", "marketing", tenant="epson", category="marketing")
    inactive = _slug_entry("inactive", "inactive", tenant="epson", category="finance", active=False)
    hidden_slug = _slug_entry("hidden", "catalogued_hidden", tenant="other", source_tenant="shared")
    store = await _saved_store(visible, confidential, other_tenant, wrong_grant, inactive, hidden_slug)
    resolver = MagicMock()
    resolver.clearance = AsyncMock(return_value=Confidentiality.INTERNAL)
    catalog = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), clearance=resolver)

    view = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    assert isinstance(view, CatalogView)
    assert [entry.exposed_name for entry in view.entries] == ["epson.epson_sales"]
    assert view.slug("epson_sales", source_tenant=None)[0].tenant == "epson"
    assert view.slug("catalogued_hidden", source_tenant="shared") == []
    assert view.is_catalogued_slug("catalogued_hidden", source_tenant="shared") is True


@pytest.mark.asyncio
async def test_view_tenant_shadows_global() -> None:
    """A fixed row shadows the global template for its tenant only."""
    global_sales = _slug_entry("sales", "global_sales", tenant_key="program_slug")
    epson_sales = _slug_entry("sales", "epson_sales", tenant="epson")
    store = await _saved_store(global_sales, epson_sales)
    catalog = DataCatalog(store)

    view = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    assert [(item.exposed_name, item.entry.payload.slug) for item in view.entries] == [
        ("epson.sales", "epson_sales"),
        ("hisense.sales", "global_sales"),
    ]


@pytest.mark.asyncio
async def test_view_exposed_names() -> None:
    """Single, multi-tenant, and agnostic entries use the specified public names."""
    template = _table_entry("sales", "public.sales", tenant_key="program_slug", connection_env=None)
    agnostic = _table_entry("regions", "public.regions", connection_env=None)
    store = await _saved_store(template, agnostic)
    catalog = DataCatalog(store)

    single = await catalog.resolve(CallerScope("one", frozenset({"epson"})))
    multiple = await catalog.resolve(CallerScope("many", frozenset({"epson", "hisense"})))
    no_tenants = await catalog.resolve(CallerScope("none", frozenset()))

    assert [item.exposed_name for item in single.entries] == ["regions", "sales"]
    assert [item.exposed_name for item in multiple.entries] == ["epson.sales", "hisense.sales", "regions"]
    assert [item.exposed_name for item in no_tenants.entries] == ["regions"]


@pytest.mark.asyncio
async def test_view_active_tenant_from_grant() -> None:
    """A grant tenant narrows membership and an invalid tenant empties the view."""
    template = _slug_entry("sales", "sales", tenant_key="program_slug")
    shared = _slug_entry("regions", "regions")
    store = await _saved_store(template, shared)
    caller = CallerScope("analyst", frozenset({"epson", "hisense"}))

    narrowed = await DataCatalog(store, grant=CatalogGrant(tenant="epson")).resolve(caller)
    denied = await DataCatalog(store, grant=CatalogGrant(tenant="other")).resolve(caller)

    assert [(item.exposed_name, item.tenant) for item in narrowed.entries] == [
        ("regions", None),
        ("sales", "epson"),
    ]
    assert denied.entries == ()


@pytest.mark.asyncio
async def test_authorize_sql() -> None:
    """SQL authorization is connection-scoped and tenant templates fail closed."""
    orders = _table_entry("orders", "public.orders", driver="postgresql", connection_env="DB_A")
    template = _table_entry(
        "sales",
        "public.sales",
        tenant_key="program_slug",
        connection_env="DB_A",
    )
    other_connection = _table_entry("secret", "public.secret", connection_env="DB_B")
    store = await _saved_store(orders, template, other_connection)
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    plain = "SELECT * FROM public.orders"
    assert view.authorize_sql(plain, driver="postgres", dialect="postgres", connection_env="DB_A") == plain
    cte = "WITH recent AS (SELECT * FROM public.orders) SELECT * FROM recent"
    assert view.authorize_sql(cte, driver="pg", dialect="postgres", connection_env="DB_A") == cte

    rewritten = view.authorize_sql(
        "SELECT * FROM public.sales",
        driver="pg",
        dialect="postgres",
        connection_env="DB_A",
    )
    assert "program_slug IN ('epson', 'hisense')" in rewritten

    denied_queries = (
        ("SELECT * FROM public.unknown", "DB_A"),
        ("SELECT * FROM public.secret", "DB_A"),
        ("SELECT * FROM database.public.orders", "DB_A"),
        ("SELECT * FROM public.orders; SELECT * FROM public.secret", "DB_A"),
        ("SELECT 1", "DB_A"),
        ("SELECT * FROM [", "DB_A"),
        ("SELECT program_slug FROM public.sales", "DB_A"),
        ("SELECT COUNT(*) FROM public.sales", "DB_A"),
        ("SELECT * FROM (SELECT * FROM public.sales) nested", "DB_A"),
        ("SELECT * FROM public.sales JOIN public.orders USING (program_slug)", "DB_A"),
    )
    for query, connection_env in denied_queries:
        with pytest.raises(PermissionError):
            view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=connection_env)

    with pytest.raises(PermissionError):
        view.authorize_sql(plain, driver="pg", dialect="postgres", connection_env="DB_B")


@pytest.mark.asyncio
async def test_datasources_resolve_env_and_filter(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Datasource materialization reads current secrets and returns independent copies."""
    template = _table_entry(
        "sales",
        "public.sales",
        tenant_key="program_slug",
        connection_env="CATALOG_PRESENT_DSN",
        metadata={"origin": "fixture"},
    )
    missing = _table_entry("missing", "public.missing", connection_env="CATALOG_MISSING_DSN")
    store = await _saved_store(template, missing)
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))
    secret = "postgresql://secret-value"
    monkeypatch.setenv("CATALOG_PRESENT_DSN", secret)
    monkeypatch.delenv("CATALOG_MISSING_DSN", raising=False)

    datasources = view.datasources()

    assert len(datasources) == 1
    source = datasources[0]
    assert source.name == "sales"
    assert source.dsn == secret
    assert source.permanent_filter == {"active": True, "program_slug": "epson"}
    assert source.metadata["origin"] == "fixture"
    assert source.metadata["catalog_entry_id"] is not None
    assert source.metadata["catalog_tenant"] == "epson"
    assert "CATALOG_MISSING_DSN" in caplog.text
    assert secret not in caplog.text

    original = view.entries[0].entry.payload
    assert original.dsn is None
    assert original.permanent_filter == {"active": True}
    source.permanent_filter["program_slug"] = "tampered"
    assert view.datasources()[0].permanent_filter["program_slug"] == "epson"


@pytest.mark.asyncio
async def test_catalog_cache_is_not_per_caller() -> None:
    """Callers share source rows while clearance and immutable views remain per call."""
    internal = _table_entry(
        "internal",
        "public.internal",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    store = MagicMock()
    store.list = AsyncMock(return_value=[internal])
    resolver = MagicMock()
    resolver.clearance = AsyncMock(
        side_effect=[Confidentiality.PUBLIC, Confidentiality.INTERNAL, Confidentiality.INTERNAL]
    )
    catalog = DataCatalog(store, clearance=resolver)
    caller = CallerScope("analyst", frozenset())

    public_view = await catalog.resolve(caller)
    internal_view = await catalog.resolve(caller)

    assert public_view.entries == ()
    assert [item.exposed_name for item in internal_view.entries] == ["internal"]
    assert store.list.await_count == 2

    catalog.invalidate()
    await catalog.resolve(caller)
    assert store.list.await_count == 4


@pytest.mark.asyncio
async def test_clearance_without_resolver() -> None:
    """Fixed local clearance applies only to authenticated callers; failures are public."""
    public = _table_entry("public", "public.public", connection_env=None)
    internal = _table_entry(
        "internal",
        "public.internal",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    store = await _saved_store(public, internal)
    catalog = DataCatalog(store)

    authenticated = await catalog.resolve(CallerScope("analyst", frozenset()))
    anonymous = await catalog.resolve(CallerScope.anonymous_caller())

    assert [item.exposed_name for item in authenticated.entries] == ["internal", "public"]
    assert [item.exposed_name for item in anonymous.entries] == ["public"]

    failing = MagicMock()
    failing.clearance = AsyncMock(side_effect=RuntimeError("PBAC unavailable"))
    failed_view = await DataCatalog(store, clearance=failing).resolve(CallerScope("analyst", frozenset()))
    assert [item.exposed_name for item in failed_view.entries] == ["public"]


def test_from_config_normalizes_supported_values() -> None:
    """Declarative config validates grants while preserving instances and None."""
    catalog = DataCatalog(InMemoryCatalogStore())

    assert DataCatalog.from_config(None) is None
    assert DataCatalog.from_config(catalog) is catalog
    configured = DataCatalog.from_config({"categories": ["finance"]})
    assert configured is not None
    assert configured.grant == CatalogGrant(categories=["finance"])
    with pytest.raises(ValueError):
        DataCatalog.from_config({"unknown": True})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "WITH users AS (SELECT * FROM public.orders) SELECT * FROM auth.users, users",
        "WITH secret AS (SELECT * FROM secret) SELECT * FROM secret, public.orders",
        "SELECT * FROM (WITH secret AS (SELECT 1) SELECT * FROM secret) a, secret, public.orders",
        "SELECT * FROM orders",
        'SELECT * FROM public."Orders"',
        "WITH x AS (DELETE FROM public.orders RETURNING *) SELECT * FROM x, public.orders",
        "SELECT * INTO public.orders FROM public.orders",
        "SELECT query_to_xml('select * from auth.users', true, true, '') FROM public.orders",
        "SELECT pg_catalog.pg_read_file('x') FROM public.orders",
        "SELECT * FROM public.orders, dblink('dsn', 'select 1') AS t(x int)",
        "SELECT * FROM public.orders UNION TABLE auth.users",
    ],
)
async def test_authorize_sql_denies_bypasses(query: str) -> None:
    """No CTE, quoting, write or function trick reaches data outside the view."""
    store = await _saved_store(_table_entry("orders", "public.orders", connection_env=None))
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))

    with pytest.raises(PermissionError):
        view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM PUBLIC.ORDERS;",
        "WITH a AS (SELECT * FROM public.orders), b AS (SELECT * FROM a) SELECT * FROM b",
        "WITH RECURSIVE r AS (SELECT * FROM public.orders UNION SELECT * FROM r) SELECT * FROM r",
        "SELECT * FROM public.orders WHERE id IN (WITH a AS (SELECT id FROM public.orders) SELECT id FROM a)",
        "SELECT count(*), date_part('year', created_at) FROM public.orders GROUP BY 2",
    ],
)
async def test_authorize_sql_allows_catalogued_reads(query: str) -> None:
    """Ordinary reads of a catalogued table are returned unchanged."""
    store = await _saved_store(_table_entry("orders", "public.orders", connection_env=None))
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))

    assert view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=None) == query


@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Keep anonymous, tenant-scoped, narrowed, and low-clearance views isolated."""
    regions = _table_entry("regions", "public.regions", connection_env=None)
    epson_orders = _table_entry(
        "orders",
        "public.orders",
        tenant="epson",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    hisense_ledger = _table_entry(
        "ledger",
        "finance.ledger",
        tenant="hisense",
        confidentiality=Confidentiality.CONFIDENTIAL,
        connection_env=None,
    )
    store = await _saved_store(regions, epson_orders, hisense_ledger)
    catalog = DataCatalog(store)

    anonymous = await catalog.resolve(CallerScope.anonymous_caller())
    epson = await catalog.resolve(CallerScope("epson-user", frozenset({"epson"})))
    multi_tenant = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))
    narrowed = await DataCatalog(store, grant=CatalogGrant(tenant="epson")).resolve(
        CallerScope("analyst", frozenset({"epson", "hisense"}))
    )

    assert [item.exposed_name for item in anonymous.entries] == ["regions"]
    assert [item.exposed_name for item in epson.entries] == ["orders", "regions"]
    assert [item.exposed_name for item in multi_tenant.entries] == ["epson.orders", "regions"]
    assert [item.exposed_name for item in narrowed.entries] == ["orders", "regions"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dialect", "query"),
    [
        ("mysql", "SELECT * FROM public.orders /*!UNION SELECT * FROM public.secret*/"),
        ("duckdb", "SELECT * FROM public.orders, read_csv('/etc/passwd')"),
        ("duckdb", "SELECT * FROM public.orders, read_parquet('/tmp/x')"),
        ("clickhouse", "SELECT * FROM public.orders WHERE 1 IN public.secret"),
        ("tsql", "SELECT * FROM public.orders SHUTDOWN"),
        ("postgres", "SELECT * FROM public.orders FOR UPDATE"),
        ("postgres", 'SELECT * FROM "public.orders"'),
    ],
)
async def test_authorize_sql_denies_review_bypasses(dialect: str, query: str) -> None:
    orders = _table_entry("orders", "public.orders", connection_env=None)
    view = await DataCatalog(await _saved_store(orders)).resolve(CallerScope.anonymous_caller())

    with pytest.raises(CatalogAccessDenied):
        view.authorize_sql(query, driver="pg", dialect=dialect, connection_env=None)


@pytest.mark.asyncio
async def test_tenant_entry_never_drops_a_shared_table_filter() -> None:
    """A tenant-owned entry without ``tenant_key`` only adds its owner to the filtered tenants."""
    template = _table_entry("orders", "public.orders", connection_env=None, tenant_key="program_slug")
    own = _table_entry(
        "epson_orders",
        "public.orders",
        tenant="epson",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    catalog = DataCatalog(await _saved_store(template, own))

    for tenants, absent in ((frozenset({"epson"}), "hisense"), (frozenset({"epson", "acme"}), "hisense")):
        view = await catalog.resolve(CallerScope("user", tenants))
        sql = view.authorize_sql("SELECT * FROM public.orders", driver="pg", dialect="postgres", connection_env=None)
        assert "program_slug IN" in sql
        assert absent not in sql


@pytest.mark.asyncio
async def test_default_clearance_resolver_applies_to_unconfigured_catalogs() -> None:
    secret = _table_entry(
        "pay", "public.pay", tenant="epson", confidentiality=Confidentiality.CONFIDENTIAL, connection_env=None
    )
    catalog = DataCatalog(await _saved_store(secret))
    caller = CallerScope("user", frozenset({"epson"}))
    resolver = AsyncMock()
    resolver.clearance.return_value = Confidentiality.CONFIDENTIAL

    assert not (await catalog.resolve(caller)).entries
    set_default_clearance_resolver(resolver)
    try:
        assert [item.exposed_name for item in (await catalog.resolve(caller)).entries] == ["pay"]
    finally:
        set_default_clearance_resolver(None)
