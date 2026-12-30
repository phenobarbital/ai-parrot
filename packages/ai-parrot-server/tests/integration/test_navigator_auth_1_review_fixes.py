"""FEAT-1089 review fixes: one regression test per major ledger issue."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import inspect
import pytest
from aiohttp import web
from navigator_session.conf import SESSION_OBJECT, SESSION_REQUEST_KEY, SESSION_STORAGE

from parrot.auth.permission import PermissionContext, UserSession
from parrot.tools.manager import ToolManager, protected_dispatch


class _Request(dict):
    app: dict = {}


def _context() -> PermissionContext:
    return PermissionContext(session=UserSession(user_id="alice", tenant_id="org-a", roles=frozenset()))


@pytest.mark.asyncio
async def test_websocket_mcp_awaits_authentication():
    """issue:0936372e2864 — an accepted request reaches the info document, not a coroutine."""
    from parrot.mcp.transports.websocket import WebSocketMCPServer

    server = MagicMock()
    server._authenticate_request = AsyncMock(return_value=None)
    server.tools = {}
    server.ws_path = "/ws"
    server.config = SimpleNamespace(name="s", version="1", description="d", base_path="/mcp")

    response = await WebSocketMCPServer._handle_info(server, MagicMock())

    assert isinstance(response, web.Response)
    server._authenticate_request.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,live", [(None, False), ({"user_id": "alice"}, True)])
async def test_stream_turn_reloads_the_cookie_session(stored, live):
    """issue:48980187bb63 — a logged-out session does not survive on the handshake request."""
    from parrot.handlers.stream import StreamHandler

    storage = MagicMock()
    storage.load_session = AsyncMock(return_value=stored)
    request = _Request({SESSION_STORAGE: storage, SESSION_OBJECT: {"user_id": "alice"}, SESSION_REQUEST_KEY: {}})

    assert await StreamHandler()._reload_session(request) is live
    assert request.get(SESSION_OBJECT) == stored


@pytest.mark.asyncio
async def test_stream_turn_fails_closed_when_the_session_cannot_be_read():
    from parrot.handlers.stream import StreamHandler

    storage = MagicMock()
    storage.load_session = AsyncMock(side_effect=RuntimeError("redis down"))

    assert await StreamHandler()._reload_session(_Request({SESSION_STORAGE: storage})) is False


@pytest.mark.asyncio
async def test_permission_is_checked_again_after_a_confirmation_wait():
    """issue:a3e4201a0e34 — a revocation during the human wait stops the tool body."""
    ran: list[str] = []
    revoked = False

    async def _tool() -> str:
        ran.append("ran")
        return "ok"

    async def _confirm(**kwargs):
        nonlocal revoked
        revoked = True
        return SimpleNamespace(allowed=True, parameters=None, status="confirmed", reason="")

    async def _check(name: str) -> None:
        if revoked:
            raise PermissionError("revoked")

    tools = ToolManager()
    tools.register_tool(name="t", description="t", input_schema={"type": "object", "properties": {}}, function=_tool)
    tools.set_confirmation_guard(SimpleNamespace(confirm=_confirm))

    with protected_dispatch(_context(), _check), pytest.raises((PermissionError, ValueError)):
        await tools.execute_tool("t", {})

    assert ran == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "evaluator,status",
    [
        (None, 503),
        (SimpleNamespace(check_access=MagicMock(side_effect=RuntimeError("down"))), 503),
        (SimpleNamespace(check_access=MagicMock(return_value=SimpleNamespace())), 503),
        (SimpleNamespace(check_access=MagicMock(return_value=SimpleNamespace(allowed=False))), 403),
        (SimpleNamespace(check_access=MagicMock(return_value=SimpleNamespace(allowed=True))), None),
    ],
)
async def test_studio_gate_fails_closed(evaluator, status):
    """issue:a88e74a3460c — only an explicit allow opens a Studio mutation."""
    from parrot.handlers.studio._base._pbac import _StudioPbacMixin

    view = _StudioPbacMixin()
    view.logger = MagicMock()
    view._get_pbac_evaluator = lambda: evaluator
    view._build_eval_context = AsyncMock(return_value=object())
    view.json_response = lambda body, status=200: status

    assert await view._pbac_gate("agents", "astudio:agents:create") == status


def test_infographic_service_resource_is_one_the_pbac_helper_accepts():
    """issue:4ea4d2a4aa46 — the helper refuses "*"."""
    from parrot.handlers.infographic import _SERVICE_RESOURCE

    assert _SERVICE_RESOURCE not in ("", "*")


def test_websocket_mcp_session_owner_differs_per_principal():
    """A live session id is only reusable by the principal that opened it."""
    from parrot.mcp.transports.websocket import WebSocketMCPServer

    server = MagicMock()
    server.config = SimpleNamespace(api_key_header="X-API-Key")

    def _owner(mcp_user=None, headers=None):
        request = _Request({"mcp_user": mcp_user} if mcp_user else {})
        request.headers = headers or {}
        return WebSocketMCPServer._session_owner(server, request)

    assert _owner({"user_id": "alice"}) != _owner({"user_id": "bob"})
    assert _owner({"user_id": "alice"}) == _owner({"user_id": "alice"})
    assert _owner(headers={"X-API-Key": "a"}) != _owner(headers={"X-API-Key": "b"})


@pytest.mark.asyncio
async def test_websocket_mcp_gives_another_principal_a_fresh_session(aiohttp_client):
    """Over a real socket: the live session is not closed and not taken over."""
    from parrot.mcp.config import MCPServerConfig
    from parrot.mcp.transports.websocket import WebSocketMCPServer

    server = WebSocketMCPServer(MCPServerConfig(name="t"))
    app = web.Application()
    app.router.add_get("/ws", server._handle_websocket)
    client = await aiohttp_client(app)

    first = await client.ws_connect("/ws", headers={"Authorization": "a", "X-MCP-Session-Id": "s1"})
    assert (await first.receive_json())["params"]["sessionId"] == "s1"
    other = await client.ws_connect("/ws", headers={"Authorization": "b", "X-MCP-Session-Id": "s1"})
    assert (await other.receive_json())["params"]["sessionId"] != "s1"

    again = await client.ws_connect("/ws", headers={"Authorization": "a", "X-MCP-Session-Id": "s1"})
    assert (await again.receive_json())["params"]["sessionId"] == "s1"
    assert "s1" in server.sessions
    for socket in (first, other, again):
        await socket.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "method_name", "action"),
    [("put", None, "agent:configure"), ("get", "debug", "agent:configure"), ("get", "mcp_servers", "agent:chat")],
)
async def test_agent_talk_side_routes_check_the_policy_before_loading_the_agent(method, method_name, action):
    """PUT, debug and the MCP listing stop at the policy decision."""
    from parrot.handlers.agent import AgentTalk

    denied = object()
    match_info = {"agent_id": "finance", "method_name": method_name}
    handler = SimpleNamespace(
        request=SimpleNamespace(match_info=match_info, app={}),
        _check_pbac_agent_access=AsyncMock(return_value=denied),
    )

    assert await inspect.unwrap(getattr(AgentTalk, method))(handler) is denied
    handler._check_pbac_agent_access.assert_awaited_once_with(agent_id="finance", action=action)


@pytest.mark.parametrize(
    ("name", "action"),
    [
        ("ask", "agent:chat"),
        ("weekly_report", "agent:chat"),
        ("shutdown", "agent:configure"),
        ("refresh_data", "agent:configure"),
        ("attached", "agent:configure"),
    ],
)
def test_only_conversation_and_host_methods_are_callable_with_chat(name, action):
    """Framework methods, host overrides of them and attached callables need agent:configure."""
    from parrot.handlers.navigator_access import method_invocation_action

    framework = type("Framework", (), {"__module__": "parrot.bots.fake"})
    framework.ask = framework.shutdown = framework.refresh_data = lambda self: None
    host = type("Host", (framework,), {"weekly_report": lambda self: None, "refresh_data": lambda self: None})
    bot = host()
    bot.attached = lambda: None

    assert method_invocation_action(bot, name) == action


@pytest.mark.asyncio
@pytest.mark.parametrize("admitted", [True, False])
async def test_tool_gate_refuses_without_tool_execute(monkeypatch, admitted):
    """A refused decision, or no recorded admission, stops the dispatch and is remembered."""
    from aiohttp import web

    from parrot.handlers import navigator_access

    async def _deny(request, *, action, resource_name):
        raise web.HTTPForbidden(reason="Access denied")

    monkeypatch.setattr(navigator_access, "authorize_protected_action", _deny)
    context = SimpleNamespace(user_id="u", tenant_id="t") if admitted else None
    gate = navigator_access.ToolGate(object(), context)

    for tool_name in ("first", "second"):
        with pytest.raises(web.HTTPForbidden):
            await gate(tool_name)
    assert gate.denial_status == 403
