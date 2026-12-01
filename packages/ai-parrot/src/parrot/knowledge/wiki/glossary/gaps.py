"""Jargon-candidate extraction for the glossary gap queue (FEAT-917)."""

from __future__ import annotations

import re
from typing import Sequence

GAP_RETENTION_DAYS = 90
MAX_GAPS_PER_TEXT = 20
MAX_QUOTED_WORDS = 5
MAX_CANDIDATE_CHARS = 40

# A text that talks about a credential records nothing: a password has no shape of its own.
_CREDENTIAL_CONTEXT_RE = re.compile(
    r"(?<![^\W\d_])(?:pass(?:word|wd|code|phrase)s?|pwd|secrets?|tokens?|api[\s_-]?keys?|private[\s_-]?keys?"
    r"|access[\s_-]?keys?|credentials?|bearer|pin|contrase\u00f1as?|claves?)(?![^\W\d_])",
    re.IGNORECASE,
)
# Well-known key and token prefixes (API keys, cloud and forge tokens, JWT segments).
_SECRET_PREFIX_RE = re.compile(
    r"^(?:(?:sk|pk|rk)[-_]|(?:AKIA|ASIA)[0-9A-Z]|gh[pousr]_|github_pat_|glpat-|xox[abprs]-|AIza|ya29|eyJ|hf_|npm_)"
)
_HEX_RE = re.compile(r"[0-9a-fA-F]{16,}")
# E-mail addresses and URLs: nothing inside them is a candidate (names, hosts, reset tokens).
_ADDRESS_RE = re.compile(r"\S+@\S+|[A-Za-z][\w+.-]*://\S+|www\.\S+")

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


def _looks_secret(token: str) -> bool:
    """Whether ``token`` could be a key, a hash or an account number rather than a term."""
    if len(token) > MAX_CANDIDATE_CHARS or _SECRET_PREFIX_RE.match(token) or _HEX_RE.fullmatch(token):
        return True
    digits = sum(character.isdigit() for character in token)
    if digits >= 7:
        return True
    random_looking = any(c.islower() for c in token) and any(c.isupper() for c in token) and digits > 0
    return random_looking and len(token) >= 12


def _is_private_phrase(phrase: str) -> bool:
    """Whether a quoted phrase carries an address, a URL or something secret-shaped."""
    if "@" in phrase or "://" in phrase or len(phrase) > MAX_CANDIDATE_CHARS:
        return True
    if sum(character.isdigit() for character in phrase) >= 7:
        return True
    return any(_looks_secret(word) for word in phrase.split())


def jargon_candidates(text: str, consumed: Sequence[tuple[int, int]]) -> list[str]:
    """Return candidate tokens in text order, de-duplicated and capped.

    Args:
        text: The original text that was matched.
        consumed: Character spans already covered by glossary matches.
    """
    if _CREDENTIAL_CONTEXT_RE.search(text):
        return []
    candidates: list[tuple[int, str]] = []
    quoted_spans: list[tuple[int, int]] = []
    private_spans = [match.span() for match in _ADDRESS_RE.finditer(text)]
    for match in _QUOTED_PHRASE_RE.finditer(text):
        span = match.span()
        quoted_spans.append(span)
        phrase = next(value for value in match.groups() if value is not None).strip()
        if (
            phrase
            and len(phrase.split()) <= MAX_QUOTED_WORDS
            and not _overlaps(span, consumed)
            and not _is_private_phrase(phrase)
            and not _overlaps(span, private_spans)
        ):
            candidates.append((span[0], phrase))

    for match in _WORD_TOKEN_RE.finditer(text):
        span = match.span()
        if _overlaps(span, consumed) or _overlaps(span, quoted_spans) or _overlaps(span, private_spans):
            continue
        token = match.group()
        if _is_jargon_shape(token) and not _looks_secret(token):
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
