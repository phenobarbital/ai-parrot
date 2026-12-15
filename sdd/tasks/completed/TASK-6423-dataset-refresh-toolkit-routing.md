# TASK-6423: Route and protect bound datasets in toolkit APIs

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6422
**Assigned-to**: unassigned

## Context

Implement M3 plus the minimal M4 entry-to-process-snapshot bridge so bound entries work without storing a frame locally. Operation pinning is added next.

## Scope

**Ladder**: R7 · reuses `fetch_dataset`, `get_metadata`, tool exclusions, eviction helpers; no refresh routing (N3) · est. 150 LOC

**Ladder**: R7 · reuses ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) · est. 200 LOC

- Add optional DatasetInfo.refresh and expose safe coherent status on every loaded/unloaded metadata/fetch path, preserving permission filtering and legacy keys.
- Resolve bound entry frame/types from the service process snapshot; reject setter writes, retain self-governed behavior, and avoid storing a bound frame on the entry.
- Route bound fetch/materialize before source-specific SQL checks and legacy cache. Only omitted or recipe-equal SQL/conditions are valid; mismatches fail without executing.
- Support first fetch through one publication attempt, then unforced reads without fetching; keep explicit forced refresh and honest in-progress/expired/latest-version status.
- Protect computed columns, eviction, lazy loading, unavailable_reason and owner remove; require durable unbind before owner removal while session removal stays local.
- Describe bound tables as managed data and update touched method docstrings. Add no public lifecycle tool; retain ordinary entry behavior.

**NOT in scope**: Operation ContextVars and agent/REST adoption are subsequent tasks; no descriptor/config/re-export/source module edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Scoped deliverable described above |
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
from typing import Optional, Dict
from parrot.tools.dataset_manager.refresh import DatasetRefreshStatus, DatasetRefreshError
from parrot.tools.dataset_manager import DatasetManager, DatasetEntry
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetInfo` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:159`: `class DatasetInfo(BaseModel)`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._df` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:327`: `def _df(self) -> Optional[pd.DataFrame]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._column_types` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:357`: `def _column_types(self) -> Optional[Dict[str, str]]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry.evict` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:463`: `def evict(self) -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787`: `async def fetch_dataset(self, name: str, sql: Optional[str]=None, conditions: Optional[Dict[str, Any]]=None, force_refresh: bool=False) -> Dict[str, Any]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437`: `async def get_metadata(self, name: str, include_eda: bool=False, include_samples: bool=True, include_column_stats: bool=False, include_metrics_guide: bool=False, column: Optional[str]=None) -> Dict[str, Any]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.materialize` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4714`: `async def materialize(self, name: str, force_refresh: bool=False, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2685`: `def remove(self, name: str) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes_lazy` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2793`: `async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_computed_column` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3003`: `async def add_computed_column(self, dataset_name: str, column_name: str, func: str, columns: List[str], description: str='', **kwargs: Any) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_table_sources` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4820`: `def evict_table_sources(self) -> int`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_dataset` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4262`: `async def evict_dataset(self, name: str) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._generate_dataframe_guide` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4409`: `def _generate_dataframe_guide(self) -> str`.

### Does NOT Exist

- No bound routing or refresh status exists on the authoring base. refresh_snapshot_scope is not supplied by this task.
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
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetInfo",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._df",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._column_types",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry.evict",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.materialize",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes_lazy",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_computed_column",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_table_sources",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_dataset",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._generate_dataframe_guide"
  ]
}
```

## Implementation Notes

Consumes DatasetRefreshService from TASK-6422 and serializes test_dataset_refresh.py changes after it. First writer to tool.py for this feature.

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
# MODIFY at `class DatasetInfo(BaseModel):`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:159; exact-line occurrences: 1

refresh: DatasetRefreshStatus | None = None
# MODIFY at `    def _df(self) -> Optional[pd.DataFrame]:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:327; exact-line occurrences: 1
# MODIFY at `    def _column_types(self) -> Optional[Dict[str, str]]:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:357; exact-line occurrences: 1

# FILL IN: bound getters resolve service snapshot; bound setters raise
# refresh_config_conflict before ordinary/governed paths. Do not copy into _frame.
# MODIFY at `    async def fetch_dataset(`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787; exact-line occurrences: 1
# MODIFY at `    async def get_metadata(`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437; exact-line occurrences: 1
# MODIFY at `        # Already in memory and no refresh needed`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4757; exact-line occurrences: 1

# Preserve full existing signatures. Add bound routing BEFORE source checks/cache.
# FILL IN: recipe equality, first/forced publication, metadata/error envelope,
# permission filtering, version-consistent data and no terminal marking; AC1–AC4.
# MODIFY at `    def evict(self) -> None:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:463; exact-line occurrences: 1
# MODIFY at `    def remove(self, name: str) -> str:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2685; exact-line occurrences: 1
# MODIFY at `    async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2793; exact-line occurrences: 1
# MODIFY at `    async def add_computed_column(`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3003; exact-line occurrences: 1
# MODIFY at `    async def evict_dataset(self, name: str) -> str:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4262; exact-line occurrences: 1
# MODIFY at `    def evict_table_sources(self) -> int:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4820; exact-line occurrences: 1
# MODIFY at `    def _generate_dataframe_guide(self) -> str:`
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4409; exact-line occurrences: 1

# FILL IN: bound protection and managed-data guide; AC3, AC6, AC10, AC17.
# Keep runtime binding/service objects outside Pydantic dumps/tool schemas.
# Owner remove raises with "await service.unbind(manager, name)" instruction;
# session remove stays local, eviction is harmless, computed mutation is rejected.
```

**Why**: Routing before legacy branches prevents accidental queries, cache-based false freshness and shared-entry mutation.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` (MODIFY)

```python
# MODIFY after `class TestRefreshExecution:` supplied by TASK-6422.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

class TestRefreshToolkit:
    """Bound toolkit compatibility without operation-level pinning."""
    @pytest.mark.asyncio
    async def test_first_fetch_then_unforced_read(self) -> None:
        """Only the first unforced call may fetch a source version."""
        # FILL IN: bind exact lazy source, fetch twice, count source calls; AC4.
    # FILL IN: table no-SQL route, matching/mismatching recipe, metadata/safe errors,
    # unavailable retention, computed mutation, entry/manager/table eviction,
    # owner/session remove, lazy loaders, governed/unbound regressions and tool exposure.
```

**Why**: Exercise public toolkit results rather than only service internals; unchanged callers must retain legacy behavior.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Bound reads use service snapshots and report matching frame/types/version; no setter silently modifies shared rows.
- [ ] Every §2 bound protection and recipe mismatch is covered; all legacy result keys and access filtering remain.
- [ ] No lifecycle method becomes a tool, including expose_admin_tools=True; unconfigured managers need no service/Redis.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshToolkit -q`
- `pytest packages/ai-parrot/tests/test_dataset_manager.py packages/ai-parrot/tests/tools/dataset_manager/test_fetch_terminal_errors.py packages/ai-parrot/tests/auth/test_datasetmanager_authz_integration.py packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py -q`

## Test Specification

Test exact supported lazy registrations and two managers sharing one bound entry. Assert no extra source call on mismatch or unforced current-version reads; verify old rows survive failed refresh and eviction.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6423
- Feature: datasetmanager-background-refresh
- Implementation SHA: e41c323efd770f8e0460084258eac982e70900d1
- Closed at (UTC): 2026-12-14T22:59:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 65m · Tokens: n/a |
