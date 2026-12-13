"""FEAT-968 M9: AbstractBot.execute_llm_stream."""
import asyncio
from typing import Any, List, Optional

import pytest

from parrot.bots.basic import BasicBot
from parrot.clients.base import AbstractClient
from parrot.clients.models import ResiliencePolicy
from parrot.core.exceptions import BudgetExhausted
from parrot.exceptions import PublicAgentError


class StreamClient(AbstractClient):
    """Client whose ``ask_stream`` follows a script: strings are yielded, a float hangs, an Exception raises."""

    client_type = "fake-stream"
    supported_models = ["stub"]

    def __init__(self, script: Optional[List[Any]] = None, **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.script = list(script or [])
        self.streams = 0
        self.closed_streams = 0

    async def get_client(self) -> "StreamClient":
        return self

    async def _ensure_client(self) -> "StreamClient":
        return self

    async def ask_stream(self, prompt: str = "", **kwargs: Any):
        self.streams += 1
        try:
            for step in self.script:
                if isinstance(step, BaseException):
                    raise step
                if isinstance(step, float):
                    await asyncio.sleep(step)
                yield step
        finally:
            self.closed_streams += 1

    async def ask(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def resume(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def invoke(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError


async def _collect(bot: BasicBot, client: StreamClient) -> list:
    return [chunk async for chunk in bot.execute_llm_stream(client, prompt="q")]


def _bot(primary: StreamClient, **kw: Any) -> BasicBot:
    return BasicBot(name="alpha", llm=primary, memory_type="memory", injection_detection=False, **kw)


async def test_stream_passthrough_without_policy():
    primary = StreamClient(["a", "b", "c"])
    bot = _bot(primary)
    assert await _collect(bot, primary) == ["a", "b", "c"]
    primary.script = [RuntimeError("boom")]
    with pytest.raises(RuntimeError, match="boom"):
        await _collect(bot, primary)


async def test_stream_first_chunk_timeout_falls_back():
    class HangFirst(StreamClient):
        async def ask_stream(self, prompt: str = "", **kwargs: Any):
            self.streams += 1
            try:
                await asyncio.sleep(30)
                yield "never"
            finally:
                self.closed_streams += 1

    primary, secondary = HangFirst(), StreamClient(["s1", "s2"])
    bot = _bot(primary, resilience=ResiliencePolicy(timeout=0.05, secondary_llm=secondary))
    bot._secondary_client = secondary
    events = []
    bot._trigger_event = lambda name, **kw: events.append(name)
    assert await _collect(bot, primary) == ["s1", "s2"]
    assert primary.closed_streams == 1  # the primary stream was closed
    assert secondary.streams == 1 and events == ["model_switched"]


async def test_stream_no_fallback_after_first_chunk():
    primary = StreamClient(["first", RuntimeError("mid-stream")])
    secondary = StreamClient(["nope"])
    bot = _bot(primary, resilience=ResiliencePolicy(timeout=1, secondary_llm=secondary))
    bot._secondary_client = secondary
    seen = []
    with pytest.raises(RuntimeError, match="mid-stream"):
        async for chunk in bot.execute_llm_stream(primary, prompt="q"):
            seen.append(chunk)
    assert seen == ["first"] and secondary.streams == 0


async def test_stream_secondary_failure_raises_primary_error_and_budget_never_switches():
    primary = StreamClient([RuntimeError("primary down")])
    secondary = StreamClient([ValueError("secondary down")])
    bot = _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    bot._secondary_client = secondary
    with pytest.raises(RuntimeError, match="primary down") as info:
        await _collect(bot, primary)
    assert isinstance(info.value.__cause__, ValueError)
    budget = StreamClient([BudgetExhausted("no budget")])
    other = StreamClient(["nope"])
    bot2 = _bot(budget, resilience=ResiliencePolicy(secondary_llm=other))
    bot2._secondary_client = other
    with pytest.raises(BudgetExhausted):
        await _collect(bot2, budget)
    assert other.streams == 0


def _raw_stream(client: StreamClient) -> StreamClient:
    """Bypass ``budget_entry`` (it wraps ``ask_stream``) so ``aclose()`` reaches the provider generator."""

    async def raw(prompt: str = "", **kwargs: Any):
        client.streams += 1
        try:
            for step in client.script:
                if isinstance(step, BaseException):
                    raise step
                yield step
        finally:
            client.closed_streams += 1

    client.ask_stream = raw  # type: ignore[method-assign]
    return client


async def test_stream_early_exit_closes_primary_stream():
    primary = _raw_stream(StreamClient(["a", "b", "c"]))
    bot = _bot(primary, resilience=ResiliencePolicy(timeout=1))
    gen = bot.execute_llm_stream(primary, prompt="q")
    assert await anext(gen) == "a"
    await gen.aclose()
    assert primary.closed_streams == 1


async def test_stream_early_exit_closes_secondary_stream():
    primary = _raw_stream(StreamClient([RuntimeError("down")]))
    secondary = _raw_stream(StreamClient(["s1", "s2", "s3"]))
    bot = _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    bot._secondary_client = secondary
    gen = bot.execute_llm_stream(primary, prompt="q")
    assert await anext(gen) == "s1"
    await gen.aclose()
    assert secondary.closed_streams == 1


async def test_stream_per_call_model_not_forwarded_to_secondary():
    seen: dict = {}

    class Recording(StreamClient):
        pass

    secondary = Recording(["s1"])

    async def raw(prompt: str = "", **kwargs: Any):
        seen.update(kwargs)
        yield "s1"

    secondary.ask_stream = raw  # type: ignore[method-assign]
    primary = StreamClient([RuntimeError("down")])
    bot = _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    bot._secondary_client = secondary
    chunks = [c async for c in bot.execute_llm_stream(primary, prompt="q", model="primary-only-model")]
    assert chunks == ["s1"] and "model" not in seen


async def test_stream_fallback_does_not_absorb_public_error():
    primary = StreamClient([PublicAgentError("Quota", code="quota")])
    other = StreamClient(["nope"])
    bot = _bot(primary, resilience=ResiliencePolicy(secondary_llm=other))
    bot._secondary_client = other
    with pytest.raises(PublicAgentError):
        await _collect(bot, primary)
    assert other.streams == 0
