"""PageIndex partial API integration and compatibility (FEAT-1028, TASK-6455).

Real ``PageIndexToolkit`` over a real on-disk tree. Only the PDF structure builder (an LLM/OCR boundary) and the
embedding provider are stubbed; the PDF fixture itself is a real file written with PyMuPDF.
"""

import asyncio
import inspect
import json
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.knowledge.pageindex._pymupdf import pymupdf
from parrot.knowledge.pageindex.partial import PartialSearchError
from parrot.knowledge.pageindex.segments import segment_pages
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit, PageIndexWriteDenied

TREE = "t"
PAGE_1 = (
    "# Overview\n\nThis handbook explains the quarterly planning process.\n\nSecond intro paragraph about budgeting."
)
PAGE_2 = (
    "# Procedures\n\n"
    "- item one\n- item two\n\n"
    "The escalation procedure uses the zephyr protocol for outages.\n\n"
    "A third paragraph about retention of records.\n\n"
    "The fourth paragraph mentions quasar logging."
)
HANDBOOK = [(1, PAGE_1), (2, PAGE_2), (3, "")]
ARTIFACTS = Path(__file__).resolve().parents[5] / "artifacts" / "logs" / "FEAT-1028"


@pytest.fixture(autouse=True)
def _stubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic token counts and no injection-scoring model (both are provider boundaries)."""
    approx = lambda text, model="gpt-4o": max(1, len(text or ""))  # noqa: E731
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", approx)
    monkeypatch.setattr("parrot.knowledge.pageindex.md_builder.count_tokens", approx)
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.toolkit.get_injection_scoring_engine", lambda force_reresolve=False: None
    )


def _adapter() -> MagicMock:
    """An LLM adapter whose client fails the test if anything ever asks it a question."""
    adapter = MagicMock()
    adapter.model = "heavy"
    adapter.client = MagicMock()
    adapter.client.ask = AsyncMock(side_effect=AssertionError("partial retrieval must not call an LLM"))
    adapter.ask = AsyncMock(side_effect=AssertionError("partial retrieval must not call an LLM"))
    return adapter


def _toolkit(tmp_path: Path, **kwargs: Any) -> PageIndexToolkit:
    return PageIndexToolkit(adapter=_adapter(), storage_dir=tmp_path, **kwargs)


def _write_pdf(path: Path, pages: list[tuple[int, str]]) -> None:
    """Write a real PDF (one PyMuPDF page per capture, blank pages included)."""
    assert pymupdf is not None, "PyMuPDF is a declared dependency"
    doc = pymupdf.open()
    for _number, text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text.splitlines()[0])
    doc.save(str(path))
    doc.close()
    assert len(pymupdf.open(str(path))) == len(pages)


def _structure(pages: list[tuple[int, str]], extra: dict[int, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """One layout-anchored root per non-empty page (``extra`` adds node fields per page number)."""
    nodes = []
    for number, text in pages:
        if not text:
            continue
        node = {
            "title": f"Section {number}",
            "node_id": f"{number - 1:04d}",
            "start_index": number,
            "end_index": number,
            "structure_source": "layout",
            "anchor": {"page": number, "ordinal": 0},
        }
        node.update((extra or {}).get(number, {}))
        nodes.append(node)
    return nodes


def _stub_builder(
    monkeypatch: pytest.MonkeyPatch,
    pages: list[tuple[int, str]],
    *,
    name: str = "book.pdf",
    extra: dict[int, dict[str, Any]] | None = None,
    structure: list[dict[str, Any]] | None = None,
) -> None:
    """Replace only the PDF extraction; ``_segments`` come from the real ``segment_pages`` like the builder's."""

    async def fake_build(doc: Any, adapter: Any, options: Any = None, **kwargs: Any) -> dict[str, Any]:
        return {
            "doc_name": name,
            "structure": structure if structure is not None else _structure(pages, extra),
            "_node_markdown": {},
            "_pages": list(pages),
            "_segments": segment_pages(pages),
            "structure_source": "layout",
            "structure_report": {"source": "layout", "confidence": 0.9},
        }

    monkeypatch.setattr("parrot.knowledge.pageindex.toolkit.build_page_index", fake_build)


async def _import(
    tk: PageIndexToolkit, tmp_path: Path, pages: list[tuple[int, str]], name: str = "book.pdf", **kw: Any
) -> dict[str, Any]:
    pdf = tmp_path / name
    _write_pdf(pdf, pages)
    return await tk.import_pdf(TREE, str(pdf), structure_mode="layout", **kw)


@pytest.fixture
async def handbook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[PageIndexToolkit, dict[str, Any]]:
    tk = _toolkit(tmp_path)
    _stub_builder(
        monkeypatch,
        HANDBOOK,
        name="handbook.pdf",
        extra={1: {"metadata": {"source_url": "https://docs.example.com/handbook.pdf"}}},
    )
    await tk.create_tree(TREE)
    return tk, await _import(tk, tmp_path, HANDBOOK, "handbook.pdf")


def _log(name: str, payload: dict[str, Any]) -> None:
    """Write measured sizes/latencies as evidence; best effort, never a pass/fail threshold."""
    try:
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        (ARTIFACTS / f"{name}.json").write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    except OSError:  # pragma: no cover - read-only evidence directory
        pass


# --------------------------------------------------------------------------------------------- AC-1: extraction
@pytest.mark.asyncio
async def test_import_extract_search_pipeline(handbook, tmp_path: Path) -> None:
    """Paragraph / slice extraction and partial search return the same spans, without any LLM call."""
    tk, imported = handbook
    doc_id = imported["doc_id"]
    assert imported["partial_ready"] is True

    paragraph = await tk.extract(TREE, doc_id, page=2, paragraph=3)
    assert paragraph["text"] == "The fourth paragraph mentions quasar logging."
    assert paragraph["paragraph_count"] == 3 and paragraph["unit_length"] == len(paragraph["text"])
    assert [c["page"] for e in paragraph["excerpts"] for c in e["citations"]] == [2]
    assert paragraph["excerpts"][0]["citation_urls"] == ["https://docs.example.com/handbook.pdf#page=2"]

    start = PAGE_2.index("zephyr")
    end = start + len("zephyr protocol")
    sliced = await tk.extract(TREE, doc_id, page=2, start=start, end=end)
    assert sliced["text"] == "zephyr protocol" == PAGE_2[start:end]
    assert sliced["unit_length"] == len(PAGE_2) and sliced["truncated"] is False

    empty = await tk.extract(TREE, doc_id, page=2, start=7, end=7)
    assert empty["text"] == "" and empty["excerpts"] == []  # a valid empty slice is not an error
    blank_page = await tk.extract(TREE, doc_id, page=3)
    assert blank_page["text"] == "" and blank_page["unit_length"] == 0

    found = await tk.search(TREE, "zephyr protocol outages", partial=True)
    assert len(found) == 1 and found[0]["source"] == "partial"
    partial = found[0]["partial"]
    assert "zephyr protocol for outages" in partial["text"]
    assert partial["doc_id"] == doc_id and partial["manifest_id"] == paragraph["manifest_id"]
    assert found[0]["response_cursor"] is None and found[0]["semantic_status"] == "disabled"
    assert set(partial["excerpts"][0]["citation_urls"]) == {"https://docs.example.com/handbook.pdf#page=2"}
    tk._adapter.client.ask.assert_not_called()

    # The partial text is exactly what a direct extraction of the same coordinates returns.
    excerpt = partial["excerpts"][0]
    again = await tk.extract(TREE, doc_id, page=2, start=excerpt["start"], end=excerpt["end"])
    assert again["text"] == excerpt["text"]

    # Errors keep their closed code and start their message with it.
    for kwargs, code in (
        ({"page": 9}, "page_not_found"),
        ({"page": 2, "paragraph": 9}, "paragraph_not_found"),
        ({"page": 2, "start": 5, "end": 99999}, "invalid_range"),
        ({"page": 2, "start": 9, "end": 5}, "invalid_range"),
        ({"page": 2, "seq": 1}, "invalid_selection"),
        ({"page": 2, "max_chars": 0}, "invalid_budget"),
        ({"page": 2, "max_chars": 10**9}, "invalid_budget"),
        ({"page": 2, "start": 0, "end": len(PAGE_2), "max_chars": 20}, "budget_too_small"),
    ):
        with pytest.raises(PartialSearchError) as err:
            await tk.extract(TREE, doc_id, **kwargs)
        assert err.value.code == code and str(err.value).startswith(code)


@pytest.mark.asyncio
async def test_multi_document_global_cursor_progresses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One global budget across documents; every result repeats the cursor and continuation always advances."""
    tk = _toolkit(tmp_path)
    await tk.create_tree(TREE)
    corpora = {}
    for index, name in enumerate(("alpha.pdf", "beta.pdf", "gamma.pdf")):
        pages = [
            (
                1,
                f"# Notes {index}\n\nThe orchid report number {index} lists flowers.\n\nUnrelated {index} filler paragraph.",
            ),
        ]
        _stub_builder(monkeypatch, pages, name=name)
        await _import(tk, tmp_path, pages, name)
        corpora[name] = pages
    full = await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=12000)
    full_text = "\n".join(r["partial"]["rendered_text"] for r in full)
    assert len(full) == 3 and all(r["response_cursor"] is None for r in full)

    budget = max(len(r["partial"]["rendered_text"]) for r in full) + 5  # one document per response
    seen: list[str] = []
    cursor = None
    for _ in range(6):
        page = await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=budget, cursor=cursor)
        assert page and sum(r["partial"]["rendered_chars"] for r in page) <= budget
        assert len({r["response_cursor"] for r in page}) == 1  # the same global cursor on every result
        seen.extend(r["partial"]["rendered_text"] for r in page)
        cursor = page[0]["response_cursor"]
        if cursor is None:
            break
    assert cursor is None and sorted(seen) == sorted(r["partial"]["rendered_text"] for r in full)
    assert len(seen) == 3 and "orchid report number" in full_text

    # Retry after a failed (too small) attempt: same arguments with a workable budget succeed.
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=10)
    assert err.value.code == "budget_too_small" and err.value.details["required_chars"] > 10
    retry = await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=budget)
    assert len(retry) == 1 and retry[0]["response_cursor"] is not None

    # Cursors are bound to the request, the budget direction and the cursor family.
    cursor = retry[0]["response_cursor"]
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "orchid flowers", top_k=3, partial=True, max_chars=budget, cursor=cursor)
    assert err.value.code == "cursor_mismatch"
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=budget - 1, cursor=cursor)
    assert err.value.code == "cursor_mismatch" and err.value.details["reason"] == "budget_decreased"
    grown = await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=budget * 2, cursor=cursor)
    assert grown and grown[0]["partial"]["excerpts"]
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "orchid report", top_k=3, partial=True, max_chars=budget, cursor="1:2:3:4")
    assert err.value.code == "cursor_mismatch"

    # Concurrent identical requests are independent and agree.
    runs = await asyncio.gather(*[tk.search(TREE, "orchid report", top_k=3, partial=True) for _ in range(4)])
    assert all(
        [r["partial"]["rendered_text"] for r in run] == [r["partial"]["rendered_text"] for r in runs[0]] for run in runs
    )


# --------------------------------------------------------------------------------------------- AC-1/AC-3: schemas
@pytest.mark.asyncio
async def test_tool_schema_and_error_fidelity(handbook, tmp_path: Path) -> None:
    """Python and tool schemas share strict integers and error codes; the write policy covers index_partial."""
    tk, imported = handbook
    doc_id = imported["doc_id"]

    for bad in (True, "2", 2.0):
        with pytest.raises(PartialSearchError) as err:
            await tk.extract(TREE, doc_id, page=bad)
        assert err.value.code == "invalid_selection"
    for bad in (True, "100", 100.0, 0, -5):
        with pytest.raises(PartialSearchError) as err:
            await tk.extract(TREE, doc_id, page=2, max_chars=bad)
        assert err.value.code == "invalid_budget"
        with pytest.raises(PartialSearchError) as err:
            await tk.search(TREE, "zephyr", partial=True, max_passage_chars=bad)
        assert err.value.code == "invalid_budget"
        with pytest.raises(PartialSearchError) as err:
            await tk.retrieve(TREE, "zephyr", partial=True, max_fragments=bad)
        assert err.value.code == "invalid_budget"
    with pytest.raises(PartialSearchError) as err:
        await tk.extract(TREE, doc_id, page=2, start=True, end=3)
    assert err.value.code == "invalid_range"

    # The LLM-facing schema is generated from the same signatures and refuses coercion up front.
    tools = {tool.name: tool for tool in tk.get_tools()}
    assert {"pageindex_extract", "pageindex_search", "pageindex_retrieve", "pageindex_index_partial"} <= set(tools)
    # (The shared ToolkitTool generator drops Annotated metadata, so strictness is enforced by the methods above.)
    assert {"page", "paragraph", "seq", "start", "end", "max_chars", "cursor", "expected_revision"} <= set(
        tools["pageindex_extract"].args_schema.model_fields
    )
    for name in ("pageindex_search", "pageindex_retrieve"):
        assert {"partial", "max_chars", "max_passage_chars", "max_fragments", "cursor"} <= set(
            tools[name].args_schema.model_fields
        )

    # extract is a visible read tool that needs no LLM; indexing is a write tool.
    assert "pageindex_extract" not in tk.write_tools and "pageindex_extract" not in tk.llm_dependent_tools
    assert "pageindex_index_partial" in tk.write_tools
    read_only = _toolkit(tmp_path, read_only=True)
    names = {tool.name for tool in read_only.get_tools()}
    assert "pageindex_extract" in names and "pageindex_index_partial" not in names
    with pytest.raises(PageIndexWriteDenied):
        await read_only.index_partial(TREE, doc_id)
    no_llm = PageIndexToolkit(storage_dir=tmp_path)
    assert (await no_llm.extract(TREE, doc_id, page=2, paragraph=3))["text"].startswith("The fourth paragraph")

    # Hostile options are never forwarded to a client: no walk, no rerank, no provider traffic.
    reranker = MagicMock()
    reranker.rerank = AsyncMock(side_effect=AssertionError("rerank must not run in partial mode"))
    tk._reranker = reranker
    found = await tk.search(TREE, "zephyr protocol", use_llm_walk=True, rerank=True, partial=True)
    assert found and "zephyr" in found[0]["partial"]["text"]
    tk._adapter.client.ask.assert_not_called()
    reranker.rerank.assert_not_called()


@pytest.mark.asyncio
async def test_list_documents_and_outline_expose_readiness(handbook) -> None:
    """Readiness, identity and lengths are planned without downloading text; legacy keys are untouched."""
    tk, imported = handbook
    rows = await tk.list_documents(TREE)
    assert len(rows) == 1
    row = rows[0]
    legacy = {
        "doc_id",
        "revision",
        "name",
        "pages",
        "segments",
        "root_node_id",
        "scored_by",
        "structure_source",
        "available",
    }
    assert legacy <= set(row)
    assert row["partial_ready"] is True and row["canonical_version"] == "pageindex-text-v2"
    assert row["unit_ids"] == ["page:1", "page:2", "page:3"]
    assert row["unit_lengths"] == [len(PAGE_1), len(PAGE_2), 0]
    assert row["paragraph_counts"] == [2, 3, 0]
    assert PAGE_2 not in json.dumps(row)
    outline = await tk.outline(TREE)
    assert {"tree_name", "generation", "node_id", "entries", "truncated"} <= set(outline)
    assert outline["documents"][0]["doc_id"] == imported["doc_id"]
    assert (
        outline["documents"][0]["partial_ready"] is True
        and outline["documents"][0]["manifest_id"] == row["manifest_id"]
    )


# --------------------------------------------------------------------------------------------- AC-2: scope
@pytest.mark.asyncio
async def test_filtered_expansion_no_scope_leak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Categories, metadata and ownership bound ranking, expansion and headers; nothing foreign is emitted."""
    pages = [
        (
            1,
            "# Public\n\nThe launch overview mentions the tulip budget.\n\n"
            "## Private\n\nThe secret-token launch codes are rotated weekly.",
        ),
        (2, "# Other\n\nA different book discusses the launch of tulip festivals."),
    ]
    structure = [
        {
            "title": "Public",
            "node_id": "0000",
            "start_index": 1,
            "end_index": 1,
            "structure_source": "layout",
            "anchor": {"page": 1, "ordinal": 0},
            "categories": ["pub"],
            "metadata": {"audience": "all"},
            "nodes": [
                {
                    "title": "Private",
                    "node_id": "0001",
                    "start_index": 1,
                    "end_index": 1,
                    "structure_source": "layout",
                    "anchor": {"page": 1, "ordinal": 2},
                    "categories": ["priv"],
                    "metadata": {"audience": "staff"},
                }
            ],
        },
        {
            "title": "Other",
            "node_id": "0002",
            "start_index": 2,
            "end_index": 2,
            "structure_source": "layout",
            "anchor": {"page": 2, "ordinal": 0},
            "categories": ["pub", "other"],
            "metadata": {"audience": "all"},
        },
    ]
    tk = _toolkit(tmp_path)
    await tk.create_tree(TREE)
    _stub_builder(monkeypatch, pages, name="book.pdf", structure=structure)
    imported = await _import(tk, tmp_path, pages)
    assert imported["partial_ready"] is True

    everything = await tk.search(TREE, "launch tulip secret-token", top_k=5, partial=True)
    assert "secret-token" in "".join(r["partial"]["rendered_text"] for r in everything)

    scoped = await tk.search(TREE, "launch tulip secret-token", top_k=5, categories=["pub"], partial=True)
    blob = json.dumps(scoped, ensure_ascii=False)
    assert "secret-token" not in blob and "launch codes" not in blob  # not in text, citations, headers or reads
    assert "tulip budget" in blob

    only_private = await tk.search(TREE, "secret-token codes", categories=["priv"], partial=True)
    assert "secret-token" in json.dumps(only_private)
    both = await tk.search(TREE, "launch", categories=["pub", "other"], partial=True)
    assert both and "different book" in json.dumps(both) and "secret-token" not in json.dumps(both)

    by_metadata = await tk.search(TREE, "launch tulip secret-token", metadata_filter={"audience": "all"}, partial=True)
    assert "secret-token" not in json.dumps(by_metadata)
    nothing = await tk.search(TREE, "launch", categories=["missing"], partial=True)
    assert nothing == []

    # Retrieve (text form) enforces the same fixed scope; filters are a search-only knob so it sees everything.
    text = await tk.retrieve(TREE, "launch tulip", partial=True)
    assert isinstance(text, str) and "tulip" in text


@pytest.mark.asyncio
async def test_reindex_and_manual_edit_visibility(handbook) -> None:
    """A published edit invalidates partial evidence; stale revisions are never presented as current."""
    tk, imported = handbook
    doc_id = imported["doc_id"]
    before = await tk.extract(TREE, doc_id, page=2, paragraph=1)
    old_rev, old_manifest = before["revision"], before["manifest_id"]
    pinned = await tk.extract(
        TREE, doc_id, page=2, paragraph=1, expected_revision=old_rev, expected_manifest=old_manifest
    )
    assert pinned["text"] == before["text"]
    with pytest.raises(PartialSearchError) as err:
        await tk.extract(TREE, doc_id, page=2, expected_revision="0" * 16)
    assert err.value.code == "revision_mismatch"
    with pytest.raises(PartialSearchError) as err:
        await tk.extract(TREE, doc_id, page=2, expected_manifest="f" * 64)
    assert err.value.code == "manifest_unavailable"

    first = await tk.search(TREE, "quasar", partial=True, max_chars=1000)
    cursor = first[0]["response_cursor"]
    nodes = {n["title"]: n["node_id"] for n in await _flat_nodes(tk)}
    await tk.update_node_content(TREE, nodes["Section 2"], "completely rewritten body about gizmos")

    with pytest.raises(PartialSearchError) as err:
        await tk.extract(TREE, doc_id, page=2, paragraph=1)
    assert err.value.code == "reindex_required" and err.value.details["doc_id"] == doc_id
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "quasar", partial=True)
    assert err.value.code == "reindex_required" and doc_id in err.value.details["doc_ids"]
    with pytest.raises(PartialSearchError) as err:
        await tk.retrieve(TREE, "quasar", partial=True)
    assert err.value.code == "reindex_required"
    if cursor is not None:  # an old cursor never resumes against an edited snapshot
        with pytest.raises(PartialSearchError):
            await tk.search(TREE, "quasar", partial=True, max_chars=400, cursor=cursor)
    row = (await tk.list_documents(TREE))[0]
    assert row["partial_ready"] is False and row["partial_invalid"] == "body_edited"


async def _flat_nodes(tk: PageIndexToolkit) -> list[dict[str, Any]]:
    from parrot.knowledge.pageindex.utils import structure_to_list

    return structure_to_list(tk._load_tree(TREE)["structure"])


@pytest.mark.asyncio
async def test_unmapped_scope_requires_reindex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A legacy document in scope is reported with its ids, never silently skipped nor searched by summary."""
    tk = _toolkit(tmp_path)
    await tk.create_tree(TREE)
    _stub_builder(monkeypatch, HANDBOOK, name="handbook.pdf")
    imported = await _import(tk, tmp_path, HANDBOOK, "handbook.pdf")
    with pytest.raises(PartialSearchError) as err:  # sanity: the mapped corpus alone is searchable
        await tk.search(TREE, "nonexistentterm", partial=True)
    assert err.value.code == "no_localization_signal"

    # A pre-partial node (text, no segment map) appears in the stored tree: the snapshot now holds legacy content.
    original = tk._load_tree

    def with_legacy(name: str) -> dict[str, Any]:
        tree = original(name)
        tree["structure"].append(
            {"title": "Legacy note", "node_id": "9999", "summary": "Legacy zephyr text.", "text": "Legacy zephyr text."}
        )
        return tree

    monkeypatch.setattr(tk, "_load_tree", with_legacy)
    with pytest.raises(PartialSearchError) as err:
        await tk.search(TREE, "zephyr", partial=True)
    assert err.value.code == "reindex_required" and "9999" in err.value.details["node_ids"]
    with pytest.raises(PartialSearchError) as err:
        await tk.retrieve(TREE, "zephyr", partial=True)
    assert err.value.code == "reindex_required"
    assert imported["doc_id"]


# --------------------------------------------------------------------------------------------- AC-4: legacy
@pytest.mark.asyncio
async def test_legacy_default_unchanged(handbook) -> None:
    """Positional legacy calls, return types and cursor rejection are unchanged by default."""
    tk, imported = handbook
    search_params = list(inspect.signature(PageIndexToolkit.search).parameters.values())
    assert [p.name for p in search_params[:9]] == [
        "self",
        "tree_name",
        "query",
        "top_k",
        "use_bm25",
        "use_llm_walk",
        "rerank",
        "categories",
        "metadata_filter",
    ]
    assert [p.name for p in search_params[9:]] == [
        "partial",
        "max_chars",
        "max_passage_chars",
        "max_fragments",
        "cursor",
    ]
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is not inspect.Parameter.empty for p in search_params[9:]
    )
    retrieve_params = list(inspect.signature(PageIndexToolkit.retrieve).parameters.values())
    assert [p.name for p in retrieve_params[:4]] == ["self", "tree_name", "query", "top_k"]
    assert retrieve_params[2].default is inspect.Parameter.empty and retrieve_params[3].default == 5
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in retrieve_params[4:])
    assert inspect.signature(PageIndexToolkit.extract).parameters["max_chars"].default == 12000

    legacy = await tk.search(TREE, "zephyr", 5, True, False, False)
    default = await tk.search(TREE, "zephyr")
    assert legacy == default and all(
        set(r) <= {"node_id", "title", "summary", "score", "source", "key_items"} for r in default
    )
    assert default and "partial" not in default[0] and "response_cursor" not in default[0]

    golden_engine = tk._search_for(TREE)
    candidates = await golden_engine.search(
        query="zephyr", top_k=5, use_bm25=True, use_llm_walk=False, use_vec=False, rerank=False
    )
    parts = []
    for cand in candidates:
        from parrot.knowledge.pageindex.utils import find_node_by_id

        node = find_node_by_id(golden_engine._tree["structure"], cand["node_id"])
        body = tk._content_store.load_node(TREE, node) or node.get("summary") or ""
        if body:
            parts.append(f"## {node['title']}\n{body}")
    text = await tk.retrieve(TREE, "zephyr")
    assert isinstance(text, str) and text == tk._bound_text(parts) and text

    # A partial cursor is meaningless without partial mode.
    partial = await tk.search(TREE, "zephyr", partial=True, max_chars=1000)
    for call in (tk.search(TREE, "zephyr", cursor="ps1:abc"), tk.retrieve(TREE, "zephyr", cursor="ps1:abc")):
        with pytest.raises(PartialSearchError) as err:
            await call
        assert err.value.code == "cursor_mismatch"
    assert partial
    # read_segments keeps its segment semantics (positions, not characters).
    segments = await tk.read_segments(TREE, imported["doc_id"], start=0, end=2)
    assert [s["seq"] for s in segments["segments"]] == [0, 1]

    # Partial retrieve is a str, with an explicit continuation line and no post-hoc clipping of cited text.
    emails = await tk.retrieve(TREE, "paragraph", partial=True, max_chars=12000)
    assert isinstance(emails, str) and "paragraph" in emails


# --------------------------------------------------------------------------------------------- AC-4: reduction
@pytest.mark.asyncio
async def test_output_reduction_with_complete_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both expected excerpts fit while the rendered output shrinks versus the full body."""
    topics = ["billing", "shipping", "onboarding", "security", "holidays"]
    emails = []
    for number in range(35):
        topic = topics[number % len(topics)]
        body = " ".join(f"Line {k} of routine {topic} correspondence number {number}." for k in range(12))
        emails.append(f"## Subject: {topic} update {number}\n\n{body}")  # one heading (topic) per email
    needle_a = "The refund for invoice 4471 was approved by the finance director on Tuesday."
    needle_b = "Pallet 88 will be released from customs once the missing certificate arrives."
    emails[7] = emails[7] + f"\n\n{needle_a}"
    emails[21] = emails[21] + f"\n\n{needle_b}"
    pages = [(number + 1, email) for number, email in enumerate(emails)]  # one email per physical page
    tk = _toolkit(tmp_path)
    await tk.create_tree(TREE)
    _stub_builder(monkeypatch, pages, name="mailbox.pdf")
    await _import(tk, tmp_path, pages, "mailbox.pdf")

    query = "refund invoice 4471 finance director pallet 88 customs certificate"
    cold_start = time.perf_counter()
    first = await tk.search(TREE, query, partial=True, max_chars=3000, max_fragments=4)
    cold = time.perf_counter() - cold_start
    warm_start = time.perf_counter()
    again = await tk.search(TREE, query, partial=True, max_chars=3000, max_fragments=4)
    warm = time.perf_counter() - warm_start
    assert first == again
    rendered = "\n".join(r["partial"]["rendered_text"] for r in first)
    assert needle_a in rendered and needle_b in rendered  # complete evidence for both spans

    full_body = await tk.retrieve(TREE, "refund invoice pallet")
    full_chars = sum(len(text) for _number, text in pages)
    assert len(rendered) < full_chars and len(rendered) < len(full_body) + 1
    assert all(r["partial"]["rendered_chars"] <= 3000 for r in first)
    payload = sum(r["partial"]["payload_chars"] for r in first)
    _log(
        "test_output_reduction_with_complete_evidence",
        {
            "document_chars": full_chars,
            "legacy_retrieve_chars": len(full_body),
            "partial_rendered_chars": len(rendered),
            "partial_payload_chars": payload,
            "cold_seconds": round(cold, 6),
            "warm_seconds": round(warm, 6),
        },
    )


async def _import_fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, label: str, pages: list[tuple[int, str]]):
    root = tmp_path / label
    root.mkdir()
    tk = _toolkit(root)
    _stub_builder(monkeypatch, pages, name=f"{label}.pdf")
    await tk.create_tree(TREE)
    result = await _import(tk, root, pages, name=f"{label}.pdf")
    return tk, result


@pytest.mark.asyncio
async def test_import_keeps_original_page_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Production import path: blank-line runs and CRLF belong to the canonical page text (spec 2.1/2.4)."""
    tight = "First para.\n\nSecond para."
    loose = "First para.\n\n\n\n\nSecond para."
    crlf = "Line a\r\nline b\r\n\r\nSecond para."
    tk_a, _ = await _import_fresh(tmp_path, monkeypatch, "tight", [(1, tight)])
    tk_b, _ = await _import_fresh(tmp_path, monkeypatch, "loose", [(1, loose)])
    tk_c, _ = await _import_fresh(tmp_path, monkeypatch, "crlf", [(1, crlf)])
    for tk, page in ((tk_a, tight), (tk_b, loose), (tk_c, crlf)):
        doc_id = (await tk.list_documents(TREE))[0]["doc_id"]
        whole = await tk.extract(TREE, doc_id, page=1, max_chars=2000)
        assert whole["unit_length"] == len(page)
        sliced = await tk.extract(TREE, doc_id, page=1, start=3, end=len(page) - 2, max_chars=2000)
        assert sliced["text"] == page[3 : len(page) - 2]
    manifests = [(await tk.list_documents(TREE))[0]["manifest_id"] for tk in (tk_a, tk_b)]
    assert manifests[0] != manifests[1]
