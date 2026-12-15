# TASK-6426: Preserve refresh pins through streaming steps and cancellation

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6425
**Assigned-to**: unassigned

## Context

Complete the streaming part of M4. _prepare_stream_request runs once and cannot own the lifetime of a stream consumed across tasks.

## Scope

**Ladder**: R7 · reuses ContextVar session scope, `_clone_entry`, `_sync_dataframes_from_dm`; no version pinning (N4) · est. 200 LOC

- Add the specified minimal ask_stream override with functools.wraps preserving the inherited introspectable signature, arguments and events.
- Bind/reset snapshot ContextVars around each __anext__ and aclose, following scoped_permission_context; never keep tokens across yields to caller code.
- Initialize adoption in _prepare_stream_request after inherited permission binding and before routing/prompt construction.
- Retain the operation record throughout the stream, share the ask overlap policy, and release on normal exhaustion, exceptions, cancellation and explicit close across tasks.

**NOT in scope**: No changes to bots/base.py or tools/ambient_context.py; they are verified patterns only. No stream event/protocol changes.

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
import functools
from collections.abc import AsyncIterator
from parrot.bots.data import PandasAgent
# Existing runtime parent import verified at bots/data.py:30; retain in that module.
from parrot.bots.agent import BasicAgent
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent` — `packages/ai-parrot/src/parrot/bots/agent.py:63`: `class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin)`. Existing parent imported by `data.py:30`; `ask_stream` resolves to the inherited method.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent` — `packages/ai-parrot/src/parrot/bots/data.py:492`: `class PandasAgent(IntentRouterMixin, BasicAgent)`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._prepare_stream_request` — `packages/ai-parrot/src/parrot/bots/data.py:1695`: `async def _prepare_stream_request(self, question: str, *, llm: Any, rendered_history: Any, output_mode: Any, use_tools: bool, structured_output: Any, ctx: Optional[Any]=None) -> RequestToolPreparation`.
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask` — `packages/ai-parrot/src/parrot/bots/data.py:2032`: `async def ask(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, use_conversation_history: bool=True, memory: Optional[Any]=None, ctx: Optional[Any]=None, structured_output: Optional[Any]=None, output_mode: Any=None, format_kwargs: dict=None, return_structured: bool=True, use_tools: bool=True, **kwargs) -> AIMessage`.
- `sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream` — `packages/ai-parrot/src/parrot/bots/base.py:2384`: `async def ask_stream(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, search_type: str='similarity', search_kwargs: dict=None, metric_type: Optional[str]=None, use_vector_context: bool=True, use_conversation_history: bool=True, return_sources: bool=True, memory: Optional[Callable]=None, ensemble_config: dict=None, ctx: Optional[RequestContext]=None, permission_context: Optional[Any]=None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]]=None, output_mode: OutputMode=OutputMode.DEFAULT, system_prompt: Optional[str]=None, use_tools: bool=True, trace_context=None, *, persist_turn: bool=True, tenant: Optional[str]=None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]`.
- `sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#scoped_permission_context` — `packages/ai-parrot/src/parrot/tools/ambient_context.py:37`: `def scoped_permission_context(method: Callable[..., Any]) -> Callable[..., Any]`.

### Does NOT Exist

- PandasAgent has no ask_stream override on the authoring base. BasicAgent.ask_stream is inherited; no changes to BaseBot are authorized.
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
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._prepare_stream_request",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#scoped_permission_context"
  ]
}
```

## Implementation Notes

Consumes private PandasAgent operation bookkeeping from TASK-6425 and serializes data.py plus test_dataset_refresh_snapshots.py edits after it.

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
# MODIFY at `    async def _prepare_stream_request(`
# verified: packages/ai-parrot/src/parrot/bots/data.py:1695; exact-line occurrences: 1

# FILL IN: adopt/sync the wrapper's operation record here after inherited request
# permission binding and before the existing _prepare_routed_request call; AC12.
# Add below the complete preparation method, within PandasAgent:
@functools.wraps(BasicAgent.ask_stream)
async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
    """Forward inherited events within a step-scoped refresh operation lifetime."""
    stream = super().ask_stream(*args, **kwargs)
    # FILL IN: retain private operation record, bind its ContextVars per step,
    # call __anext__, capture holder updates, reset tokens before yielding.
    # FILL IN: finally, bind in the closing task, await stream.aclose(), then
    # reset tokens and release the operation even if close fails; AC12, AC17.
    # Follow ambient_context.py:37; no token from another task may be reset.
```

**Why**: A generator can be resumed or closed from another task; per-step tokens prevent cross-task reset errors and caller context leakage.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` (MODIFY)

```python
# MODIFY after `class TestRefreshAgentAsk:` supplied by TASK-6425.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

class TestRefreshAgentStream:
    """Pin lifetime and context hygiene across async-generator boundaries."""
    @pytest.mark.asyncio
    async def test_context_is_reset_between_stream_yields(self) -> None:
        """The consumer must never inherit the stream's snapshot ContextVars."""
        # FILL IN: step stream from distinct tasks, verify caller contexts and v1 pin
        # after v2 publication, close from a third task; AC12, AC17.
    # FILL IN: cancellation/error/exhaustion/early aclose, slow consumer overlap,
    # manual refresh, signature introspection, inherited events and router behavior.
```

**Why**: Cross-task consumption and close are necessary to catch bugs hidden by a simple async-for loop in one task.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/data.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Stream signature introspection, event sequence and all inherited arguments remain compatible.
- [ ] No ContextVar leak between yields and no cross-task token reset on aclose/cancellation.
- [ ] Slow streams delay standalone adoption without blocking new calls; next idle operation adopts.
- [ ] Permission/session binding precedes adoption; routing/prompt uses the adopted pinned frame.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py::TestRefreshAgentStream -q`
- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`

## Test Specification

Step inherited mocked streams using multiple tasks and deterministic barriers. Assert cleanup after every exit path and active-operation count returns to idle; run existing stream-router regressions.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6426
- Feature: datasetmanager-background-refresh
- Implementation SHA: bce8d2bc9546c41ea8061023c9606109ec2d930b
- Closed at (UTC): 2026-12-15T01:24:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 14m · Tokens: n/a |
