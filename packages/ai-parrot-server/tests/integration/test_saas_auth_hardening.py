"""Negative-path integration suite for SaaS Auth Hardening (FEAT-446 S0).

Implements the spec's §4 Integration Tests table verbatim (one test per
row): proves the previously-open crew/flow-authoring/streaming surface now
rejects anonymous callers, that client-supplied tenant values are ignored
in favor of the session, that SaaS mode never falls back to ``"global"``,
that the self-managed OpenAI-compat bearer scheme still rejects
unauthenticated callers (no code change expected — a probe only), and that
``/ws/user`` is gated correctly by ``PARROT_SAAS_MODE``.

Two testing strategies are used, matched to what each row needs:

- **Anonymous-rejection rows** (`test_crew_routes_reject_anonymous`,
  `test_stream_routes_reject_anonymous`, `test_v1_bearer_scheme_rejects`)
  build a real aiohttp app with the actual production
  ``navigator_auth.AuthHandler().setup(app)`` — the real session +
  auth + security middleware chain — and the real handler routes, then
  hit them with no credentials at all. This is the strongest possible
  proof: no part of the auth stack is faked. (This machine's dev
  environment has local Postgres/Redis available, which
  ``AuthHandler.setup()`` uses for its own bookkeeping; these are the
  project's own baseline dev-stack services, not third-party "live"
  services per the `live` pytest marker's meaning.)
- **Authenticated rows** (`test_body_tenant_ignored`,
  `test_no_global_default_in_saas_mode`) need a caller whose session
  carries a *controllable* tenant claim, which none of navigator-auth's
  bundled backends provide out of the box (``NoAuth`` mints a random
  anonymous identity with no ``tenant_id``/``programs``). These tests
  substitute the session SOURCE with a controlled fake (matching the
  exact `request.session` contract navigator-auth's own
  ``user_session()`` decorator populates and ``_tenancy.py`` reads) via
  ``request["authenticated"] = True`` (``is_authenticated()``'s own
  documented short-circuit — not a hack) plus monkeypatching
  ``navigator_auth.decorators.get_session``. The real production
  ``CrewHandler``/`resolve_session_tenant` code still runs unmodified;
  only the session's origin is substituted, exactly the way
  TASK-2322/TASK-2323/TASK-2324's own unit suites already prove
  ``resolve_session_tenant`` and the class-level decorators work in
  isolation — this suite proves they compose correctly end-to-end.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from aiohttp import WSMsgType, WSServerHandshakeError, web
from navigator_auth import AuthHandler
from navigator_auth.abac.context import bearer_context_from_claims
from navigator_auth.conf import AUTH_SESSION_OBJECT, exclude_list
from parrot import conf
from parrot.auth.permission import PermissionContext, UserSession
from parrot.core.ws_auth import TokenValidator
from parrot.handlers.crew.execution_handler import CrewExecutionHandler
from parrot.handlers.crew.execution_history_handler import CrewExecutionHistoryHandler
from parrot.handlers.crew.handler import CrewHandler
from parrot.handlers.flow_authoring import FlowAuthoringHandler
from parrot.handlers.openai_compat import register_openai_compat_routes
from parrot.handlers.scope import RequestScope
from parrot.handlers.stream import StreamHandler
from parrot.handlers.user import UserSocketManager
from parrot.tools.manager import ToolManager

# ---------------------------------------------------------------------------
# Shared fixtures / helpers
# ---------------------------------------------------------------------------


class _FakeSession(dict):
    """Minimal session stand-in matching the contract ``_tenancy.py`` and
    ``user_session()`` both read: dict-like ``.get()``, plus ``.decode()``
    for the navigator_session-style ``session.decode('user')`` access.
    """

    def decode(self, key):
        return self.get(f"__decoded_{key}__")


@pytest.fixture(autouse=True)
def _reset_saas_mode(monkeypatch):
    monkeypatch.setattr(conf, "PARROT_SAAS_MODE", False)
    yield


@pytest.fixture(autouse=True)
def _clean_exclude_list():
    """``exclude_list`` is shared, mutable, process-global state."""
    before = list(exclude_list)
    yield
    exclude_list[:] = before


def _full_auth_app() -> web.Application:
    """Build an app wired with the REAL production navigator-auth stack.

    No credentials of any kind are configured, so every non-excluded
    route is closed to anonymous callers.
    """
    app = web.Application()
    AuthHandler(app_name="auth").setup(app)
    return app


@pytest.fixture
def anon_app():
    """Real auth stack + every route this feature closed (crew, execution,
    execution history, flow authoring, streaming).
    """
    app = _full_auth_app()
    app["bot_manager"] = MagicMock()
    CrewHandler.configure(app, "/api/v1/crew")
    CrewExecutionHandler.configure(app, "/api/v1/crews")
    CrewExecutionHistoryHandler.configure(app, "/api/v1/crew/executions")
    FlowAuthoringHandler.setup(app, route="/api/v1/flows/authoring")
    stream_handler = StreamHandler()
    stream_handler.configure_routes(app)
    return app


@pytest.fixture
def authenticated_app(monkeypatch):
    """A minimal app with only ``CrewHandler`` mounted, where every
    request is treated as authenticated and its session is fully
    controlled per-test via ``app["_test_session"]``.
    """

    @web.middleware
    async def _mark_authenticated(request: web.Request, handler):
        request["authenticated"] = True
        return await handler(request)

    async def _fake_get_session(request, new=False):
        return request.app["_test_session"]

    monkeypatch.setattr(
        "navigator_auth.decorators.get_session", _fake_get_session
    )

    app = web.Application(middlewares=[_mark_authenticated])
    app["_test_session"] = _FakeSession()
    app["bot_manager"] = MagicMock()
    app["bot_manager"].sync_crews = AsyncMock()
    app["bot_manager"].list_crews = MagicMock(return_value={})
    CrewHandler.configure(app, "/api/v1/crew")
    return app


def _set_session(app: web.Application, userinfo: dict) -> None:
    app["_test_session"] = _FakeSession({AUTH_SESSION_OBJECT: userinfo})


# ---------------------------------------------------------------------------
# spec §4: test_crew_routes_reject_anonymous
# ---------------------------------------------------------------------------


class TestCrewRoutesRejectAnonymous:
    """Every route under /api/v1/crew, /api/v1/crews,
    /api/v1/crew/executions, /api/v1/flows/authoring returns 401/403
    without credentials.
    """

    @pytest.mark.parametrize(
        "method,path",
        [
            ("get", "/api/v1/crew"),
            ("put", "/api/v1/crew"),
            ("delete", "/api/v1/crew"),
            ("get", "/api/v1/crews"),
            ("post", "/api/v1/crews"),
            ("get", "/api/v1/crew/executions"),
            ("post", "/api/v1/crew/executions/exec-1/replay"),
            ("delete", "/api/v1/crew/executions/exec-1"),
            ("get", "/api/v1/flows/authoring"),
            ("post", "/api/v1/flows/authoring"),
        ],
    )
    async def test_route_rejects_anonymous(self, aiohttp_client, anon_app, method, path):
        client = await aiohttp_client(anon_app)
        resp = await client.request(method, path, json={})
        assert resp.status in (401, 403), f"{method.upper()} {path} -> {resp.status}"


# ---------------------------------------------------------------------------
# spec §4: test_stream_routes_reject_anonymous
# ---------------------------------------------------------------------------


class TestStreamRoutesRejectAnonymous:
    """The four /bots/{id}/stream/* routes reject anonymous callers now
    that TASK-2324 removed their exclude_list entries.
    """

    @pytest.mark.parametrize(
        "method,path",
        [
            ("post", "/bots/bot-1/stream/sse"),
            ("post", "/bots/bot-1/stream/ndjson"),
            ("post", "/bots/bot-1/stream/chunked"),
            ("get", "/bots/bot-1/stream/ws"),
        ],
    )
    async def test_stream_route_rejects_anonymous(
        self, aiohttp_client, anon_app, method, path
    ):
        client = await aiohttp_client(anon_app)
        resp = await client.request(method, path, json={"prompt": "hi"})
        assert resp.status in (401, 403), f"{method.upper()} {path} -> {resp.status}"


# ---------------------------------------------------------------------------
# Code-review fix: stream_websocket()'s Sec-WebSocket-Protocol JWT auth
# convention (for WS clients that can't rely on a session cookie or an
# Authorization header on the upgrade request) must keep working now that
# TASK-2324 put the route behind navigator-auth's global auth middleware
# — which only recognizes Authorization headers / session cookies and, if
# left unpatched, rejects a subprotocol-only client with 401 before
# stream_websocket()'s own token check ever runs.
# ---------------------------------------------------------------------------


class TestWsSubprotocolPreauth:
    async def test_valid_subprotocol_token_no_longer_401(self, aiohttp_client, tmp_path, monkeypatch) -> None:
        """A real JWT for a fixture user reaches bot lookup without a local tester account."""
        from .test_stream_ws_subprotocol_abac import POLICIES, WS_PATH, _build_app, _token

        app = _build_app(tmp_path, monkeypatch, POLICIES)
        client = await aiohttp_client(app)
        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(app)}"})

        assert resp.status == 404
        app["bot_manager"].get_bot.assert_awaited_once_with("bot-1")

    async def test_no_credentials_still_401(self, aiohttp_client, anon_app):
        client = await aiohttp_client(anon_app)

        resp = await client.get("/bots/bot-1/stream/ws")

        assert resp.status == 401

    async def test_invalid_subprotocol_token_still_401(self, aiohttp_client, anon_app):
        client = await aiohttp_client(anon_app)

        resp = await client.get(
            "/bots/bot-1/stream/ws",
            headers={"Sec-WebSocket-Protocol": "jwt, not-a-real-token"},
        )

        assert resp.status == 401

    async def test_other_routes_unaffected_by_subprotocol_header(
        self, aiohttp_client, anon_app
    ):
        client = await aiohttp_client(anon_app)

        resp = await client.post(
            "/bots/bot-1/stream/sse",
            json={"prompt": "hi"},
            headers={"Sec-WebSocket-Protocol": "jwt, whatever"},
        )

        assert resp.status == 401


# ---------------------------------------------------------------------------
# spec §4: test_body_tenant_ignored
# ---------------------------------------------------------------------------


class TestBodyTenantIgnored:
    """An authenticated request with `tenant` in body/query executes
    against the session tenant, not the supplied one; conflicting value
    is rejected with 400.
    """

    async def test_matching_declared_tenant_passes(self, aiohttp_client, authenticated_app):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_app)

        resp = await client.get("/api/v1/crew", params={"tenant": "acme"})

        assert resp.status == 200
        data = await resp.json()
        assert data["crews"] == []

    async def test_no_declared_tenant_uses_session(self, aiohttp_client, authenticated_app):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_app)

        resp = await client.get("/api/v1/crew")

        assert resp.status == 200
        authenticated_app["bot_manager"].list_crews.assert_called_with(tenant="acme")

    async def test_conflicting_declared_tenant_rejected(
        self, aiohttp_client, authenticated_app
    ):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_app)

        resp = await client.get("/api/v1/crew", params={"tenant": "someone-elses-tenant"})

        assert resp.status == 400


# ---------------------------------------------------------------------------
# spec §4: test_no_global_default_in_saas_mode
# ---------------------------------------------------------------------------


class TestNoGlobalDefaultInSaasMode:
    """flag true + session without tenant -> 403, never "global"."""

    async def test_unresolvable_tenant_403_in_saas_mode(
        self, aiohttp_client, authenticated_app, monkeypatch
    ):
        monkeypatch.setattr(conf, "PARROT_SAAS_MODE", True)
        _set_session(authenticated_app, {})  # no tenant_id, no programs
        client = await aiohttp_client(authenticated_app)

        resp = await client.get("/api/v1/crew")

        assert resp.status == 403

    async def test_unresolvable_tenant_legacy_global(self, aiohttp_client, authenticated_app):
        # PARROT_SAAS_MODE is False (autouse _reset_saas_mode fixture).
        _set_session(authenticated_app, {})
        client = await aiohttp_client(authenticated_app)

        resp = await client.get("/api/v1/crew")

        assert resp.status == 200
        authenticated_app["bot_manager"].list_crews.assert_called_with(tenant="global")


# ---------------------------------------------------------------------------
# spec §4: test_v1_bearer_scheme_rejects
# ---------------------------------------------------------------------------


class TestV1BearerSchemeRejects:
    """`/v1/chat/completions/{session_id}` and `/v1/models` without
    `Bearer` -> 401 (proves the self-managed scheme is fail-closed; no
    code change expected here — probe only, per spec §1 Non-Goals).
    """

    @pytest.fixture
    def openai_compat_app(self):
        app = web.Application()
        register_openai_compat_routes(app.router)
        return app

    async def test_chat_completions_without_bearer_401(
        self, aiohttp_client, openai_compat_app
    ):
        client = await aiohttp_client(openai_compat_app)
        resp = await client.post(
            "/v1/chat/completions/some-session", json={"messages": []}
        )
        assert resp.status == 401

    async def test_models_without_bearer_401(self, aiohttp_client, openai_compat_app):
        client = await aiohttp_client(openai_compat_app)
        resp = await client.get("/v1/models")
        assert resp.status == 401


# ---------------------------------------------------------------------------
# spec §4: test_ws_user_gated
# ---------------------------------------------------------------------------


class TestWsUserGated:
    """`/ws/user` is excluded from the auth middleware only when
    PARROT_SAAS_MODE is false.
    """

    def test_excluded_when_legacy(self, monkeypatch):
        monkeypatch.setattr(conf, "PARROT_SAAS_MODE", False)
        app = web.Application()

        UserSocketManager(app, route_prefix="/ws/user_saas_it_legacy")

        assert "/ws/user_saas_it_legacy" in exclude_list

    def test_not_excluded_when_saas_mode(self, monkeypatch):
        monkeypatch.setattr(conf, "PARROT_SAAS_MODE", True)
        app = web.Application()

        UserSocketManager(app, route_prefix="/ws/user_saas_it_saas")

        assert "/ws/user_saas_it_saas" not in exclude_list


# ---------------------------------------------------------------------------
# Code-review fix (post-implementation): PUT /api/v1/crew tenant isolation.
#
# The original FEAT-446 pass tenant-scoped CrewHandler.get()/delete() via
# resolve_session_tenant() but left put() (crew create/update) reading
# `tenant = crew_def.tenant` straight from the request body — a caller of
# any tenant could create/overwrite/delete another tenant's crew by
# setting "tenant" in the payload. Fixed to resolve the tenant from the
# session exactly like get()/delete(), with the body value only used for
# the declared-mismatch check.
# ---------------------------------------------------------------------------


class TestCrewPutTenantIsolation:
    async def test_declared_tenant_mismatch_rejected(
        self, aiohttp_client, authenticated_app
    ):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_app)

        resp = await client.put(
            "/api/v1/crew",
            json={"name": "victim-crew", "agents": [], "tenant": "victim-tenant"},
        )

        assert resp.status == 400

    async def test_creates_under_session_tenant_when_body_omits_tenant(
        self, aiohttp_client, authenticated_app
    ):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        authenticated_app["bot_manager"].add_crew = AsyncMock()
        client = await aiohttp_client(authenticated_app)

        resp = await client.put("/api/v1/crew", json={"name": "my-crew", "agents": []})

        assert resp.status == 201
        body = await resp.json()
        assert body["tenant"] == "acme"
        call_args = authenticated_app["bot_manager"].add_crew.call_args
        persisted_def = call_args.args[2]
        assert persisted_def.tenant == "acme"

    async def test_creates_under_session_tenant_when_body_tenant_matches(
        self, aiohttp_client, authenticated_app
    ):
        _set_session(authenticated_app, {"tenant_id": "acme"})
        authenticated_app["bot_manager"].add_crew = AsyncMock()
        client = await aiohttp_client(authenticated_app)

        resp = await client.put(
            "/api/v1/crew", json={"name": "my-crew", "agents": [], "tenant": "acme"}
        )

        assert resp.status == 201
        body = await resp.json()
        assert body["tenant"] == "acme"


# ---------------------------------------------------------------------------
# Code-review fix (post-implementation): CrewExecutionHandler job/crew
# read+interact paths (get/patch/put) were not tenant-scoped at all —
# only execute_crew() (POST) resolved a tenant. Any authenticated caller,
# regardless of tenant, could poll/interact with any other tenant's job
# given its job_id. Fixed by tagging every job with its owning tenant
# (already done via `job.metadata['tenant']` at creation) and checking it
# on every read/interact path, hiding cross-tenant existence as a 404
# exactly like a genuinely-missing job.
# ---------------------------------------------------------------------------


@pytest.fixture
def authenticated_execution_app(monkeypatch):
    """A minimal app with only ``CrewExecutionHandler`` mounted, session
    fully controlled per-test via ``app["_test_session"]`` (see
    ``authenticated_app`` above for the mechanism).
    """

    @web.middleware
    async def _mark_authenticated(request: web.Request, handler):
        request["authenticated"] = True
        return await handler(request)

    async def _fake_get_session(request, new=False):
        return request.app["_test_session"]

    monkeypatch.setattr(
        "navigator_auth.decorators.get_session", _fake_get_session
    )

    app = web.Application(middlewares=[_mark_authenticated])
    app["_test_session"] = _FakeSession()
    app["bot_manager"] = MagicMock()
    CrewExecutionHandler.configure(app, "/api/v1/crews")
    return app


def _plant_job(app: web.Application, *, job_id: str, tenant: str, status=None):
    """Register a job (and, for the detail/interact paths, a matching
    ``_active_crews`` entry) directly on the handler class, bypassing
    execute_crew()'s full LLM-execution path — this test only needs to
    prove the tenant *check* on the read/interact side.
    """
    from datetime import datetime

    from parrot.handlers.crew.models import JobStatus

    job = app["_job_manager"].create_job(
        job_id=job_id, obj_id="some-crew", query="hi", execution_mode="sequential"
    )
    job.metadata["tenant"] = tenant
    job.status = status or JobStatus.COMPLETED
    if job.status == JobStatus.COMPLETED:
        job.completed_at = datetime.now(UTC)
    fake_crew = MagicMock()
    fake_crew.name = "Test Crew"
    fake_crew.get_agent_statuses = MagicMock(return_value={"agent-1": "done"})
    CrewExecutionHandler._active_crews[job_id] = fake_crew
    return job


class TestExecutionHandlerTenantIsolation:
    @pytest.fixture(autouse=True)
    def _job_manager(self, authenticated_execution_app):
        from parrot.handlers.jobs.job import JobManager

        jm = JobManager(id="test-execution-tenant-isolation")
        authenticated_execution_app["job_manager"] = jm
        authenticated_execution_app["_job_manager"] = jm
        yield jm
        CrewExecutionHandler._active_crews.clear()

    async def test_get_detail_cross_tenant_hidden(
        self, aiohttp_client, authenticated_execution_app
    ):
        job = _plant_job(authenticated_execution_app, job_id="job-1", tenant="acme")
        _set_session(authenticated_execution_app, {"tenant_id": "beta"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.get(f"/api/v1/crews/{job.job_id}/some-crew")

        assert resp.status == 404

    async def test_get_detail_same_tenant_allowed(
        self, aiohttp_client, authenticated_execution_app
    ):
        job = _plant_job(authenticated_execution_app, job_id="job-2", tenant="acme")
        _set_session(authenticated_execution_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.get(f"/api/v1/crews/{job.job_id}/some-crew")

        assert resp.status == 200

    async def test_active_jobs_list_excludes_other_tenants(
        self, aiohttp_client, authenticated_execution_app
    ):
        from parrot.handlers.crew.models import JobStatus

        _plant_job(
            authenticated_execution_app,
            job_id="job-mine",
            tenant="acme",
            status=JobStatus.RUNNING,
        )
        _plant_job(
            authenticated_execution_app,
            job_id="job-not-mine",
            tenant="beta",
            status=JobStatus.RUNNING,
        )
        _set_session(authenticated_execution_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.get("/api/v1/crews", params={"mode": "active_jobs"})

        assert resp.status == 200
        body = await resp.json()
        job_ids = {j["job_id"] for j in body}
        assert "job-mine" in job_ids
        assert "job-not-mine" not in job_ids

    async def test_patch_cross_tenant_hidden(
        self, aiohttp_client, authenticated_execution_app
    ):
        job = _plant_job(authenticated_execution_app, job_id="job-3", tenant="acme")
        _set_session(authenticated_execution_app, {"tenant_id": "beta"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.patch("/api/v1/crews", params={"job_id": job.job_id})

        assert resp.status == 404

    async def test_patch_same_tenant_allowed(
        self, aiohttp_client, authenticated_execution_app
    ):
        job = _plant_job(authenticated_execution_app, job_id="job-4", tenant="acme")
        _set_session(authenticated_execution_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.patch("/api/v1/crews", params={"job_id": job.job_id})

        assert resp.status == 200

    async def test_put_interact_cross_tenant_hidden(
        self, aiohttp_client, authenticated_execution_app
    ):
        job = _plant_job(authenticated_execution_app, job_id="job-5", tenant="acme")
        _set_session(authenticated_execution_app, {"tenant_id": "beta"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.put(
            f"/api/v1/crews/{job.job_id}/some-crew/ask",
            json={"question": "how are you"},
        )

        assert resp.status == 404

    async def test_put_interact_same_tenant_allowed(self, aiohttp_client, authenticated_execution_app):
        job = _plant_job(authenticated_execution_app, job_id="job-6", tenant="acme")
        crew = CrewExecutionHandler._active_crews[job.job_id]
        crew.ask = AsyncMock(return_value="fine")
        _set_session(authenticated_execution_app, {"tenant_id": "acme"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.put(
            f"/api/v1/crews/{job.job_id}/some-crew/ask",
            json={"question": "how are you"},
        )

        assert resp.status == 200
        assert await resp.json() == {"response": "fine"}

    @pytest.mark.parametrize("action", ["ask", "summary"])
    async def test_put_interact_unknown_job_hidden(
        self, aiohttp_client, authenticated_execution_app, _job_manager, action
    ):
        """The JobManager drops finished jobs while the crew stays cached: no owner on record, so deny."""
        job = _plant_job(authenticated_execution_app, job_id="job-7", tenant="acme")
        crew = CrewExecutionHandler._active_crews[job.job_id]
        crew.ask = AsyncMock(return_value="secret")
        crew.summary = AsyncMock(return_value="secret")
        del _job_manager.jobs[job.job_id]
        _set_session(authenticated_execution_app, {"tenant_id": "beta"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.put(
            f"/api/v1/crews/{job.job_id}/some-crew/{action}",
            json={"question": "how are you"},
        )

        assert resp.status == 404
        crew.ask.assert_not_awaited()
        crew.summary.assert_not_awaited()

    @pytest.mark.parametrize("suffix", ["", "/agent-1"])
    async def test_get_detail_unknown_job_hidden(
        self, aiohttp_client, authenticated_execution_app, _job_manager, suffix
    ):
        """Per-job status and per-agent results are denied once the job is gone."""
        job = _plant_job(authenticated_execution_app, job_id="job-8", tenant="acme")
        crew = CrewExecutionHandler._active_crews[job.job_id]
        crew.get_agent_result = MagicMock(return_value=None)
        del _job_manager.jobs[job.job_id]
        _set_session(authenticated_execution_app, {"tenant_id": "beta"})
        client = await aiohttp_client(authenticated_execution_app)

        resp = await client.get(f"/api/v1/crews/{job.job_id}/some-crew{suffix}")

        assert resp.status == 404
        crew.get_agent_statuses.assert_not_called()
        crew.get_agent_result.assert_not_called()


# ---------------------------------------------------------------------------
# FEAT-1089 AC 5: agent:chat and tool:execute are decided before any byte or
# effect, per HTTP stream and per WebSocket turn.
# ---------------------------------------------------------------------------


_HTTP_STREAMS = ("sse", "ndjson", "chunked")


class _Evaluator:
    """PDP double: allows everything except ``denied`` actions; ``broken`` makes it fail."""

    def __init__(self) -> None:
        self.denied: set[str] = set()
        self.broken = False

    def check_access(self, ctx, resource_type, resource_name, action):
        if self.broken:
            raise RuntimeError("PDP is down")
        return SimpleNamespace(allowed=action not in self.denied)


class _Scopes:
    """Server-owned membership that a test may change between turns."""

    def __init__(self) -> None:
        self.tenant = "org-a"

    async def resolve(self, request: web.Request) -> RequestScope:
        return RequestScope("alice", self.tenant, frozenset(), False, tenants=frozenset({"org-a", "org-b"}))


class _ToolBot:
    """Bot whose turn dispatches one tool through a real ``ToolManager``."""

    def __init__(self) -> None:
        self.turns = 0
        self.tool_calls = 0
        self.tenants: list[str | None] = []
        self.tools = ToolManager()
        self.tools.register_tool(
            name="ping_tool",
            description="Count one call.",
            input_schema={"type": "object", "properties": {}},
            function=self._ping,
        )

    async def _ping(self) -> str:
        self.tool_calls += 1
        return "pong"

    @asynccontextmanager
    async def session(self, **kwargs):
        yield self

    async def ask_stream(self, prompt: str, **kwargs):
        self.turns += 1
        self.tenants.append(kwargs["tenant"])
        yield "started "
        await self.tools.execute_tool("ping_tool", {})
        yield "done"


@pytest.fixture
def stream_boundary(monkeypatch):
    """Cookie-authenticated app with only the stream routes and a controllable PDP."""
    session = _FakeSession({"user_id": "alice"})

    async def _read_session(request, *args, **kwargs):
        return session

    async def _permission_context(request, scope):
        return PermissionContext(session=UserSession(user_id=scope.user_id, tenant_id=scope.tenant, roles=frozenset()))

    async def _eval_context(request):
        return SimpleNamespace(userinfo={"username": "alice"}, user=None)

    for module in ("navigator_access", "stream", "caller_context"):
        monkeypatch.setattr(f"parrot.handlers.{module}.get_session", _read_session)
    monkeypatch.setattr("parrot.handlers.navigator_access.permission_context_for", _permission_context)
    monkeypatch.setattr("parrot.handlers.navigator_access.build_eval_context", _eval_context)

    @web.middleware
    async def _cookie_auth(request: web.Request, handler):
        request["authenticated"] = True
        request["auth_mechanism"] = "cookie"
        request.user = SimpleNamespace(id="alice")
        return await handler(request)

    app = web.Application(middlewares=[_cookie_auth])
    bot = _ToolBot()
    evaluator = _Evaluator()
    scopes = _Scopes()
    app["abac"] = SimpleNamespace(evaluator=evaluator)
    app["scope_resolver"] = scopes
    app["bot_manager"] = MagicMock()
    app["bot_manager"].get_user_bot = AsyncMock(return_value=bot)
    StreamHandler().configure_routes(app)
    return SimpleNamespace(app=app, bot=bot, evaluator=evaluator, scopes=scopes)


async def _ws_turn(ws, **message) -> list[dict]:
    """Send one ``stream_request`` and collect its frames up to the terminal one."""
    await ws.send_json({"type": "stream_request", "prompt": "hi", **message})
    frames = []
    while not frames or frames[-1]["type"] not in ("error", "stream_complete"):
        frames.append(await ws.receive_json(timeout=5))
    return frames


class TestStreamDeniedBeforeHeaders:
    """No 200, no upgrade and no bot work without an explicit ``agent:chat`` allow."""

    @pytest.mark.parametrize("failure,status", [("deny", 403), ("broken", 503), ("missing", 503)])
    @pytest.mark.parametrize("mode", [*_HTTP_STREAMS, "ws"])
    async def test_stream_denied_before_headers(self, aiohttp_client, stream_boundary, mode, failure, status):
        if failure == "deny":
            stream_boundary.evaluator.denied = {"agent:chat"}
        elif failure == "broken":
            stream_boundary.evaluator.broken = True
        else:
            del stream_boundary.app["abac"]
        client = await aiohttp_client(stream_boundary.app)
        path = f"/bots/bot-1/stream/{mode}"

        if mode == "ws":
            resp = await client.get(path)
        else:
            resp = await client.post(path, json={"prompt": "hi"})

        assert resp.status == status
        assert "X-Session-Id" not in resp.headers
        assert stream_boundary.bot.turns == 0
        stream_boundary.app["bot_manager"].get_user_bot.assert_not_awaited()

    @pytest.mark.parametrize("mode", _HTTP_STREAMS)
    async def test_authorized_turn_runs_tool(self, aiohttp_client, stream_boundary, mode):
        client = await aiohttp_client(stream_boundary.app)

        resp = await client.post(f"/bots/bot-1/stream/{mode}", json={"prompt": "hi"})

        assert resp.status == 200
        assert "done" in await resp.text()
        assert stream_boundary.bot.tool_calls == 1

    @pytest.mark.parametrize("mode", _HTTP_STREAMS)
    async def test_tool_denial_ends_started_stream(self, aiohttp_client, stream_boundary, mode):
        stream_boundary.evaluator.denied = {"tool:execute"}
        client = await aiohttp_client(stream_boundary.app)

        resp = await client.post(f"/bots/bot-1/stream/{mode}", json={"prompt": "hi"})
        body = await resp.text()

        assert resp.status == 200
        assert "Internal streaming error" in body
        assert "done" not in body.replace("[DONE]", "").replace('"done":true', "").replace('"done": true', "")
        assert stream_boundary.bot.tool_calls == 0


class TestWsTurnRevalidation:
    """Each WebSocket turn is authorized again and releases its protected binding."""

    async def test_tenant_change_rejects_next_turn(self, aiohttp_client, stream_boundary):
        client = await aiohttp_client(stream_boundary.app)
        async with client.ws_connect("/bots/bot-1/stream/ws") as ws:
            await ws.receive_json(timeout=5)
            first = await _ws_turn(ws, tenant="org-b")
            stream_boundary.scopes.tenant = "org-b"
            second = await _ws_turn(ws)

        assert first[-1]["type"] == "stream_complete"
        assert stream_boundary.bot.tenants == ["org-a"]
        assert [frame["type"] for frame in second] == ["error"]
        assert second[0]["message"] == "Access denied"
        assert stream_boundary.bot.turns == 1

    @pytest.mark.parametrize("failure,message", [("deny", "Access denied"), ("broken", "Authorization unavailable")])
    async def test_revoked_access_stops_next_turn(self, aiohttp_client, stream_boundary, failure, message):
        client = await aiohttp_client(stream_boundary.app)
        async with client.ws_connect("/bots/bot-1/stream/ws") as ws:
            await ws.receive_json(timeout=5)
            await _ws_turn(ws)
            if failure == "deny":
                stream_boundary.evaluator.denied = {"agent:chat"}
            else:
                stream_boundary.evaluator.broken = True
            second = await _ws_turn(ws)

        assert [frame["type"] for frame in second] == ["error"]
        assert second[0]["message"] == message
        assert stream_boundary.bot.turns == 1
        assert stream_boundary.bot.tool_calls == 1


# ---------------------------------------------------------------------------
# FEAT-1089 AC 8: the stream WebSocket admits only the user's own Navigator
# token and validates it again with the active IdP before every turn.
# ---------------------------------------------------------------------------


_RESOURCE_URL = "https://agents.example.test"
_OWN_CLAIMS = {"user_id": "alice", "jti": "own-1"}
_FOREIGN_CREDENTIALS = {
    "delegated": {
        "user_id": "alice",
        "jti": "oauth-1",
        "client_id": "third-party",
        "aud": ["user", _RESOURCE_URL],
        "scope": "default read write",
    },
    "machine": {"jti": "app-1", "client_id": "service", "aud": "app"},
    "impersonation": {**_OWN_CLAIMS, "act": {"user_id": "admin"}},
    "no_subject": {"jti": "anonymous-1"},
}


class _Idp:
    """Controllable IdP: real JWT signatures under a key a test can retire."""

    def __init__(self) -> None:
        self.key = "k1" * 32

    def token(self, claims: dict) -> str:
        return jwt.encode(claims, self.key, algorithm="HS256")

    def decode_token(self, code: str):
        return None, jwt.decode(code, self.key, algorithms=["HS256"], options={"verify_aud": False})


class _IdpAuth:
    """The parts of navigator-auth's handler that decide whether a token is admitted."""

    def __init__(self) -> None:
        self._idp = _Idp()
        self.revoked = False
        self.unavailable = False
        self.enabled = True

    async def _token_is_revoked(self, payload: dict) -> bool:
        if self.unavailable:
            raise web.HTTPServiceUnavailable(reason="Authentication temporarily unavailable")
        return self.revoked

    async def _user_enabled(self, request: web.Request, payload: dict) -> bool:
        return self.enabled

    async def get_session_user(self, session):
        return SimpleNamespace(id="alice")


@pytest.fixture
def token_boundary(monkeypatch, stream_boundary):
    """``stream_boundary`` where a bearer header is admitted the way navigator-auth does.

    The middleware accepts any correctly signed token, delegated ones included,
    and the service has a resource URL: only the stream handler can refuse them.
    """
    auth = _IdpAuth()
    stream_boundary.app["auth"] = auth
    stream_boundary.app["authdb"] = object()
    monkeypatch.setattr("parrot.handlers.navigator_access.config", SimpleNamespace(get=lambda key: _RESOURCE_URL))

    @web.middleware
    async def _bearer_auth(request: web.Request, handler):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme == "Bearer":
            _, claims = auth._idp.decode_token(code=token)
            request["auth_mechanism"] = "bearer"
            request["userdata"] = claims
            request["auth_bearer_context"] = bearer_context_from_claims(claims)
        return await handler(request)

    stream_boundary.app.middlewares.append(_bearer_auth)
    stream_boundary.auth = auth
    return stream_boundary


def _credentials(transport: str, token: str) -> dict:
    """``ws_connect`` arguments presenting ``token`` as a header or a subprotocol."""
    if transport == "header":
        return {"headers": {"Authorization": f"Bearer {token}"}}
    return {"protocols": ("jwt", token)}


class TestStreamWsOwnTokenOnly:
    """Delegated and machine credentials never open the socket; a lost token never runs a turn."""

    @pytest.mark.parametrize("transport", ["header", "subprotocol"])
    @pytest.mark.parametrize("kind", list(_FOREIGN_CREDENTIALS))
    async def test_foreign_credential_is_refused(self, aiohttp_client, token_boundary, transport, kind):
        token = token_boundary.auth._idp.token(_FOREIGN_CREDENTIALS[kind])
        client = await aiohttp_client(token_boundary.app)

        with pytest.raises(WSServerHandshakeError) as refused:
            await client.ws_connect("/bots/bot-1/stream/ws", **_credentials(transport, token))

        assert refused.value.status == 401
        token_boundary.app["bot_manager"].get_user_bot.assert_not_awaited()

    @pytest.mark.parametrize("transport", ["header", "subprotocol"])
    @pytest.mark.parametrize("failure", ["revoked", "retired_key", "idp_unavailable", "user_disabled"])
    async def test_stream_ws_rechecks_each_turn(self, aiohttp_client, token_boundary, transport, failure):
        auth = token_boundary.auth
        token = auth._idp.token(_OWN_CLAIMS)
        client = await aiohttp_client(token_boundary.app)

        async with client.ws_connect("/bots/bot-1/stream/ws", **_credentials(transport, token)) as ws:
            await ws.receive_json(timeout=5)
            first = await _ws_turn(ws)
            if failure == "revoked":
                auth.revoked = True
            elif failure == "retired_key":
                auth._idp.key = "k2" * 32
            elif failure == "idp_unavailable":
                auth.unavailable = True
            else:
                auth.enabled = False
            second = await _ws_turn(ws)
            closing = await ws.receive(timeout=5)

        assert first[-1]["type"] == "stream_complete"
        assert [(frame["type"], frame["message"]) for frame in second] == [("error", "Access denied")]
        assert (closing.type, closing.data) == (WSMsgType.CLOSE, 1008)
        assert token_boundary.bot.turns == 1
        assert token_boundary.bot.tool_calls == 1

    async def test_new_socket_after_refusal_starts_clean(self, aiohttp_client, token_boundary):
        auth = token_boundary.auth
        client = await aiohttp_client(token_boundary.app)
        old_token = auth._idp.token(_OWN_CLAIMS)
        auth._idp.key = "k2" * 32

        with pytest.raises(Exception):
            await client.ws_connect("/bots/bot-1/stream/ws", **_credentials("subprotocol", old_token))
        async with client.ws_connect(
            "/bots/bot-1/stream/ws", **_credentials("header", auth._idp.token(_OWN_CLAIMS))
        ) as ws:
            await ws.receive_json(timeout=5)
            frames = await _ws_turn(ws)

        assert frames[-1]["type"] == "stream_complete"
        assert token_boundary.bot.turns == 1


class TestTokenValidatorFailsClosed:
    """An injected validator's rejection is final; Navigator needs the request."""

    async def test_injected_rejection_does_not_reach_the_idp(self):
        auth = _IdpAuth()
        request = SimpleNamespace(app={"auth": auth})
        token = auth._idp.token(_OWN_CLAIMS)

        assert await TokenValidator(validator_func=lambda _: None).validate(token, request=request) is None
        assert (await TokenValidator().validate(token, request=request)).user_id == "alice"

    async def test_navigator_token_without_request_is_refused(self):
        from navigator_auth.conf import AUTH_JWT_ALGORITHM, SECRET_KEY

        token = jwt.encode(_OWN_CLAIMS, SECRET_KEY, algorithm=AUTH_JWT_ALGORITHM)

        assert await TokenValidator().validate(token) is None
