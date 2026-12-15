---
title: Dataset background refresh
summary: Register trusted sources and publish complete versions with stable analysis snapshots.
---

# Dataset background refresh

## Purpose

Background refresh lets an application keep a lazily registered `DatasetManager` dataset materialized without
making each chat turn pay for the source query. It is **opt-in** and **trusted-host only**: Python code registers
a fixed recipe against a SQL, table or query-slug dataset, binds it to a `DatasetRefreshService`, and the service
publishes complete, versioned Parquet snapshots to Redis. Refresh is either `manual` (only an explicit
`fetch_dataset(..., force_refresh=True)` or `service.refresh(...)` runs the source) or `interval` (a polling job on
every worker claims due datasets under a shared lease).

Each publication is a complete version. A failed attempt never removes or partially replaces the last good
version (`on_error="keep_last_good"` is the only mode), so consumers keep reading the retained snapshot, with
its true age, until a later attempt succeeds. Consumers (sessions, `PandasAgent` asks, REPL frames) pin one
version per operation, so an analysis never mixes two versions of a dataset.

There is no administrative tool, REST route or UI that configures refresh, and no persisted descriptor that
re-creates bindings: the host application registers and binds on every start.

## Public API

- [Refresh configuration, status and service](ref:parrot.tools.dataset_manager.refresh) — `DatasetRefreshPolicy`, `DatasetRefreshRecipe`, `DatasetRefreshConfig`, `DatasetRefreshStatus`, `DatasetRefreshError` and `DatasetRefreshService`
- [DatasetRefreshScheduler](ref:parrot.scheduler.dataset_refresh) — borrows a `SchedulerManager` and a service and owns one polling job
- [DatasetManager](ref:parrot.tools.dataset_manager.tool) — `add_sql_source`, `add_table_source`, `add_query`, `fetch_dataset`, `get_metadata`, `refresh_snapshot_scope`, `remove`
- [SchedulerManager](ref:parrot.scheduler.base) — `setup(app)`, `start_headless()`, `stop_headless()`

## Configuration & Parameters

### `DatasetRefreshPolicy` (strict, extra fields rejected, booleans rejected for numbers)

| Field | Default | Rule |
|---|---|---|
| `mode` | `"manual"` | `"manual"` or `"interval"`. Manual mode forbids `interval_seconds`. |
| `interval_seconds` | `None` | Required in interval mode; at least 30 and at least `timeout_seconds`. |
| `timeout_seconds` | `60` | 1 to 300 inclusive; bounds one whole attempt (fetch plus preparation). |
| `max_stale_seconds` | `900` | Positive; in interval mode at least `interval_seconds + timeout_seconds`. |
| `on_error` | `"keep_last_good"` | The only accepted value. |

### `DatasetRefreshRecipe` (the trusted fixed query)

| Field | Meaning |
|---|---|
| `scope_id` | Non-empty trusted identity of the data scope (see "Trusted scope" below). |
| `source_revision` | Non-empty string you change when the meaning of the source changes. |
| `sql` | Fixed SQL. Required for `add_table_source`; must be `None` for `add_sql_source` (its registered template is used) and for `add_query`. |
| `conditions` | JSON values. `add_sql_source`: must supply every `{param}` of the template. `add_table_source`: must be empty. `add_query`: must not conflict with the source's permanent filter. |

`conditions` must not use the reserved keys `force_refresh`, `refresh`, `dsn`, `credentials`, `password`,
`api_key` or `access_token`. Credentials never belong in a recipe; they come from the source registration, which
reads them from the host's environment or existing configuration.

`DatasetRefreshConfig(recipe=..., policy=...)` is the Python-only registration object passed to `service.bind`.

### `DatasetRefreshService(redis, *, namespace, max_concurrency=4)`

- `redis` is a **binary** Redis client (`redis.asyncio`, `decode_responses` left off). A client with
  `decode_responses=True` raises `ValueError`. The service borrows it and never closes it.
- `namespace` is a non-empty application string folded into every dataset identity. Use one per
  application/environment so unrelated deployments sharing a Redis never share control records.
- `max_concurrency` (default 4, positive integer) bounds simultaneous attempts in this process; it also bounds
  the backlog of candidates waiting for the single CPU worker.
- Methods: `await bind(manager, name, config)`, `await unbind(manager, name)`,
  `await set_policy(manager, name, policy)` (returns `DatasetRefreshStatus`),
  `await refresh(manager, name)` (returns `DatasetRefreshStatus`), `await adopt(manager)`,
  `await run_due()` and `await close()`.

### `DatasetRefreshScheduler(service, scheduler, *, name)`

`name` must be unique in the application; the polling job id is `auto_{name}_refresh_due` and runs every
5 seconds as a process-local (uncoordinated) job: every worker polls, and the shared lease in Redis decides
which one runs each attempt. `install(app)` hooks an aiohttp application; `start()` and `stop()` serve headless
hosts.

### Environment

The examples read the Redis location from `REDIS_URL` and use whatever credential handling the source
registration already uses (for example a `dsn` taken from the environment). No example embeds a secret.

### Error codes

`DatasetRefreshError.code` is one of `refresh_not_configured`, `refresh_unsupported_source`,
`refresh_scope_required`, `refresh_recipe_mismatch`, `refresh_config_conflict`, `refresh_unavailable`,
`refresh_timeout`, `refresh_fetch_failed`, `refresh_invalid_result`, `refresh_schema_changed`,
`refresh_transform_failed`, `refresh_unserializable`, `refresh_in_progress` and `refresh_superseded`. Messages are
sanitized: they never carry SQL, hosts or credentials.

## Usage Examples

### Lazy registration and binding

Register the dataset lazily (nothing is fetched), then bind it. A dataset that already holds a frame cannot be
bound (`refresh_config_conflict`).

```python
import os

import redis.asyncio as aioredis

from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.refresh import (
    DatasetRefreshConfig,
    DatasetRefreshPolicy,
    DatasetRefreshRecipe,
    DatasetRefreshService,
)


async def build() -> tuple[DatasetManager, DatasetRefreshService, aioredis.Redis]:
    manager = DatasetManager()

    # 1. SQL template source: the registered template is the query; the recipe supplies its parameters.
    manager.add_sql_source(
        "daily_sales",
        "SELECT day, store_id, total FROM sales WHERE region = {region}",
        driver="pg",
        dsn=os.environ["SALES_DSN"],  # credential read from the environment, never a literal
    )

    # 2. Table source: the recipe carries the fixed SQL, which must reference the registered table.
    await manager.add_table_source(
        "stores",
        "public.stores",
        driver="pg",
        dsn=os.environ["SALES_DSN"],
    )

    # 3. QuerySource slug (needs the optional querysource dependency).
    manager.add_query("kpi_summary", "kpi_summary_slug")

    # Binary client: leave decode_responses off.
    redis = aioredis.from_url(os.environ["REDIS_URL"])
    service = DatasetRefreshService(redis, namespace="sales-app-prod", max_concurrency=4)

    interval = DatasetRefreshPolicy(mode="interval", interval_seconds=300, timeout_seconds=60, max_stale_seconds=1200)
    await service.bind(
        manager,
        "daily_sales",
        DatasetRefreshConfig(
            recipe=DatasetRefreshRecipe(
                scope_id="tenant-shared",
                source_revision="2026-12-a",
                conditions={"region": "emea"},
            ),
            policy=interval,
        ),
    )
    await service.bind(
        manager,
        "stores",
        DatasetRefreshConfig(
            recipe=DatasetRefreshRecipe(
                scope_id="tenant-shared",
                source_revision="2026-12-a",
                sql="SELECT store_id, name, city FROM public.stores",
            ),
            # manual mode: refreshed only on demand
        ),
    )
    await service.bind(
        manager,
        "kpi_summary",
        DatasetRefreshConfig(
            recipe=DatasetRefreshRecipe(scope_id="tenant-shared", source_revision="1"),
            policy=interval,
        ),
    )
    return manager, service, redis
```

`bind` validates the source, registers (or joins) a durable control record keyed by a hash of the namespace,
dataset name, source, recipe and computed columns, and attaches the binding to the entry. On any failure the
entry is left unchanged.

### aiohttp: install after `scheduler.setup`

```python
from aiohttp import web

from parrot.scheduler.base import SchedulerManager
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler


async def create_app() -> web.Application:
    app = web.Application()
    scheduler = SchedulerManager()
    scheduler.setup(app)  # must come first

    manager, service, redis = await build()
    adapter = DatasetRefreshScheduler(service, scheduler, name="sales-datasets")
    adapter.install(app)  # raises RuntimeError unless scheduler.setup(app) ran on this same app
    app["dataset_manager"] = manager
    app["refresh_redis"] = redis

    async def close_redis(app: web.Application) -> None:
        await app["refresh_redis"].aclose()  # the service never closes the client it borrows

    app.on_cleanup.append(close_redis)
    return app
```

`install` appends the startup hook after the scheduler's own (so the scheduler is running when the job is
registered) and inserts the shutdown hook at the front of `on_shutdown` (so polling stops and in-flight claims
are drained before the scheduler stops). It deliberately does not use `app.cleanup_ctx`, which aiohttp enters
before any startup handler.

### Headless lifecycle

```python
async def run_headless() -> None:
    scheduler = SchedulerManager()
    await scheduler.start_headless()
    manager, service, redis = await build()
    adapter = DatasetRefreshScheduler(service, scheduler, name="sales-datasets")
    try:
        await adapter.start()  # requires a running scheduler; idempotent after success
        ...  # serve work
    finally:
        await adapter.stop()  # removes the polling job, closes the service; Redis and scheduler stay open
        await scheduler.stop_headless()
        await redis.aclose()
```

### Manual forced refresh, policy updates and metadata

```python
async def operate(manager: DatasetManager, service: DatasetRefreshService) -> None:
    # Forced refresh through the toolkit: one source attempt under the shared lease.
    result = await manager.fetch_dataset("daily_sales", force_refresh=True)
    print(result["refresh"]["version"], result["refresh"]["freshness"])

    # Or directly through the service (raises DatasetRefreshError on failure).
    status = await service.refresh(manager, "daily_sales")

    # Owner-only policy update; returns the new status and fences older in-flight work.
    status = await service.set_policy(
        manager,
        "daily_sales",
        DatasetRefreshPolicy(mode="interval", interval_seconds=600, max_stale_seconds=1800),
    )

    meta = await manager.get_metadata("daily_sales")
    print(meta["refresh"], meta.get("refresh_notice"))
```

`fetch_dataset` on a managed dataset accepts only the name (and `force_refresh`). Passing SQL or conditions that
differ from the recipe returns an error result with `error_code="refresh_recipe_mismatch"` before anything is
executed. An unforced call never re-fetches an existing version; the first call, when no version exists yet,
runs one attempt.

### Pinning one operation

```python
async def analyse(manager: DatasetManager) -> None:
    async with manager.refresh_snapshot_scope():
        first = await manager.fetch_dataset("daily_sales")
        second = await manager.fetch_dataset("stores")
        # both reads, and any REPL frames, use the versions adopted when the scope opened
```

`fetch_dataset` opens a scope itself when none is active; nested scopes reuse the outer pin, and every exit
releases it. `PandasAgent.ask()` and `ask_stream()` cover each call with such an operation when their
`DatasetManager` has managed datasets, and synchronize the REPL frames to the pinned versions. For a stream the
pin is bound only while each step of the inherited stream runs, never across a `yield`.

### Unbind, then remove

```python
async def retire(manager: DatasetManager, service: DatasetRefreshService) -> None:
    await service.unbind(manager, "daily_sales")  # durable: fences publication, deletes shared payload and control state
    manager.remove("daily_sales")  # local: drops this manager's entry
```

`DatasetManager.remove` on the owner manager of a still-bound dataset raises
`DatasetRefreshError("refresh_config_conflict")` telling you to unbind first.

## Gotchas

### Cadence, freshness and cache TTL

- **Cadence is `interval_seconds`**, applied to when attempts are *claimed* (the next due time is set at claim
  time, so a slow attempt does not drift the schedule). The polling job wakes every 5 seconds; actual start is
  within about that of the due time. There is no catch-up burst and no retry loop: a failed attempt waits for the
  next interval.
- **Freshness is measured from the successful fetch time**, not from the publication or poll time. Thresholds,
  exactly as implemented: `fresh` while age is at most `interval_seconds + timeout_seconds` (manual mode: while
  at most `max_stale_seconds`); `stale` when age exceeds `interval_seconds + timeout_seconds` but not
  `max_stale_seconds`; `expired` when age exceeds `max_stale_seconds`; `unloaded` when no version was ever
  published.
- **Redis TTL is not freshness.** Published payloads and control records have no expiry that equals
  `max_stale_seconds`; the lease alone has a TTL (`timeout_seconds + 30`). A payload stays in Redis until it is
  replaced or the dataset is unbound.
- **`age_seconds` is fetch age, not upstream record age.** It says when this process-independent version was
  fetched. If the upstream table is itself stale (a nightly load that failed), the dataset is `fresh` and wrong.
  Put an upstream timestamp column in the query if consumers must reason about record age.
- **Expired data is still served, honestly.** Nothing is deleted at expiry. `get_metadata` and `fetch_dataset`
  report `freshness="expired"` (or `"stale"`) and metadata adds a `refresh_notice` telling the model not to
  present the data as current.
- **Failures retain the last good version.** A timeout, fetch error, schema change or serialization failure
  records `activity="error"` with `error_code`/`last_error` in status and leaves the version, frame and age
  unchanged. A store outage reports the process snapshot with its true age and `refresh_unavailable`.

### Versions and pinning

- Versions are opaque `generation:sequence` strings. `version` is what this process serves; `latest_version` is
  the newest published one, which can be ahead until the next adoption (the next scope or operation).
- A pinned operation keeps its version even when a newer one is published meanwhile. New operations adopt the
  newest complete version. A stream keeps its pin until it finishes or is closed; overlapping streams may
  therefore observe different versions.
- Within a process each version is decoded once and **shared** by every session and agent. Size memory for one
  full frame per bound dataset (plus the previous one while an older operation still pins it), not one per
  session. Session clones carry only the binding, never a private copy of the frame.

### Schema, empty results and casts

- Columns must keep the same names and order. A change returns `refresh_schema_changed` and the previous version
  stays. Each column also has a type family (`number`, `string`, `boolean`, `datetime-aware`, `datetime-naive`,
  and so on, inferred from non-null values); a column whose family changes (for example text becoming a number)
  is `refresh_schema_changed`. Integer-versus-float variation is one `number` family and is accepted.
- A column that is all-null has the family `unknown` and adopts the family of a later non-null value, and an
  earlier family is retained when a new result is all-null, so empty or sparse results do not break the schema.
- **Empty results are data.** A zero-row result becomes zero rows of the current columns; the first-ever empty
  result with no columns publishes an empty dataset with no schema. For a query slug, only `DataNotFound` means
  empty; `SlugNotFound` and every other QuerySource error are failures.
- **JSON and array columns are not supported as-is.** A cell holding a `dict`, `list`, `tuple`, `set`, NumPy
  array or `array.array` fails with `refresh_unserializable`. Cast to scalar text in the query (for example
  `payload::text` or `to_json(tags)::text`) so the snapshot is lossless.
- Every candidate is serialized to Parquet and read back; any difference in structure, row count, nulls, type
  family or values is `refresh_unserializable` and nothing is published.
- Computed columns are re-applied to each fetch, and only the intact built-ins `math_operation` and
  `concatenate` are supported (anything else is a `refresh_config_conflict` at bind time).

### Trusted scope and `source_revision`

- `scope_id` and `source_revision` are part of the identity hash. Two bindings with the same namespace, name,
  source, recipe and computed columns **share** one control record, payload and lease across every process and
  worker; that is what makes refresh cooperative.
- **Only subject-independent scopes are supported.** The published snapshot is shared by every session, so the
  query must return the same rows for everyone. A manager with a policy guard, data-plane guard or data catalog,
  an `AuthorizingDataSource`, a catalog-confined source, or a query source with a principal, definition or
  `require_filterable` is rejected with `refresh_unsupported_source`. Never put per-user data behind refresh.
- **Change `source_revision` whenever the source's meaning changes** while its SQL text does not (a view
  redefined, an upstream pipeline's semantics changed, a column's units changed). A new revision hashes to a new
  identity: new control record, new generation, no schema comparison with the old data. Binding the same
  identity with a different descriptor hash is `refresh_config_conflict`. Changing only the policy needs
  `set_policy`, not a new revision.
- Conditions equal to the recipe's but different from the registered permanent filter on a query source are a
  `refresh_config_conflict`.

### Unsupported sources

- Not supported in v1: descriptors persisted and re-created by the application (bindings are Python-only and
  must be re-bound on every start), `add_dataframe`/in-memory and materialized sources, composite and
  multi-query sources, custom `DataSource` subclasses, semantic datasets and any source that depends on the
  requesting subject. Only exact `add_sql_source`, `add_table_source` and `add_query` entries qualify.
- **QuerySource bypass.** Refresh fetches a query slug with `force_refresh=True`, bypassing QuerySource's own
  cache, because the service owns versioning. Do not rely on QuerySource's cache TTL to throttle refreshes.
- Binding and refresh are owner-only operations: a session manager that holds a shared entry can read and remove
  it locally, but `set_policy`, `unbind` and `bind` belong to the manager that bound the dataset
  (`refresh_config_conflict` otherwise).
- A managed entry cannot be written directly (`refresh_config_conflict`); its frame always comes from the
  service.

### Restart, concurrency and memory

- **Restarts.** Durable state lives in Redis, keyed by the identity hash. Re-binding after a restart joins the
  existing record and keeps its generation, so the retained version is served immediately. The policy stored in
  Redis wins over the policy passed to `bind`: a `set_policy` override survives a restart and the policy in code
  is not re-applied. To change it deliberately, call `set_policy` after bind.
- **Concurrency.** One lease per dataset: a second refresh while one is running raises `refresh_in_progress`
  (`activity="running"`). Each process runs at most `max_concurrency` attempts. Candidate preparation (computed
  columns, validation, Parquet round-trip) runs in a single spawned CPU worker process, one candidate at a time;
  when its backlog is full a new attempt fails with `refresh_unavailable` before querying the source. Polling is
  non-blocking and starts oldest-due datasets first; excess stays due for the next poll.
- **Publication fencing.** Publication only succeeds if the lease, generation, config revision and sequence still
  match, so an attempt superseded by `set_policy`, `unbind` or a timeout cannot overwrite newer state.
- **Memory.** Payloads are held in Redis as Parquet and decoded once per process. Keep result sets bounded
  (aggregate in SQL); a whole frame is copied between the fetch, the CPU worker, Redis and each process.

### Local versus durable removal

- `await service.unbind(manager, name)` is the durable step: it retires the shared control record, deletes the
  payload, fences any in-flight attempt in every process and detaches the local binding. After it, other
  processes' bindings fail with `refresh_superseded` or a conflict.
- `manager.remove(name)` is local: it only drops that manager's entry. Calling `remove` on a session manager that
  merely holds a shared entry never touches Redis. Always unbind first on the owner.
- Closing is separate again: `service.close()` (done by `DatasetRefreshScheduler.stop()` and the aiohttp shutdown
  hook) cancels this process's attempts, releases its leases and stops the CPU worker, but leaves Redis and all
  published data in place.

## Related

- [Dataset manager design](datasetmanager_design.md) — the `DatasetManager` toolkit this feature extends
- [Data catalog](data-catalog.md) — the per-caller authorization path that refresh deliberately does not support
- [Dataset context profiles](dataset-context-profiles.md) — other configuration-driven `DatasetManager` registration
- [Tools and toolkits](tools-and-toolkits.md) — toolkit background
