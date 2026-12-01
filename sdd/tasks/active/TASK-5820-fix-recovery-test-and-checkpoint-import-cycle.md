# TASK-5820: Fix checkpoint import cycle and recovery test spin-loop

**Feature**: FEAT-926 — Execution Plan Recovery Test & Checkpoint Import Cycle Fix
**Spec**: `sdd/specs/execution-plan-test-integration-recovery-fixes-2.spec.md`
**Discovered-from**: `issue:ca325f05ae53`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Resolve `issue:ca325f05ae53` per `sdd/specs/execution-plan-test-integration-recovery-fixes-2.spec.md` (FEAT-926). Although FEAT-789 (`TASK-5102`, PR #1920) fixed the original artifact-versioning defect in `PlanToolNode._store` and `PlanMemoryBinding.restore`, running `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py::test_fresh_process_recovery_chain` on a clean `dev` checkout still fails in two ways:

1. Standalone collection fails with `ImportError: cannot import name 'FlowCheckpointer' from partially initialized module 'parrot.bots.flows.core.checkpoint.checkpointer'` when `parrot.tools.execution_plan` is imported before `parrot.bots.flows.flow`.
2. Even with `parrot.bots.flows.flow` pre-imported, `_run_until_b_checkpointed` spins 200 iterations of synchronous msgpack + Pydantic decoding (`await proc.store.latest(run_id)`) + `await asyncio.sleep(0)`, starving `uvloop` worker-thread wakeups (`asyncio.to_thread` inside `TaskMemoryRuntime`) and raising `AssertionError: B was not checkpointed before the bounded interruption`.

---

## Scope

- Update `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` to import `parrot.bots.flows.flow.definition` before `.checkpointer`, eliminating the cold-start import cycle while preserving all existing exports and eager `@register_node` side effects.
- Update `_run_until_b_checkpointed` in `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` to poll with a bounded wall-clock deadline (`timeout: float = 5.0`), `await asyncio.sleep(0.01)` between polls, and early failure reporting if the background plan task terminates before node `b` is checkpointed.
- Add `test_execution_plan_imports_cleanly_in_fresh_process` in `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` to assert fresh-process imports of `ExecutionPlanToolkit` and `FlowCheckpointer` succeed without `ImportError`.

**NOT in scope**: modifying `AgentsFlow` execution semantics, `FlowCheckpointer` persistence logic, `PlanMemoryBinding` restore rules, or other test modules.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` | MODIFY | Import `parrot.bots.flows.flow.definition` before `.checkpointer` to break the cold-start circular import |
| `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` | MODIFY | Replace `asyncio.sleep(0)` spin-loop in `_run_until_b_checkpointed` with bounded `asyncio.sleep(0.01)` wait and add fresh-process import regression test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
import os
import subprocess
import sys
import time
from typing import Any, Dict, Optional

import pytest

import parrot.bots.flows.flow.definition  # verified: packages/ai-parrot/src/parrot/bots/flows/flow/definition.py:1
from parrot.bots.flows.core.checkpoint.checkpointer import FlowCheckpointer  # verified: packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/checkpointer.py:1
from parrot.bots.flows.plan import ExecutionPlan, ForEach, PlanNode  # verified: packages/ai-parrot/src/parrot/bots/flows/plan/__init__.py
from parrot.tools.execution_plan import ExecutionPlanToolkit, PlanRecoveryConfig  # verified: packages/ai-parrot/src/parrot/tools/execution_plan/__init__.py:33
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py:8
from .checkpointer import FlowCheckpointer

# packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py:70
async def _run_until_b_checkpointed(proc: Process) -> str: ...
```

### Does NOT Exist

- ~~`SerializingFakeCheckpointStore.wait_for_node()`~~ — tests poll `await proc.store.latest(run_id)`.
- ~~`parrot.bots.flows.flow.lazy_import`~~ — not present and not needed.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/checkpointer.py#FlowCheckpointer",
    "sym:packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py#_run_until_b_checkpointed",
    "sym:packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py#test_fresh_process_recovery_chain"
  ]
}
```

---

## Implementation Notes

- Keep the diff strictly scoped to the two target files.
- Run pytest from the feature worktree with `PYTHONPATH="<worktree>/packages/ai-parrot/src"`.
- Ensure `ruff check` and `black --check` pass cleanly on both modified files.

---

## Implementation Blueprint

### Steps (in order)

1. Pre-import `parrot.bots.flows.flow.definition` at the top of `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` before `from .checkpointer import FlowCheckpointer` — *why*: ensures `parrot.bots.flows.flow` initializes before `checkpointer.py` enters `model.py`, eliminating the circular import across all entry-point orders.
2. Update `_run_until_b_checkpointed` in `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` to use `time.monotonic()` deadline (`timeout: float = 5.0`), `await asyncio.sleep(0.01)` between polls, and an early task-termination check — *why*: allows `uvloop` to service `asyncio.to_thread` completions instead of starving them in a tight `sleep(0)` loop.
3. Add `test_execution_plan_imports_cleanly_in_fresh_process` in `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` — *why*: locks in the cold-start import fix in a fresh Python interpreter.

### `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'from .checkpointer import FlowCheckpointer' packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py)
# INSERT immediately before line 8 (`from .checkpointer import FlowCheckpointer`):
# Pre-import flow.definition before checkpointer.py enters model.py so importing
# parrot.bots.flows.core.checkpoint (or parrot.tools.execution_plan) first never
# triggers a partially-initialized checkpointer cycle through flow/__init__.py.
import parrot.bots.flows.flow.definition  # noqa: F401
from .checkpointer import FlowCheckpointer
```

### `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'async def _run_until_b_checkpointed(proc: Process) -> str:' packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py)
# REPLACE _run_until_b_checkpointed (lines 70-83):
async def _run_until_b_checkpointed(proc: Process, *, timeout: float = 5.0) -> str:
    """Interrupt a chain only after B is recorded in a checkpoint."""
    result = await proc.toolkit._run_plan(_chain_plan(), source="plan_name")
    run_id = result.result["run_id"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        checkpoint = await proc.store.latest(run_id)
        if checkpoint is not None and "b" in checkpoint.context.completion_order:
            task = proc.toolkit._run_tasks[run_id]
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return run_id
        task = proc.toolkit._run_tasks.get(run_id)
        if task is not None and task.done():
            exc = task.exception() if not task.cancelled() else None
            raise AssertionError(f"Plan task terminated before B was checkpointed: {exc!r}")
        await asyncio.sleep(0.01)
    raise AssertionError("B was not checkpointed before the bounded interruption")
```

```python
# APPEND regression test verifying cold-start import without pre-importing flow:
def test_execution_plan_imports_cleanly_in_fresh_process() -> None:
    """Importing ExecutionPlanToolkit in a fresh interpreter must not hit a circular import."""
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "from parrot.tools.execution_plan import ExecutionPlanToolkit; "
            "from parrot.bots.flows.core.checkpoint import FlowCheckpointer",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
```

**Why this shape**: Fixes both standalone-import and runtime event-loop starvation directly at their causes with minimal surface area and zero behavioral regressions.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` — pre-import `parrot.bots.flows.flow.definition` before `.checkpointer`.
- [ ] `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` — import `subprocess`, `sys`, `time`; update `_run_until_b_checkpointed` to deadline-bounded `asyncio.sleep(0.01)` polling with early task failure check; add `test_execution_plan_imports_cleanly_in_fresh_process`.

---

## Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py -v` collects and passes standalone, including `test_fresh_process_recovery_chain` and `test_execution_plan_imports_cleanly_in_fresh_process`.
- [ ] `pytest packages/ai-parrot/tests/tools/execution_plan/test_store_versions_without_session.py packages/ai-parrot/tests/tools/execution_plan/test_checkpoint_resume.py packages/ai-parrot/tests/flows/checkpoint/test_checkpointer.py -q` passes.
- [ ] `ruff check` and `black --check` pass on both modified files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py -q`
- `pytest packages/ai-parrot/tests/tools/execution_plan/test_store_versions_without_session.py -q`
- `pytest packages/ai-parrot/tests/tools/execution_plan/test_checkpoint_resume.py -q`
- `pytest packages/ai-parrot/tests/flows/checkpoint/test_checkpointer.py -q`

---

## Completion Note

**Completed by**: agent:sdd-fix:78110295
**Date**: 2026-12-01
**Notes**: Pre-imported `parrot.bots.flows.flow.definition` in `parrot/bots/flows/core/checkpoint/__init__.py` before `.checkpointer` to break the cold-start circular import, replaced the `asyncio.sleep(0)` spin-loop in `_run_until_b_checkpointed` with a deadline-bounded `asyncio.sleep(0.01)` loop with early task-termination detection, and added `test_execution_plan_imports_cleanly_in_fresh_process` using `asyncio.create_subprocess_exec`. Verified 309 passed / 10 skipped across `tests/tools/execution_plan/` and `tests/flows/checkpoint/`, plus clean `ruff check` and `black --check`.

**Deviations from spec**: Used `async def` + `asyncio.create_subprocess_exec` for `test_execution_plan_imports_cleanly_in_fresh_process` instead of sync `subprocess.run` to match module-level `pytestmark = pytest.mark.asyncio` and AI-Parrot async-first conventions.
