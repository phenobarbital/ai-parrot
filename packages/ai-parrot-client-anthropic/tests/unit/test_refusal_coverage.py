"""Refusals and served fallbacks outside the three main calls (FEAT-911 ledger follow-ups)."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image
from pydantic import BaseModel

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.base import BatchRequest
from parrot.exceptions import ResponseRefusedError

STICKY_USAGE = {
    "input_tokens": 1,
    "output_tokens": 1,
    "iterations": [{"type": "fallback_message", "model": "claude-opus-5"}],
}


class _Answer(BaseModel):
    summary: str


def _client(*, stop_reason: str = "refusal", usage: dict[str, Any] | None = None) -> AnthropicClient:
    """Build a client whose SDK returns one canned response on both resources."""
    payload = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5",
        "content": [],
        "stop_reason": stop_reason,
        "stop_details": {"category": "cyber", "explanation": "no"} if stop_reason == "refusal" else None,
        "usage": usage or {"input_tokens": 1, "output_tokens": 1},
    }
    response = SimpleNamespace(
        content=[],
        stop_reason=stop_reason,
        stop_details=payload["stop_details"],
        usage=SimpleNamespace(**payload["usage"]),
        model_dump=MagicMock(side_effect=lambda: dict(payload)),
    )
    messages = SimpleNamespace(create=AsyncMock(return_value=response))
    client = AnthropicClient(api_key="test-key")
    client._backend.build_client = AsyncMock(
        return_value=SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))
    )
    client._backend.translate_model = lambda model: model
    client.logger = MagicMock()
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("summarize_text", ("text",)),
        ("translate_text", ("text", "es")),
        ("extract_key_points", ("text",)),
        ("analyze_sentiment", ("text",)),
    ],
)
async def test_plain_helpers_surface_a_refusal(method: str, args: tuple) -> None:
    """Plain helper calls annotate the refusal instead of returning a silent empty answer."""
    client = _client()

    message = await getattr(client, method)(*args)

    assert message.metadata["refusal"] == {"category": "cyber", "explanation": "no"}
    client.logger.warning.assert_called_once()


@pytest.mark.asyncio
async def test_resume_surfaces_a_refusal() -> None:
    """A resumed conversation annotates the refusal."""
    state = {"messages": [], "tool_call_id": "tool_1", "agent_name": "claude-sonnet-4-5"}

    message = await _client().resume("session", "answer", state)

    assert message.metadata["refusal"]["category"] == "cyber"


@pytest.mark.asyncio
async def test_structured_helpers_raise_on_refusal() -> None:
    """Calls that promise parsed output raise the typed error."""
    image = Image.new("RGB", (4, 4))

    with pytest.raises(ResponseRefusedError):
        await _client().ask_to_image("describe", image, structured_output=_Answer)
    with pytest.raises(ResponseRefusedError):
        await _client().analyze_sentiment("text", use_structured=True)
    with pytest.raises(ResponseRefusedError):
        await _client().analyze_product_review("text", "id", "name")


@pytest.mark.asyncio
async def test_fallback_without_a_block_is_reported_from_usage_iterations() -> None:
    """A turn the requested model never ran is detected from ``usage.iterations``."""
    expected = {"from": "claude-fable-5-2", "to": "claude-opus-5"}

    asked = await _client(stop_reason="end_turn", usage=STICKY_USAGE).ask(
        "hi", model="claude-fable-5-2", use_tools=False
    )
    invoker = _client(stop_reason="end_turn", usage=STICKY_USAGE)
    await invoker._ensure_client()
    invoked = await invoker.invoke("hi", model="claude-fable-5-2")

    assert asked.metadata["refusal_fallback"] == expected
    assert asked.model == "claude-opus-5"
    assert invoked.model == "claude-opus-5"
    assert AnthropicClient._fallback_details({"content": [], "usage": STICKY_USAGE}) is None


@pytest.mark.asyncio
async def test_batch_ask_warns_about_dropped_beta_params() -> None:
    """Dropping caller-supplied beta keys is logged."""

    class _Stop(Exception):
        pass

    client = _client()
    client._backend.build_client = AsyncMock(
        return_value=SimpleNamespace(
            messages=SimpleNamespace(batches=SimpleNamespace(create=AsyncMock(side_effect=_Stop)))
        )
    )
    request = BatchRequest(custom_id="a", params={"model": "claude-opus-5", "messages": [], "betas": ["x"]})

    with pytest.raises(_Stop):
        await client.batch_ask([request])

    client.logger.warning.assert_called_once()
    assert client.logger.warning.call_args.args[1] == "betas"
