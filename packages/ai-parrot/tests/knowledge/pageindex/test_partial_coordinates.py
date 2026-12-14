"""Coordinate provenance and legacy segmentation regressions (FEAT-1028, TASK-6446)."""

import pytest

from parrot.knowledge.pageindex.segments import (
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
