"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import json

import pytest

from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlAuditUnavailable, HitlEventJournal
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import HumanInteraction, HumanResponse, InteractionStatus, InteractionType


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


class _FailBeforeJournal(HitlEventJournal):
    """Use real Redis except for a deterministic pre-send outage."""

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Reject pre-send evidence before a channel can observe the attempt."""
        if event.event_name == "hitl.dispatch.before":
            raise HitlAuditUnavailable("pre-send journal unavailable")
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
            assert [event.event_name for event in events[:3]] == [
                "hitl.interaction.requested",
                "hitl.dispatch.before",
                "hitl.dispatch.sent",
            ]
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
