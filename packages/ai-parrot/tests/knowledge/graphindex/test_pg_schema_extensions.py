"""Database-free tests for the GraphIndex extension bootstrap lock (FEAT-1062).

A fake server stands in for Postgres: one asyncio.Lock per advisory key, and a CREATE EXTENSION IF NOT EXISTS that is
not atomic, like the real statement (check, yield, insert).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import pytest

from parrot.knowledge.graphindex import pg_schema

_LOCK = "SELECT pg_advisory_lock(hashtext($1))"
_UNLOCK = "SELECT pg_advisory_unlock(hashtext($1))"
_CREATE = "CREATE EXTENSION IF NOT EXISTS "
_KEY = pg_schema._EXTENSIONS_LOCK_KEY


class FakeServer:
    """Shared state of one fake database: installed extensions and one asyncio.Lock per advisory key."""

    def __init__(self) -> None:
        self.extensions: set[str] = set()
        self.created: list[str] = []
        self.violations = 0
        self._locks: dict[str, asyncio.Lock] = {}

    def lock_for(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())


class FakeConnection:
    """Records (sql, args); runs advisory locks and a non-atomic CREATE EXTENSION IF NOT EXISTS on a FakeServer."""

    def __init__(self, server: FakeServer, fail: dict[str, list[Exception]] | None = None) -> None:
        self.server = server
        self.log: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False
        self._fail = fail or {}

    async def execute(self, sql: str, *args: Any) -> str:
        self.log.append((sql, args))
        if sql == _LOCK:
            await self.server.lock_for(args[0]).acquire()
        elif sql == _UNLOCK:
            self.server.lock_for(args[0]).release()
        elif sql.startswith(_CREATE):
            name = sql[len(_CREATE) :]
            queued = self._fail.get(name)
            if queued:
                raise queued.pop(0)
            if name not in self.server.extensions:
                await asyncio.sleep(0)  # not atomic: another session may insert the same name here
                if name in self.server.extensions:
                    self.server.violations += 1
                    raise asyncpg.exceptions.UniqueViolationError("duplicate key value violates unique constraint")
                self.server.extensions.add(name)
                self.server.created.append(name)
        return "OK"

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.log.append((sql, args))
        return []

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    async def close(self) -> None:
        self.closed = True


class FakePool:
    """``acquire()`` yields a new FakeConnection on the shared FakeServer."""

    def __init__(self, server: FakeServer) -> None:
        self.server = server
        self.connections: list[FakeConnection] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[FakeConnection]:
        conn = FakeConnection(self.server)
        self.connections.append(conn)
        yield conn


def _statements(conn: FakeConnection) -> list[str]:
    return [sql for sql, _ in conn.log]


async def test_lock_wraps_every_create_extension() -> None:
    conn = FakeConnection(FakeServer())
    await pg_schema._ensure_extensions(conn)
    assert conn.log == [
        (_LOCK, (_KEY,)),
        (_CREATE + "vector", ()),
        (_CREATE + "btree_gist", ()),
        (_CREATE + "pg_trgm", ()),
        (_UNLOCK, (_KEY,)),
    ]


def test_lock_key_is_not_a_schema_name() -> None:
    with pytest.raises(ValueError):
        pg_schema.validate_schema_name(_KEY)


async def test_failure_raises_runtime_error_and_unlocks() -> None:
    denied = asyncpg.exceptions.InsufficientPrivilegeError("permission denied to create extension")
    conn = FakeConnection(FakeServer(), fail={"btree_gist": [denied]})
    with pytest.raises(RuntimeError, match="btree_gist") as info:
        await pg_schema._ensure_extensions(conn)
    assert info.value.__cause__ is denied
    assert _CREATE + "pg_trgm" not in _statements(conn)
    assert conn.log[-1] == (_UNLOCK, (_KEY,))


async def test_unique_violation_retried_once() -> None:
    duplicate = asyncpg.exceptions.UniqueViolationError("duplicate key value violates unique constraint")
    conn = FakeConnection(FakeServer(), fail={"vector": [duplicate]})
    await pg_schema._ensure_extensions(conn)
    statements = _statements(conn)
    assert statements.count(_CREATE + "vector") == 2
    assert statements.count(_CREATE + "btree_gist") == 1
    assert statements.count(_CREATE + "pg_trgm") == 1
    assert conn.log[-1] == (_UNLOCK, (_KEY,))


async def test_second_unique_violation_raises_runtime_error() -> None:
    duplicates = [
        asyncpg.exceptions.UniqueViolationError("duplicate key value violates unique constraint"),
        asyncpg.exceptions.UniqueViolationError("duplicate key value violates unique constraint"),
    ]
    conn = FakeConnection(FakeServer(), fail={"vector": list(duplicates)})
    with pytest.raises(RuntimeError, match="vector") as info:
        await pg_schema._ensure_extensions(conn)
    assert info.value.__cause__ is duplicates[1]
    assert conn.log[-1] == (_UNLOCK, (_KEY,))


async def test_concurrent_first_use_of_two_schemas_on_fresh_database() -> None:
    server = FakeServer()
    await asyncio.gather(
        pg_schema.ensure_schema(FakePool(server), schema="graphindex_a"),
        pg_schema.ensure_schema(FakePool(server), schema="graphindex_b"),
    )
    assert sorted(server.created) == sorted(pg_schema._REQUIRED_EXTENSIONS)
    assert server.violations == 0


async def test_ensure_schema_releases_extension_lock_before_schema_lock() -> None:
    pool = FakePool(FakeServer())
    await pg_schema.ensure_schema(pool, schema="graphindex_t")
    log = pool.connections[0].log
    assert log.index((_UNLOCK, (_KEY,))) < log.index((_LOCK, ("graphindex_t",)))


async def test_create_pg_pool_bootstrap_takes_extension_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    server = FakeServer()
    bootstrap = FakeConnection(server)
    sentinel = object()

    async def fake_connect(**kwargs: Any) -> FakeConnection:
        return bootstrap

    async def fake_create_pool(**kwargs: Any) -> object:
        return sentinel

    monkeypatch.setattr(asyncpg, "connect", fake_connect)
    monkeypatch.setattr(asyncpg, "create_pool", fake_create_pool)

    result = await pg_schema.create_pg_pool("postgresql://fake/db", schema="graphindex_t")

    assert result is sentinel
    assert bootstrap.log == [
        (_LOCK, (_KEY,)),
        (_CREATE + "vector", ()),
        (_CREATE + "btree_gist", ()),
        (_CREATE + "pg_trgm", ()),
        (_UNLOCK, (_KEY,)),
    ]
    assert bootstrap.closed
