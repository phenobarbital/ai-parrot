"""Structured event models for HITL multi-tier escalation tier transitions.

Provides Pydantic event models emitted by :class:`~parrot.human.manager.HumanInteractionManager`
on every tier-transition decision.  Subscribers register via the
``on_event`` constructor kwarg on the manager.

Design decision (TASK-1280): the **hook pattern** was chosen over
``EventEmitterMixin`` inheritance.  The existing ``EventRegistry.emit()``
expects a ``LifecycleEvent`` (frozen dataclass) with ``TraceContext``,
``source_type``, etc. — a different base type than the Pydantic models
specified here.  Wiring the manager into that hierarchy would require
non-trivial MRO changes and couples HITL to the lifecycle-events
infrastructure unnecessarily.  The ``on_event`` hook is simpler, test-friendly,
and keeps HITL self-contained.

Event name strings use dot-namespaced convention:
- ``"hitl.tier.entered"``   — ``HitlTierEnteredEvent``
- ``"hitl.tier.advanced"``  — ``HitlTierAdvancedEvent``
- ``"hitl.tier.action_executed"`` — ``HitlTierActionExecutedEvent``
- ``"hitl.tier.action_failed"``   — ``HitlTierActionFailedEvent``
- ``"hitl.chain.exhausted"`` — ``HitlChainExhaustedEvent``
- ``"hitl.tier.decided"`` — ``HitlTierEvent`` (``kind`` ``approved`` / ``rejected``)
- ``"hitl.interaction.cancelled"`` — ``HitlTierEvent`` (``kind`` ``cancelled``)
- ``"hitl.tier.commented"`` — ``HitlTierEvent`` (``kind`` ``commented``): a comment attached after the decision

FEAT-194 — TASK-1280
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HitlTierEnteredEvent(BaseModel):
    """Emitted when the escalation cursor enters a tier for the first time.

    Attributes:
        interaction_id: UUID of the interaction being escalated.
        policy_id: Identifier of the escalation policy in use.
        tier_level: The tier level being entered (1-based).
        cause: What triggered the entry — ``"start"`` when the manager
            first resolves the policy; ``"timeout"``, ``"reject"``,
            ``"business_hours_off"``, or ``"action_failed"`` on
            subsequent advances.
        timestamp: UTC datetime of the event.
    """

    event_name: Literal["hitl.tier.entered"] = "hitl.tier.entered"
    interaction_id: str
    policy_id: Optional[str] = None
    tier_level: int
    cause: str
    timestamp: datetime = Field(default_factory=_utcnow)


class HitlTierAdvancedEvent(BaseModel):
    """Emitted when the escalation cursor moves from one tier to another.

    Attributes:
        interaction_id: UUID of the interaction being escalated.
        policy_id: Identifier of the escalation policy in use.
        from_level: The tier level being left.
        to_level: The tier level being entered.
        cause: Why the advance happened — ``"timeout"``, ``"reject"``,
            ``"business_hours_off"``, or ``"action_failed"``.
        timestamp: UTC datetime of the event.
    """

    event_name: Literal["hitl.tier.advanced"] = "hitl.tier.advanced"
    interaction_id: str
    policy_id: Optional[str] = None
    from_level: int
    to_level: int
    cause: str
    timestamp: datetime = Field(default_factory=_utcnow)


class HitlTierActionExecutedEvent(BaseModel):
    """Emitted after a NOTIFY or TICKET action completes successfully.

    Attributes:
        interaction_id: UUID of the interaction.
        policy_id: Escalation policy identifier.
        tier_level: Tier level on which the action ran.
        kind: The action kind (e.g. ``"email"``, ``"zammad"``,
            ``"webhook"``), taken from ``action_metadata.get("kind")``.
        action_metadata: The raw result dict returned by the action
            backend (may contain message, ticket_id, url, etc.).
        timestamp: UTC datetime of the event.
    """

    event_name: Literal["hitl.tier.action_executed"] = "hitl.tier.action_executed"
    interaction_id: str
    policy_id: Optional[str] = None
    tier_level: int
    kind: str
    action_metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utcnow)


class HitlTierActionFailedEvent(BaseModel):
    """Emitted when an action raises an exception or returns ``error=True``.

    Attributes:
        interaction_id: UUID of the interaction.
        policy_id: Escalation policy identifier.
        tier_level: Tier level on which the action failed.
        kind: The action kind that failed.
        reason: Human-readable failure description.
        timestamp: UTC datetime of the event.
    """

    event_name: Literal["hitl.tier.action_failed"] = "hitl.tier.action_failed"
    interaction_id: str
    policy_id: Optional[str] = None
    tier_level: int
    kind: str
    reason: str
    timestamp: datetime = Field(default_factory=_utcnow)


class HitlChainExhaustedEvent(BaseModel):
    """Emitted when the escalation chain terminates after exhausting all tiers.

    Attributes:
        interaction_id: UUID of the interaction.
        policy_id: Escalation policy identifier.
        timestamp: UTC datetime of the event.
    """

    event_name: Literal["hitl.chain.exhausted"] = "hitl.chain.exhausted"
    interaction_id: str
    policy_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=_utcnow)


TierEventKind = Literal[
    "entered",
    "approved",
    "rejected",
    "escalated",
    "timeout",
    "advanced",
    "action_executed",
    "action_failed",
    "exhausted",
    "cancelled",
    "commented",
]


class ResponseComment(BaseModel):
    """One vote's comment, as delivered in :attr:`HitlTierEvent.comments` (FEAT-996)."""

    respondent: str
    value: Any
    comment: Optional[str] = None
    comment_missing: bool = False


class HitlTierEvent(BaseModel):
    """One tier transition, as delivered to a tier/policy ``on_event`` callback.

    ``tier_level`` is the level the transition happened on (0 when no tier applies).
    ``respondent`` and ``value`` are set for ``approved`` / ``rejected`` only.
    ``cause`` carries the manager's cause string for ``entered`` / ``advanced`` /
    ``escalated`` / ``timeout``; ``action_metadata`` is set for ``action_executed``
    and carries ``{"reason": ...}`` for ``action_failed`` and ``cancelled``.
    ``comment`` / ``comment_missing`` describe the deciding response, while ``comments`` contains every vote.
    """

    kind: TierEventKind
    interaction_id: str
    policy_id: Optional[str] = None
    tier_level: int = 0
    tier_name: Optional[str] = None
    cause: Optional[str] = None
    respondent: Optional[str] = None
    value: Any = None
    originator: Optional[str] = None
    source_agent: Optional[str] = None
    question: Optional[str] = None
    action_metadata: Dict[str, Any] = Field(default_factory=dict)
    comment: Optional[str] = Field(default=None, exclude_if=lambda value: value is None)
    """approved/rejected: the decider's comment; commented: the amended comment."""
    comment_missing: bool = Field(default=False, exclude_if=lambda value: value is False)
    """True when the decision required a comment and none was given (soft enforcement)."""
    comments: List[ResponseComment] = Field(default_factory=list, exclude_if=lambda value: not value)
    """approved/rejected: every accumulated vote; commented: the amended vote only."""
    timestamp: datetime = Field(default_factory=_utcnow)


TierCallback = Callable[[HitlTierEvent], Awaitable[None]]
"""Async callable attached to a tier or policy; receives one :class:`HitlTierEvent`."""


HitlEventName = Literal[
    "hitl.message.received",
    "hitl.interaction.requested",
    "hitl.tier.entered",
    "hitl.dispatch.before",
    "hitl.dispatch.sent",
    "hitl.dispatch.failed",
    "hitl.response.received",
    "hitl.response.ignored",
    "hitl.response.approved",
    "hitl.response.rejected",
    "hitl.response.escalated",
    "hitl.response.commented",
    "hitl.tier.advanced",
    "hitl.tier.timed_out",
    "hitl.tier.action_before",
    "hitl.tier.action_executed",
    "hitl.tier.action_failed",
    "hitl.chain.exhausted",
    "hitl.interaction.approved",
    "hitl.interaction.rejected",
    "hitl.interaction.completed",
    "hitl.interaction.cancelled",
    "hitl.interaction.timed_out",
    "hitl.notification.before",
    "hitl.notification.sent",
    "hitl.notification.failed",
]

# Topics which only exist inside a policy tier. Dispatch and response topics also
# occur on policy-less interactions, where tier evidence is legitimately absent.
_TIER_EVENT_NAMES = {
    "hitl.tier.entered",
    "hitl.tier.timed_out",
    "hitl.tier.action_before",
    "hitl.tier.action_executed",
    "hitl.tier.action_failed",
}
_RECIPIENT_EVENT_NAMES = {
    "hitl.dispatch.before",
    "hitl.dispatch.sent",
    "hitl.dispatch.failed",
    "hitl.notification.before",
    "hitl.notification.sent",
    "hitl.notification.failed",
}
_DELIVERY_EVENT_NAMES = {
    "hitl.dispatch.before",
    "hitl.dispatch.sent",
    "hitl.dispatch.failed",
}
# Topics which must carry the submitted answer. A null answer is still evidence,
# so the ``value`` key must be supplied but may be ``None``.
_ANSWER_EVENT_NAMES = {
    "hitl.response.received",
    "hitl.response.escalated",
}
_ALLOWED_DETAIL_KEYS = {
    "action_kind",
    "comment",
    "comment_missing",
    "comment_truncated",
    "delivery_attribution",
    "error",
    "error_code",
    "form",
    "purpose",
    "question",
    "reason",
    "recipients",
    "requested_targets",
    "result_status",
    "result_summary",
    "response_type",
    "skipped",
}
_FORBIDDEN_DETAIL_KEYS = {
    "authorization",
    "headers",
    "metadata",
    "password",
    "provider_options",
    "secret",
    "teams_value",
    "token",
    "webhook",
}


def _is_json_value(value: Any) -> bool:
    """Return whether a value can be represented by the JSON data model."""
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return value == value and value not in {float("inf"), float("-inf")}
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item) for key, item in value.items())
    return False


def _contains_forbidden_detail_key(value: JsonValue) -> bool:
    """Return whether nested detail evidence includes credential-like metadata."""
    if isinstance(value, list):
        return any(_contains_forbidden_detail_key(item) for item in value)
    if not isinstance(value, dict):
        return False
    for key, item in value.items():
        normalized_key = key.lower().replace("-", "_")
        if normalized_key in _FORBIDDEN_DETAIL_KEYS or normalized_key.endswith("_token"):
            return True
        if _contains_forbidden_detail_key(item):
            return True
    return False


class HitlLifecycleEvent(BaseModel):
    """Immutable version-1 lifecycle evidence with validated audit metadata.

    Event payloads retain only explicitly modeled fields and a small allowlist of
    JSON-safe detail fields. This keeps provider credentials and raw channel
    metadata out of durable evidence.
    """

    model_config = ConfigDict(frozen=True)

    event_id: str
    event_name: HitlEventName
    schema_version: Literal[1] = 1
    occurred_at: datetime
    captured_at: datetime | None = None
    correlation_id: str
    interaction_id: str | None = None
    sequence: int = Field(default=0, ge=0)
    source_message_id: str | None = None
    causation_id: str | None = None
    policy_id: str | None = None
    tier_level: int | None = None
    tier_name: str | None = None
    actor_kind: Literal["human", "system", "agent", "unknown"]
    actor_id: str | None = None
    originator: str | None = None
    source_agent: str | None = None
    source_flow: str | None = None
    source_node: str | None = None
    session_id: str | None = None
    channel: str | None = None
    recipient: str | None = None
    response_id: str | None = None
    delivery_id: str | None = None
    from_level: int | None = None
    to_level: int | None = None
    cause: str | None = None
    value: JsonValue = None
    details: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _copy_and_validate_json_evidence(cls, data: Any) -> Any:
        """Copy JSON evidence and reject unsupported or unallowlisted details."""
        if not isinstance(data, dict):
            return data

        copied_data = dict(data)
        for field_name in ("value", "details"):
            if field_name not in copied_data:
                continue
            field_value = copied_data[field_name]
            if not _is_json_value(field_value):
                raise ValueError(f"{field_name} must contain only JSON values")
            copied_data[field_name] = deepcopy(field_value)

        details = copied_data.get("details")
        if details is not None:
            unknown_keys = set(details) - _ALLOWED_DETAIL_KEYS
            if unknown_keys:
                raise ValueError(f"details contains unallowlisted fields: {sorted(unknown_keys)}")
            if _contains_forbidden_detail_key(details):
                raise ValueError("details must not contain credentials or raw channel metadata")
        return copied_data

    @field_validator("event_id")
    @classmethod
    def _validate_event_id(cls, event_id: str) -> str:
        """Require stable event identifiers to be valid UUIDs."""
        try:
            UUID(event_id)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("event_id must be a UUID") from exc
        return event_id

    @field_validator("occurred_at", "captured_at")
    @classmethod
    def _validate_utc_timestamp(cls, timestamp: datetime | None) -> datetime | None:
        """Require timezone-aware UTC timestamps without changing source evidence."""
        if timestamp is None:
            return None
        if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
            raise ValueError("timestamps must be timezone-aware UTC datetimes")
        return timestamp

    @model_validator(mode="after")
    def _validate_topic_evidence(self) -> "HitlLifecycleEvent":
        """Validate evidence which is mandatory for individual lifecycle topics."""
        if not self.correlation_id:
            raise ValueError("correlation_id is required")
        if self.actor_kind != "unknown" and not self.actor_id:
            raise ValueError("actor_id is required unless actor_kind is unknown")
        if self.event_name == "hitl.message.received" and self.interaction_id is not None:
            raise ValueError("hitl.message.received must not have an interaction_id")
        if self.event_name != "hitl.message.received" and self.interaction_id is None:
            raise ValueError(f"{self.event_name} requires interaction_id")
        if self.event_name in _TIER_EVENT_NAMES and (self.tier_level is None or self.tier_name is None):
            raise ValueError(f"{self.event_name} requires tier_level and tier_name")
        if self.event_name in _RECIPIENT_EVENT_NAMES and not self.recipient:
            raise ValueError(f"{self.event_name} requires recipient")
        if self.event_name in _DELIVERY_EVENT_NAMES:
            if not self.delivery_id or not self.channel:
                raise ValueError(f"{self.event_name} requires delivery_id and channel")
        if self.event_name == "hitl.tier.advanced":
            if self.from_level is None or self.to_level is None or self.cause is None:
                raise ValueError("hitl.tier.advanced requires source, destination, and cause")
        if self.event_name == "hitl.response.ignored" and self.cause is None:
            raise ValueError("hitl.response.ignored requires cause")
        if self.event_name in _ANSWER_EVENT_NAMES and "value" not in self.model_fields_set:
            raise ValueError(f"{self.event_name} requires value")
        if self.event_name == "hitl.response.approved" and self.value is not True:
            raise ValueError("hitl.response.approved requires value=True")
        if self.event_name == "hitl.response.rejected" and self.value is not False:
            raise ValueError("hitl.response.rejected requires value=False")
        if self.event_name == "hitl.interaction.approved" and self.value is not True:
            raise ValueError("hitl.interaction.approved requires value=True")
        if self.event_name == "hitl.interaction.rejected" and self.value is not False:
            raise ValueError("hitl.interaction.rejected requires value=False")
        return self


__all__ = [
    "HitlTierEnteredEvent",
    "HitlTierAdvancedEvent",
    "HitlTierActionExecutedEvent",
    "HitlTierActionFailedEvent",
    "HitlChainExhaustedEvent",
    "HitlTierEvent",
    "HitlLifecycleEvent",
    "TierCallback",
    "TierEventKind",
    "HitlEventName",
]
