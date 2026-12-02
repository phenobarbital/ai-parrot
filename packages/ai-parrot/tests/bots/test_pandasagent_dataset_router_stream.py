"""Streaming request preparation (FEAT-931). Provider calls are mocked."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, AsyncIterator, ClassVar, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import BaseModel

from parrot.bots.base import BaseBot, RequestToolPreparation
from parrot.bots.data import DataRouteDecision, DataToolRoute, PandasAgent
from parrot.bots.guardrails.base import (
    Guardrail,
    GuardrailAction,
    GuardrailContext,
    GuardrailResult,
    GuardrailStage,
)
from parrot.clients.base import AbstractClient
from parrot.clients.google.client import GoogleGenAIClient
from parrot.memory import InMemoryConversation
from parrot.models import AIMessage, CompletionUsage, StructuredOutputConfig
from parrot.models.outputs import OutputMode


class _Payload(BaseModel):
    """Structured-output type used by the request-preparation tests."""

    value: str


class _RecordingClient(AbstractClient):
    """Minimal async client that records streaming kwargs and yields two chunks."""

    client_type = "recording"
    supported_models = ["stub"]

    def __init__(self) -> None:
        super().__init__(model="stub")
        self.calls: List[Dict[str, Any]] = []

    async def get_client(self) -> "_RecordingClient":
        """Return this in-memory client."""
        return self

    async def _ensure_client(self) -> "_RecordingClient":
        """Avoid creating a provider client in tests."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Satisfy the abstract client contract without making a provider call."""
        return self._message(prompt)

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Record the request and yield deterministic text chunks."""
        self.calls.append({"prompt": prompt, **kwargs})
        yield "first"
        yield "second"

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> Any:
        """Satisfy the abstract client contract."""
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Satisfy the abstract client contract."""
        raise NotImplementedError

    @staticmethod
    def _message(prompt: str) -> AIMessage:
        """Build a deterministic response for the unused non-streaming method."""
        return AIMessage(
            input=prompt,
            output="",
            response="",
            model="stub",
            provider="recording",
            usage=CompletionUsage(),
        )


class _RouterStreamingClient(_RecordingClient):
    """Offline streaming client that supplies deterministic router decisions."""

    supports_enforced_request_tools = True

    def __init__(self, decision: Optional[DataRouteDecision] = None) -> None:
        super().__init__()
        self.decision = decision or DataRouteDecision(route=DataToolRoute.CONVERSATIONAL, reason="test")
        self.invoke_calls: List[Dict[str, Any]] = []
        self.block_after_first = False
        self.stream_completed = False
        self.release_stream = asyncio.Event()

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Record a request and optionally hold completion after the first chunk."""
        self.calls.append({"prompt": prompt, **kwargs})
        yield "first"
        if self.block_after_first:
            await self.release_stream.wait()
        self.stream_completed = True
        yield "second"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Record the router classification request and return its configured decision."""
        self.invoke_calls.append({"prompt": prompt, **kwargs})
        return SimpleNamespace(output=self.decision)


class _UnsupportedRouterStreamingClient(_RouterStreamingClient):
    """Router test double that cannot enforce request-local tools."""

    supports_enforced_request_tools = False


class _BlockDeferredTools(Guardrail):
    """Deny deferred tool calls before the underlying callable can run."""

    name = "block_deferred_tools"
    stages: ClassVar[set] = {GuardrailStage.TOOL_CALL}
    priority = 10
    on_error = "fail_closed"

    async def check(self, content: str, ctx: GuardrailContext) -> GuardrailResult:
        """Return a deterministic tool-call denial."""
        return GuardrailResult(
            action=GuardrailAction.BLOCK,
            reason="blocked",
            report={"message": "Deferred tool denied."},
        )


def _router_agent(client: AbstractClient, *, dataset_router: bool = True) -> PandasAgent:
    """Build an offline PandasAgent wired to a request-recording client."""
    agent = PandasAgent(
        name="RouterStreamAgent",
        df=pd.DataFrame({"month": ["2026-11"], "sales": [125000]}),
        generate_eda=False,
        dataset_router=dataset_router,
        injection_detection=False,
    )
    agent._llm = client
    agent.sync_tools(client)
    return agent


def _google_stream_response(*, text: str = "", function_calls: Optional[List[Any]] = None) -> SimpleNamespace:
    """Build the Gemini streaming response shape consumed by the client loop."""
    parts = [
        SimpleNamespace(function_call=call, text=None, thought=False, thought_signature=None)
        for call in function_calls or []
    ]
    if text:
        parts.append(SimpleNamespace(function_call=None, text=text, thought=False, thought_signature=None))
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(parts=parts),
                finish_reason=SimpleNamespace(name="STOP"),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=10,
            candidates_token_count=5,
            total_token_count=15,
            thoughts_token_count=0,
        ),
        text=text,
    )


@pytest.fixture
def bot_and_client() -> tuple[BaseBot, _RecordingClient]:
    """Build a plain BaseBot with an offline recording client and real memory."""
    client = _RecordingClient()
    bot = BaseBot(name="stream-preparation-probe", llm="google:stub", injection_detection=False)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()
    return bot, client


async def _drain(stream: AsyncIterator[Any]) -> List[Any]:
    """Collect every item emitted by a bot stream."""
    return [chunk async for chunk in stream]


@pytest.mark.asyncio
async def test_default_stream_preparation_is_noop(bot_and_client: tuple[BaseBot, _RecordingClient]) -> None:
    """The default hook preserves client options, chunks, and history persistence."""
    bot, client = bot_and_client
    structured_output = StructuredOutputConfig(output_type=_Payload)

    chunks = await _drain(
        bot.ask_stream(
            "question",
            user_id="user",
            session_id="session",
            use_tools=False,
            structured_output=structured_output,
            use_vector_context=False,
        )
    )

    call = client.calls[-1]
    assert [chunk for chunk in chunks if isinstance(chunk, str)] == ["first", "second"]
    assert call["use_tools"] is False
    assert call["structured_output"] is structured_output
    assert "tools" not in call
    history = await bot.conversation_memory.get_history("user", "session", chatbot_id=bot.memory_key_id)
    assert history is not None
    assert history.turns[-1].assistant_response == "firstsecond"


@pytest.mark.asyncio
async def test_default_hook_returns_caller_options(bot_and_client: tuple[BaseBot, _RecordingClient]) -> None:
    """The default hook returns the caller's options without request overlays."""
    bot, client = bot_and_client
    structured_output = StructuredOutputConfig(output_type=_Payload)

    preparation = await bot._prepare_stream_request(
        "question",
        llm=client,
        rendered_history=["history"],
        output_mode=OutputMode.DEFAULT,
        use_tools=False,
        structured_output=structured_output,
    )

    assert preparation == RequestToolPreparation(use_tools=False, structured_output=structured_output)
    assert preparation.request_tools is None
    assert preparation.prompt_addition is None


@pytest.mark.asyncio
async def test_hook_result_drives_client_kwargs(bot_and_client: tuple[BaseBot, _RecordingClient]) -> None:
    """A hook controls tools, prompt text, structured output, and the effective client."""
    primary, _ = bot_and_client
    override = _RecordingClient()
    order: List[str] = []
    request_tool = object()
    structured_output = StructuredOutputConfig(output_type=_Payload)

    class PreparedBot(BaseBot):
        """Expose a deterministic request-specific preparation decision."""

        async def _prepare_stream_request(self, question: str, **kwargs: Any) -> RequestToolPreparation:
            """Disable shared tools and add a request-only tool and prompt tail."""
            del question
            order.append("hook")
            assert kwargs["llm"] is override
            return RequestToolPreparation(
                use_tools=False,
                structured_output=structured_output,
                request_tools=[request_tool],
                prompt_addition="\nROUTED DATASET",
            )

        async def create_system_prompt(self, **kwargs: Any) -> str:
            """Record the tool switch observed by prompt construction."""
            order.append("prompt")
            assert kwargs["tools_enabled"] is False
            return "BASE PROMPT"

    bot = PreparedBot(name=primary.name, llm="google:stub", injection_detection=False)
    bot._llm = primary._llm
    chunks = await _drain(
        bot.ask_stream(
            "question",
            use_tools=True,
            structured_output=StructuredOutputConfig(output_type=_Payload),
            use_vector_context=False,
            llm=override,
        )
    )

    assert [chunk for chunk in chunks if isinstance(chunk, str)] == ["first", "second"]
    assert order == ["hook", "prompt"]
    call = override.calls[-1]
    assert call["use_tools"] is False
    assert call["tools"] == [request_tool]
    assert call["structured_output"] is structured_output
    assert call["system_prompt"] == "BASE PROMPT\nROUTED DATASET"


@pytest.mark.asyncio
@pytest.mark.parametrize("route", list(DataToolRoute))
async def test_prepare_routed_request_returns_request_tool_preparation(route: DataToolRoute) -> None:
    """ask() and ask_stream() share one RequestToolPreparation; its route is the DataToolRoute member."""
    client = _RouterStreamingClient()
    agent = _router_agent(client)
    agent._route_data_tools = AsyncMock(return_value=DataRouteDecision(route=route, reason="test"))
    options: Dict[str, Any] = {
        "rendered_history": None,
        "output_mode": OutputMode.DEFAULT,
        "use_tools": True,
        "structured_output": None,
    }

    prepared = await agent._prepare_routed_request("question", client=client, **options)

    assert type(prepared) is RequestToolPreparation
    assert prepared.route is route
    assert prepared.use_tools is (route is not DataToolRoute.CONVERSATIONAL)
    assert (prepared.request_tools is not None) is (route is DataToolRoute.DATA_ANALYSIS)

    agent._prepare_routed_request = AsyncMock(return_value=prepared)
    assert await agent._prepare_stream_request("question", llm=client, **options) is prepared
    agent._prepare_routed_request.assert_awaited_once_with("question", client=client, **options)


@pytest.mark.asyncio
async def test_router_streaming_public_entrypoint() -> None:
    """The inherited stream entrypoint applies every route without buffering the provider stream."""
    client = _RouterStreamingClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    client.block_after_first = True
    agent = _router_agent(client)

    stream = agent.ask_stream("total sales by month", use_conversation_history=False, use_vector_context=False)
    assert await anext(stream) == "first"
    analytical_call = client.calls[-1]
    assert client.stream_completed is False
    assert analytical_call["use_tools"] is True
    names = {tool.name for tool in analytical_call["tools"]}
    assert "python_repl_pandas" in names
    assert any(name.startswith("dataset_") or name == "list_datasets" for name in names)
    client.release_stream.set()
    await _drain(stream)

    classifier_calls = len(client.invoke_calls)
    await _drain(agent.ask_stream("hello", use_conversation_history=False, use_vector_context=False))
    greeting_call = client.calls[-1]
    assert greeting_call["use_tools"] is False
    assert "tools" not in greeting_call
    assert len(client.invoke_calls) == classifier_calls

    client.decision = DataRouteDecision(route=DataToolRoute.NON_DATA_TOOLS, reason="glossary")
    await _drain(agent.ask_stream("define EBITDA", use_conversation_history=False, use_vector_context=False))
    non_data_call = client.calls[-1]
    assert non_data_call["use_tools"] is True
    assert "tools" not in non_data_call
    assert len(client.invoke_calls) == classifier_calls + 1


@pytest.mark.asyncio
async def test_router_streaming_respects_caller_tool_disable() -> None:
    """Caller tool disable skips classification and preserves explicit structured output."""
    client = _RouterStreamingClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="unused"))
    agent = _router_agent(client)
    structured_output = StructuredOutputConfig(output_type=_Payload)

    await _drain(
        agent.ask_stream(
            "total sales by month",
            use_tools=False,
            structured_output=structured_output,
            use_conversation_history=False,
            use_vector_context=False,
        )
    )

    call = client.calls[-1]
    assert call["use_tools"] is False
    assert call["structured_output"] is structured_output
    assert "tools" not in call
    assert client.invoke_calls == []


@pytest.mark.asyncio
async def test_router_streaming_rejects_unsupported_client() -> None:
    """Router-enabled streaming rejects configured and per-call unsupported clients before dispatch."""
    configured = _UnsupportedRouterStreamingClient()
    configured_agent = _router_agent(configured)
    with pytest.raises(ValueError, match="requires an LLM client with enforced request tools"):
        await _drain(configured_agent.ask_stream("hello", use_conversation_history=False, use_vector_context=False))
    assert configured.calls == []
    assert configured.invoke_calls == []

    primary = _RouterStreamingClient()
    override = _UnsupportedRouterStreamingClient()
    override_agent = _router_agent(primary)
    with pytest.raises(ValueError, match="requires an LLM client with enforced request tools"):
        await _drain(
            override_agent.ask_stream(
                "hello",
                llm=override,
                use_conversation_history=False,
                use_vector_context=False,
            )
        )
    assert primary.calls == []
    assert override.calls == []
    assert override.invoke_calls == []


@pytest.mark.asyncio
async def test_router_disabled_pandas_agent_stream_is_unchanged() -> None:
    """A router-disabled PandasAgent preserves BaseBot stream kwargs without request overlays."""
    client = _RouterStreamingClient()
    agent = _router_agent(client, dataset_router=False)
    structured_output = StructuredOutputConfig(output_type=_Payload)

    await _drain(
        agent.ask_stream(
            "hello",
            use_tools=False,
            structured_output=structured_output,
            use_conversation_history=False,
            use_vector_context=False,
        )
    )

    call = client.calls[-1]
    assert call["use_tools"] is False
    assert call["structured_output"] is structured_output
    assert "tools" not in call
    assert client.invoke_calls == []


@pytest.mark.asyncio
async def test_pandas_agent_deferred_tool_policy_denial_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stream tool request is denied by TOOL_CALL policy before the deferred callable runs."""
    client = GoogleGenAIClient(api_key="fake", model="gemini-2.5-flash")
    agent = _router_agent(client)
    agent._route_data_tools = AsyncMock(
        return_value=DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis")
    )
    python_tool = next(tool for tool in agent._collect_deferred_data_tools() if tool.name == "python_repl_pandas")
    python_execute = AsyncMock(side_effect=AssertionError("python tool body must not run"))
    monkeypatch.setattr(python_tool, "_execute", python_execute)
    agent.tool_manager._tool_call_pipeline.add(_BlockDeferredTools())

    function_call = SimpleNamespace(id="python", name=python_tool.name, args={})

    async def _tool_turn() -> AsyncIterator[SimpleNamespace]:
        """Yield a function-call-only streaming turn."""
        yield _google_stream_response(function_calls=[function_call])

    async def _final_turn() -> AsyncIterator[SimpleNamespace]:
        """Yield the post-denial final response."""
        yield _google_stream_response(text="The deferred tool was denied.")

    chat = MagicMock()
    chat.send_message_stream = AsyncMock(side_effect=[_tool_turn(), _final_turn()])
    sdk = MagicMock()
    sdk.aio.chats.create = MagicMock(return_value=chat)
    client.get_client = AsyncMock(return_value=sdk)

    chunks = await _drain(
        agent.ask_stream(
            "total sales by month",
            use_conversation_history=False,
            use_vector_context=False,
        )
    )

    python_execute.assert_not_awaited()
    assert "The deferred tool was denied." in chunks
    assert chat.send_message_stream.await_count == 2
