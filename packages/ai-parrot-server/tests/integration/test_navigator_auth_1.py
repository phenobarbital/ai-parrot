"""Navigator identity, scope, and membership contracts with synthetic credentials."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiohttp import web

import parrot.handlers.navigator_access as access
from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers.navigator_access import navigator_request_identity
from parrot.handlers.scope import RequestScope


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
