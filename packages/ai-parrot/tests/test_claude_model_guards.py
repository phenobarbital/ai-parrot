"""Unit tests for AnthropicClient model-capability guards.

Covers the Fable 5 / Opus 4.7 / Opus 4.8 sanitization added to drop request
params those models reject with a 400:

- adaptive-thinking-only models remove ``temperature`` / ``top_p`` / ``top_k``
- Fable 5 additionally rejects an explicit ``thinking={"type": "disabled"}``

The guards mirror ``GoogleGenAIClient._requires_thinking``.
"""

import pytest

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.anthropic.models import ClaudeModel
from parrot.clients.amazon.models import PUBLIC_TO_BEDROCK
from parrot.observability.cost.calculator import CostCalculator


@pytest.fixture(scope="module")
def client():
    """A lightweight AnthropicClient instance (no network calls are made)."""
    return AnthropicClient(api_key="test-key")


# ── ClaudeModel enum membership ──────────────────────────────────────────────


def test_claude_model_exposes_new_models():
    """Fable 5 and the current Opus tiers are present in the enum."""
    assert ClaudeModel.FABLE_5.value == "claude-fable-5"
    assert ClaudeModel.OPUS_4_8.value == "claude-opus-4-8"
    assert ClaudeModel.OPUS_4_7.value == "claude-opus-4-7"


def test_claude_model_exposes_fable_5_2() -> None:
    """The public enum exposes the exact undated Fable 5.2 id."""
    assert ClaudeModel.FABLE_5_2.value == "claude-fable-5-2"


# ── _model_str ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value,expected",
    [
        (ClaudeModel.FABLE_5, "claude-fable-5"),
        ("claude-opus-4-8", "claude-opus-4-8"),
        (None, ""),
        ("", ""),
    ],
)
def test_model_str_normalisation(value, expected):
    assert AnthropicClient._model_str(value) == expected


# ── _rejects_sampling_params ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "model",
    [
        "claude-fable-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        ClaudeModel.FABLE_5,
        ClaudeModel.OPUS_4_8,
    ],
)
def test_adaptive_only_models_reject_sampling(model):
    assert AnthropicClient._rejects_sampling_params(model) is True


@pytest.mark.parametrize(
    "model",
    [
        "claude-sonnet-4-6",
        "claude-opus-4-6",
        "claude-haiku-4-5-20251001",
        "claude-3-5-sonnet-20241022",
        None,
        "",
    ],
)
def test_older_models_also_reject_sampling(model):
    # API version 2026-10-21 removed sampling params on every model.
    assert AnthropicClient._rejects_sampling_params(model) is True


# ── _rejects_explicit_thinking_disabled ──────────────────────────────────────


def test_only_fable5_rejects_thinking_disabled():
    # Fable 5 is the only model that 400s on thinking={type:disabled}
    assert AnthropicClient._rejects_explicit_thinking_disabled("claude-fable-5") is True
    assert AnthropicClient._rejects_explicit_thinking_disabled(ClaudeModel.FABLE_5) is True
    # Opus 4.7 / 4.8 still accept an explicit disabled thinking block
    assert AnthropicClient._rejects_explicit_thinking_disabled("claude-opus-4-8") is False
    assert AnthropicClient._rejects_explicit_thinking_disabled("claude-opus-4-7") is False
    assert AnthropicClient._rejects_explicit_thinking_disabled("claude-sonnet-4-6") is False


def test_thinking_disabled_guard_matches_bedrock_ids() -> None:
    """Translated Fable ids retain the same capabilities as public ids."""
    assert AnthropicClient._rejects_explicit_thinking_disabled("global.anthropic.claude-fable-5-2")
    assert not AnthropicClient._rejects_explicit_thinking_disabled("us.anthropic.claude-opus-4-8")


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("claude-fable-5-2", True),
        ("global.anthropic.claude-mythos-5-2", True),
        ("claude-opus-5", True),
        ("us.anthropic.claude-opus-4-7", True),
        ("claude-opus-4-8", True),
        ("global.anthropic.claude-sonnet-5", True),
        ("claude-haiku-5-5", True),
        ("claude-opus-4-6", False),
        ("us.anthropic.claude-sonnet-4-6", False),
        ("claude-haiku-4-5-20251001", False),
    ],
)
def test_rejects_thinking_budget(model: str, expected: bool) -> None:
    """Only approved public and Bedrock model families reject fixed budgets."""
    assert AnthropicClient._rejects_thinking_budget(model) is expected


# ── _sanitize_payload_for_model ──────────────────────────────────────────────


def test_sanitize_fable5_drops_sampling_and_thinking_disabled(client):
    payload = {
        "model": "claude-fable-5",
        "max_tokens": 100,
        "temperature": 0.7,
        "top_p": 0.9,
        "top_k": 40,
        "thinking": {"type": "disabled"},
    }
    out = client._sanitize_payload_for_model(payload)
    assert out == {"model": "claude-fable-5", "max_tokens": 100}


def test_sanitize_opus48_drops_sampling_keeps_thinking_disabled(client):
    # Opus 4.8 removed sampling params but still accepts thinking={disabled}.
    payload = {
        "model": "claude-opus-4-8",
        "max_tokens": 100,
        "temperature": 0.5,
        "thinking": {"type": "disabled"},
    }
    out = client._sanitize_payload_for_model(payload)
    assert out == {
        "model": "claude-opus-4-8",
        "max_tokens": 100,
        "thinking": {"type": "disabled"},
    }


def test_sanitize_keeps_adaptive_thinking_on_fable5(client):
    # Only thinking={type:disabled} is dropped — adaptive thinking is preserved.
    payload = {
        "model": "claude-fable-5",
        "max_tokens": 100,
        "thinking": {"type": "adaptive"},
    }
    out = client._sanitize_payload_for_model(payload)
    assert out == {
        "model": "claude-fable-5",
        "max_tokens": 100,
        "thinking": {"type": "adaptive"},
    }


def test_sanitize_drops_sampling_on_older_models_without_extra_body(client):
    # 2026-10-21 400s on sampling params even via extra_body, so nothing is relayed.
    payload = {
        "model": "claude-sonnet-4-6",
        "max_tokens": 100,
        "temperature": 0.5,
        "top_p": 0.9,
        "top_k": 40,
    }
    out = client._sanitize_payload_for_model(payload)
    assert out == {"model": "claude-sonnet-4-6", "max_tokens": 100}


def test_sanitize_mutates_in_place_and_returns_same_dict(client):
    payload = {"model": "claude-fable-5", "temperature": 0.7, "max_tokens": 10}
    out = client._sanitize_payload_for_model(payload)
    assert out is payload
    assert "temperature" not in payload


def test_sanitize_rewrites_budget_to_adaptive(client: AnthropicClient) -> None:
    """Budget removal preserves display and the original payload identity."""
    enabled = {
        "model": "global.anthropic.claude-fable-5-2",
        "temperature": 0.7,
        "thinking": {"type": "enabled", "budget_tokens": 1024, "display": "visible"},
    }
    assert client._sanitize_payload_for_model(enabled) is enabled
    assert enabled == {
        "model": "global.anthropic.claude-fable-5-2",
        "thinking": {"type": "adaptive", "display": "visible"},
    }

    adaptive = {"model": "claude-opus-5", "thinking": {"type": "adaptive", "display": "visible"}}
    assert client._sanitize_payload_for_model(adaptive) is adaptive
    assert adaptive["thinking"] == {"type": "adaptive", "display": "visible"}

    disabled = {"model": "claude-fable-5-2", "thinking": {"type": "disabled"}}
    assert client._sanitize_payload_for_model(disabled) is disabled
    assert "thinking" not in disabled

    older = {"model": "claude-sonnet-4-6", "thinking": {"type": "enabled", "budget_tokens": 1024}}
    assert client._sanitize_payload_for_model(older) is older
    assert older["thinking"] == {"type": "enabled", "budget_tokens": 1024}


def test_fallback_model_is_a_valid_model_id() -> None:
    """The capacity fallback is an existing priced and translatable id."""
    assert AnthropicClient._fallback_model == "claude-sonnet-4-5"
    assert AnthropicClient._fallback_model in PUBLIC_TO_BEDROCK
    assert (
        CostCalculator().cost_usd(
            provider="anthropic",
            model=AnthropicClient._fallback_model,
            input_tokens=1,
            output_tokens=1,
        )
        is not None
    )


# ── Claude 5 generation / Studio meta-agent default model (P1 integration fix) ──


@pytest.mark.parametrize(
    "model",
    ["claude-opus-5", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1"],
)
def test_claude_5_generation_rejects_sampling(model):
    assert AnthropicClient._rejects_sampling_params(model) is True
    assert AnthropicClient.unsupported_params(model) == ["temperature", "top_p", "top_k"]


def test_older_models_report_sampling_as_unsupported():
    assert AnthropicClient.unsupported_params("claude-sonnet-4-6") == ["temperature", "top_p", "top_k"]
    assert AnthropicClient.unsupported_params("claude-opus-4-6") == ["temperature", "top_p", "top_k"]


def test_client_sends_api_version_2026_10_21(client):
    assert client.version == "2026-10-21"
    assert client.base_headers["anthropic-version"] == "2026-10-21"


class _Captured(Exception):
    """Raised by the fake SDK after recording the request, so no response parsing is needed."""


@pytest.mark.asyncio
async def test_studio_meta_agent_default_model_request_carries_no_temperature():
    """The REAL request building of the meta agent's default model: no ``temperature`` reaches the SDK."""
    from parrot.bots.studio.agent import AgentStudioAgent

    agent = AgentStudioAgent(api_key="test-key")
    seen: dict = {}

    class _Messages:
        async def create(self, **kwargs):
            seen.update(kwargs)
            raise _Captured

    class _Sdk:
        messages = _Messages()

    llm = agent.llm

    async def _get_client():
        return _Sdk()

    llm.get_client = _get_client
    with pytest.raises(Exception):
        await llm.ask("hello", temperature=0.1)
    assert seen, "the SDK was never called"
    assert seen["model"].startswith("claude-")
    for param in ("temperature", "top_p", "top_k"):
        assert param not in seen
