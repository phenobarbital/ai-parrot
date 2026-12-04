"""FEAT-966 cost provenance: schema (M1) and transport (M2, extended by TASK-6058)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.session_state import SeatUsageSummary


def test_attempt_telemetry_cost_defaults() -> None:
    """A legacy payload without cost keys validates to None / unavailable / unknown."""
    telemetry = AttemptTelemetry.model_validate({"resolved_model": "m", "turns": 2})

    assert telemetry.total_cost_usd is None
    assert telemetry.cost_source == "unavailable"
    assert telemetry.cost_coverage == "unknown"


def test_attempt_telemetry_rejects_negative_cost() -> None:
    """A terminal cost cannot be negative."""
    with pytest.raises(ValidationError):
        AttemptTelemetry(total_cost_usd=-1)


def test_seat_usage_summary_cost_defaults() -> None:
    """Seat summaries keep unavailable cost provenance by default."""
    summary = SeatUsageSummary(seat="s")

    assert summary.cost_usd is None
    assert summary.cost_source == "unavailable"
    assert summary.cost_coverage == "unknown"
