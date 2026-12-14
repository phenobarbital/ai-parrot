"""Process-local object schedules (FEAT-1027 TASK-6419)."""

import asyncio
from datetime import datetime, timezone

import pytest

from parrot.scheduler.base import SchedulerManager, ScheduleType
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
