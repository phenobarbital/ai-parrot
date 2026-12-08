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
