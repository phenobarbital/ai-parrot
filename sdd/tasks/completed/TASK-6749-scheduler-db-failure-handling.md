# TASK-6749: Compensate failed schedule creation and propagate loader timeouts

**Feature**: FEAT-1078 — Scheduler database reliability
**Spec**: `sdd/specs/scheduler-base-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6748
**Discovered-from**: `issue:4f2cdca6d6f0`

## Context

Compensate failed schedule creation and propagate loader timeouts in the existing SchedulerManager. Serialize edits to packages/ai-parrot-server/src/parrot/scheduler/base.py after TASK-6748.

## Scope

Track whether add_job succeeded before removing its default-store entry during rollback. Attempt both job and row cleanup on a failed next-run write and preserve the original failure. Use the acquired driver's public underlying connection for direct asyncpg fetch/execute in the loader after verifying its interface. Propagate cancellation and timeouts at both SQL sites, including through the per-record handler. Preserve owner filtering, parameterized next-run updates, and existing handling of ordinary bad records.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Compensate failed schedule creation and propagate loader timeouts |
| `packages/ai-parrot-server/tests/scheduler/test_base_crud.py` | MODIFY | Scheduler behavior regression coverage |
| `packages/ai-parrot-server/tests/scheduler/test_load_schedules.py` | MODIFY | Scheduler behavior regression coverage |

## Codebase Contract

- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.add_schedule`
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.load_schedules_from_db`

Existing test import: `from parrot.scheduler import SchedulerManager`. Does NOT Exist: a separate public scheduler API for this repair.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_base_crud.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_load_schedules.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.add_schedule",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.load_schedules_from_db"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot-server/src/parrot/scheduler/base.py`, locate `await row.update(_connection=conn)`, `rows, error = await conn.query(query)` (each occurs once). Track whether add_job succeeded before removing its default-store entry during rollback. Attempt both job and row cleanup on a failed next-run write and preserve the original failure. Use the acquired driver's public underlying connection for direct asyncpg fetch/execute in the loader after verifying its interface. Propagate cancellation and timeouts at both SQL sites, including through the per-record handler. Preserve owner filtering, parameterized next-run updates, and existing handling of ordinary bad records.
2. In `packages/ai-parrot-server/tests/scheduler/test_base_crud.py` and `packages/ai-parrot-server/tests/scheduler/test_load_schedules.py`, extend the scheduler fixtures and assert the behavior below through the manager entry points.
3. Run the named regression modules from the feature checkout using its source path.

## Acceptance Criteria

- [ ] A failed next-run write leaves neither the created job nor its row. If add_job itself fails, cleanup does not remove a preexisting job. Cancellation and timeout at either loader SQL operation reach the caller.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_base_crud.py -q`
- `pytest packages/ai-parrot-server/tests/scheduler/test_load_schedules.py -q`

## Completion Note

- Task: TASK-6749
- Feature: scheduler-base-fixes
- Implementation SHA: 19eda9fc8059800e21c4502cb837d05669cfba16
- Closed at (UTC): 2026-12-22T16:20:31+00:00
- Fix commits: 4c37919a19733e1624764ff6e629d8ed928c8a10

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_note | Feedback coder-feedback:f1a45b36752f9cca682ef430: restored warn-and-return for an ordinary query error and logged failed cleanup; verified by 52 passing merge-tier tests. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 369s · Tokens: n/a |
