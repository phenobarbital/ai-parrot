# TASK-5812: DreamScheduler — one lease-guarded loop per agent over every tenant scope

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5808, TASK-5809, TASK-5810
**Assigned-to**: unassigned

---

## Context

FEAT-390's `DreamScheduler` drives ONE runner over ONE state file and uses JSON flags as a lock,
so two gunicorn workers both run cycles (spec §1, defect 4). This task implements the scheduler
half of spec **Module 4**: the scheduler takes a `runner_factory` (tenant → runner for that
scope), the `BrainRegistry` (TASK-5808) and a `SchedulerLease` (TASK-5810). Only the lease holder
runs cycles; others stay on standby and retry every `DreamConfig.lease_retry_seconds`
(TASK-5809). Each wake-up the holder visits every known scope whose `next_due` has passed, in
sequence, each with its own `tenants/<tenant_id>/dream_state.json`. The `running` /
`running_since` flags stay in the state file as crash evidence only — they no longer decide who
runs (spec §2 "One scheduler per agent").

**The constructor change is breaking** (spec §3 M4). Its only caller outside tests was
`LongTermMemoryMixin`, which FEAT-892 already removed (verified: no `brains` path or
`DreamScheduler(` call remains under `packages/*/src`). Two test files still call the old
constructor and are updated here: `tests/memory/dream/test_scheduler.py` and
`tests/memory/dream/test_integration.py::test_dream_end_to_end` (the latter was migrated by
FEAT-892 and is not in this spec's Validation Contract, but it must keep passing).

---

## Scope

- Rewrite `DreamScheduler` in `scheduler.py` for the new constructor, lease, standby, per-scope
  state, `run_now(tenant_id=None) -> list[DreamCycleReport]`, plus `RunnerFactory`,
  `state_path()`, `read_state()` and `lease_held` (the admin toolkit's status view reads them).
- Port `tests/memory/dream/test_scheduler.py` to the new constructor and add the spec's M4
  scheduler tests.
- Update the one `DreamScheduler(...)` call in `tests/memory/dream/test_integration.py`.

**NOT in scope**:
- The lease itself (TASK-5810), scope validation (TASK-5808), runner behaviour (TASK-5811).
- Building runners — the `BrainService` (TASK-5813) owns the factory; the scheduler only calls it.
- Exports in `parrot/memory/dream/__init__.py` (TASK-5813).
- Multi-host scheduling (unsupported, spec §7).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/scheduler.py` | MODIFY | New constructor, lease/standby, per-scope state, `run_now(tenant_id)` |
| `tests/memory/dream/test_scheduler.py` | MODIFY | Port to the new constructor; add M4 scheduler tests |
| `tests/memory/dream/test_integration.py` | MODIFY | `test_dream_end_to_end` uses the new constructor |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01). `scheduler.py` is unchanged since `58ec71d179`.

### Verified Imports
```python
from parrot.memory.dream.models import DreamConfig, DreamCycleReport, DreamState, load_state, save_state  # models.py:58, :103, :29, :150, :132
from parrot.memory.dream.runner import DreamCycleRunner                                     # runner.py:71
from parrot.memory.dream.scope import STATE_FILENAME, LOCK_FILENAME, TENANTS_DIRNAME, BrainRegistry, scope_dir  # created by TASK-5808
from parrot.memory.dream.lease import SchedulerLease                                        # created by TASK-5810
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/scheduler.py (CURRENT — being replaced)
from .models import DreamConfig, DreamCycleReport, DreamState, load_state, save_state       # :18
from .runner import DreamCycleRunner                                                        # :19
class DreamScheduler:                                                                       # :24
    def __init__(self, runner, state_path: Path, interval_hours: float = 24.0, config=None) # :38
    async def start(self) -> None                                                           # :57  (runs a catch-up cycle INLINE; replaced)
    async def stop(self) -> None                                                            # :109
    async def run_now(self) -> DreamCycleReport                                             # :122
    async def _run_locked_cycle(self) -> DreamCycleReport                                   # :154 <- port its body into _run_scope
    async def _loop(self) -> None                                                           # :214
    @staticmethod def _seconds_until_due(state, now) -> float                               # :236

# packages/ai-parrot/src/parrot/memory/dream/models.py
class DreamState(BaseModel):  # :29  agent_id, last_run, next_due, interval_hours, running, running_since, cycles_completed, ...
class DreamConfig:            # startup_jitter_seconds: int = 60 (:83), failure_backoff_divisor: int = 4 (:84),
                              # lease_retry_seconds: int = 300 (added by TASK-5809, ge=1)
class DreamCycleReport:       # started_at, finished_at, aborted, abort_reason, tenant_id (TASK-5809), ...
def save_state(state, path) -> None              # :132 (atomic; mkdirs parent)
def load_state(path, agent_id: str) -> DreamState  # :150 (never raises; fresh state when missing)

# TASK-5808 (scope.py)
class BrainRegistry:
    brain_root: Path; agent_id: str
    def get(self, tenant_id: str) -> BrainStore
    def known_tenants(self) -> list[str]          # sorted, valid names only
def scope_dir(brain_root: Path, tenant_id: str) -> Path   # raises ValueError; creates nothing

# TASK-5810 (lease.py)
class SchedulerLease:
    def try_acquire(self) -> bool   # idempotent for the holder, never blocks
    def release(self) -> None       # idempotent
    held: bool                      # property

# tests/memory/dream/test_integration.py
        scheduler = DreamScheduler(runner, state_path, interval_hours=24)   # :54  <- the only call to update
        report = await scheduler.run_now()                                  # :55
```

### Does NOT Exist
- ~~`DreamScheduler(runner, state_path, ...)` after this task~~ — the old constructor is removed;
  do NOT keep a compatibility overload (spec: breaking change, sole caller already gone).
- ~~`DreamCycleRunner.tenant_id`~~ / ~~a public namespace accessor on the runner~~ — the scheduler
  must not read `runner._namespace`; the tenant comes from the scope it is visiting.
- ~~a registry/index file listing tenants~~ — `registry.known_tenants()` is the only source.
- ~~cross-process state locking~~ — only the lease holder ever writes state files; a standby never writes.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/scheduler.py", "action": "MODIFY"},
    {"path": "tests/memory/dream/test_scheduler.py", "action": "MODIFY"},
    {"path": "tests/memory/dream/test_integration.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/scheduler.py#DreamScheduler",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DreamState",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#load_state",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#save_state",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **`start()` never runs a cycle inline.** It acquires the lease (or not) and spawns ONE background
  task — the loop, or the standby retry — then returns. *Why*: `start()` is called from the agent's
  `configure()` (FEAT-892 mixin); FEAT-390 awaited a whole catch-up cycle (LLM calls) there. The
  catch-up now happens on the loop's first iteration, after the 0..`startup_jitter_seconds` jitter,
  and only when some scope is overdue.
- **`start()` is idempotent**: a second call while the task is alive does nothing.
- **Only the lease holder writes state files.** `stop()` persists cached states only while
  `self._lease.held`, then releases the lease. *Why*: a standby writing a state file would clobber
  the holder's watermark.
- **One cycle at a time per process** — guard `_run_scope` with an `asyncio.Lock`, because an
  administrator `run_now()` may race the loop on the same scope.
- **Wake-up interval**: sleep until the earliest cached `next_due`, but never longer than
  `lease_retry_seconds` — *why*: new tenant directories appear at runtime (the read path creates
  them) and must be discovered without a restart.
- **First run of a scope schedules only** (FEAT-390 semantics kept): a scope with `next_due is None`
  gets `now + interval` and no cycle.
- `run_now(tenant_id)` with an invalid tenant raises `ValueError` (from `scope_dir`) — the admin
  toolkit reports it. With no lease (another process holds it, after one `try_acquire()` attempt)
  it returns one aborted report per requested scope, `abort_reason="lease held by another process"`,
  `tenant_id` set.
- Never raise from the loop; cancellation propagates.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the whole contents of `scheduler.py` with the block below — *why*: almost every method
   changes; a clean rewrite is safer than line edits. Keep the module logger and the INFO cycle log.
2. Port the body of the old `_run_locked_cycle` (`scheduler.py:154-212`, read it before you
   replace the file) into `_run_scope`, keyed by tenant — *why*: the running flags, backoff and log
   line are proven behaviour; only the state source changes.
3. Complete the remaining FILL INs.
4. Rewrite `tests/memory/dream/test_scheduler.py`; update the integration test call.
5. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/scheduler.py` (MODIFY — full replacement)
```python
"""DreamScheduler — one lease-guarded loop per agent over every tenant scope (FEAT-889 M4).

Exactly one process per agent — the holder of the ``SchedulerLease`` on ``<brain_root>/dream.lock``
— runs dream cycles; the others stay on standby and retry every ``lease_retry_seconds``. Each scope
(``tenants/<tenant_id>/``) keeps its own ``dream_state.json``; ``running`` / ``running_since`` stay
there as crash evidence only.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .lease import SchedulerLease
from .models import DreamConfig, DreamCycleReport, DreamState, load_state, save_state
from .runner import DreamCycleRunner
from .scope import STATE_FILENAME, BrainRegistry, scope_dir

logger = logging.getLogger(__name__)

RunnerFactory = Callable[[str], DreamCycleRunner]  # tenant_id -> runner for that scope


class DreamScheduler:
    """Runs dream cycles for every scope of one agent, in the lease-holding process only."""

    def __init__(
        self,
        runner_factory: RunnerFactory,
        registry: BrainRegistry,
        lease: SchedulerLease,
        interval_hours: float = 24.0,
        config: DreamConfig | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self._runner_factory = runner_factory
        self._registry = registry
        self._lease = lease
        self._interval_hours = interval_hours
        self._config = config or DreamConfig()
        self._states: dict[str, DreamState] = {}
        self._task: asyncio.Task | None = None
        self._cycle_lock = asyncio.Lock()

    @property
    def lease_held(self) -> bool:
        """True when this process holds the scheduler lease."""
        return self._lease.held

    def state_path(self, tenant_id: str) -> Path:
        """``tenants/<tenant_id>/dream_state.json`` (raises ValueError for an invalid tenant)."""
        return scope_dir(self._registry.brain_root, tenant_id) / STATE_FILENAME

    def read_state(self, tenant_id: str) -> DreamState:
        """Load a scope's persisted state from disk (works in standby too; never cached)."""
        return load_state(self.state_path(tenant_id), agent_id=self._registry.agent_id)

    async def start(self) -> None:
        """Start the loop. Without the lease, stay on standby and retry. Idempotent; never runs a cycle inline."""
        if self._task is not None and not self._task.done():
            return
        agent = self._registry.agent_id
        if self._lease.try_acquire():
            self._task = asyncio.create_task(self._loop(catch_up=True), name=f"dream-{agent}")
        else:
            self.logger.info("DreamScheduler(%s): lease held elsewhere; standing by", agent)
            self._task = asyncio.create_task(self._standby(), name=f"dream-standby-{agent}")

    async def stop(self) -> None:
        """Cancel the loop, persist state, release the lease. Idempotent."""
        # FILL IN: cancel + await self._task (suppress CancelledError), set None; if self._lease.held,
        #   clear running/running_since on every cached state and save_state(state, state_path(t));
        #   then self._lease.release(). — bounded by "Only the lease holder writes state files".
        raise NotImplementedError

    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:
        """Run one cycle per requested scope (all known scopes when None).

        Returns an aborted report per scope when this process does not hold the lease.
        """
        # FILL IN: tenants = [tenant_id] (validate with self.state_path -> ValueError) or
        #   self._registry.known_tenants(); if not self._lease.try_acquire(): return aborted reports
        #   (abort_reason "lease held by another process", tenant_id set, started/finished = now);
        #   else [await self._run_scope(t) for t in tenants]. — bounded by spec §3 M4 run_now.
        raise NotImplementedError

    async def _standby(self) -> None:
        """Retry the lease every lease_retry_seconds; on success run the loop in this task."""
        while True:
            await asyncio.sleep(self._config.lease_retry_seconds)
            if self._lease.try_acquire():
                self.logger.info("DreamScheduler(%s): lease acquired; taking over", self._registry.agent_id)
                await self._loop(catch_up=True)
                return

    async def _loop(self, catch_up: bool = False) -> None:
        """Visit due scopes, sleep until the next wake-up, repeat. Never raises (cancellation propagates)."""
        # FILL IN: if catch_up and any known scope is overdue (read via _state_for), sleep
        #   random.uniform(0, startup_jitter_seconds) when > 0. Then loop: await _visit_due_scopes();
        #   await asyncio.sleep(self._seconds_until_next_wake(datetime.now(UTC))). Re-raise
        #   CancelledError; any other exception -> WARNING + asyncio.sleep(1). — bounded by FEAT-390 _loop (scheduler.py:214).
        raise NotImplementedError

    def _state_for(self, tenant_id: str) -> DreamState:
        """Cached state of a scope, loaded on first use with interval_hours applied."""
        # FILL IN: cache in self._states; on first load set state.interval_hours = self._interval_hours.
        raise NotImplementedError

    async def _visit_due_scopes(self) -> None:
        """Run every known scope whose next_due passed; schedule first-seen scopes one interval out."""
        # FILL IN: for t in registry.known_tenants(): next_due None -> now+interval, save_state;
        #   next_due <= now -> await self._run_scope(t). Sequential. — bounded by spec §2.
        raise NotImplementedError

    async def _run_scope(self, tenant_id: str) -> DreamCycleReport:
        """One cycle for one scope under self._cycle_lock (port of the FEAT-390 _run_locked_cycle)."""
        # FILL IN: port scheduler.py:154-212 — running flags + save, runner = self._runner_factory(tenant_id),
        #   report = await runner.run_cycle(state) (exception -> aborted report), set report.tenant_id
        #   when None, clear flags, reschedule (backoff interval/failure_backoff_divisor when aborted),
        #   save_state, INFO log incl. tenant. Never raises.
        raise NotImplementedError

    def _seconds_until_next_wake(self, now: datetime) -> float:
        """Seconds to the earliest cached next_due, capped at lease_retry_seconds, never negative."""
        # FILL IN — bounded by "Wake-up interval" in Implementation Notes.
        raise NotImplementedError
```
**Why this shape**: the constructor and `start/stop/run_now` signatures are fixed by spec §3 M4.
`state_path`, `read_state` and `lease_held` are read-only helpers for TASK-5813/5814; do not rename
them. `contextlib`, `random` and `timedelta` are imported for the FILL INs you port.

### `tests/memory/dream/test_scheduler.py` (MODIFY — rewrite)
```python
"""Unit tests for DreamScheduler (FEAT-889 M4; ported from TASK-1987)."""
import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from parrot.memory.dream import DreamConfig, DreamCycleReport, DreamScheduler, DreamState, load_state, save_state
from parrot.memory.dream.lease import SchedulerLease
from parrot.memory.dream.scope import LOCK_FILENAME, STATE_FILENAME, TENANTS_DIRNAME, BrainRegistry


class StubRunner:
    """Fake DreamCycleRunner: records the tenants it ran for; sets `ran` after each cycle."""
    # FILL IN: __init__(aborted=False) with self.tenants: list[str], self.ran = asyncio.Event();
    #   async run_cycle(state) -> DreamCycleReport(started_at/finished_at now, aborted=self.aborted).
    #   The factory passed to DreamScheduler is `lambda tenant: (runner.tenants.append(tenant), runner)[1]`
    #   or a small closure — any shape that records the tenant.


def _scope(root: Path, tenant: str, next_due: datetime | None = None) -> Path:
    """Create tenants/<tenant>/ (and its state file when next_due is given)."""
    # FILL IN


def _scheduler(root: Path, runner: StubRunner, **config) -> DreamScheduler:
    """DreamScheduler over BrainRegistry(root, "a1") and SchedulerLease(root / LOCK_FILENAME)."""
    # FILL IN: DreamConfig(startup_jitter_seconds=0, **config)
```
Tests to write (one function each; await background work with
`asyncio.wait_for(runner.ran.wait(), timeout=5)`, always `await sched.stop()` in a `finally`):
- `test_catchup_on_overdue_scope` — overdue scope runs once after `start()`.
- `test_first_run_schedules_only` — a scope without state gets `next_due` ≈ now+24h, no cycle.
- `test_start_idempotent` — two `start()` calls create one task (one cycle).
- `test_running_flag_is_crash_evidence_only` — a fresh `running=True` in the state file does not
  prevent the cycle.
- `test_run_now_all_known_scopes` / `test_run_now_single_scope` / `test_run_now_invalid_tenant_raises`.
- `test_run_now_without_lease_aborts` — another `SchedulerLease` on the same path holds it →
  aborted reports with `tenant_id` set, runner never called.
- `test_aborted_cycle_backs_off` — `next_due` ≈ now + 24/4 h for that scope.
- `test_stop_persists_state_and_releases_lease` — flags cleared on disk; a second lease can acquire.
- `test_scheduler_standby_takes_over` (spec §4) — `lease_retry_seconds=1`; a second lease holds the
  lock; `start()` stands by (no cycle); release the second lease; the overdue scope runs within 5 s
  and `sched.lease_held` is True.
- `test_scheduler_visits_due_scopes` (spec §4) — scopes `t1` overdue, `t2` future, `t3` no state:
  only `t1` runs; `t3`'s own state file now exists with `next_due` set; each scope keeps its own
  state file under `tenants/<t>/`.

### `tests/memory/dream/test_integration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '        scheduler = DreamScheduler(runner, state_path, interval_hours=24)' tests/memory/dream/test_integration.py)
# REPLACE lines :53-55 (`state_path = ...`, `scheduler = DreamScheduler(...)`, `report = await scheduler.run_now()`) with:
        registry = BrainRegistry(tmp_path / "brains", "test-agent")
        lease = SchedulerLease(tmp_path / "brains" / LOCK_FILENAME)
        scheduler = DreamScheduler(lambda tenant_id: runner, registry, lease, interval_hours=24)
        try:
            reports = await scheduler.run_now(namespace.tenant_id)
        finally:
            await scheduler.stop()
        report = reports[0]
# and add near the other imports at the top of the file:
from parrot.memory.dream.lease import SchedulerLease
from parrot.memory.dream.scope import LOCK_FILENAME, BrainRegistry
```
**Why**: the test keeps its real `brain` (not one from the registry) because it asserts the page
through `SQLiteWikiStore(brain.storage_dir / "wiki.db")`; only the scheduler wiring changes.

### FILL IN checklist
- [ ] `scheduler.py` — `stop`, `run_now`, `_loop`, `_state_for`, `_visit_due_scopes`, `_run_scope`, `_seconds_until_next_wake`
- [ ] `test_scheduler.py` — helpers + twelve tests
- [ ] `test_integration.py` — scheduler wiring + imports

---

## Acceptance Criteria

- [ ] With two processes (or two leases) on one brain root, exactly one runs cycles; when it exits,
      the other takes over within `lease_retry_seconds` (spec §5).
- [ ] Only scopes whose `next_due` passed run; each keeps its own `tenants/<t>/dream_state.json`.
- [ ] `start()` is idempotent and returns without running a cycle inline; `stop()` is idempotent
      and releases the lease.
- [ ] A standby process never writes a state file.
- [ ] `tests/memory/dream/test_integration.py` passes.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest tests/memory/dream/test_scheduler.py -q`
- `pytest tests/memory/dream/test_integration.py -q`

---

## Test Specification

See the test list under the `test_scheduler.py` block. All tests are offline (stub runner, temp
directories); the standby test sleeps about one second by design.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 One scheduler per agent, §3 Module 4, §7)
3. **Check dependencies** — TASK-5808, TASK-5809 and TASK-5810 must be `done`
4. **Verify the Codebase Contract** — including the TASK-5808/5809/5810 symbols in your worktree
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5812 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: Lease-guarded multi-scope DreamScheduler. Review fix 2bbe94783d: a removed scope caused a zero-sleep spin, stop() released the lease during an in-flight run_now(), and cached states survived release. These follow from the task blueprint, so no model feedback was filed. Regression tests added; 99 dream tests green. Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 450s · Tokens: n/a

**Deviations from spec**: The wake-up interval ignores cached scopes that no longer exist on disk, and stop() waits on the cycle lock; both are stricter than the blueprint.
