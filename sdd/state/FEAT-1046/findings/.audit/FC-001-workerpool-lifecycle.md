---
id: FC-001
query_id: Q010
type: read
intent: "Read the WorkerPool in full: _ensure_started, acquire, release, maintenance task, prewarm, shutdown, counters."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 1180
parent_id: null
depth: 0
---

# FC-001 — WorkerPool lifecycle: lazy start, prewarm, maintenance sweep, acquire/release, shutdown

## Summary

`WorkerPool` (656 lines, read in full) starts lazily on the first `acquire()`: `_ensure_started()` creates ONE `_maintenance_loop` task with `loop.create_task(...)` and fires `_top_up_prewarmed()` through `_track_background()`; neither call passes `context=`, so both tasks run in a copy of the first caller's contextvars context. The sweep interval is `min(5, max(1, idle_ttl/10))` s; `_evict_idle()` kills session workers idle > `idle_ttl_seconds` and (already in this checkout) the prewarmed spares once the pool holds no session and `_last_used` is older than the TTL. `acquire()` updates `_last_used` and `_last_active[session]`; `release()` updates both too. `shutdown()` sets `_started=False`, cancels+awaits the maintenance task and tracked background tasks, then awaits `handle.kill()` for every bound and prewarmed worker. There is no 'closing' state, no borrow/lease count, no wait queue (ceiling -> immediate `WorkerPoolExhaustedError`), and no per-pool metrics beyond `memory_summary()` / `restart_count()`.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 146-151
  symbol: `WorkerPool.__init__`
  excerpt: |
            self._sessions: dict[str, WorkerHandle] = {}
            self._last_active: dict[str, float] = {}
            self._prewarmed: list[WorkerHandle] = []
            #: Monotonic time of the last `acquire()`/`release()` on any session;
            #: tells `_evict_idle()` when the spares serve nobody anymore.
            self._last_used: float = time.monotonic()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 213-217
  symbol: `WorkerPool._effective_ceiling`
  excerpt: |
        def _effective_ceiling(config: WorkerConfig) -> int:
            """Resolve `max_workers` per spec: explicit value, else auto-detected."""
            if config.max_workers > 0:
                return config.max_workers
            return min(max(_CEILING_FLOOR, os.cpu_count() or _CEILING_FLOOR), _CEILING_CAP)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 226-231
  symbol: `WorkerPool._ensure_started`
  excerpt: |
            if self._started:
                return
            self._started = True
            loop = asyncio.get_event_loop()
            self._maintenance_task = loop.create_task(self._maintenance_loop())
            self._track_background(self._top_up_prewarmed())

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 233-238
  symbol: `WorkerPool._track_background`
  excerpt: |
        def _track_background(self, coro) -> asyncio.Task:
            """Fire ``coro`` as a background task, tracked for `shutdown()`."""
            task = asyncio.get_event_loop().create_task(coro)
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
            return task

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 259-265
  symbol: `WorkerPool._top_up_prewarmed`
  excerpt: |
                while True:
                    async with self._lock:
                        if not self._started:
                            return  # shutdown() ran — stop topping up
                        total = len(self._sessions) + len(self._prewarmed)
                        if len(self._prewarmed) >= self._config.prewarm_pool_size or total >= self._ceiling:
                            return

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 351-355
  symbol: `WorkerPool._maintenance_loop`
  excerpt: |
            interval = min(5.0, max(1.0, self._config.idle_ttl_seconds / 10))
            try:
                while True:
                    await asyncio.sleep(interval)
                    await self._evict_idle()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 376-379
  symbol: `WorkerPool._evict_idle`
  excerpt: |
                for session_id, last in list(self._last_active.items()):
                    if now - last > self._config.idle_ttl_seconds:
                        handle = self._sessions.pop(session_id, None)
                        self._last_active.pop(session_id, None)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 386-388
  symbol: `WorkerPool._evict_idle (spare eviction)`
  excerpt: |
                if not self._sessions and now - self._last_used > self._config.idle_ttl_seconds:
                    spares = list(self._prewarmed)
                    self._prewarmed.clear()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 411-413
  symbol: `WorkerPool._evict_under_pressure`
  excerpt: |
            async with self._lock:
                spares = list(self._prewarmed)
                self._prewarmed.clear()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 443-447
  symbol: `WorkerPool.memory_summary`
  excerpt: |
            return {
                "workers": len(workers),
                "rss_total": rss_total,
                "host_available": _effective_host_available_bytes(),
            }

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 542-550
  symbol: `WorkerPool.acquire (start + last-activity)`
  excerpt: |
            await self._ensure_started()
    
            async with self._lock:
                self._last_used = time.monotonic()
                existing = self._sessions.get(session_id)
                if existing is not None:
                    if existing.is_alive:
                        self._last_active[session_id] = time.monotonic()
                        return existing

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 570-576
  symbol: `WorkerPool.acquire (ceiling)`
  excerpt: |
                if not self._prewarmed:
                    total = len(self._sessions) + len(self._prewarmed)
                    if total >= self._ceiling:
                        raise WorkerPoolExhaustedError(
                            f"WorkerPool ceiling reached ({self._ceiling} workers); raise "
                            "WorkerConfig.max_workers to allow more concurrent sessions."
                        )

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 596-605
  symbol: `WorkerPool.acquire (spawn under lock, top-up)`
  excerpt: |
                    handle = await self._spawn_handle()
                    logger.debug("WorkerPool: session %r spawned a fresh worker", session_id)
    
                self._sessions[session_id] = handle
                self._last_active[session_id] = time.monotonic()
    
            # Top up the prewarmed spares in the background — never block the
            # caller who just successfully acquired a worker.
            self._track_background(self._top_up_prewarmed())
            return handle

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 613-615
  symbol: `WorkerPool.release`
  excerpt: |
            async with self._lock:
                if session_id in self._sessions:
                    self._last_active[session_id] = self._last_used = time.monotonic()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 634-640
  symbol: `WorkerPool.shutdown (flag + maintenance task)`
  excerpt: |
            self._started = False
    
            if self._maintenance_task is not None:
                self._maintenance_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._maintenance_task
                self._maintenance_task = None

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 642-646
  symbol: `WorkerPool.shutdown (background tasks)`
  excerpt: |
            tasks = list(self._background_tasks)
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 648-656
  symbol: `WorkerPool.shutdown (kill all)`
  excerpt: |
            async with self._lock:
                handles = list(self._sessions.values()) + list(self._prewarmed)
                self._sessions.clear()
                self._last_active.clear()
                self._prewarmed.clear()
                self._restarts.clear()
    
            for handle in handles:
                await handle.kill()

## Notes

- Context inheritance is an inference from asyncio semantics (`create_task` without `context=` copies the current context); the file contains no `contextvars`/`copy_context` reference (see FC-011). A pool is created per session clone and first touched inside a request, so the never-cancelled maintenance task can pin that request's ContextVar values (session DatasetManager scope, `_REPL_REDIRECTS`, session pandas tool var) - consistent with the source's 'tres tareas con sus managers y tres DataFrames' observation.
- `acquire()` after `shutdown()` restarts the pool (`_started` is the only gate): stage B's 'marcar el pool en cierre, rechazar nuevas adquisiciones' has no existing state to hook into.
- `acquire()` awaits `_spawn_handle()` INSIDE `self._lock` (line 596) - the proposal's 'no sostener el bloqueo global durante E/S' is not the current behaviour. `handle.start()` only spawns (readiness is awaited later in `_send()`), so the lock is held for one `Popen` in an executor thread.
- The ceiling counts `len(_sessions)+len(_prewarmed)` only: a spare being booted by `_top_up_prewarmed` is not counted until appended (re-checked after boot, lines 320-340, surplus spare killed). Workers being killed are removed from the maps before `kill()` is awaited, so 'procesos en retirada' are not counted either.
- Top-up is fired after every successful `acquire()` (line 604) and on start; `_evict_idle` itself does not re-top-up (matches 'no reponer por efecto del propio barrido'). `_top_up_prewarmed` refuses below `host_memory_reserve_bytes` (269-278).
- `shutdown()` is idempotent in the lines read (flags/None checks, cleared maps). It has no deadline: each `handle.kill()` is awaited serially.
