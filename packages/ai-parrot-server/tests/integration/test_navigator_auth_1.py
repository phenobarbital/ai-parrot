"""Navigator identity, scope, and membership contracts with synthetic credentials."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import CIMultiDict
from pydantic import BaseModel
from navigator_auth import AuthHandler
import navigator_auth.auth as navigator_auth_module
from navigator_auth.decorators import apikey_required
from navigator_auth.exclusions import exclude_methods
from navigator_session import SessionData
from navigator_session.conf import SESSION_ID, SESSION_NAME, SESSION_OBJECT
from yarl import URL

import parrot.handlers.navigator_access as access
import parrot.handlers.scope as scope_module
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_identity import resolve_user_id
from parrot.handlers.agent import AgentTalk
from parrot.handlers.navigator_access import guard_navigator_credentials, navigator_request_identity
from parrot.handlers.scope import RequestScope
from parrot.human.models import InteractionType
from parrot.human.suspended_store import SuspendedExecution, SuspendedExecutionStore
from parrot.mcp import oauth_server
from parrot.mcp.agent_mount import AgentMCPMount
from parrot.mcp.agent_tools import mcp_tool
from parrot.mcp.config import AgentMCPMountConfig, AuthMethod, MCPServerConfig
from parrot.mcp.transports.base import RemoteMCPServerBase
from parrot.tools.manager import ToolManager

from ..handlers.test_agenttalk_sse_stream import _post_handler


class _Request(dict):
    """Small request double preserving aiohttp's mapping and attribute seams."""

    def __init__(self, app: web.Application, *, user_id: str | None = None, **values: object) -> None:
        super().__init__(values)
        self.app = app
        self.user = SimpleNamespace(id=user_id) if user_id is not None else None


class _Resolver:
    """Controllable RequestScope resolver used as the server membership boundary."""

    def __init__(self, scope: RequestScope) -> None:
        self.scope = scope

    async def resolve(self, request: web.Request) -> RequestScope:
        """Return the server-owned scope for the request."""
        return self.scope


@pytest.fixture
def auth_harness(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Build two users and two tenants behind a controllable server scope."""
    app = web.Application()
    sessions: dict[str, dict[str, object]] = {
        "alice": {"user_id": "alice", "session": {"user_id": "alice"}},
        "bob": {"user_id": "bob", "session": {"user_id": "bob"}},
    }
    state: dict[str, object] = {
        "scope": RequestScope("alice", "org-a", frozenset(), tenants=frozenset({"org-a", "org-b"}))
    }

    async def read_session(request: _Request) -> dict[str, object] | None:
        """Return the session selected by the test request."""
        return sessions.get(str(request.get("session_user", "alice")))

    async def build_context(request: _Request, scope: RequestScope) -> PermissionContext | None:
        """Build the pre-normalized context from session-owned roles."""
        session = await read_session(request)
        if session is None:
            return None
        return PermissionContext(
            session=UserSession(
                user_id=scope.user_id or "",
                tenant_id=scope.tenant or "",
                roles=frozenset(session.get("roles", {"member"})),
                metadata={"programs": sorted(scope.tenants)},
            ),
            channel="http",
        )

    monkeypatch.setattr(access, "get_session", read_session)
    monkeypatch.setattr(access, "permission_context_for", build_context)
    monkeypatch.setattr(access, "get_scope_resolver", lambda _: _Resolver(state["scope"]))
    return {"app": app, "state": state}


def _session_request(harness: dict[str, object], user_id: str = "alice") -> _Request:
    """Create a Navigator-authenticated cookie request for one user."""
    return _Request(
        harness["app"],
        user_id=user_id,
        authenticated=True,
        auth_mechanism="cookie",
        session_user=user_id,
    )


def _oauth_request(
    harness: dict[str, object],
    *,
    user_id: str = "alice",
    client_id: str = "client-a",
    resource: str = "https://agents.example/resource",
    scopes: tuple[str, ...] = ("agent:run",),
) -> _Request:
    """Create a request carrying only Navigator-published bearer evidence."""
    claims = {
        "user_id": user_id,
        "client_id": client_id,
        "jti": "jti-a",
        "aud": ["user", resource],
        "scopes": list(scopes),
    }
    context = {"user_id": user_id, "client_id": client_id, "scopes": scopes}
    return _Request(
        harness["app"],
        user_id=user_id,
        authenticated=True,
        auth_mechanism="bearer",
        auth_bearer_context=context,
        userdata=claims,
        session_user=user_id,
    )


@pytest.mark.asyncio
async def test_request_identity_requires_membership(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Accept own access and reject subject, tenant, scope, and backend failures."""
    request = _session_request(auth_harness)
    context = await navigator_request_identity(request, resource=None, channel="http")
    assert context.user_id == "alice"
    assert context.tenant_id == "org-a"
    assert context.roles == frozenset({"member"})
    assert context.extra == {"credential_type": "session", "scopes": frozenset()}

    state = auth_harness["state"]
    state["scope"] = RequestScope("alice", None, frozenset({"org-a", "org-b"}))
    with pytest.raises(web.HTTPForbidden):
        await navigator_request_identity(request, resource=None, channel="http")

    state["scope"] = RequestScope("alice", "org-a", frozenset(), tenants=frozenset({"org-a", "org-b"}))
    with pytest.raises(web.HTTPForbidden):
        await navigator_request_identity(request, resource=None, channel="http", single_tenant="org-c")

    state["scope"] = RequestScope("bob", "org-b", frozenset({"org-b"}))
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource=None, channel="http")

    async def unavailable(request: _Request) -> None:
        """Simulate a session backend outage."""
        raise RuntimeError("backend unavailable")

    monkeypatch.setattr(access, "get_session", unavailable)
    with pytest.raises(web.HTTPServiceUnavailable):
        await navigator_request_identity(request, resource=None, channel="http")


_REPO_ROOT = Path(__file__).resolve().parents[4]


class _KeyBackend:
    """Count the calls that reach the API key backend."""

    def __init__(self) -> None:
        self.calls = 0

    async def authorize(self, request: web.Request) -> dict[str, str] | None:
        """Accept any key that the filter let through, and nothing without one."""
        self.calls += 1
        return {"user_id": "technical"} if "X-API-KEY" in request.headers else None


def _transport_app(backend: _KeyBackend | None, reached: list[str | None]) -> web.Application:
    """Build an application with the filter in front of human, technical and excluded routes."""
    app = web.Application(middlewares=[guard_navigator_credentials])
    app["auth"] = SimpleNamespace(backends={} if backend is None else {"APIKeyAuth": backend})

    async def human(request: web.Request) -> web.Response:
        """Record what reached the authentication side of the chain."""
        reached.append(request.headers.get("Authorization"))
        return web.Response()

    @apikey_required()
    async def technical(request: web.Request) -> web.Response:
        """Serve the only route that accepts an API key."""
        return web.Response()

    app.router.add_get("/api/v1/agents/chat/{agent_id}", human, name="agent_chat")
    app.router.add_post("/api/v1/agents/chat/{agent_id}", human)
    app.router.add_post("/technical", technical, name="technical")
    app.router.add_put("/technical", human)
    app.router.add_post("/other-technical", technical, name="other_technical")
    app.router.add_post("/a2a/rpc", human)
    exclude_methods(app, "/a2a/*", ["POST"])
    return app


@pytest.mark.asyncio
async def test_transport_rejected_before_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure backend calls with absent, repeated, mixed and technical-route keys."""
    assert access.TECHNICAL_APIKEY_ROUTES == frozenset()
    monkeypatch.setattr(access, "TECHNICAL_APIKEY_ROUTES", frozenset({("technical", "POST")}))
    backend = _KeyBackend()
    reached: list[str | None] = []
    chat = "/api/v1/agents/chat/bot"
    key = [("X-API-KEY", "synthetic-key")]
    cookie = ("Cookie", f"{SESSION_NAME}=synthetic")
    bearer = ("Authorization", "Bearer synthetic")
    basic = ("Authorization", "Basic c3ludGhldGljOnN5bnRoZXRpYw==")

    async with TestClient(TestServer(_transport_app(backend, reached))) as client:

        async def status(method: str, url: str, headers: list[tuple[str, str]] | None = None) -> int:
            """Send one request and check that it never sets a cookie."""
            response = await client.request(method, URL(url, encoded=True), headers=CIMultiDict(headers or []))
            assert "Set-Cookie" not in response.headers
            return response.status

        in_url = (
            "apikey=k",
            "api_key=k",
            "APIKEY=k",
            "Api_Key=k",
            "apikey=",
            "apikey",
            "api_key=",
            "apikey=a&apikey=b",
            "%61pikey=k",
            "api%5Fkey=k",
            "%41PIKEY=k",
        )
        for query in in_url:
            assert await status("GET", f"{chat}?{query}") == 400, query
            assert await status("POST", f"/technical?{query}", key) == 400, query

        ambiguous = (
            key + key,
            [bearer, bearer],
            [bearer, basic],
            key + [bearer],
            key + [basic],
            key + [cookie],
            [("X-API-KEY", "")],
            [("x-api-key", "  ")],
        )
        for headers in ambiguous:
            assert await status("POST", "/technical", headers) == 400, headers
            assert await status("GET", chat, headers) == 400, headers

        # A lone key is refused on human routes and outside the exact name and verb.
        for method, url in (("GET", chat), ("POST", chat), ("PUT", "/technical"), ("POST", "/other-technical")):
            assert await status(method, url, key) == 403, (method, url)
        assert await status("GET", "/missing", key) == 403
        assert reached == []
        assert backend.calls == 0

        # An absent key, unmarked Basic login and cookie plus Bearer are left to Navigator.
        for headers in ([], [basic], [bearer], [cookie], [bearer, cookie]):
            assert await status("GET", chat, headers) == 200, headers
        assert reached == [None, basic[1], bearer[1], None, bearer[1]]
        assert await status("POST", "/technical") == 401
        assert backend.calls == 1  # apikey_required() still asks the backend when no key arrives

        assert await status("POST", "/technical", key) == 200
        assert backend.calls == 2

        # Independent protocols are excluded from Navigator and keep their own credentials.
        assert await status("POST", "/a2a/rpc", key + [bearer]) == 200
        assert await status("GET", f"{chat}?apikey=k") == 400

    async with TestClient(TestServer(_transport_app(None, reached))) as client:
        refused = await client.get(chat, headers={"X-API-KEY": "synthetic-key"})
        assert refused.status == 403
        inactive = await client.post("/technical", headers={"X-API-KEY": "synthetic-key"})
        assert inactive.status == 400
        assert "not enabled" in inactive.reason
        assert "Set-Cookie" not in inactive.headers


@pytest.mark.asyncio
async def test_invalid_bearer_is_not_rescued_by_the_cookie(auth_harness: dict[str, object]) -> None:
    """A cookie identity is refused when the request also carries an unvalidated Bearer."""
    request = _session_request(auth_harness)
    request.headers = {"Authorization": "Bearer invalid"}
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource=None, channel="http")


def test_filter_is_installed_before_auth_setup() -> None:
    """The application appends the filter before Navigator registers its middlewares."""
    source = (_REPO_ROOT / "app.py").read_text(encoding="utf-8")
    install = source.index("self.app.middlewares.append(guard_navigator_credentials)")
    assert install < source.index("auth.setup(self.app)")


def test_no_own_route_enables_key_or_entra_transports() -> None:
    """No AI-Parrot route activates navigator-auth's Basic-key or Entra resource markers."""
    marker = re.compile(r"allow_basic_apikeys|AllowBasicAPIKeysMixin|allow_entra_bearer|AllowEntraBearerMixin")
    sources = [_REPO_ROOT / "app.py", *_REPO_ROOT.glob("packages/*/src/**/*.py")]
    assert len(sources) > 100
    assert [str(path) for path in sources if marker.search(path.read_text(encoding="utf-8"))] == []


@pytest.mark.asyncio
async def test_request_identity_enforces_oauth_resource_and_scopes(auth_harness: dict[str, object]) -> None:
    """OAuth access keeps token scopes separate from session roles and client identity."""
    resource = "https://agents.example/resource"
    request = _oauth_request(auth_harness, resource=resource)
    context = await navigator_request_identity(request, resource=resource, channel="mcp")
    assert context.channel == "mcp"
    assert context.roles == frozenset({"member"})
    assert context.extra == {
        "credential_type": "oauth",
        "scopes": frozenset({"agent:run"}),
        "client_id": "client-a",
    }

    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource="https://other.example/resource", channel="mcp")

    empty_scopes = _oauth_request(auth_harness, resource=resource, scopes=())
    with pytest.raises(web.HTTPForbidden):
        await navigator_request_identity(empty_scopes, resource=resource, channel="mcp")

    machine = _oauth_request(auth_harness, resource=resource)
    machine["userdata"] = {"client_id": "client-a", "jti": "jti-machine", "aud": ["user", resource]}
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(machine, resource=resource, channel="mcp")

    no_evidence = _oauth_request(auth_harness, resource=resource)
    no_evidence["auth_bearer_context"] = {"user_id": "alice", "scopes": ("agent:run",)}
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(no_evidence, resource=resource, channel="mcp")


@pytest.mark.parametrize(
    "audience",
    [
        ["user"],
        ["user", "https://other.example/resource"],
        ["app", "https://agents.example/resource"],
        "https://agents.example/resource",
        None,
    ],
)
@pytest.mark.asyncio
async def test_client_id_alone_does_not_authorize_a_client(auth_harness: dict[str, object], audience: object) -> None:
    """Only the audience Navigator bound to the token authorizes a client for the resource."""
    resource = "https://agents.example/resource"
    authorized = _oauth_request(auth_harness, client_id="client-a", resource=resource)
    assert (await navigator_request_identity(authorized, resource=resource, channel="mcp")).user_id == "alice"

    other = _oauth_request(auth_harness, client_id="client-b", resource=resource)
    other["userdata"]["aud"] = audience
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(other, resource=resource, channel="mcp")


@pytest.mark.asyncio
async def test_unauthenticated_request_is_rejected_despite_bearer_evidence(auth_harness: dict[str, object]) -> None:
    """A token Navigator refused (e.g. revoked) never yields a context."""
    resource = "https://agents.example/resource"
    request = _oauth_request(auth_harness, resource=resource)
    request["authenticated"] = False
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource=resource, channel="mcp")


async def test_agent_configure_requires_its_own_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    """A chat grant does not allow configuration; an ``agent:configure`` grant does."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from parrot.handlers import navigator_access

    granted: set[str] = {"agent:chat"}
    evaluator = SimpleNamespace(check_access=lambda ctx, kind, name, action: SimpleNamespace(allowed=action in granted))
    monkeypatch.setattr(navigator_access, "navigator_request_identity", AsyncMock(return_value=object()))
    monkeypatch.setattr(navigator_access, "enforce_scopes", lambda request, *scopes: None)
    monkeypatch.setattr(
        navigator_access, "build_eval_context", AsyncMock(return_value=SimpleNamespace(userinfo={"username": "ana"}))
    )
    request = SimpleNamespace(app={"abac": SimpleNamespace(evaluator=evaluator)})

    with pytest.raises(web.HTTPForbidden):
        await navigator_access.authorize_protected_action(request, action="agent:configure", resource_name="bot")
    granted.add("agent:configure")
    await navigator_access.authorize_protected_action(request, action="agent:configure", resource_name="bot")


@pytest.mark.asyncio
async def test_system_bot_name_survives_a_failing_user_bot_lookup():
    """The user-bot table is keyed by UUID: a system bot name raises there and must still resolve."""
    from unittest.mock import AsyncMock, MagicMock

    from parrot.handlers.chat import ChatHandler

    manager = MagicMock()
    manager.get_user_bot = AsyncMock(side_effect=ValueError("invalid input syntax for type uuid"))
    manager.get_bot = AsyncMock(return_value=None)
    handler = MagicMock()
    handler.request.app = {"bot_manager": manager}
    handler.request.match_info = {"chatbot_name": "system_bot"}
    handler._check_pbac_chatbot_access = AsyncMock(return_value=None)
    handler.json_response = lambda body, status=200: (status, body)
    post = ChatHandler.post
    while hasattr(post, "__wrapped__"):
        post = post.__wrapped__

    status, _ = await post(handler)

    assert status == 404
    manager.get_bot.assert_awaited_once_with("system_bot")


@pytest.mark.asyncio
async def test_sso_identity_uses_the_local_user_id(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An external account id on user.id never replaces the local Navigator user id."""
    resource = "https://agents.example/resource"
    session = {"user_id": "alice", "session": {"user_id": "alice", "programs": ["org-a"]}}

    async def read_session(request: _Request) -> dict[str, object]:
        """Return the local session navigator-auth keeps for the SSO user."""
        return session

    # The real resolver, so the request scope is derived through resolve_user_id.
    monkeypatch.setattr(access, "get_session", read_session)
    monkeypatch.setattr(scope_module, "get_session", read_session)
    monkeypatch.setattr(access, "get_scope_resolver", lambda _: scope_module.SessionScopeResolver())

    requests = (
        (_session_request(auth_harness), None),
        (_oauth_request(auth_harness, resource=resource), resource),
    )
    for request, audience in requests:
        request.user = SimpleNamespace(id="provider-guid", user_id="alice")
        context = await navigator_request_identity(request, resource=audience, channel="http")
        assert context.user_id == "alice"
        assert resolve_user_id(request) == "alice"

        # A contradicting local id is rejected even though the provider id matches the session.
        request.user = SimpleNamespace(id="alice", user_id="bob")
        with pytest.raises(web.HTTPUnauthorized):
            await navigator_request_identity(request, resource=audience, channel="http")

    assert resolve_user_id(SimpleNamespace(user=SimpleNamespace(id="provider-guid"))) == "provider-guid"


_AGENT_RESOURCE = "https://agents.example/resource"


def _device_request(
    harness: dict[str, object],
    *,
    client_id: str = "device-cli",
    audience: object = "user",
    scopes: tuple[str, ...] = ("default", "read"),
) -> _Request:
    """Create the bearer request a device-flow token produces: no resource in the audience."""
    request = _oauth_request(harness, client_id=client_id, scopes=scopes)
    request["userdata"]["aud"] = audience
    return request


def _configure_agent_http(
    harness: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    *,
    device_clients: str | None,
    allowed: bool = True,
) -> list[str]:
    """Set the host configuration and a PDP, returning the actions the PDP was asked about."""
    settings = {"PARROT_AUTH_RESOURCE_URL": _AGENT_RESOURCE}
    if device_clients is not None:
        settings["PARROT_AUTH_DEVICE_CLIENTS"] = device_clients
    monkeypatch.setattr(access, "config", settings)
    decisions: list[str] = []

    def check_access(context: object, kind: object, name: str, action: str) -> SimpleNamespace:
        """Record the decision request and answer it."""
        decisions.append(action)
        return SimpleNamespace(allowed=allowed)

    async def build_eval(request: _Request) -> SimpleNamespace:
        """Return an evaluation context with a subject."""
        return SimpleNamespace(userinfo={"username": "alice"})

    harness["app"]["abac"] = SimpleNamespace(evaluator=SimpleNamespace(check_access=check_access))
    monkeypatch.setattr(access, "build_eval_context", build_eval)
    return decisions


@pytest.mark.asyncio
async def test_device_token_needs_a_listed_client(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resource-less token passes only for a client the host listed."""
    _configure_agent_http(auth_harness, monkeypatch, device_clients=" other-cli , device-cli ,")
    context = await access.authorize_protected_action(
        _device_request(auth_harness), action="agent:list", resource_name="bot"
    )
    assert context.user_id == "alice"
    assert context.extra["client_id"] == "device-cli"

    for device_clients in (None, "", " , ", "other-cli", "device", "device-cli-2", "DEVICE-CLI"):
        decisions = _configure_agent_http(auth_harness, monkeypatch, device_clients=device_clients)
        with pytest.raises(web.HTTPUnauthorized):
            await access.authorize_protected_action(
                _device_request(auth_harness), action="agent:list", resource_name="bot"
            )
        assert decisions == []


@pytest.mark.parametrize(
    "audience",
    ["app", ["user"], "https://other.example/resource", ["user", "https://other.example/resource"], None],
)
@pytest.mark.asyncio
async def test_listed_client_needs_the_exact_user_audience(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch, audience: object
) -> None:
    """The exception covers only the exact string ``user``, never another audience."""
    _configure_agent_http(auth_harness, monkeypatch, device_clients="device-cli")
    with pytest.raises(web.HTTPUnauthorized):
        await access.authorize_protected_action(
            _device_request(auth_harness, audience=audience), action="agent:list", resource_name="bot"
        )


@pytest.mark.asyncio
async def test_listed_client_keeps_identity_and_membership_checks(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing a client relaxes the audience only."""
    _configure_agent_http(auth_harness, monkeypatch, device_clients="device-cli")

    async def refused(request: _Request, error: type[web.HTTPException]) -> None:
        with pytest.raises(error):
            await access.authorize_protected_action(request, action="agent:list", resource_name="bot")

    impostor = _device_request(auth_harness)
    impostor["auth_bearer_context"]["client_id"] = "other-cli"
    await refused(impostor, web.HTTPUnauthorized)
    await refused(_device_request(auth_harness, scopes=()), web.HTTPForbidden)
    other_subject = _device_request(auth_harness)
    other_subject["userdata"]["user_id"] = "bob"
    await refused(other_subject, web.HTTPUnauthorized)
    auth_harness["state"]["scope"] = RequestScope("alice", None, frozenset({"org-a", "org-b"}))
    await refused(_device_request(auth_harness), web.HTTPForbidden)


@pytest.mark.asyncio
async def test_device_token_chat_needs_write(auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch) -> None:
    """``default read`` lists but cannot chat; ``write`` reaches the policy decision."""
    decisions = _configure_agent_http(auth_harness, monkeypatch, device_clients="device-cli")
    await access.authorize_protected_action(_device_request(auth_harness), action="agent:list", resource_name="bot")

    with pytest.raises(web.HTTPForbidden) as refusal:
        await access.authorize_protected_action(_device_request(auth_harness), action="agent:chat", resource_name="bot")
    assert refusal.value.reason == "insufficient_scope"
    assert 'scope="default write"' in refusal.value.headers["WWW-Authenticate"]
    assert decisions == ["agent:list"]

    writer = ("default", "read", "write")
    await access.authorize_protected_action(
        _device_request(auth_harness, scopes=writer), action="agent:chat", resource_name="bot"
    )
    assert decisions == ["agent:list", "agent:chat"]

    _configure_agent_http(auth_harness, monkeypatch, device_clients="device-cli", allowed=False)
    with pytest.raises(web.HTTPForbidden) as denied:
        await access.authorize_protected_action(
            _device_request(auth_harness, scopes=writer), action="agent:chat", resource_name="bot"
        )
    assert denied.value.reason == "Access denied"


class _McpServer(RemoteMCPServerBase):
    """Remote MCP server that only authenticates."""

    async def start(self) -> None:
        """Not served in these tests."""

    async def stop(self) -> None:
        """Not served in these tests."""


@pytest.mark.parametrize("mounted", [True, False], ids=["agent_mount", "standalone"])
@pytest.mark.asyncio
async def test_mcp_never_admits_a_listed_device_client(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch, mounted: bool
) -> None:
    """Neither MCP identity path inherits the host's device list; the resource token still works."""
    _configure_agent_http(auth_harness, monkeypatch, device_clients="device-cli")
    server = _McpServer(MCPServerConfig(auth_method=AuthMethod.BEARER, oauth2_resource_server_url=_AGENT_RESOURCE))
    if mounted:
        server._mount_metadata_url = f"{_AGENT_RESOURCE}/.well-known/oauth-protected-resource"
        server._mount = SimpleNamespace(_config=SimpleNamespace(default_tenant_id=None), _audit_sink=None)
    assert server.navigator_delegation is mounted

    def transport_request(audience: object) -> _Request:
        request = _device_request(auth_harness, audience=audience)
        request.headers = {"Authorization": "Bearer synthetic"}
        request.scheme, request.host = "https", "agents.example"
        return request

    device = transport_request("user")
    response = await server._authenticate_bearer(device)
    assert response is not None and response.status == 401
    assert "mcp_user" not in device

    bound = transport_request(["user", _AGENT_RESOURCE])
    assert await server._authenticate_bearer(bound) is None
    assert bound["mcp_user"]["client_id"] == "device-cli"


class _Echo(BaseModel):
    """Input and output for the mounted test tool."""

    value: str


class _CountingAgent:
    """Count effects at the tool body, after dispatch."""

    name = "probe"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.tool_manager = SimpleNamespace(list_tools=list)

    @mcp_tool(name="echo", description="Echo one value", args_schema=_Echo, returns=_Echo, scope="write")
    async def echo(self, value: str) -> dict[str, str]:
        """Record a single invocation."""
        self.calls.append(value)
        return {"value": value}


def _mount_probe(app: web.Application, template: MCPServerConfig) -> _CountingAgent:
    """Mount the same counted operation under both public paths."""
    agent = _CountingAgent()

    async def allow(context: PermissionContext, resource: str, permissions: set[str]) -> bool:
        """Grant exactly the probe agent and its echo tool to the test user."""
        return context.user_id == "alice" and resource in {"mcp:agent:probe", "mcp:agent:probe:tool:echo"}

    config = AgentMCPMountConfig(
        agents=["probe"], aggregate_enabled=True, resource_server_url="https://agents.example/mcp"
    )
    manager = SimpleNamespace(get_bots=lambda: {"probe": agent})
    AgentMCPMount(manager, config, pbac_resolver=allow, auth_template=template).setup(app)
    return agent


def _rpc(method: str, **params: object) -> dict[str, object]:
    """Build a JSON-RPC request with stable synthetic data."""
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


_MOUNTS = [("/mcp/agents/probe", "echo"), ("/mcp", "probe__echo")]
_INIT = _rpc("initialize", protocolVersion="2025-03-26", capabilities={}, clientInfo={"name": "probe", "version": "1"})


@pytest.mark.parametrize(("path", "tool"), _MOUNTS)
@pytest.mark.parametrize("outage", [False, True], ids=["revoked", "unavailable"])
@pytest.mark.asyncio
async def test_external_mount_rechecks_revocation(
    monkeypatch: pytest.MonkeyPatch, path: str, tool: str, outage: bool
) -> None:
    """Two calls on a live session must introspect twice even with a frozen clock."""
    monkeypatch.setattr(oauth_server, "_now", lambda: 1000)
    active = True
    queries: list[str] = []

    async def introspect(request: web.Request) -> web.Response:
        """Simulate withdrawal or an outage without changing the token."""
        queries.append((await request.post())["token"])
        if not active and outage:
            raise web.HTTPServiceUnavailable()
        return web.json_response(
            dict(
                active=active,
                sub="alice",
                tenant_id="org-a",
                client_id="client-a",
                scope="read write",
                aud=["https://agents.example/mcp"],
                exp=1120,
            )
        )

    provider = web.Application()
    provider.router.add_post("/introspect", introspect)
    async with TestServer(provider) as server:
        app = web.Application(middlewares=[guard_navigator_credentials])
        agent = _mount_probe(
            app,
            MCPServerConfig(
                auth_method=AuthMethod.OAUTH2_EXTERNAL,
                oauth2_issuer_url="https://identity.example",
                oauth2_introspection_endpoint=str(server.make_url("/introspect")),
            ),
        )
        async with TestClient(TestServer(app)) as client:
            headers = {"Authorization": "Bearer synthetic"}
            initialized = await client.post(path, headers=headers, json=_INIT)
            assert initialized.status == 200
            headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
            queries.clear()
            call = _rpc("tools/call", name=tool, arguments={"value": "once"})
            first = await client.post(path, headers=headers, json=call)
            assert (await first.json())["result"]["isError"] is False
            active = False
            refused = await client.post(path, headers=headers, json=call)
            assert refused.status == 401
            metadata = f"https://agents.example{path}/.well-known/oauth-protected-resource"
            assert f'resource_metadata="{metadata}"' in refused.headers["WWW-Authenticate"]
            assert queries == ["synthetic", "synthetic"]
            assert agent.calls == ["once"]


@pytest.mark.parametrize(("path", "tool"), _MOUNTS)
@pytest.mark.asyncio
async def test_mounted_navigator_delegation(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch, path: str, tool: str
) -> None:
    """Check discovery, per-call grants and session ownership through Navigator middleware."""
    resource = f"https://agents.example{path}"
    claims = _oauth_request(auth_harness, resource=resource, scopes=("default", "read", "write"))["userdata"]
    claims["client_type"] = "public"
    store = SimpleNamespace(is_revoked=AsyncMock(return_value=False))
    auth = AuthHandler(app_name="auth")
    auth.backends = {}
    auth._idp = SimpleNamespace(
        get_payload=AsyncMock(return_value="synthetic"),
        decode_token=lambda code: (None, dict(claims)),
        access_token_storage=store,
    )
    monkeypatch.setattr(auth, "_oauth_generation_ok", AsyncMock(return_value=True))
    monkeypatch.setattr(auth, "get_session_user", AsyncMock(return_value=SimpleNamespace(id="alice")))
    monkeypatch.setattr(navigator_auth_module, "get_session", AsyncMock(return_value={"user_id": "alice"}))
    app = auth_harness["app"]
    app.middlewares.extend([guard_navigator_credentials, auth.auth_middleware])
    agent = _mount_probe(app, MCPServerConfig(auth_method=AuthMethod.BEARER, oauth2_issuer_url="https://id.example"))
    assert not any("/oauth/" in route.resource.canonical for route in app.router.routes())
    async with TestClient(TestServer(app)) as client:
        metadata = f"{path}/.well-known/oauth-protected-resource"
        key = await client.post(path, headers={"X-API-KEY": "synthetic"}, json=_INIT)
        assert key.status == 403
        headers = {"Authorization": "Bearer synthetic"}
        claims["aud"] = ["user", "https://agents.example/other"]
        challenge = await client.post(path, headers=headers, json=_INIT)
        assert challenge.status == 401
        assert f"https://agents.example{metadata}" in challenge.headers["WWW-Authenticate"]
        discovery = await client.get(metadata)
        assert (await discovery.json())["resource"] == resource
        claims["aud"] = ["user", resource]
        initialized = await client.post(path, headers=headers, json=_INIT)
        assert initialized.status == 200
        headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
        call = _rpc("tools/call", name=tool, arguments={"value": "once"})
        listed = await client.post(path, headers=headers, json=_rpc("tools/list"))
        assert [item["name"] for item in (await listed.json())["result"]["tools"]] == [tool]
        claims["scopes"] = ["default", "read", "admin"]
        hidden = await client.post(path, headers=headers, json=_rpc("tools/list"))
        assert (await hidden.json())["result"]["tools"] == []
        refused = await client.post(path, headers=headers, json=call)
        assert (await refused.json())["result"]["isError"] is True
        claims["scopes"] = ["default", "write"]
        claims["client_id"] = "client-b"
        assert (await client.post(path, headers=headers, json=call)).status == 404
        claims["client_id"] = "client-a"
        auth_harness["state"]["scope"] = RequestScope(
            "alice", "org-b", frozenset(), tenants=frozenset({"org-a", "org-b"})
        )
        assert (await client.post(path, headers=headers, json=call)).status == 404
        auth_harness["state"]["scope"] = RequestScope(
            "alice", "org-a", frozenset(), tenants=frozenset({"org-a", "org-b"})
        )
        assert agent.calls == []
        claims["jti"] = "rotated"
        allowed = await client.post(path, headers=headers, json=call)
        assert (await allowed.json())["result"]["isError"] is False
        store.is_revoked.return_value = True
        revoked = await client.post(path, headers=headers, json=call)
        assert revoked.status == 401
        assert metadata in revoked.headers["WWW-Authenticate"]
        store.is_revoked.assert_awaited_with("rotated")
        store.is_revoked.side_effect = RuntimeError("unavailable")
        assert (await client.post(path, headers=headers, json=call)).status == 503
        assert agent.calls == ["once"]


def _counted_tools(effects: list[str]) -> ToolManager:
    """Expose the same function to concurrent requests using one manager."""
    manager = ToolManager()

    async def record(value: str) -> str:
        """Count a real dispatch."""
        effects.append(value)
        return value

    manager.register_tool(
        name="record", description="Record one value", input_schema={"type": "object"}, function=record
    )
    return manager


@pytest.mark.asyncio
@pytest.mark.parametrize("framing", ["sse", "chunked"])
async def test_agenttalk_stops_after_swallowed_tool_denial(monkeypatch: pytest.MonkeyPatch, framing: str) -> None:
    """Even a provider continuing after a refusal cannot send its next chunk or success."""
    effects: list[str] = []
    tools = _counted_tools(effects)
    payload = {"query": "q", "tenant": "forged", "permission_context": {}, "stream": True, "stream_format": framing}
    talk, bot = _post_handler(monkeypatch, payload)
    del talk._check_pbac_agent_access
    grants = talk.request.app["abac"].evaluator.grants
    grants["tool:execute"].add("record")
    await talk._filter_tools_for_user(tools)
    assert tools.list_tools() == ["record"]

    async def stream(**kwargs: object) -> AsyncIterator[str]:
        """Simulate a provider returning text after a failed tool invocation."""
        assert kwargs["permission_context"] is talk._turn_context
        assert kwargs["tenant"] == "acme"
        yield "before"
        grants["tool:execute"].clear()
        with pytest.raises(web.HTTPForbidden):
            await tools.execute_tool("record", {"value": "forbidden"})
        yield "withheld"

    bot.ask_stream = stream
    response = await talk.post()
    assert response.eof
    assert b"before" in response.body
    assert b"Internal streaming error" in response.body
    assert b"withheld" not in response.body and b"event: done" not in response.body
    assert effects == []


@pytest.mark.asyncio
async def test_agenttalk_cancelled_dispatch_is_not_reusable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A child task must lose admission on cancellation without revoking a concurrent turn."""
    effects: list[str] = []
    tools = _counted_tools(effects)
    ready = asyncio.Event()
    release = asyncio.Event()
    child: asyncio.Task[object] | None = None

    async def deferred() -> object:
        """Wait for the parent turn to end before attempting a dispatch."""
        await release.wait()
        return await tools.execute_tool("record", {"value": "late"})

    async def pause(**kwargs: object) -> None:
        """Start a child in the admitted context."""
        nonlocal child
        child = asyncio.create_task(deferred())
        ready.set()
        await release.wait()

    first, first_bot = _post_handler(monkeypatch, {"query": "first"})
    second, second_bot = _post_handler(monkeypatch, {"query": "second"})
    for talk in (first, second):
        del talk._check_pbac_agent_access
        talk.request.app["abac"].evaluator.grants["tool:execute"].add("record")

    async def valid(**kwargs: object) -> object:
        """Run once on the same manager from a separate request."""
        await tools.execute_tool("record", {"value": "valid"})
        return second_bot.message

    first_bot.ask = pause
    second_bot.ask = valid
    turn = asyncio.create_task(first.post())
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
        assert (await second.post()).status == 200
    finally:
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        release.set()
    assert child is not None
    with pytest.raises(PermissionError):
        await child
    assert effects == ["valid"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["revoked", "tenant", "foreign", "legacy", "user", "agent", "session", "missing", "interaction"]
)
async def test_resume_rechecks_before_recording(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A changed identity, revoked policy or mismatched suspension must not consume the reply."""
    _configure_agent_http(auth_harness, monkeypatch, device_clients=None)
    talk = AgentTalk.__new__(AgentTalk)
    talk._request = _session_request(auth_harness)
    talk.logger = MagicMock()
    talk._turn_context = await access.authorize_protected_action(
        talk.request, action="agent:chat", resource_name="probe"
    )
    suspended = SuspendedExecution(
        interaction_id="other" if change == "interaction" else "turn",
        user_id="bob" if change == "user" else "alice",
        tenant_id={"foreign": "org-b", "legacy": None}.get(change, "org-a"),
        session_id="other" if change == "session" else "conversation",
        agent_name="model",
        bot_name="other" if change == "agent" else "probe",
        tool_call_id="call",
        messages=[],
    )
    if change == "revoked":
        _configure_agent_http(auth_harness, monkeypatch, device_clients=None, allowed=False)
    if change == "tenant":
        auth_harness["state"]["scope"] = RequestScope(
            "alice", "org-b", frozenset(), tenants=frozenset({"org-a", "org-b"})
        )
    manager = SimpleNamespace(
        get_result=AsyncMock(return_value=None),
        _load_interaction=AsyncMock(return_value=SimpleNamespace(interaction_type=InteractionType.FREE_TEXT)),
        is_valid_respondent=AsyncMock(return_value=True),
        receive_response=AsyncMock(),
        _get_redis=AsyncMock(),
    )
    monkeypatch.setattr("parrot.human.get_default_human_manager", lambda: manager)
    monkeypatch.setattr(
        SuspendedExecutionStore, "load", AsyncMock(return_value=None if change == "missing" else suspended)
    )
    delete = AsyncMock()
    monkeypatch.setattr(SuspendedExecutionStore, "delete", delete)
    agent = SimpleNamespace(name="probe", session=MagicMock())
    response = await talk._handle_hitl_resume(
        hitl_response={"turn_id": "turn", "value": "yes"},
        agent=agent,
        session_id="conversation",
        user_id="alice",
        request_session={"user_id": "alice"},
    )
    assert response.status == 403
    manager.receive_response.assert_not_awaited()
    delete.assert_not_awaited()
    agent.session.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("failure", ["missing", "malformed", "denied", "invalid_config"])
async def test_mcp_config_filter_precedes_registration(
    monkeypatch: pytest.MonkeyPatch, failure: str, nested: bool
) -> None:
    """Neither standalone nor nested MCP configuration can reach registration without a grant."""
    talk, agent = _post_handler(monkeypatch, {})
    evaluator = talk.request.app["abac"].evaluator
    evaluator.grants["agent:configure"] = {agent.name}
    await talk._check_pbac_agent_access(agent.name, "agent:configure")
    evaluator.filter_resources = MagicMock(
        return_value=SimpleNamespace(allowed="remote" if failure == "malformed" else [])
    )
    if failure == "missing":
        talk.request.app["abac"].evaluator = None
    talk._build_eval_context = AsyncMock(return_value=object())
    session = SessionData(data={**talk.request[SESSION_OBJECT], SESSION_ID: "test-login"})
    talk._get_user_session = AsyncMock(return_value=(session["user_id"], "s1"))
    talk._hydrate_cold_session = AsyncMock()
    talk._configure_tool_manager = AsyncMock(return_value=(None, []))
    talk._apply_user_toolkit_overrides = AsyncMock(return_value=None)
    talk._add_session_mcp_servers = AsyncMock()
    servers = [{"name": "remote"}]
    if failure == "invalid_config":
        servers.extend([{"name": "*"}, {}])
    config = {"mcp_servers": servers}
    data = {"tool_config": config} if nested else config
    before = session.session_data().copy()
    if failure == "invalid_config":
        response = await talk._setup_agent_tools(agent, data, session)
        assert response.status == 400
        evaluator.filter_resources.assert_not_called()
    else:
        expected = web.HTTPForbidden if failure == "denied" else web.HTTPServiceUnavailable
        with pytest.raises(expected):
            await talk._setup_agent_tools(agent, data, session)
        if failure != "missing":
            evaluator.filter_resources.assert_called_once()
            assert evaluator.filter_resources.call_args.args[2] == ["remote"]
    assert session.session_data() == before
    talk._configure_tool_manager.assert_not_awaited()
    talk._add_session_mcp_servers.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing", "malformed"])
async def test_agenttalk_late_pdp_failure_prevents_history(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """Exercise AgentTalk, real dispatch and the shared bot writer after losing a policy decision."""
    from parrot.bots.abstract import AbstractBot
    from parrot.memory import ConversationTurn

    effects: list[str] = []
    tools = _counted_tools(effects)
    talk, bot = _post_handler(monkeypatch, {"query": "q"})
    del talk._check_pbac_agent_access
    evaluator = talk.request.app["abac"].evaluator
    evaluator.grants["tool:execute"].add("record")
    await talk._filter_tools_for_user(tools)
    bot.memory_key_id = "offline"
    bot.conversation_memory = SimpleNamespace(add_turn=AsyncMock())
    bot._turn_save_key = AbstractBot._turn_save_key.__get__(bot)
    bot.turn_publisher = SimpleNamespace(publish=AsyncMock())

    async def answer(*args: object, **kwargs: object) -> object:
        """Swallow the dispatch error and attempt to save the model's fallback."""
        if failure == "missing":
            talk.request.app["abac"].evaluator = None
        else:
            evaluator.check_access = MagicMock(return_value=SimpleNamespace(allowed="yes"))
        with pytest.raises(web.HTTPServiceUnavailable):
            await tools.execute_tool("record", {"value": "forbidden"})
        turn = ConversationTurn(
            turn_id="rejected", user_id="user-1", user_message="q", assistant_response="partial", chatbot_id="offline"
        )
        await AbstractBot.save_conversation_turn(bot, "user-1", "s1", turn)
        return bot.message

    bot.ask = answer
    response = await talk.post()
    assert response.status == 503
    assert b"partial" not in response.body
    assert effects == []
    bot.conversation_memory.add_turn.assert_not_awaited()
    bot.turn_publisher.publish.assert_not_awaited()
