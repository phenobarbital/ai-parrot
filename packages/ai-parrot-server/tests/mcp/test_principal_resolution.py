"""Unit tests for principal resolution + tenant binding (FEAT-477, TASK-2604)."""

from types import SimpleNamespace

import pytest
from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext
from parrot.handlers import caller_context, navigator_access
from parrot.handlers.scope import RequestScope
from parrot.mcp.config import AuthMethod, MCPServerConfig
from parrot.mcp.principal_guard import (
    published_principal,
    resolve_principal,
    resolve_tenant,
    runtime_key,
)
from parrot.mcp.transports.base import RemoteMCPServerBase

_RESOURCE = "https://agents.example/mcp/agents/bot"


class _Server(RemoteMCPServerBase):
    async def start(self) -> None:
        """Not served in these tests."""

    async def stop(self) -> None:
        """Not served in these tests."""


class _Request(dict):
    """Mapping-style request carrying what a transport reads."""

    def __init__(self, app: dict, **values: object) -> None:
        super().__init__(values)
        self.app = app
        self.headers = {"Authorization": "Bearer synthetic-token"}
        self.scheme = "https"
        self.host = "agents.example"


class _Resolver:
    def __init__(self, scope: RequestScope) -> None:
        self.scope = scope

    async def resolve(self, request: object) -> RequestScope:
        return self.scope


@pytest.fixture
def navigator(monkeypatch):
    """Server session and membership that Navigator would publish for alice."""
    session = {"user_id": "alice", "roles": ["member"], AUTH_SESSION_OBJECT: {"user_id": "alice"}}

    async def get_session(request):
        return session

    monkeypatch.setattr(navigator_access, "get_session", get_session)
    monkeypatch.setattr(caller_context, "get_session", get_session)
    resolver = _Resolver(RequestScope("alice", "org-a", frozenset()))
    return SimpleNamespace(app={"scope_resolver": resolver}, resolver=resolver)


def _bearer_request(app: dict, *, audience: str = _RESOURCE, scopes=("read", "admin")) -> _Request:
    claims = {"user_id": "alice", "client_id": "client-a", "jti": "jti-a", "aud": ["user", audience]}
    return _Request(
        app,
        authenticated=True,
        auth_mechanism="bearer",
        auth_bearer_context={"user_id": "alice", "client_id": "client-a", "scopes": scopes},
        userdata=claims,
    )


def _server(method: AuthMethod = AuthMethod.BEARER, tenant: str | None = None) -> RemoteMCPServerBase:
    extra = {"oauth2_introspection_endpoint": "https://idp.example/introspect"}
    server = _Server(MCPServerConfig(auth_method=method, oauth2_resource_server_url=_RESOURCE, **extra))
    server._mount_metadata_url = f"{_RESOURCE}/.well-known/oauth-protected-resource"
    server._mount = SimpleNamespace(_config=_Cfg(tenant), _audit_sink=_AuditSpy())
    return server


class _Introspection:
    def __init__(self, result) -> None:
        self.result = result

    async def validate_token(self, token):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _Cfg:
    def __init__(self, default_tenant_id=None):
        self.default_tenant_id = default_tenant_id


@pytest.fixture
def cfg_with_default():
    return _Cfg(default_tenant_id="mount-default")


@pytest.fixture
def cfg_without_default():
    return _Cfg(default_tenant_id=None)


@pytest.fixture
def oauth_req():
    """A request populated the way `_authenticate_oauth_external` leaves it."""
    return {
        "mcp_user": {
            "user_id": "user-oauth-1",
            "scopes": ["read", "write"],
            "token_info": {"sub": "user-oauth-1", "client_id": "claude-uid"},
        }
    }


@pytest.fixture
def apikey_req():
    """A request populated the way `_authenticate_api_key` leaves it (no token_info)."""
    return {"mcp_user": {"user_id": "user-apikey-1", "scopes": ["read"]}}


class _AuditSpy:
    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        self.calls.append(payload)

    @property
    def last(self) -> dict:
        return self.calls[-1]


@pytest.fixture
def audit_spy():
    return _AuditSpy()


class TestPrincipalResolution:
    async def test_principal_from_oauth_and_api_key(self, oauth_req, apikey_req, cfg_with_default):
        a = await resolve_principal(oauth_req, cfg_with_default)
        b = await resolve_principal(apikey_req, cfg_with_default)
        assert isinstance(a, PermissionContext) and isinstance(b, PermissionContext)
        assert a.session.user_id == "user-oauth-1"
        assert b.session.user_id == "user-apikey-1"
        assert type(a) is type(b)
        assert a.channel == b.channel == "mcp"

    @pytest.mark.parametrize(
        "info,expected",
        [
            ({"tenant_id": "t1"}, "t1"),
            ({"org_id": "t2"}, "t2"),
            ({"tenant_id": "t1", "org_id": "t2"}, "t1"),
            ({}, "mount-default"),
        ],
    )
    def test_tenant_precedence(self, info, expected, cfg_with_default):
        assert resolve_tenant(info, cfg_with_default) == expected

    async def test_fail_closed_when_no_tenant(self, oauth_req, cfg_without_default, audit_spy):
        resp = await resolve_principal(oauth_req, cfg_without_default, audit_hook=audit_spy)
        assert isinstance(resp, web.Response)
        assert resp.status == 401
        assert audit_spy.last["decision"] == "principal_unresolved"

    async def test_fail_closed_when_no_mcp_user(self, cfg_with_default, audit_spy):
        resp = await resolve_principal({}, cfg_with_default, audit_hook=audit_spy)
        assert resp.status == 401
        assert audit_spy.last["decision"] == "principal_unresolved"

    def test_client_id_never_becomes_tenant(self, cfg_without_default):
        assert resolve_tenant({"client_id": "claude-uid"}, cfg_without_default) is None

    async def test_pctx_var_published_and_reset(self, oauth_req, cfg_with_default):
        pctx = await resolve_principal(oauth_req, cfg_with_default)
        assert _pctx_var.get() is None
        seen = {}
        async with published_principal(pctx):
            seen["v"] = _pctx_var.get()
        assert seen["v"] is pctx
        assert _pctx_var.get() is None

    async def test_pctx_var_reset_even_on_exception(self, oauth_req, cfg_with_default):
        pctx = await resolve_principal(oauth_req, cfg_with_default)
        with pytest.raises(RuntimeError):
            async with published_principal(pctx):
                raise RuntimeError("boom")
        assert _pctx_var.get() is None

    async def test_runtime_key_is_tenant_and_principal(self, oauth_req, cfg_with_default):
        pctx = await resolve_principal(oauth_req, cfg_with_default)
        assert runtime_key(pctx) == ("mount-default", "user-oauth-1")

    async def test_grant_is_not_a_role(self, navigator, cfg_with_default) -> None:
        """OAuth scopes never become user roles, and no token reaches the context."""
        server = _server()
        request = _bearer_request(navigator.app)
        assert await server._authenticate_bearer(request) is None
        assert "synthetic-token" not in repr(request["mcp_user"])

        pctx = await resolve_principal(request, cfg_with_default)
        assert pctx.channel == "mcp"
        assert (pctx.user_id, pctx.tenant_id) == ("alice", "org-a")
        assert pctx.roles == frozenset({"member"})
        assert pctx.extra["scopes"] == frozenset({"read", "admin"})
        assert pctx.extra["client_id"] == "client-a"
        assert "synthetic-token" not in repr(pctx)

    async def test_api_key_scopes_are_not_roles(self, apikey_req, cfg_with_default) -> None:
        pctx = await resolve_principal(apikey_req, cfg_with_default)
        assert pctx.roles == frozenset()
        assert pctx.extra["scopes"] == frozenset({"read"})

    async def test_fixed_tenant_requires_membership(self, navigator) -> None:
        navigator.resolver.scope = RequestScope("alice", None, frozenset(), tenants=frozenset({"org-a", "org-b"}))
        request = _bearer_request(navigator.app)
        assert await _server(tenant="org-b")._authenticate_bearer(request) is None
        assert request["mcp_user"]["tenant_id"] == "org-b"

        server = _server(tenant="org-c")
        response = await server._authenticate_bearer(request)
        assert response.status == 403
        assert "mcp_user" not in request
        assert server._mount._audit_sink.last["decision"] == "principal_unresolved"

    @pytest.mark.parametrize("case", ["no_middleware", "audience", "machine", "cookie", "subject"])
    async def test_bearer_rejections_are_audited_with_prm(self, navigator, case) -> None:
        server = _server()
        request = _bearer_request(navigator.app)
        request["mcp_user"] = {"user_id": "stale"}
        if case == "no_middleware":
            del request["authenticated"]
        elif case == "audience":
            request["userdata"]["aud"] = ["user", "https://agents.example/mcp"]
        elif case == "machine":
            del request["userdata"]["user_id"]
        elif case == "cookie":
            request = _Request(navigator.app, authenticated=True, auth_mechanism="cookie")
            request.headers = {}
        else:
            navigator.resolver.scope = RequestScope("bob", "org-a", frozenset())
        server.external_oauth = _Introspection(AssertionError("BEARER must never introspect"))

        response = await server._authenticate_request(request)

        assert response.status == 401
        assert "resource_metadata=" in response.headers["WWW-Authenticate"]
        assert "mcp_user" not in request
        assert server._mount._audit_sink.last["decision"] == "principal_unresolved"

    async def test_external_publishes_an_active_user_without_roles(self, cfg_with_default) -> None:
        server = _server(AuthMethod.OAUTH2_EXTERNAL)
        server.external_oauth = _Introspection(
            {"active": True, "sub": "carol", "client_id": "client-a", "aud": _RESOURCE, "scope": "admin"}
        )
        request = _Request({})
        assert await server._authenticate_oauth_external(request) is None
        pctx = await resolve_principal(request, cfg_with_default)
        assert pctx.user_id == "carol"
        assert pctx.roles == frozenset()
        assert pctx.extra["scopes"] == frozenset({"admin"})

    @pytest.mark.parametrize(
        "result",
        [
            None,
            RuntimeError("provider down"),
            {"active": False, "sub": "carol", "aud": _RESOURCE},
            {"active": True, "sub": "carol", "aud": "https://other.example/mcp"},
            {"active": True, "sub": "carol"},
            {"active": True, "client_id": "client-a", "aud": _RESOURCE},
            {"active": True, "sub": "client-a", "client_id": "client-a", "aud": _RESOURCE},
        ],
    )
    async def test_external_rejections_publish_nothing(self, result) -> None:
        server = _server(AuthMethod.OAUTH2_EXTERNAL)
        server.external_oauth = _Introspection(result)
        request = _Request({})
        request["mcp_user"] = {"user_id": "stale"}

        response = await server._authenticate_oauth_external(request)

        assert response.status == 401
        assert "resource_metadata=" in response.headers["WWW-Authenticate"]
        assert "mcp_user" not in request
        assert server._mount._audit_sink.last["decision"] == "principal_unresolved"
