"""TASK-6121: the client's thinking level and model reach an Antigravity managed-agent payload."""

from enum import Enum
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai.interactions import AntigravityAgentConfig, DeepResearchAgentConfig

from parrot.clients.google.gemini4 import GeminiClient
from parrot.clients.google.models import Gemini4Model, ManagedAgent


class _Level(Enum):
    """Enum-typed thinking level, as SDK enums deliver it."""

    HIGH = "HIGH"


def _client(create: AsyncMock, **kwargs: Any) -> GeminiClient:
    """Create a client whose SDK interaction endpoint is entirely local."""
    client = GeminiClient(api_key="test-key", **kwargs)
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    sdk.aio.interactions.get = AsyncMock()
    sdk.aio.interactions.cancel = AsyncMock()
    sdk.aio.interactions.delete = AsyncMock()
    client.get_client = AsyncMock(return_value=sdk)
    return client


def _create() -> AsyncMock:
    """An interaction endpoint that completes at once."""
    return AsyncMock(
        return_value=SimpleNamespace(id="managed", status="completed", output_text="done", usage=SimpleNamespace())
    )


@pytest.mark.asyncio
async def test_client_thinking_level_reaches_antigravity_agent_config() -> None:
    """A level set on the client is sent in the Antigravity agent_config instead of being dropped."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_NEON.value, thinking_level="high")

    await client.run_managed_agent("Run", agent=ManagedAgent.ANTIGRAVITY)

    agent_config = create.await_args.kwargs["agent_config"]
    assert agent_config == {"type": "antigravity", "model": "gemini-4-neon", "thinking_level": "high"}
    AntigravityAgentConfig.model_validate(agent_config)


@pytest.mark.asyncio
@pytest.mark.parametrize("level", ["HIGH", _Level.HIGH])
async def test_thinking_level_is_normalized_lowercase(level: Any) -> None:
    """Upper-case strings and enum members are sent as the lowercase wire value."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_NEON.value, thinking_level=level)

    await client.run_managed_agent("Run")

    assert create.await_args.kwargs["agent_config"]["thinking_level"] == "high"


@pytest.mark.asyncio
async def test_agent_config_thinking_level_overrides_client_level() -> None:
    """A thinking_level in a dict agent_config wins over the client's level, normalized the same way."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_NEON.value, thinking_level="high")

    await client.run_managed_agent("Run", agent_config={"thinking_level": "LOW"})

    assert create.await_args.kwargs["agent_config"]["thinking_level"] == "low"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("client_kwargs", "run_kwargs"),
    [
        ({"model": "gemini-4-carbon"}, {"agent_config": {"thinking_level": "xhigh"}}),
        ({"model": "gemini-4-neon", "thinking_level": "xhigh"}, {"model": "gemini-4-carbon"}),
    ],
)
async def test_unsupported_thinking_level_raises_before_any_interaction(
    client_kwargs: dict[str, Any], run_kwargs: dict[str, Any]
) -> None:
    """A level the run's model does not accept fails naming level and model, and nothing is sent."""
    create = _create()
    client = _client(create, **client_kwargs)

    with pytest.raises(ValueError, match=r"'xhigh'.*gemini-4-carbon"):
        await client.run_managed_agent("Run", **run_kwargs)

    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_antigravity_run_without_model_sends_client_model() -> None:
    """Without model=, the run uses (and sends) the model the client reports."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_CARBON.value)

    message = await client.run_managed_agent("Run")

    assert create.await_args.kwargs["agent_config"]["model"] == "gemini-4-carbon"
    assert "model" not in create.await_args.kwargs
    assert message.model == "gemini-4-carbon"


@pytest.mark.asyncio
async def test_explicit_model_still_wins() -> None:
    """An explicit model= overrides the client model, and the level is validated against it."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_CARBON.value, thinking_level="medium")

    await client.run_managed_agent("Run", model=Gemini4Model.GEMINI_4_NEON.value)

    agent_config = create.await_args.kwargs["agent_config"]
    assert (agent_config["model"], agent_config["thinking_level"]) == ("gemini-4-neon", "medium")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("agent", "expected_type"),
    [(ManagedAgent.DEEP_RESEARCH, "deep-research"), ("company-managed-agent", "dynamic")],
)
async def test_deep_research_and_dynamic_configs_unchanged(agent: Any, expected_type: str) -> None:
    """Non-Antigravity agent configs gain neither the client model nor its thinking level."""
    create = _create()
    client = _client(create, model=Gemini4Model.GEMINI_4_NEON.value, thinking_level="high")

    await client.run_managed_agent("Run", agent=agent)

    agent_config = create.await_args.kwargs["agent_config"]
    assert agent_config == {"type": expected_type}
    if expected_type == "deep-research":
        DeepResearchAgentConfig.model_validate(agent_config)


@pytest.mark.asyncio
async def test_no_thinking_level_when_client_has_none() -> None:
    """A client without a level sends no thinking_level key."""
    create = _create()
    client = _client(create)

    await client.run_managed_agent("Run")

    assert "thinking_level" not in create.await_args.kwargs["agent_config"]
