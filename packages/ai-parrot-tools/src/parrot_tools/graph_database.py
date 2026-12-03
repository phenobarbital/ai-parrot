"""Agent-facing facade for the governed graph query runtime."""

from __future__ import annotations

from typing import Any

from parrot.knowledge.wiki.schema.graph_models import (
    ExecutionResult,
    GraphContext,
    QueryRequest,
    RetrievalRequest,
    TableNode,
    ValidationReport,
)
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.tools.toolkit import AbstractToolkit


class GraphDatabaseToolkit(AbstractToolkit):
    """Expose only the governed graph retrieval and query operations."""

    tool_prefix: str = "graphdb"
    prefix_separator: str = "_"

    def __init__(self, runtime: GraphQueryRuntime, **kwargs: Any) -> None:
        """Initialize the toolkit with the host-owned graph runtime."""
        self._runtime = runtime
        super().__init__(**kwargs)

    async def search_tables(self, question: str, connection_id: str | None = None) -> GraphContext:
        """Search authorized tables and bridges, clarifying an ambiguous connection."""
        request = RetrievalRequest(question=question, connection_id=connection_id)
        return await self._runtime.context(request)

    async def describe_table(self, table_id: str) -> TableNode:
        """Describe visible columns and usage permissions without sampling rows."""
        return await self._runtime.describe(table_id)

    async def plan_join(self, connection_id: str, table_ids: list[str], question: str = "") -> GraphContext:
        """Return evidenced join paths without presenting ambiguous paths as executable."""
        request = RetrievalRequest(
            question=question,
            connection_id=connection_id,
            table_ids=tuple(table_ids),
        )
        return await self._runtime.context(request)

    async def validate_query(self, request: QueryRequest) -> ValidationReport:
        """Validate SQL without executing it; the report never authorizes later execution."""
        return await self._runtime.validate(request)

    async def execute_query(self, request: QueryRequest) -> ExecutionResult:
        """Revalidate and execute a bounded read without accepting caller policy or limits."""
        return await self._runtime.execute(request)

    async def _close(self) -> None:
        """Close only the graph runtime owned by this toolkit instance."""
        try:
            await self._runtime.close()
        finally:
            await super()._close()
