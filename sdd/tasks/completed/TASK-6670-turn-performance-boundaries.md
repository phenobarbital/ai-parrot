# TASK-6670: Type turn summaries and time the first AgentTalk chunk

**Feature**: FEAT-1057 — Dataset refresh isolation and turn measurements
**Spec**: `sdd/specs/bots-data-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:70cc7a962340`

## Context

- TurnPerformanceEvent.performance typed as dict; snapshot_wait_ms and AgentTalk first_chunk_ms gaps

## Scope

Type turn summaries and time the first AgentTalk chunk. Owns turn.py, abstract.py, typed event, subscriber and AgentTalk with independent tests. Restrict the work to the acceptance cases here. Keep catalog authorization, lazy fallback,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | TurnPerformanceEvent |
| `packages/ai-parrot/src/parrot/observability/turn.py` | MODIFY | TurnPerformanceRecorder.add, current_turn_recorder, capture_turn_performance |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | measured_turn, AbstractBot._emit_turn_performance |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | AgentTalk._handle_stream_response |
| `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` | MODIFY | test_turn_performance_metrics |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | TestAgentTalkTurnSummary, TestTurnScopeDirect.test_turn_performance_event_emitted |
| `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` | MODIFY | MetricsSubscriber._on_turn_performance |

## Codebase Contract

### Verified Imports

Use TurnPerformanceMetrics and current_turn_recorder from parrot.observability.turn. Reuse contextlib.contextmanager and time.perf_counter_ns. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

There is no public scope for rebinding an existing recorder.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/observability/turn.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/observability/subscribers/metrics.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py#TurnPerformanceEvent",
    "sym:packages/ai-parrot/src/parrot/observability/turn.py#TurnPerformanceRecorder.add",
    "sym:packages/ai-parrot/src/parrot/observability/turn.py#current_turn_recorder",
    "sym:packages/ai-parrot/src/parrot/observability/turn.py#capture_turn_performance",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#measured_turn",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._emit_turn_performance",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response",
    "sym:packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py#test_turn_performance_metrics",
    "sym:packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py#TestAgentTalkTurnSummary",
    "sym:packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py#TestTurnScopeDirect.test_turn_performance_event_emitted",
    "sym:packages/ai-parrot/src/parrot/observability/subscribers/metrics.py#MetricsSubscriber._on_turn_performance"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` (MODIFY)

```python
# TurnPerformanceEvent L104, 1 occurrence(s)
class TurnPerformanceEvent(LifecycleEvent):
```

Type performance with the frozen TurnPerformanceMetrics model. Retain optionality, mapping input and JSON round trips. Avoid circular imports.

### `packages/ai-parrot/src/parrot/observability/turn.py` (MODIFY)

```python
# TurnPerformanceRecorder.add L159, 1 occurrence(s)
def add(self, field: str, value: int | float) -> None:
# current_turn_recorder L217, 1 occurrence(s)
def current_turn_recorder() -> TurnPerformanceRecorder | None:
# capture_turn_performance L224, 1 occurrence(s)
def capture_turn_performance(*, boundary: str = "direct", streaming: bool = False) -> Iterator[TurnPerformanceRecorder]:
```

Expose a context manager for binding an existing recorder and restoring its token in finally. Add a first-chunk method using the recorder start clock and existing first-sample behavior.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)

```python
# measured_turn L181, 1 occurrence(s)
def measured_turn(*, streaming: bool):
# AbstractBot._emit_turn_performance L2119, 1 occurrence(s)
async def _emit_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
```

Use the public context manager around each anext and close, never across yield. Emit the typed summary once and retain hook and wire compatibility.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# AgentTalk._handle_stream_response L3822, 1 occurrence(s)
async def _handle_stream_response(
```

Mark the first delivered content chunk on the active recorder once for plain and SSE streams. Exclude metadata, errors and empty streams.

### `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` (MODIFY)

```python
# test_turn_performance_metrics L264, 1 occurrence(s)
async def test_turn_performance_metrics(metrics_setup) -> None:
```

Check model and mapping input, JSON compatibility, token restoration, cancellation and nested recorder reuse.

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (MODIFY)

```python
# TestAgentTalkTurnSummary L1363, 1 occurrence(s)
class TestAgentTalkTurnSummary:
# TestTurnScopeDirect.test_turn_performance_event_emitted L1319, 1 occurrence(s)
async def test_turn_performance_event_emitted(self):
```

Use the handler fake to verify one first sample across multiple chunks, absent on empty and non-streaming responses. Update event assertions to use model attributes and serialized keys.

### `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` (MODIFY)

```python
# MetricsSubscriber._on_turn_performance L384, 1 occurrence(s)
async def _on_turn_performance(self, event: TurnPerformanceEvent) -> None:
```

Convert the typed summary with model_dump before reading mapping keys. Keep missing payload safe.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Typed event serialization retains the existing JSON contract and sanitized fields.
- [ ] Streaming first-chunk timing is set once without a second summary or leaked recorder.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6670
- Feature: bots-data-tech-debt
- Implementation SHA: cbb889b6539e315cde54e32d8d10cc9b895013da
- Closed at (UTC): 2026-12-19T22:36:41+00:00
- Fix commits: ab1dca5cc8404f7c950e9cc99407b84c9634d2db

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| review_fix | coder-feedback:2fb884b1b3bb7aa9e871a8a3 - to_dict now delegates to LifecycleEvent.to_dict; 18 + 55 tests pass at ab1dca5cc8 (the merge-tier rerun reported cached targets). |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 670s · Tokens: 6491041 in / 133226 out |
