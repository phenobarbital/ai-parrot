"""Regression coverage for ``load_schedules_from_db`` persistence (NAV-10363)."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from asyncdb.exceptions import ConnectionTimeout

pytest.importorskip("asyncdb")

from parrot.scheduler import SchedulerManager  # noqa: E402
from parrot.scheduler.models import ServiceSchedule, utcnow  # noqa: E402


_OWNER_MISSING = object()


def _record(schedule_id: uuid.UUID, owner: str | None | object = _OWNER_MISSING) -> dict[str, Any]:
    """Build a ``SELECT *`` record for one enabled interval schedule."""
    record = {
        "schedule_id": schedule_id,
        "target_kind": "service",
        "target_name": "service",
        "method_name": "run",
        "schedule_type": "interval",
        "schedule_config": {"minutes": 5},
        "enabled": True,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    if owner is not _OWNER_MISSING:
        record["owner"] = owner
    return record


class _FakeConn:
    """Record every statement the manager sends over an acquired connection."""

    def __init__(
        self,
        rows: list[dict[str, Any]],
        *,
        fetch_error: BaseException | None = None,
        execute_error: BaseException | None = None,
    ) -> None:
        self.rows = rows
        self.fetch_error = fetch_error
        self.execute_error = execute_error
        self.queries: list[tuple[str, tuple[Any, ...]]] = []
        self.executed: list[tuple[str, tuple[Any, ...]]] = []

    def engine(self) -> "_FakeConn":
        """Expose the native connection through asyncdb's public interface."""
        return self

    async def fetch(self, sentence: str, *args: Any) -> list[dict[str, Any]]:
        """Return the canned rows for the enabled-schedules query."""
        self.queries.append((sentence, args))
        if self.fetch_error is not None:
            raise self.fetch_error
        return self.rows

    async def execute(self, sentence: str, *args: Any) -> str:
        """Record a parameterized statement and report one affected row."""
        self.executed.append((sentence, args))
        if self.execute_error is not None:
            raise self.execute_error
        return "UPDATE 1"


class _Acquire:
    """Async context manager returned by the fake database pool."""

    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConn:
        """Yield the fake connection."""
        return self.conn

    async def __aexit__(self, *_args: object) -> bool:
        """Never suppress exceptions from the managed operation."""
        return False


class _Pool:
    """Minimal pool surface used by ``load_schedules_from_db``."""

    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def acquire(self) -> _Acquire:
        """Return a connection context manager."""
        return _Acquire(self.conn)


class Service:
    """Target registered so loaded definitions resolve."""

    async def run(self) -> str:
        """Return a deterministic result."""
        return "ok"


@pytest.fixture
async def loader_manager(scheduler_namespace: str):
    """Create a started manager with no Redis jobstore and no run-state writes."""
    manager = SchedulerManager(registered_name=scheduler_namespace)
    await manager.start_headless(register_listeners=False)
    manager.register_target("service", Service(), methods=["run"])
    yield manager
    await manager.stop_headless(wait=False)


async def test_next_run_persisted_for_every_row(loader_manager: SchedulerManager) -> None:
    """NAV-10363: each row stamps its own ``next_run`` instead of the first row's."""
    ids = [uuid.uuid4() for _ in range(3)]
    conn = _FakeConn([_record(schedule_id) for schedule_id in ids])
    loader_manager._pool = _Pool(conn)

    await loader_manager.load_schedules_from_db()

    assert len(conn.executed) == len(ids), "every loaded row must persist its next_run"
    for schedule_id, (sentence, args) in zip(ids, conn.executed, strict=True):
        assert "UPDATE navigator.service_scheduler" in sentence
        assert "next_run" in sentence and "updated_at" in sentence
        assert args[-1] == schedule_id, "the WHERE clause must target this row's primary key"
        assert args[0] is not None


async def test_loader_does_not_full_row_update(loader_manager: SchedulerManager, monkeypatch) -> None:
    """The loader never calls ``Model.update()``, whose WHERE uses the shared ``__values__``."""

    async def _fail(self: ServiceSchedule) -> None:
        """Fail the test if a full-row update is attempted."""
        raise AssertionError("load_schedules_from_db must not use ServiceSchedule.update()")

    monkeypatch.setattr(ServiceSchedule, "update", _fail, raising=False)
    conn = _FakeConn([_record(uuid.uuid4()) for _ in range(2)])
    loader_manager._pool = _Pool(conn)

    await loader_manager.load_schedules_from_db()

    assert len(conn.executed) == 2


@pytest.mark.parametrize("configured_owner", [None, "ai-parrot"])
async def test_unmigrated_rows_load_for_every_server(
    loader_manager: SchedulerManager, configured_owner: str | None
) -> None:
    """Rows from the pre-owner schema retain their legacy loading behavior."""
    schedule_id = uuid.uuid4()
    conn = _FakeConn([_record(schedule_id)])
    loader_manager._owner = configured_owner
    loader_manager._pool = _Pool(conn)

    await loader_manager.load_schedules_from_db()

    assert loader_manager.scheduler.get_job(str(schedule_id), jobstore="default") is not None
    assert len(conn.executed) == 1


@pytest.mark.parametrize(
    ("configured_owner", "expected_loaded"),
    [("ai-parrot", {"unowned", "matching"}), (None, {"unowned"})],
)
async def test_loader_filters_foreign_rows(
    loader_manager: SchedulerManager, configured_owner: str | None, expected_loaded: set[str]
) -> None:
    """Only unowned and same-owner rows become local jobs."""
    ids = {name: uuid.uuid4() for name in ("unowned", "matching", "foreign")}
    conn = _FakeConn(
        [
            _record(ids["unowned"], None),
            _record(ids["matching"], "ai-parrot"),
            _record(ids["foreign"], "navapi"),
        ]
    )
    loader_manager._owner = configured_owner
    loader_manager._pool = _Pool(conn)

    await loader_manager.load_schedules_from_db()

    loaded = {
        name
        for name, schedule_id in ids.items()
        if loader_manager.scheduler.get_job(str(schedule_id), jobstore="default") is not None
    }
    assert loaded == expected_loaded
    assert {args[-1] for _, args in conn.executed} == {ids[name] for name in expected_loaded}


async def test_reload_removes_job_after_row_becomes_foreign(loader_manager: SchedulerManager) -> None:
    """A reload removes a stale local job when ownership has changed."""
    schedule_id = uuid.uuid4()
    conn = _FakeConn([_record(schedule_id)])
    loader_manager._owner = "ai-parrot"
    loader_manager._pool = _Pool(conn)
    await loader_manager.load_schedules_from_db()
    assert loader_manager.scheduler.get_job(str(schedule_id), jobstore="default") is not None

    conn.rows = [_record(schedule_id, "navapi")]
    conn.executed.clear()
    await loader_manager.load_schedules_from_db()

    assert loader_manager.scheduler.get_job(str(schedule_id), jobstore="default") is None
    assert conn.executed == []


@pytest.mark.parametrize("error_type", [asyncio.CancelledError, TimeoutError])
@pytest.mark.parametrize("operation", ["fetch", "execute"])
async def test_loader_propagates_cancellation_and_timeouts(
    loader_manager: SchedulerManager, error_type: type[BaseException], operation: str
) -> None:
    """Native SQL cancellation and timeout failures always reach the caller."""
    error = error_type("database operation interrupted")
    conn = _FakeConn(
        [_record(uuid.uuid4())],
        fetch_error=error if operation == "fetch" else None,
        execute_error=error if operation == "execute" else None,
    )
    loader_manager._pool = _Pool(conn)

    with pytest.raises(error_type, match="database operation interrupted"):
        await loader_manager.load_schedules_from_db()


async def test_loader_returns_on_ordinary_query_error(loader_manager: SchedulerManager) -> None:
    """An ordinary failure of the schedules query is logged, not raised into startup."""
    conn = _FakeConn([], fetch_error=RuntimeError("relation does not exist"))
    loader_manager._pool = _Pool(conn)

    await loader_manager.load_schedules_from_db()

    assert len(conn.queries) == 1
    assert conn.executed == []


async def test_loader_propagates_acquire_timeout_on_next_run_write(loader_manager: SchedulerManager) -> None:
    """A pool acquire timeout, wrapped by asyncdb, is not swallowed as a bad record."""

    class _ExhaustedPool(_Pool):
        calls = 0

        async def acquire(self) -> Any:
            self.calls += 1
            if self.calls > 1:
                raise ConnectionTimeout("pool exhausted")
            return await super().acquire()

    loader_manager._pool = _ExhaustedPool(_FakeConn([_record(uuid.uuid4())]))

    with pytest.raises(ConnectionTimeout, match="pool exhausted"):
        await loader_manager.load_schedules_from_db()
