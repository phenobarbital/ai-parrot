"""prompt_caching is on by default, and only cache-aware clients get segments."""

from typing import Any, Dict, List

import pytest

from parrot import conf
from parrot.bots.abstract import AbstractBot
from parrot.bots.agent import BasicAgent
from parrot.bots.prompts.segments import CacheableSegment
from parrot.clients.base import AbstractClient


class _PlainClient(AbstractClient):
    """A real ``AbstractClient`` that keeps the base (no-op) cache translator."""

    def __init__(self) -> None:  # the base constructor needs provider settings
        self.calls: List[Dict[str, Any]] = []

    async def ask(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        return "ok"

    async def ask_stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        yield "ok"

    async def get_client(self) -> Any:
        return None

    async def invoke(self, *args: Any, **kwargs: Any) -> str:
        return "ok"

    async def resume(self, *args: Any, **kwargs: Any) -> str:
        return "ok"


class _CacheAwareClient(_PlainClient):
    """A client that translates segments into cache markers."""

    def _apply_cache_hints(self, payload: Dict[str, Any], segments: list, trace_context: Any = None) -> Dict[str, Any]:
        return payload


class _NotAClient:
    """A stand-in that is not an ``AbstractClient`` (test doubles, custom objects)."""


SEGMENTS = [CacheableSegment(text="static", cacheable=True), CacheableSegment(text="dynamic", cacheable=False)]


def _bot(**kwargs: Any) -> BasicAgent:
    return BasicAgent(name="cache-default-probe", llm="anthropic:claude-haiku-4-5", **kwargs)


def test_conf_default_is_on() -> None:
    assert conf.PROMPT_CACHING_ENABLED is True


def test_bot_enables_prompt_caching_by_default() -> None:
    assert _bot()._prompt_caching is True


def test_explicit_false_still_opts_out() -> None:
    assert _bot(prompt_caching=False)._prompt_caching is False


def test_global_switch_turns_the_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("parrot.bots.abstract.PROMPT_CACHING_ENABLED", False)
    assert _bot()._prompt_caching is False
    assert _bot(prompt_caching=True)._prompt_caching is True


def test_only_a_cache_translator_accepts_segments() -> None:
    assert AbstractBot._client_accepts_prompt_segments(_CacheAwareClient()) is True
    assert AbstractBot._client_accepts_prompt_segments(_PlainClient()) is False
    assert AbstractBot._client_accepts_prompt_segments(_NotAClient()) is True
    assert AbstractBot._client_accepts_prompt_segments(None) is True


def test_fit_system_prompt_flattens_for_a_plain_client() -> None:
    bot = _bot()
    kwargs = {"prompt": "hi", "system_prompt": list(SEGMENTS)}
    fitted = bot._fit_system_prompt(_PlainClient(), kwargs)
    assert fitted["system_prompt"] == "static\n\ndynamic"
    assert isinstance(kwargs["system_prompt"], list)  # caller's kwargs are not mutated


def test_fit_system_prompt_keeps_segments_for_a_cache_aware_client() -> None:
    bot = _bot()
    kwargs = {"prompt": "hi", "system_prompt": list(SEGMENTS)}
    assert bot._fit_system_prompt(_CacheAwareClient(), kwargs) is kwargs


def test_fit_system_prompt_leaves_strings_alone() -> None:
    bot = _bot()
    kwargs = {"prompt": "hi", "system_prompt": "plain"}
    assert bot._fit_system_prompt(_PlainClient(), kwargs) is kwargs


@pytest.mark.asyncio
async def test_llm_call_hands_a_plain_client_a_string() -> None:
    bot = _bot()
    client = _PlainClient()
    await bot.execute_llm_call(client, "ask", prompt="hi", system_prompt=list(SEGMENTS))
    assert client.calls[0]["system_prompt"] == "static\n\ndynamic"


@pytest.mark.asyncio
async def test_llm_stream_hands_a_plain_client_a_string() -> None:
    bot = _bot()
    client = _PlainClient()
    chunks = [chunk async for chunk in bot.execute_llm_stream(client, prompt="hi", system_prompt=list(SEGMENTS))]
    assert chunks == ["ok"]
    assert client.calls[0]["system_prompt"] == "static\n\ndynamic"


@pytest.mark.asyncio
async def test_built_prompt_is_a_string_when_the_primary_client_is_plain() -> None:
    bot = _bot()
    await bot.configure()
    assert isinstance(bot._build_prompt(), list)  # Anthropic client translates segments
    bot._llm = _PlainClient()
    assert isinstance(bot._build_prompt(), str)
