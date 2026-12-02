"""Unit tests for CostCalculator.

FEAT-177 TASK-1232.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pytest

from parrot.observability.cost.calculator import (
    CostCalculator,
    _reset_pricing_cache_for_tests,
)


@pytest.fixture(autouse=True)
def _reset_cache():
    """Reset module-level pricing cache before and after each test."""
    _reset_pricing_cache_for_tests()
    yield
    _reset_pricing_cache_for_tests()


def test_known_model() -> None:
    """Known model returns the correct USD cost.

    gpt-5.5: input=5.00/1M, output=30.00/1M
    1000 input + 500 output:
      input_cost  = 1000 * 5.00 / 1e6 = 0.00500
      output_cost = 500  * 30.0 / 1e6 = 0.01500
      total = 0.02000
    """
    cc = CostCalculator(today=date(2026, 5, 18))
    cost = cc.cost_usd(
        provider="openai",
        model="gpt-5.5",
        input_tokens=1000,
        output_tokens=500,
    )
    assert cost is not None
    assert cost == pytest.approx(0.02, rel=1e-4)


def test_unknown_model_returns_none_and_warns_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unknown model returns None and logs exactly one WARN across 100 calls."""
    cc = CostCalculator(today=date(2026, 5, 18))
    with caplog.at_level(logging.WARNING):
        for _ in range(100):
            result = cc.cost_usd(
                provider="openai",
                model="ghost-model",
                input_tokens=1,
                output_tokens=1,
            )
            assert result is None

    warns = [r for r in caplog.records if "no pricing" in r.message.lower()]
    assert len(warns) == 1, f"Expected exactly 1 warn, got {len(warns)}"


def test_override_deep_merge(tmp_path: Path) -> None:
    """Override file replaces prices for listed models; bundled others remain."""
    override = tmp_path / "openai.json"
    override.write_text(
        json.dumps(
            {
                "pricing": {
                    "last_updated": "2026-05-18",
                    "source": "test",
                    "currency": "USD",
                },
                "models": {
                    "gpt-5.5": {
                        "input_per_1m": 1.0,
                        "output_per_1m": 4.0,
                    }
                },
            }
        )
    )
    cc = CostCalculator(override_path=str(tmp_path), today=date(2026, 5, 18))
    # Override pricing: 1000*1/1e6 + 500*4/1e6 = 0.001 + 0.002 = 0.003
    cost = cc.cost_usd(
        provider="openai",
        model="gpt-5.5",
        input_tokens=1000,
        output_tokens=500,
    )
    assert cost == pytest.approx(0.003, rel=1e-4)

    # Bundled model absent from override remains accessible
    mini_cost = cc.cost_usd(
        provider="openai",
        model="gpt-5-mini",
        input_tokens=1000,
        output_tokens=1000,
    )
    assert mini_cost is not None, "Bundled model should still be priced"


def test_stale_pricing_warns_at_boot(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Pricing file with last_updated > 90 days ago triggers a WARN at construction."""
    override = tmp_path / "openai.json"
    override.write_text(
        json.dumps(
            {
                "pricing": {
                    "last_updated": "2025-01-01",
                    "source": "old-data",
                    "currency": "USD",
                },
                "models": {
                    "gpt-5.5": {
                        "input_per_1m": 2.50,
                        "output_per_1m": 10.00,
                    }
                },
            }
        )
    )
    with caplog.at_level(logging.WARNING):
        CostCalculator(override_path=str(tmp_path), today=date(2026, 5, 18))

    stale_warns = [r for r in caplog.records if "stale" in r.message.lower() or "older" in r.message.lower()]
    assert stale_warns, "Expected at least one staleness WARN"


def test_filesystem_io_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pricing is loaded from disk exactly once; subsequent constructors reuse cache."""
    reads: list[str] = []
    real_read = Path.read_text

    def counted_read(self: Path, *args, **kwargs):
        reads.append(str(self))
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted_read)

    CostCalculator(today=date(2026, 5, 18))
    after_first = len(reads)
    assert after_first > 0, "First construction must read files"

    CostCalculator(today=date(2026, 5, 18))
    assert len(reads) == after_first, "Second construction must not read additional files"


def test_cached_input_tokens_reduce_cost() -> None:
    """Cached input tokens are billed at the lower cached_input_per_1m rate."""
    cc = CostCalculator(today=date(2026, 5, 18))
    # gpt-5.5: input=5.00, cached=0.50, output=30.00
    # 1000 total input, 500 cached: non_cached=500, cached=500, output=200
    # input_cost  = 500 * 5.00 / 1e6 = 0.0025
    # cached_cost = 500 * 0.50 / 1e6 = 0.00025
    # output_cost = 200 * 30.0 / 1e6 = 0.006
    # total = 0.00875
    cost = cc.cost_usd(
        provider="openai",
        model="gpt-5.5",
        input_tokens=1000,
        output_tokens=200,
        cached_input_tokens=500,
    )
    assert cost == pytest.approx(0.00875, rel=1e-4)


def test_anthropic_pricing() -> None:
    """Anthropic models are priced via bundled anthropic.json."""
    cc = CostCalculator(today=date(2026, 5, 18))
    cost = cc.cost_usd(
        provider="anthropic",
        model="claude-3-5-sonnet",
        input_tokens=1000,
        output_tokens=500,
    )
    # claude-3-5-sonnet: input=3.00/1M, output=15.00/1M
    # 1000*3/1e6 + 500*15/1e6 = 0.003 + 0.0075 = 0.0105
    assert cost == pytest.approx(0.0105, rel=1e-4)


def test_gemini_provider_resolved_via_google_file() -> None:
    """Provider 'gemini' (from gen_ai.system) maps to google.json file."""
    cc = CostCalculator(today=date(2026, 5, 18))
    cost = cc.cost_usd(
        provider="gemini",
        model="gemini-1.5-pro",
        input_tokens=1000,
        output_tokens=500,
    )
    # gemini-1.5-pro: input=1.25/1M, output=5.00/1M
    # 1000*1.25/1e6 + 500*5/1e6 = 0.00125 + 0.0025 = 0.00375
    assert cost == pytest.approx(0.00375, rel=1e-4)


def test_gemini_4_argon_priced() -> None:
    """Gemini 4 Argon honors intro ($2/$10) before Dec 1, 2026 and standard ($4/$20) from Dec 1, 2026."""
    cc = CostCalculator(today=date(2026, 12, 2))
    intro = cc.cost_usd(
        provider="gemini",
        model="gemini-4-argon",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 11, 30),
    )
    standard = cc.cost_usd(
        provider="gemini",
        model="gemini-4-argon",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 12, 1),
    )

    assert intro == pytest.approx(0.007, rel=1e-4)
    assert standard == pytest.approx(0.014, rel=1e-4)
    assert cc.revision_for("gemini", "gemini-4-argon") != (None, None)


def test_gemini_3_5_flash_lite_and_3_6_flash_priced() -> None:
    """New GA Flash-Lite, 3.6 Flash, TTS, and Dec 1 auto-routed 2.5 models are priced."""
    cc = CostCalculator(today=date(2026, 12, 2))
    # gemini-3.5-flash-lite: $0.30/1M in, $2.50/1M out
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        input_tokens=1000,
        output_tokens=500,
    ) == pytest.approx(0.00155, rel=1e-4)
    # gemini-3.6-flash: $0.75/1M in, $3.75/1M out through Dec 31, 2026; $1.50/$7.50 from Jan 1, 2027
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-3.6-flash",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 12, 2),
    ) == pytest.approx(0.002625, rel=1e-4)
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-3.6-flash",
        input_tokens=1000,
        output_tokens=500,
        at=date(2027, 1, 1),
    ) == pytest.approx(0.00525, rel=1e-4)
    # gemini-3.8-flash-tts: $0.50/1M in, $9.00/1M out in Dec 2026
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-3.8-flash-tts",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 12, 2),
    ) == pytest.approx(0.005, rel=1e-4)
    # gemini-2.5-flash auto-routed to 3.5-flash-lite from Dec 1, 2026
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-2.5-flash",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 12, 2),
    ) == pytest.approx(0.00155, rel=1e-4)


def test_gemini_4_neon_priced() -> None:
    """Gemini 4 Neon has an exact pricing row ($3/1M input, $15/1M output)."""
    cc = CostCalculator(today=date(2026, 11, 30))
    cost = cc.cost_usd(
        provider="gemini",
        model="gemini-4-neon",
        input_tokens=1000,
        output_tokens=500,
    )

    # 1000*3/1e6 + 500*15/1e6 = 0.003 + 0.0075 = 0.0105
    assert cost == pytest.approx(0.0105, rel=1e-4)
    assert cc.revision_for("gemini", "gemini-4-neon") != (None, None)


def test_gemini_4_carbon_and_hydrogen_priced() -> None:
    """Gemini 4 Hydrogen and Carbon (with Dec 2026 rate revision) have exact pricing rows."""
    cc = CostCalculator(today=date(2026, 11, 30))
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-4-hydrogen",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 11, 30),
    ) == pytest.approx(0.00525, rel=1e-4)
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-4-carbon",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 11, 30),
    ) == pytest.approx(0.007, rel=1e-4)
    assert cc.cost_usd(
        provider="gemini",
        model="gemini-4-carbon",
        input_tokens=1000,
        output_tokens=500,
        at=date(2026, 12, 1),
    ) == pytest.approx(0.014, rel=1e-4)
