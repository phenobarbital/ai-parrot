# TASK-6422: Execute bounded refresh attempts and adopt published versions

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6421
**Assigned-to**: unassigned

## Context

Complete M2’s public service by connecting trusted source execution, private CPU preparation and atomic publication. Polling must return before slow fetches finish.

## Scope

**Ladder**: R7 · reuses source `fetch`, Redis client and computation helpers; stdlib executor; `infer_dtype`; no version publication service (N2) · est. 480 LOC

- Implement refresh, adopt, run_due and close with the exact spec signatures; use one bounded capacity budget for manual and automatic attempts.
- Fetch directly from eligible source using fixed SQL/conditions; always bypass QuerySource cache. Map only DataNotFound to empty data; never treat SlugNotFound as empty.
- Create one spawned single-worker ProcessPoolExecutor lazily. Bound pending work, fence timeout/cancellation results, recover a broken pool on the next attempt and drain cleanup.
- Publish only complete validated candidates; track source-fetch completion time, attempt-start cadence, safe status, age and exact freshness thresholds using an injectable private clock.
- Adopt control records with one pipeline, deduplicate concurrent payload decoding via asyncio.to_thread and hold one newest decoded snapshot per identity/process.
- run_due starts tracked tasks in an empty Context, coalesces missed intervals and catches non-cancellation errors with state-change logging. Detect replaced owner entries and fence them.
- close stops new claims, cancels/drains attempts and CPU work, releases only owned leases, preserves published shared state, and leaves borrowed Redis open.

**NOT in scope**: Toolkit result routing, operation pins, REPL writes and scheduler adapter remain separate; no background callback may mutate a consumer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | MODIFY | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
import pandas as pd
import pytest
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextvars import Context
from io import BytesIO
import redis.asyncio as aioredis
# Import DataNotFound lazily only on the QuerySlug path (optional QuerySource).
from querysource.exceptions import DataNotFound
if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetManager, DatasetEntry
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py#DataSource.fetch` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:69`: `async def fetch(self, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource.fetch` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216`: `async def fetch(self, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693`: `class DatasetManager(AbstractToolkit)`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:231`: `class DatasetEntry()`.

### Does NOT Exist

- No service execution or adoption exists on the authoring base; DatasetRefreshService registry/control methods are supplied by the dependency.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py#DataSource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry"
  ]
}
```

## Implementation Notes

Extends DatasetRefreshService and the shared service tests from TASK-6421; consumes its fenced claim/publication and trusted binding records.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (MODIFY)

```python
# MODIFY after `class DatasetRefreshService:` supplied by TASK-6421.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

async def refresh(self, manager: DatasetManager, name: str) -> DatasetRefreshStatus:
    """Fetch and publish under a unique lease; retain last good data on failure."""
    # FILL IN: capacity + claim -> isolated source -> CPU worker -> fenced CAS.
    # Fetch completion sets last_success only if publication succeeds; AC4–AC9.
async def adopt(self, manager: DatasetManager) -> list[str]:
    """Load complete newer process snapshots and return names new to this manager."""
    # FILL IN: batch control read, single decode per version, honest outage status;
    # per-manager seen versions only, no session records/bindings; AC11, AC15.
async def run_due(self) -> None:
    """Start bounded tracked attempts and return; only cancellation may escape."""
    # FILL IN: empty Context per task, due/active/capacity checks, no fetch await;
    # log only on state changes, leave excess due, no catch-up/retry loop; AC18.
async def close(self) -> None:
    """Idempotently drain owned work and CPU executor, leaving Redis open."""
    # FILL IN: stop claims, fence/cancel/drain and owned lease cleanup; AC14, AC15.
# FILL IN: private freshness/status helpers, timeout tracking and spawned executor.
# ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
# Decode published payloads via asyncio.to_thread, the explicit spec §7 exception.
```

**Why**: Fencing protects publication even when cancellation cannot immediately stop source or CPU work; non-blocking polling preserves scheduler health.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` (MODIFY)

```python
# MODIFY after `class TestRefreshFencing:` supplied by TASK-6421.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

class TestRefreshExecution:
    """Service execution, retention, capacity and non-blocking polling."""
    @pytest.mark.asyncio
    async def test_poll_returns_while_fetch_is_blocked(self) -> None:
        """A blocked fetch must not block or duplicate polling work."""
        # FILL IN: barrier, run_due twice, capacity assertion, release and drain; AC18.
    # FILL IN: forced cache bypass, two-service race, timeout/cancel/store failure,
    # empty result/DataNotFound versus SlugNotFound, replacement and manual policy fence.
    # FILL IN: fake-clock cadence/freshness, restart override and recovery after outage.
    # FILL IN: real spawn/worker failure, event-loop progress during prepare/decode,
    # bounded canceled CPU backlog and borrowed-resource shutdown; AC14, AC15.

class TestRefreshAdoption:
    """Published snapshot coherence and one decoded version per process."""
    # FILL IN: concurrent adoption shares a decode; version/frame/types/time coherent,
    # no local replacement on store error, no version increment on read; AC5, AC8, AC11.
```

**Why**: Barriers and an injected clock provide portable concurrency evidence; real Redis proves the final publication boundary.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Automatic/manual races perform at most one owned attempt; obsolete results cannot publish or release newer ownership.
- [ ] Failures retain last-good snapshot/time; first failure has no rows; source-empty publishes empty rows.
- [ ] Cadence and fresh/stale/expired thresholds exactly match §2, including timeout allowance.
- [ ] Repeated store failures neither fetch uncoordinated data nor escape run_due; event-loop progress and bounded shutdown are tested.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py -q`

## Test Specification

Cover all M2 §4 execution, queue/shutdown, multiworker and outage behaviors with deterministic barriers and private clock injection. Run real Lua tests rather than claiming skipped tests as evidence.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6422
- Feature: datasetmanager-background-refresh
- Implementation SHA: 5f8864d5996092cdb9d410ae4398b1d8065a83c6
- Closed at (UTC): 2026-12-14T21:49:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: native · Backend: native · Model: sonnet · Attempts: 1 · Duration: 2h20m · Tokens: n/a |
