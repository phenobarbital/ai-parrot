# TASK-5937: Glossary gap filter — secret shapes and over-skipped jargon

**Feature**: FEAT-943 — Glossary Gap Filter Fixes
**Spec**: `sdd/specs/glossary-gaps-fixes.spec.md`
**Discovered-from**: `issue:49bf39f15331`
**Discovered-from**: `issue:4f71498cf5c7`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 / Module 1. `jargon_candidates` in `glossary/gaps.py` chooses which unknown tokens of a question go to the shared
glossary gap queue. The review of FEAT-917 found that it still stores some secrets (an AWS secret key cut at `/`, a TOTP
seed, `Tr0ub4dor&3xK`, the value after `dbpassword`, `ACC-123456`, the first group of an IBAN, values after an NFD or
full-width keyword) and drops ordinary jargon (any text mentioning `token` / `pin` / `secret`, `OAuth2Provider`,
`S3BucketPolicy`, `ISO27001-2022`, quoted phrases over 40 characters) — `issue:49bf39f15331`. The inputs of the earlier
`issue:4f71498cf5c7` no longer reproduce on `dev` (commit `f44bc4ec7a`) and get a regression test of their own here.

---

## Scope

- Credential context: NFKC-normalise for the check; unambiguous words match inside compounds; ambiguous words
  (`token`, `pin`, `secret`, `clave`, `seed`) silence a text only in a value-like construction.
- Private spans: IBANs and secret-shaped chunks (base64-like with `+/=`, password-like with a symbol).
- Token test: base32 runs, number shape (digit run of 6+, or 10+ digits), random-looking by average piece length.
- Quoted phrases: character cap 80 (`MAX_QUOTED_CHARS`).
- Tests for every input named in the two issues; the two sentences of `wiki/knowledge/glossary.md` that describe the filter.

**NOT in scope**: the `glossary_record_gaps` default (stays `False`); `GlossaryMixin`, `GlossaryService` and the gap table;
rows already stored; the token-shape rules of `_is_jargon_shape`; the 5-word limit of quoted phrases.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | The four filter changes of spec §2 |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` | MODIFY | Extend the secret list; add the four tests of spec §4 |
| `wiki/knowledge/glossary.md` | MODIFY | Describe the filter as implemented |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import unicodedata  # stdlib
from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS, MAX_GAPS_PER_TEXT, jargon_candidates  # verified: test_glossary_gaps.py:7
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py  (verified at 789529a0a9)
MAX_QUOTED_WORDS = 5  # line 10
MAX_CANDIDATE_CHARS = 40  # line 11
_CREDENTIAL_CONTEXT_RE = re.compile(  # line 14
_SECRET_PREFIX_RE = re.compile(  # line 20
_HEX_RE = re.compile(r"[0-9a-fA-F]{16,}")  # line 23
_ADDRESS_RE = re.compile(r"\S+@\S+|[A-Za-z][\w+.-]*://\S+|www\.\S+")  # line 25
def _overlaps(span: tuple[int, int], spans: Sequence[tuple[int, int]]) -> bool:  # line 33
def _is_jargon_shape(token: str) -> bool:  # line 38
def _looks_secret(token: str) -> bool:  # line 49
def _is_private_phrase(phrase: str) -> bool:  # line 60
def jargon_candidates(text: str, consumed: Sequence[tuple[int, int]]) -> list[str]:  # line 69

# packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py
def test_secret_looking_text_is_never_a_candidate(text):  # line 85 — parametrized list at lines 67-84
def test_ordinary_jargon_survives_the_secret_filter():  # line 89
```

### Does NOT Exist

- No `_names_a_credential`, `_has_number_shape`, `_is_random_looking`, `_is_secret_chunk`, `_private_spans`,
  `_AMBIGUOUS_CONTEXT_RE`, `_BASE32_RE`, `_IBAN_RE` or `MAX_QUOTED_CHARS` in `gaps.py` today (created here).
- No third-party import in `gaps.py`; do not add one.
- `jargon_candidates` takes no tenant, plane or configuration argument.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py", "action": "MODIFY"},
    {"path": "wiki/knowledge/glossary.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py#jargon_candidates",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py#_looks_secret",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py#_is_private_phrase"
  ]
}
```

---

## Implementation Notes

- The context check reads `unicodedata.normalize("NFKC", text)`; every span still refers to the original `text`.
- A secret-shaped chunk becomes a private span, so its word pieces and any quote around it are skipped by the existing
  `_overlaps(span, private_spans)` tests.
- Keep the public surface: `jargon_candidates(text, consumed)`, `GAP_RETENTION_DAYS`, `MAX_GAPS_PER_TEXT`.
- Thresholds are named module constants; every new regular expression has bounded repetition.

---

## Implementation Blueprint

### Steps (in order)

1. Replace the credential-context pattern with the unambiguous + ambiguous pair and add `_names_a_credential`.
2. Add `_BASE32_RE`, `_has_number_shape`, `_is_random_looking`; rewrite `_looks_secret` on top of them.
3. Add `_IBAN_RE`, `_is_secret_chunk`, `_private_spans`; use `_private_spans(text)` in `jargon_candidates`.
4. Raise the quoted-phrase cap to `MAX_QUOTED_CHARS`.
5. Extend the tests and the wiki page.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` (MODIFY — whole file after the change)

```python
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
    r"pass(?:word|wd|code|phrase)|passwort|kennwort|contraseña"
    r"|(?:api|private|access|secret)[\s_-]?keys?|client[\s_-]?secret"
    rf"|{_LEFT}(?:pwd|credentials?|bearer|senhas?|mot\s+de\s+passe){_RIGHT}",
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
# E-mail addresses and URLs: nothing inside them is a candidate (names, hosts, reset tokens).
_ADDRESS_RE = re.compile(r"\S+@\S+|[A-Za-z][\w+.-]*://\S+|www\.\S+")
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
        len(chunk) >= MIN_PASSWORD_CHARS
        and has_letter
        and has_digit
        and any(c in _PASSWORD_SYMBOLS for c in chunk[1:-1])
    )


def _private_spans(text: str) -> list[tuple[int, int]]:
    """Spans of ``text`` in which nothing is a candidate: addresses, URLs, IBANs and secret-shaped runs."""
    spans = [match.span() for match in _ADDRESS_RE.finditer(text)]
    spans.extend(
        match.span()
        for match in _IBAN_RE.finditer(text)
        if sum(c.isdigit() for c in match.group()) >= MIN_IBAN_DIGITS
    )
    for match in _CHUNK_RE.finditer(text):
        if _is_secret_chunk(match.group().strip(_CHUNK_EDGE)):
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
    if _names_a_credential(text):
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
```

**Why this shape**: spec §2. The three stages of the function are kept; each one gets a more precise test.

### `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` (MODIFY)

- Append to the parametrized list of `test_secret_looking_text_is_never_a_candidate`: the AWS secret key
  (`use wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY here`), the TOTP seed bare and after `my 2FA seed is`, `Tr0ub4dor&3xK`
  bare and quoted, `dbpassword hunter2-prod`, `DB_PASSWORD=hunter2-prod`, `myApiKey abc-123`, `client_secret abc-123`,
  `minha senha hunter2-prod`, the NFD spelling of `mi contraseña es hunter2-prod`, a full-width `ｐａｓｓｗｏｒｄ`,
  `check ACC-123456 status`, a grouped and a compact IBAN, `my token is abc-123`, `token: abc-123`,
  `the token for ACME is Xy12-ab`, `pin 4821-b`, `try qWeRtYuIoP`.
- Add `test_reported_secrets_of_the_first_review_stay_out`, `test_ambiguous_words_do_not_silence_a_text`,
  `test_worded_identifiers_survive_the_secret_filter`, `test_quoted_phrase_cap` (spec §4).

### `wiki/knowledge/glossary.md` (MODIFY)

Replace the bullet that starts with `- The gap queue skips any text that mentions a password, secret, token, key or PIN`
(two lines) with a description of the three stages: a text that names a credential records nothing (ambiguous words only
when a value follows); addresses, URLs, IBANs and secret-shaped runs are skipped; tokens shaped like keys, hashes, seeds,
numbers or random strings are skipped. Keep "This is a filter, not a guarantee" and say which secrets it cannot see.

---

## Acceptance Criteria

- [ ] Every "still recorded" input of `issue:49bf39f15331` yields no candidate that is, or is a piece of, the secret.
- [ ] Every "over-skipped" input of `issue:49bf39f15331` is recorded; quoted phrases up to 80 characters and 5 words are kept.
- [ ] The three inputs of `issue:4f71498cf5c7` return `[]`.
- [ ] All pre-existing tests of `test_glossary_gaps.py` pass unchanged.
- [ ] `wiki/knowledge/glossary.md` describes the filter as implemented.
- [ ] `ruff check` and `black --check` are clean on the two Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py -q`

---

## Test Specification

Spec §4 rows `test_secret_looking_text_is_never_a_candidate` (extended),
`test_reported_secrets_of_the_first_review_stay_out`, `test_ambiguous_words_do_not_silence_a_text`,
`test_worded_identifiers_survive_the_secret_filter`, `test_quoted_phrase_cap`.

---

## Agent Instructions

1. Work in the FEAT-943 worktree; run pytest with `PYTHONPATH=packages/ai-parrot/src`.
2. Touch only the three files listed above.
3. Commit code as `fix(glossary-gaps-fixes): TASK-5937 — <title>`; close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed by**: Claude (`agent:sdd-fix:1f9c6f89`), 2026-12-03 — commits `2741a99ba7`, `08e25eafb1`.

Implemented as specified, then changed after an independent review of `2741a99ba7`, so the file differs from the
blueprint above in four places (spec §2 revision 0.2 records them):

- CONFIRM (major): `_ADDRESS_RE` (`\S+@\S+|…`, unchanged since FEAT-917) took quadratic time on a long run without `@`
  (20 000 characters ≈ 1.9 s). Addresses and URLs are now found per whitespace-delimited run with substring tests, and a
  text over `MAX_TEXT_CHARS = 4000` records nothing.
- CONFIRM (minor): added `pw`, `passw0rd`, `contrasena`, `wachtwoord`, `пароль`, `密码` / `密碼` as credential words; a
  password symbol may now be the last character of a run (`Summer2024#`).
- REJECT: `Summer2024!` is still recorded as `Summer2024` — a trailing `!` or `?` is sentence punctuation and cannot be told
  from one ending "what is OAuth2Provider?".
- REJECT: "the token is expired in OAuth2Provider" records nothing. That is the fail-closed value-like rule of spec §2.

Validation: the three Validation Contract files pass (89 tests) with `PYTHONPATH=packages/ai-parrot/src`; `ruff check`
and `black --check -l 120` are clean on both Python files.

Known limit, documented in the module docstring and the wiki page: a secret with no shape and no credential word near
it (a lower-case password, a quoted passphrase) is recorded. `glossary_record_gaps` stays `False` by default.
