---
id: FC-011
query_id: Q020
type: grep
intent: "Find long-lived tasks and context capture inside repl_worker (maintenance, replenish, pipe readers, observer)."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 140
parent_id: null
depth: 0
---

# FC-011 — Task creation and context capture inside repl_worker

## Summary

14 matches, zero for `copy_context` or `contextvars`: no task in the package is created with an explicit or clean context. Long-lived tasks: `WorkerPool._maintenance_task` (pool.py:230, lives until `shutdown()`), pool background top-ups (pool.py:235-237, tracked in `_background_tasks`), and per-handle `_stdio_task` (handle.py:364), `_observer_task` (371), `_ready_task` (379) and optional `_bootstrap_stall_task` (384), all created in `WorkerHandle.start()` and cancelled+awaited in `WorkerHandle.kill()`. The `add_done_callback` hits are exception-swallowing lambdas on executor futures plus `_background_tasks.discard`.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 230
  symbol: `WorkerPool._ensure_started`
  excerpt: |
            self._maintenance_task = loop.create_task(self._maintenance_loop())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 235
  symbol: `WorkerPool._track_background`
  excerpt: |
            task = asyncio.get_event_loop().create_task(coro)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 237
  symbol: `WorkerPool._track_background (discard callback)`
  excerpt: |
            task.add_done_callback(self._background_tasks.discard)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 364
  symbol: `WorkerHandle.start (_stdio_task)`
  excerpt: |
            self._stdio_task = loop.create_task(self._drain_stdio())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 371
  symbol: `WorkerHandle.start (_observer_task)`
  excerpt: |
            self._observer_task = loop.create_task(self.observer.run())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 379
  symbol: `WorkerHandle.start (_ready_task)`
  excerpt: |
            self._ready_task = loop.create_task(self._await_ready())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 384
  symbol: `WorkerHandle.start (_bootstrap_stall_task)`
  excerpt: |
                self._bootstrap_stall_task = loop.create_task(self._watch_bootstrap_stall())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/inprocess.py`
  lines: 193
  symbol: `InProcessHandle (future callback)`
  excerpt: |
                    future.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)

## Notes

- Stage A.5 targets exactly these six creation sites (2 in pool.py, 4 in handle.py). Handle tasks die with the worker; the maintenance task is the only one with no natural end today.
- Handle tasks are created from whichever context called `start()`: a request (cold `acquire`) or the top-up task (itself a copy of a request context).
- `asyncio.get_event_loop()` is used at every site (pool.py:229, 235; handle.py:323) - relevant if the registry must bind a pool to the app's loop.
- [cross-lane: type=git_log, intent=confirm whether ccbd738fda touched task creation/context handling in pool.py or only _evict_idle/_last_used]
