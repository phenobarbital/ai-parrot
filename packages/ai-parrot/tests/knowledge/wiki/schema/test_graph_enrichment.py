"""Behavioral acceptance tests for metadata-first graph enrichment."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher, build_communities, infer_relations
from parrot.knowledge.wiki.schema.graph_models import (
    CategoryRecord,
    ColumnFact,
    ColumnRef,
    CommunityRecord,
    FacetStatus,
    GraphLimits,
    GraphSnapshot,
    RelationRecord,
    TableNode,
    TableRef,
    Taxonomy,
    Evidence,
    encode_table_id,
)


def _limits(**overrides: int) -> GraphLimits:
    values = {
        "max_tables": 20,
        "max_columns_per_table": 20,
        "max_candidates_per_table": 8,
        "max_context_tables": 20,
        "max_hops": 3,
        "max_context_chars": 800,
        "max_rows": 20,
        "max_result_bytes": 1000,
        "timeout_seconds": 5,
        "max_concurrency": 2,
        "max_llm_calls": 2,
        "max_llm_output_tokens": 120,
    }
    values.update(overrides)
    return GraphLimits(**values)


def _taxonomy() -> Taxonomy:
    return Taxonomy(
        version="tax-1",
        categories=(
            CategoryRecord(
                category_id="sales",
                label="Sales",
                aliases=("orders", "revenue"),
                description="Sales records",
                evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
            ),
        ),
    )


def _table(
    name: str,
    columns: tuple[tuple[str, str], ...],
    *,
    schema: str = "public",
    primary_keys: tuple[str, ...] = ("id",),
    comment: str | None = None,
    structural_hash: str | None = None,
) -> TableNode:
    ref = TableRef(connection_id="conn", driver="pg", database="db", schema_name=schema, table=name)
    facts = tuple(
        ColumnFact(
            ref=ColumnRef(table=ref, path=(column_name,)),
            data_type=data_type,
            nullable=column_name not in primary_keys,
            ordinal=index,
        )
        for index, (column_name, data_type) in enumerate(columns, start=1)
    )
    key_refs = tuple(ColumnRef(table=ref, path=(column_name,)) for column_name in primary_keys)
    return TableNode(
        ref=ref,
        node_id=encode_table_id(ref),
        object_kind="table",
        columns=facts,
        primary_keys=key_refs,
        unique_keys=(),
        facets={"columns": FacetStatus(state="verified")},
        structural_hash=structural_hash or hashlib.sha256(name.encode()).hexdigest(),
        comment=comment,
        description="",
        category_ids=(),
        enrichment_state="new",
    )


def _snapshot(tables: tuple[TableNode, ...], relations: tuple[RelationRecord, ...] = ()) -> GraphSnapshot:
    return GraphSnapshot(
        connection_id="conn",
        generation=1,
        revision=1,
        tables=tables,
        relations=relations,
        categories=_taxonomy().categories,
        communities=(),
        taxonomy_version="tax-1",
        enrichment_digest="candidate",
        failed_objects={},
    )


class _FailingClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def ask(self, **kwargs):
        self.calls.append(kwargs)
        raise ValueError("invalid structured output")


class _Client:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def ask(self, **kwargs):
        self.calls.append(kwargs)
        ids = [line.split(": ", 1)[0] for line in kwargs["prompt"].split("\n") if line.startswith("table:v2:")]
        return SimpleNamespace(output={"descriptions": dict.fromkeys(ids, "Sales metadata"), "categories": {}})


@pytest.mark.asyncio
async def test_sales_category_and_llm_failure() -> None:
    """Fuzzy category matching survives a bounded invalid LLM response."""
    sales = _table("sales", (("id", "integer"),), comment="orders and revenue")
    client = _FailingClient()
    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(
        _snapshot((sales,)), None, samples={sales.node_id: [{"amount": 99}]}
    )

    assert result.tables[0].category_ids == ("sales",)
    assert result.tables[0].description == "orders and revenue"
    assert result.tables[0].enrichment_state == "enrichment_pending"
    assert result.failed_objects["enrichment"] == "llm_failed"
    assert len(client.calls) == 2
    assert all(call["tools"] == [] and call["use_tools"] is False for call in client.calls)
    assert "99" not in client.calls[0]["prompt"]


@pytest.mark.asyncio
async def test_inferred_composite_keys_and_ambiguity() -> None:
    """Ordered composite keys infer once; tied physical alternatives stay ambiguous."""
    orders = _table(
        "orders",
        (("region_id", "bigint"), ("customer_id", "integer")),
        primary_keys=(),
    )
    customers = _table(
        "customers",
        (("region_id", "integer"), ("customer_id", "bigint")),
        primary_keys=("region_id", "customer_id"),
        schema="customer",
    )
    inferred = infer_relations((orders, customers), _taxonomy(), _limits())
    assert len(inferred) == 1
    assert inferred[0].state == "eligible"
    assert tuple((left.path, right.path) for left, right in inferred[0].column_pairs) == (
        (("region_id",), ("region_id",)),
        (("customer_id",), ("customer_id",)),
    )
    assert inferred[0].cardinality == "many-to-one"

    source = _table("orders", (("customer_id", "integer"),), primary_keys=(), schema="sales")
    target_a = _table("customers", (("id", "integer"),), schema="a")
    target_b = _table("customers", (("id", "integer"),), schema="b")
    ambiguous = [
        relation
        for relation in infer_relations((source, target_a, target_b), _taxonomy(), _limits())
        if relation.source == source.ref
    ]
    assert len(ambiguous) == 2
    assert {relation.state for relation in ambiguous} == {"ambiguous"}


@pytest.mark.asyncio
async def test_community_order_restart_and_empty() -> None:
    """Sorted projection, deduplicated weights, isolated nodes, and empty input are stable."""
    first = _table("first", (("id", "integer"),))
    second = _table("second", (("id", "integer"),))
    isolated = _table("isolated", (("id", "integer"),))
    relation = RelationRecord(
        relation_id="r1",
        source=first.ref,
        target=second.ref,
        kind="inferred-key",
        column_pairs=((first.primary_keys[0], second.primary_keys[0]),),
        confidence=0.9,
        evidence=(Evidence(kind="name", source_refs=("fixture",), detail="fixture"),),
        state="eligible",
        cardinality="many-to-one",
        enforced=False,
    )
    snapshot = _snapshot((first, second, isolated), (relation,))
    expected = build_communities(snapshot)
    shuffled = snapshot.model_copy(update={"tables": (isolated, second, first)})
    assert build_communities(shuffled) == expected
    assert len(expected) == 2
    assert any(community.member_ids == (isolated.node_id,) for community in expected)
    empty = _snapshot(())
    assert build_communities(empty) == ()


@pytest.mark.asyncio
async def test_enrichment_is_bounded_and_idempotent() -> None:
    """Repeated unchanged enrichment uses the instance cache and exact LLM budget."""
    sales = _table("sales", (("id", "integer"),))
    client = _Client()
    enricher = GraphEnricher(_taxonomy(), _limits(max_llm_calls=1), client, "test-model")
    candidate = _snapshot((sales,))
    first = await enricher.enrich(candidate, None)
    second = await enricher.enrich(candidate, first)

    assert first == second
    assert len(client.calls) == 1
    assert client.calls[0]["max_tokens"] == 120
    assert client.calls[0]["structured_output"] is not None


def test_token_subsets_and_bare_ids_do_not_fabricate_joins() -> None:
    """Only table-qualified surrogate keys and full type names produce joins."""
    products = _table("products", (("id", "integer"),))
    orders = _table("orders", (("customer_id", "integer"),), primary_keys=())
    invoices = _table("invoices", (("id", "integer"),))
    assert infer_relations((products, orders, invoices), _taxonomy(), _limits()) == ()

    customers = _table("customers", (("id", "character varying(10)"),))
    bits = _table("orders", (("customer_id", "bit varying"),), primary_keys=())
    assert infer_relations((customers, bits), _taxonomy(), _limits()) == ()


@pytest.mark.asyncio
async def test_failed_enrichment_is_retried_and_applied() -> None:
    """A failed result is neither cached nor allowed to block the retry's output."""
    sales = _table("sales", (("id", "integer"),))
    enricher = GraphEnricher(_taxonomy(), _limits(), _FailingClient(), "test-model")
    failed = await enricher.enrich(_snapshot((sales,)), None)
    enricher.client = _Client()

    retried = await enricher.enrich(_snapshot((sales,)), failed)

    assert retried.tables[0].description == "Sales metadata"
    assert retried.tables[0].enrichment_state == "enriched"
    assert "enrichment" not in retried.failed_objects


@pytest.mark.asyncio
async def test_junk_and_truncated_responses_stay_pending() -> None:
    """Unknown response keys fail validation and tables beyond the context budget remain pending."""

    class _Junk(_FailingClient):
        async def ask(self, **kwargs):
            return SimpleNamespace(output={"garbage": 1})

    sales = _table("sales", (("id", "integer"),))
    junk = await GraphEnricher(_taxonomy(), _limits(), _Junk(), "test-model").enrich(_snapshot((sales,)), None)
    assert junk.failed_objects["enrichment"] == "llm_failed"

    many = tuple(_table(f"table_{index}", (("id", "integer"),)) for index in range(8))
    bounded = await GraphEnricher(_taxonomy(), _limits(), _Client(), "test-model").enrich(_snapshot(many), None)
    assert bounded.failed_objects["enrichment"] == "context_truncated"
    assert {table.enrichment_state for table in bounded.tables} == {"enriched", "enrichment_pending"}


@pytest.mark.asyncio
async def test_human_decisions_survive_and_stale_ones_are_reported() -> None:
    """A rejection added to the previous snapshot wins over the cache and is dropped when columns vanish."""
    customers = _table("customers", (("id", "integer"),))
    orders = _table("orders", (("customer_id", "integer"),), primary_keys=())
    candidate = _snapshot((customers, orders))
    enricher = GraphEnricher(_taxonomy(), _limits(), _Client(), "test-model")
    first = await enricher.enrich(candidate, None)
    assert [relation.state for relation in first.relations] == ["eligible"]
    rejected = first.relations[0].model_copy(
        update={"state": "rejected", "evidence": (Evidence(kind="human", source_refs=("r",), detail="no"),)}
    )
    reviewed = first.model_copy(update={"relations": (rejected,)})

    second = await enricher.enrich(candidate.model_copy(update={"revision": 2}), reviewed)

    assert second.revision == 2
    assert [relation.state for relation in second.relations] == ["rejected"]

    changed = _table("orders", (("other", "integer"),), primary_keys=(), structural_hash="changed")
    third = await enricher.enrich(_snapshot((customers, changed)), second)
    assert third.relations == ()
    assert third.failed_objects[f"relation:{rejected.relation_id}"] == "stale_human_relation"


@pytest.mark.asyncio
async def test_new_rival_revokes_an_earlier_eligible_inference() -> None:
    """A carried inferred relation is recomputed, so later ambiguity removes eligibility."""
    orders = _table("orders", (("customer_id", "integer"),), primary_keys=(), schema="sales")
    first = _table("customers", (("id", "integer"),), schema="a")
    rival = _table("customers", (("id", "integer"),), schema="b")
    enricher = GraphEnricher(_taxonomy(), _limits(), None, None)
    before = await enricher.enrich(_snapshot((orders, first)), None)
    assert [relation.state for relation in before.relations] == ["eligible"]

    candidate = _snapshot((orders, first, rival), before.relations).model_copy(update={"revision": 2})
    after = await enricher.enrich(candidate, before)

    assert len(after.relations) == 2
    assert {relation.state for relation in after.relations} == {"ambiguous"}
