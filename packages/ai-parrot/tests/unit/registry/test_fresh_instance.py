"""FEAT-969 M1/M2: UserContext.tenant, scoped settings, BotMetadata.get_instance(fresh=True)."""
from pathlib import Path

import pytest

from parrot.auth.context import UserContext
from parrot.bots.abstract import AbstractBot
from parrot.registry.registry import AgentKind, BotMetadata, RemoteAgentNotInstantiable


class _DummyBot(AbstractBot):
    """Minimal AbstractBot subclass: skips the real ``__init__`` (no LLM, no DB)."""

    def __init__(self, name: str = "dummy", **kwargs):
        self.name = name
        self.received = kwargs

    async def ask(self, *a, **kw): ...
    async def ask_stream(self, *a, **kw): ...
    async def conversation(self, *a, **kw): ...
    async def invoke(self, *a, **kw): ...


def _metadata(**overrides) -> BotMetadata:
    params = dict(
        name="dummy",
        factory=_DummyBot,
        module_path="test",
        file_path=Path("/tmp/test.py"),
        singleton=True,
        at_startup=True,  # avoids instance.configure()
    )
    params.update(overrides)
    return BotMetadata(**params)


@pytest.mark.asyncio
async def test_fresh_instance_bypasses_and_keeps_singleton():
    meta = _metadata()
    shared = await meta.get_instance()
    assert meta._instance is shared
    assert await meta.get_instance() is shared

    fresh = await meta.get_instance(fresh=True)
    assert fresh is not shared
    assert meta._instance is shared
    assert "fresh" not in fresh.received
    assert await meta.get_instance() is shared


@pytest.mark.asyncio
async def test_fresh_instance_does_not_populate_singleton():
    meta = _metadata()
    fresh = await meta.get_instance(fresh=True)
    assert meta._instance is None
    shared = await meta.get_instance()
    assert shared is not fresh


@pytest.mark.asyncio
async def test_fresh_instance_remote_agent_raises():
    meta = _metadata(factory=None, kind=AgentKind.A2A, endpoint="http://x", singleton=False, at_startup=False)
    with pytest.raises(RemoteAgentNotInstantiable):
        await meta.get_instance(fresh=True)


def test_user_context_tenant_defaults_none():
    ctx = UserContext("http", "u1", "Name", "a@b.c", "s1", {"k": 1})
    assert ctx.tenant is None
    assert ctx.metadata == {"k": 1}
    assert UserContext("http", "u1", tenant="acme").tenant == "acme"


def test_scoped_defaults():
    from parrot import conf

    assert AbstractBot.scoped_instances is True
    assert conf.AGENT_TALK_SCOPED_AGENTS is True
    assert conf.AGENT_TALK_SCOPED_IDLE_TTL == 1800
    assert conf.AGENT_TALK_SCOPED_MAX_PER_USER == 8
