"""Behavioral acceptance tests for metadata-first graph enrichment."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from parrot.knowledge.wiki.schema.graph_enrichment import (
    GraphEnricher,
    build_communities,
    infer_relations,
    snapshot_enrichment_current,
)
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
    encode_column_id,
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


class _ScriptedClient:
    """Return a fixed structured output and record calls."""

    def __init__(self, output: dict) -> None:
        self.output = output
        self.calls: list[dict] = []

    async def ask(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output=self.output)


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

    wide = _table("wide", tuple((f"column_{index}", "integer") for index in range(60)), primary_keys=())
    bounded = await GraphEnricher(_taxonomy(), _limits(), _Client(), "test-model").enrich(
        _snapshot((sales, wide)), None
    )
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


@pytest.mark.asyncio
async def test_taxonomy_version_change_recomputes_non_human_categories() -> None:
    """A taxonomy refresh drops obsolete non-human categories for unchanged tables."""
    orders = _table("orders", (("id", "integer"),))
    prior = await GraphEnricher(_taxonomy(), _limits(), None, None).enrich(_snapshot((orders,)), None)
    operations = CategoryRecord(
        category_id="operations",
        label="Operations",
        aliases=("orders",),
        description="Order operations",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    taxonomy = Taxonomy(version="tax-2", categories=(operations,))

    refreshed = await GraphEnricher(taxonomy, _limits(), None, None).enrich(_snapshot((orders,)), prior)

    assert refreshed.tables[0].category_ids == ("operations",)
    assert tuple(category.category_id for category in refreshed.categories) == ("operations",)


@pytest.mark.asyncio
async def test_llm_output_records_model_and_prompt_digest() -> None:
    """Accepted LLM descriptions and categories record the sent-prompt digest."""
    sales = _table("sales", (("id", "integer"),))
    client = _ScriptedClient(
        {
            "descriptions": {sales.node_id: "A sales table."},
            "categories": {sales.node_id: ["sales"]},
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((sales,)), None)

    digest = hashlib.sha256(client.calls[0]["prompt"].encode("utf-8")).hexdigest()
    table = result.tables[0]
    assert table.description_evidence[0].kind == "llm"
    assert table.description_evidence[0].model == "test-model"
    assert table.description_evidence[0].prompt_digest == digest
    assert table.category_evidence["sales"][0].kind == "llm"
    assert table.category_evidence["sales"][0].prompt_digest == digest


@pytest.mark.asyncio
async def test_comment_in_prompt_marks_description_comment_derived() -> None:
    """Descriptions generated from a commented prompt carry comment provenance too."""
    orders = _table("orders", (("id", "integer"),), comment="Orders submitted by customers")
    client = _ScriptedClient({"descriptions": {orders.node_id: "Customer order records."}})

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    evidence = result.tables[0].description_evidence
    assert [item.kind for item in evidence] == ["llm", "comment"]
    assert evidence[1].detail == "table comment in prompt"


@pytest.mark.asyncio
async def test_human_description_and_categories_survive_structural_and_taxonomy_change() -> None:
    """Human values remain authoritative despite changed structure, taxonomy, and LLM output."""
    original = _table("orders", (("id", "integer"),))
    human_category = CategoryRecord(
        category_id="human_orders",
        label="Human orders",
        aliases=(),
        description="Curated order records",
        evidence=(Evidence(kind="human", source_refs=(original.node_id,), detail="host"),),
    )
    human_table = original.model_copy(
        update={
            "description": "Human-curated description.",
            "description_evidence": (Evidence(kind="human", source_refs=(original.node_id,), detail="host"),),
            "category_ids": ("human_orders",),
            "category_evidence": {
                "human_orders": (Evidence(kind="human", source_refs=(original.node_id,), detail="host"),)
            },
            "enrichment_state": "enriched",
        }
    )
    previous = _snapshot((original,)).model_copy(
        update={"tables": (human_table,), "categories": (*_taxonomy().categories, human_category)}
    )
    changed = _table("orders", (("id", "integer"), ("customer_id", "integer")), structural_hash="changed")
    fresh_category = CategoryRecord(
        category_id="fresh",
        label="Fresh",
        aliases=(),
        description="Fresh taxonomy category",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    taxonomy = Taxonomy(version="tax-2", categories=(fresh_category,))
    client = _ScriptedClient(
        {
            "descriptions": {changed.node_id: "Machine replacement."},
            "categories": {changed.node_id: ["fresh"]},
        }
    )
    candidate = _snapshot((changed,)).model_copy(update={"categories": (*_taxonomy().categories, human_category)})

    result = await GraphEnricher(taxonomy, _limits(), client, "test-model").enrich(candidate, previous)

    table = result.tables[0]
    assert table.description == "Human-curated description."
    assert table.category_ids == ("fresh", "human_orders")
    assert table.category_evidence["human_orders"][0].kind == "human"


@pytest.mark.asyncio
async def test_proposed_categories_are_normalized_deduplicated_and_capped() -> None:
    """Valid proposals normalize, reuse aliases, and retain only the first eight new categories."""
    orders = _table("orders", (("id", "integer"),))
    proposals = [
        {"label": "Orders", "description": "Duplicate sales category", "aliases": ()},
        *(
            {
                "label": f"Category {index}",
                "description": f"Category {index} records",
                "aliases": (f"Alias {index}",),
            }
            for index in range(9)
        ),
        {"label": "", "description": "Invalid category", "aliases": ()},
        {"label": "Invalid description", "description": "", "aliases": ()},
    ]
    requested = ["Orders", *(f"Category {index}" for index in range(9))]
    client = _ScriptedClient({"categories": {orders.node_id: requested}, "new_categories": proposals})

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    category_ids = {category.category_id for category in result.categories}
    assert "sales" in category_ids
    assert {f"category_{index}" for index in range(8)} <= category_ids
    assert "category_8" not in category_ids
    assert set(result.tables[0].category_ids) == {"sales", *(f"category_{index}" for index in range(8))}
    assert (
        next(category for category in result.categories if category.category_id == "category_0").evidence[0].kind
        == "llm"
    )


def _prompted_ids(prompt: str) -> list[str]:
    """Return the table ids a prompt shows."""
    return [line.split(": ", 1)[0] for line in prompt.split("\n") if line.startswith("table:v2:")]


class _PerTableClient:
    """Answer each prompt from a script keyed by table id, adding text about every scripted table."""

    def __init__(self, outputs: dict[str, dict]) -> None:
        self.outputs = outputs
        self.prompts: list[str] = []

    async def ask(self, **kwargs):
        self.prompts.append(kwargs["prompt"])
        (table_id,) = _prompted_ids(kwargs["prompt"])
        return SimpleNamespace(output=self.outputs[table_id])


@pytest.mark.asyncio
async def test_each_prompt_and_its_values_cover_one_table_only() -> None:
    """No reply can describe or categorize a table other than the one its prompt showed."""
    orders = _table("orders", (("id", "integer"),))
    payroll = _table("payroll", (("id", "integer"),))
    client = _PerTableClient(
        {
            orders.node_id: {
                "descriptions": {orders.node_id: "Order records.", payroll.node_id: "Injected from orders."},
                "categories": {},
            },
            payroll.node_id: {
                "descriptions": {payroll.node_id: "Payroll records."},
                "categories": {payroll.node_id: ["Layoffs"]},
                "new_categories": [{"label": "Layoffs", "description": "Layoff planning data", "aliases": ()}],
            },
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(
        _snapshot((orders, payroll)), None
    )

    assert sorted(_prompted_ids(prompt)[0] for prompt in client.prompts) == sorted((orders.node_id, payroll.node_id))
    tables = {table.node_id: table for table in result.tables}
    assert tables[payroll.node_id].description == "Payroll records."
    for table in (orders, payroll):
        own = {table.node_id, *(encode_column_id(column.ref) for column in table.columns)}
        assert set(tables[table.node_id].description_evidence[0].source_refs) == own
    record = next(category for category in result.categories if category.category_id == "layoffs")
    assert set(record.evidence[0].source_refs) == {
        payroll.node_id,
        *(encode_column_id(column.ref) for column in payroll.columns),
    }


@pytest.mark.asyncio
async def test_own_model_categories_survive_reenrichment_and_stay_out_of_other_prompts() -> None:
    """A changed table is offered its own model category; another table's prompt never carries it."""
    orders = _table("orders", (("id", "integer"),))
    payroll = _table("payroll", (("id", "integer"),))
    first_client = _PerTableClient(
        {
            orders.node_id: {"descriptions": {orders.node_id: "Order records."}},
            payroll.node_id: {
                "categories": {payroll.node_id: ["Layoffs"]},
                "new_categories": [{"label": "Layoffs", "description": "Layoff planning data", "aliases": ()}],
            },
        }
    )
    first = await GraphEnricher(_taxonomy(), _limits(), first_client, "test-model").enrich(
        _snapshot((orders, payroll)), None
    )
    changed = (
        _table("orders", (("id", "integer"), ("total", "integer")), structural_hash="changed-orders"),
        _table("payroll", (("id", "integer"), ("total", "integer")), structural_hash="changed-payroll"),
    )
    client = _PerTableClient(
        {
            orders.node_id: {"categories": {orders.node_id: ["sales"]}},
            payroll.node_id: {"categories": {payroll.node_id: ["layoffs"]}},
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(
        _snapshot(changed).model_copy(update={"categories": first.categories}), first
    )

    prompts = {_prompted_ids(prompt)[0]: prompt for prompt in client.prompts}
    assert "layoffs" in prompts[payroll.node_id]
    assert "layoffs" not in prompts[orders.node_id].casefold()
    tables = {table.node_id: table for table in result.tables}
    assert tables[payroll.node_id].category_ids == ("layoffs",)
    assert "layoffs" in {category.category_id for category in result.categories}


@pytest.mark.asyncio
async def test_call_budget_leaves_tables_pending_and_later_runs_finish_them() -> None:
    """Each table costs one call; the budget bounds a run and pending tables are picked up next."""
    tables = tuple(_table(f"table_{index}", (("id", "integer"),)) for index in range(5))
    client = _Client()
    enricher = GraphEnricher(_taxonomy(), _limits(max_llm_calls=2), client, "test-model")

    first = await enricher.enrich(_snapshot(tables), None)
    second = await enricher.enrich(_snapshot(tables).model_copy(update={"revision": 2}), first)
    third = await enricher.enrich(_snapshot(tables).model_copy(update={"revision": 3}), second)

    assert first.failed_objects["enrichment"] == "llm_budget_exhausted"
    assert [sum(table.enrichment_state == "enriched" for table in run.tables) for run in (first, second, third)] == [
        2,
        4,
        5,
    ]
    assert len(client.calls) == 5
    assert "enrichment" not in third.failed_objects


@pytest.mark.asyncio
async def test_unreachable_provider_stops_the_run_early() -> None:
    """A provider that keeps raising does not consume the whole call budget."""
    tables = tuple(_table(f"table_{index}", (("id", "integer"),)) for index in range(10))
    client = _FailingClient()

    result = await GraphEnricher(_taxonomy(), _limits(max_llm_calls=20), client, "test-model").enrich(
        _snapshot(tables), None
    )

    assert len(client.calls) == 4
    assert result.failed_objects["enrichment"] == "llm_failed"


@pytest.mark.asyncio
async def test_malformed_proposal_does_not_discard_the_response() -> None:
    """A proposal missing required fields is skipped; the rest of the answer is still applied."""
    orders = _table("orders", (("id", "integer"),))
    client = _ScriptedClient(
        {
            "descriptions": {orders.node_id: "Order records."},
            "new_categories": [
                {"label": "Incomplete"},
                {"label": "Fulfilment", "description": "Fulfilment data", "aliases": ()},
            ],
            "categories": {orders.node_id: ["Fulfilment"]},
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    assert result.tables[0].description == "Order records."
    assert result.tables[0].enrichment_state == "enriched"
    assert "fulfilment" in result.tables[0].category_ids
    assert "incomplete" not in {category.category_id for category in result.categories}


@pytest.mark.asyncio
async def test_unreferenced_llm_category_is_dropped_from_snapshot() -> None:
    """An accepted proposal is not published until a table references it."""
    sales = _table("sales", (("id", "integer"),))
    client = _ScriptedClient(
        {
            "descriptions": {sales.node_id: "Sales records."},
            "new_categories": [
                {"label": "Unreferenced category", "description": "No table uses this category", "aliases": ()}
            ],
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((sales,)), None)

    assert "unreferenced_category" not in {category.category_id for category in result.categories}


@pytest.mark.asyncio
async def test_commented_prompt_marks_model_categories_comment_derived() -> None:
    """A category proposed or assigned from a commented prompt carries comment provenance."""
    orders = _table("orders", (("id", "integer"),), comment="Secret pipeline")
    client = _ScriptedClient(
        {
            "categories": {orders.node_id: ["Pipeline", "sales"]},
            "new_categories": [{"label": "Pipeline", "description": "Pipeline records", "aliases": ()}],
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    record = next(category for category in result.categories if category.category_id == "pipeline")
    assert [item.kind for item in record.evidence] == ["llm", "comment"]
    assert [item.kind for item in result.tables[0].category_evidence["pipeline"]] == ["llm", "comment"]
    # The configured category was also matched by name; that independent evidence is kept.
    assert [item.kind for item in result.tables[0].category_evidence["sales"]] == ["llm", "comment", "name"]


@pytest.mark.asyncio
@pytest.mark.parametrize("raising", [True, False], ids=["provider-raises", "no-entry-for-table"])
async def test_failing_tables_do_not_starve_the_others(raising: bool) -> None:
    """Tables that failed before are asked after the ones not yet tried."""
    tables = tuple(
        sorted((_table(f"table_{index}", (("id", "integer"),)) for index in range(6)), key=lambda item: item.node_id)
    )
    broken = {table.node_id for table in tables[:3]}

    class _Partly(_Client):
        async def ask(self, **kwargs):
            (table_id,) = _prompted_ids(kwargs["prompt"])
            if table_id not in broken:
                return await super().ask(**kwargs)
            if raising:
                raise ValueError("provider")
            return SimpleNamespace(output={"descriptions": {"other": "Text"}})

    enricher = GraphEnricher(_taxonomy(), _limits(max_llm_calls=4 if raising else 3), _Partly(), "test-model")
    first = await enricher.enrich(_snapshot(tables), None)

    second = await enricher.enrich(_snapshot(tables).model_copy(update={"revision": 2}), first)

    enriched = {table.node_id for table in second.tables if table.enrichment_state == "enriched"}
    assert enriched == {table.node_id for table in tables[3:]}


@pytest.mark.asyncio
async def test_proposal_matching_a_removed_taxonomy_category_is_dropped() -> None:
    """A proposal that names a category the new taxonomy removed is neither mapped nor created."""
    orders = _table("orders", (("id", "integer"),))
    legacy = CategoryRecord(
        category_id="legacy",
        label="Legacy",
        aliases=(),
        description="Retired category",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    candidate = _snapshot((orders,)).model_copy(update={"categories": (*_taxonomy().categories, legacy)})
    client = _ScriptedClient(
        {
            "categories": {orders.node_id: ["Legacy"]},
            "new_categories": [{"label": "Legacy", "description": "Legacy records", "aliases": ()}],
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(candidate, None)

    assert "legacy" not in result.tables[0].category_ids
    assert "legacy" not in {category.category_id for category in result.categories}


@pytest.mark.asyncio
async def test_reasserted_model_category_drops_stale_support() -> None:
    """After a column is removed, re-proposing a model category publishes it with existing support only."""
    payroll = _table("payroll", (("id", "integer"), ("total", "integer")))
    proposal = {"label": "Layoffs", "description": "Layoff planning data", "aliases": ()}
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {payroll.node_id: {"categories": {payroll.node_id: ["Layoffs"]}, "new_categories": [proposal]}}
        ),
        "test-model",
    ).enrich(_snapshot((payroll,)), None)
    narrowed = _table("payroll", (("id", "integer"),), structural_hash="payroll-without-total")
    client = _PerTableClient(
        {payroll.node_id: {"categories": {payroll.node_id: ["Layoffs"]}, "new_categories": [proposal]}}
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(
        _snapshot((narrowed,)).model_copy(update={"categories": first.categories}), first
    )

    record = next(category for category in result.categories if category.category_id == "layoffs")
    current = {narrowed.node_id, *(encode_column_id(column.ref) for column in narrowed.columns)}
    assert all(ref in current for evidence in record.evidence for ref in evidence.source_refs)
    assert record.evidence
    assert record.label == "Layoffs"
    assert result.tables[0].category_ids == ("layoffs",)


@pytest.mark.asyncio
async def test_reply_with_only_new_categories_is_unanswered_without_repair() -> None:
    """A reply that only proposes categories leaves the table pending without a repair call or a failure."""
    orders = _table("orders", (("id", "integer"),))
    client = _ScriptedClient(
        {"new_categories": [{"label": "Fulfilment", "description": "Fulfilment data", "aliases": ()}]}
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    assert len(client.calls) == 1
    assert all(not call["prompt"].startswith("Repair the previous metadata-only response.") for call in client.calls)
    assert result.tables[0].enrichment_state == "enrichment_pending"
    assert result.failed_objects["enrichment"] == "incomplete_response"
    assert "fulfilment" not in {category.category_id for category in result.categories}


@pytest.mark.asyncio
async def test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version() -> None:
    """The shared currency rule tracks the taxonomy version, model, and prompt version."""
    orders = _table("orders", (("id", "integer"),))
    enriched = await GraphEnricher(_taxonomy(), _limits(), _Client(), "test-model").enrich(_snapshot((orders,)), None)
    other_taxonomy = Taxonomy(version="tax-2", categories=())
    stale_evidence = enriched.tables[0].description_evidence[0].model_copy(update={"detail": "prompt=enrichment-v2"})
    stale_prompt = enriched.model_copy(
        update={"tables": (enriched.tables[0].model_copy(update={"description_evidence": (stale_evidence,)}),)}
    )

    assert snapshot_enrichment_current(enriched, _taxonomy(), "test-model")
    assert not snapshot_enrichment_current(enriched, other_taxonomy, "test-model")
    assert not snapshot_enrichment_current(enriched, _taxonomy(), "other-model")
    assert not snapshot_enrichment_current(_snapshot(()), other_taxonomy, "test-model")
    assert not snapshot_enrichment_current(stale_prompt, _taxonomy(), "test-model")


@pytest.mark.asyncio
async def test_prompt_asks_for_proposals_by_normalized_id() -> None:
    """The prompt tells the model to reference proposals by the normalized id of their label."""
    orders = _table("orders", (("id", "integer"),))
    client = _Client()

    await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    assert "by its label's normalized id" in client.calls[0]["prompt"]


@pytest.mark.asyncio
async def test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot() -> None:
    """The removed record is blocked while present; after it leaves the snapshot a proposal is model provenance."""
    orders = _table("orders", (("id", "integer"),))
    legacy = CategoryRecord(
        category_id="legacy",
        label="Legacy",
        aliases=(),
        description="Retired category",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    proposal = {"label": "Legacy", "description": "Legacy records", "aliases": ()}
    candidate = _snapshot((orders,)).model_copy(update={"categories": (*_taxonomy().categories, legacy)})
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient({orders.node_id: {"categories": {orders.node_id: ["Legacy"]}, "new_categories": [proposal]}}),
        "test-model",
    ).enrich(candidate, None)
    invoices = _table("invoices", (("id", "integer"),))
    later = _snapshot((*first.tables, invoices)).model_copy(update={"categories": first.categories, "revision": 2})

    second = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {invoices.node_id: {"categories": {invoices.node_id: ["Legacy"]}, "new_categories": [proposal]}}
        ),
        "test-model",
    ).enrich(later, first)

    assert "legacy" not in {category.category_id for category in first.categories}
    assert "legacy" not in first.tables[0].category_ids
    record = next(category for category in second.categories if category.category_id == "legacy")
    assert [item.kind for item in record.evidence] == ["llm"]
    assert "legacy" in next(table for table in second.tables if table.node_id == invoices.node_id).category_ids


@pytest.mark.asyncio
async def test_reasserted_comment_derived_category_keeps_a_comment_marker() -> None:
    """A category written from a commented prompt stays comment-derived when another table re-asserts it."""
    memo = _table("memo", (("id", "integer"),), comment="Secret pipeline")
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {
                memo.node_id: {
                    "categories": {memo.node_id: ["Pipeline"]},
                    "new_categories": [{"label": "Pipeline", "description": "Pipeline records", "aliases": ()}],
                }
            }
        ),
        "test-model",
    ).enrich(_snapshot((memo,)), None)
    orders = _table("orders", (("id", "integer"),))
    later = _snapshot((orders,)).model_copy(update={"categories": first.categories, "revision": 2})

    second = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {orders.node_id: {"categories": {orders.node_id: ["pipeline"]}, "descriptions": {orders.node_id: "Orders"}}}
        ),
        "test-model",
    ).enrich(later, first)

    record = next(category for category in second.categories if category.category_id == "pipeline")
    assert {"llm", "comment"} <= {item.kind for item in record.evidence}
    current = {orders.node_id, *(encode_column_id(column.ref) for column in orders.columns)}
    assert all(ref in current for item in record.evidence for ref in item.source_refs)
    assert (record.label, record.description) == ("Pipeline", "Pipeline records")
