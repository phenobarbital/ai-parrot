"""Offline opt-in fallback routing and serving-model contracts."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from anthropic.types.beta import BetaFallbackBlock

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.anthropic.models import ClaudeModel
from parrot.models.responses import AIMessage


def _bind_sdk(client: AnthropicClient, sdk: Any) -> None:
    """Configure a client to build an in-memory SDK fake."""
    client._backend.build_client = AsyncMock(return_value=sdk)
    client._backend.translate_model = lambda model: model
    client.logger = MagicMock()


def _response(content: list[dict[str, Any]]) -> SimpleNamespace:
    """Return an SDK-shaped response with object content and a configurable dump."""
    return SimpleNamespace(
        content=[SimpleNamespace(**block) for block in content],
        model="claude-sonnet-5",
        stop_reason="end_turn",
        model_dump=MagicMock(
            return_value={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5",
                "content": content,
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        ),
    )


class _FakeStream:
    """Minimal async stream context manager returning a final response."""

    def __init__(self, final_message: SimpleNamespace) -> None:
        self._final_message = final_message

    async def __aenter__(self) -> "_FakeStream":
        """Enter the stream context."""
        return self

    async def __aexit__(self, *args: Any) -> bool:
        """Exit the stream context without suppressing errors."""
        return False

    @property
    def text_stream(self) -> Any:
        """Return an empty async text iterator."""

        async def chunks() -> Any:
            if False:
                yield ""

        return chunks()

    async def get_final_message(self) -> SimpleNamespace:
        """Return the configured terminal SDK message."""
        return self._final_message


@pytest.mark.asyncio
async def test_fallbacks_off_by_default() -> None:
    """Default construction never decorates a request."""
    client = AnthropicClient(api_key="test-key")
    stable_messages = SimpleNamespace(create=AsyncMock(return_value="stable-response"))
    beta_messages = SimpleNamespace(create=AsyncMock())
    _bind_sdk(client, SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)))
    await client._ensure_client()
    payload = {"model": "claude-fable-5-2", "messages": []}

    assert client._apply_refusal_fallbacks(payload) is payload
    assert await client._sdk_create(payload) == "stable-response"
    assert payload == {"model": "claude-fable-5-2", "messages": []}
    stable_messages.create.assert_awaited_once_with(model="claude-fable-5-2", messages=[])
    beta_messages.create.assert_not_awaited()
    assert AnthropicClient("test-key", "https://api.anthropic.com", "direct")._refusal_fallbacks is None


@pytest.mark.asyncio
async def test_fallbacks_default_mode() -> None:
    """Eligible direct requests receive the default provider fallback mode."""
    client = AnthropicClient(api_key="test-key", refusal_fallbacks="default")
    stable_messages = SimpleNamespace(create=AsyncMock())
    beta_messages = SimpleNamespace(create=AsyncMock(return_value="beta-response"))
    _bind_sdk(client, SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)))
    await client._ensure_client()
    payload = {
        "model": "claude-fable-5-2",
        "messages": [],
        "betas": [AnthropicClient.REFUSAL_FALLBACK_BETA, "context-1m-2025-08-07"],
    }

    assert client._apply_refusal_fallbacks(payload) is payload
    assert payload == {
        "model": "claude-fable-5-2",
        "messages": [],
        "fallbacks": "default",
        "betas": [AnthropicClient.REFUSAL_FALLBACK_BETA, "context-1m-2025-08-07"],
    }
    assert await client._sdk_create(payload) == "beta-response"
    beta_messages.create.assert_awaited_once_with(**payload)
    stable_messages.create.assert_not_awaited()


def test_fallbacks_model_list() -> None:
    """Enum and string models become ordered model dictionaries."""
    client = AnthropicClient(
        api_key="test-key",
        refusal_fallbacks=[ClaudeModel.SONNET_5_5, "claude-opus-5"],
    )
    payload = {"model": "claude-fable-5-2", "messages": []}
    caller_payload = {"model": "claude-fable-5-2", "messages": [], "fallbacks": "default"}

    client._apply_refusal_fallbacks(payload)
    client._apply_refusal_fallbacks(caller_payload)

    assert payload["fallbacks"] == [{"model": "claude-sonnet-5-5"}, {"model": "claude-opus-5"}]
    assert payload["betas"] == [AnthropicClient.REFUSAL_FALLBACK_BETA]
    assert caller_payload == {"model": "claude-fable-5-2", "messages": [], "fallbacks": "default"}


def test_fallbacks_skipped_for_ineligible_model() -> None:
    """Haiku remains ineligible even with the option enabled."""
    client = AnthropicClient(api_key="test-key", refusal_fallbacks="default")
    payload = {"model": "claude-haiku-5-5", "messages": []}

    assert client._apply_refusal_fallbacks(payload) is payload
    assert payload == {"model": "claude-haiku-5-5", "messages": []}


@pytest.mark.parametrize(
    ("backend", "kwargs"),
    [("bedrock", {}), ("aws", {"aws_region": "us-east-1", "workspace_id": "workspace"})],
)
def test_fallbacks_ignored_on_bedrock_backend(
    backend: str, kwargs: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    """Unsupported backends warn once at construction and never decorate."""
    with caplog.at_level("WARNING"):
        client = AnthropicClient(api_key="test-key", backend=backend, refusal_fallbacks="default", **kwargs)

    payload = {"model": "claude-fable-5-2", "messages": []}
    warnings = [record for record in caplog.records if "refusal_fallbacks" in record.getMessage()]
    assert len(warnings) == 1
    assert client._apply_refusal_fallbacks(payload) is payload
    assert payload == {"model": "claude-fable-5-2", "messages": []}


@pytest.mark.asyncio
async def test_fallback_served_metadata() -> None:
    """Returned messages identify the last fallback's actual serving model."""
    response = _response(
        [
            {"type": "fallback", "from": {"model": "claude-fable-5-2"}, "to": {"model": "claude-opus-5"}},
            {"type": "fallback", "from_": {"model": "claude-opus-5"}, "to": {"model": "claude-sonnet-5"}},
            {"type": "text", "text": "Answer"},
        ]
    )
    client = AnthropicClient(api_key="test-key", refusal_fallbacks="default")
    beta_messages = SimpleNamespace(
        create=AsyncMock(return_value=response), stream=MagicMock(return_value=_FakeStream(response))
    )
    _bind_sdk(
        client,
        SimpleNamespace(messages=SimpleNamespace(create=AsyncMock()), beta=SimpleNamespace(messages=beta_messages)),
    )

    assert AnthropicClient._fallback_details({"content": []}) is None
    assert AnthropicClient._fallback_details(response) == {"from": "claude-opus-5", "to": "claude-sonnet-5"}

    asked = await client.ask("hello", model=ClaudeModel.FABLE_5_2, use_tools=False)
    streamed = [item async for item in client.ask_stream("hello", model=ClaudeModel.FABLE_5_2, use_tools=False)]

    assert isinstance(asked, AIMessage)
    assert asked.model == "claude-sonnet-5"
    assert asked.metadata["refusal_fallback"] == {"from": "claude-opus-5", "to": "claude-sonnet-5"}
    assert len(streamed) == 1
    assert streamed[0].model == "claude-sonnet-5"
    assert streamed[0].metadata["refusal_fallback"] == {"from": "claude-opus-5", "to": "claude-sonnet-5"}
    assert beta_messages.create.await_count == 1
    assert beta_messages.stream.call_count == 1

    batch_client = AnthropicClient(api_key="test-key", refusal_fallbacks="default")
    stable_batches = SimpleNamespace(create=AsyncMock(side_effect=RuntimeError("stop after capture")))
    _bind_sdk(batch_client, SimpleNamespace(messages=SimpleNamespace(batches=stable_batches), beta=None))
    batch_request = SimpleNamespace(
        custom_id="request-1",
        params={"model": "claude-fable-5-2", "messages": []},
    )

    with pytest.raises(RuntimeError, match="stop after capture"):
        await batch_client.batch_ask([batch_request])

    assert stable_batches.create.await_args.kwargs == {
        "requests": [{"custom_id": "request-1", "params": {"model": "claude-fable-5-2", "messages": []}}]
    }


def test_fallback_details_reads_real_sdk_blocks() -> None:
    """SDK blocks nest each hop's model id, both as objects and as dumped dicts."""
    block = BetaFallbackBlock.model_validate(
        {
            "type": "fallback",
            "from": {"model": "claude-fable-5-2"},
            "to": {"model": "claude-opus-5"},
            "trigger": {"type": "refusal", "category": "cyber"},
        }
    )
    expected = {"from": "claude-fable-5-2", "to": "claude-opus-5"}

    assert AnthropicClient._fallback_details(SimpleNamespace(content=[block])) == expected
    assert AnthropicClient._fallback_details({"content": [block.model_dump()]}) == expected
    assert AnthropicClient._fallback_details({"content": [block.model_dump(by_alias=True)]}) == expected


def test_replayed_fallback_blocks_use_the_wire_key() -> None:
    """A dumped fallback block is echoed with ``from``; other blocks are untouched."""
    block = BetaFallbackBlock.model_validate(
        {
            "type": "fallback",
            "from": {"model": "claude-fable-5-2"},
            "to": {"model": "claude-opus-5"},
            "trigger": {"type": "refusal"},
        }
    )
    text = {"type": "text", "text": "Answer"}

    replayed = AnthropicClient._replayable_content([block.model_dump(), text])

    assert replayed[0]["from"] == {"model": "claude-fable-5-2"}
    assert "from_" not in replayed[0]
    assert replayed[1] is text


@pytest.mark.asyncio
async def test_dispatch_leaves_the_caller_payload_undecorated() -> None:
    """A retry with an ineligible model must not inherit fallbacks or their beta flag."""
    client = AnthropicClient(api_key="test-key", refusal_fallbacks="default")
    beta = SimpleNamespace(create=AsyncMock())
    stable = SimpleNamespace(create=AsyncMock())
    _bind_sdk(client, SimpleNamespace(messages=stable, beta=SimpleNamespace(messages=beta)))
    await client._ensure_client()
    payload = {"model": "claude-fable-5-2", "messages": []}

    await client._sdk_create(payload)
    payload["model"] = "claude-sonnet-4-5"
    await client._sdk_create(payload)

    assert payload == {"model": "claude-sonnet-4-5", "messages": []}
    stable.create.assert_awaited_once_with(model="claude-sonnet-4-5", messages=[])


def test_refusal_fallbacks_rejects_a_bare_model_and_ignores_empty() -> None:
    """A string other than ``default`` is an error; an empty sequence disables the option."""
    with pytest.raises(ValueError, match="refusal_fallbacks"):
        AnthropicClient(api_key="test-key", refusal_fallbacks="claude-opus-5")
    assert AnthropicClient(api_key="test-key", refusal_fallbacks=[])._refusal_fallbacks is None
