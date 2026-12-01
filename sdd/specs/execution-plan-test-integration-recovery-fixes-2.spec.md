---
type: feature
base_branch: dev
projects: [core]
tags: [execution-plan, flows, checkpoint, recovery]
docs:
  policy: none
---

# Feature Specification: Execution Plan Recovery Test & Checkpoint Import Cycle Fix

**Feature ID**: FEAT-926
**Date**: 2026-12-01
**Author**: Antigravity
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve `issue:ca325f05ae53`. Although `FEAT-789` (`TASK-5102`, PR #1920, commit `b6db87d172`) fixed the original artifact-versioning defect in `PlanToolNode._store` and `PlanMemoryBinding.restore`, running `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py::test_fresh_process_recovery_chain` on a clean `dev` checkout still fails deterministically for two reasons:

1. **Standalone import circular dependency**: Running `pytest packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` directly imports `parrot.tools.execution_plan` before `parrot.bots.flows.flow`. That loads `parrot.bots.flows.core.checkpoint/__init__.py` → `checkpointer.py` → `model.py` → `parrot.bots.flows.flow.definition` → `flow/__init__.py` → `flow.py` → `from ..core.checkpoint.checkpointer import FlowCheckpointer` while `checkpointer.py` is still partially initialized, aborting test collection with `ImportError`.
2. **Event-loop starvation in `_run_until_b_checkpointed`**: Even when `parrot.bots.flows.flow` is pre-imported, `test_fresh_process_recovery_chain` fails with `AssertionError: B was not checkpointed before the bounded interruption`. With `TaskMemoryRuntime` enabled, `PlanToolNode._store` persists artifacts through `asyncio.to_thread`. When `soft_timeout=0.05` returns before node `b` completes, `_run_until_b_checkpointed` executes 200 tight iterations of synchronous msgpack + Pydantic decoding (`await proc.store.latest(run_id)`) followed by `await asyncio.sleep(0)`. Under `uvloop`, `asyncio.sleep(0)` re-queues without yielding cleanly to worker-thread wakeups, starving node `b` for the entire 200-iteration loop.

### Goals

- Break the import-order circular dependency in `parrot.bots.flows.core.checkpoint` so importing `parrot.tools.execution_plan` or `parrot.bots.flows.core.checkpoint` in a fresh Python interpreter succeeds cleanly without pre-importing `parrot.bots.flows.flow`.
- Preserve all existing exports, eager `@register_node` side effects, and monkeypatchable attributes on `parrot.bots.flows.flow.flow` (such as `get_checkpoint_store` and `FlowCheckpointer`).
- Replace the `asyncio.sleep(0)` polling spin-loop in `_run_until_b_checkpointed` with a bounded wall-clock deadline using `await asyncio.sleep(0.01)` and early failure detection if the background plan task terminates before node `b` is checkpointed.
- Add regression coverage proving cold-start import of `parrot.tools.execution_plan.ExecutionPlanToolkit` succeeds without `ImportError`.

### Non-Goals (explicitly out of scope)

- Changing `AgentsFlow` execution semantics, `FlowCheckpointer` persistence behavior, or `PlanMemoryBinding` restore rules.
- Refactoring `parrot/bots/flows/flow/__init__.py` into lazy imports (which could affect eager `@register_node` registration).
- Modifying other test files outside `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:e0623351ccbd7f0c4df1495f2caeb8ae7cc3b4305b59951df268275beeb72eaa evaluation_digest=sha256:de2ba6a1d0b5af3c265876f14027e7c9cb44224d523812855f4c1909a36fb59f rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Two minimal, surgical changes resolve both failures without altering runtime execution semantics:

1. **Checkpoint package import ordering (`packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py`)**:
   Import `parrot.bots.flows.flow.definition` at the top of `checkpoint/__init__.py` **before** importing `.checkpointer` or `.model`. At that point `parrot.bots.flows.core.checkpoint` is already in `sys.modules` and neither `checkpointer.py` nor `model.py` has started executing. Therefore:
   - If the caller imports `parrot.tools.execution_plan` or `parrot.bots.flows.core.checkpoint` first, `flow/__init__.py` → `flow.py` initializes `checkpointer.py` → `model.py` → `flow.definition` (which is pure Pydantic with zero `parrot` imports, and `parrot.bots.flows.flow` is already in `sys.modules`), completing every module without a partial-module cycle.
   - If the caller imports `parrot.bots.flows.flow` first, `flow.py` enters `checkpoint/__init__.py`, `parrot.bots.flows.flow` is already in `sys.modules`, `flow.definition` loads immediately, and `checkpointer.py` + `model.py` initialize cleanly as before.

2. **Deadline-bounded async wait in `_run_until_b_checkpointed` (`packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py`)**:
   Replace `for _ in range(200): ... await asyncio.sleep(0)` with a monotonic wall-clock loop (`timeout: float = 5.0`) that sleeps `0.01` seconds between polls so `uvloop` services `asyncio.to_thread` completions promptly. If `proc.toolkit._run_tasks.get(run_id)` finishes unexpectedly before `"b"` is recorded in `checkpoint.context.completion_order`, fail fast with an explicit `AssertionError` citing the task exception.
   Also add a subprocess regression test (`test_execution_plan_imports_cleanly_in_fresh_process`) that invokes `sys.executable -c "from parrot.tools.execution_plan import ExecutionPlanToolkit"` so any future circular import is caught immediately.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.bots.flows.core.checkpoint` | package init ordering | Pre-imports `parrot.bots.flows.flow.definition` before `.checkpointer` |
| `parrot.bots.flows.flow.flow` | untouched consumer | Retains all top-level imports (`FlowCheckpointer`, `get_checkpoint_store`, etc.) |
| `test_integration_recovery.py` | test helper + regression test | Yields cleanly to `uvloop` worker-thread completions and verifies cold-start import |

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Checkpoint import-cycle guard & recovery test fix | no | 1-line package import ordering in `checkpoint/__init__.py` + deadline wait & subprocess import test in `test_integration_recovery.py` | Single small bugfix task executed directly in SDD fix lane |

### Module 1: Checkpoint import-cycle guard & recovery test fix

- **Paths**:
  - `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py`
  - `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py`
- **Responsibility**: Eliminate the cold-start circular import between `core.checkpoint` and `flow.flow`, and make `_run_until_b_checkpointed` yield properly to `uvloop` worker-thread completions.
- **Depends on**: Existing `parrot.bots.flows.flow.definition`, `parrot.tools.execution_plan`, `TaskMemoryRuntime`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py  (modifies :8)
  # Ensure parrot.bots.flows.flow initializes before checkpointer.py enters model.py.
  import parrot.bots.flows.flow.definition  # noqa: F401
  from .checkpointer import FlowCheckpointer

  # packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py  (modifies :70)
  async def _run_until_b_checkpointed(proc: Process, *, timeout: float = 5.0) -> str:
      """Interrupt a chain only after B is recorded in a checkpoint."""

  def test_execution_plan_imports_cleanly_in_fresh_process() -> None:
      """Importing ExecutionPlanToolkit in a fresh interpreter must not hit a circular import."""
  ```

---

## 4. Test Specification

### Unit & Integration Tests

| Test | Module | Description |
|---|---|---|
| `test_fresh_process_recovery_chain` | `test_integration_recovery.py` | Runs cleanly standalone under `uvloop`, checkpoints B, refuses cross-process resume, resumes only C on same-process identity |
| `test_execution_plan_imports_cleanly_in_fresh_process` | `test_integration_recovery.py` | Cold-start subprocess imports `ExecutionPlanToolkit` and `FlowCheckpointer` without `ImportError` |
| Existing recovery & checkpoint tests | `test_integration_recovery.py`, `test_store_versions_without_session.py`, `test_checkpoint_resume.py`, `test_checkpointer.py` | All remain green with zero regressions |

### Validation Contract

tests:
  - packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py
  - packages/ai-parrot/tests/tools/execution_plan/test_store_versions_without_session.py
  - packages/ai-parrot/tests/tools/execution_plan/test_checkpoint_resume.py
  - packages/ai-parrot/tests/flows/checkpoint/test_checkpointer.py
markers:

---

## 5. Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py -v` collects and passes standalone without pre-importing `parrot.bots.flows.flow`, including `test_fresh_process_recovery_chain` and `test_execution_plan_imports_cleanly_in_fresh_process`.
- [ ] Cold-start imports of `parrot.tools.execution_plan`, `parrot.bots.flows.core.checkpoint`, `parrot.bots.flows.core.checkpoint.checkpointer`, and `parrot.bots.flows.flow` all succeed in fresh Python processes.
- [ ] `pytest packages/ai-parrot/tests/tools/execution_plan/test_store_versions_without_session.py packages/ai-parrot/tests/tools/execution_plan/test_checkpoint_resume.py packages/ai-parrot/tests/flows/checkpoint/test_checkpointer.py -q` passes.
- [ ] `ruff check` and `black --check` pass on both modified files.

---

## 6. Codebase Contract

Verified against `02ee292eee4c2841408df090f1c36d3c4d64f031`.

### Verified Imports

```python
import parrot.bots.flows.flow.definition  # verified: packages/ai-parrot/src/parrot/bots/flows/flow/definition.py:1
from parrot.bots.flows.core.checkpoint.checkpointer import FlowCheckpointer  # verified: packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/checkpointer.py:1
from parrot.bots.flows.core.checkpoint.model import FlowCheckpoint  # verified: packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/model.py:113
from parrot.tools.execution_plan import ExecutionPlanToolkit, PlanRecoveryConfig  # verified: packages/ai-parrot/src/parrot/tools/execution_plan/__init__.py:33
```

### Existing Signatures

```python
# packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py:8
from .checkpointer import FlowCheckpointer

# packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py:70
async def _run_until_b_checkpointed(proc: Process) -> str:
```

### Does NOT Exist (Anti-Hallucination)

- No `checkpoint.wait_for_node()` helper on `SerializingFakeCheckpointStore` — callers poll `await proc.store.latest(run_id)`.
- No `lazy_import` configuration option on `parrot.bots.flows.flow`.

### Edit Sites (Blueprint Anchors)

Verified against: `02ee292eee4c2841408df090f1c36d3c4d64f031`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py` | MODIFY | `from .checkpointer import FlowCheckpointer` | `packages/ai-parrot/src/parrot/bots/flows/core/checkpoint/__init__.py:8` | 1 |
| `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py` | MODIFY | `async def _run_until_b_checkpointed(proc: Process) -> str:` | `packages/ai-parrot/tests/tools/execution_plan/test_integration_recovery.py:70` | 1 |

---

## 7. Implementation Notes & Constraints

- Implement inside the feature worktree provisioned by `parrot sdd worktree ensure --slug execution-plan-test-integration-recovery-fixes-2 --feature-id FEAT-926`.
- Run tests from the worktree with `PYTHONPATH="<worktree>/packages/ai-parrot/src"` so the shared venv imports the worktree's package sources.
- Worktree strategy: single feature worktree, single atomic task.

---

## Consequences

<!-- decision-audit: input_digest=sha256:e0623351ccbd7f0c4df1495f2caeb8ae7cc3b4305b59951df268275beeb72eaa evaluation_digest=sha256:de2ba6a1d0b5af3c265876f14027e7c9cb44224d523812855f4c1909a36fb59f rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/execution-plan-test-integration-recovery-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: flows
- Unmapped tags: checkpoint, execution-plan, recovery
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "flows"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "checkpoint",
      "execution-plan",
      "recovery"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/execution-plan-test-integration-recovery-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:de2ba6a1d0b5af3c265876f14027e7c9cb44224d523812855f4c1909a36fb59f",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:e0623351ccbd7f0c4df1495f2caeb8ae7cc3b4305b59951df268275beeb72eaa",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. Both root causes were independently reproduced on `dev` (`02ee292eee4c`).

---

## 9. Design Research Cross-Check

Skipped optional design research: bounded two-file bugfix (import-cycle ordering + async test wait loop) with deterministic local reproduction.

---

## 10. Documentation

- **Policy**: `none` (bugfix + test reliability fix; no public API changes).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Antigravity | Initial spec for FEAT-926 resolving `issue:ca325f05ae53` |
