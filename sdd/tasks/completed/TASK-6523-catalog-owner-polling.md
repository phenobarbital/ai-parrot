# TASK-6523: Poll and drain the owner through DatasetRefreshScheduler

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6521
**Assigned-to**: unassigned

## Context

The host owns scheduler installation. Reuse its service contract once per worker cache.

## Scope

**Ladder**: R7 · reuses Scoped build verified: packages/ai-parrot-server/src/parrot/manager/manager.py:1419 and refresh polling verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91. Does NOT Exist `borrow_catalog_snapshots` (query `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"`) · est. 95 LOC (M3 total)

Types the polling service with TASK-6521 CatalogSnapshotCache in dataset_refresh.py. Cover the cases below with offline fakes.

**NOT in scope**: Cross-worker distribution, host migration, new dependencies or edits outside this table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | MODIFY | Reuse the existing polling and close protocol. |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | Exercise the host adapter independently of agent configuration. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.refresh import DatasetRefreshService  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:12
from parrot.scheduler.base import SchedulerManager  # scheduler/base.py:256
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache  # TASK-6521
import pytest
```

### Existing Signatures to Use

```python
class DatasetRefreshService:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
    def _validate_source(manager: DatasetManager, entry: DatasetEntry, config: DatasetRefreshConfig) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:891
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:1057
class DatasetRefreshScheduler:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:12
    def install(self, app: web.Application) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:31
    async def refresh_due(self) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91
    async def stop(self) -> None:  # verified: packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:102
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
      "path": "packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py#DatasetRefreshService",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py#DatasetRefreshScheduler"
  ]
}
```

## Implementation Notes

The host owns scheduler installation. Reuse its service contract once per worker cache. Preserve disabled behavior and the existing catalog authorization boundary. Follow §2 and §8.

## Implementation Blueprint

### Steps (in order)

1. Widen the adapter constructor to accept the cache while keeping existing service behavior and job naming. Host installation remains explicit so a chat cannot register a worker job.
2. Exercise install, duplicate rejection, refresh_due and stop against a real cache with controlled work. Verify one run_due dispatch per tick and close on shutdown, including in-flight drain. Preserve borrowed scheduler ownership.

### `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` (MODIFY)

Anchor at `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py:91` (occurrences: 1, grep -Fc)

```text
    async def refresh_due(self) -> None:
```

Constructor anchor at line 15 (occurrences: 1) `def __init__(self, service: DatasetRefreshService, scheduler: SchedulerManager, *, name: str) -> None:`. Update imports and replace the existing constructor signature above refresh_due. Preserve its body. Reuse the existing polling and close protocol.

```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache

def __init__(self, service: DatasetRefreshService | CatalogSnapshotCache, scheduler: SchedulerManager, *, name: str) -> None:
    """Use the existing poll and close contract. Preserve duplicate-job checks and drain on shutdown."""
    # FILL IN: Reuse the existing polling and close protocol.
```

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (MODIFY)

Anchor at `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:123` (occurrences: 1, grep -Fc)

```text
class TestRefreshSessionCatalogs:
```

Append module-level tests after the anchored definition. Exercise the host adapter independently of agent configuration.

```python
@pytest.mark.asyncio
async def test_scheduler_snapshot_owner() -> None:
    """Test scheduler snapshot owner."""
    # FILL IN: arrange and assert the named §4 case below.
```

### FILL IN checklist

- [ ] Reuse the existing polling and close protocol.
- [ ] Exercise the host adapter independently of agent configuration.
- [ ] Complete all marked decisions and validation cases. Leave no placeholders.

## Acceptance Criteria

- [ ] Widen the adapter constructor to accept the cache while keeping existing service behavior and job naming. Host installation remains explicit so a chat cannot register a worker job.
- [ ] Exercise install, duplicate rejection, refresh_due and stop against a real cache with controlled work. Verify one run_due dispatch per tick and close on shutdown, including in-flight drain. Preserve borrowed scheduler ownership.
- [ ] All cases below pass offline and changes stay within the declared files.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

## Test Specification

- `test_scheduler_snapshot_owner` — Exercise install, duplicate rejection, refresh_due and stop against a real cache with controlled work. Verify one run_due dispatch per tick and close on shutdown, including in-flight drain. Preserve borrowed scheduler ownership.

Use a recording store, synthetic sales and visits, two tenants, fake time and barriers. Compare with uncached aggregates. Count source fetches and metadata reads separately.

## Agent Instructions

Read the spec and project conventions, check dependencies in `sdd/tasks/index/shared-catalog-dataset-snapshots.json` and reverify anchors before editing. Follow $sdd-start, run scoped validation and commit only declared targets. Use parrot sdd task finalize with completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6523
- Feature: shared-catalog-dataset-snapshots
- Implementation SHA: 4b75990e47dc250a9199e8d53645509ce6c08b25
- Closed at (UTC): 2026-12-16T03:14:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 336s · Tokens: 915161 in / 6334 out |
