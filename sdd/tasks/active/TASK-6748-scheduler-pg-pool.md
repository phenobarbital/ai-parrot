# TASK-6748: Create an owned PostgreSQL pool for scheduler fallback

**Feature**: FEAT-1078 — Scheduler database reliability
**Spec**: `sdd/specs/scheduler-base-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Discovered-from**: `issue:1e0c01b50971`

## Context

Create an owned PostgreSQL pool for scheduler fallback in the existing SchedulerManager. First edit to packages/ai-parrot-server/src/parrot/scheduler/base.py, with isolated scheduler lifecycle tests.

## Scope

Use asyncdb.AsyncPool with the selected DSN and await connect() before publishing the pool. Reuse the same initialization path for lazy acquisition and headless startup. Ensure simultaneous callers share a usable pool, and that connection failure permits a retry. Preserve injected pools and app agentdb precedence and close only manager-owned pools at shutdown.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Create an owned PostgreSQL pool for scheduler fallback |
| `packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py` | MODIFY | Scheduler behavior regression coverage |
| `packages/ai-parrot-server/tests/scheduler/test_headless.py` | MODIFY | Patch `AsyncPool` instead of `AsyncDB` (added with user approval) |

## Codebase Contract

- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager._get_connection_pool`
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless`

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
      "path": "packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_headless.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager._get_connection_pool",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot-server/src/parrot/scheduler/base.py`, locate `self._pool = AsyncDB("pg", dsn=default_dsn)`, `self._pool = AsyncDB("pg", dsn=dsn)` (each occurs once). Use asyncdb.AsyncPool with the selected DSN and await connect() before publishing the pool. Reuse the same initialization path for lazy acquisition and headless startup. Ensure simultaneous callers share a usable pool, and that connection failure permits a retry. Preserve injected pools and app agentdb precedence and close only manager-owned pools at shutdown.
2. In `packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py`, extend the scheduler fixtures and assert the behavior below through the manager entry points.
3. Run the named regression modules from the feature checkout using its source path.

## Acceptance Criteria

- [ ] Both construction paths support acquire(). Tests cover startup, lazy initialization, failed connection retry and owned versus borrowed shutdown.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py -q`
