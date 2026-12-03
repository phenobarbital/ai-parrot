"""Behavioral acceptance tests for authorized graph retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.knowledge.wiki.schema.graph_models import (
    ColumnFact,
    ColumnGrant,
    ColumnRef,
    CommunityRecord,
    Evidence,
    FacetStatus,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    RelationRecord,
    RetrievalRequest,
    TableNode,
    TableRef,
    encode_column_id,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
from parrot.knowledge.wiki.schema.store import SchemaStore


def _limits(**overrides: int) -> GraphLimits:
    """Return explicit host limits suitable for isolated retrieval tests."""
    values = {
        "max_tables": 20,
        "max_columns_per_table": 10,
        "max_candidates_per_table": 10,
        "max_context_tables": 10,
        "max_hops": 4,
        "max_context_chars": 20_000,
        "max_rows": 10,
        "max_result_bytes": 10_000,
        "timeout_seconds": 5,
        "max_concurrency": 1,
        "max_llm_calls": 1,
        "max_llm_output_tokens": 100,
    }
    values.update(overrides)
    return GraphLimits(**values)


def _table(
    name: str,
    *,
    connection_id: str = "warehouse",
    columns: tuple[str, ...] = ("id",),
    description: str | None = None,
) -> TableNode:
    """Build a small valid table with deterministic canonical identities."""
    ref = TableRef(
        connection_id=connection_id,
        driver="pg",
        database="analytics",
        schema_name="public",
        table=name,
    )
    facts = tuple(
        ColumnFact(
            ref=ColumnRef(table=ref, path=(column,)),
            data_type="bigint",
            nullable=False,
            ordinal=ordinal,
            comment=f"private explanation for {column}",
            default=f"private-{column}",
        )
        for ordinal, column in enumerate(columns)
    )
    return TableNode(
        ref=ref,
        node_id=encode_table_id(ref),
        object_kind="table",
        columns=facts,
        primary_keys=(facts[0].ref,),
        unique_keys=((facts[0].ref,),),
        facets={"columns": FacetStatus(state="verified", reason="private facet detail")},
        structural_hash=f"hash-{connection_id}-{name}",
        comment=f"private table comment for {name}",
        description=description or f"Business description for {name}",
        category_ids=(),
        enrichment_state="enriched",
    )


def _relation(
    relation_id: str,
    source: TableNode,
    target: TableNode,
    *,
    source_column: int = 0,
    target_column: int = 0,
    state: str = "eligible",
) -> RelationRecord:
    """Build one key relation with support attached to its visible columns."""
    source_ref = source.columns[source_column].ref
    target_ref = target.columns[target_column].ref
    support = tuple(
        ":".join(
            (
                ref.table.connection_id,
                ref.table.database,
                ref.table.schema_name,
                ref.table.table,
                *ref.path,
            )
        )
        for ref in (source_ref, target_ref)
    )
    return RelationRecord(
        relation_id=relation_id,
        source=source.ref,
        target=target.ref,
        kind="declared-key",
        column_pairs=((source_ref, target_ref),),
        confidence=1.0,
        evidence=(Evidence(kind="constraint", source_refs=support, detail="private constraint prose"),),
        state=state,
        cardinality="many-to-one",
        enforced=True,
    )


def _snapshot(
    tables: tuple[TableNode, ...],
    relations: tuple[RelationRecord, ...] = (),
    communities: tuple[CommunityRecord, ...] = (),
    *,
    revision: int = 1,
) -> GraphSnapshot:
    """Build one coherent graph partition."""
    return GraphSnapshot(
        connection_id=tables[0].ref.connection_id,
        generation=1,
        revision=revision,
        tables=tables,
        relations=relations,
        categories=(),
        communities=communities,
        taxonomy_version="taxonomy-v1",
        enrichment_digest=f"digest-{revision}",
        failed_objects={},
    )


def _access(tables: tuple[TableNode, ...], *, use_only: set[tuple[str, str]] | None = None) -> GraphAccess:
    """Grant project/use rights exactly for the supplied tables and columns."""
    use_only = use_only or set()
    grants: dict[str, dict[str, ColumnGrant]] = {}
    for table in tables:
        grants[table.node_id] = {}
        for column in table.columns:
            column_id = encode_column_id(column.ref)
            only_use = (table.ref.table, column.ref.path[0]) in use_only
            grants[table.node_id][column_id] = ColumnGrant(project=not only_use, use=True, sample=False)
    return GraphAccess(
        subject_id="user-1",
        policy_revision="policy-v1",
        connection_ids=frozenset(table.ref.connection_id for table in tables),
        table_grants=grants,
        allowed_functions=frozenset(),
    )


@pytest.fixture
def store(tmp_path: Path) -> SchemaStore:
    """Return an isolated graph store."""
    return SchemaStore(tmp_path / "schema.db")


async def _publish(store: SchemaStore, snapshot: GraphSnapshot) -> None:
    """Initialize and publish one snapshot into the real SQLite boundary."""
    await store.initialize_graph()
    await store.publish_graph(snapshot, expected_revision=snapshot.revision - 1)


async def test_nonlexical_bridge_is_retrieved(store: SchemaStore) -> None:
    """Domain terms select endpoints while the eligible metadata-only bridge is included."""
    alpha = _table("alpha_accounts")
    bridge = _table("zz_link", columns=("left_fk", "right_fk"))
    omega = _table("omega_events")
    relations = (
        _relation("alpha-link", bridge, alpha, source_column=0),
        _relation("link-omega", bridge, omega, source_column=1),
    )
    snapshot = _snapshot((alpha, bridge, omega), relations)
    await _publish(store, snapshot)

    context = await GraphRetriever(store, _limits()).retrieve(
        RetrievalRequest(question="alpha omega", connection_id="warehouse"),
        _access(snapshot.tables),
    )

    assert context.status == "ready"
    assert {table.ref.table for table in context.tables} == {"alpha_accounts", "zz_link", "omega_events"}
    assert len(context.join_paths) == 1
    assert set(context.join_paths[0]) == {"alpha-link", "link-omega"}
    assert tuple(relation.relation_id for relation in context.relations) == ("alpha-link", "link-omega")
    assert all(
        evidence.detail == "Visible constraint metadata support."
        for item in context.relations
        for evidence in item.evidence
    )


async def test_hidden_support_never_leaks(store: SchemaStore) -> None:
    """Hidden objects and use-only comments/defaults are absent from every returned shape."""
    visible = _table("public_orders", columns=("id", "tenant_key"))
    hidden = _table("secret_payroll", description="Executive salary support")
    relation = _relation("orders-payroll", visible, hidden)
    community = CommunityRecord(
        community_id="mixed",
        member_ids=(visible.node_id, hidden.node_id),
        relation_ids=(relation.relation_id,),
        description="Public orders joined to secret payroll.",
        algorithm="louvain",
        seed=42,
        algorithm_version="1",
        evidence_refs=(visible.node_id, hidden.node_id, relation.relation_id),
    )
    snapshot = _snapshot((visible, hidden), (relation,), (community,))
    await _publish(store, snapshot)
    access = _access((visible,))
    use_only_access = _access((visible,), use_only={("public_orders", "tenant_key")})
    retriever = GraphRetriever(store, _limits())

    context = await retriever.retrieve(
        RetrievalRequest(question="public orders", connection_id="warehouse"),
        access,
    )
    described = await retriever.describe(visible.node_id, use_only_access)
    serialized = context.model_dump_json()

    assert context.status == "ready"
    assert "secret_payroll" not in serialized
    assert "salary" not in serialized
    assert "Business description" not in serialized
    assert context.communities[0].member_ids == (visible.node_id,)
    assert context.communities[0].description == "Visible tables: public.public_orders."
    assert described.comment is None
    assert described.facets["columns"].reason is None
    use_only_column = next(column for column in described.columns if column.ref.path == ("tenant_key",))
    assert use_only_column.comment is None
    assert use_only_column.default is None
    with pytest.raises(GraphError) as forbidden:
        await retriever.describe(hidden.node_id, access)
    unknown = _table("unknown").node_id
    with pytest.raises(GraphError) as missing:
        await retriever.describe(unknown, access)
    assert (forbidden.value.code, forbidden.value.message) == (missing.value.code, missing.value.message)


async def test_ambiguous_connection_and_paths(store: SchemaStore) -> None:
    """Multiple plausible partitions or equal paths return sanitized clarification only."""
    first = _table("orders", connection_id="first")
    await _publish(store, _snapshot((first,)))
    second = _table("orders", connection_id="second")
    await store.publish_graph(_snapshot((second,)), expected_revision=0)
    access = _access((first, second))
    retriever = GraphRetriever(store, _limits())

    connection_result = await retriever.retrieve(RetrievalRequest(question="orders"), access)

    assert connection_result.status == "needs_clarification"
    assert connection_result.connection_id is None
    assert connection_result.tables == ()
    assert connection_result.clarification == "Specify one authorized connection."
    assert "first" not in connection_result.model_dump_json()
    assert "second" not in connection_result.model_dump_json()

    path_store = SchemaStore(store._db_path.with_name("paths.db"))
    left = _table("left")
    bridge_a = _table("bridge_a")
    bridge_b = _table("bridge_b")
    right = _table("right")
    path_snapshot = _snapshot(
        (left, bridge_a, bridge_b, right),
        (
            _relation("left-a", left, bridge_a),
            _relation("a-right", bridge_a, right),
            _relation("left-b", left, bridge_b),
            _relation("b-right", bridge_b, right),
        ),
    )
    await _publish(path_store, path_snapshot)
    path_result = await GraphRetriever(path_store, _limits()).retrieve(
        RetrievalRequest(
            question="",
            connection_id="warehouse",
            table_ids=(left.node_id, right.node_id),
        ),
        _access(path_snapshot.tables),
    )

    assert path_result.status == "needs_clarification"
    assert path_result.tables == ()
    assert path_result.clarification == "Specify which authorized join path to use."
    assert "bridge_a" not in path_result.model_dump_json()
    assert "bridge_b" not in path_result.model_dump_json()


async def test_budget_and_order(store: SchemaStore) -> None:
    """Table/column caps, truncation, and canonical ties remain stable after reload."""
    charlie = _table("charlie", columns=("z", "a"))
    alpha = _table("alpha", columns=("z", "a"))
    bravo = _table("bravo", columns=("z", "a"))
    snapshot = _snapshot((charlie, alpha, bravo))
    await _publish(store, snapshot)
    limits = _limits(max_tables=3, max_columns_per_table=1, max_context_tables=2, max_context_chars=4_000)
    retriever = GraphRetriever(store, limits)
    request = RetrievalRequest(question="", connection_id="warehouse")
    access = _access(snapshot.tables)

    first = await retriever.retrieve(request, access)
    second = await retriever.retrieve(request, access)

    assert first == second
    assert tuple(table.ref.table for table in first.tables) == ("alpha", "bravo")
    assert all(len(table.columns) == 1 for table in first.tables)
    assert first.truncated is True
    assert len(first.model_dump_json()) <= limits.max_context_chars
