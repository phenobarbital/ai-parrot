"""HOTFIX-tool-source-documents-2 — VectorStoreSearchTool returns source_documents.

Offline tests: a fake store returns fixed ``SearchResult``s, so no vector
store, embedding model or network is involved. One test per acceptance
criterion, plus one that runs the tool inside a bound turn and reads the
sources from the collector.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest

from parrot.bots.abstract import AbstractBot
from parrot.models.responses import SourceDocument
from parrot.models.stores import SearchResult, StoreConfig
from parrot.tools.abstract import ToolResult
from parrot.tools.manager import ToolManager
from parrot.tools.sources import (
    SOURCE_DOCUMENTS_KEY,
    bind_tool_sources,
    merge_source_documents,
    reset_tool_sources,
)
from parrot.tools.vectorstoresearch import VectorStoreSearchTool


class _FakeStore:
    """Stand-in vector store returning fixed SearchResults.

    Implements the async-context-manager and search surface
    ``VectorStoreSearchTool._execute`` uses; assigned to ``tool._store``
    so ``_create_store`` never runs.
    """

    def __init__(
        self,
        results: Optional[List[SearchResult]] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self._results = results if results is not None else []
        self._error = error
        self.search_calls: List[Dict[str, Any]] = []

    async def __aenter__(self) -> "_FakeStore":
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        return None

    async def similarity_search(self, **kwargs) -> List[SearchResult]:
        self.search_calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return list(self._results)

    async def mmr_search(self, **kwargs) -> List[SearchResult]:
        self.search_calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return list(self._results)


def _result(
    doc_id: str,
    content: str,
    score: float,
    metadata: Optional[Dict[str, Any]] = None,
) -> SearchResult:
    return SearchResult(id=doc_id, content=content, score=score, metadata=metadata or {})


def _fixed_results() -> List[SearchResult]:
    return [
        _result(
            "1",
            "first chunk of the report",
            0.12,
            {
                "source": "/docs/report.pdf",
                "filename": "report.pdf",
                "page_number": 3,
                "chunk_index": 0,
                "chunk_id": "c-0",
            },
        ),
        _result(
            "2",
            "second chunk of the report",
            0.34,
            {
                "source": "/docs/report.pdf",
                "filename": "report.pdf",
                "page_number": 4,
                "chunk_index": 1,
                "chunk_id": "c-1",
            },
        ),
        # Same filename#chunk_index as the first hit: must be dropped.
        _result(
            "3",
            "duplicate of the first chunk",
            0.56,
            {
                "source": "/docs/report.pdf",
                "filename": "report.pdf",
                "page_number": 3,
                "chunk_index": 0,
                "chunk_id": "c-0",
            },
        ),
        # No metadata at all: must be skipped.
        _result("4", "chunk without metadata", 0.78, {}),
    ]


def _make_tool(store: _FakeStore) -> VectorStoreSearchTool:
    tool = VectorStoreSearchTool(
        store_config=StoreConfig(vector_store="postgres", table="documents", schema="public")
    )
    tool._store = store
    return tool


def _bot() -> AbstractBot:
    """Bare AbstractBot instance: ``_extract_sources_documents`` uses no state."""
    cls = type("BareBot", (AbstractBot,), {})
    cls.__abstractmethods__ = frozenset()
    return object.__new__(cls)


async def test_ac1_successful_search_returns_one_source_per_distinct_chunk() -> None:
    tool = _make_tool(_FakeStore(_fixed_results()))
    result = await tool.execute(query="quarterly report", limit=5)

    assert isinstance(result, ToolResult)
    assert result.success is True
    sources = result.metadata[SOURCE_DOCUMENTS_KEY]
    # Two distinct chunks; the duplicate and the metadata-less hit are out.
    assert len(sources) == 2
    first, second = sources
    assert first["filename"] == "report.pdf"
    assert first["source"] == "/docs/report.pdf"
    assert first["page_number"] == 3
    assert first["chunk_index"] == 0
    assert first["score"] == 0.12
    assert first["metadata"]["chunk_id"] == "c-0"
    assert second["page_number"] == 4
    assert second["score"] == 0.34


async def test_ac2_tool_and_bot_give_equal_sources_so_merge_keeps_one_copy() -> None:
    results = _fixed_results()
    tool = _make_tool(_FakeStore(results))
    result = await tool.execute(query="quarterly report", limit=5)

    tool_sources = result.metadata[SOURCE_DOCUMENTS_KEY]
    bot_sources = [doc.to_dict() for doc in _bot()._extract_sources_documents(results)]
    assert tool_sources == bot_sources

    merged = merge_source_documents(bot_sources, tool_sources)
    assert merged == bot_sources


async def test_ac3_result_and_existing_metadata_keys_do_not_change() -> None:
    results = _fixed_results()
    store = _FakeStore(results)
    tool = _make_tool(store)
    result = await tool.execute(query="quarterly report", limit=5)

    # result payload is the formatted search results, unchanged.
    assert isinstance(result.result, list)
    assert len(result.result) == len(results)
    assert result.result[0]["rank"] == 1
    assert result.result[0]["id"] == "1"
    assert result.result[0]["content"] == "first chunk of the report"
    assert result.result[0]["score"] == 0.12
    assert result.result[0]["metadata"]["chunk_id"] == "c-0"

    # Every pre-existing metadata key is still there with its old value.
    assert result.metadata["query"] == "quarterly report"
    assert result.metadata["result_count"] == len(results)
    assert result.metadata["search_type"] == "similarity"
    assert result.metadata["vector_store"] == "postgres"
    assert result.metadata["table"] == "documents"


async def test_ac4_no_results_gives_empty_list_and_error_has_no_key() -> None:
    empty_tool = _make_tool(_FakeStore([]))
    empty_result = await empty_tool.execute(query="nothing", limit=5)
    assert empty_result.success is True
    assert empty_result.metadata[SOURCE_DOCUMENTS_KEY] == []

    failing_tool = _make_tool(_FakeStore(error=RuntimeError("store is down")))
    error_result = await failing_tool.execute(query="boom", limit=5)
    assert error_result.success is False
    assert error_result.status == "error"
    assert SOURCE_DOCUMENTS_KEY not in error_result.metadata


async def test_sources_reach_the_turn_collector_through_the_manager() -> None:
    tool = _make_tool(_FakeStore(_fixed_results()))
    manager = ToolManager()
    manager.add_tool(tool)

    collected, token = bind_tool_sources()
    try:
        out = await manager.execute_tool("vector_store_search", {"query": "quarterly report", "limit": 5})
    finally:
        reset_tool_sources(token)

    # The model-facing payload is still the plain formatted list.
    assert isinstance(out, list)
    assert out[0]["id"] == "1"
    # The collector saw exactly the tool's source_documents dicts.
    assert len(collected) == 2
    assert [entry["page_number"] for entry in collected] == [3, 4]
    assert all(entry["filename"] == "report.pdf" for entry in collected)


def test_source_documents_from_results_matches_method_output() -> None:
    # Sanity check on the shared conversion itself: SourceDocument objects
    # with the whole chunk metadata, deduplicated by filename#chunk_index.
    results = _fixed_results()
    docs = _bot()._extract_sources_documents(results)
    assert all(isinstance(doc, SourceDocument) for doc in docs)
    assert [doc.filename for doc in docs] == ["report.pdf", "report.pdf"]
    assert docs[0].metadata["chunk_id"] == "c-0"
    assert docs[0].score == 0.12
