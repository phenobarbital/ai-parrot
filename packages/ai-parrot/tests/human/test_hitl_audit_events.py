"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from parrot.human.events import HitlLifecycleEvent, HitlTierEvent
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult

EVENT_ID = "00000000-0000-4000-8000-000000000001"
TIMESTAMP = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def _event(**overrides: object) -> HitlLifecycleEvent:
    """Create a valid response event with fixed, auditable evidence."""
    values: dict[str, object] = {
        "event_id": EVENT_ID,
        "event_name": "hitl.response.rejected",
        "occurred_at": TIMESTAMP,
        "correlation_id": "correlation-1",
        "interaction_id": "interaction-1",
        "policy_id": "policy-1",
        "tier_level": 1,
        "tier_name": "support",
        "actor_kind": "human",
        "actor_id": "human:ada",
        "value": False,
    }
    values.update(overrides)
    return HitlLifecycleEvent(**values)


class TestLifecycleEvents:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_event_validation(self) -> None:
        """Verify UUIDs, UTC timestamps, topics, and schema versions are validated."""
        event = _event(captured_at=TIMESTAMP)

        assert event.schema_version == 1
        assert event.value is False
        assert event.captured_at == TIMESTAMP

        with pytest.raises(ValidationError, match="event_id must be a UUID"):
            _event(event_id="not-a-uuid")
        with pytest.raises(ValidationError):
            _event(schema_version=2)
        with pytest.raises(ValidationError):
            _event(event_name="hitl.unknown")
        with pytest.raises(ValidationError, match="timezone-aware UTC"):
            _event(occurred_at=datetime(2026, 12, 3, 12, 0))
        with pytest.raises(ValidationError, match="timezone-aware UTC"):
            _event(captured_at=datetime(2026, 12, 3, 13, 0, tzinfo=timezone(timedelta(hours=1))))

    @pytest.mark.asyncio
    async def test_topic_specific_evidence(self) -> None:
        """Verify actor, tier, recipient, and transition evidence by topic."""
        with pytest.raises(ValidationError, match="actor_id is required"):
            _event(actor_id=None)
        with pytest.raises(ValidationError, match="tier_level and tier_name"):
            _event(event_name="hitl.tier.entered", tier_level=None)
        policy_less = _event(policy_id=None, tier_level=None, tier_name=None)
        assert (policy_less.policy_id, policy_less.tier_level) == (None, None)
        unanswered = _event(event_name="hitl.response.received", value=None)
        assert HitlLifecycleEvent.model_validate(unanswered.model_dump(mode="json")) == unanswered
        failed = _event(event_name="hitl.tier.action_failed", value=None, details={"error": True})
        assert failed.details == {"error": True}
        with pytest.raises(ValidationError, match="requires interaction_id"):
            _event(interaction_id=None)
        with pytest.raises(ValidationError, match="requires recipient"):
            _event(
                event_name="hitl.dispatch.before",
                value=None,
                recipient=None,
                delivery_id="delivery-1",
                channel="teams",
            )
        with pytest.raises(ValidationError, match="requires source, destination, and cause"):
            _event(
                event_name="hitl.tier.advanced",
                value=None,
                from_level=1,
                to_level=None,
                cause=None,
            )

        event = _event(
            event_name="hitl.tier.advanced",
            value=None,
            from_level=1,
            to_level=2,
            cause="manual_escalation",
        )
        assert (event.from_level, event.to_level, event.cause) == (1, 2, "manual_escalation")

    @pytest.mark.asyncio
    async def test_json_values_and_secret_allowlist(self) -> None:
        """Verify JSON evidence is copied and sensitive details are rejected."""
        payload = {"approved": False, "notes": [""]}
        event = _event(
            event_name="hitl.response.received",
            value=payload,
            details={"form": payload, "response_type": "form"},
        )
        payload["approved"] = True
        payload["notes"].append("changed")

        serialized = event.model_dump(mode="json")
        assert serialized["value"] == {"approved": False, "notes": [""]}
        assert serialized["details"]["form"] == {"approved": False, "notes": [""]}

        with pytest.raises(ValidationError, match="only JSON values"):
            _event(value=object())
        with pytest.raises(ValidationError, match="unallowlisted"):
            _event(details={"headers": {"Authorization": "secret"}})
        with pytest.raises(ValidationError, match="unallowlisted"):
            _event(details={"teams_value": {"raw": "channel metadata"}})
        with pytest.raises(ValidationError, match="credentials or raw channel metadata"):
            _event(details={"form": {"access_token": "secret"}})

    @pytest.mark.asyncio
    async def test_legacy_models_and_frozen_payload(self) -> None:
        """Verify additive defaults and legacy tier events retain their shape."""
        interaction = HumanInteraction(question="Approve the request?")
        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="human:ada",
            response_type="approval",
            value=True,
        )
        result = InteractionResult(interaction_id=interaction.interaction_id, status="completed")
        legacy_event = HitlTierEvent(kind="entered", interaction_id=interaction.interaction_id)

        assert interaction.revision == 0
        assert interaction.correlation_id is None
        assert response.response_id is None
        assert response.delivery_id is None
        assert result.interaction_id == interaction.interaction_id
        assert set(legacy_event.model_dump()) == {
            "kind",
            "interaction_id",
            "policy_id",
            "tier_level",
            "tier_name",
            "cause",
            "respondent",
            "value",
            "originator",
            "source_agent",
            "question",
            "action_metadata",
            "timestamp",
        }

        event = _event()
        with pytest.raises(ValidationError, match="frozen"):
            event.correlation_id = "replacement"
