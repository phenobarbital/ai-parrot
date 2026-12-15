"""Bookstore and library facade partial retrieval parity (FEAT-1028, TASK-6456).

A real ``Bookstore`` with two real library scopes over real on-disk PageIndex trees. Only the PDF structure
builder (an LLM/OCR boundary) and token counting / injection scoring are stubbed; the PDF files are real.
"""

import inspect
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.knowledge.bookstore.config import LibraryLocation
from parrot.knowledge.bookstore.library import Bookstore
from parrot.knowledge.bookstore.models import BookCard
from parrot.knowledge.bookstore.toolkit import BookstoreToolkit
from parrot.knowledge.pageindex._pymupdf import pymupdf
from parrot.knowledge.pageindex.partial import PartialSearchError
from parrot.knowledge.pageindex.segments import segment_pages

TREE = "handbook"
PROJECT_PAGES = [
    (
        1,
        "# Overview\n\nThis handbook explains the quarterly planning process.\n\nSecond intro paragraph about budgeting.",
    ),
    (
        2,
        "# Procedures\n\n- item one\n- item two\n\n"
        "The escalation procedure uses the zephyr protocol for outages.\n\n"
        "A third paragraph about retention of records.\n\n"
        "The fourth paragraph mentions quasar logging.",
    ),
]
GLOBAL_PAGES = [
    (1, "# Overview\n\nThis handbook explains the harvest calendar.\n\nSecond intro paragraph about orchards."),
    (
        2,
        "# Procedures\n\n- item one\n- item two\n\n"
        "The picking procedure uses the pelican protocol for storms.\n\n"
        "A third paragraph about cider presses.\n\n"
        "The fourth paragraph mentions nebula barrels.",
    ),
]
_IDENTITY = ("book_id", "book_title")


@pytest.fixture(autouse=True)
def _stubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic token counts and no injection-scoring model (provider boundaries)."""
    approx = lambda text, model="gpt-4o": max(1, len(text or ""))  # noqa: E731
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", approx)
    monkeypatch.setattr("parrot.knowledge.pageindex.md_builder.count_tokens", approx)
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.toolkit.get_injection_scoring_engine", lambda force_reresolve=False: None
    )


def _adapter() -> MagicMock:
    """An LLM adapter that fails the test if anything ever asks it a question."""
    adapter = MagicMock()
    adapter.model = "heavy"
    adapter.client = MagicMock()
    adapter.client.ask = AsyncMock(side_effect=AssertionError("partial retrieval must not call an LLM"))
    adapter.ask = AsyncMock(side_effect=AssertionError("partial retrieval must not call an LLM"))
    return adapter


def _write_pdf(path: Path, pages: list[tuple[int, str]]) -> None:
    """Write a real PDF with one PyMuPDF page per capture."""
    assert pymupdf is not None, "PyMuPDF is a declared dependency"
    doc = pymupdf.open()
    for _number, text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text.splitlines()[0])
    doc.save(str(path))
    doc.close()


def _card(book_id: str, scope: str, tree_name: str, title: str) -> BookCard:
    return BookCard(
        book_id=book_id,
        title=title,
        tree_name=tree_name,
        scope=scope,
        source_path=f"/books/{book_id}.pdf",
        source_sha256=f"sha-{book_id}",
        source_format="pdf",
        added_at="2026-01-01T00:00:00+00:00",
    )


async def _index(
    store: Bookstore, scope: str, pages: list[tuple[int, str]], tmp_path: Path, builder: dict[str, Any]
) -> dict[str, Any]:
    """Import one book into ``scope`` through the real PageIndex toolkit."""
    toolkit = store._toolkit(scope)
    await toolkit.create_tree(TREE)
    builder["pages"] = pages
    pdf = tmp_path / f"{scope}.pdf"
    _write_pdf(pdf, pages)
    return await toolkit.import_pdf(TREE, str(pdf), structure_mode="layout")


@pytest.fixture
async def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Bookstore, dict[str, str]]:
    """Two scopes holding homonymous books (same title, same tree name) with different text."""
    builder: dict[str, Any] = {}

    async def fake_build(doc: Any, adapter: Any, options: Any = None, **kwargs: Any) -> dict[str, Any]:
        pages = builder["pages"]
        structure = [
            {
                "title": f"Section {number}",
                "node_id": f"{number - 1:04d}",
                "start_index": number,
                "end_index": number,
                "structure_source": "layout",
                "anchor": {"page": number, "ordinal": 0},
            }
            for number, _text in pages
        ]
        return {
            "doc_name": "handbook.pdf",
            "structure": structure,
            "_node_markdown": {},
            "_pages": list(pages),
            "_segments": segment_pages(pages),
            "structure_source": "layout",
            "structure_report": {"source": "layout", "confidence": 0.9},
        }

    monkeypatch.setattr("parrot.knowledge.pageindex.toolkit.build_page_index", fake_build)
    store = Bookstore(
        [
            LibraryLocation(scope="project", root=tmp_path / "project-lib"),
            LibraryLocation(scope="global", root=tmp_path / "global-lib"),
        ],
        adapter=_adapter(),
    )
    ids: dict[str, str] = {}
    for scope, book_id, pages in (("project", "alpha", PROJECT_PAGES), ("global", "beta", GLOBAL_PAGES)):
        imported = await _index(store, scope, pages, tmp_path, builder)
        assert imported["partial_ready"] is True
        store._catalog(scope).upsert(_card(book_id, scope, TREE, "The Handbook"))
        ids[scope] = imported["doc_id"]
    return store, ids


def _strip(result: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in result.items() if k not in _IDENTITY}


@pytest.mark.asyncio
async def test_bookstore_partial_parity(library: tuple[Bookstore, dict[str, str]]) -> None:
    """Library and LLM tool preserve exact slices, budgets, continuation and revision expectations."""
    store, ids = library
    toolkit = BookstoreToolkit(store)
    direct = store._toolkit("project")
    doc_id = ids["project"]
    page2 = PROJECT_PAGES[1][1]

    # Exact paragraph, identical through Bookstore, the tool, and the PageIndex toolkit; identity is added.
    expected = await direct.extract(TREE, doc_id, page=2, paragraph=3)
    via_library = await store.extract("alpha", page=2, paragraph=3)
    via_tool = await toolkit.extract("alpha", page=2, paragraph=3)
    assert (
        via_library["text"] == via_tool["text"] == expected["text"] == "The fourth paragraph mentions quasar logging."
    )
    assert via_library["book_id"] == "alpha" and via_library["book_title"] == "The Handbook"
    assert _strip(via_library) == _strip(via_tool) == expected

    # Exact slice.
    start = page2.index("zephyr")
    end = start + len("zephyr protocol")
    sliced = await toolkit.extract("alpha", page=2, start=start, end=end)
    assert sliced["text"] == "zephyr protocol"
    assert _strip(sliced) == await direct.extract(TREE, doc_id, page=2, start=start, end=end)

    # Revision / manifest expectations pass through; a wrong one keeps its stable code.
    pinned = await toolkit.extract(
        "alpha", page=2, paragraph=3, expected_revision=expected["revision"], expected_manifest=expected["manifest_id"]
    )
    assert pinned["text"] == expected["text"]
    with pytest.raises(PartialSearchError) as err:
        await toolkit.extract("alpha", page=2, paragraph=3, expected_revision="not-the-revision")
    assert err.value.code == "revision_mismatch"
    with pytest.raises(PartialSearchError) as err:
        await store.extract("alpha", page=2, paragraph=3, expected_manifest="not-the-manifest")
    assert err.value.code in {"revision_mismatch", "manifest_unavailable"}

    # Continuation: whole-page cursor chain equals the PageIndex chain, via the library and via the tool.
    chain: list[dict[str, Any]] = []
    cursor = None
    for _ in range(20):
        step = await store.extract("alpha", page=2, max_chars=300, cursor=cursor)
        chain.append(step)
        cursor = step.get("next_cursor")
        if not step["truncated"]:
            break
    direct_chain: list[dict[str, Any]] = []
    cursor = None
    for _ in range(20):
        step = await direct.extract(TREE, doc_id, page=2, max_chars=300, cursor=cursor)
        direct_chain.append(step)
        cursor = step.get("next_cursor")
        if not step["truncated"]:
            break
    assert [_strip(s) for s in chain] == direct_chain
    assert "".join(s["text"] for s in chain)

    # Partial search: same results as PageIndex; legacy call shape (no partial) is untouched.
    found = await store.search_book("alpha", "zephyr protocol outages", partial=True)
    assert found == await direct.search(TREE, "zephyr protocol outages", partial=True)
    assert len(found) == 1 and found[0]["source"] == "partial"
    assert "zephyr protocol for outages" in found[0]["partial"]["text"]
    assert found == await toolkit.search_book("alpha", "zephyr protocol outages", partial=True)
    legacy = await toolkit.search_book("alpha", "zephyr protocol outages")
    assert legacy and all(row["source"] != "partial" for row in legacy)
    assert legacy == await direct.search(TREE, "zephyr protocol outages", top_k=8, use_bm25=True)
    # No provider traffic at all.
    store.adapter.client.ask.assert_not_called()

    # Budget and cursor errors keep code/details (not flattened into a message-only error).
    with pytest.raises(PartialSearchError) as err:
        await toolkit.search_book("alpha", "zephyr protocol outages", partial=True, max_chars=10)
    assert err.value.code == "budget_too_small" and err.value.details["required_chars"] > 10
    retry = await toolkit.search_book(
        "alpha", "zephyr protocol outages", partial=True, max_chars=found[0]["partial"]["rendered_chars"] + 50
    )
    assert retry and retry[0]["source"] == "partial"
    with pytest.raises(PartialSearchError) as err:
        await toolkit.search_book("alpha", "zephyr protocol outages", cursor="ps1:bogus")
    assert err.value.code == "cursor_mismatch"
    with pytest.raises(PartialSearchError) as err:
        await toolkit.search_book("alpha", "zephyr protocol outages", partial=True, cursor="1:2:3:4")
    assert err.value.code == "cursor_mismatch"

    # Strict integers: bools and strings are refused by the library, not coerced.
    for bad in (True, "2", 2.0):
        with pytest.raises(PartialSearchError) as err:
            await store.extract("alpha", page=bad)
        assert err.value.code == "invalid_selection"
    with pytest.raises(PartialSearchError) as err:
        await store.search_book("alpha", "zephyr", partial=True, max_fragments=True)
    assert err.value.code == "invalid_budget"


@pytest.mark.asyncio
async def test_bookstore_scope_errors(library: tuple[Bookstore, dict[str, str]]) -> None:
    """Homonymous books cannot cross scope and errors retain code/details."""
    store, _ = library
    toolkit = BookstoreToolkit(store)

    project = await toolkit.extract("alpha", page=2, paragraph=2)
    other = await toolkit.extract("beta", page=2, paragraph=2)
    assert project["book_id"] == "alpha" and other["book_id"] == "beta"
    assert project["book_title"] == other["book_title"] == "The Handbook"
    assert "retention of records" in project["text"] and "cider presses" in other["text"]
    assert "cider" not in project["text"] and "retention" not in other["text"]
    assert project["doc_id"] != other["doc_id"] or project["manifest_id"] != other["manifest_id"]

    # Search stays inside the resolved scope even though both trees share a name.
    in_project = await toolkit.search_book("alpha", "zephyr protocol outages", partial=True)
    in_global = await toolkit.search_book("beta", "pelican protocol storms", partial=True)
    assert "zephyr" in in_project[0]["partial"]["text"] and "pelican" not in in_project[0]["partial"]["text"]
    assert "pelican" in in_global[0]["partial"]["text"] and "zephyr" not in in_global[0]["partial"]["text"]
    assert in_project[0]["partial"]["doc_id"] == project["doc_id"]
    assert in_global[0]["partial"]["doc_id"] == other["doc_id"]

    # A revision learned in one scope cannot pin a read in the other.
    with pytest.raises(PartialSearchError) as err:
        await toolkit.extract("beta", page=2, paragraph=2, expected_revision=project["revision"])
    assert err.value.code == "revision_mismatch"

    # Stable codes with details survive both entry points.
    cases = (
        ({"page": 9}, "page_not_found"),
        ({"page": 2, "paragraph": 9}, "paragraph_not_found"),
        ({"page": 2, "start": 9, "end": 5}, "invalid_range"),
        ({"page": 2, "seq": 1}, "invalid_selection"),
        ({"page": 2, "max_chars": 0}, "invalid_budget"),
        ({"page": 2, "start": 0, "end": 10**4, "max_chars": 20}, "invalid_range"),
        ({"page": 2, "start": 0, "end": len(GLOBAL_PAGES[1][1]), "max_chars": 20}, "budget_too_small"),
        ({"page": 2, "cursor": "1:2:3:4"}, "cursor_mismatch"),
    )
    for kwargs, code in cases:
        for call in (store.extract, toolkit.extract):
            with pytest.raises(PartialSearchError) as err:
                await call("beta", **kwargs)
            assert err.value.code == code and str(err.value).startswith(code)
            assert isinstance(err.value.details, dict)

    # Unknown books still fail with the legacy error, not a partial one.
    with pytest.raises(Exception) as unknown:
        await toolkit.extract("missing", page=1)
    assert not isinstance(unknown.value, PartialSearchError)


@pytest.mark.asyncio
async def test_bookstore_toolkit_surface_is_read_only(library: tuple[Bookstore, dict[str, str]]) -> None:
    """``extract`` is a read tool with equivalent schemas; no write operation was added."""
    store, _ = library
    toolkit = BookstoreToolkit(store)

    assert "extract" in BookstoreToolkit.read_tools and "search_book" in BookstoreToolkit.read_tools
    assert not hasattr(BookstoreToolkit, "index_partial")
    tools = {tool.name: tool for tool in toolkit.get_tools()}
    assert "bookstore_extract" in tools and "bookstore_search_book" in tools
    assert not any("index_partial" in name for name in tools)
    assert {"book_id", "page", "paragraph", "seq", "start", "end", "max_chars", "cursor"} <= set(
        tools["bookstore_extract"].args_schema.model_fields
    )
    assert {"expected_revision", "expected_manifest"} <= set(tools["bookstore_extract"].args_schema.model_fields)
    assert {"book_id", "query", "top_k", "partial", "max_chars", "max_passage_chars", "max_fragments", "cursor"} <= set(
        tools["bookstore_search_book"].args_schema.model_fields
    )

    # Legacy positional shape and defaults are preserved on both layers.
    for owner in (Bookstore, BookstoreToolkit):
        params = inspect.signature(owner.search_book).parameters
        assert list(params)[:4] == ["self", "book_id", "query", "top_k"] and params["top_k"].default == 8
        assert params["partial"].default is False and params["partial"].kind is inspect.Parameter.KEYWORD_ONLY
        assert (params["max_chars"].default, params["max_passage_chars"].default, params["max_fragments"].default) == (
            12000,
            4000,
            3,
        )
        assert params["cursor"].default is None

    # top_k is still clamped to 1-50 by the tool.
    spy = MagicMock()
    spy.search_book = AsyncMock(return_value=[])
    await BookstoreToolkit(spy).search_book("alpha", "q", top_k=500)
    assert spy.search_book.await_args.kwargs["top_k"] == 50
