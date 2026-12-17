# TASK-6509: Turn performance recorder and summary model

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 "Data Models" and §3 Module 1. Every other task records into, or reads from, the
per-turn recorder created here: the frozen `TurnPerformanceMetrics` summary, the
`TurnPerformanceRecorder` aggregator, the `capture_turn_performance()` ContextVar scope and the
`server_timing_header()` renderer. This task is the root of the task graph.

---

## Scope

**Ladder**: R7 · reuses lifecycle round schema (`core/events/lifecycle/events/client.py:227`) and existing metrics (`observability/subscribers/metrics.py:56`) · est. 130 LOC (M1 recorder share)

- Create `parrot/observability/turn.py` with `TurnPerformanceMetrics`, `TurnPerformanceRecorder`,
  `capture_turn_performance()`, `current_turn_recorder()` (internal accessor used by M2–M4) and
  `server_timing_header()`.
- Use a monotonic clock (`time.perf_counter_ns`), convert to milliseconds once at `finish()`.
- `capture_turn_performance()` OWNS a new recorder when none is active, or BORROWS the active one
  (nested call). Only the owner finishes it. Context is restored on every exit; the original
  exception is preserved.
- Late `add()` / `record_encoder()` calls after `finish()` are ignored and never mutate the summary.
- Unknown field names or nonfinite/negative values are dropped and set coverage to `partial`.
- Add `test_summary_clock` tests to `test_metrics_subscriber.py` (the spec's declared M1 test file).

**NOT in scope**: the lifecycle event and metric subscription (TASK-6510), bot/HTTP wiring
(TASK-6511, TASK-6512), provider/tool recording (TASK-6513, TASK-6514), catalog/encoder (TASK-6515).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/observability/turn.py` | CREATE | Summary model, recorder, capture scope, Server-Timing renderer |
| `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` | MODIFY | Add `test_summary_clock` cases |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict  # pydantic v2, declared at packages/ai-parrot/pyproject.toml:54
from contextvars import ContextVar  # stdlib
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py:22
@pytest.fixture
def metrics_setup():  # returns (EventRegistry, InMemoryMetricReader); not needed by recorder tests
# packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py:46
async def test_full_cycle_records_request_and_tokens(metrics_setup) -> None:  # anchor, occurrences: 1
```

### Does NOT Exist
- ~~`parrot.observability.turn`~~ — the module does not exist yet; this task creates it.
- ~~`TurnPerformanceMetrics`~~, ~~`TurnPerformanceRecorder`~~, ~~`capture_turn_performance`~~,
  ~~`server_timing_header`~~ — none exist anywhere in `packages/*/src` (verified with `rg`).
- ~~`parrot.auth.retry_safety.TurnExecutionTracker`~~ as a substitute — it tracks retry safety
  (dispatch/body marks), NOT performance. Do not reuse or extend it.
- ~~`parrot.observability.context.current_turn`~~ — no such ContextVar; define your own in `turn.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/observability/turn.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Pydantic v2 frozen model with `extra="forbid"` — spec §2 Data Models.
- No prompts, tool payloads, identities, dataset names or model keys may ever be stored — only the
  fixed numeric/bounded fields (AC2).
- Zero means "observed absence"; `None` means unknown. Never fabricate zeros for a field nobody
  recorded (AC4).
- Concurrent turns on one bot must be independent: state lives only in the ContextVar-bound
  recorder, never on the bot.
- No `print`; use `logging.getLogger(__name__)`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `turn.py` with the block below — *why*: it fixes the field set every later task writes to.
2. Fill in `TurnPerformanceRecorder.add` — *why*: counters sum, `*_ms` fields sum measured intervals (they may overlap; spec §2).
3. Fill in `finish()` so a second call returns the identical object — *why*: AC2 repeated close.
4. Fill in `capture_turn_performance` own/borrow logic — *why*: nested `ask` must not emit twice.
5. Add the tests — *why*: `test_summary_clock` in spec §4.

### `packages/ai-parrot/src/parrot/observability/turn.py` (CREATE)
```python
"""Per-turn performance summary (FEAT-1037).

One bounded recorder per logical turn, bound through a ContextVar. Records only numeric,
bounded fields — never prompts, payloads, identities or dataset names.
"""
from __future__ import annotations

import contextlib
import logging
import math
import time
from contextvars import ContextVar
from typing import Iterator, Literal, Optional

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

_DURATION_FIELDS = frozenset({
    "scoped_setup_ms", "catalog_resolution_ms", "dataset_fetch_ms", "snapshot_wait_ms",
    "embedding_acquisition_ms", "llm_duration_ms", "tool_duration_ms", "first_chunk_ms",
})
_COUNTER_FIELDS = frozenset({
    "llm_rounds", "tool_rounds", "provider_attempts", "retries", "auxiliary_calls", "repair_calls",
    "tool_dispatches", "tool_calls", "tool_failures", "dataset_cache_hits", "dataset_cache_misses",
})
_SERVER_TIMING_NAMES = {
    "scoped_setup_ms": "setup", "catalog_resolution_ms": "catalog", "dataset_fetch_ms": "fetch",
    "snapshot_wait_ms": "wait", "embedding_acquisition_ms": "encoder", "llm_duration_ms": "llm",
    "tool_duration_ms": "tool", "first_chunk_ms": "first",
}

_current_recorder: ContextVar[Optional["TurnPerformanceRecorder"]] = ContextVar(
    "parrot_turn_performance_recorder", default=None
)


class TurnPerformanceMetrics(BaseModel):
    """Validate the fixed fields in spec §2. Reject negative, nonfinite and unlisted values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    boundary: Literal["direct", "agent_talk"]
    streaming: bool
    status: Literal["success", "failed", "paused", "cancelled", "closed"]
    coverage: Literal["complete", "partial"]
    total_ms: float
    scoped_setup_ms: float | None = None
    catalog_resolution_ms: float | None = None
    dataset_fetch_ms: float | None = None
    snapshot_wait_ms: float | None = None
    embedding_acquisition_ms: float | None = None
    llm_duration_ms: float | None = None
    tool_duration_ms: float | None = None
    first_chunk_ms: float | None = None
    llm_rounds: int | None = None
    tool_rounds: int | None = None
    provider_attempts: int | None = None
    retries: int | None = None
    auxiliary_calls: int | None = None
    repair_calls: int | None = None
    tool_dispatches: int | None = None
    tool_calls: int | None = None
    tool_failures: int | None = None
    dataset_cache_hits: int | None = None
    dataset_cache_misses: int | None = None
    embedding_model_reused: bool | None = None
    # FILL IN: field validators rejecting negative / nonfinite numbers — bounded by spec §2 "Nonnegative"


class TurnPerformanceRecorder:
    """Aggregate only bounded labels and numeric values. Never store prompts, tool payloads or identity."""

    def __init__(self, *, boundary: str, streaming: bool) -> None:
        self.boundary = boundary
        self.streaming = streaming
        self.summary: TurnPerformanceMetrics | None = None
        self._started_ns = time.perf_counter_ns()
        self._values: dict[str, int | float] = {}
        self._encoder_reused: bool | None = None
        self._partial = False

    @property
    def finished(self) -> bool:
        """True once ``finish`` froze the summary."""
        return self.summary is not None

    def mark_partial(self) -> None:
        """Flag lost or unknown observations (coverage becomes ``partial``)."""
        self._partial = True

    def add(self, field: str, value: int | float) -> None:
        """Accept only known counters or milliseconds. Ignore late samples and flag invalid observations."""
        if self.finished:
            return
        if field not in _DURATION_FIELDS and field not in _COUNTER_FIELDS:
            self._partial = True
            logger.debug("turn performance: dropped unknown field %s", field)
            return
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            self._partial = True
            return
        # FILL IN: first_chunk_ms keeps the FIRST value only; others sum — bounded by spec §2 "first nonempty output"
        self._values[field] = self._values.get(field, 0) + value

    def record_encoder(self, reused: bool | None) -> None:
        """Record a known acquisition once. Prefer a cold load over a hit if both occur."""
        if self.finished or reused is None:
            return
        # FILL IN: False (cold load) wins over True — bounded by spec §3 M1 skeleton docstring
        self._encoder_reused = reused if self._encoder_reused is None else (self._encoder_reused and reused)

    def finish(self, status: str) -> TurnPerformanceMetrics:
        """Freeze once and return the same immutable terminal result on repeated close."""
        if self.summary is not None:
            return self.summary
        total_ms = (time.perf_counter_ns() - self._started_ns) / 1_000_000
        # FILL IN: build TurnPerformanceMetrics from self._values (ints for counters, floats for *_ms),
        # coverage = "partial" if self._partial else "complete"; on ValidationError fall back to a
        # summary with only required fields and coverage "partial" — bounded by AC2/AC4
        raise NotImplementedError


def current_turn_recorder() -> TurnPerformanceRecorder | None:
    """Return the active, unfinished recorder or None (the disabled path costs one ContextVar read)."""
    recorder = _current_recorder.get()
    return recorder if recorder is not None and not recorder.finished else None


@contextlib.contextmanager
def capture_turn_performance(
    *, boundary: str = "direct", streaming: bool = False
) -> Iterator[TurnPerformanceRecorder]:
    """Own or borrow the current measurement. Restore context on every exit and preserve the original error."""
    active = current_turn_recorder()
    if active is not None:
        yield active  # borrowed: a nested call never finishes the owner's turn
        return
    recorder = TurnPerformanceRecorder(boundary=boundary, streaming=streaming)
    token = _current_recorder.set(recorder)
    try:
        yield recorder
    # FILL IN: on BaseException map CancelledError -> "cancelled", GeneratorExit -> "closed", other -> "failed",
    # call recorder.finish(status) and re-raise unchanged; on normal exit finish("success") unless already finished
    # (callers may finish earlier with "paused") — bounded by AC1/AC2
    finally:
        _current_recorder.reset(token)


def server_timing_header(performance: TurnPerformanceMetrics) -> str:
    """Render measured, non-null durations as a Server-Timing value. Never include identifiers."""
    parts = [f"app;dur={performance.total_ms:.1f}"]
    for field, name in _SERVER_TIMING_NAMES.items():
        value = getattr(performance, field)
        if value is not None:
            parts.append(f"{name};dur={value:.1f}")
    return ", ".join(parts)
```
**Why this shape**: the field list is the spec §3 M1 skeleton verbatim and is not renegotiable.
`current_turn_recorder()` is the single read path for M2–M4, so the disabled path stays one
ContextVar lookup (AC1). Borrowing (yield the active recorder without finishing) is what makes a
nested `ask` count into the outer turn and emit nothing itself.

### `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def test_full_cycle_records_request_and_tokens(metrics_setup) -> None:' packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py)
# APPEND at end of file (the new tests do not use the anchor's fixture)
from parrot.observability.turn import (  # noqa: E402
    TurnPerformanceRecorder,
    capture_turn_performance,
    current_turn_recorder,
    server_timing_header,
)


class TestSummaryClock:
    """FEAT-1037 test_summary_clock."""

    def test_overlapping_intervals_sum_and_total_is_wall_time(self, monkeypatch) -> None:
        # FILL IN: monkeypatch time.perf_counter_ns in parrot.observability.turn; two overlapping
        # tool intervals sum in tool_duration_ms while total_ms == elapsed fake clock
        ...

    def test_null_versus_zero(self) -> None:
        # FILL IN: an unrecorded field is None; add("tool_calls", 0) yields 0
        ...

    def test_unknown_and_nonfinite_values_mark_partial(self) -> None:
        # FILL IN: add("prompt", 1), add("llm_rounds", float("nan")), add("tool_calls", -1) -> coverage partial
        ...

    def test_finish_once_and_late_activity_ignored(self) -> None:
        # FILL IN: finish twice returns the same object; add() after finish does not change it
        ...

    def test_nested_capture_borrows(self) -> None:
        # FILL IN: inner capture yields the same recorder; only outer exit finishes; context restored
        ...

    def test_error_status_and_exception_preserved(self) -> None:
        # FILL IN: ValueError inside capture -> re-raised, summary.status == "failed"
        ...

    def test_server_timing_omits_nulls(self) -> None:
        # FILL IN: only app + measured durations appear; no identifiers
        ...
```
**Why**: the spec's Validation Contract names this file for M1; appending keeps the existing
`MetricsSubscriber` tests untouched.

### FILL IN checklist
- [ ] `TurnPerformanceMetrics` validators — reject negative/nonfinite; bounded by spec §2
- [ ] `TurnPerformanceRecorder.add` — `first_chunk_ms` first-value-only; bounded by spec §2
- [ ] `TurnPerformanceRecorder.finish` — build/freeze, partial fallback on invalid data; bounded by AC2/AC4
- [ ] `capture_turn_performance` — status mapping, re-raise unchanged; bounded by AC1/AC2
- [ ] All `TestSummaryClock` bodies

---

## Acceptance Criteria

- [ ] `from parrot.observability.turn import TurnPerformanceMetrics, capture_turn_performance, server_timing_header` works
- [ ] Repeated `finish()` returns the same frozen object; late samples are ignored (AC2)
- [ ] Unknown/invalid samples set coverage `partial`; unrecorded fields stay `None` (AC4)
- [ ] Nested capture borrows; only the owner finishes (AC1)
- [ ] `ruff check` clean on both files; tests pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py -q`

---

## Test Specification

See the `TestSummaryClock` scaffold in the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-turn-performance-metrics --feature-id FEAT-1037`).
2. Read the spec; verify the Codebase Contract; mark the task in-progress in `sdd/tasks/index/agent-turn-performance-metrics.json`.
3. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files, then `parrot sdd task close TASK-6509 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6509
- Feature: agent-turn-performance-metrics
- Implementation SHA: ffd724407f183b566e907cfdd7c08fd926cf0fb5
- Closed at (UTC): 2026-12-16T23:50:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 84s · Tokens: 485700/6468 |
