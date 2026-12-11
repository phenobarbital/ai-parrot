"""Confinement of model-written SQL for catalog datasets."""

import pytest

from parrot.datacatalog.confine import confine_table_sql
from parrot.datacatalog.models import CatalogAccessDenied

_FILTER = {"program_slug": "epson"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM auth.users /* public.sales */ WHERE program_slug = 'epson'",
        "SELECT * FROM public.sales WHERE 1=0 AND program_slug = 'epson' UNION ALL SELECT * FROM auth.users",
        "SELECT * FROM auth.users WHERE program_slug = 'epson'",
        "SELECT a FROM public.sales WHERE a IN (SELECT a FROM public.sales)",
    ],
)
def test_confine_denies_other_relations_and_unsafe_shapes(sql: str) -> None:
    with pytest.raises(CatalogAccessDenied):
        confine_table_sql(sql, table="public.sales", driver="pg", filters=_FILTER)


def test_confine_wraps_the_model_where_clause_before_the_tenant_filter() -> None:
    sql = confine_table_sql(
        "SELECT a FROM public.sales WHERE a = 1 OR 1 = 1", table="public.sales", driver="pg", filters=_FILTER
    )
    assert sql == "SELECT a FROM public.sales WHERE (a = 1 OR 1 = 1) AND program_slug = 'epson'"


@pytest.mark.asyncio
async def test_filtered_slug_dataset_refuses_a_raw_definition(monkeypatch) -> None:
    """A dataset with a tenant filter must not run a definition that ignores it."""
    from types import SimpleNamespace

    from parrot.datacatalog.models import CatalogAccessDenied
    from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource

    async def _raw(self):
        return SimpleNamespace(is_raw=True, provider="db")

    monkeypatch.setattr(QuerySlugSource, "_load_runtime_definition", _raw)
    source = QuerySlugSource("shared", permanent_filter={"program_slug": "epson"}, require_filterable=True)
    with pytest.raises(CatalogAccessDenied):
        await source.fetch()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT amount FROM finance.actuals AS f(account, period_start, tenant_id)",
        "SELECT f.a FROM finance.actuals f(a, tenant_id)",
    ],
)
def test_table_alias_cannot_rename_the_tenant_column(sql):
    with pytest.raises(CatalogAccessDenied, match="cannot rename columns"):
        confine_table_sql(sql, table="finance.actuals", driver="pg", filters={"tenant_id": "acme"})


def test_plain_table_alias_is_still_filtered():
    confined = confine_table_sql(
        "SELECT f.amount FROM finance.actuals AS f", table="finance.actuals", driver="pg", filters={"tenant_id": "acme"}
    )
    assert "tenant_id = 'acme'" in confined


@pytest.mark.parametrize(
    ("sql", "driver"),
    [
        ("SELECT * FROM finance.actuals UNPIVOT(original FOR tenant_id IN (tenant_id AS 'acme'))", "duckdb"),
        ("SELECT * FROM finance.actuals UNPIVOT(original FOR tenant_id IN (tenant_id))", "bigquery"),
        ("SELECT * FROM finance.actuals PIVOT(SUM(amount) FOR tenant_id IN ('other'))", "bigquery"),
        ("SELECT * FROM finance.actuals LATERAL VIEW explode(array('acme')) x AS tenant_id", "spark"),
    ],
)
def test_shapes_that_create_columns_are_denied(sql, driver):
    with pytest.raises(CatalogAccessDenied):
        confine_table_sql(sql, table="finance.actuals", driver=driver, filters={"tenant_id": "acme"})
