"""Retired Claude IDs must not leak into selection or implicit client defaults."""

import inspect

import pytest

from parrot.clients.anthropic import AnthropicClient
from parrot.clients.anthropic.models import ClaudeModel
from parrot.clients.factory import LLMFactory


@pytest.mark.parametrize("provider", ["anthropic", "claude"])
def test_catalog_excludes_retired_models(provider: str) -> None:
    """Both direct-provider aliases expose only the supported Claude catalog."""
    retired = {
        "claude-sonnet-4-5",
        "claude-sonnet-4-5-20250929",
        "claude-opus-4-1",
        "claude-opus-4-1-20250805",
        "claude-opus-4-20250514",
        "claude-sonnet-4-20250514",
        "claude-3-7-sonnet-20250219",
        "claude-3-5-haiku-20241022",
    }
    models = set(LLMFactory.list_models(provider)["active"])
    assert models.isdisjoint(retired)
    assert AnthropicClient._default_model == "claude-sonnet-5-5"
    assert {
        AnthropicClient._default_model,
        AnthropicClient._fallback_model,
        AnthropicClient._lightweight_model,
    } <= models
    # Deprecation with a future retirement date does not imply removal today.
    assert "claude-opus-4-5-20251101" in models


def test_method_defaults_use_supported_models() -> None:
    """Vision helper signatures must not retain retired enum defaults."""
    models = {model.value for model in ClaudeModel}
    for name, method in inspect.getmembers(AnthropicClient, inspect.isfunction):
        parameter = inspect.signature(method).parameters.get("model")
        if parameter is None or parameter.default in (None, inspect.Parameter.empty):
            continue
        default = parameter.default
        model = default.value if isinstance(default, ClaudeModel) else default
        assert model in models, (name, model)
