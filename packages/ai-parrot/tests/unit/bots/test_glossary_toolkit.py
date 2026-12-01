"""Tests for GlossaryToolkit and bot-side gap recording (FEAT-917, TASK-5797)."""

import asyncio
import logging

import pytest

from parrot.bots.mixins.glossary import GlossaryMixin
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.toolkit import GlossaryToolkit
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.tools.manager import ToolManager


class _ToolManager:
    def __init__(self):
        self.tools = []

    def register_tool(self, tool):
        self.tools.append(tool)


class FakeBase:
    name = "bot1"

    def __init__(self, agents_dir):
        self._agents_dir = agents_dir
        self.logger = logging.getLogger("fake")
        self.tool_manager = _ToolManager()

    async def create_system_prompt(self, *args, **kwargs):
        return "BASE"

    async def ask(self, question, **kwargs):
        return await self.create_system_prompt()


class Bot(GlossaryMixin, FakeBase):
    glossary_record_gaps = True


@pytest.fixture
async def shared(tmp_path):
    service = GlossaryService.from_dir(tmp_path / "_glossary", layer="shared", read_only=False)
    await service.add_term(
        GlossaryTerm(name="Sábana", definition="Weekly report.", body="Consolidated by store.", aliases=["sheet"])
    )
    return tmp_path, service


@pytest.mark.parametrize("ref", ["term:sabana", "Sábana", "sheet"])
async def test_define_term_reads_body_for_id_name_and_alias(shared, ref):
    _, service = shared
    view = GlossaryView([("shared", service.plane_dir)], refresh_seconds=0)
    output = await GlossaryToolkit(lambda: view).define_term(ref)
    assert "Sábana (term:sabana)" in output
    assert "Aliases: sheet" in output
    assert "Meaning: Weekly report." in output
    assert "Consolidated by store." in output

    unknown = await GlossaryToolkit(lambda: view).define_term("nope")
    assert unknown == "Unknown term: nope"


async def test_tool_registered_once_and_gap_recorded(shared):
    agents, service = shared
    bot = Bot(agents)

    await bot.ask("send la sabana to TROC")
    await bot.ask("la sabana again")

    assert [tool.name for tool in bot.tool_manager.tools].count("define_term") == 1
    await asyncio.gather(*bot.__dict__.get("_glossary_gap_tasks", set()))
    assert [gap.token for gap in await service.list_gaps()] == ["TROC"]


async def test_no_shared_plane_no_gap(tmp_path):
    bot = Bot(tmp_path)

    await bot.ask("ask TROC")

    assert not (tmp_path / "_glossary").exists()


async def test_define_term_reads_a_plane_curated_with_the_default_layer(tmp_path):
    """``wikitoolkit glossary --dir`` compiles banks as "repo"; the view's layer must win."""
    plane = tmp_path / "_glossary"
    await GlossaryService.from_dir(plane, read_only=False).add_term(GlossaryTerm(name="Lane", definition="A path."))
    view = GlossaryView([("shared", plane)], refresh_seconds=0)

    assert view.bank["entries"][0]["layer"] == "shared"
    assert "Meaning: A path." in await GlossaryToolkit(lambda: view).define_term("lane")


async def test_tool_registers_in_an_empty_real_tool_manager(shared):
    agents, _ = shared
    bot = Bot(agents)
    bot.tool_manager = ToolManager()

    await bot.ask("la sabana")

    assert bot.tool_manager.get_tool("define_term") is not None


class _NonBindingBase(FakeBase):
    """A base whose ``ask`` does not bind the request tenant (like ``PandasAgent.ask``)."""

    _tenant_id = "globex"

    async def ask(self, question, **kwargs):
        prompt = await self.create_system_prompt()
        tool = self.tool_manager.tools[0]
        return prompt, await tool._execute(term="sabana")


class _TenantBot(GlossaryMixin, _NonBindingBase):
    glossary_tenant_based = True


@pytest.mark.parametrize("tenant, expected", [("acme", "acme"), ("../bad", "shared")])
async def test_define_term_uses_the_tenant_of_the_call(tmp_path, tenant, expected):
    """The tool must never read another tenant's plane than the one the prompt was built from."""
    planes = {
        "acme": tmp_path / "_glossary" / "tenants" / "acme",
        "globex": tmp_path / "_glossary" / "tenants" / "globex",
        "shared": tmp_path / "_glossary",
    }
    for name, plane in planes.items():
        service = GlossaryService.from_dir(plane, read_only=False)
        await service.add_term(GlossaryTerm(name="Sábana", definition=f"definition of {name}"))

    prompt, answer = await _TenantBot(tmp_path).ask("la sabana", tenant=tenant)

    assert f"definition of {expected}" in prompt
    assert f"definition of {expected}" in str(answer)
    assert "definition of globex" not in str(answer)


class _StreamingBase(FakeBase):
    """Streams two chunks, each carrying what ``define_term`` answers at that step."""

    _tenant_id = "globex"

    async def ask_stream(self, question, **kwargs):
        for _ in range(2):
            yield str(await self.tool_manager.tools[0]._execute(term="sabana"))


class _StreamingBot(GlossaryMixin, _StreamingBase):
    glossary_tenant_based = True


async def test_stream_keeps_its_tenant_however_it_is_driven(tmp_path):
    """One task per chunk, and two interleaved streams, must never cross tenants."""
    for name in ("acme", "initech", "globex"):
        service = GlossaryService.from_dir(tmp_path / "_glossary" / "tenants" / name, read_only=False)
        await service.add_term(GlossaryTerm(name="Sábana", definition=f"definition of {name}"))
    bot = _StreamingBot(tmp_path)
    first = bot.ask_stream("la sabana", tenant="acme")
    second = bot.ask_stream("la sabana", tenant="initech")

    answers = []
    for stream in (first, second, first, second):
        answers.append(await asyncio.create_task(stream.__anext__()))
    await first.aclose()
    await second.aclose()

    for answer, expected in zip(answers, ("acme", "initech", "acme", "initech"), strict=True):
        assert f"definition of {expected}" in answer

    interleaved = bot.ask_stream("la sabana", tenant="acme")
    await interleaved.__anext__()
    # Abandoned without aclose: nothing of the call may stay bound in this context.
    assert "definition of globex" in str(await bot.tool_manager.tools[0]._execute(term="sabana"))
    await interleaved.aclose()


async def test_gaps_are_not_recorded_by_default(shared):
    agents, service = shared

    class DefaultBot(GlossaryMixin, FakeBase):
        pass

    bot = DefaultBot(agents)
    await bot.ask("send la sabana to TROC")
    await asyncio.gather(*bot.__dict__.get("_glossary_gap_tasks", set()))

    assert DefaultBot.glossary_record_gaps is False
    assert await service.list_gaps() == []
