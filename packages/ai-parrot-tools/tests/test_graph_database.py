"""Behavioral acceptance tests for the graph database toolkit facade."""

from __future__ import annotations

import pytest

from parrot.knowledge.wiki.schema.graph_models import QueryRequest, RetrievalRequest
from parrot_tools.graph_database import GraphDatabaseToolkit


class _RuntimeDouble:
    """Typed runtime double that records every facade boundary call."""

    def __init__(self) -> None:
        self.context_requests: list[RetrievalRequest] = []
        self.described_table_ids: list[str] = []
        self.validated_requests: list[QueryRequest] = []
        self.executed_requests: list[QueryRequest] = []
        self.closed = False
        self.context_result = object()
        self.describe_result = object()
        self.validate_result = object()
        self.execute_result = object()

    async def context(self, request: RetrievalRequest) -> object:
        """Record a retrieval request and return the configured context."""
        self.context_requests.append(request)
        return self.context_result

    async def describe(self, table_id: str) -> object:
        """Record a table description request and return the configured node."""
        self.described_table_ids.append(table_id)
        return self.describe_result

    async def validate(self, request: QueryRequest) -> object:
        """Record a validation request and return the configured report."""
        self.validated_requests.append(request)
        return self.validate_result

    async def execute(self, request: QueryRequest) -> object:
        """Record an execution request and return the configured result."""
        self.executed_requests.append(request)
        return self.execute_result

    async def close(self) -> None:
        """Record closure of the runtime."""
        self.closed = True


def _query_request() -> QueryRequest:
    """Build a minimal typed query request for facade tests."""
    return QueryRequest(
        connection_id="connection",
        sql="SELECT 1",
        revision=1,
        generation=1,
    )


@pytest.mark.asyncio
async def test_exact_registered_tool_set() -> None:
    """Actual registration contains exactly the five final graphdb names."""
    toolkit = GraphDatabaseToolkit(_RuntimeDouble())

    assert set(toolkit.list_tool_names()) == {
        "graphdb_search_tables",
        "graphdb_describe_table",
        "graphdb_plan_join",
        "graphdb_validate_query",
        "graphdb_execute_query",
    }
    assert toolkit.prefix_separator == "_"


@pytest.mark.asyncio
async def test_generated_schemas_exclude_host_authority() -> None:
    """Generated schemas expose only operation inputs, never host authority or lifecycle methods."""
    toolkit = GraphDatabaseToolkit(_RuntimeDouble())
    tools = {tool.name: tool for tool in toolkit.get_tools()}

    expected_fields = {
        "graphdb_search_tables": {"question", "connection_id"},
        "graphdb_describe_table": {"table_id"},
        "graphdb_plan_join": {"connection_id", "table_ids", "question"},
        "graphdb_validate_query": {"request"},
        "graphdb_execute_query": {"request"},
    }
    for tool_name, fields in expected_fields.items():
        schema = tools[tool_name].args_schema.model_json_schema()
        assert set(schema["properties"]) == fields
        assert not {"subject", "credentials", "policy", "limits"}.intersection(schema["properties"])

    query_schema = tools["graphdb_validate_query"].args_schema.model_json_schema()
    request_schema = query_schema["$defs"]["QueryRequest"]
    assert set(request_schema["properties"]) == {"connection_id", "sql", "parameters", "revision", "generation"}
    assert "GraphAccess" not in query_schema.get("$defs", {})
    assert "GraphLimits" not in query_schema.get("$defs", {})
    assert "close" not in toolkit.list_tool_names()


@pytest.mark.asyncio
async def test_facade_delegates_typed_requests_without_host_authority() -> None:
    """All five public operations pass only their declared typed payloads to the runtime."""
    runtime = _RuntimeDouble()
    toolkit = GraphDatabaseToolkit(runtime)
    request = _query_request()

    assert await toolkit.search_tables("find accounts", "connection") is runtime.context_result
    assert await toolkit.describe_table("table:v2:encoded") is runtime.describe_result
    table_a = "table:v2:WyJjb25uZWN0aW9uIiwicGciLCJkYXRhYmFzZSIsInB1YmxpYyIsInRhYmxlLWEiXQ"
    table_b = "table:v2:WyJjb25uZWN0aW9uIiwicGciLCJkYXRhYmFzZSIsInB1YmxpYyIsInRhYmxlLWIiXQ"
    assert await toolkit.plan_join("connection", [table_a, table_b], "join accounts") is runtime.context_result
    assert await toolkit.validate_query(request) is runtime.validate_result
    assert await toolkit.execute_query(request) is runtime.execute_result

    assert runtime.context_requests[0] == RetrievalRequest(question="find accounts", connection_id="connection")
    assert runtime.context_requests[1] == RetrievalRequest(
        question="join accounts",
        connection_id="connection",
        table_ids=(table_a, table_b),
    )
    assert runtime.described_table_ids == ["table:v2:encoded"]
    assert runtime.validated_requests == [request]
    assert runtime.executed_requests == [request]


@pytest.mark.asyncio
async def test_direct_execute_does_not_reuse_validation_as_capability() -> None:
    """Direct execution reaches runtime.execute and never treats validation as authorization."""
    runtime = _RuntimeDouble()
    toolkit = GraphDatabaseToolkit(runtime)
    request = _query_request()

    await toolkit.execute_query(request)

    assert runtime.executed_requests == [request]
    assert runtime.validated_requests == []


@pytest.mark.asyncio
async def test_close_is_private_and_owned_by_toolkit() -> None:
    """Closing the toolkit delegates to its runtime without exposing a close tool."""
    runtime = _RuntimeDouble()
    toolkit = GraphDatabaseToolkit(runtime)

    await toolkit._close()

    assert runtime.closed is True
    assert "graphdb_close" not in toolkit.list_tool_names()


def test_describe_table_docstring_explains_column_rights() -> None:
    """The model-facing description names both column rights."""
    doc = GraphDatabaseToolkit.describe_table.__doc__ or ""
    assert "project" in doc and "use" in doc
