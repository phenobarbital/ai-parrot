"""Jargon-candidate extraction for the glossary gap queue (FEAT-917)."""

from __future__ import annotations

import re
from typing import Sequence

GAP_RETENTION_DAYS = 90
MAX_GAPS_PER_TEXT = 20
MAX_QUOTED_WORDS = 5

# A single quote only delimits a phrase when it is not inside a word: apostrophes ("don't", "John's") are
# not quotes, and treating them as such would store fragments of the question in the gap queue.
_QUOTED_PHRASE_RE = re.compile(r'"(?P<double>[^"]*)"|“(?P<curly>[^”]*)”|(?<!\w)\'(?P<single>[^\']*)\'(?!\w)')
_WORD_TOKEN_RE = re.compile(r"[\w-]+", re.UNICODE)


def _overlaps(span: tuple[int, int], spans: Sequence[tuple[int, int]]) -> bool:
    """Return whether ``span`` overlaps any interval in ``spans``."""
    return any(span[0] < end and start < span[1] for start, end in spans)


def _is_jargon_shape(token: str) -> bool:
    """Return whether an unquoted token matches one of the jargon shapes."""
    letters = sum(character.isalpha() for character in token)
    is_acronym = 2 <= len(token) <= 10 and token.isalnum() and letters >= 2 and token.upper() == token
    is_mixed_case = any(character.islower() for character in token) and any(
        character.isupper() for character in token[1:]
    )
    has_marker = letters > 0 and any(character.isdigit() or character in "-_" for character in token)
    return is_acronym or is_mixed_case or has_marker


def jargon_candidates(text: str, consumed: Sequence[tuple[int, int]]) -> list[str]:
    """Return candidate tokens in text order, de-duplicated and capped.

    Args:
        text: The original text that was matched.
        consumed: Character spans already covered by glossary matches.
    """
    candidates: list[tuple[int, str]] = []
    quoted_spans: list[tuple[int, int]] = []
    for match in _QUOTED_PHRASE_RE.finditer(text):
        span = match.span()
        quoted_spans.append(span)
        phrase = next(value for value in match.groups() if value is not None).strip()
        if phrase and len(phrase.split()) <= MAX_QUOTED_WORDS and not _overlaps(span, consumed):
            candidates.append((span[0], phrase))

    for match in _WORD_TOKEN_RE.finditer(text):
        span = match.span()
        if _overlaps(span, consumed) or _overlaps(span, quoted_spans):
            continue
        token = match.group()
        if _is_jargon_shape(token):
            candidates.append((span[0], token))

    result: list[str] = []
    seen: set[str] = set()
    for _, token in sorted(candidates):
        if token not in seen:
            seen.add(token)
            result.append(token)
        if len(result) == MAX_GAPS_PER_TEXT:
            break
    return result
