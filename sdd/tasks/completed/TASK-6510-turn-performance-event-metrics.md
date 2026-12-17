# TASK-6510: TurnPerformanceEvent and MetricsSubscriber turn histograms

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6509
**Assigned-to**: unassigned

---

## Context

Spec §2 "New Public Interfaces" (resolved open question: the summary is also sent as a lifecycle
event) and §3 Module 1. Defines `TurnPerformanceEvent` and subscribes the existing
`MetricsSubscriber` to it so OTel/Prometheus deployments get turn and phase histograms without a
new exporter.

---

## Scope

**Ladder**: R7 · reuses invoke events (`core/events/lifecycle/events/invoke.py:34`) and `MetricsSubscriber` (`observability/subscribers/metrics.py:56`) · est. 40 LOC (M1 event/metrics share)

- Add `TurnPerformanceEvent(LifecycleEvent)` to `invoke.py`, with `agent_name: str` and
  `performance: Optional[dict]` (the summary's `model_dump()`), and NO user/session/tenant/content field.
- Re-export it from `parrot.core.events.lifecycle.events` (import block + `__all__`).
- In `MetricsSubscriber`: create `parrot.agent.turn.duration` and `parrot.agent.turn.phase.duration`
  histograms (seconds), subscribe `_on_turn_performance`, label ONLY with `parrot.agent.name`,
  `parrot.turn.boundary`, `parrot.turn.streaming`, `parrot.turn.status`, `parrot.turn.coverage`
  (+ `parrot.turn.phase` on the phase histogram, from the fixed field list).
- Null phases record nothing.
- Add `test_turn_performance_metrics` tests.

**Spec adjustment (recorded, not a redesign)**: the spec skeleton types `performance` as
`TurnPerformanceMetrics | None`. `LifecycleEvent` requires every field to be JSON-serializable
(`to_dict()` validates with strict `json.dumps`), so the event carries
`TurnPerformanceMetrics.model_dump()` — the same frozen summary, serialized. Do not import
`parrot.observability.turn` from `invoke.py` (avoids an events → observability import cycle).

**NOT in scope**: emitting the event (TASK-6511, TASK-6512); `parrot.core.events.lifecycle/__init__.py`
re-export (not a declared edit site).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | Add `TurnPerformanceEvent` |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py` | MODIFY | Re-export it |
| `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` | MODIFY | Histograms + `_on_turn_performance` |
| `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` | MODIFY | `test_turn_performance_metrics` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from navigator_eventbus.lifecycle.base import LifecycleEvent  # verified: invoke.py:10
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent  # verified: events/__init__.py:19-23
from navigator_eventbus.lifecycle.registry import EventRegistry  # verified: test_metrics_subscriber.py:17
from navigator_eventbus.lifecycle.trace import TraceContext  # verified: test_metrics_subscriber.py:18
from parrot.observability.subscribers.metrics import MetricsSubscriber  # verified: test_metrics_subscriber.py:19
from parrot.observability.turn import TurnPerformanceMetrics  # created by TASK-6509 (tests only)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:33-34
@dataclass(frozen=True)
class AfterInvokeEvent(LifecycleEvent):   # fields: agent_name: str = "", method: str = "", duration_ms: float = 0.0, ...

# navigator_eventbus LifecycleEvent: trace_context: TraceContext (required), event_id, timestamp,
# source_type: str = "", source_name: str = ""; all fields must be JSON-serializable.

# packages/ai-parrot/src/parrot/observability/subscribers/metrics.py
class MetricsSubscriber:                                           # line 56
    def __init__(self, *, meter_provider=None, service_name="ai-parrot", histogram_buckets=None, cost_calculator=None)  # histograms via meter.create_histogram(name, unit="s", description=...)
    def register(self, registry: "EventRegistry") -> None:         # line 181
        registry.subscribe(InvokeFailedEvent, self._on_invoke_fail)  # line 194 (anchor, occurrences: 1)
    async def _on_invoke_after(self, event: AfterInvokeEvent) -> None:  # line 338 — pattern: record(ms/1000.0, attributes={...})

# packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py:19-23
from parrot.core.events.lifecycle.events.invoke import (
    BeforeInvokeEvent,
    AfterInvokeEvent,
    InvokeFailedEvent,
)
# __all__ at line 52, contains "InvokeFailedEvent" at line 61
```

### Does NOT Exist
- ~~`TurnPerformanceEvent`~~ — not defined anywhere yet.
- ~~`MetricsSubscriber._on_turn_performance`~~, ~~`parrot.agent.turn.duration`~~ — not defined yet.
- ~~`TENANT_ATTR` on turn metrics~~ — the turn event carries no tenant; do NOT add a tenant label.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/observability/subscribers/metrics.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py#AfterInvokeEvent",
    "sym:packages/ai-parrot/src/parrot/observability/subscribers/metrics.py#MetricsSubscriber",
    "sym:packages/ai-parrot/src/parrot/observability/subscribers/metrics.py#MetricsSubscriber.register"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the event class to `invoke.py` — *why*: the subscriber and emitters import it.
2. Re-export in `events/__init__.py` (import block and `__all__`) — *why*: the subscriber imports from the package, as for every other event.
3. Add the histograms, subscription and handler — *why*: spec resolved question "lifecycle event + metrics subscriber".
4. Add tests — *why*: cardinality and privacy are acceptance-critical (AC2).

### `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class AfterInvokeEvent(LifecycleEvent):' invoke.py)
# APPEND at end of file (after InvokeFailedEvent)


@dataclass(frozen=True)
class TurnPerformanceEvent(LifecycleEvent):
    """Emitted once per completed turn when ``collect_turn_performance`` is enabled (FEAT-1037).

    Carries no user, session, tenant or content fields.

    Attributes:
        agent_name: Name of the agent that owned the turn.
        performance: ``TurnPerformanceMetrics.model_dump()`` — the frozen per-turn summary.
    """

    agent_name: str = ""
    performance: Optional[dict] = None
```
**Why**: dict instead of the model keeps `LifecycleEvent.to_dict()` strict JSON validation passing.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.core.events.lifecycle.events.invoke import (' events/__init__.py)
# REPLACE the invoke import block (lines 19-23) with:
from parrot.core.events.lifecycle.events.invoke import (
    BeforeInvokeEvent,
    AfterInvokeEvent,
    InvokeFailedEvent,
    TurnPerformanceEvent,
)
# and in __all__, after "InvokeFailedEvent", add:
    "TurnPerformanceEvent",
```

### `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` (MODIFY)
```python
# 1) import block (lines 21-30): add TurnPerformanceEvent to the parrot.core.events.lifecycle.events import.

# 2) __init__: after the self._invoke_duration histogram, add:
        # FEAT-1037: per-turn summary histograms. Labels are bounded (see _on_turn_performance).
        self._turn_duration = meter.create_histogram(
            "parrot.agent.turn.duration",
            unit="s",
            description="Wall-clock duration of one logical agent turn in seconds.",
        )
        self._turn_phase_duration = meter.create_histogram(
            "parrot.agent.turn.phase.duration",
            unit="s",
            description="Measured phase time inside one agent turn in seconds (phases may overlap).",
        )

# 3) register(): occurrences: 1 (verified: grep -cF '        registry.subscribe(InvokeFailedEvent, self._on_invoke_fail)' metrics.py)
#    AFTER — insert below that line (verified: metrics.py:194)
        registry.subscribe(TurnPerformanceEvent, self._on_turn_performance)

# 4) new handler, after _on_invoke_fail:
    _TURN_PHASES = (
        "scoped_setup_ms", "catalog_resolution_ms", "dataset_fetch_ms", "snapshot_wait_ms",
        "embedding_acquisition_ms", "llm_duration_ms", "tool_duration_ms", "first_chunk_ms",
    )

    async def _on_turn_performance(self, event: TurnPerformanceEvent) -> None:
        """Record turn and phase durations. Labels: agent_name, boundary, streaming, status, coverage."""
        perf = event.performance or {}
        if "total_ms" not in perf:
            return
        base = {
            "parrot.agent.name": event.agent_name or "unknown",
            "parrot.turn.boundary": str(perf.get("boundary")),
            "parrot.turn.streaming": bool(perf.get("streaming")),
            "parrot.turn.status": str(perf.get("status")),
            "parrot.turn.coverage": str(perf.get("coverage")),
        }
        self._turn_duration.record(perf["total_ms"] / 1000.0, attributes=base)
        # FILL IN: for each phase in _TURN_PHASES with a non-None value, record value/1000.0 on
        # self._turn_phase_duration with {**base, "parrot.turn.phase": phase[:-3]} — bounded by AC2 (no other labels)
```
**Why**: same instrument style as `_on_invoke_after`; the label set is the closed list from the
spec, so cardinality stays bounded and no PII can leak (AC2).

### `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` (MODIFY)
```python
# APPEND at end of file (after TASK-6509's TestSummaryClock)
from parrot.core.events.lifecycle.events import TurnPerformanceEvent  # noqa: E402
from parrot.observability.turn import TurnPerformanceMetrics  # noqa: E402


@pytest.mark.asyncio
async def test_turn_performance_metrics(metrics_setup) -> None:
    """FEAT-1037: one event -> turn histogram + phase points with only bounded labels."""
    reg, reader = metrics_setup
    # FILL IN: emit TurnPerformanceEvent(trace_context=TraceContext.new_root(), agent_name="a",
    # performance=TurnPerformanceMetrics(boundary="agent_talk", streaming=False, status="success",
    # coverage="complete", total_ms=5680.0, catalog_resolution_ms=4600.0, llm_duration_ms=800.0).model_dump());
    # assert label keys == the five (+ parrot.turn.phase on phase points); phases with None record nothing;
    # no user_id/session_id/tenant keys anywhere
    ...


def test_turn_event_has_no_identity_fields() -> None:
    # FILL IN: dataclasses.fields(TurnPerformanceEvent) names contain none of user_id/session_id/tenant/question/response
    ...
```

### FILL IN checklist
- [ ] `_on_turn_performance` phase loop — bounded by AC2
- [ ] both test bodies

---

## Acceptance Criteria

- [ ] `from parrot.core.events.lifecycle.events import TurnPerformanceEvent` works and `to_dict()` succeeds with a dumped summary
- [ ] One event → one `parrot.agent.turn.duration` point + one phase point per non-null phase
- [ ] Labels limited to the five bounded keys (+ phase) — AC2
- [ ] Existing metrics tests still pass; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py -q`

---

## Test Specification

See the blueprint test scaffold above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-turn-performance-metrics --feature-id FEAT-1037`).
2. Confirm TASK-6509 is `done`; verify the contract; mark in-progress in the per-spec index.
3. Implement, complete every `FILL IN`, run validation with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6510 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6510
- Feature: agent-turn-performance-metrics
- Implementation SHA: a17c6bbbf7a47c24db1dbc6fcb4099ba4ca305bc
- Closed at (UTC): 2026-12-17T00:01:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 60s · Tokens: 326230/4452 |
