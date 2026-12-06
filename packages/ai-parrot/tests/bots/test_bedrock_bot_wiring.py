"""issue:be9b40e8105e: Claude on Bedrock from a bot.

1. ``llm="bedrock:<model>"`` builds an AnthropicClient on the Bedrock backend (not the direct API).
2. A Bedrock API key wins over AWS keys read from conf (the SDK refuses both together).
3. ``BaseBot.ask_stream`` forwards ``max_iterations`` to a client whose ``ask_stream`` names it.
"""
from typing import Any, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from parrot.bots.basic import BasicBot
from parrot.clients.anthropic import AnthropicClient
from parrot.clients.anthropic import client as anthropic_client_module
from parrot.clients.anthropic.backends import BedrockBackend
from parrot.memory import InMemoryConversation

from .test_resilience_policy import FakeClient


# ── 1. provider prefix → backend ─────────────────────────────────────────────


@pytest.mark.parametrize(("llm", "backend"), [("bedrock:claude-opus-5", "bedrock"), ("anthropic:claude-opus-5", "direct")])
def test_llm_string_selects_anthropic_backend(llm: str, backend: str) -> None:
    bot = BasicBot(name="a", llm=FakeClient())
    client = bot._create_llm_client(bot._resolve_llm_config(llm=llm))
    assert isinstance(client, AnthropicClient)
    assert client._backend_name == backend
    assert client.model == "claude-opus-5"


def test_explicit_backend_in_model_config_wins() -> None:
    bot = BasicBot(name="a", llm=FakeClient())
    config = bot._resolve_llm_config(model_config={"name": "bedrock", "model": "claude-opus-5", "backend": "direct"})
    assert bot._create_llm_client(config)._backend_name == "direct"


# ── 2. Bedrock API key vs AWS keys from conf ─────────────────────────────────


@pytest.fixture
def conf_aws_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """An env that carries another service's AWS keys (e.g. S3) next to a Bedrock API key."""
    monkeypatch.setattr(anthropic_client_module, "AWS_ACCESS_KEY", "AKIA-S3")
    monkeypatch.setattr(anthropic_client_module, "AWS_SECRET_KEY", "s3-secret")
    monkeypatch.setattr(anthropic_client_module, "AWS_SESSION_TOKEN", None)
    monkeypatch.setattr(anthropic_client_module, "AWS_BEARER_TOKEN_BEDROCK", "bedrock-key")


def test_bedrock_key_wins_over_conf_aws_keys(conf_aws_keys: None) -> None:
    backend = AnthropicClient(backend="bedrock", aws_region="us-east-2")._backend
    assert isinstance(backend, BedrockBackend)
    assert backend.api_key == "bedrock-key"
    assert (backend.aws_access_key, backend.aws_secret_key, backend.aws_session_token) == (None, None, None)


def test_explicit_aws_keys_win_over_bedrock_key(conf_aws_keys: None) -> None:
    backend = AnthropicClient(backend="bedrock", aws_access_key="AKIA-X", aws_secret_key="x")._backend
    assert backend.api_key is None
    assert (backend.aws_access_key, backend.aws_secret_key) == ("AKIA-X", "x")


def test_no_bedrock_key_keeps_conf_aws_keys(conf_aws_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anthropic_client_module, "AWS_BEARER_TOKEN_BEDROCK", None)
    backend = AnthropicClient(backend="bedrock")._backend
    assert backend.api_key is None
    assert (backend.aws_access_key, backend.aws_secret_key) == ("AKIA-S3", "s3-secret")


def test_empty_bedrock_key_is_no_key(conf_aws_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anthropic_client_module, "AWS_BEARER_TOKEN_BEDROCK", "")
    backend = AnthropicClient(backend="bedrock")._backend
    assert backend.api_key is None
    assert (backend.aws_access_key, backend.aws_secret_key) == ("AKIA-S3", "s3-secret")


@pytest.mark.asyncio
async def test_bedrock_backend_passes_only_the_key_to_the_sdk() -> None:
    sdk = MagicMock()
    with patch.dict("sys.modules", {"anthropic": MagicMock(AsyncAnthropicBedrock=sdk)}):
        await BedrockBackend(aws_region="us-east-2", aws_access_key="AKIA", aws_secret_key="s", api_key="k").build_client()
    sdk.assert_called_once_with(aws_region="us-east-2", api_key="k")


# ── 3. ask_stream forwards max_iterations ────────────────────────────────────


class StreamClient(FakeClient):
    """Records the kwargs of each ``ask_stream``; ``max_iterations`` is a named parameter, as in the Google client."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.streams: List[dict] = []

    async def ask_stream(self, prompt: str, max_iterations: int = 15, **kw: Any):  # type: ignore[override]
        self.streams.append({"max_iterations": max_iterations, **kw})
        yield "x"


class PlainStreamClient(FakeClient):
    """A client whose ``ask_stream`` has no ``max_iterations`` parameter."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.streams: List[dict] = []

    async def ask_stream(self, prompt: str, **kw: Any):  # type: ignore[override]
        self.streams.append(kw)
        yield "x"


async def _stream(client: FakeClient, **kw: Any) -> None:
    bot = BasicBot(name="alpha", chatbot_id="uuid-1", llm=client, memory_type="memory", injection_detection=False)
    await bot.configure()
    bot.conversation_memory = InMemoryConversation()
    async for _ in bot.ask_stream("q", session_id="s", user_id="u", **kw):
        pass


@pytest.mark.asyncio
async def test_ask_stream_forwards_max_iterations() -> None:
    client = StreamClient()
    await _stream(client, max_iterations=60)
    assert client.streams and client.streams[0]["max_iterations"] == 60


@pytest.mark.asyncio
async def test_ask_stream_default_untouched_without_max_iterations() -> None:
    client = StreamClient()
    await _stream(client)
    assert client.streams[0]["max_iterations"] == 15


@pytest.mark.asyncio
async def test_ask_stream_does_not_force_max_iterations_on_other_clients() -> None:
    client = PlainStreamClient()
    await _stream(client, max_iterations=60)
    assert client.streams and "max_iterations" not in client.streams[0]
