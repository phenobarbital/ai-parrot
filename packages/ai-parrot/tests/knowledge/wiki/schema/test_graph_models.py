"""Behavioral acceptance tests for the declared FEAT-938 slice."""

from __future__ import annotations

import pytest

from parrot.knowledge.wiki.schema import graph_models as models


def _limits() -> dict[str, int]:
    """Return a complete explicit host budget for model validation."""
    return {
        "max_tables": 100,
        "max_columns_per_table": 200,
        "max_candidates_per_table": 20,
        "max_context_tables": 12,
        "max_hops": 4,
        "max_context_chars": 24_000,
        "max_rows": 100,
        "max_result_bytes": 1_000_000,
        "timeout_seconds": 30,
        "max_concurrency": 1,
        "max_llm_calls": 20,
        "max_llm_output_tokens": 2_048,
    }


def test_identity_roundtrip() -> None:
    """Quoted dots/case and BigQuery project survive exact canonical round-trip."""
    table = models.TableRef(
        connection_id="warehouse-prod",
        driver="bigquery",
        database="Analytics.Project",
        schema_name="Sales.Dataset",
        table="Order.Items",
    )

    encoded = models.encode_table_id(table)
    decoded = models.decode_table_id(encoded)

    assert encoded.startswith("table:v2:")
    assert "=" not in encoded
    assert decoded == table
    assert decoded is not table
    with pytest.raises(models.GraphError, match="Invalid table identity") as error:
        models.decode_table_id(f"{encoded}=")
    assert error.value.code == "invalid_identity"


def test_connections_do_not_collide() -> None:
    """Same table/schema on two connections never shares identity."""
    first = models.TableRef(
        connection_id="analytics-a",
        driver="pg",
        database="warehouse",
        schema_name="reporting",
        table="orders.items",
    )
    second = first.model_copy(update={"connection_id": "analytics-b"})
    column_with_dot = models.ColumnRef(table=first, path=("order.id",))
    nested_column = models.ColumnRef(
        table=first.model_copy(update={"table": "orders"}),
        path=("items", "order.id"),
    )

    assert models.encode_table_id(first) != models.encode_table_id(second)
    assert models.encode_column_id(column_with_dot) != models.encode_column_id(nested_column)


def test_configuration_denies_unbounded_limits() -> None:
    """Missing/zero/negative limits and invalid engine config fail before I/O."""
    with pytest.raises(ValueError):
        models.GraphLimits()
    with pytest.raises(ValueError):
        models.GraphLimits(**{**_limits(), "max_rows": 0})
    with pytest.raises(ValueError):
        models.GraphLimits(**{**_limits(), "max_bytes_billed": -1})
    with pytest.raises(ValueError):
        models.ConnectionSpec(
            connection_id="warehouse",
            driver="mysql",
            database="analytics",
            schemas=("public",),
            credentials_env="DATABASE_URL",
            generation=1,
        )
    with pytest.raises(ValueError):
        models.ConnectionSpec(
            connection_id="warehouse",
            driver="pg",
            database="analytics",
            schemas=("public",),
            credentials_env="DATABASE_URL",
            generation=1,
            unexpected=True,
        )
