"""Invocation lifecycle events.

FEAT-176 — Lifecycle Events System.

Covers: before/after/failed agent invocations (ask, ask_stream, conversation).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from navigator_eventbus.lifecycle.base import LifecycleEvent
from navigator_eventbus.lifecycle.trace import TraceContext

if TYPE_CHECKING:
    from parrot.observability.turn import TurnPerformanceMetrics


@dataclass(frozen=True)
class BeforeInvokeEvent(LifecycleEvent):
    """Emitted just before an agent invocation begins.

    Attributes:
        agent_name: Name of the invoking agent.
        method: The method being called (``"ask"``, ``"ask_stream"``,
            ``"conversation"``).
        question: The user's input question (may be truncated for safety).
        user_id: Optional user identifier.
        session_id: Optional session identifier.
    """

    agent_name: str = ""
    method: str = ""                   # "ask" | "ask_stream" | "conversation"
    question: str = ""
    user_id: Optional[str] = None
    session_id: Optional[str] = None


@dataclass(frozen=True)
class AfterInvokeEvent(LifecycleEvent):
    """Emitted after a successful agent invocation completes.

    NOT emitted when the invocation fails (InvokeFailedEvent is used instead).

    Attributes:
        agent_name: Name of the invoking agent.
        method: The method that was called.
        duration_ms: Wall-clock time in milliseconds.
        input_tokens: Input token count (if available from the LLM response).
        output_tokens: Output token count (if available from the LLM response).
        tenant: Optional server-resolved tenant identifier.
        user_id: Optional user identifier for usage attribution.
        session_id: Optional session identifier for correlation.
        question: Full question of the turn (FEAT-971); in-process only.
        response: Persisted answer text, None for structured-only output (FEAT-971); in-process only.
        turn_id: Turn identifier, equal to the persisted turn's id (FEAT-971).
    """

    agent_name: str = ""
    method: str = ""
    duration_ms: float = 0.0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    tenant: Optional[str] = None  # FEAT-710: server-resolved tenant
    user_id: Optional[str] = None  # FEAT-710: per-user attribution
    session_id: Optional[str] = None  # FEAT-710: per-session correlation
    question: Optional[str] = None  # FEAT-971: full question of the turn
    response: Optional[str] = None  # FEAT-971: persisted answer text (None for structured-only output)
    turn_id: Optional[str] = None  # FEAT-971: turn identifier for correlation


@dataclass(frozen=True)
class InvokeFailedEvent(LifecycleEvent):
    """Emitted when an agent invocation raises an unhandled exception.

    AfterInvokeEvent is NOT emitted when this event fires.

    Attributes:
        agent_name: Name of the invoking agent.
        method: The method that was called.
        duration_ms: Wall-clock time in milliseconds until failure.
        error_type: ``type(exc).__name__`` of the exception.
        error_message: String representation of the exception.
        tenant: Optional server-resolved tenant identifier.
        user_id: Optional user identifier for usage attribution.
        session_id: Optional session identifier for correlation.
        question: Full question of the failed turn (FEAT-971); in-process only.
        turn_id: Turn identifier when assigned before the failure, else None (FEAT-971).
    """

    agent_name: str = ""
    method: str = ""
    duration_ms: float = 0.0
    error_type: str = ""
    error_message: str = ""
    tenant: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    question: Optional[str] = None  # FEAT-971: full question of the failed turn
    turn_id: Optional[str] = None  # FEAT-971: turn id when assigned before the failure


#: FEAT-971 — conversation-content fields that every exporter ai-parrot ships drops.
INVOKE_CONTENT_FIELDS: frozenset[str] = frozenset({"question", "response"})
#: FEAT-971 — the events whose INVOKE_CONTENT_FIELDS exporters drop (BeforeInvokeEvent is NOT one).
INVOKE_CONTENT_EVENTS: tuple[type, ...] = (AfterInvokeEvent, InvokeFailedEvent)


@dataclass(frozen=True)
class TurnPerformanceEvent(LifecycleEvent):
    """Emitted once per completed turn when ``collect_turn_performance`` is enabled (FEAT-1037).

    Carries no user, session, tenant or content fields.

    Attributes:
        agent_name: Name of the agent that owned the turn.
        performance: The frozen per-turn summary. Mapping input is validated into
            :class:`TurnPerformanceMetrics`; ``None`` means no summary was available.
    """

    agent_name: str = ""
    performance: Optional[TurnPerformanceMetrics] = None

    def __post_init__(self) -> None:
        """Validate mapping input into the frozen summary without importing at module load."""
        from parrot.observability.turn import TurnPerformanceMetrics

        if self.performance is None or isinstance(self.performance, TurnPerformanceMetrics):
            return
        object.__setattr__(self, "performance", TurnPerformanceMetrics.model_validate(self.performance))

    def to_dict(self) -> dict:
        """Serialize like :class:`LifecycleEvent`, projecting the typed summary as a mapping.

        The key set and JSON representation are unchanged from the previous mapping payload,
        including ``event_class`` and the strict JSON validation pass.
        """
        out: dict = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, TraceContext):
                value = value.to_dict()
            elif isinstance(value, datetime):
                value = value.isoformat()
            elif isinstance(value, tuple):
                value = list(value)
            elif f.name == "performance" and value is not None:
                value = value.model_dump()
            out[f.name] = value

        out["event_class"] = type(self).__name__
        try:
            json.dumps(out)
        except TypeError as exc:
            raise TypeError(
                f"{type(self).__name__}.to_dict() produced a "
                f"non-JSON-serializable value: {exc}"
            ) from exc
        return out
