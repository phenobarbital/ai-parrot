"""Callers routed off asyncdb's signal-swallowing pg methods keep cancellation and timeouts."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest
from asyncpg.exceptions import QueryCanceledError

from parrot.tools.dataset_manager.sources import sql as sql_module


class _Native:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, sentence: str, *args: Any) -> str:
        self.statements.append(sentence)
        raise QueryCanceledError("statement timeout")

    fetch = execute


class _Wrapper:
    """asyncdb-like wrapper whose own methods swallow the signal."""

    def __init__(self) -> None:
        self.native = _Native()

    def get_connection(self) -> _Native:
        return self.native

    def output_format(self, frmt: str) -> None:
        return None

    async def execute(self, *args: Any) -> list[Any]:
        return [None, None]

    query = execute

    async def connection(self) -> "_Wrapper":
        return self

    async def __aenter__(self) -> "_Wrapper":
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False


@pytest.mark.asyncio
async def test_security_report_index_raises_statement_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from parrot.storage.security_reports.store import PostgresS3SecurityReportStore

    store = PostgresS3SecurityReportStore(dsn="postgres://fake", file_manager=MagicMock())
    conn = _Wrapper()

    async def ready() -> None:
        return None

    async def connection() -> _Wrapper:
        return conn

    monkeypatch.setattr(store, "_ensure_schema", ready)
    monkeypatch.setattr(store, "_get_connection", connection)

    with pytest.raises(QueryCanceledError):
        await store.index(MagicMock(**{"scope": {}, "severity_summary.model_dump.return_value": {}, "top_findings": []}))


@pytest.mark.asyncio
async def test_flows_result_storage_fetch_raises_statement_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from parrot.bots.flows.core.storage.backends import PostgresResultStorage

    backend = PostgresResultStorage(dsn="postgres://fake")
    backend._initialised.add("crew_executions")
    conn = _Wrapper()

    async def ensure() -> _Wrapper:
        return conn

    monkeypatch.setattr(backend, "_ensure", ensure)

    with pytest.raises(QueryCanceledError):
        await backend.fetch("crew_executions", "E1")


@pytest.mark.asyncio
async def test_sql_source_keeps_statement_timeout_as_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Wrapper()
    monkeypatch.setattr(sql_module, "AsyncDB", lambda *args, **kwargs: conn)
    source = sql_module.SQLQuerySource(sql="SELECT 1", driver="pg", dsn="postgres://fake")

    with pytest.raises(RuntimeError) as caught:
        await source.fetch()

    assert isinstance(caught.value.__cause__, QueryCanceledError)


@pytest.mark.asyncio
async def test_task_cancellation_is_not_swallowed_by_a_routed_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Wrapper()
    started = asyncio.Event()

    async def blocked(sentence: str, *args: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    conn.native.fetch = blocked
    monkeypatch.setattr(sql_module, "AsyncDB", lambda *args, **kwargs: conn)
    task = asyncio.create_task(sql_module.SQLQuerySource(sql="SELECT 1", driver="pg", dsn="postgres://fake").fetch())
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
