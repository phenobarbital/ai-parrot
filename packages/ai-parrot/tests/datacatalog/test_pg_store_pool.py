"""HOTFIX-datacatalog-shared-store-2: pooled PgCatalogStore, get_many, shared-store close.

Offline: ``parrot.datacatalog.pg.AsyncPool`` is monkeypatched with a recording fake whose
``acquire()`` yields a recording connection (pattern: test_store.py:37 and :239).
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

import parrot.datacatalog.pg as pg_module
from parrot.datacatalog.pg import (
    PgCatalogStore,
    _GET_SQL,
    close_shared_catalog_stores,
    reset_shared_catalog_stores,
)


class _FakeConnCtx:
    """Async context manager yielding a recording fake Postgres connection."""

    def __init__(self, conn: "_RecordingConn") -> None:
        self._conn = conn

    async def __aenter__(self) -> "_RecordingConn":
        return self._conn

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False


class _RecordingConn:
    """Recording fake connection: DDL executes, one stored row, ANY($1) fetch_all."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []
        self.rows: dict[UUID, dict[str, Any]] = {}

    async def execute(self, sql: str, *args: Any) -> tuple[None, None]:
        self.calls.append(("execute", sql, args))
        return (None, None)

    async def fetch_one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append(("fetch_one", sql, args))
        if sql == _GET_SQL:
            row = self.rows.get(args[0])
            return copy.deepcopy(row) if row is not None else None
        return None

    async def fetch_all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append(("fetch_all", sql, args))
        if "ANY($1::uuid[])" in sql:
            return [copy.deepcopy(self.rows[u]) for u in args[0] if u in self.rows]
        return []

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append(("fetchval", sql, args))
        return None


def _row(entry_id: UUID, name: str = "sales") -> dict[str, Any]:
    return {
        "entry_id": entry_id,
        "name": name,
        "tenant": None,
        "category": "finance",
        "data_type": "fact",
        "product": "printers",
        "confidentiality": 1,
        "kind": "query_slug",
        "description": None,
        "payload": {"kind": "query_slug", "name": name, "slug": f"{name}_slug"},
        "connection_env": None,
        "tenant_key": None,
        "source_tenant": None,
        "metadata": None,
        "refreshed_at": None,
        "is_active": True,
        "version": 1,
        "owner": None,
    }


class _FakePool:
    """Recording fake for ``asyncdb.AsyncPool``: kwargs, connect/wait_close counts."""

    instances: list["_FakePool"] = []
    connect_error: Exception | None = None

    def __init__(self, driver: str, **kwargs: Any) -> None:
        self.driver = driver
        self.kwargs = kwargs
        self.connect_calls = 0
        self.wait_close_calls: list[dict[str, Any]] = []
        self.conn = _RecordingConn()
        _FakePool.instances.append(self)

    async def connect(self) -> "_FakePool":
        self.connect_calls += 1
        if _FakePool.connect_error is not None:
            raise _FakePool.connect_error
        return self

    def acquire(self) -> _FakeConnCtx:
        return _FakeConnCtx(self.conn)

    async def wait_close(self, gracefully: bool = True, timeout: int = 5) -> None:
        self.wait_close_calls.append({"gracefully": gracefully, "timeout": timeout})


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch):
    _FakePool.instances = []
    _FakePool.connect_error = None
    monkeypatch.setattr(pg_module, "AsyncPool", _FakePool)
    reset_shared_catalog_stores()
    yield
    reset_shared_catalog_stores()
    _FakePool.instances = []
    _FakePool.connect_error = None


def _attach_fresh_conn(store: PgCatalogStore, conn: _RecordingConn) -> MagicMock:
    """Patch ``_get_db`` so the unpooled path yields ``conn`` (test_store.py:239 pattern)."""

    def _new_db() -> Any:
        db = MagicMock()
        db.connection = AsyncMock(return_value=_FakeConnCtx(conn))
        return db

    factory = MagicMock(side_effect=_new_db)
    store._get_db = factory  # type: ignore[method-assign]
    return factory


async def test_unpooled_store_opens_a_connection_per_call() -> None:
    """AC-1: a default store never builds an AsyncPool and uses one connection per call."""
    conn = _RecordingConn()
    store = PgCatalogStore(dsn="postgres://fake")
    factory = _attach_fresh_conn(store, conn)
    await store.ensure_schema()
    await store.get(str(uuid4()))
    assert _FakePool.instances == []
    assert factory.call_count == 2


async def test_pooled_store_builds_one_pool_for_concurrent_calls() -> None:
    """AC-2: concurrent first calls build exactly one pool with the store's own sizing."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=3, pool_idle_seconds=120.0)
    factory = _attach_fresh_conn(store, _RecordingConn())
    await asyncio.gather(*(store.get(str(uuid4())) for _ in range(5)))
    assert len(_FakePool.instances) == 1
    pool = _FakePool.instances[0]
    assert pool.kwargs["min_size"] == 1
    assert pool.kwargs["max_clients"] == 3
    assert pool.kwargs["max_inactive_timeout"] == 120.0
    assert pool.connect_calls == 1
    assert factory.call_count == 0  # every read went through the pool
    assert [c[0] for c in pool.conn.calls if c[0] == "fetch_one"]  # reads used the pool conn


async def test_pool_failure_falls_back_and_waits_before_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-3: a failed pool build logs one DSN-free warning, reads fall back, no retry for 60 s."""
    _FakePool.connect_error = RuntimeError("boom")
    clock = [1000.0]
    monkeypatch.setattr(pg_module.time, "monotonic", lambda: clock[0])
    conn = _RecordingConn()
    store = PgCatalogStore(dsn="postgres://user:secret@db/fake", pool_size=2)
    factory = _attach_fresh_conn(store, conn)
    import logging

    records: list[logging.LogRecord] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Handler()
    store.logger.addHandler(handler)
    try:
        await store.get(str(uuid4()))
        await store.get(str(uuid4()))  # within the 60 s backoff: no second attempt
        assert len(_FakePool.instances) == 1  # built once, never retried
        assert factory.call_count == 3  # ensure_schema + both reads fell back to per-call connections
        warnings = [r for r in records if r.levelno >= logging.WARNING]
        assert len(warnings) == 1
        assert "secret" not in warnings[0].getMessage() and "postgres://" not in warnings[0].getMessage()
        clock[0] += 61.0
        await store.get(str(uuid4()))
        assert len(_FakePool.instances) == 2  # retry after the backoff
    finally:
        store.logger.removeHandler(handler)


async def test_other_loop_uses_a_connection_per_call() -> None:
    """AC-4: a call from a loop other than the pool's never touches the pool."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=2)
    factory = _attach_fresh_conn(store, _RecordingConn())
    await store.get(str(uuid4()))  # builds the pool on this loop
    assert len(_FakePool.instances) == 1
    pool_conn_calls = len(_FakePool.instances[0].conn.calls)

    def _in_thread() -> None:
        asyncio.run(store.get(str(uuid4())))

    await asyncio.to_thread(_in_thread)
    assert len(_FakePool.instances) == 1  # no second pool
    assert len(_FakePool.instances[0].conn.calls) == pool_conn_calls  # pool untouched
    assert factory.call_count == 1  # the other loop used a fresh connection


async def test_aclose_is_idempotent_and_reopens_lazily() -> None:
    """AC-5: aclose closes the pool once, is idempotent, and the next call reopens lazily."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=2)
    _attach_fresh_conn(store, _RecordingConn())
    await store.get(str(uuid4()))
    assert len(_FakePool.instances) == 1
    await store.aclose()
    await store.aclose()
    assert _FakePool.instances[0].wait_close_calls == [{"gracefully": True, "timeout": 5}]
    await store.get(str(uuid4()))
    assert len(_FakePool.instances) == 2  # reopened lazily


def test_shared_store_reads_pool_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-6: shared() honours DATA_CATALOG_POOL_SIZE / DATA_CATALOG_POOL_IDLE_SECONDS."""
    values: dict[str, Any] = {}
    monkeypatch.setattr(pg_module.config, "get", lambda name, *a, **kw: values.get(name, kw.get("fallback")))
    store = PgCatalogStore.shared("postgres://defaults")
    assert store.pool_size == 4 and store.pool_idle_seconds == 300.0
    reset_shared_catalog_stores()
    values.update({"DATA_CATALOG_POOL_SIZE": "0", "DATA_CATALOG_POOL_IDLE_SECONDS": "60"})
    store = PgCatalogStore.shared("postgres://disabled")
    assert store.pool_size == 0 and store.pool_idle_seconds == 60.0
    reset_shared_catalog_stores()
    values.update({"DATA_CATALOG_POOL_SIZE": "7", "DATA_CATALOG_POOL_IDLE_SECONDS": ""})
    store = PgCatalogStore.shared("postgres://seven")
    assert store.pool_size == 7 and store.pool_idle_seconds == 300.0


async def test_get_many_runs_one_bound_query() -> None:
    """AC-7: one ANY($1::uuid[]) query, keyed by caller ids, no query on empty/invalid input."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=2)
    _attach_fresh_conn(store, _RecordingConn())
    first, second, missing = uuid4(), uuid4(), uuid4()
    assert await store.get_many([]) == {}
    assert await store.get_many(["not-a-uuid"]) == {}
    pool = _FakePool.instances[0]  # built by _ensure_readable; no fetch_all ran yet
    assert [c for c in pool.conn.calls if c[0] == "fetch_all"] == []
    pool.conn.rows[first] = _row(first, "sales")
    pool.conn.rows[second] = _row(second, "ledger")
    rows = await store.get_many([str(first), "bogus", str(second), str(missing)])
    fetch_all_calls = [c for c in pool.conn.calls if c[0] == "fetch_all" and "ANY($1::uuid[])" in c[1]]
    assert len(fetch_all_calls) == 1
    bound = fetch_all_calls[0][2][0]
    assert isinstance(bound, list) and set(bound) == {first, second, missing}
    assert set(rows) == {str(first), str(second)}  # missing id absent, keyed by caller ids
    assert rows[str(first)].name == "sales" and rows[str(second)].name == "ledger"


async def test_close_shared_catalog_stores_closes_every_pool() -> None:
    """AC-10: close_shared_catalog_stores closes every shared store's pool, keeps the registry."""
    first = PgCatalogStore.shared("postgres://a")
    second = PgCatalogStore.shared("postgres://b")
    for store in (first, second):
        store.pool_size = 2
        _attach_fresh_conn(store, _RecordingConn())
        await store.get(str(uuid4()))
    assert len(_FakePool.instances) == 2
    await close_shared_catalog_stores()
    assert [p.wait_close_calls for p in _FakePool.instances] == [
        [{"gracefully": True, "timeout": 5}],
        [{"gracefully": True, "timeout": 5}],
    ]
    assert PgCatalogStore.shared("postgres://a") is first  # registry entries kept
    assert PgCatalogStore.shared("postgres://b") is second


async def test_load_stored_catalog_rows_prefers_get_many(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-8: _load_stored_catalog_rows calls get_many once, fails closed, keeps per-id get."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    entry_ids = sorted([str(uuid4()), str(uuid4())])
    monkeypatch.setattr(
        DatasetManager,
        "_snapshot_binding_candidate",
        lambda self, entry: (entry, None, None),
    )

    class _GetManyStore:
        def __init__(self) -> None:
            self.calls: list[Any] = []

        async def get_many(self, ids: Any) -> dict[str, Any]:
            self.calls.append(list(ids))
            return {entry_ids[0]: object()}

    store = _GetManyStore()
    manager = DatasetManager()
    manager.data_catalog = MagicMock(store=store)
    manager._datasets = {name: name for name in entry_ids}
    rows = await manager._load_stored_catalog_rows()
    assert store.calls == [entry_ids]  # one call, sorted ids
    assert set(rows) == {entry_ids[0]}

    class _FailingStore:
        async def get_many(self, ids: Any) -> dict[str, Any]:
            raise RuntimeError("db down")

    manager.data_catalog = MagicMock(store=_FailingStore())
    assert await manager._load_stored_catalog_rows() == {}  # fails closed

    class _PerIdStore:
        def __init__(self) -> None:
            self.get_calls: list[str] = []

        async def get(self, entry_id: str) -> str:
            self.get_calls.append(entry_id)
            return f"row:{entry_id}"

    per_id = _PerIdStore()
    manager.data_catalog = MagicMock(store=per_id)
    rows = await manager._load_stored_catalog_rows()
    assert per_id.get_calls == entry_ids  # per-id gather for stores without get_many
    assert rows == {eid: f"row:{eid}" for eid in entry_ids}


async def test_pool_of_a_closed_loop_is_replaced() -> None:
    """A pool owned by a loop that has since closed is dropped and rebuilt on the running loop."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=2)
    _attach_fresh_conn(store, _RecordingConn())

    def _build_on_short_lived_loop() -> None:
        asyncio.run(store.get(str(uuid4())))

    await asyncio.to_thread(_build_on_short_lived_loop)
    assert len(_FakePool.instances) == 1
    assert store._pool_loop is not None and store._pool_loop.is_closed()
    await store.get(str(uuid4()))
    assert len(_FakePool.instances) == 2
    assert store._pool is _FakePool.instances[1]


async def test_aclose_from_another_loop_keeps_a_live_pool() -> None:
    """aclose from a foreign loop must not orphan a pool whose own loop is still running."""
    store = PgCatalogStore(dsn="postgres://fake", pool_size=2)
    _attach_fresh_conn(store, _RecordingConn())
    await store.get(str(uuid4()))
    pool = _FakePool.instances[0]

    await asyncio.to_thread(lambda: asyncio.run(store.aclose()))
    assert store._pool is pool
    assert pool.wait_close_calls == []
    await store.aclose()
    assert pool.wait_close_calls == [{"gracefully": True, "timeout": 5}]
