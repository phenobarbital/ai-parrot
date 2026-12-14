"""Process-local object schedules (FEAT-1027 TASK-6419)."""

import asyncio
from datetime import datetime, timezone

import pytest
from aiohttp import web

from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler
from parrot.scheduler.manager import schedule


class DenyAllCoordinator:
    """Coordinator that denies every fire claim, like a cluster where another worker won."""

    worker_id = "deny-all"

    def __init__(self) -> None:
        self.claims: list[str] = []

    async def claim(self, job_id: str, run_time: datetime) -> bool:
        self.claims.append(job_id)
        return False

    async def try_acquire_running(self, schedule_id: str) -> bool:
        return True

    async def release_running(self, schedule_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _make_target(event: asyncio.Event):
    """Build an object with one interval-scheduled coroutine that sets ``event``."""

    class Target:
        @schedule(schedule_type=ScheduleType.INTERVAL, hours=1)
        async def tick(self) -> None:
            event.set()

    return Target()


def _make_manager() -> SchedulerManager:
    return SchedulerManager()


class _Daily:
    """Two scheduled methods used by the removal tests."""

    @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
    async def task1(self) -> None:
        return None

    @schedule(schedule_type=ScheduleType.WEEKLY, day_of_week="mon", hour=0, minute=0)
    async def task2(self) -> None:
        return None


class TestProcessLocalSchedules:
    """Exercise the actual executor routing and owned removal."""

    def test_default_registration_stays_coordinated(self) -> None:
        """Default jobs keep the coordinated executor."""
        manager = _make_manager()
        assert manager.register_object_schedules(_Daily(), "obj") == 2
        executors = {job.executor for job in manager.scheduler.get_jobs()}
        assert executors == {"default"}

    def test_uncoordinated_registration_uses_local_executor(self) -> None:
        """coordinated=False must actually register (jobstore exists) on the local executor."""
        manager = _make_manager()
        assert manager.register_object_schedules(_Daily(), "obj", coordinated=False) == 2
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 2
        assert {job.executor for job in jobs} == {"local"}
        assert set(manager._code_jobs) == {"auto_obj_task1", "auto_obj_task2"}

    @pytest.mark.asyncio
    async def test_local_job_fires_while_default_job_is_denied(self) -> None:
        """A denied claim never runs a default job but never blocks a local one."""
        manager = _make_manager()
        coordinator = DenyAllCoordinator()
        manager.scheduler._lookup_executor("default").set_coordinator(coordinator)

        coordinated_fired = asyncio.Event()
        local_fired = asyncio.Event()
        assert manager.register_object_schedules(_make_target(coordinated_fired), "coordinated") == 1
        assert manager.register_object_schedules(_make_target(local_fired), "local", coordinated=False) == 1

        manager.scheduler.start()
        try:
            now = datetime.now(timezone.utc)
            for job in manager.scheduler.get_jobs():
                job.modify(next_run_time=now)
            manager.scheduler.wakeup()
            await asyncio.wait_for(local_fired.wait(), timeout=5)
            await asyncio.sleep(0.2)
            assert not coordinated_fired.is_set()
            assert coordinator.claims == ["auto_coordinated_tick"]
        finally:
            manager.scheduler.shutdown(wait=False)

    def test_unregister_removes_only_owned_jobs(self) -> None:
        """Unregister removes the named object's records and jobs, nothing else."""
        manager = _make_manager()
        manager.register_object_schedules(_Daily(), "one", coordinated=False)
        manager.register_object_schedules(_Daily(), "two", coordinated=False)

        assert manager.unregister_object_schedules("one") == 2

        assert {job.id for job in manager.scheduler.get_jobs()} == {"auto_two_task1", "auto_two_task2"}
        assert set(manager._code_jobs) == {"auto_two_task1", "auto_two_task2"}

    def test_unregister_does_not_match_overlapping_name_prefix(self) -> None:
        """Target "a" must not remove target "a.b" even though job names share a prefix."""
        manager = _make_manager()
        manager.register_object_schedules(_Daily(), "a", coordinated=False)
        manager.register_object_schedules(_Daily(), "a.b", coordinated=False)

        assert manager.unregister_object_schedules("a") == 2

        assert {job.id for job in manager.scheduler.get_jobs()} == {"auto_a.b_task1", "auto_a.b_task2"}
        assert {record.target_name for record in manager._code_jobs.values()} == {"a.b"}

    def test_unregister_is_repeatable_and_tolerates_missing_jobs(self) -> None:
        """A job already gone from the scheduler, or a second call, is not an error."""
        manager = _make_manager()
        manager.register_object_schedules(_Daily(), "obj", coordinated=False)
        manager.scheduler.remove_job("auto_obj_task1")

        assert manager.unregister_object_schedules("obj") == 2
        assert manager.unregister_object_schedules("obj") == 0
        assert manager._code_jobs == {}

    @pytest.mark.asyncio
    async def test_unregister_tolerates_stopped_scheduler(self) -> None:
        """Removal after scheduler shutdown must not raise."""
        manager = _make_manager()
        manager.register_object_schedules(_Daily(), "obj", coordinated=False)
        manager.scheduler.start()
        manager.scheduler.shutdown(wait=False)

        assert manager.unregister_object_schedules("obj") == 2
        assert manager._code_jobs == {}


class _RecordingService:
    """Stand-in for DatasetRefreshService that records the adapter's calls."""

    def __init__(self, events: list[str] | None = None) -> None:
        self.events = events if events is not None else []
        self.polls = 0
        self.closed = 0

    async def run_due(self) -> None:
        self.polls += 1

    async def close(self) -> None:
        self.closed += 1
        self.events.append("adapter-stop")


def _job_id(name: str) -> str:
    return f"auto_{name}_refresh_due"


async def _started_manager() -> SchedulerManager:
    manager = SchedulerManager()
    manager.scheduler.start()
    return manager


class TestDatasetRefreshScheduler:
    """Real aiohttp lifecycle order and scheduler ownership."""

    @pytest.mark.asyncio
    async def test_install_orders_real_application_hooks(self) -> None:
        """The scheduler starts first and the adapter stops first, on a real aiohttp lifecycle."""
        events: list[str] = []
        manager = SchedulerManager()
        app = web.Application()
        manager.app = app  # what scheduler.setup(app) records

        async def scheduler_start(_app: web.Application) -> None:
            manager.scheduler.start()
            events.append("scheduler-start")

        async def scheduler_stop(_app: web.Application) -> None:
            events.append("scheduler-stop")
            manager.scheduler.shutdown(wait=False)

        app.on_startup.append(scheduler_start)
        app.on_shutdown.append(scheduler_stop)
        service = _RecordingService(events)
        adapter = DatasetRefreshScheduler(service, manager, name="orders")
        adapter.install(app)
        assert not app.cleanup_ctx

        runner = web.AppRunner(app)
        await runner.setup()
        try:
            job = manager.scheduler.get_job(_job_id("orders"))
            assert job is not None
            assert job.executor == "local"
            assert set(manager._code_jobs) == {_job_id("orders")}
        finally:
            await runner.cleanup()

        assert events == ["scheduler-start", "adapter-stop", "scheduler-stop"]
        assert service.closed == 1
        assert manager._code_jobs == {}

    @pytest.mark.asyncio
    async def test_install_rejects_scheduler_not_set_up_on_app(self) -> None:
        """install() before scheduler.setup(app), or on another app, fails and adds no hook."""
        manager = SchedulerManager()
        app = web.Application()
        startup, shutdown = len(app.on_startup), len(app.on_shutdown)
        adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="early")
        with pytest.raises(RuntimeError, match="setup"):
            adapter.install(app)
        manager.app = web.Application()
        with pytest.raises(RuntimeError, match="setup"):
            adapter.install(app)
        assert (len(app.on_startup), len(app.on_shutdown)) == (startup, shutdown)

    @pytest.mark.asyncio
    async def test_install_is_idempotent_per_app_and_rejects_a_second_app(self) -> None:
        """Duplicate installation on one app adds hooks once; a second app is refused."""
        manager = SchedulerManager()
        app = web.Application()
        manager.app = app
        startup, shutdown = len(app.on_startup), len(app.on_shutdown)
        adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="dup")
        adapter.install(app)
        adapter.install(app)
        assert len(app.on_startup) == startup + 1
        assert len(app.on_shutdown) == shutdown + 1
        other = web.Application()
        manager.app = other
        with pytest.raises(RuntimeError, match="another application"):
            adapter.install(other)

    @pytest.mark.asyncio
    async def test_start_requires_a_running_scheduler(self) -> None:
        """A scheduler that has not started is rejected and nothing is registered."""
        manager = SchedulerManager()
        adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="idle")
        with pytest.raises(RuntimeError, match="running"):
            await adapter.start()
        assert manager._code_jobs == {}

    @pytest.mark.asyncio
    async def test_headless_start_and_stop_are_idempotent(self) -> None:
        """Without any aiohttp app, repeated start/stop keep exactly one owned job."""
        manager = await _started_manager()
        service = _RecordingService()
        adapter = DatasetRefreshScheduler(service, manager, name="headless")
        try:
            await adapter.start()
            await adapter.start()
            assert [job.id for job in manager.scheduler.get_jobs()] == [_job_id("headless")]
            await adapter.stop()
            await adapter.stop()
            assert manager.scheduler.get_jobs() == []
            assert manager._code_jobs == {}
            assert manager.scheduler.running  # the borrowed scheduler is left running
        finally:
            manager.scheduler.shutdown(wait=False)

    @pytest.mark.asyncio
    async def test_start_rejects_job_id_collision_without_replacing_it(self) -> None:
        """A foreign job with the stable id survives start() and stop() untouched."""
        manager = await _started_manager()
        try:
            foreign = manager.scheduler.add_job(
                lambda: None, trigger="interval", hours=1, id=_job_id("clash"), name="foreign"
            )
            adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="clash")
            with pytest.raises(RuntimeError, match="already registered"):
                await adapter.start()
            await adapter.stop()
            survivor = manager.scheduler.get_job(_job_id("clash"))
            assert survivor is not None
            assert survivor.name == foreign.name == "foreign"
        finally:
            manager.scheduler.shutdown(wait=False)

    @pytest.mark.asyncio
    async def test_start_cleans_up_a_wrong_registration_count(self) -> None:
        """If registration reports a count other than one, the owned job is removed again."""
        manager = await _started_manager()
        try:
            real = manager.register_object_schedules

            def two_jobs(obj, name, *, coordinated=True) -> int:
                real(obj, name, coordinated=coordinated)
                return 2

            manager.register_object_schedules = two_jobs  # type: ignore[method-assign]
            adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="count")
            with pytest.raises(RuntimeError, match="exactly one"):
                await adapter.start()
            assert manager.scheduler.get_jobs() == []
            assert manager._code_jobs == {}

            manager.register_object_schedules = lambda *a, **k: 0  # type: ignore[method-assign]
            with pytest.raises(RuntimeError, match="exactly one"):
                await adapter.start()
        finally:
            manager.scheduler.shutdown(wait=False)

    @pytest.mark.asyncio
    async def test_unrelated_jobs_survive_start_and_stop(self) -> None:
        """The adapter removes only its own job."""
        manager = await _started_manager()
        try:
            manager.register_object_schedules(_Daily(), "other", coordinated=False)
            adapter = DatasetRefreshScheduler(_RecordingService(), manager, name="mine")
            await adapter.start()
            await adapter.stop()
            assert set(manager._code_jobs) == {"auto_other_task1", "auto_other_task2"}
            assert {job.id for job in manager.scheduler.get_jobs()} == {"auto_other_task1", "auto_other_task2"}
        finally:
            manager.scheduler.shutdown(wait=False)

    @pytest.mark.asyncio
    async def test_stop_tolerates_a_scheduler_that_already_stopped(self) -> None:
        """Shutdown order races are fine: stop() still drains the service."""
        manager = await _started_manager()
        service = _RecordingService()
        adapter = DatasetRefreshScheduler(service, manager, name="late")
        await adapter.start()
        manager.scheduler.shutdown(wait=False)
        await adapter.stop()
        assert service.closed == 1
        assert manager._code_jobs == {}

    @pytest.mark.asyncio
    async def test_stop_without_start_still_drains_the_service(self) -> None:
        """A partially started adapter closes the service and removes nothing."""
        manager = SchedulerManager()
        service = _RecordingService()
        adapter = DatasetRefreshScheduler(service, manager, name="never")
        await adapter.stop()
        assert service.closed == 1

    @pytest.mark.asyncio
    async def test_polling_delegates_to_the_service_and_constructor_starts_no_task(self) -> None:
        """refresh_due only calls run_due; building the adapter creates no background task."""
        before = set(asyncio.all_tasks())
        service = _RecordingService()
        adapter = DatasetRefreshScheduler(service, SchedulerManager(), name="poll")
        assert set(asyncio.all_tasks()) == before
        for _ in range(4):
            await adapter.refresh_due()
        assert service.polls == 4
