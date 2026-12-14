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
**Status**: draft
**Target version**: next feature release
**Input**: accepted design discussion in this session; no separate brainstorm or proposal.

## 1. Motivation & Business Requirements

### Problem Statement

DatasetManager can materialize a reproducible source into a DataFrame, but an already-loaded ordinary entry is returned before checking Redis. `cache_ttl` controls Redis retention, not the age of the in-memory data. An explicit `fetch_dataset(force_refresh=True)` exists; periodic refresh and source-freshness metadata do not.

Refreshing the owner alone is insufficient: user catalogs deep-copy entries, and the pandas REPL runs with its own frame copies. Applications need refresh policies that publish complete versions, preserve the last valid result on failure, and let subsequent analysis adopt a newer version without changing an analysis already in progress.

### Goals

- G1: opt-in manual and interval policies for a fixed, reproducible source query; preserve legacy behavior when refresh is unconfigured.
- G2: publish complete, validated versions and keep the last good version on fetch, validation, timeout or persistence failure.
- G3: expose version, source-fetch timestamps, freshness, scheduling and error status through existing toolkit metadata; retain explicit manual refresh.
- G4: adopt newer versions at operation boundaries in session catalogs and the REPL, with stable data during an analysis.
- G5: coordinate background and manual refresh across workers, reject unauthorized scopes, and bind service lifetime to the application.
- G6: reuse the existing scheduler, source execution and session/REPL integration; add no dependencies or provider/LLM calls.

### Non-Goals (explicitly out of scope)

- Deferred: cron, on-access source refresh, incremental/CDC refresh and event triggers — add only with a separate freshness/scheduling contract.
- Deferred: reconstructing arbitrary Python transformations or InMemorySource data — requires a separately approved derivation recipe.
- Deferred: per-user/background RLS execution and semantic/self-governed sources — requires durable authorization context and revocation semantics.
- Deferred: a new scheduler, scheduling UI, REST management endpoints, or changes to AbstractClient.
- Deferred: multi-dataset transactional versions — v1 pins each dataset independently within a turn.
- Deferred: extra source adapters beyond SQLQuerySource, TableSource and single QuerySlugSource — add after their replay and authorization contracts are verified.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f0321b1b1add21004f051d1f74fbe4aa0753e8b908f4b67d7799f3edc2ce61d3 evaluation_digest=sha256:b78b719bfade97049eade7ae3063f07826ab01a60a6c29fcff8ae51191babc93 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

This is an opt-in materialized-dataset feature, not a change to every source's caching semantics. A registered `DatasetRefreshConfig` combines a fixed recipe with a policy. Unconfigured entries keep the existing API and cache behavior. Refresh-enabled entries use a dedicated version store; they never treat a legacy Redis cache hit as a new successful fetch.

The recipe references an existing registered source; it is not executable Python, a new credential container, or an instruction to an LLM. V1 supports exact `SQLQuerySource`, `TableSource` and single `QuerySlugSource` types with trusted application-owned credentials and subject-independent results. `TableSource` requires fixed SQL; SQL templates require all parameters. QuerySlug conditions and permanent filters are preserved, and every refresh passes `force_refresh=True` to bypass QuerySource's own cache. Reject a permanent filter that overrides that refresh flag. Unknown source subclasses, MultiQuery, in-memory, composite and self-governed sources are not eligible. Recipe conditions must be JSON values and must reject reserved execution/credential keys (`force_refresh`, `refresh`, `dsn`, `credentials`, `password`, `api_key`, `access_token`); credentials remain in existing source configuration resolved by the host.

Managers with data-plane/request-dependent guards, `AuthorizingDataSource`, or QuerySlug sources carrying a request principal/catalog confinement cannot produce shared snapshots in v1. Do not unwrap authorization wrappers or manufacture a service identity to make them eligible. A trusted `scope_id` identifies the application/tenant/data-access domain; it is never supplied by an ordinary tool caller. A separate `source_revision` must change when credentials, database binding or the source definition changes. Subject-dependent refresh is an explicit unsupported configuration, not a fallback to unscoped execution. Existing access checks still apply before a session may adopt or expose data.

### Component Diagram

```text
Persisted datasource descriptor / trusted Python registration
                       |
               DatasetRefreshConfig
                       |
SchedulerManager -> DatasetRefreshScheduler -> DatasetRefreshService
                                                   |
                                      isolated source fetch + validation
                                                   |
                                      Redis fenced version publication
                                                   |
                      operation boundary -> session catalog -> pandas REPL
```

### Policy and freshness semantics

- No configuration: legacy manual behavior, no jobs, no new Redis requirement.
- Configured `manual`: no periodic attempts; explicit forced fetch uses the same publication path as interval refresh.
- Configured `interval`: first attempt is due when registered; subsequent attempts are due `interval_seconds` after the previous attempt started. Missed intervals coalesce into one attempt; no catch-up burst.
- Defaults: manual mode, no interval, `max_stale_seconds=900`, `timeout_seconds=60`, `on_error="keep_last_good"`. Interval is required in interval mode, at least 30 seconds, and at least the timeout; timeout is 1–300 seconds; max stale is positive and at least the interval. Extra fields and coercion of booleans to numeric settings are rejected.
- `cache_ttl` remains the legacy cache-retention setting. It does not configure refresh cadence or reset source-fetch timestamps. The version store has its own lifecycle, independent of legacy cache expiration.
- `freshness` is `unloaded` before the first successful source fetch, `fresh` until an interval is overdue, `stale` after the interval, and `expired` once age exceeds max stale. Configured manual entries go from fresh to expired at max stale. Refresh activity is orthogonal: `idle`, `running`, or `error`.
- Age is measured from the last successful source fetch completion, not deserialization, copying, publication retry or access. This records fetch freshness; it does not claim the upstream records themselves changed at that time.
- V1 keeps old data readable after expiry, with an explicit stale/expired notice in metadata, fetch results and the analysis prompt. It never silently claims expired data is current. No successful version means no usable rows and a structured failure.

### Publication, coordination and storage

Use the existing binary Redis connection, but a separate `dataset-refresh:v1:{identity}` namespace. Identity hashes trusted scope, the service's stable namespace (application/agent/catalog identity, never Python object identity), logical dataset name, source class and definition, fixed SQL/conditions/permanent filters, allowed columns, computed-column definitions and source revision. Include full logical query identity, not only the short `source.cache_key`. Do not put credential values, DSNs, raw SQL or raw filters into Redis key names, metadata responses or logs. Two independent data-access domains must never share an identity.

One identity has a control record (binding generation, configuration revision, policy, due time, attempt state, sequence), a short-lived unique-token lease, and a current complete snapshot (frame payload plus schema/types and successful-fetch metadata). Keep only the current published payload, not a history archive. Recreating a retired binding assigns a new random generation, so a sequence reset cannot resemble an earlier version. Unregistering the owner fences and releases its records; shutdown preserves shared published state for restart. Other workers must not silently recreate a retired binding during polling; explicit owner registration is required. No unbounded creation of records by request/session clones.

Both scheduled and manual attempts claim the same lease and control record atomically. Use Redis compare-and-set/Lua operations with a unique attempt token; plain unconditional `DEL` is not sufficient. Record the expected configuration revision and previous sequence. The lease lifetime covers the bounded timeout plus cleanup margin; a late completion must still prove lease ownership before publication. Lost ownership, removed bindings or policy/recipe revision changes fence the candidate out. Exactly one complete snapshot is published and the sequence advances once; readers never combine one version's frame with another version's metadata. A stale completion cannot publish or delete a newer worker's lease.

Build the candidate separately from the active entry. Reuse source execution, source query validation and the built-in computed functions `math_operation` and `concatenate`; verify their registry callables are the built-ins rather than overwritten custom functions. Strict candidate processing must propagate missing-function/transformation errors rather than silently publishing partial columns. Other registered/custom/LLM computed columns are ineligible in v1. The first valid result establishes the schema; later candidates must preserve column names/order and pandas dtypes. Empty DataFrames with the correct schema are valid. Invalid return types, incompatible schema, fetch errors, transformation errors, serialization errors, timeout and Redis write errors retain the old successful version and timestamp. Store only sanitized error codes/messages.

Pandas preparation and serialization must not block the event loop: use a bounded, service-owned standard-library process executor for CPU work, with module-level private worker functions and serializable inputs. Do not send live clients, credentials or authorization contexts into it. Cancellation/timeout fences the result even if the worker completes later; pending work is bounded and drained on shutdown. Serialization must preserve the frame index and dtypes; do not copy the legacy cache's `index=False` behavior into the version store.

Redis is required when this feature is configured, including manual version publication. On coordination/store failure, do not fetch or publish independently in each worker. Keep the last local snapshot, expose unavailable/error status and its true age, and retry on the next scheduled interval. A forced request that loses the lease returns `in_progress` with the last known metadata; it must not claim a new successful refresh. Automatic failures retry at the next interval; there is no immediate retry loop.

### Toolkit and session behavior

- Reuse `fetch_dataset(name, force_refresh=True)`. For configured entries, omitted SQL/conditions mean the stored recipe. Supplied values must match it; otherwise return `refresh_recipe_mismatch` without fetching or replacing it. Ordinary ad-hoc queries must use another entry.
- Extend `DatasetInfo`, `get_metadata()` and `fetch_dataset()` results with `refresh`, containing policy, version, last attempt/success, next attempt, age, freshness, activity and sanitized error. Existing keys remain unchanged. Preserve existing permission filtering before returning samples/schema.
- Add `set_refresh_policy(name, policy)` to the existing optional administrative tool group. It changes cadence/mode only; it cannot change the recipe, identity, credentials or scope. It is absent from default LLM tools and unavailable on session clones; programmatic use remains possible on the owner. Enabling admin tools is not an authorization grant.
- Policy changes atomically increment the configuration revision and update the next due time in Redis. Switching to manual cancels automatic work and fences an in-flight automatic attempt. Runtime policy overrides survive worker restarts; registering the same recipe does not overwrite the stored override. A changed recipe/source revision requires explicit owner reconfiguration and starts unloaded; it must not relabel an old payload as the new recipe.
- The background service publishes snapshots without calling a callback that writes into an active REPL. A session clone carries a read-only refresh binding and last observed version; it never creates jobs or owns the source service.
- At the start of each `ask()` and `ask_stream()` analysis, adopt any complete newer version, then pin frame/types/version in a task-local snapshot scope for that operation. Use deep copies for mutable pandas consumers. Metadata and REPL aliases must refer to the same pinned version. No background replacement while the turn runs.
- Session-scoped REPLs retain their existing isolation. For standalone calls using the shared agent REPL, serialize refresh-enabled analysis operations with one agent-local async lock; a task-local frame map alone cannot isolate a shared REPL. Nested calls in the same operation reuse the scope rather than reacquiring the lock.
- An explicit manual refresh inside a turn may advance that turn's pinned snapshot after success, with one intentional REPL synchronization. It must not update other active turns. Scope cleanup runs on success, exceptions and stream cancellation.
- Standalone toolkit clients may use `refresh_snapshot_scope()` to pin several tool calls as one operation. An individual unscoped `fetch_dataset()`/`get_metadata()` call adopts a complete version before returning. Raw external references previously returned to Python remain snapshots and are not mutated in place.
- On adoption, clear affected filter-value caches and evict dependent composites transitively using the existing helpers; rebuild guide/schema metadata and invoke the existing change notification in the consuming scope. Previously computed arbitrary user DataFrames are not automatically regenerated.

### Lifecycle and scheduler integration

The core service contains no server import. The server adapter receives an existing `SchedulerManager`, registers one stable code schedule per service namespace using `register_object_schedules()`, and polls due bindings once per second. This reuses `@schedule(ScheduleType.INTERVAL, seconds=1)` and coalescing; no per-dataset scheduler or new timer framework. Shared control-record deadlines and per-identity leases remain authoritative even if multiple workers execute the polling job. Bound sources must be registered before the adapter starts.

`DatasetRefreshScheduler.install(app)` installs an aiohttp cleanup context after scheduler initialization; `start()`/`stop()` also support a headless host. Repeated start is idempotent. Stop removes only its own polling job, stops new claims, cancels and drains its attempts, closes its CPU executor, and releases only leases it owns. Borrowed Redis connections and the shared scheduler are not closed by the adapter. Constructors do not create background tasks. Source removal and owner reconfiguration fence pending publication; deactivation alone changes visibility, not refresh cadence.

### Data Models and New Public Interfaces

All new structured values are Pydantic v2 models with `extra="forbid"`. The authoritative interfaces and field types are in §3. `DatasetRefreshError.code` values are: `refresh_not_configured`, `refresh_unsupported_source`, `refresh_scope_required`, `refresh_recipe_mismatch`, `refresh_config_conflict`, `refresh_unavailable`, `refresh_timeout`, `refresh_invalid_result`, `refresh_schema_changed`, `refresh_transform_failed`, `refresh_in_progress`, and `refresh_superseded`. Tool boundaries convert these into existing result envelopes plus `error_code`; background execution records the same codes. Cancellation is propagated after cleanup, never converted into success.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: refresh contracts and configuration | R7 | Pydantic; `_DatasourceBase` in `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:17`; no refresh models (N1) | G1, G3, AC1–3 | policy/recipe/config/status models and validation | 160 |
| M2: refresh execution and fenced publication | R7 | source `fetch`, Redis connection and computation helpers; stdlib executor; no version publication service (N2) | G2, G5, AC4–9 | one service, private storage/CPU helpers | 420 |
| M3: toolkit integration | R7 | `fetch_dataset`, `get_metadata`, tool exclusions and descriptor replay; no refresh policy tool (N3) | G1, G3, AC1–3, AC10 | additive routing, status and administration | 160 |
| M4: operation snapshots and session adoption | R7 | ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version adoption/pinning (N4) | G4, AC11–13 | task-local views and scope integration | 200 |
| M5: scheduler/lifecycle adapter | R7 | `SchedulerManager.register_object_schedules` at `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`; no dataset refresh adapter (N5) | G5–6, AC14–15 | thin adapter and lifecycle hooks | 100 |
| M6: operator documentation | R7 | verified toolkit/scheduler APIs; no refresh guide (N6) | G6, AC16 | one wiki guide | 0 runtime |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 6 · est. new runtime LOC 1040. R7 describes the remaining new behavior, not the amount of existing code reused. No replacement scheduler, source hierarchy, authorization framework or dependency is authorized.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 validation and models below | — |
| M2 | no | fencing, candidate validation and identity contract fixed | implementation needs adversarial concurrency review |
| M3 | yes | existing API signatures retained; new policy method and error envelope fixed | — |
| M4 | no | task-local pinning and adoption boundaries fixed | streaming/context cleanup requires cross-path review |
| M5 | yes | injected existing scheduler, one code polling job, owned-resource shutdown | — |
| M6 | yes | guide content and examples fixed in §10 | — |

### Module 1: Refresh contracts and declarative configuration

- **Paths**: create `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`; modify `config.py` in the same directory.
- **Responsibility**: validate policy/recipe/status; add optional `refresh: DatasetRefreshConfig | None = None` to `_DatasourceBase`; reject configured unsupported descriptor kinds. No secrets accepted in the recipe.
- **Depends on**: existing Pydantic models only. This module owns the model block of `refresh.py`; M2 owns its service block.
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
    """Refresh registration stored with an existing datasource descriptor."""
    recipe: DatasetRefreshRecipe
    policy: DatasetRefreshPolicy = Field(default_factory=DatasetRefreshPolicy)

class DatasetRefreshStatus(BaseModel):
    """Safe metadata: no SQL, conditions, connection strings or credential values."""
    policy: DatasetRefreshPolicy
    version: str | None = None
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
- **Responsibility**: identity validation, registry, atomic leases/control/snapshot publication, isolated candidate fetch, strict transformation/schema validation, CPU offload, status and bounded shutdown. Storage helpers and worker functions remain private in this file; no general-purpose cache abstraction.
- **Depends on**: M1, existing source APIs and binary Redis client. M3 supplies manager attachment. Owner registrations and read-only consumer bindings must be distinguished internally.
- **Interface Skeleton**:

```python
class DatasetRefreshService:
    """Application-owned refresh service; Redis fencing protects every publication."""
    def __init__(self, redis: aioredis.Redis, *, namespace: str, max_concurrency: int = 4) -> None:
        """Borrow binary Redis, validate namespace/limit, create no background tasks."""
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:
        """Register a trusted owner recipe; reject unsupported/auth-dependent sources and identity conflicts."""
    async def unbind(self, manager: DatasetManager, name: str) -> None:
        """Fence owner attempts and retire its records; consumer removal never deletes owner data."""
    async def set_policy(self, manager: DatasetManager, name: str, policy: DatasetRefreshPolicy) -> DatasetRefreshStatus:
        """Atomically revise an owner's policy; reject session mutation and fence older attempts."""
    async def refresh(self, manager: DatasetManager, name: str) -> DatasetRefreshStatus:
        """Fetch and publish under a unique lease; preserve the last good version on any failure."""
    async def adopt(self, manager: DatasetManager) -> list[str]:
        """Adopt authorized complete versions, return changed names, never mutate an active pinned view."""
    async def run_due(self) -> None:
        """Claim due identities with bounded concurrency; coalesce missed intervals and sanitize errors."""
    async def close(self) -> None:
        """Idempotently stop/drain owned attempts and CPU workers; keep shared Redis open."""
```

`version` is an opaque string encoding identity generation and publication sequence, not a wall-clock timestamp. Enforce max concurrency across manual and automatic attempts in each service. Multiworker correctness comes from the shared lease and due records, not the local semaphore. CPU helpers process registered deterministic transformations only; unsupported computed functions fail configuration before scheduling.

### Module 3: DatasetManager integration and tool exposure

- **Paths**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`; existing descriptor model from M1.
- **Responsibility**: retain existing fetch/metadata signatures, add safe refresh metadata to all loaded/unloaded paths, attach service, replay configuration after source registration, route forced refresh, manage owner removal and admin exposure. Pass fixed recipe through unchanged; never silently capture the last user query.
- **Depends on**: M1–M2.
- **Interface Skeleton**:

```python
# Existing class verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693
class DatasetManager(AbstractToolkit):
    def bind_refresh_service(self, service: DatasetRefreshService) -> None:
        """Attach an application-owned service; Python-only, always excluded from generated tools."""
    async def set_refresh_policy(self, name: str, policy: DatasetRefreshPolicy) -> dict[str, Any]:
        """Change an existing owner policy only; admin exposure and scope checks apply."""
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

Add optional `refresh: DatasetRefreshStatus | None = None` to `DatasetInfo` (verified `tool.py:159`). Keep runtime service/binding objects out of model serialization and tool schemas. Removing a configured owner is an explicit two-step Python operation: `await service.unbind(manager, name)` first fences shared publication, then existing `manager.remove(name)` removes the local entry. Synchronous `remove()` on a still-bound owner raises `refresh_config_conflict` with that instruction instead of pretending to have completed distributed cleanup. Removing an unconfigured entry or a session consumer retains its current synchronous behavior. A Redis failure during unbind prevents reporting durable removal; it does not discard the local last-good data.

### Module 4: Stable operation snapshots and consumer adoption

- **Paths**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-server/src/parrot/handlers/datasets.py`.
- **Responsibility**: isolate pinned views with ContextVar state; preserve original owner/session isolation; copy refresh binding/status on clones; adopt/sync at analysis entry, and reset on exit/cancellation. Background publication never writes a shared REPL.
- **Depends on**: M1–M3.
- **Interface Skeleton**:

```python
# Existing DatasetManager verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693
class DatasetManager(AbstractToolkit):
    @asynccontextmanager
    async def refresh_snapshot_scope(self) -> AsyncIterator[None]:
        """Adopt then pin authorized frame/types/version per task; restore bindings on every exit."""

# Existing verified: packages/ai-parrot-server/src/parrot/handlers/datasets.py:54
def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:
    """Preserve deep-copy/security behavior; carry a read-only refresh binding, never job ownership."""

# Existing class verified: packages/ai-parrot/src/parrot/bots/data.py:492
class PandasAgent(IntentRouterMixin, BasicAgent):
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Forward the inherited stream inside a refresh snapshot scope and close it on every exit."""
```

Always exclude `refresh_snapshot_scope` from tool generation. Entry `_df`, `_column_types` and refresh-status access must resolve the same task-local view when pinned; the existing self-governed slot behavior is unchanged. Wrap the complete `PandasAgent.ask()` lifecycle and its streaming lifecycle, not only the router classifier call. The streaming hook at `data.py:1695` is preparation only; it cannot alone guarantee cleanup. Add a minimal `ask_stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]` override that owns the operation record and cleanup, preserving inherited arguments/events. Initialize adoption in `_prepare_stream_request` after the inherited code binds request permissions and before prompt construction (`base.py:2564`, `:2688`, `:2701`). Bind/reset the snapshot ContextVars around each generator step and `aclose`, following the existing step-scoped pattern in `tools/ambient_context.py:37`; do not leave tokens bound across yields to caller code or reset a token from another task. Existing `ask` signature remains verbatim; enter its scope after identity/session binding and before routing/prompt construction. Use the existing session REPL where available, otherwise the agent-local operation lock described in §2. Use `_sync_dataframes_from_dm()` at the consuming boundary and preserve stable aliases. Invalidation/sync failures are surfaced; swallowed `_notify_change` exceptions cannot count as successful REPL adoption.

### Module 5: Existing-scheduler adapter

- **Path**: create `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py`.
- **Responsibility**: explicitly install one polling code job and lifecycle cleanup using the injected scheduler; no global auto-discovery, new scheduler backend or source serialization into jobs.
- **Depends on**: M2; existing SchedulerManager.
- **Interface Skeleton**:

```python
class DatasetRefreshScheduler:
    """Thin server adapter; core refresh code has no dependency on ai-parrot-server."""
    def __init__(self, service: DatasetRefreshService, scheduler: SchedulerManager, *, name: str) -> None:
        """Borrow the running scheduler; name is stable and unique within the application."""
    def install(self, app: web.Application) -> None:
        """Append one cleanup context; require host scheduler startup before this adapter."""
    async def start(self) -> None:
        """Register the stable polling code job once; fail clearly if the scheduler is unavailable."""
    @schedule(ScheduleType.INTERVAL, seconds=1)
    async def refresh_due(self) -> None:
        """Delegate to service.run_due; never invoke an agent or LLM."""
    async def stop(self) -> None:
        """Remove only owned job/record, drain the service, and leave the shared scheduler running."""
```

Use verified `register_object_schedules()` and its `auto_{name}_{method}` code-job identity. Removing the adapter also removes its owned code-job record through a small private adapter cleanup; do not change the scheduler's other records. A registration name collision is an error, not permission to replace another service. The adapter does not instantiate the source service during a request.

### Module 6: Operator documentation

- **Path**: create `wiki/tools/dataset-background-refresh.md`.
- **Responsibility**: executable configuration/lifecycle examples, tool behavior, freshness definition, failure/expiry notices and restrictions described in §10.
- **Depends on**: M1–M5 contracts.
- **Interface Skeleton**: documentation only; no runtime interface. Cover `DatasetRefreshConfig`, `DatasetRefreshService.bind`, `DatasetRefreshScheduler.install`, `fetch_dataset(force_refresh=True)` and `get_metadata` using their exact §3 signatures.

## 4. Test Specification

### Unit Tests

| Test behavior | Module | Assertion |
|---|---|---|
| policy/recipe validation | M1 | boundaries, invalid booleans/extra keys, missing Table SQL/template params, unsupported descriptors and secret-bearing recipes rejected |
| source eligibility and scope | M2 | reject self-governed/wrapped/principal-bound/unknown sources; distinct scopes and source revisions never share records |
| forced reproducible execution | M2–M3 | fixed SQL and conditions preserved; QuerySlug bypass flag forwarded; conflicting user query never executes |
| candidate isolation | M2 | old frame/types untouched during await, empty valid candidate accepted, schema drift and transformation failure retain old version |
| failure retention and freshness | M1–M2 | timeout/fetch/serialize/store failure does not advance version or successful-fetch time; fresh/stale/expired calculated with injected clock |
| lease fencing | M2 | concurrent manual/automatic attempts, lease expiry, stale release, config changes and removal cannot publish an obsolete result |
| CPU queue and shutdown | M2 | bounded work, event-loop progress during serialization, late worker result discarded, close drains resources without closing borrowed Redis |
| tool compatibility/exposure | M3 | legacy payload keys retained; default tools omit policy/scope/lifecycle methods; session admin mutation denied |
| pinning and adoption | M4 | concurrent session views isolated, standalone shared-REPL turns serialized without nested deadlock, manual advancement affects one scope only, clone ownership is read-only, scope reset after error/cancellation and between stream yields |
| scheduler adapter | M5 | duplicate start/stop, collision rejection, one stable job, removal and shutdown ownership, no constructor tasks |

### Integration Tests

| Test | Description |
|---|---|
| descriptor → background publication → metadata | Replay a configured supported source, bind the service, advance a fake clock and verify a new version plus true fetch timestamps. |
| multiworker publication | Two services with separate managers and one Redis backend race the same identity; one fetch/publication wins, and both subsequently adopt it. |
| forced refresh during interval fetch | One shared lease, honest `in_progress`, no double publication, old valid payload remains available. |
| reader/publisher atomicity | Interleave readers with publication and policy changes; frame, schema, version and successful-fetch timestamp always belong together. |
| session and REPL consistency | Two sessions pin v1; publish v2; active sessions remain v1; next turn adopts v2 in metadata and REPL aliases. Cover ask and streaming cancellation. |
| startup/restart/outage | Redis failure prevents uncoordinated fetches; restart retains policy override and last success; one overdue attempt after recovery. |
| security regressions | Existing session isolation and authorization tests still pass; changing source principal/scope does not reuse an old snapshot. |
| derived invalidation | Adoption invalidates filter-value caches and transitive composites; arbitrary user DataFrames remain separate snapshots. |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py
- packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_manager_config.py
- packages/ai-parrot/tests/auth/test_datasetmanager_authz_integration.py
- packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
- packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py
- packages/ai-parrot-server/tests/handlers/test_datasets_clone.py
- packages/ai-parrot-server/tests/handlers/test_semantic_dataset_session_isolation.py
markers: none

New test files are declared in §6; these are implementation gates, not tests claimed to pass during spec authoring. Use fake sources, deterministic barriers and an injectable clock, not wall-clock sleeps or live LLMs. Test Redis scripts against an isolated real Redis instance with test-owned keys; unit doubles alone do not prove Lua atomicity. The test fixture must report backend unavailability explicitly, and the required merge run must not count skipped Redis tests as coverage. Save test logs in `artifacts/logs/FEAT-1027/`.

### Test Data / Fixtures

Two small typed frames with an index and nullable columns, an empty schema-compatible frame, a schema-drift frame, a raising transformation, a blocking async source, two principal/scope identities, and a deterministic Redis/script race fixture. Test credentials are synthetic; no production sources are called. No additional testing dependency is required.

## 5. Acceptance Criteria

- [ ] AC1: Unconfigured entries retain current manual/cache behavior and require no refresh service; configured entries validate exact manual/interval semantics.
- [ ] AC2: Persisted descriptors replay a fixed supported recipe; unsupported/in-memory/subject-dependent configurations fail explicitly before scheduling.
- [ ] AC3: Existing metadata/fetch APIs expose coherent refresh state; the policy tool is optional/admin-only and cannot change query or scope.
- [ ] AC4: Every automatic/manual refresh actually re-fetches its configured source, including QuerySource cache bypass; legacy cache reads cannot reset age.
- [ ] AC5: Publication is atomic across frame/index/dtypes/schema/version and successful-fetch timestamp; schema-compatible empty results succeed.
- [ ] AC6: Any failed, timed-out, canceled, removed or superseded attempt retains the previous successful snapshot; no partial computed columns are published.
- [ ] AC7: Two workers/manual-and-automatic races produce at most one active owned attempt per identity; expired-token completions cannot publish or release newer ownership.
- [ ] AC8: Redis failure prevents independent uncoordinated source queries; previous local data remains honestly marked with age/error status.
- [ ] AC9: Refresh identity isolates application/tenant/access domains and recipe revisions; no credentials or raw source exceptions leak into metadata/logs/jobs.
- [ ] AC10: Runtime policy revisions persist and fence old work; removal stops subsequent publication, with the local-vs-durable boundary documented.
- [ ] AC11: Session clones adopt the latest complete authorized version at the next operation boundary; no duplicate jobs are created by sessions.
- [ ] AC12: Both ask and ask_stream preserve a pinned version throughout an analysis, including metadata/REPL aliases and cleanup on cancellation.
- [ ] AC13: Explicit manual refresh advances only the requesting scope; adoption invalidates dependent filters/composites and reports synchronization failure.
- [ ] AC14: Adapter startup/shutdown is idempotent, one stable code job is registered, bounded work is drained, and borrowed scheduler/Redis resources stay open.
- [ ] AC15: Large candidate preparation/serialization leaves the event loop responsive; concurrency and pending CPU work remain bounded. Verify progress deterministically with barriers, not hardware-specific timing thresholds.
- [ ] AC16: The §4 validation contract passes, the §10 guide exists, and no new dependency, UI, scheduler framework or LLM call is introduced.
- [ ] No public symbol or implementation file beyond §3 and §6 is added without revising this spec; the Necessity Ladder remains valid.

## 6. Codebase Contract

Verified against base commit `1fc34bbdafe27e5e3f07b341f9b6d99dd6e5b04a`. Paths below are repository-relative. Current canonical DatasetManager code is in core; `parrot_tools.dataset_manager` is only a backward-compatibility re-export. This existing location is preserved rather than moving the toolkit during this feature.

### Verified Imports

Verified by reading module declarations/exports, not by executing the full optional-dependency import graph:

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
import redis.asyncio as aioredis
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:38
```

### Existing Class Signatures and Integration Points

| Existing contract | Verified at | Required use / limitation |
|---|---|---|
| `DataSource.fetch(self, **params) -> pd.DataFrame` | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:69` | source fetch contract; refresh is not a new datasource hierarchy |
| `DatasetEntry.materialize(self, force=False, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:438` | currently mutates the entry; never call on the live published entry while preparing a candidate |
| `DatasetManager.materialize(self, name, force_refresh=False, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4714` | loaded frame precedes Redis; route configured entries through version-aware path |
| `DatasetManager.replay_datasources(self, datasources: Sequence[Any]) -> list[str]` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2515` | register source then bind validated refresh config; preserve per-descriptor failure reporting |
| `QuerySlugSource.fetch(self, **params)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216` | pops force_refresh and forwards refresh=True; permanent filters take precedence |
| `DatasetManager._get_redis_connection(self) -> aioredis.Redis` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4678` | existing binary Redis client; borrowed connection ownership |
| `DatasetEntry._compute_columns_on(self, frame: pd.DataFrame) -> pd.DataFrame` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:396` | current helper logs/skips failures, which is not sufficient for strict publication |
| `get_computed_function(name: str) -> Optional[Callable]` / `_ensure_builtins()` | `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:232`, `:204` | verify the two eligible built-ins; registry names can otherwise be overwritten |
| `DatasetManager._evict_composites_of(self, name: str) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2700` | existing transitive invalidation on adoption |
| `DatasetManager.clear_filter_values_cache(self, name: Optional[str] = None) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5079` | invalidate affected filter caches after adoption |
| `DatasetManager._notify_change(self) -> None` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:962` | currently swallows callback failures; adoption must not claim synchronized REPL solely from this |
| `PandasAgent.session_dataset_manager_scope(self, dm)` | `packages/ai-parrot/src/parrot/bots/data.py:696` | request-local DM binding; preserve rather than overwrite shared agent manager |
| `PandasAgent._sync_dataframes_from_dm(self) -> None` | `packages/ai-parrot/src/parrot/bots/data.py:789` | sync only the current consumer scope and stable aliases |
| `PandasAgent._prepare_stream_request(...) -> RequestToolPreparation` | `packages/ai-parrot/src/parrot/bots/data.py:1695` | preparation only, not a lifetime scope |
| `BaseBot.ask_stream(self, question, ..., persist_turn=True, **kwargs)` | `packages/ai-parrot/src/parrot/bots/base.py:2384` | inherited streaming execution; preserve all arguments/events and cancellation |
| `scoped_permission_context(method)` | `packages/ai-parrot/src/parrot/tools/ambient_context.py:37` | verified per-generator-step binding/reset/close pattern; do not extend its permission responsibilities |
| `PandasAgent.session_data_tool_scope(self, pandas_tool)` | `packages/ai-parrot/src/parrot/bots/data.py:3149` | existing session-local REPL selection |
| `PythonPandasTool.register_dataframes(self, dataframes, alias_map=None)` | `packages/ai-parrot/src/parrot/tools/pythonpandas.py:692` | clears old frame references and rebinds stable aliases |
| `_clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry` | `packages/ai-parrot-server/src/parrot/handlers/datasets.py:54` | source/frame isolation plus read-only refresh binding |
| `SchedulerManager.register_object_schedules(self, obj: Any, name: str) -> int` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:806` | stable code-job ID; reuses `_schedule_config` from decorator |
| `SchedulerManager.start_headless(..., use_redis=False, coordination=None)` / `stop_headless(wait=True)` | `packages/ai-parrot-server/src/parrot/scheduler/base.py:1317`, `:1359` | host-owned startup/shutdown; adapter does not stop shared scheduler |

### Does NOT Exist (Anti-Hallucination)

- N1–N5: no `DatasetRefreshPolicy`, `DatasetRefreshConfig`, `DatasetRefreshService`, `DatasetRefreshScheduler`, `refresh_snapshot_scope` or `set_refresh_policy`. Search: `rg -n 'DatasetRefresh|refresh_snapshot_scope|set_refresh_policy|refresh_policy' packages/ai-parrot/src/parrot/tools/dataset_manager packages/ai-parrot-server/src/parrot` returned no implementation before this spec.
- N2: existing Redis Parquet helpers provide no generation/lease/fenced publication; `cache_ttl` is not an in-memory freshness guarantee. Read `tool.py:4688` through `:4784`.
- N4: `_clone_entry` deep-copies rows but has no refresh version/binding; `_sync_dataframes_from_dm` copies current active frames, not a subscription to newer versions.
- N5: `InProcessScheduler` exposes cron registration, not a DatasetManager interval integration. The verified server scheduler is reused instead.
- N6: `wiki/tools/dataset-background-refresh.md` does not exist before this feature. Existing `wiki/tools/datasetmanager_design.md` describes an older toolkit design, not periodic refresh.
- No core `parrot/` directory exists at repository root; no source changes belong under `packages/ai-parrot-tools/src/parrot_tools/dataset_manager/` for this feature.

### Edit Sites (Blueprint Anchors)

Occurrences are exact literal line counts in the named file at the base commit above; reverify at task decomposition. M3/M4 share `tool.py` and must coordinate those edits. New tests are owned by the module whose behavior they validate.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | `class _DatasourceBase(BaseModel):` | `config.py:17` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `class DatasetManager(AbstractToolkit):` | `tool.py:693` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `class PandasAgent(IntentRouterMixin, BasicAgent):` | `data.py:492` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/datasets.py` | MODIFY | `def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:` | `datasets.py:54` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` | CREATE | — | — | — |
| `wiki/tools/dataset-background-refresh.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Async I/O through existing source implementations and `redis.asyncio`; CPU work in bounded processes. No blocking sleeps, provider SDK calls, threads for pandas work, or new dependencies.
- Pydantic v2, strict annotations, Google-style docstrings, logging with redacted errors; black at 120 columns and ruff on touched Python files.
- Keep toolkit signatures/backward compatibility; internal/lifecycle helpers must not become generated tools.
- Use task-local context for pinned frames; never capture a request's ContextVars in an application background job.
- V1 is full replacement with exact-schema validation. The feature does not introduce schema migration or infer a new source from an arbitrary DataFrame.

### Known Risks / Gotchas

- QuerySlug permanent filters override runtime conditions, including a possible refresh flag; validate and reject contradictory definitions.
- Current cache helpers swallow persistence errors and discard the DataFrame index; reuse the connection and format, not those semantics, for authoritative snapshots.
- Mutable pandas frames need isolated consumer copies. A namespace or alias update must remove obsolete references as well as install new ones.
- Redis publication is the success boundary. A worker dying after publication but before local adoption must not cause another version increment on read.
- A timeout cannot always stop a database or CPU task instantly; fencing prevents late publication, and shutdown must track cleanup without expanding concurrency indefinitely.
- A configured interval source may be unavailable on one worker during boot; a poll skips locally unregistered targets and reports it without retiring shared configuration.
- Snapshot memory can temporarily include old and candidate frames plus pinned consumer copies; document sizing and enforce bounded concurrent preparation.
- Agent/session isolation already exists; this feature must not repoint shared agents to session managers or share mutable source filters.

### External Dependencies

No new dependency or manifest change is authorized.

| Package | Existing declaration | Use |
|---|---|---|
| Pydantic | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | configuration/status contracts |
| pandas | `packages/ai-parrot/pyproject.toml:180`, `>=2.0.0` | DataFrame validation and copies |
| pyarrow | `packages/ai-parrot/pyproject.toml:190`, `>=25.0` | index/dtype-preserving snapshot payload |
| APScheduler | `packages/ai-parrot-server/pyproject.toml:49`, `==3.11.2` | existing server scheduler machinery |
| redis.asyncio | already used in `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4678` and resolved in `uv.lock`; existing workspace declaration `packages/ai-parrot-advisors/pyproject.toml:32`, `>=5.0.0` | atomic control records and snapshot storage; no new install or dependency ownership refactor |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | exact supported source types and deterministic computed functions only | custom/subject-dependent sources cannot opt in | a separately specified replay/authorization contract is approved |
| M5 | one-second polling through an existing code job | due-time resolution is one second plus queue delay; no persisted scheduler job per dataset | measured catalog size makes scans a bottleneck |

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
    rationale: Session catalogs and REPLs contain mutable copies; version adoption requires a stable authorized operation boundary.
    rejected_alternatives: ["Mutate every session or REPL immediately from the background publisher"]
  - id: existing-scheduler-adapter
    statement: Dataset interval scheduling must use an adapter over the existing SchedulerManager without adding a scheduler framework or importing the server from core refresh code.
    relation: requires
    about: [server, tools]
    targets: ["file:packages/ai-parrot-server/src/parrot/scheduler/base.py"]
    contradicts: []
    supersedes: []
    rationale: The scheduler already provides interval jobs and application lifecycle integration.
    rejected_alternatives: ["One independent scheduler instance per dataset"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:f0321b1b1add21004f051d1f74fbe4aa0753e8b908f4b67d7799f3edc2ce61d3 evaluation_digest=sha256:b78b719bfade97049eade7ae3063f07826ab01a60a6c29fcff8ae51191babc93 rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:b78b719bfade97049eade7ae3063f07826ab01a60a6c29fcff8ae51191babc93",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f0321b1b1add21004f051d1f74fbe4aa0753e8b908f4b67d7799f3edc2ce61d3",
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
- [x] Authoring with unrelated untracked work — explicitly authorized by the user; preserve it outside this spec's commit.
- [ ] Release version assignment — owner: maintainer; non-blocking for design and task decomposition, target remains next feature release.

## 9. Design Research Cross-Check

Status: skipped (input is an accepted inline discussion; no accepted brainstorm/proposal artifact or completed intake exists for the optional independent-research step). No independent design-review pass is claimed.

Lean Review: L1–L10 passed during spec authoring. Every module has one ladder row, every new runtime branch has specified tests, and deferred capabilities are explicit. The two speculation-scan matches describe schema comparison and timeout completion, both required by AC5–AC6. The status remains draft pending user review.

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/tools/dataset-background-refresh.md` — create: configure a supported fixed SQL/slug recipe; attach a binary Redis-backed service; register it with the existing scheduler using aiohttp and headless lifecycle examples; show manual refresh, policy updates and metadata.
- Explain cadence versus Redis TTL, fetch age versus upstream record age, stale/expired responses, QuerySource bypass, schema errors, retained snapshots, bounded memory/concurrency, session/REPL adoption and task-local pinning.
- Document unsupported in-memory/custom/subject-dependent sources and the explicit trusted scope/source-revision contract; never show credential literals in examples.
- **API modules**: `parrot.tools.dataset_manager.refresh`, `parrot.scheduler.dataset_refresh`; update touched DatasetManager method docstrings.

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-1027; task sub-worktrees follow the repository workflow.
- **Module dependency graph**: M2 → M1 (models); M3 → M1/M2 (configuration/service calls); M4 → M1/M2/M3 (status, service adoption and toolkit routing); M5 → M2 (service polling); M6 → M1–M5 (document final contracts). M5 can proceed independently of M3/M4 once M2's contract is available.
- **Shared files**: `refresh.py` between M1/M2; `tool.py` between M3/M4. Serialize edits to those files or split task ownership explicitly.
- **Exclusive resources**: integration tests use an isolated Redis namespace; no production records, extension rebuild, lockfile or migration is required.
- **Cross-feature dependencies**: existing lazy sources, request-scoped dataset/REPL support and SchedulerManager must remain available; their verified implementations are already in the base commit. No unmerged feature is required.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Jesus Lara / Codex | Initial v1 specification from accepted design discussion. |
