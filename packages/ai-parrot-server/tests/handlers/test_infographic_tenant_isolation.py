"""Infographic generation runs through the chat's tenant / lease / lock path (Event-gated, no sleeps)."""
from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from parrot.handlers import agent as agent_module
from parrot.handlers import infographic as infographic_module
from parrot.handlers.infographic import InfographicTalk
from parrot.manager.manager import BotManager, ScopedBotBuildError
from parrot.manager.scoped import ScopedBotCache, ScopedBotLimitError
from parrot.registry.registry import AgentKind

from .test_agenttalk_scoped_agents import _Bot, _Meta, _manager

TIMEOUT = 2


class _Msg:
    content = "<html>ok</html>"
    output = None
    structured_output = None


class _Recorder:
    """Records ``(instance id, kwargs)`` per call and holds each until released."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, dict]] = []
        self.events: dict[str, asyncio.Event] = {}
        self.arrived: dict[str, asyncio.Event] = {}
        self.running = 0
        self.max_running = 0

    def event(self, key):
        return self.events.setdefault(key, asyncio.Event())

    def arrival(self, key):
        return self.arrived.setdefault(key, asyncio.Event())

    def patch(self, bot_cls_factory=None):
        rec = self

        async def get_infographic(bot_self, **kw):
            rec.calls.append((id(bot_self), kw))
            rec.running += 1
            rec.max_running = max(rec.max_running, rec.running)
            rec.arrival(kw["tenant"]).set()
            try:
                await rec.event(kw["tenant"]).wait()
            finally:
                rec.running -= 1
            return _Msg()

        return get_infographic


def _talk(manager, base, monkeypatch, tenant, body=None, session="s1"):
    talk = InfographicTalk.__new__(InfographicTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    app = web.Application()
    app["bot_manager"] = manager
    talk._request = make_mocked_request(
        "POST", "/api/v1/agents/infographic/agent", match_info={"agent_id": "agent"}, app=app
    )
    payload = {"query": "q", **(body or {})}
    talk.request.json = AsyncMock(return_value=payload)
    talk._check_pbac_agent_access = AsyncMock(return_value=None)
    talk._resolve_bot = AsyncMock(return_value=(base, False))
    talk._get_user_session = AsyncMock(return_value=("u1", session))
    talk._auto_save_infographic_artifact = MagicMock()
    app["_tenant"] = tenant

    async def _resolve(app_, request_):  # per-request: handlers share the patched module attribute
        return app_["_tenant"]

    for mod in (agent_module, infographic_module):
        monkeypatch.setattr(mod, "resolve_request_tenant", _resolve)
    return talk


def _install(monkeypatch, rec):
    monkeypatch.setattr(_Bot, "get_infographic", rec.patch(), raising=False)


@pytest.mark.asyncio
async def test_two_tenants_run_concurrently_on_distinct_instances(monkeypatch):
    mgr, rec, base = _manager(), _Recorder(), _Bot("agent")
    _install(monkeypatch, rec)
    t1 = asyncio.create_task(_talk(mgr, base, monkeypatch, "t1")._generate_infographic())
    t2 = asyncio.create_task(_talk(mgr, base, monkeypatch, "t2")._generate_infographic())
    await asyncio.wait_for(asyncio.gather(rec.arrival("t1").wait(), rec.arrival("t2").wait()), TIMEOUT)
    assert rec.max_running == 2
    assert {kw["tenant"] for _, kw in rec.calls} == {"t1", "t2"}
    ids = {i for i, _ in rec.calls}
    assert len(ids) == 2 and id(base) not in ids
    rec.event("t1").set()
    rec.event("t2").set()
    r1, r2 = await asyncio.wait_for(asyncio.gather(t1, t2), TIMEOUT)
    assert r1.status == r2.status == 200


@pytest.mark.asyncio
async def test_client_supplied_tenant_is_ignored(monkeypatch):
    mgr, rec, base = _manager(), _Recorder(), _Bot("agent")
    _install(monkeypatch, rec)
    rec.event("server").set()
    talk = _talk(
        mgr, base, monkeypatch, "server",
        body={"tenant": "evil", "permission_context": {"x": 1}, "persist_turn": True},
    )
    resp = await asyncio.wait_for(talk._generate_infographic(), TIMEOUT)
    assert resp.status == 200
    (_, kw), = rec.calls
    assert kw["tenant"] == "server"
    assert "permission_context" not in kw and "persist_turn" not in kw
    assert any("FEAT-707" in str(c) for c in talk.logger.warning.call_args_list)


@pytest.mark.asyncio
async def test_same_scope_is_serialized(monkeypatch):
    mgr, rec, base = _manager(), _Recorder(), _Bot("agent")
    _install(monkeypatch, rec)
    t1 = asyncio.create_task(_talk(mgr, base, monkeypatch, "t1")._generate_infographic())
    await asyncio.wait_for(rec.arrival("t1").wait(), TIMEOUT)
    t2 = asyncio.create_task(_talk(mgr, base, monkeypatch, "t1")._generate_infographic())
    for _ in range(5):
        await asyncio.sleep(0)
    assert len(rec.calls) == 1
    rec.event("t1").set()
    await asyncio.wait_for(asyncio.gather(t1, t2), TIMEOUT)
    assert len(rec.calls) == 2 and rec.max_running == 1


@pytest.mark.asyncio
async def test_limit_and_build_failure_do_not_fall_back(monkeypatch):
    rec, base = _Recorder(), _Bot("agent")
    _install(monkeypatch, rec)
    mgr = _manager()
    mgr.lease_scoped_bot = AsyncMock(side_effect=ScopedBotLimitError(retry_after=7))
    resp = await _talk(mgr, base, monkeypatch, "t1")._generate_infographic()
    assert resp.status == 429
    mgr.lease_scoped_bot = AsyncMock(side_effect=ScopedBotBuildError("boom"))
    resp = await _talk(mgr, base, monkeypatch, "t1")._generate_infographic()
    assert resp.status == 503
    assert rec.calls == []
