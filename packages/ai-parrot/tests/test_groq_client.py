"""Smoke tests for GroqClient.ask() / ask_stream() with a mocked Groq SDK.

The SDK client is injected through ``get_client`` + ``_ensure_client()`` (the
supported mechanism): ``AsyncGroq`` is not a module attribute of
``parrot.clients.groq.client`` and ``AbstractClient.client`` is a read-only,
loop-local property (FEAT-896 / issue:9e15f2e959fe).
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.clients.groq import GroqClient
from parrot.models import AIMessage


def _mock_usage(prompt: int, completion: int) -> MagicMock:
    """Usage object with real ints (CompletionUsage validates its fields)."""
    usage = MagicMock()
    usage.prompt_tokens = prompt
    usage.completion_tokens = completion
    usage.total_tokens = prompt + completion
    usage.completion_time = None
    usage.prompt_time = None
    usage.queue_time = None
    usage.total_time = None
    usage.model_dump.return_value = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }
    return usage


async def _make_client(sdk: MagicMock) -> GroqClient:
    """Build a GroqClient whose per-loop SDK client is ``sdk``."""
    client = GroqClient(api_key="fake_key")
    client.logger = MagicMock()
    client.get_client = AsyncMock(return_value=sdk)
    await client._ensure_client()
    return client


@pytest.mark.asyncio
async def test_groq_ask():
    mock_choice = MagicMock()
    mock_choice.message.content = "Hello, Groq!"
    mock_choice.message.role = "assistant"
    mock_choice.message.function_call = None
    mock_choice.message.tool_calls = None
    mock_choice.finish_reason = "stop"

    mock_response = MagicMock()
    mock_response.choices = [mock_choice]
    mock_response.id = "msg_123"
    mock_response.model = "openai/gpt-oss-120b"
    mock_response.usage = _mock_usage(10, 5)
    # AIMessageFactory.from_groq() reads response.model_dump() for raw_response: give it a real dict.
    mock_response.model_dump.return_value = {
        "id": "msg_123",
        "model": "openai/gpt-oss-120b",
        "choices": [{"message": {"content": "Hello, Groq!"}, "finish_reason": "stop"}],
    }

    sdk = MagicMock()
    sdk.chat.completions.create = AsyncMock(return_value=mock_response)
    client = await _make_client(sdk)

    response = await client.ask(prompt="Hi")

    assert isinstance(response, AIMessage)
    assert response.output == "Hello, Groq!"
    assert response.usage.total_tokens == 15
    assert sdk.chat.completions.create.await_args.kwargs["model"] == "openai/gpt-oss-120b"


def mock_stream_chunk(text, finish_reason=None, usage=None):
    """Stream chunk with every field explicit (a bare MagicMock delta.tool_calls is truthy)."""
    chunk = MagicMock()
    choice = MagicMock()
    choice.delta.content = text
    choice.delta.tool_calls = None
    choice.finish_reason = finish_reason
    chunk.choices = [choice]
    chunk.usage = usage
    return chunk


class _Stream:
    """Async-iterable over a fixed chunk list (what the mocked create() returns)."""

    def __init__(self, chunks):
        self._chunks = list(chunks)

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for chunk in self._chunks:
            yield chunk


@pytest.mark.asyncio
async def test_groq_ask_stream():
    stream = _Stream(
        [
            mock_stream_chunk("Hello"),
            mock_stream_chunk(" Groq", finish_reason="stop"),
            MagicMock(choices=[], usage=_mock_usage(4, 2)),
        ]
    )
    sdk = MagicMock()
    sdk.chat.completions.create = AsyncMock(return_value=stream)
    client = await _make_client(sdk)

    chunks = []
    final = None
    async for chunk in client.ask_stream("Hi"):
        if isinstance(chunk, AIMessage):
            final = chunk
        else:
            chunks.append(chunk)

    assert "".join(chunks) == "Hello Groq"
    assert isinstance(final, AIMessage)
    assert final.output == "Hello Groq"
    assert final.usage.total_tokens == 6
    assert sdk.chat.completions.create.await_args.kwargs["model"] == "openai/gpt-oss-120b"
