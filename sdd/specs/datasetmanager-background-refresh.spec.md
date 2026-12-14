---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [datasets, refresh, scheduler, freshness, concurrency]
docs:
  policy: required
  pages: [wiki/tools/dataset-background-refresh.md]
  api_modules: [parrot.tools.dataset_manager.refresh, parrot.scheduler.dataset_refresh]
---

# Feature Specification: DatasetManager Background Refresh v1

**Feature ID**: FEAT-1027
**Date**: 2026-12-14
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next feature release
**Input**: accepted design discussion in this session; no separate brainstorm or proposal. Revised after a code-grounded review (§9).

## 1. Motivation & Business Requirements

### Problem Statement

DatasetManager can materialize a reproducible source into a DataFrame, but an already-loaded ordinary entry is returned before checking Redis. `cache_ttl` controls Redis retention, not the age of the in-memory data. An explicit `fetch_dataset(force_refresh=True)` exists; periodic refresh and source-freshness metadata do not.

Replacing the owner's frame in place is not a solution. Default chat sessions do not copy ordinary entries: `_share_entry` gives every session the agent's own `DatasetEntry`, so an in-place update changes the data under every active analysis. The datasets REST API takes the other path and deep-copies entries, and the pandas REPL holds its own frame references. Applications need refresh policies that publish complete versions, preserve the last valid result on failure, and let the next analysis adopt a newer version without changing one already in progress.

### Goals

- G1: opt-in manual and interval policies for a fixed, reproducible source query, registered from Python; preserve legacy behavior when refresh is unconfigured.
- G2: publish complete, validated versions and keep the last good version on fetch, validation, timeout or persistence failure.
- G3: expose version, source-fetch timestamps, freshness, scheduling and error status through existing toolkit metadata; retain explicit manual refresh.
- G4: adopt newer versions at operation boundaries in session catalogs and the REPL, with stable data during an analysis.
- G5: coordinate background and manual refresh across workers, reject unauthorized scopes, and bind service lifetime to the application.
- G6: reuse the existing scheduler, source execution and session/REPL integration; add no dependencies or provider/LLM calls.

### Non-Goals (explicitly out of scope)

- Deferred: `refresh` on persisted datasource descriptors, dataset contexts and Agent Studio. Descriptor replay materializes SQL and slug descriptors as `InMemorySource`, passes no template parameters, swallows failures, and runs during agent configuration with no service available; contexts replay once per user session. It needs its own contract for lazy replay, host wiring and ownership.
- Deferred: LLM- or HTTP-facing policy changes. A policy is shared by every user of the dataset, so only host code changes it.
- Deferred: cron, on-access source refresh, incremental/CDC refresh and event triggers — add only with a separate freshness/scheduling contract.
- Deferred: reconstructing arbitrary Python transformations or InMemorySource data — requires a separately approved derivation recipe.
- Deferred: per-user/background RLS execution and semantic/self-governed sources — requires durable authorization context and revocation semantics.
- Deferred: a new scheduler, scheduling UI, REST management endpoints, or changes to AbstractClient.
- Deferred: multi-dataset transactional versions — v1 pins each dataset independently within a turn.
- Deferred: extra source adapters beyond SQLQuerySource, TableSource and single QuerySlugSource — add after their replay and authorization contracts are verified.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:30cb152365a34c85585daad5516998b2a7e44721b85f8e8e7d495eba0374b9db evaluation_digest=sha256:054b2c88f90afc49445b30c596b6f19c98d2a3b9afc7ae87ebe0665313e1d536 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

This is an opt-in materialized-dataset feature, not a change to every source's caching semantics. A registered `DatasetRefreshConfig` combines a fixed recipe with a policy. Unconfigured entries keep the existing API and cache behavior. Refresh-enabled ("bound") entries use a dedicated version store; they never treat a legacy Redis cache hit as a new successful fetch.

**Frames of a bound entry do not live in the entry.** The service keeps one decoded frame per identity and process: the newest version that process has loaded. A bound entry reads the version pinned by the current operation, or that process snapshot outside an operation. Sessions can therefore keep sharing the agent's entry object, as they do today, without one session's adoption or eviction changing another session's data, and memory stays at one frame per process instead of one per session.

**Registration is Python-only.** Host code registers the source lazily with `add_sql_source`, `add_table_source` or `add_query`, then awaits `service.bind(manager, name, config)`. `add_dataset(query=|query_slug=|table=...)` and `replay_datasources` are not valid inputs for SQL and slug sources: they fetch at once and store an `InMemorySource`, which `bind()` rejects with `refresh_unsupported_source` and a message naming the three lazy methods.

The recipe references an existing registered source; it is not executable Python, a new credential container, or an instruction to an LLM. V1 supports exact `SQLQuerySource`, `TableSource` and single (`is_multiquery=False`) `QuerySlugSource` types with trusted application-owned credentials and subject-independent results. `TableSource` requires fixed SQL; SQL templates require all parameters. QuerySlug conditions and permanent filters are preserved, and every refresh passes `force_refresh=True` to bypass QuerySource's own cache. Reject a permanent filter that overrides that refresh flag. Unknown source subclasses, MultiQuery, in-memory, composite and self-governed sources are not eligible. Recipe conditions must be JSON values and must reject reserved execution/credential keys (`force_refresh`, `refresh`, `dsn`, `credentials`, `password`, `api_key`, `access_token`); credentials remain in existing source configuration resolved by the host.

Managers with data-plane/request-dependent guards, `AuthorizingDataSource`, or QuerySlug sources carrying a request principal/catalog confinement cannot produce shared snapshots in v1. Do not unwrap authorization wrappers or manufacture a service identity to make them eligible. A trusted `scope_id` identifies the application/tenant/data-access domain; it is never supplied by an ordinary tool caller. A separate `source_revision` must change when credentials, database binding, the source definition or the intended column set changes. Subject-dependent refresh is an explicit unsupported configuration, not a fallback to unscoped execution. Existing access checks still apply before a session may adopt or expose data.

### Component Diagram

```text
Python host: add_sql_source / add_table_source / add_query  ->  service.bind(...)
                                                                     |
SchedulerManager (process-local job) -> DatasetRefreshScheduler -> DatasetRefreshService
                                                                     |
                                     isolated source fetch -> spawned CPU worker (compute, validate, serialize)
                                                                     |
                                                   Redis fenced version publication
                                                                     |
                                     process snapshot (one decoded frame per identity)
                                                                     |
                       operation boundary -> pinned version -> metadata, tools, pandas REPL
```

### Policy and freshness semantics

- No configuration: legacy manual behavior, no jobs, no new Redis requirement.
- Configured `manual`: no periodic attempts; the first fetch and every forced fetch use the same publication path as interval refresh.
- Configured `interval`: the first attempt of a new identity is due when registered; subsequent attempts are due `interval_seconds` after the previous attempt started. Missed intervals coalesce into one attempt; no catch-up burst. Binding an identity whose control record already exists keeps the recorded due time.
- Defaults: manual mode, no interval, `max_stale_seconds=900`, `timeout_seconds=60`, `on_error="keep_last_good"`. Interval is required in interval mode, at least 30 seconds, and at least the timeout; timeout is 1–300 seconds; max stale is positive and, in interval mode, at least `interval_seconds + timeout_seconds`. Extra fields and coercion of booleans to numeric settings are rejected.
- `cache_ttl` remains the legacy cache-retention setting. It does not configure refresh cadence or reset source-fetch timestamps. The version store has its own lifecycle, independent of legacy cache expiration.
- `freshness` is `unloaded` before the first successful source fetch. In interval mode it is `fresh` while age is at most `interval_seconds + timeout_seconds`, `stale` above that, and `expired` above `max_stale_seconds`. The timeout allowance keeps a healthy dataset from turning `stale` on every cycle: age counts from fetch completion, while the next attempt counts from the previous start. Configured manual entries go from fresh to expired at max stale. Refresh activity is orthogonal: `idle`, `running`, or `error`.
- Age is measured from the last successful source fetch completion, not deserialization, copying, publication retry or access. This records fetch freshness; it does not claim the upstream records themselves changed at that time.
- V1 keeps old data readable after expiry, with an explicit stale/expired notice in metadata, fetch results and the analysis prompt. It never silently claims expired data is current. When no version exists and the first attempt fails, the caller gets a structured failure with that attempt's error code and no rows.

### Publication, coordination and storage

Use the existing binary Redis connection settings, but a separate `dataset-refresh:v1:{identity}` namespace. Identity hashes trusted scope, the service's stable namespace (application/agent/catalog identity, never Python object identity), logical dataset name, source class and definition (driver, SQL template, table or slug, tenant), recipe SQL/conditions, permanent filters, allowed columns, computed-column definitions and source revision. Include full logical query identity, not only the short `source.cache_key`. Do not put credential values, DSNs, raw SQL or raw filters into Redis key names, metadata responses or logs. Two independent data-access domains must never share an identity.

One identity has a control record (binding generation, configuration revision, policy, due time, attempt state, sequence), a short-lived unique-token lease, and a current complete snapshot (frame payload plus schema, semantic column types and successful-fetch metadata). Keep only the current published payload, not a history archive. Recreating a retired binding assigns a new random generation, so a sequence reset cannot resemble an earlier version. Unregistering the owner fences and releases its records; shutdown preserves shared published state for restart. Other workers must not silently recreate a retired binding during polling; explicit owner registration is required. Sessions create no records.

Both scheduled and manual attempts claim the same lease and control record atomically. Use Redis compare-and-set/Lua operations with a unique attempt token; plain unconditional `DEL` is not sufficient. Claiming an interval attempt advances the shared due time in the same operation, so other workers stop seeing it as due. Record the expected configuration revision and previous sequence. The lease lifetime covers the bounded timeout plus cleanup margin; a completion past the lease must still prove lease ownership before publication. Lost ownership, removed bindings or policy/recipe revision changes fence the candidate out. Exactly one complete snapshot is published and the sequence advances once; readers never combine one version's frame with another version's metadata. A stale completion cannot publish or delete a newer worker's lease.

Build the candidate separately from the active entry. Reuse source execution, source query validation and the built-in computed functions `math_operation` and `concatenate`; verify their registry callables are the built-ins rather than overwritten custom functions. Strict candidate processing must propagate missing-function/transformation errors rather than silently publishing partial columns. Other registered/custom/LLM computed columns are ineligible in v1. Invalid return types, incompatible schema, fetch errors, transformation errors, serialization errors, timeout and Redis write errors retain the old successful version and timestamp. Store only sanitized error codes/messages.

**Schema compatibility.** Column names and order are exact. Column types are compared by family, not by dtype, because pandas changes the dtype when a column gets its first NULL (`int64` becomes `float64`, `bool` becomes `object`). The family comes from `pandas.api.types.infer_dtype` over the non-null values:

- A column without any non-null value is `unknown`, whatever its dtype: it is compatible with every family and is replaced by the first resolved one. A resolved family is never reset to `unknown`.
- `integer`, `floating` and `mixed-integer-float` are one `number` family.
- `datetime` and `datetime64` are split into `datetime-naive` and `datetime-aware`. `infer_dtype` returns the same label for both, so check `tzinfo` on the values; a column holding both kinds is `mixed`.
- Any other label is its own family. `mixed` is coarse (UUID columns carry it), so a change between two `mixed` columns is not detected.
- A missing, added, renamed or reordered column, or a family change, is `refresh_schema_changed`. The remedy for an intended change is a new `source_revision`.

Dtypes may therefore differ between two versions inside one family; the published metadata always shows the dtypes of that version.

**Empty results are data, not errors.** An upstream source that becomes empty must stop serving its old rows. Postgres results arrive from asyncdb as a frame with zero columns, and QuerySource raises `querysource.exceptions.DataNotFound`; treat both as an empty result. Publish it as zero rows of the current version's columns and dtypes (`current.iloc[0:0]`). If no version exists, publish an empty frame with no established schema; the first result that has columns establishes it. Any other QuerySource exception, including `SlugNotFound`, is a fetch failure.

**Serialization is verified, not assumed.** Parquet silently rewrites some Python objects: dictionaries with different keys come back with extra keys and changed number types, lists come back as arrays, and large integers beside a NULL lose digits. After writing the payload, the CPU worker reads it back and requires equal column names, index, NULL positions, type families and non-null values. Do not compare dtypes: object integers come back as `float64` and `datetime64[s]` as `datetime64[ms]` without losing a value. The read-back frame, not the candidate, defines the published dtypes, so every worker sees the same version. A mismatch or an Arrow conversion error is `refresh_unserializable` and publishes nothing. A column containing dictionaries, lists, tuples, sets or arrays is refused with the same code before writing, even when its current values would survive; otherwise the same query would pass or fail depending on its rows. Cast JSON, array and mixed-type columns in the query (for example to text). Serialization must preserve the frame index; do not copy the legacy cache's `index=False` behavior into the version store.

**CPU work stays off the event loop.** Compute, validation, serialization and the read-back run in one service-owned `ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))`; a forked child would inherit the server's threads, sockets and locks. Worker functions are module-level and private, with serializable inputs. Do not send live clients, credentials or authorization contexts into it. Cancellation/timeout fences the result even if the worker completes afterwards; pending work is bounded and drained on shutdown. A broken pool fails that attempt with `refresh_unavailable` and is replaced on the next one. Decoding a published payload runs in `asyncio.to_thread`: Arrow releases the GIL while decoding, and returning a frame from a process would cost a second copy.

Redis is required when this feature is configured, including manual version publication. `bind()` raises `refresh_unavailable` when it cannot reach the store, and the entry stays unconfigured. On a coordination/store failure after that, do not fetch or publish independently in each worker. Keep the last local snapshot, expose unavailable/error status and its true age, and retry on the next scheduled interval. A forced request that loses the lease returns `refresh_in_progress` with the last known metadata; it must not claim a new successful refresh. Automatic failures retry at the next interval; there is no immediate retry loop.

### Toolkit and session behavior

- Reuse `fetch_dataset(name, force_refresh=True)`. Bound entries are routed before the source-specific branches of `fetch_dataset`, so the LLM-oriented TableSource checks (mandatory `sql`, `SELECT *`, large-table aggregation) do not apply to the trusted recipe; `TableSource.fetch` keeps its own table, column and filter checks. Omitted SQL/conditions mean the stored recipe. Supplied values must match it; otherwise return `refresh_recipe_mismatch` without fetching, and tell the caller to pass only the name. The dataset guide describes a bound table as managed data, so the LLM is not told to write SQL for it.
- `fetch_dataset(name)` without `force_refresh` never re-fetches an existing version: it returns the pinned or newest published one. When no version exists, in either mode, it runs one attempt through the same lease and publication path, which keeps the legacy first-fetch behavior. If another worker holds that first lease, it returns `refresh_in_progress` with no rows.
- Extend `DatasetInfo`, `get_metadata()` and `fetch_dataset()` results with `refresh`, containing policy, version, latest published version, last attempt/success, next attempt, age, freshness, activity and sanitized error. Existing keys remain unchanged. Preserve existing permission filtering before returning samples/schema.
- Policy changes are Python-only, through `service.set_policy()` on the owner manager. No refresh lifecycle method is ever an LLM tool. An admin tool would not work in chat anyway: tool calls there are redirected to the session manager, which does not own the binding.
- Policy changes atomically increment the configuration revision and update the next due time in Redis. Switching to manual cancels automatic work and fences an in-flight automatic attempt. Runtime policy overrides survive worker restarts; registering the same recipe does not overwrite the stored override. A changed recipe/source revision requires explicit owner reconfiguration and starts unloaded; it must not relabel an old payload as the new recipe.
- The background service publishes snapshots without calling a callback that writes into an active REPL. Session managers hold no refresh state except the last version they saw per dataset, used for invalidation; they never create jobs, records or bindings.
- The definition of a bound entry is fixed. `add_computed_column` (a default LLM tool) returns `refresh_config_conflict` for it. `evict_table_sources()`, which HTTP chat runs before every turn on the shared entries, skips bound entries; `DatasetEntry.evict()` on one is a no-op and `evict_dataset` says that refresh manages it. A fetch failure never sets `unavailable_reason` on a bound entry, because the last good version stays readable. `get_active_dataframes_lazy()` must not use the legacy query loader for one.
- If the owner's entry is replaced by registering another dataset under the same name, the next attempt detects that the bound object is no longer registered, fences itself and records `refresh_config_conflict`.
- At the start of each `ask()` and `ask_stream()` analysis, load any newer complete version into the process snapshot, then pin frame/types/version for that operation. Metadata and REPL aliases must refer to the same pinned version. No background replacement while the turn runs.
- The pin is a mutable holder stored in a ContextVar, created once per operation. Tool calls run in child tasks, where rebinding a ContextVar is invisible to the parent; changing the holder is visible to the whole turn. Nested calls in the same operation reuse it.
- Consumers share the decoded frame. The default `worker` REPL receives its own Arrow copy; an `inprocess` REPL runs code against host objects, so it gets a deep copy made in `asyncio.to_thread`.
- Session-scoped calls keep their existing isolation: each HTTP request already has its own REPL clone and reads its bound session manager.
- Standalone calls on one agent share a REPL, a `dataframes` mirror and a prompt. They are not serialized. The first refresh-enabled operation on an idle agent adopts and synchronizes; an operation that starts while another is active reuses the versions that one pinned. Adoption resumes when none is active, so a slow stream consumer delays adoption on that agent but blocks no caller.
- A successful explicit refresh inside a turn advances that turn's pin, with one intentional REPL synchronization. It must not update other active turns. If other standalone operations are active on the same agent, the new version is published but this turn keeps its pin; the result reports the newer `latest_version` and says that the next idle turn adopts it. A first version can be adopted at once, because no active turn holds rows of it.
- Standalone toolkit clients may use `refresh_snapshot_scope()` to pin several tool calls as one operation. An individual unscoped `fetch_dataset()`/`get_metadata()` call opens a one-call scope. Raw external references previously returned to Python remain snapshots and are not mutated in place.
- When a manager first sees a new version, clear its affected filter-value caches and evict its dependent composites transitively using the existing helpers; rebuild guide/schema metadata and invoke the existing change notification in the consuming scope. Previously computed arbitrary user DataFrames are not automatically regenerated.
- If the store is unreachable at an operation boundary, the operation continues on the process snapshot with its true age and error status.

### Lifecycle and scheduler integration

The core service contains no server import. The server adapter receives an existing `SchedulerManager`, registers one stable code schedule per service namespace using `register_object_schedules()`, and polls due bindings every five seconds. This reuses `@schedule(ScheduleType.INTERVAL, seconds=5)` and coalescing; no per-dataset scheduler or new timer framework.

**The polling job is process-local.** By default every scheduler fire is claimed in Redis by one worker for the whole cluster. That is wrong for this job: a worker can refresh only the datasets bound in its own process, so the winner may have nothing to do while the worker that could refresh never runs, and each claim leaves a key for 24 hours. Add a `coordinated=False` option that runs the job on a plain APScheduler `AsyncIOExecutor`. Every worker then polls its own bindings, and the shared due times and per-identity leases decide which worker fetches.

**Polling never waits and never raises.** `run_due()` reads the control records of locally bound identities, starts one tracked task per due identity up to the concurrency limit, and returns. It skips identities with an attempt already running in this process and leaves the rest due. Awaiting fetches inside the job would reach the scheduler's two-instance limit and stop polling; three consecutive exceptions would make the scheduler pause the job until someone intervenes. Errors go to status and are logged once per state change, not once per poll.

Bindings may be added or removed at any time, before or after the adapter starts, because agents are built during and after server startup.

`DatasetRefreshScheduler.install(app)` must be called after `scheduler.setup(app)` and raises otherwise (`scheduler.app is not app`). It appends `start` to `app.on_startup`, after the scheduler's own handler, and inserts `stop` at the front of `app.on_shutdown`, before the scheduler stops. It must not use `app.cleanup_ctx`: aiohttp enters cleanup contexts before every other startup handler, when the scheduler is not running yet. `start()`/`stop()` also support a headless host. Repeated start is idempotent. Stop removes only its own polling job, stops new claims, cancels and drains its attempts, closes its CPU executor, and releases only leases it owns; it tolerates a scheduler that has already stopped. Borrowed Redis connections and the shared scheduler are not closed by the adapter. Constructors do not create background tasks. Source removal and owner reconfiguration fence pending publication; deactivation alone changes visibility, not refresh cadence.

### Data Models and New Public Interfaces

All new structured values are Pydantic v2 models with `extra="forbid"`. The authoritative interfaces and field types are in §3. `DatasetRefreshError.code` values are: `refresh_not_configured`, `refresh_unsupported_source`, `refresh_scope_required`, `refresh_recipe_mismatch`, `refresh_config_conflict`, `refresh_unavailable`, `refresh_timeout`, `refresh_fetch_failed`, `refresh_invalid_result`, `refresh_schema_changed`, `refresh_transform_failed`, `refresh_unserializable`, `refresh_in_progress`, and `refresh_superseded`. Tool boundaries convert these into existing result envelopes plus `error_code`; background execution records the same codes. Cancellation is propagated after cleanup, never converted into success.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: refresh contracts | R7 | Pydantic; no refresh models (N1) | G1, G3, AC1–3 | policy/recipe/config/status/error models and validation | 130 |
| M2: refresh execution and fenced publication | R7 | source `fetch`, Redis client and computation helpers; stdlib executor; `infer_dtype`; no version publication service (N2) | G2, G5, AC2, AC4–10 | one service, private storage/CPU/schema helpers | 480 |
| M3: toolkit integration | R7 | `fetch_dataset`, `get_metadata`, tool exclusions, eviction helpers; no refresh routing (N3) | G1, G3, AC1, AC3–4, AC17 | routing, status and protection of bound entries | 150 |
| M4: operation snapshots and session adoption | R7 | ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) | G4, AC11–13, AC17 | pinned views and scope integration | 200 |
| M5: scheduler/lifecycle adapter | R7 | `SchedulerManager.register_object_schedules` at `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`; no process-local code job, no removal of one, no dataset refresh adapter (N5) | G5–6, AC14, AC18 | thin adapter, lifecycle hooks, two small scheduler additions | 120 |
| M6: operator documentation | R7 | verified toolkit/scheduler APIs; no refresh guide (N6) | G6, AC16 | one wiki guide | 0 runtime |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 8 · est. new runtime LOC 1080. R7 describes the remaining new behavior, not the amount of existing code reused. No replacement scheduler, source hierarchy, authorization framework or dependency is authorized.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 validation and models below | — |
| M2 | no | fencing, candidate validation, schema families and identity contract fixed | implementation needs adversarial concurrency review |
| M3 | yes | existing API signatures retained; routing order, protections and error envelope fixed | — |
| M4 | no | pin holder and adoption boundaries fixed | streaming/context cleanup requires cross-path review |
| M5 | yes | process-local code job, non-blocking poll, hook order and owned-resource shutdown fixed | — |
| M6 | yes | guide content and examples fixed in §10 | — |

### Module 1: Refresh contracts

- **Path**: create `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`.
- **Responsibility**: validate policy/recipe/status and define the typed error. No secrets accepted in the recipe. `config.py` and the persisted descriptor models do not change.
- **Depends on**: existing Pydantic models only. This module owns the model block of `refresh.py`; M2 owns its service block. `tool.py` imports `DatasetRefreshStatus` from here at module level, so `refresh.py` imports `DatasetManager` and `DatasetEntry` only under `TYPE_CHECKING`.
- **Interface Skeleton** (new unless marked verified; signatures and docstrings only):

```python
class DatasetRefreshPolicy(BaseModel):
    """Strict manual/interval policy; reject incompatible ranges and extra fields per §2."""
    mode: Literal["manual", "interval"] = "manual"
    interval_seconds: int | None = None
    max_stale_seconds: int = 900
    timeout_seconds: int = 60
    on_error: Literal["keep_last_good"] = "keep_last_good"

class DatasetRefreshRecipe(BaseModel):
    """Trusted fixed query; scope and source revision are not request/LLM-controlled."""
    scope_id: str
    source_revision: str
    sql: str | None = None
    conditions: dict[str, JsonValue] = Field(default_factory=dict)

class DatasetRefreshConfig(BaseModel):
    """Refresh registration passed to ``DatasetRefreshService.bind``."""
    recipe: DatasetRefreshRecipe
    policy: DatasetRefreshPolicy = Field(default_factory=DatasetRefreshPolicy)

class DatasetRefreshStatus(BaseModel):
    """Safe metadata: no SQL, conditions, connection strings or credential values."""
    policy: DatasetRefreshPolicy
    version: str | None = None
    latest_version: str | None = None  # newest published version; differs from ``version`` while adoption waits
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    next_attempt_at: datetime | None = None
    age_seconds: float | None = None
    freshness: Literal["unloaded", "fresh", "stale", "expired"] = "unloaded"
    activity: Literal["idle", "running", "error"] = "idle"
    error_code: str | None = None
    last_error: str | None = None

class DatasetRefreshError(RuntimeError):
    """Typed refresh failure with a stable §2 code and sanitized text."""
    code: str
    def __init__(self, code: str, message: str) -> None:
        """Construct an error without exposing source exceptions or secrets."""
```

### Module 2: Isolated refresh execution and version publication

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (new service block).
- **Responsibility**: identity validation, binding registry, atomic leases/control/snapshot publication, isolated candidate fetch, strict transformation/schema/round-trip validation, empty-result handling, CPU offload, the per-process snapshot, status and bounded shutdown. Storage helpers and worker functions remain private in this file; no general-purpose cache abstraction.
- **Depends on**: M1, existing source APIs and binary Redis client.
- **Interface Skeleton**:

```python
class DatasetRefreshService:
    """Application-owned refresh service; Redis fencing protects every publication."""
    def __init__(self, redis: aioredis.Redis, *, namespace: str, max_concurrency: int = 4) -> None:
        """Borrow binary Redis, validate namespace/limit, create no background tasks or processes."""
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:
        """Register ``manager`` as owner of a lazily registered dataset and mark its entry as bound.

        Reject unsupported/auth-dependent sources and identity conflicts, and raise ``refresh_unavailable`` when
        the store cannot be reached; the entry is unchanged on any failure. An identity already known to the store
        is joined, not reset. Binding it again in this process (a rebuilt agent) replaces the previous owner.
        """
    async def unbind(self, manager: DatasetManager, name: str) -> None:
        """Fence owner attempts, retire its records and restore an ordinary unloaded entry."""
    async def set_policy(self, manager: DatasetManager, name: str, policy: DatasetRefreshPolicy) -> DatasetRefreshStatus:
        """Atomically revise the policy; reject any manager but the owner and fence older attempts."""
    async def refresh(self, manager: DatasetManager, name: str) -> DatasetRefreshStatus:
        """Fetch and publish under a unique lease; preserve the last good version on any failure."""
    async def adopt(self, manager: DatasetManager) -> list[str]:
        """Load newer complete versions of the manager's bound datasets; return names new to that manager."""
    async def run_due(self) -> None:
        """Start tracked attempts for due local bindings and return at once; never raise except on cancellation."""
    async def close(self) -> None:
        """Idempotently stop/drain owned attempts and the CPU worker; keep shared Redis open."""
```

`bind()` sets a private `_refresh_binding` on the `DatasetEntry` (service, identity and a weak reference to the owner manager). That attribute is how every manager holding the entry reaches the service, so no attachment method is needed on `DatasetManager`. Reject a Redis client configured with `decode_responses=True`.

`version` is an opaque string encoding identity generation and publication sequence, not a wall-clock timestamp. Enforce max concurrency across manual and automatic attempts in each service. Multiworker correctness comes from the shared lease and due records, not the local semaphore. CPU helpers process registered deterministic transformations only; unsupported computed functions fail configuration before scheduling. `adopt()` reads the control records of all bound datasets in one pipeline and decodes a payload only when the process does not hold that version; concurrent callers share one decode.

### Module 3: DatasetManager integration

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`.
- **Responsibility**: retain existing fetch/metadata signatures, add safe refresh metadata to all loaded/unloaded paths, route bound entries in `fetch_dataset`, `materialize` and `get_active_dataframes_lazy`, protect them from eviction and definition changes (§2), describe them correctly in the guide, and manage owner removal. Pass the fixed recipe through unchanged; never silently capture the last user query.
- **Depends on**: M1–M2.
- **Interface Skeleton** (no new public method; bodies change, signatures do not):

```python
# Existing class verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693
class DatasetManager(AbstractToolkit):
    # Existing verified: tool.py:3787; preserve full signature.
    async def fetch_dataset(self, name: str, sql: Optional[str] = None,
                            conditions: Optional[Dict[str, Any]] = None,
                            force_refresh: bool = False) -> Dict[str, Any]:
        """Use fixed refresh recipes when configured; preserve legacy routing otherwise."""
    # Existing verified: tool.py:3437; retain all parameters.
    async def get_metadata(self, name: str, include_eda: bool = False,
                           include_samples: bool = True, include_column_stats: bool = False,
                           include_metrics_guide: bool = False, column: Optional[str] = None) -> Dict[str, Any]:
        """Return existing authorized metadata plus refresh status for the same frame version."""
```

Add optional `refresh: DatasetRefreshStatus | None = None` to `DatasetInfo` (verified `tool.py:159`). Keep runtime service/binding objects out of model serialization and tool schemas. Removing a configured owner is an explicit two-step Python operation: `await service.unbind(manager, name)` first fences shared publication, then existing `manager.remove(name)` removes the local entry. Synchronous `remove()` by the owner of a still-bound entry raises `refresh_config_conflict` with that instruction instead of pretending to have completed distributed cleanup. Removing an unconfigured entry, or a bound entry from a session manager, retains its current synchronous behavior. A Redis failure during unbind prevents reporting durable removal; it does not discard the local last-good data.

### Module 4: Stable operation snapshots and consumer adoption

- **Paths**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-server/src/parrot/handlers/datasets.py`.
- **Responsibility**: resolve bound frames from the pin or the process snapshot; preserve original owner/session isolation; adopt/sync at analysis entry, and reset on exit/cancellation. Background publication never writes a shared REPL.
- **Depends on**: M1–M3.
- **Interface Skeleton**:

```python
# Existing DatasetManager verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693
class DatasetManager(AbstractToolkit):
    @asynccontextmanager
    async def refresh_snapshot_scope(self) -> AsyncIterator[None]:
        """Adopt, then pin frame/types/version for one operation; release the pin on every exit."""

# Existing verified: packages/ai-parrot-server/src/parrot/handlers/datasets.py:54
def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:
    """Preserve deep-copy/security behavior; a bound entry is cloned with its binding and without a frame."""

# Existing class verified: packages/ai-parrot/src/parrot/bots/data.py:492
class PandasAgent(IntentRouterMixin, BasicAgent):
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Forward the inherited stream inside a refresh snapshot scope and close it on every exit."""
```

Always exclude `refresh_snapshot_scope` from tool generation (`_BASE_EXCLUDED_TOOLS`, so `expose_admin_tools` does not restore it). `DatasetEntry._df` and `_column_types` resolve the pin, then the process snapshot, for a bound entry; their setters raise `refresh_config_conflict` there, so a missed legacy write path fails loudly. The self-governed slot behavior is unchanged.

`_share_entry` in `handlers/user_objects.py` needs no change: it returns the agent's entry, which carries no frame of its own once bound. `_bind_session_datasets` in `handlers/agent.py` synchronizes the request REPL before `ask()` runs, so the operation must synchronize again after pinning.

Wrap the complete `PandasAgent.ask()` lifecycle and its streaming lifecycle, not only the router classifier call. The streaming hook at `data.py:1695` is preparation only; it cannot alone guarantee cleanup. Add a minimal `ask_stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]` override that owns the operation record and cleanup, preserving inherited arguments/events and the inherited introspectable signature (`functools.wraps`). Initialize adoption in `_prepare_stream_request` after the inherited code binds request permissions and before prompt construction (`base.py:2564`, `:2688`, `:2701`). Bind/reset the snapshot ContextVars around each generator step and `aclose`, following the existing step-scoped pattern in `tools/ambient_context.py:37`; do not leave tokens bound across yields to caller code or reset a token from another task. Existing `ask` signature remains verbatim; enter its scope after identity/session binding and before routing/prompt construction. The count of active standalone operations is agent-local state in `PandasAgent`, incremented only when no session manager is bound. Use `_sync_dataframes_from_dm()` at the consuming boundary and preserve stable aliases. Invalidation/sync failures are surfaced; swallowed `_notify_change` exceptions cannot count as successful REPL adoption.

### Module 5: Existing-scheduler adapter

- **Paths**: create `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py`; modify `packages/ai-parrot-server/src/parrot/scheduler/base.py`.
- **Responsibility**: explicitly install one process-local polling code job and lifecycle cleanup using the injected scheduler; no global auto-discovery, new scheduler backend or source serialization into jobs.
- **Depends on**: M2; existing SchedulerManager.
- **Interface Skeleton**:

```python
# Existing class verified: packages/ai-parrot-server/src/parrot/scheduler/base.py:255
class SchedulerManager:
    # Existing verified: base.py:806; the keyword is new and its default keeps today's behavior.
    def register_object_schedules(self, obj: Any, name: str, *, coordinated: bool = True) -> int:
        """Register ``@schedule`` methods as code jobs; ``coordinated=False`` runs them on every worker."""
    def unregister_object_schedules(self, name: str) -> int:
        """Remove the code jobs registered under ``name`` and their records; return how many were removed."""

class DatasetRefreshScheduler:
    """Thin server adapter; core refresh code has no dependency on ai-parrot-server."""
    def __init__(self, service: DatasetRefreshService, scheduler: SchedulerManager, *, name: str) -> None:
        """Borrow the scheduler; name is stable and unique within the application."""
    def install(self, app: web.Application) -> None:
        """Start after and stop before the scheduler already set up on ``app``; raise if it is not."""
    async def start(self) -> None:
        """Register the stable polling code job once; fail clearly if the scheduler is not running."""
    @schedule(ScheduleType.INTERVAL, seconds=5)
    async def refresh_due(self) -> None:
        """Delegate to service.run_due; never invoke an agent or LLM."""
    async def stop(self) -> None:
        """Remove only the owned job/record, drain the service, and leave the shared scheduler running."""
```

In `base.py`, add a `"local": AsyncIOExecutor()` entry beside the coordinated `default` executor and select it in `add_job` when `coordinated=False`. Job identity stays `auto_{name}_{method}`. `register_object_schedules()` logs registration errors and returns a count, and `add_job` replaces an existing job, so `start()` must check both: a job that already exists under that id is an error, not permission to replace another service, and a count other than 1 is a failed start. `unregister_object_schedules()` treats a missing APScheduler job as already removed. The adapter does not instantiate the source service during a request.

### Module 6: Operator documentation

- **Path**: create `wiki/tools/dataset-background-refresh.md`.
- **Responsibility**: executable configuration/lifecycle examples, tool behavior, freshness definition, failure/expiry notices and restrictions described in §10.
- **Depends on**: M1–M5 contracts.
- **Interface Skeleton**: documentation only; no runtime interface. Cover `DatasetRefreshConfig`, `DatasetRefreshService.bind`, `DatasetRefreshScheduler.install`, `fetch_dataset(force_refresh=True)` and `get_metadata` using their exact §3 signatures.

## 4. Test Specification

### Unit Tests

| Test behavior | Module | Assertion |
|---|---|---|
| policy/recipe validation | M1 | boundaries (including max stale against interval plus timeout), invalid booleans/extra keys and secret-bearing recipes rejected |
| source eligibility and scope | M2 | accept entries from the three lazy methods; reject `InMemorySource` from `add_dataset(query=...)` and replay, self-governed/wrapped/principal-bound/multi-query/unknown sources, missing Table SQL or template params; distinct scopes and source revisions never share records; failed bind leaves the entry unchanged |
| forced reproducible execution | M2–M3 | fixed SQL and conditions preserved; QuerySlug bypass flag forwarded; conflicting user query never executes |
| candidate isolation | M2 | old frame/types untouched during await; transformation failure retains old version |
| schema families | M2 | first NULL in an integer and a boolean column accepted; all-NULL object, float and timestamp columns resolve once; object and native datetimes match; naive/aware datetime, text/number, added, renamed and reordered columns rejected |
| empty results | M2 | zero-column frame and `DataNotFound` publish zero rows with the previous columns/dtypes; empty first version accepts any first schema; `SlugNotFound` stays a failure |
| verified serialization | M2 | index, UUID, decimal, date and timezone values survive; object integers with a NULL and `datetime64[s]` are published with their read-back dtype; equal and unequal dictionaries, lists, mixed scalars and a 2**60+1 integer beside a NULL in an object column give `refresh_unserializable` and publish nothing |
| failure retention and freshness | M1–M2 | timeout/fetch/serialize/store failure does not advance version or successful-fetch time; fresh/stale/expired calculated with injected clock; a slower second fetch within the timeout stays `fresh` |
| lease fencing | M2 | concurrent manual/automatic attempts, lease expiry, stale release, config changes, replaced entry and removal cannot publish an obsolete result |
| non-blocking poll | M2 | `run_due` returns while a fetch is blocked, starts no second attempt for it, respects the limit, and returns normally when the store raises |
| CPU queue and shutdown | M2 | spawned worker, bounded work, event-loop progress during preparation and decode, broken pool replaced, obsolete worker result discarded, close drains resources without closing borrowed Redis |
| tool compatibility/exposure | M3 | legacy payload keys retained; no refresh lifecycle method is a tool with or without `expose_admin_tools`; unforced first fetch publishes once, then never re-fetches |
| bound entry protection | M3 | computed column, eviction, lazy loader, `unavailable_reason` and owner `remove()` behave as §2 states; unbound entries unchanged |
| pinning and adoption | M4 | a refresh from a child task advances the turn's pin and no other; overlapping standalone turns share versions and none waits; an idle turn adopts; in-process REPL mutation does not reach the shared frame; scope reset after error/cancellation and between stream yields |
| process-local code jobs | M5 | with a coordinator that denies every claim, an uncoordinated job fires and a default job does not; unregister removes only its own name and tolerates a stopped scheduler |
| scheduler adapter | M5 | duplicate start/stop, collision rejection, failed registration, one stable job, hook order on a real aiohttp app, `install` before `setup` rejected, no constructor tasks |

### Integration Tests

| Test | Description |
|---|---|
| registration → background publication → metadata | Register a lazy source in Python, bind the service, advance a fake clock and verify a new version plus true fetch timestamps. |
| multiworker publication | Two services with separate managers and one Redis backend race the same identity; one fetch/publication wins, and both subsequently adopt it. A worker without the binding does not stop the other from refreshing. |
| forced refresh during interval fetch | One shared lease, honest `refresh_in_progress`, no double publication, old valid payload remains available. |
| reader/publisher atomicity | Interleave readers with publication and policy changes; frame, schema, version and successful-fetch timestamp always belong together. |
| session and REPL consistency | Two sessions built with `_share_entry` pin v1; publish v2; active sessions remain v1; next turn adopts v2 in metadata and REPL aliases. Cover ask and streaming cancellation, and a REST catalog built with `_clone_entry`. |
| eviction between turns | One session's `evict_table_sources()` leaves a bound table loaded for the agent and for a second session with a turn in progress, and still evicts unbound tables. |
| startup/restart/outage | Redis failure prevents uncoordinated fetches and leaves the polling job enabled after more than three failing polls; restart retains policy override and last success; one overdue attempt after recovery. |
| security regressions | Existing session isolation and authorization tests still pass; changing source principal/scope does not reuse an old snapshot. |
| derived invalidation | Adoption invalidates filter-value caches and transitive composites; arbitrary user DataFrames remain separate snapshots. |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py
- packages/ai-parrot/tests/test_dataset_manager.py
- packages/ai-parrot/tests/tools/dataset_manager/test_fetch_terminal_errors.py
- packages/ai-parrot/tests/auth/test_datasetmanager_authz_integration.py
- packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
- packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py
- packages/ai-parrot-server/tests/scheduler/test_coordination.py
- packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py
- packages/ai-parrot-server/tests/scheduler/test_base_registry.py
- packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
- packages/ai-parrot-server/tests/handlers/test_datasets_clone.py
- packages/ai-parrot-server/tests/handlers/test_semantic_dataset_session_isolation.py
- packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py
markers: none

### Validation Notes

New test files are declared in §6; these are implementation gates, not tests claimed to pass during spec authoring. The twelve existing files passed at the base commit in §6 (202 passed, 3 skipped). Use fake sources, deterministic barriers and an injectable clock, not wall-clock sleeps or live LLMs. Test Redis scripts against an isolated real Redis instance with test-owned keys; unit doubles alone do not prove Lua atomicity. The test fixture must report backend unavailability explicitly, and the required merge run must not count skipped Redis tests as coverage. Save test logs in `artifacts/logs/FEAT-1027/`.

### Test Data / Fixtures

Two small typed frames with an index and nullable columns, a zero-column frame, a schema-drift frame, a frame with JSON and list columns, a raising transformation, a blocking async source, two principal/scope identities, a scheduler coordinator that denies every claim, and a deterministic Redis/script race fixture. Test credentials are synthetic; no production sources are called. No additional testing dependency is required.

## 5. Acceptance Criteria

- [ ] AC1: Unconfigured entries retain current manual/cache behavior and require no refresh service; configured entries validate exact manual/interval semantics.
- [ ] AC2: `bind()` accepts entries registered with `add_sql_source`, `add_table_source` and `add_query`, and rejects unsupported, already-materialized and subject-dependent sources before anything is scheduled. Persisted descriptor models are unchanged.
- [ ] AC3: Existing metadata/fetch APIs expose coherent refresh state; policy changes are Python-only on the owner, and no refresh lifecycle method is generated as a tool.
- [ ] AC4: Every automatic, manual and first attempt actually re-fetches its configured source, including QuerySource cache bypass; legacy cache reads cannot reset age; an unforced fetch never re-fetches an existing version.
- [ ] AC5: Publication is atomic across frame/index/dtypes/schema/version and successful-fetch timestamp; a payload whose values, index or type families change when read back is not published.
- [ ] AC6: Any failed, timed-out, canceled, removed or superseded attempt retains the previous successful snapshot; no partial computed columns are published.
- [ ] AC7: Two workers/manual-and-automatic races produce at most one active owned attempt per identity; expired-token completions cannot publish or release newer ownership.
- [ ] AC8: Redis failure prevents independent uncoordinated source queries; previous local data remains honestly marked with age/error status.
- [ ] AC9: Refresh identity isolates application/tenant/access domains and recipe revisions; no credentials or raw source exceptions leak into metadata/logs/jobs.
- [ ] AC10: Runtime policy revisions persist and fence old work; removal stops subsequent publication, with the local-vs-durable boundary documented.
- [ ] AC11: Sessions adopt the latest complete authorized version at the next operation boundary; sessions create no jobs, records or bindings.
- [ ] AC12: Both ask and ask_stream preserve a pinned version throughout an analysis, including metadata/REPL aliases and cleanup on cancellation; no call waits for another analysis to finish.
- [ ] AC13: Explicit manual refresh advances only the requesting scope; adoption invalidates dependent filters/composites and reports synchronization failure.
- [ ] AC14: On an aiohttp host the adapter starts after and stops before the scheduler; startup/shutdown is idempotent, one stable code job is registered, bounded work is drained, and borrowed scheduler/Redis resources stay open.
- [ ] AC15: Large candidate preparation, serialization and adoption decoding leave the event loop responsive; concurrency and pending CPU work remain bounded. Verify progress deterministically with barriers, not hardware-specific timing thresholds.
- [ ] AC16: The §4 validation contract passes, the §10 guide exists, and no new dependency, UI, scheduler framework or LLM call is introduced.
- [ ] AC17: With the default chat catalog, which shares the agent's entry, no session's adoption, refresh or per-turn table eviction changes the rows another active turn sees.
- [ ] AC18: Every worker polls its own bindings without a cluster claim; a slow fetch does not stop polling, and repeated store failures do not disable the polling job.
- [ ] AC19: A NULL in a previously full column and an upstream result that becomes empty are both published; a changed column set is rejected with `refresh_schema_changed`.
- [ ] No public symbol or implementation file beyond §3 and §6 is added without revising this spec; the Necessity Ladder remains valid.

## 6. Codebase Contract

Verified against base commit `e2de33123640554d96fa092584fb51285a1c4138`. Paths below are repository-relative. Current canonical DatasetManager code is in core; `parrot_tools.dataset_manager` is only a backward-compatibility re-export. This existing location is preserved rather than moving the toolkit during this feature.

### Verified Imports

Verified by reading module declarations/exports and by importing them in the review probes (§9):

```python
from parrot.tools.dataset_manager import DatasetManager, DatasetEntry, DatasetInfo
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/__init__.py:12
from parrot.tools.dataset_manager.sources.base import DataSource
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:22
from parrot.tools.dataset_manager.sources.sql import SQLQuerySource
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py:26
from parrot.tools.dataset_manager.sources.table import TableSource
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py:144
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
from parrot.tools.dataset_manager.sources.authorizing import AuthorizingDataSource
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/authorizing.py:41
from parrot.scheduler.base import SchedulerManager, ScheduleType
# verified: packages/ai-parrot-server/src/parrot/scheduler/base.py:255 and :91
from parrot.scheduler.manager import schedule
# verified: packages/ai-parrot-server/src/parrot/scheduler/manager.py:50
from apscheduler.executors.asyncio import AsyncIOExecutor
# verified: packages/ai-parrot-server/src/parrot/scheduler/coordination.py:15
import redis.asyncio as aioredis
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:38
from querysource.exceptions import DataNotFound  # optional dependency: import lazily, as query_slug.py does
from pandas.api.types import infer_dtype
```

### Existing Class Signatures and Integration Points

| Existing contract | Verified at | Required use / limitation |
|---|---|---|
| `DataSource.fetch(self, **params) -> pd.DataFrame` | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:69` | source fetch contract; refresh is not a new datasource hierarchy |
| `DatasetManager.add_query(...)` / `add_table_source(...)` / `add_sql_source(...)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1790`, `:1843`, `:1940` | the lazy registrations `bind()` accepts; each stores its real source type and `protected=True` |
| `DatasetManager.add_dataset(...)` → `add_dataframe(...)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1253`, `:1395` | fetches at once and stores `InMemorySource`; not bindable |
| `DatasetManager.replay_datasources(self, datasources: Sequence[Any]) -> list[str]` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2515` | uses `add_dataset` for SQL and slug kinds and swallows failures; unchanged in v1 |
| `DatasetEntry._df` / `_column_types` properties | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:327`, `:357` | already resolve per-subject slots for governed sources; add the bound-entry resolution here |
| `DatasetEntry.materialize(self, force=False, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:438` | mutates the entry; never call on a bound entry |
| `DatasetEntry.evict(self) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:463` | must become a no-op for a bound entry |
| `DatasetManager.materialize(self, name, force_refresh=False, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4714` | loaded frame precedes Redis; route bound entries through the service |
| `DatasetManager.get_active_dataframes_lazy(self)` → `_load_query` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2793`, `:2719` | legacy loader writes `entry._df` directly; skip it for bound entries |
| `DatasetManager.evict_table_sources(self) -> int` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4820` | called before every HTTP chat turn at `packages/ai-parrot-server/src/parrot/handlers/agent.py:1627` |
| `DatasetManager.add_computed_column(...)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3003` | default LLM tool that mutates the entry; reject for bound entries |
| `DatasetManager._dispatch_method(self, bound_method)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:885` | chat tool calls run on the session manager, not on the owner |
| `QuerySlugSource.fetch(self, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216` | pops force_refresh and forwards refresh=True; permanent filters take precedence; lets `DataNotFound` propagate on an empty result |
| `TableSource._run_query(self, sql)` / `SQLQuerySource.fetch(self, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py:521`, `sources/sql.py:181` | an empty Postgres result is `pd.DataFrame()` with zero columns |
| `DatasetManager._get_redis_connection(self) -> aioredis.Redis` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4678` | existing binary Redis settings (`REDIS_DATASET_URL`); the host passes its own client to the service |
| `DatasetEntry._compute_columns_on(self, frame: pd.DataFrame) -> pd.DataFrame` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:396` | current helper logs/skips failures, which is not sufficient for strict publication |
| `get_computed_function(name: str) -> Optional[Callable]` / `_ensure_builtins()` | `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:232`, `:204` | verify the two eligible built-ins; registry names can otherwise be overwritten |
| `DatasetManager._evict_composites_of(self, name: str) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2700` | existing transitive invalidation on adoption |
| `DatasetManager.clear_filter_values_cache(self, name: Optional[str] = None) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5079` | invalidate affected filter caches after adoption |
| `DatasetManager._notify_change(self) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:962` | currently swallows callback failures; adoption must not claim synchronized REPL solely from this |
| `PandasAgent.session_dataset_manager_scope(self, dm)` | `packages/ai-parrot/src/parrot/bots/data.py:696` | request-local DM binding; preserve rather than overwrite shared agent manager |
| `PandasAgent._sync_dataframes_from_dm(self) -> None` | `packages/ai-parrot/src/parrot/bots/data.py:789` | sync only the current consumer scope and stable aliases; without a session manager it writes agent-wide state |
| `PandasAgent._prepare_stream_request(...) -> RequestToolPreparation` | `packages/ai-parrot/src/parrot/bots/data.py:1695` | preparation only, not a lifetime scope |
| `BaseBot.ask_stream(self, question, ..., persist_turn=True, **kwargs)` | `packages/ai-parrot/src/parrot/bots/base.py:2384` | inherited streaming execution; preserve all arguments/events and cancellation |
| `scoped_permission_context(method)` | `packages/ai-parrot/src/parrot/tools/ambient_context.py:37` | verified per-generator-step binding/reset/close pattern; do not extend its permission responsibilities |
| `PandasAgent.session_data_tool_scope(self, pandas_tool)` | `packages/ai-parrot/src/parrot/bots/data.py:3149` | existing session-local REPL selection |
| `PythonPandasTool.register_dataframes(self, dataframes, alias_map=None)` | `packages/ai-parrot/src/parrot/tools/pythonpandas.py:692` | clears old frame references and rebinds stable aliases |
| `resolve_execution_mode(explicit=None) -> str` | `packages/ai-parrot/src/parrot/tools/pythonrepl.py:82` | `worker` (default) or `inprocess`; only the second shares host objects |
| `UserObjectsHandler._share_entry(name, entry) -> DatasetEntry` | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:510` | default chat catalogs share the agent's entry object; unchanged |
| `AgentTalk._bind_session_datasets(...)` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1582` | binds the session manager and fills the request REPL before `ask()`; unchanged |
| `_clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry` | `packages/ai-parrot-server/src/parrot/handlers/datasets.py:54` | REST catalogs deep-copy rows; a bound entry carries its binding instead |
| `SchedulerManager.register_object_schedules(self, obj: Any, name: str) -> int` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:806` | stable code-job ID; reuses `_schedule_config` from decorator; logs errors, returns a count, replaces an existing job |
| `CoordinatedAsyncIOExecutor` / `RedisFireCoordinator.claim` | `packages/ai-parrot-server/src/parrot/scheduler/coordination.py:197`, `:124` | one worker per fire for the cluster, one key per fire with a 24-hour TTL; bypassed by the polling job |
| `job_defaults` / `SchedulerManager._disable_after_threshold(...)` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:291`, `:1086` | two concurrent instances; a code job is paused after three consecutive failures |
| `SchedulerManager.setup(self, app)` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:1398` | sets `self.app` and starts/stops the scheduler from `app.on_startup`/`app.on_shutdown` handlers |
| `SchedulerManager.start_headless(..., use_redis=False, coordination=None)` / `stop_headless(wait=True)` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:1317`, `:1359` | host-owned startup/shutdown; adapter does not stop shared scheduler |
| `ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))` | `packages/ai-parrot/src/parrot/memory/episodic/local_embedding.py:90` | existing spawned single-worker pattern |

### Does NOT Exist (Anti-Hallucination)

- N1–N5: no `DatasetRefreshPolicy`, `DatasetRefreshConfig`, `DatasetRefreshService`, `DatasetRefreshScheduler`, `refresh_snapshot_scope` or `_refresh_binding`. Search: `rg -n 'DatasetRefresh|refresh_snapshot_scope|_refresh_binding' packages/*/src app.py` returned no implementation before this spec.
- N2: existing Redis Parquet helpers provide no generation/lease/fenced publication; `cache_ttl` is not an in-memory freshness guarantee. Read `tool.py:4688` through `:4784`.
- N3: `fetch_dataset` has no fixed recipe: TableSource calls without `sql` return an error and slug sources ignore conditions (`tool.py:3893` through `:4057`).
- N4: entries have no version or binding; `_sync_dataframes_from_dm` copies current active frames, not a subscription to newer versions.
- N5: `register_object_schedules` has no `coordinated` parameter and no `unregister_object_schedules` exists. `InProcessScheduler` exposes cron registration, not a DatasetManager interval integration. The verified server scheduler is reused instead.
- N6: `wiki/tools/dataset-background-refresh.md` does not exist before this feature. Existing `wiki/tools/datasetmanager_design.md` describes an older toolkit design, not periodic refresh.
- `packages/ai-parrot/src/parrot/datacatalog/refresh.py` is unrelated (catalog re-sync); do not extend it.
- No core `parrot/` directory exists at repository root; no source changes belong under `packages/ai-parrot-tools/src/parrot_tools/dataset_manager/` for this feature.

### Edit Sites (Blueprint Anchors)

Occurrences are exact literal line counts in the named file at the base commit above; reverify at task decomposition. M3/M4 share `tool.py` and must coordinate those edits. New tests are owned by the module whose behavior they validate.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `class DatasetInfo(BaseModel):` | `tool.py:159` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M4) | `    def _df(self) -> Optional[pd.DataFrame]:` | `tool.py:327` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M4) | `    def _column_types(self) -> Optional[Dict[str, str]]:` | `tool.py:357` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    def evict(self) -> None:` | `tool.py:463` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M4) | `    _BASE_EXCLUDED_TOOLS: Tuple[str, ...] = (` | `tool.py:717` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    def remove(self, name: str) -> str:` | `tool.py:2685` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]:` | `tool.py:2793` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    async def add_computed_column(` | `tool.py:3003` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    async def get_metadata(` | `tool.py:3437` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    async def fetch_dataset(` | `tool.py:3787` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    async def evict_dataset(self, name: str) -> str:` | `tool.py:4262` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `        # Already in memory and no refresh needed` | `tool.py:4757` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY (M3) | `    def evict_table_sources(self) -> int:` | `tool.py:4820` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY (M4) | `    def _sync_dataframes_from_dm(self) -> None:` | `data.py:789` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY (M4) | `    async def _prepare_stream_request(` | `data.py:1695` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY (M4) | `    async def ask(` | `data.py:2032` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/datasets.py` | MODIFY (M4) | `def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:` | `datasets.py:54` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY (M5) | `        executors = {"default": CoordinatedAsyncIOExecutor(on_unavailable=self._on_coordination_unavailable)}` | `base.py:290` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY (M5) | `    def register_object_schedules(self, obj: Any, name: str) -> int:` | `base.py:806` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | CREATE | — | — | — |
| `wiki/tools/dataset-background-refresh.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Async I/O through existing source implementations and `redis.asyncio`; CPU work in one spawned process. No blocking sleeps, provider SDK calls or new dependencies.
- Threads only for payload decoding and the in-process REPL copy (§2). This is a narrow exception to the repository's "processes for CPU work" rule: Arrow releases the GIL there. In a local probe, decoding a 101 MB payload stalled the loop for 65–100 ms inline and 5–12 ms in a thread.
- Pydantic v2, strict annotations, Google-style docstrings, logging with redacted errors; black at 120 columns and ruff on touched Python files.
- Keep toolkit signatures/backward compatibility; internal/lifecycle helpers must not become generated tools.
- Use task-local context for pinned frames; never capture a request's ContextVars in an application background job. `run_due` starts its tasks with an empty context.
- V1 is full replacement with the §2 schema rule. The feature does not introduce schema migration or infer a new source from an arbitrary DataFrame.

### Known Risks / Gotchas

- QuerySlug permanent filters override runtime conditions, including a possible refresh flag; validate and reject contradictory definitions.
- Current cache helpers swallow persistence errors and discard the DataFrame index; reuse the connection settings and format, not those semantics, for authoritative snapshots.
- The decoded frame is shared by every consumer in the process. Nothing may write to it in place; computed columns and user transformations work on copies.
- A namespace or alias update must remove obsolete references as well as install new ones.
- Redis publication is the success boundary. A worker dying after publication but before local adoption must not cause another version increment on read.
- A timeout cannot always stop a database or CPU task instantly; fencing prevents publication past the deadline, and shutdown must track cleanup without expanding concurrency indefinitely.
- A worker that never bound an identity neither polls nor reports it. If no running worker has bound it, its age keeps growing and readers see it expire.
- Memory can temporarily include old and candidate frames plus versions pinned by active turns; document sizing. Redis rejects a string value above 512 MB by default, which surfaces as a store failure and keeps the last good version.
- Agent/session isolation already exists; this feature must not repoint shared agents to session managers or share mutable source filters.

### External Dependencies

No new dependency or manifest change is authorized.

| Package | Existing declaration | Use |
|---|---|---|
| Pydantic | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | configuration/status contracts |
| pandas | `packages/ai-parrot/pyproject.toml:180`, `>=2.0.0` | DataFrame validation, type families and copies |
| pyarrow | `packages/ai-parrot/pyproject.toml:190`, `>=25.0` | index/dtype-preserving snapshot payload |
| APScheduler | `packages/ai-parrot-server/pyproject.toml:49`, `==3.11.2` | existing server scheduler machinery and its plain asyncio executor |
| redis.asyncio | already used in `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4678` and resolved in `uv.lock`; existing workspace declaration `packages/ai-parrot-advisors/pyproject.toml:32`, `>=5.0.0` | atomic control records and snapshot storage; no new install or dependency ownership refactor |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | exact supported source types and deterministic computed functions only | custom/subject-dependent sources cannot opt in | a separately specified replay/authorization contract is approved |
| M2 | one CPU worker process per service | candidates are prepared one at a time | measured queue delay approaches a refresh interval |
| M2 | JSON, array and mixed-type columns are refused | the query must cast them | a dataset needs native objects |
| M4 | overlapping standalone calls reuse the active version | constant overlap on one agent postpones adoption; age and expiry stay visible | standalone agents run under sustained concurrency; use session managers |
| M5 | five-second polling through an existing code job | due-time resolution is five seconds plus queue delay; no persisted scheduler job per dataset | measured catalog size makes scans a bottleneck |

Implementation carries matching `# shortcut:` comments at these restrictions; they cannot silently widen eligibility.

## Decisions

```yaml
schema_version: 1
document_id: datasetmanager-background-refresh
entries:
  - id: opt-in-versioned-refresh
    statement: Configured dataset refresh must publish complete fenced versions while unconfigured entries retain their existing cache behavior.
    relation: constrains
    about: [tools]
    targets: ["file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py"]
    contradicts: []
    supersedes: []
    rationale: Redis retention and in-memory freshness have different meanings; failed refreshes must preserve valid data.
    rejected_alternatives: ["Treat cache_ttl as an automatic source refresh interval"]
  - id: operation-boundary-adoption
    statement: Background dataset publication must not replace the version used by an active analysis or weaken existing source and session authorization.
    relation: constrains
    about: [tools, bots, auth]
    targets:
      - "file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py"
      - "file:packages/ai-parrot/src/parrot/bots/data.py"
      - "file:packages/ai-parrot-server/src/parrot/handlers/datasets.py"
    contradicts: []
    supersedes: []
    rationale: Default chat sessions share the agent's dataset entries, so frames of a refreshed dataset live in the refresh service and each operation pins one version.
    rejected_alternatives: ["Mutate every session or REPL immediately from the background publisher", "Give every session its own copy of each refreshed frame", "Serialize standalone analyses with an agent-wide lock"]
  - id: existing-scheduler-adapter
    statement: Dataset interval scheduling must use an adapter over the existing SchedulerManager that polls on every worker, without adding a scheduler framework or importing the server from core refresh code.
    relation: requires
    about: [server, tools]
    targets: ["file:packages/ai-parrot-server/src/parrot/scheduler/base.py"]
    contradicts: []
    supersedes: []
    rationale: The scheduler already provides interval jobs and application lifecycle integration, but a cluster-wide fire claim can select a worker that has no binding for the dataset.
    rejected_alternatives: ["One independent scheduler instance per dataset", "One cluster-claimed polling job"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:30cb152365a34c85585daad5516998b2a7e44721b85f8e8e7d495eba0374b9db evaluation_digest=sha256:054b2c88f90afc49445b30c596b6f19c98d2a3b9afc7ae87ebe0665313e1d536 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: concurrency, datasets, freshness, refresh, scheduler
- Targets resolved: 4/4
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "concurrency",
      "datasets",
      "freshness",
      "refresh",
      "scheduler"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:054b2c88f90afc49445b30c596b6f19c98d2a3b9afc7ae87ebe0665313e1d536",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:30cb152365a34c85585daad5516998b2a7e44721b85f8e8e7d495eba0374b9db",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:a19d5283852eca7aef1b539118961adea96a68871b31a1c97b38381bb443e197",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] First-version scope — accepted in conversation: reproducible sources, interval refresh, version publication, freshness metadata; defer cron, incremental refresh and arbitrary transformations.
- [x] Manual API — retain `fetch_dataset(force_refresh=True)` and extend existing metadata.
- [x] Expired data behavior — spec decision: keep readable with explicit expired notices and true age; do not fabricate freshness.
- [x] Subject-dependent sources — spec decision: reject background registration in v1 rather than weakening authorization.
- [x] Scheduler/lifecycle — reuse the server scheduler through an explicit adapter; the host owns boot/shutdown.
- [x] Persisted descriptors — accepted by the maintainer on 2026-12-14: v1 is limited to datasets registered in Python; descriptors, contexts and Agent Studio are deferred.
- [x] Schema drift — accepted by the maintainer on 2026-12-14: accept dtype changes inside one type family and treat a result without columns as empty; dtypes may differ between versions.
- [x] Policy administration — spec decision in revision 0.2: Python-only; the proposed `set_refresh_policy` admin tool is dropped (§2).
- [x] Authoring with unrelated untracked work — explicitly authorized by the user; preserve it outside this spec's commit.
- [ ] Release version assignment — owner: maintainer; non-blocking for design and task decomposition, target remains next feature release.

## 9. Design Research Cross-Check

Status: skipped (input is an accepted inline discussion; no accepted brainstorm/proposal artifact or completed intake exists for the optional independent-research step).

Code-grounded review, 2026-12-14 (Claude). Version 0.1 was checked against the source and, where marked, by running the existing code with mocked sources. No external second opinion was requested, because the spec lists Codex as co-author. All 14 findings are resolved in version 0.2:

| # | Finding in 0.1 | Evidence | Resolution |
|---|---|---|---|
| 1 | SQL and slug descriptors replay as `InMemorySource` | executed | descriptors deferred; lazy Python registration only (§1, §2, AC2) |
| 2 | chat sessions share entries; spec assumed deep copies | executed | frames live in the service, pinned per operation (§2, M4, AC17) |
| 3 | every HTTP turn evicts TableSource frames for all users | executed | bound entries are skipped (§2, M3, AC17) |
| 4 | a cleanup context always starts before the scheduler | executed | ordered startup/shutdown handlers (§2, M5, AC14) |
| 5 | exact dtypes reject the first NULL and empty results | executed / read | type families and explicit empty handling (§2, AC19) |
| 6 | no wiring between descriptors, contexts and the service | read | deferred with 1; `bind()` is the only entry point |
| 7 | blocking poll, pause after three failures, one worker per fire | executed / read | process-local job, non-blocking `run_due` (§2, M5, AC18) |
| 8 | admin policy tool unreachable from chat | read | Python-only `set_policy` (§2, AC3) |
| 9 | unforced fetch before the first version undefined | read | one attempt through the same path (§2, AC4) |
| 10 | `add_computed_column` changes a fixed recipe | read | rejected for bound entries (§2, M3) |
| 11 | Parquet silently rewrites JSON and list values | executed | verified read-back, `refresh_unserializable` (§2, AC5) |
| 12 | agent-wide lock, decode cost, fork start method | read / measured | shared pins without a lock, threaded decode, `spawn` (§2, AC12, AC15) |
| 13 | `stale` on every healthy cycle | read | timeout allowance in freshness and validation (§2) |
| 14 | contradictory registration order | read | bindings allowed at any time (§2) |

Assumptions introduced by 0.2 were also executed before commit: the schema-family and read-back rules over 33 typed cases, a plain `AsyncIOExecutor` firing while the coordinator denies every claim, the startup/shutdown order on a real aiohttp app, and a pin holder changed from a child task. These were throwaway probes; §4 must cover the same behavior.

Lean Review: L1–L10 re-run for version 0.2. Every module has one ladder row, every new runtime branch has specified tests, and deferred capabilities are explicit. The status remains draft pending user review.

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/tools/dataset-background-refresh.md` — create: register a supported source lazily from Python and bind it; attach a binary Redis-backed service; install the adapter after the scheduler, with aiohttp and headless lifecycle examples; show manual refresh, policy updates and metadata.
- Explain cadence versus Redis TTL, fetch age versus upstream record age, stale/expired responses, QuerySource bypass, type families and when to change `source_revision`, empty results, casting JSON/array columns, retained snapshots, bounded memory/concurrency, session/REPL adoption and pinning.
- Document unsupported descriptor/in-memory/custom/subject-dependent sources and the explicit trusted scope/source-revision contract; never show credential literals in examples.
- **API modules**: `parrot.tools.dataset_manager.refresh`, `parrot.scheduler.dataset_refresh`; update touched DatasetManager and SchedulerManager method docstrings.

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-1027; task sub-worktrees follow the repository workflow.
- **Module dependency graph**: M2 → M1 (models); M3 → M1/M2 (configuration/service calls); M4 → M1/M2/M3 (status, service adoption and toolkit routing); M5 → M2 (service polling); M6 → M1–M5 (document final contracts). M5 can proceed independently of M3/M4 once M2's contract is available; its `scheduler/base.py` change depends on nothing.
- **Shared files**: `refresh.py` between M1/M2; `tool.py` between M3/M4. Serialize edits to those files or split task ownership explicitly.
- **Exclusive resources**: integration tests use an isolated Redis namespace; no production records, extension rebuild, lockfile or migration is required.
- **Cross-feature dependencies**: existing lazy sources, request-scoped dataset/REPL support and SchedulerManager must remain available; their verified implementations are already in the base commit. No unmerged feature is required.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Jesus Lara / Codex | Initial v1 specification from accepted design discussion. |
| 0.2 | 2026-12-14 | Jesus Lara / Claude | Resolve the 14 findings of the code-grounded review (§9): defer persisted descriptors, keep refreshed frames in the service with per-operation pins, accept type-family drift and empty results, verify serialization, and poll on every worker without blocking. |
