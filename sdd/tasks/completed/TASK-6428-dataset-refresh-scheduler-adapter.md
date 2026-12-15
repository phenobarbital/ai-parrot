# TASK-6428: Install the dataset refresh scheduler lifecycle adapter

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6419, TASK-6422
**Assigned-to**: unassigned

## Context

Complete M5 using one stable process-local five-second code job. Ordered aiohttp hooks are necessary because cleanup contexts start before the scheduler.

## Scope

**Ladder**: R7 · reuses `SchedulerManager.register_object_schedules` at `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`; no process-local code job, no removal of one, no dataset refresh adapter (N5) · est. 120 LOC

- Create DatasetRefreshScheduler with the exact constructor/install/start/refresh_due/stop interfaces.
- install requires scheduler.app is app, appends startup after scheduler setup and prepends shutdown before scheduler stop; never use cleanup_ctx.
- start requires a running scheduler, is idempotent after success, rejects an existing job-ID collision before registration, and rejects registration count other than one.
- Register with coordinated=False using the stable auto_{name}_refresh_due ID and @schedule interval seconds=5.
- stop removes only the owned job/record, drains service work and tolerates a stopped scheduler. Do not close borrowed scheduler or Redis; support headless start/stop and dynamic bindings.

**NOT in scope**: No global discovery, automatic service creation, per-dataset timer, agents/LLMs, new backend or dependency.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | CREATE | Scoped deliverable described above |
| `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` | MODIFY | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import logging
from aiohttp import web
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule
from parrot.tools.dataset_manager.refresh import DatasetRefreshService
# Created by this task; test-only import after the adapter module exists.
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler
import pytest
# Refresh module imports in blueprints are supplied by this task or the named predecessors.
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:255`: `class SchedulerManager()`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#ScheduleType` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:91`: `class ScheduleType(Enum)`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.register_object_schedules` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:806`: `def register_object_schedules(self, obj: Any, name: str) -> int`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.setup` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1398`: `def setup(self, app: web.Application) -> web.Application`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1317`: `async def start_headless(self, *, dsn: Optional[str]=None, use_redis: bool=False, register_listeners: bool=True, coordination: Optional[str]=None) -> None`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.stop_headless` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1359`: `async def stop_headless(self, *, wait: bool=True) -> None`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#schedule` — `packages/ai-parrot-server/src/parrot/scheduler/manager.py:50`: `def schedule(schedule_type: ScheduleType=ScheduleType.DAILY, *, success_callback: Optional[Callable]=None, send_result: Optional[Dict[str, Any]]=None, callbacks: Optional[List[Dict[str, Any]]]=None, **schedule_config)`.

### Does NOT Exist

- DatasetRefreshScheduler and scheduler/dataset_refresh.py are absent; unregister/coordinated=False are predecessor outputs.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#ScheduleType",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.register_object_schedules",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.setup",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.stop_headless",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#schedule"
  ]
}
```

## Implementation Notes

Consumes local registration/unregister and serializes scheduler test edits after TASK-6419; consumes run_due/close from DatasetRefreshService in TASK-6422.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` (CREATE)

```python
"""Application lifecycle adapter for process-local dataset refresh polling."""
from __future__ import annotations
import logging
from aiohttp import web
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule
from parrot.tools.dataset_manager.refresh import DatasetRefreshService

class DatasetRefreshScheduler:
    """Borrow an existing scheduler and service; own only one polling job."""
    def __init__(self, service: DatasetRefreshService, scheduler: SchedulerManager, *, name: str) -> None:
        """Store borrowed resources and a stable application-unique name."""
        self.logger = logging.getLogger(__name__)
        self.service = service
        self.scheduler = scheduler
        self.name = name
        # FILL IN: private idempotency/ownership state; no constructor tasks; AC14.
    def install(self, app: web.Application) -> None:
        """Attach ordered lifecycle hooks after scheduler.setup(app)."""
        # FILL IN: app identity guard, async app-argument callbacks, startup append
        # and shutdown insert(0); support duplicate installation safely; AC14.
    async def start(self) -> None:
        """Register one stable process-local polling job on a running scheduler."""
        # FILL IN: running/idempotency/collision checks, coordinated=False,
        # registration count==1 and partial-start owned cleanup; AC14, AC18.
    @schedule(ScheduleType.INTERVAL, seconds=5)
    async def refresh_due(self) -> None:
        """Dispatch due bindings without awaiting their source fetches."""
        await self.service.run_due()
    async def stop(self) -> None:
        """Remove the owned polling job and drain the service, leaving borrowed resources open."""
        # FILL IN: idempotent ownership-aware removal plus service.close in finally;
        # already-stopped scheduler and partial-start cases; AC14.
```

**Why**: Explicit hook order guarantees scheduler availability on start and stops claims before scheduler shutdown; owned-job checks prevent collisions.

### `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py` (MODIFY)

```python
# MODIFY after `class TestProcessLocalSchedules:` supplied by TASK-6419.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

from aiohttp import web
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler

class TestDatasetRefreshScheduler:
    """Real aiohttp lifecycle order and scheduler ownership."""
    @pytest.mark.asyncio
    async def test_install_orders_real_application_hooks(self) -> None:
        """The scheduler starts first and the adapter stops first."""
        # FILL IN: real web.Application startup/shutdown with recording service,
        # verify hook order, one stable local job and borrowed resources; AC14.
    # FILL IN: before-setup rejection, duplicate start/stop, collision/count failure,
    # headless host, stopped scheduler, dynamic bindings and no constructor tasks.
    # FILL IN: more than three store-error polls keep job enabled; AC18.
```

**Why**: A real aiohttp app catches cleanup-context ordering errors that hand-called callbacks would conceal.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] One stable job fires in every worker; slow fetches and repeated store failures do not disable polling.
- [ ] Correct hook order on real aiohttp app; install-before-setup and job collisions fail clearly.
- [ ] Repeated start/stop and partial start leave unrelated jobs, scheduler and Redis intact.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_dataset_refresh.py -q`

## Test Specification

Combine a recording fake service with the actual scheduler/app lifecycle, plus a service outage integration case. Assert no replacement of preexisting colliding jobs and correct cleanup after failed registration.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6428
- Feature: datasetmanager-background-refresh
- Implementation SHA: 8f3dda0b55a3f32e14fb3e342f3d50b1f66321d0
- Closed at (UTC): 2026-12-14T22:11:39+00:00
- Fix commits: 8f3dda0b55a3f32e14fb3e342f3d50b1f66321d0

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen→glm · Backend: nova · Model: qwen.qwen3-coder-next/zai.glm-4.7-flash · Attempts: 3 · Duration: 18m (+orchestrator fix) · Tokens: 12.4M in / 32k out |
