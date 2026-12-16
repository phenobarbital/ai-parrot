# TASK-6546: Re-resolve the snapshot cache, back off failed loads and enforce stale limits on adoption

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6521, TASK-6524, TASK-6525
**Assigned-to**: agent:sdd-fix:d4c9b8c5
**Discovered-from**: `issue:c7cd23b024b2`

## Context

Review follow-up (`review:FEAT-1034`). `CatalogSnapshotCache.refresh()` runs once, in `PandasAgent._owner_load`;
`run_due()` only reloads existing records, so new and withdrawn entries wait for a restart and a failed first
resolution is never retried. `run_due`/`refresh` start a load whenever `record.version is None`, before the
`retry_at` check, so a down source is hit on every poll and turn. Stale age is measured from the first failure, not
from the due time (§2), and `snapshot()` never checks it, so `max_stale_seconds` is not enforced on adoption.
`DataCatalog.invalidate()` does not reach the cache.

## Scope

- `run_due()` re-resolves the owner's public view (coalesced) every `refresh_interval`, `retry_interval` after a
  failed resolution, and on the next poll after the owner catalog's invalidation generation changes.
- Every load start honors `retry_at`; a zero `refresh_interval` makes versions never due.
- Stale age starts at `due_at`: `snapshot()` refuses a version past its limit, and polls withdraw it while the
  record keeps retrying.
- `DataCatalog.generation` exposes the (shared) invalidation generation.
- Update `wiki/tools/data-catalog.md` (the §10 page).

**NOT in scope**: instantiating `DatasetRefreshScheduler` inside the repository. Spec §8 resolved that the host wires
the adapter, and the adapter already polls `run_due()`; this task makes that polling effective.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | Re-resolution, retry gating, due-based expiry. |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Read-only `DataCatalog.generation`. |
| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | Update `test_policy_and_stale_limits`; add `test_periodic_resolution_and_backoff`. |
| `wiki/tools/data-catalog.md` | MODIFY | Describe re-resolution, backoff and stale limits. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # verified
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:264
```

### Existing Signatures to Use

```python
class CatalogSnapshotCache:  # verified: catalog_snapshots.py:100
    async def refresh(self, manager: DatasetManager) -> frozenset[str]:  # verified: catalog_snapshots.py:251
    async def run_due(self) -> None:  # verified: catalog_snapshots.py:289
    def snapshot(self, key: str) -> _SnapshotVersion | None:  # verified: catalog_snapshots.py:314
class DataCatalog:
    def _caches(self) -> _NeutralCaches:  # verified: catalog.py:315
    def invalidate(self) -> None:  # verified: catalog.py:488 (bumps caches.generation)
class DatasetRefreshScheduler:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:17
    async def refresh_due(self) -> None:  # verified: dataset_refresh.py:96 (awaits service.run_due())
```

### Does NOT Exist

- `DataCatalog.generation` — added here; before, the generation lived only on the private `_NeutralCaches`.

## Acceptance Criteria

- [ ] A new public entry is published by polling alone after `refresh_interval`; a withdrawn one is dropped.
- [ ] An owner-catalog invalidation re-resolves on the next poll.
- [ ] A failed resolution keeps current records and is retried only after `retry_interval`.
- [ ] A failed load is not fetched again before `retry_interval`, on a poll or a refresh.
- [ ] `snapshot()` returns None past `due_at + max_stale_seconds` (or past `due_at` without `stale_if_error`).
- [ ] A zero `refresh_interval` never makes a version due.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

## Test Specification

- `test_policy_and_stale_limits` — expiry from the due time before and at the poll, retry backoff, recovery.
- `test_periodic_resolution_and_backoff` — interval re-resolution, invalidation fence, resolution backoff,
  `stale_if_error=False` expiry, zero interval.

## Agent Instructions

Folded into FEAT-1034 by `/sdd-fix issue:1a46f0bd35c4` and implemented inline.

## Completion Note

**Completed by**: agent:sdd-fix:d4c9b8c5 (/sdd-fix, folded into FEAT-1034 at the user's request) · **Date**: 2026-12-16 ·
**Implementation commit**: `462f5d277e` · **Resolves**: `issue:c7cd23b024b2`

- `DataCatalog.generation` (read-only) exposes the invalidation generation of the caches the catalog reads.
- `CatalogSnapshotCache.run_due` re-resolves the owner's public view first (`_resolve_due`, coalesced): when the
  owner catalog's generation changed, every `refresh_interval` (zero disables polling), and `retry_interval` after a
  failed resolution. New and withdrawn entries are therefore picked up after the first load.
- `_schedule_load` is shared by `refresh` and `run_due`: a failed load waits until `retry_at` instead of reloading
  on every pass, and a version past its stale limit is withdrawn (stale age counts from `due_at`; the limit is
  `max_stale_seconds` while `stale_if_error` holds, otherwise zero). The record itself is kept so the next due load can
  replace it.
- `snapshot()` never returns a version past its limit, even before the next poll withdraws it, so adoption cannot take
  an expired frame.
- Tests: `test_policy_and_stale_limits` updated for withdraw-not-delete, new `test_periodic_resolution_and_backoff`.
  Validation Commands plus the feature's test contract (`test_catalog.py`, `test_dataset_manager_catalog.py`,
  `test_scoped_bot_lifecycle.py`, `test_dataset_refresh_sessions.py`): 94 passed.
- Mutation check: removing re-resolution, the retry gate, or the expiry check in `snapshot()` each fails one of the two
  tests above.
- `wiki/tools/data-catalog.md` describes re-resolution, backoff and stale limits; the techwiki check passes.
- Lint: `parrot sdd lint apply --base a9a51b00df` changed nothing. Its one residual, F401 `dataclasses.field` unused in
  `catalog_snapshots.py`, already exists at `a9a51b00df` and is left alone (out of scope).
