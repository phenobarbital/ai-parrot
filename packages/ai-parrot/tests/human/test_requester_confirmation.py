"""FEAT-940 terminal ownership checks across independently configured managers."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from parrot.human.actions.notify import NotifyConfig
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.events import HitlTierEvent
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    ConsensusMode,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    TimeoutAction,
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

        async def gated(result, *, persist_result=persist_result, **kwargs):
            await asyncio.wait_for(barrier.wait(), timeout=10)
            return await persist_result(result, **kwargs)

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
    first.channels["fake"] = AsyncMock(send_interaction=AsyncMock(return_value=True))

    try:
        response_race = _interaction()
        isolated_redis.track(response_race.interaction_id)
        await _dispatch(first, response_race)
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
        await _dispatch(first, cancel_race)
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
        await _dispatch(first, timeout_race)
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


async def _dispatch(manager, interaction: HumanInteraction) -> None:
    """Persist *interaction* and record the delivery each reply resolves against."""
    await manager._persist_interaction(interaction)
    await manager._dispatch_to_channel(interaction, "fake")


async def _resolve_with_response(manager, interaction: HumanInteraction, responses: list[HumanResponse]):
    """Persist *interaction*, submit responses, and return its waiter future."""
    await _dispatch(manager, interaction)
    future = asyncio.get_running_loop().create_future()
    manager._pending_futures[interaction.interaction_id] = future
    for response in responses:
        await manager.receive_response(response)
    return future


async def _drain() -> None:
    """Let the final fire-and-forget notification task run."""
    for _ in range(3):
        await asyncio.sleep(0)


async def _wait_for_result(manager: HumanInteractionManager, interaction_id: str) -> InteractionResult:
    """Poll a short-lived integration chain until it writes its terminal result."""
    for _ in range(50):
        result = await manager.get_result(interaction_id)
        if result is not None:
            return result
        await asyncio.sleep(0.01)
    raise AssertionError(f"interaction {interaction_id} did not finish")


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
    await _dispatch(hitl_manager, losing)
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


@pytest.mark.asyncio
async def test_three_tier_chain_end_to_end(hitl_manager, notify_log) -> None:
    """Two timed-out reviewers lead to a notification hand-off and requester notices."""
    events: list[HitlTierEvent] = []

    async def record_event(event: HitlTierEvent) -> None:
        events.append(event)

    policy = EscalationPolicy.build(
        "Three tier chain",
        [
            EscalationTier.interact("tier one", ["first"], channel="fake", timeout=0.05),
            EscalationTier.interact("tier two", ["second"], channel="fake", timeout=0.05),
            EscalationTier.notify("tier three", ["ops@example.test"], provider="email"),
        ],
        on_event=record_event,
    )
    hitl_manager.register_policy(policy, notify=NotifyConfig(default_provider="email"))
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        timeout_action=TimeoutAction.ESCALATE,
        originator="requester@example.test",
        notify_channel="fake",
        notify_recipient="requester@example.test",
    )

    await hitl_manager.request_human_input_async(interaction, channel="fake")
    result = await _wait_for_result(hitl_manager, interaction.interaction_id)
    await _drain()

    assert result.tier_level == 3
    assert [(event.kind, event.tier_level) for event in events] == [
        ("entered", 1),
        ("timeout", 1),
        ("entered", 2),
        ("timeout", 2),
        ("entered", 3),
        ("action_executed", 3),
    ]
    assert len(notify_log) == 1
    assert hitl_manager.channels["fake"].notifications == [
        (
            "requester@example.test",
            "Tu solicitud fue escalada a tier two. Por favor espera un momento mientras la revisan.",
        ),
        (
            "requester@example.test",
            "Hemos notificado a los responsables (tier three). Te avisaremos en cuanto haya una decisión.",
        ),
    ]


@pytest.mark.asyncio
async def test_manual_escalation_then_approval(hitl_manager) -> None:
    """Escalation enters tier two before its approval callback and requester confirmation."""
    events: list[HitlTierEvent] = []

    async def record_event(event: HitlTierEvent) -> None:
        events.append(event)

    second = EscalationTier.interact("tier two", ["second"], channel="fake", timeout=0.05)
    second.action_metadata["approved_message"] = "tier two approved"
    policy = EscalationPolicy.build(
        "Manual approval",
        [EscalationTier.interact("tier one", ["first"], channel="fake", timeout=0.05), second],
        on_event=record_event,
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        originator="requester@example.test",
        notify_channel="fake",
        notify_recipient="requester@example.test",
    )

    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="first",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="second",
            response_type=InteractionType.APPROVAL,
            value=True,
        )
    )
    await _drain()

    assert [(event.kind, event.tier_level) for event in events] == [
        ("entered", 1),
        ("escalated", 1),
        ("entered", 2),
        ("approved", 2),
    ]
    assert hitl_manager.channels["fake"].notifications == [
        (
            "requester@example.test",
            "Tu solicitud fue escalada a tier two. Por favor espera un momento mientras la revisan.",
        ),
        ("requester@example.test", "tier two approved"),
    ]


@pytest.mark.asyncio
async def test_exhausted_effects_survive_waiter_cancellation(hitl_manager) -> None:
    """A suspending manager-wide subscriber cannot lose exhaustion or the final notice."""
    events: list[HitlTierEvent] = []

    async def record_event(event: HitlTierEvent) -> None:
        events.append(event)

    async def slow_subscriber(_name: str, _payload: object) -> None:
        await asyncio.sleep(0.01)

    hitl_manager._on_event = slow_subscriber
    policy = EscalationPolicy.build(
        "Single tier",
        [EscalationTier.interact("only", ["first"], channel="fake", timeout=0.05)],
        on_event=record_event,
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        timeout_action=TimeoutAction.ESCALATE,
        originator="requester@example.test",
        notify_channel="fake",
        notify_recipient="requester@example.test",
    )

    await hitl_manager.request_human_input(interaction, channel="fake")
    await asyncio.sleep(0.1)

    assert "exhausted" in [event.kind for event in events]
    assert hitl_manager.channels["fake"].notifications


@pytest.mark.asyncio
async def test_advance_chain_reconciles_existing_result(hitl_manager) -> None:
    """A manual advance after another worker won releases the local waiter."""
    interaction = HumanInteraction(
        question="Approve this request?",
        target_humans=["first"],
        interaction_type=InteractionType.APPROVAL,
        timeout=30,
    )
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await _drain()
    winner = InteractionResult(interaction_id=interaction.interaction_id, status=InteractionStatus.COMPLETED)
    current = await hitl_manager._load_interaction(interaction.interaction_id)
    assert await hitl_manager._persist_result(winner, interaction=current, events=[])

    await hitl_manager.advance_chain(interaction.interaction_id, cause="reject")

    result = await asyncio.wait_for(waiter, timeout=1)
    assert result.status == InteractionStatus.COMPLETED


@pytest.mark.asyncio
async def test_suspend_timeout_effects_survive_losing_contender(hitl_manager) -> None:
    """A contender arriving while the timer publishes cannot cancel the winner's effects."""
    events: list[HitlTierEvent] = []

    async def record_event(event: HitlTierEvent) -> None:
        events.append(event)

    async def slow_publish(_channel: str, _message: str) -> None:
        await asyncio.sleep(0.1)

    hitl_manager._redis.publish = slow_publish
    policy = EscalationPolicy.build(
        "Single suspended tier",
        [EscalationTier.interact("only", ["first"], channel="fake", timeout=0.05)],
        on_event=record_event,
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        timeout_action=TimeoutAction.ESCALATE,
        originator="requester@example.test",
        notify_channel="fake",
        notify_recipient="requester@example.test",
    )

    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=True)
    await asyncio.sleep(0.09)
    await hitl_manager.advance_chain(interaction.interaction_id, cause="reject")
    await asyncio.sleep(0.2)

    assert "exhausted" in [event.kind for event in events]
    assert hitl_manager.channels["fake"].notifications


@pytest.mark.asyncio
async def test_close_is_bounded_when_a_task_cleans_up_slowly(hitl_manager, monkeypatch) -> None:
    """close() gives up on a task that keeps running after cancellation."""
    monkeypatch.setattr("parrot.human.manager._CLOSE_DRAIN_TIMEOUT", 0.05)
    monkeypatch.setattr("parrot.human.manager._CLOSE_CANCEL_TIMEOUT", 0.05)
    release = asyncio.Event()

    async def stubborn() -> None:
        try:
            await asyncio.sleep(30)
        finally:
            await release.wait()

    task = hitl_manager._spawn(stubborn())
    await asyncio.sleep(0)

    await asyncio.wait_for(hitl_manager.close(), timeout=1)

    assert not task.done()
    # Channel and Redis cleanup are still reached behind the stuck task.
    assert hitl_manager.channels == {}
    assert hitl_manager._redis is None
    release.set()
    await asyncio.gather(task, return_exceptions=True)
