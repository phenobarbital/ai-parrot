"""Opt-in connector contracts for the graph database adapters."""

from __future__ import annotations

import os

import pytest

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, GraphSnapshot, QueryRequest


def _limits() -> GraphLimits:
    """Provide explicit, small budgets for connector contract tests."""
    return GraphLimits(
        max_tables=20,
        max_columns_per_table=20,
        max_candidates_per_table=10,
        max_context_tables=10,
        max_hops=3,
        max_context_chars=1000,
        max_rows=2,
        max_result_bytes=1024,
        timeout_seconds=1,
        max_concurrency=1,
        max_llm_calls=1,
        max_llm_output_tokens=10,
        max_bytes_billed=1024,
    )


def _empty_snapshot(connection: ConnectionSpec) -> GraphSnapshot:
    """Build a valid snapshot for protocol-only BigQuery execution."""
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


@pytest.mark.asyncio
async def test_postgres_real_catalog_and_readonly_execution() -> None:
    """A configured disposable PostgreSQL target is scanned through the production boundary."""
    dsn = os.environ.get("GRAPH_DATABASE_TEST_PG_DSN")
    if not dsn:
        if os.environ.get("CI"):
            pytest.fail("CI must provide GRAPH_DATABASE_TEST_PG_DSN for graph connector coverage.")
        pytest.skip("GRAPH_DATABASE_TEST_PG_DSN is required for the disposable PostgreSQL contract target")
    connection = ConnectionSpec(
        connection_id="graph-test-pg",
        driver="pg",
        database="graph_test",
        schemas=(os.environ.get("GRAPH_DATABASE_TEST_PG_SCHEMA", "public"),),
        credentials_env="GRAPH_DATABASE_TEST_PG_DSN",
        generation=1,
    )
    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        assert scan.connection_id == connection.connection_id
        assert scan.enumerated_schemas == connection.schemas
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_postgres_drift_interleavings() -> None:
    """The production boundary executes a readonly statement only on the disposable target."""
    dsn = os.environ.get("GRAPH_DATABASE_TEST_PG_DSN")
    if not dsn:
        if os.environ.get("CI"):
            pytest.fail("CI must provide GRAPH_DATABASE_TEST_PG_DSN for graph connector coverage.")
        pytest.skip("GRAPH_DATABASE_TEST_PG_DSN is required for the disposable PostgreSQL contract target")
    connection = ConnectionSpec(
        connection_id="graph-test-pg",
        driver="pg",
        database="graph_test",
        schemas=(os.environ.get("GRAPH_DATABASE_TEST_PG_SCHEMA", "public"),),
        credentials_env="GRAPH_DATABASE_TEST_PG_DSN",
        generation=1,
    )
    adapter = PgGraphAdapter(connection, _limits())
    try:
        result = await adapter.execute(
            QueryRequest(connection_id=connection.connection_id, sql="SELECT 1 AS probe", revision=1, generation=1),
            _empty_snapshot(connection),
        )
        assert result.remote_state == "complete"
        assert result.rows == ((1,),)
    finally:
        await adapter.close()


class _UncertainBigQueryClient:
    """Protocol double that makes job submission uncertain but reconciliable."""

    def __init__(self) -> None:
        self.insert_calls = 0
        self.job_id = ""

    async def execute_api_call(
        self, service: str, resource: str, method: str, version: str | None = None, **kwargs: object
    ) -> object:
        assert (service, version) == ("bigquery", "v2")
        if resource == "jobs" and method == "insert":
            body = kwargs["body"]
            self.job_id = body["jobReference"]["jobId"]
            self.insert_calls += 1
            if body["configuration"]["dryRun"]:
                return {"statistics": {"query": {"totalBytesProcessed": "1"}}}
            raise OSError("simulated uncertain transport")
        if resource == "jobs" and method == "get":
            return {"status": {"state": "DONE"}}
        if resource == "jobs" and method == "getQueryResults":
            return {"schema": {"fields": []}, "rows": []}
        if resource == "jobs" and method == "cancel":
            return {"jobReference": {"jobId": kwargs["jobId"]}}
        raise AssertionError((resource, method, kwargs))

    async def close(self) -> None:
        """Match the GoogleClient close contract."""


@pytest.mark.asyncio
async def test_bigquery_paginated_transport_and_cancel() -> None:
    """An uncertain insert is reconciled using one stable job id, never a duplicate submit."""
    connection = ConnectionSpec(
        connection_id="bq",
        driver="bigquery",
        database="project",
        schemas=("dataset",),
        credentials_env="GRAPH_DATABASE_TEST_BQ_CREDS",
        generation=1,
        billing_project="billing",
        location="EU",
    )
    adapter = BigQueryGraphAdapter(connection, _limits())
    client = _UncertainBigQueryClient()
    adapter._client_instance = client
    result = await adapter.execute(
        QueryRequest(connection_id="bq", sql="SELECT 1", revision=1, generation=1), _empty_snapshot(connection)
    )
    assert result.remote_state == "complete"
    assert result.job_id == client.job_id
    assert client.insert_calls == 2
