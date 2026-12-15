# TASK-6424: Pin mutable operation snapshots and invalidate dependent views

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6423
**Assigned-to**: unassigned

## Context

Implement the DatasetManager operation boundary from M4. A mutable ContextVar holder lets child tool tasks advance one operation without rebinding a context invisible to the parent.

## Scope

**Ladder**: R7 · reuses ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) · est. 200 LOC

- Add refresh_snapshot_scope with the exact async-context-manager interface; adopt at entry, pin frame/types/version, reuse nested scopes and reset on every exit.
- Resolve bound DatasetEntry getters from the active pin before the process snapshot. Unscoped fetch/get_metadata open one-call scopes.
- A successful forced refresh updates only the current holder; other operation holders keep their prior immutable versions. Preserve latest_version when adoption is deferred.
- Invalidate affected filters and dependent composites transitively on a manager’s newly seen version, rebuild guide/schema and invoke change notification in the consuming scope.
- Exclude refresh_snapshot_scope in _BASE_EXCLUDED_TOOLS and ensure synchronization/invalidation failure is surfaced, not silently counted as adoption.

**NOT in scope**: No agent-wide overlap policy or REPL synchronization implementation here; those consumers use this boundary in the next tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` | CREATE | Regression coverage |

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
from contextlib import asynccontextmanager
from contextvars import ContextVar
from collections.abc import AsyncIterator
from parrot.tools.dataset_manager import DatasetManager, DatasetEntry
from parrot.tools.dataset_manager.refresh import DatasetRefreshService, DatasetRefreshConfig
# Refresh module imports in blueprints are supplied by this task or the named predecessors.
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._df` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:327`: `def _df(self) -> Optional[pd.DataFrame]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._column_types` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:357`: `def _column_types(self) -> Optional[Dict[str, str]]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693`: `class DatasetManager(AbstractToolkit)`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._evict_composites_of` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2700`: `def _evict_composites_of(self, name: str) -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.clear_filter_values_cache` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5079`: `def clear_filter_values_cache(self, name: Optional[str]=None) -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._notify_change` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:962`: `def _notify_change(self) -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787`: `async def fetch_dataset(self, name: str, sql: Optional[str]=None, conditions: Optional[Dict[str, Any]]=None, force_refresh: bool=False) -> Dict[str, Any]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437`: `async def get_metadata(self, name: str, include_eda: bool=False, include_samples: bool=True, include_column_stats: bool=False, include_metrics_guide: bool=False, column: Optional[str]=None) -> Dict[str, Any]`.

### Does NOT Exist

- refresh_snapshot_scope and operation pins are absent on the authoring base; bound getters are dependency outputs.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._df",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._column_types",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._evict_composites_of",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.clear_filter_values_cache",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._notify_change",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata"
  ]
}
```

## Implementation Notes

Consumes bound toolkit routing and entry bridge from TASK-6423; serializes the overlapping tool.py edits. Creates snapshot tests.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# MODIFY at `    _BASE_EXCLUDED_TOOLS: Tuple[str, ...] = (`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:717; exact-line occurrences: 1

# Add "refresh_snapshot_scope" to this base tuple, never the admin-only set.
# MODIFY at `    def _df(self) -> Optional[pd.DataFrame]:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:327; exact-line occurrences: 1
# MODIFY at `    def _column_types(self) -> Optional[Dict[str, str]]:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:357; exact-line occurrences: 1

# FILL IN: resolve operation holder first, process snapshot second; AC11–AC13, AC17.
# Keep the bound-setter protection added by the predecessor.
# MODIFY at `class DatasetManager(AbstractToolkit):`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693; exact-line occurrences: 1

@asynccontextmanager
async def refresh_snapshot_scope(self) -> AsyncIterator[None]:
    """Adopt and pin one operation; nested calls reuse it and every exit releases it."""
    # FILL IN: private mutable holder, nested ownership, adoption/invalidation,
    # context token try/finally reset and exception propagation; AC11–AC13.
    # The holder is mutated by child tasks; do not rebind it to advance the turn.
# MODIFY at `    async def fetch_dataset(`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787; exact-line occurrences: 1
# MODIFY at `    async def get_metadata(`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437; exact-line occurrences: 1

# FILL IN: one-call scopes only when no active holder; successful forced refresh
# advances this holder, never every active holder; propagate sync failures.
```

**Why**: Mutable holders preserve child-task visibility while separate holders protect other active operations and keep context lifetime explicit.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` (CREATE)

```python
"""Operation pin and PandasAgent adoption regressions for FEAT-1027."""
import asyncio
import pytest
from parrot.tools.dataset_manager import DatasetManager, DatasetEntry
from parrot.tools.dataset_manager.refresh import DatasetRefreshService, DatasetRefreshConfig

class TestRefreshSnapshotScopes:
    """Independent operations stay pinned while a child task refreshes one."""
    @pytest.mark.asyncio
    async def test_child_refresh_advances_only_its_holder(self) -> None:
        """Child publication changes the parent operation but not another active one."""
        # FILL IN: two scopes, shared entry, barrier and child task; AC12, AC13, AC17.
    # FILL IN: nested scope reuse, unscoped one-call reads, exception/cancel reset,
    # transitive composite/filter invalidation, denied samples, outage age,
    # arbitrary user DataFrame remains unchanged and sync failure is surfaced.
```

**Why**: Verify the shared-entry chat case explicitly; separate entry objects would conceal cross-session mutation bugs.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Nested/child calls share one holder; independent operations remain stable through publication.
- [ ] Context tokens reset on error and cancellation; unscoped calls adopt honestly.
- [ ] New versions invalidate only affected dependent state and preserve arbitrary user snapshots.
- [ ] refresh_snapshot_scope is never generated as a tool in either admin exposure mode.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py::TestRefreshSnapshotScopes -q`

## Test Specification

Use deterministic barriers for simultaneous scopes and a child-task explicit refresh. Assert metadata versions and dataframe identities, not only values; failure injection must prove invalidation errors escape.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6424
- Feature: datasetmanager-background-refresh
- Implementation SHA: 066c82d27b03b997bb5a1b0d6803ce5d8b33e812
- Closed at (UTC): 2026-12-14T23:28:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3→gpt-5.6-sol · Backend: nova/codex · Model: us.moonshotai.kimi-k3/gpt-5.6-sol · Attempts: 3 · Duration: 26m · Tokens: 6.9M in / 26k out (kimi) |
