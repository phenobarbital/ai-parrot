"""Regression tests for PostgreSQL cancellation through ``DBInterface``."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from asyncpg.exceptions import (
    ForeignKeyViolationError,
    NotNullViolationError,
    QueryCanceledError,
    UniqueViolationError,
)

from parrot.interfaces.database import DBInterface, driver_query, postgres_ddl


class _NativeConnection:
    """Native connection with configurable execute behavior."""

    def __init__(self, *, result: Any = "OK", error: BaseException | None = None) -> None:
        self.result = result
        self.error = error
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def execute(self, sentence: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((sentence, args, kwargs))
        self.started.set()
        if self.error is not None:
            raise self.error
        if self.result is _BLOCK:
            await self.release.wait()
        return self.result


_BLOCK = object()


class _WrapperConnection:
    """Realistic asyncdb wrapper whose execute path suppresses cancellation."""

    def __init__(self, native: _NativeConnection) -> None:
        self.native = native
        self.wrapper_called = False
        self.released = False

    def get_connection(self) -> _NativeConnection:
        return self.native

    async def output(self, result: Any, error: Any) -> list[Any]:
        return [result, error]

    async def execute(self, sentence: str, *args: Any, **kwargs: Any) -> list[Any]:
        self.wrapper_called = True
        try:
            return [await self.native.execute(sentence, *args, **kwargs), None]
        finally:
            return [None, None]

    async def __aenter__(self) -> _WrapperConnection:
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        self.released = True
        return False


class _Database:
    def __init__(self, conn: _WrapperConnection) -> None:
        self.conn = conn

    async def connection(self) -> _WrapperConnection:
        return self.conn


def _interface(conn: _WrapperConnection) -> DBInterface:
    interface = DBInterface()
    interface.get_driver = lambda *args, **kwargs: _Database(conn)  # type: ignore[method-assign]
    return interface


@pytest.mark.asyncio
async def test_execute_propagates_task_cancellation_and_releases_connection() -> None:
    native = _NativeConnection(result=_BLOCK)
    conn = _WrapperConnection(native)
    task = asyncio.create_task(_interface(conn).execute("SELECT $1", 7, driver="pg", timeout=3))

    await native.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.released is True
    assert conn.wrapper_called is False
    assert native.calls == [("SELECT $1", (7,), {"timeout": 3})]


@pytest.mark.asyncio
async def test_execute_propagates_postgres_statement_timeout() -> None:
    timeout = QueryCanceledError("canceling statement due to statement timeout")
    conn = _WrapperConnection(_NativeConnection(error=timeout))

    with pytest.raises(QueryCanceledError, match="statement timeout"):
        await _interface(conn).execute("SELECT pg_sleep(10)", driver="pg")
    assert conn.released is True


@pytest.mark.asyncio
async def test_execute_preserves_success_and_ordinary_error_shapes() -> None:
    success = _WrapperConnection(_NativeConnection(result="INSERT 0 1"))
    assert await _interface(success).execute("INSERT INTO t VALUES ($1)", 1, driver="pg") == ["INSERT 0 1", None]

    failure = _WrapperConnection(_NativeConnection(error=ValueError("bad value")))
    assert await _interface(failure).execute("BROKEN", driver="pg") == [None, "Error on Execute: bad value"]
    assert success.released is True
    assert failure.released is True


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [UniqueViolationError, ForeignKeyViolationError, NotNullViolationError])
async def test_execute_reports_integrity_violations(error: type[Exception]) -> None:
    """A failed write must not look like a success."""
    failure = error("duplicate key value violates unique constraint")
    conn = _WrapperConnection(_NativeConnection(error=failure))

    assert await _interface(conn).execute("INSERT INTO t DEFAULT VALUES", driver="pg") == [None, failure]
    assert conn.released is True


@pytest.mark.asyncio
async def test_execute_raises_on_client_timeout() -> None:
    conn = _WrapperConnection(_NativeConnection(error=asyncio.TimeoutError()))

    with pytest.raises(asyncio.TimeoutError):
        await _interface(conn).execute("SELECT 1", driver="pg", timeout=1)


@pytest.mark.asyncio
async def test_execute_uses_the_configured_output_format() -> None:
    conn = _WrapperConnection(_NativeConnection(result="OK"))

    async def formatted(result: Any, error: Any) -> str:
        return f"formatted:{result}"

    conn._serializer = formatted  # what asyncdb's output_format() sets

    assert await _interface(conn).execute("SELECT 1", driver="pg") == "formatted:OK"


class _RacingNative(_NativeConnection):
    """Lose the catalog race once, then succeed."""

    async def execute(self, sentence: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((sentence, args, kwargs))
        if len(self.calls) == 1:
            raise UniqueViolationError("pg_type_typname_nsp_index")
        return "CREATE TABLE"


@pytest.mark.asyncio
async def test_postgres_ddl_retries_the_concurrent_creation_race_once() -> None:
    conn = _WrapperConnection(_RacingNative())

    assert await postgres_ddl(conn, "CREATE TABLE IF NOT EXISTS t ()") == ["CREATE TABLE", None]
    assert len(conn.native.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("driver,uses_wrapper", [("pg", False), ("mysql", True)])
async def test_driver_query_keeps_pg_cancellation_only_for_pg(driver: str, uses_wrapper: bool) -> None:
    class _Native:
        async def fetch(self, sentence: str) -> Any:
            raise QueryCanceledError("statement timeout")

    class _Conn:
        def get_connection(self) -> _Native:
            return _Native()

        async def query(self, sentence: str) -> list[Any]:
            return ["wrapper", None]

    if uses_wrapper:
        assert await driver_query(_Conn(), driver, "SELECT 1") == ["wrapper", None]
    else:
        with pytest.raises(QueryCanceledError):
            await driver_query(_Conn(), driver, "SELECT 1")


@pytest.mark.asyncio
async def test_execute_keeps_non_postgres_driver_path() -> None:
    conn = _WrapperConnection(_NativeConnection(result="native"))

    assert await _interface(conn).execute("SELECT 1", driver="sqlite") == [None, None]
    assert conn.wrapper_called is True
