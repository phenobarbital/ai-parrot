"""DreamScheduler — one lease-guarded loop per agent over every tenant scope (FEAT-889 M4).

Exactly one process per agent — the holder of the ``SchedulerLease`` on ``<brain_root>/dream.lock``
— runs dream cycles; the others stay on standby and retry every ``lease_retry_seconds``. Each scope
(``tenants/<tenant_id>/``) keeps its own ``dream_state.json``; ``running`` / ``running_since`` stay
there as crash evidence only.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .lease import SchedulerLease
from .models import DreamConfig, DreamCycleReport, DreamState, load_state, save_state
from .runner import DreamCycleRunner
from .scope import STATE_FILENAME, BrainRegistry, scope_dir

logger = logging.getLogger(__name__)

RunnerFactory = Callable[[str], DreamCycleRunner]


class DreamScheduler:
    """Runs dream cycles for every scope of one agent, in the lease-holding process only."""

    def __init__(
        self,
        runner_factory: RunnerFactory,
        registry: BrainRegistry,
        lease: SchedulerLease,
        interval_hours: float = 24.0,
        config: DreamConfig | None = None,
        drain: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        """Build a scheduler; nothing runs until :meth:`start` or :meth:`run_now`.

        Args:
            runner_factory: Builds the cycle runner of one tenant scope.
            registry: The agent's per-tenant brain stores.
            lease: The agent-wide scheduler lease.
            interval_hours: Hours between two cycles of one scope.
            config: Dream tunables.
            drain: Called under the cycle lock after every cycle and on every wake of the lease-holding
                loop (FEAT-889 R7: removing pages derived from forgotten episodes).
        """
        self.logger = logging.getLogger(__name__)
        self._drain = drain
        self._runner_factory = runner_factory
        self._registry = registry
        self._lease = lease
        self._interval_hours = interval_hours
        self._config = config or DreamConfig()
        self._states: dict[str, DreamState] = {}
        self._task: asyncio.Task[None] | None = None
        self._cycle_lock = asyncio.Lock()

    @property
    def lease_held(self) -> bool:
        """True when this process holds the scheduler lease."""
        return self._lease.held

    def state_path(self, tenant_id: str) -> Path:
        """Return ``tenants/<tenant_id>/dream_state.json``.

        Raises:
            ValueError: If ``tenant_id`` is invalid.
        """
        return scope_dir(self._registry.brain_root, tenant_id) / STATE_FILENAME

    def read_state(self, tenant_id: str) -> DreamState:
        """Load a scope's persisted state from disk without using the cache."""
        return load_state(self.state_path(tenant_id), agent_id=self._registry.agent_id)

    async def start(self) -> None:
        """Start the loop or standby task without running a cycle inline."""
        if self._task is not None and not self._task.done():
            return

        agent_id = self._registry.agent_id
        if self._lease.try_acquire():
            self._task = asyncio.create_task(self._loop(catch_up=True), name=f"dream-{agent_id}")
        else:
            self.logger.info("DreamScheduler(%s): lease held elsewhere; standing by", agent_id)
            self._task = asyncio.create_task(self._standby(), name=f"dream-standby-{agent_id}")

    async def stop(self) -> None:
        """Cancel the loop, persist held state, and release the lease."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

        # Wait for an in-flight run_now() cycle: releasing mid-cycle would let a standby run too.
        async with self._cycle_lock:
            if self._lease.held:
                try:
                    known = set(self._registry.known_tenants())
                    for tenant_id, state in self._states.items():
                        if tenant_id not in known:
                            continue
                        state.running = False
                        state.running_since = None
                        save_state(state, self.state_path(tenant_id))
                finally:
                    # The next holder may advance the files; reload them after any restart.
                    self._states.clear()
                    self._lease.release()

    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:
        """Run one cycle per requested scope, or return lease-denied reports."""
        if tenant_id is None:
            tenants = self._registry.known_tenants()
        else:
            self.state_path(tenant_id)
            tenants = [tenant_id]

        if not self._lease.try_acquire():
            now = datetime.now(UTC)
            return [
                DreamCycleReport(
                    started_at=now,
                    finished_at=now,
                    aborted=True,
                    abort_reason="lease held by another process",
                    tenant_id=current_tenant,
                )
                for current_tenant in tenants
            ]

        reports = [await self._run_scope(current_tenant) for current_tenant in tenants]
        await self._run_drain()
        return reports

    async def _standby(self) -> None:
        """Retry the lease periodically and take over the loop when acquired."""
        while True:
            await asyncio.sleep(self._config.lease_retry_seconds)
            if self._lease.try_acquire():
                self.logger.info("DreamScheduler(%s): lease acquired; taking over", self._registry.agent_id)
                await self._loop(catch_up=True)
                return

    async def _loop(self, catch_up: bool = False) -> None:
        """Visit due scopes and sleep until the next wake-up indefinitely."""
        check_catch_up = catch_up
        while True:
            try:
                if check_catch_up:
                    now = datetime.now(UTC)
                    overdue = any(
                        (state := self._state_for(tenant_id)).next_due is not None and state.next_due <= now
                        for tenant_id in self._registry.known_tenants()
                    )
                    check_catch_up = False
                    if overdue and self._config.startup_jitter_seconds > 0:
                        await asyncio.sleep(random.uniform(0, self._config.startup_jitter_seconds))

                await self._visit_due_scopes()
                await self._run_drain()
                await asyncio.sleep(self._seconds_until_next_wake(datetime.now(UTC)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - scheduler loop must remain available
                check_catch_up = False
                self.logger.warning("DreamScheduler loop iteration failed: %s", exc)
                await asyncio.sleep(1)

    async def _run_drain(self) -> None:
        """Run the drain hook under the cycle lock, in the lease holder only, without raising."""
        if self._drain is None:
            return
        async with self._cycle_lock:
            # Checked inside the lock: stop() may have released the lease while this call waited for it.
            if not self._lease.held:
                return
            try:
                await self._drain()
            except Exception as exc:  # noqa: BLE001 - scheduler must never raise drain failures
                self.logger.warning("DreamScheduler(%s): drain failed: %s", self._registry.agent_id, exc)

    def _state_for(self, tenant_id: str) -> DreamState:
        """Return the cached state for a scope, loading it on first use."""
        state = self._states.get(tenant_id)
        if state is None:
            state = load_state(self.state_path(tenant_id), agent_id=self._registry.agent_id)
            state.interval_hours = self._interval_hours
            self._states[tenant_id] = state
        return state

    async def _visit_due_scopes(self) -> None:
        """Run due scopes sequentially and schedule scopes seen for the first time."""
        now = datetime.now(UTC)
        for tenant_id in self._registry.known_tenants():
            state = self._state_for(tenant_id)
            if state.next_due is None:
                state.next_due = now + timedelta(hours=self._interval_hours)
                save_state(state, self.state_path(tenant_id))
            elif state.next_due <= now:
                await self._run_scope(tenant_id)

    async def _run_scope(self, tenant_id: str) -> DreamCycleReport:
        """Run one scope under the process-local cycle lock without raising."""
        async with self._cycle_lock:
            state = self._state_for(tenant_id)
            now = datetime.now(UTC)
            state.running = True
            state.running_since = now
            save_state(state, self.state_path(tenant_id))

            try:
                runner = self._runner_factory(tenant_id)
                report = await runner.run_cycle(state)
            except Exception as exc:  # noqa: BLE001 - scheduler must never raise runner failures
                self.logger.warning(
                    "DreamScheduler: cycle raised unexpectedly for agent %s tenant %s: %s",
                    self._registry.agent_id,
                    tenant_id,
                    exc,
                )
                report = DreamCycleReport(
                    started_at=now,
                    finished_at=datetime.now(UTC),
                    aborted=True,
                    abort_reason=str(exc),
                )

            if report.tenant_id is None:
                report.tenant_id = tenant_id
            state.running = False
            state.running_since = None

            reschedule_now = datetime.now(UTC)
            if report.aborted:
                state.next_due = reschedule_now + timedelta(
                    hours=self._interval_hours / self._config.failure_backoff_divisor
                )
            else:
                state.next_due = reschedule_now + timedelta(hours=self._interval_hours)

            save_state(state, self.state_path(tenant_id))
            self.logger.info(
                "DreamScheduler cycle (agent=%s tenant=%s): collected=%d groups=%d "
                "distilled=%d skipped=%d pages=%d promoted=%d aborted=%s next_due=%s",
                self._registry.agent_id,
                tenant_id,
                report.episodes_collected,
                report.groups_formed,
                report.groups_distilled,
                report.groups_skipped,
                len(report.pages_written),
                len(report.pages_promoted),
                report.aborted,
                state.next_due,
            )
            return report

    def _seconds_until_next_wake(self, now: datetime) -> float:
        """Return seconds to the next due scope, capped at the lease retry interval."""
        # Only scopes still on disk: a removed one is never visited, so its past due date would spin.
        known = set(self._registry.known_tenants())
        due_times = [
            state.next_due
            for tenant_id, state in self._states.items()
            if tenant_id in known and state.next_due is not None
        ]
        if not due_times:
            return float(self._config.lease_retry_seconds)
        earliest = min(due_times)
        return min(float(self._config.lease_retry_seconds), max(0.0, (earliest - now).total_seconds()))
