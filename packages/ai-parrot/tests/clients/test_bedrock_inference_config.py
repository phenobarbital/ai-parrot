"""Sampling-parameter suppression for 2026-generation Bedrock models.

Bedrock rejects the whole Converse call when a model that dropped sampling
parameters receives one::

    ValidationException: The model returned the following errors:
    `temperature` is deprecated for this model

That broke the ``bedrock-converse`` sample agents on Claude Opus 5 while the
same payload worked on Claude Haiku 4.5, so the suppression has to be
per-model, not global.
"""

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import pytest

from parrot.clients.amazon.bedrock import (
    NO_SAMPLING_MODEL_FAMILIES,
    BedrockConverseClient,
    _requires_adaptive_thinking,
    rejects_sampling_params,
)

ERGO_IDS = [
    "amazon.ergo-1.0",
    "us.amazon.ergo-1.0",
    "global.amazon.ergo-1.0",
    "arn:aws:bedrock:us-east-2:123456789012:inference-profile/us.amazon.ergo-1.0",
]

KIMI_K3_IDS = [
    "moonshotai.kimi-k3",
    "us.moonshotai.kimi-k3",
    "global.moonshotai.kimi-k3",
    "arn:aws:bedrock:us-east-2:123456789012:inference-profile/us.moonshotai.kimi-k3",
]

NO_SAMPLING_IDS = [
    "anthropic.claude-haiku-5-5",
    "global.anthropic.claude-haiku-5-5",
    "us.anthropic.claude-haiku-5-5-v1:0",
    "arn:aws:bedrock:us-east-2:123456789012:inference-profile/us.anthropic.claude-haiku-5-5",
    "us.anthropic.claude-opus-5",
    "global.anthropic.claude-fable-5",
    "anthropic.claude-opus-4-8",
    "us.anthropic.claude-opus-4-7",
    "anthropic.claude-sonnet-5",
    "anthropic.claude-mythos-5",
    *ERGO_IDS,
    *KIMI_K3_IDS,
]

SAMPLING_IDS = [
    "us.anthropic.claude-haiku-4-5-20251001-v1:0",
    "anthropic.claude-sonnet-4-5-20250929-v1:0",
    "us.anthropic.claude-opus-4-5-20251101-v1:0",
    "anthropic.claude-sonnet-4-6-20260115-v1:0",
    "amazon.nova-2-lite-v1:0",
    "minimax.minimax-m2.5",
    "moonshotai.kimi-k2.5",
]


@pytest.fixture
def client() -> BedrockConverseClient:
    """Use an explicit output cap independent of changing provider defaults."""
    return BedrockConverseClient(model="claude-opus-5", max_tokens=1024)


@pytest.mark.parametrize("model_id", NO_SAMPLING_IDS)
def test_2026_generation_rejects_sampling(model_id):
    assert rejects_sampling_params(model_id) is True


@pytest.mark.parametrize("model_id", SAMPLING_IDS)
def test_older_and_vendor_models_accept_sampling(model_id):
    """A 4.5/4.6-era or non-Anthropic model must keep its temperature."""
    assert rejects_sampling_params(model_id) is False


def test_versioned_family_ids_are_not_confused():
    """``claude-opus-4-5`` must not match the ``claude-opus-5`` family."""
    assert "claude-opus-5" in NO_SAMPLING_MODEL_FAMILIES
    assert rejects_sampling_params("us.anthropic.claude-opus-4-5-20251101-v1:0") is False
    assert rejects_sampling_params("anthropic.claude-sonnet-4-5-20250929-v1:0") is False


def test_empty_model_id_is_safe():
    assert rejects_sampling_params("") is False
    assert rejects_sampling_params(None) is False


def test_inference_config_omits_temperature_for_opus5(client):
    config = client._inference_config("us.anthropic.claude-opus-5")
    assert "temperature" not in config
    assert config["maxTokens"] == 1024


def test_inference_config_omits_explicit_temperature_too(client):
    """An explicitly-passed temperature must also be dropped, not forwarded."""
    config = client._inference_config("us.anthropic.claude-opus-5", 512, 0.7)
    assert config == {"maxTokens": 512}


def test_inference_config_keeps_temperature_for_haiku(client):
    config = client._inference_config("us.anthropic.claude-haiku-4-5-20251001-v1:0", 512, 0.7)
    assert config == {"maxTokens": 512, "temperature": 0.7}


def test_inference_config_falls_back_to_instance_values(client):
    config = client._inference_config("us.anthropic.claude-haiku-4-5-20251001-v1:0")
    assert config["maxTokens"] == 1024
    assert config["temperature"] == client.temperature


@pytest.mark.parametrize("model_id", ERGO_IDS)
@pytest.mark.parametrize("temperature", [None, 0.0, 0.7, 1.0])
def test_ergo_omits_default_and_explicit_temperature(model_id: str, temperature: float | None) -> None:
    """Ergo rejects even temperature=1; omitting it must preserve the token cap."""
    client = BedrockConverseClient(temperature=0.3)
    assert client._inference_config(model_id, 256, temperature) == {"maxTokens": 256}
    assert _requires_adaptive_thinking(model_id) is False


@pytest.mark.parametrize("model_id", KIMI_K3_IDS)
@pytest.mark.parametrize("temperature", [None, 0.0, 0.7, 1.0])
def test_kimi_k3_omits_default_and_explicit_temperature(model_id: str, temperature: float | None) -> None:
    """Converse answers any Kimi K3 temperature, 1 included, with a 400."""
    client = BedrockConverseClient(temperature=0.3)
    assert client._inference_config(model_id, 256, temperature) == {"maxTokens": 256}
    assert _requires_adaptive_thinking(model_id) is False


def test_nova_preserves_explicit_temperature() -> None:
    """Ergo's restriction must not suppress sampling on Amazon Nova."""
    client = BedrockConverseClient()
    assert client._inference_config("us.amazon.nova-2-lite-v1:0", 256, 0.7) == {
        "maxTokens": 256,
        "temperature": 0.7,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("model", "resolved_model"),
    [("ergo-1.0", "us.amazon.ergo-1.0"), ("claude-haiku-5-5", "us.anthropic.claude-haiku-5-5")],
)
@pytest.mark.parametrize("temperature", [None, 0.0, 0.7])
async def test_request_omits_temperature(
    stream: bool, model: str, resolved_model: str, temperature: float | None
) -> None:
    """Both public chat routes must drop temperature after translating an alias."""
    client = BedrockConverseClient(model=model, region_prefix="us", fallback_model=None)
    captured: list[dict[str, Any]] = []

    async def create(payload: dict[str, Any], handle: Any = None) -> dict[str, Any]:
        captured.append(payload)
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": "PONG"}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 10, "outputTokens": 1},
        }

    async def create_stream(payload: dict[str, Any], handle: Any = None) -> AsyncIterator[dict[str, Any]]:
        captured.append(payload)

        async def events() -> AsyncIterator[dict[str, Any]]:
            yield {"contentBlockDelta": {"delta": {"text": "PONG"}}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            yield {"metadata": {"usage": {"inputTokens": 10, "outputTokens": 1}}}

        return events()

    with (
        patch.object(client, "_ensure_client"),
        patch.object(client, "_sdk_create", side_effect=create),
        patch.object(client, "_sdk_stream", side_effect=create_stream),
    ):
        if stream:
            async for _ in client.ask_stream("Reply PONG", max_tokens=256, temperature=temperature, use_tools=False):
                pass
        else:
            response = await client.ask("Reply PONG", max_tokens=256, temperature=temperature, use_tools=False)
            assert response.output == "PONG"

    assert len(captured) == 1
    assert captured[0]["modelId"] == resolved_model
    assert captured[0]["inferenceConfig"] == {"maxTokens": 256}
