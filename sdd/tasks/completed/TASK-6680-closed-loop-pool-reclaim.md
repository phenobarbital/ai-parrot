# TASK-6680: Reclaim in-flight reservations of closed-loop pools

**Feature**: FEAT-1060 — REPL worker closed-loop lifecycle and stage B filesystem isolation
**Spec**: `sdd/specs/repl-worker-registry-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6679
**Assigned-to**: unassigned
**Discovered-from**: `issue:0d6a736cd5cd`
**Discovered-from**: `issue:06a7086360d5`

---

## Context

FEAT-1046 added `_reclaim_closed_loops()` (`pool.py:292`). `WorkerPool._reserve()` calls it when the process-wide
budget is full: it kills the workers of pools whose event loop closed and frees their slots. Two gaps remain (spec §1 and §3 M2):

- issue:0d6a736cd5cd — a slot that `_reserve()` took for a spawn still in flight when the loop closed is never bound in
  `self._slots`, so the reclaim never returns it. The reclaim also uses `kill_now()`, which leaves the handle's control
  pipes and executors open.
- issue:06a7086360d5 — `WorkerPool.shutdown()` awaited on a new loop fails for a pool whose loop closed. TASK-6679 makes
  the handle side safe (`kill()` / `retire()` from another loop, new `close_now()`). This task makes the pool side safe:
  tasks and futures of the closed loop are dropped, never cancelled or awaited. The FEAT-1046 test still works around
  the bug with `kill_now()`; this task removes that workaround.

This task implements spec §3 M2. It needs TASK-6679 for `WorkerHandle.close_now()` and a closed-loop-safe `retire()`.

Residual limit (spec §7): a child process spawned by a `start()` still in flight when its loop closes is not
reachable by the pool; only its slot is returned. The worker's `PR_SET_PDEATHSIG` (`set_parent_death_signal()`,
`worker.py:82`) still kills that child when the server process exits.

---

## Scope

- Add a module-level `_Reservation` class in pool.py: the process budget charged, the loop of the reserving coroutine,
  and a `released` flag. A pending slot needs its own identity: the process budget is one shared counter object.
- Make `WorkerPool._reserve()` return a `_Reservation` and add it to a new `WorkerPool._pending_slots` set. At both spawn
  sites, discard it from `_pending_slots` right after `self._slots[handle] = budget`.
- Make `WorkerPool._unreserve()` release a reservation at most once (a second call is a no-op) and drop it from
  `_pending_slots`. The existing failure paths keep calling it unchanged.
- Add `WorkerPool._release_closed_loop_reservations()`: release every pending reservation whose loop is closed.
- In `_reclaim_closed_loops()` keep today's guard, tear workers down with `handle.close_now()` instead of
  `handle.kill_now()`, then release the pool's closed-loop pending reservations.
- In `WorkerPool.shutdown()` / `_shutdown_once()` on a running loop: drop the maintenance task, background tasks, spawn
  futures, retirement tasks and an earlier shutdown task that belong to a closed loop. Release closed-loop pending
  reservations. Retire, on the current loop, the workers that the dropped coroutines owned. Live-loop behaviour is
  unchanged.
- Rewrite the cleanup of `TestRegistryHardening.test_a_pool_that_moved_to_another_loop_is_not_reclaimed` to use
  `WorkerPool.shutdown()`, and add the four tests in the Test Specification.

**NOT in scope**:
- `handle.py` and `test_handle.py` (TASK-6679 owns `close_now()`, `_fail_ready()`, `kill()`, `retire()`). Do NOT touch
  `handle.py`.
- Landlock isolation (TASK-6681), the AC4 amendment and the wiki (TASK-6682), the code-gate deny list
  (issue:ebb0fe50bccb), `registry.py` and `manager.py`.
- A child process spawned by a `start()` still in flight when its loop closes. The pool cannot reach it (it is not in
  `self._slots`); only its slot is returned. The worker's `PR_SET_PDEATHSIG` (`worker.py:82`) still kills it when the
  server process exits. Spec §7 records this residual limit.
- A pool `_lock` that became bound to the closed loop through contention.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | `_Reservation`, pending slots, at-most-once `_unreserve`, closed-loop reclaim and shutdown |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Moved-pool cleanup through `shutdown()`; four closed-loop reservation tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase (origin/dev `4cf7b98908`).
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py (already present; add no import)
from __future__ import annotations  # verified: pool.py:33
import asyncio  # verified: pool.py:35
from .handle import WorkerBootstrapError, WorkerHandle  # verified: pool.py:48
if TYPE_CHECKING:
    from .registry import ReplWorkerBudget  # verified: pool.py:51-52

# packages/ai-parrot/tests/repl_worker/test_pool.py (already present; add no import)
import asyncio  # verified: test_pool.py:12
import gc  # verified: test_pool.py:15
import logging  # verified: test_pool.py:17
from parrot import conf  # verified: test_pool.py:26
from parrot.tools.repl_worker import pool as pool_module  # verified: test_pool.py:27
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError  # verified: test_pool.py:29
from parrot.tools.repl_worker.protocol import WorkerConfig  # verified: test_pool.py:30
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
_slot_owners: set["WorkerPool"] = set()  # line 289 — module global; monkeypatchable as pool_module._slot_owners
def _reclaim_closed_loops() -> None:  # line 292 — guard at 295, calls handle.kill_now() at 298
class WorkerPool:  # line 310
    # __init__ attributes
    self._local_budget = ReplWorkerBudget()  # line 354
    self._slots: dict[WorkerHandle, ReplWorkerBudget] = {}  # line 357 (comment line 356)
    self._spawning: dict[str, asyncio.Future] = {}  # line 359
    self._refill_pending = False  # line 361 — unrelated bool for the refill spawn
    self._borrows: dict[str, int] = {}  # line 370
    self._retiring: dict[WorkerHandle, asyncio.Task] = {}  # line 376
    self._lock = asyncio.Lock()  # line 381
    self._background_tasks: set[asyncio.Task] = set()  # line 392
    self._maintenance_task: Optional[asyncio.Task] = None  # line 393
    self._shutdown_task: Optional[asyncio.Task] = None  # line 402
    self._loop: Optional[asyncio.AbstractEventLoop] = None  # line 404
    def _track_background(self, coro) -> asyncio.Task:  # line 484
    def _reserve(self) -> "ReplWorkerBudget":  # line 493; _reclaim_closed_loops() at 512; return at 521
    def _unreserve(self, budget: "ReplWorkerBudget") -> None:  # line 523
    def _release_slot(self, handle: WorkerHandle) -> None:  # line 530 — pops self._slots, then _unreserve()
    def _begin_retire(self, handle: WorkerHandle, deadline: float) -> asyncio.Task:  # line 537
    def _retire_done(self, handle: WorkerHandle, task: asyncio.Task) -> None:  # line 558
    async def _spawn_handle(self) -> WorkerHandle:  # line 618
    async def _top_up_prewarmed(self) -> None:  # line 634; budget = self._reserve() at 668
    async def _refill_one(self, budget: "ReplWorkerBudget") -> bool:  # line 681; bind at 699; failure release at 742
    async def acquire(self, session_id: str) -> WorkerHandle:  # line 966; reserve at 1001; failure release at 1021
    async def _spawn_for(self, session_id: str, budget: "ReplWorkerBudget", done: asyncio.Future) -> WorkerHandle:
        # line 1094; bind at 1112; failure release at 1124
    async def shutdown(self, *, deadline: Optional[float] = None) -> None:  # line 1203
    async def _shutdown_once(self, deadline: Optional[float] = None) -> None:  # line 1229

# packages/ai-parrot/src/parrot/tools/repl_worker/registry.py (read only)
class ReplWorkerBudget:  # line 46 — a plain counter shared by every pool
    def reserve(self, limit: int) -> None:  # line 53
    def release(self) -> None:  # line 62 — logs "ReplWorkerBudget: release without a reservation" when over-released
    @property
    def in_use(self) -> int:  # line 71
_PROCESS_BUDGET = ReplWorkerBudget()  # line 80
class _RegistryPool(WorkerPool):  # line 108
    def _release_slot(self, handle: WorkerHandle) -> None:  # line 163 — super() then removes the worker directory

# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py (read only — do not edit)
class WorkerHandle:  # line 184
    self._to_worker: Optional[BinaryIO] = None  # line 227
    self._from_worker: Optional[BinaryIO] = None  # line 228
    self._retire_task: asyncio.Task | None = None  # line 328
    @property
    def is_alive(self) -> bool:  # line 333
    def kill_now(self) -> bool:  # line 929 — kills and reaps only; pipes stay open
    async def retire(self, *, deadline: float) -> None:  # line 1343
    async def kill(self) -> None:  # line 1464

# packages/ai-parrot/tests/repl_worker/test_pool.py
def report_dir(tmp_path, monkeypatch):  # line 37 (fixture)
def process_budget(monkeypatch):  # line 52 (autouse fixture: fresh ReplWorkerBudget, PYTHON_REPL_MAX_WORKERS=16)
async def _wait_until(predicate, timeout_s: float = 30.0) -> None:  # line 1252
def _gate_spawn(pool):  # line 1260 — returns (entered, gate, spawned); holds every spawn behind gate
class TestRegistryHardening:  # line 1740
    def test_a_pool_that_moved_to_another_loop_is_not_reclaimed(self, report_dir, monkeypatch):  # line 1811
    def test_pool_of_a_closed_loop_gives_its_slot_back(self, report_dir, monkeypatch):  # line 1844
class TestLeaseRetirement:  # line 1875
```

**Created by TASK-6679 (dependency — not on origin/dev yet; do not treat as existing code):**
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py (class WorkerHandle) — created by TASK-6679
def close_now(self) -> bool:
    """Kill, reap and close the host side without an event loop (the owning loop is closed).

    Returns:
        True once no child process is left; the control pipes are closed either way.
    """
```
TASK-6679 also makes `kill()` and `retire()` succeed on a running loop other than the closed loop the handle started on.
`close_now()` sets `self._to_worker` and `self._from_worker` to `None` after closing them, as `kill()` does
(`handle.py:1523-1530`). A test must capture the two file objects before the reclaim and check `.closed` on them.

### Does NOT Exist
- ~~`WorkerHandle.close_now`~~ on origin/dev `4cf7b98908` — TASK-6679 creates it. Start only once TASK-6679 is done.
- ~~`pool._Reservation`~~, ~~`pool._on_closed_loop`~~, ~~`WorkerPool._pending_slots`~~,
  ~~`WorkerPool._release_closed_loop_reservations`~~ — created by this task.
- ~~`WorkerPool._pending`~~, ~~`WorkerPool._pending_reservations`~~ — no such attributes. `WorkerPool._refill_pending`
  (line 361) is an unrelated bool.
- ~~`ReplWorkerBudget.release(token)`~~ or any per-reservation token in `ReplWorkerBudget` — it is a plain counter.
- ~~`WorkerHandle.close()`~~, ~~`WorkerHandle.aclose()`~~, ~~`WorkerPool.reclaim()`~~ — not defined in
  `handle.py` or `pool.py`; the reclaim is only the module function `_reclaim_closed_loops()`.
- ~~`import contextlib`~~ in `test_pool.py` — not imported; use `pytest.raises(asyncio.CancelledError)` like the
  existing tests.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/pool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_pool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#_reclaim_closed_loops",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._reserve",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._unreserve",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._refill_one",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._spawn_for",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.shutdown",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._shutdown_once",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_a_pool_that_moved_to_another_loop_is_not_reclaimed"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
```python
# pool.py:530-535 — release keyed on identity, at most once. _unreserve() gets the same property per reservation.
    def _release_slot(self, handle: WorkerHandle) -> None:
        """Return the slot of a worker whose exit is confirmed (at most once)."""
        self._first_release_done.discard(handle)
        budget = self._slots.pop(handle, None)
        if budget is not None:
            self._unreserve(budget)
```
Closed-loop tests: follow `test_pool_of_a_closed_loop_gives_its_slot_back` (test_pool.py:1844). Build loop A with
`asyncio.new_event_loop()` and `run_until_complete`, close it, then run the second half with `asyncio.run(...)`.
In-flight spawns: follow `_gate_spawn` (test_pool.py:1260) as `test_cancel_during_spawn_returns_the_slot` (line 1349)
does.

### Key Constraints
- Do NOT edit `handle.py`. Before starting, confirm `grep -n 'def close_now(self) -> bool' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  prints one line.
- `_reclaim_closed_loops()`, `_unreserve()` and `_release_closed_loop_reservations()` run synchronously inside
  `_reserve()`: no `await` in them.
- Never cancel, await or resolve a task or future whose loop is closed. Test with `_on_closed_loop()`
  (`future.get_loop().is_closed()`). Cancelling such a task raises `RuntimeError('Event loop is closed')`;
  `asyncio.wait()` on it never returns.
- Every new branch is keyed on a closed loop, so live-loop behaviour does not change.
- Keep the call sites `budget = self._reserve()` (lines 668, 1001) and the failure releases (lines 742, 1021, 1124)
  as they are; they pass the reservation through.
- `_reserve()` always runs inside a coroutine (`acquire()`, `_top_up_prewarmed()`), so `asyncio.get_running_loop()` is
  safe there.
- pool.py logs with the module `logger`. Google docstrings, type hints, 120 columns, no new dependency.
- Run the tests from the worktree with `PYTHONPATH=packages/ai-parrot/src` (spec §4 Validation Notes). They spawn real
  workers.

### References in Codebase
- `pool.py:292-300` — current reclaim; `pool.py:493-535` — reserve / unreserve / release_slot.
- `pool.py:681-748` (`_refill_one`) and `pool.py:1094-1129` (`_spawn_for`) — the two spawn paths.
- `pool.py:1203-1327` — `shutdown()` / `_shutdown_once()`.
- `test_pool.py:1811-1872` — the two FEAT-1046 closed-loop tests.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)
1. Confirm TASK-6679 is done and `WorkerHandle.close_now()` exists — *why*: the reclaim calls it.
2. Add `_Reservation` and `_on_closed_loop()` above `_reclaim_closed_loops()` — *why*: a pending slot needs an
   identity and its loop, so it is released once and only when its loop is closed.
3. In `WorkerPool.__init__`, type `_slots` with `_Reservation` and add `_pending_slots` — *why*: bound and pending
   reservations live in two places, so each has one release path.
4. Make `_reserve()` return a pending `_Reservation` and make `_unreserve()` a no-op for a released one — *why*:
   whichever path runs first wins (spec: "released at most once").
5. Add `_release_closed_loop_reservations()` after `_release_slot()` — *why*: shared by the reclaim and the shutdown.
6. In `_refill_one()` and `_spawn_for()`, discard the reservation from `_pending_slots` right after
   `self._slots[handle] = budget` — *why*: a bound slot is released only through `_release_slot()`.
7. Rewrite `_reclaim_closed_loops()` — *why*: issue:0d6a736cd5cd (stranded reservation, open pipes).
8. Patch `shutdown()` and `_shutdown_once()` — *why*: issue:06a7086360d5; closed-loop tasks raise when cancelled and
   hang when awaited.
9. Rewrite the moved-pool cleanup and add the four tests — *why*: the acceptance criteria.
10. Run the Validation Commands and `ruff check` on both files — *why*: merge gate.

### `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (MODIFY)

**(a) Module level: new helpers and the reclaim.**
```python
# occurrences: 1 (verified: grep -cF 'def _reclaim_closed_loops() -> None:' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE the whole function (pool.py:292-300, from "def _reclaim_closed_loops() -> None:" through
# "                pool._release_slot(handle)") with:
class _Reservation:
    """One pool slot plus one process slot taken by :meth:`WorkerPool._reserve`.

    Pending until a spawn binds it to a handle in ``WorkerPool._slots``. Released at most once, by whichever path
    runs first: a spawn's failure path, ``_release_slot()`` or a closed-loop reclaim.
    """

    __slots__ = ("process_budget", "loop", "released")

    def __init__(self, process_budget: "ReplWorkerBudget", loop: asyncio.AbstractEventLoop) -> None:
        """Record the budget charged and the loop of the reserving coroutine.

        Args:
            process_budget: The process-wide budget this reservation was charged to.
            loop: The running loop of the coroutine that took the reservation.
        """
        self.process_budget = process_budget
        self.loop = loop
        self.released = False


def _on_closed_loop(future: asyncio.Future) -> bool:
    """Whether ``future`` (a task or a future) belongs to an event loop that is already closed.

    Such a future never completes, and cancelling it raises ``RuntimeError('Event loop is closed')``.
    """
    return future.get_loop().is_closed()


def _reclaim_closed_loops() -> None:
    """Free the slots of pools whose event loop closed without ``shutdown()``.

    Workers are torn down without a loop by :meth:`WorkerHandle.close_now`. Reservations taken by a spawn that was
    still in flight on the closed loop are returned too. A pool that moved to a live loop, or that still has
    borrows, is skipped.
    """
    for pool in list(_slot_owners):
        if pool._loop is None or not pool._loop.is_closed() or pool._borrows:
            continue
        for handle in list(pool._slots):
            if handle.close_now():
                logger.warning("WorkerPool: reclaimed the worker of a pool whose event loop closed")
                pool._release_slot(handle)
        pool._release_closed_loop_reservations()
```
**Why**: spec M2 — same guard as today, `close_now()` instead of `kill_now()`, plus the stranded reservations. The
per-reservation loop check keeps a live spawn's reservation even in a pool whose last loop closed.

**(b) `WorkerPool.__init__`.**
```python
# occurrences: 1 (verified: grep -cF 'self._slots: dict[WorkerHandle, ReplWorkerBudget] = {}' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE pool.py:356-357:
#         #: Workers holding a slot, with the process budget each one was charged to.
#         self._slots: dict[WorkerHandle, ReplWorkerBudget] = {}
# with:
        #: Workers holding a slot, with the reservation each one was charged to.
        self._slots: dict[WorkerHandle, _Reservation] = {}
        #: Reservations taken by `_reserve()` that no spawn has bound in `_slots` or returned yet.
        self._pending_slots: set[_Reservation] = set()
```
**Why**: `_release_slot()` keeps working unchanged: it pops a `_Reservation` and passes it to `_unreserve()`.

**(c) `_reserve()` and `_unreserve()`.**
```python
# occurrences: 1 (verified: grep -cF 'def _reserve(self) -> "ReplWorkerBudget":' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE the signature line and the Returns entry (pool.py:493 and 496-497) with:
    def _reserve(self) -> _Reservation:
        """Take one pool slot and one process slot, or neither.

        Returns:
            The reservation, pending until a spawn binds it in ``self._slots``; every failure path passes it to
            :meth:`_unreserve`.
# (the Raises entry and the body down to "_slot_owners.add(self)" stay as they are)

# occurrences: 1 (verified: grep -cF '        return budget' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE pool.py:520-521 ("        _slot_owners.add(self)" / "        return budget") with:
        _slot_owners.add(self)
        reservation = _Reservation(budget, asyncio.get_running_loop())
        self._pending_slots.add(reservation)
        return reservation

# occurrences: 1 (verified: grep -cF 'def _unreserve(self, budget: "ReplWorkerBudget") -> None:' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE the whole method (pool.py:523-528) with:
    def _unreserve(self, budget: _Reservation) -> None:
        """Return one pool slot and the matching process slot, at most once per reservation.

        Args:
            budget: The reservation taken by :meth:`_reserve`. One already returned (for example by a closed-loop
                reclaim) is ignored.
        """
        if budget.released:
            return
        budget.released = True
        self._pending_slots.discard(budget)
        budget.process_budget.release()
        self._local_budget.release()
        if self._local_budget.in_use == 0:
            _slot_owners.discard(self)
```
**Why**: the parameter keeps the name `budget`, so the four existing callers (lines 535, 742, 1021, 1124) do not
change. The `released` flag makes the late failure path of an abandoned spawn harmless.

**(d) New method after `_release_slot()`.**
```python
# occurrences: 1 (verified: grep -cF 'def _begin_retire(self, handle: WorkerHandle, deadline: float) -> asyncio.Task:' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# INSERT BEFORE "    def _begin_retire(self, handle: WorkerHandle, deadline: float) -> asyncio.Task:" (pool.py:537):
    def _release_closed_loop_reservations(self) -> int:
        """Return the pending reservations whose spawn ran on an event loop that is now closed.

        Such a spawn can neither bind its worker nor reach its own failure path, so nothing else returns its slot.

        Returns:
            How many reservations were returned.
        """
        stranded = [reservation for reservation in self._pending_slots if reservation.loop.is_closed()]
        for reservation in stranded:
            self._unreserve(reservation)
        if stranded:
            logger.warning("WorkerPool: returned %d slot(s) reserved by a spawn whose event loop closed", len(stranded))
        return len(stranded)
```
**Why**: one helper for `_reclaim_closed_loops()` and `_shutdown_once()`. A pool that moved to a live loop is never
reclaimed, so its own shutdown is the only place its stranded reservations can come back.

**(e) The two bind sites.**
```python
# occurrences: 2 (verified: grep -cF 'self._slots[handle] = budget' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# (1) WorkerPool._refill_one, pool.py:698-700 — BEFORE:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            self._refill_pending = False
#     AFTER:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            self._pending_slots.discard(budget)
            self._refill_pending = False

# (2) WorkerPool._spawn_for, pool.py:1111-1113 — BEFORE:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            async with self._lock:
#     AFTER:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            self._pending_slots.discard(budget)
            async with self._lock:

# Signatures (1 occurrence each, verified with grep -cF):
#   pool.py:681  async def _refill_one(self, budget: "ReplWorkerBudget") -> bool:
#   pool.py:1094 async def _spawn_for(self, session_id: str, budget: "ReplWorkerBudget", done: asyncio.Future) -> WorkerHandle:
# become:
    async def _refill_one(self, budget: _Reservation) -> bool:
    async def _spawn_for(self, session_id: str, budget: _Reservation, done: asyncio.Future) -> WorkerHandle:
# Docstring Args line, 2 occurrences (pool.py:689 in _refill_one, pool.py:1099 in _spawn_for):
#             budget: The process budget charged by :meth:`_reserve`.
# becomes, in both methods:
            budget: The reservation taken by :meth:`_reserve`; pending until bound in ``self._slots``.
```
**Why**: a bound reservation leaves the pending set, so only `_release_slot()` can return it from then on.

**(f) `WorkerPool.shutdown()`.**
```python
# occurrences: 1 (verified: grep -cF 'if self._shutdown_task is None:' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# INSERT BEFORE "        if self._shutdown_task is None:" (pool.py:1223):
        if self._shutdown_task is not None and _on_closed_loop(self._shutdown_task):
            # FEAT-1060: a sweep begun on the pool's closed former loop can never finish; run a fresh one here.
            self._shutdown_task = None
```
**Why**: `asyncio.shield()` of a task of another loop raises. On a live loop the condition is false.

**(g) `WorkerPool._shutdown_once()` before the lock.**
```python
# occurrences: 1 (verified: grep -cF 'if self._maintenance_task is not None:' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# INSERT BEFORE "        if self._maintenance_task is not None:" (pool.py:1244):
        # FEAT-1060: tasks of the pool's closed former loop never run again, and cancelling one raises
        # RuntimeError('Event loop is closed'): drop them, never cancel or await them.
        if self._maintenance_task is not None and _on_closed_loop(self._maintenance_task):
            self._maintenance_task = None

# occurrences: 1 (verified: grep -cF 'tasks = list(self._background_tasks)' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# INSERT BEFORE "        tasks = list(self._background_tasks)" (pool.py:1254):
        stale_background = {task for task in self._background_tasks if _on_closed_loop(task)}
        self._background_tasks.difference_update(stale_background)

# occurrences: 1 (verified: grep -cF '# Demand spawns still in flight see the closed pool and kill their worker.' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# REPLACE pool.py:1263-1265:
#         # Demand spawns still in flight see the closed pool and kill their worker.
#         if self._spawning:
#             await asyncio.wait(list(self._spawning.values()))
# with:
        # Demand spawns still in flight see the closed pool and kill their worker. A spawn of the closed former
        # loop never resolves its future: drop it and return its reservation instead of waiting forever.
        stale_spawns = [session_id for session_id, future in self._spawning.items() if _on_closed_loop(future)]
        for session_id in stale_spawns:
            del self._spawning[session_id]
        if self._spawning:
            await asyncio.wait(list(self._spawning.values()))
        self._release_closed_loop_reservations()
        orphaned = bool(stale_background or stale_spawns)
```
**Why**: scope (3) of the spec — closed-loop tasks are dropped. `asyncio.wait()` on a future of a closed loop never
returns, so spawn futures need the same treatment as the maintenance and background tasks.

**(h) `WorkerPool._shutdown_once()` inside the lock.**
```python
# occurrences: 1 (verified: grep -cF 'self._borrows.clear()' packages/ai-parrot/src/parrot/tools/repl_worker/pool.py)
# INSERT AFTER "            self._borrows.clear()" (pool.py:1277), before "            for handle in handles:":
            # FEAT-1060: a retirement begun on the closed former loop never finishes there; retire the worker again
            # on this loop. Workers whose spawn or refill coroutine was dropped above are retired here too.
            for handle, task in list(self._retiring.items()):
                if _on_closed_loop(task):
                    del self._retiring[handle]
                    handles.append(handle)
            if orphaned:
                handles.extend(
                    [handle for handle in self._slots if handle not in handles and handle not in self._retiring]
                )
                self._booting = None
```
**Why**: the existing loop below calls `_begin_retire()` for every entry of `handles`, which now creates the
retirement on the current loop (TASK-6679 makes `retire()` safe there). `_retire_done()` then returns each slot once
through `_release_slot()`. On a live loop no task is stale and `orphaned` is `False`, so nothing changes.

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -cF 'def test_a_pool_that_moved_to_another_loop_is_not_reclaimed(self, report_dir, monkeypatch):' packages/ai-parrot/tests/repl_worker/test_pool.py)
# REPLACE the signature (test_pool.py:1811) with:
    def test_a_pool_that_moved_to_another_loop_is_not_reclaimed(self, report_dir, monkeypatch, process_budget):

# occurrences: 1 (verified: grep -cF '# The handle still belongs to the closed loop, so it cannot be retired through shutdown().' packages/ai-parrot/tests/repl_worker/test_pool.py)
# REPLACE test_pool.py:1836-1842 (from "            finally:" through "        asyncio.run(borrow_while_another_pool_asks())") with:
            finally:
                await moved.release("s")
                await other.shutdown()
                # Started on the closed first loop: shutdown() on this loop must retire it (issue:06a7086360d5).
                await moved.shutdown()
            return handle

        handle = asyncio.run(borrow_while_another_pool_asks())
        assert not handle.is_alive
        assert process_budget.in_use == 0

# occurrences: 1 (verified: grep -cF 'class TestLeaseRetirement:' packages/ai-parrot/tests/repl_worker/test_pool.py)
# INSERT BEFORE "class TestLeaseRetirement:" (test_pool.py:1875), as the last methods of TestRegistryHardening:
    def test_a_spawn_in_flight_when_its_loop_closed_returns_its_slot_once(
        self, report_dir, monkeypatch, process_budget, caplog
    ):
        """A slot reserved by a spawn in flight when its loop closed comes back at the next ceiling check, once."""
        # FILL IN: scenario and asserts from the Test Specification — bounded by AC2 (exactly once)

    def test_a_reclaimed_worker_has_its_control_pipes_closed(self, report_dir, monkeypatch, process_budget):
        """The reclaim tears a worker down with close_now(): no child and no open control pipe."""
        # FILL IN: scenario and asserts from the Test Specification — bounded by AC3. Capture
        # (orphan._to_worker, orphan._from_worker) BEFORE the reclaim: close_now() sets both attributes to None
        # after closing them, so assert .closed on the captured objects, never on the attributes.

    async def test_a_pool_on_a_live_loop_keeps_its_pending_reservation(self, report_dir, monkeypatch, process_budget):
        """A ceiling check never takes the pending reservation of a pool whose loop is alive."""
        # FILL IN: scenario and asserts from the Test Specification — bounded by AC4

    def test_a_borrowed_pool_keeps_its_pending_reservation_until_its_shutdown(
        self, report_dir, monkeypatch, process_budget
    ):
        """A borrowed pool of a closed loop is not reclaimed; its shutdown() on a new loop cleans everything up."""
        # FILL IN: scenario and asserts from the Test Specification — bounded by AC4 and AC5
```
**Why**: the brief and spec M2 replace the `kill_now()` workaround with `shutdown()` on the second loop and add the
in-flight, pipe and keep-pending cases. The closed-loop tests stay synchronous `def` tests that drive their own loops,
like the FEAT-1046 tests next to them.

### FILL IN checklist
- [ ] `test_pool.py::TestRegistryHardening.test_a_spawn_in_flight_when_its_loop_closed_returns_its_slot_once` — body;
  bounded by AC2: the late failure path of the abandoned spawn returns nothing a second time.
- [ ] `test_pool.py::TestRegistryHardening.test_a_reclaimed_worker_has_its_control_pipes_closed` — body; bounded by AC3:
  capture both file objects before the reclaim and assert `.closed` on them (`close_now()` sets the attributes to `None`).
- [ ] `test_pool.py::TestRegistryHardening.test_a_pool_on_a_live_loop_keeps_its_pending_reservation` — body; bounded
  by AC4, no real worker spawned.
- [ ] `test_pool.py::TestRegistryHardening.test_a_borrowed_pool_keeps_its_pending_reservation_until_its_shutdown` —
  body; bounded by AC4 and AC5, wrapped in `asyncio.wait_for(..., 60)` so a hang fails instead of blocking.

---

## Acceptance Criteria

- [ ] AC1: `_reserve()` returns a `_Reservation` that stays in `WorkerPool._pending_slots` until
  `self._slots[handle] = budget` binds it or `_unreserve()` returns it. `_unreserve()` of a reservation already
  returned changes no budget.
- [ ] AC2: a slot reserved by a spawn in flight when its loop closed is returned at the next process-ceiling check,
  exactly once (issue:0d6a736cd5cd). The late failure path of that spawn releases nothing, and a third pool is still
  refused at the ceiling.
- [ ] AC3: `_reclaim_closed_loops()` tears workers down with `WorkerHandle.close_now()`. A reclaimed handle leaves no
  child, and the `_to_worker` / `_from_worker` file objects captured before the reclaim are closed (`close_now()` sets
  both attributes to `None`). `pool.py` no longer calls `kill_now()`.
- [ ] AC4: a pool on a live loop, or a closed-loop pool with borrows, keeps its pending reservations at a ceiling check.
- [ ] AC5: `WorkerPool.shutdown()` awaited on a running loop for a pool whose former loop closed raises nothing, does not
  hang, leaves no child and returns every slot (issue:06a7086360d5). Tasks and futures of the closed loop are never
  cancelled, awaited or resolved by the pool.
- [ ] AC6: `test_a_pool_that_moved_to_another_loop_is_not_reclaimed` cleans up with `shutdown()`; `test_pool.py` no
  longer calls `kill_now()`.
- [ ] AC7: live-loop behaviour is unchanged: every existing test in `test_pool.py` passes.
- [ ] AC8: `handle.py`, `registry.py` and `manager.py` are unchanged; no new dependency.
- [ ] No linting errors: `ruff check packages/ai-parrot/src/parrot/tools/repl_worker/pool.py packages/ai-parrot/tests/repl_worker/test_pool.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py::TestRegistryHardening -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

> Minimal test scaffold. The agent must make these pass. All four are methods of `TestRegistryHardening`.
> Closed-loop tests isolate the module global with `monkeypatch.setattr(pool_module, "_slot_owners", set())` so pools
> left by earlier tests are not reclaimed. Set `conf.PYTHON_REPL_MAX_WORKERS` before any pool is built: the process
> limit is read in `WorkerPool.__init__`.

```python
# packages/ai-parrot/tests/repl_worker/test_pool.py — class TestRegistryHardening

    def test_a_spawn_in_flight_when_its_loop_closed_returns_its_slot_once(
        self, report_dir, monkeypatch, process_budget, caplog
    ):
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        monkeypatch.setattr(pool_module, "_slot_owners", set())
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        abandoned = WorkerPool(config=config, output_dir=str(report_dir))
        entered, _gate, _spawned = _gate_spawn(abandoned)
        loop = asyncio.new_event_loop()
        owner = loop.create_task(abandoned.acquire("s"))
        loop.run_until_complete(entered.wait())
        assert process_budget.in_use == 1 and len(abandoned._pending_slots) == 1
        stranded = list(asyncio.all_tasks(loop))  # keep the frames alive: their cleanup runs later, by hand
        loop.close()  # no cancel: the spawn stays in flight

        async def replacement():
            pool = WorkerPool(config=config, output_dir=str(report_dir))
            third = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                assert (await pool.acquire("t")).is_alive  # the ceiling check returns the stranded slot
                assert process_budget.in_use == 1
                assert abandoned._pending_slots == set() and abandoned._local_budget.in_use == 0
                owner.get_coro().close()  # the abandoned spawn's own failure path runs late ...
                assert process_budget.in_use == 1  # ... and returns nothing a second time
                with pytest.raises(WorkerPoolExhaustedError):
                    await third.acquire("u")
                await pool.release("t")
            finally:
                await third.shutdown()
                await pool.shutdown()

        asyncio.run(replacement())
        del stranded
        gc.collect()
        assert process_budget.in_use == 0
        assert "release without a reservation" not in caplog.text

    def test_a_reclaimed_worker_has_its_control_pipes_closed(self, report_dir, monkeypatch, process_budget):
        # FILL IN: set-up of test_pool_of_a_closed_loop_gives_its_slot_back (take + release on loop A, cancel its
        # tasks, close it) plus monkeypatch of pool_module._slot_owners — bounded by AC3
        # Capture BEFORE the reclaim: close_now() closes both pipes, then sets the attributes to None (as kill() does).
        pipes = (orphan._to_worker, orphan._from_worker)
        assert all(pipe is not None and not pipe.closed for pipe in pipes)
        asyncio.run(replacement())  # a replacement pool's acquire() at the ceiling reclaims the orphan
        assert not orphan.is_alive
        assert all(pipe.closed for pipe in pipes)  # the captured objects, never orphan._to_worker
        assert process_budget.in_use == 0

    async def test_a_pool_on_a_live_loop_keeps_its_pending_reservation(self, report_dir, monkeypatch, process_budget):
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        busy = WorkerPool(config=config, output_dir=str(report_dir))
        other = WorkerPool(config=config, output_dir=str(report_dir))
        entered, _gate, spawned = _gate_spawn(busy)
        owner = asyncio.create_task(busy.acquire("s"))
        try:
            await entered.wait()
            with pytest.raises(WorkerPoolExhaustedError):
                await other.acquire("t")
            assert process_budget.in_use == 1 and len(busy._pending_slots) == 1
        finally:
            owner.cancel()
            with pytest.raises(asyncio.CancelledError):
                await owner
            await other.shutdown()
            await busy.shutdown()
        assert spawned == [] and busy._pending_slots == set() and process_budget.in_use == 0

    def test_a_borrowed_pool_keeps_its_pending_reservation_until_its_shutdown(
        self, report_dir, monkeypatch, process_budget
    ):
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 2)
        monkeypatch.setattr(pool_module, "_slot_owners", set())
        config = WorkerConfig(max_workers=2, prewarm_pool_size=0)
        borrowed = WorkerPool(config=config, output_dir=str(report_dir))
        loop = asyncio.new_event_loop()
        handle = loop.run_until_complete(borrowed.acquire("s"))  # real worker; the borrow is never released
        entered, _gate, _spawned = _gate_spawn(borrowed)
        loop.create_task(borrowed.acquire("t"))
        loop.run_until_complete(entered.wait())
        stranded = list(asyncio.all_tasks(loop))  # maintenance task and the gated spawn stay pending
        loop.close()

        async def ask_then_shut_down():
            other = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                with pytest.raises(WorkerPoolExhaustedError):
                    await other.acquire("u")
                assert process_budget.in_use == 2 and len(borrowed._pending_slots) == 1 and handle.is_alive
            finally:
                await other.shutdown()
                await borrowed.shutdown()  # closed-loop tasks dropped, pending slot returned, worker retired

        asyncio.run(asyncio.wait_for(ask_then_shut_down(), 60))
        del stranded
        assert not handle.is_alive
        assert borrowed._pending_slots == set() and process_budget.in_use == 0
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-registry-tech-debt --feature-id FEAT-1060`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/repl-worker-registry-tech-debt.json` (TASK-6679 must be done)
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - Confirm TASK-6679 added `WorkerHandle.close_now(self) -> bool` to `handle.py`
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/repl-worker-registry-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (from the worktree, with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6680 repl-worker-registry-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6680
- Feature: repl-worker-registry-tech-debt
- Implementation SHA: 557057a01b67219a9005cbd26b6e2bff0d5d17fb
- Closed at (UTC): 2026-12-20T01:57:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 (attempt 1, hit 1800s cap, adopted) then ergo · Backend: nova · Model: us.moonshotai.kimi-k3 / us.amazon.ergo-1.0 · Attempts: 2 · Duration: 2598.3s · Tokens: 3308671 in / 19587 out |
