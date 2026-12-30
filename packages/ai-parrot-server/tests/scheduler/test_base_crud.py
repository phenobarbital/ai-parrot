"""CRUD coverage for the target-agnostic scheduler backends."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from apscheduler.jobstores.memory import MemoryJobStore

from parrot.scheduler import jobs
from parrot.scheduler import base as base_module
from parrot.scheduler.base import NotEditableError, SchedulerManager
from parrot.scheduler.models import JobDefinition, utcnow
from parrot.scheduler.runstate import MemoryRunState
from parrot.scheduler.sanitize import SchedulerConfigError


class Service:
    """Small target used to prove registry-backed validation."""

    async def run(self, prompt: str | None = None) -> str:
        """Return the provided prompt."""
        return prompt or "ok"


class _Connection:
    """Minimal asyncdb connection used by database creation tests."""

    async def transaction(self) -> None:
        """Begin the fake transaction."""

    async def commit(self) -> None:
        """Commit the fake transaction."""

    async def rollback(self) -> None:
        """Roll back the fake transaction."""


class _Acquire:
    """Yield the configured fake connection."""

    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Connection:
        """Return the fake connection."""
        return self.conn

    async def __aexit__(self, *_args: object) -> bool:
        """Propagate managed-operation failures."""
        return False


class _Pool:
    """Return one connection for every acquisition."""

    def __init__(self) -> None:
        self.conn = _Connection()

    async def acquire(self) -> _Acquire:
        """Acquire the fake connection."""
        return _Acquire(self.conn)


class _ServiceSchedule:
    """Database model double with observable compensation calls."""

    Meta = SimpleNamespace(connection=None)
    last: "_ServiceSchedule | None" = None
    update_error: BaseException | None = None
    delete_error: Exception | None = None

    def __init__(self, definition: JobDefinition) -> None:
        self.schedule_id = uuid.UUID(definition.schedule_id)
        self.next_run = None
        self.updated_at = None
        self.deleted = False

    @classmethod
    def from_definition(cls, definition: JobDefinition) -> "_ServiceSchedule":
        """Create and retain a row double for assertions."""
        cls.last = cls(definition)
        return cls.last

    async def save(self, *, _connection: Any = None) -> None:
        """Represent successful initial persistence."""

    async def update(self, *, _connection: Any = None) -> None:
        """Raise the configured next-run persistence failure."""
        if self.update_error is not None:
            raise self.update_error

    async def delete(self, *, _connection: Any = None) -> None:
        """Record compensation before raising any cleanup failure."""
        self.deleted = True
        if self.delete_error is not None:
            raise self.delete_error


@pytest.fixture
async def memory_manager(scheduler_namespace: str):
    """Create a manager with isolated in-memory default and Redis stores."""
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager.scheduler.add_jobstore(MemoryJobStore(), alias="redis")
    manager._redis_client = SimpleNamespace()
    manager._memory_state = MemoryRunState()
    manager._run_state_for = lambda backend: manager._memory_state  # type: ignore[method-assign]
    manager.register_target("service", Service(), methods=["run"])
    yield manager
    await manager.stop_headless(wait=False)


async def test_add_redis_schedule_has_data_only_kwargs(memory_manager: SchedulerManager) -> None:
    """Redis definitions are stored entirely in the versioned job kwargs."""
    definition = await memory_manager.add_schedule(
        "service", "service", "interval", {"minutes": 5}, backend="redis", method_name="run"
    )

    job = memory_manager.scheduler.get_job(definition.schedule_id, jobstore="redis")
    assert job is not None
    assert set(job.kwargs) == {"manager_name", "schedule_id", "definition_version", "definition"}
    assert job.kwargs["definition"]["backend"] == "redis"


async def test_add_redis_rejects_success_callback(memory_manager: SchedulerManager) -> None:
    """Redis jobs cannot persist arbitrary callbacks."""
    with pytest.raises(ValueError, match="success_callback"):
        await memory_manager.add_schedule(
            "service",
            "service",
            "interval",
            {"minutes": 5},
            backend="redis",
            method_name="run",
            success_callback=lambda: None,
        )


async def test_add_redis_without_jobstore_fails_closed(scheduler_namespace: str) -> None:
    """Explicit Redis requests never silently fall back to the DB backend."""
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager.register_target("service", Service(), methods=["run"])
    try:
        with pytest.raises(SchedulerConfigError, match="Redis backend"):
            await manager.add_schedule("service", "service", "interval", {"minutes": 5}, backend="redis")
    finally:
        await manager.stop_headless(wait=False)


@pytest.fixture
def database_manager(monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str) -> SchedulerManager:
    """Create a manager whose database model and owner stamp are isolated doubles."""
    _ServiceSchedule.last = None
    _ServiceSchedule.update_error = None
    _ServiceSchedule.delete_error = None
    monkeypatch.setattr(base_module, "ServiceSchedule", _ServiceSchedule)
    monkeypatch.setattr(base_module, "stamp_owner", AsyncMock())
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._pool = _Pool()
    manager.register_target("service", Service(), methods=["run"])
    return manager


async def test_failed_next_run_write_removes_job_and_row(
    database_manager: SchedulerManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both cleanup steps run without masking the next-run write failure."""
    _ServiceSchedule.update_error = ConnectionError("next-run write failed")
    _ServiceSchedule.delete_error = RuntimeError("row cleanup failed")
    monkeypatch.setattr(
        database_manager.scheduler,
        "add_job",
        MagicMock(return_value=SimpleNamespace(next_run_time=utcnow())),
    )
    remove_job = MagicMock(side_effect=RuntimeError("job cleanup failed"))
    monkeypatch.setattr(database_manager.scheduler, "remove_job", remove_job)

    with pytest.raises(RuntimeError, match="next-run write failed") as failure:
        await database_manager.add_schedule(
            "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
        )

    assert isinstance(failure.value.__cause__, ConnectionError)
    assert _ServiceSchedule.last is not None
    remove_job.assert_called_once_with(str(_ServiceSchedule.last.schedule_id), jobstore="default")
    assert _ServiceSchedule.last.deleted is True


@pytest.mark.parametrize(
    ("error", "raised"),
    [(ConnectionError("write failed"), RuntimeError), (asyncio.CancelledError(), asyncio.CancelledError)],
)
async def test_failed_next_run_write_leaves_no_job_and_no_row(
    database_manager: SchedulerManager, error: BaseException, raised: type[BaseException]
) -> None:
    """With a real jobstore, a failure or cancellation removes the created job and row."""
    _ServiceSchedule.update_error = error
    database_manager.scheduler.start(paused=True)
    try:
        with pytest.raises(raised):
            await database_manager.add_schedule(
                "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
            )

        assert _ServiceSchedule.last is not None
        assert _ServiceSchedule.last.deleted is True
        assert database_manager.scheduler.get_jobs() == []
    finally:
        database_manager.scheduler.shutdown(wait=False)


async def test_add_job_failure_does_not_remove_preexisting_job(
    database_manager: SchedulerManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compensation cannot remove an existing job when add_job itself failed."""
    monkeypatch.setattr(database_manager.scheduler, "add_job", MagicMock(side_effect=ValueError("duplicate")))
    remove_job = MagicMock()
    monkeypatch.setattr(database_manager.scheduler, "remove_job", remove_job)

    with pytest.raises(RuntimeError, match="duplicate"):
        await database_manager.add_schedule(
            "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
        )

    remove_job.assert_not_called()
    assert _ServiceSchedule.last is not None
    assert _ServiceSchedule.last.deleted is True


async def test_crud_matrix_for_redis_and_code(memory_manager: SchedulerManager) -> None:
    """Redis schedules are editable; code schedules are pause-only."""
    definition = await memory_manager.add_schedule(
        "service", "service", "interval", {"minutes": 5}, backend="redis", method_name="run"
    )
    updated = await memory_manager.update_schedule(definition.schedule_id, {"prompt": "new"})
    assert updated.prompt == "new"
    paused = await memory_manager.pause_schedule(definition.schedule_id)
    assert paused.schedule_id == definition.schedule_id
    await memory_manager.delete_schedule(definition.schedule_id)

    async def automatic() -> None:
        """Scheduled code target."""

    automatic._schedule_config = {"schedule_type": "interval", "schedule_config": {"minutes": 5}}  # type: ignore[attr-defined]
    target = SimpleNamespace(automatic=automatic)
    # ``inspect.ismethod`` intentionally scans bound methods, matching production objects.
    target = type("Scheduled", (), {"automatic": automatic})()
    assert memory_manager.register_object_schedules(target, "a.b") == 1
    code_id = "auto_a.b_automatic"
    assert (await memory_manager.get_schedule(code_id)).target_name == "a.b"
    with pytest.raises(NotEditableError):
        await memory_manager.update_schedule(code_id, {"prompt": "no"})


async def test_external_job_is_listed_readonly(memory_manager: SchedulerManager) -> None:
    """Foreign APScheduler jobs are never exposed with their private kwargs."""
    memory_manager.scheduler.add_job(
        jobs.run_auto_schedule,
        "interval",
        minutes=5,
        id="foreign",
        kwargs={"manager_name": memory_manager.registered_name, "job_id": "secret"},
        jobstore="redis",
    )
    payload = next(item for item in await memory_manager.list_jobs() if item["schedule_id"] == "foreign")
    assert payload["source"] == "external"
    assert payload["schedule_id"] == "foreign"
    assert payload["enabled"] is False
    assert "kwargs" not in payload
    with pytest.raises(NotEditableError):
        await memory_manager.pause_schedule("foreign")


async def test_editing_paused_redis_schedule_preserves_pause(memory_manager: SchedulerManager) -> None:
    """Editing a definition must not undo an explicit pause."""
    memory_manager.scheduler.start(paused=True)
    definition = await memory_manager.add_schedule(
        "service", "service", "interval", {"minutes": 5}, backend="redis", method_name="run"
    )
    await memory_manager.pause_schedule(definition.schedule_id)
    await memory_manager.update_schedule(definition.schedule_id, {"prompt": "edited"})

    job = memory_manager.scheduler.get_job(definition.schedule_id, jobstore="redis")
    assert job.next_run_time is None
    assert (await memory_manager.get_last_result(definition.schedule_id)).enabled is False

    await memory_manager.update_schedule(definition.schedule_id, {"enabled": True})
    assert job.next_run_time is not None
