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
- **Admission** (FEAT-1046): every worker holds one pool slot and one
  process-wide slot from before its spawn until its exit is confirmed.
- **Idle TTL** (AC12): a session's worker idle longer than
  ``idle_ttl_seconds`` is killed and unmapped; a later ``acquire`` for that
  session spawns fresh (the namespace is intentionally gone). Once the pool
  holds no session and has been unused for that long, its prewarmed spares
  are killed too; the next `acquire` tops them up again. A borrowed worker
  (acquired, not yet released) is never evicted.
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
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

import psutil

from .handle import WorkerBootstrapError, WorkerHandle
from .protocol import WorkerConfig

if TYPE_CHECKING:
    from .registry import ReplWorkerBudget

logger = logging.getLogger(__name__)

#: Bounded close/retirement reasons exported as telemetry labels (spec §3 M4:
#: "bounded state/reason"). Anything outside this set is reported as "other".
_TELEMETRY_REASONS = frozenset(
    {
        "graceful",
        "terminated",
        "killed",
        "overdue",
        "idle_ttl",
        "spare_evicted",
        "pressure",
        "crash",
        "reset_failed",
        "access_changed",
        "invalidated",
        "shutdown",
        "retired",
        "other",
    }
)

#: Bounded child lifecycle states exported as telemetry labels.
_TELEMETRY_STATES = frozenset({"starting", "virgin", "assigned", "retiring"})
#: Metrics that go up and down; a monotonic counter would drop their decrements.
_TELEMETRY_GAUGES = frozenset({"children", "active_leases", "pools", "tasks"})


class _ReplPoolTelemetry:
    """Optional OpenTelemetry instruments with an in-memory aggregate fallback.

    Spec §3 M4: "Use optional OpenTelemetry instruments with structured
    aggregate logs when unavailable." Instruments are created lazily on first
    use through a guarded import; when OTel is absent the same aggregates are
    kept in memory and emitted as ONE structured INFO line per maintenance
    tick (only when a value changed) and on shutdown. Dimensions are bounded
    by construction: ``agent`` (registered logical agent, else
    ``"unregistered"``), ``scope`` (``"turn"`` | ``"agent"``), ``process``
    (pid) and a bounded ``state``/``reason`` — never user or session ids,
    pool tokens, code, paths or data. Every record path is wrapped so an
    exporter failure is logged at DEBUG and dropped: telemetry never raises
    into the pool.
    """

    def __init__(self) -> None:
        self._meter: Any = None
        self._instruments: dict[str, Any] = {}
        self._aggregates: dict[tuple[str, ...], float] = {}
        self._otel_checked = False
        self._otel_available = False
        self._last_logged: Optional[dict[tuple[str, ...], float]] = None

    def _ensure_meter(self) -> None:
        """Resolve the meter once; an ImportError disables OTel for the process."""
        if self._otel_checked:
            return
        self._otel_checked = True
        try:
            from opentelemetry import metrics  # noqa: PLC0415
        except ImportError:
            self._otel_available = False
            return
        self._meter = metrics.get_meter_provider().get_meter("parrot.repl_worker")
        self._otel_available = True

    @staticmethod
    def _bound(reason: Optional[str], state: Optional[str]) -> tuple[Optional[str], Optional[str]]:
        """Map any reason/state outside the bounded sets to ``"other"``."""
        if reason is not None and reason not in _TELEMETRY_REASONS:
            reason = "other"
        if state is not None and state not in _TELEMETRY_STATES:
            state = "other"
        return reason, state

    def _labels(self, agent: str, scope: str, reason: Optional[str], state: Optional[str]) -> dict[str, str]:
        labels = {"agent": agent, "scope": scope, "process": str(os.getpid())}
        if reason is not None:
            labels["reason"] = reason
        if state is not None:
            labels["state"] = state
        return labels

    def count(
        self,
        name: str,
        agent: str,
        scope: str,
        reason: Optional[str] = None,
        value: float = 1,
        state: Optional[str] = None,
    ) -> None:
        """Add ``value`` to a counter, or to an up-down counter for the gauge metrics.

        The in-memory aggregate is always updated — it backs the structured
        fallback log and is bounded by the spec's fixed dimension sets.
        """
        reason, state = self._bound(reason, state)
        key = (name, agent, scope, reason or "", state or "")
        self._aggregates[key] = self._aggregates.get(key, 0.0) + value
        self._ensure_meter()
        if not self._otel_available:
            return
        try:
            instrument = self._instruments.get(name)
            if instrument is None:
                if name in _TELEMETRY_GAUGES:
                    instrument = self._meter.create_up_down_counter(
                        f"parrot.repl_worker.{name}", description=f"REPL worker pool {name} gauge delta."
                    )
                else:
                    instrument = self._meter.create_counter(
                        f"parrot.repl_worker.{name}", description=f"REPL worker pool {name} count."
                    )
                self._instruments[name] = instrument
            instrument.add(value, self._labels(agent, scope, reason, state))
        except Exception:  # noqa: BLE001 - telemetry never raises into the pool
            logger.debug("WorkerPool telemetry: failed to record counter %s", name, exc_info=True)

    def observe(
        self,
        name: str,
        seconds: float,
        agent: str,
        scope: str,
        reason: Optional[str] = None,
    ) -> None:
        """Record a parent-side monotonic duration in a histogram (unit ``s``)."""
        reason, _ = self._bound(reason, None)
        key = (name, agent, scope, reason or "", "")
        self._aggregates[key] = self._aggregates.get(key, 0.0) + seconds
        self._ensure_meter()
        if not self._otel_available:
            return
        try:
            instrument = self._instruments.get(name)
            if instrument is None:
                instrument = self._meter.create_histogram(
                    f"parrot.repl_worker.{name}", unit="s", description=f"REPL worker pool {name} duration."
                )
                self._instruments[name] = instrument
            instrument.record(seconds, self._labels(agent, scope, reason, None))
        except Exception:  # noqa: BLE001 - telemetry never raises into the pool
            logger.debug("WorkerPool telemetry: failed to record histogram %s", name, exc_info=True)

    def log_aggregates(self, *, force: bool = False) -> None:
        """Emit ONE structured INFO line with the aggregates when OTel is unavailable.

        Emitted only when a value changed since the last emission (per
        maintenance tick), or unconditionally with ``force=True`` (shutdown).
        The line carries only bounded key=value pairs — no ids, no paths.
        """
        self._ensure_meter()
        if self._otel_available:
            return
        snapshot = dict(self._aggregates)
        if not force and snapshot == self._last_logged:
            return
        self._last_logged = snapshot
        if not snapshot:
            return
        pairs = " ".join(
            f"{name}{{agent={agent},scope={scope},reason={reason},state={state}}}={value:g}"
            for (name, agent, scope, reason, state), value in sorted(snapshot.items())
        )
        logger.info("repl_pool_telemetry %s", pairs)


#: One private telemetry instance per process, shared by every pool and the
#: registry, so instruments and the ``process`` label stay process-wide.
_telemetry = _ReplPoolTelemetry()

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


#: Pools holding process slots; kept so a pool whose loop closed cannot hold them forever.
_slot_owners: set["WorkerPool"] = set()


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


def _process_budget() -> "ReplWorkerBudget":
    """Return the process-wide budget (lazy: registry.py imports this module)."""
    from .registry import _PROCESS_BUDGET  # noqa: PLC0415

    return _PROCESS_BUDGET


class WorkerPool:
    """Prewarmed pool + lifecycle (TTL eviction, ceiling, orphan reaping)."""

    def __init__(
        self,
        config: Optional[WorkerConfig] = None,
        output_dir: Optional[str] = None,
        repl_kwargs: Optional[dict[str, Any]] = None,
        executor: Optional[concurrent.futures.Executor] = None,
        *,
        clock: Callable[[], float] = time.monotonic,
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
            clock: Monotonic clock driving idle TTL and the restart window.
                Retirement deadlines always use ``time.monotonic()``, which is
                what :class:`WorkerHandle` compares them against.
        """
        from parrot import conf  # noqa: PLC0415
        from .registry import ReplWorkerBudget  # noqa: PLC0415 - import cycle

        self._clock = clock
        self._config = config or WorkerConfig()
        self._output_dir = output_dir
        self._repl_kwargs = repl_kwargs or {}
        self._executor = executor
        self._ceiling = self._effective_ceiling(self._config)
        #: This pool's own cap, and the process-wide one that no agent override changes.
        self._local_budget = ReplWorkerBudget()
        self._process_limit = self._effective_ceiling(WorkerConfig(max_workers=conf.PYTHON_REPL_MAX_WORKERS))
        #: Workers holding a slot, with the reservation each one was charged to.
        self._slots: dict[WorkerHandle, _Reservation] = {}
        #: Reservations taken by a spawn still in flight; each leaves the set when its worker is bound in
        #: ``self._slots`` or when it is returned (failure path or closed-loop reclaim).
        self._pending_slots: set[_Reservation] = set()
        #: Demand spawns in flight per session, resolved when the attempt ends.
        self._spawning: dict[str, asyncio.Future] = {}
        #: Refill state: spawn not yet returned, the session claiming it, and the booting spare.
        self._refill_pending = False
        self._refill_claim: Optional[tuple[str, asyncio.Future]] = None
        self._booting: Optional[WorkerHandle] = None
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
        self._last_used: float = self._clock()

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
        #: Loop the pool runs on; once it is closed its workers can only be reclaimed from outside.
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        #: FEAT-1046 M4 telemetry dimensions (private; the registry sets them
        #: on the pools it owns at register()). Never a user or session id.
        self._telemetry_agent = "unregistered"
        self._telemetry_scope = "turn"
        #: Workers that have completed their first release (first-execution timing).
        self._first_release_done: set[WorkerHandle] = set()
        #: Last gauge values reported, and when each in-flight close began.
        self._children_reported: dict[str, int] = {}
        self._tasks_reported = 0
        self._counted_live = False
        self._close_started: dict[WorkerHandle, float] = {}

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
        self._counted_live = True
        _telemetry.count("pools", self._telemetry_agent, self._telemetry_scope)
        loop = self._loop = asyncio.get_running_loop()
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

    def _reserve(self) -> _Reservation:
        """Take one pool slot and one process slot, or neither.

        Returns:
            The pending reservation, to be passed to :meth:`_unreserve` or bound in ``self._slots``.

        Raises:
            WorkerPoolExhaustedError: Either cap is reached.
        """
        try:
            self._local_budget.reserve(self._ceiling)
        except WorkerPoolExhaustedError:
            raise WorkerPoolExhaustedError(
                f"WorkerPool ceiling reached ({self._ceiling} workers); raise "
                "WorkerConfig.max_workers to allow more concurrent sessions."
            ) from None
        budget = _process_budget()
        try:
            if budget.in_use >= self._process_limit:
                _reclaim_closed_loops()
            budget.reserve(self._process_limit)
        except WorkerPoolExhaustedError:
            self._local_budget.release()
            raise WorkerPoolExhaustedError(
                f"Process-wide REPL worker limit reached ({self._process_limit} workers); raise "
                "PYTHON_REPL_MAX_WORKERS to allow more concurrent sessions."
            ) from None
        _slot_owners.add(self)
        reservation = _Reservation(budget, asyncio.get_running_loop())
        self._pending_slots.add(reservation)
        return reservation

    def _unreserve(self, budget: _Reservation) -> None:
        """Return one pool slot and the matching process slot (at most once per reservation)."""
        if budget.released:
            return
        budget.released = True
        self._pending_slots.discard(budget)
        budget.process_budget.release()
        self._local_budget.release()
        if self._local_budget.in_use == 0:
            _slot_owners.discard(self)

    def _release_slot(self, handle: WorkerHandle) -> None:
        """Return the slot of a worker whose exit is confirmed (at most once)."""
        self._first_release_done.discard(handle)
        budget = self._slots.pop(handle, None)
        if budget is not None:
            self._unreserve(budget)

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
            self._close_started.setdefault(handle, time.monotonic())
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
            self._release_slot(handle)
            # M4: record the close and the retirement outcome/elapsed once the
            # exit is confirmed (TASK-6583's handle._retirement_outcome /
            # _retirement_elapsed; a bare kill() records neither).
            outcome = getattr(handle, "_retirement_outcome", None)
            reason = getattr(handle, "_close_reason", None) or outcome or "killed"
            _telemetry.count("closes", self._telemetry_agent, self._telemetry_scope, reason=reason)
            started = self._close_started.pop(handle, None)
            if started is not None:
                elapsed_close = time.monotonic() - started
                _telemetry.observe("close", elapsed_close, self._telemetry_agent, self._telemetry_scope, reason=reason)
            if outcome == "overdue":
                logger.error("WorkerPool: overdue cleanup of a retired worker")
                _telemetry.count("overdue_cleanups", self._telemetry_agent, self._telemetry_scope, reason="overdue")
            elapsed = getattr(handle, "_retirement_elapsed", None)
            if outcome is not None and elapsed is not None:
                _telemetry.observe("retirement", elapsed, self._telemetry_agent, self._telemetry_scope, reason=outcome)

    def _begin_kill(self, handle: WorkerHandle) -> asyncio.Task:
        """Like :meth:`_begin_retire`, but for an immediate forced kill."""
        task = self._retiring.get(handle)
        if task is None:
            self._close_started.setdefault(handle, time.monotonic())
            task = asyncio.get_event_loop().create_task(handle.kill(), context=contextvars.Context())
            self._retiring[handle] = task
            task.add_done_callback(functools.partial(self._retire_done, handle), context=contextvars.Context())
        return task

    def _mark_close(self, session_id: str, reason: str) -> None:
        """Record why ``session_id``'s worker is about to close (the first reason wins)."""
        handle = self._sessions.get(session_id)
        if handle is not None and getattr(handle, "_close_reason", None) is None:
            handle._close_reason = reason

    def _detach(self, session_id: str) -> Optional[WorkerHandle]:
        """Forget everything recorded for ``session_id`` and return its worker. Called under ``self._lock``."""
        self._last_active.pop(session_id, None)
        self._retire_on_release.pop(session_id, None)
        self._restarts.pop(session_id, None)
        return self._sessions.pop(session_id, None)

    def _drain_deadline(self) -> float:
        """Absolute deadline of a retirement starting now."""
        return time.monotonic() + self._config.drain_timeout_seconds

    def _new_handle(self) -> WorkerHandle:
        """Build the (not yet started) handle of one pool worker."""
        return WorkerHandle(
            self._config, output_dir=self._output_dir, repl_kwargs=self._repl_kwargs, executor=self._executor
        )

    def _discard_handle(self, handle: WorkerHandle) -> None:
        """Release what :meth:`_new_handle` set up for a handle that never started."""

    async def _spawn_handle(self) -> WorkerHandle:
        handle = self._new_handle()
        started = time.monotonic()
        try:
            await handle.start()
        except BaseException:
            _telemetry.count("errors", self._telemetry_agent, self._telemetry_scope, reason="other")
            # A cancelled start() can leave a late child behind; kill() joins
            # and reaps it, so the caller's slot is returned only after that.
            with contextlib.suppress(Exception):
                await asyncio.shield(handle.kill())
            self._discard_handle(handle)
            raise
        _telemetry.observe("readiness", time.monotonic() - started, self._telemetry_agent, self._telemetry_scope)
        return handle

    async def _top_up_prewarmed(self) -> None:
        """Spawn prewarmed spares up to `prewarm_pool_size`, respecting both caps.

        Single-flight (guarded by `self._topup_lock`): if another top-up is
        already running, this call is a no-op — the running one will keep
        going until full anyway. Each spare reserves its slots before it is
        spawned, so a demand admitted meanwhile can never overshoot a cap.
        """
        if self._topup_lock.locked():
            return
        async with self._topup_lock:
            started = time.monotonic()
            refilled = False
            try:
                while True:
                    async with self._lock:
                        if not self._started:
                            return  # shutdown() ran — stop topping up
                        if len(self._prewarmed) >= self._config.prewarm_pool_size:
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
                        try:
                            budget = self._reserve()
                        except WorkerPoolExhaustedError:
                            return
                        self._refill_pending = True
                    if not await self._refill_one(budget):
                        return
                    refilled = True
            finally:
                if refilled:
                    _telemetry.observe(
                        "refill", time.monotonic() - started, self._telemetry_agent, self._telemetry_scope
                    )

    async def _refill_one(self, budget: _Reservation) -> bool:
        """Spawn one worker on an already reserved slot.

        The worker becomes a spare once READY, unless demand claimed it first:
        before the spawn returned (bound here) or while booting (bound by
        :meth:`acquire`). A worker nobody adopts is killed.

        Args:
            budget: The reservation taken by :meth:`_reserve`; pending until bound in ``self._slots``.

        Returns:
            ``False`` when the top-up loop must stop.
        """
        handle: Optional[WorkerHandle] = None
        claim: Optional[tuple[str, asyncio.Future]] = None
        bound = False
        try:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            self._pending_slots.discard(budget)
            self._refill_pending = False
            claim = self._refill_claim
            if claim is not None:
                async with self._lock:
                    if not self._started:
                        return False
                    self._sessions[claim[0]] = handle
                    self._last_active[claim[0]] = self._clock()
                    bound = True
                return True
            self._booting = handle
            # FEAT-500 (G1/AC1): "prewarmed" means READY. Awaited outside
            # `self._lock` — it can take up to `bootstrap_timeout_ms`.
            ready = await handle.wait_ready()
            async with self._lock:
                if self._booting is not handle:
                    return True  # claimed by a demand while booting
                if not self._started:
                    return False
                self._booting = None
                self._prewarmed.append(handle)
            logger.debug(
                "WorkerPool: prewarmed worker ready (pid=%s, bootstrap_ms=%d, pool size=%d)",
                ready.pid,
                ready.bootstrap_ms,
                len(self._prewarmed),
            )
            return True
        except WorkerBootstrapError:
            logger.exception("WorkerPool: prewarmed worker failed to become ready")
            return False
        except Exception:
            logger.exception("WorkerPool: failed to spawn a prewarmed worker")
            return False
        finally:
            self._refill_pending = False
            pending, self._refill_claim = self._refill_claim, None
            if pending is not None:
                self._spawning.pop(pending[0], None)
                if not pending[1].done():
                    pending[1].set_result(None)
            if handle is None:
                self._unreserve(budget)
            elif self._booting is handle or (claim is not None and not bound):
                # Never adopted (failure, cancellation or shutdown): no sweep
                # can see this worker, so it is killed here (AC12).
                self._booting = None
                await asyncio.wait({self._begin_kill(handle)})

    async def _maintenance_loop(self) -> None:
        """Background TTL-eviction sweep. Cancelled deterministically by shutdown()."""
        interval = min(5.0, max(1.0, self._config.idle_ttl_seconds / 10))
        try:
            while True:
                await asyncio.sleep(interval)
                await self._evict_idle()
                # FEAT-521 G5: pressure eviction runs every sweep, after idle
                # TTL eviction — neither ever touches a borrowed worker.
                await self._evict_under_pressure()
                self._log_aggregate_rss_if_pressured()
                self._report_children_by_state()
                # M4: without OTel, one structured INFO line per tick when a
                # value changed (a no-op when OTel exports instead).
                _telemetry.log_aggregates()
        except asyncio.CancelledError:
            raise

    def _report_children_by_state(self) -> None:
        """Reconcile the children-by-state gauges with the current maps (M4).

        Gauges are exported as up-down deltas against the last reported
        snapshot, so a pool that shuts down between ticks never leaves a
        stale non-zero gauge behind.
        """
        current = {
            "starting": len(self._spawning) + (1 if self._booting is not None else 0),
            "virgin": len(self._prewarmed),
            "assigned": len(self._sessions),
            "retiring": len(self._retiring),
        }
        for state, count in current.items():
            delta = count - self._children_reported.get(state, 0)
            if delta:
                _telemetry.count("children", self._telemetry_agent, self._telemetry_scope, value=delta, state=state)
        self._children_reported = current
        owned = [self._maintenance_task, *self._background_tasks]
        owned += [getattr(h, "_stdio_task", None) for h in (*self._sessions.values(), *self._prewarmed)]
        live = sum(1 for task in owned if isinstance(task, asyncio.Task) and not task.done())
        if live != self._tasks_reported:
            delta = live - self._tasks_reported
            _telemetry.count("tasks", self._telemetry_agent, self._telemetry_scope, value=delta)
            self._tasks_reported = live

    async def _evict_idle(self) -> None:
        """Unmap and retire any session worker idle longer than `idle_ttl_seconds`.

        When that leaves the pool without sessions, and nobody used it within
        the same TTL, the prewarmed spares are retired as well. A pool usually
        belongs to one chat session, so they would otherwise stay resident
        until host shutdown.
        """
        now = self._clock()
        tasks: list[asyncio.Task] = []
        async with self._lock:
            deadline = self._drain_deadline()
            for session_id, last in list(self._last_active.items()):
                if now - last > self._config.idle_ttl_seconds and not self._borrows.get(session_id):
                    # The session is gone; its restart history goes with it
                    # (FEAT-500) so a later session reusing the same id
                    # starts from a clean slate.
                    handle = self._detach(session_id)
                    if handle is not None:
                        logger.info("WorkerPool: evicting an idle session (TTL exceeded)")
                        handle._close_reason = "idle_ttl"
                        tasks.append(self._begin_retire(handle, deadline))
            if not self._sessions and now - self._last_used > self._config.idle_ttl_seconds and self._prewarmed:
                logger.info("WorkerPool: evicting %d prewarmed spare(s) of an idle pool", len(self._prewarmed))
                for handle in self._prewarmed:
                    handle._close_reason = "spare_evicted"
                    tasks.append(self._begin_retire(handle, deadline))
                self._prewarmed.clear()
        if tasks:
            # `wait` never cancels the retirements if this sweep is cancelled;
            # failures are logged by `_retire_done()`.
            await asyncio.wait(tasks)

    async def _evict_under_pressure(self) -> None:
        """Free memory while the host is short: spares first, then idle sessions.

        Spec G5 / FEAT-1046: every prewarmed spare is killed; if the host is
        still below its reserve, idle sessions are retired one at a time,
        least recently used first. A borrowed worker is never touched (its
        own per-worker hard RSS limit, if configured, is what protects the
        host from THAT worker — see `WorkerHandle.observer`).
        """
        reserve = self._config.host_memory_reserve_bytes
        if reserve <= 0:
            return
        available = _effective_host_available_bytes()
        if available >= reserve:
            return
        async with self._lock:
            for handle in self._prewarmed:
                handle._close_reason = "pressure"
            tasks = [self._begin_kill(handle) for handle in self._prewarmed]
            self._prewarmed.clear()
        if tasks:
            logger.info(
                "WorkerPool: host available memory %d bytes is below host_memory_reserve_bytes=%d — "
                "evicting %d prewarmed spare(s)",
                available,
                reserve,
                len(tasks),
            )
            await asyncio.wait(tasks)
        while _effective_host_available_bytes() < reserve:
            async with self._lock:
                idle = [session_id for session_id in self._sessions if not self._borrows.get(session_id)]
                if not idle:
                    return
                session_id = min(idle, key=lambda key: self._last_active.get(key, 0.0))
                handle = self._detach(session_id)
                logger.info("WorkerPool: evicting an idle session (host memory pressure)")
                handle._close_reason = "pressure"
                task = self._begin_retire(handle, self._drain_deadline())
            await asyncio.wait({task})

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
        dead worker's exit code — and, when the observer
        recorded one, its memory cause (FEAT-521) — so the real cause is
        visible.

        Called under ``self._lock``.

        Args:
            session_id: The session whose worker just died.
            dead: The dead handle, read for its exit code and stderr tail.
        """
        now = self._clock()
        recent = [t for t in self._restarts.get(session_id, []) if now - t <= _RESTART_WINDOW_S]
        recent.append(now)
        self._restarts[session_id] = recent
        if len(recent) < _RESTART_LOOP_THRESHOLD:
            return
        exit_code, _stderr_tail = dead.death_summary()  # worker output may carry code or data
        memory_note = ""
        if dead.observer is not None and dead.observer.memory_verdict is not None:
            verdict = dead.observer.memory_verdict
            memory_note = f", memory cause: rss={verdict.rss} limit={verdict.limit}"
        logger.warning(
            "WorkerPool: a session restarted %d times in the last %ds — possible "
            "restart loop (last worker exit code=%s%s)",
            len(recent),
            int(_RESTART_WINDOW_S),
            exit_code,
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
        now = self._clock()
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
        # A pool can outlive the loop it started on; never reclaim one that moved to a live loop.
        self._loop = asyncio.get_running_loop()

        while True:
            async with self._lock:
                # FEAT-1046: an acquire() that was waiting on the lock while
                # shutdown() cleared the maps must not spawn into a closed pool.
                if self._closed:
                    raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")
                pending = self._spawning.get(session_id)
                if pending is None:
                    self._last_used = self._clock()
                    handle = self._bind_available(session_id)
                    if handle is not None:
                        return handle
                    try:
                        budget = self._reserve()
                    except WorkerPoolExhaustedError:
                        # No capacity left, but an unclaimed refill already
                        # holds a slot: demand takes it over instead.
                        if self._booting is not None:
                            handle, self._booting = self._booting, None
                            return self._bind(session_id, handle)
                        if not self._refill_pending or self._refill_claim is not None:
                            _telemetry.count("capacity_refusals", self._telemetry_agent, self._telemetry_scope)
                            raise
                        pending = asyncio.get_event_loop().create_future()
                        self._spawning[session_id] = pending
                        self._refill_claim = (session_id, pending)
                    else:
                        # FEAT-521 G5: refuse to SPAWN below the host memory
                        # reserve — an existing spare or live session is never
                        # blocked by this check.
                        if self._config.host_memory_reserve_bytes > 0:
                            available = _effective_host_available_bytes()
                            if available < self._config.host_memory_reserve_bytes:
                                self._unreserve(budget)
                                _telemetry.count("capacity_refusals", self._telemetry_agent, self._telemetry_scope)
                                raise WorkerPoolExhaustedError(
                                    f"WorkerPool: host available memory ({available} bytes) is below "
                                    f"host_memory_reserve_bytes={self._config.host_memory_reserve_bytes}; "
                                    "refusing to spawn a new worker. Free host memory, retry once "
                                    "pressure clears, or raise WorkerConfig.host_memory_reserve_bytes."
                                )
                        owned = asyncio.get_event_loop().create_future()
                        self._spawning[session_id] = owned
                        break
            # Another caller is producing this session's worker; wait, then re-read.
            await asyncio.wait({pending})

        return await self._spawn_for(session_id, budget, owned)

    def _bind(self, session_id: str, handle: WorkerHandle) -> WorkerHandle:
        """Map ``handle`` to ``session_id``, count the borrow and refill. Called under ``self._lock``."""
        self._sessions[session_id] = handle
        self._last_active[session_id] = self._clock()
        self._borrows[session_id] = self._borrows.get(session_id, 0) + 1
        # Never create a refill task after shutdown has fenced admission.
        if not self._closed:
            self._track_background(self._top_up_prewarmed())
        return handle

    def _bind_available(self, session_id: str) -> Optional[WorkerHandle]:
        """Borrow the session's live worker or a ready spare. Called under ``self._lock``.

        Args:
            session_id: The session asking for a worker.

        Returns:
            The borrowed handle, or ``None`` when a worker must be spawned.
        """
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
                self._last_active[session_id] = self._clock()
                self._borrows[session_id] = self._borrows.get(session_id, 0) + 1
                _telemetry.count("reuse", self._telemetry_agent, self._telemetry_scope)
                return existing
            # Worker died since last use (crash/OOM/kill). The interrupted
            # call already got its namespace-loss error from
            # WorkerHandle.execute() at the time of death — our job here
            # is just to make the session usable again.
            logger.warning("WorkerPool: a session worker is dead, restarting")
            _telemetry.count("restarts", self._telemetry_agent, self._telemetry_scope)
            self._record_restart(session_id, existing)
            self._sessions.pop(session_id, None)
            self._last_active.pop(session_id, None)
            _telemetry.count("closes", self._telemetry_agent, self._telemetry_scope, reason="crash")
            self._release_slot(existing)
        if self._prewarmed:
            # Consuming a spare spawns nothing: its slot moves with it.
            logger.debug("WorkerPool: session bound to a prewarmed worker")
            _telemetry.count("spare_hits", self._telemetry_agent, self._telemetry_scope)
            return self._bind(session_id, self._prewarmed.pop(0))
        return None

    async def _spawn_for(self, session_id: str, budget: _Reservation, done: asyncio.Future) -> WorkerHandle:
        """Spawn a fresh worker for ``session_id`` on an already reserved slot, outside ``self._lock``.

        Args:
            session_id: The session being served.
            budget: The reservation taken by :meth:`_reserve`; pending until bound in ``self._slots``.
            done: Future registered in ``self._spawning``; resolved on every exit path.

        Returns:
            The bound, borrowed handle.

        Raises:
            RuntimeError: The pool was shut down while the worker was spawning.
        """
        handle: Optional[WorkerHandle] = None
        adopted = False
        try:
            handle = await self._spawn_handle()
            self._slots[handle] = budget
            self._pending_slots.discard(budget)
            async with self._lock:
                if self._closed:
                    raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")
                logger.debug("WorkerPool: session spawned a fresh worker")
                _telemetry.count("cold_starts", self._telemetry_agent, self._telemetry_scope)
                self._bind(session_id, handle)
                adopted = True
            return handle
        finally:
            try:
                if handle is None:
                    self._unreserve(budget)
                elif not adopted:
                    await asyncio.wait({self._begin_kill(handle)})
            finally:
                self._spawning.pop(session_id, None)
                done.set_result(None)

    async def retire_session(self, session_id: str) -> Literal["retired", "scheduled", "no_worker"]:
        """Retire only the matching generation or defer until release. Propagate teardown errors.

        Args:
            session_id: The session whose worker is retired.

        Returns:
            ``"retired"`` for an idle worker (exit confirmed), ``"scheduled"``
            when it is borrowed (retired at the last release) and
            ``"no_worker"`` for an unknown session.
        """
        while (pending := self._spawning.get(session_id)) is not None:
            await asyncio.wait({pending})
        async with self._lock:
            handle = self._sessions.get(session_id)
            if handle is None:
                return "no_worker"
            if self._borrows.get(session_id, 0) > 0:
                self._retire_on_release[session_id] = handle.generation
                return "scheduled"
            self._detach(session_id)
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
            if self._borrows.get(session_id, 0) == 0:
                # Idle time starts at the final return only.
                if session_id in self._sessions:
                    # M4: first-execution timing — acquire of a fresh worker to
                    # its first release (parent-side monotonic), measured
                    # before the idle stamp below overwrites the acquire time.
                    current_handle = self._sessions[session_id]
                    if current_handle not in self._first_release_done:
                        self._first_release_done.add(current_handle)
                        _telemetry.observe(
                            "first_execution",
                            self._clock() - self._last_active.get(session_id, self._clock()),
                            self._telemetry_agent,
                            self._telemetry_scope,
                        )
                    self._last_active[session_id] = self._last_used = self._clock()
                targets = self._superseded.pop(session_id, [])
                marked = self._retire_on_release.pop(session_id, None)
                current = self._sessions.get(session_id)
                # Identity check: never detach a replacement generation.
                if marked is not None and current is not None and current.generation == marked:
                    self._detach(session_id)
                    targets.append(current)
                deadline = self._drain_deadline()
                tasks = [self._begin_retire(handle, deadline) for handle in targets]
        if tasks:
            await asyncio.wait(tasks)

    async def shutdown(self, *, deadline: Optional[float] = None) -> None:
        """Fence admission, retire healthy workers via EOF, escalate on deadline and join cleanup once.

        Leaves zero live workers behind, on any platform (AC12). The first
        call creates one retained cleanup task and every caller awaits it
        through :func:`asyncio.shield`, so a cancelled caller — or a second
        concurrent/repeated close — can never interrupt or duplicate the
        sweep. The `_started = False` guard against in-flight top-ups stays:
        a top-up cancelled mid-spawn observes it and kills its own worker
        rather than resurrecting it into an already-closed pool.

        Args:
            deadline: Absolute ``time.monotonic()`` drain deadline already
                running for the caller; defaults to a full budget from now.
                Only the first call's deadline applies.
        """
        # Admission is fenced synchronously, before the first await, so no
        # new session can start once shutdown has been observed.
        self._closed = True
        self._started = False
        if self._shutdown_task is not None and _on_closed_loop(self._shutdown_task):
            # FEAT-1060: a sweep begun on the pool's closed former loop can never finish; run a fresh one here.
            self._shutdown_task = None
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.get_event_loop().create_task(
                self._shutdown_once(deadline), context=contextvars.Context()
            )
        await asyncio.shield(self._shutdown_task)

    async def _shutdown_once(self, deadline: Optional[float] = None) -> None:
        """Stop maintenance and refills, then retire every worker within the drain budget.

        One monotonic ``drain_timeout_seconds`` budget covers the whole
        sweep. Reaping is concurrent; once the deadline passes an
        ``"overdue cleanup"`` WARNING is logged (even if the OS exit is
        still pending) and every reap is still awaited to confirmed exit.
        Failures are collected and the first one is raised only after every
        handle has been processed — bounded by AC6 (zero owned workers, no
        masked errors).
        """
        if deadline is None:
            deadline = self._drain_deadline()
        failures: list[Exception] = []

        # FEAT-1060: tasks of the pool's closed former loop never run again, and cancelling one raises
        # RuntimeError('Event loop is closed'): drop them, never cancel or await them.
        if self._maintenance_task is not None and _on_closed_loop(self._maintenance_task):
            self._maintenance_task = None

        if self._maintenance_task is not None:
            self._maintenance_task.cancel()
            try:
                await self._maintenance_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001 - cleanup failures are re-raised after the sweep
                failures.append(exc)
            self._maintenance_task = None

        stale_background = {task for task in self._background_tasks if _on_closed_loop(task)}
        self._background_tasks.difference_update(stale_background)

        tasks = list(self._background_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
                    failures.append(result)

        # Demand spawns still in flight see the closed pool and kill their worker. A spawn of the closed former
        # loop never resolves its future: drop it and return its reservation instead of waiting forever.
        stale_spawns = [session_id for session_id, future in self._spawning.items() if _on_closed_loop(future)]
        for session_id in stale_spawns:
            del self._spawning[session_id]
        if self._spawning:
            await asyncio.wait(list(self._spawning.values()))
        self._release_closed_loop_reservations()
        orphaned = bool(stale_background or stale_spawns)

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
            for handle in handles:
                if getattr(handle, "_close_reason", None) is None:
                    handle._close_reason = "shutdown"
                self._begin_retire(handle, deadline)
            # Includes retirements already in flight (eviction, `retire_session`).
            reap_tasks = list(self._retiring.values())

        if reap_tasks:
            _, pending = await asyncio.wait(reap_tasks, timeout=max(0.0, deadline - time.monotonic()))
            if pending or time.monotonic() >= deadline:
                logger.error(
                    "WorkerPool: overdue cleanup — %d of %d worker(s) still exiting after the "
                    "%.3fs drain budget; waiting for confirmed exit",
                    len(pending),
                    len(reap_tasks),
                    self._config.drain_timeout_seconds,
                )
                _telemetry.count("overdue_cleanups", self._telemetry_agent, self._telemetry_scope, reason="overdue")
            if pending:
                # Never cancel a reap: an unconfirmed kill can leave a live
                # child behind. The warning above is advisory; the wait is not.
                await asyncio.wait(pending)
            for task in reap_tasks:
                if not task.cancelled() and task.exception() is not None:
                    failures.append(task.exception())

        # M4 alerts: a child still alive with no owner after the drain, and a
        # budget reservation above the configured cap (both "should never
        # happen" — surfaced as ERROR + counter when they do).
        ownerless = [handle for handle in handles if getattr(handle, "is_alive", False)]
        if ownerless:
            logger.error("WorkerPool: %d ownerless child(ren) still alive after shutdown", len(ownerless))
            _telemetry.count("ownerless_children", self._telemetry_agent, self._telemetry_scope, value=len(ownerless))
        if self._local_budget.in_use > self._ceiling:
            logger.error(
                "WorkerPool: budget reservations (%d) exceed the configured cap (%d)",
                self._local_budget.in_use,
                self._ceiling,
            )
            _telemetry.count("cap_breaches", self._telemetry_agent, self._telemetry_scope)
        # M4: bring the gauges back to zero before the final flush.
        self._report_children_by_state()
        if self._counted_live:
            self._counted_live = False
            _telemetry.count("pools", self._telemetry_agent, self._telemetry_scope, value=-1)
        # M4: final structured aggregate flush when OTel is unavailable.
        _telemetry.log_aggregates(force=True)

        if failures:
            raise failures[0]
