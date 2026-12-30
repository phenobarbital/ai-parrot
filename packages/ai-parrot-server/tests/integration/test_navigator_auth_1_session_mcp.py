"""FEAT-1089 review fix: requested MCP servers stay on the caller's session (issue:3555519827a4)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest


@pytest.mark.asyncio
async def test_requested_mcp_servers_never_reach_the_shared_agent():
    """issue:3555519827a4 — they are connected on the caller's session ToolManager."""
    from parrot.handlers.agent import AgentTalk

    session_tools = MagicMock()
    agent = MagicMock()
    agent.name = "shared"
    agent.tool_manager.clone.return_value = session_tools
    handler = MagicMock()
    handler._add_mcp_servers_to_tool_manager = AsyncMock()
    session: dict = {}

    result = await AgentTalk._add_session_mcp_servers(handler, agent, session, None, [{"name": "m"}])

    assert result is session_tools
    assert list(session.values()) == [session_tools]
    handler._add_mcp_servers_to_tool_manager.assert_awaited_once_with(session_tools, [{"name": "m"}])
    agent.add_mcp_server.assert_not_called()
