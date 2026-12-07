"""Unit tests for parrot.clients.amazon.models.translate (TASK-1514).

Tests cover the three translation branches:
- Map: public ID → Bedrock base ID
- Region prefix: prepend ``<prefix>.`` to mapped base ID
- Pass-through: already-Bedrock IDs / ARNs returned verbatim
- Unknown fallback: unknown public ID returned unchanged + warning logged
"""

import logging

import pytest

from parrot.clients.amazon.models import REGION_PREFIX_ENV, translate


@pytest.fixture(autouse=True)
def _no_region_prefix_override(monkeypatch):
    """Pin the table defaults: navconfig may export BEDROCK_REGION_PREFIX from env/.env."""
    monkeypatch.delenv(REGION_PREFIX_ENV, raising=False)


def test_map_public_to_bedrock():
    """A known public ID maps to a Bedrock base ID (with its default us. profile)."""
    out = translate("claude-sonnet-4-6")
    assert out == "us.anthropic.claude-sonnet-4-6"


def test_map_known_dated_variant():
    """A dated public ID also maps to the correct Bedrock base ID."""
    out = translate("claude-sonnet-4-5-20250929")
    assert out == "us.anthropic.claude-sonnet-4-5-20250929-v1:0"


def test_region_prefix():
    """Region prefix is prepended to the mapped Bedrock base ID."""
    result = translate("claude-sonnet-4-5", region_prefix="us")
    assert result == "us.anthropic.claude-sonnet-4-5-20250929-v1:0"


def test_region_prefix_eu():
    """EU region prefix is applied correctly."""
    result = translate("claude-sonnet-4-6", region_prefix="eu")
    assert result.startswith("eu.anthropic.")


def test_passthrough_bedrock_id():
    """An already-translated Bedrock ID is returned verbatim."""
    bid = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    assert translate(bid) == bid


def test_passthrough_bedrock_id_no_prefix():
    """An unprefixed Bedrock ID (``amazon.``) for a model outside the allowlist passes through.

    Every Claude model still served is on the allowlist, so the example is Nova Pro (2026-12-07: the
    previous example, Claude Sonnet 4, reached end of life on Bedrock).
    """
    bid = "amazon.nova-pro-v1:0"
    assert translate(bid) == bid


def test_passthrough_arn():
    """An ARN is returned verbatim."""
    arn = "arn:aws:bedrock:us-east-1::inference-profile/us.anthropic.claude-x"
    assert translate(arn) == arn


def test_passthrough_eu_prefix():
    """An ID starting with the ``eu.`` region prefix passes through."""
    bid = "eu.anthropic.claude-sonnet-4-6"
    assert translate(bid) == bid


def test_unknown_passthrough(caplog):
    """An unknown public ID is returned unchanged and a warning is logged."""
    with caplog.at_level(logging.WARNING, logger="parrot.clients.amazon.models"):
        result = translate("claude-made-up-99")
    assert result == "claude-made-up-99"
    assert "unknown public model ID" in caplog.text.lower() or "claude-made-up-99" in caplog.text


def test_unknown_with_region_prefix_passthrough(caplog):
    """Unknown ID with a region_prefix requested is still returned unchanged."""
    with caplog.at_level(logging.WARNING, logger="parrot.clients.amazon.models"):
        result = translate("claude-nonexistent-99", region_prefix="us")
    # The unknown ID is not in the map — returned as-is (no prefix applied).
    assert result == "claude-nonexistent-99"


def test_no_region_prefix_means_no_dot_prefix():
    """Without a region_prefix, a model outside the allowlist gets the raw Bedrock base ID."""
    out = translate("nova-pro")
    assert out == "amazon.nova-pro-v1:0"
