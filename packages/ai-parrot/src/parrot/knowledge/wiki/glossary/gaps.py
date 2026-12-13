"""Jargon-candidate extraction for the glossary gap queue (FEAT-917).

The filter is defence in depth, not a guarantee: a secret with no shape of its own and no credential word
near it (a lower-case password, a four-word passphrase in quotes) cannot be told from jargon. That is why
gap recording is off by default (``GlossaryMixin.glossary_record_gaps``).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Sequence

GAP_RETENTION_DAYS = 90
MAX_GAPS_PER_TEXT = 20
MAX_QUOTED_WORDS = 5
MAX_CANDIDATE_CHARS = 40
MAX_QUOTED_CHARS = 80

_LEFT = r"(?<![^\W\d_])"
_RIGHT = r"(?![^\W\d_])"

# A text that names a credential records nothing: a password has no shape of its own. The first group also
# matches inside a compound ("dbpassword", "DB_PASSWORD", "myApiKey"); the second only as a whole word.
_CREDENTIAL_CONTEXT_RE = re.compile(
    r"pass(?:w[o0]rd|wd|code|phrase)|passwort|kennwort|wachtwoord|contrase[ñn]a|пароль|密码|密碼"
    r"|(?:api|private|access|secret)[\s_-]?keys?|client[\s_-]?secret"
    rf"|{_LEFT}(?:pwd|pw|credentials?|bearer|senhas?|mot\s+de\s+passe){_RIGHT}",
    re.IGNORECASE,
)
# Words that are a credential in one sentence and plain jargon in the next ("token bucket", "pin the
# version", "palabra clave"). They silence a text only inside a value-like construction: after a possessive,
# before "is" / ":" / "=" (within four words), or right before a token that carries a digit.
_AMBIGUOUS = r"(?:tokens?|pins?|secrets?|claves?|seeds?)"
_POSSESSIVE = r"(?:my|our|your|his|her|their|mi|mis|tu|tus|su|sus|nuestr[oa]s?|meu|meus|minha|minhas|seu|sua)"
_AMBIGUOUS_CONTEXT_RE = re.compile(
    rf"{_LEFT}(?:"
    rf"{_POSSESSIVE}\s+(?:[\w-]+\s+){{0,2}}{_AMBIGUOUS}{_RIGHT}"
    rf"|{_AMBIGUOUS}{_RIGHT}(?:\s+[\w-]+){{0,4}}\s*(?:[:=]|\s(?:is|are|was|were|es|son|era|é){_RIGHT})"
    rf"|{_AMBIGUOUS}{_RIGHT}\s+[\"'“]?(?=[^\s\d]*\d)\S"
    r")",
    re.IGNORECASE,
)
# Well-known key and token prefixes (API keys, cloud and forge tokens, JWT segments).
_SECRET_PREFIX_RE = re.compile(
    r"^(?:(?:sk|pk|rk)[-_]|(?:AKIA|ASIA)[0-9A-Z]|gh[pousr]_|github_pat_|glpat-|xox[abprs]-|AIza|ya29|eyJ|hf_|npm_)"
)
_HEX_RE = re.compile(r"[0-9a-fA-F]{16,}")
# Base32 runs: TOTP seeds and similar shared secrets.
_BASE32_RE = re.compile(r"[A-Z2-7]{16,}={0,6}")
_DIGIT_RUN_RE = re.compile(r"\d+")
# Pieces of an identifier: "OAuth2Provider" -> OAuth, 2, Provider; "Xk9fQ2mT" -> Xk, 9, f, Q, 2, m, T.
_SEGMENT_RE = re.compile(r"[A-Z]+[a-z]*|[a-z]+|\d+")
# E-mail addresses and URLs: nothing inside them is a candidate (names, hosts, reset tokens). They are found
# per whitespace-delimited run with plain substring tests; a pattern such as ``\S+@\S+`` is quadratic on a long
# run without "@".
_ADDRESS_MARKS = ("@", "://", "www.")
# An IBAN, grouped or not; its first group ("ES91") looks like jargon on its own.
_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
_CHUNK_RE = re.compile(r"\S+")
_CHUNK_EDGE = ".,;:!?()[]{}<>\"'“”‘’"
_BASE64_CHUNK_RE = re.compile(r"[A-Za-z0-9+/=_-]{20,}")
_PASSWORD_SYMBOLS = frozenset("!#$%^&*~|\\+=?")

MIN_IBAN_DIGITS = 8
MIN_PASSWORD_CHARS = 8
MIN_RANDOM_CHARS = 8
MIN_SEGMENT_AVERAGE = 2.0
MAX_DIGIT_RUN = 5
MAX_DIGITS = 9
# A longer text records nothing: a question that long is not a source of jargon, and the span tests below
# compare every token with every private span.
MAX_TEXT_CHARS = 4000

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


def _names_a_credential(text: str) -> bool:
    """Whether ``text`` names a credential, so that nothing in it may be recorded.

    The text is NFKC-normalised first: a decomposed "contraseña" or a full-width "ｐａｓｓｗｏｒｄ" must match too.
    """
    normalized = unicodedata.normalize("NFKC", text)
    return bool(_CREDENTIAL_CONTEXT_RE.search(normalized) or _AMBIGUOUS_CONTEXT_RE.search(normalized))


def _has_number_shape(token: str) -> bool:
    """Whether the digits of ``token`` read as an account, card or phone number rather than a version."""
    runs = _DIGIT_RUN_RE.findall(token)
    return any(len(run) > MAX_DIGIT_RUN for run in runs) or sum(len(run) for run in runs) > MAX_DIGITS


def _is_random_looking(token: str) -> bool:
    """Whether a mixed-case token is made of pieces too short to be words ("Tr0ub4dor", "Xk9fQ2mTz7Lp")."""
    if not (any(c.islower() for c in token) and any(c.isupper() for c in token)):
        return False
    segments = _SEGMENT_RE.findall(token)
    length = sum(len(segment) for segment in segments)
    return length >= MIN_RANDOM_CHARS and length / len(segments) < MIN_SEGMENT_AVERAGE


def _looks_secret(token: str) -> bool:
    """Whether ``token`` could be a key, a hash or an account number rather than a term."""
    if len(token) > MAX_CANDIDATE_CHARS or _SECRET_PREFIX_RE.match(token):
        return True
    if _HEX_RE.fullmatch(token) or _BASE32_RE.fullmatch(token):
        return True
    return _has_number_shape(token) or _is_random_looking(token)


def _is_secret_chunk(chunk: str) -> bool:
    """Whether a whitespace-delimited run is a secret that the word tokenizer would cut into harmless pieces.

    Two shapes: a base64-like run with a ``+``, ``/`` or ``=`` in it (an AWS secret key), and a run that mixes
    letters, digits and a password symbol ("Tr0ub4dor&3xK").
    """
    has_letter = any(c.isalpha() for c in chunk)
    has_digit = any(c.isdigit() for c in chunk)
    if (
        _BASE64_CHUNK_RE.fullmatch(chunk)
        and any(c in "+/=" for c in chunk)
        and has_digit
        and any(c.islower() for c in chunk)
        and any(c.isupper() for c in chunk)
    ):
        return True
    return (
        len(chunk) >= MIN_PASSWORD_CHARS and has_letter and has_digit and any(c in _PASSWORD_SYMBOLS for c in chunk[1:])
    )


def _private_spans(text: str) -> list[tuple[int, int]]:
    """Spans of ``text`` in which nothing is a candidate: addresses, URLs, IBANs and secret-shaped runs."""
    spans = [
        match.span() for match in _IBAN_RE.finditer(text) if sum(c.isdigit() for c in match.group()) >= MIN_IBAN_DIGITS
    ]
    for match in _CHUNK_RE.finditer(text):
        chunk = match.group()
        if any(mark in chunk for mark in _ADDRESS_MARKS) or _is_secret_chunk(chunk.strip(_CHUNK_EDGE)):
            spans.append(match.span())
    return spans


def _is_private_phrase(phrase: str) -> bool:
    """Whether a quoted phrase carries an address, a URL or something secret-shaped."""
    if "@" in phrase or "://" in phrase or len(phrase) > MAX_QUOTED_CHARS:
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
    if len(text) > MAX_TEXT_CHARS or _names_a_credential(text):
        return []
    candidates: list[tuple[int, str]] = []
    quoted_spans: list[tuple[int, int]] = []
    private_spans = _private_spans(text)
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
