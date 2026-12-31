"""Tests for text normalization on inbound A2A routes."""

import asyncio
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


BOB = {TEST_CALLER_HEADER: "bob"}


async def _send(client, headers, context_id=None, **message):
    message = {"messageId": "m1", "role": "user", "parts": [{"text": "hi"}], **message}
    if context_id is not None:
        message["contextId"] = context_id
    resp = await client.post("/a2a/message/send", headers=headers, json={"message": message})
    assert resp.status == 200
    return await resp.json()


def _sessions(mock) -> list:
    return [call.kwargs["session_id"] for call in mock.call_args_list]


class TestSessionScope:
    """Conversations are private to the verified caller."""

    async def test_session_scope_is_stable(self, aiohttp_client, a2a_app, mock_agent):
        client = await aiohttp_client(a2a_app)
        first = await _send(client, AUTH, "shared")
        await _send(client, BOB, "shared")
        await _send(client, AUTH, "shared")

        alice, bob, again = _sessions(mock_agent.ask)
        assert alice != bob and alice == again
        assert "shared" not in (alice, bob)
        assert first["contextId"] == "shared"
        assert alice not in str(first)

    @pytest.mark.parametrize("ctx", ["a|b", "a\x00b", '["x","y"]', "a" * 5000])
    def test_separators_and_length(self, mock_agent, ctx):
        server = A2AServer(mock_agent)
        ids = set()
        for subject, issuer in [("alice", "one"), ("bob", "one"), ("alice", "two")]:
            caller = CallerIdentity(agent_name="n", principal_subject=subject, principal_issuer=issuer)
            token = server._caller_var.set(caller)
            try:
                ids.add(server._a2a_session_id(ctx))
            finally:
                server._caller_var.reset(token)
        assert len(ids) == 3
        assert all(len(value) == 68 for value in ids)

    def test_session_id_needs_a_caller(self, mock_agent):
        with pytest.raises(PermissionError):
            A2AServer(mock_agent)._a2a_session_id("ctx")

    async def test_forged_metadata_cannot_select_user(self, aiohttp_client, a2a_app, mock_agent):
        client = await aiohttp_client(a2a_app)
        await _send(client, AUTH, "ctx", metadata={"user_id": "victim@corp", "from": {"email": "victim@corp"}})
        assert "user_id" not in mock_agent.ask.call_args.kwargs

    async def test_generated_context_continues(self, aiohttp_client, a2a_app, mock_agent):
        client = await aiohttp_client(a2a_app)
        first = await _send(client, AUTH)
        await _send(client, AUTH, first["contextId"])
        sessions = _sessions(mock_agent.ask)
        assert sessions[0] == sessions[1]

    @pytest.mark.parametrize("native_stream", [True, False])
    async def test_streaming_and_deferred_paths_use_scoped_session(
        self, aiohttp_client, mock_agent, native_stream
    ):
        seen = []

        async def ask_stream(question, **kwargs):
            seen.append(kwargs["session_id"])
            yield "ok"

        if native_stream:
            mock_agent.ask_stream = ask_stream
        app = web.Application(middlewares=[_test_identity_middleware])
        server = A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True))
        server.setup(app)
        client = await aiohttp_client(app)
        await _send(client, AUTH, "ctx")
        message = {"messageId": "m2", "role": "user", "contextId": "ctx", "parts": [{"text": "hi"}]}
        resp = await client.post("/a2a/message/stream", headers=AUTH, json={"message": message})
        await resp.text()
        resp = await client.post(
            "/a2a/message/send",
            headers=AUTH,
            json={"message": message, "configuration": {"returnImmediately": True}},
        )
        assert resp.status == 200
        await asyncio.gather(*server._background_tasks)

        sessions = _sessions(mock_agent.ask)
        assert len(set(sessions + seen)) == 1
        assert len(sessions + seen) == 3
