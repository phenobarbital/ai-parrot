"""Per-turn performance summary (FEAT-1037).

One bounded recorder per logical turn, bound through a ContextVar. Records only numeric,
bounded fields — never prompts, payloads, identities or dataset names.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from contextvars import ContextVar
from typing import Iterator, Literal, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

logger = logging.getLogger(__name__)

_DURATION_FIELDS = frozenset(
    {
        "scoped_setup_ms",
        "catalog_resolution_ms",
        "dataset_fetch_ms",
        "snapshot_wait_ms",
        "embedding_acquisition_ms",
        "llm_duration_ms",
        "tool_duration_ms",
        "first_chunk_ms",
    }
)
_COUNTER_FIELDS = frozenset(
    {
        "llm_rounds",
        "tool_rounds",
        "provider_attempts",
        "retries",
        "auxiliary_calls",
        "repair_calls",
        "tool_dispatches",
        "tool_calls",
        "tool_failures",
        "dataset_cache_hits",
        "dataset_cache_misses",
    }
)
_SERVER_TIMING_NAMES = {
    "scoped_setup_ms": "setup",
    "catalog_resolution_ms": "catalog",
    "dataset_fetch_ms": "fetch",
    "snapshot_wait_ms": "wait",
    "embedding_acquisition_ms": "encoder",
    "llm_duration_ms": "llm",
    "tool_duration_ms": "tool",
    "first_chunk_ms": "first",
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

    @field_validator(
        "total_ms",
        "scoped_setup_ms",
        "catalog_resolution_ms",
        "dataset_fetch_ms",
        "snapshot_wait_ms",
        "embedding_acquisition_ms",
        "llm_duration_ms",
        "tool_duration_ms",
        "first_chunk_ms",
    )
    @classmethod
    def _validate_nonnegative_finite(cls, value: float | None) -> float | None:
        """Reject negative and nonfinite millisecond values (spec §2 "Nonnegative")."""
        if value is None:
            return None
        if not math.isfinite(value) or value < 0:
            raise ValueError("duration must be a nonnegative finite number")
        return value

    @field_validator(
        "llm_rounds",
        "tool_rounds",
        "provider_attempts",
        "retries",
        "auxiliary_calls",
        "repair_calls",
        "tool_dispatches",
        "tool_calls",
        "tool_failures",
        "dataset_cache_hits",
        "dataset_cache_misses",
    )
    @classmethod
    def _validate_nonnegative_counter(cls, value: int | None) -> int | None:
        """Reject negative counters (spec §2 "Nonnegative")."""
        if value is None:
            return None
        if value < 0:
            raise ValueError("counter must be nonnegative")
        return value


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
        if field == "first_chunk_ms":
            # First nonempty user-visible output: keep the FIRST value only (spec §2).
            if field not in self._values:
                self._values[field] = value
            return
        self._values[field] = self._values.get(field, 0) + value

    def mark_first_chunk(self) -> None:
        """Record the first nonempty user-visible output once, timed from this recorder's start.

        ``add`` keeps the first sample, so repeated calls are harmless no-ops and do not read the clock.
        """
        if self.finished or "first_chunk_ms" in self._values:
            return
        self.add("first_chunk_ms", (time.perf_counter_ns() - self._started_ns) / 1_000_000)

    def record_encoder(self, reused: bool | None) -> None:
        """Record a known acquisition once. Prefer a cold load over a hit if both occur."""
        if self.finished or reused is None:
            return
        # False (cold load) wins over True — spec §3 M1 skeleton docstring.
        self._encoder_reused = reused if self._encoder_reused is None else (self._encoder_reused and reused)

    def finish(self, status: str) -> TurnPerformanceMetrics:
        """Freeze once and return the same immutable terminal result on repeated close."""
        if self.summary is not None:
            return self.summary
        total_ms = (time.perf_counter_ns() - self._started_ns) / 1_000_000
        coverage: Literal["complete", "partial"] = "partial" if self._partial else "complete"
        fields: dict[str, object] = {
            "boundary": self.boundary,
            "streaming": self.streaming,
            "status": status,
            "coverage": coverage,
            "total_ms": total_ms,
        }
        for name, value in self._values.items():
            fields[name] = float(value) if name in _DURATION_FIELDS else int(value)
        if self._encoder_reused is not None:
            fields["embedding_model_reused"] = self._encoder_reused
        try:
            self.summary = TurnPerformanceMetrics(**fields)  # type: ignore[arg-type]
        except ValidationError:
            # Never let invalid aggregated data break the turn: fall back to the
            # required fields only and flag the loss (AC2/AC4).
            logger.warning("turn performance: invalid aggregated values; emitting partial summary")
            self.summary = TurnPerformanceMetrics(
                boundary=self.boundary,  # type: ignore[arg-type]
                streaming=self.streaming,
                status=status,  # type: ignore[arg-type]
                coverage="partial",
                total_ms=total_ms,
            )
        return self.summary


def current_turn_recorder() -> TurnPerformanceRecorder | None:
    """Return the active, unfinished recorder or None (the disabled path costs one ContextVar read)."""
    recorder = _current_recorder.get()
    return recorder if recorder is not None and not recorder.finished else None


@contextlib.contextmanager
def bind_turn_recorder(recorder: TurnPerformanceRecorder) -> Iterator[TurnPerformanceRecorder]:
    """Bind an existing recorder as current for the block, restoring the previous one in ``finally``.

    Unlike :func:`capture_turn_performance`, this never creates or finishes a recorder. It is for
    boundaries that already own a recorder (AgentTalk) but delegate work to code expecting to find
    it through :func:`current_turn_recorder`.
    """
    token = _current_recorder.set(recorder)
    try:
        yield recorder
    finally:
        _current_recorder.reset(token)


@contextlib.contextmanager
def capture_turn_performance(*, boundary: str = "direct", streaming: bool = False) -> Iterator[TurnPerformanceRecorder]:
    """Own or borrow the current measurement. Restore context on every exit and preserve the original error."""
    active = current_turn_recorder()
    if active is not None:
        yield active  # borrowed: a nested call never finishes the owner's turn
        return
    recorder = TurnPerformanceRecorder(boundary=boundary, streaming=streaming)
    token = _current_recorder.set(recorder)
    try:
        yield recorder
    except BaseException as exc:
        if isinstance(exc, asyncio.CancelledError):
            status = "cancelled"
        elif isinstance(exc, GeneratorExit):
            status = "closed"
        else:
            status = "failed"
        recorder.finish(status)
        raise  # re-raise the original exception unchanged
    else:
        # Callers may finish earlier with "paused"; only the owner finishes (AC1/AC2).
        if not recorder.finished:
            recorder.finish("success")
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
