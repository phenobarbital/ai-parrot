"""Strict selections, exact evidence, and structural partial extraction (FEAT-1028, TASK-6448)."""

import base64
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.embedding_store import NodeEmbeddingStore
from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch
from parrot.knowledge.pageindex.partial import (
    ERROR_CODES,
    CanonicalUnit,
    Excerpt,
    ExtractSelection,
    FragmentHit,
    OffsetManifest,
    PartialOptions,
    PartialResult,
    PartialSearchError,
    _build_options,
    _build_selection,
    _build_windows,
    _extract_range_with_context,
    _format_citation_url,
    _manifest_id,
    _unit_from_text,
    _topic_ranges,
    canonical_revision_id,
    extract_range,
    select_excerpts,
)
from parrot.knowledge.pageindex.read_ledger import ReadLedger
from parrot.knowledge.pageindex.segments import (
    DocumentRevision,
    Segment,
    SegmentAddress,
    SegmentRead,
    SourceInfo,
    segment_pages,
)

def _read(seq: int = 0, start: int = 0, end: int = 4) -> SegmentRead:
    """A minimal delivered read of one segment."""
    return SegmentRead(
        address=SegmentAddress(doc_id="doc1", revision="r1", seq=seq, page=1, ordinal=seq),
        seq=seq,
        kind="paragraph",
        text="abcdefghij",
        start=start,
        end=end,
    )


def _citation(seq: int = 0, start: int = 0, end: int = 4) -> Citation:
    """A minimal validated citation bound to the same range as the read."""
    return Citation(
        doc_id="doc1",
        revision="r1",
        seq=seq,
        page=1,
        ordinal=seq,
        start=start,
        end=end,
        excerpt="abcd",
        label="p. 1 ¶1",
        document="Doc",
    )


def _excerpt(**overrides) -> Excerpt:
    """An aligned evidence excerpt; overrides break one invariant at a time."""
    kwargs = {
        "text": "abcd",
        "unit_id": "page:1",
        "start": 0,
        "end": 4,
        "page": 1,
        "paragraph": 1,
        "role": "evidence",
        "reads": [_read()],
        "citations": [_citation()],
        "citation_urls": ["https://example.org/doc.pdf#page=1"],
    }
    kwargs.update(overrides)
    return Excerpt(**kwargs)


def _result(**overrides) -> PartialResult:
    """A minimal snapshot-bound result with consistent counters."""
    excerpt = _excerpt()
    kwargs = {
        "tree_name": "tree",
        "doc_id": "doc1",
        "revision": "r1",
        "manifest_id": "m" * 64,
        "generation": 7,
        "canonical_version": "pageindex-text-v2",
        "unit_length": 10,
        "paragraph_count": 1,
        "excerpts": [excerpt],
        "text": excerpt.text,
        "rendered_text": excerpt.text,
        "framed": "<data>abcd</data>",
        "truncated": False,
        "next_cursor": None,
        "source_chars": len(excerpt.text),
        "rendered_chars": len(excerpt.text),
        "payload_chars": 1,
        "diagnostics": [],
    }
    kwargs.update(overrides)
    return PartialResult(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"page": 1, "seq": 0},  # page and seq are mutually exclusive
        {"paragraph": 2},  # paragraph requires page
        {"seq": 0, "paragraph": 2},  # paragraph requires page even with seq
        {"page": 1, "start": 3},  # limits must come together
        {"page": 1, "end": 3},
        {},  # exactly one selector is required
    ],
)
def test_selection_rejects_incompatible_or_incomplete(kwargs) -> None:
    """AC-1: page/seq exclude each other, paragraph requires page, limits come in pairs."""
    with pytest.raises(ValidationError):
        ExtractSelection(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"page": 1},
        {"seq": 0},
        {"page": 36, "paragraph": 3},
        {"page": 1, "start": 0, "end": 0},  # valid empty slice
        {"page": 1, "start": 125, "end": 300},
        {"seq": 12, "start": 0, "end": 10},
    ],
)
def test_selection_accepts_exactly_one_selector(kwargs) -> None:
    """AC-1: one selector, optional paired limits; start == end is a valid empty slice."""
    selection = ExtractSelection(**kwargs)
    assert (selection.page is not None) != (selection.seq is not None)
    assert (selection.start is None) == (selection.end is None)


@pytest.mark.parametrize("field", ["page", "paragraph", "seq", "start", "end"])
@pytest.mark.parametrize("value", [True, False, "1", 1.0, 2.5])
def test_selection_rejects_coerced_numbers(field, value) -> None:
    """AC-2: new integer fields are strict; bool/string/float are never coerced."""
    base = {"page": 1, "start": 0, "end": 0}
    base[field] = value
    with pytest.raises(ValidationError):
        ExtractSelection(**base)


def test_selection_rejects_negative_and_inverted() -> None:
    """AC-1/AC-2: pages/paragraphs start at 1, seq at 0, and start never exceeds end."""
    with pytest.raises(ValidationError):
        ExtractSelection(page=0)
    with pytest.raises(ValidationError):
        ExtractSelection(page=1, paragraph=0)
    with pytest.raises(ValidationError):
        ExtractSelection(seq=-1)
    with pytest.raises(ValidationError):
        ExtractSelection(page=1, start=5, end=4)
    with pytest.raises(ValidationError):
        ExtractSelection(page=1, start=-1, end=4)


def test_selection_rejects_extras() -> None:
    """AC-3: unknown fields are forbidden on the selection contract."""
    with pytest.raises(ValidationError):
        ExtractSelection(page=1, unit_id="page:1")


def test_options_defaults_and_strict_budgets() -> None:
    """AC-2: defaults are 12000/4000/3; zero/negative and coerced budgets are rejected."""
    options = PartialOptions()
    assert (options.max_chars, options.max_passage_chars, options.max_fragments) == (12000, 4000, 3)
    for field in ("max_chars", "max_passage_chars", "max_fragments"):
        for bad in (0, -1, True, "100", 1.5):
            with pytest.raises(ValidationError):
                PartialOptions(**{field: bad})
    with pytest.raises(ValidationError):
        PartialOptions(max_chars=100, unknown_ceiling=1)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf")])
def test_hit_rejects_non_finite_score(score) -> None:
    """AC-3: NaN/inf scores are not evidence."""
    with pytest.raises(ValidationError):
        FragmentHit(doc_id="d", manifest_id="m", window_id="w", score=score, signals=["lexical"])


def test_hit_rejects_unknown_signals() -> None:
    """AC-3: only the lexical/semantic allowlist is accepted."""
    with pytest.raises(ValidationError):
        FragmentHit(doc_id="d", manifest_id="m", window_id="w", score=1.0, signals=["bm25"])
    with pytest.raises(ValidationError):
        FragmentHit(doc_id="d", manifest_id="m", window_id="w", score=1.0, signals=["lexical", "magic"])
    hit = FragmentHit(doc_id="d", manifest_id="m", window_id="w", score=0.0, signals=["lexical", "semantic"])
    assert hit.signals == ["lexical", "semantic"]


def test_excerpt_requires_aligned_citation_urls() -> None:
    """AC-3: two citations with one URL (or none) break the alignment contract."""
    citations = [_citation(seq=0), _citation(seq=1, start=4, end=8)]
    with pytest.raises(ValidationError):
        _excerpt(citations=citations, citation_urls=["https://example.org/doc.pdf#page=1"])
    with pytest.raises(ValidationError):
        _excerpt(citations=citations, citation_urls=[])
    aligned = _excerpt(citations=citations, citation_urls=["https://example.org/doc.pdf#page=1", None])
    assert aligned.citation_urls[1] is None
    assert not hasattr(aligned.citations[0], "url")


def test_excerpt_rejects_inverted_range_and_extras() -> None:
    """AC-3: excerpt ranges are ordered half-open offsets; extras are forbidden."""
    with pytest.raises(ValidationError):
        _excerpt(start=5, end=4)
    with pytest.raises(ValidationError):
        _excerpt(start=-1, end=4)
    with pytest.raises(ValidationError):
        _excerpt(url="https://example.org")  # no url field leaks into the evidence model


def test_result_counters_and_empty_extraction() -> None:
    """AC-2/AC-4: counters are non-negative; an exact empty extraction is valid."""
    result = _result(
        excerpts=[],
        text="",
        rendered_text="",
        framed="",
        unit_length=0,
        paragraph_count=0,
        source_chars=0,
        rendered_chars=0,
    )
    assert result.excerpts == [] and result.text == ""
    for field in ("source_chars", "rendered_chars", "payload_chars"):
        with pytest.raises(ValidationError):
            _result(**{field: -1})
    with pytest.raises(ValidationError):
        _result(generation=True)
    with pytest.raises(ValidationError):
        _result(unit_length=-1)
    with pytest.raises(ValidationError):
        _result(paragraph_count=-1)


def test_result_layers_stay_separate() -> None:
    """AC-4: source text, presentation and framing are distinct observable layers."""
    excerpt = _excerpt()
    result = _result(
        excerpts=[excerpt],
        text=f"{excerpt.text} … {excerpt.text}",
        rendered_text=f"{excerpt.text} [p. 1 ¶1]",
        framed=f"<data>{excerpt.text}</data>",
        source_chars=len(excerpt.text),
        rendered_chars=len(excerpt.text) + 9,
        payload_chars=512,
    )
    # The excerpt keeps only the verbatim source range; joins/labels/framing live outside.
    assert result.excerpts[0].text == "abcd"
    assert "…" not in result.excerpts[0].text
    assert result.text != result.rendered_text != result.framed
    assert result.source_chars == 4
    assert result.rendered_chars != result.source_chars


def test_error_codes_stay_serializable(tmp_path: Path) -> None:
    """AC-3: PartialSearchError codes are closed and details survive JSON round-trips."""
    assert PartialSearchError.__mro__[1] is ValueError
    for code in sorted(ERROR_CODES):
        err = PartialSearchError(code, {"doc_id": "doc1", "limit": 12000})
        assert str(err).startswith(f"{code}: ")
        payload = json.loads(str(err).split(": ", 1)[1])
        assert payload == {"doc_id": "doc1", "limit": 12000}
        assert json.loads(json.dumps(err.details, ensure_ascii=False)) == err.details
    with pytest.raises(ValueError):
        PartialSearchError("not_a_code", {})
    log_dir = tmp_path / "artifacts" / "logs" / "FEAT-1028"
    log_dir.mkdir(parents=True)
    (log_dir / "partial_extraction_errors.json").write_text(
        json.dumps({code: PartialSearchError(code, {"limit": 1}).details for code in sorted(ERROR_CODES)}),
        encoding="utf-8",
    )


def _build_fixture_doc(
    pages: list[tuple[int, str]],
    *,
    doc_id: str = "book-x",
    doc_name: str = "BookX.pdf",
    flags_by_seq: dict[int, list[str]] | None = None,
) -> tuple[DocumentRevision, OffsetManifest]:
    """Build a verified v2 DocumentRevision and OffsetManifest from raw page texts (LF or CRLF)."""
    segments = segment_pages(pages)
    if flags_by_seq:
        for seg in segments:
            if seg.seq in flags_by_seq:
                seg.flags = list(flags_by_seq[seg.seq])
    by_page: dict[int, list[Segment]] = {}
    for seg in segments:
        assert seg.page is not None
        by_page.setdefault(seg.page, []).append(seg)
    units: list[CanonicalUnit] = []
    for page_no, raw_text in pages:
        page_segs = by_page.get(page_no, [])
        if not page_segs:
            units.append(
                CanonicalUnit(
                    unit_id=f"page:{page_no}",
                    page=page_no,
                    section=None,
                    text=raw_text,
                    spans=[],
                    blocks=[],
                )
            )
        else:
            units.append(_unit_from_text(f"page:{page_no}", raw_text, page=page_no, section=None, segments=page_segs))
    rev_id = canonical_revision_id(segments, units)
    revision = DocumentRevision(
        doc_id=doc_id,
        revision=rev_id,
        source=SourceInfo(name=doc_name, kind="pdf", pages=len(pages)),
        segmenter="v2",
        created_at="2026-12-14T00:00:00Z",
        segments=segments,
    )
    windows = [window for unit in units for window in _build_windows(unit)]
    manifest_id = _manifest_id(doc_id, rev_id, units, windows, None, None, None)
    manifest = OffsetManifest(
        doc_id=doc_id,
        revision=rev_id,
        manifest_id=manifest_id,
        units=units,
        windows=windows,
    )
    return revision, manifest


def _sample_page36() -> str:
    """Page 36 with non-prose blocks, Unicode outside BMP, and three prose paragraphs (>350 chars)."""
    return (
        "# Chapter 36: Provenance\n"
        "\n"
        "- list item one\n"
        "- list item two\n"
        "\n"
        "| col_a | col_b |\n"
        "|-------|-------|\n"
        "| 1     | 2     |\n"
        "\n"
        "```py\n"
        "x = 42\n"
        "```\n"
        "\n"
        "![Diagram](fig36.png)\n"
        "\n"
        "First prose paragraph with emoji 🦜 and combining a\u0301 marks for strict code-point offsets.\n"
        "\n"
        "Second prose paragraph adds padding so slice [125:300] spans canonical coordinates cleanly.\n"
        "\n"
        "Third prose prefix. Repeated evidence phrase! Middle gap. Repeated evidence phrase! Tail end."
    )


def test_exact_slice_strict_errors(tmp_path: Path) -> None:
    """Exact [125:300], empty slices and invalid ranges remain distinct (AC-1)."""
    page1 = "Repeated evidence phrase! Intro on page one."
    page2 = ""  # truly empty physical page
    page3 = "   \n\t\n  "  # whitespace-only physical page
    page36 = _sample_page36()
    assert len(page36) > 320

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        revision, manifest = _build_fixture_doc([(1, page1), (2, page2), (3, page3), (36, page36)])

        # Prove zero retrieval, embedding, or LLM calls during extract_range.
        def _forbid(*args, **kwargs):
            raise AssertionError("extract_range must never invoke search, embeddings, or LLM")

        mp.setattr(HybridPageIndexSearch, "search", _forbid)
        mp.setattr(HybridPageIndexSearch, "_vec_rank", _forbid)
        mp.setattr(NodeEmbeddingStore, "build_tree_matrix", _forbid)

        opts = PartialOptions(max_chars=4000)

        # Exact [125:300] code-point slice on page 36 (contains non-BMP emoji 🦜 and combining mark).
        res_slice = extract_range(
            manifest,
            revision,
            ExtractSelection(page=36, start=125, end=300),
            tree_name="lib",
            generation=4,
            options=opts,
        )
        assert res_slice.text == page36[125:300]
        assert len(res_slice.text) == 175
        assert res_slice.unit_length == len(page36)
        assert res_slice.paragraph_count == 3
        assert res_slice.truncated is False and res_slice.next_cursor is None
        assert len(res_slice.excerpts) == 1
        assert res_slice.excerpts[0].text == page36[125:300]
        assert (res_slice.excerpts[0].start, res_slice.excerpts[0].end) == (125, 300)

        # Non-BMP emoji code-point slice: 🦜 is 1 Python code point (not 2 UTF-16 units / 4 UTF-8 bytes).
        emoji_idx = page36.index("🦜")
        res_emoji = extract_range(
            manifest,
            revision,
            ExtractSelection(page=36, start=emoji_idx, end=emoji_idx + 1),
            tree_name="lib",
            generation=4,
            options=opts,
        )
        assert res_emoji.text == "🦜"
        assert res_emoji.source_chars == 1

        # Paragraph 3 on page 36 ignores heading, list, table, code, caption.
        res_p3 = extract_range(
            manifest,
            revision,
            ExtractSelection(page=36, paragraph=3),
            tree_name="lib",
            generation=4,
            options=opts,
        )
        expected_p3 = "Third prose prefix. Repeated evidence phrase! Middle gap. Repeated evidence phrase! Tail end."
        assert res_p3.text == expected_p3
        assert res_p3.unit_length == len(expected_p3)
        assert res_p3.paragraph_count == 3
        assert res_p3.excerpts[0].paragraph == 3
        assert page36[res_p3.excerpts[0].start : res_p3.excerpts[0].end] == expected_p3

        # Paragraph-local relative slice on paragraph 3.
        res_p3_sub = extract_range(
            manifest,
            revision,
            ExtractSelection(page=36, paragraph=3, start=20, end=45),
            tree_name="lib",
            generation=4,
            options=opts,
        )
        assert res_p3_sub.text == "Repeated evidence phrase!"
        assert res_p3_sub.unit_length == len(expected_p3)

        # Seq-relative slice against Segment.text.
        p3_seg = next(seg for seg in revision.segments if seg.text == expected_p3)
        res_seq = extract_range(
            manifest,
            revision,
            ExtractSelection(seq=p3_seg.seq, start=58, end=83),
            tree_name="lib",
            generation=4,
            options=opts,
        )
        assert res_seq.text == "Repeated evidence phrase!"
        assert res_seq.unit_length == len(p3_seg.text)
        assert res_seq.excerpts[0].reads[0].start == 58 and res_seq.excerpts[0].reads[0].end == 83

        # Valid empty slices: [0:0], end boundary [len:len], empty page 2, whitespace-only page 3.
        for sel in (
            ExtractSelection(page=36, start=0, end=0),
            ExtractSelection(page=36, start=len(page36), end=len(page36)),
            ExtractSelection(page=36, paragraph=3, start=0, end=0),
            ExtractSelection(page=36, paragraph=3, start=len(expected_p3), end=len(expected_p3)),
            ExtractSelection(seq=p3_seg.seq, start=0, end=0),
            ExtractSelection(page=2),
            ExtractSelection(page=2, start=0, end=0),
        ):
            empty_res = extract_range(manifest, revision, sel, tree_name="lib", generation=4, options=opts)
            assert empty_res.text == ""
            assert empty_res.rendered_text == ""
            assert empty_res.framed == ""
            assert empty_res.excerpts == []
            assert empty_res.source_chars == 0
            assert empty_res.rendered_chars == 0
            assert empty_res.truncated is False and empty_res.next_cursor is None

        # Whitespace-only page returns verbatim whitespace with zero citations and safe framing.
        ws_ledger = ReadLedger(budget_chars=1000, max_reads=10)
        ws_res = _extract_range_with_context(
            manifest,
            revision,
            ExtractSelection(page=3),
            tree_name="lib",
            generation=4,
            options=opts,
            ledger=ws_ledger,
        )
        assert ws_res.text == page3
        assert ws_res.excerpts[0].reads == []
        assert ws_res.excerpts[0].citations == []
        assert ws_res.excerpts[0].citation_urls == []
        assert ws_ledger.entries() == []
        assert ws_res.framed.startswith("<document_text ")

        # Strict error codes: out-of-range, page_not_found, paragraph_not_found, invalid seq.
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=36, start=0, end=len(page36) + 1),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "invalid_range"

        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=2, start=0, end=1),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "invalid_range"

        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=99),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "page_not_found"

        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=36, paragraph=4),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "paragraph_not_found"

        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(seq=999),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "invalid_selection"

        # Negative, inverted, bool/string coercion produce explicit PartialSearchError codes.
        for bad_kwargs, expected_code in (
            ({"page": True}, "invalid_selection"),
            ({"page": "36"}, "invalid_selection"),
            ({"page": 0}, "invalid_selection"),
            ({"page": 36, "paragraph": "3"}, "invalid_selection"),
            ({"page": 36, "start": -1, "end": 5}, "invalid_range"),
            ({"page": 36, "start": 10, "end": 5}, "invalid_range"),
            ({"page": 36, "start": True, "end": 5}, "invalid_range"),
            ({"page": 36, "start": "0", "end": 5}, "invalid_range"),
        ):
            with pytest.raises(PartialSearchError) as exc:
                _build_selection(**bad_kwargs)
            assert exc.value.code == expected_code
            # Also rejected if someone bypasses Pydantic via model_construct.
            bypassed = ExtractSelection.model_construct(**bad_kwargs)
            with pytest.raises(PartialSearchError) as exc2:
                extract_range(manifest, revision, bypassed, tree_name="lib", generation=4, options=opts)
            assert exc2.value.code == expected_code

        for bad_budget in (0, -10, True, "100"):
            with pytest.raises(PartialSearchError) as exc:
                _build_options(max_chars=bad_budget)
            assert exc.value.code == "invalid_budget"
        with pytest.raises(PartialSearchError) as exc:
            _build_options(max_chars=15000, server_limit=12000)
        assert exc.value.code == "invalid_budget"

        # Revision mismatch and tampered manifest_id are rejected.
        other_rev = revision.model_copy(update={"revision": "0" * 16})
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                other_rev,
                ExtractSelection(page=36, paragraph=3),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "revision_mismatch"

        tampered_manifest = manifest.model_copy(update={"manifest_id": "f" * 64})
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                tampered_manifest,
                revision,
                ExtractSelection(page=36, paragraph=3),
                tree_name="lib",
                generation=4,
                options=opts,
            )
        assert exc.value.code == "source_map_mismatch"

    assert tmp_path.exists()


def test_exact_citations_after_clipping(tmp_path: Path) -> None:
    """Repeated text cites only the selected final offsets and pages (AC-2)."""
    page1 = "Repeated evidence phrase! Only on page one."
    page36 = _sample_page36()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        # Flag the first prose paragraph on page 36 as injection to verify propagation.
        segs_preview = segment_pages([(1, page1), (36, page36)])
        p1_p36_seq = next(s.seq for s in segs_preview if s.text.startswith("First prose paragraph"))
        p3_p36_seq = next(s.seq for s in segs_preview if s.text.startswith("Third prose prefix"))
        revision, manifest = _build_fixture_doc(
            [(1, page1), (36, page36)],
            flags_by_seq={p1_p36_seq: ["injection", "scanned"]},
        )

        # Select ONLY the SECOND occurrence of "Repeated evidence phrase!" on page 36 paragraph 3.
        p3_text = revision.segments[p3_p36_seq].text
        first_occ = p3_text.index("Repeated evidence phrase!")
        second_occ = p3_text.index("Repeated evidence phrase!", first_occ + 1)
        assert second_occ > first_occ

        ledger = ReadLedger(budget_chars=10_000, max_reads=10)
        res = _extract_range_with_context(
            manifest,
            revision,
            ExtractSelection(page=36, paragraph=3, start=second_occ, end=second_occ + len("Repeated evidence phrase!")),
            tree_name="lib",
            generation=2,
            options=PartialOptions(max_chars=4000),
            ledger=ledger,
        )
        assert res.text == "Repeated evidence phrase!"
        assert len(res.excerpts) == 1
        excerpt = res.excerpts[0]
        assert len(excerpt.citations) == 1
        cite = excerpt.citations[0]
        assert cite.page == 36
        assert cite.seq == p3_p36_seq
        assert cite.start == second_occ
        assert cite.end == second_occ + len("Repeated evidence phrase!")
        assert cite.ordinal == revision.segments[p3_p36_seq].ordinal  # legacy ordinal preserved
        assert cite.label == "p. 36 ¶3"  # v2 prose paragraph label
        assert excerpt.citation_urls == [None]  # default URL is null
        # Exact ledger ranges: page 1 (seq 0) untouched; only the second occurrence on p3_p36_seq recorded!
        assert ledger.covered(revision.doc_id, revision.revision, 0) == []
        assert ledger.covered(revision.doc_id, revision.revision, p3_p36_seq) == [
            (second_occ, second_occ + len("Repeated evidence phrase!"))
        ]

        # Whitespace-only slice between blocks produces zero citations and zero ledger entries.
        gap_start = page36.index("First prose paragraph") - 2
        assert page36[gap_start : gap_start + 2] == "\n\n"
        gap_ledger = ReadLedger(budget_chars=1000, max_reads=10)
        gap_res = _extract_range_with_context(
            manifest,
            revision,
            ExtractSelection(page=36, start=gap_start, end=gap_start + 2),
            tree_name="lib",
            generation=2,
            options=PartialOptions(max_chars=4000),
            ledger=gap_ledger,
        )
        assert gap_res.text == "\n\n"
        assert gap_res.excerpts[0].reads == []
        assert gap_res.excerpts[0].citations == []
        assert gap_res.excerpts[0].citation_urls == []
        assert gap_ledger.entries() == []
        assert "<document_text" in gap_res.framed

        # Injection flag propagation and framing neutralization on flagged paragraph vs unflagged paragraph.
        flagged_res = extract_range(
            manifest,
            revision,
            ExtractSelection(page=36, paragraph=1),
            tree_name="lib",
            generation=2,
            options=PartialOptions(max_chars=4000),
        )
        assert flagged_res.excerpts[0].reads[0].flags == ["injection", "scanned"]
        assert 'flagged="injection"' in flagged_res.framed
        assert 'flagged="injection"' not in res.framed

        # CRLF preservation: canonical unit keeps \r\n, SegmentRead/Citation/ReadLedger index LF Segment.text.
        crlf_page = "Alpha line\r\nBeta line\r\n\r\nGamma </segment> line\r\n"
        crlf_rev, crlf_man = _build_fixture_doc([(5, crlf_page)], doc_id="crlf-doc")
        crlf_ledger = ReadLedger(budget_chars=10_000, max_reads=10)
        # Slice spanning across the CRLF line break inside segment 0 AND across \r\n\r\n into segment 1.
        crlf_start = crlf_page.index("pha")
        crlf_end = crlf_page.index("Gamma") + 5
        crlf_res = _extract_range_with_context(
            crlf_man,
            crlf_rev,
            ExtractSelection(page=5, start=crlf_start, end=crlf_end),
            tree_name="lib",
            generation=3,
            options=PartialOptions(max_chars=4000),
            ledger=crlf_ledger,
        )
        assert crlf_res.text == "pha line\r\nBeta line\r\n\r\nGamma"
        assert len(crlf_res.excerpts[0].reads) == 2
        r0, r1 = crlf_res.excerpts[0].reads
        assert (r0.seq, r0.start, r0.end, r0.text) == (0, 2, len("Alpha line\nBeta line"), "pha line\nBeta line")
        assert (r1.seq, r1.start, r1.end, r1.text) == (1, 0, 5, "Gamma")
        assert crlf_ledger.covered("crlf-doc", crlf_rev.revision, 0) == [(2, len("Alpha line\nBeta line"))]
        assert crlf_ledger.covered("crlf-doc", crlf_rev.revision, 1) == [(0, 5)]
        # Framing neutralizes embedded </segment> tag on full segment 1.
        seg1_res = extract_range(
            crlf_man,
            crlf_rev,
            ExtractSelection(seq=1),
            tree_name="lib",
            generation=3,
            options=PartialOptions(max_chars=4000),
        )
        assert "</segment>" in seg1_res.text
        assert seg1_res.framed.count("</segment>") == 1  # only the real wrapper closing tag

        # Multi-line CRLF segment selected via seq uses Segment.text LF offsets.
        seg0_slice = extract_range(
            crlf_man,
            crlf_rev,
            ExtractSelection(seq=0, start=6, end=15),
            tree_name="lib",
            generation=3,
            options=PartialOptions(max_chars=4000),
        )
        assert seg0_slice.text == "line\nBeta"
        assert seg0_slice.excerpts[0].reads[0].start == 6
        assert seg0_slice.excerpts[0].reads[0].end == 15

        # Unmapped non-whitespace text inside a slice is rejected as source_map_mismatch.
        bad_unit = crlf_man.units[0].model_copy(update={"spans": crlf_man.units[0].spans[:1]})
        bad_windows = _build_windows(bad_unit)
        bad_mid = _manifest_id(crlf_man.doc_id, crlf_man.revision, [bad_unit], bad_windows, None, None, None)
        bad_man = OffsetManifest(
            doc_id=crlf_man.doc_id,
            revision=crlf_man.revision,
            manifest_id=bad_mid,
            units=[bad_unit],
            windows=bad_windows,
        )
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                bad_man,
                crlf_rev,
                ExtractSelection(page=5, start=0, end=len(crlf_page)),
                tree_name="lib",
                generation=3,
                options=PartialOptions(max_chars=4000),
            )
        assert exc.value.code == "source_map_mismatch"

        # URL hygiene and cost recomputation when private composition helper supplies source_url.
        assert _format_citation_url("https://example.org/book.pdf#old=1", 36) == "https://example.org/book.pdf#page=36"
        assert (
            _format_citation_url("https://example.org/book.pdf?v=2#a", 36) == "https://example.org/book.pdf?v=2#page=36"
        )
        assert _format_citation_url("https://user:secret@example.org/book.pdf", 36) is None
        assert _format_citation_url("file:///etc/passwd", 36) is None
        assert _format_citation_url("/home/user/private.pdf", 36) is None
        assert _format_citation_url(None, 36) is None

        url_res = _extract_range_with_context(
            manifest,
            revision,
            ExtractSelection(page=36, paragraph=3, start=second_occ, end=second_occ + len("Repeated evidence phrase!")),
            tree_name="lib",
            generation=2,
            options=PartialOptions(max_chars=4000),
            source_url="https://example.org/book.pdf#intro",
        )
        assert url_res.excerpts[0].citation_urls == ["https://example.org/book.pdf#page=36"]
        assert "https://example.org/book.pdf#page=36" in url_res.rendered_text
        assert url_res.rendered_chars == len(url_res.rendered_text)
        assert url_res.rendered_chars > res.rendered_chars  # presentation cost recomputed for URL

    assert tmp_path.exists()


def test_budget_and_cursor_progress(tmp_path: Path) -> None:
    """Exact slices stay atomic and whole-unit continuation always progresses (AC-3, AC-4)."""
    page1 = (
        "# Heading One\n"
        "\n"
        "Alpha block short sentence.\n"
        "\n"
        "Beta block is deliberately longer so it exceeds a tight continuation budget until raised by the caller.\n"
        "\n"
        "Gamma block final sentence."
    )
    page2 = "Second page content."

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        revision, manifest = _build_fixture_doc([(1, page1), (2, page2)], doc_id="doc-budget")

        # 1. Exact slice budget counts presentation (rendered_chars > source_chars) with no 500-char floor.
        full_slice = extract_range(
            manifest,
            revision,
            ExtractSelection(page=1, start=0, end=40),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=300),
        )
        assert full_slice.source_chars == 40
        assert full_slice.rendered_chars == len(full_slice.rendered_text) > full_slice.source_chars
        # Verify payload_chars matches compact JSON (ensure_ascii=False) excluding payload_chars itself.
        dumped = full_slice.model_dump(mode="json")
        dumped.pop("payload_chars")
        expected_payload_chars = len(json.dumps(dumped, ensure_ascii=False, separators=(",", ":")))
        assert full_slice.payload_chars == expected_payload_chars

        # Setting max_chars == source_chars (40) is below rendered_chars -> budget_too_small (never clips!).
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1, start=0, end=40),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=40),
            )
        assert exc.value.code == "budget_too_small"
        assert exc.value.details["required_chars"] == full_slice.rendered_chars
        assert "server_limit" in exc.value.details

        # Setting max_chars == required_chars (well below legacy 500!) succeeds cleanly.
        exact_fit = extract_range(
            manifest,
            revision,
            ExtractSelection(page=1, start=0, end=40),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=full_slice.rendered_chars),
        )
        assert exact_fit.text == page1[0:40]
        assert exact_fit.rendered_chars == full_slice.rendered_chars

        # 2. Atomic block larger than budget raises budget_too_small immediately (no stalled cursor).
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=10),
            )
        assert exc.value.code == "budget_too_small"
        assert exc.value.details["required_chars"] > 10

        # 3. Whole-page continuation by complete blocks with bounded ps1: cursor.
        # Pick a budget that fits Block 0 + Block 1, stops before oversized Block 2.
        part1 = extract_range(
            manifest,
            revision,
            ExtractSelection(page=1),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=110),
        )
        assert part1.truncated is True
        assert part1.next_cursor is not None
        assert part1.next_cursor.startswith("ps1:")
        assert len(part1.next_cursor.encode("utf-8")) <= 8192
        assert [e.text for e in part1.excerpts] == ["# Heading One", "Alpha block short sentence."]
        assert "…" in part1.text
        assert part1.rendered_chars <= 110

        # Continuing at the same budget (110) cannot fit oversized Block 2 -> budget_too_small (never stalls!).
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=110),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "budget_too_small"
        needed_for_beta = exc.value.details["required_chars"]
        assert needed_for_beta > 110

        # Reducing budget on continuation is rejected with cursor_mismatch.
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=100),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # Increasing budget on continuation IS allowed and advances through Block 2 -> Block 3.
        part2 = extract_range(
            manifest,
            revision,
            ExtractSelection(page=1),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=needed_for_beta),
            cursor=part1.next_cursor,
        )
        assert [e.text for e in part2.excerpts] == [
            "Beta block is deliberately longer so it exceeds a tight continuation budget until raised by the caller."
        ]
        assert part2.truncated is True and part2.next_cursor is not None

        part3 = extract_range(
            manifest,
            revision,
            ExtractSelection(page=1),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=needed_for_beta),
            cursor=part2.next_cursor,
        )
        assert [e.text for e in part3.excerpts] == ["Gamma block final sentence."]
        assert part3.truncated is False and part3.next_cursor is None

        # When server_limit is below the next block's rendered cost, no impossible cursor is emitted.
        capped = _extract_range_with_context(
            manifest,
            revision,
            ExtractSelection(page=1),
            tree_name="tree1",
            generation=10,
            options=PartialOptions(max_chars=110),
            server_limit=120,
        )
        assert capped.truncated is True
        assert capped.next_cursor is None
        assert "next_block_exceeds_server_limit" in capped.diagnostics

        # 4. Cursor validation rejects stale generation, revision, manifest, selection, legacy, tampered, >8KiB.
        # Different generation
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=11,
                options=PartialOptions(max_chars=500),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # Different selection (page 2 instead of page 1)
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=2),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=500),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # Different revision / manifest
        rev_b, man_b = _build_fixture_doc([(1, page1 + "\n\nExtra."), (2, page2)], doc_id="doc-budget")
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                man_b,
                rev_b,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=500),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # Legacy cursor rejected
        legacy_cursor = f"doc-budget@{revision.revision}#0+10"
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=500),
                cursor=legacy_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # Tampered cursor payload (altered position / injected field) rejected without leaking paths/text.
        raw_body = part1.next_cursor[len("ps1:") :]
        decoded = json.loads(base64.urlsafe_b64decode(raw_body + "=" * ((-len(raw_body)) % 4)).decode("utf-8"))
        assert "Beta block" not in json.dumps(decoded)
        assert str(tmp_path) not in json.dumps(decoded)
        decoded_tampered = dict(decoded, pos=99)
        tampered_b64 = (
            base64.urlsafe_b64encode(json.dumps(decoded_tampered).encode("utf-8")).decode("ascii").rstrip("=")
        )
        tampered_cursor = f"ps1:{tampered_b64}"
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=500),
                cursor=tampered_cursor,
            )
        assert exc.value.code == "cursor_mismatch"
        assert "Beta block" not in str(exc.value)
        assert str(tmp_path) not in str(exc.value)

        # Oversized cursor (> 8 KiB) rejected cleanly without echoing payload.
        oversized_cursor = "ps1:" + ("A" * 9000)
        with pytest.raises(PartialSearchError) as exc:
            extract_range(
                manifest,
                revision,
                ExtractSelection(page=1),
                tree_name="tree1",
                generation=10,
                options=PartialOptions(max_chars=500),
                cursor=oversized_cursor,
            )
        assert exc.value.code == "cursor_mismatch"
        assert exc.value.details.get("limit") == 8192
        assert "AAAA" not in str(exc.value)

    assert tmp_path.exists()


def _hits_for_text(manifest: OffsetManifest, needle: str) -> list[FragmentHit]:
    """Verified hits for every window whose canonical text contains ``needle``."""
    hits: list[FragmentHit] = []
    for window in manifest.windows:
        unit = next(u for u in manifest.units if u.unit_id == window.unit_id)
        if needle in unit.text[window.start : window.end]:
            hits.append(
                FragmentHit(
                    doc_id=manifest.doc_id,
                    manifest_id=manifest.manifest_id,
                    window_id=window.window_id,
                    score=1.0,
                    signals=["lexical"],
                )
            )
    return hits


def test_structural_boundaries(tmp_path: Path) -> None:
    """True separators and two distant mentions preserve complete prose (AC-1, AC-2)."""
    page1 = (
        "---\n"
        "title: Frontmatter --- stays\n"
        "---\n"
        "\n"
        "Setext Title\n"
        "------------\n"
        "\n"
        "```\n"
        "code --- inside fence\n"
        "```\n"
        "\n"
        "| a | b |\n"
        "| --- | --- |\n"
        "| 1 | 2 |\n"
        "\n"
        "Alpha topic mentions the needle once here.\n"
        "\n"
        "---\n"
        "\n"
        "Beta filler prose without the term.\n"
        "\n"
        "Gamma topic has the needle again at the end."
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        revision, manifest = _build_fixture_doc([(1, page1)], doc_id="doc-structural")
        unit = manifest.units[0]
        all_seqs = {segment.seq for segment in revision.segments}

        # --- inside frontmatter, fences, Setext underlines and tables never splits a topic;
        # only the standalone --- between prose blocks is a true thematic separator.
        topics = _topic_ranges(unit)
        assert len(topics) == 2
        sep_offset = page1.index("\n---\n", page1.index("Alpha topic")) + 1
        assert topics[0] == (0, sep_offset)
        assert topics[1] == (sep_offset, len(page1))
        assert page1[:sep_offset].count("---") >= 3  # frontmatter x2 + Setext/table dashes stay prose

        hits = _hits_for_text(manifest, "needle")
        assert len(hits) == 2
        result = select_excerpts(
            manifest,
            revision,
            hits,
            tree_name="lib",
            generation=1,
            eligible_seqs=all_seqs,
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
        )
        evidence = [excerpt for excerpt in result.excerpts if excerpt.role == "evidence"]
        assert len(evidence) == 2
        # Two distant mentions: two excerpts in document order, joined by presentation-only ….
        assert evidence[0].start < evidence[1].start
        assert "needle" in evidence[0].text and "needle" in evidence[1].text
        assert "…" in result.text
        assert "…" not in evidence[0].text and "…" not in evidence[1].text
        # The true separator splits topics: no excerpt crosses it.
        for excerpt in evidence:
            assert not (excerpt.start < sep_offset < excerpt.end)
        # Every excerpt is verbatim canonical text with citations from its final range.
        for excerpt in result.excerpts:
            assert excerpt.text == unit.text[excerpt.start : excerpt.end]
            for citation in excerpt.citations:
                segment = next(s for s in revision.segments if s.seq == citation.seq)
                assert segment.text[citation.start : citation.end] == citation.excerpt
        assert result.truncated is False and result.next_cursor is None

        # A giant paragraph with decimals falls back to safe sentences; decimals never split.
        decimal_page = (
            "Intro 3.14 keeps its decimal together and never splits mid number. "
            "Second sentence also mentions the needle clearly. "
            "Third sentence closes the paragraph safely."
        )
        dec_revision, dec_manifest = _build_fixture_doc([(1, decimal_page)], doc_id="doc-decimal")
        dec_hits = _hits_for_text(dec_manifest, "needle")
        dec_result = select_excerpts(
            dec_manifest,
            dec_revision,
            dec_hits,
            tree_name="lib",
            generation=1,
            eligible_seqs={segment.seq for segment in dec_revision.segments},
            options=PartialOptions(max_chars=12000, max_passage_chars=100, max_fragments=3),
        )
        dec_texts = [excerpt.text for excerpt in dec_result.excerpts]
        assert dec_result.truncated and dec_result.next_cursor, "sentences beyond the passage budget continue"
        dec_cursor = dec_result.next_cursor
        for _ in range(10):
            if dec_cursor is None:
                break
            dec_page = select_excerpts(
                dec_manifest,
                dec_revision,
                dec_hits,
                tree_name="lib",
                generation=1,
                eligible_seqs={segment.seq for segment in dec_revision.segments},
                options=PartialOptions(max_chars=12000, max_passage_chars=100, max_fragments=3),
                cursor=dec_cursor,
            )
            assert dec_page.excerpts, "continuation always makes progress"
            dec_texts.extend(excerpt.text for excerpt in dec_page.excerpts)
            dec_cursor = dec_page.next_cursor
        assert dec_cursor is None
        assert any("needle" in text for text in dec_texts)
        assert all("3.1" not in text or "3.14" in text for text in dec_texts)
        assert all(text.endswith((".", "?", "!")) for text in dec_texts)

        # A paragraph with no safe punctuation boundary stays atomic (no mid-word cut).
        atomic_page = "needle " + ("x" * 200)
        atomic_revision, atomic_manifest = _build_fixture_doc([(1, atomic_page)], doc_id="doc-atomic")
        atomic_hits = _hits_for_text(atomic_manifest, "needle")
        with pytest.raises(PartialSearchError) as atomic_error:
            select_excerpts(
                atomic_manifest,
                atomic_revision,
                atomic_hits,
                tree_name="lib",
                generation=1,
                eligible_seqs={segment.seq for segment in atomic_revision.segments},
                options=PartialOptions(max_chars=12000, max_passage_chars=50, max_fragments=3),
            )
        assert atomic_error.value.code == "budget_too_small"
        assert atomic_error.value.details["required_chars"] > 50

    assert tmp_path.exists()


def test_table_header_provenance(tmp_path: Path) -> None:
    """Complete rows and repeated headers retain separate source ranges (AC-1, AC-2, AC-3)."""
    header_line = "| Item | Value |"
    align_line = "| --- | --- |"
    filler_rows = [f"| filler row number {i:02d} | {i} |" for i in range(6)]
    needle_row = "| needle row with its own complete content kept whole | 99 |"
    page1 = "\n".join([header_line, align_line, *filler_rows, needle_row])
    flattened = "| 3.14 | 2.71 | needle |"

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        revision, manifest = _build_fixture_doc([(1, page1)], doc_id="doc-table")
        unit = manifest.units[0]
        table_block = next(block for block in unit.blocks if block.kind == "table")
        assert table_block.header_ranges  # recognized table keeps its real header rows

        # A small recognized table that fits the passage budget keeps complete rows with
        # the header inside the evidence span (no separate header excerpt needed).
        small = select_excerpts(
            manifest,
            revision,
            _hits_for_text(manifest, "needle row"),
            tree_name="lib",
            generation=1,
            eligible_seqs={segment.seq for segment in revision.segments},
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
        )
        assert [excerpt.role for excerpt in small.excerpts] == ["evidence"]
        assert small.excerpts[0].text == page1  # complete rows, header included in the span

        # An oversized recognized table falls back to complete rows and keeps the real
        # header rows as separate table_header spans (never invented). Hits only identify
        # windows, so rows follow in document order and continuation reaches the rest.
        whole_hit = _hits_for_text(manifest, "needle row")
        eligible = {segment.seq for segment in revision.segments}
        options = PartialOptions(max_chars=12000, max_passage_chars=200, max_fragments=10)
        result = select_excerpts(
            manifest, revision, whole_hit, tree_name="lib", generation=1, eligible_seqs=eligible, options=options
        )
        headers = [excerpt for excerpt in result.excerpts if excerpt.role == "table_header"]
        evidence = [excerpt for excerpt in result.excerpts if excerpt.role == "evidence"]
        # The recognized table's real header rows (header + alignment) are separate spans.
        assert [h.text for h in headers] == [header_line, align_line]
        assert evidence, "complete rows follow the header rows"
        header = headers[0]
        # Header and rows keep separate, non-overlapping source ranges with their own citations.
        assert all(headers[-1].end <= row.start for row in evidence)
        assert all(row.text.startswith("| ") and row.text.endswith(" |") and "\n" not in row.text for row in evidence)
        assert header.citations and evidence[0].citations
        header_cite = header.citations[0]
        row_cite = evidence[0].citations[0]
        assert (header_cite.start, header_cite.end) != (row_cite.start, row_cite.end)
        assert header_cite.excerpt == revision.segments[header_cite.seq].text[header_cite.start : header_cite.end]
        # The header excerpt is rendered with its role label, counted in the presentation budget.
        assert "[table_header]" in result.rendered_text
        assert result.rendered_chars == len(result.rendered_text)
        assert result.truncated and result.next_cursor

        # Continuation advances monotonically and finally delivers the needle row whole.
        seen_rows = [excerpt.text for excerpt in evidence]
        last_start = evidence[-1].start
        cursor = result.next_cursor
        for _ in range(20):
            if cursor is None:
                break
            page = select_excerpts(
                manifest,
                revision,
                whole_hit,
                tree_name="lib",
                generation=1,
                eligible_seqs=eligible,
                options=options,
                cursor=cursor,
            )
            assert page.excerpts, "a continuation page always makes progress"
            assert page.excerpts[0].start > last_start
            last_start = page.excerpts[-1].start
            seen_rows.extend(excerpt.text for excerpt in page.excerpts if excerpt.role == "evidence")
            cursor = page.next_cursor
        assert cursor is None
        assert needle_row in seen_rows

        # A flattened pseudo-table (no valid alignment row) never gets an invented header.
        flat_revision, flat_manifest = _build_fixture_doc([(1, flattened)], doc_id="doc-flat")
        flat_hits = _hits_for_text(flat_manifest, "needle")
        flat_result = select_excerpts(
            flat_manifest,
            flat_revision,
            flat_hits,
            tree_name="lib",
            generation=1,
            eligible_seqs={segment.seq for segment in flat_revision.segments},
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
        )
        assert all(excerpt.role == "evidence" for excerpt in flat_result.excerpts)
        assert [excerpt.text for excerpt in flat_result.excerpts] == [flattened]

    assert tmp_path.exists()


def test_filtered_excerpt_progress(tmp_path: Path) -> None:
    """Expansion cannot cross permissions and never returns a stuck cursor (AC-1, AC-4)."""
    page1 = (
        "Alpha needle topic opens the document.\n"
        "\n"
        "---\n"
        "\n"
        "Beta restricted filler.\n"
        "\n"
        "Gamma needle topic closes the document."
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))
        revision, manifest = _build_fixture_doc([(1, page1)], doc_id="doc-filtered")
        unit = manifest.units[0]
        all_seqs = {segment.seq for segment in revision.segments}
        hits = _hits_for_text(manifest, "needle")
        assert len(hits) == 2

        # Expansion stays inside eligible_seqs: the second topic touches a non-eligible
        # segment, so its hit cannot expand across ownership into the full topic.
        gamma_seqs = {span.seq for span in unit.spans if span.unit_start >= unit.text.index("Gamma needle")}
        restricted = all_seqs - gamma_seqs
        filtered = select_excerpts(
            manifest,
            revision,
            hits,
            tree_name="lib",
            generation=5,
            eligible_seqs=restricted,
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
        )
        gamma_start = unit.text.index("Gamma needle")
        for excerpt in filtered.excerpts:
            # No range crosses into the non-eligible topic; the hit degrades to its window.
            assert excerpt.end <= gamma_start or excerpt.start >= gamma_start
            if "Gamma" in excerpt.text:
                window = next(w for w in manifest.windows if w.start == excerpt.start)
                assert (excerpt.start, excerpt.end) == (window.start, window.end)
        assert any("needle" in excerpt.text for excerpt in filtered.excerpts)

        # Unknown eligible seqs are rejected instead of silently widening permissions.
        with pytest.raises(PartialSearchError) as exc:
            select_excerpts(
                manifest,
                revision,
                hits,
                tree_name="lib",
                generation=5,
                eligible_seqs={10**6},
                options=PartialOptions(max_chars=12000),
            )
        assert exc.value.code == "invalid_selection"

        # Deterministic multi-hit budget: the first response stops before the candidate
        # that does not fit and exposes a cursor bound to selection/configuration.
        opts = PartialOptions(max_chars=150, max_passage_chars=4000, max_fragments=3)
        part1 = select_excerpts(
            manifest,
            revision,
            hits,
            tree_name="lib",
            generation=5,
            eligible_seqs=all_seqs,
            options=opts,
        )
        assert part1.truncated is True
        assert part1.next_cursor is not None and part1.next_cursor.startswith("ps1:")
        assert part1.rendered_chars <= 150
        delivered_1 = [(excerpt.start, excerpt.end) for excerpt in part1.excerpts]

        # Increasing the budget on continuation resumes the previous selection without
        # omitting or repeating evidence (no cursor drift).
        part2 = select_excerpts(
            manifest,
            revision,
            hits,
            tree_name="lib",
            generation=5,
            eligible_seqs=all_seqs,
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
            cursor=part1.next_cursor,
        )
        assert part2.truncated is False and part2.next_cursor is None
        delivered_2 = [(excerpt.start, excerpt.end) for excerpt in part2.excerpts]
        assert not set(delivered_1) & set(delivered_2)  # nothing repeated
        full = select_excerpts(
            manifest,
            revision,
            hits,
            tree_name="lib",
            generation=5,
            eligible_seqs=all_seqs,
            options=PartialOptions(max_chars=12000, max_passage_chars=4000, max_fragments=3),
        )
        delivered_full = [(excerpt.start, excerpt.end) for excerpt in full.excerpts]
        assert sorted(delivered_1 + delivered_2) == delivered_full  # nothing omitted

        # A cursor bound to another selection/configuration is rejected, never reinterpreted.
        with pytest.raises(PartialSearchError) as exc:
            select_excerpts(
                manifest,
                revision,
                hits[:1],
                tree_name="lib",
                generation=5,
                eligible_seqs=all_seqs,
                options=PartialOptions(max_chars=12000),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"
        with pytest.raises(PartialSearchError) as exc:
            select_excerpts(
                manifest,
                revision,
                hits,
                tree_name="lib",
                generation=5,
                eligible_seqs=all_seqs,
                options=PartialOptions(max_chars=100),
                cursor=part1.next_cursor,
            )
        assert exc.value.code == "cursor_mismatch"

        # A single minimum unit larger than the budget fails explicitly with required_chars.
        with pytest.raises(PartialSearchError) as exc:
            select_excerpts(
                manifest,
                revision,
                hits,
                tree_name="lib",
                generation=5,
                eligible_seqs=all_seqs,
                options=PartialOptions(max_chars=10),
            )
        assert exc.value.code == "budget_too_small"
        assert exc.value.details["required_chars"] > 10

    assert tmp_path.exists()
