---
title: "Scheduler backends in multi worker deployments"
---

# Scheduler backends in multi-worker deployments

## Overview

When more than one aiohttp or gunicorn worker loads the same schedule, each
local APScheduler can see the same due fire. The scheduler claims each fire
before it runs so an agent, callback, or `send_result` email is executed once.

## Backends and coordination

Each schedule has one persistence backend:

| Backend | Definition and run state | Restart behaviour |
| --- | --- | --- |
| `db` | `navigator.service_scheduler` and its UTC run-state columns | Reloaded by `load_schedules_from_db()` |
| `redis` | Versioned JSON job definition in the namespaced Redis jobstore and a Redis run-state hash | Reloaded by `RedisJobStore` |
| `code` | In-process `CodeJobRecord` and `MemoryRunState` | Recreated by decorator/object scanning |

The `redis` backend is also the coordinator whenever a Redis jobstore is
attached. In a multi-worker deployment, fire claims are therefore forced to
Redis; `SCHEDULER_COORDINATION=none` applies only when no Redis jobstore is
attached. A single-process deployment without a Redis jobstore may use
`none`.

### Running the aiohttp server without Redis

`SCHEDULER_REDIS` governs the whole Redis attachment on the aiohttp startup
path — the `redis` jobstore, the `RedisRunState` client, and the forced
`RedisFireCoordinator`. It defaults to `true`, so existing deployments are
unchanged.

Set `SCHEDULER_REDIS=false` only for a **single worker** (a dev box, or an
install whose schedules are all `backend="db"`). The scheduler then starts
with the in-memory `default` jobstore and a `NullFireCoordinator`, and fires
without claiming a lock. With it left at `true` and Redis unreachable, every
fire — `db` schedules included — is skipped and stamped
`last_status='lock_unavailable'`, because the coordinator cannot claim.

Two or more workers must keep `SCHEDULER_REDIS=true`: without a shared
coordinator each worker fires every schedule independently.

Every Redis key is namespaced by the manager's `registered_name` (which
defaults to `scheduler_manager`). Jobstore keys, run-state hashes, and fire
coordination keys use the `parrot:scheduler:{registered_name}:` prefix, so
separate managers do not claim one another's fires.

| Key | Purpose | Default |
| --- | --- | --- |
| `SCHEDULER_REDIS` | Attach Redis on the aiohttp startup path: jobstore, run state and fire coordinator | `true` |
| `SCHEDULER_COORDINATION` | `redis` or `none` fire coordination mode | `none`, unless a Redis jobstore is attached |
| `SCHEDULER_REDIS_DB` | Redis database used by the scheduler jobstore and coordinator | Redis client's configured database |
| `SCHEDULER_FIRE_LOCK_TTL` | Seconds before a scheduled-fire claim expires | `86400` |
| `SCHEDULER_RUN_NOW_LOCK_TTL` | Seconds before a run-now guard expires | `3600` |
| `SCHEDULER_MAX_CONSECUTIVE_FAILURES` | Consecutive failed runs before auto-disable: `error`, plus `target_missing` for `redis` and `code` schedules only. A `db` fire with a missing target is skipped, not counted | `3` |
| `SCHEDULER_ALERT_RECIPIENTS` | Comma-separated recipients for the single auto-disable alert | unset |
| `SCHEDULER_OWNER` | Name of this application in the shared schedule table, read when the scheduler manager is created (see [Several applications sharing the table](#several-applications-sharing-the-table)). A blank value counts as unset | unset |

### How a fire is claimed

Before running a coroutine job, a Redis-coordinated worker atomically writes
`parrot:scheduler:{registered_name}:fire:{job_id}:{iso_run_time}` with
`SET NX EX`. The worker that creates that key runs the job; other workers skip
that same due time. The fire-lock TTL is controlled by
`SCHEDULER_FIRE_LOCK_TTL`.

The claim key only deduplicates when every worker computes the same due time,
so triggers are built deterministically:

- `interval` schedules are anchored at the UTC epoch (`INTERVAL_ANCHOR` in
  `parrot.scheduler.coordination`). Fires land on `1970-01-01T00:00Z + n *
  interval` on every worker and across restarts — e.g. a 5-minute interval
  fires at `:00`, `:05`, `:10`, … rather than five minutes after the worker
  started. This applies to `db`, `redis` and `code` (`@schedule`) jobs.
- `cron`, `crontab`, `daily`, `weekly` and `monthly` triggers are already
  deterministic.
- A `once` schedule without `run_date` fires at its definition's `created_at`
  for `db` and `redis` schedules, so every worker shares one due time. A
  `code` (`@schedule`) `once` job without `run_date` has no shared row and
  still fires at each process's start; give it an explicit `run_date` in a
  multi-worker deployment.

If Redis cannot answer the claim, the scheduler does not run the job
uncoordinated. Database schedules record `last_status = "lock_unavailable"`
in their run-state column. Decorator schedules are skipped because they have
no database row to stamp.

## Several applications sharing the table

Several applications can read `navigator.service_scheduler`, and each can only
run the targets in its own registry. The optional `owner` column, added by the
`scheduler` migration `002_owner`, says which application a `db` row belongs
to.

### Ownership rules

- A row with a `NULL` (or blank) `owner` is loaded by every server.
- A row with an owner is loaded only by the server whose `SCHEDULER_OWNER`
  matches it. A server without the setting loads only unowned rows. The load
  logs how many foreign rows it skipped.
- A schedule created through the scheduler manager is stamped with
  `SCHEDULER_OWNER` when the setting and the column both exist. The insert and
  the stamp are one transaction: if stamping fails, no row is written and the
  request fails.
- Updating a foreign row saves the change but does not place a job on this
  server.
- Before the migration, there is no column and every server loads every row.

Ownership is checked when rows are loaded and when a schedule is updated, not
at fire time. Restart the schedulers after changing owners in SQL. Run-now,
pause and delete requests are not filtered by owner: they act on the row the
caller names.

A `db` schedule whose target is not in the registry is skipped with a warning:
the row is not stamped, counted or disabled. A run-now request for it still
raises, and is not counted either. A deleted or misspelled agent therefore no
longer auto-disables its `db` schedule. `redis` and `code` schedules still
count `target_missing`.

### Limit: rows without an owner

Every server still loads an unowned row. Applications that share Redis and the
same `registered_name` also share fire claims, and the claim is taken before
the target is resolved. A server that cannot run the target can win the claim,
and that fire is then not executed by anyone. This remains possible until the
row is given an owner.

### Rollout

Follow these steps in order, after the release that carries ownership support.

1. Upgrade **every** application that reads the table, navapi included, to a
   release with ownership support.
2. Set `SCHEDULER_OWNER` in each application (for example `ai-parrot` and
   `navapi`) and restart.
3. Run `parrot self migration upgrade --set scheduler`.
4. Backfill owners, then restart the schedulers. Check the rows first; for
   navapi:

   ```sql
   UPDATE navigator.service_scheduler SET owner = 'navapi'
   WHERE method_name IN ('refresh_module_notification', 'refresh_dashboard_artifact');
   ```

> **Do not migrate early.** Once the column exists, a server that has not been
> upgraded loads **no** `db` schedule at all. `upgrade --all` also applies
> `002_owner`.

> **Do not backfill early.** A server without `SCHEDULER_OWNER` loads only
> unowned rows, so backfilling before step 2 stops navapi from loading its own
> rows.

Rows that an application inserts directly, without the scheduler manager, keep
a `NULL` owner until that application stamps them
(`parrot.scheduler.ownership.stamp_owner`).

## Missed fires and catch-up

Database and code schedules use their trigger's normal APScheduler misfire
policy. Redis-backed jobs keep their own `misfire_grace_time` in the job
definition; the default is `None`, so a missed fire is eligible for catch-up
after a restart. Redis jobs use `coalesce=True`, meaning multiple missed fire
times are coalesced into one execution. Set a per-job grace time when a job
must expire instead of catching up.

## Propagation of schedule changes

Delete, pause, and update requests change the shared schedule immediately.
Other workers re-read the definition at their next fire: a deleted or paused
row returns a skipped result and removes the local job; an updated schedule
refreshes its local trigger instead of executing stale fields.

## Run-now across workers

Run-now uses `parrot:scheduler:{registered_name}:running:{schedule_id}` with
`SCHEDULER_RUN_NOW_LOCK_TTL`. A concurrent request from another worker is
rejected as HTTP 409 while the first run-now execution holds the guard.

## Migration to ai-parrot-server 1.3.0

The scheduler hard-cut replaces `navigator.agents_scheduler` with
`navigator.service_scheduler`. Create the new table and indexes before
starting the upgraded server:

```sql
CREATE TABLE IF NOT EXISTS navigator.service_scheduler (
    schedule_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    target_kind VARCHAR NOT NULL,                 -- agent | crew | service
    target_name VARCHAR NOT NULL,
    target_id VARCHAR,
    tenant VARCHAR,                               -- crew lookups use it; NULL means the default tenant
    prompt TEXT,
    method_name VARCHAR,
    schedule_type VARCHAR NOT NULL,
    schedule_config JSONB NOT NULL,
    enabled BOOLEAN DEFAULT TRUE,
    created_by INTEGER,
    created_email VARCHAR,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    last_run TIMESTAMPTZ,
    next_run TIMESTAMPTZ,
    run_count INTEGER DEFAULT 0,
    last_status VARCHAR,                          -- success | error | target_missing | lock_unavailable
    last_error TEXT,
    last_error_at TIMESTAMPTZ,
    last_result TEXT,                             -- _format_result(), truncated to _LAST_RESULT_MAX_CHARS
    last_result_at TIMESTAMPTZ,
    consecutive_failures INTEGER DEFAULT 0,
    last_delivery_status VARCHAR,
    last_delivery_at TIMESTAMPTZ,
    last_callbacks JSONB DEFAULT '[]'::JSONB,
    metadata JSONB DEFAULT '{}'::JSONB,           -- call kwargs ONLY
    send_result JSONB DEFAULT '{}'::JSONB,
    callbacks JSONB DEFAULT '[]'::JSONB
);
CREATE INDEX idx_service_scheduler_enabled ON navigator.service_scheduler(enabled);
CREATE INDEX idx_service_scheduler_target ON navigator.service_scheduler(target_kind, target_name);
```

`tenant` selects whose crew a `crew` schedule runs, both when it is created and
at every fire. A schedule created from a saved crew execution stores that
execution's tenant. Without one the crew is looked up in the default tenant
(`global`). The HTTP API answers 400 when a request names a tenant that is not
the caller's, or updates another tenant's schedule. `agent` and `service`
targets have no tenant and ignore the column.

Earlier releases stored `tenant` without using or checking it. Before upgrading,
review the crew rows, because a stored value now decides which crew runs:

```sql
SELECT schedule_id, target_name, tenant, created_by
FROM navigator.service_scheduler WHERE target_kind = 'crew';
```

Schedules made from saved executions have no tenant there; re-create the ones
that should run a tenant's crew. Redis schedules are not in this table: check
them through `GET /api/v1/parrot/scheduler/schedules`.

After validating the new table, drop `navigator.agents_scheduler`. Redis keys
also changed to include the registered scheduler name. Existing armed
`ReminderToolkit` reminders use the old key namespace and are not migrated;
re-arm those reminders after upgrading. The `metadata` field now contains
call kwargs only. Run state, including `last_status`, is stored in its own
columns (or the backend's run-state store), not in `metadata`.

## agentd

agentd is a single process and therefore uses coordination mode `none` by
default. Configure Redis when agentd shares schedules with a multi-worker
aiohttp deployment.

## Behaviour change in ai-parrot-server 1.3.0

For existing schedules running on aiohttp, scheduler listeners process
`send_result` emails and callbacks after successful execution. This is a
listener behaviour change in ai-parrot-server 1.3.0.
