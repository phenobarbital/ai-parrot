"""Behavioral tests for bounded graph database adapters."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import pytest

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import (
    ConnectionSpec,
    GraphLimits,
    GraphSnapshot,
    QueryRequest,
    SamplePolicy,
)


def _limits() -> GraphLimits:
    """Create compact host-owned limits for adapter tests."""
    return GraphLimits(
        max_tables=25,
        max_columns_per_table=10,
        max_candidates_per_table=10,
        max_context_tables=10,
        max_hops=3,
        max_context_chars=1000,
        max_rows=2,
        max_result_bytes=100,
        timeout_seconds=2,
        max_concurrency=1,
        max_llm_calls=1,
        max_llm_output_tokens=10,
        max_bytes_billed=50,
    )


def _snapshot(connection: ConnectionSpec) -> GraphSnapshot:
    """Return a valid empty snapshot for transport-only execution tests."""
    return GraphSnapshot(
        connection_id=connection.connection_id,
        generation=connection.generation,
        revision=1,
        tables=(),
        relations=(),
        categories=(),
        communities=(),
        taxonomy_version="test",
        enrichment_digest="test",
        failed_objects={},
    )


class _Transaction:
    """Record the requested transaction options."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *args: Any) -> None:
        return None


class _PgConnection:
    """Asyncpg-shaped execution double with a bounded cursor."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self, **kwargs: Any) -> _Transaction:
        self.calls.append(("transaction", (kwargs,)))
        return _Transaction()

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append((sql, args))

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, str]:
        self.calls.append((sql, args))
        return {"oid": "1", "relfilenode": "2", "relnatts": "3"}

    async def _rows(self) -> AsyncIterator[dict[str, Any]]:
        yield {"number": 1}
        yield {"number": 2}
        yield {"number": 3}

    def cursor(self, sql: str, *args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        self.calls.append((sql, args))
        return self._rows()


class _PgToolkit:
    """Private toolkit replacement exposing only the approved raw boundary."""

    def __init__(self, connection: _PgConnection) -> None:
        self.connection = connection
        self.started = 0
        self.stopped = 0

    async def start(self) -> None:
        self.started += 1

    async def stop(self) -> None:
        self.stopped += 1

    @asynccontextmanager
    async def _acquire_asyncdb_connection(self) -> AsyncIterator[_PgConnection]:
        yield self.connection


class _BigQueryClient:
    """Raw BigQuery protocol double; it does not synthesize adapter metadata."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.inserts = 0
        self.closed = 0

    async def execute_api_call(
        self, service: str, resource: str, method: str, version: str | None = None, **kwargs: Any
    ) -> Any:
        assert service == "bigquery"
        assert version == "v2"
        self.calls.append((resource, method, kwargs))
        if resource == "datasets":
            return {"datasets": [{"datasetReference": {"datasetId": "d1"}}]}
        if resource == "tables" and method == "list":
            token = kwargs.get("pageToken")
            if token is None:
                return {"tables": [{"tableReference": {"datasetId": "d1", "tableId": "one"}}], "nextPageToken": "next"}
            return {"tables": [{"tableReference": {"datasetId": "d1", "tableId": "two"}}]}
        if resource == "tables":
            return {"type": "TABLE", "schema": {"fields": [{"name": "id", "type": "INT64", "mode": "REQUIRED"}]}}
        if resource == "jobs" and method == "insert":
            self.inserts += 1
            body = kwargs["body"]
            if body["configuration"]["dryRun"]:
                return {"statistics": {"query": {"totalBytesProcessed": "4"}}}
            return {"jobReference": body["jobReference"]}
        if resource == "jobs" and method == "get":
            return {"status": {"state": "DONE"}}
        if resource == "jobs" and method == "getQueryResults":
            return {"schema": {"fields": [{"name": "answer"}]}, "rows": [{"f": [{"v": "42"}]}]}
        if resource == "jobs" and method == "cancel":
            return {"jobReference": {"jobId": kwargs["jobId"]}}
        raise AssertionError((resource, method, kwargs))

    async def close(self) -> None:
        self.closed += 1


@pytest.mark.asyncio
async def test_pg_same_session_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    """One readonly session binds parameters and stops at the configured row cap."""
    monkeypatch.setenv("TEST_PG_DSN", "postgresql://test")
    connection = ConnectionSpec(
        connection_id="pg", driver="pg", database="db", schemas=("public",), credentials_env="TEST_PG_DSN", generation=1
    )
    adapter = PgGraphAdapter(connection, _limits())
    raw = _PgConnection()
    adapter._toolkit = _PgToolkit(raw)
    result = await adapter.execute(
        QueryRequest(
            connection_id="pg",
            sql="SELECT :value",
            parameters=({"name": "value", "type": "int64", "value": 9},),
            revision=1,
            generation=1,
        ),
        _snapshot(connection),
    )
    assert result.rows == ((1,), (2,))
    assert result.truncated is True
    assert raw.calls[0] == ("transaction", ({"isolation": "read_committed", "readonly": True},))
    assert any("SELECT $1" in call[0] and call[1] == (9,) for call in raw.calls)


@pytest.mark.asyncio
async def test_complete_catalog_and_facets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pagination reaches every dataset/table and retains BigQuery facet availability."""
    connection = ConnectionSpec(
        connection_id="bq",
        driver="bigquery",
        database="project",
        schemas=("d1",),
        credentials_env="TEST_BQ_CREDS",
        generation=1,
        billing_project="billing",
        location="EU",
    )
    adapter = BigQueryGraphAdapter(connection, _limits())
    client = _BigQueryClient()
    adapter._client_instance = client
    scan = await adapter.scan()
    assert [table.ref.table for table in scan.tables] == ["one", "two"]
    assert all(table.facets["unique_keys"].state == "unsupported" for table in scan.tables)
    assert sum(1 for resource, method, _ in client.calls if resource == "tables" and method == "list") == 2


@pytest.mark.asyncio
async def test_bigquery_job_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """The production boundary sends named parameters, location, and hard budgets."""
    connection = ConnectionSpec(
        connection_id="bq",
        driver="bigquery",
        database="project",
        schemas=("d1",),
        credentials_env="TEST_BQ_CREDS",
        generation=1,
        billing_project="billing",
        location="EU",
    )
    adapter = BigQueryGraphAdapter(connection, _limits())
    client = _BigQueryClient()
    adapter._client_instance = client
    result = await adapter.execute(
        QueryRequest(
            connection_id="bq",
            sql="SELECT @answer",
            parameters=({"name": "answer", "type": "int64", "value": 42},),
            revision=1,
            generation=1,
        ),
        _snapshot(connection),
    )
    inserts = [kwargs["body"] for resource, method, kwargs in client.calls if resource == "jobs" and method == "insert"]
    assert result.rows == (("42",),)
    assert len(inserts) == 2
    assert inserts[1]["jobReference"]["location"] == "EU"
    assert inserts[1]["configuration"]["query"]["maximumBytesBilled"] == "50"
    assert inserts[1]["configuration"]["query"]["queryParameters"] == [
        {"name": "answer", "parameterType": {"type": "INT64"}, "parameterValue": {"value": "42"}}
    ]


@pytest.mark.asyncio
async def test_disabled_sampling_and_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled sampling reaches neither transport and close is idempotent."""
    monkeypatch.setenv("TEST_PG_DSN", "postgresql://test")
    pg_connection = ConnectionSpec(
        connection_id="pg", driver="pg", database="db", schemas=("public",), credentials_env="TEST_PG_DSN", generation=1
    )
    pg = PgGraphAdapter(pg_connection, _limits())
    raw = _PgConnection()
    toolkit = _PgToolkit(raw)
    pg._toolkit = toolkit
    assert await pg.sample(_snapshot(pg_connection), SamplePolicy(max_rows=1, max_bytes=10), access=None) == {}  # type: ignore[arg-type]
    assert toolkit.started == 0
    await pg.close()
    await pg.close()
    assert toolkit.stopped == 1
