# TASK-6412: Validate repository config and atomic scoped edit candidates

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Owns lint.py, models.py and test_lint.py only; creates pure candidate helpers and LintReport.skipped independently of TASK-6411's subprocess changes.

## Context

Implements spec §3 M1 and its corresponding §4 regressions. Implement the three declared private helpers _ruff_config, _apply_scoped_fixes and _changes_within_scope; leave live orchestration to TASK-6413.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses `lint.py:150,216`, `models.py:191,220`, `procs.py:92`; search N1 in spec §6 · est. ~320 LOC (whole M1; this task owns only its slice)

- Implement the three declared private helpers _ruff_config, _apply_scoped_fixes and _changes_within_scope; leave live orchestration to TASK-6413.
- Discover the nearest in-checkout Ruff config with .ruff.toml > ruff.toml > [tool.ruff] precedence. A pyproject lacking the table does not stop upward lookup. Reject malformed, cyclic, outside-root or symlink-escaping extend chains.
- Apply only safe enabled complete fix groups whose full replacement ranges and zero-width insertion points belong to original authorized ranges. Reject malformed, overlapping/conflicting groups atomically; apply survivors from end to start.
- Validate whole candidate diffs against original-side ranges without heuristic matching. Preserve Unicode, CRLF, missing final newline and unchanged bytes. None grants full-file scope only when explicitly authorized by the caller; [] grants none.
- Add LintReport.skipped with an independent default list. Update LintConfig documentation for broadened format_scope semantics without changing defaults or adding public fields.

**NOT in scope**: No live source writes, new configuration model, CLI, transaction machinery, or changes to the engine merge gates.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | Configuration and pure candidate validation |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Skip report field and policy documentation |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` | MODIFY | Config and edit-boundary tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import difflib
import json
import tomllib
from pathlib import Path
from typing import List, Optional, Tuple
from pydantic import BaseModel, Field
import pytest
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

lint.py:129 parse_unified_hunks(diff_text: str) -> List[Tuple[int,int]] excludes deletion-only hunks. detect_formatter(cwd: str, configured: str) -> str is at :70. run_lint_pass begins at :216; insert new helpers immediately before it. models.py:191 LintConfig fields remain autofix=True, formatter='auto', error_select=['E9','F63','F7','F82'], format_scope='changed-lines', autofix_unfixable=['F401']; LintReport at :220 has no skipped field. Its Field(default_factory=list) pattern is established at :224. test_lint.py imports pytest at :8 and existing APIs at :10–12.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#parse_unified_hunks`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#detect_formatter`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport`

### Does NOT Exist

- No _ruff_config, _apply_scoped_fixes or _changes_within_scope exists in lint.py at planning time; these three names are declared by the spec.
- No packaged lint_scope helper or atomic autofix service exists. scripts/sdd/lint_new.py filters diagnostics, not all edits of a fix.
- Ruff check has no --fix --range API. Do not execute a whole-file fixer to construct candidates.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#parse_unified_hunks",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#detect_formatter",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport"
  ]
}
```

## Implementation Notes

Use the shared main-checkout venv and prefix worktree tests with
`PYTHONPATH=packages/ai-parrot/src`. Do not run `uv sync` in the worktree.
Use Black for Python formatting only within authorized edits; never use a whole-file
autofix as a validation shortcut. Keep logs under `artifacts/logs/FEAT-1025/`.
No new dependency, public API, package or undeclared file is authorized.
Blueprint gaps are planning instructions; delivered source must contain no placeholders.


## Implementation Blueprint

### Steps (in order)

1. Add skipped and describe conditional write policy — existing serialized fields and defaults must remain compatible.
2. Implement config discovery and extension validation before candidate generation — external or invalid policy cannot authorize edits.
3. Implement complete-group coordinate validation and original-side diff confinement — intersection with one changed line is insufficient.
4. Add focused pure helper regressions before changing the orchestration — these tests define the permissions TASK-6413 consumes.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:216`.

```text
async def run_lint_pass(
```

```python
# Insert these private helpers BEFORE run_lint_pass.
def _ruff_config(cwd: str, path: str) -> Tuple[Optional[str], str]:
    """Resolve in-repository configuration; reject unsafe inheritance."""
    # FILL IN: nearest config/precedence/extend validation; AC2, AC5, AC14.

def _apply_scoped_fixes(
    source: str, findings: List[dict], ranges: Optional[List[Tuple[int, int]]],
) -> Tuple[str, List[str]]:
    """Apply complete safe non-overlapping groups; return candidate and skips."""
    # FILL IN: exclusive ends, atomic rejection, boundaries and conflicts; AC3.
    # Retain exact original newline bytes and apply accepted edits back-to-front.

def _changes_within_scope(
    before: str, after: str, ranges: Optional[List[Tuple[int, int]]],
) -> bool:
    """Verify every edit; None means explicitly authorized full-file scope."""
    # FILL IN: original-side diff with heuristic matching disabled; AC1, AC4.
    # Never authorize an insertion at an ambiguous boundary.
```

**Why**: Configuration and pure candidate validation implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:191`.

```text
class LintConfig(BaseModel):
```

```python
# Preserve LintConfig fields/defaults; revise its docstring only:
# autofix requires explicit repository Ruff policy and verified owned scope.
# format_scope controls Ruff fixes AND formatting; file is engine-only opt-in.
# Inside the existing LintReport(BaseModel), AFTER tool_error: str = "":
    skipped: List[str] = Field(default_factory=list)
# Document "<repo-relative-path>: <reason-code> <detail>", "." for pass-level skips.
```

**Why**: Skip report field and policy documentation implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py:246`.

```text
async def test_unusable_diff_base_falls_back_to_whole_file(tmp_path):
```

```python
# Append helper tests near the existing scope tests; KEEP the old orchestration
# expectations until TASK-6413 replaces their unsafe fallback behavior.
# Add private helper imports locally, after this task creates them.
def test_scoped_fix_group_is_atomic() -> None:
    """One external import edit rejects the whole fix, not an independent fix."""
    # FILL IN: construct real-shaped Ruff JSON and assert exact candidate; AC3.

def test_scope_preserves_original_bytes() -> None:
    """Unicode, CRLF and no-final-newline retain untouched original content."""
    # FILL IN: parameterize boundaries and conflicts; AC1, AC3, AC4.

def test_ruff_config_precedence_and_extend(tmp_path: Path) -> None:
    """Nearest declared local configuration wins and unsafe chains fail closed."""
    # FILL IN: root/nested/table/precedence/cycle/malformed/escape matrix; AC2.

def test_lint_report_skipped_defaults_are_independent() -> None:
    """Each report has a separate empty skip list and preserves old fields."""
    # FILL IN: validate default, independence and model_dump compatibility.
```

**Why**: Config and edit-boundary tests implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Complete configuration traversal and local extend validation.
- [ ] Complete safe-group and original-byte confinement algorithms.
- [ ] Add all config/boundary/metadata/conflict/report regressions; no source writes in these helper tests.

## Acceptance Criteria

- [ ] Configuration helpers implement the entire discovery/extend matrix; malformed or escaping config never yields a usable path (AC2/AC5).
- [ ] Safe multi-edit fixes are all-or-nothing; unsafe metadata, invalid coordinates and conflicting groups are rejected (AC3).
- [ ] Whole-candidate validation detects modifications/deletions of untouched original lines and unauthorized insertions, including Unicode/CRLF/boundary fixtures (AC1/AC4).
- [ ] skipped defaults to an independent empty list and all old report/config fields preserve their type/default (AC5/AC8).

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py -q`

## Test Specification

1. Configuration helpers implement the entire discovery/extend matrix; malformed or escaping config never yields a usable path (AC2/AC5).
2. Safe multi-edit fixes are all-or-nothing; unsafe metadata, invalid coordinates and conflicting groups are rejected (AC3).
3. Whole-candidate validation detects modifications/deletions of untouched original lines and unauthorized insertions, including Unicode/CRLF/boundary fixtures (AC1/AC4).
4. skipped defaults to an independent empty list and all old report/config fields preserve their type/default (AC5/AC8).

Use temporary repositories and controlled tool output for failures; real installed
tools only for the integration cases that require them. Never use provider credentials.
Preserve existing regression coverage and assert observable outputs/state, not implementation details.

## Agent Instructions

1. Work in the FEAT-1025 feature worktree based on `dev`; provision it through
   `parrot sdd worktree ensure` under the sdd-start workflow.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/sdd-lint-diff-scope.json`.
3. Reverify this contract and every dependency-created anchor before editing.
   Update stale contract evidence first; stop on a spec/convention conflict.
4. Implement only the declared files and complete every bounded blueprint gap.
5. Run the Validation Commands and applicable source/asset checks; save evidence.
6. Commit only task-owned implementation files, preserving unrelated staging.
7. Finalize using `parrot sdd task finalize` with real `TaskCompletionEvidence`
   and the exact implementation HEAD. Let it own the Completion Note and move;
   inspect and commit only its returned SDD staged paths. Do not manually move
   this file, fabricate evidence or fall back to legacy close scripts.

## Completion Note


- Task: TASK-6412
- Feature: sdd-lint-diff-scope
- Implementation SHA: 7d0ea9ab850b09a9a77ff4d7e05a340ff06ec592
- Closed at (UTC): 2026-12-14T18:34:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 493.5s · Tokens: n/a |
