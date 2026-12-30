"""Lifecycle coverage for the target-agnostic ``SchedulerManager``."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

from parrot.scheduler import jobs
from parrot.scheduler.base import SchedulerManager, SchedulerUnavailableError
from parrot.scheduler.coordination import RedisFireCoordinator, manager_prefix
from parrot.scheduler.runstate import MemoryRunState, PostgresRunState, RedisRunState

pytestmark = pytest.mark.requires_apscheduler


@pytest.fixture
async def manager(scheduler_namespace: str):
    """Build and reliably unregister one isolated manager."""
    instance = SchedulerManager(registered_name=scheduler_namespace)
    yield instance
    await instance.stop_headless(wait=False)


async def test_init_registers_manager_and_service_resolver(manager: SchedulerManager, scheduler_namespace: str) -> None:
    """Construction registers the manager and the default service resolver."""
    assert jobs.get_manager(scheduler_namespace) is manager
    assert manager._resolvers["service"].kind == "service"
    assert manager.targets.get("missing") is None


async def test_redis_jobstore_keys_namespaced(
    manager: SchedulerManager,
    scheduler_namespace: str,
    scheduler_redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Redis jobstore uses only the manager's isolated prefix and configured DB."""
    monkeypatch.setattr("navconfig.config.get", lambda key: 15 if key == "SCHEDULER_REDIS_DB" else None)
    await manager.start_headless(use_redis=True, register_listeners=False)

    store = manager.scheduler._jobstores["redis"]
    prefix = manager_prefix(scheduler_namespace)
    assert store.jobs_key == f"{prefix}jobs"
    assert store.run_times_key == f"{prefix}run_times"
    assert store.redis.connection_pool.connection_kwargs["db"] == 15


async def test_coordinator_forced_redis_with_jobstore(
    manager: SchedulerManager,
    scheduler_namespace: str,
    scheduler_redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Redis jobstore forces a namespaced Redis fire coordinator."""
    monkeypatch.setattr("navconfig.config.get", lambda key: 15 if key == "SCHEDULER_REDIS_DB" else None)
    await manager.start_headless(use_redis=True, register_listeners=False, coordination="none")

    assert isinstance(manager._fire_coordinator, RedisFireCoordinator)
    assert manager._fire_coordinator._prefix == manager_prefix(scheduler_namespace)


async def test_run_state_for_backends(
    manager: SchedulerManager,
    scheduler_redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run-state routing requires live backing resources and preserves code memory."""
    with pytest.raises(SchedulerUnavailableError):
        manager._run_state_for("redis")
    with pytest.raises(SchedulerUnavailableError):
        manager._run_state_for("db")

    manager._pool = MagicMock()
    assert isinstance(manager._run_state_for("db"), PostgresRunState)
    assert isinstance(manager._run_state_for("code"), MemoryRunState)

    manager._pool = None  # headless start must not attempt a DB reload for this check
    monkeypatch.setattr("navconfig.config.get", lambda key: 15 if key == "SCHEDULER_REDIS_DB" else None)
    await manager.start_headless(use_redis=True, register_listeners=False)
    assert isinstance(manager._run_state_for("redis"), RedisRunState)


async def test_stop_headless_tolerates_no_start(manager: SchedulerManager, scheduler_namespace: str) -> None:
    """Stopping an unstarted manager is safe and removes its jobs registry entry."""
    await manager.stop_headless()
    with pytest.raises(LookupError):
        jobs.get_manager(scheduler_namespace)


def test_setup_registers_routes(manager: SchedulerManager, scheduler_namespace: str) -> None:
    """The base setup preserves all five legacy scheduler route registrations."""
    app = web.Application()
    manager.setup(app)

    routes = {route.resource.canonical for route in app.router.routes()}
    assert app[scheduler_namespace] is manager
    assert {
        "/api/v1/parrot/scheduler/schedules",
        "/api/v1/parrot/scheduler/schedules/{schedule_id}",
        "/api/v1/parrot/scheduler/schedules/{schedule_id}/last-result",
        "/api/v1/parrot/scheduler/callbacks",
        "/api/v1/parrot/scheduler/restart",
    } <= routes


async def test_restart_preserves_code_jobs(manager: SchedulerManager, monkeypatch: pytest.MonkeyPatch) -> None:
    """Restarting must not race asynchronous shutdown or discard code schedules."""
    from parrot.scheduler.manager import schedule, ScheduleType

    class Target:
        @schedule(ScheduleType.INTERVAL, minutes=5)
        async def run(self) -> str:
            return "ok"

    manager.register_object_schedules(Target(), "target")
    await manager.start_headless(coordination="none")
    monkeypatch.setattr(manager, "load_schedules_from_db", AsyncMock())
    await manager.restart_scheduler()
    assert manager.scheduler.running
    assert manager.scheduler.get_job("auto_target_run") is not None


async def test_stop_waits_for_success_finalization(manager: SchedulerManager) -> None:
    """Run-state and delivery writes finish before their resources are closed."""
    await manager.start_headless(coordination="none")
    pool = AsyncMock()
    manager._pool = pool
    manager._owns_pool = True
    finished = asyncio.Event()

    async def finalize() -> None:
        await asyncio.sleep(0)
        pool.close.assert_not_awaited()
        finished.set()

    task = asyncio.create_task(finalize())
    manager._pending_success_tasks.add(task)
    await manager.stop_headless(wait=True)
    assert finished.is_set()
    assert not manager.scheduler.running
    await task


class FakePool:
    """Stand-in for asyncdb's pgPool: ``acquire()`` only works once ``connect()`` has finished."""

    gate: asyncio.Event | None = None

    def __init__(self, dsn: str, failure: BaseException | None = None) -> None:
        self.dsn = dsn
        self.failure = failure
        self.connecting = asyncio.Event()
        self.connected = False
        self.close = AsyncMock()

    async def connect(self) -> "FakePool":
        self.connecting.set()
        if self.gate is not None:
            await self.gate.wait()
        await asyncio.sleep(0)
        if self.failure is not None:
            raise self.failure
        self.connected = True
        return self

    def acquire(self) -> str:
        assert self.connected, "pool published before connect() finished"
        return "connection"


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[FakePool]:
    """Replace ``AsyncPool`` in the manager module and record every constructed pool."""
    created: list[FakePool] = []
    failures: list[BaseException] = []

    def build(driver: str, *, dsn: str) -> FakePool:
        assert driver == "pg"
        created.append(FakePool(dsn, failures.pop(0) if failures else None))
        return created[-1]

    build.failures = failures
    monkeypatch.setattr("parrot.scheduler.base.AsyncPool", build)
    monkeypatch.setattr("parrot.scheduler.base.default_dsn", "postgres://default")
    return created


def fail_next_connect(error: BaseException) -> None:
    """Make the next pool built through the patched factory fail to connect."""
    from parrot.scheduler import base

    base.AsyncPool.failures.append(error)


async def test_lazy_pool_is_connected_shared_and_closed(manager: SchedulerManager, pools: list[FakePool]) -> None:
    """Simultaneous callers get one connected pool, which the manager owns and closes."""
    first, second = await asyncio.gather(manager._get_connection_pool(), manager._get_connection_pool())

    assert first is second
    assert pools == [first]
    assert first.dsn == "postgres://default"
    assert first.acquire() == "connection"
    await manager.stop_headless()
    first.close.assert_awaited_once()
    assert manager._pool is None
    assert manager._owns_pool is False


async def test_start_headless_connects_owned_pool(
    manager: SchedulerManager, pools: list[FakePool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Headless startup uses the given DSN and publishes a pool that supports acquire()."""
    monkeypatch.setattr(manager, "load_schedules_from_db", AsyncMock())
    await manager.start_headless(dsn="postgres://headless", coordination="none")

    (pool,) = pools
    assert pool.dsn == "postgres://headless"
    assert manager._pool is pool
    assert pool.acquire() == "connection"
    await manager.stop_headless()
    pool.close.assert_awaited_once()


async def test_failed_connect_can_be_retried(manager: SchedulerManager, pools: list[FakePool]) -> None:
    """A connection failure reaches the caller, publishes nothing and allows another attempt."""
    fail_next_connect(OSError("refused"))
    with pytest.raises(OSError, match="refused"):
        await manager._get_connection_pool()
    assert manager._pool is None
    assert manager._owns_pool is False

    pool = await manager._get_connection_pool()
    assert pool is pools[1]
    assert pool.acquire() == "connection"


async def test_failed_headless_connect_can_be_retried(
    manager: SchedulerManager, pools: list[FakePool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed headless start leaves no half-built pool behind."""
    monkeypatch.setattr(manager, "load_schedules_from_db", AsyncMock())
    fail_next_connect(OSError("refused"))
    with pytest.raises(OSError, match="refused"):
        await manager.start_headless(dsn="postgres://headless", coordination="none")
    assert manager._pool is None

    await manager.start_headless(dsn="postgres://headless", coordination="none")
    assert manager._pool is pools[1]


async def test_stop_during_connect_closes_the_new_pool(
    manager: SchedulerManager, pools: list[FakePool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shutdown waits for an in-flight connect instead of leaking its pool."""
    gate = asyncio.Event()
    monkeypatch.setattr(FakePool, "gate", gate)
    opening = asyncio.create_task(manager._get_connection_pool())
    await asyncio.sleep(0)
    await pools[0].connecting.wait()
    stopping = asyncio.create_task(manager.stop_headless())
    await asyncio.sleep(0)
    assert not stopping.done()
    gate.set()
    await asyncio.gather(opening, stopping)

    pools[0].close.assert_awaited_once()
    assert manager._pool is None


async def test_borrowed_pools_are_not_closed(manager: SchedulerManager, pools: list[FakePool]) -> None:
    """An app ``agentdb`` pool takes precedence over the default and survives shutdown."""
    borrowed = MagicMock(close=AsyncMock())
    manager.app = {"agentdb": borrowed}

    assert await manager._get_connection_pool() is borrowed
    await manager.stop_headless()
    borrowed.close.assert_not_awaited()
    assert pools == []


async def test_on_startup_replaces_owned_pool_without_owning_the_injected_one(
    manager: SchedulerManager, pools: list[FakePool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An injected pool closes the earlier owned one and is itself left open."""
    monkeypatch.setattr(manager, "start_headless", AsyncMock())
    owned = await manager._get_connection_pool()
    injected = MagicMock(close=AsyncMock())

    await manager.on_startup({}, injected)
    owned.close.assert_awaited_once()
    assert await manager._get_connection_pool() is injected
    await manager.stop_headless()
    injected.close.assert_not_awaited()


async def test_failed_schedule_load_unwinds_startup(
    manager: SchedulerManager, scheduler_namespace: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A load timeout closes the owned pool, stops the scheduler and allows a retry."""
    pool = AsyncMock()
    monkeypatch.setattr("parrot.scheduler.base.AsyncPool", MagicMock(return_value=pool))
    load = AsyncMock(side_effect=[TimeoutError("load timed out"), None])
    monkeypatch.setattr(manager, "load_schedules_from_db", load)

    with pytest.raises(TimeoutError, match="load timed out"):
        await manager.start_headless(dsn="postgres://fake", register_listeners=False)
    await asyncio.sleep(0)

    pool.close.assert_awaited_once()
    assert manager._pool is None
    assert not manager.scheduler.running
    assert jobs.get_manager(scheduler_namespace) is manager

    await manager.start_headless(dsn="postgres://fake", register_listeners=False)
    assert manager.scheduler.running
    assert load.await_count == 2
