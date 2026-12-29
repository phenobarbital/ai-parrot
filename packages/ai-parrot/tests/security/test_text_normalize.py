"""Tests for the inbound text normalization helper."""

import pytest

from parrot.security.text_normalize import strip_format_characters


@pytest.mark.parametrize("ch", ["\u00ad", "\u200b", "\u2060", "\ufeff", "\U000e0000", "\U000e0041", "\U000e007f"])
def test_removes_listed_code_points(ch: str) -> None:
    """Remove a listed code point from between visible characters."""
    assert strip_format_characters(f"a{ch}b") == "ab"


def test_removes_whole_tag_block() -> None:
    """Remove every code point in the tag block."""
    assert strip_format_characters("".join(chr(code_point) for code_point in range(0xE0000, 0xE0080))) == ""


@pytest.mark.parametrize("ch", ["\u200c", "\u200d", "\u202e", "\u2066"])
def test_keeps_joiners_and_bidi_controls(ch: str) -> None:
    """Preserve joiners and bidirectional controls in context."""
    text = f"a{ch}b"
    assert strip_format_characters(text) == text


def test_keeps_emoji_sequence_and_plain_text() -> None:
    """Preserve emoji sequences, ordinary Unicode text, and empty input."""
    text = "\U0001f468\u200d\U0001f469\u200d\U0001f467 caf\u00e9"
    assert strip_format_characters(text) == text
    assert strip_format_characters("") == ""
