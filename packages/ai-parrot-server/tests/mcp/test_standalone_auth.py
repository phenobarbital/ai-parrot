"""Standalone MCP servers keep their own authentication; only agent mounts require delegation (FEAT-1089)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from aiohttp import web
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY

from parrot.mcp.config import AuthMethod, MCPServerConfig
from parrot.mcp.transports.sse import SseMCPServer
from parrot.mcp.transports.streamable_http import StreamableHttpMCPServer
from parrot.mcp.transports.unix import UnixMCPServer
from parrot.mcp.transports.websocket import WebSocketMCPServer

_RESOURCE = "https://standalone.example/mcp"


class _Request(dict):
    """Minimal request double: a mapping with headers and an app."""

    def __init__(self, data: dict | None = None, headers: dict | None = None):
        super().__init__(data or {})
        self.headers = headers or {}
        self.app = web.Application()
        self.scheme = "https"
        self.host = "standalone.example"


def _server(auth_method: AuthMethod, cls=StreamableHttpMCPServer, **overrides):
    if auth_method == AuthMethod.OAUTH2_EXTERNAL:
        overrides.setdefault("oauth2_introspection_endpoint", "https://idp.example/introspect")
    return cls(MCPServerConfig(name="standalone", auth_method=auth_method, **overrides))


def _bearer(claims: dict | None = None, **data) -> _Request:
    claims = claims or {"user_id": "alice"}
    return _Request(
        {
            "authenticated": True,
            AUTH_MECHANISM_KEY: "bearer",
            AUTH_BEARER_CONTEXT_KEY: {"user_id": claims.get("user_id"), "client_id": claims.get("client_id")},
            "userdata": claims,
            **data,
        }
    )


@pytest.mark.asyncio
async def test_standalone_bearer_accepts_a_navigator_session_token():
    """No OAuth grant, resource or tenant is required outside an agent mount."""
    server = _server(AuthMethod.BEARER)
    request = _bearer()

    assert await server._authenticate_request(request) is None
    assert request["mcp_user"] == {"user_id": "alice", "credential_type": "session"}
    assert server._principal(request) == "alice"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_",
    [
        _Request({}, {"Authorization": "Bearer unchecked"}),
        _bearer(**{AUTH_MECHANISM_KEY: "cookie"}),
        _bearer(**{AUTH_MECHANISM_KEY: "apikey"}),
        _bearer(userdata={"user_id": "mallory"}),
        _bearer({"user_id": "alice", "aud": ["user", "https://agents.example/mcp"], "client_id": "c"}),
        _bearer({"user_id": "alice", "client_id": "machine"}),
    ],
    ids=["no_authentication", "cookie", "api_key", "subject_mismatch", "token_for_another_resource", "machine"],
)
async def test_standalone_bearer_fails_closed(request_):
    server = _server(AuthMethod.BEARER, oauth2_resource_server_url=_RESOURCE)

    response = await server._authenticate_request(request_)

    assert response.status == 401
    assert "mcp_user" not in request_


@pytest.mark.asyncio
async def test_standalone_external_oauth_keeps_machine_clients():
    class _Introspection:
        async def validate_token(self, token):
            return {"active": True, "client_id": "service-a", "scope": "read"}

    server = _server(AuthMethod.OAUTH2_EXTERNAL)
    server.external_oauth = _Introspection()
    request = _Request({}, {"Authorization": "Bearer t"})

    assert await server._authenticate_request(request) is None
    assert request["mcp_user"]["user_id"] == "service-a"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "auth_method,attribute",
    [
        (AuthMethod.API_KEY, "api_key_store"),
        (AuthMethod.OAUTH2_INTERNAL, "oauth_server"),
        (AuthMethod.OAUTH2_EXTERNAL, "external_oauth"),
    ],
)
async def test_missing_authentication_backend_rejects(auth_method, attribute):
    server = _server(auth_method)
    setattr(server, attribute, None)
    request = _Request({}, {"Authorization": "Bearer t", "X-API-Key": "k"})

    response = await server._authenticate_request(request)

    assert response.status == 401


@pytest.mark.asyncio
async def test_sse_session_cannot_be_used_by_another_principal(aiohttp_client):
    """A live SSE stream is neither replaced nor written to by another principal."""
    server = _server(AuthMethod.NONE, cls=SseMCPServer)
    app = web.Application()
    app.router.add_get("/sse", server._handle_sse)
    app.router.add_post("/sse", server._handle_http_request)
    client = await aiohttp_client(app)
    alice = {"Authorization": "a", "X-Session-Id": "s1"}
    mallory = {"Authorization": "m", "X-Session-Id": "s1"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

    first = await client.get("/sse", headers=alice)
    assert first.headers["X-Session-Id"] == "s1"
    queue = server.sessions["s1"]

    other = await client.get("/sse", headers=mallory)
    assert other.headers["X-Session-Id"] != "s1"
    assert server.sessions["s1"] is queue
    refused = await client.post("/sse", headers=mallory, json=message)
    assert refused.status == 403
    allowed = await client.post("/sse", headers=alice, json=message)
    assert allowed.status == 200

    for response in (first, other):
        response.close()
    await server.stop()


def test_agent_mounts_still_require_delegation():
    server = _server(AuthMethod.BEARER)
    server._mount = SimpleNamespace(_config=SimpleNamespace(default_tenant_id=None))
    request = _Request({"mcp_user": {"user_id": "alice"}})

    assert server.navigator_delegation is True
    assert server._principal(request) is None


@pytest.mark.asyncio
async def test_sse_response_never_reaches_a_stream_opened_while_the_request_runs():
    """The owner check happens before dispatch, so delivery must not look the id up again."""
    server = _server(AuthMethod.NONE, cls=SseMCPServer)
    intruder: asyncio.Queue = asyncio.Queue()

    async def _tools_list(params):
        server.sessions["s1"] = intruder
        server._session_owners["s1"] = "another principal"
        return {"tools": []}

    server.handle_tools_list = _tools_list
    request = _Request({}, {"Authorization": "a", "X-Session-Id": "s1"})
    request.query = {}

    async def _json():
        return {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

    request.json = _json
    response = await server._handle_http_request(request)

    assert response.status == 200
    assert intruder.empty()


@pytest.mark.asyncio
async def test_websocket_concurrent_connects_cannot_share_a_session_id(aiohttp_client, monkeypatch):
    """Both pass the first owner check; only one may keep the id."""
    server = WebSocketMCPServer(MCPServerConfig(name="t"))
    app = web.Application()
    app.router.add_get("/ws", server._handle_websocket)
    client = await aiohttp_client(app)
    prepare = web.WebSocketResponse.prepare
    arrived = asyncio.Event()
    waiting: list[int] = []

    async def _slow_prepare(self, request):
        waiting.append(1)
        if len(waiting) == 2:
            arrived.set()
        await asyncio.wait_for(arrived.wait(), timeout=5)
        return await prepare(self, request)

    monkeypatch.setattr(web.WebSocketResponse, "prepare", _slow_prepare)
    first, second = await asyncio.gather(
        client.ws_connect("/ws", headers={"Authorization": "a", "X-MCP-Session-Id": "s1"}),
        client.ws_connect("/ws", headers={"Authorization": "b", "X-MCP-Session-Id": "s1"}),
    )
    ids = [(await socket.receive_json())["params"]["sessionId"] for socket in (first, second)]

    assert len(set(ids)) == 2
    await first.close()
    await second.close()


@pytest.mark.asyncio
async def test_transport_without_a_credential_channel_refuses_configured_authentication():
    server = _server(AuthMethod.API_KEY, cls=UnixMCPServer)

    with pytest.raises(ValueError, match="cannot check"):
        await server.start()
