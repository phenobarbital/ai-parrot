"""Per-turn collection of tool ``source_documents``.

Contract (owner request 2026-12-14, brief ``tool-source-documents``):

- A retrieval tool returns ``ToolResult.metadata["source_documents"]``, a
  list of :meth:`parrot.models.responses.SourceDocument.to_dict` dicts.
- ``source_documents`` is what the model **read**, not what it cited. A tool
  that returns only titles or summaries (``search``, ``outline``,
  ``list_documents``) adds none.
- Granularity: one source per document and page, or per document and
  section when the document has no pages.
- Merge order: vector store first, then tools in the order their results
  arrive, without duplicates.
- ``return_sources=False`` removes the tool sources too.
- Failed calls add nothing: the collection point in
  :meth:`parrot.tools.manager.ToolManager.execute_tool` is only reached on
  success.
- The model sees no difference: results, prompts and tool schemas stay the
  same.

This module must not import ``parrot.bots`` or ``parrot.clients`` (import
cycle with ``tools/manager.py``).
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any, Dict, List, Optional, Tuple

#: Metadata key a retrieval tool uses to attach the sources it read.
SOURCE_DOCUMENTS_KEY = "source_documents"

#: The current turn's collector list. ``None`` means no turn is bound.
_tool_sources: ContextVar[Optional[List[Dict[str, Any]]]] = ContextVar(
    "parrot_tool_source_documents",
    default=None,
)


def bind_tool_sources() -> Tuple[List[Dict[str, Any]], Token]:
    """Bind a fresh collector list to the current turn.

    Returns:
        The new list (callers build the response from this local list,
        never from the ContextVar) and the token to pass to
        :func:`reset_tool_sources`.
    """
    collected: List[Dict[str, Any]] = []
    token = _tool_sources.set(collected)
    return collected, token


def reset_tool_sources(token: Token) -> None:
    """Restore the collector that was bound before :func:`bind_tool_sources`."""
    _tool_sources.reset(token)


def record_tool_sources(metadata: Any) -> None:
    """Append the ``source_documents`` dicts of one tool result to the turn.

    Does nothing when no turn is bound, when the key is missing or when the
    value is not a list; entries that are not dicts are ignored. Never
    raises.
    """
    try:
        collected = _tool_sources.get()
        if collected is None:
            return
        if not isinstance(metadata, dict):
            return
        entries = metadata.get(SOURCE_DOCUMENTS_KEY)
        if not isinstance(entries, list):
            return
        for entry in entries:
            if isinstance(entry, dict):
                collected.append(entry)
    except Exception:  # noqa: BLE001 — the collector must never break a tool call
        return


def _source_identity(entry: Any) -> Tuple[Any, Any, Any, Any]:
    """Identity tuple of one source entry for deduplication.

    Two entries are the same when ``parent_document_id`` (or else
    ``source``, or else ``filename``), ``chunk_id``, ``page_number`` and
    ``chunk_index`` are equal.
    """
    if isinstance(entry, dict):
        getter = entry.get
    else:
        getter = lambda key, default=None: getattr(entry, key, default)  # noqa: E731
    document = getter("parent_document_id") or getter("source") or getter("filename")
    return (
        document,
        getter("chunk_id"),
        getter("page_number"),
        getter("chunk_index"),
    )


def merge_source_documents(*groups: Any) -> List[Any]:
    """Concatenate source groups in order and drop duplicates.

    Entries may be dicts or ``SourceDocument`` objects and are returned as
    they came. The first occurrence of an identity wins.
    """
    merged: List[Any] = []
    seen: List[Tuple[Any, Any, Any, Any]] = []
    for group in groups:
        if not group:
            continue
        for entry in group:
            if entry is None:
                continue
            identity = _source_identity(entry)
            # Equality comparison only — never hashing — so an odd value
            # (e.g. an unhashable metadata leaf) cannot raise here.
            if any(identity == previous for previous in seen):
                continue
            seen.append(identity)
            merged.append(entry)
    return merged
