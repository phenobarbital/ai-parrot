# TASK-6524: Bind scoped agents and pin direct and streamed operations

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6521, TASK-6522
**Assigned-to**: unassigned

## Context

Scoped bots may already be configured by the registry. Bind snapshots at turn entry after current authorization.

## Scope

**Ladder**: R7 · reuses Scoped build verified: packages/ai-parrot-server/src/parrot/manager/manager.py:1419 and refresh polling verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91. Does NOT Exist `borrow_catalog_snapshots` (query `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"`) · est. 95 LOC (M3 total)

Uses TASK-6521 CatalogSnapshotCache.refresh and TASK-6522 DatasetManager.seed_public_snapshot in data.py. Cover the cases below with offline fakes.

**NOT in scope**: Cross-worker distribution, host migration, new dependencies or edits outside this table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Use one exact compatibility check for metadata and snapshot handoff. |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Register eligible server-resolved query slugs lazily before snapshot adoption. |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Use operation-local state to prevent cross-request REPL leaks. |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Handoff before app configuration covers both factory paths. |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | Compare scoped and direct analysis under overlapping operations. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.bots.data import PandasAgent  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # TASK-6521
import pytest
```

### Existing Signatures to Use

```python
class DataCatalog:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:265
    async def _rows(self, effective_tenants: frozenset[str], now: float) -> tuple[CatalogEntry, ...]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:294
    async def resolve(self, caller: CallerScope) -> CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323
    def invalidate(self) -> None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:380
class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909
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
```

### Does NOT Exist

At base revision before dependencies land:

- `CatalogSnapshotCache` — There is no public catalog publisher with revision fencing. Search `rg -n CatalogSnapshotCache packages/*/src -g "*.py"` returned no matches.
- `seed_public_snapshot` — No session-aware version adoption method exists. Search `rg -n seed_public_snapshot packages/*/src -g "*.py"` returned no matches.
- `borrow_catalog_snapshots` — No explicit scoped-bot handoff exists for catalog versions. Search `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"` returned no matches.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler"
  ]
}
```

## Implementation Notes

Scoped bots may already be configured by the registry. Bind snapshots at turn entry after current authorization. Preserve disabled behavior and the existing catalog authorization boundary. Follow §2 and §8.

## Implementation Blueprint

### Steps (in order)

1. Resolve manager policy before agent defaults, including explicit disable. Bind one startup owner per worker and trusted configuration. Preload once or defer anonymous loading to first eligible async entry. Coalesce fallback due checks without request credentials when no scheduler runs. Zero disables polling. Only the owner drains.
2. Borrow after construction and name validation before configure(app), including preconfigured instances. Check grant and configuration compatibility before sharing neutral metadata. Keep tools, grants and REPLs private and leave unrelated bot types unchanged.
3. Preserve resolve → descriptor sync → PBAC → session scope. Adopt inside that scope before private context rendering. Keep synchronous scope entry free of I/O. Await cold loads at async operation entry and synchronize the private REPL before analysis. Preserve errors on missing views.
4. Use a private direct-call mirror with fresh authorization. Pin one version across ask and stream through completion, cancellation or error. Release in finally so next turn observes refresh or revocation. Never publish forced caller fetches.

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

Anchor at `packages/ai-parrot/src/parrot/datacatalog/catalog.py:294` (occurrences: 1, grep -Fc)

```text
    def share_metadata_from(self, owner: DataCatalog) -> bool:
```

Use the existing store identity, TTL and exact `_grant_key` comparison for both handoffs.
Check policy compatibility before attaching either cache. Reject even a strict subset grant
or a changed tenant pin. Keep per-call resolution and tenant partitioning intact (§2).
Do not introduce a second grant comparison in PandasAgent.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

Anchor at `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3109` (occurrences: 1, grep -Fc)

```text
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:
```

During snapshot-enabled replay of a trusted catalog view, register eligible query slugs
as unloaded entries with the guarded QuerySlugSource. Preserve source tenant, permanent
filters, filterability, protected names and session replacements. Carry provenance from
the resolved view. Neither a configured catalog nor descriptor metadata proves origin.
After PBAC, seed only exact matches. On a miss use normal lazy materialization. Keep
ordinary add_dataset calls, untrusted replay and disabled-policy behavior unchanged.
Never create an empty frame as a substitute for an unloaded entry.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

Anchor at `packages/ai-parrot/src/parrot/bots/data.py:725` (occurrences: 1, grep -Fc)

```text
    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:
```

Place imports at module level and declarations at class scope before the anchored method and its decorators. Use operation-local state to prevent cross-request REPL leaks.

```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy

dataset_cache_policy: DatasetCachePolicy | None = None
def borrow_catalog_snapshots(self, owner: PandasAgent) -> bool:
    """Borrow only a compatible owner. Reject a mismatched grant without broadening the caller view."""
    # FILL IN: Use operation-local state to prevent cross-request REPL leaks.
```

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)

Anchor at `packages/ai-parrot-server/src/parrot/manager/manager.py:1419` (occurrences: 1, grep -Fc)

```text
    async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
```

The line `await bot.configure(self.app)` occurs 3 times. Replace only line 1441 inside the anchored method, immediately before these unchanged lines.

```python
            self._apply_dataplane_guard(bot)
            if user_context.tenant is not None:
```

Handoff before app configuration covers both factory paths.

```python
borrow = getattr(bot, "borrow_catalog_snapshots", None)
if callable(borrow):
    borrow(base)
await bot.configure(self.app)
```

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (MODIFY)

Anchor at `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:90` (occurrences: 1, grep -Fc)

```text
async def test_build_order_clone_override_first(stub_bot_factory):
```

Append module-level tests after the anchored definition. Compare scoped and direct analysis under overlapping operations.

```python
@pytest.mark.asyncio
async def test_owner_lifecycle() -> None:
    """Test owner lifecycle."""
    # FILL IN: arrange and assert the named §4 case below.

@pytest.mark.asyncio
async def test_two_scoped_chats() -> None:
    """Test two scoped chats."""
    # FILL IN: arrange and assert the named §4 case below.

@pytest.mark.asyncio
async def test_stream_refresh_boundary() -> None:
    """Test stream refresh boundary."""
    # FILL IN: arrange and assert the named §4 case below.
```

### FILL IN checklist

- [ ] Apply the same exact compatibility gate to metadata and snapshots.
- [ ] Preserve lazy source identity through trusted catalog replay and PBAC.
- [ ] Use operation-local state to prevent cross-request REPL leaks.
- [ ] Handoff before app configuration covers both factory paths.
- [ ] Compare scoped and direct analysis under overlapping operations.
- [ ] Complete all marked decisions and validation cases. Leave no placeholders.

## Acceptance Criteria

- [ ] Resolve manager policy before agent defaults, including explicit disable. Bind one startup owner per worker and trusted configuration. Preload once or defer anonymous loading to first eligible async entry. Coalesce fallback due checks without request credentials when no scheduler runs. Zero disables polling. Only the owner drains.
- [ ] Borrow after construction and name validation before configure(app), including preconfigured instances. Check grant and configuration compatibility before sharing neutral metadata. Keep tools, grants and REPLs private and leave unrelated bot types unchanged.
- [ ] Preserve resolve → descriptor sync → PBAC → session scope. Adopt inside that scope before private context rendering. Keep synchronous scope entry free of I/O. Await cold loads at async operation entry and synchronize the private REPL before analysis. Preserve errors on missing views.
- [ ] Use a private direct-call mirror with fresh authorization. Pin one version across ask and stream through completion, cancellation or error. Release in finally so next turn observes refresh or revocation. Never publish forced caller fetches.
- [ ] Reject mismatched grants for both caches. Within one compatible grant, enforce each caller's permissions independently.
- [ ] A warm eligible replay performs no query fetch. A miss fetches on first use with all source restrictions intact. Ordinary slug registration retains its fetched data.
- [ ] All cases below pass offline and changes stay within the declared files.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

## Test Specification

- `test_owner_lifecycle` — Cold start, borrower cleanup, zero interval, concurrent due checks, repeated configuration, disabled policy and final drain.
- `test_snapshot_grant_mismatch` — Reject narrower, broader, disjoint and differently tenant-pinned grants, including a pinned borrower with an unrestricted owner. Assert isolation of both caches.
- `test_catalog_slug_replay` — Exercise trusted replay, PBAC and turn entry without manually seeding. Count warm hits and cold fetches. Check disabled policy, spoofed metadata and direct eager registration with conditions.
- `test_two_scoped_chats` — Create two scoped agents with the same grant and disjoint caller permissions enforced by PBAC and two synthetic public queries. Resolve each caller twice, verify PBAC denial, one load per source, matching authorized output and no borrower jobs.
- `test_stream_refresh_boundary` — Pause a stream, publish a version, then start a direct ask. Assert stable stream values and an updated direct REPL. Revoke before the next turn.

Use a recording store, synthetic sales and visits, two tenants, fake time and barriers. Compare with uncached aggregates. Count source fetches and metadata reads separately. Race twenty sessions and assert one fetch per approved source per generation and zero redundant warm fetches. Cover already-configured clones and land before FEAT-1037 M4.

## Agent Instructions

Read the spec and project conventions, check dependencies in `sdd/tasks/index/shared-catalog-dataset-snapshots.json` and reverify anchors before editing. Follow $sdd-start, run scoped validation and commit only declared targets. Use parrot sdd task finalize with completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6524
- Feature: shared-catalog-dataset-snapshots
- Implementation SHA: 5afc5acd7000a0594bfd3ffaae7881061aa310fb
- Closed at (UTC): 2026-12-16T17:35:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:150cda84cb23 — server session handler uses add_query so snapshots never adopt; issue:ec740f4f381f scope gap resolved by task amendment 140c3ac0d1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 (after 2 kimi-k3 attempts blocked on scope) · Duration: ~15m · Tokens: n/a |
