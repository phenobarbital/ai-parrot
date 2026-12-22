# TASK-6750: Emit one manager warning per skipped database schedule

**Feature**: FEAT-1078 — Scheduler database reliability
**Spec**: `sdd/specs/scheduler-base-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6749
**Discovered-from**: `issue:db891c2439e4`

## Context

Emit one manager warning per skipped database schedule in the existing SchedulerManager. Serialize edits to packages/ai-parrot-server/src/parrot/scheduler/base.py after TASK-6749.

## Scope

For database definitions, emit resolver details at DEBUG for unknown kinds, resolver exceptions, and missing targets. Keep the existing TargetMissingError and the outer skip warning. Preserve other backends’ diagnostics and existing failure accounting. Exercise the normal fire path with a counting log capture scoped to the manager.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Emit one manager warning per skipped database schedule |
| `packages/ai-parrot-server/tests/scheduler/test_base_fire.py` | MODIFY | Scheduler behavior regression coverage |

## Codebase Contract

- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager._execute_job`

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
      "path": "packages/ai-parrot-server/tests/scheduler/test_base_fire.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager._execute_job"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot-server/src/parrot/scheduler/base.py`, locate `"Target resolver is unavailable for %s/%s"`, `"Could not resolve target %s: %s"`, `"Target %s/%s is missing"` (each occurs once). For database definitions, emit resolver details at DEBUG for unknown kinds, resolver exceptions, and missing targets. Keep the existing TargetMissingError and the outer skip warning. Preserve other backends’ diagnostics and existing failure accounting. Exercise the normal fire path with a counting log capture scoped to the manager.
2. In `packages/ai-parrot-server/tests/scheduler/test_base_fire.py`, extend the scheduler fixtures and assert the behavior below through the manager entry points.
3. Run the named regression modules from the feature checkout using its source path.

## Acceptance Criteria

- [ ] Each database target-miss case produces one manager WARNING and retains the skip reason without incrementing failures. Non-database diagnostics retain their existing severity.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_base_fire.py -q`

## Completion Note

- Task: TASK-6750
- Feature: scheduler-base-fixes
- Implementation SHA: bd8b4ba667a7cfa0dc8c07b16b0fdd15f9fa60b0
- Closed at (UTC): 2026-12-22T16:24:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 92s · Tokens: 86867 total |
