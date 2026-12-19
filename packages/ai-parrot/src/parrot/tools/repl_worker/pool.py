"""Worker pool lifecycle: prewarm, TTL eviction, ceiling, crash restart (FEAT-380 Module 4).

``WorkerPool`` sits on top of ``WorkerHandle`` (TASK-1941) and owns
everything about *which* worker serves *which* session, and for how long:

- **Session mapping** (G7): one worker per ``session_id``.
- **Prewarm pool (v1, G4/AC10)**: ``WorkerConfig.prewarm_pool_size`` workers
  started in the background with pandas/numpy/matplotlib already imported,
  assigned on demand instead of paying the 1-3s import cost on a session's
  first call.
- **Concurrency ceiling** (AC12): ``max_workers`` if set, else
  ``max(4, cpu_count())`` capped at 16. At the ceiling, :meth:`acquire`
  raises :class:`WorkerPoolExhaustedError` immediately — no queueing.
- **Idle TTL** (AC12): a session's worker idle longer than
  ``idle_ttl_seconds`` is killed and unmapped; a later ``acquire`` for that
  session spawns fresh (the namespace is intentionally gone). Once the pool
  holds no session and has been unused for that long, its prewarmed spares
  are killed too; the next `acquire` tops them up again.
- **Crash restart**: a session whose worker died gets a fresh one on its
  next ``acquire`` — the *interrupted* call's namespace-loss error was
  already reported by ``WorkerHandle.execute()`` at the time of the crash;
  this class's job is to make the session usable again, not to resurface
  that error a second time.
- **Orphan reaping** (AC12): :meth:`shutdown` kills every worker (bound and
  prewarmed) — zero live workers survive a clean host shutdown on any
  platform. `PR_SET_PDEATHSIG` (Linux-only, applied worker-side in
  ``worker.py``) is the portable backstop for an UNCLEAN host death.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import contextvars
import functools
import logging
import os
import time
from pathlib import Path
from typing import Any, Literal, Optional

import psutil

from .handle import WorkerBootstrapError, WorkerHandle
from .protocol import WorkerConfig

logger = logging.getLogger(__name__)

#: Absolute cap on the effective ceiling, regardless of `cpu_count()`.
_CEILING_CAP = 16
#: Sliding window (seconds) over which session worker restarts are counted
#: before the pool calls it a restart loop (FEAT-500 G5/AC8).
_RESTART_WINDOW_S = 60.0
#: Restarts within `_RESTART_WINDOW_S` that trigger the restart-loop warning.
_RESTART_LOOP_THRESHOLD = 3
#: Floor on the effective ceiling when `max_workers` is left at its
#: auto-detect default (0).
_CEILING_FLOOR = 4

#: cgroup v2 unified-hierarchy memory files (FEAT-521 §7 Q3). Absent on
#: cgroup v1 hosts, containers without a memory controller, and non-Linux —
#: all treated as "no cgroup data", falling back to `psutil` alone.
_CGROUP_MEMORY_MAX = Path("/sys/fs/cgroup/memory.max")
_CGROUP_MEMORY_CURRENT = Path("/sys/fs/cgroup/memory.current")


def _cgroup_v2_available_bytes() -> Optional[int]:
    """Remaining cgroup v2 memory headroom, or `None` if unavailable.

    Returns:
        ``memory.max - memory.current`` in bytes (never negative), or
        ``None`` when the cgroup v2 files are absent, unreadable,
        malformed, or ``memory.max`` reads ``"max"`` (no limit set — the
        host-wide `psutil` figure is then authoritative on its own).
    """
    try:
        raw_max = _CGROUP_MEMORY_MAX.read_text(encoding="utf-8").strip()
        if raw_max == "max":
            return None
        limit = int(raw_max)
        current = int(_CGROUP_MEMORY_CURRENT.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return max(0, limit - current)


def _effective_host_available_bytes() -> int:
    """Effective host memory availability (spec §7 Q3: container-aware).

    Returns:
        ``psutil.virtual_memory().available``, capped by the cgroup v2
        remaining headroom when that data is readable and finite (the
        smaller of the two — a cgroup limit can be tighter than the host's
        own free memory, and vice versa).
    """
    available = psutil.virtual_memory().available
    cgroup_available = _cgroup_v2_available_bytes()
    if cgroup_available is not None:
        available = min(available, cgroup_available)
    return available


class WorkerPoolExhaustedError(RuntimeError):
    """Raised by :meth:`WorkerPool.acquire` when the worker ceiling is reached.

    Per spec (AC12): the pool never queues past the ceiling — it rejects
    immediately with a clear, catchable error naming the current limit.
    """


class WorkerPool:
    """Prewarmed pool + lifecycle (TTL eviction, ceiling, orphan reaping)."""

    def __init__(
        self,
        config: Optional[WorkerConfig] = None,
        output_dir: Optional[str] = None,
        repl_kwargs: Optional[dict[str, Any]] = None,
        executor: Optional[concurrent.futures.Executor] = None,
    ):
        """Initialize the pool (does not spawn anything until first use).

        Args:
            config: Resource-limit / lifecycle configuration shared by every
                worker this pool spawns. Defaults to ``WorkerConfig()``.
            output_dir: Shared output directory for plots/reports, passed to
                every spawned :class:`WorkerHandle`.
            repl_kwargs: Extra ``PythonREPLTool`` constructor kwargs mirrored
                on every worker's internal instance (e.g.
                ``return_plot_as_base64``, TASK-1943).
            executor: Dedicated executor passed through to every
                :class:`WorkerHandle` this pool spawns (code-review fix,
                AC1). When ``None`` (default), each spawned handle creates
                its own small self-owned executor instead — either way, no
                worker's blocking I/O ever touches the event loop's shared
                default executor. Pass ``PythonREPLTool._repl_executor``
                here to route an entire session's worker I/O through one
                specific dedicated pool.
        """
        self._config = config or WorkerConfig()
        self._output_dir = output_dir
        self._repl_kwargs = repl_kwargs or {}
        self._executor = executor
        self._ceiling = self._effective_ceiling(self._config)
        self._warn_if_executor_undersized()

        self._sessions: dict[str, WorkerHandle] = {}
        self._last_active: dict[str, float] = {}
        self._prewarmed: list[WorkerHandle] = []
        #: FEAT-1046: outstanding `acquire()` calls per session not yet released.
        self._borrows: dict[str, int] = {}
        #: Session -> generation to retire once its last borrow is released.
        self._retire_on_release: dict[str, str] = {}
        #: Marked generations already replaced in `_sessions` but still borrowed.
        self._superseded: dict[str, list[WorkerHandle]] = {}
        #: Retiring workers; each keeps its slot until its exit is confirmed.
        self._retiring: dict[WorkerHandle, asyncio.Task] = {}
        #: Monotonic time of the last `acquire()`/`release()` on any session;
        #: tells `_evict_idle()` when the spares serve nobody anymore.
        self._last_used: float = time.monotonic()

        self._lock = asyncio.Lock()
        #: Serializes `_top_up_prewarmed()` so at most one "spawn up to
        #: prewarm_pool_size" loop runs at a time (code-review fix): without
        #: this, concurrent invocations (one per `acquire()` call) could each
        #: observe "under ceiling" before any of them recorded its spawn,
        #: transiently overshooting `max_workers`.
        self._topup_lock = asyncio.Lock()
        #: Background tasks this pool has fired (currently just top-up
        #: sweeps) — tracked so `shutdown()` can cancel/await them instead
        #: of leaving them to finish (and possibly append a freshly-spawned,
        #: now-orphaned worker) after shutdown already cleared everything.
        self._background_tasks: set[asyncio.Task] = set()
        self._maintenance_task: Optional[asyncio.Task] = None
        self._started = False
        #: Monotonic timestamps of recent worker restarts per session
        #: (FEAT-500 G5): a session that keeps burning workers is logged as
        #: such instead of silently consuming spares on a 5 s grid. Pruned to
        #: `_RESTART_WINDOW_S` on every read/write.
        self._restarts: dict[str, list[float]] = {}
        #: FEAT-1046: set once by shutdown(); acquire() then rejects, and later shutdown() calls join the same task.
        self._closed = False
        self._shutdown_task: Optional[asyncio.Task] = None

    def _warn_if_executor_undersized(self) -> None:
        """Warn when the shared executor cannot serve every live worker.

        Each live worker can occupy one thread of the shared executor for the
        whole duration of a blocking pipe read — a request round-trip, or (as
        of FEAT-500) its readiness read, which lasts until the worker
        bootstraps. If the executor has fewer threads than the pool can have
        live workers, requests queue behind each other for no reason, and a
        saturated pool degrades in ways that look like worker slowness rather
        than thread starvation (code-review finding). Process teardown is
        deliberately NOT affected — `WorkerHandle._kill_process()` runs on its
        own dedicated executor precisely so the deadline kill can never queue
        behind these reads.

        Advisory only: nothing is clamped, since a caller may knowingly
        oversubscribe. Uses ``ThreadPoolExecutor``'s ``_max_workers`` (no
        public accessor exists) and stays silent for any executor that does
        not expose it.
        """
        threads = getattr(self._executor, "_max_workers", None)
        if not isinstance(threads, int):
            return  # no executor passed, or one that doesn't report its size
        needed = self._ceiling + self._config.prewarm_pool_size
        if threads >= needed:
            return
        logger.warning(
            "WorkerPool: the shared executor has %d thread(s) but this pool can hold "
            "up to %d live worker(s) (max_workers=%d + prewarm_pool_size=%d), each of "
            "which can occupy one thread for an entire blocking pipe read. Requests "
            "will queue once %d worker(s) are busy — consider "
            "PythonREPLTool(executor_max_workers=%d) or a smaller prewarm_pool_size.",
            threads,
            needed,
            self._ceiling,
            self._config.prewarm_pool_size,
            threads,
            needed,
        )

    @staticmethod
    def _effective_ceiling(config: WorkerConfig) -> int:
        """Resolve `max_workers` per spec: explicit value, else auto-detected."""
        if config.max_workers > 0:
            return config.max_workers
        return min(max(_CEILING_FLOOR, os.cpu_count() or _CEILING_FLOOR), _CEILING_CAP)

    async def _ensure_started(self) -> None:
        """Lazily kick off the maintenance loop and background prewarming.

        Deliberately non-blocking: prewarming runs as a background task so
        the FIRST caller into the pool is never made to wait for it. Later
        callers benefit once the background task has had time to finish.
        """
        if self._started or self._closed:
            return
        self._started = True
        loop = asyncio.get_event_loop()
        # FEAT-1046 (spec §2 A): pool background work must never capture the
        # caller's contextvars — a request-scoped ContextVar set by whichever
        # acquire() started the pool would otherwise live for the whole
        # maintenance-task lifetime and keep request objects (and their
        # weakrefs) alive.
        self._maintenance_task = loop.create_task(self._maintenance_loop(), context=contextvars.Context())
        self._track_background(self._top_up_prewarmed())

    def _track_background(self, coro) -> asyncio.Task:
        """Fire ``coro`` as a background task, tracked for `shutdown()`."""
        # FEAT-1046 (spec §2 A): run refills in an empty context for the same
        # reason as the maintenance task — never capture request ContextVars.
        task = asyncio.get_event_loop().create_task(coro, context=contextvars.Context())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def _occupied(self) -> int:
        """Worker slots in use: bound, spare, superseded and still-retiring processes."""
        superseded = sum(len(handles) for handles in self._superseded.values())
        return len(self._sessions) + len(self._prewarmed) + len(self._retiring) + superseded

    def _begin_retire(self, handle: WorkerHandle, deadline: float) -> asyncio.Task:
        """Start (or join) the tracked retirement of ``handle``.

        Synchronous on purpose: called right after detaching a handle, so its
        slot is never seen as free between the two.

        Args:
            handle: A worker already removed from the session/spare maps.
            deadline: Absolute ``time.monotonic()`` forced-kill deadline.

        Returns:
            The task running ``handle.retire()``.
        """
        task = self._retiring.get(handle)
        if task is None:
            task = asyncio.get_event_loop().create_task(handle.retire(deadline=deadline), context=contextvars.Context())
            self._retiring[handle] = task
            task.add_done_callback(functools.partial(self._retire_done, handle), context=contextvars.Context())
        return task

    def _retire_done(self, handle: WorkerHandle, task: asyncio.Task) -> None:
        """Free the slot of a retired worker, unless its process is still alive."""
        if not task.cancelled() and task.exception() is not None:
            logger.warning("WorkerPool: worker retirement failed: %s", task.exception())
        if not getattr(handle, "is_alive", False):
            self._retiring.pop(handle, None)

    def _drain_deadline(self) -> float:
        """Absolute deadline of a retirement starting now."""
        return time.monotonic() + self._config.drain_timeout_seconds

    async def _spawn_handle(self) -> WorkerHandle:
        handle = WorkerHandle(
            self._config, output_dir=self._output_dir, repl_kwargs=self._repl_kwargs, executor=self._executor
        )
        await handle.start()
        return handle

    async def _top_up_prewarmed(self) -> None:
        """Spawn prewarmed spares up to `prewarm_pool_size`, respecting the ceiling.

        Single-flight (guarded by `self._topup_lock`): if another top-up is
        already running, this call is a no-op — the running one will keep
        going until full anyway. Without this, concurrent invocations could
        each observe "under ceiling" before any of them recorded its own
        spawn, transiently overshooting `max_workers` (code-review fix).
        """
        if self._topup_lock.locked():
            return
        async with self._topup_lock:
            while True:
                async with self._lock:
                    if not self._started:
                        return  # shutdown() ran — stop topping up
                    total = self._occupied()
                    if len(self._prewarmed) >= self._config.prewarm_pool_size or total >= self._ceiling:
                        return
                    # FEAT-521 G5: never grow the prewarmed pool while the
                    # host is below its memory reserve — protecting the
                    # host takes priority over keeping spares topped up.
                    if self._config.host_memory_reserve_bytes > 0:
                        available = _effective_host_available_bytes()
                        if available < self._config.host_memory_reserve_bytes:
                            logger.debug(
                                "WorkerPool: skipping prewarm top-up — host available memory "
                                "%d bytes is below host_memory_reserve_bytes=%d",
                                available,
                                self._config.host_memory_reserve_bytes,
                            )
                            return
                handle = None
                try:
                    handle = await self._spawn_handle()
                    # FEAT-500 (G1/AC1): "prewarmed" now means READY. Awaited
                    # deliberately OUTSIDE `self._lock` — it can take up to
                    # `bootstrap_timeout_ms`, and holding the lock that long
                    # would stall every other session's `acquire()`.
                    ready = await handle.wait_ready()
                except asyncio.CancelledError:
                    # `shutdown()` cancels in-flight top-ups, and this handle
                    # has NOT been appended to `_prewarmed` yet — so the
                    # shutdown sweep (which only walks `_sessions` +
                    # `_prewarmed`) can never see it. Kill it here or the
                    # worker process and its readiness task outlive the pool
                    # (AC12). The window is real: `wait_ready()` above can be
                    # awaiting for up to `bootstrap_timeout_ms`.
                    if handle is not None:
                        with contextlib.suppress(Exception):
                            await handle.kill()
                    raise
                except WorkerBootstrapError:
                    logger.exception("WorkerPool: prewarmed worker failed to become ready")
                    # `_await_ready()` already killed it; idempotent, and it
                    # also reaps the pipes/executors.
                    await handle.kill()
                    return
                except Exception:
                    logger.exception("WorkerPool: failed to spawn a prewarmed worker")
                    return
                async with self._lock:
                    # FEAT-500 (code review): the ceiling must be re-checked
                    # HERE, not only before the spawn. The lock was released
                    # for `_spawn_handle()` + `wait_ready()` — a window this
                    # feature widened from a sub-second spawn to up to
                    # `bootstrap_timeout_ms` — and a concurrent `acquire()`
                    # can spawn its own fresh worker off the same stale count
                    # during it. Appending unconditionally then pushes the
                    # pool past `max_workers` (reproduced 3/3 with
                    # `max_workers=1, prewarm_pool_size=1`), breaking the
                    # "never queues past the ceiling" contract that
                    # `WorkerPoolExhaustedError` documents.
                    over_ceiling = self._occupied() >= self._ceiling
                    if not self._started or over_ceiling:
                        # Either shutdown() ran while we were spawning — this
                        # worker would otherwise be appended into a pool that
                        # already believes it holds zero live workers (an
                        # orphan `shutdown()` never sees) — or the spare
                        # became surplus to the ceiling while it booted.
                        # Either way, kill it instead of adopting it
                        # (code-review fix, AC12).
                        if over_ceiling and self._started:
                            logger.debug(
                                "WorkerPool: discarding a now-ready spare — the ceiling "
                                "(%d) was reached while it was bootstrapping",
                                self._ceiling,
                            )
                        stale_handle = handle
                        handle = None
                    else:
                        self._prewarmed.append(handle)
                if handle is None:
                    await stale_handle.kill()
                    return
                logger.debug(
                    "WorkerPool: prewarmed worker ready (pid=%s, bootstrap_ms=%d, pool size=%d)",
                    ready.pid,
                    ready.bootstrap_ms,
                    len(self._prewarmed),
                )

    async def _maintenance_loop(self) -> None:
        """Background TTL-eviction sweep. Cancelled deterministically by shutdown()."""
        interval = min(5.0, max(1.0, self._config.idle_ttl_seconds / 10))
        try:
            while True:
                await asyncio.sleep(interval)
                await self._evict_idle()
                # FEAT-521 G5: pressure eviction runs every sweep, after idle
                # TTL eviction — both only ever remove workers that are not
                # bound to a live session.
                await self._evict_under_pressure()
                self._log_aggregate_rss_if_pressured()
        except asyncio.CancelledError:
            raise

    async def _evict_idle(self) -> None:
        """Unmap and retire any session worker idle longer than `idle_ttl_seconds`.

        When that leaves the pool without sessions, and nobody used it within
        the same TTL, the prewarmed spares are retired as well. A pool usually
        belongs to one chat session, so they would otherwise stay resident
        until host shutdown.
        """
        now = time.monotonic()
        tasks: list[asyncio.Task] = []
        async with self._lock:
            deadline = self._drain_deadline()
            for session_id, last in list(self._last_active.items()):
                if now - last > self._config.idle_ttl_seconds:
                    handle = self._sessions.pop(session_id, None)
                    self._last_active.pop(session_id, None)
                    self._retire_on_release.pop(session_id, None)
                    # The session is gone; its restart history goes with it
                    # (FEAT-500) so a later session reusing the same id
                    # starts from a clean slate.
                    self._restarts.pop(session_id, None)
                    if handle is not None:
                        logger.info("WorkerPool: evicting idle session %r (TTL exceeded)", session_id)
                        tasks.append(self._begin_retire(handle, deadline))
            if not self._sessions and now - self._last_used > self._config.idle_ttl_seconds and self._prewarmed:
                logger.info("WorkerPool: evicting %d prewarmed spare(s) of an idle pool", len(self._prewarmed))
                tasks.extend(self._begin_retire(handle, deadline) for handle in self._prewarmed)
                self._prewarmed.clear()
        if tasks:
            # `wait` never cancels the retirements if this sweep is cancelled;
            # failures are logged by `_retire_done()`.
            await asyncio.wait(tasks)

    async def _evict_under_pressure(self) -> None:
        """Kill prewarmed spares — never bound sessions — while host memory is short.

        Spec G5: "the pool ... evicts idle spares first under pressure".
        Only ``self._prewarmed`` is ever touched here; a session's worker,
        however memory-hungry, is left alone by this sweep (its own
        per-worker hard RSS limit, if configured, is what protects the
        host from THAT worker specifically — see `WorkerHandle.observer`).
        """
        if self._config.host_memory_reserve_bytes <= 0:
            return
        available = _effective_host_available_bytes()
        if available >= self._config.host_memory_reserve_bytes:
            return
        async with self._lock:
            spares = list(self._prewarmed)
            self._prewarmed.clear()
        if not spares:
            return
        logger.info(
            "WorkerPool: host available memory %d bytes is below host_memory_reserve_bytes=%d — "
            "evicting %d prewarmed spare(s) (sessions are never evicted for memory pressure alone)",
            available,
            self._config.host_memory_reserve_bytes,
            len(spares),
        )
        for handle in spares:
            await handle.kill()

    def memory_summary(self) -> dict[str, int]:
        """Aggregate memory telemetry across every live worker (spec §2).

        Returns:
            ``{"workers": n, "rss_total": bytes, "host_available": bytes}``
            — ``rss_total`` sums each live worker's last observed RSS
            sample (0 for a worker whose observer has no sample yet, e.g.
            still booting, or is ``"unavailable"``); ``host_available`` is
            the same cgroup-aware figure the reserve checks use.
        """
        workers = list(self._sessions.values()) + list(self._prewarmed)
        rss_total = 0
        for handle in workers:
            if handle.observer is not None:
                last = handle.observer.last()
                if last is not None:
                    rss_total += last.rss
        return {
            "workers": len(workers),
            "rss_total": rss_total,
            "host_available": _effective_host_available_bytes(),
        }

    def _log_aggregate_rss_if_pressured(self) -> None:
        """INFO-log the pool's aggregate RSS when any live worker is over its soft limit.

        Spec §3 Module 5: "logs the aggregate RSS of all live workers at
        INFO every sweep when any soft limit is breached" — a no-op sweep
        (no log) when nothing is under soft pressure.
        """
        workers = list(self._sessions.values()) + list(self._prewarmed)
        if not any(h.observer is not None and h.observer.memory_pressure is not None for h in workers):
            return
        summary = self.memory_summary()
        logger.info(
            "WorkerPool: aggregate RSS %d bytes across %d worker(s) (host available %d bytes) "
            "— at least one worker is over its memory_soft_limit_bytes",
            summary["rss_total"],
            summary["workers"],
            summary["host_available"],
        )

    def _record_restart(self, session_id: str, dead: WorkerHandle) -> None:
        """Count one worker restart for ``session_id`` and warn on a loop.

        A session whose worker keeps dying used to burn one spare every few
        seconds in complete silence (FEAT-500 G5). Restarts are kept in a
        `_RESTART_WINDOW_S` sliding window; crossing
        `_RESTART_LOOP_THRESHOLD` logs one warning naming the session and the
        dead worker's exit code / stderr tail — and, when the observer
        recorded one, its memory cause (FEAT-521) — so the real cause is
        visible.

        Called under ``self._lock``.

        Args:
            session_id: The session whose worker just died.
            dead: The dead handle, read for its exit code and stderr tail.
        """
        now = time.monotonic()
        recent = [t for t in self._restarts.get(session_id, []) if now - t <= _RESTART_WINDOW_S]
        recent.append(now)
        self._restarts[session_id] = recent
        if len(recent) < _RESTART_LOOP_THRESHOLD:
            return
        exit_code, stderr_tail = dead.death_summary()
        memory_note = ""
        if dead.observer is not None and dead.observer.memory_verdict is not None:
            verdict = dead.observer.memory_verdict
            memory_note = f", memory cause: rss={verdict.rss} limit={verdict.limit}"
        logger.warning(
            "WorkerPool: session %r restarted %d times in the last %ds — possible "
            "restart loop (last worker exit code=%s, stderr tail=%r%s)",
            session_id,
            len(recent),
            int(_RESTART_WINDOW_S),
            exit_code,
            stderr_tail,
            memory_note,
        )

    def restart_count(self, session_id: str) -> int:
        """How many times ``session_id``'s worker restarted recently.

        Observability only — nothing in the pool branches on this value.

        Args:
            session_id: The session to report on.

        Returns:
            Restarts within the last `_RESTART_WINDOW_S` seconds (0 if the
            session is unknown or has never restarted).
        """
        now = time.monotonic()
        recent = [t for t in self._restarts.get(session_id, []) if now - t <= _RESTART_WINDOW_S]
        if recent:
            self._restarts[session_id] = recent
        else:
            self._restarts.pop(session_id, None)
        return len(recent)

    async def acquire(self, session_id: str) -> WorkerHandle:
        """Return the live worker for ``session_id``, binding/spawning one if needed.

        Args:
            session_id: Caller-provided session key. One worker per session
                (G7) — the namespace of one session is never reachable from
                another.

        Returns:
            A live :class:`WorkerHandle` bound to ``session_id``.

        Raises:
            RuntimeError: The pool has been shut down and admits no sessions.
            WorkerPoolExhaustedError: The concurrency ceiling is reached and
                ``session_id`` doesn't already have a live worker.
        """
        if self._closed:
            raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")
        await self._ensure_started()

        async with self._lock:
            # FEAT-1046: an acquire() that was waiting on the lock while
            # shutdown() cleared the maps must not spawn into a closed pool.
            if self._closed:
                raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")
            self._last_used = time.monotonic()
            existing = self._sessions.get(session_id)
            marked = self._retire_on_release.get(session_id)
            if existing is not None and marked is not None and marked == existing.generation:
                # FEAT-1046: a generation marked for retirement takes no new
                # borrower. Releases carry no generation, so while borrows are
                # outstanding it waits for the session's count to reach zero.
                self._retire_on_release.pop(session_id, None)
                self._sessions.pop(session_id, None)
                self._last_active.pop(session_id, None)
                if self._borrows.get(session_id, 0) > 0:
                    self._superseded.setdefault(session_id, []).append(existing)
                else:
                    self._begin_retire(existing, self._drain_deadline())
                existing = None
            if existing is not None:
                if existing.is_alive:
                    self._last_active[session_id] = time.monotonic()
                    self._borrows[session_id] = self._borrows.get(session_id, 0) + 1
                    return existing
                # Worker died since last use (crash/OOM/kill). The interrupted
                # call already got its namespace-loss error from
                # WorkerHandle.execute() at the time of death — our job here
                # is just to make the session usable again.
                logger.warning("WorkerPool: session %r worker is dead, restarting", session_id)
                self._record_restart(session_id, existing)
                self._sessions.pop(session_id, None)
                self._last_active.pop(session_id, None)

            # Ceiling check (code-review fix): only reject when there's
            # neither a prewarmed spare to consume NOR room to spawn a new
            # one. Consuming a prewarmed spare converts it into a session
            # slot — total worker count doesn't change — so it must never
            # be blocked by the ceiling check; only spawning an ADDITIONAL
            # worker can push past the ceiling. The old `total >= ceiling`
            # check (regardless of `self._prewarmed`) rejected sessions
            # even with spares sitting ready to be assigned — e.g.
            # `max_workers=2, prewarm_pool_size=2` rejected the very first
            # session ever acquired.
            if not self._prewarmed:
                if self._occupied() >= self._ceiling:
                    raise WorkerPoolExhaustedError(
                        f"WorkerPool ceiling reached ({self._ceiling} workers); raise "
                        "WorkerConfig.max_workers to allow more concurrent sessions."
                    )

            if self._prewarmed:
                # Consuming a spare never spawns anything, so the host
                # reserve check below does not apply here (spec G5).
                handle = self._prewarmed.pop(0)
                logger.debug("WorkerPool: session %r bound to a prewarmed worker", session_id)
            else:
                # FEAT-521 G5: refuse to SPAWN below the host memory
                # reserve — an existing prewarmed spare (branch above) or
                # live session is never blocked by this check.
                if self._config.host_memory_reserve_bytes > 0:
                    available = _effective_host_available_bytes()
                    if available < self._config.host_memory_reserve_bytes:
                        raise WorkerPoolExhaustedError(
                            f"WorkerPool: host available memory ({available} bytes) is below "
                            f"host_memory_reserve_bytes={self._config.host_memory_reserve_bytes}; "
                            "refusing to spawn a new worker. Free host memory, retry once "
                            "pressure clears, or raise WorkerConfig.host_memory_reserve_bytes."
                        )
                handle = await self._spawn_handle()
                logger.debug("WorkerPool: session %r spawned a fresh worker", session_id)

            self._sessions[session_id] = handle
            self._last_active[session_id] = time.monotonic()

        # Shutdown may have fenced admission while this spawn was in
        # flight; the cleanup task owns (and will reap) the handle now.
        if self._closed:
            raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")

        # Top up the prewarmed spares in the background — never block the
        # caller who just successfully acquired a worker. Never create a
        # refill task after shutdown has already joined tracked tasks.
        self._track_background(self._top_up_prewarmed())
        # Counted only for a handle actually returned; no await since it was bound.
        self._borrows[session_id] = self._borrows.get(session_id, 0) + 1
        return handle

    async def retire_session(self, session_id: str) -> Literal["retired", "scheduled", "no_worker"]:
        """Retire only the matching generation or defer until release. Propagate teardown errors.

        Args:
            session_id: The session whose worker is retired.

        Returns:
            ``"retired"`` for an idle worker (exit confirmed), ``"scheduled"``
            when it is borrowed (retired at the last release) and
            ``"no_worker"`` for an unknown session.
        """
        async with self._lock:
            handle = self._sessions.get(session_id)
            if handle is None:
                return "no_worker"
            if self._borrows.get(session_id, 0) > 0:
                self._retire_on_release[session_id] = handle.generation
                return "scheduled"
            self._sessions.pop(session_id, None)
            self._last_active.pop(session_id, None)
            self._retire_on_release.pop(session_id, None)
            self._restarts.pop(session_id, None)
            task = self._begin_retire(handle, self._drain_deadline())
        await asyncio.shield(task)
        return "retired"

    async def release(self, session_id: str) -> None:
        """Return one borrow and reset the TTL clock of ``session_id``'s worker.

        When this was the last borrow, a generation scheduled by
        :meth:`retire_session` is detached and retired. Retirement failures are
        logged, never raised: a release must not mask the operation's result.

        Args:
            session_id: The session releasing its worker back to idle.
        """
        # Decremented before the first await so a cancelled caller cannot leak it.
        borrows = self._borrows.get(session_id, 0) - 1
        if borrows > 0:
            self._borrows[session_id] = borrows
        else:
            self._borrows.pop(session_id, None)

        tasks: list[asyncio.Task] = []
        async with self._lock:
            if session_id in self._sessions:
                self._last_active[session_id] = self._last_used = time.monotonic()
            if self._borrows.get(session_id, 0) == 0:
                targets = self._superseded.pop(session_id, [])
                marked = self._retire_on_release.pop(session_id, None)
                current = self._sessions.get(session_id)
                # Identity check: never detach a replacement generation.
                if marked is not None and current is not None and current.generation == marked:
                    self._sessions.pop(session_id, None)
                    self._last_active.pop(session_id, None)
                    self._restarts.pop(session_id, None)
                    targets.append(current)
                deadline = self._drain_deadline()
                tasks = [self._begin_retire(handle, deadline) for handle in targets]
        if tasks:
            await asyncio.wait(tasks)

    async def shutdown(self) -> None:
        """Fence admission, retire healthy workers via EOF, escalate on deadline and join cleanup once.

        Leaves zero live workers behind, on any platform (AC12). The first
        call creates one retained cleanup task and every caller awaits it
        through :func:`asyncio.shield`, so a cancelled caller — or a second
        concurrent/repeated close — can never interrupt or duplicate the
        sweep. The `_started = False` guard against in-flight top-ups stays:
        a top-up cancelled mid-spawn observes it and kills its own worker
        rather than resurrecting it into an already-closed pool.
        """
        # Admission is fenced synchronously, before the first await, so no
        # new session can start once shutdown has been observed.
        self._closed = True
        self._started = False
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.get_event_loop().create_task(
                self._shutdown_once(), context=contextvars.Context()
            )
        await asyncio.shield(self._shutdown_task)

    async def _shutdown_once(self) -> None:
        """Stop maintenance and refills, then retire every worker within the drain budget.

        One monotonic ``drain_timeout_seconds`` budget covers the whole
        sweep. Reaping is concurrent; once the deadline passes an
        ``"overdue cleanup"`` WARNING is logged (even if the OS exit is
        still pending) and every reap is still awaited to confirmed exit.
        Failures are collected and the first one is raised only after every
        handle has been processed — bounded by AC6 (zero owned workers, no
        masked errors).
        """
        deadline = time.monotonic() + self._config.drain_timeout_seconds
        failures: list[Exception] = []

        if self._maintenance_task is not None:
            self._maintenance_task.cancel()
            try:
                await self._maintenance_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001 - cleanup failures are re-raised after the sweep
                failures.append(exc)
            self._maintenance_task = None

        tasks = list(self._background_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
                    failures.append(result)

        async with self._lock:
            handles = list(self._sessions.values()) + list(self._prewarmed)
            for superseded in self._superseded.values():
                handles.extend(superseded)
            self._sessions.clear()
            self._last_active.clear()
            self._prewarmed.clear()
            self._restarts.clear()
            self._superseded.clear()
            self._retire_on_release.clear()
            self._borrows.clear()
            for handle in handles:
                self._begin_retire(handle, deadline)
            # Includes retirements already in flight (eviction, `retire_session`).
            reap_tasks = list(self._retiring.values())

        if reap_tasks:
            _, pending = await asyncio.wait(reap_tasks, timeout=max(0.0, deadline - time.monotonic()))
            if pending or time.monotonic() >= deadline:
                logger.warning(
                    "WorkerPool: overdue cleanup — %d of %d worker(s) still exiting after the "
                    "%.3fs drain budget; waiting for confirmed exit",
                    len(pending),
                    len(reap_tasks),
                    self._config.drain_timeout_seconds,
                )
            if pending:
                # Never cancel a reap: an unconfirmed kill can leave a live
                # child behind. The warning above is advisory; the wait is not.
                await asyncio.wait(pending)
            for task in reap_tasks:
                if not task.cancelled() and task.exception() is not None:
                    failures.append(task.exception())

        if failures:
            raise failures[0]
