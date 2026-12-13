"""Tests for GlossaryMixin (FEAT-917, TASK-5796)."""

import logging
import subprocess
import sys

import pytest

import parrot.knowledge.wiki.glossary.view as view_module
from parrot.bots.mixins.glossary import GlossaryMixin, _glossary_block
from parrot.bots.prompts.segments import CacheableSegment
from parrot.knowledge.wiki.glossary.bank import write_bank
from parrot.knowledge.wiki.glossary.models import AliasBank, BankEntry
from parrot.utils.helpers import RequestContext


def _bank(*entries):
    return AliasBank(version="1", entries=list(entries)).model_dump(mode="json")


def _e(tid, name, aliases, layer, definition=None):
    return BankEntry(
        term_id=tid, name=name, definition=definition or f"{name} ({layer}).", aliases=aliases, layer=layer
    )


def _write(plane_dir, *entries):
    plane_dir.mkdir(parents=True, exist_ok=True)
    write_bank(plane_dir, _bank(*entries))


class FakeBase:
    name = "bot1"

    def __init__(self, agents_dir):
        self._agents_dir = agents_dir
        self.logger = logging.getLogger("fake")
        self.prompts = []
        self.fail = False
        self.nested = None

    async def create_system_prompt(self, *args, **kwargs):
        return "BASE"

    async def _run(self):
        if self.nested is not None:
            other, question = self.nested
            await other.ask(question)
        self.prompts.append(await self.create_system_prompt())
        if self.fail:
            raise RuntimeError("base failed")
        return self.prompts[-1]

    async def ask(self, question, **kwargs):
        return await self._run()

    async def ask_stream(self, question, **kwargs):
        yield await self._run()

    async def invoke(self, question, **kwargs):
        # Mirrors BaseBot.invoke: invoke() delegates to ask() (HOTFIX-9c6ba3259c6a-2).
        return await self.ask(question, **kwargs)


class Bot(GlossaryMixin, FakeBase):
    pass


class ListBase(FakeBase):
    async def create_system_prompt(self, *args, **kwargs):
        return [CacheableSegment(text="BASE", cacheable=True)]


class ListBot(GlossaryMixin, ListBase):
    pass


@pytest.fixture
def agents(tmp_path):
    _write(
        tmp_path / "_glossary",
        _e("term:sabana", "Sábana", ["sabana"], "shared"),
        _e("term:kpi", "Price $name", ["kpi"], "shared", "Uses $name literally."),
    )
    _write(tmp_path / "bot1" / "glossary", _e("term:sabana", "Sábana", ["sabana"], "agent"))
    return tmp_path


async def _call(bot, method, question, **kwargs):
    if method == "ask_stream":
        return [chunk async for chunk in bot.ask_stream(question, **kwargs)][0]
    return await getattr(bot, method)(question, **kwargs)


@pytest.mark.parametrize("method", ["ask", "ask_stream", "invoke"])
async def test_mixin_injects_on_ask_stream_invoke(agents, method):
    bot = Bot(agents)
    prompt = await _call(bot, method, "send la sabana")
    assert prompt.startswith("BASE\n\n<glossary>")
    assert prompt.endswith("</glossary>")
    # Agent layer shadows the shared term of the same name.
    assert "Sábana (agent)." in prompt
    assert "Sábana (shared)." not in prompt
    assert _glossary_block.get() is None
    assert await _call(bot, method, "nothing here") == "BASE"


@pytest.mark.parametrize("method", ["ask", "ask_stream", "invoke"])
async def test_block_reset_when_base_raises(agents, method):
    bot = Bot(agents)
    bot.fail = True
    with pytest.raises(RuntimeError):
        await _call(bot, method, "la sabana")
    assert "<glossary>" in bot.prompts[-1]
    assert _glossary_block.get() is None


async def test_invoke_enters_glossary_once(agents, monkeypatch):
    """AC-9 (HOTFIX-9c6ba3259c6a-2): one _enter_glossary per invoke() call."""
    bot = Bot(agents)
    entries = []
    real_enter = bot._enter_glossary

    async def counting(question, ctx, tenant):
        entries.append(question)
        return await real_enter(question, ctx, tenant)

    monkeypatch.setattr(bot, "_enter_glossary", counting)
    prompt = await bot.invoke("send la sabana")
    assert entries == ["send la sabana"]
    assert "Sábana (agent)." in prompt
    assert _glossary_block.get() is None


async def test_nested_call_does_not_inherit_outer_block(agents):
    inner = Bot(agents)
    outer = Bot(agents)
    outer.nested = (inner, "nothing here")
    prompt = await outer.ask("la sabana")
    assert inner.prompts == ["BASE"]
    assert "Sábana (agent)." in prompt
    assert _glossary_block.get() is None


async def test_list_prompt_gets_uncacheable_segment(agents):
    prompt = await ListBot(agents).ask("la sabana")
    assert [segment.cacheable for segment in prompt] == [True, False]
    assert "<glossary>" in prompt[-1].text


async def test_literal_definitions(agents):
    assert "Uses $name literally." in await Bot(agents).ask("the kpi")


async def test_no_planes_and_disabled(agents, tmp_path):
    assert await Bot(tmp_path / "missing").ask("la sabana") == "BASE"
    bot = Bot(agents)
    bot.glossary_enabled = False
    assert await bot.ask("la sabana") == "BASE"


async def test_mixin_failure_is_silent(agents, caplog):
    (agents / "_glossary" / "bank.json").write_text("garbage")
    (agents / "bot1" / "glossary" / "bank.json").write_text("garbage")
    assert await Bot(agents).ask("la sabana") == "BASE"
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) <= 1


async def test_matching_error_logs_one_warning(agents, caplog, monkeypatch):
    def boom(self, text):
        raise OSError("unreadable")

    monkeypatch.setattr(view_module.GlossaryView, "resolve", boom)
    assert await Bot(agents).ask("la sabana") == "BASE"
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == ["glossary injection skipped"]


async def test_mixin_tenant_layers(agents, monkeypatch):
    _write(
        agents / "bot1" / "tenants" / "acme" / "glossary",
        _e("term:sabana", "Sábana", ["sabana"], "agent_tenant"),
    )
    _write(
        agents / "_glossary" / "tenants" / "acme",
        _e("term:sabana", "Sábana", ["sabana"], "shared_tenant"),
    )
    opened = []
    real_load_bank = view_module.load_bank

    def spy(plane_dir):
        opened.append(plane_dir)
        return real_load_bank(plane_dir)

    monkeypatch.setattr(view_module, "load_bank", spy)
    bot = Bot(agents)
    bot.glossary_tenant_based = True

    assert "Sábana (agent)." in await bot.ask("la sabana", tenant="other")
    assert "Sábana (agent)." in await bot.ask("la sabana", tenant="../bad")
    assert not any("acme" in path.parts for path in opened)

    prompt = await bot.ask("la sabana", tenant="acme")
    assert "Sábana (agent_tenant)." in prompt
    assert "Sábana (agent)." not in prompt
    ctx = RequestContext(tenant="acme")
    assert "Sábana (agent_tenant)." in await bot.ask("la sabana", ctx=ctx)


def test_lazy_export():
    code = (
        "import sys; import parrot.bots.mixins as m; "
        "before = 'parrot.bots.mixins.glossary' in sys.modules; "
        "from parrot.bots.mixins import GlossaryMixin; "
        "print('RESULT', before, GlossaryMixin.__name__)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == "RESULT False GlossaryMixin"
