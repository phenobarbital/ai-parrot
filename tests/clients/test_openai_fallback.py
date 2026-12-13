import pytest
from openai import RateLimitError, APIError, BadRequestError
from parrot.clients.openai import OpenAIClient


def _make_openai_client(**attrs):
    """Create a minimal OpenAIClient instance for testing."""
    client = OpenAIClient.__new__(OpenAIClient)
    for key, value in attrs.items():
        setattr(client, key, value)
    return client


class TestOpenAIFallbackModel:
    def test_fallback_model_default(self):
        """_fallback_model defaults to gpt-5.4-nano."""
        client = _make_openai_client()
        assert client._fallback_model == "gpt-5.4-nano"


class TestOpenAIIsCapacityError:
    def test_detects_rate_limit_string(self):
        client = _make_openai_client()
        error = Exception("429 Rate limit exceeded")
        assert client._is_capacity_error(error) is True

    def test_detects_503_string(self):
        client = _make_openai_client()
        error = Exception("503 Service Unavailable")
        assert client._is_capacity_error(error) is True

    def test_detects_openai_rate_limit_error(self):
        """Detects openai.RateLimitError instances."""
        client = _make_openai_client()
        error = RateLimitError.__new__(RateLimitError)
        # RateLimitError may not have a clean __str__, so test isinstance path
        assert client._is_capacity_error(error) is True

    def test_detects_api_error_502(self):
        """Detects APIError with status_code 502."""
        client = _make_openai_client()
        error = APIError.__new__(APIError)
        error.status_code = 502
        assert client._is_capacity_error(error) is True

    def test_detects_api_error_503(self):
        """Detects APIError with status_code 503."""
        client = _make_openai_client()
        error = APIError.__new__(APIError)
        error.status_code = 503
        assert client._is_capacity_error(error) is True

    def test_no_capacity_error_on_api_error_400(self):
        """APIError with status 400 is NOT a capacity error."""
        client = _make_openai_client()
        error = APIError.__new__(APIError)
        error.status_code = 400
        assert client._is_capacity_error(error) is False

    def test_no_capacity_error_on_auth(self):
        client = _make_openai_client()
        error = Exception("401 Unauthorized - Invalid API key")
        assert client._is_capacity_error(error) is False

    def test_no_capacity_error_on_bad_request(self):
        client = _make_openai_client()
        error = Exception("400 Bad Request - Invalid parameters")
        assert client._is_capacity_error(error) is False

    def test_no_capacity_error_on_not_found(self):
        client = _make_openai_client()
        error = Exception("404 Not Found")
        assert client._is_capacity_error(error) is False


class TestOpenAIShouldUseFallback:
    def test_returns_true_on_capacity_error(self):
        client = _make_openai_client()
        error = Exception("429 Rate limit exceeded")
        assert client._should_use_fallback("gpt-4.1", error) is True

    def test_returns_false_when_same_model(self):
        client = _make_openai_client()
        error = Exception("429 Rate limit exceeded")
        assert client._should_use_fallback(client._fallback_model, error) is False

    def test_returns_false_on_auth_error(self):
        client = _make_openai_client()
        error = Exception("401 Unauthorized")
        assert client._should_use_fallback("gpt-4.1", error) is False


def test_openai_retry_strategy_default_and_policy():
    """No policy → today's stop/wait; policy → derived values; single_attempt still wins."""
    from tenacity import wait_combine, wait_exponential
    from parrot.clients.models import LLMRetryPolicy

    client = _make_openai_client()
    stop, wait = client._retry_strategy()
    assert stop.max_attempt_number == 3
    assert isinstance(wait, wait_exponential)
    assert (wait.multiplier, wait.min, wait.max) == (1, 2, 10)

    client = _make_openai_client(
        retry_policy=LLMRetryPolicy(max_attempts=5, base_delay=0.5, max_delay=8, backoff_factor=3, jitter=False)
    )
    stop, wait = client._retry_strategy()
    assert stop.max_attempt_number == 5
    assert isinstance(wait, wait_exponential)
    assert (wait.multiplier, wait.exp_base, wait.max) == (0.5, 3, 8)

    client = _make_openai_client(retry_policy=LLMRetryPolicy(max_attempts=2, base_delay=0.5))
    stop, wait = client._retry_strategy()
    assert stop.max_attempt_number == 2
    assert isinstance(wait, wait_combine)



class _RecordingSDK:
    """OpenAI-shaped double: records ``with_options`` and fails every ``create`` with a capacity error."""

    def __init__(self):
        from unittest.mock import AsyncMock, MagicMock

        self.with_options_calls = []
        self.chat = MagicMock()
        self.chat.completions.create = AsyncMock(side_effect=_rate_limit_error())
        self.chat.completions.parse = self.chat.completions.create

    def with_options(self, **kwargs):
        self.with_options_calls.append(kwargs)
        return self


def _rate_limit_error():
    from unittest.mock import MagicMock

    response = MagicMock(status_code=429)  # httpx is banned here; the SDK only reads attributes off it
    response.headers = {}
    return RateLimitError("rate limited", response=response, body=None)


def _bound_openai(sdk, **attrs):
    import asyncio
    import weakref

    from parrot.clients.base import _LoopClientEntry

    client = OpenAIClient(api_key="k")
    for key, value in attrs.items():
        setattr(client, key, value)
    loop = asyncio.get_running_loop()
    client._clients_by_loop[id(loop)] = _LoopClientEntry(client=sdk, loop_ref=weakref.ref(loop), metadata={})
    return client


@pytest.mark.asyncio
async def test_openai_unbudgeted_funnel_no_sdk_retries_under_policy():
    """Policy → SDK view with ``max_retries=0`` and the policy bounds the attempts; no policy → SDK untouched."""
    from unittest.mock import AsyncMock, patch

    from parrot.clients.models import LLMRetryPolicy

    sdk = _RecordingSDK()
    client = _bound_openai(sdk, retry_policy=LLMRetryPolicy(max_attempts=3, base_delay=0, jitter=False))
    with patch("asyncio.sleep", AsyncMock()), pytest.raises(RateLimitError):
        await client._chat_completion(model="gpt-4.1", messages=[], use_tools=True)
    assert sdk.with_options_calls == [{"max_retries": 0}]
    assert sdk.chat.completions.create.await_count == 3

    sdk = _RecordingSDK()
    client = _bound_openai(sdk)
    with patch("asyncio.sleep", AsyncMock()), pytest.raises(RateLimitError):
        await client._chat_completion(model="gpt-4.1", messages=[], use_tools=True)
    assert sdk.with_options_calls == []


@pytest.mark.asyncio
async def test_openai_budgeted_funnel_no_sdk_retries_and_single_attempt_wins():
    """The budgeted funnel uses ``with_options(max_retries=0)`` too, and ``single_attempt`` beats the policy."""
    from unittest.mock import AsyncMock, MagicMock, patch

    from parrot.clients.budget_scope import BudgetScope
    from parrot.clients.models import LLMRetryPolicy
    from parrot.clients.openai_base import _BUDGET_CALL_CTX
    from parrot.models.token_budget import BudgetReservation, TokenBudgetPolicy, TokenEstimate

    ledger = MagicMock()
    ledger.reserve = AsyncMock(
        return_value=BudgetReservation(
            reservation_id="r", operation_id="o", call_id="c", round_number=1, attempt_number=1, phase="work",
            input_allowance=10, output_cap=50, request_fingerprint="fp",
        )
    )
    ledger.settle = AsyncMock()
    ledger.mark_uncertain = AsyncMock()
    ledger.policy = TokenBudgetPolicy(token_budget=10000, enforcement="enforce")
    scope = BudgetScope(ledger, registry=MagicMock(), is_root=True)
    adapter = MagicMock()
    adapter.count_input = AsyncMock(
        return_value=TokenEstimate(input_tokens=10, method="test", quality="estimated", request_fingerprint="fp")
    )

    async def run(single_attempt: bool) -> tuple:
        sdk = _RecordingSDK()
        client = _bound_openai(sdk, retry_policy=LLMRetryPolicy(max_attempts=3, base_delay=0, jitter=False))
        client.budget_adapter_factory = MagicMock(return_value=adapter)
        token = _BUDGET_CALL_CTX.set({"single_attempt": single_attempt})
        try:
            with patch("asyncio.sleep", AsyncMock()), pytest.raises(Exception):
                await client._chat_completion_budgeted(
                    scope, model="gpt-4.1", messages=[], use_tools=True, stream=False
                )
        finally:
            _BUDGET_CALL_CTX.reset(token)
        return sdk.with_options_calls, sdk.chat.completions.create.await_count

    assert await run(single_attempt=False) == ([{"max_retries": 0}], 3)
    assert await run(single_attempt=True) == ([{"max_retries": 0}], 1)
