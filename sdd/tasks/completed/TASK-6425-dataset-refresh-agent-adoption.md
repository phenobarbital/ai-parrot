# TASK-6425: Adopt refresh snapshots across PandasAgent ask operations

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6424
**Assigned-to**: unassigned

## Context

Integrate M4 with non-streaming ask and consumer REPL synchronization. Standalone overlapping analyses share mutable agent machinery, so adoption can only change it when idle.

## Scope

**Ladder**: R7 · reuses ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) · est. 200 LOC

- Enter the refresh operation after identity/session binding and before routing/prompt construction; cover the entire ask lifecycle and all early returns/cancellation.
- Track active standalone operations privately on the agent, only without a bound session manager. The first idle call adopts/synchronizes; overlaps reuse versions without waiting.
- Wire explicit refresh to one consuming-scope REPL sync. If other standalone operations hold rows, publish but retain the caller pin and report latest_version until idle; allow a first version immediately.
- Use _sync_dataframes_from_dm and stable aliases; rebuild prompt/metadata consistently. A session REPL updates only its request scope.
- For inprocess mode make a deep copy via asyncio.to_thread before synchronous registration; worker mode already uses Arrow copy. Do not mutate the shared service frame.
- Surface sync failures and roll back/release operation bookkeeping; leave legacy non-refresh paths unchanged.

**NOT in scope**: Streaming lifetime and REST clone edits are separate. No serialization lock, prompt redesign or source/API changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` | MODIFY | Regression coverage |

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
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from collections.abc import AsyncIterator
from parrot.bots.data import PandasAgent
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.pythonrepl import resolve_execution_mode
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent` — `packages/ai-parrot/src/parrot/bots/data.py:492`: `class PandasAgent(IntentRouterMixin, BasicAgent)`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask` — `packages/ai-parrot/src/parrot/bots/data.py:2032`: `async def ask(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, use_conversation_history: bool=True, memory: Optional[Any]=None, ctx: Optional[Any]=None, structured_output: Optional[Any]=None, output_mode: Any=None, format_kwargs: dict=None, return_structured: bool=True, use_tools: bool=True, **kwargs) -> AIMessage`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._sync_dataframes_from_dm` — `packages/ai-parrot/src/parrot/bots/data.py:789`: `def _sync_dataframes_from_dm(self) -> None`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_dataset_manager_scope` — `packages/ai-parrot/src/parrot/bots/data.py:696`: `def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_data_tool_scope` — `packages/ai-parrot/src/parrot/bots/data.py:3149`: `def session_data_tool_scope(self, pandas_tool: Optional[PythonPandasTool]) -> Iterator[None]`.
- `sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.register_dataframes` — `packages/ai-parrot/src/parrot/tools/pythonpandas.py:692`: `def register_dataframes(self, dataframes: Dict[str, pd.DataFrame], alias_map: Optional[Dict[str, str]]=None) -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#resolve_execution_mode` — `packages/ai-parrot/src/parrot/tools/pythonrepl.py:82`: `def resolve_execution_mode(explicit: Optional[str]=None) -> str`.

### Does NOT Exist

- No agent refresh operation counter/pin exists on the authoring base; do not invent a global agent lock.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._sync_dataframes_from_dm",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_dataset_manager_scope",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_data_tool_scope",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.register_dataframes",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#resolve_execution_mode"
  ]
}
```

## Implementation Notes

Consumes DatasetManager.refresh_snapshot_scope from TASK-6424 and extends its test_dataset_refresh_snapshots.py; first writer to bots/data.py.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

```python
# MODIFY at `    async def ask(`
# verified: packages/ai-parrot/src/parrot/bots/data.py:2032; exact-line occurrences: 1

# Preserve the full verified ask signature and @with_call_identity decorator.
# FILL IN: enter private operation scope after identity/session binding and
# before routing; attach cleanup to every return/error/cancel path; AC12, AC17.
# Reuse nested operations, including the existing HITL recursive ask path.
# FILL IN: private agent-local active count and shared standalone pinned versions;
# overlaps never wait; first idle operation adopts; counters cannot leak on failure.
# MODIFY at `    def _sync_dataframes_from_dm(self) -> None:`
# verified: packages/ai-parrot/src/parrot/bots/data.py:789; exact-line occurrences: 1

# Preserve this synchronous signature. Prepare inprocess deep copies asynchronously
# before calling it, using a private per-operation staging value; worker mode gets
# its existing Arrow copy. Do not perform expensive copies inside this sync method.
# FILL IN: consume staged/pinned frames, preserve aliases, remove obsolete refs,
# update only current session REPL or idle standalone mirror/prompt; AC11–AC13.
# FILL IN: explicit refresh callback/pin policy with one intentional sync and
# honest latest_version when other standalone operations still hold rows.
```

**Why**: Adoption must synchronize the same pinned data in metadata, prompt and REPL; a lock would violate the spec’s non-blocking overlap behavior.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` (MODIFY)

```python
# MODIFY after `class TestRefreshSnapshotScopes:` supplied by TASK-6424.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

from parrot.bots.data import PandasAgent

class TestRefreshAgentAsk:
    """Non-streaming consumer adoption and standalone overlap."""
    @pytest.mark.asyncio
    async def test_overlapping_standalone_calls_reuse_versions_without_waiting(self) -> None:
        """Both analyses run while idle-only adoption protects their shared REPL."""
        # FILL IN: barrier mock client/REPL; publish during first call, launch second,
        # verify second enters before first exits, then next idle call sees v2; AC12.
    # FILL IN: first-version exception, child manual refresh, latest_version notice,
    # request-local sessions, inprocess mutation isolation, aliases, failures and cleanup.
```

**Why**: Real overlap assertions distinguish the specified reuse policy from accidental serialization.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/data.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] ask remains signature-compatible and wraps its full operation, including early exits and errors.
- [ ] Standalone calls never wait for another analysis; idle adoption and deferred manual adoption are honest.
- [ ] Inprocess mutations cannot reach shared frames; request-local REPL and metadata versions agree.
- [ ] A failed sync cannot be reported as successful adoption or leak active-operation state.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py::TestRefreshAgentAsk -q`
- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

## Test Specification

Use mock LLM/tool-loop boundaries, no live provider calls. Cover forced refresh in a child task, two standalone calls, two request-local REPLs, empty initial versions and ordinary router regressions.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6425
- Feature: datasetmanager-background-refresh
- Implementation SHA: 2206caa935782071e2908efb42db3ca53b3983f6
- Closed at (UTC): 2026-12-15T01:01:00+00:00
- Fix commits: 2206caa935782071e2908efb42db3ca53b3983f6

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (1st blocked by sandbox hook, no delivery) · Duration: 18m · Tokens: n/a |
