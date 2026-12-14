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


class TestDatasetRefreshScheduler:
    """Real aiohttp lifecycle order and scheduler ownership."""

    @pytest.mark.asyncio
    async def test_install_orders_real_application_hooks(self) -> None:
        """The scheduler starts first and the adapter stops first."""
        # Create a real web.Application
        app = web.Application()

        # Create a mock service
        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        manager = SchedulerManager()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        # Install the adapter
        scheduler.install(app)

        # Verify the service is stored in the app
        assert "dataset_refresh_scheduler" in app
        assert app["dataset_refresh_scheduler"] is scheduler

        # Verify hooks are registered
        assert "on_startup" in app
        assert "on_cleanup" in app

        # The adapter's shutdown should be first (prepended)
        assert app["on_cleanup"][0] is scheduler._shutdown

        # The scheduler's setup should be registered
        assert "on_startup" in app
        assert len(app["on_startup"]) == 1

        # Start the scheduler
        app = manager.setup(app)

        # Verify the job is registered
        assert scheduler._registered
        assert scheduler._job_id is not None
        jobs = manager.scheduler.get_jobs(job_ids=[scheduler._job_id])
        assert len(jobs) == 1
        assert jobs[0].executor == "local"

        # Verify the service is accessible
        assert app["dataset_refresh_scheduler"] is scheduler

    @pytest.mark.asyncio
    async def test_install_rejects_wrong_app(self) -> None:
        """Install must fail if the scheduler is not on the given app."""
        app1 = web.Application()
        app2 = web.Application()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        manager = SchedulerManager()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        # Install on app1
        scheduler.install(app1)

        # Try to install on app2 (wrong app)
        with pytest.raises(RuntimeError, match="can only be installed on the scheduler's app"):
            scheduler.install(app2)

    @pytest.mark.asyncio
    async def test_start_rejects_uninstalled_scheduler(self) -> None:
        """Start must fail if the scheduler is not installed on an application."""

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        manager = SchedulerManager()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        # Try to start without install
        with pytest.raises(RuntimeError, match="Cannot start: scheduler is not installed on an application"):
            await scheduler.start()

    @pytest.mark.asyncio
    async def test_start_idempotent(self) -> None:
        """Start can be called multiple times without error."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler.install(app)
        app = manager.setup(app)

        # Start once
        await scheduler.start()
        assert scheduler._registered

        # Start again (should be idempotent)
        await scheduler.start()
        assert scheduler._registered

    @pytest.mark.asyncio
    async def test_start_rejects_job_id_collision(self) -> None:
        """Start must fail if a job with the same ID already exists."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler1 = DatasetRefreshScheduler(service, manager, name="test_adapter")
        scheduler2 = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler1.install(app)
        app = manager.setup(app)

        # Register the first scheduler's job
        await scheduler1.start()
        job_id = scheduler1._job_id

        # Verify the first scheduler is registered
        assert scheduler1._registered
        assert scheduler1._job_id == job_id

        # Try to start the second scheduler (should collide)
        with pytest.raises(RuntimeError, match="Job-ID collision"):
            await scheduler2.start()

        # Verify the first scheduler is still registered and the second is not
        assert scheduler1._registered
        assert scheduler2._registered is False

    @pytest.mark.asyncio
    async def test_start_rejects_wrong_registration_count(self) -> None:
        """Start must fail if the registration count is not exactly one."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        # Manually register 2 jobs (should fail)
        manager.register_object_schedules(scheduler, "test_adapter", coordinated=False)
        manager.register_object_schedules(scheduler, "test_adapter", coordinated=False)

        scheduler.install(app)
        app = manager.setup(app)

        with pytest.raises(RuntimeError, match="Expected exactly 1 job to be registered"):
            await scheduler.start()

        # Verify no jobs were registered
        assert scheduler._registered is False
        assert scheduler._job_id is None

    @pytest.mark.asyncio
    async def test_stop_idempotent(self) -> None:
        """Stop can be called multiple times without error."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler.install(app)
        app = manager.setup(app)
        await scheduler.start()

        # Stop once
        await scheduler.stop()
        assert not scheduler._registered

        # Stop again (should be idempotent)
        await scheduler.stop()
        assert not scheduler._registered

    @pytest.mark.asyncio
    async def test_stop_tolerates_stopped_scheduler(self) -> None:
        """Stop must tolerate a stopped scheduler."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler.install(app)
        app = manager.setup(app)
        await scheduler.start()

        # Stop the scheduler
        manager.scheduler.shutdown(wait=False)

        # Stop should still work (tolerates stopped scheduler)
        await scheduler.stop()
        assert not scheduler._registered

    @pytest.mark.asyncio
    async def test_stop_tolerates_missing_job(self) -> None:
        """Stop must tolerate a missing job."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler.install(app)
        app = manager.setup(app)
        await scheduler.start()

        # Remove the job manually
        if scheduler._job_id:
            manager.scheduler.remove_job(scheduler._job_id)

        # Stop should still work (tolerates missing job)
        await scheduler.stop()
        assert not scheduler._registered

    @pytest.mark.asyncio
    async def test_refresh_due_calls_service(self) -> None:
        """The refresh_due method should call the service's run_due method."""
        app = web.Application()
        manager = SchedulerManager()

        service_run_due_called = asyncio.Event()

        class MockService:
            async def run_due(self) -> None:
                service_run_due_called.set()

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        scheduler.install(app)
        app = manager.setup(app)
        await scheduler.start()

        # Trigger the refresh_due method
        await scheduler.refresh_due()

        # Verify the service was called
        assert service_run_due_called.is_set()

    @pytest.mark.asyncio
    async def test_headless_start_stop(self) -> None:
        """Start/stop should work in headless mode without an app."""
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")

        # Start in headless mode
        await manager.start_headless()
        # In headless mode, we can't use the app check, so we need to bypass it
        # by setting the app directly
        scheduler.scheduler.app = manager.app
        await scheduler.start()
        assert scheduler._registered

        # Stop in headless mode
        await scheduler.stop()
        await manager.stop_headless()
        assert not scheduler._registered

    @pytest.mark.asyncio
    async def test_dynamic_bindings(self) -> None:
        """Multiple adapters can be installed with different names."""
        app = web.Application()
        manager = SchedulerManager()

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        scheduler1 = DatasetRefreshScheduler(service, manager, name="adapter1")
        scheduler2 = DatasetRefreshScheduler(service, manager, name="adapter2")

        scheduler1.install(app)
        scheduler2.install(app)
        app = manager.setup(app)

        # Start both adapters
        await scheduler1.start()
        await scheduler2.start()

        # Verify both are registered
        assert scheduler1._registered
        assert scheduler2._registered
        assert scheduler1._job_id != scheduler2._job_id

        # Verify both jobs exist by checking all jobs
        all_jobs = manager.scheduler.get_jobs()
        job_ids = {job.id for job in all_jobs}
        assert scheduler1._job_id in job_ids
        assert scheduler2._job_id in job_ids

        # Stop both adapters
        await scheduler1.stop()
        await scheduler2.stop()

        # Verify both are unregistered
        assert not scheduler1._registered
        assert not scheduler2._registered

    @pytest.mark.asyncio
    async def test_no_constructor_tasks(self) -> None:
        """The constructor should not perform any async operations."""

        class MockService:
            async def run_due(self) -> None:
                pass

            async def close(self) -> None:
                pass

        service = MockService()
        manager = SchedulerManager()

        # Constructor should not await anything
        scheduler = DatasetRefreshScheduler(service, manager, name="test_adapter")
        assert scheduler._registered is False
        assert scheduler._job_id is None
