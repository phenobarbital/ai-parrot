"""Normalization of text received from external callers."""

from __future__ import annotations

_DROPPED_CODE_POINTS: tuple[int, ...] = (0x00AD, 0x200B, 0x2060, 0xFEFF)
_TAG_BLOCK: range = range(0xE0000, 0xE0080)
_TRANSLATION: dict[int, None] = dict.fromkeys((*_DROPPED_CODE_POINTS, *_TAG_BLOCK))


def strip_format_characters(text: str) -> str:
    """Remove a fixed set of non-rendering format code points from ``text``.

    Removes U+00AD, U+200B, U+2060, U+FEFF and the tag block U+E0000 to U+E007F.
    U+200C, U+200D and the bidirectional controls are kept, because scripts and
    emoji sequences depend on them.

    Args:
        text: The text to normalize.

    Returns:
        ``text`` without the code points listed above.
    """
    return text.translate(_TRANSLATION)
