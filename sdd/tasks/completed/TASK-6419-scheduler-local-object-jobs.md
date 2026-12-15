# TASK-6419: Support process-local scheduler object jobs and owned removal

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement the independent existing-scheduler extension from M5. A cluster-claimed polling fire cannot refresh bindings that only another worker owns.

## Scope

**Ladder**: R7 · reuses `SchedulerManager.register_object_schedules` at `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`; no process-local code job, no removal of one, no dataset refresh adapter (N5) · est. 120 LOC

- Add the keyword-only coordinated: bool = True parameter without changing default job behavior.
- Configure local AsyncIOExecutor alongside the existing coordinated default; select it only for coordinated=False.
- Add unregister_object_schedules(name) matching records by target_name, remove only owned jobs/records, and tolerate already missing jobs or a stopped scheduler.
- Update docstrings and test the behavior using a coordinator denying every claim.

**NOT in scope**: DatasetRefreshScheduler and service lifecycle are separate; no scheduler framework, dependency, lockfile or global scheduling change.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` | CREATE | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from typing import Any
from apscheduler.executors.asyncio import AsyncIOExecutor
from apscheduler.jobstores.base import JobLookupError
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule
import pytest
import asyncio
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:255`: `class SchedulerManager()`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.register_object_schedules` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`: `def register_object_schedules(self, obj: Any, name: str) -> int`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#schedule` — `packages/ai-parrot-server/src/parrot/scheduler/manager.py:50`: `def schedule(schedule_type: ScheduleType=ScheduleType.DAILY, *, success_callback: Optional[Callable]=None, send_result: Optional[Dict[str, Any]]=None, callbacks: Optional[List[Dict[str, Any]]]=None, **schedule_config)`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/coordination.py#CoordinatedAsyncIOExecutor` — `packages/ai-parrot-server/src/parrot/scheduler/coordination.py:197`: `class CoordinatedAsyncIOExecutor(AsyncIOExecutor)`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/coordination.py#RedisFireCoordinator.claim` — `packages/ai-parrot-server/src/parrot/scheduler/coordination.py:124`: `async def claim(self, job_id: str, run_time: datetime) -> bool`.

### Does NOT Exist

- SchedulerManager.unregister_object_schedules and the coordinated keyword do not exist on the authoring base.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.register_object_schedules",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#schedule",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/coordination.py#CoordinatedAsyncIOExecutor",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/coordination.py#RedisFireCoordinator.claim"
  ]
}
```

## Implementation Notes

No dependency: modifies scheduler/base.py and creates scheduler/test_dataset_refresh.py using the existing schedule decorator; no refresh service is imported.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot-server/src/parrot/scheduler/base.py` (MODIFY)

```python
# MODIFY at `        executors = {"default": CoordinatedAsyncIOExecutor(on_unavailable=self._on_coordination_unavailable)}`
# verified: packages/ai-parrot-server/src/parrot/scheduler/base.py:290; exact-line occurrences: 1

executors = {
    "default": CoordinatedAsyncIOExecutor(on_unavailable=self._on_coordination_unavailable),
    "local": AsyncIOExecutor(),
}
# MODIFY at `    def register_object_schedules(self, obj: Any, name: str) -> int:`
# verified: packages/ai-parrot-server/src/parrot/scheduler/base.py:806; exact-line occurrences: 1

def register_object_schedules(self, obj: Any, name: str, *, coordinated: bool = True) -> int:
    """Register code jobs, optionally running each fire on every worker."""
    # FILL IN: retain existing registration loop; add executor="default" if
    # coordinated else "local" to add_job. Preserve IDs and count/error behavior.

def unregister_object_schedules(self, name: str) -> int:
    """Remove this target's code jobs and records, returning the removed count."""
    # FILL IN: target_name ownership, missing-job tolerance and record cleanup; AC14, AC18.
```

**Why**: The existing coordinated executor stays the default; name ownership prevents shutdown from deleting another service’s jobs.

### `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` (CREATE)

```python
"""Process-local object schedules and dataset refresh adapter tests."""
import asyncio
import pytest
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule

class TestProcessLocalSchedules:
    """Exercise the actual executor routing and owned removal."""
    @pytest.mark.asyncio
    async def test_uncoordinated_job_bypasses_denied_claim(self) -> None:
        """A local job fires while the default coordinated job is denied."""
        # FILL IN: start isolated scheduler, deny claims, wait on event/barrier,
        # assert local firing/default suppression, stop scheduler in finally; AC18.
    # FILL IN: exact target-name removal, unrelated records, absent jobs and stopped scheduler.
```

**Why**: The test uses the real executor choice, so merely setting a flag cannot satisfy the contract.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/scheduler/base.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Default jobs remain coordinated; local jobs run despite denied claims.
- [ ] Unregister removes only the named object’s records/jobs and is safe after scheduler stop.
- [ ] Existing scheduler coordination, lifecycle and registry regressions pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py::TestProcessLocalSchedules -q`
- `pytest packages/ai-parrot-server/tests/scheduler/test_coordination.py packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py packages/ai-parrot-server/tests/scheduler/test_base_registry.py -q`

## Test Specification

Use a deterministic event for one local fire; assert the denied default never runs. Inspect remaining job IDs and _code_jobs, including overlapping name prefixes and repeated removal.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6419
- Feature: datasetmanager-background-refresh
- Implementation SHA: 0e47794bfe0142f585eca03cf14ec812c1761075
- Closed at (UTC): 2026-12-14T18:35:37+00:00
- Fix commits: 0e47794bfe0142f585eca03cf14ec812c1761075

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 235.7s · Tokens: 3007612 in / 14847 out |
