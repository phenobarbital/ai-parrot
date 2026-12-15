"""Reusable GraphPersistence conformance cases (FEAT-540 M7, FEAT-1022 M1).

Import the ``case_*`` coroutines (or ``ALL_CASES`` / ``STATELESS_CASES`` / ``DATED_CASES`` / ``CROSSING_CASES`` /
``EMBEDDING_CASES``) from a per-backend test and call each with a fresh ``persistence`` and a ``ctx`` that has a
``tenant_id``. Every case derives its expectations from the semantics documented on
``parrot.knowledge.graphindex.protocols.GraphPersistence``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import numpy as np

from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery
from parrot.knowledge.graphindex.protocols import edge_key
from parrot.knowledge.graphindex.schema import EdgeKind, GraphUpdate, NodeKind, UniversalEdge, UniversalNode

Case = Callable[[Any, Any], Awaitable[None]]


def _node(node_id: str, title: str = "", source_uri: str = "doc.py") -> UniversalNode:
    return UniversalNode(node_id=node_id, kind=NodeKind.SYMBOL, title=title or node_id, source_uri=source_uri)


def _edge(src: str, dst: str, kind: EdgeKind = EdgeKind.REFERENCES) -> UniversalEdge:
    return UniversalEdge(source_id=src, target_id=dst, kind=kind)


def _update(**kwargs: Any) -> GraphUpdate:
    kwargs.setdefault("agent_id", "conformance")
    kwargs.setdefault("asserted_by", "conformance")
    return GraphUpdate(**kwargs)


async def _graph(persistence: Any, ctx: Any) -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
    nodes, edges = await persistence.load_graph(ctx)
    return {n.node_id: n for n in nodes}, sorted((e.source_id, e.target_id, e.kind.value) for e in edges)


async def case_apply_and_revert(persistence: Any, ctx: Any) -> None:
    """apply_update lands the write; reverting restores the pre-image (no node left behind)."""
    receipt = await persistence.apply_update(ctx, _update(nodes=[_node("a")]))
    nodes, _ = await _graph(persistence, ctx)
    assert set(nodes) == {"a"}
    result = await persistence.revert_commit(ctx, receipt.commit_id)
    assert "error" not in result, result
    nodes, _ = await _graph(persistence, ctx)
    assert nodes == {}


async def case_seq_monotonic(persistence: Any, ctx: Any) -> None:
    """Successive commits get distinct ids and all appear in the commit history."""
    ids = []
    for i in range(3):
        receipt = await persistence.apply_update(ctx, _update(nodes=[_node(f"n{i}")]))
        ids.append(receipt.commit_id)
    assert len(set(ids)) == 3
    listed = {c["commit_id"] for c in await persistence.list_commits(ctx, limit=10)}
    assert set(ids) <= listed


async def case_edge_key_identity(persistence: Any, ctx: Any) -> None:
    """Edge identity is ``source|target|kind``; a duplicate in one commit yields one stored edge."""
    assert edge_key("a", "b", "references") == "a|b|references"
    edge = _edge("a", "b")
    await persistence.apply_update(ctx, _update(nodes=[_node("a"), _node("b")], edges=[edge, edge]))
    _, edges = await _graph(persistence, ctx)
    assert edges == [("a", "b", EdgeKind.REFERENCES.value)]


async def case_incident_edge_preimages(persistence: Any, ctx: Any) -> None:
    """Removing a node removes its incident edges; reverting restores the node AND the edges."""
    await persistence.apply_update(ctx, _update(nodes=[_node("a"), _node("b")], edges=[_edge("a", "b")]))
    receipt = await persistence.apply_update(ctx, _update(removed_nodes=["a"]))
    nodes, edges = await _graph(persistence, ctx)
    assert set(nodes) == {"b"} and edges == []
    result = await persistence.revert_commit(ctx, receipt.commit_id)
    assert "error" not in result, result
    nodes, edges = await _graph(persistence, ctx)
    assert set(nodes) == {"a", "b"}
    assert edges == [("a", "b", EdgeKind.REFERENCES.value)]


async def case_revert_conflict(persistence: Any, ctx: Any) -> None:
    """Reverting a commit is refused while a later commit touched one of its items."""
    first = await persistence.apply_update(ctx, _update(nodes=[_node("a", "one")]))
    await persistence.apply_update(ctx, _update(nodes=[_node("a", "two")]))
    result = await persistence.revert_commit(ctx, first.commit_id)
    assert "error" in result, result
    nodes, _ = await _graph(persistence, ctx)
    assert nodes["a"].title == "two"


async def case_slice_atomic_idempotent(persistence: Any, ctx: Any, *, stores: bool = True) -> None:
    """replace_document_slice swaps a document's items and is idempotent on identical input.

    Args:
        persistence: Backend under test.
        ctx: Tenant context.
        stores: ``False`` for a backend that keeps nothing (the null backend): only idempotence is asserted.
    """
    uri = "slice.py"
    nodes = [_node("s1", source_uri=uri), _node("s2", source_uri=uri)]
    edges = [_edge("s1", "s2")]
    await persistence.replace_document_slice(ctx, uri, nodes, edges)
    first = await _graph(persistence, ctx)
    await persistence.replace_document_slice(ctx, uri, nodes, edges)
    second = await _graph(persistence, ctx)
    assert set(first[0]) == set(second[0]) and first[1] == second[1]
    if stores:
        assert set(first[0]) == {"s1", "s2"}
        assert first[1] == [("s1", "s2", EdgeKind.REFERENCES.value)]
        await persistence.replace_document_slice(ctx, uri, [_node("s3", source_uri=uri)], [])
        swapped, swapped_edges = await _graph(persistence, ctx)
        assert set(swapped) == {"s3"} and swapped_edges == []


async def case_missing_store_reads_empty(persistence: Any, ctx: Any) -> None:
    """A tenant that never wrote reads as an empty graph, never as an error."""
    nodes, edges = await persistence.load_graph(ctx)
    assert list(nodes) == [] and list(edges) == []


async def case_errors_propagate(broken: Any, ctx: Any) -> None:
    """A write against a backend whose store is unusable raises instead of returning an empty result.

    Args:
        broken: A backend instance whose underlying store cannot be written (supplied by the per-backend test).
        ctx: Tenant context.
    """
    try:
        await broken.persist_graph(ctx, [_node("x")], [])
    except Exception:  # noqa: BLE001 - any driver exception proves propagation
        return
    raise AssertionError("backend swallowed a store failure")


def _day(n: int) -> datetime:
    return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=n)


async def case_newest_source_date_wins(persistence: Any, ctx: Any) -> None:
    """Any load order leaves the newest source date as the current version."""
    for day, title in ((120, "may"), (0, "january"), (150, "june"), (31, "february")):
        await persistence.persist_graph(ctx, [_node("promo", title).model_copy(update={"source_date": _day(day)})], [])
        nodes, _ = await _graph(persistence, ctx)
        assert nodes["promo"].title == ("may" if day in (120, 0) else "june")
    assert nodes["promo"].source_date == _day(150)


async def case_equal_dates_last_ingestion_wins(persistence: Any, ctx: Any) -> None:
    """With the same source date, or without any, the last ingestion is current."""
    for title in ("one", "two"):
        dated = _node("dated", title).model_copy(update={"source_date": _day(10)})
        await persistence.persist_graph(ctx, [dated, _node("undated", title)], [])
    nodes, _ = await _graph(persistence, ctx)
    assert nodes["dated"].title == "two" and nodes["undated"].title == "two"


async def case_body_dates_and_edge_attributes_round_trip(persistence: Any, ctx: Any) -> None:
    """Body, dates and attributes of nodes and edges survive a save and a load."""
    node = _node("a").model_copy(
        update={"body": "full text", "source_date": _day(3), "domain_tags": {"to": ["x", "y"]}}
    )
    edge = _edge("a", "b").model_copy(
        update={"source_date": _day(3), "domain_tags": {"roles": ["from", "cc"], "name": "Steven"}}
    )
    await persistence.persist_graph(ctx, [node, _node("b")], [edge])
    nodes, edges = await persistence.load_graph(ctx)
    stored = next(n for n in nodes if n.node_id == "a")
    assert (stored.body, stored.source_date, stored.domain_tags) == ("full text", _day(3), {"to": ["x", "y"]})
    assert (edges[0].source_date, edges[0].domain_tags) == (_day(3), edge.domain_tags)


async def case_late_edge_keeps_current_attributes(persistence: Any, ctx: Any) -> None:
    """An older edge never replaces the attributes of a newer one."""
    for day, role in ((20, "from"), (5, "cc")):
        edge = _edge("a", "b").model_copy(update={"source_date": _day(day), "domain_tags": {"roles": [role]}})
        await persistence.persist_graph(ctx, [_node("a"), _node("b")], [edge])
    _, edges = await persistence.load_graph(ctx)
    assert [e.domain_tags for e in edges] == [{"roles": ["from"]}]


async def case_slice_keeps_relations_of_other_documents(persistence: Any, ctx: Any) -> None:
    """Replacing a document keeps the relations that other documents have with the nodes that stay."""
    await persistence.replace_document_slice(ctx, "a.py", [_node("a1", source_uri="a.py")], [])
    await persistence.replace_document_slice(ctx, "b.py", [_node("b1", source_uri="b.py")], [_edge("b1", "a1")])
    await persistence.replace_document_slice(ctx, "a.py", [_node("a1", "changed", source_uri="a.py")], [])
    nodes, edges = await _graph(persistence, ctx)
    assert nodes["a1"].title == "changed" and edges == [("b1", "a1", EdgeKind.REFERENCES.value)]


DATED_CASES: list[Case] = [
    case_newest_source_date_wins,
    case_equal_dates_last_ingestion_wins,
    case_body_dates_and_edge_attributes_round_trip,
    case_late_edge_keeps_current_attributes,
    case_slice_keeps_relations_of_other_documents,
]


async def _mailbox(persistence: Any, ctx: Any) -> None:
    """Seven emails from Steven (one without the topic), one from Maria that names him, and the people."""
    people = [
        _node(f"person:{p}@x.com", f"{p}@x.com").model_copy(update={"domain_tags": {"entity_type": "person"}})
        for p in ("steven", "maria")
    ]
    nodes, edges = list(people), []
    for i in range(8):
        sender, other = ("steven", "maria") if i < 7 else ("maria", "steven")
        body = "Pikachu" if i == 3 else "hablamos de Pokémon"
        tags = {"entity_type": "email", "to": [f"{other}@x.com"], "size": i, "read": i % 2 == 0}
        nodes.append(
            _node(f"email:{i}", f"mail {i}").model_copy(
                update={"body": body, "source_date": _day(i // 2), "domain_tags": tags}
            )
        )
        for person, roles in ((sender, ["from"]), (other, ["to", "cc"] if i == 7 else ["to"])):
            edges.append(
                _edge(f"email:{i}", f"person:{person}@x.com").model_copy(
                    update={"source_date": _day(i // 2), "domain_tags": {"roles": roles}}
                )
            )
    await persistence.persist_graph(ctx, nodes, edges)


def _linked(person: str, **attributes: Any) -> EntityCondition:
    return EntityCondition(any_of=[f"person:{person}@x.com"], attributes=attributes)


async def _ids(persistence: Any, ctx: Any, **query: Any) -> list[str]:
    page = await persistence.find_by_entities(ctx, EntityQuery(limit=200, **query))
    assert page.total == len(page.hits) and page.next_cursor is None
    return sorted(hit.node.node_id.removeprefix("email:") for hit in page.hits)


async def case_crossing_reference_question(persistence: Any, ctx: Any) -> None:
    """Who wrote it, what it says and both people at once; the role decides, not the mention."""
    await _mailbox(persistence, ctx)
    sent = _linked("steven", roles="from")
    assert await _ids(persistence, ctx, entities=[sent], text="pokemon") == ["0", "1", "2", "4", "5", "6"]
    assert await _ids(persistence, ctx, entities=[sent], text="POKÉMON hablamos") == ["0", "1", "2", "4", "5", "6"]
    assert await _ids(persistence, ctx, entities=[_linked("steven", roles="cc")]) == ["7"]
    assert len(await _ids(persistence, ctx, entities=[sent, _linked("maria", roles="to")])) == 7
    other_kind = EntityCondition(any_of=["person:steven@x.com"], relation=EdgeKind.MENTIONS)
    assert await _ids(persistence, ctx, entities=[other_kind]) == []
    assert await _ids(persistence, ctx, entities=[sent], text="pokemon digimon") == []


async def case_crossing_attributes_and_dates(persistence: Any, ctx: Any) -> None:
    """Scalars, list members, booleans and date limits (since inclusive, until exclusive)."""
    await _mailbox(persistence, ctx)
    assert await _ids(persistence, ctx, attributes={"to": "maria@x.com", "entity_type": "email"}) == list("0123456")
    assert await _ids(persistence, ctx, attributes={"size": 3}) == ["3"]
    assert await _ids(persistence, ctx, attributes={"read": True, "to": "maria@x.com"}) == list("0246")
    assert await _ids(persistence, ctx, attributes={"missing": "x"}) == []
    assert await _ids(persistence, ctx, attributes={"entity_type": "email"}, since=_day(1), until=_day(2)) == ["2", "3"]


async def case_crossing_pages_add_up(persistence: Any, ctx: Any) -> None:
    """Pages are ordered newest first, never repeat and add up to the total."""
    await _mailbox(persistence, ctx)
    seen, dates, cursor = [], [], None
    while True:
        query = EntityQuery(attributes={"entity_type": "email"}, limit=3, cursor=cursor)
        page = await persistence.find_by_entities(ctx, query)
        assert page.total == 8
        seen += [hit.node.node_id for hit in page.hits]
        dates += [hit.date for hit in page.hits]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 8 and dates == sorted(dates, reverse=True)


async def case_crossing_empty_and_bad_cursor(persistence: Any, ctx: Any) -> None:
    """A tenant without data gives an empty page; a bad cursor raises."""
    page = await persistence.find_by_entities(ctx, EntityQuery(text="pokemon"))
    assert (page.total, page.hits, page.next_cursor) == (0, [], None)
    try:
        await persistence.find_by_entities(ctx, EntityQuery(text="pokemon", cursor="garbage"))
    except ValueError:
        return
    raise AssertionError("an invalid cursor was accepted")


def _vector(position: int) -> Any:
    from parrot.knowledge.graphindex.pg_schema import resolve_pg_settings

    vector = np.zeros(resolve_pg_settings().embedding_dim, dtype=np.float32)
    vector[position] = 1.0
    return vector


async def case_vectors_follow_text_and_model(persistence: Any, ctx: Any) -> None:
    """A mapping of arrays is stored, a vector of another text is refused and models do not mix."""
    a, b = _node("a", "alpha"), _node("b", "beta")
    await persistence.persist_graph(ctx, [a, b], [])
    vectors = {"a": _vector(0), "b": _vector(1), "ghost": _vector(2)}
    assert await persistence.upsert_embeddings(ctx, vectors, model="m1", nodes=[a, b]) == 2
    stale = b.model_copy(update={"title": "old beta"})
    assert await persistence.upsert_embeddings(ctx, {"b": _vector(0)}, model="m1", nodes=[stale]) == 0
    assert await persistence.upsert_embeddings(ctx, {"b": _vector(0)}, model="m2") == 1
    hits = await persistence.hybrid_retrieve(ctx, query_embedding=_vector(0), model="m1", limit=1)
    assert [hit.concept_id for hit in hits] == ["a"]
    hits = await persistence.hybrid_retrieve(ctx, query_embedding=_vector(0), model="m2", limit=5)
    assert [hit.concept_id for hit in hits] == ["b"]


CROSSING_CASES: list[Case] = [
    case_crossing_reference_question,
    case_crossing_attributes_and_dates,
    case_crossing_pages_add_up,
    case_crossing_empty_and_bad_cursor,
]
EMBEDDING_CASES: list[Case] = [case_vectors_follow_text_and_model]


# Cases that need a backend that actually stores data.
ALL_CASES: list[Case] = [
    case_apply_and_revert,
    case_seq_monotonic,
    case_edge_key_identity,
    case_incident_edge_preimages,
    case_revert_conflict,
    case_slice_atomic_idempotent,
    case_missing_store_reads_empty,
]

# Cases whose assertions hold for a store-nothing backend such as ``NullPersistence``.
STATELESS_CASES: list[Case] = [case_missing_store_reads_empty]
