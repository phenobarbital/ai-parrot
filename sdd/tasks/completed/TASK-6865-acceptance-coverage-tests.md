# TASK-6865: Prove coverage diagnostics and last-task behavior

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6863, TASK-6864
**Assigned-to**: unassigned

---

## Context

Exercise planning and closure through the same fixture so warnings cannot turn into hidden completion changes. See §2 and §3 M2 of the approved spec.

## Scope

**Ladder**: R7 · reuses Graph and task closure at `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591` and `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`. Does NOT Exist D2 (query: `rg 'acceptance_contract' packages/ai-parrot/src/parrot/sdd`) · est. 120 LOC for M2 across all its tasks.

- Check ownership, graph policy and lifecycle.

**NOT in scope** — No changes to the high-impact graph implementation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` | CREATE | Check ownership, graph policy and lifecycle. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
from pathlib import Path
import pytest
from parrot.sdd.scripts.close_task import update_index
from parrot.sdd.scripts.worktree_status import reconcile_feature
```

**Planned imports** — Verify these against §3 and the creating task before use. They are unavailable on the planning base.

```python
from parrot.sdd.scripts.check_task_graph import check_acceptance, check_graph
```

### Existing Signatures to Use

- `def check_graph(index_path: Path, root: Path) -> GraphReport` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591`.
- `def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None` — `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`.
- `def reconcile_feature(dev_index: dict | None, report: WorktreeReport | None) -> ReconciledFeature` — `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:517`.

Use the §2 mapping examples and M2 report after TASK-6864. Confirm the lifecycle predicates from TASK-6863 before running the final-task case.

### Does NOT Exist

- No pre-existing acceptance fixtures or implicit legacy opt-in. Create isolated fixtures in this file.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_acceptance_coverage.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py#update_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#reconcile_feature"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs the new required-index close and readiness predicates from TASK-6863. Needs check_acceptance and its graph findings from TASK-6864.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:296` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Use tmp_path for a §5 spec, tasks and per-spec index with independent legacy and required variants. Keep unrelated attributes to catch accidental rewrites.
2. Parametrize correct many-to-many mappings and one bad input at a time. Assert precise codes, tasks, source lines, severity, stale digest handling and safe refusal of escaping references.
3. Close the last task twice, compare timestamps and reconcile the index before and after a simulated host stamp. Retain the prior legacy, hotfix and brief rules.
4. Assert that a graph read leaves every file byte-identical and a malformed task cannot erase an independent dependency error.

### `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` (CREATE)

```python
"""Use only public calls to ensure actual file and index behavior matches the planner."""
import json
from pathlib import Path

import pytest
from parrot.sdd.scripts.check_task_graph import check_acceptance, check_graph
from parrot.sdd.scripts.close_task import update_index
from parrot.sdd.scripts.worktree_status import reconcile_feature

def test_mapping_matrix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Many-to-many, duplicate task/criterion, missing owner, unknown reference, drift, malformed policy and legacy inversion."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC3

def test_last_task_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Required last task stays ready and open. Existing timestamp, legacy, brief and hotfix behavior survive reruns."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC3
```

**Why** — Use only public calls to ensure actual file and index behavior matches the planner.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` — Complete fixtures and assertions for test_mapping_matrix, test_last_task_stamp (AC3).

## Acceptance Criteria

Covers: AC3, AC4, AC5

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_coverage.py -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. Assert that a graph read leaves every file byte-identical and a malformed task cannot erase an independent dependency error.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6865
- Feature: sdd-acceptance
- Implementation SHA: 39935e1d10ab6af44760126212e716f14e37cd7c
- Closed at (UTC): 2026-12-29T13:06:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 263s · Tokens: n/a |
