"""Unit tests for MetricsSubscriber.

FEAT-177 TASK-1231.
"""

from __future__ import annotations

import asyncio

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from parrot.core.events.lifecycle.events import (
    AfterClientCallEvent,
    BeforeClientCallEvent,
    ClientCallFailedEvent,
)
from navigator_eventbus.lifecycle.registry import EventRegistry
from navigator_eventbus.lifecycle.trace import TraceContext
from parrot.observability.subscribers.metrics import MetricsSubscriber, _DEFAULT_BUCKETS


@pytest.fixture
def metrics_setup():
    """Return (registry, reader) wired with InMemoryMetricReader."""
    reader = InMemoryMetricReader()
    mp = MeterProvider(metric_readers=[reader])
    sub = MetricsSubscriber(meter_provider=mp)
    reg = EventRegistry(forward_to_global=False)
    reg.add_provider(sub)
    return reg, reader


def _all_data_points(reader: InMemoryMetricReader):
    """Extract (metric_name, attributes_dict) pairs from reader snapshot."""
    data = reader.get_metrics_data()
    points = []
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                for dp in m.data.data_points:
                    points.append((m.name, dict(dp.attributes)))
    return points


@pytest.mark.asyncio
async def test_full_cycle_records_request_and_tokens(metrics_setup) -> None:
    """One request cycle → request counter + 2 token histogram data points."""
    reg, reader = metrics_setup
    tc = TraceContext.new_root()

    await reg.emit(BeforeClientCallEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
    ))
    await reg.emit(AfterClientCallEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
        duration_ms=1234.0, input_tokens=100, output_tokens=50,
        finish_reason="stop",
    ))

    points = _all_data_points(reader)
    names = {n for n, _ in points}
    assert "gen_ai.client.request.count" in names
    assert "gen_ai.client.token.usage" in names
    assert "gen_ai.client.operation.duration" in names

    token_points = [(n, a) for n, a in points if n == "gen_ai.client.token.usage"]
    types = {a["gen_ai.token.type"] for _, a in token_points}
    assert types == {"input", "output"}


@pytest.mark.asyncio
async def test_no_pii_in_labels(metrics_setup) -> None:
    """PII keys (user_id, session_id, etc.) must NEVER appear in metric labels."""
    reg, reader = metrics_setup
    tc = TraceContext.new_root()

    await reg.emit(BeforeClientCallEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
    ))

    points = _all_data_points(reader)
    for _, attrs in points:
        for key in attrs:
            assert key not in {
                "user_id", "session_id", "question", "prompt", "completion",
            }, f"PII key {key!r} found in metric labels"


@pytest.mark.asyncio
async def test_default_buckets() -> None:
    """Default histogram buckets are the LLM-tuned set from spec D6."""
    sub = MetricsSubscriber()
    assert sub._buckets == _DEFAULT_BUCKETS
    assert sub._buckets == [0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 30.0, 60.0]


@pytest.mark.asyncio
async def test_error_increments_counter(metrics_setup) -> None:
    """ClientCallFailedEvent increments gen_ai.client.error.count."""
    reg, reader = metrics_setup
    tc = TraceContext.new_root()

    await reg.emit(ClientCallFailedEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
        duration_ms=10.0, error_type="APIError", error_message="boom",
    ))

    points = _all_data_points(reader)
    err_points = [(n, a) for n, a in points if n == "gen_ai.client.error.count"]
    assert err_points, "gen_ai.client.error.count not found"
    assert err_points[0][1]["error.type"] == "APIError"


@pytest.mark.asyncio
async def test_no_cost_when_calculator_none(metrics_setup) -> None:
    """gen_ai.client.cost.total must not be incremented when calculator is None."""
    reg, reader = metrics_setup
    tc = TraceContext.new_root()

    await reg.emit(BeforeClientCallEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
    ))
    await reg.emit(AfterClientCallEvent(
        trace_context=tc, client_name="openai", model="gpt-4o",
        duration_ms=100.0, input_tokens=100, output_tokens=50,
    ))

    points = _all_data_points(reader)
    cost_points = [n for n, _ in points if n == "gen_ai.client.cost.total"]
    assert len(cost_points) == 0, "cost counter should not be present without calculator"


def test_custom_buckets_stored() -> None:
    """Custom histogram_buckets are stored as-is."""
    custom = [0.1, 0.5, 2.0, 10.0]
    sub = MetricsSubscriber(histogram_buckets=custom)
    assert sub._buckets == custom


from parrot.observability.turn import (  # noqa: E402
    TurnPerformanceRecorder,
    bind_turn_recorder,
    capture_turn_performance,
    current_turn_recorder,
    server_timing_header,
)


class TestSummaryClock:
    """FEAT-1037 test_summary_clock."""

    def test_overlapping_intervals_sum_and_total_is_wall_time(self, monkeypatch) -> None:
        """Two overlapping tool intervals sum; total_ms is the elapsed fake clock."""
        import parrot.observability.turn as turn_mod

        ticks = iter([1_000_000_000, 3_000_000_000])  # start, finish -> 2000 ms wall time
        monkeypatch.setattr(turn_mod.time, "perf_counter_ns", lambda: next(ticks))

        recorder = TurnPerformanceRecorder(boundary="direct", streaming=False)
        # Overlapping intervals: 0-1500 ms and 500-2000 ms both measured.
        recorder.add("tool_duration_ms", 1500.0)
        recorder.add("tool_duration_ms", 1500.0)
        summary = recorder.finish("success")

        assert summary.tool_duration_ms == 3000.0
        assert summary.total_ms == 2000.0
        assert summary.coverage == "complete"

    def test_null_versus_zero(self) -> None:
        """An unrecorded field stays None; an observed zero is recorded as 0."""
        recorder = TurnPerformanceRecorder(boundary="direct", streaming=False)
        recorder.add("tool_calls", 0)
        summary = recorder.finish("success")

        assert summary.tool_calls == 0
        assert summary.llm_rounds is None
        assert summary.tool_duration_ms is None

    def test_unknown_and_nonfinite_values_mark_partial(self) -> None:
        """Unknown fields, NaN and negative values are dropped and set coverage partial."""
        recorder = TurnPerformanceRecorder(boundary="direct", streaming=False)
        recorder.add("prompt", 1)
        recorder.add("llm_rounds", float("nan"))
        recorder.add("tool_calls", -1)
        summary = recorder.finish("success")

        assert summary.coverage == "partial"
        assert summary.llm_rounds is None
        assert summary.tool_calls is None
        assert not hasattr(summary, "prompt")

    def test_finish_once_and_late_activity_ignored(self) -> None:
        """finish() is one-shot; late add()/record_encoder() calls never mutate the summary."""
        recorder = TurnPerformanceRecorder(boundary="direct", streaming=False)
        recorder.add("llm_rounds", 1)
        first = recorder.finish("success")
        second = recorder.finish("failed")

        assert second is first
        assert first.status == "success"

        recorder.add("llm_rounds", 5)
        recorder.add("tool_duration_ms", 100.0)
        recorder.record_encoder(reused=False)
        recorder.mark_partial()

        assert first.llm_rounds == 1
        assert first.tool_duration_ms is None
        assert first.embedding_model_reused is None
        assert first.coverage == "complete"

    def test_nested_capture_borrows(self) -> None:
        """A nested capture borrows the active recorder; only the owner finishes it."""
        with capture_turn_performance(boundary="direct", streaming=False) as outer:
            assert current_turn_recorder() is outer
            with capture_turn_performance(boundary="agent_talk", streaming=True) as inner:
                assert inner is outer
                assert not outer.finished
            # Inner exit did not finish the borrowed recorder.
            assert not outer.finished
            assert current_turn_recorder() is outer
        # Outer exit finished it exactly once.
        assert outer.finished
        assert outer.summary is not None
        assert outer.summary.status == "success"
        assert outer.summary.boundary == "direct"
        assert outer.summary.streaming is False
        # Context is restored after the owner exits.
        assert current_turn_recorder() is None

    def test_error_status_and_exception_preserved(self) -> None:
        """An exception inside capture is re-raised unchanged; status becomes failed."""
        error = ValueError("boom")
        with pytest.raises(ValueError) as excinfo:
            with capture_turn_performance() as recorder:
                raise error
        assert excinfo.value is error
        assert recorder.summary is not None
        assert recorder.summary.status == "failed"
        assert current_turn_recorder() is None

    def test_server_timing_omits_nulls(self) -> None:
        """Only app plus measured durations appear; no identifiers are rendered."""
        recorder = TurnPerformanceRecorder(boundary="direct", streaming=False)
        recorder.add("llm_duration_ms", 830.12)
        recorder.add("tool_duration_ms", 210.4)
        recorder.add("llm_rounds", 2)  # counters never appear in the header
        summary = recorder.finish("success")

        header = server_timing_header(summary)
        parts = header.split(", ")
        assert parts[0] == f"app;dur={summary.total_ms:.1f}"
        assert "llm;dur=830.1" in parts
        assert "tool;dur=210.4" in parts
        assert len(parts) == 3
        for forbidden in ("catalog", "fetch", "wait", "encoder", "first", "setup", "rounds"):
            assert forbidden not in header


from parrot.core.events.lifecycle.events import TurnPerformanceEvent  # noqa: E402
from parrot.observability.turn import TurnPerformanceMetrics  # noqa: E402


@pytest.mark.asyncio
async def test_turn_performance_metrics(metrics_setup) -> None:
    """FEAT-1037: one event -> turn histogram + phase points with only bounded labels."""
    reg, reader = metrics_setup
    summary = TurnPerformanceMetrics(
        boundary="agent_talk",
        streaming=False,
        status="success",
        coverage="complete",
        total_ms=5680.0,
        catalog_resolution_ms=4600.0,
        llm_duration_ms=800.0,
    )
    await reg.emit(
        TurnPerformanceEvent(
            trace_context=TraceContext.new_root(),
            agent_name="a",
            performance=summary.model_dump(),
        )
    )

    points = _all_data_points(reader)
    turn_points = [(n, a) for n, a in points if n == "parrot.agent.turn.duration"]
    assert len(turn_points) == 1
    assert set(turn_points[0][1]) == {
        "parrot.agent.name",
        "parrot.turn.boundary",
        "parrot.turn.streaming",
        "parrot.turn.status",
        "parrot.turn.coverage",
    }
    assert turn_points[0][1]["parrot.agent.name"] == "a"
    assert turn_points[0][1]["parrot.turn.boundary"] == "agent_talk"
    assert turn_points[0][1]["parrot.turn.streaming"] is False
    assert turn_points[0][1]["parrot.turn.status"] == "success"
    assert turn_points[0][1]["parrot.turn.coverage"] == "complete"

    phase_points = [(n, a) for n, a in points if n == "parrot.agent.turn.phase.duration"]
    # Only the two non-null phases record a point; null phases record nothing.
    assert len(phase_points) == 2
    phases = {a["parrot.turn.phase"] for _, a in phase_points}
    assert phases == {"catalog_resolution", "llm_duration"}
    for _, attrs in phase_points:
        assert set(attrs) == {
            "parrot.agent.name",
            "parrot.turn.boundary",
            "parrot.turn.streaming",
            "parrot.turn.status",
            "parrot.turn.coverage",
            "parrot.turn.phase",
        }

    # No identity or content keys anywhere in the emitted labels.
    for _, attrs in points:
        for key in attrs:
            assert key not in {
                "user_id",
                "session_id",
                "tenant",
                "question",
                "response",
            }, f"identity/content key {key!r} found in turn metric labels"


def test_turn_event_has_no_identity_fields() -> None:
    """FEAT-1037: the event schema itself carries no user/session/tenant/content fields."""
    import dataclasses

    names = {f.name for f in dataclasses.fields(TurnPerformanceEvent)}
    for forbidden in ("user_id", "session_id", "tenant", "question", "response"):
        assert forbidden not in names


def test_turn_event_typed_payload_accepts_mapping_and_json() -> None:
    """FEAT-1057: the event validates mapping input but keeps its JSON wire contract."""
    import json

    summary = TurnPerformanceMetrics(
        boundary="agent_talk",
        streaming=True,
        status="success",
        coverage="complete",
        total_ms=12.5,
        first_chunk_ms=1.25,
    )
    from_model = TurnPerformanceEvent(trace_context=TraceContext.new_root(), agent_name="a", performance=summary)
    from_mapping = TurnPerformanceEvent(
        trace_context=TraceContext.new_root(), agent_name="a", performance=summary.model_dump()
    )

    assert from_model.performance is summary
    assert isinstance(from_mapping.performance, TurnPerformanceMetrics)
    assert from_mapping.performance == summary

    wire = from_model.to_dict()
    assert set(wire["performance"]) == set(summary.model_dump())
    assert wire["performance"]["first_chunk_ms"] == 1.25
    assert json.loads(json.dumps(wire))["performance"] == summary.model_dump()


def test_bind_turn_recorder_restores_on_exit_and_cancellation() -> None:
    """FEAT-1057: rebinding an existing recorder is token-scoped and never finishes it."""
    outer = TurnPerformanceRecorder(boundary="agent_talk", streaming=True)
    inner = TurnPerformanceRecorder(boundary="direct", streaming=False)

    with bind_turn_recorder(outer):
        assert current_turn_recorder() is outer
        with bind_turn_recorder(inner):
            assert current_turn_recorder() is inner
        assert current_turn_recorder() is outer
        with pytest.raises(asyncio.CancelledError):
            with bind_turn_recorder(inner):
                raise asyncio.CancelledError
        assert current_turn_recorder() is outer
        assert not inner.finished

    assert current_turn_recorder() is None
    assert not outer.finished


def test_mark_first_chunk_uses_recorder_clock_and_keeps_first(monkeypatch) -> None:
    """FEAT-1057: first-chunk timing starts with the recorder; later calls are no-ops."""
    import parrot.observability.turn as turn_mod

    ticks = iter([1_000_000_000, 1_250_000_000, 9_000_000_000])
    monkeypatch.setattr(turn_mod.time, "perf_counter_ns", lambda: next(ticks))
    recorder = TurnPerformanceRecorder(boundary="agent_talk", streaming=True)
    recorder.mark_first_chunk()
    recorder.mark_first_chunk()

    summary = recorder.finish("success")
    assert summary.first_chunk_ms == 250.0
