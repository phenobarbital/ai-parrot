"""FEAT-969 M4: BotManager scoped lifecycle."""
import asyncio
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.context import UserContext
from parrot.bots.abstract import AbstractBot
from parrot.manager import manager as manager_module
from parrot.manager.manager import BotManager, ScopedBotBuildError
from parrot.manager.scoped import ScopedBotCache, ScopedBotLimitError
from parrot.registry.registry import AgentKind, BotMetadata


class _Bot(AbstractBot):
    """AbstractBot double: skips the real ``__init__`` (no LLM / DB) but is a real subclass."""

    def __init__(self, name: str = "agent", **kwargs):
        self.name = name
        self._configured = False
        self.configure_calls = 0
        self.post_login_calls = []
        self.cleaned = 0

    async def configure(self, app=None) -> None:
        self.configure_calls += 1
        self._configured = True

    async def post_login(self, user_context) -> None:
        self.post_login_calls.append(user_context)

    async def cleanup(self) -> None:
        self.cleaned += 1

    async def ask(self, *a, **kw): ...
    async def ask_stream(self, *a, **kw): ...
    async def conversation(self, *a, **kw): ...
    async def invoke(self, *a, **kw): ...


def _ctx(user="u1", session="s1", tenant=None) -> UserContext:
    return UserContext(channel="http", user_id=user, session_id=session, tenant=tenant)


@pytest.fixture
def stub_bot_factory():
    """Returns a function building a ``BotManager`` (no app/DB/network) with a registry stub."""

    def _make(meta=None, max_per_user=8, idle_ttl=1800, bots=None) -> BotManager:
        bm = BotManager.__new__(BotManager)
        bm.app = MagicMock()
        bm._bots = dict(bots or {})
        bm._botdef = {}
        bm._bot_expiration = {}
        bm._cleaned_up = set()
        bm._durable_memory = None
        bm.logger = logging.getLogger("test.scoped")
        bm.registry = MagicMock()
        bm.registry.get_metadata = MagicMock(return_value=meta)
        bm._scoped = ScopedBotCache(idle_ttl=idle_ttl, max_per_user=max_per_user)
        bm._scoped_unbuildable_warned = set()
        return bm

    return _make


class _StubMeta:
    """Registry metadata stand-in (``BotMetadata`` is slotted, so its ``get_instance`` cannot be patched)."""

    kind = AgentKind.LOCAL

    def __init__(self) -> None:
        self.get_instance = AsyncMock()


def _meta() -> _StubMeta:
    return _StubMeta()


def _real_meta(factory=_Bot, name="agent", singleton=True) -> BotMetadata:
    return BotMetadata(
        name=name, factory=factory, module_path="t", file_path=Path("/tmp/t.py"), singleton=singleton, at_startup=True
    )


@pytest.mark.asyncio
async def test_build_order_clone_override_first(stub_bot_factory):
    clone = _Bot("agent")

    class Cloning(_Bot):
        async def clone_for_user(self, user_context):
            return clone

    base = Cloning("agent")
    meta = _meta()
    meta.get_instance = AsyncMock()
    bm = stub_bot_factory(meta=meta)
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is clone
    meta.get_instance.assert_not_called()


@pytest.mark.asyncio
async def test_build_registry_origin_uses_fresh_instance(stub_bot_factory):
    meta = _real_meta()
    shared = await meta.get_instance()
    base = shared
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is not base
    assert meta._instance is base  # singleton untouched
    assert bm._bots == {"agent": base}  # _bots untouched
    assert entry.bot.configure_calls == 1  # at_startup meta does not configure; the manager does
    assert bm.registry.get_metadata.called


@pytest.mark.asyncio
async def test_build_database_origin(stub_bot_factory):
    base = _Bot("dbagent")
    bm = stub_bot_factory(meta=None, bots={"dbagent": base})
    built = _Bot("dbagent")
    bm._rebuild_database_agent = AsyncMock(return_value=built)
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is built
    bm._rebuild_database_agent.assert_awaited_once_with("dbagent")
    assert bm._bots == {"dbagent": base}


@pytest.mark.asyncio
async def test_unbuildable_agent_returns_none_and_warns_once(stub_bot_factory, caplog):
    base = _Bot("orphan")
    bm = stub_bot_factory(meta=None)
    with caplog.at_level(logging.WARNING, logger="test.scoped"):
        assert await bm.lease_scoped_bot(base, _ctx()) is None
        assert await bm.lease_scoped_bot(base, _ctx(session="s2")) is None
    warnings = [r for r in caplog.records if "no scoped construction path" in r.getMessage()]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_build_failure_cleans_instance_and_raises(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("agent")
    built.post_login = AsyncMock(side_effect=RuntimeError("boom"))
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())
    assert built.cleaned == 1
    # reservation is released: a retry reserves again instead of hanging
    meta.get_instance = AsyncMock(return_value=_Bot("agent"))
    assert (await bm.lease_scoped_bot(base, _ctx())) is not None


@pytest.mark.asyncio
async def test_construction_failure_raises_build_error(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=ValueError("factory failed"))
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())


@pytest.mark.asyncio
async def test_renamed_instance_is_rejected(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("other")
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())
    assert built.cleaned == 1


@pytest.mark.asyncio
async def test_scoped_instance_gets_tenant_and_post_login(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)
    ctx = _ctx(tenant="acme")
    entry = await bm.lease_scoped_bot(base, ctx)
    assert entry.bot._tenant_id == "acme"
    assert entry.bot.post_login_calls == [ctx]
    # same scope -> same instance, one more lease; different user -> different instance
    again = await bm.lease_scoped_bot(base, ctx)
    assert again is entry and entry.leases == 2
    other = await bm.lease_scoped_bot(base, _ctx(user="u2", tenant="acme"))
    assert other.bot is not entry.bot


@pytest.mark.asyncio
async def test_concurrent_first_requests_build_once(stub_bot_factory):
    base = _Bot("agent")
    gate = asyncio.Event()
    built = []

    async def slow_build(**kw):
        await gate.wait()
        b = _Bot("agent")
        built.append(b)
        return b

    meta = _meta()
    meta.get_instance = slow_build
    bm = stub_bot_factory(meta=meta)
    t1 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    gate.set()
    e1, e2 = await asyncio.gather(t1, t2)
    assert len(built) == 1
    assert e1 is e2 and e1.leases == 2


@pytest.mark.asyncio
async def test_concurrent_waiters_get_build_error(stub_bot_factory):
    base = _Bot("agent")
    gate = asyncio.Event()

    async def failing(**kw):
        await gate.wait()
        raise ValueError("nope")

    meta = _meta()
    meta.get_instance = failing
    bm = stub_bot_factory(meta=meta)
    t1 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(t1, t2, return_exceptions=True)
    assert all(isinstance(r, ScopedBotBuildError) for r in results)


@pytest.mark.asyncio
async def test_per_user_cap_raises_when_all_leased(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, max_per_user=1)
    first = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    with pytest.raises(ScopedBotLimitError):
        await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(first)
    second = await bm.lease_scoped_bot(base, _ctx(session="s2"))  # evicts the idle first one
    assert second is not first and first.bot.cleaned == 1


@pytest.mark.asyncio
async def test_reload_retires_scoped_instances(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    busy = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    idle = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(idle)

    new_instance = _Bot("agent")
    bm._rebuild_registry_agent = AsyncMock(return_value=new_instance)
    bm._safe_cleanup = AsyncMock(return_value=True)
    await bm.reload_agent("agent")

    assert idle.bot.cleaned == 1  # idle one cleaned immediately
    assert busy.bot.cleaned == 0  # leased one deferred
    await bm.release_scoped_bot(busy)
    assert busy.bot.cleaned == 1
    await bm.release_scoped_bot(busy)
    assert busy.bot.cleaned == 1  # never twice
    rebuilt = await bm.lease_scoped_bot(new_instance, _ctx(session="s1"))
    assert rebuilt is not busy


@pytest.mark.asyncio
async def test_sweep_cleans_idle_unleased(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, idle_ttl=-1)  # everything unleased is immediately idle
    idle = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    held = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(idle)
    for entry in bm._scoped.reclaimable():  # what _cleanup_expired_bots does each pass
        await manager_module.cleanup_bot_instance(entry.bot, label="x")
    assert idle.bot.cleaned == 1 and held.bot.cleaned == 0


@pytest.mark.asyncio
async def test_shutdown_cleans_scoped_instances(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)  # _bots is empty: scoped cleanup must run before the early return
    e1 = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    e2 = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm._cleanup_all_bots(MagicMock())
    assert e1.bot.cleaned == 1 and e2.bot.cleaned == 1
    await bm.release_scoped_bot(e1)  # late release must not clean again
    assert e1.bot.cleaned == 1


@pytest.mark.asyncio
async def test_opt_out_class_and_setting_use_shared_path(stub_bot_factory, monkeypatch):
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)

    class OptOut(_Bot):
        scoped_instances = False

    assert await bm.lease_scoped_bot(OptOut("agent"), _ctx()) is None
    assert await bm.lease_scoped_bot(_Bot("agent"), _ctx(user="")) is None  # anonymous
    monkeypatch.setattr(manager_module, "AGENT_TALK_SCOPED_AGENTS", False)
    assert await bm.lease_scoped_bot(_Bot("agent"), _ctx()) is None
    meta.get_instance.assert_not_called()


@pytest.mark.asyncio
async def test_cancelled_build_cleans_half_built_instance(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("agent")
    started = asyncio.Event()

    async def hang(user_context):
        started.set()
        await asyncio.Event().wait()

    built.post_login = hang
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    task = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert built.cleaned == 1
