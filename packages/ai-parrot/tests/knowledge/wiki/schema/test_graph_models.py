"""Behavioral acceptance tests for the declared FEAT-938 slice."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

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


def _table_ref(table: str) -> models.TableRef:
    """Return a deterministic physical table identity for graph contract tests."""
    return models.TableRef(
        connection_id="warehouse",
        driver="pg",
        database="analytics",
        schema_name="reporting",
        table=table,
    )


def test_facet_failure_is_not_empty() -> None:
    """Permission failure remains failed, not a verified empty constraint set."""
    facets = {"foreign_keys": {"state": "failed", "reason": "catalog access denied"}}
    node = models.TableNode(
        ref=_table_ref("orders"),
        node_id=models.encode_table_id(_table_ref("orders")),
        object_kind="table",
        columns=(),
        primary_keys=(),
        unique_keys=(),
        facets=facets,
        structural_hash="orders-v1",
        comment=None,
        description="Orders",
        category_ids=(),
        enrichment_state="pending",
    )

    facets["foreign_keys"]["state"] = "verified"

    assert node.facets["foreign_keys"].state == "failed"
    assert node.facets["foreign_keys"] != models.FacetStatus(state="verified")
    with pytest.raises(ValueError):
        models.FacetStatus(state="empty")


def test_composite_relation_is_ordered() -> None:
    """Composite pairs preserve their order and physical partition."""
    source = _table_ref("order_lines")
    target = _table_ref("order_headers")
    source_order_id = models.ColumnRef(table=source, path=("order_id",))
    source_tenant_id = models.ColumnRef(table=source, path=("tenant_id",))
    target_order_id = models.ColumnRef(table=target, path=("order_id",))
    target_tenant_id = models.ColumnRef(table=target, path=("tenant_id",))
    pairs = ((source_order_id, target_order_id), (source_tenant_id, target_tenant_id))

    relation = models.RelationRecord(
        relation_id="orders-header",
        source=source,
        target=target,
        kind="declared-key",
        column_pairs=pairs,
        confidence=1.0,
        evidence=(models.Evidence(kind="catalog", source_refs=("pg_constraint:orders",), detail="foreign key"),),
        state="eligible",
        cardinality="many-to-one",
        enforced=True,
    )

    assert relation.column_pairs == pairs
    with pytest.raises(ValueError, match="source and target"):
        models.RelationRecord(
            relation_id="incorrect-order",
            source=source,
            target=target,
            kind="declared-key",
            column_pairs=((target_tenant_id, target_order_id),),
            confidence=1.0,
            evidence=(),
            state="eligible",
            cardinality="many-to-one",
            enforced=True,
        )


def test_parameter_types_are_exact() -> None:
    """Bool is not int64; dates/decimal/typed null validate without interpolation."""
    assert models.QueryParameter(name="name", type="string", value="Ada").value == "Ada"
    assert models.QueryParameter(name="count", type="int64", value=7).value == 7
    assert models.QueryParameter(name="ratio", type="float64", value=2.5).value == 2.5
    assert models.QueryParameter(name="enabled", type="bool", value=True).value is True
    assert models.QueryParameter(name="day", type="date", value=date(2026, 12, 3)).value == date(2026, 12, 3)
    assert models.QueryParameter(
        name="created_at", type="timestamp", value=datetime(2026, 12, 3, 10, 30)
    ).value == datetime(2026, 12, 3, 10, 30)
    assert models.QueryParameter(name="price", type="numeric", value=Decimal("12.50")).value == Decimal("12.50")
    assert models.QueryParameter(name="optional_count", type="int64", value=None).value is None

    with pytest.raises(ValueError, match="int64"):
        models.QueryParameter(name="count", type="int64", value=True)
    with pytest.raises(ValueError, match="float64"):
        models.QueryParameter(name="ratio", type="float64", value=2)
    with pytest.raises(ValueError, match="date"):
        models.QueryParameter(name="day", type="date", value=datetime(2026, 12, 3, 10, 30))


@pytest.mark.parametrize(
    ("kind", "value"),
    [("date", date(2026, 12, 3)), ("timestamp", datetime(2026, 12, 3, 10, 30)), ("numeric", Decimal("12.50"))],
)
def test_parameter_json_roundtrip(kind: str, value: object) -> None:
    """The external JSON form of a parameter validates back to the exact type."""
    parameter = models.QueryParameter(name="p", type=kind, value=value)

    assert models.QueryParameter.model_validate_json(parameter.model_dump_json()) == parameter
    with pytest.raises(ValueError, match=kind):
        models.QueryParameter(name="p", type=kind, value="not-a-value")


def test_int64_range_and_canonical_node_id_are_enforced() -> None:
    """Out-of-range integers and non-canonical node identities are rejected."""
    with pytest.raises(ValueError, match="int64"):
        models.QueryParameter(name="count", type="int64", value=2**63)
    with pytest.raises(ValueError, match="canonical identity"):
        models.TableNode(
            ref=_table_ref("orders"),
            node_id=models.encode_table_id(_table_ref("other")),
            object_kind="table",
            columns=(),
            primary_keys=(),
            unique_keys=(),
            facets={},
            structural_hash="orders-v1",
            comment=None,
            description="Orders",
            category_ids=(),
            enrichment_state="pending",
        )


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
