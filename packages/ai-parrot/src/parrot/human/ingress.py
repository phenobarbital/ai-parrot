"""Scoped original-message identity for HITL-aware agents."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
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


#: Receipt text for audio, whose words are not known when it arrives.
_AUDIO_INGRESS_QUESTION = "[audio input: transcript unavailable at receipt]"


def _voice_adapter_scope(
    bot: Any, *, question: str, user_id: str | None, session_id: str | None
) -> AbstractAsyncContextManager[Any]:
    """Return the ingress scope a trusted voice adapter opens around one turn.

    Args:
        bot: Bot receiving the turn; nothing is recorded unless it has a bound journal.
        question: Original message text, or :data:`_AUDIO_INGRESS_QUESTION`.
        user_id: Authenticated identity only; ``None`` records an unknown actor.
        session_id: Trusted voice session identifier.

    Returns:
        The message scope, or a no-op context.
    """

    journal = getattr(bot, "__dict__", {}).get("_hitl_journal")
    if journal is None or current_hitl_message() is not None:
        return nullcontext()
    return hitl_message_scope(
        journal,
        question=question,
        source_agent=bot.name,
        user_id=user_id,
        session_id=session_id,
        channel="voice",
    )


async def _stream_in_hitl_scope(
    journal: HitlEventJournal,
    stream_factory: Callable[[], AsyncIterator[Any]],
    **message: Any,
) -> AsyncIterator[Any]:
    """Run a response stream inside one ingress scope without leaking it.

    The context is bound only while the stream is producing or closing, so the
    consumer never observes it between chunks.

    Args:
        journal: Durable journal bound to the current agent.
        stream_factory: Builds the stream that must run inside the scope.
        **message: Keyword arguments of :func:`hitl_message_scope`.

    Yields:
        The items of the wrapped stream.
    """

    async with hitl_message_scope(journal, **message) as context:
        pass
    stream = stream_factory()
    try:
        while True:
            token = _message_context.set(context)
            try:
                item = await anext(stream)
            except StopAsyncIteration:
                return
            finally:
                _message_context.reset(token)
            yield item
    finally:
        token = _message_context.set(context)
        try:
            await stream.aclose()
        finally:
            _message_context.reset(token)


__all__ = ["HitlMessageContext", "current_hitl_message", "hitl_message_scope"]
