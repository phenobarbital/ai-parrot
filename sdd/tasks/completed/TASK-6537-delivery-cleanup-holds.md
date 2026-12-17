# TASK-6537: Enforce durable retention across cleanup and restart

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6536
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6536 supplies verified transfer receipts consumed by the engine.py cleanup guard.

## Scope

**Ladder**: R7 · reuses cleanup, gap D in §6 · est. 90 LOC (M5 total, AC7–8, retention guard and workflow)

Preflight all managers in cleanup and end_execution before any mutation. Serialize release with resolution and recheck hashes. Preserve active validation and conflict checks. Reconstruct holds on begin_execution and orphan discovery. Reject unknown or foreign ownership, regardless of timeout. Purge private bytes only after eligible removal succeeds. Aggregate unique receipt counts by cause, decision, backend and model. Exercise restart with both conflict flags, unknown activity, concurrent mutation, unrelated managers and repeated resolution.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Engine lifecycle |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Private recovery state |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression scenarios |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Source root packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/ (parrot.flows.dev_loop.sdd_coder). SddCoderEngine at engine.py:498. end_execution(self, execution_id: str) at :1039. cleanup at :3545 calls the manager at :3574. Resolve RecoveryReceipt from TASK-6535.

### Existing Signatures to Use

SddCoderEngine at engine.py:498. end_execution(self, execution_id: str) at :1039. cleanup at :3545 calls the manager at :3574. Resolve RecoveryReceipt from TASK-6535.

### Does NOT Exist

Conflict-only retention cannot authorize removal of rejected deliveries.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine"
  ]
}
```

## Implementation Notes

Limit this task to engine retention, metrics and recovery tests. Worker instructions and wiki edits belong to separate tasks.

## Implementation Blueprint

#### Interface Skeletons

```python
async def _require_cleanup_clear(self, execution_id: str) -> None:
    """Check durable holds under lock before any removal. Raise recovery_pending for unresolved or unknown state."""
```

Preflight all owned managers before the first removal. Keep active-work, validation and conflict checks. Apply the hold regardless of keep_conflicted, including orphan cleanup and restart. Serialize cleanup with capture and resolution. A decision pending transfer cannot release the source. Prevent end_execution from abandoning a hold. Resume under the same authenticated ownership after restart, restoring reservations from durable evidence only after verifying inactivity. Unknown ownership or missing records require explicit operator reconciliation. Legacy clean accepted attempts remain compatible. Never silently delete orphaned dirty work.

After eligible cleanup remove private payloads and keep a minimal audit receipt. Derive counts per model, outcome, decision and cause from unique receipts, including selected versus excluded paths and failed transfers. Report pending and unknown separately. Distinguish invalid contract, infrastructure and verified implementation defects. Do not issue model feedback or suspension for a contract error alone.

### Steps (in order)

1. Preflight all managers in cleanup and end_execution before any mutation. Serialize release with resolution and recheck hashes. Preserve active validation and conflict checks.
2. Reconstruct holds on begin_execution and orphan discovery. Reject unknown or foreign ownership, regardless of timeout. Purge private bytes only after eligible removal succeeds.
3. Aggregate unique receipt counts by cause, decision, backend and model. Exercise restart with both conflict flags, unknown activity, concurrent mutation, unrelated managers and repeated resolution.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Anchor `async def cleanup(` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545). Occurrences: 1, verified with grep -Fc.

Preflight all managers in cleanup and end_execution before any mutation. Serialize release with resolution and recheck hashes. Preserve active validation and conflict checks.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)

Anchor `"""Private, immutable recovery content for execution-owned deliveries."""` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Reconstruct holds on begin_execution and orphan discovery. Reject unknown or foreign ownership, regardless of timeout. Purge private bytes only after eligible removal succeeds.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)

Anchor `"""Admission and lossless recovery regressions for FEAT-1039."""` (packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Aggregate unique receipt counts by cause, decision, backend and model. Exercise restart with both conflict flags, unknown activity, concurrent mutation, unrelated managers and repeated resolution.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] Pending work survives restart and cannot be bypassed via keep_conflicted=false. Receipts yield stable metrics.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] Pending work survives restart and cannot be bypassed via keep_conflicted=false. Receipts yield stable metrics.
- [ ] Aggregate unique receipt counts by cause, decision, backend and model. Exercise restart with both conflict flags, unknown activity, concurrent mutation, unrelated managers and repeated resolution.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

test_cleanup_hold — Both conflict flags, restart, unknown state and cleanup racing capture preserve pending work. Metrics count each final decision once.

Aggregate unique receipt counts by cause, decision, backend and model. Exercise restart with both conflict flags, unknown activity, concurrent mutation, unrelated managers and repeated resolution. Run the full §4 temporary Git recovery scenario with fake dispatch, restart, forbidden edit, salvage and validation.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6537
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: 8fc3530657383c6eba8cb59c3eb5aff3cdc5c639
- Closed at (UTC): 2026-12-17T00:30:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation | recovery_review_required reused in place of recovery_pending (models.py outside file table); no separate orphan adoption; no single end-to-end scenario test. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 746s · Tokens: n/a |
