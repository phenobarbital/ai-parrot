"""Real StreamHandler ↔ rewritten ServerAgentProxy round-trip (FEAT-573 TASK-3416, spec §4 row 3)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from navigator_auth.abac.context import bearer_context_from_claims
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY
from navigator_session.conf import SESSION_OBJECT

from parrot.cli.events import ToolFinished, ToolStarted
from parrot.cli.loaders import ServerAgentProxy
from parrot.handlers.stream import StreamHandler
from parrot.models.basic import CompletionUsage
from parrot.models.responses import AIMessage
from parrot.tools.abstract import AbstractTool, ToolResult

from ..conftest import navigator_pdp, navigator_session


class _OkTool(AbstractTool):
    async def _execute(self, **kwargs) -> ToolResult:
        return ToolResult(status="success", result="ok")


class _FakeBot:
    name = "alpha"

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator["_FakeBot"]:
        """Provide the request session contract used by StreamHandler."""
        yield self

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[Any]:
        yield "Hel"
        await _OkTool(name="MathTool").execute()
        # Give the loop a chance to flush AfterToolCallEvent's fire-and-forget
        # forward-to-global task before the next delta (pattern: TASK-3409
        # test_stream_tool_events.py:36-41).
        await asyncio.sleep(0.01)
        yield "lo"
        yield AIMessage(input=prompt, output="Hello", model="m", provider="p", usage=CompletionUsage())


class _BotManager:

    async def get_user_bot(self, request: web.Request, bot_id: str) -> None:
        """Keep the tests on the system-bot resolution path."""
        return None

    async def get_bot(self, bot_id: str) -> Any:
        return _FakeBot() if bot_id == "alpha" else None


@web.middleware
async def _bearer_identity_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    """Stand in for Navigator's native authentication of the CLI's bearer token ``t``."""
    if request.headers.get("Authorization") == "Bearer t":
        claims = {"user_id": "cli-test-user"}
        request["authenticated"] = True
        request[AUTH_MECHANISM_KEY] = "bearer"
        request[AUTH_BEARER_CONTEXT_KEY] = bearer_context_from_claims(claims)
        request["userdata"] = claims
        request[SESSION_OBJECT] = navigator_session("cli-test-user")
    return await handler(request)


@pytest.fixture
async def server():
    app = web.Application(middlewares=[_bearer_identity_middleware])
    app["abac"] = navigator_pdp()
    app["bot_manager"] = _BotManager()
    StreamHandler().configure_routes(app)
    app.router.add_get(
        "/api/v1/bots", lambda r: web.json_response({"agents": [{"name": "alpha", "tags": []}], "total": 1})
    )
    app.router.add_get("/api/v1/chatbots/{name}", lambda r: web.json_response({"chatbot": r.match_info["name"]}))
    srv = TestServer(app)
    await srv.start_server()
    yield srv
    await srv.close()


async def test_server_mode_end_to_end(server):
    proxy = ServerAgentProxy(str(server.make_url("")), token="t")
    try:
        assert [a["name"] for a in await proxy.list_agents()] == ["alpha"]
        bot = await proxy.load("alpha")
        items = [item async for item in bot.ask_stream("hi", session_id="s")]

        deltas = [item for item in items if isinstance(item, str)]
        started = [item for item in items if isinstance(item, ToolStarted)]
        finished = [item for item in items if isinstance(item, ToolFinished)]
        finals = [item for item in items if not isinstance(item, (str, ToolStarted, ToolFinished))]

        assert deltas == ["Hel", "lo"]
        assert len(started) == 1 and len(finished) == 1
        assert started[0].call_id == finished[0].call_id
        assert started[0].tool_name == "MathTool"
        assert finished[0].tool_name == "MathTool"
        assert len(finals) == 1
        assert finals[0].output == "Hello"
    finally:
        await proxy.close()
