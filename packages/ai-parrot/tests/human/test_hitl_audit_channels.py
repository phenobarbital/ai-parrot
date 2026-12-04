"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.channels.teams import TeamsHumanChannel
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import (
    ChoiceOption,
    EscalationPolicy,
    HumanInteraction,
    HumanResponse,
    InteractionType,
)
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer


def _collect_submit_data(value: Any) -> list[dict[str, Any]]:
    """Collect every Adaptive Card submit payload.

    Args:
        value: Card value to inspect recursively.

    Returns:
        The data mappings from all Action.Submit nodes.
    """
    submissions: list[dict[str, Any]] = []
    if isinstance(value, dict):
        if value.get("type") == "Action.Submit":
            submissions.append(value["data"])
        for child in value.values():
            submissions.extend(_collect_submit_data(child))
    elif isinstance(value, list):
        for child in value:
            submissions.extend(_collect_submit_data(child))
    return submissions


def _interaction(interaction_type: InteractionType, *, delivery_id: str) -> HumanInteraction:
    """Build a policy-bound interaction for card rendering.

    Args:
        interaction_type: Interaction type to render.
        delivery_id: Per-recipient delivery attempt identifier.

    Returns:
        A valid interaction for the requested type.
    """
    options = [ChoiceOption(key="one", label="One"), ChoiceOption(key="two", label="Two")]
    kwargs: dict[str, Any] = {
        "interaction_id": f"interaction-{interaction_type.value}",
        "delivery_id": delivery_id,
        "question": "Approve the request?",
        "interaction_type": interaction_type,
        "policy": EscalationPolicy(policy_id="policy-audit", name="Audit policy"),
    }
    if interaction_type in {InteractionType.SINGLE_CHOICE, InteractionType.MULTI_CHOICE, InteractionType.POLL}:
        kwargs["options"] = options
    if interaction_type == InteractionType.FORM:
        kwargs["form_schema"] = {"properties": {"reason": {"type": "string"}}}
    return HumanInteraction(**kwargs)


def _turn_context(*, value: dict[str, Any], activity_id: str = "activity-001") -> MagicMock:
    """Build an authenticated Teams turn context.

    Args:
        value: Adaptive Card submit payload.
        activity_id: Stable Bot Framework activity identifier.

    Returns:
        A turn-context test double containing a real Activity model.
    """
    activity = Activity(
        id=activity_id,
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id="channel-account", aad_object_id="aad-authoritative"),
        conversation=ConversationAccount(id="conversation-001", is_group=False),
        value=value,
    )
    turn_context = MagicMock()
    turn_context.activity = activity
    turn_context.send_activity = AsyncMock()
    return turn_context


def _channel(*, tombstone: bytes | None = None) -> TeamsHumanChannel:
    """Build a narrowly scoped Teams channel test double.

    Args:
        tombstone: Value returned by the interaction tombstone lookup.

    Returns:
        A channel with isolated in-memory collaborators.
    """
    channel = TeamsHumanChannel.__new__(TeamsHumanChannel)
    channel.logger = MagicMock()
    channel._messenger = MagicMock()
    channel._messenger.capture_reference = AsyncMock()
    channel._redis = MagicMock()
    channel._redis.get = AsyncMock(return_value=tombstone)
    channel._response_callback = None
    return channel


class TestTeamsProvenance:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_card_submit_ids(self) -> None:
        """Verify all card submit ids."""
        renderer = TeamsCardRenderer(render_reject_button=True)

        for interaction_type in InteractionType:
            delivery_id = f"delivery-{interaction_type.value}"
            interaction = _interaction(interaction_type, delivery_id=delivery_id)
            submissions = _collect_submit_data(renderer.render(interaction))

            assert submissions
            assert any(submission.get("value") == ESCALATE_OPTION_KEY for submission in submissions)
            assert all(submission["interaction_id"] == interaction.interaction_id for submission in submissions)
            assert all(submission["delivery_id"] == delivery_id for submission in submissions)

    @pytest.mark.asyncio
    async def test_authenticated_activity_identity(self) -> None:
        """Verify authenticated activity identity."""
        channel = _channel()
        received: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            received.append(response)

        await channel.register_response_handler(record)
        turn_context = _turn_context(
            activity_id="activity-authenticated",
            value={
                "hitl": True,
                "interaction_id": "interaction-form",
                "delivery_id": "delivery-form",
                "field": "form",
                "request_reason": "release",
                "respondent": "forged-card-actor",
            },
        )

        await channel.on_turn(turn_context)

        assert len(received) == 1
        response = received[0]
        assert response.respondent == "aad-authoritative"
        assert response.response_id == "activity-authenticated"
        assert response.delivery_id == "delivery-form"
        assert response.metadata == {"channel": "teams"}
        assert response.value["request_reason"] == "release"
        assert "hitl" not in response.value
        assert "interaction_id" not in response.value
        assert "delivery_id" not in response.value
        assert "field" not in response.value

    @pytest.mark.asyncio
    async def test_late_receipt_and_tombstone(self) -> None:
        """Verify late receipt and tombstone."""
        channel = _channel(tombstone=b"resolved")
        order: list[str] = []
        received: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            order.append("recorded")
            received.append(response)

        await channel.register_response_handler(record)
        turn_context = _turn_context(
            activity_id="activity-late",
            value={
                "hitl": True,
                "interaction_id": "interaction-late",
                "delivery_id": "delivery-late",
                "value": "approve",
            },
        )

        async def acknowledge(message: str) -> None:
            assert "tardía" in message
            order.append("acknowledged")

        turn_context.send_activity = AsyncMock(side_effect=acknowledge)

        await channel.on_turn(turn_context)

        assert order == ["recorded", "acknowledged"]
        assert received[0].response_id == "activity-late"
        assert received[0].delivery_id == "delivery-late"

    @pytest.mark.asyncio
    async def test_audit_failure_does_not_ack(self) -> None:
        """Verify audit failure does not ack."""
        channel = _channel()
        attempts: list[HumanResponse] = []

        async def fail_once(response: HumanResponse) -> None:
            attempts.append(response)
            if len(attempts) == 1:
                raise HitlAuditUnavailable("journal unavailable")

        await channel.register_response_handler(fail_once)
        turn_context = _turn_context(
            activity_id="activity-retry",
            value={
                "hitl": True,
                "interaction_id": "interaction-retry",
                "delivery_id": "delivery-retry",
                "value": "reject",
            },
        )

        with pytest.raises(HitlAuditUnavailable, match="journal unavailable"):
            await channel.on_turn(turn_context)

        turn_context.send_activity.assert_not_awaited()

        await channel.on_turn(turn_context)

        turn_context.send_activity.assert_awaited_once_with("Respuesta registrada.")
        assert [response.response_id for response in attempts] == ["activity-retry", "activity-retry"]
        assert [response.delivery_id for response in attempts] == ["delivery-retry", "delivery-retry"]
