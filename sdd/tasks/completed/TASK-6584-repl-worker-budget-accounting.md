# TASK-6584: ReplWorkerBudget, ReplSessionKey and WorkerPool slot accounting

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6583
**Assigned-to**: unassigned

---

## Context

Spec §2 **B**, §2 **Data Models** (slot accounting), §3 **Module 3** (first half), AC3/AC6. Stage B needs a
process-wide, nonblocking admission budget shared by every registry AND every private pool, plus per-pool accounting
that counts starting, virgin, assigned and retiring slots until confirmed exit. This task creates
`repl_worker/registry.py` with `ReplSessionKey` and `ReplWorkerBudget` and rewires `WorkerPool` admission onto them,
with an injectable monotonic clock. `ReplPoolRegistry` itself is TASK-6585.

---

## Scope

**Ladder**: M3 · R7 · reuses `acquire` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:527` · est. ~110 of M3's 290 LOC

- Create `registry.py` with:
  - `ReplSessionKey(BaseModel, frozen=True)` — fields `agent, tenant, principal, login, conversation`, each a validated
    nonempty string. Never serialized into telemetry or worker messages: override `__repr__`/`__str__` to a redacted form.
  - `ReplWorkerBudget` — process-local nonblocking admission: a `threading.Lock`-guarded counter (one registry per app
    loop may exist, so the process counter is shared across loops); `reserve(limit)` raises `WorkerPoolExhaustedError`
    immediately at `limit`; `release()` returns one reservation (never below zero — log an ERROR instead).
  - a module-private process budget instance `_PROCESS_BUDGET`.
- `WorkerPool.__init__(..., *, clock: Callable[[], float] = time.monotonic)`: replace every `time.monotonic()` in the
  pool (8 occurrences) with `self._clock()` so tests drive TTL and restart windows with a fake clock.
- Admission: reserve BOTH the pool's local cap (its effective ceiling) and the process cap atomically before any
  spawn — the process cap is `PYTHON_REPL_MAX_WORKERS` resolved through the auto ceiling, independent of agent
  overrides; roll the local reservation back if the process reservation fails. Release a reservation only after
  confirmed exit (after `kill()`/`retire()` returned) or after a failed creation. Retiring workers keep their slots.
- Short critical sections with no I/O; prefer demand over speculative refill; a ready spare is consumed exactly once;
  demand may claim an unpublished refill reservation before its spawn starts (once starting it counts against capacity).
  Refill single-flight after consumption when memory and slots permit; never refill from the idle sweep.
- Under host-memory pressure evict spares first, then eligible idle sessions (no active borrow — TASK-6583's
  `_borrows`); active borrows are never evicted by normal eviction. `release()` stamps idle time only after the final
  borrow. Restarts stay bounded by the existing restart policy (`_record_restart`); user code is never replayed.
- Keep `WorkerPoolExhaustedError` immediate at the ceiling (decision `worker-admission`, TASK-1942 contract).

**NOT in scope**: `ReplPoolRegistry`, leases, identities (TASK-6585); telemetry (TASK-6589).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | CREATE | `ReplSessionKey`, `ReplWorkerBudget`, private process budget |
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | Injected clock, atomic two-cap reservations, slot accounting |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Admission races with a fake clock and barriers |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, Field                                   # pydantic v2 (packages/ai-parrot/pyproject.toml:54)
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError  # verified: pool.py:102,110; re-exported __init__.py:17
from parrot.tools.repl_worker.protocol import WorkerConfig             # verified: protocol.py:837
from parrot import conf   # conf.PYTHON_REPL_MAX_WORKERS (verified: conf.py:438) — import lazily, as pythonrepl.py:125 does
from typing import Callable  # NEW in pool.py (it imports only Any, Optional from typing today)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
class WorkerPoolExhaustedError(RuntimeError):                          # :102
class WorkerPool:                                                       # :110
    def __init__(self, config=None, output_dir=None, repl_kwargs=None,
                 executor: Optional[concurrent.futures.Executor] = None):   # :113 (executor param :118)
    @staticmethod
    def _effective_ceiling(config: WorkerConfig) -> int:                # :213
    async def _spawn_handle(self) -> WorkerHandle:                      # :240
    async def _top_up_prewarmed(self) -> None:                          # :247
    async def _evict_idle(self) -> None:                                # :364
    async def _evict_under_pressure(self) -> None:                      # :397
    def _record_restart(self, session_id: str, dead: WorkerHandle) -> None:   # :468
    async def acquire(self, session_id: str) -> WorkerHandle:           # :527
    async def release(self, session_id: str) -> None:                   # :607
    time.monotonic() call sites: :151, :372, :485, :519, :545, :549, :600, :615   (8)
    self._borrows / self._retire_on_release / retire_session            # created by TASK-6583
# existing tests that must keep passing: test_pool.py:297 test_shutdown_while_spare_is_booting_kills_it,
#   :335 test_ceiling_not_exceeded_while_a_spare_is_booting (spec §7 Known Risks)
```

### Does NOT Exist
- ~~`ReplWorkerBudget`~~, ~~`ReplSessionKey`~~, ~~`ReplPoolRegistry`~~ — D3 query empty; the first two are created here
- ~~`WorkerPool(clock=...)`~~ — created here (keyword-only, per spec §3 M3 skeleton)
- ~~a capacity queue / bounded wait~~ — rejected in spec U3; never add one
- ~~`parrot.tools.repl_worker.ReplWorkerBudget`~~ export in `__init__.py` — not required; import from `.registry`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._top_up_prewarmed",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._evict_idle",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._evict_under_pressure",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.acquire",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.release"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Import cycle: `registry.py` imports `pool.py` at module level; `pool.py` must reach the process budget lazily through a
  private helper (`def _process_budget()` doing `from .registry import _PROCESS_BUDGET` inside the function).
- Never hold `self._lock` across a spawn or a reap; take the reservation under the lock, spawn outside it, and on
  failure release the reservation.
- Avoid double charging a promoted spare (spec §7): a spare's reservation moves with it into the session map.
- AC3 numbers to reproduce in tests: cap six, five sequential identities each consuming a replenished virgin spare, six
  assigned leave no spare, a burst beyond local and aggregate limits is rejected immediately.

---

## Implementation Blueprint

### Steps (in order)
1. Create `registry.py` (key + budget + process budget) — *why*: shared admission across pools and registries.
2. Add `clock` and swap the eight `time.monotonic()` calls — *why*: deterministic tests (spec §4 "Fake clock").
3. Reserve before spawn / release after confirmed exit in `acquire`, `_top_up_prewarmed`, eviction, shutdown — *why*: AC3, AC6 "no lost slots".
4. Borrow-aware eviction and idle stamping — *why*: spec "Protect active leases from normal eviction".
5. Tests.

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (CREATE)
```python
"""Process-wide REPL worker admission and session identities (FEAT-1046 stage B)."""
from __future__ import annotations

import logging
import threading

from pydantic import BaseModel, Field

from .pool import WorkerPoolExhaustedError

logger = logging.getLogger(__name__)


class ReplSessionKey(BaseModel, frozen=True):
    """Validated nonempty server identity. Never serialize into telemetry or worker messages."""

    agent: str = Field(min_length=1)
    tenant: str = Field(min_length=1)
    principal: str = Field(min_length=1)
    login: str = Field(min_length=1)
    conversation: str = Field(min_length=1)

    def __repr__(self) -> str:
        return "ReplSessionKey(<redacted>)"

    __str__ = __repr__


class ReplWorkerBudget:
    """Process-local nonblocking admission. Retiring workers retain their slots."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._in_use = 0

    def reserve(self, limit: int) -> None:
        """Reserve atomically or raise WorkerPoolExhaustedError immediately."""
        with self._lock:
            if self._in_use >= limit:
                raise WorkerPoolExhaustedError(
                    f"REPL worker capacity reached ({limit} workers); raise the configured maximum to allow more."
                )
            self._in_use += 1

    def release(self) -> None:
        """Return one reservation after confirmed exit or failed creation."""
        with self._lock:
            if self._in_use == 0:
                logger.error("ReplWorkerBudget: release without a reservation")
                return
            self._in_use -= 1

    @property
    def in_use(self) -> int:
        """Reservations currently held (starting, virgin, assigned or retiring)."""
        return self._in_use


#: One budget per server process, shared by every registry and private pool (spec §2 B).
_PROCESS_BUDGET = ReplWorkerBudget()
```
**Why this shape**: signatures are the spec §3 M3 skeleton; the redacted `__repr__` enforces "never serialize". `in_use`
is a read-only helper for tests and TASK-6589 telemetry — keep it a property, not a public mutator.

### `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        executor: Optional[concurrent.futures.Executor] = None,' pool.py) — :118
# AFTER — add the keyword-only clock parameter, then in the body set self._clock = clock
        *,
        clock: Callable[[], float] = time.monotonic,
# occurrences of 'time.monotonic()': 8 (verified: grep -Fc 'time.monotonic()' pool.py) — :151,:372,:485,:519,:545,:549,:600,:615
# FILL IN: replace each with self._clock() (the :151 one becomes self._clock() after self._clock is assigned)

def _process_budget() -> "ReplWorkerBudget":
    """Return the process-wide budget (lazy: registry.py imports this module)."""
    from .registry import _PROCESS_BUDGET  # noqa: PLC0415

    return _PROCESS_BUDGET
# FILL IN: per-pool local ReplWorkerBudget (limit = self._ceiling) + process budget (limit = ceiling of
#          WorkerConfig(max_workers=conf.PYTHON_REPL_MAX_WORKERS)); reserve both before every spawn in acquire()
#          and _top_up_prewarmed(), release after confirmed exit / failed spawn — bounded by AC3, AC6
```

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)
```python
# anchor: occurrences 1 (verified: grep -Fc 'def report_dir(tmp_path, monkeypatch):' test_pool.py) — :28 ; add class at module end
class TestAdmissionAccounting:
    def test_budget_reserve_release_and_immediate_rejection(self): ...            # FILL IN (no workers)
    async def test_two_pools_share_the_process_cap(self, report_dir, monkeypatch): ...  # FILL IN: monkeypatch registry._PROCESS_BUDGET
    async def test_cancel_during_spawn_returns_the_slot(self, report_dir): ...       # FILL IN: barrier-controlled start
    async def test_late_refill_and_shutdown_race_lose_no_slot(self, report_dir): ... # FILL IN
    async def test_pressure_evicts_spares_then_idle_sessions_never_borrowed(self, report_dir, monkeypatch): ...  # FILL IN
    async def test_fake_clock_drives_ttl_and_restart_window(self, report_dir): ...   # FILL IN
```

### FILL IN checklist
- [ ] clock swap (8 sites) — spec §3 M3 "Inject a monotonic clock"
- [ ] two-cap reservation lifecycle — AC3/AC6
- [ ] borrow-aware eviction and idle stamping — spec Data Models
- [ ] six tests, counts asserted at each transition

---

## Acceptance Criteria

- [ ] Every spawn holds one local and one process reservation from before `Popen` until confirmed exit; failures return both.
- [ ] Bursts beyond the local or aggregate cap raise `WorkerPoolExhaustedError` immediately; nothing queues.
- [ ] A promoted spare is not double charged; a retiring worker keeps its slot until it exits.
- [ ] Active borrows are never evicted; idle time is stamped only after the last borrow returns.
- [ ] Existing pool tests (incl. :297, :335) pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

Fake clock, barrier-controlled starts, cancellation while waiting, two pools sharing one budget, late refill,
shutdown race, pressure and restart budget; check counts at each transition (spec §4 "Admission races").

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6583` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6584 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6584
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 19f4c0af9d0cb0375826be9aedf7747948d7b070
- Closed at (UTC): 2026-12-19T10:34:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 644s · Tokens: 201450 total |
