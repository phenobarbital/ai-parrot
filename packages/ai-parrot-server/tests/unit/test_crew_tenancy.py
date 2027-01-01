"""Unit tests for the session-derived tenant resolver (FEAT-446 TASK-2322)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from parrot import conf
from parrot.handlers.crew._tenancy import resolve_session_tenant
from parrot.handlers.crew.execution_handler import CrewExecutionHandler
from parrot.handlers.crew.execution_history_handler import CrewExecutionHistoryHandler
from parrot.handlers.crew.handler import CrewHandler
from parrot.handlers.scope import RequestScope


def _make_request(userinfo=None):
    req = make_mocked_request("GET", "/api/v1/crew", app=web.Application())
    req.session = {AUTH_SESSION_OBJECT: userinfo} if userinfo is not None else {}
    return req


@pytest.fixture(autouse=True)
def _reset_saas_mode(monkeypatch):
    # Default to legacy mode unless a test explicitly opts into SaaS mode.
    monkeypatch.setattr(conf, "PARROT_SAAS_MODE", False)
    yield


class TestResolveSessionTenant:
    async def test_claim_priority(self):
        request = _make_request(
            {"tenant_id": "acme", "programs": ["other-program"]}
        )

        tenant = await resolve_session_tenant(request)

        assert tenant == "acme"

    async def test_programs_fallback(self):
        request = _make_request({"programs": ["acme", "beta"]})

        tenant = await resolve_session_tenant(request)

        assert tenant == "acme"

    async def test_saas_mode_403(self, monkeypatch):
        monkeypatch.setattr(conf, "PARROT_SAAS_MODE", True)
        request = _make_request({})

        with pytest.raises(web.HTTPForbidden):
            await resolve_session_tenant(request)

    async def test_legacy_global(self):
        request = _make_request({})

        tenant = await resolve_session_tenant(request)

        assert tenant == "global"

    async def test_declared_mismatch_400(self):
        request = _make_request({"tenant_id": "acme"})

        with pytest.raises(web.HTTPBadRequest):
            await resolve_session_tenant(request, declared="other-tenant")

    async def test_declared_match_ok(self):
        request = _make_request({"tenant_id": "acme"})

        tenant = await resolve_session_tenant(request, declared="acme")

        assert tenant == "acme"

    async def test_declared_none_skips_check(self):
        request = _make_request({"tenant_id": "acme"})

        tenant = await resolve_session_tenant(request, declared=None)

        assert tenant == "acme"

    async def test_saas_mode_declared_mismatch_still_400(self, monkeypatch):
        """Declared-mismatch check applies regardless of SaaS mode."""
        monkeypatch.setattr(conf, "PARROT_SAAS_MODE", True)
        request = _make_request({"tenant_id": "acme"})

        with pytest.raises(web.HTTPBadRequest):
            await resolve_session_tenant(request, declared="other-tenant")

    async def test_no_session_falls_back_to_legacy_global(self, monkeypatch):
        request = make_mocked_request("GET", "/api/v1/crew", app=web.Application())

        async def _fake_get_session(req):
            return None

        monkeypatch.setattr(
            "navigator_session.get_session", _fake_get_session
        )

        tenant = await resolve_session_tenant(request)

        assert tenant == "global"


class TestInstalledResolver:
    @staticmethod
    def _request(result):
        """A session with programs, on a host whose resolver returns or raises ``result``."""

        class _Resolver:
            async def resolve(self, request):
                if isinstance(result, Exception):
                    raise result
                return RequestScope("alice", result, frozenset())

        app = web.Application()
        app["scope_resolver"] = _Resolver()
        request = make_mocked_request("GET", "/api/v1/crew", app=app)
        request.session = {AUTH_SESSION_OBJECT: {"tenant_id": "claim", "programs": ["first", "active"]}}
        return request

    async def test_resolver_tenant_wins(self):
        assert await resolve_session_tenant(self._request("active")) == "active"

    async def test_no_tenant_is_403_even_in_legacy_mode(self):
        with pytest.raises(web.HTTPForbidden):
            await resolve_session_tenant(self._request(None))

    async def test_declared_mismatch_400(self):
        with pytest.raises(web.HTTPBadRequest):
            await resolve_session_tenant(self._request("active"), declared="first")

    async def test_resolver_denial_passes_through(self):
        with pytest.raises(web.HTTPForbidden):
            await resolve_session_tenant(self._request(web.HTTPForbidden()))

    async def test_resolver_failure_is_503(self):
        with pytest.raises(web.HTTPServiceUnavailable):
            await resolve_session_tenant(self._request(RuntimeError("down")))

    @staticmethod
    async def _get(
        handler_type: type[CrewHandler] | type[CrewExecutionHistoryHandler], view: MagicMock
    ) -> web.StreamResponse:
        """Call the GET implementation with the session already set on the request."""
        method = handler_type.get
        while hasattr(method, "__wrapped__"):
            method = method.__wrapped__
        return await method(view)

    async def test_handlers_use_active_tenant(self) -> None:
        """The selected partition reaches each handler's downstream operation."""
        view = MagicMock()
        view.request = self._request("active")
        view.match_parameters.return_value = {}
        view.get_arguments.return_value = {"name": "crew"}
        view.bot_manager.get_crew = AsyncMock(return_value=(None, None))
        view.error.side_effect = lambda response, status: web.json_response(response, status=status)

        lookup_response = await self._get(CrewHandler, view)
        assert lookup_response.status == 404
        view.bot_manager.get_crew.assert_awaited_once_with("crew", tenant="active")
        view.bot_manager.get_crew.reset_mock()

        execution_response = await CrewExecutionHandler.execute_crew(view, {"crew_id": "crew", "query": "Hi"})
        assert execution_response.status == 404
        view.bot_manager.get_crew.assert_awaited_once_with("crew", as_new=True, tenant="active")
        view.job_manager.create_job.assert_not_called()

        history_query = {"crew_name": "crew"}
        view.get_arguments.return_value = history_query
        view._get_tenant_user = CrewExecutionHistoryHandler._get_tenant_user.__get__(view)
        view._get_authenticated_user_id = AsyncMock(return_value="alice")
        view._list = AsyncMock(return_value=web.json_response({"items": []}))

        history_response = await self._get(CrewExecutionHistoryHandler, view)
        assert history_response.status == 200
        view._list.assert_awaited_once_with("active", "alice", history_query)

    @pytest.mark.parametrize(
        ("selected", "declared", "error"),
        [(None, None, web.HTTPForbidden), ("active", "first", web.HTTPBadRequest)],
        ids=["no-selection", "conflicting-declaration"],
    )
    async def test_handlers_reject_invalid_tenant(
        self, selected: str | None, declared: str | None, error: type[web.HTTPError]
    ) -> None:
        """A missing selection or conflicting declaration stops dispatch."""
        view = MagicMock()
        view.request = self._request(selected)
        view.match_parameters.return_value = {}
        declaration = {"tenant": declared} if declared is not None else {}
        view.get_arguments.return_value = {"name": "crew", **declaration}
        view.bot_manager.get_crew = AsyncMock()

        with pytest.raises(error):
            await self._get(CrewHandler, view)
        view.bot_manager.get_crew.assert_not_called()

        with pytest.raises(error):
            await CrewExecutionHandler.execute_crew(view, {"crew_id": "crew", "query": "Hi", **declaration})
        view.bot_manager.get_crew.assert_not_called()
        view.job_manager.create_job.assert_not_called()

        view.get_arguments.return_value = {"crew_name": "crew", **declaration}
        view._get_tenant_user = CrewExecutionHistoryHandler._get_tenant_user.__get__(view)
        view._get_authenticated_user_id = AsyncMock(return_value="alice")
        view._list = AsyncMock()

        with pytest.raises(error):
            await self._get(CrewExecutionHistoryHandler, view)
        view._list.assert_not_called()
