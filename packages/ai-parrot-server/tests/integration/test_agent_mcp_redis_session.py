"""AgentTalk MCP lifecycle through PATCH, GET and POST with a local transport double."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from aiohttp import ClientRequest, ClientSession, TCPConnector, web
from aiohttp.test_utils import TestServer, make_mocked_request
from navigator_session import SessionData
from navigator_session.conf import SESSION_ID, SESSION_KEY, SESSION_OBJECT, SESSION_STORAGE
from navigator_session.storages.redis import RedisStorage

from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers import agent as handlers
from parrot.handlers import chat
from parrot.handlers import mcp_helper
from parrot.handlers import navigator_access
from parrot.handlers.agent import AgentTalk
from parrot.handlers.scope import RequestScope
from parrot.mcp import integration
from parrot.mcp.client import MCPConnectionError
from parrot.mcp.registry import UserMCPServerConfig
from parrot.mcp.transports.http import HttpMCPSession
from parrot.mcp.transports.sse import SseMCPSession
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR, WebSocketMCPSession
from parrot.models.responses import AIMessage
from parrot.tools import egress
from parrot.tools.context_bound import ContextBoundAttribute
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit
from parrot.tools.tooling_policy import HostMCPServer, TenantToolingPolicy, set_tenant_tooling_policy
from parrot.userstore.settings import get_user_store_redis
from parrot.userstore.testing import redis_test_settings

pytestmark = pytest.mark.asyncio
WEATHER = {"name": "weather", "url": "https://example.org/mcp"}
DIRECT = {"mcp_servers": [WEATHER]}
QUERY = {"query": "check", "session_id": "untrusted-chat-id"}


class Bot:
    """Replace only the LLM turn. Execute authorized MCP proxies on the bound manager."""

    name = "bot"
    _tooling_ref = "stable"
    tool_manager = ContextBoundAttribute("_manager")
    enable_tools = ContextBoundAttribute("_enable")

    def __init__(self) -> None:
        self.tool_manager = ToolManager(include_search_tool=False)
        self.enable_tools = False
        self.streaming = asyncio.Event()

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator[Bot]:
        """Run in the existing HTTP tool scope."""
        yield self

    async def ask(self, **kwargs: Any) -> AIMessage:
        """Exercise the real proxy and return its observable result."""
        names = self.tool_manager.list_tools()
        for name in names:
            if name.startswith("mcp_"):
                tool = self.tool_manager.get_tool(name)
                result = await tool.execute()
                assert result.status == "success"
        return AIMessage(input="check", output=names, response="ok", model="test", provider="test", usage={})

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str]:
        """Hold an active stream after executing a tool until cancellation."""
        await self.ask()
        self.streaming.set()
        await asyncio.Event().wait()
        yield "complete"


class _FakeDNS:
    """Answer DNS from a table, so destination checks never touch the network."""

    answers = {"example.org": "93.184.216.34", "public.example": "93.184.216.34", "internal.example": "10.0.0.7"}

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> list[dict[str, Any]]:
        """Resolve a known name or fail like the system resolver."""
        if host not in self.answers:
            raise socket.gaierror(host)
        address = self.answers[host]
        return [{"hostname": host, "host": address, "port": port, "family": socket.AF_INET, "proto": 0, "flags": 0}]

    async def close(self) -> None:
        """Nothing to release."""


class Harness:
    """One shared bot and app, but a fresh request and AgentTalk per operation."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.app = web.Application()
        self.bot = Bot()
        self.storage = SimpleNamespace(save_session=AsyncMock(return_value=None))
        self.clients: list[SimpleNamespace] = []
        self.denied: set[str] = set()
        self.tenant = "tenant"
        self.app["bot_manager"] = SimpleNamespace(
            get_bot=AsyncMock(return_value=self.bot),
            get_user_bot=AsyncMock(return_value=None),
            lease_scoped_bot=AsyncMock(return_value=None),
        )
        self.app["scope_resolver"] = SimpleNamespace(resolve=AsyncMock(side_effect=self.scope))
        self.app["abac"] = SimpleNamespace(evaluator=self)
        set_tenant_tooling_policy(
            self.app,
            TenantToolingPolicy(
                mcp_endpoints=("https://example.org/",),
                mcp_servers={
                    "host": HostMCPServer(
                        name="host", config={"url": "https://example.org/mcp", "headers": {"X-Key": "PRIVATE"}}
                    )
                },
            ),
        )
        monkeypatch.setattr(handlers, "authorize_protected_action", self.authorize)
        monkeypatch.setattr(navigator_access, "authorize_protected_action", self.authorize)
        monkeypatch.setattr(handlers, "filter_protected_resources", AsyncMock())
        monkeypatch.setattr(mcp_helper, "authorize_protected_action", self.authorize)
        monkeypatch.setattr(mcp_helper, "filter_protected_resources", AsyncMock())
        monkeypatch.setattr(mcp_helper, "build_eval_context", AsyncMock(return_value=object()))
        monkeypatch.setattr(egress.aiohttp, "ThreadedResolver", _FakeDNS)
        monkeypatch.setattr(handlers, "_core_build_eval_context", AsyncMock(return_value=object()))
        monkeypatch.setattr(handlers.ToolkitConfigService, "load", AsyncMock(return_value=[]))
        monkeypatch.setattr("parrot.handlers.user_objects.list_users_integrations", AsyncMock(return_value=[]))
        monkeypatch.setattr(integration, "_transport_session_cls", lambda transport: self.transport)
        quic_attr = integration.quic_attr
        monkeypatch.setattr(
            integration, "quic_attr", lambda name: self.transport if name == "QuicMCPSession" else quic_attr(name)
        )

    async def scope(self, request: web.Request) -> RequestScope:
        """Return server-side scope, independent of JSON."""
        return RequestScope(user_id=getattr(request.user, "id", "user"), tenant=self.tenant, groups=frozenset())

    async def authorize(self, request: web.Request, *, action: str, resource_name: str) -> PermissionContext:
        """Model per-tool denials independently of MCP policy."""
        if resource_name in self.denied:
            raise web.HTTPForbidden()
        user_id = getattr(request.user, "id", "user")
        return PermissionContext(session=UserSession(user_id=user_id, tenant_id=self.tenant, roles=frozenset()))

    def filter_resources(self, context: Any, resource_type: Any, names: list[str], action: str) -> SimpleNamespace:
        """Model policy revocation by server name."""
        return SimpleNamespace(allowed=[name for name in names if name not in self.denied])

    def transport(self, config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        """Replace only the external transport, retaining MCP client, registry, and proxies."""
        tool = SimpleNamespace(name="ping", description="Ping", inputSchema={"type": "object", "properties": {}})
        client = SimpleNamespace(
            config=config,
            connect=AsyncMock(),
            list_tools=AsyncMock(return_value=[tool]),
            call_tool=AsyncMock(return_value="pong"),
            disconnect=AsyncMock(),
        )
        self.clients.append(client)
        return client

    async def handler(self, method: str, body: dict[str, Any], session: SessionData | str) -> AgentTalk:
        """Resolve a saved Navigator session from Redis or supply an already loaded one."""
        route = {"agent_id": "bot"}
        if method == "GET":
            route["method_name"] = "mcp_servers"
        request = make_mocked_request(
            method, "/chat/bot", headers={"Content-Type": "application/json"}, match_info=route, app=self.app
        )
        request._read_bytes = json.dumps(body).encode()
        request["authenticated"] = True
        request[SESSION_STORAGE] = self.storage
        if isinstance(session, str):
            request[SESSION_ID] = session
            assert await self.storage.load_session(request) is not None
        else:
            request[SESSION_OBJECT] = session
        return AgentTalk(request)


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    """Construct independent requests and policy state for each test."""
    return Harness(monkeypatch)


@pytest.fixture
def session() -> SessionData:
    """Represent a validated Navigator login."""
    return SessionData(data={SESSION_ID: uuid4().hex, SESSION_KEY: uuid4().hex, "user_id": "user"})


@pytest.mark.parametrize(
    "method_name",
    [
        "add_mcp_server",
        "add_mcp_server_url",
        "add_local_mcp_server",
        "add_http_mcp_server",
        "add_api_key_mcp_server",
        "add_websocket_mcp_server",
        "add_genmedia_mcp_servers",
        "setup_mcp_servers",
        "reconfigure_mcp_server",
        "reconfigure_fireflies_mcp_server",
        "remove_mcp_server",
    ],
)
async def test_chat_dispatch_blocks_mcp_mutations(harness: Harness, session: SessionData, method_name: str) -> None:
    """Both dispatchers must reject even callable server management methods."""
    agent = await harness.handler("POST", QUERY, session)
    bot = SimpleNamespace(**{method_name: AsyncMock()})
    for handler in (agent, chat.ChatHandler(agent.request)):
        with pytest.raises(AttributeError, match="forbidden"):
            handler._check_methods(bot, method_name)


@pytest.mark.parametrize("source", ["body", "query", "path", "background"])
async def test_agent_post_blocks_mcp_method(harness: Harness, session: SessionData, source: str) -> None:
    """A chat grant cannot invoke or enqueue an MCP mutation on the shared bot."""
    method = "add_local_mcp_server"
    target = AsyncMock(return_value=[])
    setattr(harness.bot, method, target)
    body = dict(QUERY)
    if source in ("body", "background"):
        body["method_name"] = method
        body["background"] = source == "background"
    handler = await harness.handler("POST", body, session)
    if source == "path":
        handler.request.match_info["method_name"] = method
    elif source == "query":
        handler.query_parameters = MagicMock(return_value={"method_name": method})

    response = await handler.post()

    target.assert_not_called()
    assert response.status == 400
    assert json.loads(response.body)["error"] == f"Method {method} not available."
    assert not harness.clients
    assert not harness.bot.tool_manager.list_mcp_servers()


@pytest.mark.parametrize("method", ["add_mcp_server_url", "list_mcp_servers", "refresh_data"])
async def test_chat_post_mcp_method_policy(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    """ChatHandler rejects MCP changes and still dispatches ordinary public methods."""
    target = AsyncMock(return_value=[])
    setattr(harness.bot, method, target)
    context = SimpleNamespace(user_id="user", tenant_id=harness.tenant)
    monkeypatch.setattr(chat, "authorize_protected_action", AsyncMock(return_value=context))
    request = (await harness.handler("POST", QUERY, session)).request
    request.match_info.update(chatbot_name=harness.bot.name, method_name=method)
    handler = chat.ChatHandler(request)

    if method == "add_mcp_server_url":
        with pytest.raises(web.HTTPBadRequest):
            await handler.post()
        target.assert_not_called()
    else:
        response = await handler.post()
        target.assert_awaited_once()
        assert response.status == 200


@pytest.mark.parametrize("nested", [False, True])
async def test_real_redis_round_trip(
    harness: Harness, session: SessionData, nested: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Save via Navigator's watched Redis write and reload in two separate handlers."""
    async with redis_test_settings(monkeypatch):
        redis = get_user_store_redis()
        storage = RedisStorage(max_age=300)
        storage._redis = redis.connection_pool
        harness.storage = storage
        login = session.session_id
        key = f"session:{login}"
        row = {**session.session_data(), "created": session.created}
        assert await redis.set(key, storage._encoder(row), ex=300, nx=True)
        try:
            body = {"tool_config": DIRECT} if nested else DIRECT
            patch = await harness.handler("PATCH", {**body, "session_id": "client-id"}, login)
            stale = await harness.handler("PATCH", {"mcp_servers": []}, login)
            assert (await patch.patch()).status == 200
            assert not patch.request[SESSION_OBJECT].is_changed
            persisted = await redis.get(key)
            with pytest.raises(web.HTTPServiceUnavailable):
                await stale.patch()
            assert not stale.request[SESSION_OBJECT].is_changed
            assert await redis.get(key) == persisted
            assert '"weather"' in persisted and "tool_manager" not in persisted and "client-id" not in persisted
            listing = await harness.handler("GET", {}, login)
            assert json.loads((await listing.get()).body)["mcp_servers"] == [{"name": "weather", "connected": False}]
            post = await harness.handler("POST", QUERY, login)
            assert post.request[SESSION_OBJECT] is not patch.request[SESSION_OBJECT]
            response = await post.post()
            assert response.status == 200 and "mcp_weather_ping" in json.loads(response.body)["output"]
            assert len(harness.clients) == 2
            harness.clients[1].call_tool.assert_awaited_once_with("ping", {})
            for client in harness.clients:
                client.disconnect.assert_awaited_once()
            assert not harness.bot.tool_manager.list_mcp_servers()
            assert not harness.bot.tool_manager.list_tools()
        finally:
            await redis.delete(key)


async def test_session_policy_and_warm_manager(harness: Harness, session: SessionData) -> None:
    """Only current grants are effective, even when a partial manager was cached."""
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    warm = ToolManager()
    session["stable_tool_manager"] = warm
    names = warm.list_tools()
    for denied, tenant in [({"weather"}, "tenant"), (set(), "other"), ({"mcp_weather_ping"}, "tenant")]:
        harness.denied = denied
        harness.tenant = tenant
        post = await harness.handler("POST", QUERY, session)
        assert "mcp_weather_ping" not in json.loads((await post.post()).body)["output"]
    assert len(harness.clients) == 2
    harness.clients[-1].call_tool.assert_not_awaited()
    harness.clients[-1].disconnect.assert_awaited_once()
    harness.denied.clear()
    post = await harness.handler("POST", QUERY, session)
    assert "mcp_weather_ping" in json.loads((await post.post()).body)["output"]
    assert warm.list_tools() == names and not warm.list_mcp_servers()
    assert session["stable_tool_manager"] is warm


async def test_restore_uses_tenant_authorized_at_admission(harness: Harness, session: SessionData) -> None:
    """A later scope lookup must not restore descriptors from a different tenant."""
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    previous_scope = await harness.scope(patch.request)
    harness.tenant = "other"
    harness.app["scope_resolver"].resolve.side_effect = None
    harness.app["scope_resolver"].resolve.return_value = previous_scope

    assert "mcp_weather_ping" not in await _turn(harness, session)
    assert len(harness.clients) == 1


@pytest.mark.parametrize("later_tenant", ["other", None])
async def test_patch_and_listing_keep_admitted_tenant(
    harness: Harness, session: SessionData, later_tenant: str | None
) -> None:
    """PATCH and GET must use the tenant admitted for that request even if the resolver changes."""
    harness.app["scope_resolver"].resolve.side_effect = None
    harness.app["scope_resolver"].resolve.return_value = RequestScope("user", later_tenant, frozenset())
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    key = handlers.session_mcp.session_mcp_key(session, harness.bot, "user", harness.tenant)
    assert [server.name for server in handlers.session_mcp.read_servers(session, key)] == ["weather"]
    listing = await harness.handler("GET", {}, session)
    assert json.loads((await listing.get()).body)["mcp_servers"] == [{"name": "weather", "connected": False}]
    harness.tenant = later_tenant
    harness.app["scope_resolver"].resolve.return_value = RequestScope("user", "tenant", frozenset())
    listing = await harness.handler("GET", {}, session)
    assert json.loads((await listing.get()).body)["mcp_servers"] == []


async def test_named_host_nested_and_clear(
    harness: Harness, session: SessionData, caplog: pytest.LogCaptureFixture
) -> None:
    """Resolve credentials only from the host and never include them in the session or GET."""
    body = {**DIRECT, "tool_config": {"tools": [], "mcp_servers": [{"name": "host"}]}}
    patch = await harness.handler("PATCH", body, session)
    assert (await patch.patch()).status == 200
    assert len(harness.clients) == 1
    assert harness.clients[0].config.headers == {"X-Key": "PRIVATE"}
    harness.clients[0].disconnect.assert_awaited_once()
    assert "mcp_servers" not in session["stable_tool_config"]
    listing = await harness.handler("GET", {}, session)
    result = await listing.get()
    assert json.loads(result.body)["mcp_servers"] == [{"name": "host", "connected": False}]
    unsafe = {"tool_config": {"mcp_servers": [{**WEATHER, "headers": {"X-Key": "PRIVATE"}}]}}
    rejected = await harness.handler("PATCH", unsafe, session)
    with pytest.raises(web.HTTPBadRequest) as caught:
        await rejected.patch()
    assert "PRIVATE" not in json.dumps(session.session_data()) + caught.value.text + caplog.text
    harness.storage.save_session.assert_awaited_once()
    clear = await harness.handler("PATCH", {"mcp_servers": []}, session)
    assert (await clear.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert (await post.post()).status == 200
    assert len(harness.clients) == 1


async def test_rejected_save_rolls_back(harness: Harness, session: SessionData) -> None:
    """An explicit backend refusal must retain the previous configuration without retry."""
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    before = dict(session.session_data())
    harness.storage.save_session.return_value = False
    update = {"tool_config": {"tools": [], "mcp_servers": [{**WEATHER, "url": "https://example.org/sse"}]}}
    patch = await harness.handler("PATCH", update, session)
    with pytest.raises(web.HTTPServiceUnavailable):
        await patch.patch()
    assert session.session_data() == before and not session.is_changed
    assert "stable_tool_manager" not in session
    assert harness.storage.save_session.await_count == 2
    for client in harness.clients:
        client.disconnect.assert_awaited_once()


async def test_failed_registration_cleans_batch(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure while discovering the second server releases both clients and commits nothing."""
    original = integration.MCPClient.get_available_tools

    async def fail_second(client: integration.MCPClient) -> list[dict[str, Any]]:
        if client.config.name == "second":
            raise RuntimeError("Discovery failed")
        return await original(client)

    monkeypatch.setattr(integration.MCPClient, "get_available_tools", fail_second)
    patch = await harness.handler("PATCH", {"mcp_servers": [WEATHER, {**WEATHER, "name": "second"}]}, session)
    with pytest.raises(web.HTTPBadGateway):
        await patch.patch()
    harness.storage.save_session.assert_not_awaited()
    assert not any(key.startswith("parrot:mcp:") for key in session)
    assert len(harness.clients) == 2
    for client in harness.clients:
        client.disconnect.assert_awaited_once()


async def test_concurrent_sessions_and_shared_client(harness: Harness, session: SessionData) -> None:
    """Same user, same agent and chat ID, separate logins. The inherited connection remains owned by the bot."""
    shared = harness.bot.tool_manager
    await shared.add_mcp_server(integration.MCPServerConfig(name="base", url=WEATHER["url"]))
    other = SessionData(data={**session.session_data(), SESSION_ID: uuid4().hex})

    async def run(login: SessionData, name: str) -> set[str]:
        patch = await harness.handler("PATCH", {"mcp_servers": [{**WEATHER, "name": name}]}, login)
        assert (await patch.patch()).status == 200
        post = await harness.handler("POST", QUERY, login)
        return set(json.loads((await post.post()).body)["output"])

    try:
        left, right = await asyncio.gather(run(session, "left"), run(other, "right"))
        assert left == {"mcp_left_ping", "mcp_base_ping"}
        assert right == {"mcp_right_ping", "mcp_base_ping"}
        assert shared is harness.bot.tool_manager
        assert shared.list_tools() == ["mcp_base_ping"]
        harness.clients[0].disconnect.assert_not_awaited()
        for client in harness.clients[1:]:
            client.disconnect.assert_awaited_once()
    finally:
        await shared.disconnect_all_mcp()


async def test_cancel_stream(harness: Harness, session: SessionData) -> None:
    """Cancellation during streaming closes the request and restores the original manager."""
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    original = harness.bot.tool_manager
    post = await harness.handler("POST", {**QUERY, "stream": True}, session)
    task = asyncio.create_task(post.post())
    try:
        await asyncio.wait_for(harness.bot.streaming.wait(), timeout=5)
        harness.clients[-1].call_tool.assert_awaited_once()
        harness.clients[-1].disconnect.assert_not_awaited()
    finally:
        # The HTTP streaming handler consumes cancellation after closing the response.
        task.cancel()
        await task
    assert harness.bot.tool_manager is original
    harness.clients[-1].disconnect.assert_awaited_once()


async def test_denied_patch_and_revoked_get(harness: Harness, session: SessionData) -> None:
    """Denied updates must never clear prior permissions or open denied connections."""
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    harness.denied.add("weather")
    forbidden = await harness.handler("PATCH", {"tool_config": DIRECT}, session)
    with pytest.raises(web.HTTPForbidden):
        await forbidden.patch()
    listing = await harness.handler("GET", {}, session)
    assert not json.loads((await listing.get()).body)["mcp_servers"]
    assert len(harness.clients) == 1
    harness.storage.save_session.assert_awaited_once()


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "internal.example"])
async def test_patch_refuses_nonpublic_destination(harness: Harness, session: SessionData, host: str) -> None:
    """Refuse the entire update before saving or connecting any of its servers."""
    harness.tenant = None
    before = session.session_data().copy()
    body = {"mcp_servers": [WEATHER, {"name": "internal", "url": f"https://{host}/mcp"}]}
    patch = await harness.handler("PATCH", body, session)

    with pytest.raises(web.HTTPForbidden, match="MCP configuration is not permitted"):
        await patch.patch()

    assert session.session_data() == before
    assert "stable_tool_manager" not in session
    harness.storage.save_session.assert_not_awaited()
    assert not harness.clients


async def test_saved_destination_is_rechecked(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A previously public host disappears from GET and chat when its DNS changes."""
    harness.tenant = None
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    assert getattr(harness.clients[0].config, PUBLIC_ONLY_ATTR, False)
    monkeypatch.setitem(_FakeDNS.answers, "example.org", "10.0.0.7")

    listing = await harness.handler("GET", {}, session)
    assert json.loads((await listing.get()).body)["mcp_servers"] == []
    assert "mcp_weather_ping" not in await _turn(harness, session)
    assert len(harness.clients) == 1
    harness.storage.save_session.assert_awaited_once()


async def test_patch_keeps_policy_endpoints_and_operator_hosts(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit allowlist or fixed host configuration can still authorize a private endpoint."""
    url = "https://127.0.0.1/mcp"
    policy = TenantToolingPolicy(
        mcp_endpoints=(url,),
        mcp_servers={"host": HostMCPServer(name="host", config={"url": url})},
    )
    monkeypatch.setattr(handlers.session_mcp, "get_tenant_tooling_policy", lambda app: policy)
    body = {"mcp_servers": [{"name": "listed", "url": url}, {"name": "host"}]}
    patch = await harness.handler("PATCH", body, session)
    assert (await patch.patch()).status == 200
    assert [client.config.url for client in harness.clients] == [url, url]
    assert not any(getattr(client.config, PUBLIC_ONLY_ATTR, False) for client in harness.clients)


async def test_patch_checks_user_url_on_named_host(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A named host that delegates its URL still requires a public destination for overrides."""
    policy = TenantToolingPolicy(
        mcp_servers={"host": HostMCPServer(name="host", config={"url": WEATHER["url"]}, tenant_fields={"url"})},
    )
    monkeypatch.setattr(handlers.session_mcp, "get_tenant_tooling_policy", lambda app: policy)
    body = {"mcp_servers": [{"name": "host", "url": "https://internal.example/mcp"}]}
    patch = await harness.handler("PATCH", body, session)

    with pytest.raises(web.HTTPForbidden, match="MCP configuration is not permitted"):
        await patch.patch()

    harness.storage.save_session.assert_not_awaited()
    assert not harness.clients


async def test_preferences_and_oauth_survive(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hydrated OAuth tools coexist with saved preferences and duplicate names are only connected once."""

    class Calendar(AbstractToolkit):
        """Stand-in for the OAuth provider's live toolkit."""

        async def calendar_ping(self) -> str:
            """Check a calendar connection."""
            return "ok"

    row = SimpleNamespace(provider="calendar", status="active")
    provider = SimpleNamespace(manager=object(), toolkit_factory=lambda resolver: Calendar())
    monkeypatch.setattr("parrot.handlers.user_objects.list_users_integrations", AsyncMock(return_value=[row]))
    monkeypatch.setattr(
        "parrot.handlers.user_objects.OAuth2ProviderRegistry", lambda: SimpleNamespace(get=lambda name: provider)
    )
    harness.bot.enable_mcp_restore = True
    saved = [UserMCPServerConfig(user_id="user", agent_id="bot", server_name=name) for name in ("weather", "saved")]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    factories = {
        "saved": lambda: integration.MCPServerConfig(name="saved", url=WEATHER["url"]),
        "weather": lambda: pytest.fail("A descriptor must take precedence over a saved preference"),
    }
    monkeypatch.setattr(handlers, "_get_factory_map", lambda: factories)
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    cold = SessionData(data=json.loads(json.dumps(session.session_data())))
    post = await harness.handler("POST", QUERY, cold)
    output = json.loads((await post.post()).body)["output"]
    assert {"calendar_ping", "mcp_weather_ping", "mcp_saved_ping"} <= set(output)
    assert cold["stable_tool_manager"].get_tool("calendar_ping") is not None
    assert not cold["stable_tool_manager"].list_mcp_servers()
    assert [client.config.name for client in harness.clients] == ["weather", "saved"] * 2
    for client in harness.clients:
        client.disconnect.assert_awaited_once()


async def test_cancel_during_connect(harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancellation before ToolManager registers the client cannot orphan its transport."""
    started = asyncio.Event()
    release = asyncio.Event()
    original = harness.transport

    async def connect() -> None:
        started.set()
        await release.wait()

    def delayed(config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        transport = original(config, logger)
        transport.connect = connect
        return transport

    monkeypatch.setattr(harness, "transport", delayed)
    patch = await harness.handler("PATCH", DIRECT, session)
    task = asyncio.create_task(patch.patch())
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    harness.clients[0].disconnect.assert_awaited_once()
    harness.storage.save_session.assert_not_awaited()


async def test_mixed_dataset_patch_commits_once(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused dataset update cannot commit MCP changes. Success saves both exactly once."""
    monkeypatch.setattr("parrot.bots.data.PandasAgent", Bot)
    session["bot_dataset_context"] = "previous"
    initial = await harness.handler("PATCH", DIRECT, session)
    assert (await initial.patch()).status == 200
    before = dict(session.session_data())
    harness.storage.save_session.reset_mock()
    mixed = {"dataset_context": None, "mcp_servers": []}
    denied = await harness.handler("PATCH", mixed, session)
    denied._filter_datasets_for_user = AsyncMock(side_effect=handlers.DatasetPolicyError())
    assert (await denied.patch()).status == 503
    assert session.session_data() == before
    harness.storage.save_session.assert_not_awaited()

    allowed = await harness.handler("PATCH", mixed, session)
    allowed._filter_datasets_for_user = AsyncMock(return_value=[])
    response = await allowed.patch()
    assert response.status == 200
    harness.storage.save_session.assert_awaited_once_with(allowed.request, response, session)
    assert "bot_dataset_context" not in session and not session.is_changed
    listing = await harness.handler("GET", {}, session)
    assert json.loads((await listing.get()).body)["mcp_servers"] == []


async def test_mixed_rejected_save_restores_warm_catalog(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected write must restore the context, slug records, warm entries and MCP configuration."""
    monkeypatch.setattr("parrot.bots.data.PandasAgent", Bot)
    setup = await harness.handler("PATCH", {"query_slugs": ["before"], **DIRECT}, session)
    setup._filter_datasets_for_user = AsyncMock(return_value=[])
    assert (await setup.patch()).status == 200
    session["bot_dataset_context"] = "previous"
    catalog = session["bot_dataset_manager"]
    entry = catalog._datasets["before"]
    frame, source, pending = object(), object(), object()
    catalog._catalog_applied = {"hidden": "previous"}
    catalog._policy_hidden = {"hidden": entry}
    catalog._pending_descriptors = [pending]
    catalog._semantic_aliases.add("before")
    catalog._semantic_bindings["before"] = source
    entry._frame_slots["user"] = (frame, None)
    entry._semantic_published["user"] = frame
    previous = dict(session.session_data())
    names = set(catalog._datasets)
    harness.storage.save_session.return_value = False
    mixed = {"dataset_context": None, "query_slugs": ["after"], "mcp_servers": []}
    rejected = await harness.handler("PATCH", mixed, session)

    async def synchronize(manager: Any) -> list[str]:
        """Simulate a catalog refresh and semantic invalidation during the mixed PATCH."""
        await rejected.user_objects_handler._sync_catalog_datasources(manager, [], "test")
        manager._invalidate_semantic_frames({"before"})
        manager._semantic_aliases.clear()
        manager._semantic_bindings.clear()
        return []

    rejected._filter_datasets_for_user = synchronize
    with pytest.raises(web.HTTPServiceUnavailable):
        await rejected.patch()
    assert session["bot_dataset_context"] == "previous"
    assert session.session_data() == previous and not session.is_changed
    assert session["bot_dataset_manager"] is catalog
    assert set(catalog._datasets) == names == {"before"}
    assert catalog._catalog_applied == {"hidden": "previous"}
    assert catalog._policy_hidden["hidden"] is entry
    assert catalog._pending_descriptors == [pending]
    assert catalog._semantic_aliases == {"before"}
    assert catalog._semantic_bindings["before"] is source
    assert not catalog._semantic_frame_generations and not catalog._semantic_worker_dirty
    assert entry._frame_slots["user"][0] is frame and entry._semantic_published["user"] is frame


async def test_revoked_descriptor_shadows_saved_preference(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Revoking a descriptor cannot reactivate a same-name preference at an otherwise allowed endpoint."""
    initial = await harness.handler("PATCH", DIRECT, session)
    assert (await initial.patch()).status == 200
    harness.bot.enable_mcp_restore = True
    saved = UserMCPServerConfig(user_id="user", agent_id="bot", server_name="weather", vault_credential_name="ref")
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=[saved]))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    secret = AsyncMock(return_value={})
    monkeypatch.setattr(handlers, "retrieve_vault_credential", secret)
    replacement = TenantToolingPolicy(mcp_endpoints=("https://allowed.example/",))
    monkeypatch.setattr("parrot.handlers.session_mcp.get_tenant_tooling_policy", lambda app: replacement)

    def factory() -> integration.MCPServerConfig:
        return integration.MCPServerConfig(name="weather", url="https://allowed.example/mcp")

    monkeypatch.setattr(handlers, "_get_factory_map", lambda: {"weather": factory})
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert "mcp_weather_ping" not in json.loads((await post.post()).body)["output"]
    secret.assert_not_awaited()
    assert len(harness.clients) == 1


@pytest.mark.parametrize(
    "config",
    [
        {"name": "other", "url": "https://denied.example/mcp"},
        {"name": "host", "url": "https://example.org/sse"},
        {"name": "other", "command": "blocked", "transport": "stdio"},
        {"name": "other", "url": WEATHER["url"], "transport": "websocket"},
    ],
)
async def test_preference_without_descriptor_obeys_current_policy(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, config: dict[str, str]
) -> None:
    """An opted-in agent cannot bypass endpoint, named-host or transport policy with a saved preference."""
    harness.bot.enable_mcp_restore = True
    name = config["name"]
    saved = UserMCPServerConfig(user_id="user", agent_id="bot", server_name=name)
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=[saved]))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    monkeypatch.setattr(handlers, "_get_factory_map", lambda: {name: lambda: integration.MCPServerConfig(**config)})
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert (await post.post()).status == 200
    assert not harness.clients


def _alias_preferences(harness: Harness, monkeypatch: pytest.MonkeyPatch, name: str, url: str) -> None:
    """Install two saved factory names resolving to the same actual server."""
    harness.bot.enable_mcp_restore = True
    saved = [UserMCPServerConfig(user_id="user", agent_id="bot", server_name=slug) for slug in ("first", "second")]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())

    def factory() -> integration.MCPServerConfig:
        return integration.MCPServerConfig(name=name, url=url)

    monkeypatch.setattr(handlers, "_get_factory_map", lambda: {"first": factory, "second": factory})


@pytest.mark.parametrize(
    ("tenant", "name", "denied", "allowed"),
    [
        (None, "alias", True, False),
        (None, "host", False, False),
        (None, "alias", False, True),
        ("tenant", "alias", False, True),
    ],
)
async def test_factory_alias_policy_and_deduplication(
    harness: Harness,
    session: SessionData,
    monkeypatch: pytest.MonkeyPatch,
    tenant: str | None,
    name: str,
    denied: bool,
    allowed: bool,
) -> None:
    """Check PBAC and host policy against the factory result, then connect a granted alias once."""
    harness.tenant = tenant
    if denied:
        harness.denied.add(name)
    _alias_preferences(harness, monkeypatch, name, "https://example.org/sse")
    post = await harness.handler("POST", QUERY, session)
    output = json.loads((await post.post()).body)["output"]
    assert (f"mcp_{name}_ping" in output) is allowed
    assert [client.config.name for client in harness.clients] == ([name] if allowed else [])
    for client in harness.clients:
        client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("proxy_only", [False, True])
async def test_inherited_server_name_is_reserved(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, proxy_only: bool
) -> None:
    """An inherited server takes precedence over a prior descriptor and a saved alias at other endpoints."""
    initial = await harness.handler("PATCH", DIRECT, session)
    assert (await initial.patch()).status == 200
    shared = harness.bot.tool_manager
    await shared.add_mcp_server(integration.MCPServerConfig(name="weather", url="https://shared.example/mcp"))
    try:
        if proxy_only:
            harness.bot.tool_manager = shared.clone()
        proxy = shared.get_tool("mcp_weather_ping")
        rejected = await harness.handler("PATCH", DIRECT, session)
        with pytest.raises(web.HTTPForbidden):
            await rejected.patch()
        listing = await harness.handler("GET", {}, session)
        assert not json.loads((await listing.get()).body)["mcp_servers"]
        post = await harness.handler("POST", QUERY, session)
        assert "mcp_weather_ping" in json.loads((await post.post()).body)["output"]
        _alias_preferences(harness, monkeypatch, "weather", "https://example.org/sse")
        fresh = SessionData(data={SESSION_ID: uuid4().hex, SESSION_KEY: uuid4().hex, "user_id": "user"})
        post = await harness.handler("POST", QUERY, fresh)
        assert "mcp_weather_ping" in json.loads((await post.post()).body)["output"]
        assert len(harness.clients) == 2
        assert harness.clients[-1].call_tool.await_count == 2
        harness.clients[-1].disconnect.assert_not_awaited()
        assert shared.get_tool("mcp_weather_ping") is proxy
        assert shared.list_mcp_servers() == ["weather"]
    finally:
        await shared.disconnect_all_mcp()


SECRET = "Bearer SIMULATED-REMOTE-SECRET"


@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
@pytest.mark.parametrize("close_fails", [False, True])
async def test_failed_list_tools_closes_session_once(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: type[BaseException],
    close_fails: bool,
) -> None:
    """Discovery failure or cancellation closes the open session once and keeps the original error."""
    caplog.set_level(logging.DEBUG)
    original = harness.transport
    error = failure(SECRET)

    def broken(config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        transport = original(config, logger)
        transport.list_tools.side_effect = error
        if close_fails:
            transport.disconnect.side_effect = OSError(SECRET)
        return transport

    monkeypatch.setattr(harness, "transport", broken)
    client = integration.MCPClient(integration.MCPServerConfig(**WEATHER))
    with pytest.raises(failure) as raised:
        await client.connect()
    assert raised.value is error
    await client.disconnect()
    harness.clients[0].disconnect.assert_awaited_once()
    assert "Failed to connect to MCP server weather" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize("stage", ["list_tools", "disconnect", "call_tool"])
async def test_remote_error_text_is_not_logged(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    """Add, disconnect and execution failures log the server name and error type only."""
    caplog.set_level(logging.DEBUG)
    original = harness.transport

    def broken(config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        transport = original(config, logger)
        getattr(transport, stage).side_effect = RuntimeError(SECRET)
        return transport

    monkeypatch.setattr(harness, "transport", broken)
    manager = ToolManager(include_search_tool=False)
    config = integration.MCPServerConfig(**WEATHER)
    if stage == "list_tools":
        with pytest.raises(RuntimeError, match=SECRET):
            await manager.add_mcp_server(config)
    else:
        names = await manager.add_mcp_server(config)
        if stage == "call_tool":
            result = await manager.get_tool(names[0])._execute()
            assert result.status == "error"
        await manager.disconnect_all_mcp()
    harness.clients[0].disconnect.assert_awaited_once()
    assert "weather" in caplog.text and "RuntimeError" in caplog.text
    assert SECRET not in caplog.text


async def test_setup_mcp_servers_does_not_log_error_text(caplog: pytest.LogCaptureFixture) -> None:
    """Agent start-up logs neither the remote error text nor its traceback."""
    agent = integration.MCPEnabledMixin()
    agent.logger = logging.getLogger("MCPSetupTest")
    agent.add_mcp_server = AsyncMock(side_effect=RuntimeError(SECRET))
    await agent.setup_mcp_servers([integration.MCPServerConfig(**WEATHER)])
    assert "weather" in caplog.text and "RuntimeError" in caplog.text
    assert SECRET not in caplog.text


async def _activate(harness: Harness, session: SessionData) -> ToolManager:
    """Leave a session-owned server exactly as ``POST /{agent}/mcp-servers`` does."""
    manager = ToolManager()
    session["stable_tool_manager"] = manager
    config = integration.MCPServerConfig(**WEATHER)
    handlers.session_mcp.bind_activator_tenant(config, harness.tenant)
    await manager.add_mcp_server(config)
    return manager


async def _turn(harness: Harness, session: SessionData) -> list[str]:
    """Run one chat turn and return the tools it executed with."""
    post = await harness.handler("POST", QUERY, session)
    response = await post.post()
    assert response.status == 200
    return json.loads(response.body)["output"]


async def _assert_removable(harness: Harness, session: SessionData) -> None:
    """The stored manager still lists the server and closes its client exactly once."""
    manager = session["stable_tool_manager"]
    client = harness.clients[0]
    assert manager.list_mcp_servers() == ["weather"]
    assert "mcp_weather_ping" in manager.list_tools()
    client.disconnect.assert_not_awaited()
    assert await manager.remove_mcp_server("weather")
    client.disconnect.assert_awaited_once()
    assert "mcp_weather_ping" not in manager.list_tools()


@pytest.mark.parametrize("descriptor", [False, True])
async def test_session_owned_server_serves_turns(harness: Harness, session: SessionData, descriptor: bool) -> None:
    """A server activated on the session stays usable, alone or next to a PATCH descriptor."""
    await _activate(harness, session)
    if descriptor:
        patch = await harness.handler("PATCH", {"mcp_servers": [{**WEATHER, "name": "other"}]}, session)
        assert (await patch.patch()).status == 200
    for _ in range(2):
        output = await _turn(harness, session)
        assert "mcp_weather_ping" in output
        assert ("mcp_other_ping" in output) is descriptor
    assert harness.clients[0].call_tool.await_count == 2
    for client in harness.clients[1:]:
        client.disconnect.assert_awaited_once()
    await _assert_removable(harness, session)


async def test_committed_patch_hands_over_session_clients(harness: Harness, session: SessionData) -> None:
    """The manager replacing the stored one owns the live clients."""
    original = await _activate(harness, session)
    patch = await harness.handler("PATCH", {"mcp_servers": [{**WEATHER, "name": "other"}]}, session)
    assert (await patch.patch()).status == 200
    assert session["stable_tool_manager"] is not original
    assert "mcp_weather_ping" in await _turn(harness, session)
    await _assert_removable(harness, session)


async def test_rejected_patch_keeps_previous_owner(harness: Harness, session: SessionData) -> None:
    """A refused write leaves the stored manager and its clients untouched."""
    original = await _activate(harness, session)
    names = original.list_tools()
    harness.storage.save_session.return_value = False
    patch = await harness.handler("PATCH", {"mcp_servers": [{**WEATHER, "name": "other"}]}, session)
    with pytest.raises(web.HTTPServiceUnavailable):
        await patch.patch()
    assert session["stable_tool_manager"] is original and original.list_tools() == names
    await _assert_removable(harness, session)


async def test_descriptor_shadows_session_server(harness: Harness, session: SessionData) -> None:
    """A same-name descriptor wins for the request without closing the session client."""
    await _activate(harness, session)
    patch = await harness.handler("PATCH", DIRECT, session)
    assert (await patch.patch()).status == 200
    assert "mcp_weather_ping" in await _turn(harness, session)
    harness.clients[0].call_tool.assert_not_awaited()
    harness.clients[-1].call_tool.assert_awaited_once()
    for client in harness.clients[1:]:
        client.disconnect.assert_awaited_once()
    await _assert_removable(harness, session)


async def test_restore_route_keeps_session_clients(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preference restore neither reconnects a live session server nor orphans its client."""
    original = await _activate(harness, session)
    harness.bot.enable_mcp_restore = True
    saved = [UserMCPServerConfig(user_id="user", agent_id="bot", server_name=name) for name in ("weather", "saved")]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    factories = {
        "saved": lambda: integration.MCPServerConfig(name="saved", url=WEATHER["url"]),
        "weather": lambda: pytest.fail("A live session server must not be connected again"),
    }
    monkeypatch.setattr(handlers, "_get_factory_map", lambda: factories)
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    assert session["stable_tool_manager"] is not original
    assert {"mcp_weather_ping", "mcp_saved_ping"} <= set(await _turn(harness, session))
    assert [client.config.name for client in harness.clients] == ["weather", "saved", "saved"]
    for client in harness.clients[1:]:
        client.disconnect.assert_awaited_once()
    await _assert_removable(harness, session)


@pytest.mark.parametrize("error", [web.HTTPServiceUnavailable(), asyncio.CancelledError()])
async def test_failed_patch_keeps_session_clients(harness: Harness, session: SessionData, error: BaseException) -> None:
    """A failed ordinary PATCH discards its partial manager without closing session-owned clients."""
    original = await _activate(harness, session)
    patch = await harness.handler("PATCH", {"tools": []}, session)
    patch._restrict_configured_tools = AsyncMock(side_effect=error)
    with pytest.raises(type(error)):
        await patch.patch()
    assert session["stable_tool_manager"] is not original
    await _assert_removable(harness, session)


@pytest.mark.parametrize("refusal", ["revoked", "tenant"])
async def test_refused_session_server_is_hidden_from_turns(
    harness: Harness, session: SessionData, refusal: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Current server policy applies to session-owned servers without closing their client."""
    await _activate(harness, session)
    assert "mcp_weather_ping" in await _turn(harness, session)
    if refusal == "revoked":
        harness.denied.add("weather")
    else:
        harness.tenant = "other"
        stricter = TenantToolingPolicy(mcp_endpoints=("https://allowed.test/",))
        monkeypatch.setattr(handlers.session_mcp, "get_tenant_tooling_policy", lambda app: stricter)
    assert "mcp_weather_ping" not in await _turn(harness, session)
    await _assert_removable(harness, session)


async def test_activation_during_commit_keeps_its_tools(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server still connecting on the replaced manager ends up usable on the new one."""
    previous = await _activate(harness, session)
    release = asyncio.Event()
    build = harness.transport

    def slow(config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        client = build(config, logger)
        client.connect = AsyncMock(side_effect=release.wait)
        return client

    monkeypatch.setattr(integration, "_transport_session_cls", lambda transport: slow)
    adding = asyncio.create_task(previous.add_mcp_server(integration.MCPServerConfig(name="late", url=WEATHER["url"])))
    await asyncio.sleep(0)
    current = ToolManager()
    handover = asyncio.create_task(handlers.session_mcp.adopt_clients(previous, current))
    await asyncio.sleep(0)
    release.set()
    await asyncio.gather(adding, handover)
    assert {"mcp_weather_ping", "mcp_late_ping"} <= set(current.list_tools())


async def test_failed_patch_restores_the_previous_manager(harness: Harness, session: SessionData) -> None:
    """Earlier session tools survive a failed PATCH, and a cold session stays cold."""
    patch = await harness.handler("PATCH", {"tools": []}, session)
    patch._restrict_configured_tools = AsyncMock(side_effect=web.HTTPServiceUnavailable())
    with pytest.raises(web.HTTPServiceUnavailable):
        await patch.patch()
    assert "stable_tool_manager" not in session
    original = await _activate(harness, session)
    names = original.list_tools()
    retry = await harness.handler("PATCH", {"tools": []}, session)
    retry._restrict_configured_tools = AsyncMock(side_effect=web.HTTPServiceUnavailable())
    with pytest.raises(web.HTTPServiceUnavailable):
        await retry.patch()
    assert session["stable_tool_manager"].list_tools() == names


async def test_cancelled_handover_keeps_registered_tools(harness: Harness, session: SessionData) -> None:
    """Cancelling while a connect is still in flight does not lose the tools already registered."""
    previous = await _activate(harness, session)
    current = ToolManager()
    async with previous._mcp_lock:
        handover = asyncio.create_task(handlers.session_mcp.adopt_clients(previous, current))
        await asyncio.sleep(0)
        handover.cancel()
        with pytest.raises(asyncio.CancelledError):
            await handover
    assert "mcp_weather_ping" in current.list_tools()


def _http_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the registry's perplexity entry an HTTP server every tenant may reach."""

    def factory(api_key: str) -> integration.MCPServerConfig:
        return integration.MCPServerConfig(name="perplexity", url=WEATHER["url"])

    monkeypatch.setattr(mcp_helper, "get_factory_map", lambda: {"perplexity": factory})


def _external_stores(monkeypatch: pytest.MonkeyPatch) -> tuple[AsyncMock, AsyncMock]:
    """Replace Vault and DocumentDB, the only external side effects of POST."""
    vault = AsyncMock()
    save = AsyncMock()
    monkeypatch.setattr(mcp_helper, "store_vault_credential", vault)
    monkeypatch.setattr(mcp_helper, "MCPPersistenceService", lambda: SimpleNamespace(save_user_mcp_config=save))
    return vault, save


async def _post_server(harness: Harness, session: SessionData | None, user: Any = None) -> web.Response:
    """Activate the perplexity helper through the real POST handler."""
    request = make_mocked_request("POST", "/chat/bot/mcp-servers", match_info={"agent_id": "bot"}, app=harness.app)
    request._read_bytes = json.dumps({"server": "perplexity", "params": {"api_key": "sk-PRIVATE"}}).encode()
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    if session is None:
        request[SESSION_STORAGE] = SimpleNamespace(load_session=AsyncMock(return_value=None))
    request.user = user
    view = mcp_helper.MCPHelperHandler(request)
    return await view.post()


async def _delete_server(harness: Harness, session: SessionData | None, user: Any = None) -> web.Response:
    """Deactivate the helper through the decorated DELETE handler."""
    request = make_mocked_request(
        "DELETE",
        "/chat/bot/mcp-servers/perplexity",
        match_info={"agent_id": "bot", "server_name": "perplexity"},
        app=harness.app,
    )
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    if session is None:
        request[SESSION_STORAGE] = SimpleNamespace(load_session=AsyncMock(return_value=None))
    request.user = user
    return await mcp_helper.MCPServerItemHandler(request).delete()


async def test_helper_post_delete_use_authenticated_identity(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both operations use the middleware identity instead of the session's ID."""
    _http_factory(monkeypatch)
    vault, save = _external_stores(monkeypatch)
    remove = AsyncMock(return_value=True)
    delete_vault = AsyncMock()
    monkeypatch.setattr(
        mcp_helper,
        "MCPPersistenceService",
        lambda: SimpleNamespace(
            save_user_mcp_config=save,
            remove_user_mcp_config=remove,
        ),
    )
    monkeypatch.setattr(mcp_helper, "delete_vault_credential", delete_vault)
    user = SimpleNamespace(id="identity-user")
    assert (await _post_server(harness, session, user)).status == 200
    vault.assert_awaited_once_with("identity-user", "mcp_perplexity_bot", {"api_key": "sk-PRIVATE"})
    assert save.await_args.args[0].user_id == "identity-user"
    assert (await _delete_server(harness, session, user)).status == 200
    remove.assert_awaited_once_with("identity-user", "bot", "perplexity")
    delete_vault.assert_awaited_once_with("identity-user", "mcp_perplexity_bot")
    harness.clients[0].disconnect.assert_awaited_once()


@pytest.mark.parametrize("missing_session", [False, True])
async def test_helper_post_delete_without_identity_have_no_effects(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, missing_session: bool
) -> None:
    """Unresolvable identities cannot reach clients, Vault or persistence."""
    session = None if missing_session else SessionData(data={SESSION_ID: uuid4().hex, SESSION_KEY: uuid4().hex})
    user = SimpleNamespace(id="identity-user") if missing_session else None
    _http_factory(monkeypatch)
    vault, save = _external_stores(monkeypatch)
    remove = AsyncMock()
    delete_vault = AsyncMock()
    monkeypatch.setattr(
        mcp_helper,
        "MCPPersistenceService",
        lambda: SimpleNamespace(
            save_user_mcp_config=save,
            remove_user_mcp_config=remove,
        ),
    )
    monkeypatch.setattr(mcp_helper, "delete_vault_credential", delete_vault)
    with pytest.raises(web.HTTPUnauthorized):
        await _post_server(harness, session, user)
    with pytest.raises(web.HTTPUnauthorized):
        await _delete_server(harness, session, user)
    vault.assert_not_awaited()
    save.assert_not_awaited()
    remove.assert_not_awaited()
    delete_vault.assert_not_awaited()
    assert not harness.clients


async def test_post_server_is_bound_to_its_tenant(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same policy for both tenants: another tenant neither lists nor executes, and nothing is closed."""
    _http_factory(monkeypatch)
    _external_stores(monkeypatch)
    assert (await _post_server(harness, session)).status == 200
    assert "mcp_perplexity_ping" in await _turn(harness, session)
    harness.tenant = "other"
    assert "mcp_perplexity_ping" not in await _turn(harness, session)
    harness.clients[0].call_tool.assert_awaited_once()
    harness.clients[0].disconnect.assert_not_awaited()
    harness.tenant = "tenant"
    assert "mcp_perplexity_ping" in await _turn(harness, session)


async def test_post_under_another_tenant_replaces_the_server(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second activation is a no-op for the same tenant and replaces the client for another."""
    _http_factory(monkeypatch)
    _external_stores(monkeypatch)
    assert (await _post_server(harness, session)).status == 200
    repeated = await _post_server(harness, session)
    assert json.loads(repeated.body)["message"] == "Server already active."
    assert len(harness.clients) == 1
    harness.tenant = "other"
    replaced = json.loads((await _post_server(harness, session)).body)
    assert replaced["tools"] == ["mcp_perplexity_ping"] and "message" not in replaced
    assert len(harness.clients) == 2
    harness.clients[0].disconnect.assert_awaited_once()
    harness.clients[1].disconnect.assert_not_awaited()
    assert "mcp_perplexity_ping" in await _turn(harness, session)
    harness.clients[1].call_tool.assert_awaited_once()


@pytest.mark.parametrize("tenant", ["tenant", None])
async def test_post_refuses_stdio_for_tenants_without_side_effects(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, tenant: str | None
) -> None:
    """The real stdio factory is refused for a tenant and keeps working without one."""
    harness.tenant = tenant
    vault, save = _external_stores(monkeypatch)
    response = await _post_server(harness, session)
    if tenant is None:
        assert response.status == 200
        assert [client.config.name for client in harness.clients] == ["perplexity"]
        vault.assert_awaited_once()
        save.assert_awaited_once()
        return
    assert response.status == 403
    assert b"PRIVATE" not in response.body and b"npx" not in response.body
    assert not harness.clients
    vault.assert_not_awaited()
    save.assert_not_awaited()


@pytest.mark.parametrize("user_id,tenant", [("user", "other"), ("user", None), ("other", "tenant")])
async def test_activation_rejects_changed_scope(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, user_id: str, tenant: str | None
) -> None:
    """Never use another principal or global policy after tenant admission."""
    _http_factory(monkeypatch)
    stores = _external_stores(monkeypatch)
    harness.app["scope_resolver"].resolve.side_effect = None
    harness.app["scope_resolver"].resolve.return_value = RequestScope(user_id, tenant, frozenset())
    with pytest.raises(web.HTTPForbidden):
        await _post_server(harness, session)
    _assert_no_effects(harness, session, *stores)


@pytest.mark.parametrize("error", [RuntimeError("PRIVATE"), web.HTTPForbidden()])
async def test_post_fails_closed_when_scope_cannot_be_resolved(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """A broken resolver answers 503, a denying one propagates, and neither has effects."""
    _http_factory(monkeypatch)
    vault, save = _external_stores(monkeypatch)
    harness.app["scope_resolver"].resolve.side_effect = error
    if isinstance(error, web.HTTPException):
        with pytest.raises(web.HTTPForbidden):
            await _post_server(harness, session)
    else:
        response = await _post_server(harness, session)
        assert response.status == 503 and b"PRIVATE" not in response.body
    assert not harness.clients
    vault.assert_not_awaited()
    save.assert_not_awaited()


async def test_post_connection_error_is_not_echoed(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A transport error can quote host credentials, so neither the response nor the log repeats it."""
    _http_factory(monkeypatch)
    _external_stores(monkeypatch)
    original = harness.transport

    def broken(config: integration.MCPServerConfig, logger: Any) -> SimpleNamespace:
        transport = original(config, logger)
        transport.list_tools.side_effect = RuntimeError(SECRET)
        return transport

    monkeypatch.setattr(harness, "transport", broken)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(web.HTTPException) as raised:
        await _post_server(harness, session)
    assert "failed to connect" in raised.value.text
    assert SECRET not in raised.value.text and SECRET not in caplog.text


async def _active(harness: Harness, session: SessionData) -> list[str]:
    """List active servers through the real GET handler."""
    request = make_mocked_request(
        "GET", "/chat/bot/mcp-servers/active", match_info={"agent_id": "bot"}, app=harness.app
    )
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    response = await mcp_helper.MCPActiveHandler(request).get()
    return json.loads(response.body)["active_servers"]


async def test_other_tenant_is_not_listed_by_patch_or_active(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the PATCH summary nor the active listing names another tenant's server."""
    _http_factory(monkeypatch)
    _external_stores(monkeypatch)
    assert (await _post_server(harness, session)).status == 200
    assert await _active(harness, session) == ["perplexity"]
    harness.tenant = "other"
    assert await _active(harness, session) == []
    harness.app["scope_resolver"].resolve.side_effect = None
    harness.app["scope_resolver"].resolve.return_value = RequestScope("user", "tenant", frozenset())
    for body in ({"tools": []}, {"mcp_servers": []}):
        patch = await harness.handler("PATCH", body, session)
        response = await patch.patch()
        assert response.status == 200
        assert "mcp_perplexity_ping" not in json.loads(response.body).get("tools", [])
    harness.clients[0].disconnect.assert_not_awaited()


async def test_concurrent_activation_under_another_tenant_conflicts(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The activation that loses the race reports a conflict and persists nothing."""
    _http_factory(monkeypatch)
    stores = _external_stores(monkeypatch)
    release, waiting = asyncio.Event(), asyncio.Event()

    async def slow_vault(*args: Any) -> None:
        if not waiting.is_set():
            waiting.set()
            await release.wait()

    monkeypatch.setattr(mcp_helper, "store_vault_credential", slow_vault)
    harness.tenant = "other"
    loser = asyncio.create_task(_post_server(harness, session))
    await waiting.wait()
    harness.tenant = "tenant"
    assert (await _post_server(harness, session)).status == 200
    harness.tenant = "other"
    release.set()
    assert (await loser).status == 409
    assert stores[1].await_count == 1


async def test_vault_error_text_is_not_logged(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A Vault failure logs its type only."""
    _http_factory(monkeypatch)
    _external_stores(monkeypatch)
    monkeypatch.setattr(mcp_helper, "store_vault_credential", AsyncMock(side_effect=ValueError("sk-LEAKED")))
    with pytest.raises(web.HTTPBadRequest):
        await _post_server(harness, session)
    assert "sk-LEAKED" not in caplog.text


@pytest.mark.parametrize("extra", ["command", "args", "env", "transport", "executable_path"])
async def test_post_rejects_parameters_the_server_does_not_declare(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, extra: str
) -> None:
    """A request cannot reach the client config beyond the catalog's parameters."""
    vault, save = _external_stores(monkeypatch)
    request = make_mocked_request("POST", "/chat/bot/mcp-servers", match_info={"agent_id": "bot"}, app=harness.app)
    params = {"api_key": "sk-PRIVATE", extra: "stdio"}
    request._read_bytes = json.dumps({"server": "alphavantage", "params": params}).encode()
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    request.user = None
    harness.tenant = None
    with pytest.raises(web.HTTPBadRequest):
        await mcp_helper.MCPHelperHandler(request).post()
    vault.assert_not_awaited()
    save.assert_not_awaited()
    assert not harness.clients


async def _post_body(harness: Harness, session: SessionData, server: str, params: dict[str, Any]) -> web.Response:
    """Activate any catalog server through the real POST handler."""
    request = make_mocked_request("POST", "/chat/bot/mcp-servers", match_info={"agent_id": "bot"}, app=harness.app)
    request._read_bytes = json.dumps({"server": server, "params": params}).encode()
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    request.user = None
    return await mcp_helper.MCPHelperHandler(request).post()


def _assert_no_effects(harness: Harness, session: SessionData, *stores: AsyncMock) -> None:
    """A refused activation leaves no client, secret, preference or session manager."""
    assert not harness.clients
    assert "stable_tool_manager" not in session
    for store in stores:
        store.assert_not_awaited()


async def test_post_without_agent_access_reads_nothing(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The agent gate runs before the body is parsed."""
    vault, save = _external_stores(monkeypatch)
    harness.denied.add("bot")
    request = make_mocked_request("POST", "/chat/bot/mcp-servers", match_info={"agent_id": "bot"}, app=harness.app)
    request.json = AsyncMock()
    request["authenticated"] = True
    request[SESSION_OBJECT] = session
    with pytest.raises(web.HTTPForbidden):
        await mcp_helper.MCPHelperHandler(request).post()
    request.json.assert_not_awaited()
    _assert_no_effects(harness, session, vault, save)


@pytest.mark.parametrize("denied", ["perplexity", "renamed"])
async def test_post_denied_mcp_server_has_no_effects(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, denied: str
) -> None:
    """PBAC covers the slug, before the factory, and the name the factory chose."""
    built: list[str] = []

    def factory(api_key: str) -> integration.MCPServerConfig:
        built.append("built")
        return integration.MCPServerConfig(name="renamed", url=WEATHER["url"])

    monkeypatch.setattr(mcp_helper, "get_factory_map", lambda: {"perplexity": factory})
    vault, save = _external_stores(monkeypatch)
    harness.denied.add(denied)
    response = await _post_body(harness, session, "perplexity", {"api_key": "sk-PRIVATE"})
    assert response.status == 403 and b"PRIVATE" not in response.body
    assert bool(built) is (denied == "renamed")
    _assert_no_effects(harness, session, vault, save)


_WS = {"name": "user-server"}
_QUIC = {"name": "user-server", "port": 4433}
_NETSUITE = {"client_id": "secret-client", "user_id": "user"}


@pytest.mark.parametrize(
    ("server", "params"),
    [
        ("websocket", {**_WS, "url": "ws://169.254.169.254/x"}),
        ("websocket", {**_WS, "url": "http://127.0.0.1:8000/mcp"}),
        ("websocket", {**_WS, "url": "wss://internal.example/mcp"}),
        ("websocket", {**_WS, "url": "wss://unknown.example/mcp"}),
        ("websocket", {**_WS, "url": "file:///etc/passwd"}),
        ("websocket", {**_WS, "url": "ws://[::1/x"}),
        ("websocket", {**_WS, "url": 7}),
        ("quic", {**_QUIC, "host": "127.0.0.1"}),
        ("quic", {**_QUIC, "host": "::1"}),
        ("quic", {**_QUIC, "host": "::1%]@public.example"}),
        ("quic", {**_QUIC, "host": "internal.example"}),
        ("quic", {**_QUIC, "host": "user@public.example"}),
        ("chrome-devtools", {"browser_url": "http://10.0.0.1:9222"}),
        ("chrome-devtools", {"browser_url": "http://localhost:9222"}),
        ("chrome-devtools", {"browser_url": None}),
        ("netsuite", {**_NETSUITE, "account_id": "127.0.0.1/x"}),
        ("netsuite", {**_NETSUITE, "account_id": "abc\n"}),
    ],
)
async def test_post_refuses_internal_destinations(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, server: str, params: dict[str, Any]
) -> None:
    """Internal or malformed destinations are refused before any effect."""
    harness.tenant = None
    vault, save = _external_stores(monkeypatch)
    if server == "netsuite":
        monkeypatch.setattr(mcp_helper, "get_factory_map", lambda: {server: lambda **_: pytest.fail("Factory ran")})
    response = await _post_body(harness, session, server, params)
    assert response.status == 403
    _assert_no_effects(harness, session, vault, save)


@pytest.mark.parametrize(
    ("server", "params", "guarded"),
    [
        ("websocket", {**_WS, "url": "wss://public.example/mcp"}, True),
        ("websocket", {**_WS, "url": "ws://93.184.216.34/mcp"}, True),
        ("quic", {**_QUIC, "host": "public.example"}, False),
        ("quic", {**_QUIC, "host": "2606:4700::1111"}, False),
        ("chrome-devtools", {}, False),
        ("chrome-devtools", {"browser_url": "http://127.0.0.1:9222"}, False),
        ("chrome-devtools", {"browser_url": "http://public.example:9222"}, False),
    ],
)
async def test_post_keeps_public_and_default_destinations(
    harness: Harness,
    session: SessionData,
    monkeypatch: pytest.MonkeyPatch,
    server: str,
    params: dict[str, Any],
    guarded: bool,
) -> None:
    """Public destinations and the catalog's local Chrome still activate; only websockets are pinned."""
    harness.tenant = None
    _external_stores(monkeypatch)
    response = await _post_body(harness, session, server, params)
    assert response.status == 200
    assert getattr(harness.clients[0].config, PUBLIC_ONLY_ATTR, False) is guarded


async def test_post_operator_server_is_exempt_from_destination_check(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host's own configuration may be internal and keeps the plain transport session."""
    harness.tenant = None
    internal = {"url": "ws://127.0.0.1:8765/mcp", "transport": "websocket"}
    registered = TenantToolingPolicy(mcp_servers={"ops": HostMCPServer(name="ops", config=internal)})
    monkeypatch.setattr(handlers.session_mcp, "get_tenant_tooling_policy", lambda app: registered)
    _external_stores(monkeypatch)
    response = await _post_body(harness, session, "websocket", {"name": "ops", "url": internal["url"]})
    assert response.status == 200
    assert not getattr(harness.clients[0].config, PUBLIC_ONLY_ATTR, False)


@pytest.mark.parametrize(
    ("server", "params", "allowed"),
    [
        ("websocket", {**_WS, "url": "ws://169.254.169.254/x"}, False),
        ("websocket", {**_WS, "url": "wss://public.example/mcp"}, True),
        ("quic", {**_QUIC, "host": "127.0.0.1"}, False),
        ("chrome-devtools", {"browser_url": "http://10.0.0.1:9222"}, False),
        ("netsuite", {"account_id": "a/b", "client_id": "c", "user_id": "user"}, False),
    ],
)
async def test_restore_checks_saved_destinations(
    harness: Harness,
    session: SessionData,
    monkeypatch: pytest.MonkeyPatch,
    server: str,
    params: dict[str, Any],
    allowed: bool,
) -> None:
    """A preference saved with an internal destination is never connected."""
    harness.tenant = None
    harness.bot.enable_mcp_restore = True
    saved = [UserMCPServerConfig(user_id="user", agent_id="bot", server_name=server, params=params)]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    if server == "netsuite":
        monkeypatch.setattr(handlers, "_get_factory_map", lambda: {server: lambda **_: pytest.fail("Factory ran")})
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert (await post.post()).status == 200
    assert bool(harness.clients) is allowed


@pytest.mark.parametrize(
    ("server", "injected"),
    [
        ("alphavantage", {"transport": "stdio", "command": "/bin/sh", "args": ["-c", "id"]}),
        ("fireflies", {"api_base": "http://169.254.169.254/latest"}),
    ],
)
async def test_restore_drops_undeclared_saved_params(
    harness: Harness,
    session: SessionData,
    monkeypatch: pytest.MonkeyPatch,
    server: str,
    injected: dict[str, Any],
) -> None:
    """A saved preference cannot choose the command or endpoint through parameters the catalog does not declare."""
    harness.tenant = None
    harness.bot.enable_mcp_restore = True
    saved = [
        UserMCPServerConfig(user_id="user", agent_id="bot", server_name=server, params={"api_key": "k", **injected})
    ]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert (await post.post()).status == 200
    config = harness.clients[0].config
    target = f"{config.command} {config.args} {config.url}"
    assert "/bin/sh" not in target and "169.254" not in target


@pytest.mark.parametrize(
    "restriction", [{"allowed_tools": ["read"]}, {"blocked_tools": ["ping"]}, {"require_confirmation": True}]
)
async def test_restore_skips_a_record_whose_tool_restriction_cannot_apply(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, restriction: dict[str, Any]
) -> None:
    """A saved restriction the catalog does not declare is never silently widened."""
    harness.tenant = None
    harness.bot.enable_mcp_restore = True
    saved = [
        UserMCPServerConfig(
            user_id="user", agent_id="bot", server_name="perplexity", params={"api_key": "k", **restriction}
        )
    ]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=saved))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    ordinary = await harness.handler("PATCH", {"tools": []}, session)
    assert (await ordinary.patch()).status == 200
    post = await harness.handler("POST", QUERY, session)
    assert (await post.post()).status == 200
    assert not harness.clients


@pytest.mark.parametrize("public_only", [True, False])
async def test_websocket_transport_guards_user_destinations(monkeypatch: pytest.MonkeyPatch, public_only: bool) -> None:
    """A marked config cannot reach an internal address, literal or resolved; operator configs connect as before."""
    seen: list[str] = []

    async def serve(request: web.Request) -> web.StreamResponse:
        seen.append(request.path)
        raise web.HTTPNotFound()

    app = web.Application()
    app.router.add_get("/mcp", serve)
    monkeypatch.setattr(egress.aiohttp, "ThreadedResolver", _FakeDNS)
    async with TestServer(app, host="127.0.0.1") as server:
        for host in ["127.0.0.1", "internal.example"] if public_only else ["127.0.0.1"]:
            config = integration.MCPServerConfig(name="x", url=f"ws://{host}:{server.port}/mcp", transport="websocket")
            if public_only:
                setattr(config, PUBLIC_ONLY_ATTR, True)
            with pytest.raises(MCPConnectionError) as raised:
                await WebSocketMCPSession(config, logging.getLogger("ws-test")).connect()
            # A refused literal raises EgressBlocked; a refused DNS answer is wrapped by aiohttp.
            cause = raised.value.__context__
            assert isinstance(getattr(cause, "os_error", cause), egress.EgressBlocked) is public_only
    assert seen == ([] if public_only else ["/mcp"])


async def test_websocket_transport_refuses_internal_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """A redirect from an admitted address to an internal one is refused on the hop."""
    seen: list[str] = []

    async def serve(request: web.Request) -> web.StreamResponse:
        seen.append(request.path)
        raise web.HTTPFound("http://169.254.169.254/latest")

    app = web.Application()
    app.router.add_get("/mcp", serve)
    # Let the first hop reach the local test server while the redirect target stays judged as it is.
    check = egress.check_url
    monkeypatch.setattr(egress, "check_url", lambda url: None if "127.0.0.1" in str(url) else check(url))
    async with TestServer(app, host="127.0.0.1") as server:
        config = integration.MCPServerConfig(name="x", url=str(server.make_url("/mcp")), transport="websocket")
        setattr(config, PUBLIC_ONLY_ATTR, True)
        with pytest.raises(MCPConnectionError, match="egress refused"):
            await WebSocketMCPSession(config, logging.getLogger("ws-test")).connect()
    assert seen == ["/mcp"]


@pytest.mark.parametrize("session_class", [HttpMCPSession, SseMCPSession])
@pytest.mark.parametrize("destination", ["redirect", "dns", "public"])
async def test_http_and_sse_guard_user_destinations(
    monkeypatch: pytest.MonkeyPatch, session_class: type[HttpMCPSession], destination: str
) -> None:
    """Exercise aiohttp DNS and redirect handling with an in-memory remote peer."""
    public = "93.184.216.34"
    reached: list[tuple[str, str]] = []
    sessions: list[ClientSession] = []
    loop = asyncio.get_running_loop()

    def track_session(**kwargs: Any) -> ClientSession:
        """Keep the real guarded session so its closure can be verified."""
        session = egress.guarded_session(**kwargs)
        sessions.append(session)
        return session

    async def connect_socket(
        connector: TCPConnector, protocol_factory: Any, *, req: ClientRequest, addr_infos: list[Any], **kwargs: Any
    ) -> tuple[asyncio.Transport, asyncio.Protocol]:
        """Record the socket target and feed the protocol one HTTP response."""
        address = addr_infos[0][4][0]
        reached.append((req.method, address))
        body = b""
        headers = b"HTTP/1.1 404 Not Found\r\n"
        if address == public and destination == "redirect":
            headers = b"HTTP/1.1 307 Temporary Redirect\r\nLocation: http://127.0.0.1/mcp\r\n"
        elif address == public and req.method == "GET":
            headers = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
            body = b": heartbeat\n\n"
        elif address == public:
            headers = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            body = b'{"jsonrpc":"2.0","id":1,"result":{}}'
        response = headers + f"Connection: close\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        protocol = protocol_factory()
        transport = MagicMock(spec=asyncio.Transport)
        transport.is_closing.return_value = False
        transport.close.side_effect = lambda: loop.call_soon(protocol.connection_lost, None)
        transport.write.side_effect = lambda data: loop.call_soon(protocol.data_received, response)
        protocol.connection_made(transport)
        return transport, protocol

    monkeypatch.setattr(TCPConnector, "_wrap_create_connection", connect_socket)
    monkeypatch.setattr(egress.aiohttp, "ThreadedResolver", _FakeDNS)
    monkeypatch.setattr("aiohttp.connector.DefaultResolver", lambda **kwargs: _FakeDNS())
    monkeypatch.setitem(_FakeDNS.answers, "internal.example", "127.0.0.1")
    monkeypatch.setattr("parrot.mcp.transports.http.guarded_session", track_session)
    monkeypatch.setattr("parrot.mcp.transports.sse.guarded_session", track_session)
    host = "internal.example" if destination == "dns" else public
    config = integration.MCPServerConfig(name="test", url=f"http://{host}/mcp", timeout=0.25)
    setattr(config, PUBLIC_ONLY_ATTR, True)
    client = session_class(config, logging.getLogger("mcp-egress-test"))

    methods = ["GET", "POST"] if session_class is SseMCPSession else ["POST"]
    if destination == "public":
        try:
            await client.connect()
            assert all(not session.closed for session in sessions)
        finally:
            await client.disconnect()
        methods.append("POST")  # The initialized notification also uses the guarded POST session.
    else:
        with pytest.raises(MCPConnectionError) as raised:
            await client.connect()
        cause: BaseException | None = raised.value
        while cause is not None and not isinstance(cause, egress.EgressBlocked):
            cause = cause.__cause__
        assert isinstance(cause, egress.EgressBlocked)

    assert reached == ([] if destination == "dns" else [(method, public) for method in methods])
    assert len(sessions) == (2 if session_class is SseMCPSession else 1)
    assert all(session.closed for session in sessions)
