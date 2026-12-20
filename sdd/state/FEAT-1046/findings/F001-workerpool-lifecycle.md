---
id: F001
query_id: Q010, Q020, Q028, Q041
type: read
intent: "Read the WorkerPool in full: _ensure_started, acquire, release, maintenance task, prewarm, shutdown, counters."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-001, FC-011, FC-019, FG-002]
parent_id: null
depth: 0
---

# F001 — WorkerPool lifecycle: lazy start, prewarm, maintenance sweep, acquire/release, shutdown

## Summary

(FC-001) `WorkerPool` (656 lines, read in full) starts lazily on the first `acquire()`: `_ensure_started()` creates ONE `_maintenance_loop` task with `loop.create_task(...)` and fires `_top_up_prewarmed()` through `_track_background()`; neither call passes `context=`, so both tasks run in a copy of the first caller's contextvars context. The sweep interval is `min(5, max(1, idle_ttl/10))` s; `_evict_idle()` kills session workers idle > `idle_ttl_seconds` and (already in this checkout) the prewarmed spares once the pool holds no session and `_last_used` is older than the TTL. `acquire()` updates `_last_used` and `_last_active[session]`; `release()` updates both too. `shutdown()` sets `_started=False`, cancels+awaits the maintenance task and tracked background tasks, then awaits `handle.kill()` for every bound and prewarmed worker. There is no 'closing' state, no borrow/lease count, no wait queue (ceiling -> immediate `WorkerPoolExhaustedError`), and no per-pool metrics beyond `memory_summary()` / `restart_count()`.

(FC-011) 14 matches, zero for `copy_context` or `contextvars`: no task in the package is created with an explicit or clean context. Long-lived tasks: `WorkerPool._maintenance_task` (pool.py:230, lives until `shutdown()`), pool background top-ups (pool.py:235-237, tracked in `_background_tasks`), and per-handle `_stdio_task` (handle.py:364), `_observer_task` (371), `_ready_task` (379) and optional `_bootstrap_stall_task` (384), all created in `WorkerHandle.start()` and cancelled+awaited in `WorkerHandle.kill()`. The `add_done_callback` hits are exception-swallowing lambdas on executor futures plus `_background_tasks.discard`.

(FC-019) No matches found for `metric|counter|gauge|prometheus|otel` (case-insensitive) under `packages/ai-parrot/src/parrot/tools/repl_worker/`. The package's only observability surfaces are log lines, `WorkerPool.memory_summary()` (workers / rss_total / host_available), `WorkerPool.restart_count()` and the per-handle `ProcessObserver` samples/verdicts.

(FG-002) `ccbd738fda` (2026-12-17, Jesus Lara) changes 2 files, +74/-3: `pool.py` (+23/-3) and `tests/repl_worker/test_pool.py` (+51). Before it, `WorkerPool._evict_idle()` only killed session-bound workers; spares (2 by default, "~240 MB each" per the message) stayed until host shutdown. It adds a pool-wide `_last_used` timestamp, stamped in `acquire()` and `release()`, and `_evict_idle()` now drains `_prewarmed` when the pool has no session and `_last_used` is older than `idle_ttl_seconds`. It kills processes only: the maintenance task, the pool object and its owner are not stopped, and the next `acquire` tops the spares up again.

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

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 519-525
  symbol: `WorkerPool.restart_count`
  excerpt: |
            now = time.monotonic()
            recent = [t for t in self._restarts.get(session_id, []) if now - t <= _RESTART_WINDOW_S]
            if recent:
                self._restarts[session_id] = recent
            else:
                self._restarts.pop(session_id, None)
            return len(recent)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 342-347
  symbol: `WorkerPool._top_up_prewarmed (bootstrap_ms log)`
  excerpt: |
                    logger.debug(
                        "WorkerPool: prewarmed worker ready (pid=%s, bootstrap_ms=%d, pool size=%d)",
                        ready.pid,
                        ready.bootstrap_ms,
                        len(self._prewarmed),
                    )

- sha: `ccbd738fda11d7808c99dbd637fb110587870257` | 2026-12-17 | Jesus Lara | fix(repl-worker): evict the prewarmed spares of an idle pool
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`, `packages/ai-parrot/tests/repl_worker/test_pool.py`
  message body: "The idle sweep only stopped workers bound to a session. A pool usually belongs to one chat session, so its spares (2 by default, ~240 MB each) stayed resident until host shutdown after the session expired. They are now stopped once the pool has no session and was unused for the TTL."

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 149-151 (from hunk header @@ +146,9)
  symbol: `WorkerPool.__init__`
  excerpt: |
    +        #: Monotonic time of the last `acquire()`/`release()` on any session;
    +        #: tells `_evict_idle()` when the spares serve nobody anymore.
    +        self._last_used: float = time.monotonic()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 364-395 (from hunk headers @@ +362,16 and @@ +383,16)
  symbol: `WorkerPool._evict_idle`
  excerpt: |
    +        spares: list[WorkerHandle] = []
         async with self._lock:
    ...
    +            if not self._sessions and now - self._last_used > self._config.idle_ttl_seconds:
    +                spares = list(self._prewarmed)
    +                self._prewarmed.clear()
    ...
    +        if spares:
    +            logger.info("WorkerPool: evicting %d prewarmed spare(s) of an idle pool", len(spares))
    +        for handle in spares:
    +            await handle.kill()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: ~545 (hunk @@ +542,7)
  symbol: `WorkerPool.acquire`
  excerpt: |
         async with self._lock:
    +            self._last_used = time.monotonic()
                 existing = self._sessions.get(session_id)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: ~615 (hunk @@ +612,7)
  symbol: `WorkerPool.release`
  excerpt: |
             if session_id in self._sessions:
    -                self._last_active[session_id] = time.monotonic()
    +                self._last_active[session_id] = self._last_used = time.monotonic()

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 109-158 (hunk @@ +106,57)
  symbol: `TestWorkerPool.test_idle_pool_evicts_prewarmed_spares`, `TestWorkerPool.test_spares_survive_while_a_session_is_active`
  excerpt: |
    +            await asyncio.sleep(config.idle_ttl_seconds + 2)
    +            assert bound.is_alive is False
    +            assert spare.is_alive is False
    +            assert pool._prewarmed == []
    +            again = await pool.acquire("a")
    +            assert again.is_alive

## Notes

- Context inheritance is an inference from asyncio semantics (`create_task` without `context=` copies the current context); the file contains no `contextvars`/`copy_context` reference (see FC-011). A pool is created per session clone and first touched inside a request, so the never-cancelled maintenance task can pin that request's ContextVar values (session DatasetManager scope, `_REPL_REDIRECTS`, session pandas tool var) - consistent with the source's 'tres tareas con sus managers y tres DataFrames' observation.
- `acquire()` after `shutdown()` restarts the pool (`_started` is the only gate): stage B's 'marcar el pool en cierre, rechazar nuevas adquisiciones' has no existing state to hook into.
- `acquire()` awaits `_spawn_handle()` INSIDE `self._lock` (line 596) - the proposal's 'no sostener el bloqueo global durante E/S' is not the current behaviour. `handle.start()` only spawns (readiness is awaited later in `_send()`), so the lock is held for one `Popen` in an executor thread.
- The ceiling counts `len(_sessions)+len(_prewarmed)` only: a spare being booted by `_top_up_prewarmed` is not counted until appended (re-checked after boot, lines 320-340, surplus spare killed). Workers being killed are removed from the maps before `kill()` is awaited, so 'procesos en retirada' are not counted either.
- Top-up is fired after every successful `acquire()` (line 604) and on start; `_evict_idle` itself does not re-top-up (matches 'no reponer por efecto del propio barrido'). `_top_up_prewarmed` refuses below `host_memory_reserve_bytes` (269-278).
- `shutdown()` is idempotent in the lines read (flags/None checks, cleared maps). It has no deadline: each `handle.kill()` is awaited serially.
- Stage A.5 targets exactly these six creation sites (2 in pool.py, 4 in handle.py). Handle tasks die with the worker; the maintenance task is the only one with no natural end today.
- Handle tasks are created from whichever context called `start()`: a request (cold `acquire`) or the top-up task (itself a copy of a request context).
- `asyncio.get_event_loop()` is used at every site (pool.py:229, 235; handle.py:323) - relevant if the registry must bind a pool to the app's loop.
- [cross-lane: type=git_log, intent=confirm whether ccbd738fda touched task creation/context handling in pool.py or only _evict_idle/_last_used]
- Everything in the proposal's section C observability list (pools/tasks alive, workers by state, borrows, waits, cold starts, spare hits, close reasons, parent-side timings) is net-new.
- The existing ready log reports the WORKER-side `bootstrap_ms` (pool.py:343-346) - plausibly the '320 ms internal counter vs 2.07 s measured from the parent' gap the source describes; a parent-side spawn-to-ready timer does not exist.
- [cross-lane: type=wiki_query, intent=observability two metric planes (OTel with agent.name vs Prometheus) - which plane new REPL pool metrics should use]
- Line numbers are derived from hunk headers at this commit; `0df3794ff5` does not touch `pool.py`, so they should hold on origin/dev, but they were not re-read.
- This is the only `pool.py` change between tag 3.0.2 and origin/dev (FG-004). It matches the source's "local checkout: zero children but three tasks with managers alive" observation: processes go, tasks and references stay.
- `release()` stamps `_last_used` only when the session is still mapped; the source proposal's remark that "release() updates activity" refers to this line.
- The module docstring now says spares are killed "once the pool holds no session and has been unused for that long".
- [cross-lane: type=read, intent=confirm in pool.py that _evict_idle leaves the maintenance task running and what _ensure_started/shutdown do with it]
