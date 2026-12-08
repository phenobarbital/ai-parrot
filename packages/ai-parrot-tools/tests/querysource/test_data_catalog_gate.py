"""Focused FEAT-988 acceptance tests for the QuerySource catalog gate."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.datacatalog.catalog import CatalogView, DataCatalog
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
from parrot_tools.querysource.errors import TenantDeniedError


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
