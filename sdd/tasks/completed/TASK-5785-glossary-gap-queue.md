# TASK-5785: Glossary gap queue — jargon candidates and service gap methods

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5783
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6. The glossary grows from observed holes: tokens that *look like* jargon and matched nothing
are counted per plane, listed by frequency, then promoted to a term or dismissed. Only the token, its counters
and timestamps are stored — never the question.

---

## Scope

- Create `glossary/gaps.py` (stdlib only): `GAP_RETENTION_DAYS`, `MAX_GAPS_PER_TEXT`, `jargon_candidates`.
- Add to `GlossaryService` (file created by TASK-5783): `record_gaps`, `list_gaps`, `dismiss_gap`,
  `promote_gap`, `purge_gaps`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py`.

**NOT in scope**: calling `record_gaps` from bots (TASK-5797) or exposing gaps in the CLI (TASK-5792) / MCP (TASK-5787).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | CREATE | Candidate extraction |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` | MODIFY | Gap methods on `GlossaryService` |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.store import WikiStoreBusy                         # verified: parrot/knowledge/wiki/operations.py:26
from parrot.knowledge.wiki.glossary.models import GapCandidate, GlossaryTerm  # TASK-5780
from parrot.knowledge.wiki.glossary.service import GlossaryService            # TASK-5783
```

### Existing Signatures to Use
```python
# glossary/store.py (TASK-5783)
class GlossaryStore(SQLiteWikiStore):
    async def glossary_transaction(self, operation: str) -> AsyncIterator[aiosqlite.Connection]
    # glossary_gaps(token TEXT PRIMARY KEY, count INTEGER NOT NULL, first_seen TEXT NOT NULL,
    #               last_seen TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open')
# packages/ai-parrot/src/parrot/knowledge/wiki/store.py
class SQLiteWikiStore:
    async def _read(self) -> AsyncIterator[aiosqlite.Connection]            # line 1843 (asynccontextmanager)
# glossary/service.py (TASK-5783)
class GlossaryService:
    async def add_term(self, term: GlossaryTerm, *, asserted_by: str | None = None, source_file: str | None = None) -> str
    @property
    def store(self) -> GlossaryStore
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.gaps`~~ — created here.
- ~~A common-word list~~ — decided out of scope (spec §8): only atypical token shapes are candidates.
- ~~Reading `glossary_gaps` through `_read()` before the table exists~~ — on a fresh plane the table may be
  missing; `list_gaps` must return `[]` when `sqlite_master` has no `glossary_gaps` row.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#WikiStoreBusy",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._read"
  ]
}
```

---

## Implementation Notes

### Candidate rules (spec §3 Module 6 — fixed)
A candidate is a token **outside every consumed span** that is one of:
1. an upper-case acronym: 2–10 characters of letters and digits with at least two letters (`TROC`, `KPI2`);
2. CamelCase or mixedCase (`SalesBoard`, `iPlan`);
3. a token containing a digit, hyphen or underscore together with at least one letter (`T-ROC`, `q4_close`);
4. a quoted phrase (`"…"`, `“…”`, `'…'`) of at most 5 words.
Candidates come back in text order, de-duplicated, at most `MAX_GAPS_PER_TEXT` (20). Ordinary lower-case words
are never candidates.

### Service rules
- `record_gaps(tokens)`: upsert — insert with `count=1, first_seen=last_seen=now`, or `count+1, last_seen=now`;
  skip tokens whose row is `dismissed`. Timestamps are ISO-8601 UTC. A `WikiStoreBusy` is swallowed (returns 0)
  because gap recording is best-effort and must never slow down or fail a request.
- `list_gaps(status="open", limit=50)`: ordered by count descending, then last_seen descending.
- `promote_gap(token, term)`: `add_term` with `token` appended to the term's aliases (if not already there),
  then delete the gap row; returns the term id.
- `purge_gaps(now=None)`: delete `open` rows whose `last_seen` is older than `GAP_RETENTION_DAYS`; returns rows deleted.

---

## Implementation Blueprint

### Steps (in order)
1. Create `gaps.py` — *why*: pure, stdlib-only candidate extraction the bot path calls per request.
2. Add the five methods to `GlossaryService` — *why*: persistence stays in the service.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` (CREATE)
```python
"""Jargon-candidate extraction for the glossary gap queue (FEAT-917). Standard library only."""
from __future__ import annotations

import re
from typing import Sequence

GAP_RETENTION_DAYS = 90
MAX_GAPS_PER_TEXT = 20
MAX_QUOTED_WORDS = 5


def jargon_candidates(text: str, consumed: Sequence[tuple[int, int]]) -> list[str]:
    """Candidate tokens in text order, de-duplicated, capped at MAX_GAPS_PER_TEXT.

    Args:
        text: The original text that was matched.
        consumed: Character spans already covered by glossary matches (``GlossaryMatcher.consumed_spans``).
    """
    # FILL IN: quoted phrases first (record their spans), then word tokens with re.finditer;
    #   skip anything overlapping `consumed`; apply the four shape rules — bounded by Candidate rules
    raise NotImplementedError
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` (MODIFY)
```python
# AFTER — append these methods at the end of class GlossaryService (file created by TASK-5783;
# verify the class's last method before inserting). New imports at the top of the module:
#   from datetime import datetime, timedelta, timezone
#   from typing import Sequence
#   from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS
#   from parrot.knowledge.wiki.glossary.models import GapCandidate
#   from parrot.knowledge.wiki.store import WikiStoreBusy

    async def record_gaps(self, tokens: Sequence[str]) -> int:
        """Upsert counters for ``tokens``; returns rows written. A busy writer lock is swallowed (returns 0)."""
        if not tokens:
            return 0
        try:
            async with self._store.glossary_transaction("glossary_record_gaps") as conn:
                # FILL IN: skip dismissed; INSERT ... ON CONFLICT(token) DO UPDATE SET count = count + 1, last_seen = ?
                raise NotImplementedError
        except WikiStoreBusy:
            self.logger.debug("glossary gap recording skipped: writer busy")
            return 0

    async def list_gaps(self, *, status: str = "open", limit: int = 50) -> list[GapCandidate]:
        """Rows ordered by count descending, then last_seen descending ([] when the table does not exist)."""
        raise NotImplementedError  # FILL IN

    async def dismiss_gap(self, token: str) -> bool:
        raise NotImplementedError  # FILL IN: UPDATE status = 'dismissed'

    async def promote_gap(self, token: str, term: GlossaryTerm) -> str:
        """add_term(term) with ``token`` added to its aliases, then delete the gap row."""
        raise NotImplementedError  # FILL IN

    async def purge_gaps(self, *, now: datetime | None = None) -> int:
        raise NotImplementedError  # FILL IN: open rows with last_seen < now - GAP_RETENTION_DAYS
```
**Why**: method names and signatures are spec §3 Module 6; the busy-lock swallow is what keeps a request
from ever waiting on gap bookkeeping.

### FILL IN checklist
- [ ] `jargon_candidates` — four shape rules, consumed spans, cap
- [ ] `record_gaps` / `list_gaps` / `dismiss_gap` / `promote_gap` / `purge_gaps`
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `jargon_candidates('ask TROC about SalesBoard q4_close and "la sábana grande" today', [])` returns
      `["TROC", "SalesBoard", "q4_close", "la sábana grande"]` in text order; ordinary words are absent.
- [ ] Tokens inside consumed spans are skipped; at most 20 candidates are returned.
- [ ] `record_gaps` increments counters; a dismissed token is never re-recorded.
- [ ] `list_gaps` orders by count then recency; returns `[]` on a plane with no gap table.
- [ ] `purge_gaps` removes open rows older than 90 days and keeps newer ones.
- [ ] `promote_gap` creates the term with the token as an alias and removes the gap row.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py
from datetime import datetime, timedelta, timezone

import pytest

from parrot.knowledge.wiki.glossary.gaps import jargon_candidates
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


def test_jargon_candidates_shapes():
    text = 'ask TROC about SalesBoard q4_close and "la sábana grande" today'
    assert jargon_candidates(text, []) == ["TROC", "SalesBoard", "q4_close", "la sábana grande"]
    start = text.index("TROC")
    assert "TROC" not in jargon_candidates(text, [(start, start + 4)])


@pytest.fixture
def service(tmp_path):
    return GlossaryService.from_dir(tmp_path / "plane", read_only=False)


async def test_gap_record_dismiss_purge(service):
    assert await service.list_gaps() == []
    await service.record_gaps(["TROC", "KPI2"])
    await service.record_gaps(["TROC"])
    gaps = await service.list_gaps()
    assert [(g.token, g.count) for g in gaps] == [("TROC", 2), ("KPI2", 1)]
    await service.dismiss_gap("KPI2")
    await service.record_gaps(["KPI2"])
    assert [g.token for g in await service.list_gaps()] == ["TROC"]
    future = datetime.now(timezone.utc) + timedelta(days=91)
    assert await service.purge_gaps(now=future) == 1


async def test_promote_gap(service):
    await service.record_gaps(["TROC"])
    term_id = await service.promote_gap("TROC", GlossaryTerm(name="T-ROC", definition="The company."))
    assert "TROC" in (await service.get_term(term_id)).aliases
    assert await service.list_gaps() == []
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5783 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5785 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-terra
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 359s · Tokens: n/a. Merge-tier run: 54 passed. Review fix f4dbe50f6b: apostrophes no longer open a quoted phrase. Feedback: regex-matches-apostrophes-as-quotes.

**Deviations from spec**: single quotes delimit a phrase only when not inside a word
