"""FEAT-969 M5: AgentTalk scoped agent instances (integration, Event-gated, no sleeps)."""
from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from parrot.auth.permission import build_principal_context
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_session.conf import SESSION_OBJECT

from parrot.bots.abstract import AbstractBot
from parrot.handlers import agent as agent_module
from parrot.handlers.agent import AgentTalk
from parrot.manager.manager import BotManager
from parrot.manager.scoped import ScopedBotCache
from parrot.registry.registry import AgentKind
from parrot.tools.manager import ToolManager
from parrot.tools.spec import agent_tooling_ref

TIMEOUT = 2


class _Bot(AbstractBot):
    """AbstractBot double: skips the real ``__init__`` (no LLM / DB)."""

    def __init__(self, name: str = "agent", **kwargs):
        self.name = name
        self._configured = True

    async def configure(self, app=None) -> None:
        self._configured = True

    async def cleanup(self) -> None:
        self.cleaned = getattr(self, "cleaned", 0) + 1

    async def ask(self, *a, **kw): ...
    async def ask_stream(self, *a, **kw): ...
    async def conversation(self, *a, **kw): ...
    async def invoke(self, *a, **kw): ...


class _OptOutBot(_Bot):
    scoped_instances = False


class _Meta:
    kind = AgentKind.LOCAL

    def __init__(self, get_instance=None) -> None:
        self.get_instance = get_instance or AsyncMock(side_effect=lambda **kw: _Bot("agent"))


def _manager(meta=None, max_per_user: int = 8) -> BotManager:
    bm = BotManager.__new__(BotManager)
    bm.app = MagicMock()
    bm._bots = {}
    bm._botdef = {}
    bm._bot_expiration = {}
    bm._cleaned_up = set()
    bm._durable_memory = None
    bm.logger = logging.getLogger("test.scoped.http")
    bm.registry = MagicMock()
    bm.registry.get_metadata = MagicMock(return_value=meta or _Meta())
    bm._scoped = ScopedBotCache(idle_ttl=1800, max_per_user=max_per_user)
    bm._scoped_unbuildable_warned = set()
    return bm


def _talk(manager, monkeypatch, tenant=None) -> AgentTalk:
    """A distinct handler per request, as aiohttp creates one view per request."""
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    app = web.Application()
    app["bot_manager"] = manager
    talk._request = make_mocked_request("POST", "/api/v1/agents/chat/agent", app=app)
    monkeypatch.setattr(agent_module, "resolve_request_tenant", AsyncMock(return_value=tenant))
    return talk


class _Gate:
    """Records which instance runs each request and holds it until released."""

    def __init__(self) -> None:
        self.entered: list[tuple[str, AbstractBot]] = []
        self.events: dict[str, asyncio.Event] = {}
        self.arrived: dict[str, asyncio.Event] = {}
        self.running = 0
        self.max_running = 0

    def event(self, key: str) -> asyncio.Event:
        return self.events.setdefault(key, asyncio.Event())

    def arrival(self, key: str) -> asyncio.Event:
        return self.arrived.setdefault(key, asyncio.Event())

    async def run(self, agent, *, user_id, **kwargs):
        self.entered.append((user_id, agent))
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        self.arrival(user_id).set()
        try:
            await self.event(user_id).wait()
        finally:
            self.running -= 1
        return web.Response(status=200)


def _call(talk, gate, base, user="u1", session="s1", **extra):
    talk._post_with_agent = gate.run
    return asyncio.create_task(
        talk._run_agent_request(base, data={}, user_id=user, user_session=session, is_user_bot=False, **extra)
    )


def _live(manager):
    return list(manager._scoped._live.values())


@pytest.mark.asyncio
async def test_two_users_run_concurrently(monkeypatch):
    mgr, gate, base = _manager(), _Gate(), _Bot("agent")
    t1 = _call(_talk(mgr, monkeypatch), gate, base, user="u1")
    t2 = _call(_talk(mgr, monkeypatch), gate, base, user="u2")
    await asyncio.wait_for(asyncio.gather(gate.arrival("u1").wait(), gate.arrival("u2").wait()), TIMEOUT)
    assert gate.max_running == 2
    instances = {id(a) for _, a in gate.entered}
    assert len(instances) == 2 and id(base) not in instances
    gate.event("u1").set()
    gate.event("u2").set()
    await asyncio.wait_for(asyncio.gather(t1, t2), TIMEOUT)


@pytest.mark.asyncio
async def test_two_tenants_never_share_instance(monkeypatch):
    mgr, gate, base = _manager(), _Gate(), _Bot("agent")
    t1 = _call(_talk(mgr, monkeypatch, tenant="acme"), gate, base, user="same")
    await asyncio.wait_for(gate.arrival("same").wait(), TIMEOUT)
    gate.arrived.clear()
    t2 = _call(_talk(mgr, monkeypatch, tenant="globex"), gate, base, user="same")
    await asyncio.wait_for(gate.arrival("same").wait(), TIMEOUT)
    assert gate.entered[0][1] is not gate.entered[1][1]
    assert {e.scope.tenant for e in _live(mgr)} == {"acme", "globex"}
    gate.event("same").set()
    await asyncio.wait_for(asyncio.gather(t1, t2), TIMEOUT)


@pytest.mark.asyncio
async def test_same_scope_requests_are_serialized(monkeypatch):
    mgr, gate, base = _manager(), _Gate(), _Bot("agent")
    t1 = _call(_talk(mgr, monkeypatch), gate, base, user="u1")
    await asyncio.wait_for(gate.arrival("u1").wait(), TIMEOUT)
    t2 = _call(_talk(mgr, monkeypatch), gate, base, user="u1")
    for _ in range(20):  # let the second request reach the instance lock
        await asyncio.sleep(0)
    assert gate.running == 1 and len(gate.entered) == 1
    gate.event("u1").set()
    await asyncio.wait_for(asyncio.gather(t1, t2), TIMEOUT)
    assert gate.max_running == 1 and len(gate.entered) == 2
    assert gate.entered[0][1] is gate.entered[1][1]


@pytest.mark.asyncio
async def test_lease_released_after_stream_background_cancel_and_pause(monkeypatch):
    """Every exit of the continuation (normal / paused-envelope / error / cancel) drops the lease."""
    mgr, base = _manager(), _Bot("agent")

    async def paused(agent, **kw):
        return web.json_response({"status": "paused"}, status=202)

    async def boom(agent, **kw):
        raise RuntimeError("boom")

    for i, runner in enumerate((paused, boom)):
        talk = _talk(mgr, monkeypatch)
        talk._post_with_agent = runner
        coro = talk._run_agent_request(base, data={}, user_id=f"u{i}", user_session="s", is_user_bot=False)
        if runner is boom:
            with pytest.raises(RuntimeError):
                await coro
        else:
            await coro

    gate = _Gate()
    task = _call(_talk(mgr, monkeypatch), gate, base, user="uc")
    await asyncio.wait_for(gate.arrival("uc").wait(), TIMEOUT)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert _live(mgr) and all(e.leases == 0 for e in _live(mgr))


@pytest.mark.asyncio
async def test_limit_returns_429_with_retry_after(monkeypatch):
    mgr, gate, base = _manager(max_per_user=1), _Gate(), _Bot("agent")
    t1 = _call(_talk(mgr, monkeypatch), gate, base, user="u1", session="s1")
    await asyncio.wait_for(gate.arrival("u1").wait(), TIMEOUT)
    talk2 = _talk(mgr, monkeypatch)
    talk2._post_with_agent = AsyncMock()
    resp = await talk2._run_agent_request(base, data={}, user_id="u1", user_session="s2", is_user_bot=False)
    assert resp.status == 429
    assert int(resp.headers["Retry-After"]) >= 1
    assert resp.headers["Cache-Control"] == "no-store"
    talk2._post_with_agent.assert_not_called()
    gate.event("u1").set()
    await asyncio.wait_for(t1, TIMEOUT)


@pytest.mark.asyncio
async def test_build_error_returns_503_and_shared_bot_untouched(monkeypatch):
    meta = _Meta(AsyncMock(side_effect=ValueError("secret factory detail")))
    mgr, base = _manager(meta=meta), _Bot("agent")
    talk = _talk(mgr, monkeypatch)
    talk._post_with_agent = AsyncMock()
    resp = await talk._run_agent_request(base, data={}, user_id="u1", user_session="s", is_user_bot=False)
    assert resp.status == 503
    assert resp.headers["Cache-Control"] == "no-store"
    assert "secret" not in resp.text
    talk._post_with_agent.assert_not_called()  # no fallback to the shared bot
    assert not hasattr(base, "_http_request_lock")


@pytest.mark.asyncio
async def test_shared_path_keeps_shared_lock(monkeypatch):
    mgr = _manager()
    seen: list = []

    async def run(agent, **kw):
        seen.append(agent)
        return web.Response(status=200)

    for base, kwargs in (
        (_OptOutBot("agent"), dict(user_id="u1", is_user_bot=False)),
        (_Bot("agent"), dict(user_id=None, is_user_bot=False)),  # anonymous
        (_Bot("agent"), dict(user_id="u1", is_user_bot=True)),  # user bot
    ):
        talk = _talk(mgr, monkeypatch)
        talk._post_with_agent = run
        await talk._run_agent_request(base, data={}, user_session="s", **kwargs)
        assert seen[-1] is base
        assert isinstance(base._http_request_lock, asyncio.Lock)
    assert not _live(mgr)


@pytest.mark.asyncio
async def test_session_tool_manager_reaches_scoped_instance(monkeypatch):
    mgr, base = _manager(), _Bot("agent")
    seen: list = []

    async def run(agent, **kw):
        seen.append(agent)
        return web.Response(status=200)

    talk = _talk(mgr, monkeypatch)
    talk._post_with_agent = run
    await talk._run_agent_request(base, data={}, user_id="u1", user_session="s", is_user_bot=False)
    assert seen[0] is not base
    # the session tooling key is derived from the name, which the scoped instance keeps
    assert agent_tooling_ref(seen[0]) == agent_tooling_ref(base)


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["body", "query", "header"])
async def test_tenant_comes_from_resolver_not_client(monkeypatch, where):
    """The tenant is whatever ``resolve_request_tenant(app, request)`` says; a client-supplied one is ignored."""
    mgr, base = _manager(), _Bot("agent")
    app = web.Application()
    app["bot_manager"] = mgr
    url = "/api/v1/agents/chat/agent" + ("?tenant=evil" if where == "query" else "")
    headers = {"X-Tenant": "evil", "X-Tenant-Id": "evil"} if where == "header" else {}
    request = make_mocked_request("POST", url, headers=headers, app=app)
    resolver = AsyncMock(return_value="acme")
    monkeypatch.setattr(agent_module, "resolve_request_tenant", resolver)
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    talk._request = request
    talk._post_with_agent = AsyncMock(return_value=web.Response(status=200))
    data = {"tenant": "evil", "metadata": {"tenant": "evil"}} if where == "body" else {}
    await talk._run_agent_request(base, data=data, user_id="u1", user_session="s", is_user_bot=False)
    assert [e.scope.tenant for e in _live(mgr)] == ["acme"]
    resolver.assert_awaited_once_with(app, request)


# ---------------------------------------------------------------------------
# AC8 / AC13 through the real ``post()`` (stream and background paths)
# ---------------------------------------------------------------------------


class _Recorder:
    """Fake StreamResponse recording writes (the real one needs a live transport)."""

    def __init__(self, **kwargs) -> None:
        self.headers = kwargs["headers"]
        self.writes: list[bytes] = []

    async def prepare(self, request) -> None: ...

    async def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def drain(self) -> None: ...

    async def write_eof(self) -> None: ...

    def force_close(self) -> None: ...


class _PostBot(_Bot):
    """Scoped-instance double that streams, runs a background method and records its tool manager."""

    def __init__(self, name: str = "agent", **kwargs):
        super().__init__(name)
        self.tool_manager = "shared-tool-manager"
        self.enable_tools = False
        self.seen_tool_manager: list = []
        self.gate = asyncio.Event()
        self.method_started = asyncio.Event()
        self.stream_calls = 0

    def session(self, **kwargs):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _ctx():
            yield self

        return _ctx()

    async def ask_stream(self, **kwargs):
        self.stream_calls += 1
        self.seen_tool_manager.append(self.tool_manager)
        yield "hello"

    async def refresh_data(self) -> None:
        self.method_started.set()
        await self.gate.wait()


def _post_handler(monkeypatch, manager, base, payload, session=None):
    """The real ``post()`` chain on a mocked request with a real app holding the manager."""
    app = web.Application()
    app["bot_manager"] = manager
    handler = AgentTalk.__new__(AgentTalk)
    handler._request = make_mocked_request("POST", "/api/v1/agents/chat/agent", app=app)
    handler._request["authenticated"] = True
    handler._request[SESSION_OBJECT] = session if session is not None else {}
    handler.logger = MagicMock()
    handler.query_parameters = lambda request: {}
    handler._check_pbac_agent_access = AsyncMock(return_value=None)
    handler._turn_context = build_principal_context("u1", channel="http", tenant_id="acme")
    handler.handle_upload = AsyncMock(return_value=({}, dict(payload)))
    handler._get_user_session = AsyncMock(return_value=("u1", "s1"))
    handler._resolve_bot = AsyncMock(return_value=(base, False))
    handler._get_output_format = lambda *args: "json"
    handler._persist_attachments = AsyncMock(return_value={})
    handler._maybe_start_avatar_speaker = AsyncMock(return_value=None)
    handler._speak_text_to_avatar = AsyncMock()
    handler._format_response = MagicMock(return_value=web.json_response({"ok": True}))
    handler._apply_user_toolkit_overrides = AsyncMock(side_effect=lambda agent, sess, tm: tm)
    handler._filter_tools_for_user = AsyncMock()
    handler._sync_brain_admin_tools = AsyncMock()
    handler.error = lambda message, status: web.json_response({"error": message}, status=status)
    handler.json_response = lambda payload, status=200, **kw: web.json_response(payload, status=status)
    monkeypatch.setattr(agent_module, "resolve_request_tenant", AsyncMock(return_value=None))
    monkeypatch.setattr(agent_module, "enforce_agent_talk_rate_limit", AsyncMock())
    monkeypatch.setattr(agent_module.web, "StreamResponse", _Recorder)
    return handler


def _post_manager(scoped_factory):
    return _manager(meta=_Meta(AsyncMock(side_effect=lambda **kw: scoped_factory())))


@pytest.mark.asyncio
async def test_sse_stream_runs_on_scoped_instance_and_releases_lease(monkeypatch):
    """AC8: the stream path leases a scoped instance, streams from it, and releases the lease at the end."""
    scoped = _PostBot("agent")
    mgr = _post_manager(lambda: scoped)
    base = _PostBot("agent")
    handler = _post_handler(monkeypatch, mgr, base, {"query": "hi", "stream": True, "stream_format": "sse"})
    response = await handler.post()
    assert isinstance(response, _Recorder) and response.headers["X-Parrot-Stream"] == "sse"
    assert scoped.stream_calls == 1 and base.stream_calls == 0
    assert _live(mgr) and all(e.leases == 0 for e in _live(mgr))


@pytest.mark.asyncio
async def test_background_request_holds_lease_until_task_ends(monkeypatch):
    """AC8: the 202-style background ack returns at once; the lease is held until the task finishes."""
    scoped = _PostBot("agent")
    mgr = _post_manager(lambda: scoped)
    base = _PostBot("agent")
    payload = {"query": "x", "method_name": "refresh_data", "background": True}
    handler = _post_handler(monkeypatch, mgr, base, payload)
    response = await asyncio.wait_for(handler.post(), TIMEOUT)
    assert response.status == 200 and b"background" in response.body
    await asyncio.wait_for(scoped.method_started.wait(), TIMEOUT)
    assert [e.leases for e in _live(mgr)] == [1]  # still leased while the background task runs
    scoped.gate.set()
    await asyncio.wait_for(asyncio.gather(*agent_module._BACKGROUND_AGENT_REQUESTS), TIMEOUT)
    assert [e.leases for e in _live(mgr)] == [0]


@pytest.mark.asyncio
async def test_session_tool_manager_is_used_by_scoped_instance(monkeypatch):
    """AC13: the tool manager PATCH stored in the session is what the scoped instance runs with, not the base's."""
    scoped = _PostBot("agent")
    mgr = _post_manager(lambda: scoped)
    base = _PostBot("agent")
    session_tm = MagicMock(spec=ToolManager)
    session_tm.tool_count.return_value = 2
    session = {f"{agent_tooling_ref(base)}_tool_manager": session_tm}
    handler = _post_handler(monkeypatch, mgr, base, {"query": "hi", "stream": True}, session=session)
    await handler.post()
    assert scoped.seen_tool_manager == [session_tm]
    assert scoped.tool_manager == "shared-tool-manager"  # restored after the request
    assert base.stream_calls == 0 and base.tool_manager == "shared-tool-manager"
