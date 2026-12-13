"""Behavioral acceptance tests for shared physical SQL lineage."""

from __future__ import annotations

import pytest

from parrot.security.sql_analysis import SqlAnalysis, SqlAnalysisError, analyze_sql


def _schema() -> dict[str, object]:
    """Return a nested schema with two related physical tables."""
    return {
        "sales": {
            "orders": {
                "id": "INT",
                "customer_id": "INT",
                "amount": "INT",
                "region": "TEXT",
                "created_at": "TIMESTAMP",
            },
            "customers": {"id": "INT", "name": "TEXT", "score": "INT"},
        }
    }


def _references(analysis: SqlAnalysis, output: str) -> set[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Return structured references for one analyzed output."""
    dependencies = analysis.outputs[output]
    return {(use.table_parts, use.column_path) for use in dependencies}


def test_output_dependency_through_nested_scopes() -> None:
    """CAST/CASE/window/CTE/subquery lineage reaches physical columns."""
    analysis = analyze_sql(
        """
        WITH ranked AS (
            SELECT
                CAST(CASE WHEN o.amount > 0 THEN o.customer_id ELSE o.id END AS BIGINT) AS exposed_id,
                ROW_NUMBER() OVER (PARTITION BY o.region ORDER BY o.created_at) AS rn
            FROM sales.orders AS o
        )
        SELECT
            r.exposed_id,
            r.rn,
            (SELECT MAX(c.score) FROM sales.customers AS c) AS max_score
        FROM ranked AS r
        """,
        dialect="postgres",
        schema=_schema(),
    )

    assert _references(analysis, "exposed_id") == {
        (("sales", "orders"), ("amount",)),
        (("sales", "orders"), ("customer_id",)),
        (("sales", "orders"), ("id",)),
    }
    assert _references(analysis, "rn") == {
        (("sales", "orders"), ("created_at",)),
        (("sales", "orders"), ("region",)),
    }
    assert _references(analysis, "max_score") == {(("sales", "customers"), ("score",))}
    assert {use.context for use in analysis.outputs["exposed_id"]} == {"projection"}


def test_internal_use_is_not_output() -> None:
    """An internal CTE join ID is not a final projected dependency."""
    analysis = analyze_sql(
        """
        WITH joined AS (
            SELECT o.customer_id AS internal_id, o.amount, c.name
            FROM sales.orders AS o
            JOIN sales.customers AS c ON o.customer_id = c.id
        )
        SELECT j.amount
        FROM joined AS j
        WHERE j.name <> ''
        """,
        dialect="postgres",
        schema=_schema(),
    )

    assert _references(analysis, "amount") == {(("sales", "orders"), ("amount",))}
    assert (("sales", "orders"), ("customer_id",)) not in _references(analysis, "amount")
    assert any(use.context == "join" and use.column_path == ("customer_id",) for use in analysis.uses)
    assert any(use.context == "where" and use.column_path == ("name",) for use in analysis.uses)


def test_unresolved_and_ambiguous_lineage_denies() -> None:
    """Unknown identifiers, duplicate output labels, and multiple statements fail closed."""
    cases = (
        "SELECT o.missing FROM sales.orders AS o",
        "SELECT o.id, o.customer_id AS id FROM sales.orders AS o",
        "SELECT o.id FROM sales.orders AS o; SELECT c.id FROM sales.customers AS c",
    )

    for sql in cases:
        with pytest.raises(SqlAnalysisError) as error:
            analyze_sql(sql, dialect="postgres", schema=_schema())
        assert error.value.code in {"unresolved_lineage", "unsupported_sql"}


@pytest.mark.parametrize("dialect", ["postgres", "bigquery"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT o FROM sales.orders AS o",
        "SELECT TO_JSON(o) AS j FROM sales.orders AS o",
        "WITH c AS (SELECT o.amount FROM sales.orders AS o) SELECT TO_JSON(c) AS j FROM c",
    ],
)
def test_whole_row_references_deny(sql: str, dialect: str) -> None:
    """A whole-row reference never passes with empty physical lineage."""
    with pytest.raises(SqlAnalysisError) as error:
        analyze_sql(sql, dialect=dialect, schema=_schema())
    assert error.value.code == "unresolved_lineage"


def test_derived_scalar_subquery_resolves_in_its_own_scope() -> None:
    """A shadowed alias inside a CTE subquery cannot borrow the enclosing table."""
    analysis = analyze_sql(
        """
        WITH c AS (
            SELECT (SELECT o.id FROM sales.customers AS o LIMIT 1) AS x
            FROM sales.orders AS o
        )
        SELECT c.x FROM c
        """,
        dialect="postgres",
        schema=_schema(),
    )

    assert _references(analysis, "x") == {(("sales", "customers"), ("id",))}


def test_quoted_identifier_components() -> None:
    """Quoted dots and case remain structured physical components."""
    schema = {"Schema.With.Dot": {"Table.With.Dot": {"Column.With.Dot": "TEXT"}}}
    analysis = analyze_sql(
        """
        SELECT t."Column.With.Dot" AS preserved
        FROM "Schema.With.Dot"."Table.With.Dot" AS t
        """,
        dialect="postgres",
        schema=schema,
    )

    dependency = analysis.outputs["preserved"][0]
    assert dependency.table_parts == ("Schema.With.Dot", "Table.With.Dot")
    assert dependency.column_path == ("Column.With.Dot",)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT c.name FROM public.users AS c(secret, name)",
        "SELECT t.n FROM (SELECT c.name AS n FROM public.users c(secret, name)) AS t",
    ],
)
def test_physical_alias_column_lists_deny(sql: str) -> None:
    """Positional renaming of a physical table has no safe name-based lineage."""
    schema = {"public": {"users": {"name": "TEXT", "secret": "TEXT"}}}
    with pytest.raises(SqlAnalysisError):
        analyze_sql(sql, dialect="postgres", schema=schema)
