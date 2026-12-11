"""The authenticated HTTP user reaches the data-catalog gates, for that request only."""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import bind_caller, current_caller
from parrot.handlers.caller_context import with_request_caller
from parrot.handlers.scope import RequestScope


class _Resolver:
    async def resolve(self, request: web.Request) -> RequestScope:
        user = request.headers.get("X-User")
        tenants = frozenset({"epson"}) if user else frozenset()
        return RequestScope(user_id=user, tenant="epson" if user else None, groups=frozenset(), tenants=tenants)


class _View(web.View):
    @with_request_caller
    async def post(self) -> web.Response:
        # What a toolkit hook does when the agent passes no context, then when it passes a thin one.
        bind_caller(None)
        without_context = current_caller()
        thin = PermissionContext(session=UserSession(user_id="ada", tenant_id="ada", roles=frozenset()))
        bind_caller(thin)
        thin_context = current_caller()
        return web.json_response(
            {
                "user": without_context.user_id,
                "tenants": sorted(without_context.tenants),
                "thin_tenants": sorted(thin_context.tenants) if thin_context.user_id == "ada" else None,
            }
        )


@pytest.mark.asyncio
async def test_request_identity_reaches_gates_and_does_not_outlive_the_request() -> None:
    app = web.Application()
    app["scope_resolver"] = _Resolver()
    app.router.add_view("/run", _View)

    async with TestClient(TestServer(app)) as client:
        signed_in = await (await client.post("/run", headers={"X-User": "ada"})).json()
        anonymous = await (await client.post("/run")).json()

    assert signed_in == {"user": "ada", "tenants": ["epson"], "thin_tenants": ["epson"]}
    assert anonymous["user"] is None
    assert anonymous["tenants"] == []
    assert current_caller().user_id is None


@pytest.mark.asyncio
async def test_handler_methods_taking_the_request_are_bound_too(monkeypatch) -> None:
    """Streaming handlers receive the request as an argument instead of carrying it."""
    from types import SimpleNamespace

    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request

    from parrot.datacatalog.caller import current_caller
    from parrot.handlers import caller_context

    request = make_mocked_request("POST", "/bots/a/stream/sse", app=web.Application())
    scope = SimpleNamespace(
        user_id="alice", tenant="acme", tenants=frozenset({"acme"}), groups=frozenset(), is_superuser=False
    )

    class _Resolver:
        async def resolve(self, seen):
            assert seen is request
            return scope

    monkeypatch.setattr(caller_context, "get_scope_resolver", lambda app: _Resolver())

    class _Handler:
        @caller_context.with_request_caller
        async def stream(self, incoming):
            return current_caller().user_id

    assert await _Handler().stream(request) == "alice"


@pytest.mark.asyncio
async def test_permission_context_carries_the_session_login(monkeypatch) -> None:
    """Username and email come from the server session, and only when they are non-empty strings."""
    from aiohttp.test_utils import make_mocked_request
    from navigator_auth.conf import AUTH_SESSION_OBJECT

    from parrot.handlers import caller_context

    request = make_mocked_request("POST", "/agents/a/chat", app=web.Application())
    scope = RequestScope(user_id="35", tenant="acme", groups=frozenset({"staff"}))
    session = {AUTH_SESSION_OBJECT: {"username": "jdoe", "email": "jdoe@example.com", "roles": ["reader"]}}

    async def _get_session(seen):
        return session

    monkeypatch.setattr(caller_context, "get_session", _get_session)
    context = await caller_context.permission_context_for(request, scope)
    assert context.session.roles == frozenset({"reader"})
    assert context.session.metadata == {
        "groups": ["staff"],
        "programs": ["acme"],
        "username": "jdoe",
        "email": "jdoe@example.com",
    }

    session[AUTH_SESSION_OBJECT] = {"username": "", "email": 7}
    context = await caller_context.permission_context_for(request, scope)
    assert context.session.metadata == {"groups": ["staff"], "programs": ["acme"]}
