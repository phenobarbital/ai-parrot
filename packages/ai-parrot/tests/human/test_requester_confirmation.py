"""FEAT-940 terminal ownership checks across independently configured managers."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    ConsensusMode,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionStatus,
    InteractionType,
)

def _interaction() -> HumanInteraction:
    """Build a two-target first-response interaction with a unique id."""
    return HumanInteraction(
        interaction_id=f"claim-race-{uuid4()}",
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["first", "second"],
        consensus_mode=ConsensusMode.FIRST_RESPONSE,
    )


def _gate_claims(*managers: HumanInteractionManager) -> None:
    """Synchronize each manager's first result claim to expose the NX race."""
    barrier = asyncio.Barrier(len(managers))
    for manager in managers:
        persist_result = manager._persist_result

        async def gated(result, *, persist_result=persist_result):
            await asyncio.wait_for(barrier.wait(), timeout=10)
            return await persist_result(result)

        manager._persist_result = gated


@pytest.mark.asyncio
async def test_concurrent_terminal_claims(isolated_redis) -> None:
    """AC31: response, cancellation, and timeout contenders keep one outcome."""
    emissions: list[tuple[str, object]] = []

    async def record_emission(name: str, payload: object) -> None:
        """Capture terminal emissions without changing their callback path."""
        emissions.append((name, payload))

    first = HumanInteractionManager(redis_url=isolated_redis.url, on_event=record_emission)
    second = HumanInteractionManager(redis_url=isolated_redis.url, on_event=record_emission)
    first._trigger_rehydration = AsyncMock()
    second._trigger_rehydration = AsyncMock()

    try:
        response_race = _interaction()
        isolated_redis.track(response_race.interaction_id)
        await first._persist_interaction(response_race)
        _gate_claims(first, second)

        await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=response_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second.receive_response(
                HumanResponse(
                    interaction_id=response_race.interaction_id,
                    respondent="second",
                    response_type=InteractionType.APPROVAL,
                    value=False,
                )
            ),
        )
        response_result = await first.get_result(response_race.interaction_id)
        assert response_result is not None
        assert response_result.status == InteractionStatus.COMPLETED
        assert response_result.consolidated_value in {True, False}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
        assert len(emissions) == 1
        event_name, event = emissions[0]
        assert event_name == "hitl.tier.decided"
        assert event.kind == ("approved" if response_result.consolidated_value else "rejected")
        assert event.respondent in {"first", "second"}
        assert event.value is response_result.consolidated_value
        emissions.clear()

        cancel_race = _interaction()
        isolated_redis.track(cancel_race.interaction_id)
        await first._persist_interaction(cancel_race)
        first._trigger_rehydration.reset_mock()
        second._trigger_rehydration.reset_mock()

        _, cancellation_won = await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=cancel_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second.cancel_pending(cancel_race.interaction_id, reason="withdrawn"),
        )
        cancel_result = await first.get_result(cancel_race.interaction_id)
        assert cancel_result is not None
        assert cancel_result.status in {InteractionStatus.COMPLETED, InteractionStatus.CANCELLED}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
        if cancel_result.status == InteractionStatus.CANCELLED:
            assert cancellation_won is True
            assert [name for name, _ in emissions] == ["hitl.interaction.cancelled"]
        else:
            assert cancellation_won is False
            assert [name for name, _ in emissions] == ["hitl.tier.decided"]
        emissions.clear()

        timeout_race = _interaction()
        timeout_race.timeout = 0.01
        isolated_redis.track(timeout_race.interaction_id)
        await first._persist_interaction(timeout_race)
        first._trigger_rehydration.reset_mock()
        second._trigger_rehydration.reset_mock()

        await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=timeout_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second._handle_timeout(timeout_race, "test"),
        )
        timeout_result = await first.get_result(timeout_race.interaction_id)
        assert timeout_result is not None
        assert timeout_result.status in {InteractionStatus.COMPLETED, InteractionStatus.TIMEOUT}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
    finally:
        await first.close()
        await second.close()


def _approval_interaction(
    interaction_id: str,
    *,
    action_metadata: dict[str, str] | None = None,
    notify_channel: str | None = "fake",
    notify_recipient: str | None = "requester@example.test",
    targets: list[str] | None = None,
    consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE,
) -> HumanInteraction:
    """Build a tiered approval interaction for requester-notice tests."""
    targets = targets or ["reviewer"]
    policy = EscalationPolicy(
        policy_id=f"policy-{interaction_id}",
        name="Requester confirmation",
        tiers=[
            EscalationTier(
                level=1,
                name="review",
                target_humans=targets,
                action_metadata=action_metadata or {},
            )
        ],
    )
    return HumanInteraction(
        interaction_id=interaction_id,
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=targets,
        consensus_mode=consensus_mode,
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=1,
        originator="originator@example.test",
        notify_channel=notify_channel,
        notify_recipient=notify_recipient,
    )


async def _resolve_with_response(manager, interaction: HumanInteraction, responses: list[HumanResponse]):
    """Persist *interaction*, submit responses, and return its waiter future."""
    await manager._persist_interaction(interaction)
    future = asyncio.get_running_loop().create_future()
    manager._pending_futures[interaction.interaction_id] = future
    for response in responses:
        await manager.receive_response(response)
    return future


async def _drain() -> None:
    """Let the final fire-and-forget notification task run."""
    for _ in range(3):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_final_notice_on_approval_and_rejection(hitl_manager) -> None:
    """Winning boolean outcomes notify only after their waiters are resolved."""
    notices: list[tuple[bool, str]] = []

    async def record_notice(interaction: HumanInteraction, message: str) -> None:
        notices.append((waiters[interaction.interaction_id].done(), message))

    hitl_manager._notify_originator = record_notice
    waiters = {}
    for value, key, expected in (
        (True, "approved_message", "custom approved"),
        (False, "rejected_message", "custom rejected"),
    ):
        interaction = _approval_interaction(
            f"notice-{value}",
            action_metadata={key: expected},
        )
        future = await _resolve_with_response(
            hitl_manager,
            interaction,
            [
                HumanResponse(
                    interaction_id=interaction.interaction_id,
                    respondent="reviewer",
                    response_type=InteractionType.APPROVAL,
                    value=value,
                )
            ],
        )
        waiters[interaction.interaction_id] = future
        assert future.done()

    await _drain()
    assert notices == [(True, "custom approved"), (True, "custom rejected")]

    losing = _approval_interaction("losing")
    await hitl_manager._persist_interaction(losing)
    hitl_manager._persist_result = AsyncMock(return_value=False)
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=losing.interaction_id,
            respondent="reviewer",
            response_type=InteractionType.APPROVAL,
            value=True,
        )
    )
    await _drain()
    assert notices == [(True, "custom approved"), (True, "custom rejected")]


@pytest.mark.asyncio
async def test_final_notice_on_conflict(hitl_manager) -> None:
    """A terminal approval conflict sends one neutral overridden notice."""
    interaction = _approval_interaction(
        "conflict-notice",
        action_metadata={"conflict_message": "custom conflict"},
        targets=["first", "second"],
        consensus_mode=ConsensusMode.ALL_REQUIRED,
    )
    future = await _resolve_with_response(
        hitl_manager,
        interaction,
        [
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="first",
                response_type=InteractionType.APPROVAL,
                value=True,
            ),
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="second",
                response_type=InteractionType.APPROVAL,
                value=False,
            ),
        ],
    )

    assert future.done()
    await _drain()
    assert hitl_manager.channels["fake"].notifications == [("requester@example.test", "custom conflict")]


@pytest.mark.asyncio
async def test_no_final_notice_without_notify_channel(hitl_manager) -> None:
    """The notifier remains a no-op when no channel or recipient is supplied."""
    interaction = _approval_interaction(
        "no-notify-channel",
        notify_channel=None,
        notify_recipient=None,
    )
    future = await _resolve_with_response(
        hitl_manager,
        interaction,
        [
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="reviewer",
                response_type=InteractionType.APPROVAL,
                value=True,
            )
        ],
    )

    assert future.done()
    await _drain()
    assert hitl_manager.channels["fake"].notifications == []
