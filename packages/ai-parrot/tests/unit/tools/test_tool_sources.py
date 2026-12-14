"""HOTFIX-tool-source-documents-1 — collector and merge tests for parrot.tools.sources."""

from __future__ import annotations

import asyncio

import pytest

from parrot.models.responses import SourceDocument
from parrot.tools.abstract import ToolResult
from parrot.tools.manager import ToolManager
from parrot.tools.sources import (
    SOURCE_DOCUMENTS_KEY,
    bind_tool_sources,
    merge_source_documents,
    record_tool_sources,
    reset_tool_sources,
)
from parrot.tools.toolkit import AbstractToolkit


def _source(name: str, **overrides) -> dict:
    entry = {
        "source": f"/docs/{name}",
        "filename": name,
        "file_path": None,
        "source_path": None,
        "url": None,
        "content_type": None,
        "category": None,
        "source_type": "test",
        "source_ext": None,
        "page_number": None,
        "chunk_id": None,
        "parent_document_id": None,
        "chunk_index": None,
        "score": None,
        "metadata": {},
    }
    entry.update(overrides)
    return entry


class _SourcesToolkit(AbstractToolkit):
    """Toolkit whose read tool attaches source_documents metadata."""

    async def read_document(self, topic: str) -> dict:
        """Read a document about a topic.

        Args:
            topic: Topic to read about.

        Returns:
            The document payload.
        """
        return {"topic": topic, "body": "text"}

    async def _post_execute(self, tool_name, result, /, **kwargs):
        result = await super()._post_execute(tool_name, result, **kwargs)
        if tool_name == "read_document":
            return ToolResult(
                result=result,
                metadata={SOURCE_DOCUMENTS_KEY: [_source(f"{result['topic']}.pdf", page_number=3)]},
            )
        return result


class _FailingToolkit(AbstractToolkit):
    """Toolkit whose tool always fails."""

    async def broken_read(self) -> dict:
        """Always raises.

        Returns:
            Never returns.
        """
        raise RuntimeError("boom")


def test_record_without_bound_turn_does_nothing() -> None:
    record_tool_sources({SOURCE_DOCUMENTS_KEY: [_source("a.pdf")]})
    record_tool_sources(None)
    # No exception, nothing to assert on: the collector is unbound.


def test_record_ignores_malformed_metadata() -> None:
    collected, token = bind_tool_sources()
    try:
        record_tool_sources(None)
        record_tool_sources("not-a-dict")
        record_tool_sources({})
        record_tool_sources({SOURCE_DOCUMENTS_KEY: "not-a-list"})
        record_tool_sources({SOURCE_DOCUMENTS_KEY: ["x", 1, None, _source("ok.pdf")]})
    finally:
        reset_tool_sources(token)
    assert collected == [_source("ok.pdf")]


async def test_execute_tool_default_mode_collects() -> None:
    manager = ToolManager()
    manager.register_toolkit(_SourcesToolkit())
    collected, token = bind_tool_sources()
    try:
        out = await manager.execute_tool("read_document", {"topic": "rag"})
    finally:
        reset_tool_sources(token)
    assert out == {"topic": "rag", "body": "text"}
    assert collected == [_source("rag.pdf", page_number=3)]


async def test_execute_tool_full_result_mode_collects() -> None:
    manager = ToolManager()
    manager.register_toolkit(_SourcesToolkit())
    collected, token = bind_tool_sources()
    try:
        envelope = await manager.execute_tool("read_document", {"topic": "rag"}, return_tool_result=True)
    finally:
        reset_tool_sources(token)
    assert isinstance(envelope, ToolResult)
    assert envelope.result == {"topic": "rag", "body": "text"}
    assert collected == [_source("rag.pdf", page_number=3)]


async def test_clone_collects_like_the_original() -> None:
    manager = ToolManager()
    manager.register_toolkit(_SourcesToolkit())
    clone = manager.clone()
    assert clone._result_hooks == []
    collected, token = bind_tool_sources()
    try:
        out = await clone.execute_tool("read_document", {"topic": "clone"})
    finally:
        reset_tool_sources(token)
    assert out["topic"] == "clone"
    assert collected == [_source("clone.pdf", page_number=3)]


async def test_failed_call_adds_nothing() -> None:
    manager = ToolManager()
    manager.register_toolkit(_FailingToolkit())
    collected, token = bind_tool_sources()
    try:
        with pytest.raises(Exception):
            await manager.execute_tool("broken_read", {})
    finally:
        reset_tool_sources(token)
    assert collected == []


async def test_parallel_calls_inside_one_turn_are_all_collected() -> None:
    manager = ToolManager()
    manager.register_toolkit(_SourcesToolkit())
    collected, token = bind_tool_sources()
    try:
        await asyncio.gather(
            manager.execute_tool("read_document", {"topic": "one"}),
            manager.execute_tool("read_document", {"topic": "two"}),
            manager.execute_tool("read_document", {"topic": "three"}),
        )
    finally:
        reset_tool_sources(token)
    assert sorted(entry["filename"] for entry in collected) == ["one.pdf", "three.pdf", "two.pdf"]


async def test_two_concurrent_turns_never_mix() -> None:
    manager = ToolManager()
    manager.register_toolkit(_SourcesToolkit())

    async def turn(topic: str) -> list:
        collected, token = bind_tool_sources()
        try:
            await manager.execute_tool("read_document", {"topic": topic})
            await asyncio.sleep(0)
            return list(collected)
        finally:
            reset_tool_sources(token)

    first, second = await asyncio.gather(turn("alpha"), turn("beta"))
    assert [e["filename"] for e in first] == ["alpha.pdf"]
    assert [e["filename"] for e in second] == ["beta.pdf"]


def test_nested_binding_restores_the_outer_list() -> None:
    outer, outer_token = bind_tool_sources()
    try:
        record_tool_sources({SOURCE_DOCUMENTS_KEY: [_source("outer.pdf")]})
        inner, inner_token = bind_tool_sources()
        try:
            record_tool_sources({SOURCE_DOCUMENTS_KEY: [_source("inner.pdf")]})
        finally:
            reset_tool_sources(inner_token)
        record_tool_sources({SOURCE_DOCUMENTS_KEY: [_source("outer2.pdf")]})
    finally:
        reset_tool_sources(outer_token)
    assert [e["filename"] for e in inner] == ["inner.pdf"]
    assert [e["filename"] for e in outer] == ["outer.pdf", "outer2.pdf"]


def test_merge_order_and_duplicates() -> None:
    a = _source("a.pdf", page_number=1)
    b = _source("b.pdf", page_number=2)
    a_dup = dict(a)
    merged = merge_source_documents([a, b], [a_dup, _source("c.pdf")])
    assert merged == [a, b, _source("c.pdf")]
    assert merged[0] is a  # the first one wins


def test_merge_identity_fallbacks() -> None:
    by_parent = _source("x.pdf", parent_document_id="doc-1", chunk_id="c1")
    same_parent = _source("other.pdf", parent_document_id="doc-1", chunk_id="c1")
    by_source = _source("s.pdf", chunk_id="c2")
    same_source = _source("s.pdf", filename="renamed.pdf", chunk_id="c2")
    by_filename = {"filename": "f.pdf", "chunk_id": "c3"}
    same_filename = {"filename": "f.pdf", "chunk_id": "c3"}
    distinct_chunk = _source("s.pdf", chunk_id="c9")
    merged = merge_source_documents(
        [by_parent, by_source, by_filename],
        [same_parent, same_source, same_filename, distinct_chunk],
    )
    assert merged == [by_parent, by_source, by_filename, distinct_chunk]


def test_merge_mixed_dicts_and_objects_returned_as_they_came() -> None:
    as_dict = _source("doc.pdf", page_number=4)
    as_obj = SourceDocument(source="/docs/doc.pdf", filename="doc.pdf", page_number=4)
    other_obj = SourceDocument(source="/docs/other.pdf", filename="other.pdf")
    merged = merge_source_documents([as_dict], [as_obj, other_obj])
    assert merged == [as_dict, other_obj]
    assert merged[0] is as_dict
    assert merged[1] is other_obj


def test_merge_ignores_empty_groups_and_none_entries() -> None:
    assert merge_source_documents() == []
    assert merge_source_documents(None, [], [None]) == []
