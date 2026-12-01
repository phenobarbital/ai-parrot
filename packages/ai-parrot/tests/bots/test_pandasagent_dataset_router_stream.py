"""Streaming request preparation (FEAT-931). Provider calls are mocked."""

from __future__ import annotations

from typing import Any, AsyncIterator, Dict, List, Optional

import pytest
from pydantic import BaseModel

from parrot.bots.base import BaseBot, RequestToolPreparation
from parrot.clients.base import AbstractClient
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

