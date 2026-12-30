"""Navigator identity, scope, and membership contracts with synthetic credentials."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import CIMultiDict
from navigator_auth.decorators import apikey_required
from navigator_auth.exclusions import exclude_methods
from navigator_session.conf import SESSION_NAME
from yarl import URL

import parrot.handlers.navigator_access as access
import parrot.handlers.scope as scope_module
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_identity import resolve_user_id
from parrot.handlers.navigator_access import guard_navigator_credentials, navigator_request_identity
from parrot.handlers.scope import RequestScope
from parrot.mcp.config import AuthMethod, MCPServerConfig
from parrot.mcp.transports.base import RemoteMCPServerBase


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
    state: dict[str, object] = {"scope": RequestScope("alice", "org-a", frozenset({"org-a", "org-b"}))}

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

    state["scope"] = RequestScope("alice", "org-a", frozenset({"org-a", "org-b"}))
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
async def test_client_id_alone_does_not_authorize_a_client(
    auth_harness: dict[str, object], audience: object
) -> None:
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
    evaluator = SimpleNamespace(
        check_access=lambda ctx, kind, name, action: SimpleNamespace(allowed=action in granted)
    )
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
async def test_device_token_chat_needs_write(
    auth_harness: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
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
