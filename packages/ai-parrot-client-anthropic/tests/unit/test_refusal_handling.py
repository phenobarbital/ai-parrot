"""Offline refused-response contracts for ask, invoke and streaming."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from parrot.clients.anthropic import AnthropicClient
from parrot.exceptions import InvokeError, ResponseRefusedError
from parrot.models.responses import AIMessage


REFUSED: dict[str, Any] = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-fable-5-2",
    "content": [],
    "stop_reason": "refusal",
    "stop_details": {"type": "refusal", "category": "cyber", "explanation": "declined"},
    "usage": {"input_tokens": 10, "output_tokens": 0},
}


class ParsedAnswer(BaseModel):
    """Minimal structured-result promise for parser bypass assertions."""

    answer: str


def _response(data: dict[str, Any] = REFUSED) -> SimpleNamespace:
    """Build an SDK-shaped message object for an offline test."""
    details = data.get("stop_details")
    return SimpleNamespace(
        stop_reason=data.get("stop_reason"),
        stop_details=SimpleNamespace(**details) if details is not None else None,
        model=data.get("model"),
        content=[SimpleNamespace(**block) for block in data.get("content", [])],
        usage=SimpleNamespace(**data["usage"]),
        model_dump=MagicMock(return_value=data),
    )


def _make_client(response: SimpleNamespace) -> tuple[AnthropicClient, SimpleNamespace]:
    """Create a client whose backend returns one mocked SDK response."""
    client = AnthropicClient(api_key="test-key")
    client.logger = MagicMock()
    messages = SimpleNamespace(create=AsyncMock(return_value=response))
    sdk_client = SimpleNamespace(beta=None, messages=messages)
    client._backend = MagicMock()
    client._backend.build_client = AsyncMock(return_value=sdk_client)
    client._backend.translate_model = lambda model: model
    return client, sdk_client


def test_refusal_details_from_object_and_dict() -> None:
    """Object and dump extraction agree, including absent details."""
    response = _response()
    expected = {"category": "cyber", "explanation": "declined"}

    assert AnthropicClient._refusal_details(response) == expected
    assert AnthropicClient._refusal_details(REFUSED) == expected
    assert AnthropicClient._refusal_details({"stop_reason": "refusal", "stop_details": None}) == {
        "category": None,
        "explanation": None,
    }
    assert AnthropicClient._refusal_details({"stop_reason": "refusal"}) == {
        "category": None,
        "explanation": None,
    }
    assert AnthropicClient._refusal_details(SimpleNamespace(stop_reason="refusal", stop_details=None)) == {
        "category": None,
        "explanation": None,
    }
    assert AnthropicClient._refusal_details(SimpleNamespace(stop_reason="refusal")) == {
        "category": None,
        "explanation": None,
    }
    assert AnthropicClient._refusal_details({"stop_reason": "end_turn"}) is None


@pytest.mark.asyncio
async def test_ask_refusal_sets_metadata() -> None:
    """A plain ask returns a flagged message and one warning."""
    client, sdk_client = _make_client(_response())

    result = await client.ask("unsafe request")

    assert isinstance(result, AIMessage)
    assert result.stop_reason == "refusal"
    assert result.metadata["refusal"] == {"category": "cyber", "explanation": "declined"}
    assert sdk_client.messages.create.await_count == 1
    assert client.logger.warning.call_count == 1
    assert client.logger.warning.call_args.args[1:] == ("claude-sonnet-4-5", "cyber")

    normal_response = _response(
        {
            **REFUSED,
            "content": [{"type": "text", "text": "allowed"}],
            "stop_reason": "end_turn",
            "stop_details": None,
        }
    )
    normal_client, _ = _make_client(normal_response)
    normal_result = await normal_client.ask("safe request")

    assert normal_result.metadata.get("refusal") is None
    assert normal_client.logger.warning.call_count == 0


@pytest.mark.asyncio
async def test_ask_structured_refusal_raises() -> None:
    """A refusal never reaches structured output parsing."""
    client, _ = _make_client(_response())
    client._parse_structured_output = AsyncMock()

    with pytest.raises(ResponseRefusedError) as raised:
        await client.ask("unsafe request", structured_output=ParsedAnswer)

    assert isinstance(raised.value, InvokeError)
    assert raised.value.category == "cyber"
    assert raised.value.explanation == "declined"
    assert raised.value.model == "claude-sonnet-4-5"
    client._parse_structured_output.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("output_type", [None, ParsedAnswer])
async def test_invoke_refusal_raises(output_type: type[BaseModel] | None) -> None:
    """Invoke preserves ResponseRefusedError instead of wrapping it."""
    client, _ = _make_client(_response())
    await client._ensure_client()
    client._parse_structured_output = AsyncMock()

    with pytest.raises(ResponseRefusedError) as raised:
        await client.invoke("unsafe request", output_type=output_type)

    assert isinstance(raised.value, InvokeError)
    assert raised.value.category == "cyber"
    assert raised.value.explanation == "declined"
    assert raised.value.model == "claude-haiku-4-5-20251001"
    client._parse_structured_output.assert_not_awaited()


class _FakeStream:
    """Minimal async Anthropic stream context manager returning a final message."""

    def __init__(self, final_message: SimpleNamespace) -> None:
        self._final_message = final_message

    async def __aenter__(self) -> "_FakeStream":
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    @property
    def text_stream(self) -> Any:
        async def chunks() -> Any:
            if False:
                yield ""

        return chunks()

    async def get_final_message(self) -> SimpleNamespace:
        return self._final_message


@pytest.mark.asyncio
async def test_ask_stream_refusal_no_retry() -> None:
    """A refused stream ends after one request with a flagged AIMessage."""
    response = _response()
    client, sdk_client = _make_client(response)
    sdk_client.messages.stream = MagicMock(return_value=_FakeStream(response))

    stream_items = [item async for item in client.ask_stream("unsafe request")]

    assert len(stream_items) == 1
    final_message = stream_items[0]
    assert isinstance(final_message, AIMessage)
    assert final_message.stop_reason == "refusal"
    assert final_message.metadata["refusal"] == {"category": "cyber", "explanation": "declined"}
    assert sdk_client.messages.stream.call_count == 1
    assert client.logger.warning.call_count == 1
