"""Canonical PageIndex coordinates and partial retrieval contracts (FEAT-1028, M1)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.segments import (
    DocumentRevision,
    Segment,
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
    # Validate that every segment is covered by exactly one unit.
    covered: set[int] = set()
    for unit in units:
        for span in unit.spans:
            if span.seq in covered:
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": revision.doc_id, "revision": revision.revision, "limit": span.seq},
                )
            covered.add(span.seq)
    expected = {segment.seq for segment in revision.segments}
    if covered != expected:
        raise PartialSearchError(
            "source_map_mismatch",
            {"doc_id": revision.doc_id, "revision": revision.revision, "limit": len(expected)},
        )
    # Validate that every unit's spans cover its segments completely.
    for unit in units:
        unit_seqs = {span.seq for span in unit.spans}
        unit_segments = [s for s in revision.segments if s.seq in unit_seqs]
        for segment in unit_segments:
            seg_spans = [span for span in unit.spans if span.seq == segment.seq]
            if not seg_spans:
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
                )
            # Check that spans cover the whole segment text.
            total_len = sum(span.segment_end - span.segment_start for span in seg_spans)
            if total_len != len(segment.text):
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
                )
            # Check that spans are contiguous and ordered within the segment.
            seg_spans.sort(key=lambda s: s.segment_start)
            for prev, cur in zip(seg_spans, seg_spans[1:]):
                if cur.segment_start != prev.segment_end:
                    raise PartialSearchError(
                        "source_map_mismatch",
                        {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
                    )
    # Validate that unit text matches the concatenation of its segments.
    for unit in units:
        unit_segments = [s for s in revision.segments if s.seq in {span.seq for span in unit.spans}]
        if not unit_segments:
            if unit.text != "":
                raise PartialSearchError(
                    "source_map_mismatch",
                    {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
                )
            continue
        expected_text = "\n\n".join(segment.text for segment in unit_segments)
        if unit.text != expected_text:
            raise PartialSearchError(
                "source_map_mismatch",
                {"doc_id": revision.doc_id, "revision": revision.revision, "unit_id": unit.unit_id},
            )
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
