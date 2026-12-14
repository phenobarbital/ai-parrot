"""Tests for ``find_by_entities``, the vector leg of ``graph_hybrid_retrieve`` and vectors after a write (TASK-6441).

The durable plane is replaced by a recording fake that satisfies the same runtime-checkable protocols as the real
backends, so the toolkit contract is exercised without a database.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

import faiss
import numpy as np
import pytest
import rustworkx

from parrot.knowledge.graphindex.crossing import EntityHit, EntityPage, EntityQuery
from parrot.knowledge.graphindex.schema import NodeKind, UniversalNode
from parrot_tools.graphindex.toolkit import GraphIndexToolkit

_DATE = datetime(2026, 1, 10, tzinfo=timezone.utc)


def _node(index: int, body: Optional[str] = None) -> UniversalNode:
    return UniversalNode(
        node_id=f"email-{index}",
        kind=NodeKind.DOCUMENT,
        title=f"Email {index}",
        source_uri=f"mail://{index}",
        summary=f"summary {index}",
        body=body,
        domain_tags={"entity_type": "email"},
    )


class _CrossingPersistence:
    """Answers a crossing over ``total`` emails, 25 per page, with an integer cursor."""

    def __init__(self, total: int = 28, body: Optional[str] = None) -> None:
        self.total = total
        self.body = body
        self.queries: list[EntityQuery] = []

    async def find_by_entities(self, ctx: Any, query: EntityQuery) -> EntityPage:
        self.queries.append(query)
        if query.cursor not in (None, "25"):
            raise ValueError(f"invalid cursor {query.cursor!r}")
        start = int(query.cursor or 0)
        stop = min(start + query.limit, self.total)
        hits = [EntityHit(node=_node(i, self.body), date=_DATE) for i in range(start, stop)]
        return EntityPage(total=self.total, hits=hits, next_cursor=str(stop) if stop < self.total else None)


class _HybridPersistence:
    """Temporal + hybrid + embedding surface; records every call."""

    def __init__(self, fail_vectors: bool = False) -> None:
        self.fail_vectors = fail_vectors
        self.calls: list[dict] = []
        self.upserts: list[dict] = []

    async def as_of(self, ctx: Any, when: Any) -> tuple[list, list]:
        return [], []

    async def history(self, ctx: Any, concept_id: str) -> list:
        return []

    async def diff(self, ctx: Any, concept_id: str, t1: Any, t2: Any) -> Any:
        return None

    async def hybrid_retrieve(self, ctx: Any, **kwargs: Any) -> list:
        self.calls.append(kwargs)
        if kwargs.get("query_embedding") is not None and self.fail_vectors:
            raise ValueError("expected 1536 dimensions, not 3")
        return []

    async def upsert_embeddings(self, ctx: Any, vectors: Any, *, model: str = "", nodes: Any = None) -> int:
        self.upserts.append({"vectors": dict(vectors), "model": model, "nodes": list(nodes or [])})
        return len(vectors)


class _Model:
    def __init__(self, fail: bool = False, as_lists: bool = False) -> None:
        self.fail, self.as_lists = fail, as_lists

    async def encode(self, texts: list[str]) -> Any:
        if self.fail:
            raise RuntimeError("provider down")
        rows = [[0.1, 0.2, 0.3] for _ in texts]
        return rows if self.as_lists else np.asarray(rows, dtype=np.float32)


class _Embedder:
    model_key = "openai:test"

    def __init__(self, model: _Model, known: Optional[dict] = None) -> None:
        self.model = model
        self._known = known or {}

    def vectors(self) -> dict:
        return self._known


class _Publisher:
    def __init__(self, persistence: Any) -> None:
        self.persistence = persistence
        self.ctx = SimpleNamespace(tenant_id="t")
        self.updates: list[Any] = []

    async def publish(self, update: Any) -> Any:
        self.updates.append(update)
        return SimpleNamespace(commit_id="c1")


def _toolkit(persistence: Any = None, embedder: Any = None) -> GraphIndexToolkit:
    publisher = _Publisher(persistence) if persistence is not None else None
    return GraphIndexToolkit(
        rustworkx.PyDiGraph(), faiss.IndexFlatL2(3), {}, [], embedder=embedder, publisher=publisher
    )


def test_tool_is_hidden_without_capability():
    assert "find_by_entities" not in _toolkit().list_tool_names()
    assert "find_by_entities" not in _toolkit(_HybridPersistence()).list_tool_names()
    assert "find_by_entities" in _toolkit(_CrossingPersistence()).list_tool_names()


async def test_reference_question_through_execute():
    persistence = _CrossingPersistence(total=28)
    tool = _toolkit(persistence).get_tool("find_by_entities")
    first = (
        await tool.execute(
            entities=[{"any_of": ["steven"]}, {"any_of": ["pokemon"], "attributes": {"roles": "from"}}],
            attributes={"entity_type": "email"},
        )
    ).result
    assert first["total"] == 28
    assert len(first["results"]) == 25
    assert first["next_cursor"] == "25"
    assert "body" not in first["results"][0]
    second = (
        await tool.execute(
            entities=[{"any_of": ["steven"]}, {"any_of": ["pokemon"]}], attributes={"entity_type": "email"}, cursor="25"
        )
    ).result
    assert len(second["results"]) == 3
    assert second["next_cursor"] is None
    assert persistence.queries[0].entities[1].attributes == {"roles": "from"}


async def test_errors_are_returned():
    tk = _toolkit(_CrossingPersistence())
    assert "error" in await tk.find_by_entities()
    assert "error" in await tk.find_by_entities(text="x", since="not a date")
    assert "error" in await tk.find_by_entities(text="x", cursor="garbage")
    assert "error" in await tk.find_by_entities(attributes={"bad name!": "x"})


async def test_body_is_limited():
    tk = _toolkit(_CrossingPersistence(total=1, body="x" * 9_000))
    with_body = await tk.find_by_entities(text="x", include_body=True)
    assert len(with_body["results"][0]["body"]) == 4_000
    assert "body" not in (await tk.find_by_entities(text="x"))["results"][0]


async def test_naive_dates_are_utc():
    persistence = _CrossingPersistence(total=1)
    await _toolkit(persistence).find_by_entities(since="2026-01-10", until="2026-02-01T00:00:00+02:00")
    query = persistence.queries[0]
    assert query.since == datetime(2026, 1, 10, tzinfo=timezone.utc)
    assert query.until.utcoffset().total_seconds() == 7200


async def test_vector_leg_is_reported():
    for as_lists in (False, True):
        persistence = _HybridPersistence()
        tk = _toolkit(persistence, _Embedder(_Model(as_lists=as_lists)))
        result = await tk.graph_hybrid_retrieve(query="pikachu", seeds=["a"])
        assert result["legs"] == ["graph", "fts", "vectors"]
        assert persistence.calls[0]["query_embedding"] == pytest.approx([0.1, 0.2, 0.3])
        assert persistence.calls[0]["model"] == "openai:test"


async def test_vector_leg_degrades():
    # no embedder, an embedder that fails, and a schema that stores vectors of another size
    cases = [
        (_HybridPersistence(), None),
        (_HybridPersistence(), _Embedder(_Model(fail=True))),
        (_HybridPersistence(fail_vectors=True), _Embedder(_Model())),
    ]
    for persistence, embedder in cases:
        result = await _toolkit(persistence, embedder).graph_hybrid_retrieve(query="pikachu")
        assert result["legs"] == ["fts"]
        assert "error" not in result
        assert "query_embedding" not in persistence.calls[-1]


async def test_written_concept_has_vector():
    persistence = _HybridPersistence()
    vector = np.asarray([0.1, 0.2, 0.3], dtype=np.float32)
    tk = _toolkit(persistence, _Embedder(_Model(), {"c1": vector, "c2": vector}))
    embedded = _node(1).model_copy(update={"node_id": "c1", "embedding_ref": "faiss:0"})
    skipped = _node(2).model_copy(update={"node_id": "c2", "embedding_ref": None})
    result = await tk._persist_write("create_concept", nodes=[embedded, skipped])
    assert result["persisted"] is True
    assert list(persistence.upserts[0]["vectors"]) == ["c1"]
    assert persistence.upserts[0]["model"] == "openai:test"


async def test_embedder_failure_keeps_the_write():
    class _Broken(_Embedder):
        def vectors(self) -> dict:
            raise RuntimeError("boom")

    tk = _toolkit(_HybridPersistence(), _Broken(_Model()))
    result = await tk._persist_write("create_concept", nodes=[_node(1).model_copy(update={"embedding_ref": "x"})])
    assert result == {"persisted": True, "commit_id": "c1"}
