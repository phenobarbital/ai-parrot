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


def _table_node(
    table: str,
    *,
    connection_id: str = "warehouse",
    category_ids: tuple[str, ...] = (),
    facets: dict[str, dict[str, str]] | None = None,
) -> models.TableNode:
    """Build a minimal valid table node for snapshot-contract tests."""
    ref = models.TableRef(
        connection_id=connection_id,
        driver="pg",
        database="analytics",
        schema_name="reporting",
        table=table,
    )
    return models.TableNode(
        ref=ref,
        node_id=models.encode_table_id(ref),
        object_kind="table",
        columns=(),
        primary_keys=(),
        unique_keys=(),
        facets=facets or {},
        structural_hash=f"{table}-v1",
        comment=None,
        description=table.title(),
        category_ids=category_ids,
        enrichment_state="pending",
    )


def _relation(source: models.TableNode, target: models.TableNode) -> models.RelationRecord:
    """Build a minimal relation between two table nodes in one partition."""
    return models.RelationRecord(
        relation_id="orders-customers",
        source=source.ref,
        target=target.ref,
        kind="declared-key",
        column_pairs=(),
        confidence=1.0,
        evidence=(models.Evidence(kind="catalog", source_refs=("pg_constraint:orders",), detail="foreign key"),),
        state="eligible",
        cardinality="many-to-one",
        enforced=True,
    )


def _snapshot(
    *,
    tables: tuple[models.TableNode, ...],
    relations: tuple[models.RelationRecord, ...] = (),
    categories: tuple[models.CategoryRecord, ...] = (),
    communities: tuple[models.CommunityRecord, ...] = (),
    failed_objects: dict[str, str] | None = None,
) -> models.GraphSnapshot:
    """Build a graph snapshot with explicit deterministic partition metadata."""
    return models.GraphSnapshot(
        connection_id="warehouse",
        generation=1,
        revision=2,
        tables=tables,
        relations=relations,
        categories=categories,
        communities=communities,
        taxonomy_version="v1",
        enrichment_digest="digest-v1",
        failed_objects=failed_objects or {},
    )


def test_snapshot_reference_integrity() -> None:
    """Dangling/cross-partition references and invalid generations are rejected."""
    category = models.CategoryRecord(
        category_id="sales",
        label="Sales",
        aliases=("orders",),
        description="Revenue and orders.",
        evidence=(),
    )
    orders = _table_node("orders", category_ids=("sales",))
    customers = _table_node("customers")
    relation = _relation(orders, customers)
    community = models.CommunityRecord(
        community_id="sales-community",
        member_ids=(orders.node_id, customers.node_id),
        relation_ids=(relation.relation_id,),
        description="Sales tables.",
        algorithm="louvain",
        seed=42,
        algorithm_version="1",
        evidence_refs=("catalog",),
    )

    snapshot = _snapshot(
        tables=(orders, customers), relations=(relation,), categories=(category,), communities=(community,)
    )

    assert snapshot.communities == (community,)
    with pytest.raises(ValueError, match="Snapshot tables"):
        _snapshot(tables=(_table_node("other", connection_id="other-warehouse"),))
    with pytest.raises(ValueError, match="reference snapshot tables"):
        _snapshot(tables=(orders,), relations=(relation,), categories=(category,))
    with pytest.raises(ValueError, match="declared categories"):
        _snapshot(tables=(_table_node("uncategorized", category_ids=("missing",)),))
    with pytest.raises(ValueError, match="Community members"):
        _snapshot(
            tables=(orders, customers),
            relations=(relation,),
            categories=(category,),
            communities=(community.model_copy(update={"member_ids": ("table:v2:missing",)}),),
        )
    with pytest.raises(ValueError):
        models.CatalogScan(
            connection_id="warehouse",
            generation=-1,
            tables=(),
            relations=(),
            enumerated_schemas=(),
            complete_schemas=(),
            failures={},
        )


def test_snapshot_copy_is_independent() -> None:
    """Mutation of caller nested dicts cannot change a published/copied snapshot."""
    facets = {"foreign_keys": {"state": "failed", "reason": "catalog access denied"}}
    failures = {"table": "not enumerated"}
    table = _table_node("orders", facets=facets)
    snapshot = _snapshot(tables=(table,), failed_objects=failures)

    table.facets["foreign_keys"] = models.FacetStatus(state="verified")
    failures["table"] = "mutated"

    assert snapshot.tables[0].facets["foreign_keys"].state == "failed"
    assert snapshot.failed_objects == {"table": "not enumerated"}


def test_taxonomy_and_reports_roundtrip() -> None:
    """Categories, provenance and sanitized reports preserve their complete contracts."""
    evidence = models.Evidence(kind="human", source_refs=("review:42",), detail="Approved by steward.")
    category = models.CategoryRecord(
        category_id="sales",
        label="Sales",
        aliases=("orders",),
        description="Revenue and orders.",
        evidence=(evidence,),
    )
    taxonomy = models.Taxonomy(version="v1", categories=(category,))
    table = _table_node("orders", category_ids=(category.category_id,))
    community = models.CommunityRecord(
        community_id="sales-community",
        member_ids=(table.node_id,),
        relation_ids=(),
        description="Sales tables.",
        algorithm="louvain",
        seed=42,
        algorithm_version="1",
        evidence_refs=("review:42",),
    )
    scan = models.CatalogScan(
        connection_id="warehouse",
        generation=1,
        tables=(table,),
        relations=(),
        enumerated_schemas=("reporting",),
        complete_schemas=("reporting",),
        failures={"views": "unsupported"},
    )
    snapshot = _snapshot(tables=(table,), categories=(category,), communities=(community,))
    refresh = models.RefreshReport(
        connection_id="warehouse",
        old_revision=1,
        new_revision=2,
        created=(table.node_id,),
        updated=(),
        removed=(),
        unchanged=(),
        failures={"views": "unsupported"},
        enrichment_pending=(table.node_id,),
    )
    migration = models.MigrationReport(
        backup_path="/tmp/schema-backup.sqlite",
        schema_version=1,
        migrated_origins=("warehouse",),
        rebuild_required=(),
        failures={},
    )

    for model in (category, taxonomy, community, scan, snapshot, refresh, migration):
        assert type(model).model_validate_json(model.model_dump_json()) == model
    with pytest.raises(ValueError):
        models.RefreshReport.model_validate({**refresh.model_dump(), "sql": "SELECT secret"})


def test_grants_default_to_deny() -> None:
    """Independent project/use/sample flags and unknown grants never authorize."""
    table = _table_ref("orders")
    column = models.ColumnRef(table=table, path=("customer_id",))
    table_id = models.encode_table_id(table)
    column_id = models.encode_column_id(column)
    grants = {table_id: {column_id: {"project": True}}}

    access = models.GraphAccess(
        subject_id="user-42",
        policy_revision="policy-v1",
        connection_ids={"warehouse"},
        table_grants=grants,
        allowed_functions={"count"},
    )

    grants[table_id][column_id]["project"] = False

    assert access.table_grants[table_id][column_id] == models.ColumnGrant(project=True)
    assert models.ColumnGrant() == models.ColumnGrant(project=False, use=False, sample=False)
    assert models.GraphAccess.model_validate_json(access.model_dump_json()) == access
    with pytest.raises(ValueError, match="canonical table"):
        models.GraphAccess(
            subject_id="user-42",
            policy_revision="policy-v1",
            connection_ids=frozenset({"warehouse"}),
            table_grants={"orders": {}},
            allowed_functions=frozenset(),
        )
    with pytest.raises(ValueError, match="belong"):
        models.GraphAccess(
            subject_id="user-42",
            policy_revision="policy-v1",
            connection_ids=frozenset({"warehouse"}),
            table_grants={
                table_id: {models.encode_column_id(models.ColumnRef(table=_table_ref("users"), path=("id",))): {}}
            },
            allowed_functions=frozenset(),
        )


def test_request_cannot_set_policy() -> None:
    """Extra identity, credentials, and limits fields in public requests are forbidden."""
    table = _table_ref("orders")
    table_id = models.encode_table_id(table)
    parameter = models.QueryParameter(name="customer_id", type="int64", value=7)
    sample_policy = models.SamplePolicy(
        enabled=False,
        columns=(models.ColumnRef(table=table, path=("customer_id",)),),
        max_rows=10,
        max_bytes=1_024,
    )
    retrieval = models.RetrievalRequest(question="Find order totals", connection_id="warehouse", table_ids=(table_id,))
    query = models.QueryRequest(
        connection_id="warehouse",
        sql="SELECT total FROM reporting.orders WHERE customer_id = :customer_id",
        parameters=(parameter,),
        revision=2,
        generation=1,
    )

    assert models.SamplePolicy.model_validate_json(sample_policy.model_dump_json()) == sample_policy
    assert models.RetrievalRequest.model_validate_json(retrieval.model_dump_json()) == retrieval
    assert models.QueryRequest.model_validate_json(query.model_dump_json()) == query
    with pytest.raises(ValueError):
        models.RetrievalRequest(question="Find orders", policy_revision="policy-v1")
    with pytest.raises(ValueError):
        models.QueryRequest(
            connection_id="warehouse",
            sql="SELECT 1",
            revision=2,
            generation=1,
            limits=_limits(),
        )
    with pytest.raises(ValueError, match="canonical table"):
        models.RetrievalRequest(question="Find orders", table_ids=("orders",))


def test_context_state_and_result_shapes() -> None:
    """Ready contexts are partitioned; ambiguous or empty contexts are not ready to execute."""
    orders = _table_node("orders", facets={"foreign_keys": {"state": "failed", "reason": "denied"}})
    customers = _table_node("customers")
    relation = _relation(orders, customers)
    community = models.CommunityRecord(
        community_id="sales",
        member_ids=(orders.node_id, customers.node_id),
        relation_ids=(relation.relation_id,),
        description="Sales tables.",
        algorithm="louvain",
        seed=42,
        algorithm_version="1",
        evidence_refs=(),
    )
    context = models.GraphContext(
        connection_id="warehouse",
        generation=1,
        revision=2,
        tables=(orders, customers),
        relations=(relation,),
        communities=(community,),
        join_paths=((relation.relation_id,),),
        status="ready",
        clarification=None,
        truncated=False,
    )
    report = models.ValidationReport(
        valid=True,
        code="valid",
        message="Validated.",
        normalized_sql="SELECT total FROM reporting.orders",
        references=(),
        output_columns=("total",),
        revision=2,
        generation=1,
        limits=models.GraphLimits(**_limits()),
    )
    values = (({"totals": [100]},),)
    result = models.ExecutionResult(
        columns=("total",),
        rows=values,
        row_count=1,
        truncated=False,
        revision=2,
        generation=1,
        duration_ms=1.5,
        remote_state="complete",
    )

    orders.facets["foreign_keys"] = models.FacetStatus(state="verified")
    values[0][0]["totals"].append(200)

    assert context.tables[0].facets["foreign_keys"].state == "failed"
    assert result.rows == (({"totals": [100]},),)
    for model in (context, report, result):
        assert type(model).model_validate_json(model.model_dump_json()) == model
    with pytest.raises(ValueError, match="Ready contexts require"):
        models.GraphContext(
            connection_id="warehouse",
            generation=1,
            revision=None,
            tables=(orders,),
            relations=(),
            communities=(),
            join_paths=(),
            status="ready",
            clarification=None,
            truncated=False,
        )
    with pytest.raises(ValueError, match="join paths"):
        models.GraphContext(
            connection_id="warehouse",
            generation=1,
            revision=2,
            tables=(orders,),
            relations=(),
            communities=(),
            join_paths=((relation.relation_id,),),
            status="ready",
            clarification=None,
            truncated=False,
        )
    clarification = models.GraphContext(
        connection_id=None,
        generation=None,
        revision=None,
        tables=(),
        relations=(),
        communities=(),
        join_paths=(),
        status="needs_clarification",
        clarification="Specify one connection.",
        truncated=False,
    )
    empty = models.GraphContext(
        connection_id=None,
        generation=None,
        revision=None,
        tables=(),
        relations=(),
        communities=(),
        join_paths=(),
        status="empty",
        clarification=None,
        truncated=False,
    )

    assert clarification.status != "ready"
    assert empty.status != "ready"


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


def test_table_node_loads_without_provenance_fields() -> None:
    """Payloads written before FEAT-962 validate with empty provenance."""
    node = _table_node("orders")
    payload = node.model_dump(mode="json")
    payload.pop("description_evidence")
    payload.pop("category_evidence")

    restored = models.TableNode.model_validate(payload)

    assert restored.description_evidence == ()
    assert restored.category_evidence == {}


def test_table_node_rejects_category_evidence_for_unassigned_category() -> None:
    """Evidence may only describe a category the table actually carries."""
    node = _table_node("orders", category_ids=("sales",))
    evidence = models.Evidence(kind="name", source_refs=(node.node_id,), detail="table name")
    payload = node.model_dump(mode="json")

    with pytest.raises(ValueError, match="assigned category"):
        models.TableNode.model_validate({**payload, "category_evidence": {"missing": [evidence]}})

    restored = models.TableNode.model_validate({**payload, "category_evidence": {"sales": [evidence]}})

    assert restored.category_evidence == {"sales": (evidence,)}


def test_graph_context_alternatives_require_clarification_and_known_relations() -> None:
    """Alternatives need a clarification status, non-empty paths and context relations."""
    orders = _table_node("orders")
    customers = _table_node("customers")
    relation = _relation(orders, customers)
    context = {
        "connection_id": "warehouse",
        "generation": 1,
        "revision": 2,
        "tables": (orders, customers),
        "relations": (relation,),
        "communities": (),
        "join_paths": (),
        "clarification": "Choose a relationship.",
        "truncated": False,
    }

    with pytest.raises(ValueError, match="clarification"):
        models.GraphContext(**context, status="ready", alternatives=((relation.relation_id,),))
    with pytest.raises(ValueError, match="empty paths"):
        models.GraphContext(**context, status="needs_clarification", alternatives=((),))
    with pytest.raises(ValueError, match="context relations"):
        models.GraphContext(**context, status="needs_clarification", alternatives=(("missing",),))

    clarified = models.GraphContext(
        **context,
        status="needs_clarification",
        alternatives=((relation.relation_id,),),
    )

    assert clarified.alternatives == ((relation.relation_id,),)
