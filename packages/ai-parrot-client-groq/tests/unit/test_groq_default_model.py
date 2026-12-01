"""GroqClient model resolution: explicit > configured ``self.model`` > ``_default_model``.

FEAT-896 / issue:9e15f2e959fe — the hardcoded ``llama-3.3-70b-versatile`` default
returned 404 from Groq and ignored the model the client was configured with.
"""

from __future__ import annotations

from typing import Any

import pytest
from unittest.mock import AsyncMock, MagicMock

from parrot.clients.groq import GroqClient
from parrot.clients.groq.models import GroqModel

DEFAULT_MODEL = "openai/gpt-oss-120b"
RETIRED_MODEL = "llama-3.3-70b-versatile"


def _usage(prompt: int = 3, completion: int = 2) -> MagicMock:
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


def _response(model: str = DEFAULT_MODEL) -> MagicMock:
    choice = MagicMock()
    choice.message.content = "ok"
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    resp = MagicMock()
    resp.choices = [choice]
    resp.usage = _usage()
    resp.model = model
    resp.model_dump.return_value = {
        "model": model,
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
    }
    return resp


class _Stream:
    """Async-iterable returned by the mocked ``create(stream=True)``."""

    def __init__(self) -> None:
        chunk = MagicMock()
        choice = MagicMock()
        choice.delta.content = "ok"
        choice.delta.tool_calls = None
        choice.finish_reason = "stop"
        chunk.choices = [choice]
        chunk.usage = _usage()
        self._chunks = [chunk]

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for chunk in self._chunks:
            yield chunk


async def _make_client(**client_kwargs: Any) -> tuple[GroqClient, MagicMock]:
    """GroqClient whose SDK ``create()`` returns a stream for stream=True, a response otherwise."""

    async def _create(**kwargs: Any) -> Any:
        return _Stream() if kwargs.get("stream") else _response()

    client = GroqClient(api_key="fake_key", **client_kwargs)
    client.logger = MagicMock()
    sdk = MagicMock()
    sdk.chat.completions.create = AsyncMock(side_effect=_create)
    client.get_client = AsyncMock(return_value=sdk)
    await client._ensure_client()
    return client, sdk


def _sent_model(sdk: MagicMock) -> Any:
    return sdk.chat.completions.create.await_args.kwargs["model"]


@pytest.mark.asyncio
async def test_ask_defaults_to_class_default_model() -> None:
    client, sdk = await _make_client()
    await client.ask("hi")
    assert _sent_model(sdk) == DEFAULT_MODEL


@pytest.mark.asyncio
async def test_ask_uses_configured_model() -> None:
    client, sdk = await _make_client(model="qwen/qwen3-32b")
    await client.ask("hi")
    assert _sent_model(sdk) == "qwen/qwen3-32b"


@pytest.mark.asyncio
async def test_ask_explicit_model_wins_and_enum_unwrapped() -> None:
    client, sdk = await _make_client(model="qwen/qwen3-32b")
    await client.ask("hi", model=GroqModel.OPENAI_GPT_OSS_20B)
    assert _sent_model(sdk) == "openai/gpt-oss-20b"


@pytest.mark.asyncio
async def test_ask_explicit_none_resolves() -> None:
    client, sdk = await _make_client()
    await client.ask("hi", model=None)
    assert _sent_model(sdk) == DEFAULT_MODEL
    assert _sent_model(sdk) != RETIRED_MODEL


@pytest.mark.asyncio
async def test_ask_stream_and_summarize_default_model() -> None:
    client, sdk = await _make_client()
    items = [item async for item in client.ask_stream("hi", model=None)]
    assert items, "ask_stream yielded nothing"
    assert _sent_model(sdk) == DEFAULT_MODEL

    await client.summarize_text("some long text")
    assert _sent_model(sdk) == DEFAULT_MODEL

    configured, configured_sdk = await _make_client(model="qwen/qwen3-32b")
    _ = [item async for item in configured.ask_stream("hi")]
    assert _sent_model(configured_sdk) == "qwen/qwen3-32b"
    await configured.summarize_text("text", model=GroqModel.OPENAI_GPT_OSS_20B)
    assert _sent_model(configured_sdk) == "openai/gpt-oss-20b"


def test_class_attribute_is_not_the_retired_model() -> None:
    assert GroqClient.model is None
    assert GroqClient._default_model == DEFAULT_MODEL
    assert GroqClient(api_key="fake_key").model is None
