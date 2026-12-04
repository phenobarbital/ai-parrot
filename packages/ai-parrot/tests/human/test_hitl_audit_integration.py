"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlAuditUnavailable, HitlEventJournal
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    ConsensusMode,
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionStatus,
    InteractionType,
)

async def _events_for(redis, interaction_id: str) -> list[HitlLifecycleEvent]:
    """Return one interaction's immutable events ordered by assigned sequence."""
    events: list[HitlLifecycleEvent] = []
    async for key in redis.scan_iter(match="hitl:audit:event:*"):
        record = json.loads(await redis.get(key))
        event = HitlLifecycleEvent.model_validate_json(record["event"])
        if event.interaction_id == interaction_id:
            events.append(event)
    return sorted(events, key=lambda event: event.sequence)


class _Channel:
    """Record recipient snapshots and optionally answer inside the send call."""

    def __init__(self, redis, outcomes: dict[str, bool | Exception] | None = None, *, inline: bool = False) -> None:
        self.redis = redis
        self.outcomes = outcomes or {}
        self.inline = inline
        self.manager: HumanInteractionManager | None = None
        self.calls: list[tuple[str, str, int]] = []
        self.before_was_durable: list[bool] = []
        self.notifications: list[tuple[str, str]] = []

    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
        """Observe pre-send evidence before returning the configured outcome."""
        self.calls.append((recipient, interaction.delivery_id, interaction.current_tier_level))
        mapping = await self.redis.get(f"hitl:audit:delivery:{interaction.delivery_id}")
        self.before_was_durable.append(mapping is not None)
        if self.inline:
            assert self.manager is not None
            await self.manager.receive_response(
                HumanResponse(
                    interaction_id=interaction.interaction_id,
                    response_id=f"response-{interaction.interaction_id}",
                    delivery_id=interaction.delivery_id,
                    respondent=recipient,
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            )
        outcome = self.outcomes.get(recipient, True)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def send_notification(self, recipient: str, message: str) -> None:
        """Record an in-conversation requester notification."""
        self.notifications.append((recipient, message))


class _FailBeforeJournal(HitlEventJournal):
    """Use real Redis except for a deterministic pre-send outage."""

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Reject pre-send evidence before a channel can observe the attempt."""
        if event.event_name == "hitl.dispatch.before":
            raise HitlAuditUnavailable("pre-send journal unavailable")
        return await super().append(event)


class _FailTerminalJournal(HitlEventJournal):
    """Use real Redis progress commits but reject the terminal transaction."""

    async def commit_terminal(self, *, interaction, result, events) -> bool:
        """Simulate a terminal journal outage before any result is written."""
        raise HitlAuditUnavailable("terminal journal unavailable")


class _FailActionJournal(HitlEventJournal):
    """Reject action evidence before an external action is allowed to run."""

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Fail only at the action boundary under test."""
        if event.event_name == "hitl.tier.action_before":
            raise HitlAuditUnavailable("action journal unavailable")
        return await super().append(event)


def _manager(redis, channel: _Channel, *, journal: HitlEventJournal | None = None) -> HumanInteractionManager:
    """Build a manager and channel over the exact same Redis client."""
    manager = HumanInteractionManager(
        channels={"test": channel},
        event_journal=journal or HitlEventJournal(redis),
    )
    manager._redis = redis
    channel.manager = manager
    return manager


def _interaction(name: str, *recipients: str) -> HumanInteraction:
    """Build a deterministic approval request for public-entry tests."""
    return HumanInteraction(
        interaction_id=f"interaction-{name}",
        question=f"Approve {name}?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=list(recipients),
        timeout=30,
        source_agent="agent:audit-test",
    )


class TestRequestDispatch:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_entry_modes(self, hitl_redis) -> None:
        """Verify BLOCK, SUSPEND, and HOT_THEN_SUSPEND audit the same boundaries."""
        channel = _Channel(hitl_redis, inline=True)
        manager = _manager(hitl_redis, channel)
        block = _interaction("block", "human:block")
        suspend = _interaction("suspend", "human:suspend")
        hybrid = _interaction("hybrid", "human:hybrid")

        block_result = await manager.request_human_input(block, channel="test")
        suspend_id = await manager.request_human_input_async(suspend, channel="test", schedule_timeout=False)
        hybrid_future = await manager.register_and_send(hybrid, channel="test")

        assert block_result.status == InteractionStatus.COMPLETED
        assert suspend_id == suspend.interaction_id
        assert (await hybrid_future).status == InteractionStatus.COMPLETED
        assert channel.before_was_durable == [True, True, True]
        for interaction in (block, suspend, hybrid):
            events = await _events_for(hitl_redis, interaction.interaction_id)
            names = [event.event_name for event in events]
            assert names[0:2] == ["hitl.interaction.requested", "hitl.dispatch.before"]
            assert names[-1] == "hitl.dispatch.sent"
            assert "hitl.response.received" in names
            assert events[0].source_message_id is None
            assert interaction.source_message_id is None

    @pytest.mark.asyncio
    async def test_inline_response_registration(self, hitl_redis) -> None:
        """Verify hybrid registration precedes an inline response and retains its snapshot."""
        channel = _Channel(hitl_redis, inline=True)
        manager = _manager(hitl_redis, channel)
        interaction = _interaction("inline", "human:inline")
        interaction.current_tier_level = 2

        future = await manager.register_and_send(interaction, channel="test")
        result = await future
        events = await _events_for(hitl_redis, interaction.interaction_id)
        before = next(event for event in events if event.event_name == "hitl.dispatch.before")
        sent = next(event for event in events if event.event_name == "hitl.dispatch.sent")

        assert result.consolidated_value is True
        assert channel.calls == [("human:inline", before.delivery_id, 2)]
        assert (sent.delivery_id, sent.tier_level, sent.recipient) == (
            before.delivery_id,
            before.tier_level,
            before.recipient,
        )

    @pytest.mark.asyncio
    async def test_delivery_outcomes(self, hitl_redis) -> None:
        """Verify recipient attempts independently record True, False, exception, and missing channel."""
        channel = _Channel(
            hitl_redis,
            {
                "human:accepted": True,
                "human:declined": False,
                "human:error": RuntimeError("provider credential must not be journaled"),
            },
        )
        manager = _manager(hitl_redis, channel)
        interaction = _interaction("outcomes", "human:accepted", "human:declined", "human:error")

        await manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)
        events = await _events_for(hitl_redis, interaction.interaction_id)
        attempts = [event for event in events if event.event_name.startswith("hitl.dispatch.")]

        assert [recipient for recipient, _, _ in channel.calls] == interaction.target_humans
        assert [event.event_name for event in attempts] == [
            "hitl.dispatch.before",
            "hitl.dispatch.sent",
            "hitl.dispatch.before",
            "hitl.dispatch.failed",
            "hitl.dispatch.before",
            "hitl.dispatch.failed",
        ]
        paired = list(zip(attempts[::2], attempts[1::2]))
        assert all(before.delivery_id == outcome.delivery_id for before, outcome in paired)
        assert len({before.delivery_id for before, _ in paired}) == 3
        assert paired[1][1].details["error_code"] == "not_accepted"
        assert paired[2][1].details["error_code"] == "RuntimeError"
        assert "credential" not in paired[2][1].model_dump_json()
        stored = HumanInteraction.model_validate_json(
            await hitl_redis.get(f"hitl:interaction:{interaction.interaction_id}")
        )
        assert (stored.status, stored.revision) == (InteractionStatus.DELIVERED, 1)

        missing = _interaction("missing", "human:missing")
        await manager.request_human_input_async(missing, channel="absent", schedule_timeout=False)
        missing_events = await _events_for(hitl_redis, missing.interaction_id)
        failed = next(event for event in missing_events if event.event_name == "hitl.dispatch.failed")
        assert failed.details["error_code"] == "channel_not_registered"
        assert len(channel.calls) == 3

    @pytest.mark.asyncio
    async def test_journal_failure_stops_send(self, hitl_redis) -> None:
        """Verify a failed pre-send append produces no physical channel effect."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel, journal=_FailBeforeJournal(hitl_redis))
        interaction = _interaction("journal-failure", "human:blocked")

        with pytest.raises(HitlAuditUnavailable, match="pre-send journal unavailable"):
            await manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)

        assert channel.calls == []
        assert channel.before_was_durable == []
        events = await _events_for(hitl_redis, interaction.interaction_id)
        assert [event.event_name for event in events] == ["hitl.interaction.requested"]


class TestResponseDecisions:
    """Verify response evidence, actor propagation and atomic terminal ownership."""

    @staticmethod
    def _response(
        interaction: HumanInteraction,
        *,
        respondent: str,
        delivery_id: str,
        value: object,
        response_id: str,
        response_type: InteractionType = InteractionType.APPROVAL,
    ) -> HumanResponse:
        """Build a transport-correlated response for one recorded dispatch."""
        return HumanResponse(
            interaction_id=interaction.interaction_id,
            response_id=response_id,
            delivery_id=delivery_id,
            respondent=respondent,
            response_type=response_type,
            value=value,
        )

    @pytest.mark.asyncio
    async def test_individual_and_consensus_events(self, hitl_redis) -> None:
        """Verify individual decisions remain distinct from neutral consensus."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        interaction = _interaction("consensus", "human:one", "human:two")
        interaction.consensus_mode = ConsensusMode.ALL_REQUIRED

        await manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)
        deliveries = {recipient: delivery_id for recipient, delivery_id, _ in channel.calls}
        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:one",
                delivery_id=deliveries["human:one"],
                value=True,
                response_id="response:consensus:one",
            )
        )
        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:two",
                delivery_id=deliveries["human:two"],
                value=False,
                response_id="response:consensus:two",
            )
        )

        result = await manager.get_result(interaction.interaction_id)
        events = await _events_for(hitl_redis, interaction.interaction_id)
        assert result is not None
        assert result.consolidated_value == {"conflict": True, "responses": [True, False]}
        assert [
            (event.event_name, event.actor_id, event.value)
            for event in events
            if event.event_name.startswith("hitl.response.") and event.event_name != "hitl.response.received"
        ] == [
            ("hitl.response.approved", "human:one", True),
            ("hitl.response.rejected", "human:two", False),
        ]
        assert [event.event_name for event in events if event.event_name.startswith("hitl.interaction.")][-1] == (
            "hitl.interaction.completed"
        )
        assert not any(event.event_name == "hitl.interaction.approved" for event in events)

    @pytest.mark.asyncio
    async def test_escalation_actor_and_false_rejection(self, hitl_redis) -> None:
        """Verify manual escalation preserves its actor and False remains rejection."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        policy = EscalationPolicy(
            policy_id="policy:manual",
            name="Manual",
            tiers=[
                EscalationTier(
                    level=1,
                    name="Review",
                    channel_type="test",
                    target_humans=["human:reviewer"],
                    timeout=30,
                    action_type=EscalationActionType.INTERACT,
                ),
                EscalationTier(
                    level=2,
                    name="Senior review",
                    channel_type="test",
                    target_humans=["human:senior"],
                    timeout=30,
                    action_type=EscalationActionType.INTERACT,
                ),
            ],
        )
        manager.register_policy(policy)
        interaction = _interaction("manual", "human:reviewer")
        interaction.policy_id = policy.policy_id
        await manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)
        first_delivery = channel.calls[0][1]

        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:reviewer",
                delivery_id=first_delivery,
                value=ESCALATE_OPTION_KEY,
                response_id="response:manual",
                response_type=InteractionType.FREE_TEXT,
            )
        )
        events = await _events_for(hitl_redis, interaction.interaction_id)
        escalated = next(event for event in events if event.event_name == "hitl.response.escalated")
        advanced = next(event for event in events if event.event_name == "hitl.tier.advanced")
        assert (escalated.actor_id, escalated.value, escalated.tier_level) == (
            "human:reviewer",
            ESCALATE_OPTION_KEY,
            1,
        )
        assert (advanced.actor_kind, advanced.actor_id, advanced.from_level, advanced.to_level, advanced.cause) == (
            "human",
            "human:reviewer",
            1,
            2,
            "manual_escalation",
        )

        rejected = _interaction("false", "human:false")
        await manager.request_human_input_async(rejected, channel="test", schedule_timeout=False)
        false_delivery = next(delivery_id for recipient, delivery_id, _ in channel.calls if recipient == "human:false")
        await manager.receive_response(
            self._response(
                rejected,
                respondent="human:false",
                delivery_id=false_delivery,
                value=False,
                response_id="response:false",
            )
        )
        rejected_events = await _events_for(hitl_redis, rejected.interaction_id)
        assert "hitl.response.rejected" in [event.event_name for event in rejected_events]
        assert "hitl.interaction.rejected" in [event.event_name for event in rejected_events]
        assert "hitl.response.escalated" not in [event.event_name for event in rejected_events]

    @pytest.mark.asyncio
    async def test_ignored_receipts(self, hitl_redis) -> None:
        """Verify duplicate, incompatible and late submissions remain evidence-only."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        interaction = _interaction("ignored", "human:one", "human:two")
        interaction.consensus_mode = ConsensusMode.ALL_REQUIRED
        await manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)
        deliveries = {recipient: delivery_id for recipient, delivery_id, _ in channel.calls}
        first = self._response(
            interaction,
            respondent="human:one",
            delivery_id=deliveries["human:one"],
            value=True,
            response_id="response:ignored:first",
        )
        await manager.receive_response(first)
        await manager.receive_response(first.model_copy(deep=True))
        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:two",
                delivery_id=deliveries["human:two"],
                value="not-a-bool",
                response_id="response:ignored:incompatible",
                response_type=InteractionType.FREE_TEXT,
            )
        )
        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:two",
                delivery_id=deliveries["human:two"],
                value=True,
                response_id="response:ignored:second",
            )
        )
        await manager.receive_response(
            self._response(
                interaction,
                respondent="human:two",
                delivery_id=deliveries["human:two"],
                value=False,
                response_id="response:ignored:late",
            )
        )

        events = await _events_for(hitl_redis, interaction.interaction_id)
        ignored = [event for event in events if event.event_name == "hitl.response.ignored"]
        assert [event.cause for event in ignored] == ["duplicate", "incompatible", "late"]
        assert all(event.causation_id for event in ignored)
        assert (await manager.get_result(interaction.interaction_id)).consolidated_value is True

    @pytest.mark.asyncio
    async def test_terminal_winner_and_commit_failure(self, hitl_redis) -> None:
        """Verify response races, response/cancel races, and failed commits."""
        channel = _Channel(hitl_redis)
        first_manager = _manager(hitl_redis, channel)
        second_manager = HumanInteractionManager(event_journal=HitlEventJournal(hitl_redis))
        second_manager._redis = hitl_redis
        interaction = _interaction("race", "human:one", "human:two")
        await first_manager.request_human_input_async(interaction, channel="test", schedule_timeout=False)
        deliveries = {recipient: delivery_id for recipient, delivery_id, _ in channel.calls}
        await asyncio.gather(
            first_manager.receive_response(
                self._response(
                    interaction,
                    respondent="human:one",
                    delivery_id=deliveries["human:one"],
                    value=True,
                    response_id="response:race:one",
                )
            ),
            second_manager.receive_response(
                self._response(
                    interaction,
                    respondent="human:two",
                    delivery_id=deliveries["human:two"],
                    value=False,
                    response_id="response:race:two",
                )
            ),
        )
        race_events = await _events_for(hitl_redis, interaction.interaction_id)
        assert sum(event.event_name.startswith("hitl.interaction.") for event in race_events) == 2
        terminal = [
            event
            for event in race_events
            if event.event_name in {"hitl.interaction.approved", "hitl.interaction.rejected"}
        ]
        assert len(terminal) == 1

        cancel_interaction = _interaction("cancel-race", "human:cancel")
        await first_manager.request_human_input_async(cancel_interaction, channel="test", schedule_timeout=False)
        cancel_delivery = next(
            delivery_id for recipient, delivery_id, _ in channel.calls if recipient == "human:cancel"
        )
        await asyncio.gather(
            first_manager.receive_response(
                self._response(
                    cancel_interaction,
                    respondent="human:cancel",
                    delivery_id=cancel_delivery,
                    value=True,
                    response_id="response:cancel-race",
                )
            ),
            second_manager.cancel_pending(cancel_interaction.interaction_id),
        )
        cancel_events = await _events_for(hitl_redis, cancel_interaction.interaction_id)
        cancel_terminal = [event for event in cancel_events if event.event_name.startswith("hitl.interaction.")][1:]
        assert len(cancel_terminal) == 1

        failed_channel = _Channel(hitl_redis)
        failed_manager = _manager(
            hitl_redis,
            failed_channel,
            journal=_FailTerminalJournal(hitl_redis),
        )
        failed = _interaction("terminal-failure", "human:failure")
        await failed_manager.request_human_input_async(failed, channel="test", schedule_timeout=False)
        failed_delivery = failed_channel.calls[0][1]
        with pytest.raises(HitlAuditUnavailable, match="terminal journal unavailable"):
            await failed_manager.receive_response(
                self._response(
                    failed,
                    respondent="human:failure",
                    delivery_id=failed_delivery,
                    value=True,
                    response_id="response:terminal-failure",
                )
            )
        failed_events = await _events_for(hitl_redis, failed.interaction_id)
        assert await failed_manager.get_result(failed.interaction_id) is None
        assert [event.event_name for event in failed_events if event.event_name.startswith("hitl.response.")] == [
            "hitl.response.received"
        ]


class TestTierLifecycle:
    """Verify tier, action, and requester-notification evidence boundaries."""

    @pytest.mark.asyncio
    async def test_terminal_paths(self, hitl_redis) -> None:
        """Persist timeout, exhaustion, and terminal evidence as one winning path."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        policy = EscalationPolicy(
            policy_id="policy:terminal",
            name="Terminal",
            tiers=[EscalationTier(level=1, name="Reviewer", target_humans=["human:reviewer"])],
        )
        interaction = _interaction("terminal", "human:reviewer")
        interaction.policy_id = policy.policy_id
        interaction.policy = policy
        interaction.current_tier_level = 1
        await manager._commit_requested(interaction)

        await manager._finish_with_timeout(interaction, emit_exhausted=True)

        events = await _events_for(hitl_redis, interaction.interaction_id)
        assert [event.event_name for event in events][-3:] == [
            "hitl.tier.timed_out",
            "hitl.chain.exhausted",
            "hitl.interaction.timed_out",
        ]

    @pytest.mark.asyncio
    async def test_action_failure_and_chain_exhaustion(self, hitl_redis) -> None:
        """Record action-before/failure evidence before exhausting a failed chain."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        policy = EscalationPolicy(
            policy_id="policy:action-failure",
            name="Action failure",
            tiers=[
                EscalationTier(level=1, name="First", action_type=EscalationActionType.NOTIFY),
                EscalationTier(level=2, name="Second", action_type=EscalationActionType.NOTIFY),
            ],
        )
        interaction = _interaction("action-failure")
        interaction.policy_id = policy.policy_id
        interaction.policy = policy
        manager._actions[EscalationActionType.NOTIFY].execute = AsyncMock(return_value={"error": True})
        await manager._commit_requested(interaction)

        await manager._escalate_to_next_tier(interaction, "test")

        events = await _events_for(hitl_redis, interaction.interaction_id)
        names = [event.event_name for event in events]
        assert names.count("hitl.tier.action_before") == 2
        assert names.count("hitl.tier.action_failed") == 2
        assert names.index("hitl.tier.action_before") < names.index("hitl.tier.action_failed")
        assert names[-2:] == ["hitl.chain.exhausted", "hitl.interaction.timed_out"]

    @pytest.mark.asyncio
    async def test_notifications_and_skipped_tiers(self, hitl_redis) -> None:
        """Journal requester notices and skip closed tiers without entered evidence."""
        channel = _Channel(hitl_redis)
        manager = _manager(hitl_redis, channel)
        starting_policy = EscalationPolicy(
            policy_id="policy:start",
            name="Start",
            tiers=[EscalationTier(level=1, name="Reviewer", target_humans=["human:reviewer"])],
        )
        manager.register_policy(starting_policy)
        starting = _interaction("starting")
        starting.policy_id = starting_policy.policy_id
        await manager.request_human_input_async(starting, channel="test", schedule_timeout=False)
        starting_events = await _events_for(hitl_redis, starting.interaction_id)
        assert [event.event_name for event in starting_events][:3] == [
            "hitl.interaction.requested",
            "hitl.tier.entered",
            "hitl.dispatch.before",
        ]
        assert (starting_events[1].tier_level, starting_events[1].cause, starting_events[1].actor_kind) == (
            1,
            "start",
            "system",
        )

        interaction = _interaction("notice", "human:reviewer")
        interaction.notify_channel = "test"
        interaction.notify_recipient = "requester"
        await manager._commit_requested(interaction)

        await manager._notify_originator(interaction, "Escalated")

        notice_events = await _events_for(hitl_redis, interaction.interaction_id)
        assert [event.event_name for event in notice_events][-2:] == [
            "hitl.notification.before",
            "hitl.notification.sent",
        ]
        assert channel.notifications == [("requester", "Escalated")]

        skipped_policy = EscalationPolicy(
            policy_id="policy:skip",
            name="Skip",
            tiers=[
                EscalationTier(
                    level=1,
                    name="Closed",
                    business_hours={"tz": "UTC", "days": "mon", "hours": "09:00-17:00"},
                    action_type=EscalationActionType.NOTIFY,
                ),
                EscalationTier(level=2, name="Open", action_type=EscalationActionType.NOTIFY),
            ],
        )
        skipped = _interaction("skipped")
        skipped.policy_id = skipped_policy.policy_id
        skipped.policy = skipped_policy
        manager._actions[EscalationActionType.NOTIFY].execute = AsyncMock(return_value={"kind": "notify"})
        await manager._commit_requested(skipped)

        await manager._escalate_to_next_tier(skipped, "test")

        skipped_events = await _events_for(hitl_redis, skipped.interaction_id)
        entered = [event.tier_level for event in skipped_events if event.event_name == "hitl.tier.entered"]
        assert entered == [2]
        assert any(event.event_name == "hitl.tier.advanced" and event.to_level == 1 for event in skipped_events)

    @pytest.mark.asyncio
    async def test_audit_errors_do_not_become_action_failures(self, hitl_redis) -> None:
        """Do not run an action when its required before event cannot commit."""
        channel = _Channel(hitl_redis)
        journal = _FailActionJournal(hitl_redis)
        manager = _manager(hitl_redis, channel, journal=journal)
        policy = EscalationPolicy(
            policy_id="policy:audit-error",
            name="Audit error",
            tiers=[EscalationTier(level=1, name="Action", action_type=EscalationActionType.NOTIFY)],
        )
        interaction = _interaction("audit-error")
        interaction.policy_id = policy.policy_id
        interaction.policy = policy
        execute = AsyncMock(return_value={"kind": "notify"})
        manager._actions[EscalationActionType.NOTIFY].execute = execute
        await manager._commit_requested(interaction)

        with pytest.raises(HitlAuditUnavailable, match="action journal unavailable"):
            await manager._escalate_to_next_tier(interaction, "test")

        execute.assert_not_awaited()
