"""FEAT-910 focused regression tests."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent
from parrot.bots.prompts.builder import PromptBuilder
from parrot.bots.prompts.segments import CacheableSegment
from parrot.memory import InMemoryConversation
from parrot.models.outputs import OutputMode
from parrot.models.responses import AIMessage, CompletionUsage
from parrot.observability.context import current_user_id
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.tenancy import (
    current_active_skill,
    enter_active_skill_scope,
    exit_active_skill_scope,
    set_active_skill,
)


class _RecordingClient:
    """Small async client seam that records model-facing requests."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def __aenter__(self) -> "_RecordingClient":
        """Enter the client context."""
        return self

    async def __aexit__(self, *_: object) -> bool:
        """Exit the client context without suppressing exceptions."""
        return False

    async def ask(self, prompt: str, **kwargs: object) -> AIMessage:
        """Record a non-streaming request and return a deterministic response."""
        self.calls.append({"method": "ask", "prompt": prompt, **kwargs})
        return self._message(prompt)

    async def ask_stream(self, prompt: str, **kwargs: object):
        """Record a streaming request and yield a deterministic response."""
        self.calls.append({"method": "ask_stream", "prompt": prompt, **kwargs})
        yield "ok"
        yield self._message(prompt)

    @staticmethod
    def _message(prompt: str) -> AIMessage:
        """Build the response shape consumed by bot entry points."""
        return AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        )


class _SkillBot(SkillRegistryMixin, BaseBot):
    """Use the actual mixin resolver dispatch with offline request seams."""

    enable_skill_registry = False


class _CountingResolver:
    """Return deterministic routing output while recording resolution order."""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def resolve(self, question: str) -> SimpleNamespace:
        """Produce the model text and routed tail for one request."""
        self.calls.append(question)
        return SimpleNamespace(question="model question", routed_context="<relevant_skills>ROUTED</relevant_skills>")


def _base_bot(client: _RecordingClient) -> BaseBot:
    """Create a BaseBot with a local memory store and recording client."""
    bot = BaseBot(name="skill-turn-probe", llm="google:gemini-2.5-flash", injection_detection=False)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()
    return bot


async def _capture_prompt(captured: list[dict[str, object]], **kwargs: object) -> str:
    """Capture prompt arguments while making tail placement directly observable."""
    captured.append(dict(kwargs))
    tail = kwargs.get("memory_context") or ""
    return f"ACTIVE SKILL\n{tail}"


@pytest.mark.asyncio
async def test_skill_turn_for_without_mixin(tmp_path: Path) -> None:
    """Plain bots retain their original model text and no routing tail."""
    del tmp_path
    question = "/sales show revenue"
    model_question, routed_context = await _base_bot(_RecordingClient())._skill_turn_for(question)

    assert model_question == question
    assert routed_context == ""


@pytest.mark.asyncio
async def test_skill_turn_for_fails_open(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Resolver failures fall open while cancellations still propagate."""
    del tmp_path
    bot = _base_bot(_RecordingClient())

    async def fail(_: str) -> SimpleNamespace:
        raise RuntimeError("resolver unavailable")

    async def cancel(_: str) -> SimpleNamespace:
        raise asyncio.CancelledError()

    bot._resolve_skill_turn = fail
    assert await bot._skill_turn_for("original") == ("original", "")
    assert "Skill resolution failed" in caplog.text

    bot._resolve_skill_turn = cancel
    with pytest.raises(asyncio.CancelledError):
        await bot._skill_turn_for("original")


@pytest.mark.asyncio
async def test_request_paths_resolve_once_and_keep_canonical_question(tmp_path: Path) -> None:
    """Ask and stream use stripped model input without changing retrieval input."""
    del tmp_path
    client = _RecordingClient()
    bot = _SkillBot(name="skill-turn-probe", llm="google:gemini-2.5-flash", injection_detection=False)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()
    resolver_calls: list[str] = []
    inputs: list[str] = []
    prompt_calls: list[dict[str, object]] = []
    bot.__dict__["_skill_turn_resolver"] = _CountingResolver(resolver_calls)

    async def input_pipeline(question: str, **_: object) -> SimpleNamespace:
        inputs.append(question)
        return SimpleNamespace(blocked=False, content=question, flag_reports={})

    async def vector_context(question: str, **_: object) -> tuple[str, dict[str, object]]:
        assert question == "/sales show revenue"
        return "", {}

    bot._run_input_pipeline = input_pipeline
    bot._build_vector_context = vector_context
    bot.create_system_prompt = lambda **kwargs: _capture_prompt(prompt_calls, **kwargs)

    await bot.ask(
        "/sales show revenue",
        user_id="u",
        session_id="s",
        use_vector_context=False,
        use_conversation_history=True,
        use_tools=False,
    )
    streamed = [
        item
        async for item in bot.ask_stream(
            "/sales show revenue",
            user_id="u",
            session_id="stream",
            use_vector_context=False,
            use_conversation_history=True,
            use_tools=False,
        )
    ]

    assert streamed
    assert resolver_calls == ["/sales show revenue", "/sales show revenue"]
    assert inputs == ["model question", "model question"]
    assert [call["prompt"] for call in client.calls] == ["model question", "model question"]
    assert all(call["memory_context"] == "<relevant_skills>ROUTED</relevant_skills>" for call in prompt_calls)
    for session_id in ("s", "stream"):
        history = await bot.conversation_memory.get_history("u", session_id, chatbot_id=bot.memory_key_id)
        assert history.turns[0].user_message == "/sales show revenue"
    assert all(
        call["system_prompt"].index("ACTIVE SKILL") < call["system_prompt"].index("<relevant_skills>ROUTED")
        for call in client.calls
    )


@pytest.mark.asyncio
async def test_data_agent_cleans_skill_after_early_failure(tmp_path: Path) -> None:
    """Data asks use the model text and restore state before prompt construction."""
    del tmp_path
    client = _RecordingClient()
    agent = PandasAgent(name="skill-data-probe", llm="google:gemini-2.5-flash", injection_detection=False)
    agent._llm = client
    prompt_calls: list[dict[str, object]] = []

    async def resolve(_: str) -> tuple[str, str]:
        return "model question", "<relevant_skills>ROUTED</relevant_skills>"

    agent._skill_turn_for = resolve
    agent.create_system_prompt = lambda **kwargs: _capture_prompt(prompt_calls, **kwargs)
    await agent.ask(
        "/sales show revenue",
        use_conversation_history=False,
        use_tools=False,
        return_structured=False,
    )
    assert client.calls[-1]["prompt"] == "model question"
    assert prompt_calls[-1]["memory_context"] == "<relevant_skills>ROUTED</relevant_skills>"

    async def fail_after_activation(_: str) -> tuple[str, str]:
        set_active_skill(SimpleNamespace(name="temporary"))
        raise RuntimeError("before prompt")

    agent._skill_turn_for = fail_after_activation

    outer_scope = enter_active_skill_scope()
    preset_skill = SimpleNamespace(name="preset")
    set_active_skill(preset_skill)
    try:
        with pytest.raises(RuntimeError, match="before prompt"):
            await agent.ask("/sales show revenue", use_conversation_history=False, use_tools=False)
        assert current_active_skill() is preset_skill
    finally:
        exit_active_skill_scope(outer_scope)
    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_data_agent_resets_request_state_on_invalid_tenant(tmp_path: Path) -> None:
    """A rejected tenant id must not leave the request ContextVars bound."""
    del tmp_path
    agent = PandasAgent(name="skill-data-probe", llm="google:gemini-2.5-flash", injection_detection=False)
    agent._llm = _RecordingClient()

    def reject(*_: object) -> None:
        raise ValueError("invalid tenant")

    agent._enter_skill_tenant = reject
    before = current_user_id.get()

    with pytest.raises(ValueError, match="invalid tenant"):
        await agent.ask("hello", user_id="tenant-probe", use_conversation_history=False, use_tools=False)

    assert current_user_id.get() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("output_mode", [OutputMode.TEXT, OutputMode.MSTEAMS, OutputMode.TABLE])
async def test_data_agent_appends_to_cached_prompt_segments(output_mode: OutputMode) -> None:
    """Output-mode text becomes whole segments, never one entry per character."""
    client = _RecordingClient()
    agent = PandasAgent(
        name="cached-data-probe", llm="google:gemini-2.5-flash", injection_detection=False, prompt_caching=True
    )
    agent._llm = client

    await agent.ask(
        "hello", output_mode=output_mode, use_conversation_history=False, use_tools=False, return_structured=False
    )

    system_prompt = client.calls[-1]["system_prompt"]
    assert isinstance(system_prompt, list)
    assert all(isinstance(segment, CacheableSegment) for segment in system_prompt)
    marker = {
        OutputMode.TEXT: "PLAIN TEXT RULES",
        OutputMode.MSTEAMS: "For MS Teams output",
        OutputMode.TABLE: "MARKDOWN FORMATTING RULES",
    }[output_mode]
    assert marker in system_prompt[-1].text


@pytest.mark.asyncio
async def test_invoke_keeps_cached_segments_with_memory_context() -> None:
    """invoke() appends memory as a segment instead of formatting the list into text."""
    client = _RecordingClient()
    bot = BaseBot(name="cached-invoke", llm="google:gemini-2.5-flash", injection_detection=False, prompt_caching=True)
    bot._llm = client
    bot.get_client = lambda: client
    bot._prompt_builder = PromptBuilder.default()

    async def memory(*_: object) -> tuple[str, None]:
        return "REMEMBERED", None

    bot._prepare_agent_memory = memory
    await bot.invoke("hello")

    system_prompt = client.calls[-1]["system_prompt"]
    assert isinstance(system_prompt, list)
    assert system_prompt[-1].text.strip() == "REMEMBERED"


def test_prompt_token_estimate_accepts_segments() -> None:
    """The compaction estimate counts a segment list like the equivalent string."""
    bot = _base_bot(_RecordingClient())
    segments = [CacheableSegment(text="alpha ", cacheable=True), CacheableSegment(text="beta", cacheable=False)]

    assert bot.estimate_prompt_tokens([], segments, "q") == bot.estimate_prompt_tokens([], "alpha beta", "q")


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["/skills", "/help"])
async def test_reserved_listing_short_circuits_without_calling_llm(command: str, tmp_path: Path) -> None:
    """/skills and /help return the listing directly on BaseBot.ask, ask_stream, and PandasAgent.ask."""
    from parrot.skills.file_registry import SkillFileRegistry
    from parrot.skills.models import SkillDefinition
    from parrot.skills.tenancy import SkillView

    registry = SkillFileRegistry(tmp_path)
    registry.add(
        SkillDefinition(
            name="pnl_contract_summary",
            description="Monthly P&L summary.",
            triggers=["/pnl_summary"],
            template_body="Run P&L checks.",
            token_count=4,
            file_path=tmp_path / "pnl_contract_summary" / "SKILL.md",
        )
    )
    view = SkillView(registry)
    expected = "Available skills:\n- /pnl_summary: Monthly P&L summary."

    # 1. BaseBot.ask() and BaseBot.ask_stream()
    client = _RecordingClient()
    bot = _SkillBot(name="skill-listing-bot", llm="google:gemini-2.5-flash", injection_detection=False)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()
    bot._global_view = view

    ask_reply = await bot.ask(command, user_id="u1", session_id="s1")
    assert ask_reply.output == expected
    assert ask_reply.response == expected
    assert ask_reply.metadata.get("skill_command") is True
    assert client.calls == []

    streamed = [item async for item in bot.ask_stream(command, user_id="u1", session_id="s1")]
    assert streamed[0] == expected
    assert isinstance(streamed[-1], AIMessage)
    assert streamed[-1].output == expected
    assert client.calls == []

    # 2. PandasAgent.ask()
    class _SkillPandasAgent(SkillRegistryMixin, PandasAgent):
        enable_skill_registry = False

    pandas_client = _RecordingClient()
    agent = _SkillPandasAgent(name="skill-listing-pandas", llm="google:gemini-2.5-flash", injection_detection=False)
    agent._llm = pandas_client
    agent._global_view = view

    pandas_reply = await agent.ask(command, user_id="u1", session_id="s1", use_conversation_history=False)
    assert pandas_reply.output == expected
    assert pandas_reply.response == expected
    assert pandas_reply.metadata.get("skill_command") is True
    assert pandas_client.calls == []
