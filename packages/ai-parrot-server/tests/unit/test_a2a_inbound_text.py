"""Tests for text normalization on inbound A2A routes."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from pytest_aiohttp.plugin import AiohttpClient

from parrot.a2a.models import AgentCapabilities
from parrot.a2a.security import CallerIdentity
from parrot.a2a.server import A2AServer


TEST_CALLER_HEADER = "X-Test-Caller"
AUTH = {TEST_CALLER_HEADER: "alice"}


@web.middleware
async def _test_identity_middleware(request, handler):
    """Test-only stand-in for A2ASecurityMiddleware: a header names the verified caller."""
    subject = request.headers.get(TEST_CALLER_HEADER)
    if subject:
        request["a2a_identity"] = CallerIdentity(
            agent_name=subject, principal_subject=subject, principal_issuer="test-issuer"
        )
    return await handler(request)


@pytest.fixture
def mock_agent() -> MagicMock:
    """Provide an agent whose streaming fallback delegates to ask."""
    agent = MagicMock()
    agent.name = "TestAgent"
    agent.description = "Test"
    agent.tags = []
    agent.ask = AsyncMock(return_value="Hello from agent")
    agent.tool_manager = None
    agent.tools = []
    del agent.ask_stream
    return agent


@pytest.fixture
def a2a_app(mock_agent: MagicMock) -> web.Application:
    """Mount A2A routes with streaming enabled."""
    app = web.Application(middlewares=[_test_identity_middleware])
    server = A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True))
    server.setup(app, url="https://test.example.com/a2a")
    return app


async def test_message_send_normalizes_text(
    aiohttp_client: AiohttpClient, a2a_app: web.Application, mock_agent: MagicMock
) -> None:
    """Normalize the text passed to the agent by the v0.3 send route."""
    client = await aiohttp_client(a2a_app)
    resp = await client.post(
        "/a2a/message/send",
        json={
            "message": {
                "messageId": "m1",
                "role": "user",
                "parts": [{"kind": "text", "text": "Hel\u200blo\U000e0041 world"}],
            }
        },
        headers=AUTH,
    )
    assert resp.status == 200
    assert mock_agent.ask.call_args.args[0] == "Hello world"


async def test_message_stream_normalizes_text(
    aiohttp_client: AiohttpClient, a2a_app: web.Application, mock_agent: MagicMock
) -> None:
    """Normalize the text passed to the agent by the v1.0 stream route."""
    client = await aiohttp_client(a2a_app)
    resp = await client.post(
        "/a2a/message:stream",
        headers={**AUTH, "A2A-Version": "1.0"},
        json={
            "message": {
                "messageId": "m1",
                "role": "ROLE_USER",
                "parts": [{"kind": "text", "text": "Hel\u200blo\U000e0041 world"}],
            }
        },
    )
    assert resp.status == 200
    await resp.text()
    assert mock_agent.ask.call_args.args[0] == "Hello world"
