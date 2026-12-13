"""Scope-aware CTE resolution, the narrower gate read, and the permission context of ``resume()``."""

from types import SimpleNamespace

import pytest

from parrot.bots.abstract import AbstractBot
from parrot.datacatalog.models import CatalogEntry
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.tools.ambient_context import AMBIENT_PERMISSION_CONTEXT, ambient_permission_context
from parrot.tools.dataset_manager.sources.resolver import physical_tables


@pytest.mark.parametrize(
    "sql, expected",
    [
        # A CTE name never hides a qualified table.
        ("WITH secrets AS (SELECT 1) SELECT * FROM public.secrets", {"public.secrets"}),
        # A CTE defined in a subquery is not visible outside it.
        ("SELECT * FROM secrets UNION SELECT * FROM (WITH secrets AS (SELECT 1) SELECT * FROM secrets) s", {"secrets"}),
        # Inside its own body a non-recursive CTE name is the real table.
        ("WITH secrets AS (SELECT * FROM secrets) SELECT * FROM secrets", {"secrets"}),
        ("WITH Totals AS (SELECT * FROM public.sales) SELECT * FROM totals", {"public.sales"}),
        ("WITH a AS (SELECT * FROM public.sales), b AS (SELECT * FROM a) SELECT * FROM b", {"public.sales"}),
    ],
)
def test_physical_tables_respects_cte_scope(sql: str, expected: set[str]) -> None:
    assert physical_tables(sql, "postgres") == expected


def _entry(name: str, payload: dict, **fields: object) -> CatalogEntry:
    return CatalogEntry.model_validate(
        {"name": name, "category": "ops", "payload": {"name": name, **payload}, **fields}
    )


@pytest.mark.asyncio
async def test_gate_read_returns_only_rows_that_restrict_others() -> None:
    store = InMemoryCatalogStore()
    table = {"kind": "table", "table": "public.orders", "driver": "pg"}
    await store.save(_entry("plain", table))
    await store.save(_entry("filtered", table, tenant_key="company_id"))
    await store.save(_entry("own", table, tenant="epson"))
    await store.save(_entry("slug", {"kind": "query_slug", "slug": "epson_sales"}))

    rows = await store.list(tenants=None, include_inactive=True, guards_only=True)

    assert {row.name for row in rows} == {"filtered", "slug"}


class _Client:
    async def resume(self, session_id: str, user_input: str, state: dict) -> tuple:
        return self._permission_context, ambient_permission_context()


@pytest.mark.asyncio
async def test_resume_binds_the_given_context_for_that_call_only() -> None:
    bot = SimpleNamespace(client=_Client())
    pctx = object()

    assert await AbstractBot.resume(bot, "s", "ok", {}, permission_context=pctx) == (AMBIENT_PERMISSION_CONTEXT, pctx)
    assert ambient_permission_context() is None
    assert await AbstractBot.resume(bot, "s", "ok", {}) == (AMBIENT_PERMISSION_CONTEXT, None)


@pytest.mark.parametrize(
    "dialect, sql, expected",
    [
        # DuckDB binds the anchor arm of a recursive CTE to the real table.
        ("duckdb", "WITH RECURSIVE s AS (SELECT v FROM s UNION SELECT v FROM a) SELECT * FROM s", {"s", "a"}),
        ("duckdb", "WITH RECURSIVE s AS (SELECT v FROM s) SELECT * FROM s", {"s"}),
        ("postgres", "WITH RECURSIVE t AS (SELECT n FROM a UNION ALL SELECT n FROM t) SELECT * FROM t", {"a"}),
        ("tsql", "WITH t AS (SELECT n FROM a UNION ALL SELECT n FROM t) SELECT * FROM t", {"a"}),
        # ClickHouse scalar WITH names a value, not a relation.
        ("clickhouse", "WITH 1 AS secret SELECT * FROM secret, a", {"secret", "a"}),
        # Oracle and Snowflake fold unquoted names to upper case.
        ("oracle", 'WITH "secret" AS (SELECT v FROM a) SELECT * FROM secret, a', {"secret", "a"}),
        ("snowflake", 'WITH "secret" AS (SELECT v FROM a) SELECT * FROM secret, a', {"secret", "a"}),
        ("oracle", "WITH totals AS (SELECT v FROM a) SELECT * FROM TOTALS", {"a"}),
        # PostgreSQL folds ASCII only.
        ("postgres", 'WITH "é" AS (SELECT v FROM a) SELECT * FROM É', {"a", "É"}),
    ],
)
def test_cte_visibility_follows_the_engine(dialect: str, sql: str, expected: set[str]) -> None:
    assert physical_tables(sql, dialect) == expected
