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
        """Search authorized tables and bridges, clarifying an ambiguous connection or join.

        A needs_clarification result may list ``alternatives``: each is one join path as an ordered list of
        relation ids from ``relations``; paths linking the same two end tables are the options for that pair.
        ``join_paths`` holds only the unambiguous joins. Ask the user which option to use. A relation whose
        state is not "eligible" is an unverified candidate: never join on it, queries using it are rejected.
        """
        request = RetrievalRequest(question=question, connection_id=connection_id)
        return await self._runtime.context(request)

    async def describe_table(self, table_id: str) -> TableNode:
        """Describe the columns visible to the subject without sampling rows.

        Each column carries the subject's rights: ``project`` true means it may be returned in the SELECT list;
        ``use`` true means it may appear in WHERE, JOIN ON, GROUP BY and ORDER BY. Never select a column whose
        ``project`` is false, even when ``use`` is true.
        """
        return await self._runtime.describe(table_id)

    async def plan_join(self, connection_id: str, table_ids: list[str], question: str = "") -> GraphContext:
        """Return evidenced join paths without presenting ambiguous paths as executable.

        ``join_paths`` holds only the unambiguous joins. When status is needs_clarification, each entry of
        ``alternatives`` is one join path as an ordered list of relation ids from ``relations``; paths linking
        the same two end tables are the options for that pair, so ask the user which one to use. A relation
        whose state is not "eligible" is an unverified candidate: never join on it, queries using it are
        rejected.
        """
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
