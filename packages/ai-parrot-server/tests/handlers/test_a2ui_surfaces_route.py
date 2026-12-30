"""``A2UIHandler`` surfaces mirror route tests (FEAT-492, TASK-2703).

Real aiohttp ``TestClient`` end-to-end.  ``A2UIHandler`` is decorated with
``@is_authenticated()``/``@user_session()`` — the test middleware stubs both.
The ``PgUISurfaceStore`` is stubbed via ``app["ui_surfaces_store"]`` (the same
app-context slot ``UISurfacesHandler``/``A2UIHandler`` both lazily populate),
so no live Postgres is required.
"""

from __future__ import annotations

from typing import Any

import builtins
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from navigator_session.data import SessionData
from parrot.handlers.a2ui import A2UIHandler
from parrot.handlers.agent import AgentTalk
from parrot.handlers.models.ui_surfaces import (
    SurfaceVisibility,
    UISurfaceKind,
    UISurfaceRecord,
    UISurfaceShare,
)
from parrot.handlers.ui_surfaces import SurfaceNegotiationService, UISurfacesHandler
from parrot.handlers.ui_surfaces_scope import SurfaceScope
from parrot.memory.file import FileConversationMemory
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.models import CreateSurface
from parrot.outputs.a2ui_renderers.interactive_html import InteractiveHTMLRenderer
from parrot.tools import tool
from parrot.tools.manager import ToolManager
from parrot.auth.permission import build_principal_context


@pytest.fixture(autouse=True)
def navigator_grants(monkeypatch):
    """These tests cover A2UI transport: grant every action unless a test lists it in the returned set."""
    denied: set[str] = set()

    async def _authorize(request, *, action, resource_name):
        if action in denied:
            raise web.HTTPForbidden(reason="Access denied")
        return build_principal_context(principal="u-1", channel="a2ui")

    monkeypatch.setattr("parrot.handlers.a2ui.authorize_protected_action", _authorize)
    monkeypatch.setattr("parrot.handlers.navigator_access.authorize_protected_action", _authorize)
    monkeypatch.setattr("parrot.handlers.agent.authorize_protected_action", _authorize)
    return denied


@tool
def get_weather(location: str) -> str:
    """Get the weather for a location."""
    return f"Weather in {location}: Sunny"


def _make_agent(tmp_path):
    tm = ToolManager()
    tm.register_tool(get_weather)
    agent = MagicMock()
    agent.name = "demo"
    agent.tool_manager = tm
    agent.conversation_memory = FileConversationMemory(base_path=str(tmp_path))
    reply = MagicMock()
    reply.a2ui_envelope = None
    agent.ask = AsyncMock(return_value=reply)
    return agent


def _bot_manager(agent):
    manager = MagicMock()
    manager.get_user_bot = AsyncMock(return_value=None)
    manager.get_bot = AsyncMock(return_value=agent)
    return manager


def _sample_envelope(surface_id="s-1") -> dict:
    return CreateSurface(surfaceId=surface_id, components=[], dataModel={"filters": {"window": "all"}}).model_dump(
        by_alias=True, mode="json"
    )


def _make_record(**overrides) -> UISurfaceRecord:
    now = datetime.now(UTC)
    defaults = {
        "surface_id": "surface-1",
        "kind": UISurfaceKind.dashboard,
        "title": "Q3 Revenue",
        "envelope": _sample_envelope(),
        "catalog_id": None,
        "agent_id": "demo",
        "user_id": "u-1",
        "session_id": "sess-1",
        "recipe_name": None,
        "recipe_owner": None,
        "recipe_params": {},
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return UISurfaceRecord(**defaults)


@pytest.fixture
def fake_store():
    store = MagicMock()
    store.get = AsyncMock(return_value=None)
    store.resolve_share = AsyncMock(return_value=None)
    store.claim_share = AsyncMock(return_value=None)
    return store


@web.middleware
async def _stub_auth_middleware(request, handler):
    """Mark every test request as pre-authenticated and attach a minimal
    session so ``@is_authenticated()``/``@user_session()`` pass through."""
    request["authenticated"] = True
    request["NAV_SESSION"] = SessionData(data={"user_id": "u-1"})
    return await handler(request)


@pytest.fixture
async def client(aiohttp_client, tmp_path, fake_store):
    agent = _make_agent(tmp_path)
    app = web.Application(middlewares=[_stub_auth_middleware])
    app["bot_manager"] = _bot_manager(agent)
    app["_test_agent"] = agent
    app["ui_surfaces_store"] = fake_store
    # Pre-wire the negotiation service too — avoids aiohttp's "changing state
    # of started application" deprecation warning from the lazy-cache
    # fallback firing after aiohttp_client() has already started the app
    # (a real setup_app() would wire both at startup, same as recipe_runner).
    app["ui_surfaces_negotiation"] = SurfaceNegotiationService()
    router = app.router
    router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
    # Mirrors manager.py's literal-before-pattern ordering (TASK-2703).
    router.add_view("/api/v1/agents/{agent_id}/a2ui/capabilities", A2UIHandler)
    router.add_view("/api/v1/agents/{agent_id}/a2ui/surfaces/{surface_id}", A2UIHandler)
    router.add_view("/api/v1/agents/{agent_id}/a2ui", A2UIHandler)
    router.add_view("/api/v1/ui/surfaces/{surface_id}", UISurfacesHandler)
    return await aiohttp_client(app)


def _auth_params(user_id="u-1", session_id="sess-1"):
    return {"user_id": user_id, "session_id": session_id}


class _StubResolver:
    """Installs a fixed :class:`SurfaceScope` on ``app["ui_surfaces_scope_resolver"]``
    (FEAT-535, spec §3 Module 2/3 test fixture — mirrors the REST lane's own
    ``test_ui_surfaces_handler.py::_StubResolver``)."""

    def __init__(self, scope: SurfaceScope):
        self._scope = scope

    async def resolve(self, request):
        return self._scope


class TestMirrorRouteNegotiation:
    async def test_mirror_route_json_and_html_negotiation(self, client, fake_store):
        fake_store.get.return_value = _make_record()

        r_json = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=_auth_params())
        assert r_json.status == 200
        assert r_json.content_type == "application/json"
        body = await r_json.json()
        assert body["metadata"]["surface_id"] == "surface-1"

        params_html = {**_auth_params(), "format": "html"}
        r_html = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=params_html)
        assert r_html.status == 200
        assert r_html.content_type == "text/html"

    async def test_mirror_route_delegates_to_shared_service(self, client, fake_store, monkeypatch):
        fake_store.get.return_value = _make_record()
        calls = []
        original_negotiate = SurfaceNegotiationService.negotiate

        def _spy_negotiate(self, request):
            calls.append("negotiate")
            return original_negotiate(self, request)

        original_respond = SurfaceNegotiationService.respond

        async def _spy_respond(self, record, accept):
            calls.append("respond")
            return await original_respond(self, record, accept)

        monkeypatch.setattr(SurfaceNegotiationService, "negotiate", _spy_negotiate)
        monkeypatch.setattr(SurfaceNegotiationService, "respond", _spy_respond)

        r = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=_auth_params())

        assert r.status == 200
        assert calls == ["negotiate", "respond"]

    async def test_mirror_route_share_token_access(self, client, fake_store):
        fake_store.get.return_value = _make_record(user_id="owner-a")
        fake_store.resolve_share.return_value = UISurfaceShare(
            token="tok-1", surface_id="surface-1", created_at=datetime.now(UTC)
        )

        params = {**_auth_params(user_id="viewer-1"), "share": "tok-1"}
        r = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=params)

        assert r.status == 200
        # The query string cannot override the authenticated account.
        fake_store.claim_share.assert_awaited_once_with("tok-1", "u-1")

    async def test_mirror_route_foreign_no_token_404(self, client, fake_store):
        fake_store.get.return_value = _make_record(user_id="owner-a")

        r = await client.get(
            "/api/v1/agents/demo/a2ui/surfaces/surface-1",
            params=_auth_params(user_id="someone-else"),
        )

        assert r.status == 404

    async def test_mirror_route_bad_token_410(self, client, fake_store):
        fake_store.get.return_value = _make_record(user_id="owner-a")
        fake_store.resolve_share.return_value = None

        params = {**_auth_params(user_id="viewer-1"), "share": "bad-token"}
        r = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=params)

        assert r.status == 410

    async def test_mirror_route_tenant_visible_viewer_200(self, client, fake_store):
        """FEAT-535: the mirror route resolves a ``SurfaceScope`` via the SAME
        ``get_scope_resolver(app)`` seam as the REST lane, so a tenant-visible
        surface owned by someone else is readable here too."""
        rec = _make_record(user_id="owner-a", tenant="epson", visibility=SurfaceVisibility.tenant)
        fake_store.get.return_value = rec
        client.app["ui_surfaces_scope_resolver"] = _StubResolver(
            SurfaceScope(user_id="u-1", tenant="epson", groups=frozenset(), is_superuser=False)
        )

        r = await client.get(f"/api/v1/agents/demo/a2ui/surfaces/{rec.surface_id}", params=_auth_params(user_id="u-1"))

        assert r.status == 200

    async def test_mirror_route_foreign_tenant_404(self, client, fake_store):
        """A caller whose scope tenant differs from the record's never
        matches the tenant/group rule — same ``404``, no existence oracle."""
        rec = _make_record(user_id="owner-a", tenant="epson", visibility=SurfaceVisibility.tenant)
        fake_store.get.return_value = rec
        client.app["ui_surfaces_scope_resolver"] = _StubResolver(
            SurfaceScope(user_id="u-1", tenant="other-tenant", groups=frozenset(), is_superuser=False)
        )

        r = await client.get(f"/api/v1/agents/demo/a2ui/surfaces/{rec.surface_id}", params=_auth_params(user_id="u-1"))

        assert r.status == 404


class TestCapabilitiesAndSSEUnchanged:
    async def test_capabilities_unchanged(self, client):
        r = await client.get("/api/v1/agents/demo/a2ui/capabilities", params=_auth_params())
        assert r.status == 200
        body = await r.json()
        assert "catalogs" in body or isinstance(body, dict)

    async def test_post_dispatch_unchanged(self, client):
        payload = {
            "version": "v1.0",
            "callAgentFunction": {
                "surfaceId": "s-1",
                "functionCallId": "fc-1",
                "callFunction": {
                    "call": "get_weather",
                    "args": {"location": "Caracas"},
                    "catalogId": DEFAULT_CATALOG_ID,
                },
            },
        }
        r = await client.post("/api/v1/agents/demo/a2ui", json=payload, params=_auth_params())
        assert r.status == 200
        body = await r.json()
        assert body["agentFunctionResponse"]["functionCallId"] == "fc-1"


class TestRouteOrdering:
    async def test_routes_registered_and_ordering(self, client, fake_store):
        """Literal 'capabilities'/'surfaces' segments resolve before the bare
        '{agent_id}/a2ui' pattern — each URL shape reaches its OWN branch."""
        r_caps = await client.get("/api/v1/agents/demo/a2ui/capabilities", params=_auth_params())
        assert r_caps.status == 200
        caps_body = await r_caps.json()
        assert "supportedCatalogIds" in caps_body["v1.0"]

        fake_store.get.return_value = _make_record()
        r_surface = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=_auth_params())
        assert r_surface.status == 200
        surface_body = await r_surface.json()
        assert "metadata" in surface_body  # negotiated surface response, NOT capabilities/SSE

        # Bare pattern still resolves to the SSE branch (StreamResponse — a
        # GET without a body reader will hang on a live stream, so just
        # confirm it's routed to A2UIHandler and starts an SSE response by
        # checking headers via a short-lived connection).
        async with client.session.get(client.make_url("/api/v1/agents/demo/a2ui"), params=_auth_params()) as resp:
            assert resp.headers.get("Content-Type", "").startswith("text/event-stream")


# ---------------------------------------------------------------------------
# FEAT-499 TASK-2755: _respond_html returns a structured 422 instead of
# leaking a traceback on a render failure.
# ---------------------------------------------------------------------------


@pytest.fixture
def negotiation():
    return SurfaceNegotiationService()


class TestRespondHtmlFailure:
    async def test_render_failure_returns_422_json(self, negotiation, monkeypatch):
        record = _make_record()

        async def _boom(self, envelope, *, bake=True):
            raise RuntimeError("boom")

        monkeypatch.setattr(InteractiveHTMLRenderer, "render", _boom)

        resp = await negotiation.respond(record, "text/html")

        assert resp.status == 422
        body = json.loads(resp.body)
        assert body["status"] == "error"
        assert "traceback" not in json.dumps(body).lower()
        assert "boom" in body["message"]

    async def test_render_success_unchanged(self, negotiation):
        record = _make_record()

        resp = await negotiation.respond(record, "text/html")

        assert resp.status == 200
        assert resp.content_type == "text/html"

    async def test_missing_visualizations_still_501(self, negotiation, monkeypatch):
        """The pre-existing ImportError branch must not be swallowed by the new guard."""
        record = _make_record()
        real_import = builtins.__import__

        def _raise_for_interactive_html(name, *args, **kwargs):
            if name == "parrot.outputs.a2ui_renderers.interactive_html":
                raise ImportError("simulated missing ai-parrot-visualizations")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _raise_for_interactive_html)

        resp = await negotiation.respond(record, "text/html")

        assert resp.status == 501
        body = json.loads(resp.body)
        assert "ai-parrot-visualizations" in body["message"]

    async def test_malformed_stored_envelope(self, negotiation):
        """A row whose envelope no longer validates is also a 422, not a 500."""
        record = _make_record(envelope={"not": "a valid envelope"})

        resp = await negotiation.respond(record, "text/html")

        assert resp.status == 422
        body = json.loads(resp.body)
        assert body["status"] == "error"


class TestBothRoutesAgree:
    async def test_rest_and_mirror_return_identical_error(self, client, fake_store, monkeypatch):
        """FEAT-492 G6: the mirror is not protocol-strict; both share ONE
        ``SurfaceNegotiationService`` instance, so a call through the
        mirror's real HTTP route and a direct call to that shared service
        for the same record (what ``UISurfacesHandler``'s REST lane itself
        does — see ``ui_surfaces.py::UISurfacesHandler.get``) MUST agree.
        (The REST route itself requires a real ``navigator_auth`` backend
        this file's lightweight ``client`` fixture does not stand up — see
        ``test_ui_surfaces_e2e.py::TestRenderFailureBothRoutes`` for the
        same parity proved end-to-end via BOTH real dispatch paths.)
        """
        record = _make_record()
        fake_store.get.return_value = record

        async def _boom(self, envelope, *, bake=True):
            raise RuntimeError("boom")

        monkeypatch.setattr(InteractiveHTMLRenderer, "render", _boom)

        params_html = {**_auth_params(), "format": "html"}
        r_mirror = await client.get("/api/v1/agents/demo/a2ui/surfaces/surface-1", params=params_html)
        assert r_mirror.status == 422
        body_mirror = await r_mirror.json()

        resp_rest_equivalent = await SurfaceNegotiationService().respond(record, "text/html")
        assert resp_rest_equivalent.status == 422
        body_rest_equivalent = json.loads(resp_rest_equivalent.body)

        assert body_mirror == body_rest_equivalent


@pytest.mark.parametrize("suffix", ["capabilities", "surfaces/surface-1"])
async def test_protected_get_denied_before_lookup(
    client: Any, fake_store: Any, navigator_grants: set[str], suffix: str
) -> None:
    """GET endpoints require a chat grant before serving capabilities or stored data."""
    navigator_grants.add("agent:chat")
    response = await client.get(f"/api/v1/agents/demo/a2ui/{suffix}", params=_auth_params())
    assert response.status == 403
    fake_store.get.assert_not_awaited()


async def test_mirror_checks_stored_agent_before_share_claim(
    client: Any, fake_store: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An allowed route cannot expose a different agent's shared surface."""
    fake_store.get.return_value = _make_record(agent_id="restricted", user_id="other-owner")
    fake_store.resolve_share.return_value = UISurfaceShare(
        token="tok", surface_id="surface-1", created_at=datetime.now(UTC)
    )
    authorize = AsyncMock(side_effect=web.HTTPForbidden())
    monkeypatch.setattr("parrot.handlers.a2ui.authorize_protected_action", authorize)
    response = await client.get(
        "/api/v1/agents/demo/a2ui/surfaces/surface-1", params={**_auth_params(), "share": "tok"}
    )
    assert response.status == 403
    assert authorize.await_args.kwargs == {"action": "agent:chat", "resource_name": "restricted"}
    fake_store.claim_share.assert_not_awaited()
