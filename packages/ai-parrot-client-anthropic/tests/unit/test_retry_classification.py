"""FEAT-968 review: a retry_policy must not retry less than the SDK's own max_retries did."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import pytest

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.models import LLMRetryPolicy
from parrot.core.exceptions import BudgetError

_REQ = MagicMock(name="request")  # httpx is banned here; the SDK only reads attributes off it


def _status(cls: type, code: int) -> Exception:
    response = MagicMock(status_code=code, request=_REQ)
    response.headers = {}
    return cls("boom", response=response, body=None)


def _errors() -> list:
    return [
        anthropic.APIConnectionError(request=_REQ),
        anthropic.APITimeoutError(request=_REQ),
        _status(anthropic.InternalServerError, 500),
        _status(anthropic.InternalServerError, 502),
        _status(anthropic.InternalServerError, 504),
        _status(anthropic.APIStatusError, 408),
        _status(anthropic.APIStatusError, 409),
        _status(anthropic.RateLimitError, 429),
        _status(anthropic.APIStatusError, 529),
    ]


@pytest.fixture
def client() -> AnthropicClient:
    return AnthropicClient(api_key="test-key")


@pytest.mark.parametrize("error", _errors(), ids=lambda e: type(e).__name__ + str(getattr(e, "status_code", "")))
def test_sdk_retryable_errors_are_classified(client: AnthropicClient, error: Exception) -> None:
    assert client._is_retryable_error(error) is True


@pytest.mark.parametrize(
    "error",
    [_status(anthropic.BadRequestError, 400), _status(anthropic.AuthenticationError, 401), ValueError("x")],
)
def test_client_errors_are_not_retryable(client: AnthropicClient, error: Exception) -> None:
    assert client._is_retryable_error(error) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("error", _errors(), ids=lambda e: type(e).__name__ + str(getattr(e, "status_code", "")))
async def test_sdk_create_retries_under_policy(client: AnthropicClient, error: Exception) -> None:
    create = AsyncMock(side_effect=[error, "ok"])
    view = SimpleNamespace(messages=SimpleNamespace(create=create))
    sdk = MagicMock()
    sdk.with_options.return_value = view
    client._backend.build_client = AsyncMock(return_value=sdk)
    client._backend.translate_model = lambda model: model
    await client._ensure_client()
    client.retry_policy = LLMRetryPolicy(max_attempts=2, base_delay=0, jitter=False)
    with patch("asyncio.sleep", AsyncMock()):
        assert await client._sdk_create({"model": "claude-sonnet-4-5", "messages": []}) == "ok"
    assert create.await_count == 2
    sdk.with_options.assert_called_with(max_retries=0)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [BudgetError("b"), asyncio.CancelledError()])
async def test_sdk_create_never_retries_budget_or_cancel(client: AnthropicClient, error: BaseException) -> None:
    create = AsyncMock(side_effect=[error, "ok"])
    sdk = MagicMock()
    sdk.with_options.return_value = SimpleNamespace(messages=SimpleNamespace(create=create))
    client._backend.build_client = AsyncMock(return_value=sdk)
    client._backend.translate_model = lambda model: model
    await client._ensure_client()
    client.retry_policy = LLMRetryPolicy(max_attempts=3, base_delay=0, jitter=False)
    with pytest.raises(type(error)):
        await client._sdk_create({"model": "claude-sonnet-4-5", "messages": []})
    assert create.await_count == 1
