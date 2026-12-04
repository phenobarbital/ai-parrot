"""Scoped original-message identity for HITL-aware agents."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from .events import HitlLifecycleEvent
from .journal import HitlEventJournal


class HitlMessageContext(BaseModel):
    """Immutable trusted original-message context suitable for resume."""

    model_config = ConfigDict(frozen=True)

    correlation_id: str
    source_message_id: str
    received_at: datetime
    source_agent: str
    user_id: str | None = None
    session_id: str | None = None
    channel: str | None = None


_message_context: ContextVar[HitlMessageContext | None] = ContextVar("hitl_message", default=None)


def current_hitl_message() -> HitlMessageContext | None:
    """Return this operation's context without performing I/O."""

    return _message_context.get()


def _require_utc(timestamp: datetime) -> datetime:
    """Return an aware UTC timestamp or reject untrusted wall-clock values."""

    if timestamp.tzinfo is None or timestamp.utcoffset() != UTC.utcoffset(timestamp):
        raise ValueError("received_at must be a timezone-aware UTC datetime")
    return timestamp


@asynccontextmanager
async def hitl_message_scope(
    journal: HitlEventJournal,
    *,
    question: str,
    source_agent: str,
    user_id: str | None,
    session_id: str | None,
    channel: str | None = None,
    received_at: datetime | None = None,
    resume_context: HitlMessageContext | None = None,
) -> AsyncIterator[HitlMessageContext]:
    """Append fresh ingress before yielding, or reuse a trusted context.

    Args:
        journal: Durable journal bound to the current agent.
        question: Complete original message text. Callers must exclude credentials
            and binary attachment bodies.
        source_agent: Trusted identifier of the receiving agent.
        user_id: Authenticated user identity, or ``None`` when unavailable.
        session_id: Trusted application session identifier, when available.
        channel: Trusted ingress channel name, when available.
        received_at: Server receipt time. Defaults to the current UTC time.
        resume_context: Server-loaded context restored for a resumed operation.

    Yields:
        The immutable context active for the whole operation.

    Raises:
        ValueError: If a fresh or restored receipt timestamp is not UTC-aware.
        HitlAuditUnavailable: If the journal cannot durably append fresh ingress.
    """

    active_context = current_hitl_message()
    if active_context is not None:
        context = active_context
    elif resume_context is not None:
        _require_utc(resume_context.received_at)
        context = resume_context
    else:
        receipt_time = _require_utc(received_at or datetime.now(UTC))
        correlation_id = str(uuid4())
        source_message_id = str(uuid4())
        context = HitlMessageContext(
            correlation_id=correlation_id,
            source_message_id=source_message_id,
            received_at=receipt_time,
            source_agent=source_agent,
            user_id=user_id,
            session_id=session_id,
            channel=channel,
        )
        authenticated_user_id = user_id if user_id and user_id != "anonymous" else None
        receipt = HitlLifecycleEvent(
            event_id=source_message_id,
            event_name="hitl.message.received",
            occurred_at=receipt_time,
            correlation_id=correlation_id,
            source_message_id=source_message_id,
            actor_kind="human" if authenticated_user_id is not None else "unknown",
            actor_id=authenticated_user_id,
            source_agent=source_agent,
            session_id=session_id,
            channel=channel,
            details={"question": question},
        )
        await journal.append(receipt)

    token = _message_context.set(context)
    try:
        yield context
    finally:
        _message_context.reset(token)


__all__ = ["HitlMessageContext", "current_hitl_message", "hitl_message_scope"]
