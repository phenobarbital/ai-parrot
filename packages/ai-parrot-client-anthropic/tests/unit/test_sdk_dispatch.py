"""Offline endpoint routing and Message Batch payload contracts for FEAT-911."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from anthropic.types.messages import MessageBatchIndividualResponse

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.base import BatchRequest
from parrot.models.responses import AIMessage


class StopBatch(Exception):
    """Stop a batch test once its create request has been captured."""


@pytest.fixture
def client() -> AnthropicClient:
    """Return a client without creating a real SDK connection."""
    return AnthropicClient(api_key="test-key")


def _bind_sdk(client: AnthropicClient, sdk: Any) -> None:
    """Configure a client to build the supplied in-memory SDK fake."""
    client._backend.build_client = AsyncMock(return_value=sdk)
    client._backend.translate_model = lambda model: model
    client.logger = MagicMock()


def _message_response() -> MagicMock:
    """Return a minimal completed Anthropic Message response fake."""
    response = MagicMock()
    response.model_dump.return_value = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": "Answer"}],
        "model": "claude-sonnet-4-5",
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    return response


@pytest.mark.asyncio
async def test_sdk_create_uses_stable_resource_by_default(client: AnthropicClient) -> None:
    """An ordinary payload never touches beta Messages."""
    stable_messages = SimpleNamespace(create=AsyncMock(return_value="stable-response"))
    beta_messages = SimpleNamespace(create=AsyncMock())
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )
    await client._ensure_client()

    response = await client._sdk_create({"model": "claude-sonnet-4-5", "messages": []})

    assert response == "stable-response"
    stable_messages.create.assert_awaited_once_with(model="claude-sonnet-4-5", messages=[])
    beta_messages.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_sdk_create_routes_betas_to_beta_resource(client: AnthropicClient) -> None:
    """The context flag reaches beta Messages intact."""
    stable_messages = SimpleNamespace(create=AsyncMock())
    beta_messages = SimpleNamespace(create=AsyncMock(return_value="beta-response"))
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )
    await client._ensure_client()

    response = await client._sdk_create(
        {
            "model": "claude-sonnet-4-5",
            "messages": [],
            "betas": ["context-1m-2025-08-07"],
        }
    )

    assert response == "beta-response"
    beta_messages.create.assert_awaited_once_with(
        model="claude-sonnet-4-5",
        messages=[],
        betas=["context-1m-2025-08-07"],
    )
    stable_messages.create.assert_not_awaited()


def test_sdk_stream_routes_betas_to_beta_resource(client: AnthropicClient) -> None:
    """Stream dispatch selects the same resource without awaiting its context manager."""
    stable_messages = SimpleNamespace(stream=MagicMock())
    context_manager = MagicMock()
    beta_messages = SimpleNamespace(stream=MagicMock(return_value=context_manager))
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )

    async def select_stream() -> Any:
        await client._ensure_client()
        return client._sdk_stream(
            {
                "model": "claude-sonnet-4-5",
                "messages": [],
                "betas": ["context-1m-2025-08-07"],
            }
        )

    returned_context_manager = asyncio.run(select_stream())

    assert returned_context_manager is context_manager
    beta_messages.stream.assert_called_once_with(
        model="claude-sonnet-4-5",
        messages=[],
        betas=["context-1m-2025-08-07"],
    )
    stable_messages.stream.assert_not_called()


def test_sdk_stream_uses_stable_resource_by_default(client: AnthropicClient) -> None:
    """A stream without beta-only fields uses the stable context manager."""
    context_manager = MagicMock()
    stable_messages = SimpleNamespace(stream=MagicMock(return_value=context_manager))
    beta_messages = SimpleNamespace(stream=MagicMock())
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )

    async def select_stream() -> Any:
        await client._ensure_client()
        return client._sdk_stream({"model": "claude-sonnet-4-5", "messages": []})

    returned_context_manager = asyncio.run(select_stream())

    assert returned_context_manager is context_manager
    stable_messages.stream.assert_called_once_with(model="claude-sonnet-4-5", messages=[])
    beta_messages.stream.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_beta", [False, True], ids=["missing-beta", "beta-is-none"])
async def test_dispatch_drops_beta_keys_without_beta_namespace(client: AnthropicClient, has_beta: bool) -> None:
    """A beta-less SDK receives a clean stable payload and one warning."""
    stable_messages = SimpleNamespace(create=AsyncMock(return_value="stable-response"))
    sdk = SimpleNamespace(messages=stable_messages)
    if has_beta:
        sdk.beta = None
    _bind_sdk(client, sdk)
    await client._ensure_client()

    response = await client._sdk_create(
        {
            "model": "claude-sonnet-4-5",
            "messages": [],
            "betas": ["context-1m-2025-08-07"],
            "fallbacks": "default",
        }
    )

    assert response == "stable-response"
    stable_messages.create.assert_awaited_once_with(model="claude-sonnet-4-5", messages=[])
    client.logger.warning.assert_called_once()
    assert "betas, fallbacks" in client.logger.warning.call_args.args[1]


@pytest.mark.asyncio
async def test_sdk_create_routes_fallbacks_to_beta_resource(client: AnthropicClient) -> None:
    """A fallback-only payload is dispatched through beta Messages."""
    stable_messages = SimpleNamespace(create=AsyncMock())
    beta_messages = SimpleNamespace(create=AsyncMock(return_value="beta-response"))
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )
    await client._ensure_client()

    response = await client._sdk_create({"model": "claude-sonnet-4-5", "messages": [], "fallbacks": "default"})

    assert response == "beta-response"
    beta_messages.create.assert_awaited_once_with(
        model="claude-sonnet-4-5",
        messages=[],
        fallbacks="default",
    )
    stable_messages.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_sdk_create_drops_falsey_beta_keys(client: AnthropicClient) -> None:
    """Falsey beta-only values never leak to the stable endpoint."""
    stable_messages = SimpleNamespace(create=AsyncMock(return_value="stable-response"))
    beta_messages = SimpleNamespace(create=AsyncMock())
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )
    await client._ensure_client()

    await client._sdk_create({"model": "claude-sonnet-4-5", "messages": [], "betas": [], "fallbacks": None})

    stable_messages.create.assert_awaited_once_with(model="claude-sonnet-4-5", messages=[])
    beta_messages.create.assert_not_awaited()
    client.logger.warning.assert_called_once()


@pytest.mark.asyncio
async def test_ask_context_1m_uses_beta_create(client: AnthropicClient) -> None:
    """The public context_1m option reaches the beta Messages endpoint."""
    stable_messages = SimpleNamespace(create=AsyncMock())
    beta_messages = SimpleNamespace(create=AsyncMock(return_value=_message_response()))
    _bind_sdk(
        client,
        SimpleNamespace(messages=stable_messages, beta=SimpleNamespace(messages=beta_messages)),
    )

    response = await client.ask("hello", context_1m=True, use_tools=False)

    assert response.output == "Answer"
    assert beta_messages.create.await_args.kwargs["betas"] == ["context-1m-2025-08-07"]
    stable_messages.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_ask_context_1m_uses_beta_batches(client: AnthropicClient) -> None:
    """Batch beta flags are top-level and source params stay unchanged."""
    beta_batches = SimpleNamespace(create=AsyncMock(side_effect=StopBatch))
    stable_batches = SimpleNamespace(create=AsyncMock())
    _bind_sdk(
        client,
        SimpleNamespace(
            messages=SimpleNamespace(batches=stable_batches),
            beta=SimpleNamespace(messages=SimpleNamespace(batches=beta_batches)),
        ),
    )
    request = BatchRequest(
        custom_id="request-1",
        params={
            "model": "claude-sonnet-4-5",
            "messages": [],
            "betas": ["caller-beta"],
            "fallbacks": "default",
        },
    )
    source_params = dict(request.params)

    with pytest.raises(StopBatch):
        await client.batch_ask([request], context_1m=True)

    assert request.params == source_params
    batch_kwargs = beta_batches.create.await_args.kwargs
    assert batch_kwargs["betas"] == ["context-1m-2025-08-07"]
    assert batch_kwargs["requests"] == [
        {"custom_id": "request-1", "params": {"model": "claude-sonnet-4-5", "messages": []}}
    ]
    stable_batches.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_ask_without_beta_uses_stable_batches(client: AnthropicClient) -> None:
    """A beta-less SDK uses stable batches without per-request beta-only values."""
    stable_batches = SimpleNamespace(create=AsyncMock(side_effect=StopBatch))
    _bind_sdk(
        client,
        SimpleNamespace(messages=SimpleNamespace(batches=stable_batches), beta=None),
    )
    request = BatchRequest(
        custom_id="request-1",
        params={
            "model": "claude-sonnet-4-5",
            "messages": [],
            "betas": ["caller-beta"],
            "fallbacks": "default",
        },
    )
    source_params = dict(request.params)

    with pytest.raises(StopBatch):
        await client.batch_ask([request], context_1m=True)

    assert request.params == source_params
    stable_batches.create.assert_awaited_once_with(
        requests=[{"custom_id": "request-1", "params": {"model": "claude-sonnet-4-5", "messages": []}}]
    )
    # One warning for the dropped request params, one for the unavailable context_1m beta.
    assert client.logger.warning.call_count == 2


def _batch_line(custom_id: str, result: dict[str, Any]) -> MessageBatchIndividualResponse:
    """Build one results-file line with the SDK's own batch result type."""
    return MessageBatchIndividualResponse.model_validate({"custom_id": custom_id, "result": result})


def _succeeded(**message: Any) -> dict[str, Any]:
    """Return a succeeded batch result holding a minimal Message."""
    return {
        "type": "succeeded",
        "message": {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": "Answer"}],
            "model": "claude-opus-5",
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            **message,
        },
    }


async def _iterate(items: list[MessageBatchIndividualResponse]) -> Any:
    """Yield results the way the SDK's AsyncJSONLDecoder does."""
    for item in items:
        yield item


def _bind_ended_batch(client: AnthropicClient, lines: list[MessageBatchIndividualResponse]) -> SimpleNamespace:
    """Bind stable batches whose batch has ended and whose results are ``lines``."""
    batches = SimpleNamespace(
        create=AsyncMock(return_value=SimpleNamespace(id="msgbatch_1")),
        retrieve=AsyncMock(
            return_value=SimpleNamespace(processing_status="ended", results_url="https://results.invalid/msgbatch_1")
        ),
        results=AsyncMock(return_value=_iterate(lines)),
    )
    _bind_sdk(client, SimpleNamespace(messages=SimpleNamespace(batches=batches), beta=None))
    return batches


@pytest.mark.asyncio
async def test_batch_ask_reads_sdk_batch_results(client: AnthropicClient) -> None:
    """Succeeded lines become AIMessages; the other result types are returned as dicts."""
    batches = _bind_ended_batch(
        client,
        [
            _batch_line("request-1", _succeeded()),
            _batch_line(
                "request-2",
                {"type": "errored", "error": {"type": "error", "error": {"type": "api_error", "message": "boom"}}},
            ),
            _batch_line("request-3", {"type": "expired"}),
        ],
    )
    request = BatchRequest(custom_id="request-1", params={"model": "claude-opus-5", "messages": []})

    results = await client.batch_ask([request])

    batches.results.assert_awaited_once_with("msgbatch_1")
    assert len(results) == 3
    answer = results[0]
    assert isinstance(answer, AIMessage)
    assert answer.response == "Answer"
    assert answer.model == "claude-opus-5"
    assert answer.metadata["custom_id"] == "request-1"
    assert "refusal" not in answer.metadata
    assert results[1]["custom_id"] == "request-2"
    assert results[1]["result"]["type"] == "errored"
    assert results[2] == {"custom_id": "request-3", "result": {"type": "expired"}}
    assert client.logger.warning.call_count == 2


@pytest.mark.asyncio
async def test_batch_ask_annotates_refused_batch_results(client: AnthropicClient) -> None:
    """A refused succeeded line carries the same refusal metadata as ask()."""
    _bind_ended_batch(
        client,
        [
            _batch_line(
                "request-1",
                _succeeded(
                    content=[],
                    stop_reason="refusal",
                    stop_details={"type": "refusal", "category": "cyber", "explanation": "declined"},
                ),
            )
        ],
    )
    request = BatchRequest(custom_id="request-1", params={"model": "claude-opus-5", "messages": []})

    (result,) = await client.batch_ask([request])

    assert isinstance(result, AIMessage)
    assert result.metadata["custom_id"] == "request-1"
    assert result.metadata["refusal"] == {"category": "cyber", "explanation": "declined"}


@pytest.mark.asyncio
async def test_batch_ask_without_results_url_raises(client: AnthropicClient) -> None:
    """An ended batch without a results file still raises the documented RuntimeError."""
    batches = _bind_ended_batch(client, [])
    batches.retrieve.return_value = SimpleNamespace(processing_status="ended", results_url=None)
    request = BatchRequest(custom_id="request-1", params={"model": "claude-opus-5", "messages": []})

    with pytest.raises(RuntimeError, match="No results URL"):
        await client.batch_ask([request])

    batches.results.assert_not_awaited()
