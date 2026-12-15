# TASK-6427: Preserve refresh bindings in isolated REST session catalogs

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6424
**Assigned-to**: unassigned

## Context

Complete the REST clone integration from M4 and prove default shared-entry session isolation. Neither catalog path may create a refresh binding or copy a bound frame into the entry.

## Scope

**Ladder**: R7 · reuses ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) · est. 200 LOC

- Modify _clone_entry to preserve a bound entry’s binding with no local frame/types, while retaining request_scoped_copy and existing metadata/protection/usage fields.
- Preserve unbound deep-copy and self-governed isolation behavior exactly.
- Test shared chat entries and REST clones across version publication, per-turn table eviction and local session removal; session managers only record seen versions.
- Keep existing authorization and permission filtering before adoption/data exposure; no session creates jobs or durable records.

**NOT in scope**: No change to user_objects.py, handlers/agent.py, HTTP routes or persisted datasource descriptors; use their existing catalog behavior.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/datasets.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | CREATE | Regression coverage |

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
from parrot.handlers.datasets import _clone_entry
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager
from parrot.tools.dataset_manager.sources import request_scoped_copy
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot-server/src/parrot/handlers/datasets.py#_clone_entry` — `packages/ai-parrot-server/src/parrot/handlers/datasets.py:54`: `def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry`.
- `sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._share_entry` — `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:510`: `def _share_entry(name: str, entry: DatasetEntry) -> DatasetEntry`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:231`: `class DatasetEntry()`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_table_sources` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4820`: `def evict_table_sources(self) -> int`.

### Does NOT Exist

- No bound clone branch exists; _share_entry deliberately returns the agent entry and requires no modification.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/datasets.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/datasets.py#_clone_entry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._share_entry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.evict_table_sources"
  ]
}
```

## Implementation Notes

Consumes bound snapshot getters and refresh_snapshot_scope from TASK-6424; modifies only handlers/datasets.py and creates test_dataset_refresh_sessions.py, independent of agent edits.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot-server/src/parrot/handlers/datasets.py` (MODIFY)

```python
# MODIFY at `def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:`
# verified: packages/ai-parrot-server/src/parrot/handlers/datasets.py:54; exact-line occurrences: 1

def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:
    """Clone ordinary rows securely; carry a bound entry's binding without a frame."""
    # FILL IN: preserve complete existing constructor and request_scoped_copy.
    # After construction, bound branch attaches the same private binding and
    # skips _df/_column_types writes; ordinary/governed branches stay unchanged.
    # Never service.bind the session clone or transfer owner rights; AC11, AC17.
```

**Why**: The binding reaches the process snapshot without copying ownership or leaking mutable source filters between sessions.

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (CREATE)

```python
"""Shared chat entries and REST clones retain isolated refresh snapshots."""
import asyncio
import pytest
from parrot.handlers.datasets import _clone_entry
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager

class TestRefreshSessionCatalogs:
    """Both existing catalog strategies preserve per-operation versions."""
    @pytest.mark.asyncio
    async def test_rest_clone_carries_binding_without_frame(self) -> None:
        """A REST clone creates no records and owns no bound frame."""
        # FILL IN: exact lazy source + service, clone, assert binding/no _frame,
        # request-scoped source copy and no new service/Redis records; AC11.
    # FILL IN: _share_entry sessions pin v1 while v2 publishes; next scope adopts;
    # bound table eviction and session remove cannot disturb another active turn;
    # deny unauthorized exposure and preserve unbound/governed clone isolation.
```

**Why**: Test both catalog strategies because default chat shares the original entry while the REST path clones it.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/handlers/datasets.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Bound clones retain binding access without local rows or owner privileges.
- [ ] Two shared-entry sessions remain stable through publication and per-turn eviction.
- [ ] Existing clone, semantic isolation and HTTP dataset-router regressions pass unchanged.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_datasets_clone.py packages/ai-parrot-server/tests/handlers/test_semantic_dataset_session_isolation.py packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py -q`

## Test Specification

Use two session managers and deterministic scopes; assert no binding/record/job creation. Keep ordinary deep-copy and governed source tests. Runtime agent lifecycle tests belong to the agent tasks.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6427
- Feature: datasetmanager-background-refresh
- Implementation SHA: 8bc477f1586bf0bbf583397549ed4ae756f06861
- Closed at (UTC): 2026-12-14T23:38:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 6m25s · Tokens: n/a |
