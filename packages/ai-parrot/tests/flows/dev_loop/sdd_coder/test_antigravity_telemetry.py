"""FEAT-966 cost provenance: schema (M1) and transport (M2, extended by TASK-6058)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.sdd_coder.engine import AttemptTelemetryCollector, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, CoderJob, RosterSeat, TaskResult
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats
from parrot.flows.dev_loop.sdd_coder.telemetry import (
    MAX_LINE_BYTES,
    AttemptUsageRow,
    build_attempt_row,
    measurement_projection,
)
from parrot.flows.dev_loop.session_state import DispatchCompleted, SeatUsageSummary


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


def _record(*, usage: dict | None = None, terminal: str = "completed") -> AttemptRecord:
    """Build one minimal persisted attempt for cost-focused tests."""
    return AttemptRecord(
        attempt=1,
        seat_label="seat-a",
        backend="google_coding",
        model="model-a",
        started_at="2026-12-04T00:00:00+00:00",
        duration_s=1.25,
        usage=usage or {},
        attempt_uid="a" * 8,
        terminal=terminal,
    )


def _job(*attempts: AttemptRecord) -> CoderJob:
    """Build a completed one-task job for seat aggregation tests."""
    return CoderJob(
        job_id="job-1",
        feature_id="FEAT-966",
        chunk_task_ids=["TASK-6058"],
        state="done",
        started_at="2026-12-04T00:00:00+00:00",
        tasks=[TaskResult(task_id="TASK-6058", outcome="merged", attempts=list(attempts))],
    )


def test_collector_copies_terminal_cost() -> None:
    """Every terminal telemetry path preserves cost provenance on the attempt record."""
    seat = RosterSeat(label="a", backend="google_coding", model="m")

    for terminal in ("completed", "failed", "salvaged"):
        collector = AttemptTelemetryCollector(attempt=1, seat=seat)
        collector.on_attempt_telemetry(
            AttemptTelemetry(
                total_cost_usd=0.5,
                cost_source="provider",
                cost_coverage="total_reported",
                terminal=terminal,
            )
        )

        assert collector.record().usage == {
            "total_cost_usd": 0.5,
            "cost_source": "provider",
            "cost_coverage": "total_reported",
        }


def test_collector_does_not_double_count() -> None:
    """Terminal telemetry replaces the completion cost for the same consumption."""
    collector = AttemptTelemetryCollector(
        attempt=1,
        seat=RosterSeat(label="a", backend="google_coding", model="m"),
    )
    collector.apply(DispatchCompleted(node_id="development", total_cost_usd=0.5))
    collector.on_attempt_telemetry(AttemptTelemetry(total_cost_usd=0.5, cost_source="provider"))

    assert collector.record().usage["total_cost_usd"] == 0.5


def test_completion_only_cost_is_provider_unknown() -> None:
    """A legacy completion cost has explicit default provenance."""
    collector = AttemptTelemetryCollector(
        attempt=1,
        seat=RosterSeat(label="a", backend="google_coding", model="m"),
    )
    collector.apply(DispatchCompleted(node_id="development", total_cost_usd=0.5))

    assert collector.record().usage == {
        "total_cost_usd": 0.5,
        "cost_source": "provider",
        "cost_coverage": "unknown",
    }


def test_legacy_journal_row_loads() -> None:
    """Rows projected from historical usage acquire the legacy defaults."""
    row = build_attempt_row(
        _record(usage={"total_cost_usd": 0.75}),
        feature_id="FEAT-966",
        job_id="job-1",
        task_id="TASK-6058",
        declared_files=4,
    )

    assert row.total_cost_usd == 0.75
    assert row.cost_source == "provider"
    assert row.cost_coverage == "unknown"


def test_fold_cost_mixed_and_partial() -> None:
    """Seat aggregation distinguishes mixed known costs from all-unknown attempts."""
    known_provider = _record(
        usage={"total_cost_usd": 0.5, "cost_source": "provider", "cost_coverage": "total_reported"}
    )
    known_estimate = _record(
        usage={"total_cost_usd": 0.25, "cost_source": "pricing_table_estimate", "cost_coverage": "unknown"}
    )
    unknown = _record(usage={"cost_source": "quota/unavailable", "cost_coverage": "unknown"})
    summary = summarize_job_seats([_job(known_provider, known_estimate, unknown)])[0]

    assert summary.cost_usd == 0.75
    assert summary.cost_source == "mixed"
    assert summary.cost_coverage == "partial"

    all_unknown = summarize_job_seats([_job(unknown)])[0]
    assert all_unknown.cost_usd is None
    assert all_unknown.cost_source == "quota/unavailable"
    assert all_unknown.cost_coverage == "unknown"


def test_row_fits_line_budget() -> None:
    """The largest supported row, including cost provenance, fits one JSONL line."""
    row = AttemptUsageRow(
        ts="t" * 64,
        attempt_uid="a" * 64,
        job_id="j" * 64,
        feature_id="f" * 64,
        task_id="k" * 64,
        attempt=1,
        seat_label="s" * 32,
        backend="b" * 32,
        configured_model="m" * 200,
        resolved_model="r" * 200,
        terminal="c" * 16,
        error_class="e" * 120,
        enforcement="o" * 16,
        total_cost_usd=1.0,
        cost_source="p" * 32,
        cost_coverage="c" * 32,
        turn_series=[(number, 1000, 1000) for number in range(1, 102)],
    )

    assert len(row.model_dump_json().encode("utf-8")) < MAX_LINE_BYTES


def test_measurement_projection_keeps_nulls() -> None:
    """The report projection preserves absent counters and cost rather than inventing zeroes."""
    row = AttemptUsageRow(
        ts="2026-12-04T00:00:00+00:00",
        attempt_uid="a" * 8,
        feature_id="FEAT-966",
        task_id="TASK-6058",
        attempt=1,
    )

    projection = measurement_projection(row)

    assert projection["input_tokens"] is None
    assert projection["output_tokens"] is None
    assert projection["cost_usd"] is None
    assert projection["cost_source"] == "unavailable"
    assert projection["cost_coverage"] == "unknown"


def test_usage_attribution_dispatch_kind() -> None:
    """Google CLI and managed-agent seats receive their distinct dispatch attribution."""
    engine = SddCoderEngine.__new__(SddCoderEngine)
    ctx = SimpleNamespace(feature_id="FEAT-966")
    task = SimpleNamespace(task_id="TASK-6058")
    seats = {
        "google_coding": RosterSeat(label="coding", backend="google_coding", model="m"),
        "gemini": RosterSeat(label="gemini", backend="gemini", model="m"),
        # Registration in DevAgentBackend belongs to TASK-6068; attribution only reads these attributes.
        "google_antigravity": SimpleNamespace(label="antigravity", backend="google_antigravity", model="m"),
    }

    kinds = {
        backend: engine._usage_attribution_for(ctx, task, seat, attempt_uid="attempt-1", execution_id="").dispatch_kind
        for backend, seat in seats.items()
    }

    assert kinds == {"google_coding": "cli", "gemini": "cli", "google_antigravity": "sdk"}


def test_cost_round_trip_journal_jsonl_summary(tmp_path) -> None:
    """Cost survives collector, JSONL row, job journal summary, and report projection."""
    collector = AttemptTelemetryCollector(
        attempt=1,
        seat=RosterSeat(label="a", backend="google_coding", model="m"),
        attempt_uid="a" * 8,
        job_id="job-1",
    )
    collector.on_attempt_telemetry(
        AttemptTelemetry(total_cost_usd=0.5, cost_source="provider", cost_coverage="total_reported")
    )
    record = collector.record()
    row = build_attempt_row(
        record,
        feature_id="FEAT-966",
        job_id="job-1",
        task_id="TASK-6058",
        declared_files=4,
    )
    line_path = tmp_path / "FEAT-966.jsonl"
    line_path.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    reloaded_row = AttemptUsageRow.model_validate_json(line_path.read_text(encoding="utf-8"))
    journal_path = tmp_path / "job-1.json"
    journal_path.write_text(_job(record).model_dump_json(), encoding="utf-8")
    reloaded_job = CoderJob.model_validate_json(journal_path.read_text(encoding="utf-8"))

    summary = summarize_job_seats([reloaded_job])[0]
    projection = measurement_projection(reloaded_row)

    assert (summary.cost_usd, summary.cost_source, summary.cost_coverage) == (0.5, "provider", "total_reported")
    assert (projection["cost_usd"], projection["cost_source"], projection["cost_coverage"]) == (
        0.5,
        "provider",
        "total_reported",
    )


def test_row_without_an_observed_span_has_unknown_duration() -> None:
    """A native attempt never observed to end must not report a zero wall clock."""
    unseen = _record().model_copy(update={"duration_s": 0.0})
    row = build_attempt_row(unseen, feature_id="FEAT-1047", job_id="", task_id="TASK-1", declared_files=None)

    assert row.duration_s is None
