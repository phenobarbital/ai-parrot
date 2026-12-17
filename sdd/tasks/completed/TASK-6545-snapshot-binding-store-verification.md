# TASK-6545: Verify snapshot bindings through the async catalog store

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: critical
**Estimated effort**: S
**Depends-on**: TASK-6522, TASK-6524
**Assigned-to**: agent:sdd-fix:d4c9b8c5
**Discovered-from**: `issue:1a46f0bd35c4`
**Discovered-from**: `issue:78d7594a767e`

## Context

Review follow-up (`review:FEAT-1034`, `review:TASK-6522`). `DatasetManager._stored_catalog_entry` reads
`catalog.store._entries`, which only `InMemoryCatalogStore` has. With `PgCatalogStore` (production) every binding
fingerprint is `None`, `seed_public_snapshot` adopts nothing and AC1 (one load per worker) is never met. The tests
used only the in-memory store, so they passed.

## Scope

Read the stored row of every adoptable binding through the async `CatalogStore.get` protocol before the adoption
pass, so adoption works with every store. `seed_public_snapshot` becomes `async` and
`PandasAgent._adopt_catalog_snapshots` awaits it. A failed read fails closed. Add a Postgres-shaped store test (async
keyed reads only, no in-memory row mapping).

**NOT in scope**: cache re-resolution, retry backoff and stale limits (TASK-6546); adoption cost and batching
(issue:cd697c4c8cb5).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Split the binding pre-checks into `_snapshot_binding_candidate`, read stored rows with `_load_stored_catalog_rows` (`store.get`), make `seed_public_snapshot` async, remove `_stored_catalog_entry`. |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Await `seed_public_snapshot` in `_adopt_catalog_snapshots`. |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | Await adoption calls; add `test_session_provenance_keyed_only_store`. |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | Await adoption calls. |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | Await `seed_public_snapshot` in the TASK-6547 catalog-session adoption tests (landed on the branch after this task was filed). |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.tool import DatasetEntry, DatasetManager  # verified: tool.py
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # verified
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:264
from parrot.datacatalog.store import InMemoryCatalogStore  # verified: packages/ai-parrot/src/parrot/datacatalog/store.py:55
```

### Existing Signatures to Use

```python
class CatalogStore(Protocol):  # verified: packages/ai-parrot/src/parrot/datacatalog/store.py:17
    async def get(self, entry_id: str) -> CatalogEntry | None:  # verified: store.py:20
class PgCatalogStore:  # verified: packages/ai-parrot/src/parrot/datacatalog/pg.py:187
    async def get(self, entry_id: str) -> CatalogEntry | None:  # verified: pg.py:242
class DatasetManager(AbstractToolkit):
    def _snapshot_binding_fingerprint(self, name, entry, cache) -> Optional[str]:  # verified: tool.py:2920
    def _stored_catalog_entry(catalog: Any, entry_id: str) -> Any:  # verified: tool.py:2996 (removed here)
    def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:  # verified: tool.py:3031
class PandasAgent:
    async def _adopt_catalog_snapshots(self, manager: DatasetManager) -> None:  # verified: bots/data.py:877
```

### Does NOT Exist

- `PgCatalogStore._entries` — only `InMemoryCatalogStore` keeps an in-memory row mapping (store.py:60).

## Implementation Notes

Two phases: every await (the row reads, run concurrently with `asyncio.gather`) happens before the adoption loop, so
no await separates a verification from the adoption it allows. The fingerprint is unchanged; only the stored row now
comes from the store protocol.

## Acceptance Criteria

- [ ] A session over a store with only async keyed reads adopts the exact published binding with zero source fetches.
- [ ] A failed stored-row read fails closed: nothing adopts and the entry stays lazy.
- [ ] A row revoked at the store evicts an unchanged seed on the next pass.
- [ ] Every existing provenance, isolation and scoped-lifecycle case still passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

## Test Specification

- `test_session_provenance_keyed_only_store` — keyed-only store adopts; a failed read fails closed; a store revocation
  evicts the unchanged seed.

## Agent Instructions

Folded into FEAT-1034 by `/sdd-fix issue:1a46f0bd35c4` and implemented inline.

## Completion Note

**Completed by**: agent:sdd-fix:d4c9b8c5 (/sdd-fix, folded into FEAT-1034 at the user's request) · **Date**: 2026-12-16 ·
**Implementation commit**: `f6c34ef7cf` · **Resolves**: `issue:1a46f0bd35c4`, `issue:78d7594a767e`

- `DatasetManager._snapshot_binding_candidate` holds the binding pre-checks. `_load_stored_catalog_rows` reads the
  candidate rows with `await store.get(entry_id)` (gathered; a per-entry failure fails that entry closed) instead of
  `store._entries`, which `PgCatalogStore` does not have. `_stored_catalog_entry` is removed.
- `seed_public_snapshot` is now `async`, and `PandasAgent._adopt_catalog_snapshots` awaits it.
- Scope extension (`2d62af9bd5`): TASK-6547 landed adoption tests in `test_dataset_refresh_sessions.py` after this
  task was filed. They called `seed_public_snapshot` synchronously and now await it.
- New test `test_session_provenance_keyed_only_store` uses a store that has only the async API, like `PgCatalogStore`.
  Validation Commands: 54 passed (`test_dataset_manager_catalog.py`, `test_scoped_bot_lifecycle.py`,
  `test_dataset_refresh_sessions.py`).
- Mutation check: with the old `_entries`-only lookup put back, `test_session_provenance_keyed_only_store` fails.
- Lint: ruff B905 fixed (`zip(..., strict=True)`, both sequences have the same length by construction).
  `parrot sdd lint apply --base a9a51b00df` changed nothing.
