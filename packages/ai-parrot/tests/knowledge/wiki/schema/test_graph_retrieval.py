"""Behavioral acceptance tests for authorized graph retrieval."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from parrot.knowledge.wiki.schema.graph_models import (
    CategoryRecord,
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
    assert (use_only_column.project, use_only_column.use) == (False, True)
    projectable = next(column for column in described.columns if column.ref.path == ("id",))
    assert (projectable.project, projectable.use) == (True, True)
    with pytest.raises(GraphError) as forbidden:
        await retriever.describe(hidden.node_id, access)
    unknown = _table("unknown").node_id
    with pytest.raises(GraphError) as missing:
        await retriever.describe(unknown, access)
    assert (forbidden.value.code, forbidden.value.message) == (missing.value.code, missing.value.message)


async def test_published_facts_carry_no_caller_rights(store: SchemaStore) -> None:
    """Caller rights exist only in filtered views; the stored snapshot keeps None."""
    table = _table("public_orders", columns=("id", "tenant_key"))
    await _publish(store, _snapshot((table,)))
    retriever = GraphRetriever(store, _limits())

    described = await retriever.describe(table.node_id, _access((table,)))
    stored = await store.read_graph("warehouse")

    assert all((column.project, column.use) == (True, True) for column in described.columns)
    assert all((column.project, column.use) == (None, None) for column in stored.tables[0].columns)


async def test_ambiguous_connection_and_paths(store: SchemaStore) -> None:
    """Connections stay sanitized while equal paths return authorized alternatives."""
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
    assert path_result.clarification == "Specify which authorized join path to use."
    assert {table.ref.table for table in path_result.tables} == {"left", "bridge_a", "bridge_b", "right"}
    assert path_result.alternatives == (("left-a", "a-right"), ("left-b", "b-right"))
    assert path_result.join_paths == ()


async def test_two_valid_join_paths_return_alternatives(store: SchemaStore) -> None:
    """Two eligible joins between the same tables are returned as authorized alternatives."""
    documents = _table("documents", columns=("id", "created_by_id", "updated_by_id"))
    users = _table("users")
    created_by = _relation("documents-created-by", documents, users, source_column=1)
    updated_by = _relation("documents-updated-by", documents, users, source_column=2)
    snapshot = _snapshot((documents, users), (created_by, updated_by))
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits()).retrieve(
        RetrievalRequest(
            question="",
            connection_id="warehouse",
            table_ids=(documents.node_id, users.node_id),
        ),
        _access(snapshot.tables),
    )

    assert result.status == "needs_clarification"
    assert {table.ref.table for table in result.tables} == {"documents", "users"}
    assert {relation.relation_id for relation in result.relations} == {"documents-created-by", "documents-updated-by"}
    assert result.alternatives == (("documents-created-by",), ("documents-updated-by",))
    assert result.join_paths == ()


async def test_unambiguous_paths_survive_an_ambiguous_pair(store: SchemaStore) -> None:
    """An ambiguous pair does not discard another accepted unambiguous join."""
    documents = _table("documents", columns=("id", "created_by_id", "updated_by_id"))
    users = _table("users")
    revisions = _table("revisions", columns=("id", "document_id"))
    created_by = _relation("documents-created-by", documents, users, source_column=1)
    updated_by = _relation("documents-updated-by", documents, users, source_column=2)
    document_revision = _relation("documents-revisions", documents, revisions, target_column=1)
    snapshot = _snapshot((documents, users, revisions), (created_by, updated_by, document_revision))
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits()).retrieve(
        RetrievalRequest(
            question="",
            connection_id="warehouse",
            table_ids=(documents.node_id, users.node_id, revisions.node_id),
        ),
        _access(snapshot.tables),
    )

    assert result.status == "needs_clarification"
    assert ("documents-created-by",) in result.alternatives
    assert ("documents-updated-by",) in result.alternatives
    assert result.join_paths == (("documents-revisions",),)
    assert {relation.relation_id for relation in result.relations} == {
        "documents-created-by",
        "documents-revisions",
        "documents-updated-by",
    }


@pytest.mark.parametrize(
    "overrides",
    [{"max_columns_per_table": 2}, {"max_context_chars": "tight"}],
    ids=["column-cap", "character-budget"],
)
async def test_alternatives_over_budget_are_dropped_without_losing_other_joins(
    store: SchemaStore, overrides: dict
) -> None:
    """Whole alternative paths are dropped; the unambiguous join and the clarification remain."""
    documents = _table("documents", columns=("id", "created_by_id", "updated_by_id", "folder_id"))
    users = _table("users")
    folders = _table("folders")
    relations = (
        _relation("documents-created-by", documents, users, source_column=1),
        _relation("documents-updated-by", documents, users, source_column=2),
        _relation("documents-folder", documents, folders, source_column=3),
    )
    snapshot = _snapshot((documents, users, folders), relations)
    await _publish(store, snapshot)
    request = RetrievalRequest(
        question="", connection_id="warehouse", table_ids=(documents.node_id, users.node_id, folders.node_id)
    )
    access = _access(snapshot.tables)
    if overrides.get("max_context_chars") == "tight":
        full = await GraphRetriever(store, _limits()).retrieve(request, access)
        overrides = {"max_context_chars": len(full.model_dump_json()) - 400}

    result = await GraphRetriever(store, _limits(**overrides)).retrieve(request, access)

    assert (result.status, result.truncated) == ("needs_clarification", True)
    assert result.join_paths == (("documents-folder",),)
    assert {table.ref.table for table in result.tables} == {"documents", "users", "folders"}
    assert len(result.model_dump_json()) <= _limits(**overrides).max_context_chars
    offered = {relation_id for path in result.alternatives for relation_id in path}
    assert {relation.relation_id for relation in result.relations} == offered | {"documents-folder"}
    if not result.alternatives:
        assert result.clarification == "The ambiguous join options do not fit the context budget; request fewer tables."


async def test_lone_unverified_candidate_is_not_offered_as_a_choice(store: SchemaStore) -> None:
    """A single ambiguous relation cannot be executed, so the clarification says so."""
    orders = _table("orders", columns=("id", "account_id"))
    accounts = _table("accounts")
    relation = _relation("orders-accounts", orders, accounts, source_column=1).model_copy(update={"state": "ambiguous"})
    snapshot = _snapshot((orders, accounts), (relation,))
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits()).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(orders.node_id, accounts.node_id)),
        _access(snapshot.tables),
    )

    assert result.status == "needs_clarification"
    assert result.clarification == (
        "The join candidates are unverified and cannot be queried until the host confirms a relation."
    )


async def test_ambiguous_pair_over_the_table_cap_stays_needs_clarification(store: SchemaStore) -> None:
    """Alternatives that exceed the table cap are dropped whole; the pair still asks for clarification."""
    alpha = _table("alpha", columns=("id", "left_id", "right_id"))
    left = _table("zz_left", columns=("id", "omega_id"))
    right = _table("zz_right", columns=("id", "omega_id"))
    omega = _table("omega")
    relations = (
        _relation("alpha-left", alpha, left, source_column=1),
        _relation("alpha-right", alpha, right, source_column=2),
        _relation("left-omega", left, omega, source_column=1),
        _relation("right-omega", right, omega, source_column=1),
    )
    snapshot = _snapshot((alpha, left, right, omega), relations)
    await _publish(store, snapshot)
    request = RetrievalRequest(question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id))

    result = await GraphRetriever(store, _limits(max_context_tables=3, max_candidates_per_table=1)).retrieve(
        request, _access(snapshot.tables)
    )

    assert (result.status, result.truncated) == ("needs_clarification", True)
    assert {table.ref.table for table in result.tables} == {"alpha", "omega"}
    assert result.alternatives == ()
    assert result.clarification == "The ambiguous join options do not fit the context budget; request fewer tables."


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


async def test_hidden_names_cannot_be_confirmed(store: SchemaStore) -> None:
    """Community IDs, structural hashes, stored prose and ordinals never cover hidden objects."""
    visible = _table("customers", columns=("id", "salary", "region"), description="Holds executive severance notes")
    hidden = _table("secret_layoffs")
    stored_id = hashlib.sha256(
        json.dumps(["1", hidden.node_id, visible.node_id], separators=(",", ":")).encode()
    ).hexdigest()
    community = CommunityRecord(
        community_id=stored_id,
        member_ids=(hidden.node_id, visible.node_id),
        relation_ids=(),
        description="mixed",
        algorithm="louvain",
        seed=42,
        algorithm_version="1",
        evidence_refs=(),
    )
    await _publish(store, _snapshot((visible, hidden), (), (community,)))
    partial = _access((visible,))
    grants = dict(partial.table_grants[visible.node_id])
    del grants[encode_column_id(visible.columns[1].ref)]
    access = partial.model_copy(update={"table_grants": {visible.node_id: grants}})

    context = await GraphRetriever(store, _limits()).retrieve(
        RetrievalRequest(question="customers", connection_id="warehouse"), access
    )

    table = context.tables[0]
    assert context.communities[0].community_id != stored_id
    assert table.structural_hash != visible.structural_hash
    assert "severance" not in context.model_dump_json()
    assert [column.ordinal for column in table.columns] == [1, 2]


async def test_hidden_tables_consume_no_budget_or_ranking(store: SchemaStore) -> None:
    """Hidden tables neither crowd out a granted one nor change truncation; noise words match nothing."""
    hidden = tuple(_table(f"hidden_{index}") for index in range(8))
    herd = _table("zebra_herd")
    noise = tuple(_table(f"misc_{index}") for index in range(6))
    await _publish(store, _snapshot((*hidden, herd, *noise)))
    retriever = GraphRetriever(store, _limits(max_context_tables=3))
    access = _access((herd, *noise))

    context = await retriever.retrieve(
        RetrievalRequest(question="how many of the zebra herd are in a zoo", connection_id="warehouse"), access
    )
    nothing = await retriever.retrieve(
        RetrievalRequest(question="what is the total of a xylophone", connection_id="warehouse"), access
    )

    assert [table.ref.table for table in context.tables] == ["zebra_herd"]
    assert context.truncated is False
    assert nothing.status == "empty"
    assert (await retriever.describe(herd.node_id, _access((herd,)))).ref.table == "zebra_herd"
    with pytest.raises(GraphError) as oversized:
        await GraphRetriever(store, _limits(max_tables=5)).describe(herd.node_id, access)
    assert oversized.value.code == "catalog_limit_exceeded"


async def test_caps_never_hide_a_join_or_an_ambiguity(store: SchemaStore) -> None:
    """Hop, candidate, column, table and size budgets never yield a ready context with a cut join."""
    alpha = _table("alpha_accounts")
    bridge = _table("zz_link", columns=("note", "left_fk", "right_fk"))
    omega = _table("omega_events")
    relations = (
        _relation("alpha-link", bridge, alpha, source_column=1),
        _relation("link-omega", bridge, omega, source_column=2),
    )
    snapshot = _snapshot((alpha, bridge, omega), relations)
    await _publish(store, snapshot)
    access = _access(snapshot.tables)
    request = RetrievalRequest(question="alpha omega", connection_id="warehouse")

    one_hop = await GraphRetriever(store, _limits(max_hops=1)).retrieve(request, access)
    full = await GraphRetriever(store, _limits(max_candidates_per_table=1)).retrieve(request, access)
    narrow = await GraphRetriever(store, _limits(max_columns_per_table=1)).retrieve(request, access)
    two_columns = await GraphRetriever(store, _limits(max_columns_per_table=2)).retrieve(request, access)
    two_tables = await GraphRetriever(store, _limits(max_context_tables=2)).retrieve(request, access)

    assert one_hop.join_paths == ()
    assert len(full.relations) == 2
    assert (narrow.status, narrow.truncated) == ("empty", True)
    assert [c.ref.path[0] for t in two_columns.tables if t.ref.table == "zz_link" for c in t.columns] == [
        "left_fk",
        "right_fk",
    ]
    assert (two_tables.status, two_tables.truncated) == ("empty", True)
    size = len(full.model_dump_json())
    for percent in (90, 70, 40, 10):
        limited = await GraphRetriever(store, _limits(max_context_chars=size * percent // 100)).retrieve(
            request, access
        )
        assert limited.truncated is True
        assert limited.status == "empty" or len(limited.relations) == 2


async def test_join_support_requires_use_and_visible_evidence(store: SchemaStore) -> None:
    """A join needs use grants and non-sample evidence that names only visible objects."""
    left = _table("left_side")
    right = _table("right_side")
    relation = _relation("left-right", left, right)
    sampled = relation.model_copy(update={"evidence": (Evidence(kind="sample", source_refs=(), detail="s"),)})
    foreign = relation.model_copy(
        update={
            "evidence": (
                *relation.evidence,
                Evidence(kind="name", source_refs=(_table("secret").node_id,), detail="s"),
            )
        }
    )
    request = RetrievalRequest(question="left right", connection_id="warehouse")
    access = _access((left, right))
    no_use = access.model_copy(
        update={
            "table_grants": {
                **access.table_grants,
                right.node_id: {encode_column_id(right.columns[0].ref): ColumnGrant(project=True, use=False)},
            }
        }
    )
    for revision, candidate, caller, expected in (
        (1, relation, access, 1),
        (2, relation, no_use, 0),
        (3, sampled, access, 0),
        (4, foreign, access, 0),
    ):
        await _publish(store, _snapshot((left, right), (candidate,), revision=revision))
        context = await GraphRetriever(store, _limits()).retrieve(request, caller)
        assert len(context.relations) == expected


async def test_partial_caller_keeps_supported_prose(store: SchemaStore) -> None:
    """A partial caller keeps stored prose whose complete support is visible."""
    visible = _table("public_orders", columns=("id", "account_id"), description="Supported business prose")
    hidden = _table("private_accounts")
    evidence = Evidence(
        kind="llm",
        source_refs=(visible.node_id, *(encode_column_id(column.ref) for column in visible.columns)),
        detail="prompt=enrichment-v3",
        model="model-v1",
        prompt_digest="private-digest",
    )
    visible = visible.model_copy(update={"description_evidence": (evidence,)})
    snapshot = _snapshot((visible, hidden))
    await _publish(store, snapshot)

    described = await GraphRetriever(store, _limits()).describe(visible.node_id, _access((visible,)))

    assert described.description == "Supported business prose"
    assert described.comment is None
    assert len(described.description_evidence) == 1
    returned_evidence = described.description_evidence[0]
    assert returned_evidence.detail == "Visible llm metadata support."
    assert returned_evidence.model is None
    assert returned_evidence.prompt_digest is None
    assert returned_evidence.source_refs == ()


async def test_partial_caller_falls_back_when_support_hidden_or_comment_derived(store: SchemaStore) -> None:
    """Hidden support and comment-derived prose both use deterministic visible prose."""
    visible = _table("public_orders", description="Stored private prose")
    hidden = _table("private_accounts")
    access = _access((visible,))
    retriever = GraphRetriever(store, _limits())
    hidden_support = Evidence(
        kind="llm",
        source_refs=(visible.node_id, encode_column_id(hidden.columns[0].ref)),
        detail="prompt=enrichment-v3",
        model="model-v1",
        prompt_digest="private-digest",
    )
    hidden_derived = visible.model_copy(update={"description_evidence": (hidden_support,)})
    await _publish(store, _snapshot((hidden_derived, hidden)))

    hidden_result = await retriever.describe(visible.node_id, access)

    comment_support = Evidence(kind="comment", source_refs=(visible.node_id,), detail="table comment in prompt")
    comment_derived = visible.model_copy(
        update={
            "description_evidence": (
                hidden_support.model_copy(update={"source_refs": (visible.node_id,)}),
                comment_support,
            )
        }
    )
    await _publish(store, _snapshot((comment_derived, hidden), revision=2))

    comment_result = await retriever.describe(visible.node_id, access)

    expected = "Visible table public.public_orders; columns: id."
    assert hidden_result.description == expected
    assert hidden_result.description_evidence == ()
    assert comment_result.description == expected
    assert comment_result.description_evidence == ()
    assert comment_result.comment is None


async def test_partial_caller_never_sees_prose_without_support_refs(store: SchemaStore) -> None:
    """Prose whose evidence names no support cannot be proven visible, so it is withheld."""
    visible = _table("public_orders", description="Unsupported private prose")
    hidden = _table("private_accounts")
    unsupported = Evidence(kind="human", source_refs=(), detail="host annotation by operator")
    visible = visible.model_copy(update={"description_evidence": (unsupported,)})
    await _publish(store, _snapshot((visible, hidden)))

    described = await GraphRetriever(store, _limits()).describe(visible.node_id, _access((visible,)))

    assert described.description == "Visible table public.public_orders; columns: id."


async def test_partial_caller_never_sees_hidden_refs_in_category_evidence(store: SchemaStore) -> None:
    """Category evidence naming a hidden column is withheld, so the column identity cannot leak."""
    table = _table("public_orders", columns=("id", "secret_margin"))
    visible_id, hidden_id = (encode_column_id(column.ref) for column in table.columns)
    wide = Evidence(
        kind="llm",
        source_refs=(table.node_id, visible_id, hidden_id),
        detail="prompt=enrichment-v3",
        model="model-v1",
        prompt_digest="private-digest",
    )
    narrow = Evidence(kind="name", source_refs=(table.node_id,), detail="taxonomy match")
    category = CategoryRecord(category_id="sales", label="Sales", aliases=(), description="Sales data", evidence=())
    plain = _snapshot((table,))
    table = table.model_copy(update={"category_ids": ("sales",), "category_evidence": {"sales": (wide, narrow)}})
    await _publish(store, plain.model_copy(update={"tables": (table,), "categories": (category,)}))
    access = _access((table,))
    partial = access.model_copy(
        update={"table_grants": {table.node_id: {visible_id: ColumnGrant(project=True, use=True)}}}
    )

    described = await GraphRetriever(store, _limits()).describe(table.node_id, partial)

    assert described.category_ids == ("sales",)
    assert [item.kind for item in described.category_evidence["sales"]] == ["name"]
    assert hidden_id not in described.model_dump_json()


async def test_partial_caller_never_sees_comment_derived_model_categories(store: SchemaStore) -> None:
    """A model category drawn from a commented prompt needs the full partition view, like the prose."""
    visible = _table("public_orders")
    hidden = _table("private_accounts")
    support = (visible.node_id, *(encode_column_id(column.ref) for column in visible.columns))
    evidence = (
        Evidence(kind="llm", source_refs=support, detail="prompt=enrichment-v3", model="model-v1"),
        Evidence(kind="comment", source_refs=(visible.node_id,), detail="table comment in prompt"),
    )
    category = CategoryRecord(
        category_id="secret_pipeline", label="Secret pipeline", aliases=(), description="Pipeline", evidence=evidence
    )
    sales = CategoryRecord(category_id="sales", label="Sales", aliases=(), description="Sales data", evidence=())
    plain = _snapshot((visible, hidden))
    visible = visible.model_copy(
        update={
            "category_ids": ("sales", "secret_pipeline"),
            "category_evidence": {"sales": evidence, "secret_pipeline": evidence},
        }
    )
    await _publish(store, plain.model_copy(update={"tables": (visible, hidden), "categories": (sales, category)}))
    retriever = GraphRetriever(store, _limits())

    partial = await retriever.describe(visible.node_id, _access((visible,)))
    complete = await retriever.describe(visible.node_id, _access((visible, hidden)))

    assert partial.category_ids == ()
    assert "pipeline" not in partial.model_dump_json()
    assert complete.category_ids == ("sales", "secret_pipeline")


async def test_category_assigned_only_from_hidden_columns_is_withheld(store: SchemaStore) -> None:
    """An assignment whose whole support is hidden is dropped, not shown without evidence."""
    table = _table("public_orders", columns=("id", "secret_margin"))
    visible_id, hidden_id = (encode_column_id(column.ref) for column in table.columns)
    wide = Evidence(
        kind="llm", source_refs=(table.node_id, visible_id, hidden_id), detail="prompt=enrichment-v3", model="m"
    )
    category = CategoryRecord(category_id="sales", label="Sales", aliases=(), description="Sales data", evidence=())
    plain = _snapshot((table,))
    table = table.model_copy(update={"category_ids": ("sales",), "category_evidence": {"sales": (wide,)}})
    await _publish(store, plain.model_copy(update={"tables": (table,), "categories": (category,)}))
    partial = _access((table,)).model_copy(
        update={"table_grants": {table.node_id: {visible_id: ColumnGrant(project=True, use=True)}}}
    )

    described = await GraphRetriever(store, _limits()).describe(table.node_id, partial)

    assert described.category_ids == ()
    assert described.category_evidence == {}


@pytest.mark.parametrize("shrink", [0, 900], ids=["path-limit", "narrowed"])
async def test_eligible_alternative_survives_the_path_limit_and_narrowing(store: SchemaStore, shrink: int) -> None:
    """Unverified candidates never push the only usable alternative out of the offer."""
    names = ("a_id", "b_id", "c_id", "d_id", "z_id")
    documents = _table("documents", columns=("id", *names))
    users = _table("users")
    relations = tuple(
        _relation(f"{name[0]}-join", documents, users, source_column=index).model_copy(
            update={"state": "eligible" if name == "z_id" else "ambiguous"}
        )
        for index, name in enumerate(names, start=1)
    )
    snapshot = _snapshot((documents, users), relations)
    await _publish(store, snapshot)
    request = RetrievalRequest(question="", connection_id="warehouse", table_ids=(documents.node_id, users.node_id))
    access = _access(snapshot.tables)
    full = await GraphRetriever(store, _limits()).retrieve(request, access)
    limits = _limits(max_context_chars=len(full.model_dump_json()) - shrink) if shrink else _limits()

    result = await GraphRetriever(store, limits).retrieve(request, access)

    assert ("z-join",) in result.alternatives
    assert len(result.alternatives) == (2 if shrink else 4)
    assert result.clarification == "Specify which authorized join path to use."


async def test_column_truncated_table_drops_description_evidence(store: SchemaStore) -> None:
    """A column-capped table returns generated prose without the stored description's provenance."""
    base = _table("orders", columns=("id", "status", "total"))
    orders = base.model_copy(
        update={"description_evidence": (Evidence(kind="human", source_refs=(base.node_id,), detail="host"),)}
    )
    snapshot = _snapshot((orders,))
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_columns_per_table=2)).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(orders.node_id,)),
        _access(snapshot.tables),
    )

    assert result.tables[0].description.startswith("Visible table")
    assert result.tables[0].description_evidence == ()


async def test_alternatives_narrow_to_two_paths_to_fit_the_table_cap(store: SchemaStore) -> None:
    """Three bridge paths over the table cap are narrowed to two whole paths."""
    alpha = _table("alpha", columns=("id", "b1_id", "b2_id", "b3_id"))
    bridges = [_table(name, columns=("id", "omega_id")) for name in ("b1", "b2", "b3")]
    omega = _table("omega")
    relations = (
        *(_relation(f"alpha-{b.ref.table}", alpha, b, source_column=i) for i, b in enumerate(bridges, start=1)),
        *(_relation(f"{b.ref.table}-omega", b, omega, source_column=1) for b in bridges),
    )
    snapshot = _snapshot((alpha, *bridges, omega), relations)
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=4)).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id)),
        _access(snapshot.tables),
    )

    assert (result.status, result.truncated) == ("needs_clarification", True)
    assert len(result.alternatives) == 2
    assert len(result.tables) == 4


async def test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap(store: SchemaStore) -> None:
    """An ambiguous pair narrowed to its ends keeps the unambiguous join of the same request."""
    alpha = _table("alpha", columns=("id", "left_id", "right_id", "gamma_id"))
    left = _table("zz_left", columns=("id", "omega_id"))
    right = _table("zz_right", columns=("id", "omega_id"))
    omega = _table("omega")
    gamma = _table("gamma")
    relations = (
        _relation("alpha-left", alpha, left, source_column=1),
        _relation("alpha-right", alpha, right, source_column=2),
        _relation("left-omega", left, omega, source_column=1),
        _relation("right-omega", right, omega, source_column=1),
        _relation("alpha-gamma", alpha, gamma, source_column=3),
    )
    snapshot = _snapshot((alpha, left, right, omega, gamma), relations)
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=3)).retrieve(
        RetrievalRequest(
            question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, gamma.node_id)
        ),
        _access(snapshot.tables),
    )

    assert result.status == "needs_clarification"
    assert result.truncated
    assert ("alpha-gamma",) in result.join_paths
    assert {table.ref.table for table in result.tables} == {"alpha", "omega", "gamma"}


def _bridged(*, gamma: bool = False) -> tuple[list[TableNode], GraphSnapshot]:
    """Return alpha–omega over zz_left/zz_right, optionally with gamma joined to alpha."""
    alpha = _table("alpha", columns=("id", "left_id", "right_id", "gamma_id"))
    left = _table("zz_left", columns=("id", "omega_id"))
    right = _table("zz_right", columns=("id", "omega_id"))
    omega = _table("omega")
    tables = [alpha, left, right, omega]
    relations = [
        _relation("alpha-left", alpha, left, source_column=1),
        _relation("alpha-right", alpha, right, source_column=2),
        _relation("left-omega", left, omega, source_column=1),
        _relation("right-omega", right, omega, source_column=1),
    ]
    if gamma:
        tables.append(_table("gamma"))
        relations.append(_relation("alpha-gamma", alpha, tables[-1], source_column=3))
    return tables, _snapshot(tuple(tables), tuple(relations))


@pytest.mark.parametrize("cap", [3, 4, 5])
async def test_alternatives_fit_after_accepted_tables_at_every_cap(store: SchemaStore, cap: int) -> None:
    """A larger table cap never empties the context: tables and joins first, alternatives after."""
    tables, snapshot = _bridged(gamma=True)
    await _publish(store, snapshot)
    alpha, _left, _right, omega, gamma = tables

    result = await GraphRetriever(store, _limits(max_context_tables=cap)).retrieve(
        RetrievalRequest(
            question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, gamma.node_id)
        ),
        _access(snapshot.tables),
    )

    assert result.status == "needs_clarification"
    assert ("alpha-gamma",) in result.join_paths
    if cap in (3, 4):
        assert {table.ref.table for table in result.tables} == {"alpha", "omega", "gamma"}
        assert result.alternatives == ()
        assert result.truncated is True
    else:
        assert len(result.tables) == 5
        assert result.alternatives


async def test_lexical_bridge_of_a_dropped_pair_is_not_accepted(store: SchemaStore) -> None:
    """A lexical candidate whose joins would complete a dropped pair's route is not accepted."""
    _tables, snapshot = _bridged()
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=3, max_candidates_per_table=1)).retrieve(
        RetrievalRequest(question="alpha omega", connection_id="warehouse"), _access(snapshot.tables)
    )

    assert {table.ref.table for table in result.tables} == {"alpha", "omega"}
    assert result.join_paths == ()
    assert result.alternatives == ()
    assert (result.status, result.truncated) == ("needs_clarification", True)
    assert result.clarification == "The ambiguous join options do not fit the context budget; request fewer tables."


async def test_explicit_bridge_of_a_dropped_pair_shows_no_route(store: SchemaStore) -> None:
    """A requested bridge table stays, but the joins that would complete the dropped route are withheld."""
    tables, snapshot = _bridged()
    await _publish(store, snapshot)
    alpha, left, _right, omega = tables

    result = await GraphRetriever(store, _limits(max_context_tables=3)).retrieve(
        RetrievalRequest(
            question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, left.node_id)
        ),
        _access(snapshot.tables),
    )

    assert {table.ref.table for table in result.tables} == {"alpha", "omega", "zz_left"}
    assert result.join_paths == ()
    assert result.alternatives == ()
    assert not {"alpha-left", "left-omega"} & {relation.relation_id for relation in result.relations}
    assert (result.status, result.truncated) == ("needs_clarification", True)


def _interlocked(*, isolated: bool = False) -> tuple[list[TableNode], GraphSnapshot]:
    """Return two ambiguous pairs whose routes run through each other's ends, optionally with a lone table."""
    first = _table("ta", columns=("id", "b_id", "c_id", "d_id"), description="kappa lambda sigma theta")
    second = _table("tb", columns=("id", "e_id"), description="kappa lambda sigma")
    third = _table("tc", columns=("id", "e_id"), description="none")
    fourth = _table("td", columns=("id", "e_id"), description="kappa")
    fifth = _table("te", description="kappa lambda")
    tables = [first, second, third, fourth, fifth]
    relations = (
        _relation("a-b", first, second, source_column=1),
        _relation("a-c", first, third, source_column=2),
        _relation("a-d", first, fourth, source_column=3),
        _relation("b-e", second, fifth, source_column=1),
        _relation("c-e", third, fifth, source_column=1),
        _relation("d-e", fourth, fifth, source_column=1),
    )
    if isolated:
        tables.append(_table("tf", columns=("id", "c0", "c1", "c2", "c3", "c4", "c5"), description="kappa"))
    return tables, _snapshot(tuple(tables), relations)


@pytest.mark.parametrize(("cap", "isolated"), [(3, False), (4, False), (5, False), (5, True)])
async def test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous(
    store: SchemaStore, cap: int, isolated: bool
) -> None:
    """Withholding routes never empties the accepted candidates or turns a dropped ambiguity into ready."""
    _tables, snapshot = _interlocked(isolated=isolated)
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=cap)).retrieve(
        RetrievalRequest(question="kappa lambda sigma theta", connection_id="warehouse"), _access(snapshot.tables)
    )

    assert result.status == "needs_clarification"
    assert "ta" in {table.ref.table for table in result.tables}


@pytest.mark.parametrize("explicit", [True, False])
async def test_no_route_is_shown_when_the_character_budget_narrows_alternatives(
    store: SchemaStore, explicit: bool
) -> None:
    """A rung rejected by the character budget never leaves one of its paths behind as resolved joins."""
    tables, snapshot = _bridged()
    await _publish(store, snapshot)
    alpha, left, _right, omega = tables
    request = (
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, left.node_id))
        if explicit
        else RetrievalRequest(question="alpha omega zz_left", connection_id="warehouse")
    )

    for max_context_chars in range(2_000, 12_000, 100):
        result = await GraphRetriever(store, _limits(max_context_chars=max_context_chars)).retrieve(
            request, _access(snapshot.tables)
        )
        shown = {relation_id for path in result.join_paths for relation_id in path}
        for route in (("alpha-left", "left-omega"), ("alpha-right", "right-omega")):
            offered = any(set(path) == set(route) for path in result.alternatives)
            assert offered or not set(route) <= shown, (max_context_chars, result.join_paths)


async def test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route(store: SchemaStore) -> None:
    """Withholding a route drops its worst-ranked candidate, never a better-ranked one."""
    ta = _table("ta", columns=("id", "c_id", "d_id"), description="kappa lambda")
    tb = _table("tb", columns=("id", "c_id", "d_id"), description="kappa")
    tc = _table("tc", description="kappa lambda sigma")
    td = _table("td", description="none")
    snapshot = _snapshot(
        (ta, tb, tc, td),
        (
            _relation("a-c", ta, tc, source_column=1),
            _relation("a-d", ta, td, source_column=2),
            _relation("b-c", tb, tc, source_column=1),
            _relation("b-d", tb, td, source_column=2),
        ),
    )
    await _publish(store, snapshot)
    request = RetrievalRequest(question="kappa lambda sigma", connection_id="warehouse")

    results = {
        cap: await GraphRetriever(store, _limits(max_context_tables=cap)).retrieve(request, _access(snapshot.tables))
        for cap in (2, 3)
    }

    for cap, result in results.items():
        assert {table.ref.table for table in result.tables} == {"tc", "ta"}, cap
        assert result.join_paths == (("a-c",),), cap
    assert (results[3].status, results[3].truncated) == ("needs_clarification", True)


async def test_route_ending_on_a_bridge_table_is_not_shown(store: SchemaStore) -> None:
    """A complete route of an ambiguous pair is withheld even when one of its ends is only a bridge."""
    columns = ("id", "c0", "c1", "c2", "c3", "c4", "c5")
    names = ("ta", "tb", "tc", "td", "te", "tf")
    descriptions = {
        "tc": "kappa lambda sigma theta omicron upsilon",
        "te": "kappa lambda sigma theta omicron",
        "tb": "kappa lambda sigma theta",
        "ta": "kappa lambda sigma",
        "tf": "kappa lambda",
        "td": "kappa",
    }
    tables = {name: _table(name, columns=columns, description=descriptions[name]) for name in names}
    edges = ("ad", "bc", "bd", "ce", "de", "df", "ef")
    snapshot = _snapshot(
        tuple(tables.values()),
        tuple(
            _relation(edge, tables[f"t{edge[0]}"], tables[f"t{edge[1]}"], source_column=names.index(f"t{edge[1]}") + 1)
            for edge in edges
        ),
    )
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=5)).retrieve(
        RetrievalRequest(question="kappa lambda sigma theta omicron upsilon", connection_id="warehouse"),
        _access(snapshot.tables),
    )

    shown = {relation_id for path in result.join_paths for relation_id in path}
    for route in (("bc", "bd"), ("ce", "de")):
        offered = any(set(path) == set(route) for path in result.alternatives)
        assert offered or not set(route) <= shown, result.join_paths
    assert result.status == "needs_clarification"
    assert "tc" in {table.ref.table for table in result.tables}


async def test_character_budget_drops_worst_candidates_instead_of_emptying(store: SchemaStore) -> None:
    """When no rung fits, the worst-ranked candidates give way and the best-ranked table stays."""
    columns = tuple(f"c{index}" for index in range(12))
    descriptions = ("kappa lambda sigma theta omicron", "kappa lambda", "kappa lambda", "kappa", "none", "none")
    tables = [_table(f"t{index}", columns=columns, description=text) for index, text in enumerate(descriptions)]
    edges = ((2, 3), (2, 4), (1, 4), (0, 1), (0, 4), (3, 4), (0, 2), (0, 3), (1, 3), (2, 5))
    relations = tuple(
        _relation(
            f"r{number:02d}",
            tables[source],
            tables[target],
            source_column=target + 1,
            target_column=source + 1,
            state="ambiguous" if number == 5 else "eligible",
        )
        for number, (source, target) in enumerate(edges)
    )
    snapshot = _snapshot(tuple(tables), relations)
    await _publish(store, snapshot)
    request = RetrievalRequest(question="kappa lambda sigma theta omicron upsilon", connection_id="warehouse")

    for cap in (3, 4, 6):
        limits = _limits(max_context_tables=cap, max_context_chars=4526, max_columns_per_table=12)
        result = await GraphRetriever(store, limits).retrieve(request, _access(snapshot.tables))
        assert result.status == "needs_clarification", cap
        assert "t0" in {table.ref.table for table in result.tables}, cap
        assert result.truncated, cap


async def test_column_budget_drops_the_worst_candidate_instead_of_emptying(store: SchemaStore) -> None:
    """A later join that needs too many key columns is left out; the better-ranked join stays."""
    ta = _table("ta", columns=("id", "b_id"), description="kappa lambda sigma")
    tb = _table("tb", columns=("id", "other"), description="kappa lambda")
    tc = _table("tc", columns=("id", "b_id"), description="kappa")
    snapshot = _snapshot(
        (ta, tb, tc),
        (_relation("a-b", ta, tb, source_column=1), _relation("c-b", tc, tb, source_column=1, target_column=1)),
    )
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_columns_per_table=1)).retrieve(
        RetrievalRequest(question="kappa lambda sigma", connection_id="warehouse"), _access(snapshot.tables)
    )

    assert (result.status, result.truncated) == ("ready", True)
    assert {table.ref.table for table in result.tables} == {"ta", "tb"}
    assert result.join_paths == (("a-b",),)


async def test_character_budget_never_deletes_the_best_ranked_table(store: SchemaStore) -> None:
    """An unjoined best-ranked table is kept in preference to a lower-ranked join."""
    descriptions = ("kappa lambda sigma theta", "kappa lambda sigma", "kappa lambda", "kappa")
    top, second, third, fourth = (
        _table(f"t{index}", columns=("id", "fk"), description=text) for index, text in enumerate(descriptions)
    )
    snapshot = _snapshot((top, second, third, fourth), (_relation("t1-t3", second, fourth, source_column=1),))
    await _publish(store, snapshot)
    request = RetrievalRequest(question="kappa lambda sigma theta", connection_id="warehouse")

    for max_context_chars in range(800, 8_000, 50):
        result = await GraphRetriever(store, _limits(max_context_chars=max_context_chars)).retrieve(
            request, _access(snapshot.tables)
        )
        names = {table.ref.table for table in result.tables}
        assert result.status == "empty" or "t0" in names, (max_context_chars, names)
