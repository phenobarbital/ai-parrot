"""Process-wide REPL worker admission, session identities and leases (FEAT-1046 stage B)."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import keyword
import logging
import secrets
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, AsyncContextManager, AsyncIterator, Callable, Optional

from pydantic import BaseModel, Field

from . import fs_isolation
from .handle import WorkerHandle
from .pool import WorkerPool, WorkerPoolExhaustedError, _telemetry
from .protocol import WorkerConfig

logger = logging.getLogger(__name__)


class _LeaseRetirementRequested(Exception):
    """Signal that a lease should retire its healthy worker cooperatively."""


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


#: How long a logout is remembered to refuse turns authenticated before it.
_REVOCATION_MEMORY_S = 24 * 3600.0

#: One budget per server process, shared by every registry and private pool (spec §2 B).
_PROCESS_BUDGET = ReplWorkerBudget()


class _RegistryHandle(WorkerHandle):
    """A registry worker that records what its borrowers did to the namespace."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.ran_user_code = False
        #: Names the host wrote since the namespace was last proven clean.
        self.written: set[str] = set()

    async def execute(self, code: str, debug: bool = False) -> str | dict:
        """Run ``code``; its effects cannot be proven resettable, so the worker is not reused."""
        self.ran_user_code = True
        return await super().execute(code, debug=debug)

    async def set_var(self, name: str, value: Any) -> None:
        """Record ``name``, then write it."""
        self.written.add(name)
        await super().set_var(name, value)

    async def inject_dataframe(self, name: str, df: Any, **kwargs: Any) -> None:
        """Record ``name``, then inject it."""
        self.written.add(name)
        await super().inject_dataframe(name, df, **kwargs)


class _RegistryPool(WorkerPool):
    """One agent generation: a shared pool with a private output directory per worker."""

    def __init__(
        self,
        config: WorkerConfig,
        root: Path,
        executor: ThreadPoolExecutor,
        clock: Callable[[], float],
        on_sweep: Callable[[_RegistryPool], None],
        repl_kwargs: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(config, output_dir=str(root), repl_kwargs=repl_kwargs, executor=executor, clock=clock)
        self.root = root
        self.owned_executor = executor
        self.drain_timeout = config.drain_timeout_seconds
        self._on_sweep = on_sweep
        self._directories: dict[WorkerHandle, Path] = {}
        self.active_leases = 0
        self.no_leases = asyncio.Event()
        self.no_leases.set()

    def enter(self) -> None:
        """Count one lease holder of this generation."""
        self.active_leases += 1
        self.no_leases.clear()

    def leave(self) -> None:
        """Drop one lease holder of this generation."""
        self.active_leases -= 1
        if self.active_leases == 0:
            self.no_leases.set()

    def _new_handle(self) -> WorkerHandle:
        directory = self.root / secrets.token_hex(16)
        directory.mkdir(mode=0o700)
        handle = _RegistryHandle(
            self._config, output_dir=str(directory), repl_kwargs=self._repl_kwargs, executor=self._executor
        )
        self._directories[handle] = directory
        return handle

    def _discard_handle(self, handle: WorkerHandle) -> None:
        self._remove_directory(handle)

    def _remove_directory(self, handle: WorkerHandle) -> None:
        """Remove the private output area of a worker whose exit is confirmed."""
        directory = self._directories.pop(handle, None)
        if directory is None:
            return
        try:
            self.owned_executor.submit(shutil.rmtree, directory, True)
        except RuntimeError:  # executor already shut down
            shutil.rmtree(directory, ignore_errors=True)

    def _release_slot(self, handle: WorkerHandle) -> None:
        super()._release_slot(handle)
        self._remove_directory(handle)

    async def _evict_idle(self) -> None:
        await super()._evict_idle()
        self._on_sweep(self)

    def holds(self, token: str) -> bool:
        """Whether a worker is still mapped to ``token``."""
        return token in self._sessions

    async def destroy(self, token: str) -> None:
        """Kill the worker of ``token`` now, borrowed or not, and wait for its exit."""
        async with self._lock:
            handle = self._detach(token)
            task = None if handle is None else self._begin_kill(handle)
        if task is not None:
            await asyncio.wait({task})


class _Assignment:
    """The worker one identity owns in one pool generation."""

    def __init__(self, pool: _RegistryPool, revision: str) -> None:
        self.pool = pool
        self.revision = revision
        #: Opaque pool session id; never derived from the identity.
        self.token = secrets.token_hex(16)
        #: Generation of the worker the baseline was taken from.
        self.generation: Optional[str] = None
        #: Public names of the virgin namespace.
        self.baseline: frozenset[str] = frozenset()


class ReplPoolRegistry:
    """Own app-loop pools, stable executors and revocable session assignments."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = asyncio.Lock()  # short accounting changes only — never held across a turn
        self._pools: dict[str, _RegistryPool] = {}
        self._configs: dict[str, WorkerConfig] = {}
        self._repl_kwargs: dict[str, dict[str, Any]] = {}
        #: Order of revocations: a turn holding a ticket older than its identity's revocation is refused.
        self._sequence = 0
        self._revocations: dict[tuple[str, str, str], tuple[int, float]] = {}
        #: Pending invalidation at a session's known expiry: identity -> (expiry, timer).
        self._expiries: dict[tuple[str, str, str], tuple[float, asyncio.TimerHandle]] = {}
        self._expiring: set[asyncio.Task] = set()
        self._turn_locks: dict[ReplSessionKey, asyncio.Lock] = {}
        self._assignments: dict[ReplSessionKey, _Assignment] = {}
        #: Turns holding or waiting for each identity's lock.
        self._users: dict[ReplSessionKey, int] = {}
        #: Bumped by invalidate() to fence turns already queued or running.
        self._epochs: dict[ReplSessionKey, int] = {}
        #: Generations being drained.
        self._draining: set[asyncio.Task] = set()
        self._shutdown_task: Optional[asyncio.Task] = None
        self._closed = False

    @staticmethod
    def _effective(config: WorkerConfig) -> WorkerConfig:
        """The settings a shared pool really runs: at most one spare, a private, Landlock-confined working directory."""
        return config.model_copy(
            update={
                "prewarm_pool_size": min(1, config.prewarm_pool_size),
                "chdir_to_output": True,
                "fs_isolation": True,
            }
        )

    async def register(self, agent: str, config: WorkerConfig, repl_kwargs: Optional[dict[str, Any]] = None) -> None:
        """Register compatible trusted settings once. Reject conflicting live configurations.

        Args:
            agent: Stable logical agent ID.
            config: Trusted worker settings; shared spares are clamped to one.
            repl_kwargs: Trusted ``PythonREPLTool`` settings (``setup_code``) every worker mirrors.

        Raises:
            RuntimeError: The registry is shut down, the host has no Linux Landlock (agent scope needs it), or a
                confined worker could still read the application root.
            ValueError: Invalid settings, a conflicting live registration, or no
                private output area can be created (the caller stays on turn scope).
        """
        if not agent:
            raise ValueError("agent must be a nonempty logical ID")
        if config.max_workers < 0 or config.prewarm_pool_size < 0 or config.idle_ttl_seconds <= 0:
            raise ValueError("REPL worker counts must be 0 or greater and the idle TTL positive")
        if fs_isolation.landlock_abi() < 1:
            # FEAT-1060 M3: a shared worker must be confined by the kernel. BotManager catches this RuntimeError
            # and keeps the agent on turn scope (manager.py:1628-1629).
            raise RuntimeError("REPL agent scope needs Linux Landlock filesystem isolation; this host has none")
        # Off the event loop: the preflight resolves paths and reads every site-directory .pth file.
        app_root, exposed = await asyncio.to_thread(self._exposed_app_root)
        if exposed is not None:
            # FEAT-1065 (issue:c21bdf08449d): BotManager catches this and keeps the agent on turn scope
            # (manager.py:1628-1629).
            raise RuntimeError(
                f"REPL agent scope would leave the application root {app_root} readable through {exposed}"
            )
        effective = self._effective(config)
        kwargs = dict(repl_kwargs or {})
        async with self._lock:
            if self._closed:
                raise RuntimeError("ReplPoolRegistry is shut down")
            if agent in self._pools:
                if not self._accepts(agent, config, kwargs):
                    raise ValueError(f"agent {agent!r} is already registered with a different REPL configuration")
                return
            root = self._create_output_root()
            executor = ThreadPoolExecutor(
                max_workers=WorkerPool._effective_ceiling(effective) + effective.prewarm_pool_size,
                thread_name_prefix="repl-registry",
            )
            pool = _RegistryPool(effective, root, executor, self._clock, self._expire, kwargs)
            # M4: per-agent telemetry dimensions (trusted settings only, never
            # a request) — the registry's pools serve a whole logical agent.
            pool._telemetry_agent = agent
            pool._telemetry_scope = "agent"
            self._pools[agent] = pool
            self._configs[agent] = effective
            self._repl_kwargs[agent] = kwargs
            await pool._ensure_started()

    def _accepts(self, agent: str, config: WorkerConfig, repl_kwargs: Optional[dict[str, Any]] = None) -> bool:
        """Whether the live registration of ``agent`` was made with exactly these settings.

        Read by the HTTP binder, so an agent that shares a name with a differently
        configured one never leases from the other's pool.
        """
        return (
            self._is_registered(agent)
            and self._configs.get(agent) == self._effective(config)
            and self._repl_kwargs.get(agent) == dict(repl_kwargs or {})
        )

    def _exposed_app_root(self) -> tuple[Path, Optional[Path]]:
        """Return the application root and the readable root that would expose it, if any."""
        from parrot import conf  # noqa: PLC0415 - read at call time so tests can patch BASE_DIR

        app_root = Path(conf.BASE_DIR).resolve()
        readable = fs_isolation.worker_read_paths(self._output_parent(), app_root=app_root)
        return app_root, fs_isolation.exposing_root(app_root, readable)

    @staticmethod
    def _output_parent() -> Path:
        """Return the directory holding every generation's private output root (STATIC_DIR/reports/repl_sessions)."""
        from ..abstract import STATIC_DIR  # noqa: PLC0415 - read at call time

        return Path(STATIC_DIR).resolve() / "reports" / "repl_sessions"

    @staticmethod
    def _create_output_root() -> Path:
        """Create the private directory holding one generation's per-worker output areas."""
        from ..abstract import STATIC_DIR  # noqa: PLC0415 - read at call time
        from .output_area import create_output_area  # noqa: PLC0415

        try:
            return create_output_area(Path(STATIC_DIR), secrets.token_hex(16))
        except (OSError, ValueError) as exc:
            raise ValueError(f"no private REPL output area can be created: {exc}") from exc

    def _is_registered(self, agent: str) -> bool:
        """Private, lock-free read for the HTTP binder (TASK-6588): an accepted, live registration exists."""
        return not self._closed and agent in self._pools

    def _require_pool(self, agent: str) -> _RegistryPool:
        if self._closed:
            raise RuntimeError("ReplPoolRegistry is shut down")
        pool = self._pools.get(agent)
        if pool is None:
            raise RuntimeError(f"agent {agent!r} has no live REPL pool registration")
        return pool

    def ticket(self) -> int:
        """Order a turn against later revocations. Take it when the turn is authenticated."""
        return self._sequence

    def _check_revoked(self, key: ReplSessionKey, ticket: int) -> None:
        revoked = self._revocations.get((key.tenant, key.principal, key.login))
        if revoked is not None and revoked[0] > ticket:
            raise RuntimeError("REPL session lease was revoked")

    def lease(
        self, key: ReplSessionKey, access_revision: str, ticket: Optional[int] = None
    ) -> AsyncContextManager[WorkerHandle]:
        """Serialize one authorized turn, reset safely and retire on invalidation or uncertainty.

        Exiting with an exception marks the turn uncertain and retires its worker.

        Args:
            key: The verified session identity.
            access_revision: Digest of what authorizes this turn.
            ticket: :meth:`ticket` taken when the turn was authenticated; a
                logout after it refuses the lease. Defaults to now.
        """
        return self._lease(key, access_revision, self._sequence if ticket is None else ticket)

    @contextlib.asynccontextmanager
    async def _lease(self, key: ReplSessionKey, access_revision: str, ticket: int) -> AsyncIterator[WorkerHandle]:
        self._require_pool(key.agent)
        self._check_revoked(key, ticket)
        turn_lock = self._turn_locks.setdefault(key, asyncio.Lock())
        epoch = self._epochs.setdefault(key, 0)
        self._users[key] = self._users.get(key, 0) + 1
        try:
            lock_wait_started = time.monotonic()
            async with turn_lock:
                # M4: time spent waiting on the per-key turn lock (never the id).
                _telemetry.observe("session_lock_wait", time.monotonic() - lock_wait_started, key.agent, "agent")
                # Recheck after waiting: generation and revocation may have changed.
                pool = self._require_pool(key.agent)
                self._check_fence(key, epoch)
                pool.enter()
                _telemetry.count("active_leases", key.agent, "agent")
                try:
                    assignment, handle = await self._assign(key, pool, access_revision, epoch)
                    clean = False
                    graceful_retirement = False
                    try:
                        yield handle
                        clean = True
                    except _LeaseRetirementRequested:
                        clean = True
                        graceful_retirement = True
                    finally:
                        reusable = (
                            clean
                            and not graceful_retirement
                            and handle.is_alive
                            and not handle.ran_user_code
                            and self._epochs.get(key) == epoch
                            and self._pools.get(key.agent) is pool
                        )
                        await self._run_shielded(
                            self._finish(
                                key,
                                assignment,
                                handle.generation,
                                reusable,
                                graceful_retirement or (clean and handle.is_alive),
                            )
                        )
                finally:
                    pool.leave()
                    _telemetry.count("active_leases", key.agent, "agent", value=-1)
        finally:
            self._users[key] -= 1
            self._forget_if_unused(key)

    def _check_fence(self, key: ReplSessionKey, epoch: int) -> None:
        if self._closed or self._epochs.get(key) != epoch:
            raise RuntimeError("REPL session lease was revoked")

    def _forget_if_unused(self, key: ReplSessionKey) -> None:
        if not self._users.get(key) and key not in self._assignments:
            self._users.pop(key, None)
            self._epochs.pop(key, None)
            self._turn_locks.pop(key, None)

    @staticmethod
    async def _run_shielded(coro: Any) -> None:
        """Finish cleanup even if the caller is cancelled, without capturing its context."""
        await asyncio.shield(asyncio.get_event_loop().create_task(coro, context=contextvars.Context()))

    async def _assign(
        self, key: ReplSessionKey, pool: _RegistryPool, revision: str, epoch: int
    ) -> tuple[_Assignment, _RegistryHandle]:
        """Borrow a virgin or safely reset worker for this identity (turn lock held)."""
        while True:
            assignment = self._assignments.get(key)
            if assignment is not None and (assignment.pool is not pool or assignment.revision != revision):
                # M4: the access revision (or generation) changed — close by reason.
                assignment.pool._mark_close(assignment.token, "access_changed")
                await self._discard(key, assignment, assignment.generation)
                continue
            if assignment is None:
                assignment = self._assignments[key] = _Assignment(pool, revision)
            borrowed = False
            try:
                handle = await pool.acquire(assignment.token)
                borrowed = True
                self._check_fence(key, epoch)
                if handle.generation != assignment.generation:
                    assignment.baseline = frozenset(await handle.list_vars())
                    handle.known_vars = []
                    assignment.generation = handle.generation
                elif not await self._reset(handle, assignment.baseline):
                    borrowed = False
                    pool._mark_close(assignment.token, "reset_failed")
                    await pool.release(assignment.token)
                    await self._discard(key, assignment, assignment.generation, graceful=False)
                    continue
                self._check_fence(key, epoch)
                return assignment, handle
            except BaseException:
                if borrowed:
                    await self._run_shielded(self._finish(key, assignment, handle.generation, False, False))
                else:
                    await self._run_shielded(self._discard(key, assignment, assignment.generation, graceful=False))
                raise

    @staticmethod
    async def _reset(handle: _RegistryHandle, baseline: frozenset[str]) -> bool:
        """Reset a returning worker and prove its namespace is back to the virgin one.

        ``handle.reset()`` keeps user variables, so the names the host injected are
        deleted and the result is compared with the baseline.

        Returns:
            ``False`` when reset safety cannot be demonstrated.
        """
        added = set(handle.written)
        if added & baseline or any(not name.isidentifier() or keyword.iskeyword(name) for name in added):
            return False
        try:
            await handle.reset()
            if added:
                # Host-issued cleanup, not user code: bypass the `ran_user_code` mark.
                names = ", ".join(sorted(added))
                if isinstance(await WorkerHandle.execute(handle, f"del {names}"), dict):
                    return False
            clean = frozenset(await handle.list_vars()) == baseline
        except Exception as exc:  # noqa: BLE001 - any doubt retires the worker
            logger.warning("ReplPoolRegistry: worker reset failed: %s", exc)
            return False
        handle.known_vars = []
        handle.written.clear()
        return clean

    async def _finish(
        self,
        key: ReplSessionKey,
        assignment: _Assignment,
        generation: str,
        reusable: bool,
        graceful: bool,
    ) -> None:
        """Return one borrow; retire the worker unless it may serve this identity again."""
        try:
            await assignment.pool.release(assignment.token)
            if not reusable or self._assignments.get(key) is not assignment:
                await self._discard(key, assignment, generation, graceful=graceful)
        except Exception:  # noqa: BLE001 - cleanup must not mask the turn's outcome
            logger.warning("ReplPoolRegistry: lease cleanup failed", exc_info=True)

    async def _discard(
        self, key: ReplSessionKey, assignment: _Assignment, generation: str | None = None, *, graceful: bool = True
    ) -> None:
        """Detach one matching assignment, then retire or kill its exact worker.

        An assignment that was already detached (revoked while its worker was
        still spawning) has its worker killed: the token belongs to it alone, so
        this can never touch a replacement.
        """
        async with self._lock:
            if self._assignments.get(key) is not assignment:
                graceful = False
            elif None not in (generation, assignment.generation) and assignment.generation != generation:
                return
            else:
                del self._assignments[key]
        try:
            handle = assignment.pool._sessions.get(assignment.token)
            graceful = graceful and handle is not None and handle.is_alive
            if graceful:
                assignment.pool._mark_close(assignment.token, "retired")
                await assignment.pool.retire_session(assignment.token)
            else:
                assignment.pool._mark_close(assignment.token, "killed")
                await assignment.pool.destroy(assignment.token)
        except Exception:  # noqa: BLE001 - cleanup must not mask the turn's outcome
            logger.warning("ReplPoolRegistry: worker retirement failed", exc_info=True)

    def _expire(self, pool: _RegistryPool) -> None:
        """Drop the records of identities whose idle worker the pool sweep evicted."""
        for key, assignment in list(self._assignments.items()):
            if assignment.pool is pool and not self._users.get(key) and not pool.holds(assignment.token):
                del self._assignments[key]
                self._forget_if_unused(key)

    async def invalidate(self, tenant: str, principal: str, login: str) -> None:
        """Fence and cancel all matching turns across conversations and agents, then reap.

        Args:
            tenant: Tenant of the revoked identity.
            principal: Authenticated principal.
            login: Trusted login identity.
        """
        identity = (tenant, principal, login)
        now = self._clock()
        self._sequence += 1
        self._revocations = {k: v for k, v in self._revocations.items() if now - v[1] < _REVOCATION_MEMORY_S}
        self._revocations[identity] = (self._sequence, now)
        self._cancel_expiry(identity)
        keys = [key for key in self._turn_locks if (key.tenant, key.principal, key.login) == identity]
        # Fence every queued or running turn before the first await.
        for key in keys:
            self._epochs[key] = self._epochs.get(key, 0) + 1
        victims = [self._assignments.pop(key) for key in keys if key in self._assignments]
        for key in keys:
            self._forget_if_unused(key)
        if victims:
            # M4: invalidation closes one worker per victim, by reason.
            for victim in victims:
                victim.pool._mark_close(victim.token, "invalidated")
            await self._run_shielded(self._destroy(victims))

    @staticmethod
    async def _destroy(victims: list[_Assignment]) -> None:
        await asyncio.gather(*(victim.pool.destroy(victim.token) for victim in victims))

    def schedule_expiry(self, key: ReplSessionKey, expires_at: float) -> None:
        """Invalidate ``key``'s session when it expires; a renewed expiry replaces the timer.

        Args:
            key: A verified session identity.
            expires_at: Trusted expiry as epoch seconds. A past value is ignored:
                the turn was just authenticated, so the idle TTL covers it.
        """
        delay = expires_at - time.time()
        if self._closed or delay <= 0:
            return
        identity = (key.tenant, key.principal, key.login)
        current = self._expiries.get(identity)
        if current is not None and current[0] == expires_at:
            return
        self._cancel_expiry(identity)
        timer = asyncio.get_running_loop().call_later(delay, self._session_expired, identity)
        self._expiries[identity] = (expires_at, timer)

    def _cancel_expiry(self, identity: tuple[str, str, str]) -> None:
        scheduled = self._expiries.pop(identity, None)
        if scheduled is not None:
            scheduled[1].cancel()

    def _session_expired(self, identity: tuple[str, str, str]) -> None:
        self._expiries.pop(identity, None)
        task = asyncio.get_running_loop().create_task(self.invalidate(*identity), context=contextvars.Context())
        self._expiring.add(task)
        task.add_done_callback(self._expiring.discard)

    async def retire(self, agent: str) -> None:
        """Drain a fenced generation without affecting its replacement.

        Never call this from inside one of the same agent's leases.
        """
        task = self._begin_drain(agent)
        if task is not None:
            await asyncio.shield(task)

    def _begin_drain(self, agent: str) -> Optional[asyncio.Task]:
        """Fence ``agent``'s generation and start its tracked drain."""
        pool = self._pools.pop(agent, None)
        self._configs.pop(agent, None)
        self._repl_kwargs.pop(agent, None)
        if pool is None:
            return None
        task = asyncio.get_event_loop().create_task(self._drain(pool), context=contextvars.Context())
        self._draining.add(task)
        task.add_done_callback(self._draining.discard)
        return task

    async def _drain(self, pool: _RegistryPool) -> None:
        """Wait for admitted turns up to the deadline, then close the pool and what it owns."""
        deadline = time.monotonic() + pool.drain_timeout
        try:
            await asyncio.wait_for(pool.no_leases.wait(), pool.drain_timeout)
        except asyncio.TimeoutError:
            logger.warning("ReplPoolRegistry: %d turn(s) still active at the drain deadline", pool.active_leases)
        try:
            await pool.shutdown(deadline=deadline)
        finally:
            for key, assignment in list(self._assignments.items()):
                if assignment.pool is pool:
                    del self._assignments[key]
                    self._forget_if_unused(key)
            await asyncio.to_thread(pool.owned_executor.shutdown, True)
            await asyncio.to_thread(shutil.rmtree, pool.root, True)

    async def shutdown(self) -> None:
        """Close all generations and join tracked retirements, including after partial startup."""
        self._closed = True
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.get_event_loop().create_task(
                self._shutdown_once(), context=contextvars.Context()
            )
        await asyncio.shield(self._shutdown_task)

    async def _shutdown_once(self) -> None:
        for identity in list(self._expiries):
            self._cancel_expiry(identity)
        if self._expiring:
            await asyncio.gather(*self._expiring, return_exceptions=True)
        for agent in list(self._pools):
            self._begin_drain(agent)
        results = await asyncio.gather(*self._draining, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
