# TASK-5781: Glossary matcher — exact longest-match and fuzzy lanes

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. The core of the feature: find which glossary aliases appear in a text, deterministically,
with no LLM and no embeddings. It runs in the bot request path and in the coding-host prompt hook, so it is
**stdlib-only at module level**; `rapidfuzz` is imported lazily inside the fuzzy lane.

---

## Scope

- Create the package marker `glossary/__init__.py` (docstring only — the export map is added by TASK-5787).
- Create `glossary/matcher.py` with `normalize_text`, the constants and `GlossaryMatcher` as fixed below.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py`.

**NOT in scope**: loading or merging banks (TASK-5782), rendering (TASK-5784), gap heuristics (TASK-5785).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py` | CREATE | Package marker (no imports) |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/matcher.py` | CREATE | Normalization and matcher |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from rapidfuzz.distance import Levenshtein  # rapidfuzz>=3.0, core dependency (packages/ai-parrot/pyproject.toml:70)
# Levenshtein.distance(a, b, score_cutoff=k) returns k + 1 when the true distance exceeds k (verified live)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/metrics/matching.py:15 — REFERENCE ALGORITHM ONLY, do not import it
def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(c for c in decomposed if not unicodedata.combining(c))
    without_punctuation = "".join(c if c.isalnum() else " " for c in unaccented)
    return " ".join(without_punctuation.split())
```

Bank dict shape consumed (spec §2 `AliasBank` / `BankEntry`, produced by TASK-5782/5783):
```python
{"schema_version": 1, "version": "<str>", "entries": [
    {"term_id": "term:fast-lane", "name": "Fast Lane", "definition": "...",
     "aliases": ["fast lane", "fastlane"],   # already normalized, name included
     "case_sensitive": False, "status": "active", "replaced_by": None, "related": [], "layer": "repo"}]}
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary`~~ (package) and `…glossary.matcher` — created here; this task owns the package
  marker because it is the first glossary module in the graph.
- ~~Reusing `parrot.metrics.matching.MetricMatcher`~~ — it returns one winner and skips questions under two
  tokens; importing `parrot.metrics` would also load heavy modules on the hook path.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/matcher.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Rules (spec §3 Module 4 — fixed)
- **Normalization** as above; keep, per token, its `(start, end)` character span in the *original* text so
  `surface` is the text as written and the gap heuristics can skip consumed spans.
- **Exact lane**: n-grams from `min(MAX_NGRAM, longest alias token count)` down to 1; greedy left to right,
  longest first; a consumed token cannot match again. A `case_sensitive` alias compares against the original
  tokens with accents stripped but **case kept** (so `T-ROC` does not match `t-roc`).
- **Fuzzy lane** (only when `fuzzy=True`): over unconsumed n-grams, candidates are aliases with the same token
  count, not case-sensitive, normalized length ≥ 6. Allowed distance: 1 for length 6–9, 2 for length ≥ 10.
  The closest alias wins; ties keep every tied sense. If `import rapidfuzz` fails, log once at warning and
  behave as `fuzzy=False`.
- **Result**: list of dicts with the keys of `TermMatch` (`surface`, `alias`, `lane`, `confidence`, `senses`)
  **plus `span: (start, end)`** — character offsets of `surface` in the input text — in text order. The span
  travels with each match because one matcher is shared by concurrent requests (a bot view runs `match` in
  worker threads), so per-call state such as `consumed_spans()` is not safe for callers that need spans;
  the gap queue (TASK-5785 / TASK-5797) reads `m["span"]`. `confidence` = 1.0 exact, `1 - distance / len(alias)` fuzzy. `senses` = every bank entry
  owning the alias, in bank order (the bank is already precedence-ordered).
- **Input cap**: only the first `MAX_INPUT_CHARS` characters are scanned.
- `match()` never raises: any internal error → `logger.warning(...)` and `[]`.

---

## Implementation Blueprint

### Steps (in order)
1. Write `normalize_text` and a private tokenizer that returns `(normalized_token, start, end)` triples — *why*:
   both lanes and `consumed_spans` work on token spans.
2. Index the bank in `__init__`: `normalized alias -> [entries]` and `token count -> set(aliases)`; keep
   case-sensitive aliases in a separate index keyed by their accent-stripped original — *why*: O(1) n-gram lookup.
3. Implement the exact lane, then the fuzzy lane, then assemble results.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/matcher.py` (CREATE)
```python
"""Deterministic glossary matching: exact longest-match plus a typo-tolerant lane (FEAT-917).

Standard library only at module level: this module runs in the coding-host prompt hook.
"""
from __future__ import annotations

import logging
import unicodedata
from typing import Any, Mapping

logger = logging.getLogger(__name__)

FUZZY_MIN_ALIAS_LEN = 6
MAX_NGRAM = 6
MAX_INPUT_CHARS = 4000


def normalize_text(text: str) -> str:
    """Casefold, strip accents and punctuation, collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in unaccented).split())


def _allowed_distance(alias_len: int) -> int:
    """Edit distance tolerated for an alias of ``alias_len`` characters (0 = exact only)."""
    if alias_len < FUZZY_MIN_ALIAS_LEN:
        return 0
    return 1 if alias_len <= 9 else 2


class GlossaryMatcher:
    """Resolve a text to the glossary aliases it contains."""

    def __init__(self, bank: Mapping[str, Any], *, fuzzy: bool = True) -> None:
        """Index the bank by normalized alias and by alias token count."""
        self._fuzzy = fuzzy
        self._consumed: list[tuple[int, int]] = []
        # FILL IN: build the alias indexes from bank["entries"] (missing/empty bank -> empty indexes)
        #   — bounded by the bank dict shape in the Codebase Contract

    def match(self, text: str) -> list[dict[str, Any]]:
        """Return match dicts (keys of TermMatch) in text order; never raises."""
        try:
            return self._match(text[:MAX_INPUT_CHARS])
        except Exception:  # noqa: BLE001 — matching must never fail a request or a hook
            logger.warning("glossary match failed", exc_info=True)
            self._consumed = []
            return []

    def consumed_spans(self) -> list[tuple[int, int]]:
        """Character spans consumed by the last match() call."""
        return list(self._consumed)

    def _match(self, text: str) -> list[dict[str, Any]]:
        # FILL IN: tokenize with spans; exact lane; fuzzy lane (lazy `from rapidfuzz.distance import Levenshtein`,
        #   ImportError -> warn once, skip lane); record self._consumed; return dicts sorted by start offset
        #   — bounded by the Rules above
        raise NotImplementedError
```
**Why this shape**: the public surface (`normalize_text`, constants, `GlossaryMatcher.match`,
`consumed_spans`) is fixed by spec §3 Module 4; everything else is private.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py` (CREATE)
```python
"""parrot.knowledge.wiki.glossary — glossary of internal terms (FEAT-917).

Import submodules directly. The public lazy export map is added by TASK-5787, once every exported
module exists; this module must never import anything eagerly, because the coding-host prompt hook
imports ``glossary.matcher`` / ``glossary.bank`` / ``glossary.render`` and must stay light.
"""
```
**Why**: the first task that creates a glossary module owns the package marker, so no later task needs an edge
just for `__init__.py`.

### FILL IN checklist
- [ ] `GlossaryMatcher.__init__` — alias indexes, case-sensitive index; bounded by the bank shape
- [ ] `GlossaryMatcher._match` — exact + fuzzy lanes, spans, ordering; bounded by the Rules
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] "fast lane" matches as one term and wins over "lane" on the same span; "lane" still matches elsewhere.
- [ ] "sabana" matches the alias "sábana" (stored normalized as "sabana").
- [ ] A case-sensitive alias `T-ROC` matches "T-ROC" and not "t-roc".
- [ ] Fuzzy: a 5-character alias never matches with a typo; a 6–9 character alias tolerates 1 edit; a ≥10
      character alias tolerates 2 edits; acronyms (case-sensitive) are exact-only.
- [ ] `fuzzy=False` disables the fuzzy lane; a failing `rapidfuzz` import degrades to exact matching.
- [ ] Two senses of one alias both appear in `senses`.
- [ ] Every match carries `span` with `text[start:end] == surface`.
- [ ] `import parrot.knowledge.wiki.glossary.matcher` does not import `rapidfuzz`.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py
import sys

import pytest

from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher, normalize_text


def _entry(term_id, name, aliases, case_sensitive=False):
    return {"term_id": term_id, "name": name, "definition": f"def of {name}", "aliases": aliases,
            "case_sensitive": case_sensitive, "status": "active", "replaced_by": None, "related": [],
            "layer": "repo"}


@pytest.fixture
def bank():
    return {"schema_version": 1, "version": "1", "entries": [
        _entry("term:fast-lane", "Fast Lane", ["fast lane"]),
        _entry("term:lane.sdd", "Lane", ["lane"]),
        _entry("term:lane.road", "Lane", ["lane"]),
        _entry("term:sabana", "Sábana", ["sabana", "weekly sheet"]),
        _entry("term:t-roc", "T-ROC", ["T-ROC"], case_sensitive=True),
        _entry("term:repo", "Repo", ["repo"]),
        _entry("term:consolidated", "Consolidated report", ["consolidation"]),
    ]}


def test_exact_longest_match(bank):
    text = "Use the fast lane, not the slow lane"
    matches = GlossaryMatcher(bank).match(text)
    assert [m["alias"] for m in matches] == ["fast lane", "lane"]
    assert len(matches[1]["senses"]) == 2
    start, end = matches[0]["span"]
    assert text[start:end] == matches[0]["surface"] == "fast lane"


def test_accents_and_case(bank):
    assert GlossaryMatcher(bank).match("send la sábana")[0]["senses"][0]["term_id"] == "term:sabana"
    assert GlossaryMatcher(bank).match("ask T-ROC")[0]["alias"] == "T-ROC"
    assert GlossaryMatcher(bank).match("ask t-roc") == []


def test_fuzzy_thresholds(bank):
    assert GlossaryMatcher(bank).match("the repp is down") == []          # 4 chars: exact only
    assert GlossaryMatcher(bank).match("la sabanna")[0]["lane"] == "fuzzy"  # 6 chars, 1 edit
    assert GlossaryMatcher(bank).match("consolidatoin")[0]["lane"] == "fuzzy"  # 13 chars, 2 edits


def test_fuzzy_disabled(bank):
    assert GlossaryMatcher(bank, fuzzy=False).match("la sabanna") == []


def test_matcher_without_rapidfuzz(bank, monkeypatch):
    monkeypatch.setitem(sys.modules, "rapidfuzz", None)
    monkeypatch.setitem(sys.modules, "rapidfuzz.distance", None)
    assert GlossaryMatcher(bank).match("la sabanna") == []


def test_normalize_text():
    assert normalize_text("  Sábana, ¡Semanal! ") == "sabana semanal"
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Verify the Codebase Contract; set this task `in-progress` in `sdd/tasks/index/wiki-glossary-terms.json`
   and commit only the index.
3. Implement from the blueprint; complete every `# FILL IN:`.
4. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
5. Commit only the listed files; close with `parrot sdd task close TASK-5781 wiki-glossary-terms verified`.
6. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 335s · Tokens: n/a. Matcher tests passed in the merge-tier run (the run's 2 failures are unrelated: issue:1a14d2dda7dc, issue:cfeee1f256a4). Review ref 75c2dd05dca1. No corrections.

**Deviations from spec**: none
