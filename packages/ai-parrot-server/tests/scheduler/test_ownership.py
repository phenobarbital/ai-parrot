"""Ownership helper and scheduler-manager integration tests."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from parrot.scheduler import jobs
from parrot.scheduler import base as base_module
from parrot.scheduler.base import SchedulerManager
from parrot.scheduler.models import JobDefinition
from parrot.scheduler.ownership import is_owned, owner_column_exists, read_owner, scheduler_owner, stamp_owner
from parrot.scheduler.runstate import MemoryRunState


class _Connection:
    """Fake asyncdb connection with an optional owner column."""

    def __init__(self, *, has_column: bool = True, owner: str | None = None, execute_error: str | None = None) -> None:
        self.has_column = has_column
        self.owner = owner
        self.execute_error = execute_error
        self.queries: list[tuple[str, tuple[Any, ...]]] = []
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.transactions: list[str] = []

    async def transaction(self) -> "_Connection":
        """Record the start of a transaction."""
        self.transactions.append("begin")
        return self

    async def commit(self) -> None:
        """Record a commit."""
        self.transactions.append("commit")

    async def rollback(self) -> None:
        """Record a rollback."""
        self.transactions.append("rollback")

    async def fetch_one(self, sentence: str, *args: Any) -> dict[str, Any] | None:
        """Answer the column check, owner read and owner stamp like asyncdb's fetch_one."""
        if "information_schema.columns" in sentence:
            self.queries.append((sentence, args))
            return {"column_name": "owner"} if self.has_column else None
        if sentence.startswith("SELECT"):
            self.queries.append((sentence, args))
            return {"owner": self.owner}
        self.executed.append((sentence, args))
        if self.execute_error:
            raise ConnectionError(self.execute_error)
        self.owner = args[0]
        return {"schedule_id": args[1]}


class _Acquire:
    """Async context manager for a shared fake connection."""

    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Connection:
        """Return the fake connection."""
        return self.conn

    async def __aexit__(self, *_args: object) -> bool:
        """Propagate exceptions."""
        return False


class _Pool:
    """Pool exposing the same connection on every acquisition."""

    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    async def acquire(self) -> _Acquire:
        """Acquire the shared connection."""
        return _Acquire(self.conn)


class _Service:
    """Target accepted by scheduler validation."""

    async def run(self) -> str:
        """Return a deterministic result."""
        return "ok"


class _ServiceSchedule:
    """Database model double used by manager integration tests."""

    Meta = SimpleNamespace(connection=None)
    last: "_ServiceSchedule | None" = None

    def __init__(self, definition: JobDefinition) -> None:
        self.definition = definition
        self.schedule_id = definition.schedule_id
        self.enabled = True
        self.deleted = False
        self.update_calls = 0

    @classmethod
    def from_definition(cls, definition: JobDefinition) -> "_ServiceSchedule":
        """Build and retain the current fake row."""
        cls.last = cls(definition)
        return cls.last

    async def save(self, *, _connection: Any = None) -> None:
        """Represent successful persistence."""

    async def update(self, *, _connection: Any = None) -> None:
        """Record a persisted update."""
        self.update_calls += 1

    async def delete(self, *, _connection: Any = None) -> None:
        """Record rollback deletion."""
        self.deleted = True

    def to_definition(self) -> JobDefinition:
        """Return the retained definition."""
        return self.definition


@pytest.mark.parametrize(
    ("row_owner", "owner", "expected"),
    [
        (None, None, True),
        ("", "ai-parrot", True),
        ("  ", None, True),
        ("ai-parrot", "ai-parrot", True),
        ("navapi", "ai-parrot", False),
        ("navapi", None, False),
    ],
)
def test_is_owned(row_owner: str | None, owner: str | None, expected: bool) -> None:
    """Only unowned and matching-owner rows are local."""
    assert is_owned(row_owner, owner) is expected


@pytest.mark.parametrize(
    ("configured", "expected"),
    [(None, None), ("  ", None), ("null", None), ("None", None), (" ai-parrot ", "ai-parrot")],
)
def test_scheduler_owner(monkeypatch: pytest.MonkeyPatch, configured: str | None, expected: str | None) -> None:
    """Configuration values are stripped and blanks are disabled."""
    monkeypatch.setattr("parrot.scheduler.ownership.nav_config.get", lambda _key: configured)
    assert scheduler_owner() == expected


async def test_owner_helpers_before_and_after_migration() -> None:
    """Reads and writes degrade to no-ops before the owner column exists."""
    schedule_id = uuid.uuid4()
    legacy = _Connection(has_column=False)
    assert await owner_column_exists(legacy) is False
    assert await read_owner(legacy, schedule_id) is None
    assert await stamp_owner(legacy, schedule_id, "ai-parrot") is False
    assert legacy.executed == []

    migrated = _Connection(owner="navapi")
    assert await read_owner(migrated, schedule_id) == "navapi"
    assert await stamp_owner(migrated, schedule_id, "ai-parrot") is True
    assert migrated.owner == "ai-parrot"
    sentence, args = migrated.executed[-1]
    assert "SET owner = $1" in sentence
    assert args == ("ai-parrot", schedule_id)


async def test_stamp_owner_raises_on_database_error() -> None:
    """A failed ownership write cannot be mistaken for a successful stamp."""
    conn = _Connection(execute_error="write failed")
    with pytest.raises(RuntimeError, match="write failed"):
        await stamp_owner(conn, uuid.uuid4(), "ai-parrot")


async def test_add_schedule_stamps_owner_on_persistence_connection(
    monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str
) -> None:
    """Database creation stamps the configured owner before adding the job."""
    monkeypatch.setattr(base_module, "ServiceSchedule", _ServiceSchedule)
    conn = _Connection()
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._owner = "ai-parrot"
    await manager.start_headless(register_listeners=False)
    manager._pool = _Pool(conn)
    manager.register_target("service", _Service(), methods=["run"])
    try:
        definition = await manager.add_schedule(
            "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
        )
        assert conn.owner == "ai-parrot"
        assert conn.transactions == ["begin", "commit"]
        assert conn.executed[0][1] == ("ai-parrot", uuid.UUID(definition.schedule_id))
        assert _ServiceSchedule.Meta.connection is conn
    finally:
        await manager.stop_headless(wait=False)


async def test_add_schedule_deletes_row_when_owner_stamp_fails(
    monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str
) -> None:
    """A failed ownership stamp rolls the insert back."""
    monkeypatch.setattr(base_module, "ServiceSchedule", _ServiceSchedule)
    conn = _Connection(execute_error="write failed")
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._owner = "ai-parrot"
    await manager.start_headless(register_listeners=False)
    manager._pool = _Pool(conn)
    manager.register_target("service", _Service(), methods=["run"])
    try:
        with pytest.raises(RuntimeError, match="write failed"):
            await manager.add_schedule(
                "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
            )
        assert conn.transactions == ["begin", "rollback"]
        assert manager.scheduler.get_jobs(jobstore="default") == []
    finally:
        await manager.stop_headless(wait=False)


@pytest.mark.parametrize("error", [ConnectionError("lost"), asyncio.CancelledError()])
async def test_add_schedule_rolls_back_when_the_stamp_raises(
    monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str, error: BaseException
) -> None:
    """A driver error or a cancellation rolls back too, even when the rollback itself fails."""
    monkeypatch.setattr(base_module, "ServiceSchedule", _ServiceSchedule)
    conn = _Connection()
    conn.fetch_one = AsyncMock(side_effect=[{"column_name": "owner"}, error])  # type: ignore[method-assign]
    rollback = AsyncMock(side_effect=RuntimeError("connection is closed"))
    conn.rollback = rollback  # type: ignore[method-assign]
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._owner = "ai-parrot"
    await manager.start_headless(register_listeners=False)
    manager._pool = _Pool(conn)
    manager.register_target("service", _Service(), methods=["run"])
    try:
        expected = RuntimeError if isinstance(error, Exception) else type(error)
        with pytest.raises(expected):
            await manager.add_schedule(
                "service", "service", "interval", {"minutes": 5}, backend="db", method_name="run"
            )
        rollback.assert_awaited_once()
        assert conn.transactions == ["begin"]
        assert manager.scheduler.get_jobs(jobstore="default") == []
    finally:
        await manager.stop_headless(wait=False)


async def test_update_foreign_schedule_persists_without_local_job(
    monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str
) -> None:
    """An enabled foreign row is updated but never scheduled locally."""
    conn = _Connection(owner="navapi")
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._owner = "ai-parrot"
    await manager.start_headless(register_listeners=False)
    manager._pool = _Pool(conn)
    manager._memory_state = MemoryRunState("db")
    manager._run_state_for = lambda _backend: manager._memory_state  # type: ignore[method-assign]
    definition = JobDefinition(
        schedule_id=str(uuid.uuid4()),
        backend="db",
        target_kind="service",
        target_name="service",
        method_name="run",
        schedule_type="interval",
        schedule_config={"minutes": 5},
        misfire_grace_time=300,
    )
    stored = _ServiceSchedule(definition)
    manager._locate = AsyncMock(return_value=("db", definition, stored))  # type: ignore[method-assign]
    manager.scheduler.add_job(
        jobs.run_db_schedule,
        "interval",
        minutes=5,
        id=definition.schedule_id,
        kwargs={"manager_name": manager.registered_name, "schedule_id": definition.schedule_id, "fingerprint": "x"},
    )
    try:
        updated = await manager.update_schedule(definition.schedule_id, {"prompt": "changed", "enabled": True})
        assert updated.prompt == "changed"
        assert stored.update_calls == 1
        assert manager.scheduler.get_job(definition.schedule_id, jobstore="default") is None
    finally:
        await manager.stop_headless(wait=False)


async def test_stamp_owner_raises_when_no_row_was_updated() -> None:
    """An update that touches nothing is not a stamp."""
    conn = _Connection()
    conn.fetch_one = AsyncMock(side_effect=[{"column_name": "owner"}, None])  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="no row"):
        await stamp_owner(conn, uuid.uuid4(), "ai-parrot")


async def test_concurrent_adds_each_save_on_their_own_connection(
    monkeypatch: pytest.MonkeyPatch, scheduler_namespace: str
) -> None:
    """Another request acquiring during BEGIN must not move this insert out of its transaction."""
    saved: dict[str, Any] = {}

    class _Recording(_ServiceSchedule):
        async def save(self, *, _connection: Any = None) -> None:
            saved[self.schedule_id] = _connection or _ServiceSchedule.Meta.connection

    class _Slow(_Connection):
        async def transaction(self) -> "_Connection":
            await asyncio.sleep(0)
            return await super().transaction()

    first, second = _Slow(), _Slow()
    unused = [first, second]

    class _Each:
        async def acquire(self) -> _Acquire:
            return _Acquire(unused.pop(0) if unused else _Connection())

    monkeypatch.setattr(base_module, "ServiceSchedule", _Recording)
    manager = SchedulerManager(registered_name=scheduler_namespace)
    manager._owner = "ai-parrot"
    await manager.start_headless(register_listeners=False)
    manager._pool = _Each()
    manager.register_target("service", _Service(), methods=["run"])

    def _add() -> Any:
        return manager.add_schedule("service", "service", "interval", {"minutes": 5}, backend="db", method_name="run")

    try:
        one, two = await asyncio.gather(_add(), _add())
        assert saved == {one.schedule_id: first, two.schedule_id: second}
    finally:
        await manager.stop_headless(wait=False)
