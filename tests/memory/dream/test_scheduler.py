"""Unit tests for DreamScheduler (FEAT-889 M4; ported from TASK-1987)."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from parrot.memory.dream import DreamConfig, DreamCycleReport, DreamScheduler, DreamState, load_state, save_state
from parrot.memory.dream.lease import SchedulerLease
from parrot.memory.dream.scope import LOCK_FILENAME, STATE_FILENAME, TENANTS_DIRNAME, BrainRegistry


class StubRunner:
    """Fake runner that records tenant factory calls and signals after each cycle."""

    def __init__(self, aborted: bool = False) -> None:
        self.aborted = aborted
        self.tenants: list[str] = []
        self.ran = asyncio.Event()

    async def run_cycle(self, state: DreamState) -> DreamCycleReport:
        """Return a deterministic success or aborted report."""
        now = datetime.now(UTC)
        self.ran.set()
        return DreamCycleReport(
            started_at=now,
            finished_at=now,
            aborted=self.aborted,
            abort_reason="store down" if self.aborted else None,
        )


def _scope(root: Path, tenant: str, next_due: datetime | None = None) -> Path:
    """Create a tenant scope and optionally persist its scheduler state."""
    path = root / TENANTS_DIRNAME / tenant
    path.mkdir(parents=True)
    if next_due is not None:
        save_state(DreamState(agent_id="a1", next_due=next_due), path / STATE_FILENAME)
    return path


def _scheduler(root: Path, runner: StubRunner, **config: int) -> DreamScheduler:
    """Build a scheduler over one registry and lease rooted at ``root``."""
    registry = BrainRegistry(root, "a1")
    lease = SchedulerLease(root / LOCK_FILENAME)

    def runner_factory(tenant_id: str) -> StubRunner:
        runner.tenants.append(tenant_id)
        return runner

    dream_config = DreamConfig(startup_jitter_seconds=0, **config)
    return DreamScheduler(runner_factory, registry, lease, interval_hours=24, config=dream_config)


async def test_catchup_on_overdue_scope(tmp_path: Path) -> None:
    """An overdue scope runs after start returns and the loop begins."""
    _scope(tmp_path, "t1", datetime.now(UTC) - timedelta(hours=1))
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        await scheduler.start()
        await asyncio.wait_for(runner.ran.wait(), timeout=5)
        assert runner.tenants == ["t1"]
    finally:
        await scheduler.stop()


async def test_first_run_schedules_only(tmp_path: Path) -> None:
    """A new scope gets a due time without running a cycle."""
    path = _scope(tmp_path, "t1")
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    before = datetime.now(UTC)
    try:
        await scheduler.start()
        await asyncio.sleep(0)
        state = load_state(path / STATE_FILENAME, agent_id="a1")
        assert state.next_due is not None
        assert abs((state.next_due - (before + timedelta(hours=24))).total_seconds()) < 5
        assert runner.tenants == []
    finally:
        await scheduler.stop()


async def test_start_idempotent(tmp_path: Path) -> None:
    """Starting twice retains one task and produces one catch-up cycle."""
    _scope(tmp_path, "t1", datetime.now(UTC) - timedelta(hours=1))
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        await scheduler.start()
        task = scheduler._task
        await scheduler.start()
        assert scheduler._task is task
        await asyncio.wait_for(runner.ran.wait(), timeout=5)
        assert runner.tenants == ["t1"]
    finally:
        await scheduler.stop()


async def test_running_flag_is_crash_evidence_only(tmp_path: Path) -> None:
    """A persisted running flag does not prevent an overdue scope from running."""
    path = _scope(tmp_path, "t1")
    save_state(
        DreamState(
            agent_id="a1",
            next_due=datetime.now(UTC) - timedelta(hours=1),
            running=True,
            running_since=datetime.now(UTC),
        ),
        path / STATE_FILENAME,
    )
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        await scheduler.start()
        await asyncio.wait_for(runner.ran.wait(), timeout=5)
        assert runner.tenants == ["t1"]
    finally:
        await scheduler.stop()


async def test_run_now_all_known_scopes(tmp_path: Path) -> None:
    """An explicit all-scope run visits every known tenant in sorted order."""
    _scope(tmp_path, "t2")
    _scope(tmp_path, "t1")
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        reports = await scheduler.run_now()
        assert runner.tenants == ["t1", "t2"]
        assert [report.tenant_id for report in reports] == ["t1", "t2"]
    finally:
        await scheduler.stop()


async def test_run_now_single_scope(tmp_path: Path) -> None:
    """An explicit tenant run visits only that tenant."""
    _scope(tmp_path, "t1")
    _scope(tmp_path, "t2")
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        reports = await scheduler.run_now("t2")
        assert runner.tenants == ["t2"]
        assert reports[0].tenant_id == "t2"
    finally:
        await scheduler.stop()


async def test_run_now_invalid_tenant_raises(tmp_path: Path) -> None:
    """Invalid tenant ids fail validation before lease acquisition."""
    scheduler = _scheduler(tmp_path, StubRunner())
    with pytest.raises(ValueError):
        await scheduler.run_now("../escape")


async def test_run_now_without_lease_aborts(tmp_path: Path) -> None:
    """A non-holder returns one aborted report per requested scope."""
    _scope(tmp_path, "t1")
    _scope(tmp_path, "t2")
    holder = SchedulerLease(tmp_path / LOCK_FILENAME)
    assert holder.try_acquire() is True
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        reports = await scheduler.run_now()
        assert [report.tenant_id for report in reports] == ["t1", "t2"]
        assert all(report.aborted for report in reports)
        assert all(report.abort_reason == "lease held by another process" for report in reports)
        assert runner.tenants == []
    finally:
        await scheduler.stop()
        holder.release()


async def test_aborted_cycle_backs_off(tmp_path: Path) -> None:
    """An aborted cycle schedules the tenant at one quarter interval."""
    path = _scope(tmp_path, "t1")
    runner = StubRunner(aborted=True)
    scheduler = _scheduler(tmp_path, runner, failure_backoff_divisor=4)
    before = datetime.now(UTC)
    try:
        reports = await scheduler.run_now("t1")
        state = load_state(path / STATE_FILENAME, agent_id="a1")
        assert reports[0].aborted is True
        assert state.next_due is not None
        assert abs((state.next_due - (before + timedelta(hours=6))).total_seconds()) < 5
    finally:
        await scheduler.stop()


async def test_stop_persists_state_and_releases_lease(tmp_path: Path) -> None:
    """Stopping clears crash flags on disk and makes the lease available."""
    path = _scope(tmp_path, "t1")
    save_state(
        DreamState(
            agent_id="a1",
            next_due=datetime.now(UTC) + timedelta(hours=1),
            running=True,
            running_since=datetime.now(UTC),
        ),
        path / STATE_FILENAME,
    )
    scheduler = _scheduler(tmp_path, StubRunner())
    await scheduler.start()
    await asyncio.sleep(0)
    await scheduler.stop()

    state = load_state(path / STATE_FILENAME, agent_id="a1")
    assert state.running is False
    assert state.running_since is None
    next_lease = SchedulerLease(tmp_path / LOCK_FILENAME)
    try:
        assert next_lease.try_acquire() is True
    finally:
        next_lease.release()


async def test_scheduler_standby_takes_over(tmp_path: Path) -> None:
    """A standby scheduler takes over within one retry after the holder exits."""
    _scope(tmp_path, "t1", datetime.now(UTC) - timedelta(hours=1))
    holder = SchedulerLease(tmp_path / LOCK_FILENAME)
    assert holder.try_acquire() is True
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner, lease_retry_seconds=1)
    try:
        await scheduler.start()
        await asyncio.sleep(0)
        assert runner.tenants == []
        holder.release()
        await asyncio.wait_for(runner.ran.wait(), timeout=5)
        assert scheduler.lease_held is True
        assert runner.tenants == ["t1"]
    finally:
        await scheduler.stop()
        holder.release()


async def test_scheduler_visits_due_scopes(tmp_path: Path) -> None:
    """The loop runs only due tenants and persists an independent state per scope."""
    now = datetime.now(UTC)
    t1 = _scope(tmp_path, "t1", now - timedelta(hours=1))
    t2 = _scope(tmp_path, "t2", now + timedelta(hours=1))
    t3 = _scope(tmp_path, "t3")
    runner = StubRunner()
    scheduler = _scheduler(tmp_path, runner)
    try:
        await scheduler.start()
        await asyncio.wait_for(runner.ran.wait(), timeout=5)
        for _ in range(100):
            if (t3 / STATE_FILENAME).exists():
                break
            await asyncio.sleep(0.01)

        assert runner.tenants == ["t1"]
        assert (t1 / STATE_FILENAME).is_file()
        assert (t2 / STATE_FILENAME).is_file()
        assert (t3 / STATE_FILENAME).is_file()
        assert load_state(t3 / STATE_FILENAME, agent_id="a1").next_due is not None
    finally:
        await scheduler.stop()


async def test_removed_scope_does_not_busy_loop(tmp_path: Path) -> None:
    """A cached past-due scope whose directory is gone no longer drives the wake-up interval."""
    scheduler = _scheduler(tmp_path, StubRunner(), lease_retry_seconds=60)
    now = datetime.now(UTC)
    scheduler._states["gone"] = DreamState(agent_id="a1", next_due=now - timedelta(hours=1))

    assert scheduler._seconds_until_next_wake(now) == 60.0


async def test_stop_waits_for_in_flight_run_now(tmp_path: Path) -> None:
    """The lease is held until a running cycle finishes, and cached states are dropped."""
    _scope(tmp_path, "t1")
    release_cycle = asyncio.Event()

    class SlowRunner(StubRunner):
        async def run_cycle(self, state: DreamState) -> DreamCycleReport:
            self.ran.set()
            await release_cycle.wait()
            return await super().run_cycle(state)

    runner = SlowRunner()
    scheduler = _scheduler(tmp_path, runner)
    cycle = asyncio.create_task(scheduler.run_now("t1"))
    await asyncio.wait_for(runner.ran.wait(), timeout=5)

    stopping = asyncio.create_task(scheduler.stop())
    await asyncio.sleep(0.05)
    assert not stopping.done()
    assert scheduler.lease_held is True

    release_cycle.set()
    await asyncio.wait_for(asyncio.gather(cycle, stopping), timeout=5)
    assert scheduler.lease_held is False
    assert scheduler._states == {}


async def test_loop_and_run_now_drain_only_in_the_lease_holder(tmp_path: Path) -> None:
    """The drain hook runs on each wake of the lease-holding loop and after run_now; never without the lease."""
    _scope(tmp_path, "t1")
    drained = asyncio.Event()
    calls: list[str] = []

    async def drain() -> None:
        calls.append("drain")
        drained.set()

    registry = BrainRegistry(tmp_path, "a1")
    holder = DreamScheduler(
        lambda tenant_id: StubRunner(),
        registry,
        SchedulerLease(tmp_path / LOCK_FILENAME),
        config=DreamConfig(startup_jitter_seconds=0),
        drain=drain,
    )
    other = DreamScheduler(
        lambda tenant_id: StubRunner(),
        registry,
        SchedulerLease(tmp_path / LOCK_FILENAME),
        config=DreamConfig(startup_jitter_seconds=0),
        drain=drain,
    )
    try:
        await holder.start()
        await asyncio.wait_for(drained.wait(), timeout=5)
        assert calls == ["drain"]

        reports = await other.run_now("t1")
        assert reports[0].aborted
        assert calls == ["drain"]

        await holder.run_now("t1")
        assert calls == ["drain", "drain"]
    finally:
        await holder.stop()
        await other.stop()


async def test_drain_rechecks_the_lease_inside_the_cycle_lock(tmp_path: Path) -> None:
    """A drain waiting for the cycle lock does not run once stop() released the lease meanwhile."""
    calls: list[str] = []

    async def drain() -> None:
        calls.append("drain")

    scheduler = DreamScheduler(
        lambda tenant_id: StubRunner(),
        BrainRegistry(tmp_path, "a1"),
        SchedulerLease(tmp_path / LOCK_FILENAME),
        config=DreamConfig(startup_jitter_seconds=0),
        drain=drain,
    )
    assert scheduler._lease.try_acquire()
    async with scheduler._cycle_lock:
        waiting = asyncio.create_task(scheduler._run_drain())
        await asyncio.sleep(0)
        scheduler._lease.release()
    await waiting

    assert calls == []
