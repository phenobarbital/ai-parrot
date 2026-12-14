"""Build ``source_documents`` entries for PageIndex retrieval tools.

One source per document and page, or per document and section when the
document has no pages. Entries are :meth:`SourceDocument.to_dict` dicts
with ``source_type == "pageindex"``; the model never sees them — they
travel in ``ToolResult.metadata`` only.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from parrot.models.responses import SourceDocument
from .segments import DocumentRevision, SegmentAddress

SOURCE_TYPE = "pageindex"


def _address_of(read: Dict[str, Any], doc_id: str, revision: str) -> SegmentAddress:
    """Rebuild the :class:`SegmentAddress` of one dumped ``SegmentRead``.

    ``label`` and ``key`` are properties, so a dumped ``ReadResult`` carries
    only the address fields; the properties are recomputed here.
    """
    raw = read.get("address") or {}
    return SegmentAddress(
        doc_id=raw.get("doc_id") or doc_id,
        revision=raw.get("revision") or revision,
        seq=int(raw.get("seq", read.get("seq", 0))),
        page=raw.get("page"),
        ordinal=int(raw.get("ordinal", 0)),
        section=raw.get("section"),
    )


def _group_key(address: SegmentAddress) -> Any:
    """Grouping key: the page when paged, else the section path (never None)."""
    if address.page is not None:
        return ("page", address.page)
    return ("section", tuple(address.section or ()))


def _source_dict(
    *,
    name: str,
    path: Optional[str],
    page_number: Optional[int],
    doc_id: str,
    chunk_id: str,
    chunk_index: int,
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    return SourceDocument(
        source=name,
        filename=name,
        file_path=path,
        source_path=path,
        source_type=SOURCE_TYPE,
        page_number=page_number,
        chunk_id=chunk_id,
        parent_document_id=doc_id,
        chunk_index=chunk_index,
        metadata=metadata,
    ).to_dict()


def sources_from_read_result(
    result: Dict[str, Any],
    revision: Optional[DocumentRevision],
) -> List[Dict[str, Any]]:
    """One source per page (or per section) of the segments a read returned.

    Args:
        result: A dumped ``ReadResult`` (``read_pages`` / ``read_segments``).
        revision: The revision the segments came from, or ``None`` when the
            revision file no longer exists — sources then carry the ``doc_id``
            as file name and no path.

    Returns:
        List of ``SourceDocument`` dicts in first-read order.
    """
    reads = result.get("segments") or []
    if not reads:
        return []
    doc_id = str(result.get("doc_id") or "")
    rev_id = str(result.get("revision") or "")
    tree_name = result.get("tree_name")
    name = revision.source.name if revision is not None else doc_id
    path = revision.source.path if revision is not None else None

    groups: Dict[Any, List[SegmentAddress]] = {}
    order: List[Any] = []
    for read in reads:
        if not isinstance(read, dict):
            continue
        address = _address_of(read, doc_id, rev_id)
        key = _group_key(address)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(address)

    sources: List[Dict[str, Any]] = []
    for key in order:
        addresses = groups[key]
        first = addresses[0]
        sources.append(
            _source_dict(
                name=name,
                path=path,
                page_number=first.page,
                doc_id=doc_id,
                chunk_id=first.key,
                chunk_index=first.seq,
                metadata={
                    "tree_name": tree_name,
                    "revision": rev_id,
                    "section": first.section,
                    "label": first.label,
                    "segments": [a.seq for a in addresses],
                },
            )
        )
    return sources


def sources_from_ledger_entries(
    entries: List[Dict[str, Any]],
    revisions: Dict[Any, Optional[DocumentRevision]],
    *,
    tree_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """One source per page (or per section) of what an agentic loop read.

    Args:
        entries: Dumped ``LedgerEntry`` dicts (``doc_id``, ``revision``,
            ``seq``) — what the loop read, never its candidates.
        revisions: ``(doc_id, revision) -> DocumentRevision | None`` lookups.
        tree_name: Tree the retrieval ran on.

    Returns:
        List of ``SourceDocument`` dicts in ledger order.
    """
    groups: Dict[Any, List[SegmentAddress]] = {}
    order: List[Any] = []
    names: Dict[Any, str] = {}
    paths: Dict[Any, Optional[str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        doc_id = entry.get("doc_id")
        rev_id = entry.get("revision")
        if not doc_id or not rev_id:
            continue
        revision = revisions.get((doc_id, rev_id))
        seq = int(entry.get("seq", 0))
        segment = None
        if revision is not None and 0 <= seq < len(revision.segments):
            segment = revision.segments[seq]
        address = SegmentAddress(
            doc_id=str(doc_id),
            revision=str(rev_id),
            seq=seq,
            page=segment.page if segment is not None else None,
            ordinal=segment.ordinal if segment is not None else 0,
            section=list(segment.section) if segment is not None and segment.section else None,
        )
        key = (doc_id, rev_id, _group_key(address))
        if key not in groups:
            groups[key] = []
            order.append(key)
            names[key] = revision.source.name if revision is not None else str(doc_id)
            paths[key] = revision.source.path if revision is not None else None
        groups[key].append(address)

    sources: List[Dict[str, Any]] = []
    for key in order:
        addresses = groups[key]
        first = addresses[0]
        sources.append(
            _source_dict(
                name=names[key],
                path=paths[key],
                page_number=first.page,
                doc_id=first.doc_id,
                chunk_id=first.key,
                chunk_index=first.seq,
                metadata={
                    "tree_name": tree_name,
                    "revision": first.revision,
                    "section": first.section,
                    "label": first.label,
                    "segments": [a.seq for a in addresses],
                },
            )
        )
    return sources


def sources_from_nodes(
    nodes: List[Dict[str, Any]],
    revisions: Dict[Any, Optional[DocumentRevision]],
    *,
    tree_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """One source per node whose text ``retrieve`` returned.

    Args:
        nodes: Tree node dicts (``node_id``, ``title``, ``start_index``,
            ``end_index``, ``doc_id``, ``revision``) in answer order.
        revisions: ``(doc_id, revision) -> DocumentRevision | None`` lookups.
        tree_name: Tree the retrieval ran on.

    Returns:
        List of ``SourceDocument`` dicts, one per node, in the same order.
    """
    sources: List[Dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = node.get("node_id")
        title = node.get("title")
        doc_id = node.get("doc_id")
        rev_id = node.get("revision")
        revision = revisions.get((doc_id, rev_id)) if doc_id and rev_id else None
        name = revision.source.name if revision is not None else (title or doc_id or "unknown")
        path = revision.source.path if revision is not None else None
        start = node.get("start_index")
        sources.append(
            _source_dict(
                name=str(name),
                path=path,
                page_number=int(start) if isinstance(start, int) else None,
                doc_id=str(doc_id) if doc_id else "",
                chunk_id=f"{tree_name}/{node_id}",
                chunk_index=int(start) if isinstance(start, int) else 0,
                metadata={
                    "tree_name": tree_name,
                    "revision": rev_id,
                    "section": title,
                    "label": title,
                    "node_id": node_id,
                    "title": title,
                    "end_page": node.get("end_index"),
                },
            )
        )
    return sources
