# TASK-6863: Defer required feature completion to host verification

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Closing the final task currently closes its feature before the host can identify missing work. See §2 and §3 M2 of the approved spec.

## Scope

**Ladder**: R7 · reuses Graph and task closure at `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591` and `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`. Does NOT Exist D2 (query: `rg 'acceptance_contract' packages/ai-parrot/src/parrot/sdd`) · est. 120 LOC for M2 across all its tasks.

- Retain task closure and defer the feature stamp.
- Distinguish readiness from completion.

**NOT in scope** — No host acceptance stamp, task note rewrite or test-kernel edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | MODIFY | Retain task closure and defer the feature stamp. |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` | MODIFY | Distinguish readiness from completion. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- `def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None` — `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`.
- `def reconcile_feature(dev_index: dict | None, report: WorktreeReport | None) -> ReconciledFeature` — `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:517`.

Task finalization calls closure at `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:719-727`. Keep `close_task.py:87-100` atomic replacement and the readiness checks in `worktree_status.py:428-440`.

### Does NOT Exist

- No acceptance-aware feature timestamp guard exists. Terminal state currently implies closure.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_task.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py#update_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#reconcile_feature"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Uses only the existing task writer and worktree reconciliation. The policy key is a literal.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:296` and §6. Base checked at `ecbe0f8d46`.
- `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:93` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:542` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. Retain the per-task status, completion, file and verification assignments, including idempotent retries, because finalization owns task history.
2. Gate only the first top-level timestamp for ordinary required feature indexes. Preserve any previous timestamp and keep existing brief, hotfix and absent-policy behavior. Reject unsupported policy on an ordinary feature before writing.
3. Make the required-index closed predicate depend on the feature stamp. Preserve terminal-task readiness, health checks and worktree reconciliation so a fully implemented feature still appears ready for host verification.
4. Exercise final-task closure and a repeated close on temporary copies with and without the header. Check that the real index is never touched.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` (MODIFY)

```python
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:93)
# occurrences: 1 (verified: grep -Fxc -- '    if all(t.get("status") == "done" for t in tasks):' packages/ai-parrot/src/parrot/sdd/scripts/close_task.py)
#     if all(t.get("status") == "done" for t in tasks):
# Before the task loop, after validating tasks in update_index.
    ordinary = data.get("type") == "feature" and index.parent.name != "briefs"
    if ordinary and "acceptance_contract" in data and data["acceptance_contract"] != "required":
        raise ValueError("unsupported acceptance_contract")
    defer_stamp = ordinary and data.get("acceptance_contract") == "required"
# Replace the anchor and its body after the unchanged task loop.
    if not defer_stamp and all(t.get("status") == "done" for t in tasks):
        data["completed_at"] = data.get("completed_at") or now
# FILL IN: document the write-once host handoff in update_index and check both excluded lanes — bounded by AC4 and AC5
```

**Why** — Leave the task assignments and atomic replacement intact. Only the first feature completion decision moves to the host.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` (MODIFY)

```python
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:542)
# occurrences: 1 (verified: grep -Fxc -- '    dev_closed = bool(dev_index.get("completed_at")) or (' packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py)
#     dev_closed = bool(dev_index.get("completed_at")) or (
# In reconcile_feature, replace just the dev_closed expression.
    required = dev_index.get("type") == "feature" and dev_index.get("acceptance_contract") == "required"
    dev_closed = bool(dev_index.get("completed_at")) or (
        not required and bool(dev_tasks) and all(t.get("status") in _TERMINAL_STATUSES for t in dev_tasks)
    )
# FILL IN: check readiness independently of dev_closed and preserve terminal fallback for excluded lanes — AC4 and AC5
```

**Why** — A completed task set can be ready for verification while the required feature remains open.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` — Verify task-level history and all existing completion timestamps survive repeated closure (AC5).
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` — Compare required, legacy and excluded lanes for ready and closed states (AC5).

## Acceptance Criteria

Covers: AC4, AC5

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.

## Validation Commands

- `pytest tests/sdd_scripts/test_worktree_status.py::TestReconcileFeature -q`
- `pytest tests/sdd_scripts/test_worktree_status.py::TestReadyForDone -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`

## Test Specification

Exercise the targeted regression commands and the following observable case. Exercise final-task closure and a repeated close on temporary copies with and without the header. Check that the real index is never touched.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6863
- Feature: sdd-acceptance
- Implementation SHA: 5620514e795489ad60c06d972caf1b63cb31ac09
- Closed at (UTC): 2026-12-29T12:47:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 114s · Tokens: n/a |
