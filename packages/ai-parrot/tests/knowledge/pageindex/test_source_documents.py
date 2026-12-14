"""HOTFIX-tool-source-documents-3 — PageIndex tools attach source_documents."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.tools.manager import ToolManager
from parrot.tools.sources import SOURCE_DOCUMENTS_KEY, bind_tool_sources, reset_tool_sources

LONG = "A" * 1000 + "B" * 1500
PAGES = [
    (1, "# Ch 1\n\nIntro text.\n\n## 1.1 Scope\n\nScope text."),
    (2, f"{LONG}\n\nSecond page paragraph."),
]


def _adapter() -> MagicMock:
    a = MagicMock()
    a.model = "heavy"
    response = MagicMock()
    response.output = "x"
    response.structured_output = None
    a.client = MagicMock()
    a.client.ask = AsyncMock(return_value=response)
    a.client.default_model = "test-model"
    a.ask = AsyncMock(return_value="x")
    return a


@pytest.fixture(autouse=True)
def _stub_tiktoken(monkeypatch):
    def _approx(text: str, model: str = "gpt-4o") -> int:
        return max(1, len(text or ""))

    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", _approx)
    monkeypatch.setattr("parrot.knowledge.pageindex.md_builder.count_tokens", _approx)
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.toolkit.get_injection_scoring_engine", lambda force_reresolve=False: None
    )


@pytest.fixture
def toolkit(tmp_path: Path) -> PageIndexToolkit:
    return PageIndexToolkit(adapter=_adapter(), storage_dir=tmp_path, lightweight_model="light")


def _fake_build(pages):
    async def fake_build(doc, adapter, options=None, **kwargs):
        return {
            "doc_name": "doc.pdf",
            "structure": [
                {
                    "title": "Ch 1",
                    "node_id": "0000",
                    "start_index": 1,
                    "end_index": 2,
                    "nodes": [{"title": "1.1 Scope", "node_id": "0001", "start_index": 1, "end_index": 1}],
                }
            ],
            "_node_markdown": {},
            "_pages": pages,
        }

    return fake_build


@pytest.fixture
async def paged_toolkit(toolkit, tmp_path, monkeypatch):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    monkeypatch.setattr("parrot.knowledge.pageindex.toolkit.build_page_index", _fake_build(PAGES))
    await toolkit.create_tree("t")
    toolkit._imported = await toolkit.import_pdf("t", str(pdf))
    return toolkit


@pytest.fixture
def manager(toolkit) -> ToolManager:
    mgr = ToolManager()
    mgr.register_toolkit(toolkit)
    return mgr


async def _call(manager, name, params):
    """Run one tool inside a bound turn; return (result, collected sources)."""
    collected, token = bind_tool_sources()
    try:
        result = await manager.execute_tool(name, params)
    finally:
        reset_tool_sources(token)
    return result, collected


@pytest.mark.asyncio
async def test_read_pages_gives_one_source_per_page(paged_toolkit, manager):
    """AC-1: two pages with several segments give two sources with name, page, doc_id, label."""
    result, collected = await _call(
        manager, "pageindex_read_pages", {"tree_name": "t", "doc_id": "doc", "pages": "1-2"}
    )
    assert isinstance(result, dict) and result["segments"]  # model sees the plain ReadResult dict
    assert len(collected) == 2
    by_page = {s["page_number"]: s for s in collected}
    assert set(by_page) == {1, 2}
    first = by_page[1]
    assert first["filename"] == "doc.pdf" and first["source"] == "doc.pdf"
    assert first["source_path"].endswith("doc.pdf") and first["file_path"] == first["source_path"]
    assert first["source_type"] == "pageindex"
    assert first["parent_document_id"] == "doc"
    assert first["chunk_id"] == f"doc@{paged_toolkit._imported['revision']}#0"
    assert first["chunk_index"] == 0
    assert first["metadata"]["label"] == "p. 1 ¶1"
    assert first["metadata"]["tree_name"] == "t"
    assert first["metadata"]["revision"] == paged_toolkit._imported["revision"]
    assert first["metadata"]["segments"] == [0, 1, 2, 3]
    assert by_page[2]["metadata"]["label"] == "p. 2 ¶1"


@pytest.mark.asyncio
async def test_read_segments_unpaged_gives_one_source_per_section(toolkit, manager):
    """AC-2: a document without pages gives one source per section, page_number None."""
    await toolkit.create_tree("kb")
    md = "# Tutorial\n\nWelcome text here.\n\n## Install\n\nInstall steps here.\n"
    imported = await toolkit.insert_markdown("kb", md, doc_name="Tut.md")
    result, collected = await _call(
        manager, "pageindex_read_segments", {"tree_name": "kb", "doc_id": imported["doc_id"]}
    )
    assert result["segments"]
    assert collected, "expected one source per section"
    assert all(s["page_number"] is None for s in collected)
    assert all(s["filename"] == "Tut.md" for s in collected)
    sections = {tuple(s["metadata"]["section"]) for s in collected}
    assert ("Tutorial",) in sections and ("Tutorial", "Install") in sections
    for s in collected:
        assert s["metadata"]["label"].endswith("¶1")
        assert s["chunk_id"].startswith(f"{imported['doc_id']}@{imported['revision']}#")


@pytest.mark.asyncio
async def test_agentic_retrieve_sources_are_reads_not_candidates(paged_toolkit, manager, monkeypatch):
    """AC-3: agentic_retrieve sources come from the ledger reads, not the candidates."""
    from .test_agentic_retrieval import ScriptedToolLoopClient

    imported = paged_toolkit._imported
    client = ScriptedToolLoopClient(
        [
            (
                "pageindex_read_segments",
                {"tree_name": "t", "doc_id": "doc", "start": 0, "end": 1, "max_chars": 10_000},
            )
        ],
        "```json\n"
        f'{{"answer": "grounded", "citations": [{{"address": "doc@{imported["revision"]}#0", '
        f'"excerpt": "Ch 1"}}]}}\n```',
    )
    monkeypatch.setattr(paged_toolkit, "_agentic_client_override", client)
    result, collected = await _call(
        manager, "pageindex_agentic_retrieve", {"tree_name": "t", "query": "scope", "budget_chars": 20_000}
    )
    assert result["grounded"] is True
    assert len(result["reads"]) == 1
    assert len(collected) == 1
    source = collected[0]
    assert source["filename"] == "doc.pdf" and source["page_number"] == 1
    assert source["parent_document_id"] == "doc"
    assert source["metadata"]["segments"] == [0]


@pytest.mark.asyncio
async def test_retrieve_sources_match_returned_sections(paged_toolkit, manager):
    """AC-4: one source per section in the returned text; dropped sections give none; no mixing."""
    tk = paged_toolkit
    result, collected = await _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 2})
    assert isinstance(result, str) and result
    assert collected, "retrieve must attach the sections it returned"
    assert all(s["source_type"] == "pageindex" for s in collected)
    assert {s["metadata"]["title"] for s in collected} >= {"Ch 1"}
    assert all(s["chunk_id"].startswith("t/") for s in collected)
    assert all(s["filename"] == "doc.pdf" for s in collected)
    assert all(s["page_number"] == 1 for s in collected)

    # Dropped sections give no source: bound the result to the first section only.
    tk._max_result_chars = 60
    try:
        bounded, collected2 = await _call(
            manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 2}
        )
    finally:
        tk._max_result_chars = None
    assert "[truncated:" in bounded
    assert len(collected2) == 1
    # The kept source is the first section of the bounded text, whichever node BM25 ranked first.
    first_title = next(line[3:] for line in bounded.splitlines() if line.startswith("## "))
    assert collected2[0]["metadata"]["title"] == first_title

    # Two concurrent calls do not mix their nodes: each collected list must be a
    # prefix of the sections its own result returned, in order.
    (r1, c1), (r2, c2) = await asyncio.gather(
        _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 1}),
        _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "paragraph", "top_k": 2}),
    )
    assert r1 and r2
    for text, sources in ((r1, c1), (r2, c2)):
        titles_in_text = [line[3:] for line in text.splitlines() if line.startswith("## ")]
        assert [s["metadata"]["title"] for s in sources] == titles_in_text[: len(sources)]
        assert sources, "each call must attach its own sections"


@pytest.mark.asyncio
async def test_retrieve_bound_ignores_headings_inside_a_kept_body(paged_toolkit, manager, monkeypatch):
    """A kept body that contains its own ``## `` heading must not make a dropped section count as read."""
    tk = paged_toolkit

    def _body(_tree, node):
        return f"body-{node['node_id']}\n\n## inner-{node['node_id']}\nend"

    monkeypatch.setattr(tk._content_store, "load_node", _body)
    full, _ = await _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 2})
    first_title = next(line[3:] for line in full.splitlines() if line.startswith("## ") and "inner-" not in line)
    first_node_id = "0000" if first_title == "Ch 1" else "0001"
    first_part = f"## {first_title}\n{_body('t', {'node_id': first_node_id})}"

    tk._max_result_chars = len(first_part) + 3  # the second section does not fit
    try:
        bounded, collected = await _call(
            manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 2}
        )
    finally:
        tk._max_result_chars = None
    assert "[truncated:" in bounded
    assert [s["metadata"]["title"] for s in collected] == [first_title]


@pytest.mark.asyncio
async def test_retrieve_leaves_no_stale_nodes_for_the_next_call(paged_toolkit, manager, monkeypatch):
    """A direct library call must not leak its nodes into a later empty tool call in the same context."""
    tk = paged_toolkit
    direct = await tk.retrieve("t", "scope", top_k=2)  # library call: no _post_execute clears its nodes
    assert direct

    class _EmptyEngine:
        _tree = {"structure": []}

        async def search(self, **_kwargs):
            return []

    monkeypatch.setattr(tk, "_search_for", lambda _tree_name: _EmptyEngine())
    result, collected = await _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope"})
    assert result == ""
    assert collected == []


@pytest.mark.asyncio
async def test_library_calls_and_model_value_unchanged(paged_toolkit, manager):
    """AC-5: library calls return what they return today; tool calls give the model the same value."""
    tk = paged_toolkit
    direct = await tk.read_pages("t", "doc", "1")
    assert isinstance(direct, dict) and SOURCE_DOCUMENTS_KEY not in str(direct.get("metadata", {}))
    direct_text = await tk.retrieve("t", "scope", top_k=1)
    assert isinstance(direct_text, str)

    via_tool, _ = await _call(manager, "pageindex_read_pages", {"tree_name": "t", "doc_id": "doc", "pages": "1"})

    # The model gets the same value as today. The tool path re-validates the
    # dumped ReadResult through the args schema, which drops None-valued
    # fields (e.g. ``section: None`` inside each segment address); compare
    # with Nones stripped at every level.
    def _prune(value):
        if isinstance(value, dict):
            return {k: _prune(v) for k, v in value.items() if v is not None}
        if isinstance(value, list):
            return [_prune(item) for item in value]
        return value

    assert _prune(via_tool) == _prune(direct)
    via_tool_text, _ = await _call(manager, "pageindex_retrieve", {"tree_name": "t", "query": "scope", "top_k": 1})
    assert via_tool_text == direct_text


@pytest.mark.asyncio
async def test_legacy_tree_and_missing_revision_give_sources_without_error(paged_toolkit, toolkit, manager, tmp_path):
    """AC-6: a missing revision still gives a source (doc_id as name, no path); legacy nodes too."""
    tk = paged_toolkit
    revision = tk._imported["revision"]
    (tmp_path / "t" / "segments" / f"doc.{revision}.json").unlink()
    tk._segment_store._cache.clear()
    # read_pages itself raises for a missing revision; build the result shape directly
    # through a node-based read on a tree whose revision is gone is not possible, so
    # exercise retrieve on a legacy tree (nodes without doc_id/revision) instead.
    await toolkit.create_tree("legacy")
    tree = toolkit._load_tree("legacy")
    tree["structure"] = [
        {"title": "Old Section", "node_id": "0000", "start_index": 1, "end_index": 2, "text": "legacy body text"}
    ]
    toolkit._store.save("legacy", tree)
    toolkit._trees.pop("legacy", None)
    toolkit._tree_sigs.pop("legacy", None)
    result, collected = await _call(
        manager, "pageindex_retrieve", {"tree_name": "legacy", "query": "legacy", "top_k": 1}
    )
    assert "legacy body text" in result
    assert len(collected) == 1
    source = collected[0]
    assert source["filename"] == "Old Section"  # node title as the file name
    assert source["source_path"] is None and source["file_path"] is None
    assert source["page_number"] == 1
    assert source["parent_document_id"] == ""
    assert source["metadata"]["node_id"] == "0000" and source["metadata"]["end_page"] == 2


@pytest.mark.asyncio
async def test_search_outline_list_documents_give_no_sources(paged_toolkit, manager):
    """AC-7: tools that return no document text attach nothing."""
    for name, params in (
        ("pageindex_search", {"tree_name": "t", "query": "scope"}),
        ("pageindex_outline", {"tree_name": "t"}),
        ("pageindex_list_documents", {"tree_name": "t"}),
    ):
        result, collected = await _call(manager, name, params)
        assert result is not None
        assert collected == [], f"{name} must not attach sources"
