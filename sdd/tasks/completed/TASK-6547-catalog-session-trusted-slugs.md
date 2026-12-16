# TASK-6547: Register server-resolved catalog query slugs for snapshot adoption

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6522, TASK-6524
**Assigned-to**: agent:sdd-fix:b17ac4d9
**Discovered-from**: `issue:150cda84cb23`

## Context

The TASK-6524 review filed `issue:150cda84cb23`: `UserObjectsHandler._register_context_datasources` registers catalog
query slugs with `DatasetManager.add_query`, which creates **protected** entries, and
`DatasetManager.seed_public_snapshot` never adopts a protected entry. Session managers built by the server handler
(AgentTalk chats, dataset endpoints) therefore never adopt a public snapshot; only `DatasetManager.load_catalog`
(direct calls) registers trusted slugs lazily and unprotected. `PandasAgent._adopt_catalog_snapshots` already copies
the agent's effective policy onto the bound session manager before seeding, so the registration is the only gap.

## Scope

- In `_configure_catalog_dataset_manager`, derive the trusted `{exposed_name: entry_id}` mapping from the resolved
  `CatalogView.entries` (query_slug entries with an entry id), exactly as `load_catalog` does — only when the agent's
  effective `DatasetCachePolicy` is enabled (the agent manager's explicit policy first, then the agent default; the
  rule of `PandasAgent._effective_cache_policy`).
- Thread it through `_sync_catalog_datasources(..., trusted_slugs=)` into `_register_context_datasources(..., trusted_slugs=)`.
- A query_slug descriptor whose name and `catalog_entry_id` both match the mapping registers through
  `DatasetManager._replay_datasources([descriptor], trusted_slugs=...)` (lazy, unprotected, still
  `catalog_confined` via `bind_catalog_source`). Every other descriptor keeps today's path (protected `add_query`).

**NOT in scope**: the sessionless `ask_stream` mirror mentioned at the end of the issue (tracked by
`issue:cd697c4c8cb5` item (b)); context-profile catalogs (`_configure_context_dataset_manager`); changes to
`tool.py`, `catalog_snapshots.py` or `bots/data.py`; persisting other session catalog state (`issue:e72b1873939a`).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | Trusted lazy registration of resolved catalog query slugs under an enabled snapshot policy. |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | Handler-level adoption test and protected fallback test. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:29, packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:100
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:264
from parrot.datacatalog.models import CatalogEntry, Confidentiality  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:73, packages/ai-parrot/src/parrot/datacatalog/models.py:13
from parrot.datacatalog.store import InMemoryCatalogStore  # verified: packages/ai-parrot/src/parrot/datacatalog/store.py:55
from parrot.handlers.user_objects import UserObjectsHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:45
```

### Existing Signatures to Use

```python
class DatasetManager:
    def add_query(self, name, query_slug, description=None, metadata=None, is_active=True, permanent_filter=None, ...) -> str:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2197 (creates protected=True)
    def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3031
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3088 (the trusted mapping to mirror)
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3118
    def _register_lazy_catalog_slug(self, ds: Any) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3150
    async def _replay_datasources(self, datasources: Sequence[Any], *, trusted_slugs: Optional[Mapping[str, str]] = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3191
class PandasAgent:
    def _effective_cache_policy(self) -> Optional[DatasetCachePolicy]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:737
    async def _adopt_catalog_snapshots(self, manager: DatasetManager) -> None:  # verified: packages/ai-parrot/src/parrot/bots/data.py:877
class UserObjectsHandler:
    async def _configure_catalog_dataset_manager(self, request_session, agent, agent_name, context, catalog, *, request=None, scope=None, permission_context=None) -> DatasetManager:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698
    async def _sync_catalog_datasources(self, dataset_manager, descriptors, context) -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:743
    async def _register_context_datasources(self, dataset_manager, profile, context, failed=None) -> List[str]:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:806
```

### Does NOT Exist

- A public `DatasetManager` method that registers trusted catalog query slugs: only the private
  `_replay_datasources(trusted_slugs=)` and `_register_lazy_catalog_slug` exist (`grep -n "trusted_slugs" packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`).
- A `dataset_cache_policy` set on the session manager by `new_session_dataset_manager`: the policy arrives at adoption
  time from `PandasAgent._adopt_catalog_snapshots`, so the handler must read the agent's policy, not the session's.

## Complexity Contract

One helper plus a keyword argument on two private methods; no new module, class or dependency (~40 LOC + tests).

## Implementation Notes

- Provenance comes from the resolved view (`view.entries`), never from descriptor metadata; a descriptor whose
  `catalog_entry_id` does not equal the mapping value for its name keeps the protected path.
- A failed trusted registration (`_replay_datasources` returns `[]`) is collected in `failed` like any other
  descriptor so `_sync_catalog_datasources` retries it.

## Acceptance Criteria

- [ ] With an enabled policy, `configure_dataset_manager` on a catalog agent registers the view's query slugs as lazy,
      unprotected, `catalog_confined` entries, and `seed_public_snapshot` adopts the published frames with zero source fetches.
- [ ] Without an enabled policy (none, or explicitly disabled on the agent manager), registration is unchanged: protected entries.
- [ ] A descriptor whose `catalog_entry_id` does not match the trusted mapping stays protected.
- [ ] The feature's test contract and the existing catalog handler tests stay green.

## Validation Commands

```bash
source .venv/bin/activate
PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest -q \
  packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py \
  packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py \
  packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py \
  packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
```

## Test Specification

| Test | Description |
|---|---|
| `test_catalog_session_slugs_adopt_public_snapshots` | Enabled policy: handler-built session holds lazy unprotected confined slugs; adoption serves the published frames with no fetch. |
| `test_catalog_session_slugs_stay_protected_without_trust` | No or disabled policy keeps protected entries that never adopt. |
| `test_catalog_session_slugs_ignore_mismatched_entry_ids` | A descriptor whose `catalog_entry_id` differs from the trusted mapping stays protected. |

## Agent Instructions

Implement in a tree at the FEAT-1034 tip; touch only the two files above; land by fast-forward onto
`feat-FEAT-1034-shared-catalog-dataset-snapshots`.

## Completion Note

**Completed by**: agent:sdd-fix:b17ac4d9 (/sdd-fix, folded into FEAT-1034 at the user's request) · **Date**: 2026-12-16 ·
**Implementation commit**: `e33d379cf6` · **Resolves**: `issue:150cda84cb23`

- `UserObjectsHandler._trusted_catalog_slugs` builds `{exposed_name: entry_id}` from `view.entries` (query_slug
  entries with an id) only when the agent manager's explicit `DatasetCachePolicy` (else the agent default) is enabled.
- `_configure_catalog_dataset_manager` → `_sync_catalog_datasources(trusted_slugs=)` → `_register_context_datasources(trusted_slugs=)`:
  a query slug whose name and `catalog_entry_id` match registers through `DatasetManager._replay_datasources([d], trusted_slugs=)`
  (lazy, unprotected, `catalog_confined` via `bind_catalog_source`); everything else keeps protected `add_query`. A failed
  trusted registration goes to `failed` and is retried like any other descriptor.
- Tests (`test_dataset_refresh_sessions.py::TestCatalogSessionSnapshotAdoption`): 4 cases pass. The adoption test sets
  `session.dataset_cache_policy` itself, standing in for `PandasAgent._adopt_catalog_snapshots`.
- Mutation check: with the pre-fix handler swapped in, the adoption test fails at `assert not entry.protected` (the mismatch
  test fails because the keyword did not exist).
- Validation Commands + feature test contract: 161 passed, 1 failed. The failure,
  `test_datacatalog_handler.py::test_session_catalog_from_data_catalog` (`DataCatalog._row_cache` no longer exists after
  TASK-6521), fails identically with the pre-fix handler; it is outside this task and the feature's test contract and is
  filed as `issue:786ad002860e`.
- Lint: `parrot sdd lint check` clean; `parrot sdd lint apply` changed nothing.
- Not done here (out of scope): the sessionless `ask_stream` mirror noted at the end of the issue is item (b) of
  `issue:cd697c4c8cb5`.
