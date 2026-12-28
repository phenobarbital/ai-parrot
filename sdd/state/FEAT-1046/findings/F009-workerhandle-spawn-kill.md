---
id: F009
query_id: Q021
type: read
intent: "Read WorkerHandle spawn / terminate / wait / close paths (child reaping, pipes, fds, failure on start)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-012]
parent_id: null
depth: 0
---

# F009 — WorkerHandle: spawn, pipes/fds, executors, kill and reset

## Summary

`WorkerHandle.start()` opens two `os.pipe()` pairs, spawns `python -m parrot.tools.repl_worker.worker` with `subprocess.Popen(pass_fds=..., stdout=PIPE, stderr=PIPE)` in the executor, closes the child's ends, wraps the parent's ends with `os.fdopen`, then starts the stdio-drain, observer and readiness tasks. Each handle owns two always-private executors (`_stdio_executor`, `_lifecycle_executor`) and optionally a third (`_owns_executor`). `_kill_process()` is SIGKILL + `Popen.wait()` (reaps the child) on the lifecycle executor under `_kill_lock`, idempotent. `kill()` then cancels+awaits readiness, stall-watch, observer and stdio tasks, fails the readiness future, cancels a parked reply, closes both control pipes and shuts down the executors it owns (never a borrowed one). `reset()` sends a `ResetRequest` (namespace reset in place) and clears `known_vars`. Regions read: 226-275, 321-385, 842-869, 1062-1134, 1187-1275.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 232-235
  symbol: `WorkerHandle.__init__ (executor ownership)`
  excerpt: |
            self._owns_executor = executor is None
            self._executor: concurrent.futures.Executor = executor or concurrent.futures.ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="repl-worker-handle"
            )

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 254-256
  symbol: `WorkerHandle.__init__ (_stdio_executor)`
  excerpt: |
            self._stdio_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="repl-worker-stdio"
            )

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 269-271
  symbol: `WorkerHandle.__init__ (_lifecycle_executor)`
  excerpt: |
            self._lifecycle_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="repl-worker-lifecycle"
            )

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 324-325
  symbol: `WorkerHandle.start (pipes)`
  excerpt: |
            to_worker_r, to_worker_w = os.pipe()
            from_worker_r, from_worker_w = os.pipe()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 348-353
  symbol: `WorkerHandle.start (Popen + fd handover)`
  excerpt: |
            self._proc = await loop.run_in_executor(self._executor, _spawn)
            # The parent doesn't need the child's ends of either pipe.
            os.close(to_worker_r)
            os.close(from_worker_w)
            self._to_worker = os.fdopen(to_worker_w, "wb", buffering=0)
            self._from_worker = os.fdopen(from_worker_r, "rb", buffering=0)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 370-371
  symbol: `WorkerHandle.start (observer task)`
  excerpt: |
            self.observer = ProcessObserver(self._proc.pid, self._config, on_hard_breach=self._on_observer_hard_breach)
            self._observer_task = loop.create_task(self.observer.run())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 859-868
  symbol: `WorkerHandle._kill_process`
  excerpt: |
            if self._proc is None or self._proc.poll() is not None:
                return  # nothing alive to kill, or already reaped
            async with self._kill_lock:
                # Re-check under the lock: another path may have killed and reaped
                # the process while we waited for it.
                if self._proc is None or self._proc.poll() is not None:
                    return
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(self._lifecycle_executor, self._proc.kill)
                await loop.run_in_executor(self._lifecycle_executor, self._proc.wait)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1187-1190
  symbol: `WorkerHandle.reset`
  excerpt: |
        async def reset(self) -> None:
            """Reset the worker's REPL environment (equivalent to `reset_environment()`)."""
            await self._send(ResetRequest(), self._namespace_timeout_s)
            self.known_vars = []

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1229-1235
  symbol: `WorkerHandle.kill (process + tasks)`
  excerpt: |
            await self._kill_process()
            # FEAT-500 (AC12): leave no readiness task and no parked reply behind.
            if self._ready_task is not None:
                self._ready_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._ready_task
                self._ready_task = None

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1261-1270
  symbol: `WorkerHandle.kill (pipes + executors)`
  excerpt: |
            for stream in (self._to_worker, self._from_worker):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            self._to_worker = None
            self._from_worker = None
            if self._owns_executor:
                self._executor.shutdown(wait=False, cancel_futures=True)

## Notes

- Candidate leak on spawn failure (from the lines read, to verify with a test): if `Popen` raises at line 348, the four fds from 324-325 are not closed (no try/finally before 350-353), and the pool's generic `except Exception` in `_top_up_prewarmed` (pool.py:305-307) returns without calling `handle.kill()`; `acquire()` (pool.py:596) propagates with the handle unreachable. AC6 'interrumpir spawn' should cover this.
- Child stdout/stderr pipe objects (`self._proc.stdout/.stderr`) are not explicitly closed in `kill()` in the lines read; `_drain_stdio` (595-630) was not read.
- There is no graceful termination step (no SIGTERM/exit request): every retirement is SIGKILL, which is where the proposal's 'escalado a terminacion forzada' ends anyway. `interrupt()` (777) exists for the deadline path only.
- `reset()` is a namespace reset, not a process reset: modules, files, threads and native state survive it - the proposal's isolation caveat stands.
- Unread: `_await_ready` (386-482), `_send` (636-739), `interrupt` (777-841), `execute` (973-1026).
