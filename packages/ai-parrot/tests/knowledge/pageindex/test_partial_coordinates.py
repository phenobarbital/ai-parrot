"""Coordinate provenance and legacy segmentation regressions (FEAT-1028, TASK-6446)."""

import pytest

from parrot.knowledge.pageindex.partial import (
    PartialSearchError,
    build_offset_manifest,
    canonical_revision_id,
    _units_from_pages,
    _units_from_revision,
)
from parrot.knowledge.pageindex.segments import (
    DocumentRevision,
    SourceInfo,
    revision_id,
    segment_pages,
    segment_text,
    split_blocks,
    split_blocks_with_spans,
)

@pytest.fixture(autouse=True)
def _stub_tiktoken(monkeypatch):
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda t, model="gpt-4o": max(1, len(t)))


def _assert_pieces(markdown: str) -> None:
    """Every piece of every block satisfies the exact source/block slice contract."""
    for _kind, text, _level, pieces in split_blocks_with_spans(markdown):
        assert pieces, "every block carries at least one map piece"
        for original_start, original_end, block_start, block_end in pieces:
            assert 0 <= original_start <= original_end <= len(markdown)
            assert 0 <= block_start <= block_end <= len(text)
            assert original_end - original_start == block_end - block_start
            assert markdown[original_start:original_end] == text[block_start:block_end]


def test_canonical_span_roundtrip() -> None:
    """Repeated text, CRLF and Unicode retain exact source/block pieces (AC-1)."""
    markdown = (
        "# Título\r\n"
        "\r\n"
        "Same line.\r\n"
        "Same line.\r\n"
        "\r\n"
        "Emoji 🦜 and combining a\u0301 e\u0301.\n"
        "trailing spaces   \n"
        "\n"
        "Same line.\n"
    )
    _assert_pieces(markdown)
    blocks = split_blocks_with_spans(markdown)
    assert [kind for kind, _, _, _ in blocks] == ["heading", "paragraph", "paragraph", "paragraph"]
    # CRLF normalization is represented by pieces: the heading piece ends before the dropped "\r".
    kind, text, level, pieces = blocks[0]
    assert (kind, text, level) == ("heading", "# Título", 1)
    assert markdown[pieces[0][0] : pieces[0][1]] == "# Título"
    assert markdown[pieces[0][1]] == "\r"  # the normalized CR is excluded from the piece
    assert pieces[0][2] == 0 and pieces[0][3] == len(text)  # the piece covers the whole block text
    # Repeated lines are located by traversal offsets, not by str.find.
    repeated = [b for b in blocks if b[1] == "Same line.\nSame line."]
    assert len(repeated) == 1
    first_span = repeated[0][3][0][:2]
    second_span = repeated[0][3][1][:2]
    assert first_span[0] < second_span[0]
    assert markdown[first_span[0] : first_span[1]] == markdown[second_span[0] : second_span[1]] == "Same line."
    assert repeated[0][3][0][2:] == (0, 10) and repeated[0][3][1][2:] == (11, 21)
    # Unicode code points map one-to-one between source and block.
    emoji = blocks[2]
    assert emoji[1] == "Emoji 🦜 and combining a\u0301 e\u0301.\ntrailing spaces   "
    _assert_pieces("a\u0301\n\n🦜🦜\n\na\u0301")


def test_legacy_split_projection() -> None:
    """Projection preserves all legacy block outputs and addresses (AC-2, AC-3)."""
    page = (
        "# Title\n"
        "\n"
        "Intro para.\n"
        "\n"
        "```py\n"
        "x = 1\n"
        "\n"
        "y = 2\n"
        "```\n"
        "\n"
        "| a | b |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
        "\n"
        "- one\n"
        "  continued\n"
        "- two\n"
        "\n"
        "![fig](a.png)\n"
        "\n"
        "~~~\n"
        "unclosed fence\n"
    )
    blocks = split_blocks(page)
    assert [k for k, _, _ in blocks] == ["heading", "paragraph", "code", "table", "list", "caption", "code"]
    assert blocks[0][2] == 1
    assert blocks[2][1] == "```py\nx = 1\n\ny = 2\n```"
    assert blocks[3][1] == "| a | b |\n|---|---|\n| 1 | 2 |"
    assert blocks[4][1] == "- one\n  continued\n- two"
    assert blocks[5][1] == "![fig](a.png)"
    assert blocks[6][1] == "~~~\nunclosed fence"
    # The projection is exactly the span parser without its pieces.
    assert blocks == [(kind, text, level) for kind, text, level, _ in split_blocks_with_spans(page)]
    _assert_pieces(page)
    # seq, ordinal, section and revision identity are unchanged.
    segs = segment_pages([(1, "A.\n\nB."), (2, ""), (3, "C.")])
    assert [(s.seq, s.page, s.ordinal) for s in segs] == [(0, 1, 0), (1, 1, 1), (2, 3, 0)]
    sectioned = segment_text("One.\n\nTwo.", ["Setup", "Install"], seq_start=5)
    assert [(s.seq, s.page, s.ordinal, s.section) for s in sectioned] == [
        (5, None, 0, ["Setup", "Install"]),
        (6, None, 1, ["Setup", "Install"]),
    ]
    assert revision_id(segment_pages([(1, "A.\n\nB.")])) == revision_id(segment_pages([(7, "A.\n\nB.")]))
    assert len(revision_id(segs)) == 16
    # Empty and whitespace-only inputs stay empty.
    assert split_blocks("") == [] and split_blocks_with_spans("") == []
    assert split_blocks(" \n\t\n") == [] and split_blocks_with_spans(" \n\t\n") == []


def _make_revision(doc_id: str, segments) -> DocumentRevision:
    """Build a minimal DocumentRevision for coordinate tests."""
    return DocumentRevision(
        doc_id=doc_id,
        revision="r1",
        source=SourceInfo(name="test", kind="pdf"),
        created_at="2024-01-01T00:00:00Z",
        segments=segments,
    )


def test_page_paragraph_mapping() -> None:
    """Physical page 36 exposes only prose ordinals and retains empty pages (AC-1)."""
    page36 = (
        "# Chapter Title\n"
        "\n"
        "First prose paragraph.\n"
        "\n"
        "- item one\n"
        "- item two\n"
        "\n"
        "| a | b |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
        "\n"
        "```py\n"
        "x = 1\n"
        "```\n"
        "\n"
        "![caption](img.png)\n"
        "\n"
        "Second prose paragraph.\n"
        "\n"
        "Third prose paragraph.\n"
    )
    segs = segment_pages([(36, page36)])
    rev = _make_revision("doc1", segs)
    units = _units_from_revision(rev)
    assert len(units) == 1
    unit = units[0]
    assert unit.unit_id == "page:36"
    assert unit.page == 36
    prose = [b for b in unit.blocks if b.kind == "paragraph"]
    assert [b.paragraph for b in prose] == [1, 2, 3]
    assert prose[0].start == unit.text.index("First prose paragraph.")
    assert prose[1].start == unit.text.index("Second prose paragraph.")
    assert prose[2].start == unit.text.index("Third prose paragraph.")
    # Non-prose blocks carry no paragraph ordinal.
    for block in unit.blocks:
        if block.kind != "paragraph":
            assert block.paragraph is None
    # Empty page is preserved as an empty unit.
    segs_with_empty = segment_pages([(1, "A."), (2, ""), (3, "B.")])
    rev2 = _make_revision("doc2", segs_with_empty)
    units2 = _units_from_revision(rev2)
    assert [u.unit_id for u in units2] == ["page:1", "page:2", "page:3"]
    assert units2[1].text == ""
    assert units2[1].spans == []
    assert units2[1].blocks == []


def test_layout_changes_revision() -> None:
    """Layout or whitespace changes v2 identity while v1 remains stable (AC-2)."""
    text_a = "Hello world.\n\nSecond paragraph."
    text_b = "Hello world.\n\n\nSecond paragraph."  # extra blank line
    text_c = "Hello world.\r\n\r\nSecond paragraph."  # CRLF
    segs_a = segment_pages([(1, text_a)])
    segs_b = segment_pages([(1, text_b)])
    segs_c = segment_pages([(1, text_c)])
    units_a = _units_from_pages([(1, text_a)])
    units_b = _units_from_pages([(1, text_b)])
    units_c = _units_from_pages([(1, text_c)])
    id_a = canonical_revision_id(segs_a, units_a)
    id_b = canonical_revision_id(segs_b, units_b)
    id_c = canonical_revision_id(segs_c, units_c)
    # v2 identity changes with layout/whitespace.
    assert id_a != id_b
    assert id_a != id_c
    assert id_b != id_c
    # v1 identity is unchanged (texts are identical after block splitting).
    assert revision_id(segs_a) == revision_id(segs_b) == revision_id(segs_c)
    # Flags and timestamps do not affect v2 identity.
    segs_d = segment_pages([(1, text_a)])
    segs_d[0].flags.append("scanned")
    units_d = _units_from_pages([(1, text_a)])
    assert canonical_revision_id(segs_d, units_d) == id_a


def test_manifest_coverage_and_identity() -> None:
    """Windows cover long tails and reject inconsistent mappings or hashes (AC-4)."""
    long_text = "x" * 5000
    segs = segment_pages([(1, long_text)])
    rev = _make_revision("doc", segs)
    units = _units_from_revision(rev)
    manifest = build_offset_manifest(rev, units)
    # Every character is covered by at least one window.
    covered = [False] * len(long_text)
    for window in manifest.windows:
        for i in range(window.start, window.end):
            covered[i] = True
    assert all(covered)
    # Windows respect the 1200/200 contract.
    for window in manifest.windows:
        assert window.end - window.start <= 1200
    # Overlap on long blocks.
    starts = sorted(w.start for w in manifest.windows)
    assert starts[0] == 0
    for prev, cur in zip(starts, starts[1:]):
        assert cur - prev == 1000  # 1200 - 200 overlap
    # Manifest identity is deterministic.
    manifest2 = build_offset_manifest(rev, units)
    assert manifest.manifest_id == manifest2.manifest_id
    # Tampered unit text is rejected.
    bad_units = _units_from_revision(rev)
    bad_units[0].text = "tampered"
    with pytest.raises(PartialSearchError) as excinfo:
        build_offset_manifest(rev, bad_units)
    assert excinfo.value.code == "source_map_mismatch"
    # Missing segment coverage is rejected.
    partial_units = _units_from_revision(rev)
    # Remove the last span of the only segment to create incomplete coverage.
    if len(partial_units[0].spans) > 1:
        partial_units[0].spans = partial_units[0].spans[:-1]
    else:
        # Single span: truncate it so it no longer covers the whole segment.
        span = partial_units[0].spans[0]
        partial_units[0].spans = [
            type(span)(
                seq=span.seq,
                unit_start=span.unit_start,
                unit_end=span.unit_end - 1,
                segment_start=span.segment_start,
                segment_end=span.segment_end - 1,
            )
        ]
    with pytest.raises(PartialSearchError) as excinfo:
        build_offset_manifest(rev, partial_units)
    assert excinfo.value.code == "source_map_mismatch"


@pytest.mark.parametrize(
    "page_text",
    [
        "# Title\r\n\r\nline one\r\nline two\r\n\r\n- a\r\n- b\r\n",
        "same\n\nsame\n\nsame",
        "  \n\n# A\n\n```\ncode\n\nmore\n",
    ],
)
def test_units_from_pages_keep_exact_unit_spans(page_text: str) -> None:
    """CRLF, repeated text and unclosed fences map each span verbatim into the unit text."""
    units = _units_from_pages([(1, page_text)])
    segments = segment_pages([(1, page_text)])
    by_seq = {segment.seq: segment.text for segment in segments}
    assert units[0].spans
    for span in units[0].spans:
        assert page_text[span.unit_start : span.unit_end] == by_seq[span.seq][span.segment_start : span.segment_end]


@pytest.mark.parametrize(
    "page_text",
    [
        "First line of para\nsecond line of para\n\nNext para here.",
        "# T\r\n\r\nline one\r\nline two\r\n\r\n- a\r\n- b\r\n",
        "  \n\n```\ncode\n\nmore\n```\n\n| a | b |\n| --- | --- |\n| 1 | 2 |",
    ],
)
def test_manifest_accepts_multiline_segments_with_original_layout(page_text: str) -> None:
    """Segments rebuilt from several per-line spans (LF/CRLF, irregular whitespace) build a manifest."""
    units = _units_from_pages([(1, page_text)])
    segments = segment_pages([(1, page_text)])
    revision = DocumentRevision(
        doc_id="doc",
        revision=canonical_revision_id(segments, units),
        source=SourceInfo(name="doc", kind="markdown"),
        segmenter="v2",
        created_at="2026-01-01T00:00:00Z",
        segments=segments,
    )
    manifest = build_offset_manifest(revision, units)
    assert manifest.units[0].text == page_text
    assert manifest.windows


def test_thematic_separator_is_not_a_prose_paragraph() -> None:
    """``---`` between paragraphs takes no ordinal; the next paragraph is renumbered (spec 2.3)."""
    text = "Para one.\n\nPara two.\n\n---\n\nPara three."
    units = _units_from_pages([(1, text)])
    kinds = [(block.kind, block.paragraph) for block in units[0].blocks]
    assert kinds == [("paragraph", 1), ("paragraph", 2), ("separator", None), ("paragraph", 3)]
