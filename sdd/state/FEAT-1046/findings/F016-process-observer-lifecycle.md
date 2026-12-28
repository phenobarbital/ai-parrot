---
id: F016
query_id: Q030
type: read
intent: "Read the ProcessObserver task lifecycle (start/stop, what it captures)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-021]
parent_id: null
depth: 0
---

# F016 — ProcessObserver task lifecycle and captured references

## Summary

`ProcessObserver` is owned by one `WorkerHandle`; it holds only the worker `pid`, the `WorkerConfig`, a bounded sample ring and the `on_hard_breach` callback (the handle's bound method `_on_observer_hard_breach`). `run()` never raises: it returns on non-POSIX hosts, on `psutil` errors, when the process disappears, or right after awaiting the one-shot hard-breach callback; otherwise it samples every `observer_poll_ms` (default 500 ms). In the lines read it has no stop method - it is stopped by cancelling the task in `WorkerHandle.kill()` (handle.py:1244-1248). Region read: 125-232 of 392.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`
  lines: 165-167
  symbol: `ProcessObserver.__init__`
  excerpt: |
            self.pid = pid
            self._config = config
            self._on_hard_breach = on_hard_breach

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`
  lines: 195-203
  symbol: `ProcessObserver.run (early exits)`
  excerpt: |
            if os.name != "posix":
                self._unavailable = True
                return
    
            try:
                proc = psutil.Process(self.pid)
            except psutil.Error:
                self._unavailable = True
                return

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`
  lines: 208-215
  symbol: `ProcessObserver.run (sampling loop)`
  excerpt: |
            while True:
                try:
                    sample = self._take_sample(proc, wchan_supported)
                except psutil.NoSuchProcess:
                    return
                except psutil.AccessDenied:
                    self._unavailable = True
                    return

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`
  lines: 224-231
  symbol: `ProcessObserver.run (hard breach)`
  excerpt: |
                if self._check_hard_breach(sample.rss):
                    try:
                        await self._on_hard_breach(self._memory_verdict)
                    except Exception:  # noqa: BLE001 - defensive, spec: "never raises"
                        logger.exception("ProcessObserver(pid=%s): on_hard_breach callback raised", self.pid)
                    return
    
                await asyncio.sleep(poll_s)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1244-1248
  symbol: `WorkerHandle.kill (observer task)`
  excerpt: |
            if self._observer_task is not None:
                self._observer_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._observer_task
                self._observer_task = None

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 370-371
  symbol: `WorkerHandle.start (observer creation)`
  excerpt: |
            self.observer = ProcessObserver(self._proc.pid, self._config, on_hard_breach=self._on_observer_hard_breach)
            self._observer_task = loop.create_task(self.observer.run())

## Notes

- The observer does not capture the clone, the request or the DatasetManager directly; its only reference chain is observer -> handle. What it can pin is the contextvars context its TASK was created in (FC-011).
- One observer task per live worker at 2 Hz: with a shared per-agent pool the task count follows live workers (bounded by the ceiling), not turns.
