"""FEAT-770: OpenAI reasoning models need ``max_completion_tokens`` and their default temperature.

Covers ``OpenAIBaseClient._adapt_completion_params`` and that every ``OpenAIClient`` chat path
reaches the SDK through the ``_chat_completion`` funnel with adapted kwargs.
"""

import io
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.clients.openai import OpenAIClient
from parrot.clients.openai_base import OpenAIBaseClient


class _WireCaptured(Exception):
    """Raised by the fake SDK after recording the request kwargs."""


def _fake_sdk(captured: list[dict[str, Any]], *, raise_after: bool) -> MagicMock:
    """Build a fake ``AsyncOpenAI`` whose create/parse record their kwargs."""
    response = MagicMock()
    choice = MagicMock()
    choice.message.content = "OK"
    choice.message.tool_calls = None
    choice.message.function_call = None
    choice.finish_reason = "stop"
    response.choices = [choice]
    response.id = "chatcmpl-1"
    response.model = "gpt-5.4-mini"
    response.usage = MagicMock(prompt_tokens=3, completion_tokens=1, total_tokens=4)

    async def _record(**kwargs: Any) -> Any:
        captured.append(kwargs)
        if raise_after:
            raise _WireCaptured()
        return response

    sdk = MagicMock()
    sdk.chat.completions.create = AsyncMock(side_effect=_record)
    sdk.chat.completions.parse = AsyncMock(side_effect=_record)
    return sdk


async def _client(sdk: MagicMock) -> OpenAIClient:
    """An ``OpenAIClient`` whose per-loop SDK client is ``sdk``."""
    client = OpenAIClient(api_key="fake-key")
    client.get_client = AsyncMock(return_value=sdk)
    await client._ensure_client()
    return client


# ---------------------------------------------------------------- hook unit tests


def test_adapt_renames_and_drops_temperature_for_gpt5() -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params("gpt-5.4-mini", {"max_tokens": 512, "temperature": 0.0, "tools": []})
    assert out == {"max_completion_tokens": 512, "tools": []}


@pytest.mark.parametrize("model", ["o3-mini", "o4-mini", "o1", "GPT-5.4"])
def test_adapt_drops_temperature_for_reasoning_prefixes(model: str) -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params(model, {"max_tokens": 10, "temperature": 0.2})
    assert "temperature" not in out
    assert out["max_completion_tokens"] == 10


def test_adapt_keeps_temperature_for_gpt41() -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params("gpt-4.1", {"max_tokens": 256, "temperature": 0.3})
    assert out == {"max_completion_tokens": 256, "temperature": 0.3}


def test_adapt_prefix_match_is_not_substring() -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params("gpt-4o-mini", {"temperature": 0.3})
    assert out == {"temperature": 0.3}


def test_adapt_is_inert_on_base_client() -> None:
    client = OpenAIBaseClient(api_key="x", base_url="http://localhost:1/v1")
    kwargs = {"max_tokens": 512, "temperature": 0.0}
    assert client._adapt_completion_params("gpt-5.4-mini", kwargs) == kwargs


def test_adapt_does_not_mutate_input() -> None:
    client = OpenAIClient(api_key="fake-key")
    kwargs = {"max_tokens": 512, "temperature": 0.0}
    client._adapt_completion_params("gpt-5.4-mini", kwargs)
    assert kwargs == {"max_tokens": 512, "temperature": 0.0}


def test_adapt_drops_none_max_tokens() -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params("gpt-4.1", {"max_tokens": None})
    assert "max_tokens" not in out and "max_completion_tokens" not in out


def test_adapt_explicit_max_completion_tokens_wins() -> None:
    client = OpenAIClient(api_key="fake-key")
    out = client._adapt_completion_params("gpt-4.1", {"max_tokens": 10, "max_completion_tokens": 99})
    assert out == {"max_completion_tokens": 99}


# ---------------------------------------------------------------- wire tests

_FUNCTION_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "to_json",
        "description": "Serialize a value to JSON.",
        "parameters": {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]},
    },
}


@pytest.mark.parametrize(
    ("model", "extra", "expected"),
    [
        ("gpt-5.6", {"tools": [{"type": "web_search_preview"}, _FUNCTION_TOOL]}, {"reasoning_effort": "none"}),
        ("gpt-5.6", {"tools": [_FUNCTION_TOOL], "reasoning_effort": "high"}, {"reasoning_effort": "high"}),
        ("gpt-5.6", {"tools": [_FUNCTION_TOOL], "reasoning_effort": None}, {"reasoning_effort": None}),
        ("gpt-5.6", {}, {}),
        ("gpt-5.6", {"tools": None}, {}),
        ("gpt-5.6", {"tools": []}, {}),
        ("gpt-5.6", {"tools": [{"type": "web_search_preview"}]}, {}),
        ("gpt-5.4", {"tools": [_FUNCTION_TOOL]}, {}),
        ("gpt-5.6-sol", {"tools": [_FUNCTION_TOOL]}, {}),
        ("gpt-5.6-terra", {"tools": [_FUNCTION_TOOL]}, {}),
        ("gpt-5.6-luna", {"tools": [_FUNCTION_TOOL]}, {}),
    ],
)
def test_gpt56_function_defaults(model: str, extra: dict[str, Any], expected: dict[str, Any]) -> None:
    """Check exact model and tool matching and preserve the original request."""
    client = OpenAIClient(api_key="fake-key")
    kwargs: dict[str, Any] = {"max_tokens": 128, "temperature": 0.4, **extra}
    original = dict(kwargs)
    out = client._adapt_completion_params(model, kwargs)
    assert {key: value for key, value in out.items() if key == "reasoning_effort"} == expected
    assert out["max_completion_tokens"] == 128
    assert "max_tokens" not in out and "temperature" not in out
    assert kwargs == original
    # A fallback retry reuses the same dict for another model: nothing may leak into it.
    fallback = client._adapt_completion_params("gpt-5.4-nano", kwargs)
    assert fallback.get("reasoning_effort") == original.get("reasoning_effort")
    assert ("reasoning_effort" in fallback) == ("reasoning_effort" in original)
    assert kwargs == original


def test_gpt56_function_default_is_inert_on_base_client() -> None:
    client = OpenAIBaseClient(api_key="x", base_url="http://localhost:1/v1")
    kwargs = {"tools": [_FUNCTION_TOOL]}
    assert client._adapt_completion_params("gpt-5.6", kwargs) == {"tools": [_FUNCTION_TOOL]}


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_gpt56_function_wire(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    """Validate the first GPT-5.6 chat request before any tool execution."""
    captured: list[dict[str, Any]] = []
    sdk = _fake_sdk(captured, raise_after=True)
    client = await _client(sdk)
    monkeypatch.setattr(client, "_current_request_tools", MagicMock(return_value={"to_json": object()}))
    monkeypatch.setattr(client, "_prepare_tools", MagicMock(return_value=[_FUNCTION_TOOL]))
    request: dict[str, Any] = {
        "prompt": "Say OK.",
        "model": "gpt-5.6",
        "use_tools": True,
        "max_tokens": 128,
        "temperature": 0.4,
    }
    with pytest.raises(_WireCaptured):
        if stream:
            await anext(client.ask_stream(**request))
        else:
            await client.ask(**request)
    assert sdk.chat.completions.create.await_count == 1
    assert sdk.chat.completions.parse.await_count == 0
    wire = captured[0]
    assert wire["model"] == "gpt-5.6"
    assert wire["tools"] == [_FUNCTION_TOOL]
    assert wire["reasoning_effort"] == "none"
    assert wire["max_completion_tokens"] == 128
    assert "max_tokens" not in wire
    assert "temperature" not in wire
    assert wire.get("stream", False) is stream


@pytest.mark.asyncio
async def test_ask_default_model_payload() -> None:
    captured: list[dict[str, Any]] = []
    client = await _client(_fake_sdk(captured, raise_after=True))
    with pytest.raises(_WireCaptured):
        await client.ask(prompt="Say OK.", max_tokens=128, temperature=0.4)
    assert captured, "SDK was never called"
    wire = captured[0]
    assert wire["model"] == "gpt-5.4-mini"
    assert "max_tokens" not in wire
    assert wire["max_completion_tokens"] == 128
    assert "temperature" not in wire


@pytest.mark.asyncio
async def test_invoke_gpt5_drops_temperature() -> None:
    captured: list[dict[str, Any]] = []
    client = await _client(_fake_sdk(captured, raise_after=True))
    with pytest.raises(Exception):
        await client.invoke("Say OK.", model="gpt-5.4-mini", max_tokens=64)
    assert captured, "SDK was never called"
    wire = captured[0]
    assert "temperature" not in wire
    assert "max_tokens" not in wire
    assert wire["max_completion_tokens"] == 64


@pytest.mark.asyncio
async def test_ask_to_image_routes_through_funnel() -> None:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="PNG")
    captured: list[dict[str, Any]] = []
    client = await _client(_fake_sdk(captured, raise_after=True))
    with pytest.raises(_WireCaptured):
        await client.ask_to_image(prompt="What is this?", image=buf.getvalue(), max_tokens=32, temperature=0.5)
    assert captured, "SDK was never called"
    wire = captured[0]
    assert wire["model"] == "gpt-5.4-mini"
    assert "max_tokens" not in wire
    assert wire["max_completion_tokens"] == 32
    assert "temperature" not in wire
