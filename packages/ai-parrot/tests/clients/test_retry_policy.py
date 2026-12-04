"""FEAT-968 M1/M2: LLMRetryPolicy, ResiliencePolicy and AbstractClient._retry_call."""
import asyncio

import pytest
from pydantic import ValidationError

from parrot.clients.base import AbstractClient
from parrot.clients.models import LLMRetryPolicy, ResiliencePolicy
from parrot.core.exceptions import BudgetError


class _Stub(AbstractClient):
    """Minimal concrete client: no network, no SDK."""

    client_type = "stub"

    async def get_client(self):  # pragma: no cover
        return None

    async def ask(self, *a, **kw):  # pragma: no cover
        raise NotImplementedError

    async def ask_stream(self, *a, **kw):  # pragma: no cover
        raise NotImplementedError

    async def resume(self, *a, **kw):  # pragma: no cover
        raise NotImplementedError

    async def invoke(self, *a, **kw):  # pragma: no cover
        raise NotImplementedError


class _Counter:
    """Awaitable factory that fails ``failures`` times with ``exc`` then succeeds."""

    def __init__(self, exc: BaseException, failures: int = 99):
        self.exc = exc
        self.failures = failures
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc
        return "ok"


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []

    async def fake_sleep(delay):
        recorded.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return recorded


@pytest.mark.parametrize("bad", [{"max_attempts": 0}, {"base_delay": -1}, {"backoff_factor": 0.5}, {"nope": 1}])
def test_retry_policy_bounds(bad):
    with pytest.raises(ValidationError):
        LLMRetryPolicy(**bad)


def test_resilience_policy_from_dict():
    """Nested dict validates; default policy is all None."""
    empty = ResiliencePolicy()
    assert (empty.timeout, empty.retry, empty.fallback_model, empty.secondary_llm) == (None, None, None, None)
    policy = ResiliencePolicy.model_validate({"timeout": 5, "retry": {"max_attempts": 2}, "fallback_model": "m"})
    assert isinstance(policy.retry, LLMRetryPolicy) and policy.retry.max_attempts == 2
    with pytest.raises(ValidationError):
        ResiliencePolicy(timeout=0)
    with pytest.raises(ValidationError):
        ResiliencePolicy(bogus=1)


async def test_retry_call_no_policy_single_attempt():
    client = _Stub()
    call = _Counter(RuntimeError("429 rate limit"))
    with pytest.raises(RuntimeError):
        await client._retry_call(call)
    assert call.calls == 1


async def test_retry_call_retries_capacity_error(sleeps):
    client = _Stub(retry_policy={"max_attempts": 3})
    call = _Counter(RuntimeError("503 unavailable"))
    with pytest.raises(RuntimeError, match="503"):
        await client._retry_call(call)
    assert call.calls == 3
    assert len(sleeps) == 2
    ok = _Counter(RuntimeError("429"), failures=1)
    assert await client._retry_call(ok) == "ok"


async def test_retry_call_skips_non_retryable(sleeps):
    client = _Stub(retry_policy={"max_attempts": 3})
    plain = _Counter(ValueError("bad request"))
    with pytest.raises(ValueError):
        await client._retry_call(plain)
    assert plain.calls == 1
    custom = _Counter(RuntimeError("429"))
    with pytest.raises(RuntimeError):
        await client._retry_call(custom, retry_on=lambda e: False)
    assert custom.calls == 1
    cancelled = _Counter(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await client._retry_call(cancelled)
    assert cancelled.calls == 1
    budget = _Counter(BudgetError("over budget"))
    with pytest.raises(BudgetError):
        await client._retry_call(budget, retry_on=lambda e: True)
    assert budget.calls == 1
    assert sleeps == []


async def test_retry_call_backoff_sequence(sleeps):
    client = _Stub(
        retry_policy={"max_attempts": 5, "base_delay": 1.0, "backoff_factor": 2.0, "max_delay": 3.0, "jitter": False}
    )
    call = _Counter(RuntimeError("429"))
    with pytest.raises(RuntimeError):
        await client._retry_call(call)
    assert call.calls == 5
    assert sleeps == [1.0, 2.0, 3.0, 3.0]


def test_client_ctor_pops_retry_policy():
    assert _Stub().retry_policy is None
    assert "retry_policy" not in vars(_Stub())
    from_dict = _Stub(retry_policy={"max_attempts": 2})
    assert isinstance(from_dict.retry_policy, LLMRetryPolicy) and from_dict.retry_policy.max_attempts == 2
    obj = LLMRetryPolicy(max_attempts=4)
    assert _Stub(retry_policy=obj).retry_policy is obj
