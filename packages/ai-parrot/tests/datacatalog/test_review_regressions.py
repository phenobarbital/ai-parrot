"""Regressions for the FEAT-988 review findings on tenant isolation and file sources."""

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.confine import check_file_source_params
from parrot.datacatalog.models import CatalogAccessDenied, CatalogEntry, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore


def _entry(name: str, payload: dict, **fields) -> CatalogEntry:
    return CatalogEntry.model_validate(
        {
            "name": name,
            "category": "finance",
            "confidentiality": Confidentiality.PUBLIC,
            "payload": {"name": name, **payload},
            **fields,
        }
    )


async def _datasources(*entries: CatalogEntry) -> dict:
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    pctx = PermissionContext(session=UserSession(user_id="u", tenant_id="acme", roles=frozenset()))
    view = await DataCatalog(store).resolve(CallerScope.from_permission_context(pctx))
    return {spec.name: spec for spec in view.datasources()}


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "table", "table": "sales.orders", "driver": "pg"},
        {"kind": "query_slug", "slug": "orders"},
    ],
)
@pytest.mark.asyncio
async def test_second_entry_over_a_templated_source_is_never_unfiltered(payload) -> None:
    """A template's tenant column follows the table or slug to every other entry over it."""
    found = await _datasources(
        _entry("template", payload, tenant_key="company_id"),
        _entry("everything", payload),
        _entry("owned", payload, tenant="acme"),
    )

    assert "everything" not in found
    assert found["owned"].permanent_filter == {"company_id": "acme"}
    assert found["template"].permanent_filter == {"company_id": "acme"}


def test_column_names_that_look_like_secrets_can_be_refreshed() -> None:
    """Refreshed column metadata must not make an entry unreadable."""
    entry = _entry("users", {"kind": "table", "table": "public.users", "driver": "pg"})
    CatalogEntry.model_validate({**entry.model_dump(), "metadata": {"columns": {"token": "text"}}})


@pytest.mark.parametrize(
    "params",
    [{"sql": "SELECT * FROM read_csv('/etc/passwd')"}, {"filter": "1=1"}, {"columns": ["(SELECT 1)"]}],
)
def test_catalog_file_sources_refuse_model_expressions(params) -> None:
    with pytest.raises(CatalogAccessDenied):
        check_file_source_params(params)


def test_catalog_file_sources_allow_column_selection() -> None:
    check_file_source_params({"columns": ["a", "b"]})


def _definition(**fields):
    from querysource.models import QueryModel

    return QueryModel(query_slug="s", program_slug="p", provider="db", **fields)


@pytest.mark.asyncio
async def test_stored_conditions_cannot_replace_the_tenant_filter() -> None:
    """QuerySource merges stored conditions under the request's, so the check must too."""
    from parrot.datacatalog.confine import assert_filters_applied

    definition = _definition(
        query_raw="SELECT * FROM s.t {where_cond}",
        conditions={"filter": {"company_id": "globex"}},
        cond_definition={"filter": "string"},
    )
    forced = {"company_id": "acme"}
    with pytest.raises(CatalogAccessDenied):
        await assert_filters_applied(definition, forced, forced, tenant_keys=forced)


@pytest.mark.asyncio
async def test_operator_value_may_fill_a_placeholder_but_a_tenant_column_may_not() -> None:
    from parrot.datacatalog.confine import assert_filters_applied

    definition = _definition(
        query_raw="SELECT * FROM s.t WHERE d >= {since} {and_cond}", cond_definition={"since": "string"}
    )
    forced = {"since": "2026-01-01", "company_id": "acme"}
    await assert_filters_applied(definition, forced, forced, tenant_keys={"company_id"})
    with pytest.raises(CatalogAccessDenied):
        await assert_filters_applied(definition, forced, forced, tenant_keys={"company_id", "since"})


@pytest.mark.asyncio
async def test_unqualified_template_covers_the_public_table() -> None:
    found = await _datasources(
        _entry("template", {"kind": "table", "table": "public.orders", "driver": "pg"}, tenant_key="company_id"),
        _entry("everything", {"kind": "table", "table": "public.orders", "driver": "pg"}),
    )
    assert set(found) == {"template"}
    store = InMemoryCatalogStore()
    await store.save(
        _entry("template", {"kind": "table", "table": "public.orders", "driver": "pg"}, tenant_key="company_id")
    )
    view = await DataCatalog(store).resolve(CallerScope.anonymous_caller(()))
    assert view._shared_keys("pg", None, "public.orders") == {"company_id"}
    assert view._shared_keys("pg", None, "archive.orders") == set()


def test_catalog_file_sources_accept_spaced_column_names() -> None:
    check_file_source_params({"columns": ["unit price", "store-id"]})


@pytest.mark.asyncio
async def test_connection_probe_is_the_only_statement_exempt_from_the_gate() -> None:
    from parrot.tools.databasequery.tool import _CONNECTION_PROBE, DatabaseQueryTool

    tool = DatabaseQueryTool(data_catalog=DataCatalog(InMemoryCatalogStore()))

    assert (await tool._catalog_gate("pg", _CONNECTION_PROBE, None, None))[0] == _CONNECTION_PROBE
    with pytest.raises(CatalogAccessDenied):
        await tool._catalog_gate("pg", "SELECT * FROM public.secrets", None, None)
    with pytest.raises(CatalogAccessDenied):
        await tool._catalog_gate("pg", _CONNECTION_PROBE, None, "postgres://elsewhere")
