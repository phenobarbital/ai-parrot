# TASK-6957: Lint the store and expose the standing API

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6955, TASK-6956
**Assigned-to**: unassigned

## Context

§3 M3 · Lint. Injected lookups keep lint usable without the wiki or installer.

TASK-6955 supplies StandingStore.load and parse_note. TASK-6956 supplies render_index and estimate_index_tokens.

## Scope

**Ladder**: R7 · reuses `re` (stdlib). Does NOT Exist `StandingLintReport` (query: `grep -rl StandingLint packages/ai-parrot/src/parrot`) · est. ~130 LOC

- Report standing store violations.
- Public standing memory API.
- Contract tests for lint too many notes.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/standing/lint.py` | CREATE | Report standing store violations |
| `packages/ai-parrot/src/parrot/memory/standing/__init__.py` | CREATE | Public standing memory API |
| `packages/ai-parrot/tests/memory/standing/test_lint.py` | CREATE | Contract tests for lint too many notes |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from collections.abc import Callable, Collection, Sequence
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict
from .render import estimate_index_tokens, render_index
from .store import StandingStore
from .models import StandingNote, parse_note
from .render import render_index
from .lint import LintFinding, StandingLintReport
from pathlib import Path
import pytest
from parrot.memory.standing.store import StandingStore
from parrot.memory.standing.render import render_index
from parrot.memory.standing.lint import lint_store
from pydantic import ConfigDict
```

### Existing Signatures to Use

No existing Python declaration needs an edit. Use the §3 interfaces and the dependencies listed above.

### Does NOT Exist

- No StandingLintReport or implicit ADR store exists. lint_store lives in the lint module.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/standing/lint.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/standing/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/memory/standing/test_lint.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Forbid extra model fields. Collect all parse errors and duplicate ids, then check active project counts, exact rendered tokens and lowercased word-set overlap, handling empty sets without division by zero. Include invalid-note diagnostics and a duplicate-id check even on malformed filename/id pairs.
2. Resolve overrides against all available pack ids. Check accepted ADRs and tracked globs only with supplied lookups so offline use remains possible.
3. Compare bytes even after the last retirement. Skip drift only with neither notes directory nor index. Test that only stale-glob warns and no check truncates the store.

### `packages/ai-parrot/src/parrot/memory/standing/lint.py` (CREATE)

```python
"""Report standing store violations."""

from collections.abc import Callable, Collection, Sequence
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict
from .render import estimate_index_tokens, render_index
from .store import StandingStore


MAX_NOTES: int = 60
MAX_INDEX_TOKENS: int = 800
DUPLICATE_OVERLAP: float = 0.8

class LintFinding(BaseModel):
    """One actionable store diagnostic."""
    model_config = ConfigDict(extra="forbid")
    code: Literal["invalid-note", "duplicate-id", "too-many-notes", "index-over-budget",
                  "near-duplicate", "override-missing", "adr-missing", "adr-not-accepted",
                  "index-drift", "stale-glob"]
    severity: Literal["error", "warning"]   # only stale-glob is a warning
    note_id: str = ""
    message: str

class StandingLintReport(BaseModel):
    """Complete lint findings for one store."""
    model_config = ConfigDict(extra="forbid")
    findings: list[LintFinding] = []
    @property
    def ok(self) -> bool:
        """True when no finding has severity `error`."""

def lint_store(
    store: StandingStore,
    *,
    pack_note_ids: Collection[str] = (),
    adr_status: Callable[[str], str | None] | None = None,
    tracked_files: Sequence[str] | None = None,
) -> StandingLintReport:
    """Run every check of §2 Overview "Lint".

    `adr_status(decision_id)` returns the decision's source status or None when it does not
    exist; with `adr_status=None` the two ADR checks are skipped. With `tracked_files=None` the
    stale-glob check is skipped. Check index drift against render_index, including an empty
    active set. Skip that check only if both notes directory and index are absent.
    Overlap is |A ∩ B| / min(|A|, |B|) over lowercased word tokens
    of the two rules. Never raises on a bad note: it becomes an `invalid-note` finding.
    """
# FILL IN: Forbid extra model fields. Collect all parse errors and duplicate ids, then check active project counts, exact rendered tokens and lowercased word-set overlap, handling empty sets without division by zero. Include invalid-note diagnostics and a duplicate-id check even on malformed filename/id pairs.
```

**Why** — Injected lookups keep lint usable without the wiki or installer.

### `packages/ai-parrot/src/parrot/memory/standing/__init__.py` (CREATE)

```python
"""Public standing memory API."""

from .models import StandingNote, parse_note
from .store import StandingStore
from .render import render_index
from .lint import LintFinding, StandingLintReport


__all__ = ["StandingNote", "StandingStore", "StandingLintReport", "LintFinding", "render_index", "parse_note"]
```

**Why** — Export only the six §2 names once their modules exist.

### `packages/ai-parrot/tests/memory/standing/test_lint.py` (CREATE)

```python
"""Contract tests for lint too many notes."""

from pathlib import Path

import pytest
from parrot.memory.standing.store import StandingStore
from parrot.memory.standing.render import render_index
from parrot.memory.standing.lint import lint_store


# FILL IN: isolate each code, including invalid-note and duplicate-id. Check both limit boundaries and empty-index drift.

def test_lint_too_many_notes(tmp_path: Path) -> None:
    """Lint too many notes."""
    # FILL IN: 61 active notes → `too-many-notes` error


def test_lint_index_over_budget(tmp_path: Path) -> None:
    """Lint index over budget."""
    # FILL IN: index over 800 tokens → error, nothing truncated


def test_lint_near_duplicate_rules(tmp_path: Path) -> None:
    """Lint near duplicate rules."""
    # FILL IN: overlap ≥ 0.8 → error; below → none


def test_lint_override_missing(tmp_path: Path) -> None:
    """Lint override missing."""
    # FILL IN: `overrides` naming no pack note → error


def test_lint_adr_missing_and_not_accepted(tmp_path: Path) -> None:
    """Lint adr missing and not accepted."""
    # FILL IN: both codes; skipped without a resolver


def test_lint_index_drift(tmp_path: Path) -> None:
    """Lint index drift."""
    # FILL IN: hand-edited `INDEX.md` → error


def test_lint_stale_glob_is_warning(tmp_path: Path) -> None:
    """Lint stale glob is warning."""
    # FILL IN: report stays ok
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `lint.py` — Report standing store violations. Follow M3 and the criteria below.
- [ ] `test_lint.py` — Contract tests for lint too many notes. Follow M3 and the criteria below.

## Acceptance Criteria

Covers: AC4, AC5, AC6

- [ ] A store with more than 60 active notes, or an index over 800 tokens, fails lint; no note is dropped or truncated to make it pass.
- [ ] Lint fails on a duplicate id, two near-duplicate rules, an `overrides` target that no pack defines, an `INDEX.md` that differs from the render, and an ADR pointer whose decision is missing or not accepted.
- [ ] A glob that matches no tracked file is a warning and does not fail lint.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/standing/test_lint.py -q`

## Test Specification

- `test_lint_too_many_notes` — 61 active notes → `too-many-notes` error
- `test_lint_index_over_budget` — index over 800 tokens → error, nothing truncated
- `test_lint_near_duplicate_rules` — overlap ≥ 0.8 → error; below → none
- `test_lint_override_missing` — `overrides` naming no pack note → error
- `test_lint_adr_missing_and_not_accepted` — both codes; skipped without a resolver
- `test_lint_index_drift` — hand-edited `INDEX.md` → error
- `test_lint_stale_glob_is_warning` — report stays ok

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6957
- Feature: memory-design-standing
- Implementation SHA: 37fa5ec0e6a7208ecba6ba046baa1d3f8b165b71
- Closed at (UTC): 2026-12-31T20:11:07+00:00
- Fix commits: 10aec61864bd52ce90b3bd128a6e40e0064d49ef

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 164s · Tokens: n/a |
