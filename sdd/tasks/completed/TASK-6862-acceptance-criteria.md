# TASK-6862: Parse numbered criteria and calculate the §5 digest

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

A shared parser prevents planning and closeout from assigning different identities to the same statement. See §2 and §3 M1 of the approved spec.

## Scope

**Ladder**: R7 · reuses Prose filtering at `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:124`. Does NOT Exist D1 (query: `rg 'def parse_criteria' packages/ai-parrot/src/parrot/sdd`) · est. 155 LOC for M1 across all its tasks.

- Define the typed reader, canonicalizer, hash and CLI.
- Check parser behavior and diagnostics.

**NOT in scope** — No graph, CLI registry or workflow edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py` | CREATE | Define the typed reader, canonicalizer, hash and CLI. |
| `packages/ai-parrot/tests/sdd/test_spec_criteria.py` | CREATE | Check parser behavior and diagnostics. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import argparse
import hashlib
import json
import re
from pathlib import Path
from pydantic import BaseModel, ConfigDict
from parrot.sdd.scripts.check_spec_ladder import _mask_fences
import pytest
```

**Planned imports** — Verify these against §3 and the creating task before use. They are unavailable on the planning base.

```python
from parrot.sdd.scripts.check_spec_criteria import canonical_id, main, parse_criteria
```

### Existing Signatures to Use

- `def _mask_fences(spec_md: str) -> str` — `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:106`.
- `def _prose(spec_md: str) -> str` — `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:124`.

Use `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:106-136` for masking. Its section helper expects level three. Use a level-two boundary here.

### Does NOT Exist

- No numbered §5 reader exists. The ladder's _section only recognizes level-three headings.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_spec_criteria.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py#_mask_fences",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py#_prose"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Reads only the existing ladder prose filter and writes the new parser and its tests.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:275` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Mask fences and HTML comments while preserving original line numbers so examples never acquire owners. Slice exactly one level-two §5 through the next level-one or level-two heading. Preserve nested headings, parse only top-level checkbox bullets and join indented continuations.
2. Accept plain or bold positive ASCII AC numbers with optional hyphen, padding and trailing colon. Reject zero, malformed IDs, aliases, empty text, unnumbered bullets and known placeholders with the §3 M2 codes so callers can distinguish repairable content.
3. Keep display order and checked state. Hash compact UTF-8 JSON of numerically sorted canonical ID/text pairs, collapsing whitespace only in normalized text. Omit the digest on invalid content so no broken mapping can be stamped.
4. Run both output modes on valid, invalid and unreadable specs because downstream automation relies on distinct exits 0, 1 and 2.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py` (CREATE)

```python
"""Read the acceptance criteria section of an SDD specification."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from parrot.sdd.scripts.check_spec_ladder import _mask_fences


class CriteriaReport(BaseModel):
    """Report §5 rows and findings, omitting the digest on error."""
    model_config = ConfigDict(extra="forbid", strict=True)
    # FILL IN: typed criterion and diagnostic rows plus optional digest — bounded by AC1


def canonical_id(raw: str) -> str:
    """Return a positive canonical AC identifier or raise ValueError on malformed input."""
    # FILL IN: full-match ASCII grammar and reject zero before canonicalizing — bounded by AC2


def parse_criteria(spec_md: str) -> CriteriaReport:
    """Parse only §5 and retain source lines, normalized collisions and placeholder diagnostics."""
    # FILL IN: preserve lines when masking comments and fences, parse and fingerprint pairs — bounded by AC1 and AC2


def main(argv: list[str] | None = None) -> int:
    """Read one UTF-8 spec without executing its contents. Emit text or JSON and return 0, 1 or 2."""
    # FILL IN: positional spec, --json, sanitized error and content diagnostics — bounded by AC1
```

**Why** — Use a single parser and digest for every caller. Reuse fence masking without losing physical line offsets to multiline comments.

### `packages/ai-parrot/tests/sdd/test_spec_criteria.py` (CREATE)

```python
"""Keep raw Markdown and normalized outputs side by side to catch accidental line or digest drift."""
import json
from pathlib import Path

import pytest
from parrot.sdd.scripts.check_spec_criteria import canonical_id, main, parse_criteria

def test_section_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fences, comments, continuations, repeated/missing §5, nested examples, adjacent headings and checked boxes."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC2

def test_criterion_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Alias collisions, zero and malformed IDs, placeholder codes, stable order/whitespace hash and changed statement."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC2
```

**Why** — Keep raw Markdown and normalized outputs side by side to catch accidental line or digest drift.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py` — Complete typed records, ID grammar, section reader, digest and CLI output (AC1).
- [ ] `packages/ai-parrot/tests/sdd/test_spec_criteria.py` — Complete fixtures and assertions for test_section_boundaries, test_criterion_identity (AC2).

## Acceptance Criteria

Covers: AC1, AC2

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC1** The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, and returns 0/1/2 for the documented cases.
- [ ] **AC2** AC1, AC-1 and AC01 canonicalize identically. Collisions, zero, malformed IDs, unnumbered criteria, empty sections and placeholders fail. Formatting and checked state leave the digest stable. Changed text invalidates it.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_spec_criteria.py -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. Run both output modes on valid, invalid and unreadable specs because downstream automation relies on distinct exits 0, 1 and 2.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6862
- Feature: sdd-acceptance
- Implementation SHA: d4f9c7c3126175267f22c1917fbe5a9383bb6902
- Closed at (UTC): 2026-12-29T12:48:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 208s · Tokens: n/a |
