# TASK-6679: Closed-loop-safe WorkerHandle teardown and close_now()

**Feature**: FEAT-1060 — REPL worker closed-loop lifecycle and stage B filesystem isolation
**Spec**: `sdd/specs/repl-worker-registry-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:06a7086360d5`
**Discovered-from**: `issue:0d6a736cd5cd`

---

## Context

This task implements spec §3 **M1** (closed-loop-safe handle teardown).

A `WorkerHandle` creates its tasks, its readiness future and (under contention) its locks on the loop that ran
`start()` (loop A). When loop A closes and the handle is torn down on another running loop B, `kill()` raises
`RuntimeError('Event loop is closed')` from `_fail_ready()` (issue:06a7086360d5). The FEAT-1046 pool test works
around it with `kill_now()`.

The same feature needs a loop-free teardown that also closes the host-side control pipes and the handle's executors,
so `_reclaim_closed_loops()` in `pool.py` can stop leaking them (issue:0d6a736cd5cd). This task adds
`WorkerHandle.close_now()`. TASK-6680 (spec M2) then calls it from `pool.py`.

---

## Scope

- Make `WorkerHandle._fail_ready()` return without touching `self._ready` when that future's loop is closed.
- Add a private helper `WorkerHandle._drop_closed_loop_state()`. It sets to `None` every task or future attribute
  bound to a closed loop (`_late_spawn_task`, `_ready_task`, `_bootstrap_stall_task`, `_observer_task`,
  `_stdio_task`, `_pending_reply`). It never cancels, awaits or resolves them. It replaces `_lock` and `_kill_lock`
  with fresh `asyncio.Lock()` objects when they are bound to a closed loop.
- Call the helper first in `kill()` and in `_retire_once()`.
- In `retire()`, restart on the caller's loop a retained `_retire_task` of a closed loop that never finished
  (cancelled or still pending). A finished one is joined as today.
- Add `WorkerHandle.close_now() -> bool` with the spec signature and docstring: `kill_now()` semantics, then close
  `self._to_worker` and `self._from_worker` (suppress `OSError` and `ValueError`), set both to `None`, and shut
  down the handle's own executors with `wait=False`. Idempotent.
- Add the closed-loop tests to `test_handle.py`.
- Keep behaviour on the handle's own live loop unchanged: the helper touches only objects of a closed loop.

**NOT in scope**:
- `pool.py` and `test_pool.py` (TASK-6680 owns them, including the switch from `kill_now()` to `close_now()` in
  `_reclaim_closed_loops()` and the moved-loop `shutdown()` cleanup).
- `start()`, `kill_now()`, `wait_ready()`, `_kill_process()`, `_send()` and `interrupt()`: unchanged.
  `_inflight_reply` is not dropped.
- Calling `wait_ready()` on loop B for a handle whose readiness future is still pending on closed loop A.
- Reaping a child spawned by a `start()` that was cancelled mid-spawn when loop A closed before `_reap_late_spawn()`
  finished. The handle keeps no reference to that child (`self._proc` is `None`); the stale `_late_spawn_task` is
  only dropped.
- Closing `proc.stdout` / `proc.stderr` in `close_now()` (`kill()` does not close them either).
- Landlock isolation (TASK-6681) and the AC4/wiki amendment (TASK-6682).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | MODIFY | `_fail_ready` closed-loop guard; new `_drop_closed_loop_state` and `close_now`; call the helper in `kill` and `_retire_once`; restart a stale retirement in `retire` |
| `packages/ai-parrot/tests/repl_worker/test_handle.py` | MODIFY | New `TestClosedLoopTeardown` class and `_start_on_a_closed_loop` helper |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Line numbers are from origin/dev `4cf7b98908` (handle.py 1537 lines, test_handle.py 925 lines).

### Verified Imports

No new import in either file. Everything needed is already imported:

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
import asyncio  # verified: handle.py:21
import concurrent.futures  # verified: handle.py:22
import contextlib  # verified: handle.py:23
import subprocess  # verified: handle.py:31
logger = logging.getLogger(__name__)  # verified: handle.py:66

# packages/ai-parrot/tests/repl_worker/test_handle.py
import asyncio  # verified: test_handle.py:10
import concurrent.futures  # verified: test_handle.py:12
import time  # verified: test_handle.py:21
import pytest  # verified: test_handle.py:23
from parrot.tools.repl_worker.handle import (  # verified: test_handle.py:25
    NamespaceTimeoutError,
    WorkerBootstrapError,
    WorkerHandle,
)
from parrot.tools.repl_worker.protocol import (  # verified: test_handle.py:30
    ReadyResponse,
    SnapshotResponse,
    ValueResponse,
    WorkerConfig,
)
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
class WorkerHandle:  # line 184
    def __init__(self, config=None, output_dir=None, repl_kwargs=None, executor=None):  # line 187
        self._proc: Optional[subprocess.Popen] = None  # line 226
        self._to_worker: Optional[BinaryIO] = None  # line 227
        self._from_worker: Optional[BinaryIO] = None  # line 228
        self._lock = asyncio.Lock()  # line 229 (request lock; _close_writer_before takes it at line 1423)
        self._kill_lock = asyncio.Lock()  # line 240 (_kill_process takes it at line 964)
        self._owns_executor = executor is None  # line 241
        self._executor: concurrent.futures.Executor = executor or ThreadPoolExecutor(...)  # line 242
        self._stdio_executor = concurrent.futures.ThreadPoolExecutor(...)  # line 263 (always self-owned)
        self._lifecycle_executor = concurrent.futures.ThreadPoolExecutor(...)  # line 278 (always self-owned)
        self._stdio_task: Optional[asyncio.Task] = None  # line 281
        self._observer_task: Optional[asyncio.Task] = None  # line 286
        self._bootstrap_stall_task: Optional[asyncio.Task] = None  # line 290
        self._ready: asyncio.Future | None = None  # line 310
        self._ready_task: asyncio.Task | None = None  # line 311
        self._pending_reply: asyncio.Future | None = None  # line 317
        self._inflight_reply: asyncio.Future | None = None  # line 323 (not touched by this task)
        self._retiring = False  # line 327
        self._retire_task: asyncio.Task | None = None  # line 328
    def is_alive(self) -> bool:  # line 333 (property)
    async def start(self) -> None:  # line 337 — creates every loop-bound object on its loop:
        #   self._late_spawn_task = loop.create_task(...)  line 389, ONLY in the cancelled-spawn path and never
        #   initialised in __init__ — always read it with getattr(self, "_late_spawn_task", None)
        #   self._stdio_task line 417, self._observer_task line 424, self._ready line 431,
        #   self._ready_task line 432, self._bootstrap_stall_task line 437
    async def _await_ready(self) -> None:  # line 470; on cancel it leaves self._ready unresolved (line 511)
    def _fail_ready(self, message: str) -> None:  # line 567; done() guard at line 573, set_exception at line 575
    def is_ready(self) -> bool:  # line 640 (property)
    async def wait_ready(self, timeout_s: float | None = None) -> ReadyResponse:  # line 649
    async def _drain_pending_reply(self, timeout_s: float) -> None:  # line 827 (awaits self._pending_reply)
    def kill_now(self) -> bool:  # line 929 — loop-free kill + wait(timeout=5.0); True once no child is left
    async def _kill_process(self) -> None:  # line 945 — "async with self._kill_lock:" at line 964
    async def retire(self, *, deadline: float) -> None:  # line 1343; task = getattr(self, "_retire_task", None) line 1353
    async def _retire_once(self, started: float, deadline: float) -> None:  # line 1361; finally: await self.kill() line 1393
    async def _close_writer_before(self, until: float) -> bool:  # line 1408
    async def _wait_exit(self, until: float) -> None:  # line 1446
    async def kill(self) -> None:  # line 1464; first statement block starts at line 1481
        #   executor shutdown rule, lines 1531-1537:
        #   if self._owns_executor: self._executor.shutdown(wait=False, cancel_futures=True)
        #   self._stdio_executor.shutdown(wait=False, cancel_futures=True)
        #   self._lifecycle_executor.shutdown(wait=False, cancel_futures=True)

# packages/ai-parrot/tests/repl_worker/test_handle.py
SLOW_BOOTSTRAP = {"setup_code": "import time\ntime.sleep(3)"}  # line 56 (repl_kwargs; delays readiness ~3 s)
def report_dir(tmp_path, monkeypatch):  # line 60 (fixture; patches STATIC_DIR for host and worker)
def real_worker_config():  # line 75 (fixture; WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=5,
    #   prewarm_pool_size=0))
async def _ready_handle(config: WorkerConfig, report_dir: str, **kwargs) -> WorkerHandle:  # line 797 (kwargs -> WorkerHandle)
def _assert_torn_down(handle: WorkerHandle) -> None:  # line 805 (returncode set; pipes, _ready_task, _stdio_task,
    #   _observer_task and _pending_reply all None)
class TestGracefulRetirement:  # line 815
    async def test_kill_preempts_retire(self, real_worker_config, report_dir):  # line 912 — last test in the file

# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py (read only — TASK-6680 changes it)
def _reclaim_closed_loops() -> None:  # line 292; calls handle.kill_now() at line 298

# CPython 3.12.3 (the venv; requires-python ">=3.11.5,<3.14" at packages/ai-parrot/pyproject.toml:18)
# asyncio/mixins.py:9-21  class _LoopBoundMixin: _loop = None; _get_loop() raises
#   RuntimeError(f'{self!r} is bound to a different event loop') when the running loop is not self._loop
# asyncio/locks.py:98-105 Lock.acquire(): an uncontended acquire never calls _get_loop(); a contended one does
# asyncio/futures.py:394-402 _chain_future._call_set_state(): returns when the destination future is
#   cancelled and its loop is closed (an executor job ending after loop A closed raises nothing)
# asyncio.Future.get_loop() / asyncio.Task.get_loop(): public; return the loop the object is bound to
```

### Does NOT Exist

- ~~`WorkerHandle.close_now`~~ — created by this task (`grep -c close_now handle.py` = 0).
- ~~`WorkerHandle._drop_closed_loop_state`~~ — created by this task.
- ~~`WorkerHandle._loop` / `WorkerHandle._start_loop` / `WorkerHandle._owning_loop`~~ — the handle records no loop;
  use each future's or task's `get_loop()`.
- ~~`WorkerHandle.close()` / `WorkerHandle.aclose()`~~ — no such methods.
- ~~`_late_spawn_task` in `__init__`~~ — it is only assigned in `start()`'s cancel path (line 389).
- ~~A public `asyncio.Lock` API that reports or rebinds its loop~~ — only the private `_loop` attribute exists.
- ~~`TestClosedLoopTeardown`, `_start_on_a_closed_loop`~~ in test_handle.py — created by this task.
- ~~Any `is_closed()` check in handle.py~~ — none today (the only one in the package is `pool.py:295`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/handle.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_handle.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle._fail_ready",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.kill",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.retire",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle._retire_once"
  ]
}
```

---

## Implementation Notes

### Why each closed-loop object raises

Verified against CPython 3.12.3 (see the Codebase Contract):

| Object of closed loop A | Operation on loop B | Result |
|---|---|---|
| pending `_ready` future | `set_exception()` then `add_done_callback()` (`_fail_ready`) | `loop.call_soon` on A: `RuntimeError('Event loop is closed')` — the issue's traceback |
| pending task or future | `cancel()` with callbacks; `add_done_callback()` on a done one | the same `RuntimeError` |
| pending task or future | `await` | `RuntimeError` (attached to a different loop) |
| `asyncio.Lock` whose `_loop` is A | contended `acquire()` | `RuntimeError` (bound to a different event loop) |

`asyncio.run()` cancels its pending tasks before it closes the loop, but a plain future is never cancelled. A
cancelled `_ready_task` leaves `_ready` pending (handle.py:511). That is why a handle that was still booting when
loop A closed fails today, and a ready one does not.

### Key Constraints

- Never cancel, await, resolve or add a callback to an object whose `get_loop().is_closed()`.
- Touch only objects of a closed loop. On the handle's own live loop every existing test must pass unchanged.
- Keep `self._ready` itself (do not set it to `None`): `_fail_ready` leaves it alone and `is_ready` stays `False`.
- `close_now()` kills and reaps before it closes the pipes, so an executor thread still reading `_from_worker` sees
  EOF first. It follows `kill()`'s ownership rule: shut `self._executor` down only when `self._owns_executor` (an
  injected executor belongs to `WorkerPool`).
- `close_now()` sets `_to_worker` / `_from_worker` to `None` after closing them, like `kill()`. TASK-6680's "reclaim
  closes pipes" test must capture the file objects before the reclaim and assert `.closed` on them.
- Locks are replaced only when their private `_loop` is a closed loop. Read it with
  `getattr(lock, "_loop", None)` (with a default, so ruff B009 does not fire).
- Log with `logger.debug` (module logger); no `print`. 120 columns. No new import, no new dependency.

### References in Codebase

- `handle.py:1464-1537` `kill()` — teardown order and executor shutdown rule to mirror in `close_now()`.
- `handle.py:929-943` `kill_now()` — the loop-free kill that `close_now()` builds on.
- `pool.py:292-300` `_reclaim_closed_loops()` — future caller of `close_now()` (TASK-6680).
- `test_pool.py:1811-1842` — the existing two-loop test pattern (sync test, one `asyncio.run()` per loop).

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)

1. Append the test block to `test_handle.py` and run it on the unpatched handle — *why*: the `booting` kill and
   retire cases and the `_fail_ready` test must fail with `RuntimeError('Event loop is closed')`, and the
   `close_now` test with `AttributeError`; that proves they cover the bug.
2. Insert `close_now()` and `_drop_closed_loop_state()` before `_kill_process()` — *why*: one helper owns the
   closed-loop rule, and `close_now()` sits next to `kill_now()`, which it builds on.
3. Replace `_fail_ready()` with the guarded version — *why*: Scope item 1, the direct cause of issue:06a7086360d5.
4. Call `self._drop_closed_loop_state()` first in `kill()` — *why*: every later step of `kill()` then sees `None`
   for closed-loop tasks and a usable `_kill_lock`.
5. Replace `retire()`'s body and call the helper in `_retire_once()` — *why*: `_retire_once()` takes `_lock`,
   drains `_pending_reply` and kills under `_kill_lock` before its `finally: await self.kill()`.
6. Run the whole of `test_handle.py`, then `ruff check` on both files — *why*: same-loop behaviour must not change.

### `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` (MODIFY)

**Edit 1 — replace `_fail_ready` (lines 567-579).**

```python
# occurrences: 1 (verified: grep -cF '    def _fail_ready(self, message: str) -> None:' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# REPLACE the whole method starting at `    def _fail_ready(self, message: str) -> None:` (verified: handle.py:567)
    def _fail_ready(self, message: str) -> None:
        """Resolve the readiness future with a `WorkerBootstrapError`.

        Leaves the future untouched when its event loop is already closed
        (FEAT-1060 M1, issue:06a7086360d5): resolving it would schedule its
        callbacks on that loop and raise ``RuntimeError``. Nobody can await it
        any more.

        Args:
            message: Non-empty, human-readable cause (spec G3).
        """
        if self._ready is None or self._ready.done():
            return
        if self._ready.get_loop().is_closed():
            logger.debug("WorkerHandle: readiness future belongs to a closed event loop; left unresolved")
            return
        self._ready.set_exception(WorkerBootstrapError(message))
        # Mark the exception as retrieved: `wait_ready()` may legitimately
        # never be called (e.g. the handle is killed straight away), and an
        # unretrieved Future exception logs a spurious warning at GC time.
        self._ready.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
```

**Why**: the guard sits after the `done()` check, so a resolved future keeps today's early return. Only the
closed-loop branch and the docstring paragraph are new; the last four lines are unchanged.

**Edit 2 — insert `close_now` and `_drop_closed_loop_state` before `_kill_process`.**

```python
# occurrences: 1 (verified: grep -cF '    async def _kill_process(self) -> None:' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# BEFORE — insert above `    async def _kill_process(self) -> None:` (verified: handle.py:945), i.e. right after kill_now()
    def close_now(self) -> bool:
        """Kill, reap and close the host side without an event loop (the owning loop is closed).

        Returns:
            True once no child process is left; the control pipes are closed either way.
        """
        # FEAT-1060 M1 (issue:0d6a736cd5cd): kill and reap first, so the child's pipe ends close and an
        # executor thread still reading `self._from_worker` sees EOF before the host side is closed under it.
        reaped = self.kill_now()
        for stream in (self._to_worker, self._from_worker):
            if stream is not None:
                with contextlib.suppress(OSError, ValueError):
                    stream.close()
        self._to_worker = None
        self._from_worker = None
        # Same ownership rule as kill(): an injected executor belongs to its owner (e.g. WorkerPool).
        if self._owns_executor:
            self._executor.shutdown(wait=False, cancel_futures=True)
        self._stdio_executor.shutdown(wait=False, cancel_futures=True)
        self._lifecycle_executor.shutdown(wait=False, cancel_futures=True)
        logger.debug(
            "WorkerHandle: closed pid=%s without an event loop (child left: %s)",
            self._proc.pid if self._proc is not None else None,
            not reaped,
        )
        return reaped

    def _drop_closed_loop_state(self) -> None:
        """Forget every task, future and lock that belongs to an already closed event loop.

        FEAT-1060 M1 (issue:06a7086360d5): a handle started on loop A can be torn
        down by :meth:`kill` or :meth:`retire` on a running loop B after A closed.
        Cancelling, awaiting or resolving an object of A schedules a callback on A
        and raises ``RuntimeError('Event loop is closed')``, and a contended
        ``asyncio.Lock`` bound to A raises ``RuntimeError`` on B. Such tasks and
        futures are dropped (never cancelled, awaited or resolved) and such locks
        are replaced. ``self._ready`` is kept: :meth:`_fail_ready` leaves it alone.
        Objects of a live loop are never touched, so teardown on the handle's own
        loop is unchanged.
        """
        for name in (
            "_late_spawn_task",
            "_ready_task",
            "_bootstrap_stall_task",
            "_observer_task",
            "_stdio_task",
            "_pending_reply",
        ):
            # `_late_spawn_task` exists only after a start() cancelled mid-spawn.
            future = getattr(self, name, None)
            if future is not None and future.get_loop().is_closed():
                logger.debug("WorkerHandle: dropping %s of a closed event loop", name)
                setattr(self, name, None)
        for name in ("_lock", "_kill_lock"):
            # asyncio.Lock records the loop of its first contended acquire in `_loop`
            # (asyncio.mixins._LoopBoundMixin, CPython >= 3.10); None means unbound.
            bound = getattr(getattr(self, name), "_loop", None)
            if bound is not None and bound.is_closed():
                logger.debug("WorkerHandle: replacing %s bound to a closed event loop", name)
                setattr(self, name, asyncio.Lock())
```

**Why**: spec M1 fixes the `close_now()` signature and docstring; keep them verbatim. A lock bound to a closed loop
has no live holder there (`asyncio.run()` cancels its tasks, which release it), and keeping it would raise on the
first contended acquire on loop B, so it is replaced. `_retire_task` is not in the tuple on purpose: `kill()` runs
inside the live retirement task, and `retire()` handles a stale one itself (Edit 4).

**Edit 3 — call the helper first in `kill`.**

```python
# occurrences: 1 (verified: grep -cF '        # FEAT-1046 M2/AC6: a start() cancelled mid-spawn left a retained' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# BEFORE — insert above `        # FEAT-1046 M2/AC6: a start() cancelled mid-spawn left a retained` (verified: handle.py:1481),
# i.e. as the first statement after kill()'s docstring
        # FEAT-1060 M1 (issue:06a7086360d5): on a loop other than the closed one this handle started on,
        # forget that loop's tasks, futures and locks before the steps below cancel, await or acquire them.
        self._drop_closed_loop_state()
```

**Why**: after the call, the late-spawn join, the `_ready_task` / stall-watcher / observer / stdio cancels and the
`_pending_reply` cancel all see `None` for closed-loop objects and skip themselves. `_kill_process()` gets a usable
`_kill_lock`, and `_fail_ready()` (Edit 1) leaves `_ready` alone. No other line of `kill()` changes.

**Edit 4 — replace `retire`'s body (lines 1353-1359) and add one call in `_retire_once`.**

```python
# occurrences: 1 (verified: grep -cF '        task = getattr(self, "_retire_task", None)' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# REPLACE lines 1353-1359 of retire(), from `        task = getattr(self, "_retire_task", None)` through
# `        await asyncio.shield(task)` (verified: handle.py:1353, 1359), with:
        task = getattr(self, "_retire_task", None)
        if task is not None and task.get_loop().is_closed() and (task.cancelled() or not task.done()):
            # FEAT-1060 M1: a retirement retained by a closed loop never finished and cannot be joined from
            # this loop; start a fresh one here. A finished one is joined below as before.
            logger.debug("WorkerHandle: restarting a retirement left unfinished by a closed event loop")
            task = self._retire_task = None
        if task is None:
            self._retiring = True  # fences _send() for this generation
            task = self._retire_task = asyncio.get_event_loop().create_task(
                self._retire_once(time.monotonic(), deadline), context=contextvars.Context()
            )
        await asyncio.shield(task)

# occurrences: 1 (verified: grep -cF '        escalate_at = started + _RETIRE_TERMINATE_FRACTION * max(0.0, deadline - started)' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# AFTER — insert below `        escalate_at = started + _RETIRE_TERMINATE_FRACTION * max(0.0, deadline - started)`
# (verified: handle.py:1369, inside _retire_once)
        # FEAT-1060 M1: drop a closed start loop's tasks, futures and locks before draining (`_lock`,
        # `_pending_reply`) or killing (`_kill_lock`) touches them on this loop.
        self._drop_closed_loop_state()
```

**Why**: `asyncio.shield()` returns a done task as is, so awaiting a finished retirement of a closed loop is
loop-free and keeps its recorded outcome. A cancelled or pending one would raise `CancelledError` or `RuntimeError`,
so it restarts. Also append one sentence to `retire()`'s docstring: "A retirement left unfinished by a closed event
loop restarts on the caller's loop (FEAT-1060 M1)."

### `packages/ai-parrot/tests/repl_worker/test_handle.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -cF '    async def test_kill_preempts_retire(self, real_worker_config, report_dir):' packages/ai-parrot/tests/repl_worker/test_handle.py)
# APPEND at end of file — after the body of `test_kill_preempts_retire` (verified: test_handle.py:912, the
# last test; the file ends at line 925 with `            await handle.kill()`)


def _start_on_a_closed_loop(config: WorkerConfig, report_dir: str, *, ready: bool, **kwargs) -> WorkerHandle:
    """Start a real worker on a throwaway ``asyncio.run()`` loop and return it once that loop is closed.

    ``ready=False`` boots with ``SLOW_BOOTSTRAP``, so the readiness future is still pending when the loop closes.
    """
    if ready:
        return asyncio.run(_ready_handle(config, report_dir, **kwargs))
    handle = WorkerHandle(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP, **kwargs)
    asyncio.run(handle.start())
    return handle


class TestClosedLoopTeardown:
    """FEAT-1060 M1: a handle whose start loop closed is torn down from another loop, or without one.

    Sync tests on purpose: each ``asyncio.run()`` owns one loop (same pattern as test_pool.py's moved-pool test).
    """

    def test_fail_ready_leaves_a_closed_loops_future_alone(self, real_worker_config):
        """``_fail_ready()`` neither raises nor resolves a readiness future of a closed loop."""
        # FILL IN: handle = WorkerHandle(real_worker_config); loop = asyncio.new_event_loop();
        #   handle._ready = loop.create_future(); loop.close(); handle._fail_ready("x") raises nothing;
        #   assert not handle._ready.done(); finally handle.close_now() to shut its executors
        #   — bounded by: no worker spawned; Scope item 1

    @pytest.mark.parametrize("ready", [False, True], ids=["booting", "ready"])
    def test_kill_from_a_second_loop_after_the_first_closed(self, real_worker_config, report_dir, ready):
        """``kill()`` on loop B raises nothing and leaves no child for a handle started on closed loop A."""
        # FILL IN: handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=ready); proc = handle._proc;
        #   booting: assert not handle._ready.done() before the kill; asyncio.run(handle.kill());
        #   assert proc.returncode is not None; _assert_torn_down(handle);
        #   booting: assert not handle._ready.done() and handle.is_ready is False;
        #   finally handle.kill_now() as a safety net — bounded by: spec §4 "kill from a second loop"

    @pytest.mark.parametrize("ready", [False, True], ids=["booting", "ready"])
    def test_retire_from_a_second_loop_after_the_first_closed(self, real_worker_config, report_dir, ready):
        """``retire()`` on loop B raises nothing, records an outcome and tears the handle down."""
        # FILL IN: handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=ready); proc = handle._proc;
        #   asyncio.run(handle.retire(deadline=time.monotonic() + 5)); assert proc.returncode is not None;
        #   _assert_torn_down(handle); ready: assert handle._retirement_outcome == "graceful";
        #   booting: assert handle._retirement_outcome is not None (EOF or SIGTERM, timing-dependent);
        #   finally handle.kill_now() — bounded by: spec §5 "No RuntimeError from kill(), retire() or _fail_ready()"

    def test_close_now_closes_both_pipes_and_is_idempotent(self, real_worker_config, report_dir):
        """``close_now()`` reaps the child, closes both pipes and the owned executors; a second call is a no-op."""
        # FILL IN: injected = concurrent.futures.ThreadPoolExecutor(max_workers=4);
        #   handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=True, executor=injected);
        #   capture proc, to_worker = handle._to_worker, from_worker = handle._from_worker;
        #   assert handle.close_now() is True; assert to_worker.closed and from_worker.closed;
        #   assert handle._to_worker is None and handle._from_worker is None; assert proc.returncode is not None;
        #   pytest.raises(RuntimeError) on handle._lifecycle_executor.submit(int) and handle._stdio_executor.submit(int);
        #   assert injected.submit(int, "1").result(timeout=5) == 1 (not shut down);
        #   assert handle.close_now() is True again and nothing changed;
        #   finally handle.kill_now(); injected.shutdown(wait=False) — bounded by: spec §4 "close_now"
```

**Why**: the `booting` cases are the regressions: `_ready` is still pending on closed loop A, so today's `kill()`
raises in `_fail_ready()`. The `ready` cases guard the common path. Every test that spawns a child calls
`kill_now()` in `finally`, so a failing assertion never leaks a worker.

### FILL IN checklist

- [ ] `test_handle.py::TestClosedLoopTeardown::test_fail_ready_leaves_a_closed_loops_future_alone` — no spawn;
      bounded by Scope item 1.
- [ ] `test_handle.py::TestClosedLoopTeardown::test_kill_from_a_second_loop_after_the_first_closed` — both params;
      bounded by spec §4.
- [ ] `test_handle.py::TestClosedLoopTeardown::test_retire_from_a_second_loop_after_the_first_closed` — outcome
      assertion per param; bounded by spec §5.
- [ ] `test_handle.py::TestClosedLoopTeardown::test_close_now_closes_both_pipes_and_is_idempotent` — the injected
      executor survives; bounded by spec §4.
- [ ] Step 1 confirmed: the `booting` cases and the `_fail_ready` test fail before the handle.py edits.

---

## Acceptance Criteria

- [ ] `_fail_ready()` returns without touching `self._ready` when that future's loop is closed.
- [ ] `kill()` awaited on loop B for a handle started on closed loop A (booting or ready) raises nothing, reaps the
      child and leaves no pipe, task or parked reply (`_assert_torn_down` holds).
- [ ] `retire()` on loop B for such a handle raises nothing, records `_retirement_outcome` and tears the handle down.
- [ ] No `RuntimeError('Event loop is closed')` from `kill()`, `retire()` or `_fail_ready()` on that path.
- [ ] `WorkerHandle.close_now() -> bool` exists with the spec M1 docstring. It returns `True` once no child is left,
      closes both control pipes, shuts down the self-owned executors without waiting, never shuts down an injected
      executor, and a second call is a no-op.
- [ ] Every pre-existing test in `test_handle.py` passes unchanged (same-loop behaviour unchanged).
- [ ] `pool.py`, `test_pool.py` and every file outside the Files table are untouched; no new import or dependency.
- [ ] `ruff check packages/ai-parrot/src/parrot/tools/repl_worker/handle.py packages/ai-parrot/tests/repl_worker/test_handle.py`
      reports no finding that is not already present on origin/dev.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_handle.py -q`

---

## Test Specification

All new tests live in `TestClosedLoopTeardown` (blueprint above). They are sync `def` tests: each loop is one
`asyncio.run()`. They use the existing `report_dir` and `real_worker_config` fixtures and the `_ready_handle`,
`_assert_torn_down` and `SLOW_BOOTSTRAP` helpers. Real worker processes; no mocks of the handle.

| Test | Arrange | Assert |
|---|---|---|
| `test_fail_ready_leaves_a_closed_loops_future_alone` | handle (no spawn) whose `_ready` is a future of a closed `new_event_loop()` | `_fail_ready("x")` raises nothing; `_ready` still not done |
| `test_kill_from_a_second_loop_after_the_first_closed[booting]` | started with `SLOW_BOOTSTRAP` on loop A, A closed, `_ready` pending | `asyncio.run(handle.kill())` raises nothing; `proc.returncode` set; `_assert_torn_down`; `_ready` still pending; `is_ready` False |
| `test_kill_from_a_second_loop_after_the_first_closed[ready]` | ready on loop A, A closed | same, without the `_ready` checks |
| `test_retire_from_a_second_loop_after_the_first_closed[booting]` | as for kill | `asyncio.run(handle.retire(deadline=now + 5))` raises nothing; reaped; torn down; outcome not None |
| `test_retire_from_a_second_loop_after_the_first_closed[ready]` | as for kill | same; outcome `"graceful"` |
| `test_close_now_closes_both_pipes_and_is_idempotent` | ready on loop A with an injected executor, A closed | returns True; both captured pipes `.closed` and attributes None; reaped; owned executors refuse `submit`; the injected one still runs work; second call True and a no-op |

Before the handle.py edits, the `booting` cases and the `_fail_ready` test fail with
`RuntimeError('Event loop is closed')`, and the `close_now` test fails with `AttributeError`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-registry-tech-debt --feature-id FEAT-1060`)
2. **Read the spec** at the path listed above for full context (§3 M1, §4, §5)
3. **Check dependencies** — none for this task. TASK-6680 depends on it (it calls `close_now()`).
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/repl-worker-registry-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6679 repl-worker-registry-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6679
- Feature: repl-worker-registry-tech-debt
- Implementation SHA: f150560f3c148d06f78dbd167774f5cc1c546b72
- Closed at (UTC): 2026-12-20T00:53:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 334.6s · Tokens: 2244527 in / 11132 out |
