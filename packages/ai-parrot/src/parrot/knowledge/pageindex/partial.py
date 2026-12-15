"""Canonical PageIndex coordinates and partial retrieval contracts (FEAT-1028, M1)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import math
import re
import urllib.parse
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.framing import frame_segments, frame_text
from parrot.knowledge.pageindex.read_ledger import ReadLedger
from parrot.knowledge.pageindex.segments import (
    DocumentRevision,
    ReadResult,
    Segment,
    SegmentAddress,
    SegmentRead,
    segment_pages,
    split_blocks_with_spans,
)

logger = logging.getLogger(__name__)

CANONICAL_VERSION = "pageindex-text-v2"

# Format v1 constants of the fragment index (spec §2): changing them invalidates the manifest.
WINDOW_MAX_CHARS = 1200
WINDOW_OVERLAP_CHARS = 200

# Closed public error-code set (spec §2 "Budget, continuation and errors").
ERROR_CODES = frozenset(
    {
        "invalid_selection",
        "invalid_range",
        "invalid_budget",
        "page_not_found",
        "paragraph_not_found",
        "reindex_required",
        "source_map_mismatch",
        "revision_mismatch",
        "manifest_unavailable",
        "cursor_mismatch",
        "budget_too_small",
        "structure_unavailable",
        "no_localization_signal",
    }
)

# StructuralBlock.kind values: existing segment kinds plus the v2 thematic separator.
BLOCK_KINDS = frozenset({"heading", "paragraph", "list", "table", "code", "caption", "other", "separator"})

# FragmentHit.signals allowlist (spec §2 Data Models): only these ranking signals exist.
FRAGMENT_SIGNALS = frozenset({"lexical", "semantic"})

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)\s*$")
_SEPARATOR_RE = re.compile(r"^ {0,3}(-{3,})\s*$")
_TABLE_ALIGN_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")
_DETAIL_KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")
_DETAIL_STRING_LIMIT = 128


class SourceSpan(BaseModel):
    """Equal-length canonical/segment ranges in Python code points."""

    model_config = ConfigDict(extra="forbid", strict=True)
    seq: StrictInt
    unit_start: StrictInt
    unit_end: StrictInt
    segment_start: StrictInt
    segment_end: StrictInt

    @model_validator(mode="after")
    def _check_ranges(self) -> "SourceSpan":
        """Intervals are non-negative, ordered and of equal length."""
        if self.seq < 0:
            raise ValueError("seq must be non-negative")
        if not 0 <= self.unit_start <= self.unit_end:
            raise ValueError("unit range must satisfy 0 <= unit_start <= unit_end")
        if not 0 <= self.segment_start <= self.segment_end:
            raise ValueError("segment range must satisfy 0 <= segment_start <= segment_end")
        if self.unit_end - self.unit_start != self.segment_end - self.segment_start:
            raise ValueError("unit and segment ranges must have equal length")
        return self


class StructuralBlock(BaseModel):
    """Structural boundaries and page-local prose ordinal."""

    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    start: StrictInt
    end: StrictInt
    paragraph: Optional[StrictInt] = None
    header_ranges: list[tuple[StrictInt, StrictInt]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_block(self) -> "StructuralBlock":
        """Kind is known, the range is non-empty and prose ordinals are positive."""
        if self.kind not in BLOCK_KINDS:
            raise ValueError(f"unknown block kind {self.kind!r}")
        if not 0 <= self.start < self.end:
            raise ValueError("block range must satisfy 0 <= start < end")
        if self.paragraph is not None:
            if self.paragraph < 1:
                raise ValueError("paragraph ordinal starts at 1")
            if self.kind != "paragraph":
                raise ValueError("only prose blocks carry a paragraph ordinal")
        for header_start, header_end in self.header_ranges:
            if not 0 <= header_start < header_end:
                raise ValueError("header ranges must satisfy 0 <= start < end")
        return self


class CanonicalUnit(BaseModel):
    """Exact extracted page or original unpaged section."""

    model_config = ConfigDict(extra="forbid", strict=True)
    unit_id: str
    page: Optional[StrictInt] = None
    section: Optional[list[str]] = None
    text: str
    spans: list[SourceSpan]
    blocks: list[StructuralBlock]

    @model_validator(mode="after")
    def _check_unit(self) -> "CanonicalUnit":
        """Unit identity is unique per kind and every range stays inside the text."""
        if self.page is not None:
            if self.page < 1:
                raise ValueError("physical pages start at 1")
            if self.unit_id != f"page:{self.page}":
                raise ValueError("paged units use unit_id 'page:<N>'")
            if self.section is not None:
                raise ValueError("paged units carry no section")
        else:
            if not self.unit_id.startswith("section:"):
                raise ValueError("unpaged units use unit_id 'section:<first seq>'")
            if self.section is None:
                raise ValueError("unpaged units carry their section path")
        length = len(self.text)
        for span in self.spans:
            if span.unit_end > length:
                raise ValueError("span unit range exceeds the unit text")
        for block in self.blocks:
            if block.end > length:
                raise ValueError("block range exceeds the unit text")
            for header_start, header_end in block.header_ranges:
                if header_end > length:
                    raise ValueError("header range exceeds the unit text")
        return self


class FragmentWindow(BaseModel):
    """Nonempty canonical window with versioned content/range identity."""

    model_config = ConfigDict(extra="forbid", strict=True)
    window_id: str
    unit_id: str
    start: StrictInt
    end: StrictInt

    @model_validator(mode="after")
    def _check_window(self) -> "FragmentWindow":
        """Window ranges are non-empty and ordered."""
        if not 0 <= self.start < self.end:
            raise ValueError("window range must satisfy 0 <= start < end")
        if not self.window_id:
            raise ValueError("window_id is required")
        if not self.unit_id:
            raise ValueError("unit_id is required")
        return self


class OffsetManifest(BaseModel):
    """Validated immutable coordinate and fragment-index artifact."""

    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    canonical_version: Literal["pageindex-text-v2"] = "pageindex-text-v2"
    doc_id: str
    revision: str
    manifest_id: str
    units: list[CanonicalUnit]
    windows: list[FragmentWindow]
    matrix_id: Optional[str] = None
    embedding_model: Optional[str] = None
    embedding_dimension: Optional[StrictInt] = None

    @model_validator(mode="after")
    def _check_manifest(self) -> "OffsetManifest":
        """Unit ids are unique and every window references an existing unit."""
        unit_ids = [unit.unit_id for unit in self.units]
        if len(set(unit_ids)) != len(unit_ids):
            raise ValueError("unit_id values must be unique")
        known = set(unit_ids)
        for window in self.windows:
            if window.unit_id not in known:
                raise ValueError(f"window references unknown unit {window.unit_id!r}")
        if self.embedding_dimension is not None and self.embedding_dimension < 1:
            raise ValueError("embedding_dimension must be positive")
        return self


class PartialSearchError(ValueError):
    """Closed public error code and serializable, non-sensitive details."""

    def __init__(self, code: str, details: dict[str, Any]) -> None:
        """Reject unknown codes; keep only IDs and limits in details (never paths or source text)."""
        if code not in ERROR_CODES:
            raise ValueError(f"unknown partial-search error code {code!r}")
        if not isinstance(details, dict):
            raise ValueError("details must be a dict")
        self.code = code
        self.details = {key: self._sanitize(key, value) for key, value in details.items()}
        super().__init__(f"{code}: {json.dumps(self.details, ensure_ascii=False, sort_keys=True)}")

    @staticmethod
    def _sanitize(key: str, value: Any) -> Any:
        """Coerce one detail entry to a bounded JSON-serializable ID/limit value."""
        if not isinstance(key, str) or not _DETAIL_KEY_RE.fullmatch(key):
            raise ValueError(f"invalid detail key {key!r}")
        if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            return value[:_DETAIL_STRING_LIMIT]
        if isinstance(value, (list, tuple)):
            return [PartialSearchError._sanitize(key, item) for item in value[:16]]
        if isinstance(value, dict):
            return {str(k): PartialSearchError._sanitize(str(k), v) for k, v in list(value.items())[:16]}
        return str(value)[:_DETAIL_STRING_LIMIT]


def _canonical_json(payload: Any) -> str:
    """Deterministic JSON serialization used by every v2 hash."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_revision_id(segments: Sequence[Segment], units: Sequence[CanonicalUnit]) -> str:
    """Hash versioned content and layout, excluding timestamps and scan flags."""
    payload = {
        "canonical_version": CANONICAL_VERSION,
        "segments": [
            {
                "seq": segment.seq,
                "kind": segment.kind,
                "page": segment.page,
                "ordinal": segment.ordinal,
                "section": segment.section,
                "level": segment.level,
                "text": segment.text,
            }
            for segment in segments
        ],
        "units": [
            {
                "unit_id": unit.unit_id,
                "page": unit.page,
                "section": unit.section,
                "text": unit.text,
                "spans": [span.model_dump() for span in unit.spans],
                "blocks": [block.model_dump() for block in unit.blocks],
            }
            for unit in units
        ],
        "layout": [
            {
                "unit_id": unit.unit_id,
                "text_length": len(unit.text),
                "block_count": len(unit.blocks),
                "span_count": len(unit.spans),
                "block_kinds": [block.kind for block in unit.blocks],
                "block_ranges": [[block.start, block.end] for block in unit.blocks],
                "span_ranges": [[span.unit_start, span.unit_end] for span in unit.spans],
            }
            for unit in units
        ],
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:16]


def _manifest_id(
    doc_id: str,
    revision: str,
    units: Sequence[CanonicalUnit],
    windows: Sequence[FragmentWindow],
    matrix_id: Optional[str],
    embedding_model: Optional[str],
    embedding_dimension: Optional[int],
) -> str:
    """Full SHA-256 over content/version/model/windows/maps, excluding the manifest_id field itself."""
    payload = {
        "schema_version": 1,
        "canonical_version": CANONICAL_VERSION,
        "doc_id": doc_id,
        "revision": revision,
        "units": [
            {
                "unit_id": unit.unit_id,
                "page": unit.page,
                "section": unit.section,
                "text": unit.text,
                "spans": [span.model_dump() for span in unit.spans],
                "blocks": [block.model_dump() for block in unit.blocks],
            }
            for unit in units
        ],
        "windows": [window.model_dump() for window in windows],
        "matrix_id": matrix_id,
        "embedding_model": embedding_model,
        "embedding_dimension": embedding_dimension,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _window_id(unit_id: str, start: int, end: int, text: str) -> str:
    """Versioned identity of one window: hash of its content, range and canonical version."""
    payload = {
        "canonical_version": CANONICAL_VERSION,
        "unit_id": unit_id,
        "start": start,
        "end": end,
        "text": text,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:16]


def _build_windows(unit: CanonicalUnit) -> list[FragmentWindow]:
    """Windows of at most 1200 chars per structural block, 200 overlap on long blocks, tail covered."""
    windows: list[FragmentWindow] = []
    for block in unit.blocks:
        block_len = block.end - block.start
        if block_len <= WINDOW_MAX_CHARS:
            ranges = [(block.start, block.end)]
        else:
            ranges = []
            step = WINDOW_MAX_CHARS - WINDOW_OVERLAP_CHARS
            cursor = block.start
            while cursor < block.end:
                ranges.append((cursor, min(cursor + WINDOW_MAX_CHARS, block.end)))
                cursor += step
        for start, end in ranges:
            text = unit.text[start:end]
            windows.append(
                FragmentWindow(
                    window_id=_window_id(unit.unit_id, start, end, text),
                    unit_id=unit.unit_id,
                    start=start,
                    end=end,
                )
            )
    return windows


def _fence_marker(line: str) -> Optional[tuple[str, int]]:
    """``(char, run length)`` when ``line`` opens/closes a fenced code block."""
    match = _FENCE_RE.match(line)
    if not match:
        return None
    run = match.group(1)
    return run[0], len(run)


def _is_table_block(text: str) -> bool:
    """A table is a header row followed by a valid alignment row (spec §2)."""
    lines = text.split("\n")
    if len(lines) < 2:
        return False
    if not lines[0].lstrip().startswith("|"):
        return False
    return _TABLE_ALIGN_RE.match(lines[1]) is not None


def _structural_blocks(text: str) -> list[StructuralBlock]:
    """Structural boundaries of one unit from a single offset-tracking traversal.

    Prose ordinals start at 1 per unit and count only paragraph blocks; ``---``
    is a separator only outside frontmatter, fences, Setext underlines and
    tables; recognized tables keep their header row ranges.
    """
    lines = text.split("\n")
    starts: list[int] = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1

    blocks: list[StructuralBlock] = []
    paragraph_no = 0
    in_fence: Optional[tuple[str, int]] = None
    in_table = False
    frontmatter_done = text.startswith("---\n") or text.startswith("---\r\n")
    previous_nonempty: Optional[str] = None

    def emit(kind: str, start: int, end: int, header_ranges: Optional[list[tuple[int, int]]] = None) -> None:
        nonlocal paragraph_no
        if end <= start:
            return
        ordinal: Optional[int] = None
        if kind == "paragraph":
            paragraph_no += 1
            ordinal = paragraph_no
        blocks.append(
            StructuralBlock(kind=kind, start=start, end=end, paragraph=ordinal, header_ranges=header_ranges or [])
        )

    for index, line in enumerate(lines):
        line_start = starts[index]
        line_end = line_start + len(line)
        marker = _fence_marker(line)
        if in_fence is not None:
            if marker is not None and marker[0] == in_fence[0] and marker[1] >= in_fence[1]:
                in_fence = None
            previous_nonempty = line if line.strip() else previous_nonempty
            continue
        if marker is not None:
            in_fence = marker
            previous_nonempty = line
            continue
        if line.lstrip().startswith("|"):
            in_table = True
            previous_nonempty = line
            continue
        if in_table:
            in_table = False
        separator = _SEPARATOR_RE.match(line)
        if separator is not None:
            if not frontmatter_done:
                frontmatter_done = True
                previous_nonempty = line
                continue
            if previous_nonempty is not None and _SETEXT_RE.match(line) is not None:
                # Setext underline of the previous line, not a thematic separator.
                previous_nonempty = line
                continue
            emit("separator", line_start, line_end)
            previous_nonempty = line
            continue
        if line.strip():
            emit("paragraph", line_start, line_end)
            previous_nonempty = line
    return blocks


def _table_header_ranges(text: str, blocks: Sequence[StructuralBlock]) -> list[StructuralBlock]:
    """Attach header-row ranges to recognized table blocks (header + alignment rows)."""
    out: list[StructuralBlock] = []
    for block in blocks:
        if block.kind != "table":
            out.append(block)
            continue
        block_text = text[block.start : block.end]
        lines = block_text.split("\n")
        if len(lines) < 2 or _TABLE_ALIGN_RE.match(lines[1]) is None:
            out.append(block)
            continue
        header_end = block.start + len(lines[0])
        align_end = header_end + 1 + len(lines[1])
        out.append(
            StructuralBlock(
                kind=block.kind,
                start=block.start,
                end=block.end,
                paragraph=block.paragraph,
                header_ranges=[(block.start, header_end), (header_end + 1, align_end)],
            )
        )
    return out


def _unit_from_text(
    unit_id: str,
    text: str,
    *,
    page: Optional[int],
    section: Optional[list[str]],
    segments: Sequence[Segment],
) -> CanonicalUnit:
    """Build one canonical unit from original text and its segments' span pieces.

    Every span comes from the offset-tracking traversal of ``split_blocks_with_spans``;
    slices are verified verbatim, never located with ``str.find``.
    """
    spans: list[SourceSpan] = []
    blocks: list[StructuralBlock] = []
    paragraph_no = 0
    traversed = split_blocks_with_spans(text)
    if len(traversed) != len(segments):
        raise PartialSearchError(
            "source_map_mismatch",
            {"unit_id": unit_id, "seq": segments[0].seq if segments else 0, "limit": len(text)},
        )
    for segment, (block_kind, block_text, _level, pieces) in zip(segments, traversed):
        # ``pieces`` are already expressed in unit (original text) coordinates.
        if block_text != segment.text:
            raise PartialSearchError(
                "source_map_mismatch",
                {"unit_id": unit_id, "seq": segment.seq, "limit": len(segment.text)},
            )
        if block_kind == "table" and not _is_table_block(block_text):
            block_kind = "other"
        if block_kind == "paragraph" and "\n" not in block_text.strip() and _SEPARATOR_RE.match(block_text):
            # A thematic separator is structure, never a prose paragraph (it takes no ordinal).
            block_kind = "separator"
        ordinal: Optional[int] = None
        if block_kind == "paragraph":
            paragraph_no += 1
            ordinal = paragraph_no
        header_ranges: list[tuple[int, int]] = []
        if block_kind == "table":
            lines = block_text.split("\n")
            if len(lines) >= 2 and _TABLE_ALIGN_RE.match(lines[1]) is not None:
                header_end = len(lines[0])
                align_end = header_end + 1 + len(lines[1])
                header_ranges = [(0, header_end), (header_end + 1, align_end)]
        blocks.append(
            StructuralBlock(
                kind=block_kind,
                start=min(piece[0] for piece in pieces),
                end=max(piece[1] for piece in pieces),
                paragraph=ordinal,
                header_ranges=header_ranges,
            )
        )
        for unit_start, unit_end, block_piece_start, block_piece_end in pieces:
            if segment.text[block_piece_start:block_piece_end] != text[unit_start:unit_end]:
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"unit_id": unit_id, "seq": segment.seq, "limit": len(text)},
                )
            spans.append(
                SourceSpan(
                    seq=segment.seq,
                    unit_start=unit_start,
                    unit_end=unit_end,
                    segment_start=block_piece_start,
                    segment_end=block_piece_end,
                )
            )
    return CanonicalUnit(
        unit_id=unit_id,
        page=page,
        section=section,
        text=text,
        spans=spans,
        blocks=blocks,
    )


def _units_from_revision(revision: DocumentRevision) -> list[CanonicalUnit]:
    """Group segments by page/section and build canonical units from original text.

    Pages with no segments are preserved as empty units; sections are keyed by
    their first segment's seq.
    """
    pages: dict[int, list[Segment]] = {}
    sections: dict[tuple[str, ...], list[Segment]] = {}
    for segment in revision.segments:
        if segment.page is not None:
            pages.setdefault(segment.page, []).append(segment)
        else:
            key = tuple(segment.section or [])
            sections.setdefault(key, []).append(segment)
    units: list[CanonicalUnit] = []
    for page_no in sorted(pages):
        segments = pages[page_no]
        text = "\n\n".join(segment.text for segment in segments)
        units.append(
            _unit_from_text(
                f"page:{page_no}",
                text,
                page=page_no,
                section=None,
                segments=segments,
            )
        )
    # Preserve empty pages that have no segments.
    if pages:
        max_page = max(pages)
        for page_no in range(1, max_page + 1):
            if page_no not in pages:
                units.append(
                    CanonicalUnit(
                        unit_id=f"page:{page_no}",
                        page=page_no,
                        section=None,
                        text="",
                        spans=[],
                        blocks=[],
                    )
                )
    # Sort units by page number, then by section first seq.
    units.sort(key=lambda u: (u.page if u.page is not None else 10**9, u.unit_id))
    # If only one page is present, do not synthesize empty pages before it.
    if len(pages) == 1 and not sections:
        only_page = next(iter(pages))
        units = [u for u in units if u.page == only_page]
    for section_path in sorted(sections):
        segments = sections[section_path]
        text = "\n\n".join(segment.text for segment in segments)
        first_seq = min(segment.seq for segment in segments)
        units.append(
            _unit_from_text(
                f"section:{first_seq}",
                text,
                page=None,
                section=list(section_path),
                segments=segments,
            )
        )
    return units


def _units_from_pages(pages: list[tuple[int, str]]) -> list[CanonicalUnit]:
    """Build canonical units directly from raw page texts, preserving layout.

    This is the preferred entry point for v2 identity: it keeps the original
    page text (including blank lines and CRLF) instead of reconstructing it
    from segments.
    """
    units: list[CanonicalUnit] = []
    for page_no, text in pages:
        segments = segment_pages([(page_no, text)])
        units.append(
            _unit_from_text(
                f"page:{page_no}",
                text,
                page=page_no,
                section=None,
                segments=segments,
            )
        )
    # Preserve empty pages.
    page_numbers = {page_no for page_no, _ in pages}
    if page_numbers:
        max_page = max(page_numbers)
        for page_no in range(1, max_page + 1):
            if page_no not in page_numbers:
                units.append(
                    CanonicalUnit(
                        unit_id=f"page:{page_no}",
                        page=page_no,
                        section=None,
                        text="",
                        spans=[],
                        blocks=[],
                    )
                )
    units.sort(key=lambda u: u.page if u.page is not None else 10**9)
    return units


def build_offset_manifest(revision: DocumentRevision, units: list[CanonicalUnit]) -> OffsetManifest:
    """Validate complete provenance and build deterministic windows/manifest."""
    if not units:
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": revision.doc_id, "revision": revision.revision, "limit": 0},
        )

    def mismatch(**extra: Any) -> PartialSearchError:
        return PartialSearchError(
            "source_map_mismatch", {"doc_id": revision.doc_id, "revision": revision.revision, **extra}
        )

    segments_by_seq = {segment.seq: segment for segment in revision.segments}
    # Every segment belongs to exactly one unit (several spans of one segment are fine).
    owner: dict[int, str] = {}
    for unit in units:
        for seq in {span.seq for span in unit.spans}:
            if seq in owner:
                raise mismatch(limit=seq)
            owner[seq] = unit.unit_id
    if set(owner) != set(segments_by_seq):
        raise mismatch(limit=len(segments_by_seq))
    # Every span is a verbatim slice of its unit text and its segment; spans of a segment tile it.
    for unit in units:
        if not unit.spans:
            if unit.text != "":
                raise mismatch(unit_id=unit.unit_id)
            continue
        by_seq: dict[int, list[SourceSpan]] = {}
        for span in unit.spans:
            segment = segments_by_seq[span.seq]
            if not (0 <= span.unit_start <= span.unit_end <= len(unit.text)) or not (
                0 <= span.segment_start <= span.segment_end <= len(segment.text)
            ):
                raise mismatch(unit_id=unit.unit_id)
            if unit.text[span.unit_start : span.unit_end] != segment.text[span.segment_start : span.segment_end]:
                raise mismatch(unit_id=unit.unit_id)
            by_seq.setdefault(span.seq, []).append(span)
        for seq, seg_spans in by_seq.items():
            seg_spans.sort(key=lambda item: item.segment_start)
            segment_text = segments_by_seq[seq].text
            if seg_spans[0].segment_start != 0 or seg_spans[-1].segment_end != len(segment_text):
                raise mismatch(unit_id=unit.unit_id)
            for prev, cur in zip(seg_spans, seg_spans[1:]):
                # Per-line pieces: only the line terminator sits between them, and it is a
                # single "\n" in the segment text ("\n" or "\r\n" in the original unit text).
                if segment_text[prev.segment_end : cur.segment_start] != "\n" or unit.text[
                    prev.unit_end : cur.unit_start
                ] not in ("\n", "\r\n"):
                    raise mismatch(unit_id=unit.unit_id)
        ordered = sorted(unit.spans, key=lambda item: item.unit_start)
        for prev, cur in zip(ordered, ordered[1:]):
            if cur.unit_start < prev.unit_end:
                raise mismatch(unit_id=unit.unit_id)
    windows: list[FragmentWindow] = []
    for unit in units:
        windows.extend(_build_windows(unit))
    manifest_id = _manifest_id(
        revision.doc_id,
        revision.revision,
        units,
        windows,
        None,
        None,
        None,
    )
    return OffsetManifest(
        doc_id=revision.doc_id,
        revision=revision.revision,
        manifest_id=manifest_id,
        units=units,
        windows=windows,
    )


class ExtractSelection(BaseModel):
    """Exactly one page/segment selector and an optional strict half-open slice.

    ``page`` and ``seq`` are mutually exclusive; ``paragraph`` requires ``page``;
    ``start``/``end`` are supplied together or not at all. Bounds against the
    resolved unit length (``0 <= start <= end <= length``) are validated during
    extraction, not here.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    page: Optional[StrictInt] = None
    paragraph: Optional[StrictInt] = None
    seq: Optional[StrictInt] = None
    start: Optional[StrictInt] = None
    end: Optional[StrictInt] = None

    @model_validator(mode="after")
    def _check_selection(self) -> "ExtractSelection":
        """Selector combination and slice-shape rules (AC-1)."""
        if self.page is not None and self.seq is not None:
            raise ValueError("page and seq are mutually exclusive")
        if self.page is None and self.seq is None:
            raise ValueError("exactly one of page or seq is required")
        if self.paragraph is not None and self.page is None:
            raise ValueError("paragraph requires page")
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end must be provided together")
        if self.page is not None and self.page < 1:
            raise ValueError("physical pages start at 1")
        if self.paragraph is not None and self.paragraph < 1:
            raise ValueError("paragraph ordinals start at 1")
        if self.seq is not None and self.seq < 0:
            raise ValueError("seq must be non-negative")
        if self.start is not None:
            if self.start < 0:
                raise ValueError("start must be non-negative")
            if self.start > self.end:
                raise ValueError("start must not exceed end")
        return self


class PartialOptions(BaseModel):
    """Positive rendered-character and fragment budgets, with API server ceilings.

    Defaults are the spec §2 initial API values; the ceiling check against the
    server ``read_max_chars`` happens at the API boundary, not in this model.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: StrictInt = 12000
    max_passage_chars: StrictInt = 4000
    max_fragments: StrictInt = 3

    @model_validator(mode="after")
    def _check_budgets(self) -> "PartialOptions":
        """Every budget is a positive strict integer (AC-2)."""
        if self.max_chars < 1:
            raise ValueError("max_chars must be positive")
        if self.max_passage_chars < 1:
            raise ValueError("max_passage_chars must be positive")
        if self.max_fragments < 1:
            raise ValueError("max_fragments must be positive")
        return self


class FragmentHit(BaseModel):
    """Finite ranking signal bound to a manifest window.

    ``score`` must be finite (NaN/inf are not evidence) and ``signals`` only
    contains the known ranking signals ``lexical`` and ``semantic``.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    doc_id: str
    manifest_id: str
    window_id: str
    score: float
    signals: list[str]

    @model_validator(mode="after")
    def _check_hit(self) -> "FragmentHit":
        """Score is finite and every signal is in the closed allowlist (AC-3)."""
        if not math.isfinite(self.score):
            raise ValueError("score must be finite")
        unknown = [signal for signal in self.signals if signal not in FRAGMENT_SIGNALS]
        if unknown:
            raise ValueError(f"unknown ranking signals: {unknown!r}")
        return self


class Excerpt(BaseModel):
    """Verbatim source range and only the delivered reads/citations.

    ``text`` is exactly the canonical source slice ``[start:end]``; presentation
    (``…`` joins, repeated headers) and framing never appear here. ``citation_urls``
    is aligned with ``citations``: same length, same order, ``None`` when the
    document root has no valid HTTP(S) source URL. ``Citation`` has no ``url``
    field; the URL projection lives only in this parallel list.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    text: str
    unit_id: str
    start: StrictInt
    end: StrictInt
    page: Optional[StrictInt] = None
    paragraph: Optional[StrictInt] = None
    role: Literal["evidence", "table_header"]
    reads: list[SegmentRead]
    citations: list[Citation]
    citation_urls: list[Optional[str]]

    @model_validator(mode="after")
    def _check_excerpt(self) -> "Excerpt":
        """Range shape and citation/URL alignment (AC-3)."""
        if not 0 <= self.start <= self.end:
            raise ValueError("excerpt range must satisfy 0 <= start <= end")
        if len(self.citation_urls) != len(self.citations):
            raise ValueError("citation_urls must align with citations in length and order")
        return self


class PartialResult(BaseModel):
    """Snapshot-bound extraction with observable presentation costs and progress.

    ``text`` joins the verbatim excerpts with ``…`` (presentation only, never a
    source span); ``rendered_text`` adds citations and labels; ``framed`` is the
    safe representation. Counters: ``source_chars`` counts delivered evidence
    characters (with repetitions), ``rendered_chars`` measures presentation
    (``len(rendered_text)``), ``payload_chars`` measures the compact JSON
    serialization (``ensure_ascii=False``) excluding the counter field itself.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    tree_name: str
    doc_id: str
    revision: str
    manifest_id: str
    generation: StrictInt
    canonical_version: str
    unit_length: Optional[StrictInt] = None
    paragraph_count: Optional[StrictInt] = None
    excerpts: list[Excerpt]
    text: str
    rendered_text: str
    framed: str
    truncated: bool
    next_cursor: Optional[str] = None
    source_chars: StrictInt
    rendered_chars: StrictInt
    payload_chars: StrictInt
    diagnostics: list[str]

    @model_validator(mode="after")
    def _check_result(self) -> "PartialResult":
        """Optional lengths and counters are non-negative (AC-2)."""
        if self.unit_length is not None and self.unit_length < 0:
            raise ValueError("unit_length must be non-negative")
        if self.paragraph_count is not None and self.paragraph_count < 0:
            raise ValueError("paragraph_count must be non-negative")
        if self.source_chars < 0:
            raise ValueError("source_chars must be non-negative")
        if self.rendered_chars < 0:
            raise ValueError("rendered_chars must be non-negative")
        if self.payload_chars < 0:
            raise ValueError("payload_chars must be non-negative")
        return self


_CURSOR_PREFIX = "ps1:"
_CURSOR_MAX_BYTES = 8192
_CURSOR_VERSION = 1
_CURSOR_B64_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_CURSOR_KEYS = frozenset({"v", "kind", "tree", "gen", "doc", "rev", "man", "sel", "cfg", "items", "pos", "budget"})


def _is_strict_int(value: Any) -> bool:
    """Return True only for plain ``int`` instances, excluding ``bool``."""
    return isinstance(value, int) and not isinstance(value, bool)


def _digest(payload: Any) -> str:
    """Full SHA-256 hex digest of a deterministically serialized JSON payload."""
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _build_selection(
    *,
    page: Any = None,
    paragraph: Any = None,
    seq: Any = None,
    start: Any = None,
    end: Any = None,
) -> ExtractSelection:
    """Validate raw selector arguments strictly and raise ``PartialSearchError`` on mismatch."""
    for field_name, raw_val in (("page", page), ("paragraph", paragraph), ("seq", seq)):
        if raw_val is not None and not _is_strict_int(raw_val):
            raise PartialSearchError("invalid_selection", {"field": field_name})
    for field_name, raw_val in (("start", start), ("end", end)):
        if raw_val is not None and not _is_strict_int(raw_val):
            raise PartialSearchError("invalid_range", {"field": field_name})
    if page is not None and seq is not None:
        raise PartialSearchError("invalid_selection", {"page": page, "seq": seq})
    if page is None and seq is None:
        raise PartialSearchError("invalid_selection", {"reason": "missing_selector"})
    if paragraph is not None and page is None:
        raise PartialSearchError("invalid_selection", {"paragraph": paragraph})
    if page is not None and page < 1:
        raise PartialSearchError("invalid_selection", {"page": page, "min_page": 1})
    if paragraph is not None and paragraph < 1:
        raise PartialSearchError("invalid_selection", {"paragraph": paragraph, "min_paragraph": 1})
    if seq is not None and seq < 0:
        raise PartialSearchError("invalid_selection", {"seq": seq, "min_seq": 0})
    if (start is None) != (end is None):
        raise PartialSearchError("invalid_range", {"reason": "unpaired_bounds"})
    if start is not None:
        if start < 0 or end < 0 or start > end:
            raise PartialSearchError("invalid_range", {"start": start, "end": end})
    return ExtractSelection(page=page, paragraph=paragraph, seq=seq, start=start, end=end)


def _validate_selection(selection: ExtractSelection) -> None:
    """Re-validate an ``ExtractSelection`` instance against coercion or constructed bypasses."""
    if not isinstance(selection, ExtractSelection):
        raise PartialSearchError("invalid_selection", {"reason": "invalid_type"})
    _build_selection(
        page=selection.page,
        paragraph=selection.paragraph,
        seq=selection.seq,
        start=selection.start,
        end=selection.end,
    )


def _build_options(
    *,
    max_chars: Any = 12000,
    max_passage_chars: Any = 4000,
    max_fragments: Any = 3,
    server_limit: Optional[int] = None,
    check_passage_limit: bool = True,
) -> PartialOptions:
    """Validate raw budget parameters strictly against positive bounds and optional server ceiling."""
    if server_limit is not None and (not _is_strict_int(server_limit) or server_limit < 1):
        raise PartialSearchError("invalid_budget", {"reason": "invalid_server_limit"})
    for field_name, raw_val in (
        ("max_chars", max_chars),
        ("max_passage_chars", max_passage_chars),
        ("max_fragments", max_fragments),
    ):
        if not _is_strict_int(raw_val) or raw_val < 1:
            details: dict[str, Any] = {"field": field_name, "min": 1}
            if server_limit is not None and field_name in ("max_chars", "max_passage_chars"):
                details["server_limit"] = server_limit
            raise PartialSearchError("invalid_budget", details)
    if server_limit is not None:
        if max_chars > server_limit:
            raise PartialSearchError(
                "invalid_budget",
                {"field": "max_chars", "max_chars": max_chars, "server_limit": server_limit},
            )
        if check_passage_limit and max_passage_chars > server_limit:
            raise PartialSearchError(
                "invalid_budget",
                {"field": "max_passage_chars", "max_passage_chars": max_passage_chars, "server_limit": server_limit},
            )
    return PartialOptions(
        max_chars=max_chars,
        max_passage_chars=max_passage_chars,
        max_fragments=max_fragments,
    )


def _validate_options(
    options: PartialOptions,
    *,
    server_limit: Optional[int] = None,
    check_passage_limit: bool = True,
) -> None:
    """Re-validate a ``PartialOptions`` instance against strict integer and server-ceiling rules."""
    if not isinstance(options, PartialOptions):
        raise PartialSearchError("invalid_budget", {"reason": "invalid_type"})
    _build_options(
        max_chars=options.max_chars,
        max_passage_chars=options.max_passage_chars,
        max_fragments=options.max_fragments,
        server_limit=server_limit,
        check_passage_limit=check_passage_limit,
    )


def _validate_manifest_and_revision(
    manifest: OffsetManifest,
    revision: DocumentRevision,
) -> dict[int, Segment]:
    """Verify manifest/revision identity alignment and manifest SHA-256 integrity."""
    if not isinstance(manifest, OffsetManifest) or not isinstance(revision, DocumentRevision):
        raise PartialSearchError("source_map_mismatch", {"reason": "invalid_artifact_type"})
    if manifest.doc_id != revision.doc_id or manifest.revision != revision.revision:
        raise PartialSearchError(
            "revision_mismatch",
            {
                "doc_id": manifest.doc_id,
                "revision": manifest.revision,
                "expected_doc_id": revision.doc_id,
                "expected_revision": revision.revision,
            },
        )
    expected_manifest_id = _manifest_id(
        manifest.doc_id,
        manifest.revision,
        manifest.units,
        manifest.windows,
        manifest.matrix_id,
        manifest.embedding_model,
        manifest.embedding_dimension,
    )
    if manifest.manifest_id != expected_manifest_id:
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": manifest.doc_id, "revision": manifest.revision, "manifest_id": manifest.manifest_id},
        )
    segments_by_seq: dict[int, Segment] = {}
    for segment in revision.segments:
        if segment.seq in segments_by_seq:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "seq": segment.seq},
            )
        segments_by_seq[segment.seq] = segment
    return segments_by_seq


def _format_citation_url(source_url: Optional[str], page: Optional[int]) -> Optional[str]:
    """Return a credential-free HTTP(S) URL with ``#page=N`` fragment, or ``None``."""
    if not source_url or not isinstance(source_url, str):
        return None
    raw = source_url.strip()
    if not raw or any(ord(ch) < 32 or ch.isspace() for ch in raw):
        return None
    parsed = urllib.parse.urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return None
    if not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None
    fragment = f"page={page}" if page is not None else parsed.fragment
    return urllib.parse.urlunsplit((scheme, parsed.netloc, parsed.path, parsed.query, fragment))


def _paragraph_for_unit_range(unit: CanonicalUnit, start: int, end: int) -> Optional[int]:
    """Return the v2 prose paragraph ordinal when ``[start, end)`` stays inside one prose block."""
    for block in unit.blocks:
        if block.kind == "paragraph" and block.paragraph is not None:
            if block.start <= start and end <= block.end:
                return block.paragraph
    return None


def _citation_label(unit: CanonicalUnit, segment: Segment, paragraph: Optional[int]) -> str:
    """Build a human citation label using v2 prose ``paragraph`` when available."""
    if paragraph is not None:
        unit_part = f"¶{paragraph}"
    else:
        unit_part = f"{segment.kind} #{segment.ordinal + 1}"
    if unit.page is not None:
        return f"p. {unit.page} {unit_part}"
    if unit.section:
        return f"{' > '.join(unit.section)} {unit_part}"
    return unit_part


def _is_allowed_unmapped_gap(unit: CanonicalUnit, gap_start: int, gap_end: int) -> bool:
    """Unmapped canonical text may only be whitespace or known structural separators (spec §2)."""
    if gap_end <= gap_start:
        return True
    gap_text = unit.text[gap_start:gap_end]
    if not gap_text.strip():
        return True
    for block in unit.blocks:
        if block.kind == "separator" and block.start <= gap_start and gap_end <= block.end:
            return True
    return all(not line.strip() or _SEPARATOR_RE.match(line) is not None for line in gap_text.splitlines())


def _reads_for_unit_range(
    unit: CanonicalUnit,
    u_start: int,
    u_end: int,
    revision: DocumentRevision,
    segments_by_seq: dict[int, Segment],
) -> list[tuple[SegmentRead, int, int]]:
    """Map canonical ``[u_start, u_end)`` to delivered ``SegmentRead``s and their unit bounds.

    Each span piece is verified verbatim against ``revision.segments``; unmapped
    regions must be whitespace or known separators. Consecutive pieces of the
    same segment separated only by an internal newline (LF or CRLF) merge into
    one contiguous ``SegmentRead``.
    """
    if u_end <= u_start:
        return []
    ordered_spans = sorted(unit.spans, key=lambda s: (s.unit_start, s.unit_end))
    overlaps: list[tuple[int, int, int, int, int]] = []
    cursor = u_start
    for span in ordered_spans:
        if span.unit_end <= u_start:
            continue
        if span.unit_start >= u_end:
            break
        segment = segments_by_seq.get(span.seq)
        if segment is None or span.segment_end > len(segment.text):
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": span.seq},
            )
        if unit.text[span.unit_start : span.unit_end] != segment.text[span.segment_start : span.segment_end]:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": span.seq},
            )
        ov_u_start = max(u_start, span.unit_start)
        ov_u_end = min(u_end, span.unit_end)
        if ov_u_start > cursor and not _is_allowed_unmapped_gap(unit, cursor, ov_u_start):
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
            )
        if ov_u_start < ov_u_end:
            delta_start = ov_u_start - span.unit_start
            delta_end = ov_u_end - span.unit_start
            seg_start = span.segment_start + delta_start
            seg_end = span.segment_start + delta_end
            overlaps.append((span.seq, seg_start, seg_end, ov_u_start, ov_u_end))
        cursor = max(cursor, ov_u_end)
    if cursor < u_end and not _is_allowed_unmapped_gap(unit, cursor, u_end):
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
        )
    merged: list[tuple[int, int, int, int, int]] = []
    for item in overlaps:
        seq, seg_start, seg_end, ov_u_start, ov_u_end = item
        if merged and merged[-1][0] == seq:
            p_seq, p_seg_start, p_seg_end, p_u_start, p_u_end = merged[-1]
            segment = segments_by_seq[seq]
            seg_gap = segment.text[p_seg_end:seg_start]
            unit_gap = unit.text[p_u_end:ov_u_start]
            if p_seg_end <= seg_start and not seg_gap.strip() and unit_gap.replace("\r\n", "\n") == seg_gap:
                merged[-1] = (p_seq, p_seg_start, seg_end, p_u_start, ov_u_end)
                continue
        merged.append(item)
    reads: list[tuple[SegmentRead, int, int]] = []
    for seq, seg_start, seg_end, ov_u_start, ov_u_end in merged:
        segment = segments_by_seq[seq]
        address = SegmentAddress(
            doc_id=revision.doc_id,
            revision=revision.revision,
            seq=segment.seq,
            page=unit.page if unit.page is not None else segment.page,
            ordinal=segment.ordinal,
            section=unit.section if unit.section is not None else segment.section,
        )
        reads.append(
            (
                SegmentRead(
                    address=address,
                    seq=segment.seq,
                    kind=segment.kind,
                    text=segment.text[seg_start:seg_end],
                    start=seg_start,
                    end=seg_end,
                    truncated=(seg_start > 0 or seg_end < len(segment.text)),
                    flags=list(segment.flags),
                ),
                ov_u_start,
                ov_u_end,
            )
        )
    return reads


def _validate_and_map_segment_range(
    unit: CanonicalUnit,
    segment: Segment,
    seg_start: int,
    seg_end: int,
    revision: DocumentRevision,
) -> tuple[list[tuple[SegmentRead, int, int]], int, int]:
    """Validate ``segment`` spans in ``unit`` and map ``[seg_start, seg_end)`` to read/unit coordinates."""
    seg_spans = sorted((span for span in unit.spans if span.seq == segment.seq), key=lambda s: s.segment_start)
    if not seg_spans:
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": segment.seq},
        )
    prev_end = 0
    prev_u_end: Optional[int] = None
    for span in seg_spans:
        if span.segment_end > len(segment.text) or span.segment_start < prev_end:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": segment.seq},
            )
        if unit.text[span.unit_start : span.unit_end] != segment.text[span.segment_start : span.segment_end]:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": segment.seq},
            )
        if span.segment_start > prev_end:
            seg_gap = segment.text[prev_end : span.segment_start]
            if seg_gap.strip() or (
                prev_u_end is not None and unit.text[prev_u_end : span.unit_start].replace("\r\n", "\n") != seg_gap
            ):
                raise PartialSearchError(
                    "source_map_mismatch",
                    {
                        "doc_id": revision.doc_id,
                        "revision": revision.revision,
                        "unit_id": unit.unit_id,
                        "seq": segment.seq,
                    },
                )
        prev_end = span.segment_end
        prev_u_end = span.unit_end
    if prev_end < len(segment.text) and segment.text[prev_end:].strip():
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id, "seq": segment.seq},
        )
    if seg_end <= seg_start:
        return [], seg_spans[0].unit_start, seg_spans[0].unit_start

    def _seg_offset_to_unit(offset: int) -> int:
        prev_span: Optional[SourceSpan] = None
        for span in seg_spans:
            if span.segment_start <= offset <= span.segment_end:
                return span.unit_start + (offset - span.segment_start)
            if offset < span.segment_start:
                if prev_span is None:
                    return span.unit_start
                return min(span.unit_start, prev_span.unit_end + (offset - prev_span.segment_end))
            prev_span = span
        return seg_spans[-1].unit_end

    unit_start = _seg_offset_to_unit(seg_start)
    unit_end = _seg_offset_to_unit(seg_end)
    if unit_end < unit_start:
        unit_end = unit_start
    address = SegmentAddress(
        doc_id=revision.doc_id,
        revision=revision.revision,
        seq=segment.seq,
        page=unit.page if unit.page is not None else segment.page,
        ordinal=segment.ordinal,
        section=unit.section if unit.section is not None else segment.section,
    )
    read = SegmentRead(
        address=address,
        seq=segment.seq,
        kind=segment.kind,
        text=segment.text[seg_start:seg_end],
        start=seg_start,
        end=seg_end,
        truncated=(seg_start > 0 or seg_end < len(segment.text)),
        flags=list(segment.flags),
    )
    return [(read, unit_start, unit_end)], unit_start, unit_end


def _render_excerpt_presentation(
    excerpt: Excerpt,
    *,
    source_url: Optional[str] = None,
) -> tuple[Excerpt, str]:
    """Attach aligned ``citation_urls`` (if changed) and render one excerpt's presentation text."""
    urls = [_format_citation_url(source_url, citation.page) for citation in excerpt.citations]
    updated = excerpt if urls == excerpt.citation_urls else excerpt.model_copy(update={"citation_urls": urls})
    cite_parts: list[str] = []
    for citation, url in zip(updated.citations, updated.citation_urls, strict=True):
        base = f"[{citation.document}, {citation.label}]"
        cite_parts.append(f"{base}({url})" if url is not None else base)
    prefix = "[table_header]\n" if updated.role == "table_header" else ""
    if cite_parts:
        rendered = f"{prefix}{updated.text}\n{'; '.join(cite_parts)}"
    else:
        rendered = f"{prefix}{updated.text}"
    return updated, rendered


def _render_excerpts(
    excerpts: Sequence[Excerpt],
    revision: DocumentRevision,
    *,
    source_url: Optional[str] = None,
) -> tuple[list[Excerpt], str, str, str]:
    """Render ``excerpts`` into ``(updated_excerpts, text, rendered_text, framed)``."""
    if not excerpts:
        return [], "", "", ""
    updated_excerpts: list[Excerpt] = []
    rendered_parts: list[str] = []
    all_reads: list[SegmentRead] = []
    for excerpt in excerpts:
        updated, rendered = _render_excerpt_presentation(excerpt, source_url=source_url)
        updated_excerpts.append(updated)
        rendered_parts.append(rendered)
        all_reads.extend(updated.reads)
    text = updated_excerpts[0].text if len(updated_excerpts) == 1 else "\n…\n".join(e.text for e in updated_excerpts)
    rendered_text = rendered_parts[0] if len(rendered_parts) == 1 else "\n…\n".join(rendered_parts)
    source_attr = f"{revision.doc_id}@{revision.revision}"
    if all_reads:
        framed = frame_segments(all_reads, source=source_attr)
    else:
        framed = frame_text(text, source=source_attr, flagged=False)
    return updated_excerpts, text, rendered_text, framed


def _compute_payload_chars(result: PartialResult) -> int:
    """Measure compact JSON serialization with ``ensure_ascii=False`` excluding ``payload_chars``."""
    dumped = result.model_dump(mode="json")
    dumped.pop("payload_chars", None)
    return len(json.dumps(dumped, ensure_ascii=False, separators=(",", ":")))


def _build_draft_excerpt(
    *,
    text: str,
    unit: CanonicalUnit,
    start: int,
    end: int,
    paragraph: Optional[int],
    role: Literal["evidence", "table_header"],
    read_entries: Sequence[tuple[SegmentRead, int, int]],
    revision: DocumentRevision,
    segments_by_seq: dict[int, Segment],
    source_url: Optional[str] = None,
) -> Excerpt:
    """Build an ``Excerpt`` with exact-range citations aligned to ``read_entries``."""
    reads: list[SegmentRead] = []
    citations: list[Citation] = []
    citation_urls: list[Optional[str]] = []
    for read, read_u_start, read_u_end in read_entries:
        if read.end <= read.start:
            continue
        segment = segments_by_seq[read.seq]
        read_paragraph = (
            paragraph if paragraph is not None else _paragraph_for_unit_range(unit, read_u_start, read_u_end)
        )
        cite_page = unit.page if unit.page is not None else segment.page
        reads.append(read)
        citations.append(
            Citation(
                doc_id=revision.doc_id,
                revision=revision.revision,
                seq=segment.seq,
                page=cite_page,
                ordinal=segment.ordinal,
                section=unit.section if unit.section is not None else segment.section,
                start=read.start,
                end=read.end,
                excerpt=read.text,
                label=_citation_label(unit, segment, read_paragraph),
                document=revision.source.name,
            )
        )
        citation_urls.append(_format_citation_url(source_url, cite_page))
    return Excerpt(
        text=text,
        unit_id=unit.unit_id,
        start=start,
        end=end,
        page=unit.page,
        paragraph=paragraph,
        role=role,
        reads=reads,
        citations=citations,
        citation_urls=citation_urls,
    )


def _record_and_verify_ledger(
    *,
    excerpts: Sequence[Excerpt],
    tree_name: str,
    revision: DocumentRevision,
    generation: int,
    truncated: bool,
    next_cursor: Optional[str],
    framed: str,
    segments_by_seq: dict[int, Segment],
    ledger: Optional[ReadLedger] = None,
) -> ReadLedger:
    """Record only final delivered reads in ``ReadLedger`` and verify every citation range."""
    delivered_reads = [read for excerpt in excerpts for read in excerpt.reads if read.end > read.start]
    total_chars = sum(read.end - read.start for read in delivered_reads)
    active_ledger = (
        ledger
        if ledger is not None
        else ReadLedger(
            budget_chars=max(1, total_chars),
            max_reads=max(1, len(excerpts)),
        )
    )
    if delivered_reads:
        active_ledger.record(
            ReadResult(
                tree_name=tree_name,
                doc_id=revision.doc_id,
                revision=revision.revision,
                generation=generation,
                segments=delivered_reads,
                truncated=truncated,
                next_cursor=next_cursor,
                framed=framed,
            )
        )
    for excerpt in excerpts:
        for citation in excerpt.citations:
            covered = active_ledger.covered(citation.doc_id, citation.revision, citation.seq)
            if not any(c_start <= citation.start and citation.end <= c_end for c_start, c_end in covered):
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": citation.doc_id, "revision": citation.revision, "seq": citation.seq},
                )
            segment = segments_by_seq.get(citation.seq)
            if segment is None or segment.text[citation.start : citation.end] != citation.excerpt:
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": citation.doc_id, "revision": citation.revision, "seq": citation.seq},
                )
    return active_ledger


def _compose_partial_result(
    *,
    manifest: OffsetManifest,
    revision: DocumentRevision,
    segments_by_seq: dict[int, Segment],
    tree_name: str,
    generation: int,
    unit_length: Optional[int],
    paragraph_count: Optional[int],
    excerpts: Sequence[Excerpt],
    truncated: bool,
    next_cursor: Optional[str],
    diagnostics: Sequence[str],
    source_url: Optional[str] = None,
    ledger: Optional[ReadLedger] = None,
    max_chars: Optional[int] = None,
    server_limit: Optional[int] = None,
) -> PartialResult:
    """Compose a ``PartialResult``, record delivered spans in ``ReadLedger``, and compute exact counts.

    Reusable by ``extract_range``, ``select_excerpts`` and API-level URL wiring:
    changing ``source_url`` recomputes ``rendered_text``, ``rendered_chars`` and
    ``payload_chars`` without ever clipping cited strings.
    """
    updated_excerpts, text, rendered_text, framed = _render_excerpts(excerpts, revision, source_url=source_url)
    rendered_chars = len(rendered_text)
    if max_chars is not None and rendered_chars > max_chars:
        raise PartialSearchError(
            "budget_too_small",
            {
                "doc_id": manifest.doc_id,
                "required_chars": rendered_chars,
                "max_chars": max_chars,
                "server_limit": server_limit,
            },
        )
    _record_and_verify_ledger(
        excerpts=updated_excerpts,
        tree_name=tree_name,
        revision=revision,
        generation=generation,
        truncated=truncated,
        next_cursor=next_cursor,
        framed=framed,
        segments_by_seq=segments_by_seq,
        ledger=ledger,
    )
    source_chars = sum(len(excerpt.text) for excerpt in updated_excerpts)
    draft = PartialResult(
        tree_name=tree_name,
        doc_id=manifest.doc_id,
        revision=manifest.revision,
        manifest_id=manifest.manifest_id,
        generation=generation,
        canonical_version=manifest.canonical_version,
        unit_length=unit_length,
        paragraph_count=paragraph_count,
        excerpts=updated_excerpts,
        text=text,
        rendered_text=rendered_text,
        framed=framed,
        truncated=truncated,
        next_cursor=next_cursor,
        source_chars=source_chars,
        rendered_chars=rendered_chars,
        payload_chars=0,
        diagnostics=list(diagnostics),
    )
    return draft.model_copy(update={"payload_chars": _compute_payload_chars(draft)})


def _encode_ps1_cursor(payload: dict[str, Any]) -> str:
    """Encode a bounded ``ps1:`` URL-safe JSON cursor (at most 8 KiB, never paths or text)."""
    if set(payload.keys()) != _CURSOR_KEYS:
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_payload_keys"})
    raw = _canonical_json(payload).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    token = f"{_CURSOR_PREFIX}{encoded}"
    if len(token.encode("utf-8")) > _CURSOR_MAX_BYTES:
        raise PartialSearchError("cursor_mismatch", {"reason": "cursor_too_large", "limit": _CURSOR_MAX_BYTES})
    return token


def _decode_ps1_cursor(cursor: str) -> dict[str, Any]:
    """Strictly decode and structurally validate a ``ps1:`` cursor token."""
    if not isinstance(cursor, str) or not cursor:
        raise PartialSearchError("cursor_mismatch", {"reason": "empty_cursor"})
    if len(cursor.encode("utf-8")) > _CURSOR_MAX_BYTES:
        raise PartialSearchError("cursor_mismatch", {"reason": "cursor_too_large", "limit": _CURSOR_MAX_BYTES})
    if not cursor.startswith(_CURSOR_PREFIX):
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_prefix"})
    body = cursor[len(_CURSOR_PREFIX) :]
    if not body or not _CURSOR_B64_RE.fullmatch(body):
        raise PartialSearchError("cursor_mismatch", {"reason": "malformed_encoding"})
    padded = body + ("=" * ((-len(body)) % 4))
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error):
        raise PartialSearchError("cursor_mismatch", {"reason": "malformed_encoding"}) from None
    # Reject non-canonical trailing bits in URL-safe base64.
    if base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != body.rstrip("="):
        raise PartialSearchError("cursor_mismatch", {"reason": "malformed_encoding"})
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PartialSearchError("cursor_mismatch", {"reason": "malformed_json"}) from None
    if not isinstance(data, dict) or set(data.keys()) != _CURSOR_KEYS:
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_payload_keys"})
    if not _is_strict_int(data["v"]) or data["v"] != _CURSOR_VERSION:
        raise PartialSearchError("cursor_mismatch", {"reason": "unsupported_version"})
    if data["kind"] not in ("extract", "search"):
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_kind"})
    for key in ("tree", "doc", "rev", "man", "sel", "cfg", "items"):
        if not isinstance(data[key], str) or not data[key]:
            raise PartialSearchError("cursor_mismatch", {"reason": "invalid_field", "field": key})
    if not _is_strict_int(data["gen"]) or data["gen"] < 0:
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_field", "field": "gen"})
    if not _is_strict_int(data["pos"]) or data["pos"] < 1:
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_field", "field": "pos"})
    if not _is_strict_int(data["budget"]) or data["budget"] < 1:
        raise PartialSearchError("cursor_mismatch", {"reason": "invalid_field", "field": "budget"})
    return data


def _validate_ps1_cursor(
    cursor: str,
    *,
    kind: Literal["extract", "search"],
    tree_name: str,
    generation: int,
    doc_id: str,
    revision: str,
    manifest_id: str,
    selection_digest: str,
    config_digest: str,
    items_digest: str,
    total_items: int,
    current_budget: int,
) -> int:
    """Validate a decoded ``ps1:`` cursor against the current snapshot/selection and return ``pos``."""
    data = _decode_ps1_cursor(cursor)
    if data["kind"] != kind:
        raise PartialSearchError("cursor_mismatch", {"reason": "kind_mismatch"})
    if data["tree"] != tree_name:
        raise PartialSearchError("cursor_mismatch", {"reason": "tree_mismatch"})
    if data["gen"] != generation:
        raise PartialSearchError(
            "cursor_mismatch",
            {"reason": "generation_mismatch", "expected_generation": generation, "cursor_generation": data["gen"]},
        )
    if data["doc"] != doc_id:
        raise PartialSearchError("cursor_mismatch", {"reason": "doc_mismatch", "doc_id": doc_id})
    if data["rev"] != revision:
        raise PartialSearchError("cursor_mismatch", {"reason": "revision_mismatch", "revision": revision})
    if data["man"] != manifest_id:
        raise PartialSearchError("cursor_mismatch", {"reason": "manifest_mismatch", "manifest_id": manifest_id})
    if data["sel"] != selection_digest:
        raise PartialSearchError("cursor_mismatch", {"reason": "selection_mismatch"})
    if data["cfg"] != config_digest:
        raise PartialSearchError("cursor_mismatch", {"reason": "config_mismatch"})
    if data["items"] != items_digest:
        raise PartialSearchError("cursor_mismatch", {"reason": "items_mismatch"})
    if current_budget < data["budget"]:
        raise PartialSearchError(
            "cursor_mismatch",
            {"reason": "budget_decreased", "min_budget": data["budget"], "max_chars": current_budget},
        )
    pos = data["pos"]
    if pos >= total_items:
        raise PartialSearchError("cursor_mismatch", {"reason": "position_out_of_range", "total": total_items})
    return pos


def _extract_range_with_context(
    manifest: OffsetManifest,
    revision: DocumentRevision,
    selection: ExtractSelection,
    *,
    tree_name: str,
    generation: int,
    options: PartialOptions,
    cursor: Optional[str] = None,
    source_url: Optional[str] = None,
    server_limit: Optional[int] = None,
    ledger: Optional[ReadLedger] = None,
) -> PartialResult:
    """Core implementation of ``extract_range`` with optional URL, ceiling, and ledger hooks."""
    if not isinstance(tree_name, str) or not tree_name:
        raise PartialSearchError("invalid_selection", {"reason": "invalid_tree_name"})
    if not _is_strict_int(generation) or generation < 0:
        raise PartialSearchError("invalid_selection", {"reason": "invalid_generation"})
    _validate_selection(selection)
    _validate_options(options, server_limit=server_limit, check_passage_limit=False)
    segments_by_seq = _validate_manifest_and_revision(manifest, revision)

    def compose(
        excerpts: Sequence[Excerpt],
        *,
        unit_length: int,
        paragraph_count: int,
        truncated: bool = False,
        next_cursor: Optional[str] = None,
        diagnostics: Sequence[str] = (),
    ) -> PartialResult:
        return _compose_partial_result(
            manifest=manifest,
            revision=revision,
            segments_by_seq=segments_by_seq,
            tree_name=tree_name,
            generation=generation,
            unit_length=unit_length,
            paragraph_count=paragraph_count,
            excerpts=excerpts,
            truncated=truncated,
            next_cursor=next_cursor,
            diagnostics=diagnostics,
            source_url=source_url,
            ledger=ledger,
            max_chars=options.max_chars,
            server_limit=server_limit,
        )

    def make_excerpt(
        unit: CanonicalUnit,
        text: str,
        start: int,
        end: int,
        paragraph: Optional[int],
        read_entries: Sequence[tuple[SegmentRead, int, int]],
    ) -> Excerpt:
        return _build_draft_excerpt(
            text=text,
            unit=unit,
            start=start,
            end=end,
            paragraph=paragraph,
            role="evidence",
            read_entries=read_entries,
            revision=revision,
            segments_by_seq=segments_by_seq,
            source_url=source_url,
        )

    # Branch 1: Segment-addressed extraction (offsets relative to Segment.text).
    if selection.seq is not None:
        if cursor is not None:
            raise PartialSearchError("cursor_mismatch", {"reason": "cursor_not_supported_for_atomic_selection"})
        segment = segments_by_seq.get(selection.seq)
        if segment is None:
            raise PartialSearchError(
                "invalid_selection",
                {"doc_id": manifest.doc_id, "seq": selection.seq, "segment_count": len(revision.segments)},
            )
        target_unit = next((u for u in manifest.units if any(s.seq == segment.seq for s in u.spans)), None)
        if target_unit is None:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": manifest.doc_id, "revision": manifest.revision, "seq": segment.seq},
            )
        seg_len = len(segment.text)
        paragraph_count = sum(1 for b in target_unit.blocks if b.kind == "paragraph" and b.paragraph is not None)
        seg_start = 0 if selection.start is None else selection.start
        seg_end = seg_len if selection.end is None else selection.end
        if seg_start > seg_len or seg_end > seg_len:
            raise PartialSearchError("invalid_range", {"start": seg_start, "end": seg_end, "unit_length": seg_len})
        read_entries, unit_start, unit_end = _validate_and_map_segment_range(
            target_unit, segment, seg_start, seg_end, revision
        )
        if seg_start == seg_end:
            return compose([], unit_length=seg_len, paragraph_count=paragraph_count)
        para_ord = _paragraph_for_unit_range(target_unit, unit_start, unit_end)
        excerpt = make_excerpt(
            target_unit, segment.text[seg_start:seg_end], unit_start, unit_end, para_ord, read_entries
        )
        return compose([excerpt], unit_length=seg_len, paragraph_count=paragraph_count)

    # Branch 2: Physical page (and optional page-local prose paragraph) extraction.
    page_unit = next((u for u in manifest.units if u.page == selection.page), None)
    if page_unit is None:
        paged_count = sum(1 for u in manifest.units if u.page is not None)
        raise PartialSearchError(
            "page_not_found", {"doc_id": manifest.doc_id, "page": selection.page, "pages": paged_count}
        )
    prose_blocks = [b for b in page_unit.blocks if b.kind == "paragraph" and b.paragraph is not None]
    paragraph_count = len(prose_blocks)

    # Branch 2a: Page + prose paragraph (whole paragraph or slice relative to paragraph).
    if selection.paragraph is not None:
        if cursor is not None:
            raise PartialSearchError("cursor_mismatch", {"reason": "cursor_not_supported_for_atomic_selection"})
        target_block = next((b for b in prose_blocks if b.paragraph == selection.paragraph), None)
        if target_block is None:
            raise PartialSearchError(
                "paragraph_not_found",
                {
                    "doc_id": manifest.doc_id,
                    "page": selection.page,
                    "paragraph": selection.paragraph,
                    "paragraph_count": paragraph_count,
                },
            )
        para_len = target_block.end - target_block.start
        rel_start = 0 if selection.start is None else selection.start
        rel_end = para_len if selection.end is None else selection.end
        if rel_start > para_len or rel_end > para_len:
            raise PartialSearchError("invalid_range", {"start": rel_start, "end": rel_end, "unit_length": para_len})
        u_start, u_end = target_block.start + rel_start, target_block.start + rel_end
        if u_start == u_end:
            return compose([], unit_length=para_len, paragraph_count=paragraph_count)
        read_entries = _reads_for_unit_range(page_unit, u_start, u_end, revision, segments_by_seq)
        excerpt = make_excerpt(
            page_unit, page_unit.text[u_start:u_end], u_start, u_end, selection.paragraph, read_entries
        )
        return compose([excerpt], unit_length=para_len, paragraph_count=paragraph_count)

    # Branch 2b: Explicit character slice [start:end] of physical page.
    unit_len = len(page_unit.text)
    if selection.start is not None:
        if cursor is not None:
            raise PartialSearchError("cursor_mismatch", {"reason": "cursor_not_supported_for_atomic_selection"})
        u_start, u_end = selection.start, selection.end
        assert u_end is not None
        if u_start > unit_len or u_end > unit_len:
            raise PartialSearchError("invalid_range", {"start": u_start, "end": u_end, "unit_length": unit_len})
        if u_start == u_end:
            return compose([], unit_length=unit_len, paragraph_count=paragraph_count)
        read_entries = _reads_for_unit_range(page_unit, u_start, u_end, revision, segments_by_seq)
        para_ord = _paragraph_for_unit_range(page_unit, u_start, u_end)
        excerpt = make_excerpt(page_unit, page_unit.text[u_start:u_end], u_start, u_end, para_ord, read_entries)
        return compose([excerpt], unit_length=unit_len, paragraph_count=paragraph_count)

    # Branch 2c: Whole physical page with complete-block continuation.
    if not page_unit.blocks:
        if cursor is not None:
            raise PartialSearchError("cursor_mismatch", {"reason": "empty_page_no_cursor"})
        if unit_len == 0:
            return compose([], unit_length=0, paragraph_count=0)
        if not _is_allowed_unmapped_gap(page_unit, 0, unit_len):
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": manifest.doc_id, "revision": manifest.revision, "unit_id": page_unit.unit_id},
            )
        ws_excerpt = make_excerpt(page_unit, page_unit.text, 0, unit_len, None, [])
        return compose([ws_excerpt], unit_length=unit_len, paragraph_count=0)

    selection_digest = _digest(
        {
            "page": selection.page,
            "paragraph": selection.paragraph,
            "seq": selection.seq,
            "start": selection.start,
            "end": selection.end,
        }
    )
    config_digest = _digest(
        {
            "mode": "extract",
            "canonical_version": manifest.canonical_version,
            "url_digest": _digest(source_url) if source_url else None,
        }
    )
    items_digest = _digest([[b.kind, b.start, b.end, b.paragraph] for b in page_unit.blocks])
    start_index = (
        _validate_ps1_cursor(
            cursor,
            kind="extract",
            tree_name=tree_name,
            generation=generation,
            doc_id=manifest.doc_id,
            revision=manifest.revision,
            manifest_id=manifest.manifest_id,
            selection_digest=selection_digest,
            config_digest=config_digest,
            items_digest=items_digest,
            total_items=len(page_unit.blocks),
            current_budget=options.max_chars,
        )
        if cursor is not None
        else 0
    )

    selected_excerpts: list[Excerpt] = []
    next_index = start_index
    for block_idx in range(start_index, len(page_unit.blocks)):
        block = page_unit.blocks[block_idx]
        read_entries = _reads_for_unit_range(page_unit, block.start, block.end, revision, segments_by_seq)
        draft_excerpt = make_excerpt(
            page_unit, page_unit.text[block.start : block.end], block.start, block.end, block.paragraph, read_entries
        )
        candidate = [*selected_excerpts, draft_excerpt]
        _, _, candidate_rendered, _ = _render_excerpts(candidate, revision, source_url=source_url)
        if len(candidate_rendered) <= options.max_chars:
            selected_excerpts.append(draft_excerpt)
            next_index = block_idx + 1
        else:
            if not selected_excerpts:
                raise PartialSearchError(
                    "budget_too_small",
                    {
                        "doc_id": manifest.doc_id,
                        "required_chars": len(candidate_rendered),
                        "max_chars": options.max_chars,
                        "server_limit": server_limit,
                    },
                )
            break

    truncated = next_index < len(page_unit.blocks)
    diagnostics: list[str] = []
    next_cursor: Optional[str] = None
    if truncated:
        emit_cursor = True
        if server_limit is not None:
            next_block = page_unit.blocks[next_index]
            next_reads = _reads_for_unit_range(page_unit, next_block.start, next_block.end, revision, segments_by_seq)
            next_draft = make_excerpt(
                page_unit,
                page_unit.text[next_block.start : next_block.end],
                next_block.start,
                next_block.end,
                next_block.paragraph,
                next_reads,
            )
            _, _, next_rendered, _ = _render_excerpts([next_draft], revision, source_url=source_url)
            if len(next_rendered) > server_limit:
                emit_cursor = False
                diagnostics.append("next_block_exceeds_server_limit")
        if emit_cursor:
            next_cursor = _encode_ps1_cursor(
                {
                    "v": _CURSOR_VERSION,
                    "kind": "extract",
                    "tree": tree_name,
                    "gen": generation,
                    "doc": manifest.doc_id,
                    "rev": manifest.revision,
                    "man": manifest.manifest_id,
                    "sel": selection_digest,
                    "cfg": config_digest,
                    "items": items_digest,
                    "pos": next_index,
                    "budget": options.max_chars,
                }
            )
    return compose(
        selected_excerpts,
        unit_length=unit_len,
        paragraph_count=paragraph_count,
        truncated=truncated,
        next_cursor=next_cursor,
        diagnostics=diagnostics,
    )


def extract_range(
    manifest: OffsetManifest,
    revision: DocumentRevision,
    selection: ExtractSelection,
    *,
    tree_name: str,
    generation: int,
    options: PartialOptions,
    cursor: Optional[str] = None,
) -> PartialResult:
    """Return an exact canonical slice or whole-unit continuation with strict provenance.

    Validates snapshot/revision/manifest identity, selector bounds, and
    rendered-character budget strictly. Explicit ``[start:end]`` slices, single
    paragraphs, and single segments are atomic (returned verbatim or rejected
    with ``budget_too_small``); whole-page selections continue across complete
    structural blocks via bounded ``ps1:`` cursors.
    """
    return _extract_range_with_context(
        manifest,
        revision,
        selection,
        tree_name=tree_name,
        generation=generation,
        options=options,
        cursor=cursor,
    )


_SENTENCE_END_RE = re.compile(r"[.?!](?=\s|$)")


def _sentence_safe_ranges(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Split ``text[start:end]`` into complete sentences at safe punctuation boundaries.

    A boundary is ``.``, ``?`` or ``!`` followed by whitespace or end of text;
    a period between digits (a decimal) never splits. When no safe boundary
    exists inside the range, the whole range is returned as one atomic piece.
    """
    if end <= start:
        return []
    boundaries: list[int] = []
    for match in _SENTENCE_END_RE.finditer(text, start, end):
        mark = match.start()
        if (
            text[mark] == "."
            and mark > start
            and mark + 1 < end
            and text[mark - 1].isdigit()
            and text[mark + 1].isdigit()
        ):
            continue
        boundaries.append(mark + 1)
    if not boundaries:
        return [(start, end)]
    ranges: list[tuple[int, int]] = []
    cursor = start
    for boundary in boundaries:
        if boundary > cursor:
            ranges.append((cursor, boundary))
        cursor = boundary
    while cursor < end and text[cursor] in " \t":
        cursor += 1
    if cursor < end:
        ranges.append((cursor, end))
    return ranges


def _topic_ranges(unit: CanonicalUnit) -> list[tuple[int, int]]:
    """Document-order topic ranges of one unit, split at recognized thematic separators.

    ``---`` divides prose only outside the initial frontmatter block, fenced
    code, Setext underlines and tables (spec §2); a unit with no true
    separator is a single topic. Separator lines inside frontmatter, fences,
    Setext underlines or tables never split a topic.
    """
    if not unit.text:
        return []
    lines = unit.text.split("\n")
    starts: list[int] = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    frontmatter_done = not (unit.text.startswith("---\n") or unit.text.startswith("---\r\n"))
    in_fence: Optional[tuple[str, int]] = None
    in_table = False
    previous_line: Optional[str] = None
    boundaries: list[int] = []
    for index, line in enumerate(lines):
        marker = _fence_marker(line)
        if in_fence is not None:
            if marker is not None and marker[0] == in_fence[0] and marker[1] >= in_fence[1]:
                in_fence = None
            previous_line = line
            continue
        if marker is not None:
            in_fence = marker
            previous_line = line
            continue
        if line.lstrip().startswith("|"):
            in_table = True
            previous_line = line
            continue
        if in_table:
            in_table = False
        if _SEPARATOR_RE.match(line) is not None:
            if not frontmatter_done:
                # Closing delimiter of the initial frontmatter block, not a topic split.
                frontmatter_done = True
                previous_line = line
                continue
            if previous_line is not None and previous_line.strip() and _SETEXT_RE.match(line) is not None:
                # Setext underline immediately below its text line, not a thematic separator.
                previous_line = line
                continue
            boundaries.append(starts[index])
            previous_line = line
            continue
        previous_line = line
    ranges: list[tuple[int, int]] = []
    cursor = 0
    for boundary in boundaries:
        if boundary > cursor:
            ranges.append((cursor, boundary))
        cursor = boundary
    if cursor < len(unit.text):
        ranges.append((cursor, len(unit.text)))
    return ranges


def _block_header_ranges(block: StructuralBlock) -> list[tuple[int, int]]:
    """Deduplicated header-row ranges of a recognized table block, in document order."""
    seen: set[tuple[int, int]] = set()
    out: list[tuple[int, int]] = []
    for header_start, header_end in block.header_ranges:
        key = (header_start, header_end)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _select_unit_candidates(
    unit: CanonicalUnit,
    windows: Sequence[FragmentWindow],
    eligible_seqs: set[int],
    options: PartialOptions,
) -> list[tuple[int, int, Optional[int], list[tuple[int, int]]]]:
    """Expand verified window hits of one unit into structural candidate ranges.

    Each hit expands to its topic when every segment the topic touches is
    eligible; otherwise to the hit window's own range. Oversized topics fall
    back to complete paragraphs, and a giant paragraph to safe sentences; a
    range with no safe boundary stays atomic. Recognized tables keep complete
    rows and contribute their real header rows as separate ``table_header``
    candidates; flattened pseudo-tables are never given invented headers.
    """
    candidates: list[tuple[int, int, Optional[int], list[tuple[int, int]]]] = []
    topics = _topic_ranges(unit)
    for window in windows:
        topic = next((t for t in topics if t[0] <= window.start and window.end <= t[1]), None)
        if topic is not None:
            topic_seqs = {span.seq for span in unit.spans if span.unit_start < topic[1] and topic[0] < span.unit_end}
            base_start, base_end = topic if topic_seqs <= eligible_seqs else (window.start, window.end)
        else:
            base_start, base_end = window.start, window.end
        pieces: list[tuple[int, int, Optional[int], list[tuple[int, int]]]] = []
        if base_end - base_start <= options.max_passage_chars:
            pieces.append((base_start, base_end, _paragraph_for_unit_range(unit, base_start, base_end), []))
        else:
            # An oversized topic reduces to the complete paragraphs of the hit window itself,
            # never to every paragraph of the topic (hits localize at window granularity).
            reduce_start, reduce_end = (
                (window.start, window.end)
                if (base_start, base_end) != (window.start, window.end)
                else (base_start, base_end)
            )
            blocks = [
                block
                for block in unit.blocks
                if block.start < reduce_end and reduce_start < block.end and block.kind in ("paragraph", "table")
            ]
            if not blocks:
                pieces.append((base_start, base_end, None, []))
            else:
                for block in blocks:
                    piece_start, piece_end = block.start, block.end
                    if block.kind == "table":
                        headers = _block_header_ranges(block)
                        if piece_end - piece_start <= options.max_passage_chars:
                            # Whole recognized table fits: complete rows, header inside the span.
                            pieces.append((piece_start, piece_end, None, []))
                        elif headers:
                            # Oversized recognized table: keep the complete rows the hit
                            # actually covers as evidence and re-attach the real header rows
                            # as separate table_header spans (never invented).
                            header_starts = {h[0] for h in headers}
                            row_lines = unit.text[piece_start:piece_end].split("\n")
                            row_start = piece_start
                            for row_line in row_lines:
                                row_end = row_start + len(row_line)
                                if (
                                    row_start not in header_starts
                                    and row_line.strip()
                                    and row_start < window.end
                                    and window.start < row_end
                                ):
                                    pieces.append((row_start, row_end, None, []))
                                row_start = row_end + 1
                            for header in headers:
                                pieces.append((header[0], header[1], None, [header]))
                        else:
                            # Flattened pseudo-table without an identifiable header: emit the
                            # original unit; no header is invented.
                            pieces.append((piece_start, piece_end, None, []))
                    elif piece_end - piece_start <= options.max_passage_chars:
                        pieces.append((piece_start, piece_end, block.paragraph, []))
                    else:
                        # Giant paragraph: keep only the complete safe sentences the hit
                        # actually covers, so unrelated prose cannot crowd out the evidence.
                        for sent_start, sent_end in _sentence_safe_ranges(unit.text, piece_start, piece_end):
                            if sent_start < window.end and window.start < sent_end:
                                pieces.append((sent_start, sent_end, block.paragraph, []))
        candidates.extend(pieces)
    return candidates


def _merge_candidate_ranges(
    candidates: Sequence[tuple[int, int, Optional[int], list[tuple[int, int]]]],
) -> list[tuple[int, int, Optional[int], list[tuple[int, int]]]]:
    """Merge overlapping or adjacent evidence candidates of one unit in document order.

    ``table_header`` candidates keep their own source ranges and are never
    merged into evidence spans; ``…`` between disjoint excerpts is
    presentation, never a source span.
    """
    evidence = sorted(
        (c for c in candidates if not c[3]),
        key=lambda c: (c[0], c[1]),
    )
    merged: list[tuple[int, int, Optional[int], list[tuple[int, int]]]] = []
    for start, end, paragraph, _headers in evidence:
        # Merge only true overlaps; adjacent-but-distinct excerpts (e.g. separate
        # sentences of one paragraph) stay separate so passage budgets are honored.
        if merged and start < merged[-1][1]:
            prev_start, prev_end, prev_paragraph, _ = merged[-1]
            merged[-1] = (
                prev_start,
                max(prev_end, end),
                prev_paragraph if prev_paragraph == paragraph else None,
                [],
            )
        else:
            merged.append((start, end, paragraph, []))
    headers: list[tuple[int, int, Optional[int], list[tuple[int, int]]]] = []
    seen_headers: set[tuple[int, int]] = set()
    for start, end, _paragraph, header_ranges in candidates:
        for header_start, header_end in header_ranges:
            if (header_start, header_end) not in seen_headers:
                seen_headers.add((header_start, header_end))
                headers.append((header_start, header_end, None, [(header_start, header_end)]))
    return sorted([*merged, *headers], key=lambda c: (c[0], c[1]))


def _select_excerpts_with_context(
    manifest: OffsetManifest,
    revision: DocumentRevision,
    hits: Sequence[FragmentHit],
    *,
    tree_name: str,
    generation: int,
    eligible_seqs: set[int],
    options: PartialOptions,
    cursor: Optional[str] = None,
    source_url: Optional[str] = None,
    server_limit: Optional[int] = None,
    ledger: Optional[ReadLedger] = None,
) -> PartialResult:
    """Core implementation of ``select_excerpts`` with URL, ceiling, and ledger hooks."""
    if not isinstance(tree_name, str) or not tree_name:
        raise PartialSearchError("invalid_selection", {"reason": "invalid_tree_name"})
    if not _is_strict_int(generation) or generation < 0:
        raise PartialSearchError("invalid_selection", {"reason": "invalid_generation"})
    _validate_options(options, server_limit=server_limit, check_passage_limit=True)
    segments_by_seq = _validate_manifest_and_revision(manifest, revision)
    if not isinstance(eligible_seqs, set) or any(not _is_strict_int(seq) for seq in eligible_seqs):
        raise PartialSearchError("invalid_selection", {"reason": "invalid_eligible_seqs"})
    unknown_seqs = sorted(seq for seq in eligible_seqs if seq not in segments_by_seq)
    if unknown_seqs:
        raise PartialSearchError(
            "invalid_selection",
            {"doc_id": manifest.doc_id, "seq": unknown_seqs, "segment_count": len(revision.segments)},
        )
    if not isinstance(hits, Sequence) or isinstance(hits, (str, bytes)):
        raise PartialSearchError("invalid_selection", {"reason": "invalid_hits"})
    for hit in hits:
        if not isinstance(hit, FragmentHit):
            raise PartialSearchError("invalid_selection", {"reason": "invalid_hit"})
        if hit.doc_id != manifest.doc_id or hit.manifest_id != manifest.manifest_id:
            raise PartialSearchError(
                "invalid_selection",
                {"doc_id": hit.doc_id, "manifest_id": hit.manifest_id, "reason": "hit_identity_mismatch"},
            )

    windows_by_id = {window.window_id: window for window in manifest.windows}
    units_by_id = {unit.unit_id: unit for unit in manifest.units}
    # Deterministic candidate selection: score desc, then unit_id/start/end (AC-4).
    ordered_hits = sorted(
        hits,
        key=lambda h: (
            -h.score,
            windows_by_id[h.window_id].unit_id if h.window_id in windows_by_id else "",
            windows_by_id[h.window_id].start if h.window_id in windows_by_id else 0,
            windows_by_id[h.window_id].end if h.window_id in windows_by_id else 0,
            h.window_id,
        ),
    )
    windows_by_unit: dict[str, list[FragmentWindow]] = {}
    for hit in ordered_hits:
        window = windows_by_id.get(hit.window_id)
        if window is None:
            raise PartialSearchError(
                "invalid_selection",
                {"doc_id": manifest.doc_id, "window_id": hit.window_id, "reason": "unknown_window"},
            )
        windows_by_unit.setdefault(window.unit_id, []).append(window)

    candidates: list[tuple[int, int, int, Optional[int], list[tuple[int, int]]]] = []
    for unit_index, unit in enumerate(manifest.units):
        unit_windows = windows_by_unit.get(unit.unit_id)
        if not unit_windows:
            continue
        unit_candidates = _select_unit_candidates(unit, unit_windows, eligible_seqs, options)
        # Overlapping evidence merges and everything is presented in document order.
        for start, end, paragraph, header_ranges in _merge_candidate_ranges(unit_candidates):
            candidates.append((unit_index, start, end, paragraph, header_ranges))

    selection_digest = _digest(
        {
            "mode": "select",
            "hits": [[hit.window_id, hit.score, sorted(hit.signals)] for hit in ordered_hits],
            "eligible_seqs": sorted(eligible_seqs),
        }
    )
    config_digest = _digest(
        {
            "mode": "search",
            "canonical_version": manifest.canonical_version,
            "max_passage_chars": options.max_passage_chars,
            "max_fragments": options.max_fragments,
            "url_digest": _digest(source_url) if source_url else None,
        }
    )
    items_digest = _digest([[c[0], c[1], c[2], c[3], c[4]] for c in candidates])
    start_index = (
        _validate_ps1_cursor(
            cursor,
            kind="search",
            tree_name=tree_name,
            generation=generation,
            doc_id=manifest.doc_id,
            revision=manifest.revision,
            manifest_id=manifest.manifest_id,
            selection_digest=selection_digest,
            config_digest=config_digest,
            items_digest=items_digest,
            total_items=len(candidates),
            current_budget=options.max_chars,
        )
        if cursor is not None
        else 0
    )

    def build_candidate_excerpt(candidate: tuple[int, int, int, Optional[int], list[tuple[int, int]]]) -> Excerpt:
        unit_index, start, end, paragraph, header_ranges = candidate
        unit = manifest.units[unit_index]
        role: Literal["evidence", "table_header"] = "table_header" if header_ranges else "evidence"
        read_entries = _reads_for_unit_range(unit, start, end, revision, segments_by_seq)
        return _build_draft_excerpt(
            text=unit.text[start:end],
            unit=unit,
            start=start,
            end=end,
            paragraph=paragraph,
            role=role,
            read_entries=read_entries,
            revision=revision,
            segments_by_seq=segments_by_seq,
            source_url=source_url,
        )

    def passage_rendered(excerpts: Sequence[Excerpt]) -> str:
        return _render_excerpts(excerpts, revision, source_url=source_url)[2]

    selected: list[Excerpt] = []
    passage_counts: dict[int, int] = {}
    next_index = start_index
    for candidate_index in range(start_index, len(candidates)):
        candidate = candidates[candidate_index]
        unit_index = candidate[0]
        draft = build_candidate_excerpt(candidate)
        required_alone = len(passage_rendered([draft]))
        if required_alone > options.max_passage_chars:
            # A minimal unit that can never fit is an explicit error, never a silent skip
            # nor a continuation that does not progress.
            if not selected:
                raise PartialSearchError(
                    "budget_too_small",
                    {
                        "doc_id": manifest.doc_id,
                        "required_chars": required_alone,
                        "max_chars": options.max_passage_chars,
                        "server_limit": server_limit,
                    },
                )
            break
        unit_excerpts = [excerpt for excerpt in selected if excerpt.unit_id == draft.unit_id]
        candidate_passage = [*unit_excerpts, draft]
        if (
            passage_counts.get(unit_index, 0) >= options.max_fragments
            or len(passage_rendered(candidate_passage)) > options.max_passage_chars
        ):
            # Stop before the unit that does not fit; continuation resumes exactly here.
            break
        candidate_all = [*selected, draft]
        if len(passage_rendered(candidate_all)) > options.max_chars:
            if not selected:
                raise PartialSearchError(
                    "budget_too_small",
                    {
                        "doc_id": manifest.doc_id,
                        "required_chars": len(passage_rendered([draft])),
                        "max_chars": options.max_chars,
                        "server_limit": server_limit,
                    },
                )
            break
        selected = candidate_all
        passage_counts[unit_index] = passage_counts.get(unit_index, 0) + 1
        next_index = candidate_index + 1

    truncated = next_index < len(candidates)
    diagnostics: list[str] = []
    next_cursor: Optional[str] = None
    if truncated:
        emit_cursor = True
        if server_limit is not None:
            next_draft = build_candidate_excerpt(candidates[next_index])
            if len(passage_rendered([next_draft])) > server_limit:
                emit_cursor = False
                diagnostics.append("next_candidate_exceeds_server_limit")
        if emit_cursor:
            next_cursor = _encode_ps1_cursor(
                {
                    "v": _CURSOR_VERSION,
                    "kind": "search",
                    "tree": tree_name,
                    "gen": generation,
                    "doc": manifest.doc_id,
                    "rev": manifest.revision,
                    "man": manifest.manifest_id,
                    "sel": selection_digest,
                    "cfg": config_digest,
                    "items": items_digest,
                    "pos": next_index,
                    "budget": options.max_chars,
                }
            )
    return _compose_partial_result(
        manifest=manifest,
        revision=revision,
        segments_by_seq=segments_by_seq,
        tree_name=tree_name,
        generation=generation,
        unit_length=None,
        paragraph_count=None,
        excerpts=selected,
        truncated=truncated,
        next_cursor=next_cursor,
        diagnostics=diagnostics,
        source_url=source_url,
        ledger=ledger,
        max_chars=options.max_chars,
        server_limit=server_limit,
    )


def select_excerpts(
    manifest: OffsetManifest,
    revision: DocumentRevision,
    hits: Sequence[FragmentHit],
    *,
    tree_name: str,
    generation: int,
    eligible_seqs: set[int],
    options: PartialOptions,
    cursor: Optional[str] = None,
) -> PartialResult:
    """Expand eligible evidence without breaking rows, provenance or continuation progress.

    Consumes verified ``FragmentHit`` candidates (never invokes search itself),
    expands each hit to its topic only when every segment the topic touches is
    in ``eligible_seqs``, falls back from topic to complete paragraphs and from
    a giant paragraph to safe sentences (never splitting decimals), keeps
    complete table rows with their real header rows as separate
    ``role="table_header"`` excerpts, merges overlapping/adjacent evidence of
    one unit, and presents multiple mentions in document order joined by ``…``
    (presentation only). Budgets count rendered characters per passage
    (``max_passage_chars``), per response (``max_chars``) and per fragment
    count (``max_fragments``); continuation uses deterministic ``ps1:`` cursors
    bound to selection/configuration that always advance before a unit that
    does not fit.
    """
    return _select_excerpts_with_context(
        manifest,
        revision,
        hits,
        tree_name=tree_name,
        generation=generation,
        eligible_seqs=eligible_seqs,
        options=options,
        cursor=cursor,
    )
