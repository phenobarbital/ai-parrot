"""Live Postgres tests for source-dated GraphIndex versions (FEAT-1022)."""

from __future__ import annotations

import asyncio
import hashlib
import random
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone

import meteorjson as orjson
import pytest

from parrot.conf import GRAPHINDEX_PG_DSN
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence, _assertion_json, _node_content_hash
from parrot.knowledge.graphindex.pg_schema import resolve_pg_settings
from parrot.knowledge.graphindex.schema import (
    AssertionMeta,
    EdgeKind,
    NodeKind,
    Provenance,
    UniversalEdge,
    UniversalNode,
)
from parrot.knowledge.ontology.schema import TenantContext

PG_DSN = GRAPHINDEX_PG_DSN


def _day(day: int) -> datetime:
    """Return a stable source date safely in the past."""
    return datetime(2020, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)


def _node(
    node_id: str, title: str, *, source_date: datetime | None = None, source_uri: str = "dated.py"
) -> UniversalNode:
    """Build a source-date test node."""
    return UniversalNode(
        node_id=node_id,
        kind=NodeKind.DOCUMENT,
        title=title,
        summary="summary",
        body="body",
        source_uri=source_uri,
        source_date=source_date,
    )


def _vector(position: int = 0) -> list[float]:
    """Build a correctly sized deterministic embedding vector."""
    vector = [0.0] * resolve_pg_settings().embedding_dim
    vector[position] = 1.0
    return vector


async def _row_counts(persistence: PostgresPersistence) -> tuple[int, int]:
    """Return node-version and edge row counts for the fixture schema."""
    pool = await persistence._ensure_pool()
    async with pool.acquire() as conn:
        nodes = await conn.fetchval(f"SELECT count(*) FROM {persistence._schema}.node_versions")
        edges = await conn.fetchval(f"SELECT count(*) FROM {persistence._schema}.edges")
    return nodes, edges


@pytest.fixture
def ctx() -> TenantContext:
    """Return the tenant context used by each isolated schema."""
    return make_stub_tenant_context("source-dates")


@pytest.fixture
async def persistence() -> AsyncIterator[PostgresPersistence]:
    """Yield a persistence backed by a disposable schema."""
    if not PG_DSN:
        pytest.skip("needs a disposable pgvector database in GRAPHINDEX_PG_DSN")
    schema = f"gi_dates_{uuid.uuid4().hex[:12]}"
    backend = PostgresPersistence(PG_DSN, schema=schema)
    try:
        yield backend
    finally:
        pool = await backend._ensure_pool()
        async with pool.acquire() as conn:
            await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await backend.close()


async def test_random_histories(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """Sixty random load orders produce the same dated history and snapshots."""
    rng = random.Random(7)
    expected_by_node: dict[str, list[tuple[datetime, str]]] = {}
    for history_number in range(60):
        node_id = f"history-{history_number}"
        expected = [(_day(day), f"version-{day}") for day in rng.sample(range(1, 300), 5)]
        load_order = list(expected)
        rng.shuffle(load_order)
        for source_date, title in load_order:
            await persistence.persist_graph(ctx, [_node(node_id, title, source_date=source_date)], [])
        expected_by_node[node_id] = sorted(expected)

    current_nodes, _ = await persistence.load_graph(ctx)
    current = {node.node_id: node for node in current_nodes}
    for node_id, expected in expected_by_node.items():
        history = await persistence.history(ctx, node_id)
        assert [(row.valid_from, row.title) for row in history] == expected
        assert (current[node_id].source_date, current[node_id].title) == expected[-1]
        for source_date, title in expected:
            nodes, _ = await persistence.as_of(ctx, source_date)
            snapshot = {node.node_id: node for node in nodes}
            assert snapshot[node_id].title == title


async def test_future_date_is_clamped(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """A future source date starts at database-now and an identical reload is a no-op."""
    future = datetime.now(tz=timezone.utc) + timedelta(days=365)
    node = _node("future", "from the future", source_date=future)
    pool = await persistence._ensure_pool()
    async with pool.acquire() as conn:
        before = await conn.fetchval("SELECT now()")
    await persistence.persist_graph(ctx, [node], [])
    async with pool.acquire() as conn:
        after = await conn.fetchval("SELECT now()")
    await persistence.persist_graph(ctx, [node], [])

    history = await persistence.history(ctx, node.node_id)
    assert len(history) == 1
    assert before <= history[0].valid_from <= after
    loaded, _ = await persistence.load_graph(ctx)
    assert loaded[0].source_date == future


async def test_identical_loads_write_nothing(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """Identical nodes and attributed edges leave one physical row each."""
    assertion = AssertionMeta(asserted_by="agent:test", asserted_at="2020-01-01T00:00:00+00:00")
    nodes = [_node("a", "A", source_date=_day(1)), _node("b", "B", source_date=_day(1))]
    edge = UniversalEdge(
        source_id="a",
        target_id="b",
        kind=EdgeKind.REFERENCES,
        provenance=Provenance.INFERRED,
        confidence=0.83,
        assertion=assertion,
        domain_tags={"roles": ["from", "cc"], "evidence_ref": {"line": 7}},
        source_date=_day(1),
    )
    for _ in range(3):
        await persistence.persist_graph(ctx, nodes, [edge])

    assert await _row_counts(persistence) == (2, 1)
    loaded_nodes, loaded_edges = await persistence.load_graph(ctx)
    assert {node.node_id for node in loaded_nodes} == {"a", "b"}
    assert len(loaded_edges) == 1
    stored_edge = loaded_edges[0]
    assert (stored_edge.source_id, stored_edge.target_id, stored_edge.kind) == ("a", "b", EdgeKind.REFERENCES)
    assert stored_edge.confidence == pytest.approx(0.83)
    assert stored_edge.assertion == assertion
    assert stored_edge.domain_tags == edge.domain_tags
    assert stored_edge.source_date == edge.source_date


async def test_identical_slice_writes_nothing(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """Replacing a document with an identical slice leaves one version per item."""
    uri = "mail://one"
    nodes = [
        _node("mail", "Mail", source_date=_day(2), source_uri=uri),
        _node("person", "Person", source_uri=uri),
    ]
    edge = UniversalEdge(
        source_id="mail",
        target_id="person",
        kind=EdgeKind.REFERENCES,
        domain_tags={"roles": ["to"]},
        source_date=_day(2),
    )
    for _ in range(3):
        await persistence.replace_document_slice(ctx, uri, nodes, [edge])

    assert await _row_counts(persistence) == (2, 1)


async def test_late_load_keeps_current_vector(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """A historical insertion never receives the newer current version's vector."""
    current = _node("message", "new text", source_date=_day(20))
    await persistence.persist_graph(ctx, [current], [])
    assert await persistence.upsert_embeddings(ctx, {current.node_id: _vector()}, model="test", nodes=[current]) == 1
    late = _node("message", "old text", source_date=_day(10))
    await persistence.persist_graph(ctx, [late], [])

    pool = await persistence._ensure_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT nv.title, count(emb.version_id) AS vectors
            FROM {persistence._schema}.node_versions nv
            LEFT JOIN {persistence._schema}.embeddings emb ON emb.version_id = nv.version_id
            WHERE nv.concept_id = $1
            GROUP BY nv.version_id, nv.title, lower(nv.validity)
            ORDER BY lower(nv.validity)
            """,
            current.node_id,
        )
    assert [(row["title"], row["vectors"]) for row in rows] == [("old text", 0), ("new text", 1)]


async def test_tag_change_keeps_date_and_vector(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """Changing only tags preserves the source date and copies the reusable vector."""
    original = _node("tagged", "same text", source_date=_day(3))
    await persistence.persist_graph(ctx, [original], [])
    assert await persistence.upsert_embeddings(ctx, {original.node_id: _vector()}, model="test", nodes=[original]) == 1
    nodes, _ = await persistence.load_graph(ctx)
    changed = nodes[0].model_copy(update={"domain_tags": {"reviewed": True}})
    await persistence.persist_graph(ctx, [changed], [])

    loaded, _ = await persistence.load_graph(ctx)
    assert loaded[0].source_date == original.source_date
    assert loaded[0].domain_tags == {"reviewed": True}
    history = await persistence.history(ctx, original.node_id)
    assert [(row.valid_from, row.title) for row in history] == [(original.source_date, original.title)]
    pool = await persistence._ensure_pool()
    async with pool.acquire() as conn:
        vector_count = await conn.fetchval(
            f"""
            SELECT count(*) FROM {persistence._schema}.embeddings emb
            JOIN {persistence._schema}.node_versions nv ON nv.version_id = emb.version_id
            WHERE nv.concept_id = $1 AND upper_inf(nv.validity)
            """,
            original.node_id,
        )
    assert vector_count == 1


async def test_parallel_loads_sharing_people(persistence: PostgresPersistence, ctx: TenantContext) -> None:
    """Eight consistently ordered loads sharing people complete without a deadlock."""
    people = [_node(f"person-{index}", f"Person {index}") for index in range(20)]

    async def load_mail(index: int) -> None:
        """Persist one mail and its relations to all shared people."""
        mail = _node(f"mail-{index}", f"Mail {index}", source_date=_day(index + 1))
        edges = [
            UniversalEdge(
                source_id=mail.node_id,
                target_id=person.node_id,
                kind=EdgeKind.REFERENCES,
                source_date=mail.source_date,
            )
            for person in people
        ]
        await persistence.persist_graph(ctx, [mail, *reversed(people)], list(reversed(edges)))

    await asyncio.gather(*(load_mail(index) for index in range(8)))
    nodes, edges = await persistence.load_graph(ctx)
    assert len(nodes) == 28
    assert len(edges) == 160


def test_hash_of_old_rows_is_stable() -> None:
    """Nodes without inline body or embedding reference keep the pre-feature hash."""
    node = UniversalNode(
        node_id="stable",
        kind=NodeKind.DOCUMENT,
        title="Stable",
        summary="summary",
        source_uri="stable.py",
        content_ref="body.md",
        domain_tags={"b": 2, "a": 1},
    )
    old_parts = [
        node.title,
        node.summary or "",
        node.content_ref or "",
        node.provenance.value,
        str(node.parent_id or ""),
        str(node.embedding_ref or ""),
        orjson.dumps(node.domain_tags, option=orjson.OPT_SORT_KEYS).decode(),
        _assertion_json(node) or "",
    ]
    old_hash = hashlib.sha1("|".join(old_parts).encode("utf-8")).hexdigest()
    assert _node_content_hash(node) == old_hash
    assert _node_content_hash(node.model_copy(update={"embedding_ref": "vector:1"})) == old_hash
    assert _node_content_hash(node.model_copy(update={"body": "inline body"})) != old_hash
