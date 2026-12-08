"""Focused FEAT-988 acceptance tests for the QuerySource catalog gate."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest

from parrot.datacatalog.catalog import CatalogView, DataCatalog
from parrot.datacatalog.caller import bind_caller
from parrot.datacatalog.models import (
    CatalogAccessDenied,
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    TRUSTED_INTERNAL,
)
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot_tools.querysource import _qs
from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
from parrot_tools.querysource.config import QuerysourceToolkitConfig
from parrot_tools.querysource.errors import TenantDeniedError
from parrot_tools.querysource.models import DashboardSource, SlugDetail
from parrot_tools.querysource.toolkit import QuerysourceToolkit
from parrot_tools.metrics.toolkit import MetricsToolkit

def _use_real_definition(fake_rows: dict) -> None:
    """Swap the stand-in row for a definition the real QuerySource parser can render."""
    from querysource.models import QueryModel

    fake_rows["epson_field_activity"] = QueryModel(
        query_slug="epson_field_activity",
        program_slug="epson",
        provider="db",
        query_raw="SELECT {fields} FROM epson.activity {where_cond}",
    )


def _caller(*tenants: str, anonymous: bool = True) -> MagicMock:
    caller = MagicMock()
    caller.anonymous = anonymous
    caller.effective_tenants.return_value = frozenset(tenants)
    return caller


def _resolved(*, fixed_tenant: str | None, effective_tenant: str | None, tenant_key: str | None = None) -> MagicMock:
    resolved = MagicMock()
    resolved.entry.tenant = fixed_tenant
    resolved.entry.tenant_key = tenant_key
    resolved.tenant = effective_tenant
    return resolved


def _view(*matches: MagicMock, catalogued: bool = False) -> MagicMock:
    view = MagicMock(spec=CatalogView)
    view.slug.return_value = list(matches)
    view.is_catalogued_slug.return_value = catalogued
    return view


def _data_catalog(view: CatalogView) -> DataCatalog:
    catalog = DataCatalog(MagicMock())
    catalog.resolve = AsyncMock(return_value=view)
    return catalog


def _slug_entry(
    name: str,
    slug: str,
    *,
    tenant: str | None = None,
    tenant_key: str | None = None,
) -> CatalogEntry:
    """Build a public query-slug catalog entry without credentials."""
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": "finance",
            "confidentiality": Confidentiality.PUBLIC,
            "payload": {"kind": "query_slug", "name": name, "slug": slug},
            "tenant_key": tenant_key,
        }
    )


async def _catalog_with(*entries: CatalogEntry) -> DataCatalog:
    """Create a real in-memory catalog containing independent entry copies."""
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    return DataCatalog(store)


class _QuerysourceExceptions:
    """Minimal QuerySource exception module used by deterministic execution fakes."""

    class QueryException(Exception):
        """Base query failure."""

    class SlugNotFound(QueryException):
        """Missing query slug."""

    class DataNotFound(QueryException):
        """Empty query result."""


@pytest.mark.asyncio
async def test_slug_gate_matrix(patched_qs, monkeypatch, caplog) -> None:
    """Cover default denial, trusted access, visibility, and migration fallback."""
    denied = SlugCatalog("postgres://fake", TenantGuard(["epson"]))
    with pytest.raises(CatalogAccessDenied):
        await denied.get_allowed("epson_field_activity")
    assert patched_qs["get"] == []

    trusted = SlugCatalog(
        "postgres://fake",
        TenantGuard(["epson"]),
        data_catalog=TRUSTED_INTERNAL,
    )
    assert (await trusted.get_allowed("epson_field_activity")).program_slug == "epson"
    with pytest.raises(TenantDeniedError):
        await SlugCatalog(
            "postgres://fake",
            TenantGuard(["pokemon"]),
            data_catalog=TRUSTED_INTERNAL,
        ).get_allowed("epson_field_activity")

    caller = _caller("epson")
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    visible_view = _view(_resolved(fixed_tenant="epson", effective_tenant="epson"), catalogued=True)
    data_catalog = _data_catalog(visible_view)
    visible = SlugCatalog("postgres://fake", TenantGuard(["epson"]), data_catalog=data_catalog)
    assert (await visible.get_allowed("epson_field_activity")).slug == "epson_field_activity"

    hidden_view = _view(catalogued=True)
    data_catalog.resolve.return_value = hidden_view
    hidden = SlugCatalog(
        "postgres://fake",
        TenantGuard(["epson"]),
        data_catalog=data_catalog,
        allow_uncataloged=True,
    )
    with pytest.raises(CatalogAccessDenied):
        await hidden.get_allowed("epson_field_activity")

    uncatalogued_view = _view(catalogued=False)
    data_catalog.resolve.return_value = uncatalogued_view
    without_fallback = SlugCatalog("postgres://fake", TenantGuard(["epson"]), data_catalog=data_catalog)
    with pytest.raises(CatalogAccessDenied):
        await without_fallback.get_allowed("epson_field_activity")

    with_fallback = SlugCatalog(
        "postgres://fake",
        TenantGuard(["epson"]),
        data_catalog=data_catalog,
        allow_uncataloged=True,
    )
    assert (await with_fallback.get_allowed("epson_field_activity")).program_slug == "epson"
    assert "slug=epson_field_activity program=epson" in caplog.text


@pytest.mark.asyncio
async def test_slug_list_filtered(patched_qs, monkeypatch) -> None:
    """Filter public and tenant listings before applying the caller's limit."""
    caller = _caller("pokemon")
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    visible = _resolved(fixed_tenant="pokemon", effective_tenant="pokemon")
    view = _view(catalogued=True)
    view.slug.side_effect = lambda slug, *, source_tenant: [visible] if slug == "pokemon_all_fso_odoo_new" else []
    data_catalog = _data_catalog(view)
    catalog = SlugCatalog("postgres://fake", TenantGuard(None), data_catalog=data_catalog)

    records = await catalog.list(search=None, program=None, limit=1)
    assert [record.slug for record in records] == ["pokemon_all_fso_odoo_new"]
    data_catalog.resolve.assert_awaited_once_with(caller)

    tenant_record = MagicMock(slug="tenant_slug", program_slug="acme", description=None)
    tenant_view = _view(_resolved(fixed_tenant="acme", effective_tenant="acme"), catalogued=True)
    tenant_view.slug.return_value = [_resolved(fixed_tenant="acme", effective_tenant="acme")]
    data_catalog.resolve.return_value = tenant_view
    caller.effective_tenants.return_value = frozenset({"acme"})
    catalog._list_tenant = AsyncMock(return_value=[tenant_record])

    tenant_records = await catalog.list(search=None, program=None, limit=10, tenant="acme")
    assert tenant_records == [tenant_record]
    catalog._list_tenant.assert_awaited_once_with(search=None, program=None, limit=10, tenant="acme")


@pytest.mark.asyncio
async def test_slug_tenant_is_program_slug(monkeypatch) -> None:
    """Use the record's program, never its name prefix, and bind template conditions locally."""
    caller = _caller("epson", "pokemon")
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    mismatched_view = _view(_resolved(fixed_tenant="epson", effective_tenant="epson"), catalogued=True)
    data_catalog = _data_catalog(mismatched_view)
    catalog = SlugCatalog("postgres://fake", TenantGuard(["epson", "pokemon"]), data_catalog=data_catalog)
    catalog.get = AsyncMock(return_value=MagicMock(slug="epson_x", program_slug="pokemon"))

    with pytest.raises(CatalogAccessDenied):
        await catalog.get_allowed("epson_x")

    data_catalog.resolve.return_value = _view(catalogued=False)
    migration = SlugCatalog(
        "postgres://fake",
        TenantGuard(["epson"]),
        data_catalog=data_catalog,
        allow_uncataloged=True,
    )
    migration.get = AsyncMock(return_value=MagicMock(slug="epson_x", program_slug="pokemon"))
    with pytest.raises((CatalogAccessDenied, TenantDeniedError)):
        await migration.get_allowed("epson_x")

    epson_template = _resolved(fixed_tenant=None, effective_tenant="epson", tenant_key="program_slug")
    pokemon_template = _resolved(fixed_tenant=None, effective_tenant="pokemon", tenant_key="program_slug")
    data_catalog.resolve.return_value = _view(epson_template, pokemon_template, catalogued=True)
    template = SlugCatalog(
        "postgres://fake",
        TenantGuard(["epson", "pokemon"]),
        data_catalog=data_catalog,
    )
    template.get = AsyncMock(return_value=MagicMock(slug="shared_sales", program_slug="epson"))
    await template.get_allowed("shared_sales")
    forced = template.forced_tenant_conditions("shared_sales", tenant=None)
    assert forced == {"program_slug": ["epson", "pokemon"]}
    forced["program_slug"].append("mutated")
    assert template.forced_tenant_conditions("shared_sales", tenant=None) == {"program_slug": ["epson", "pokemon"]}

    data_catalog.resolve.return_value = _view(catalogued=True)
    with pytest.raises(CatalogAccessDenied):
        await template.get_allowed("shared_sales")
    with pytest.raises(CatalogAccessDenied):
        template.forced_tenant_conditions("shared_sales", tenant=None)


@pytest.mark.asyncio
async def test_model_tenant_argument_checked(monkeypatch) -> None:
    """Reject a model-selected tenant before either tenant-store read path."""
    caller = _caller("epson", "acme", anonymous=False)
    caller.effective_tenants.side_effect = lambda grant=None: (
        frozenset({grant}) if grant else frozenset({"epson", "acme"})
    )
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    data_catalog = _data_catalog(_view(catalogued=True))
    data_catalog.grant = MagicMock(tenant="epson")
    catalog = SlugCatalog("postgres://fake", TenantGuard(["epson"]), data_catalog=data_catalog)
    catalog._get_tenant = AsyncMock()
    catalog._list_tenant = AsyncMock()

    with pytest.raises(CatalogAccessDenied):
        await catalog.get_allowed("secret", tenant="acme")
    with pytest.raises(CatalogAccessDenied):
        await catalog.list(search=None, program=None, limit=10, tenant="acme")

    catalog._get_tenant.assert_not_awaited()
    catalog._list_tenant.assert_not_awaited()
    data_catalog.resolve.assert_not_awaited()


def test_allow_uncataloged_requires_programs() -> None:
    """Refuse the migration exception without a bounded program allowlist."""
    with pytest.raises(ValueError, match="requires configured programs"):
        SlugCatalog("postgres://fake", TenantGuard(None), allow_uncataloged=True)

    with pytest.raises(ValueError, match="requires configured programs"):
        QuerysourceToolkit(dsn="postgres://fake", allow_uncataloged=True)

    with pytest.raises(ValueError, match="requires configured programs"):
        QuerysourceToolkitConfig(allow_uncataloged=True)


def test_querysource_config_accepts_grants_but_not_trusted_substitutes() -> None:
    """Declarative config accepts grants while the code-only sentinel remains inexpressible."""
    grant = CatalogGrant(categories=["finance"])
    config = QuerysourceToolkitConfig(data_catalog=grant, programs=["epson"], allow_uncataloged=True)

    assert config.data_catalog == grant
    assert config.allow_uncataloged is True
    for substitute in (TRUSTED_INTERNAL, "TRUSTED_INTERNAL"):
        with pytest.raises(ValueError):
            QuerysourceToolkitConfig(data_catalog=substitute)


@pytest.mark.asyncio
async def test_no_catalog_denies_and_trusted_identity_passes(patched_qs) -> None:
    """Default construction denies before a backend read; the exact trusted sentinel preserves legacy access."""
    denied = QuerysourceToolkit(dsn="postgres://fake")
    with pytest.raises(CatalogAccessDenied, match="no data catalog"):
        await denied.list_slugs()

    trusted = QuerysourceToolkit(dsn="postgres://fake", data_catalog=TRUSTED_INTERNAL)
    records = await trusted.list_slugs()

    assert {record.slug for record in records} == {"epson_field_activity", "pokemon_all_fso_odoo_new"}
    assert trusted.data_catalog is TRUSTED_INTERNAL


@pytest.mark.asyncio
async def test_forced_catalog_conditions_win_on_execution_and_linked_sources(
    patched_qs, fake_rows, monkeypatch
) -> None:
    """Catalog tenant conditions override configured values on direct and linked execution descriptors."""
    _use_real_definition(fake_rows)
    state: dict[str, object] = {}

    class FakeQS:
        """Recording query executor."""

        def __init__(self, **kwargs: object) -> None:
            state.update(kwargs)

        async def query(self, output_format: str | None = None) -> tuple[pd.DataFrame, None]:
            return pd.DataFrame({"visits": [1]}), None

        async def close(self) -> None:
            return None

    monkeypatch.setattr(_qs, "QS", FakeQS)
    monkeypatch.setattr(_qs, "get_exceptions", lambda: _QuerysourceExceptions)
    bind_caller(None)
    catalog = await _catalog_with(_slug_entry("field_activity", "epson_field_activity", tenant_key="program_slug"))
    toolkit = QuerysourceToolkit(
        dsn="postgres://fake",
        programs=["epson"],
        data_catalog=catalog,
        forced_conditions={"program_slug": ["configured"], "stable": True},
    )

    await toolkit.execute_slug("epson_field_activity")

    assert state["conditions"]["program_slug"] == ["epson"]
    assert state["conditions"]["stable"] is True

    await toolkit._catalog.get_allowed("epson_field_activity")
    detail = SlugDetail(
        slug="epson_field_activity",
        program_slug="epson",
        provider="db",
        is_multiquery=False,
        is_cached=False,
        cache_timeout=0,
    )
    source = toolkit._build_linked_source(
        DashboardSource(slug="epson_field_activity"),
        detail,
        key="activity",
    )

    assert source.conditions["program_slug"] == ["epson"]
    assert source.conditions["stable"] is True
    assert set(source.locked) == {"program_slug", "stable"}


@pytest.mark.asyncio
async def test_pipeline_forced_conditions_and_non_slug_nodes_fail_closed(
    patched_qs, fake_rows, monkeypatch
) -> None:
    """Nested slugs carry catalog conditions, while raw/file/external nodes require trusted construction."""
    _use_real_definition(fake_rows)
    state: dict[str, object] = {}

    class FakeMultiQS:
        """Recording MultiQuery executor."""

        def __init__(self, **kwargs: object) -> None:
            state.update(kwargs)

        async def query(self) -> tuple[dict[str, pd.DataFrame], dict[str, object]]:
            return {"result": pd.DataFrame({"visits": [1]})}, {}

    monkeypatch.setattr(_qs, "MultiQS", FakeMultiQS)
    monkeypatch.setattr(_qs, "get_exceptions", lambda: _QuerysourceExceptions)
    bind_caller(None)
    catalog = await _catalog_with(_slug_entry("field_activity", "epson_field_activity", tenant_key="program_slug"))
    toolkit = QuerysourceToolkit(
        dsn="postgres://fake",
        programs=["epson"],
        data_catalog=catalog,
        forced_conditions={"program_slug": ["configured"]},
    )
    toolkit._destination_names = AsyncMock(return_value=set())

    await toolkit.run_multiquery(pipeline={"queries": {"activity": {"slug": "epson_field_activity"}}})

    # MultiQS reads conditions by step name, so the tenant filter must sit under the step.
    assert state["conditions"]["activity"] == {"program_slug": ["epson"]}

    step = {"slug": "epson_field_activity"}
    for pipeline, conditions in (
        ({"queries": {"activity": {**step, "program_slug": "hisense"}}}, None),
        ({"queries": {"activity": {**step, "filter": {"program_slug": "hisense"}}}}, None),
        ({"queries": {"activity": step}}, {"activity": {"filter": {"program_slug": "hisense"}}}),
        ({"queries": {"activity": step}}, {"activity": {"query": "select * from secrets"}}),
        ({"queries": {"epson_field_activity": {}}}, {"epson_field_activity": {"slug": "secret_slug"}}),
        ({"queries": {"activity": step}}, {"activity": {"remote": True, "worker": "evil:8888"}}),
    ):
        state.clear()
        with pytest.raises(CatalogAccessDenied):
            await toolkit.run_multiquery(pipeline=pipeline, conditions=conditions)
        assert not state

    for key, value in (("pre-hook", "delete from x"), ("remote", True), ("worker", "h:1"), ("tenant", "hisense")):
        validation = await toolkit._policy_check({"queries": {"activity": {**step, key: value}}})
        assert key in {issue.field for issue in validation.issues}

    denied = QuerysourceToolkit(
        dsn="postgres://fake",
        data_catalog=catalog,
        allow_raw_sql=True,
        allow_external_sources=True,
    )
    denied._destination_names = AsyncMock(return_value=set())
    trusted = QuerysourceToolkit(
        dsn="postgres://fake",
        data_catalog=TRUSTED_INTERNAL,
        allow_raw_sql=True,
        allow_external_sources=True,
    )
    trusted._destination_names = AsyncMock(return_value=set())
    pipelines = (
        ({"queries": {"raw": {"query": "select 1"}}}, "query"),
        ({"files": {"input": "rows.csv"}}, "files"),
        ({"sources": [{"input": {"kind": "external"}}]}, "sources"),
    )
    for pipeline, denied_field in pipelines:
        validation = await denied._policy_check(pipeline)
        trusted_validation = await trusted._policy_check(pipeline)
        assert denied_field in {issue.field for issue in validation.issues}
        assert trusted_validation.valid is True


@pytest.mark.asyncio
async def test_anonymous_tool_call_rebinds_and_preserves_configured_tenants(patched_qs) -> None:
    """The wrapped path rebinds missing context and retains configured anonymous tenant scope."""
    catalog = await _catalog_with(_slug_entry("field_activity", "epson_field_activity", tenant="epson"))
    toolkit = QuerysourceToolkit(dsn="postgres://fake", programs=["epson"], data_catalog=catalog)
    list_tool = toolkit.get_tool("qs_list_slugs")

    wrapped = await list_tool.execute(_permission_context=None)
    direct = await toolkit.list_slugs()

    assert wrapped.status == "success"
    assert [record["slug"] for record in wrapped.result] == ["epson_field_activity"]
    assert [record.slug for record in direct] == ["epson_field_activity"]


@pytest.mark.asyncio
async def test_cross_path_matrix(patched_qs, monkeypatch) -> None:
    """Reject a catalogued slug when its retrieved tenant does not match the view."""
    caller = _caller("epson", anonymous=False)
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    data_catalog = _data_catalog(_view(_resolved(fixed_tenant="epson", effective_tenant="epson"), catalogued=True))
    catalog = SlugCatalog("postgres://fake", TenantGuard(["epson"]), data_catalog=data_catalog)
    catalog.get = AsyncMock(return_value=MagicMock(slug="shared_sales", program_slug="hisense"))

    with pytest.raises((CatalogAccessDenied, TenantDeniedError)):
        await catalog.get_allowed("shared_sales")

    data_catalog.resolve.assert_awaited_once_with(caller)


@pytest.mark.asyncio
async def test_metrics_toolkit_internal_querysource_is_gated(patched_qs, monkeypatch) -> None:
    """Bind every metrics caller before direct QuerySource access without replacing its catalog."""
    executed: list[str] = []

    class FakeQS:
        """Record only data-query executions that passed catalog authorization."""

        def __init__(self, *, slug: str, **kwargs: object) -> None:
            self.slug = slug

        async def query(self, output_format: str | None = None) -> tuple[pd.DataFrame, None]:
            executed.append(self.slug)
            return pd.DataFrame({"visits": [1]}), None

        async def close(self) -> None:
            return None

    def permission_context(user_id: str, *programs: str) -> MagicMock:
        """Build the permission fields consumed by ``CallerScope``."""
        session = MagicMock(
            user_id=user_id,
            tenant_id=programs[0] if len(programs) == 1 else user_id,
            roles=frozenset({"analyst"}),
            metadata={"programs": list(programs)},
        )
        return MagicMock(session=session)

    monkeypatch.setattr(_qs, "QS", FakeQS)
    monkeypatch.setattr(_qs, "get_exceptions", lambda: _QuerysourceExceptions)
    catalog = await _catalog_with(_slug_entry("field_activity", "epson_field_activity", tenant="epson"))
    metrics = MetricsToolkit(
        default_tenant="epson",
        querysource_kwargs={
            "dsn": "postgres://fake",
            "programs": ["epson"],
            "data_catalog": catalog,
        },
    )
    querysource = metrics._get_querysource()

    assert querysource.data_catalog is catalog
    assert querysource.data_catalog is not TRUSTED_INTERNAL

    await metrics._pre_execute(
        "query_metric",
        _permission_context=permission_context("epson-user", "epson"),
    )
    assert (await querysource.execute_slug("epson_field_activity")).status == "success"

    await metrics._pre_execute(
        "query_metric",
        _permission_context=permission_context("hisense-user", "hisense"),
    )
    with pytest.raises(CatalogAccessDenied):
        await querysource.execute_slug("epson_field_activity")
    assert executed == ["epson_field_activity"]

    await metrics._pre_execute("query_metric", _permission_context=None)
    assert (await querysource.execute_slug("epson_field_activity")).status == "success"

    release = asyncio.Event()
    authenticated_ready = asyncio.Event()
    anonymous_ready = asyncio.Event()

    async def concurrent_call(permission: MagicMock | None, ready: asyncio.Event) -> str:
        """Pause after caller binding so concurrent executions overlap deterministically."""
        await metrics._pre_execute("query_metric", _permission_context=permission)
        ready.set()
        await release.wait()
        try:
            return (await querysource.execute_slug("epson_field_activity")).status
        except CatalogAccessDenied:
            return "denied"

    authenticated = asyncio.create_task(
        concurrent_call(permission_context("hisense-user", "hisense"), authenticated_ready)
    )
    anonymous = asyncio.create_task(concurrent_call(None, anonymous_ready))
    await asyncio.gather(authenticated_ready.wait(), anonymous_ready.wait())
    release.set()

    assert await asyncio.gather(authenticated, anonymous) == ["denied", "success"]
    assert executed == ["epson_field_activity"] * 3
    assert len(patched_qs["get"]) == 5


def test_querysource_template_defaults_are_fail_closed() -> None:
    """The shipped MCP template documents migration without enabling write or raw SQL."""
    repository = Path(__file__).resolve().parents[4]
    template = (repository / "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml").read_text()

    assert "allow_write: false" in template
    assert "allow_raw_sql: false" in template
    assert "# data_catalog: {categories: [finance]}" in template
    assert "# programs: [epson]" in template
    assert "# allow_uncataloged: true" in template


@pytest.mark.parametrize(
    "request_conditions",
    [
        {"filter": {"program_slug": "other"}},
        {"filter": {"program_slug!": "x"}},
        {"filter": {"s.program_slug": "other"}},
        {"where_cond": {"program_slug": "other"}},
        {"filter_options": {"program_slug": "other"}},
        {"node": {"conditions": {"program_slug": "other"}}},
        {"fields": ["(SELECT passwd FROM auth.users LIMIT 1) AS x"]},
        {"grouping": ["(SELECT 1 FROM secret.t)"]},
        {"ordering": "(SELECT 1 FROM secret.t)"},
    ],
)
def test_model_request_cannot_override_tenant_or_inject_sql(request_conditions) -> None:
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
    with pytest.raises(CatalogAccessDenied):
        toolkit._assert_model_request(request_conditions, ["program_slug"])


def test_model_request_allows_plain_columns() -> None:
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
    toolkit._assert_model_request(
        {"filter": {"region": "north"}, "fields": ["region", "s.total"], "ordering": ["total desc"]},
        ["program_slug"],
    )


@pytest.mark.asyncio
async def test_unfilterable_slug_never_runs_under_a_tenant_template(monkeypatch) -> None:
    """Raw and non-SQL definitions ignore conditions, so a tenant template over them is denied."""
    caller = _caller("epson")
    monkeypatch.setattr("parrot_tools.querysource.catalog.current_caller", lambda _: caller)
    template = _resolved(fixed_tenant=None, effective_tenant="epson", tenant_key="program_slug")
    catalog = SlugCatalog(
        "postgres://fake", TenantGuard(["epson"]), data_catalog=_data_catalog(_view(template, catalogued=True))
    )

    for record in (
        MagicMock(slug="s", program_slug="epson", provider="db", is_raw=True, is_multiquery=False),
        MagicMock(slug="s", program_slug="epson", provider="rest", is_raw=False, is_multiquery=False),
    ):
        catalog.get = AsyncMock(return_value=record)
        with pytest.raises(CatalogAccessDenied):
            await catalog.get_allowed("s")


@pytest.mark.asyncio
async def test_operator_forced_conditions_reach_every_multiquery_step(patched_qs) -> None:
    """MultiQS reads conditions by step name, so operator filters are placed under each step."""
    toolkit = QuerysourceToolkit(dsn="postgres://fake", data_catalog=TRUSTED_INTERNAL, forced_conditions={"region": "x"})
    pipeline = {"queries": {"a": {"slug": "epson_field_activity"}, "b": {"slug": "epson_field_activity"}}}

    payload = toolkit._apply_step_filters({"region": "x"}, pipeline, {}, {})
    assert payload["a"] == {"region": "x"}
    assert payload["b"] == {"region": "x"}

    pipeline["queries"]["a"]["region"] = "y"
    with pytest.raises(CatalogAccessDenied):
        toolkit._apply_step_filters({"region": "x"}, pipeline, {}, {})


async def _pipeline_toolkit(fake_rows, monkeypatch, **toolkit_args):
    """A tenant-filtered slug with a ``{since}`` placeholder, and the conditions MultiQS receives."""
    from querysource.models import QueryModel

    fake_rows["epson_field_activity"] = QueryModel(
        query_slug="epson_field_activity",
        program_slug="epson",
        provider="db",
        query_raw="SELECT * FROM epson.activity WHERE d >= {since} {and_cond}",
        cond_definition={"since": "literal"},
    )
    state: dict[str, object] = {}

    class FakeMultiQS:
        def __init__(self, **kwargs: object) -> None:
            state.update(kwargs)

        async def query(self) -> tuple[dict[str, pd.DataFrame], dict[str, object]]:
            return {"result": pd.DataFrame({"visits": [1]})}, {}

    monkeypatch.setattr(_qs, "MultiQS", FakeMultiQS)
    monkeypatch.setattr(_qs, "get_exceptions", lambda: _QuerysourceExceptions)
    bind_caller(None)
    catalog = await _catalog_with(_slug_entry("field_activity", "epson_field_activity", tenant_key="program_slug"))
    toolkit = QuerysourceToolkit(dsn="postgres://fake", programs=["epson"], data_catalog=catalog, **toolkit_args)
    toolkit._destination_names = AsyncMock(return_value=set())
    return toolkit, state


@pytest.mark.asyncio
async def test_step_placeholder_cannot_widen_the_tenant_filter(patched_qs, fake_rows, monkeypatch) -> None:
    toolkit, state = await _pipeline_toolkit(fake_rows, monkeypatch)
    step = {"slug": "epson_field_activity", "since": "'a' OR 1=1"}

    with pytest.raises(CatalogAccessDenied):
        await toolkit.run_multiquery(pipeline={"queries": {"a": step}})

    assert not state


@pytest.mark.asyncio
async def test_step_with_a_required_placeholder_still_runs(patched_qs, fake_rows, monkeypatch) -> None:
    toolkit, state = await _pipeline_toolkit(fake_rows, monkeypatch)

    await toolkit.run_multiquery(pipeline={"queries": {"a": {"slug": "epson_field_activity", "since": "2026"}}})

    assert state["conditions"]["a"] == {"program_slug": ["epson"]}


@pytest.mark.parametrize(("since", "allowed"), [("2026", True), ("'a' OR 1=1", False)])
@pytest.mark.asyncio
async def test_linked_source_is_checked_with_its_own_request(
    patched_qs, fake_rows, monkeypatch, since, allowed
) -> None:
    from types import SimpleNamespace

    toolkit, _ = await _pipeline_toolkit(fake_rows, monkeypatch)
    await toolkit._open()
    spec = SimpleNamespace(slug="epson_field_activity", tenant=None, request={"placeholders": {"since": since}})
    detail = SimpleNamespace(is_multiquery=False)
    await toolkit._catalog.get_allowed(spec.slug, tenant=None)

    if allowed:
        await toolkit._assert_linkable(spec, detail)
    else:
        with pytest.raises(CatalogAccessDenied):
            await toolkit._assert_linkable(spec, detail)


@pytest.mark.asyncio
async def test_forced_filter_cannot_be_linked(patched_qs, fake_rows, monkeypatch) -> None:
    from types import SimpleNamespace

    toolkit, _ = await _pipeline_toolkit(
        fake_rows, monkeypatch, forced_conditions={"filter": {"region": "north"}}
    )
    await toolkit._open()
    spec = SimpleNamespace(slug="epson_field_activity", tenant=None, request={"filter": {"region": "south"}})

    with pytest.raises(CatalogAccessDenied):
        await toolkit._assert_linkable(spec, SimpleNamespace(is_multiquery=False))


@pytest.mark.asyncio
async def test_multiquery_with_a_filtered_step_cannot_be_linked(patched_qs, fake_rows, monkeypatch) -> None:
    from types import SimpleNamespace

    from querysource.models import QueryModel

    toolkit, _ = await _pipeline_toolkit(fake_rows, monkeypatch)
    fake_rows["epson_board"] = QueryModel(
        query_slug="epson_board",
        program_slug="epson",
        provider="db",
        query_raw='{"queries": {"a": {"slug": "epson_field_activity"}}}',
    )
    catalog = await _catalog_with(
        _slug_entry("board", "epson_board"),
        _slug_entry("field_activity", "epson_field_activity", tenant_key="program_slug"),
    )
    toolkit = QuerysourceToolkit(dsn="postgres://fake", programs=["epson"], data_catalog=catalog)
    toolkit._destination_names = AsyncMock(return_value=set())
    await toolkit._open()
    spec = SimpleNamespace(slug="epson_board", tenant=None, request={})

    with pytest.raises(CatalogAccessDenied):
        await toolkit._assert_linkable(spec, SimpleNamespace(is_multiquery=True))


@pytest.mark.asyncio
async def test_linked_multiquery_obeys_the_pipeline_policy(patched_qs, fake_rows, monkeypatch) -> None:
    from types import SimpleNamespace

    from querysource.models import QueryModel

    from parrot_tools.querysource.errors import RawSqlForbiddenError

    toolkit, _ = await _pipeline_toolkit(fake_rows, monkeypatch)
    fake_rows["epson_board"] = QueryModel(
        query_slug="epson_board",
        program_slug="epson",
        provider="db",
        query_raw='{"queries": {"a": {"query": "select * from secrets", "driver": "pg"}}}',
    )
    toolkit = QuerysourceToolkit(
        dsn="postgres://fake",
        programs=["epson"],
        data_catalog=await _catalog_with(_slug_entry("board", "epson_board")),
    )
    toolkit._destination_names = AsyncMock(return_value=set())
    await toolkit._open()
    spec = SimpleNamespace(slug="epson_board", tenant=None, request={})

    with pytest.raises(RawSqlForbiddenError):
        await toolkit._assert_linkable(spec, SimpleNamespace(is_multiquery=True))
