---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [datasets, data-catalog, sessions, refresh, authorization]
docs:
  policy: required
  pages: [wiki/tools/data-catalog.md]
  api_modules: [parrot.datacatalog.catalog, parrot.tools.dataset_manager.tool, parrot.bots.data]
---

# Feature Specification: Shared Catalog Dataset Snapshots

**Feature ID**: FEAT-1034
**Date**: 2026-12-16
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next feature release

## 1. Motivation & Business Requirements

### Problem Statement

Fresh scoped agents can repeat the same public queries for every chat. In a local Verizon replay, loading sales and visits accounted for 36–42 seconds of a 44–48 second configuration. The prototype loaded the pair once, then seeded each of two authorized session managers in about 1–6 ms. Resolving each session view still took about 4.6 seconds. These timings describe separate phases and exclude gateway latency.

### Goals

- G1. Reuse public query results and caller-neutral catalog metadata across scoped bots, with a declarative policy on PandasAgent and DatasetManager.
- G2. Preserve per-turn grants, tenant filters, clearance and private edits. Make refresh, failure and revocation deterministic for regular, streamed and direct calls.

### Non-Goals (explicitly out of scope)

Cross-worker data distribution and caching private query results are outside this release.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0cbc8bfbc0359d23a742645a411dcfdd42fe018bdc87cfda6f548e3d3006bbe4 evaluation_digest=sha256:13e667843533d50491d60b9fcac293556316b795d243944dc5edf2536867d627 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

The startup agent owns one cache per application worker and trusted catalog configuration. A scoped build borrows the cache right after construction, before `BotManager` calls `configure(app)`. A borrow on an instance that its registry factory already configured is equally valid, because a borrower reads the cache only at turn entry. Direct calls and session calls continue to own their individual managers and REPLs. A worker restart creates a cold cache.

1. With an enabled policy, resolve an explicit anonymous view using a clean caller context. Materialize only allowlisted public `query_slug` entries via the existing catalog replay path in a private staging manager. Require a trusted stable source revision and a principal-independent, fixed row and column contract. Bypass unknown or dynamic sources. Never cast away a guard.
2. Share only neutral metadata between compatible catalog configurations. Partition by store identity, grant fingerprint, TTL and effective tenant set. Keep the existing per-call clearance and tenant-shadowing logic. An explicit invalidation fences active loads and expires dependent versions. A concurrent cold read joins one load per key. A cancelled waiter leaves other waiters running.
3. Build a complete immutable mapping from names to versioned frames off the live manager. Atomically swap the mapping after checking the generation. Keep a last good copy on a transient fetch failure only under the same verified public descriptor and within the stale bound. Drop changed or withdrawn entries. On authorization or resolution failure skip adoption and preserve the existing failure path. Never treat a missing view as a public view.
4. For every turn resolve the individual view, synchronize descriptors, apply PBAC, then match the remaining lazy entries. Require an authenticated server-created catalog binding and exact descriptor identity. Never trust a client-supplied name or metadata. Skip governed, masked, subject-specific, user-added and refresh-bound entries. Preserve a replacement owned by the session. Evict a previously seeded frame when no longer eligible. Pin the version across the entire ask or stream, including its REPL. The next operation can see a refresh.
5. Preload once on owner configuration. When preload is off, the first eligible request triggers an owner load without using its caller credentials. Use the existing application scheduler adapter to invoke `run_due` on each worker. A host without a scheduler checks due time on entry and starts at most one owner refresh. A zero interval disables polling. Draining the owner cancels pending work and releases references. Closing a borrower cannot terminate refresh.

### Component Diagram

```text
startup owner -> anonymous catalog -> staged replay -> public versions
caller -> resolve -> sync descriptors -> PBAC -> matched version -> private manager -> REPL
                                                   miss -> existing lazy fetch
```

### Integration Points

| Existing component | Integration | Invariant |
| --- | --- | --- |
| DataCatalog | Resolve and invalidate neutral metadata | Per-caller clearance runs for every view. |
| DatasetManager | Adopt before rendering the private frame context | No new names enter the caller view. |
| PandasAgent | Bind the authorized session at request entry | Independent REPL and direct-call views. |
| BotManager | Borrow the owner cache before configure | Clones keep their own tools and grants. |
| AgentTalk | Use the current post-filter binding order | PBAC runs before adoption. |
| DatasetRefreshScheduler | Poll an application-owned service | One scheduler job per cache, never per chat. |

### Data Models

`DatasetCachePolicy` is a frozen Pydantic v2 model with extra fields forbidden. `enabled=False`, `scope="application"`, `preload=True`, `refresh_interval=3600`, `retry_interval=300`, `copy_on_write=True`, `stale_if_error=True`, `max_stale_seconds=3600`. Intervals are integer seconds. Refresh and stale bounds are nonnegative, retry is positive. Stale age starts at the due time. Use a trusted mapping `source_revisions: dict[str, str]` with nonempty revisions keyed by catalog entry ID. Omitted entries pass through.

Use a canonical fingerprint over application namespace, grant, entry ID, exposed name, catalog and source tenants, slug, revision, effective permanent filters, column restrictions and computation policy. Unrepresentable keys bypass sharing. Each published result carries a generation, load timestamp, frame and independent column metadata. Scope seed provenance to an entry and exact frame using weak references. Keep at most one current version per key plus in-flight pins. Bound neutral metadata to 128 keys per owner with LRU eviction and the existing TTL.

### New Public Interfaces

Set `PandasAgent.dataset_cache_policy` or assign `DatasetManager.dataset_cache_policy` before configuration. An explicit manager setting wins. Absent or disabled policy preserves existing behavior. For example, `DatasetCachePolicy(enabled=True, source_revisions={"visits": "v1"})` opts in the trusted visits entry. Host operators change the revision when the underlying query changes. The Verizon agent lives in its host application, outside this repository. Its migration (removing the custom reload loop, local seeding and cache-specific clone logic once equivalence is proven) is a host follow-up after this feature merges and is not gated by §5.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
| --- | --- | --- | --- | --- | --- |
| M1 Public versions and neutral metadata | R7 | DataCatalog.resolve verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323 and DatasetRefreshService._validate_source verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:891. Does NOT Exist `CatalogSnapshotCache` (query `rg -n CatalogSnapshotCache packages/*/src -g "*.py"`) | G1, AC1–3 | Policy, version owner and metadata sharing | 195 |
| M2 Private snapshot adoption | R7 | DatasetManager.bind_catalog_source verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892. Does NOT Exist `seed_public_snapshot` (query `rg -n seed_public_snapshot packages/*/src -g "*.py"`) | G2, AC2–4 | Manager policy and seed provenance | 100 |
| M3 Agent lifecycle and polling | R7 | Scoped build verified: packages/ai-parrot-server/src/parrot/manager/manager.py:1419 and refresh polling verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91. Does NOT Exist `borrow_catalog_snapshots` (query `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"`) | G1–2, AC1, AC4–5 | Owner binding, operation pins and scheduler integration | 95 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 0 · est. new LOC 390

The existing refresh service refuses catalog-confined sources and managers with data catalogs. Retain that isolation. pandas isolates compatible arrays, and asyncio can coordinate tasks. Neither defines an authorized snapshot identity or handles changes to a caller view. A single cache flag cannot enforce those transitions.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
| --- | --- | --- | --- |
| M1 | no | Frozen policy, keyed in-flight loads and generation checks | Authorization and invalidation must be reviewed together. |
| M2 | no | Caller-owned lazy entries, version and object identity checks | The eligibility gate is an authorization boundary. |
| M3 | yes | Borrow before configuration. Bind inside the existing manager scope. | — |

### Module 1: Public versions and neutral metadata

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py`, `packages/ai-parrot/src/parrot/datacatalog/catalog.py`, `packages/ai-parrot/tests/datacatalog/test_catalog.py`
- **Responsibility**: Build public versions, coalesce concurrent loads and bound metadata lifetime. Keep FEAT-1027 source exclusions intact.
- **Depends on**: Existing components only
- **Interface Skeleton**

```python
class DatasetCachePolicy(BaseModel):
    """Validate the trusted §2 policy. Reject extra fields and invalid intervals at configuration."""
    enabled: bool = False
    scope: Literal["application"] = "application"
    preload: bool = True
    refresh_interval: int = 3600
    retry_interval: int = 300
    copy_on_write: bool = True
    stale_if_error: bool = True
    max_stale_seconds: int = 3600
    source_revisions: dict[str, str] = Field(default_factory=dict)

class CatalogSnapshotCache:
    """Own public data within one application worker. # shortcut: process-local, revisit for cross-worker sharing."""
    def __init__(self, policy: DatasetCachePolicy) -> None:
        """Start empty. Bind one trusted owner on the first refresh and reject mismatched publishers."""
    async def refresh(self, manager: DatasetManager) -> frozenset[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
        """Publish verified public entries only. Retain eligible stale rows on fetch failure and fence revocations."""
    async def run_due(self) -> None:
        """Coalesce due loads. Report failures without exposing descriptors or caller data."""
    async def close(self) -> None:
        """Cancel owned jobs, drain pending publication and invalidate remaining generations."""

# DataCatalog — verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
def share_metadata_from(self, owner: DataCatalog) -> bool:
    """Borrow compatible neutral caches only. On mismatch keep isolated caches and resolve normally."""
```

### Module 2: Private snapshot adoption

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
- **Responsibility**: Match only registered eligible rows and isolate edits. Reuse the lazy path on a miss.
- **Depends on**: M1
- **Interface Skeleton**

```python
# DatasetManager — verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
dataset_cache_policy: DatasetCachePolicy | None = None
def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> tuple[str, ...]:
    """Adopt only exact authorized bindings, drop obsolete seeds and preserve local replacements. Fail closed."""
```

### Module 3: Agent lifecycle and polling

- **Path**: `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-server/src/parrot/manager/manager.py`, `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py`, `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`, `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py`
- **Responsibility**: Connect startup, clone, cleanup, scheduler, direct ask and stream boundaries. Keep server dependencies outside core.
- **Depends on**: M1,M2
- **Interface Skeleton**

```python
# PandasAgent — verified: packages/ai-parrot/src/parrot/bots/data.py:520
dataset_cache_policy: DatasetCachePolicy | None = None
def borrow_catalog_snapshots(self, owner: PandasAgent) -> bool:
    """Borrow only a compatible owner. Reject a mismatched grant without broadening the caller view."""

# DatasetRefreshScheduler — verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:12
def __init__(self, service: DatasetRefreshService | CatalogSnapshotCache, scheduler: SchedulerManager, *, name: str) -> None:
    """Use the existing poll and close contract. Preserve duplicate-job checks and drain on shutdown."""
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
| --- | --- | --- |
| `test_coalesced_refresh` | M1 | Race 20 loads. One query per eligible entry, even with one waiter cancelled. Fence a late obsolete completion. |
| `test_metadata_partition` | M1 | Vary grant, store, caller clearance and tenant. Invalidate during a read. Confirm bounded TTL, eviction and independent decisions. |
| `test_policy_and_stale_limits` | M1 | Reject invalid policy, expire stale data, remove changed filters on fetch error and retry after partial success. |
| `test_session_provenance` | M2 | Cover alias spoofing, new source revision, different columns, filter or tenant, protected entries, local replacements and revocation. |
| `test_copy_isolation` | M2 | Edit cells and column metadata, exercise unsafe mutable objects and disabled copy-on-write. Verify sibling and owner isolation. |
| `test_owner_lifecycle` | M3 | Cold start, borrower cleanup, zero interval, concurrent due checks, repeated configuration, disabled policy and final drain. |

### Integration Tests

| Test | Description |
| --- | --- |
| `test_two_scoped_chats` | Create two scoped agents with disjoint permissions and two synthetic public queries. Resolve each caller twice, verify PBAC denial, one load per source, matching authorized output and no borrower jobs. |
| `test_stream_refresh_boundary` | Pause a stream, publish a version, then start a direct ask. Assert stable stream values and an updated direct REPL. Revoke before the next turn. |

### Validation Contract

tests:
- packages/ai-parrot/tests/datacatalog/test_catalog.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
- packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
markers: none

### Test Data / Fixtures

Use a recording catalog store, synthetic sales and visits, two tenants, a fake clock and coordinated fetch barriers. Count reads and refreshes independently. Compare computed aggregates to an uncached control. No production rows or network access.

## 5. Acceptance Criteria

- [ ] AC1. Twenty simultaneous sessions load each approved query once per worker per generation. A warm turn performs zero redundant source fetches.
- [ ] AC2. Caller-specific resolution and PBAC run on every turn. Untrusted sources and any identity mismatch never inherit frames. Neutral metadata hits avoid repeated store reads within TTL.
- [ ] AC3. A stale eligible result expires at the declared limit. Revocation or invalidation blocks new adoption and late publication.
- [ ] AC4. A stream pins one version, private edits stay isolated and the next eligible turn adopts refreshed rows. Existing direct analysis still works.
- [ ] AC5. Only the owner schedules and drains refresh. Scoped cleanup leaves the owner usable.
- [ ] AC6. The §4 contract passes offline, including existing behavior with the feature disabled. Edit scope stays within §3 and §6. The §10 page passes `parrot sdd techwiki check`.

## 6. Codebase Contract

### Verified Imports

```python
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
from parrot.datacatalog.caller import CallerScope  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:27
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
from parrot.bots.data import PandasAgent  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
from parrot.tools.dataset_manager.refresh import DatasetRefreshService  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:12
```

### Existing Class Signatures

These declarations describe the base revision. Each block groups signatures by file. §3 identifies the proposed additions.

```python
class DataCatalog:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:265
    async def _rows(self, effective_tenants: frozenset[str], now: float) -> tuple[CatalogEntry, ...]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:294
    async def resolve(self, caller: CallerScope) -> CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323
    def invalidate(self) -> None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:380
class CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:387
    def datasources(self) -> list[BaseModel]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:509

class CallerScope:  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:27
    def anonymous_caller(cls, tenants: Iterable[str] = ()) -> CallerScope:  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:114

class DatasetEntry:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:251
    def evict(self) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:560
class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909

class QuerySlugSource(DataSource):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
    def cache_key(self) -> str:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:143
    async def fetch(self, **params) -> pd.DataFrame:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216

class DatasetRefreshService:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
    def _validate_source(manager: DatasetManager, entry: DatasetEntry, config: DatasetRefreshConfig) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:891
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:1057

class PandasAgent(IntentRouterMixin, BasicAgent):  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:725
    def _sync_dataframes_from_dm(self) -> None:  # verified: packages/ai-parrot/src/parrot/bots/data.py:818
    def _start_refresh_operation(self) -> Optional[_AgentRefreshOperation]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1004
    async def configure(self, app: web.Application = None, queries: Union[List[str], dict] = None) -> None:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1384

class BotManager:  # verified: packages/ai-parrot-server/src/parrot/manager/manager.py:263
    async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:  # verified: packages/ai-parrot-server/src/parrot/manager/manager.py:1419

class AgentTalk(SafeUploadMixin, BaseView):  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:384
    async def _bind_session_datasets(self, agent: AbstractBot, request_session: Any, dataset_context: Optional[str], turn_scope: contextlib.ExitStack, *, evict_tables: bool = True) -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:1582

class UserObjectsHandler:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:45
    async def _configure_catalog_dataset_manager(self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: Optional[str], catalog: DataCatalog, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None) -> DatasetManager:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698
    async def _sync_catalog_datasources(self, dataset_manager: DatasetManager, descriptors: Sequence[Any], context: str ) -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:743

class DatasetRefreshScheduler:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:12
    def install(self, app: web.Application) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:31
    async def refresh_due(self) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91
    async def stop(self) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:102
```

`packages/ai-parrot/src/parrot/datacatalog/catalog.py:260` holds the existing per-instance row and slug caches. `packages/ai-parrot/src/parrot/datacatalog/catalog.py:545` stamps catalog identity, tenant and filter metadata. `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:143` alone cannot establish entitlement. `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:337` and `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:350` identify governed and refresh-bound entries. `packages/ai-parrot-server/src/parrot/handlers/agent.py:1616` is the post-resolution filtering boundary. Existing `DATA_CATALOG_TTL` defaults to 30 seconds (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:251`).

### Integration Points

| New component | Connects to | Via | Verified at |
| --- | --- | --- | --- |
| M1 | DataCatalog | Resolve and invalidate neutral metadata | `packages/ai-parrot/src/parrot/datacatalog/catalog.py:323` |
| M2 | DatasetManager | Adopt before rendering the private frame context | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871` |
| M3 | PandasAgent | Bind the authorized session at request entry | `packages/ai-parrot/src/parrot/bots/data.py:725` |
| M3 | BotManager | Borrow the owner cache before configure | `packages/ai-parrot-server/src/parrot/manager/manager.py:1419` |
| M3 | AgentTalk | Use the current post-filter binding order | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1582` |
| M3 | DatasetRefreshScheduler | Poll an application-owned service | `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91` |

### Does NOT Exist (Anti-Hallucination)

- `CatalogSnapshotCache` — There is no public catalog publisher with revision fencing. Search `rg -n CatalogSnapshotCache packages/*/src -g "*.py"` returned no matches.
- `seed_public_snapshot` — No session-aware version adoption method exists. Search `rg -n seed_public_snapshot packages/*/src -g "*.py"` returned no matches.
- `borrow_catalog_snapshots` — No explicit scoped-bot handoff exists for catalog versions. Search `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"` returned no matches.

### Edit Sites (Blueprint Anchors)

Verified against: `0fad04d490570e1659d2b788ceb4d284d1ce1c0e`. Counts use fixed-string grep. Recheck before task generation. The documentation row belongs to §10.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
| --- | --- | --- | --- | --- |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | `    async def resolve(self, caller: CallerScope) -> CatalogView:` | `packages/ai-parrot/src/parrot/datacatalog/catalog.py:323` | 1 |
| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | `async def test_view_grant_tenant_clearance_intersection() -> None:` | `packages/ai-parrot/tests/datacatalog/test_catalog.py:83` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    async def load_catalog(self, caller: CallerScope \| None = None) -> list[str]:` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871` | 1 |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | `async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:` | `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:148` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:` | `packages/ai-parrot/src/parrot/bots/data.py:725` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `    async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot \| None:` | `packages/ai-parrot-server/src/parrot/manager/manager.py:1419` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | MODIFY | `    async def refresh_due(self) -> None:` | `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91` | 1 |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | `async def test_build_order_clone_override_first(stub_bot_factory):` | `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:90` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | `class TestRefreshSessionCatalogs:` | `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:123` | 1 |
| `wiki/tools/data-catalog.md` | MODIFY | `title: Data Catalog` | `wiki/tools/data-catalog.md:2` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Use a private staging manager and one atomic publication. Invalidate on a changed revision even if the name is unchanged. For standalone access use a private mirror and synchronize the REPL before analysis. Respect explicit force-refresh without publishing caller data.

### Known Risks / Gotchas

pandas 2 can run without copy-on-write. Require verified isolation or use an independent copy. Even a deep DataFrame copy can alias nested mutable cells, so reject those frames unless fully isolated. Avoid capturing request context or credentials in owner jobs.

### External Dependencies

No new dependency. Use the existing pandas requirement at `packages/ai-parrot/pyproject.toml:180` and Pydantic at `packages/ai-parrot/pyproject.toml:54`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
| --- | --- | --- | --- |
| M1 | Worker-local snapshots | One preload per worker | A measured cross-worker need justifies a separate distribution design |

## Decisions

```yaml
schema_version: 1
document_id: shared-catalog-dataset-snapshots
entries:
  - id: authorize-before-adoption
    statement: An application-owned public snapshot can seed a private session after the current caller passes all checks.
    relation: constrains
    about: [tools, bots, auth, server]
    targets: ["file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py"]
    contradicts: []
    supersedes: []
    rationale: Session permissions and source revisions can change independently of refresh time.
    rejected_alternatives: ["Share a mutable manager or an authorized view between users"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:0cbc8bfbc0359d23a742645a411dcfdd42fe018bdc87cfda6f548e3d3006bbe4 evaluation_digest=sha256:13e667843533d50491d60b9fcac293556316b795d243944dc5edf2536867d627 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: authorization, data-catalog, datasets, refresh, sessions
- Targets resolved: 1/1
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
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "authorization",
      "data-catalog",
      "datasets",
      "refresh",
      "sessions"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:13e667843533d50491d60b9fcac293556316b795d243944dc5edf2536867d627",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0cbc8bfbc0359d23a742645a411dcfdd42fe018bdc87cfda6f548e3d3006bbe4",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:8fbe641709a97168495ca75f696ed7c523183fa559048098b7f201eb676c0039",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How should authorized frames be reused? Each caller retains a private manager and adopts only eligible public data.
- [x] Where does a scoped build borrow the cache when its registry factory already configured the instance? `BotMetadata.get_instance(fresh=True)` runs `configure()` for an `at_startup=False` agent (`packages/ai-parrot/src/parrot/registry/registry.py:221`) before `_build_scoped_bot` receives it. Resolved: borrow in `_build_scoped_bot` between construction (`packages/ai-parrot-server/src/parrot/manager/manager.py:1432`) and `configure(self.app)` (`packages/ai-parrot-server/src/parrot/manager/manager.py:1441`). `borrow_catalog_snapshots` accepts a configured instance, since adoption happens per turn. `registry.py` stays out of the edit scope.
- [x] Which caller does the owner use to build public versions? Resolved: `CallerScope.anonymous_caller`, with the pinned tenant of the catalog grant as its only membership when the grant sets one, and no membership otherwise. It never takes a tenant from a request. An anonymous caller resolves at `PUBLIC` clearance (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:313`), so only entries classified public are shared. A tenant row under a grant without a pinned tenant is absent from the owner view (`packages/ai-parrot/src/parrot/datacatalog/caller.py:64`), which makes it a miss served by the existing lazy fetch.
- [x] Who wires the polling job? No module in this repository instantiates `DatasetRefreshScheduler`. The host application does. Resolved: the host passes the cache to the same adapter, which needs only `run_due()` (`packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:93`) and `close()` (`packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:113`). A host that wires nothing gets the due check on entry described in §2.
- [x] Is the Verizon migration part of this feature? Resolved: no. That agent is outside this repository, so the migration is a host follow-up and no acceptance criterion depends on it.
- [x] Which feature lands first on the shared scoped-lifecycle tests? Resolved: FEAT-1034. FEAT-1037 already requires FEAT-1034 merged before its M4 integration and rebases its edits to `test_scoped_bot_lifecycle.py`.

## 9. Design Research Cross-Check

Status: skipped (direct feature notes from the accepted discussion, with no accepted exploration file or completed intake record for the independent review).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
| --- | --- | --- | --- | --- |

## 10. Documentation

- **Policy**: required
- **Pages**: `wiki/tools/data-catalog.md` — update. Describe owner setup, revision rotation, stale bounds, per-turn checks, scheduler wiring and removal of custom agent seeding.
- **API modules**: `parrot.datacatalog.catalog`, `parrot.tools.dataset_manager.tool`, `parrot.bots.data`

## Worktree Strategy

- **Isolation**: per-spec. One feature worktree with a sub-worktree per task.
- **Module graph**: M2 → M1 for the cache type. M3 → M1 for ownership and M3 → M2 for adoption. Independent modules can run concurrently.
- **Shared files**: None between modules. Coordinate the integration edits to the scoped lifecycle tests with FEAT-1037.
- **Exclusive resources**: none. Tests use local fakes.
- **Cross-feature dependencies**: No prerequisite. FEAT-1037 can observe adoption independently.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-16 | Jesus Lara / Codex | Initial draft from the Verizon performance investigation. |
| 0.2 | 2026-12-16 | Jesus Lara / Claude | Resolved the open questions in §8 (borrow point, owner caller, polling wiring, Verizon scope, ordering with FEAT-1037). Status set to approved. |
