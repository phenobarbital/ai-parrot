---
kind: brief
slug: scheduler-schedule-owner
key: scheduler-schedule-owner
base_branch: dev
source:
  type: text
  ref: "user report 2026-12-22 — Target 'module_notifications' is unavailable in the ai-parrot scheduler"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-22'
---

# Brief: A scheduler must not run, fail or disable another application's schedules

## Problem

`navigator.service_scheduler` is shared by several applications. An ai-parrot server loads and fires every enabled
row, including rows that only another application (here navapi) can execute:

```
[WARNING] 2026-12-22 13:00:00,835 Parrot.AgentRegistry(registry.py:883) :: Bot module_notifications not found in registry
[WARNING] 2026-12-22 13:00:00,835 Parrot.Scheduler(base.py:1022) :: Target missing for schedule e7b4d7c4-b057-4a8d-b84d-385eb2d5235d: Target 'module_notifications' is unavailable
[ERROR] 2026-12-22 13:00:01,140 apscheduler.executors.default(base.py:205) :: Job "module_notifications_cron (...)" raised an exception
parrot.scheduler.base.TargetMissingError: Target 'module_notifications' is unavailable
```

`module_notifications` is navapi's sentinel scheduler agent (its FEAT-158); it never exists in an ai-parrot registry.

Consequences, from the code:

1. **Noise**: an ERROR with traceback on every tick.
2. **Foreign rows get disabled**: each miss increments `consecutive_failures` on the shared row, and the third
   consecutive one sets `enabled = false`, which stops the notification for navapi too.
3. **Stolen fires**: when both applications share Redis and the default `registered_name`, the fire is claimed
   before the target is resolved, so the wrong server can win the claim and the notification is not sent.

Consequences 2 and 3 were derived from the code; they have not been observed in a deployment.

## Root cause

`SchedulerManager.load_schedules_from_db` selects every enabled row with no notion of ownership
(`packages/ai-parrot-server/src/parrot/scheduler/base.py:771`), and the table has no column naming the owning
application. At fire time a missing target is treated like an execution error: `_execute_with_failure` stamps
`target_missing` (`base.py:1020`) through `PostgresRunState._FAILURE_SQL`, which computes
`enabled = (consecutive_failures + 1 < $4) AND enabled`
(`packages/ai-parrot-server/src/parrot/scheduler/runstate.py:148`). The Redis claim is taken earlier, in
`CoordinatedAsyncIOExecutor._claimed_run` (`packages/ai-parrot-server/src/parrot/scheduler/coordination.py:215`).

## Research findings

- **Adding a column breaks deployed servers.** The loader builds `ServiceSchedule(**record)` from `SELECT *`
  (`base.py:781`). Verified: an extra column raises
  `TypeError: ServiceSchedule.__init__() got an unexpected keyword argument`. The loader catches it per row, so a
  server without this fix would load **no** db schedule once the column exists. navapi pins
  `ai-parrot-server==3.0.0`, which has this code.
- **asyncdb behaviour** (`asyncdb/models/model.py`, `asyncdb/drivers/pg.py`): `Model.get` drops unknown columns;
  `Model.all` and `Model.filter` run `SELECT *` and construct `cls(**row)`, so they break the same way
  (`base.py:594` uses `all()`; navapi's `store.py` uses `filter()`). `Model.save` and `get` name every
  declared column (`INSERT ... RETURNING`, `SELECT <fields>`), so **declaring `owner` on the model would break
  every database that has not been migrated yet**.
- **Verified workaround**: wrapping `ServiceSchedule.__init__` after class creation to drop undeclared keys makes
  construction succeed with an extra column.
- **`update_schedule` also places jobs**: `base.py:725` adds the job to the local scheduler when a row is
  enabled, whoever owns it.
- **Prior decision changed here**: FEAT-644 AC11/AC12 (`sdd/specs/scheduler-manager-base.spec.md:741-742`) count
  `target_missing` toward the threshold; `tests/scheduler/test_base_fire.py:60` pins it.
- **Migrations**: the `scheduler` set has only `001_baseline`. Two tests pin the counts:
  `tests/migrations/test_packaging.py` (12 migrations in total) and `tests/migrations/test_runtime_baselines.py`
  (exactly one per server set).
- The scheduler package was identical on `origin/main` and `origin/dev` when researched.
- No related open ledger issue was found for the three scheduler files.

## Decisions

Answers from the user, 2026-12-22:

1. **Owner column, rolled out in two phases.** The code tolerates undeclared columns and filters by `owner` when the
   column exists. The migration ships in the same change but is applied only after every server that reads the table
   has been upgraded.
2. **A missing target on a `db` schedule is skipped without counting**: log a warning, leave the row untouched,
   never disable it. This supersedes FEAT-644 AC11/AC12 for `backend="db"`. Accepted tradeoff: a deleted or
   misspelled agent no longer auto-disables its schedule. `redis` and `code` schedules keep today's behaviour.
3. **Base branch: `dev`.**
4. **Brief only**: the user launches the worker.

Design choices made while writing this brief (review these):

5. `owner` is **not** declared on `ServiceSchedule`; it is read from the raw record and written with targeted SQL.
6. The server's identity is the setting `SCHEDULER_OWNER` (navconfig), unset by default.
7. A row with `owner IS NULL` is loaded by every server, as today. A row with an owner is loaded only by the server
   whose `SCHEDULER_OWNER` matches; a server without the setting loads only NULL-owner rows.
8. A run-now request for a missing target still raises, because a person asked for it, but it is not counted.

**Limit**: until rows are backfilled with an owner, consequence 3 (stolen fires) remains possible for them.

## Fix plan

- **HOTFIX-scheduler-schedule-owner-1** — Skip a missing target on `db` schedules without stamping, counting or disabling.
- **HOTFIX-scheduler-schedule-owner-2** — Tolerate undeclared columns; add `SCHEDULER_OWNER`, filter on load, stamp on create, and
  keep `update_schedule` from placing foreign jobs. Depends on 1 (same file).
- **HOTFIX-scheduler-schedule-owner-3** — Ship the `002_owner` migration and document the setting and rollout order. Depends on 2.

### Rollout (operator, after release)

1. Upgrade **every** application that reads the table, navapi included, to a release with this fix.
2. Set `SCHEDULER_OWNER` in each application (for example `ai-parrot` and `navapi`) and restart.
3. Run `parrot self migration upgrade --set scheduler`.
4. Backfill owners, then restart the schedulers. Check the rows first; for navapi:
   `UPDATE navigator.service_scheduler SET owner = 'navapi' WHERE method_name IN ('refresh_module_notification', 'refresh_dashboard_artifact');`

Backfilling before step 2 would stop navapi from loading its own rows.

### Follow-up outside this repository

navapi creates rows directly (`resources/module_notifications/store.py`, `db_create`) when it has no scheduler
manager in the process. Those rows keep a NULL owner until navapi calls the `stamp_owner` helper from task 2.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/scheduler/test_base_fire.py packages/ai-parrot-server/tests/scheduler/test_listeners.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/scheduler/test_ownership.py packages/ai-parrot-server/tests/scheduler/test_load_schedules.py packages/ai-parrot-server/tests/scheduler/test_models.py packages/ai-parrot-server/tests/scheduler/test_base_parity.py packages/ai-parrot-server/tests/scheduler/test_base_crud.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/migrations/test_runtime_baselines.py packages/ai-parrot-server/tests/migrations/test_packaging.py -q`
