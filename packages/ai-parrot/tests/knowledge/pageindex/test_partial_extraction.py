"""Strict selections, exact evidence, and structural partial extraction (FEAT-1028, TASK-6448)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.partial import (
    ERROR_CODES,
    Excerpt,
    ExtractSelection,
    FragmentHit,
    PartialOptions,
    PartialResult,
    PartialSearchError,
)
from parrot.knowledge.pageindex.segments import SegmentAddress, SegmentRead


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
