"""Tests for parrot.knowledge.pageindex.hybrid_search.HybridPageIndexSearch."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch, key_item_text
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings
from parrot.knowledge.pageindex.schemas import TreeSearchResult


def _fixture_tree() -> dict:
    return {
        "doc_name": "demo",
        "structure": [
            {
                "title": "Billing", "node_id": "0000",
                "summary": "Invoices and payments",
                "text": "Invoices are due 30 days after issuance.",
                "nodes": [
                    {"title": "Late fees", "node_id": "0001",
                     "summary": "Penalties for late payment",
                     "text": "Late fees apply after 30 days."},
                    {"title": "Refunds", "node_id": "0002",
                     "summary": "How refunds work",
                     "text": "Refunds are processed within 7 days."},
                ],
            },
            {
                "title": "Onboarding", "node_id": "0003",
                "summary": "Welcome flow",
                "text": "Setup wizard guides new users through configuration.",
            },
            {
                "title": "Security", "node_id": "0004",
                "summary": "Auth and permissions",
                "text": "Multi-factor authentication is required.",
            },
        ],
    }


def _adapter() -> MagicMock:
    a = MagicMock()
    a.model = "heavy"
    a.client = MagicMock()
    return a


@pytest.mark.asyncio
async def test_bm25_only_returns_lexical_matches():
    engine = HybridPageIndexSearch(
        tree=_fixture_tree(), adapter=_adapter(), default_bm25_k=5,
    )
    results = await engine.search(
        "late fee payment", top_k=3, use_bm25=True, use_llm_walk=False,
    )
    assert results
    assert results[0]["source"] == "bm25"
    ids = [r["node_id"] for r in results]
    assert "0001" in ids[:2]


@pytest.mark.asyncio
async def test_bm25_and_embedding_see_key_items():
    tree = _fixture_tree()
    key_items = [{"label": "postquantum", "kind": "literal", "seq": 3}]
    tree["structure"][2]["key_items"] = key_items
    engine = HybridPageIndexSearch(tree=tree, adapter=None, default_bm25_k=5)

    ids, texts = engine._flatten_corpus()
    security_text = texts[ids.index("0004")]
    results = await engine.search("postquantum", top_k=1, use_bm25=True, use_llm_walk=False)

    assert "postquantum" in security_text
    assert results[0]["node_id"] == "0004"
    assert results[0]["key_items"] == key_items


@pytest.mark.asyncio
async def test_llm_only_returns_walk_order(monkeypatch):

    async def fake_search(self, query, seeds=()):
        return TreeSearchResult(thinking="", node_list=["0002", "0001"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search", fake_search,
    )
    engine = HybridPageIndexSearch(tree=_fixture_tree(), adapter=_adapter())
    results = await engine.search(
        "refund", top_k=5, use_bm25=False, use_llm_walk=True,
    )
    assert [r["node_id"] for r in results] == ["0002", "0001"]
    assert results[0]["source"] == "llm"


@pytest.mark.asyncio
async def test_hybrid_llm_walk_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default search returns lexical results with no adapter call."""
    adapter = _adapter()
    adapter.ask_structured = AsyncMock(
        side_effect=AssertionError("adapter must not be called when use_llm_walk is off"),
    )
    engine = HybridPageIndexSearch(tree=_fixture_tree(), adapter=adapter, default_bm25_k=5)

    results = await engine.search("late fee payment", top_k=3)

    assert results
    assert results[0]["source"] == "bm25"
    adapter.ask_structured.assert_not_called()


@pytest.mark.asyncio
async def test_hybrid_walk_seeded_from_bm25_and_vec(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seeds preserve BM25-first order, remove duplicates, and honor the cap."""
    execution_order: list[str] = []
    captured: dict = {}

    def fake_bm25(self, query, top_k):
        execution_order.append("bm25")
        return ["0001", "0002", "0003"]

    def fake_vec(self, query, top_k):
        execution_order.append("vec")
        return ["0002", "0004"]

    async def fake_search(self, query, seeds=()):
        execution_order.append("llm")
        captured["seeds"] = list(seeds)
        return TreeSearchResult(thinking="", node_list=["0001"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.HybridPageIndexSearch._bm25_rank",
        fake_bm25,
    )
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.HybridPageIndexSearch._vec_rank",
        fake_vec,
    )
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search",
        fake_search,
    )

    engine = HybridPageIndexSearch(
        tree=_fixture_tree(),
        adapter=_adapter(),
        walk_settings=LLMWalkSettings(max_seed_nodes=3),
    )
    results = await engine.search(
        "anything",
        top_k=5,
        use_bm25=True,
        use_vec=True,
        use_llm_walk=True,
    )

    # Both candidate signals run before the walk; the duplicate "0002" is
    # removed and the BM25-first order is capped at max_seed_nodes=3.
    assert execution_order == ["bm25", "vec", "llm"]
    assert captured["seeds"] == ["0001", "0002", "0003"]
    assert results
    assert results[0]["source"] == "fused"


@pytest.mark.asyncio
async def test_hybrid_walk_uses_walk_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dedicated adapter's model survives a different main model."""
    main_adapter = _adapter()
    main_adapter.model = "heavy"
    walk_adapter = _adapter()
    walk_adapter.model = "light"
    captured: dict = {}

    async def fake_search(self, query, seeds=()):
        captured["adapter"] = self.adapter
        captured["model"] = self.adapter.model
        captured["walk_settings"] = self.walk_settings
        return TreeSearchResult(thinking="", node_list=["0002"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search",
        fake_search,
    )

    engine = HybridPageIndexSearch(
        tree=_fixture_tree(),
        adapter=main_adapter,
        model="override",
        walk_adapter=walk_adapter,
    )
    results = await engine.search("refund", top_k=5, use_bm25=False, use_llm_walk=True)

    # The dedicated adapter wins and its model is never mutated by the
    # retriever constructor, even with a main-model override in place.
    assert captured["adapter"] is walk_adapter
    assert captured["model"] == "light"
    assert walk_adapter.model == "light"
    assert main_adapter.model == "heavy"
    assert isinstance(captured["walk_settings"], LLMWalkSettings)
    assert [r["node_id"] for r in results] == ["0002"]
    assert results[0]["source"] == "llm"


@pytest.mark.asyncio
async def test_fused_combines_both_signals(monkeypatch):

    async def fake_search(self, query, seeds=()):
        return TreeSearchResult(thinking="", node_list=["0003", "0001"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search", fake_search,
    )
    engine = HybridPageIndexSearch(
        tree=_fixture_tree(), adapter=_adapter(), default_bm25_k=5,
    )
    results = await engine.search(
        "late fees", top_k=5, use_bm25=True, use_llm_walk=True,
    )
    assert results
    sources = {r["source"] for r in results}
    assert sources == {"fused"}
    ids = [r["node_id"] for r in results]
    # Both signals' top-ranked nodes must be present in the fused output
    assert "0003" in ids   # from LLM walk only
    assert "0001" in ids   # from BM25 (and LLM walk)


def test_rrf_formula_matches_reference():
    rankings = [["a", "b", "c"], ["b", "d"]]
    fused = HybridPageIndexSearch._rrf_fuse(rankings, k=60)
    # In list 1: a@rank0, b@rank1, c@rank2
    # In list 2: b@rank0, d@rank1
    expected_a = 1.0 / (60 + 0 + 1)
    expected_b = 1.0 / (60 + 1 + 1) + 1.0 / (60 + 0 + 1)
    expected_c = 1.0 / (60 + 2 + 1)
    expected_d = 1.0 / (60 + 1 + 1)
    scores = dict(fused)
    assert scores["a"] == pytest.approx(expected_a)
    assert scores["b"] == pytest.approx(expected_b)
    assert scores["c"] == pytest.approx(expected_c)
    assert scores["d"] == pytest.approx(expected_d)
    # b dominates (appears in both rankings)
    assert fused[0][0] == "b"


def test_mark_dirty_triggers_rebuild():
    engine = HybridPageIndexSearch(tree=_fixture_tree(), adapter=_adapter())
    engine._rebuild_bm25()
    assert engine._dirty is False
    engine.mark_dirty()
    assert engine._dirty is True


def test_mark_dirty_uses_tree_name_not_doc_name():
    """An explicit tree name owns the generation-specific embedding matrix."""
    embedding_store = MagicMock()
    engine = HybridPageIndexSearch(
        tree=_fixture_tree(),
        adapter=_adapter(),
        embedding_store=embedding_store,
        tree_name="tree-key",
        generation_id=4,
    )

    engine.mark_dirty()

    assert engine.tree_name == "tree-key"
    assert engine.generation_id == 4
    embedding_store.invalidate_tree.assert_called_once_with("tree-key")


def test_vec_rank_builds_using_tree_name_and_generation():
    """Dense ranking rebuilds its matrix under the explicit generation key."""
    embedding_store = MagicMock()
    embedding_store.load_tree_matrix.return_value = None
    embedding_store.build_tree_matrix.return_value = (
        np.ones((5, 4), dtype=np.float32),
        ["0000", "0001", "0002", "0003", "0004"],
    )

    def embed(texts: list[str]) -> np.ndarray:
        return np.ones((len(texts), 4), dtype=np.float32)

    engine = HybridPageIndexSearch(
        tree=_fixture_tree(),
        adapter=_adapter(),
        embedding_store=embedding_store,
        embed_fn=embed,
        tree_name="tree-key",
        generation_id=4,
    )

    engine._vec_rank("query", top_k=2)

    embedding_store.load_tree_matrix.assert_called_once_with("tree-key", generation_id=4)
    build_args, build_kwargs = embedding_store.build_tree_matrix.call_args
    assert build_args[0] == "tree-key"
    assert build_kwargs == {"generation_id": 4}


@pytest.mark.asyncio
async def test_hybrid_search_content_loader_enriches_bm25(monkeypatch):
    # Body contains a unique token absent from title and summary.
    bodies = {
        "0000": "unrelated billing copy",
        "0001": "unrelated late copy",
        "0002": "unrelated refund copy",
        "0003": "zorblax onboarding wizard",  # unique token lives here.
        "0004": "unrelated security copy",
    }

    def loader(node_id: str):
        return bodies.get(node_id)

    # Tree without inline "text" — the content_loader is the only path
    # body words can reach BM25 by.
    tree = _fixture_tree()
    for node in [
        tree["structure"][0],
        tree["structure"][0]["nodes"][0],
        tree["structure"][0]["nodes"][1],
        tree["structure"][1],
        tree["structure"][2],
    ]:
        node.pop("text", None)

    engine_with = HybridPageIndexSearch(
        tree=tree, adapter=_adapter(), default_bm25_k=5, content_loader=loader,
    )
    results = await engine_with.search(
        "zorblax", top_k=3, use_bm25=True, use_llm_walk=False,
    )
    assert results, "BM25 should now find the unique body token"
    assert results[0]["node_id"] == "0003"

    # Control: same tree, no loader → "zorblax" is not in title/summary,
    # so the loader version must score 0003 strictly higher than the
    # no-loader version does.
    engine_without = HybridPageIndexSearch(
        tree=tree, adapter=_adapter(), default_bm25_k=5,
    )
    no_loader_results = await engine_without.search(
        "zorblax", top_k=3, use_bm25=True, use_llm_walk=False,
    )
    loader_score = next(r["score"] for r in results if r["node_id"] == "0003")
    no_loader_score = next(
        (r["score"] for r in no_loader_results if r["node_id"] == "0003"), 0.0
    )
    assert loader_score > no_loader_score


@pytest.mark.asyncio
async def test_hybrid_search_no_loader_matches_baseline():
    """Without a content_loader corpus uses inline body text plus labels."""
    tree = _fixture_tree()
    engine = HybridPageIndexSearch(tree=tree, adapter=_adapter())
    ids, texts = engine._flatten_corpus()
    # Pre-feature baseline: text reads node["text"].
    for nid, text in zip(ids, texts, strict=True):
        from parrot.knowledge.pageindex.utils import find_node_by_id
        node = find_node_by_id(tree["structure"], nid)
        assert node is not None
        title = node.get("title") or ""
        summary = node.get("summary") or ""
        body = node.get("text") or ""
        assert text == f"{title} {summary} {key_item_text(node)} {body}".strip()


@pytest.mark.asyncio
async def test_hybrid_search_content_loader_enriches_reranker(monkeypatch):
    bodies = {"0001": "marker body content for refunds"}

    def loader(node_id: str):
        return bodies.get(node_id, "")

    async def fake_search(self, query, seeds=()):
        return TreeSearchResult(thinking="", node_list=["0001"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search", fake_search,
    )

    captured: dict = {}

    class _Reranker:
        async def rerank(self, query, documents, top_n=None):
            captured["docs"] = list(documents)
            return []

    tree = _fixture_tree()
    for node in [
        tree["structure"][0],
        tree["structure"][0]["nodes"][0],
        tree["structure"][0]["nodes"][1],
        tree["structure"][1],
        tree["structure"][2],
    ]:
        node.pop("text", None)

    engine = HybridPageIndexSearch(
        tree=tree, adapter=_adapter(), reranker=_Reranker(), content_loader=loader,
    )
    await engine.search(
        "refunds", top_k=2, use_bm25=False, use_llm_walk=True, rerank=True,
    )
    doc_for_0001 = next(d for d in captured["docs"] if d.id == "0001")
    assert "marker body content for refunds" in doc_for_0001.content


@pytest.mark.asyncio
async def test_reranker_invoked_when_requested(monkeypatch):

    async def fake_search(self, query, seeds=()):
        return TreeSearchResult(thinking="", node_list=["0001", "0002"])

    monkeypatch.setattr(
        "parrot.knowledge.pageindex.hybrid_search.PageIndexRetriever.search", fake_search,
    )

    reranker = MagicMock()

    class _Item:
        def __init__(self, doc_id, score):
            self.id = doc_id
            self.rerank_score = score

    reranker.rerank = AsyncMock(return_value=[_Item("0002", 0.9), _Item("0001", 0.1)])
    engine = HybridPageIndexSearch(
        tree=_fixture_tree(), adapter=_adapter(), reranker=reranker,
    )
    results = await engine.search(
        "refund", top_k=2, use_bm25=False, use_llm_walk=True, rerank=True,
    )
    reranker.rerank.assert_awaited_once()
    assert [r["node_id"] for r in results] == ["0002", "0001"]
    assert results[0]["source"] == "reranked"


@pytest.mark.asyncio
async def test_bm25_without_adapter() -> None:
    """FEAT-842 AC-5: an engine with no adapter still searches with BM25."""
    engine = HybridPageIndexSearch(tree=_fixture_tree(), adapter=None, default_bm25_k=5)
    results = await engine.search("late fee payment", top_k=3, use_bm25=True, use_llm_walk=False)
    assert results
    assert results[0]["source"] == "bm25"


@pytest.mark.asyncio
async def test_llm_rank_without_adapter_raises() -> None:
    """FEAT-842 AC-5."""
    engine = HybridPageIndexSearch(tree=_fixture_tree(), adapter=None)
    with pytest.raises(ValueError, match="no LLM is configured"):
        await engine._llm_rank("anything")
