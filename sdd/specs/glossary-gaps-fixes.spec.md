---
type: feature
base_branch: dev
projects: [core]
tags: [wiki, glossary, security]
docs:
  policy: none
---

# Feature Specification: Glossary Gap Filter Fixes

**Feature ID**: FEAT-943
**Date**: 2026-12-03
**Author**: Claude (`/sdd-fix fixgroup:801435e9a72e`)
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve the two ledger issues of planner group `fixgroup:801435e9a72e` (slug `glossary-gaps-fixes`). Both come from the
review of FEAT-917 (PR #2202, merged) and concern one function, `jargon_candidates` in
`parrot/knowledge/wiki/glossary/gaps.py`, which decides which unknown tokens of a user question are stored in the shared
glossary gap queue.

1. **`issue:4f71498cf5c7`** (vulnerability, major) — the first filter stored quoted phrases and digit/hyphen tokens as they
   came: `my password is "hunter2 secret"` stored the password, and API keys (`sk-proj-…`, `AKIA…`) were stored whole.
   Commit `f44bc4ec7a` (on `dev`) added a credential-context check, a key-prefix filter and a 40-character cap, and the
   reported inputs no longer reproduce. They have no regression test of their own beyond the generic parametrized list,
   and the follow-up review found the fix incomplete (next item).
2. **`issue:49bf39f15331`** (vulnerability, major) — the filter of `f44bc4ec7a` / `a8c137778d` still stores secrets and now
   drops ordinary jargon. Reproduced on `789529a0a9`:
   - **Still recorded**: an AWS secret key (the tokenizer cuts it at `/` into three harmless-looking pieces), a TOTP seed
     (`JBSWY3DPEHPK3PXP`), `Tr0ub4dor&3xK` (cut at `&`), the value after a compound keyword (`dbpassword hunter2-prod`),
     an account number (`ACC-123456`), the first group of an IBAN (`ES91`). The context check also runs on the raw text,
     so a decomposed (NFD) or full-width spelling of a keyword is not seen.
   - **Over-skipped**: any text containing `token`, `pin` or `secret` records nothing (`how does the token bucket limit
     QPS`); `OAuth2Provider`, `S3BucketPolicy` and `ISO27001-2022` are dropped as "random-looking" or "too many digits";
     quoted phrases longer than 40 characters are dropped.

On 2026-12-01 the user decided to turn gap recording off by default (`GlossaryMixin.glossary_record_gaps = False`, commit
`0b7421f32b`) until the filter is fixed. That default stays; this feature fixes the filter behind it.

### Goals

- None of the secret shapes listed in `issue:49bf39f15331` reaches the gap queue.
- The jargon listed there as over-skipped is recorded again, and a text that merely mentions `token`, `pin`, `secret`,
  `clave` or `seed` as a noun still records its other candidates.
- The inputs of `issue:4f71498cf5c7` stay unrecorded and are pinned by tests.
- The public surface (`jargon_candidates(text, consumed)`, the exported constants) is unchanged.

### Non-Goals (explicitly out of scope)

- Changing the `glossary_record_gaps` default. It stays `False`.
- A guarantee. A secret with no shape of its own and no credential word near it (a lower-case password, a quoted
  four-word passphrase) is indistinguishable from jargon; the module docstring and the wiki page say so.
- Scrubbing rows already stored in an existing `glossary_gaps` table.
- The destination of recorded gaps. FEAT-917 §3 Module 10 already fixes it: the first existing shared plane
  (`shared_tenant` when a tenant is resolved, then `shared`). The "confirm tenant tokens may go to the shared queue"
  remark of `issue:4f71498cf5c7` is answered by that rule and is not reopened here.
- The token-shape rules of FEAT-917 §3 Module 6 and the 5-word limit of quoted phrases.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c340ab9937d18d7d5a142df76d40d05e77e136eee8323049a320ffce4139b100 evaluation_digest=sha256:26c0e1e220f4d453256281bd663da49524ec09048881e1e1f1f420944d0e2b56 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One module, `gaps.py` (stdlib only), keeps its three stages — refuse the whole text, mark private spans, test each token —
and each stage is made more precise.

1. **Credential context** (`_names_a_credential`). The text is NFKC-normalised for this check only (spans still refer to
   the original text). Two patterns:
   - *Unambiguous words* silence the whole text. `pass(word|w0rd|wd|code|phrase)`, `passwort`, `kennwort`, `wachtwoord`,
     `contraseña` / `contrasena`, `пароль`, `密码`,
     `(api|private|access|secret)[ _-]?key`, `client[ _-]?secret` match **anywhere, also inside a compound**
     (`dbpassword`, `myApiKey`); `pwd`, `pw`, `credential(s)`, `bearer`, `senha(s)`, `mot de passe` match as whole words.
   - *Ambiguous words* — `token(s)`, `pin(s)`, `secret(s)`, `clave(s)`, `seed(s)` — silence the text only inside a
     value-like construction: after a possessive with at most two words between (`my 2FA seed`), followed within four
     words by `:`, `=` or a copula (`the token for ACME is …`), or directly followed by a token that carries a digit
     (`pin 4821-b`). `token bucket`, `pin the version`, `palabra clave`, `secret santa` do not match.
2. **Private spans** (`_private_spans`). Addresses and URLs are now found per whitespace-delimited run with substring
   tests (`@`, `://`, `www.`): the former `\S+@\S+` pattern took quadratic time on a long run without `@`. Besides them:
   - an **IBAN** (`[A-Z]{2}\d{2}` followed by two to seven groups of four, optional separators) with at least eight
     digits;
   - a **secret-shaped chunk**: a whitespace-delimited run (edge punctuation and quotes stripped) that is either
     base64-like — at least 20 characters of `[A-Za-z0-9+/=_-]`, containing one of `+/=`, an upper-case letter, a
     lower-case letter and a digit — or password-like — at least 8 characters with a letter, a digit and one of
     `!#$%^&*~|\+=?` after its first character. The whole chunk becomes private, so its pieces and a quote around it are skipped.
3. **Token test** (`_looks_secret`). Unchanged: longer than 40 characters, a known key prefix, 16+ hex characters. Changed:
   - **base32**: `[A-Z2-7]{16,}` with optional padding (TOTP seeds);
   - **number shape** replaces "7 or more digits": a single run of 6 or more digits, or 10 or more digits in total
     (`ACC-123456` is a number; `ISO27001-2022` and `CVE-2024-12345` are not);
   - **random-looking** replaces "mixed case, a digit and 12+ characters": the token has both cases, at least 8
     alphanumeric characters, and its pieces (`[A-Z]+[a-z]*`, `[a-z]+`, `\d+`) average fewer than 2 characters
     (`Tr0ub4dor` → 1.8, `Xk9fQ2mTz7Lp` → 1.3; `OAuth2Provider` → 4.7, `GPT4oMini` → 2.25, `k8sCluster` → 2.5).
4. **Length guard**. A text longer than `MAX_TEXT_CHARS = 4000` records nothing: it is not a source of jargon, and the
   span tests compare every token with every private span.
5. **Quoted phrases**. The character cap rises from 40 to `MAX_QUOTED_CHARS = 80`; the 5-word limit, the 7-digit limit
   and the per-word `_looks_secret` test stay.

**Decision — value-like constructions, not a longer deny list.** Dropping the ambiguous words from the list would store
`my token is abc-123`; keeping them as plain keywords keeps the over-skip the review reported. The construction test
fails closed on the common ways a value is stated and lets the noun use through.

**Decision — piece length, not length plus digit.** `OAuth2Provider` and a generated password have the same character
classes and similar length; what differs is that identifiers are made of words. The average piece length separates the
review's examples on both sides without a dictionary.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `gaps.jargon_candidates` | modifies | same signature and return shape |
| `gaps._looks_secret` / `_is_private_phrase` | modifies | new shapes, higher quoted cap |
| `GlossaryMixin` (`bots/mixins/glossary.py`) | none | only caller; unchanged |
| `wiki/knowledge/glossary.md` | docs | the two sentences describing the filter |

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Gap filter | no | — | Implemented directly in the `/sdd-fix` SDD lane |

### Module 1: Gap filter (`issue:49bf39f15331`, `issue:4f71498cf5c7`)

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` (modify),
  `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` (modify), `wiki/knowledge/glossary.md` (modify).
- **Responsibility**: the four changes of §2.
- **Depends on**: nothing.
- **Interface** (private helpers; the public function is unchanged):
  ```python
  MAX_QUOTED_CHARS = 80
  def _names_a_credential(text: str) -> bool: ...
  def _has_number_shape(token: str) -> bool: ...
  def _is_random_looking(token: str) -> bool: ...
  def _is_secret_chunk(chunk: str) -> bool: ...
  def _private_spans(text: str) -> list[tuple[int, int]]: ...
  ```

---

## 4. Test Specification

### Unit & Integration Tests

| Test | Module | Description |
|---|---|---|
| `test_secret_looking_text_is_never_a_candidate` (existing, extended) | M1 | adds the AWS secret key, TOTP seed, `Tr0ub4dor&3xK` bare and quoted, compound / NFD / full-width keywords, `senha`, `ACC-123456`, grouped and compact IBAN, value-like `token` / `pin` / `seed` constructions |
| `test_reported_secrets_of_the_first_review_stay_out` | M1 | the three inputs of `issue:4f71498cf5c7` return `[]` |
| `test_ambiguous_words_do_not_silence_a_text` | M1 | `token bucket`, `pin the …`, `secret santa`, `palabra clave`, `seed data` still record the other candidates |
| `test_worded_identifiers_survive_the_secret_filter` | M1 | `OAuth2Provider`, `S3BucketPolicy`, `ISO27001-2022`, `CVE-2024-12345`, `GPT4oMini`, `IPv4Addr`, `k8sCluster` are recorded |
| `test_quoted_phrase_cap` | M1 | a 5-word phrase of 41–80 characters is recorded; one over 80 is not |
| `test_long_text_records_nothing_and_stays_fast` | M1 | a text over 4000 characters returns `[]`; a 200 000-character run finishes within a second |
| `test_ordinary_jargon_survives_the_secret_filter` (existing) | M1 | unchanged, still passes |
| `test_unquoted_addresses_are_never_candidates` (existing) | M1 | unchanged, still passes |
| `test_page_documents_cli_and_hooks` (existing) | M1 | the wiki page still names its required items |

### Validation Contract

tests:
  - packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py
  - packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py
  - packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py
markers:

### Test Data / Fixtures

- `test_glossary_gaps.py`: plain parametrized strings; the documented example secrets (`wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`,
  `JBSWY3DPEHPK3PXP`, `Tr0ub4dor&3xK`) are public samples, not live credentials.

## 5. Acceptance Criteria

- [ ] Every "still recorded" input of `issue:49bf39f15331` returns no candidate that is, or is a piece of, the secret.
- [ ] Every "over-skipped" input of `issue:49bf39f15331` is recorded (quoted phrases up to 80 characters and 5 words).
- [ ] The three inputs of `issue:4f71498cf5c7` return `[]`.
- [ ] All pre-existing tests of `test_glossary_gaps.py` pass unchanged.
- [ ] `wiki/knowledge/glossary.md` describes the filter as implemented and keeps "a filter, not a guarantee".
- [ ] Every Validation Contract test file passes; `ruff check` and `black --check` are clean on the modified files.

---

## 6. Codebase Contract

Verified against `789529a0a9`.

### Verified Imports

```python
from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS, MAX_GAPS_PER_TEXT, jargon_candidates  # verified: test_glossary_gaps.py:7
import unicodedata  # stdlib
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py  (110 lines, stdlib only)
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

# packages/ai-parrot/src/parrot/bots/mixins/glossary.py
from parrot.knowledge.wiki.glossary.gaps import jargon_candidates  # line 11 — the only caller
glossary_record_gaps: bool = False  # line 45
```

### Does NOT Exist (Anti-Hallucination)

- No `_names_a_credential`, `_has_number_shape`, `_is_random_looking`, `_is_secret_chunk`, `_private_spans` or
  `MAX_QUOTED_CHARS` in `gaps.py` (created by M1).
- No third-party dependency in `gaps.py`, and none is added (no entropy or secret-scanning library).
- `jargon_candidates` has no tenant, plane or configuration parameter.

### Edit Sites (Blueprint Anchors)

Verified against: `789529a0a9`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | `_CREDENTIAL_CONTEXT_RE = re.compile(` | `gaps.py:14` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | `def _looks_secret(token: str) -> bool:` | `gaps.py:49` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | `def _is_private_phrase(phrase: str) -> bool:` | `gaps.py:60` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | `    if _CREDENTIAL_CONTEXT_RE.search(text):` | `gaps.py:76` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | MODIFY | `    private_spans = [match.span() for match in _ADDRESS_RE.finditer(text)]` | `gaps.py:80` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` | MODIFY | `def test_secret_looking_text_is_never_a_candidate(text):` | `test_glossary_gaps.py:85` | 1 |
| `wiki/knowledge/glossary.md` | MODIFY | `- The gap queue skips any text that mentions a password, secret, token, key or PIN, and skips secret-shaped` | `glossary.md:183` | 1 |

---

## 7. Implementation Notes & Constraints

- Work only inside the feature worktree provisioned by `parrot sdd worktree ensure --slug glossary-gaps-fixes --feature-id FEAT-943`.
- Run tests with `PYTHONPATH=<worktree>/packages/ai-parrot/src` so the shared venv imports the worktree's sources.
- Stdlib only (`re`, `unicodedata`). The function stays synchronous and pure; it runs once per question.
- Fail closed where the two goals conflict: a construction that usually states a value silences the text even if it
  sometimes costs a candidate.
- Every new regular expression is linear on its input (bounded repetitions, no nested quantifiers over the same class).

---

## Consequences

<!-- decision-audit: input_digest=sha256:c340ab9937d18d7d5a142df76d40d05e77e136eee8323049a320ffce4139b100 evaluation_digest=sha256:26c0e1e220f4d453256281bd663da49524ec09048881e1e1f1f420944d0e2b56 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-943-glossary-gaps-fixes/sdd/specs/glossary-gaps-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: knowledge-wiki
- Unmapped tags: glossary, security
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "knowledge-wiki"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "glossary",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-943-glossary-gaps-fixes/sdd/specs/glossary-gaps-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:26c0e1e220f4d453256281bd663da49524ec09048881e1e1f1f420944d0e2b56",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c340ab9937d18d7d5a142df76d40d05e77e136eee8323049a320ffce4139b100",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. The two decisions (value-like constructions for ambiguous words, piece length for randomness) are recorded in §2
with their alternatives.

---

## 9. Design Research Cross-Check

Skipped optional design research: one localized filter whose fixes the originating reviews already scoped.

---

## 10. Documentation

- **Policy**: `none`. The one behavior-describing page, `wiki/knowledge/glossary.md`, is updated inside M1's task.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (`agent:sdd-fix:1f9c6f89`) | Initial spec for FEAT-943 resolving `issue:49bf39f15331`, `issue:4f71498cf5c7` |
| 0.2 | 2026-12-03 | Claude (`agent:sdd-fix:1f9c6f89`) | Review of TASK-5937: linear address detection, `MAX_TEXT_CHARS`, more credential spellings, trailing password symbol |
