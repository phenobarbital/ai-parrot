"""Navigator authorization through the deployment-installed tenant resolver."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
from navigator_session.data import SessionData

from parrot.handlers.chat import ChatHandler
from parrot.handlers.navigator_access import navigator_request_identity
from parrot.handlers.scope import (
    LEGACY_SCOPE_RESOLVER_APP_KEY,
    NAVIGATOR_ACTIVE_PROGRAM_SELECTOR,
    SCOPE_RESOLVER_APP_KEY,
    NavigatorTenantResolver,
    SessionScopeResolver,
    get_scope_resolver,
    has_installed_resolver,
    install_navigator_tenant_resolver,
)


def _request(app: web.Application, user_id: str | None, programs: list[str]) -> web.Request:
    """Supply the cookie identity and session that Navigator middleware would publish."""
    payload = AsyncMock()
    payload.readany.side_effect = [b'{"tenant":"A","program":"A"}', b""]
    request = make_mocked_request(
        "POST",
        "/api/v1/chat/bot?tenant=A&client_id=A",
        app=app,
        headers={"X-Tenant": "A", "Content-Type": "application/json"},
        payload=payload,
    )
    request["authenticated"] = True
    request[AUTH_MECHANISM_KEY] = "cookie"
    info = {"user_id": user_id, "programs": programs, "roles": ["member"], "groups": ["staff"]}
    request[SESSION_OBJECT] = SessionData(data={AUTH_SESSION_OBJECT: info})
    return request


async def test_chat_authorizes_only_the_server_selected_tenant() -> None:
    """Real chat authorization uses the active program regardless of tenant hints."""
    app = web.Application()
    evaluator = Mock()
    evaluator.check_access.return_value = SimpleNamespace(allowed=True)
    app["abac"] = SimpleNamespace(evaluator=evaluator)
    selector = AsyncMock(side_effect=["B", None])
    app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = selector
    install_navigator_tenant_resolver(app)
    resolver = get_scope_resolver(app)
    install_navigator_tenant_resolver(app)
    assert isinstance(resolver, NavigatorTenantResolver)
    assert get_scope_resolver(app) is resolver
    assert has_installed_resolver(app)

    alice = _request(app, "alice", ["A", "B"])
    handler = ChatHandler(alice)
    assert await handler._check_pbac_chatbot_access("bot") is None
    context = handler._chat_permission_context
    assert (context.user_id, context.tenant_id) == ("alice", "B")
    assert context.roles == frozenset({"member"})
    assert context.session.metadata["programs"] == ["A", "B"]
    assert context.session.metadata["groups"] == ["staff"]
    assert (await alice.json())["tenant"] == "A"
    selector.assert_awaited_once_with("alice", alice[SESSION_OBJECT].session_id)

    bob = _request(app, "bob", ["A", "B"])
    denied = await ChatHandler(bob)._check_pbac_chatbot_access("bot")
    assert denied is not None and denied.status == 403
    selector.assert_awaited_with("bob", bob[SESSION_OBJECT].session_id)
    evaluator.check_access.assert_called_once()
    assert context.tenant_id == "B"


@pytest.mark.parametrize(
    ("user_id", "programs", "selection", "status"),
    [
        (None, ["A"], None, 401),
        ("alice", [], None, 403),
        ("alice", ["A", "B"], None, 403),
        ("alice", ["A"], "B", 403),
        ("alice", ["A", "B"], "C", 403),
        ("alice", ["A"], RuntimeError("unavailable"), 503),
    ],
)
async def test_chat_denials(
    user_id: str | None, programs: list[str], selection: str | None | Exception, status: int
) -> None:
    """A missing subject, denial or service outage must stop chat before dispatch."""
    app = web.Application()
    selector = AsyncMock(side_effect=[selection])
    app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = selector
    install_navigator_tenant_resolver(app)
    handler = ChatHandler(_request(app, user_id, programs))
    denied = await handler._check_pbac_chatbot_access("bot")
    assert denied is not None and denied.status == status
    assert not hasattr(handler, "_chat_permission_context")
    if user_id is None or not programs:
        selector.assert_not_awaited()


async def test_bearer_subject_and_tenant_must_match() -> None:
    """Token claims constrain the selected program and cannot select another one."""
    app = web.Application()
    app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = AsyncMock(return_value="B")
    install_navigator_tenant_resolver(app)
    request = _request(app, "alice", ["A", "B"])
    resource = "https://agents.example/resource"
    request[AUTH_MECHANISM_KEY] = "bearer"
    request[AUTH_BEARER_CONTEXT_KEY] = {"user_id": "alice", "client_id": "A", "scopes": ("agent:run",)}
    request["userdata"] = {
        "user_id": "alice",
        "client_id": "A",
        "jti": "example",
        "aud": ["user", resource],
        "scopes": ["agent:run"],
        "tenant_id": "A",
    }
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource=resource, channel="http")
    request["userdata"]["tenant_id"] = "B"
    context = await navigator_request_identity(request, resource=resource, channel="http")
    assert context.tenant_id == "B"
    assert context.extra["credential_type"] == "oauth"
    request["userdata"]["user_id"] = "bob"
    request[AUTH_BEARER_CONTEXT_KEY]["user_id"] = "bob"
    with pytest.raises(web.HTTPUnauthorized):
        await navigator_request_identity(request, resource=resource, channel="http")


@pytest.mark.parametrize("current,legacy", [(True, False), (False, True), (True, True)])
def test_installed_resolver_precedence(current: bool, legacy: bool) -> None:
    """An explicit host resolver under either key always wins over the adapter."""
    app = web.Application()
    primary, old = SessionScopeResolver(), SessionScopeResolver()
    if current:
        app[SCOPE_RESOLVER_APP_KEY] = primary
    if legacy:
        app[LEGACY_SCOPE_RESOLVER_APP_KEY] = old
    app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = AsyncMock()
    install_navigator_tenant_resolver(app)
    assert get_scope_resolver(app) is (primary if current else old)
    assert (SCOPE_RESOLVER_APP_KEY in app) is current


async def test_unconfigured_host_keeps_the_implicit_default() -> None:
    """No opt-in means no change to default resolution or host-mode detection."""
    app = web.Application()
    default = get_scope_resolver(app)
    install_navigator_tenant_resolver(app)
    assert isinstance(default, SessionScopeResolver)
    assert get_scope_resolver(app) is default
    assert not has_installed_resolver(app)
    with pytest.raises(web.HTTPForbidden):
        await navigator_request_identity(_request(app, "alice", ["A", "B"]), resource=None, channel="http")
