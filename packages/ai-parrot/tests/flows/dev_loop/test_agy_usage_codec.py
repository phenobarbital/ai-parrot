"""FEAT-966 M3: AgyUsageCodec."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.flows.dev_loop.dispatchers.agy_usage import AgyUsageCodec

FIXTURE = Path(__file__).parent / "fixtures" / "agy_1_5_24_usage.jsonl"


def test_agy_codec_usage_present() -> None:
    """Usage keys in a terminal event are extracted."""
    codec = AgyUsageCodec()
    codec.observe(
        {
            "type": "result",
            "result": {"num_turns": 2},
            "usage": {"input_tokens": 10, "output_tokens": 4},
            "total_cost_usd": 0.25,
        }
    )

    usage = codec.result()
    assert usage is not None
    assert usage.input_tokens == 10
    assert usage.output_tokens == 4
    assert codec.turns == 2
    assert codec.source_cost_usd == pytest.approx(0.25)
    assert codec.cost_fields() == (0.25, "provider", "unknown")


def test_agy_codec_usage_absent() -> None:
    """No usage -> result() is None, cost (None, 'quota/unavailable', 'unknown')."""
    codec = AgyUsageCodec()
    codec.observe({"type": "result", "result": {"text": "done"}})

    assert codec.result() is None
    assert codec.source_cost_usd is None
    assert codec.cost_fields() == (None, "quota/unavailable", "unknown")


def test_agy_codec_ignores_tool_payload_usage() -> None:
    """A usage key inside tool output is not taken."""
    codec = AgyUsageCodec()
    codec.observe(
        {
            "type": "step_update",
            "step_update": {"output": {"usage": {"input_tokens": 999, "output_tokens": 999}}},
        }
    )

    assert codec.result() is None


def test_agy_codec_reads_init_nested_model() -> None:
    """The init payload's model is retained for terminal telemetry."""
    codec = AgyUsageCodec()
    codec.observe({"type": "init", "init": {"model": "gemini-4-neon-medium"}})

    assert codec.resolved_model == "gemini-4-neon-medium"


@pytest.mark.parametrize(
    "usage",
    [{}, {"total_tokens": 1500}, {"inputTokens": 12, "outputTokens": 3}, {"input_tokens": 12}, {"output_tokens": 3}],
)
def test_agy_codec_never_fabricates_zero_tokens(usage: dict) -> None:
    """A usage block without both recognised counts is unknown, not zero."""
    codec = AgyUsageCodec()
    codec.observe({"type": "result", "usage": usage})

    assert codec.result() is None


def test_agy_codec_reads_gemini_usage_metadata_names() -> None:
    """Gemini's usage_metadata field names are mapped; unnamed counters are not marked as reported."""
    codec = AgyUsageCodec()
    codec.observe({"type": "result", "usage_metadata": {"prompt_token_count": 1200, "candidates_token_count": 300}})

    usage = codec.result()
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens) == (1200, 300)
    assert "cache_read_tokens" not in usage.model_fields_set


@pytest.mark.skipif(not FIXTURE.exists(), reason="captured by the FEAT-966 Phase 0 probe (TASK-6063)")
def test_agy_codec_fixture_1_5_24() -> None:
    """The captured agy 1.5.24 stream parses without error."""
    codec = AgyUsageCodec()
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            codec.observe(json.loads(line))

    assert codec.cost_fields() == (None, "quota/unavailable", "unknown")
    assert (codec.resolved_model, codec.turns) == ("gemini-4-neon-medium", 1)
    usage = codec.result()
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens) == (15294, 647)
    assert (usage.cache_read_tokens, usage.reasoning_output_tokens) == (10717, 423)


def test_agy_codec_ignores_non_string_model_and_response_payload() -> None:
    """A schema dict or response payload carrying ``model`` never overwrites ``resolved_model``."""
    codec = AgyUsageCodec()
    codec.observe({"event": "init", "init": {"model": "gemini-4-neon-medium"}})
    codec.observe(
        {
            "event": "result",
            "result": {
                "schema": {
                    "properties": {
                        "model": {
                            "description": "Model name/id used by this worker.",
                            "title": "Model",
                            "type": "string",
                        }
                    }
                },
                "response": {"model": "wrong-from-response", "usage": {"input_tokens": 1, "output_tokens": 1}},
                "usage": {"input_tokens": 500, "output_tokens": 120},
            },
        }
    )

    assert codec.resolved_model == "gemini-4-neon-medium"
    usage = codec.result()
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens) == (500, 120)
