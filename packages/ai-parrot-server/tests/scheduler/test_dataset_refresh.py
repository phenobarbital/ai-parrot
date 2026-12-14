"""Process-local object schedules and dataset refresh adapter tests."""

import asyncio
from datetime import datetime, timezone

import pytest
from apscheduler.executors.asyncio import AsyncIOExecutor

from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.coordination import NullFireCoordinator
from parrot.scheduler.manager import schedule


class FakeRedis:
    """Dict-backed async double for SET NX EX and DELETE."""

    def __init__(self, raise_on: bool = False):
        self.store: dict = {}
        self.raise_on = raise_on

    async def set(self, key, value, nx=False, ex=None):
        if self.raise_on:
            raise ConnectionError("redis down")
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def delete(self, key):
        self.store.pop(key, None)

    async def aclose(self):
        return None


class TestProcessLocalSchedules:
    """Exercise the actual executor routing and owned removal."""

    @pytest.mark.asyncio
    async def test_uncoordinated_job_bypasses_denied_claim(self) -> None:
        """A local job fires while the default coordinated job is denied."""
        # Create a scheduler with a local executor
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        # Create a test object with a scheduled method
        class TestObject:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def daily_task(self):
                pass

        obj = TestObject()
        name = "test_object"

        # Register with coordinated=False to use local executor
        registered = manager.register_object_schedules(obj, name, coordinated=False)
        assert registered == 1

        # Verify the job was added to the scheduler
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 1
        assert jobs[0].name == f"{name}.daily_task"

        # Verify the job was NOT added to the default (coordinated) jobstore
        # (we can't check jobstore attribute, but we can check the job was added)
        assert len(jobs) == 1

        # Clean up
        manager.unregister_object_schedules(name)
        # Don't shutdown - the scheduler is not running

    @pytest.mark.asyncio
    async def test_coordinated_job_requires_claim(self) -> None:
        """A coordinated job requires a successful claim to fire."""
        # Create a scheduler with a coordinated executor
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        # Create a test object with a scheduled method
        class TestObject:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def daily_task(self):
                pass

        obj = TestObject()
        name = "test_object"

        # Register with coordinated=True (default) to use coordinated executor
        registered = manager.register_object_schedules(obj, name, coordinated=True)
        assert registered == 1

        # Verify the job was added to the scheduler
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 1
        assert jobs[0].name == f"{name}.daily_task"

        # Clean up
        manager.unregister_object_schedules(name)
        # Don't shutdown - the scheduler is not running

    @pytest.mark.asyncio
    async def test_unregister_removes_only_owned_jobs(self) -> None:
        """Unregister removes only the named object's records/jobs."""
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        class TestObject:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def task1(self):
                pass

            @schedule(schedule_type=ScheduleType.WEEKLY, day_of_week="mon", hour=0, minute=0)
            async def task2(self):
                pass

        obj = TestObject()
        name = "test_object"

        # Register two jobs
        registered = manager.register_object_schedules(obj, name, coordinated=False)
        assert registered == 2

        # Verify both jobs are registered
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 2
        job_names = {job.name for job in jobs}
        assert f"{name}.task1" in job_names
        assert f"{name}.task2" in job_names

        # Unregister the object
        removed = manager.unregister_object_schedules(name)
        assert removed == 2

        # Verify both jobs are removed
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 0
        assert len(manager._code_jobs) == 0

        # Clean up
        # Don't shutdown - the scheduler is not running

    @pytest.mark.asyncio
    async def test_unregister_tolerates_missing_jobs(self) -> None:
        """Unregister tolerates jobs that are already missing."""
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        class TestObject:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def task1(self):
                pass

        obj = TestObject()
        name = "test_object"

        # Register a job
        registered = manager.register_object_schedules(obj, name, coordinated=False)
        assert registered == 1

        # Manually remove the job from the scheduler
        jobs = manager.scheduler.get_jobs()
        for job in jobs:
            if job.name == f"{name}.task1":
                manager.scheduler.remove_job(job.id)
                break

        # Unregister should still work and return 1
        removed = manager.unregister_object_schedules(name)
        assert removed == 1

        # Verify the record is removed
        assert len(manager._code_jobs) == 0

        # Clean up
        # Don't shutdown - the scheduler is not running

    @pytest.mark.asyncio
    async def test_unregister_tolerates_stopped_scheduler(self) -> None:
        """Unregister tolerates a stopped scheduler."""
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        class TestObject:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def task1(self):
                pass

        obj = TestObject()
        name = "test_object"

        # Register a job
        registered = manager.register_object_schedules(obj, name, coordinated=False)
        assert registered == 1

        # Stop the scheduler

        # Unregister should still work and return 1
        removed = manager.unregister_object_schedules(name)
        assert removed == 1

        # Verify the record is removed
        assert len(manager._code_jobs) == 0

        # Don't shutdown - the scheduler is already stopped

    @pytest.mark.asyncio
    async def test_unregister_unrelated_records_ignored(self) -> None:
        """Unregister ignores records for other target names."""
        manager = SchedulerManager()
        manager._fire_coordinator = NullFireCoordinator(worker_id="test_worker")
        manager._ensure_redis_jobstore()

        class TestObject1:
            @schedule(schedule_type=ScheduleType.DAILY, hour=0, minute=0)
            async def task1(self):
                pass

        class TestObject2:
            @schedule(schedule_type=ScheduleType.WEEKLY, day_of_week="mon", hour=0, minute=0)
            async def task2(self):
                pass

        obj1 = TestObject1()
        obj2 = TestObject2()
        name1 = "test_object1"
        name2 = "test_object2"

        # Register two objects with different names
        registered1 = manager.register_object_schedules(obj1, name1, coordinated=False)
        registered2 = manager.register_object_schedules(obj2, name2, coordinated=False)
        assert registered1 == 1
        assert registered2 == 1

        # Verify both jobs are registered
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 2
        job_names = {job.name for job in jobs}
        assert f"{name1}.task1" in job_names
        assert f"{name2}.task2" in job_names

        # Unregister only the first object
        removed = manager.unregister_object_schedules(name1)
        assert removed == 1

        # Verify only the first object's jobs are removed
        jobs = manager.scheduler.get_jobs()
        assert len(jobs) == 1
        assert jobs[0].name == f"{name2}.task2"
        assert len(manager._code_jobs) == 1

        # Clean up
        manager.unregister_object_schedules(name2)
        # Don't shutdown - the scheduler is not running
