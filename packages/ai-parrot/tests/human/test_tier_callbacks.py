"""Tests for FEAT-940 tier lifecycle callbacks (HitlTierEvent, manager dispatch, decisions).

Later FEAT-940 tasks append their tests to this module.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.human.actions.notify import NotifyConfig
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.events import (
    HitlChainExhaustedEvent,
    HitlTierActionExecutedEvent,
    HitlTierActionFailedEvent,
    HitlTierAdvancedEvent,
    HitlTierEnteredEvent,
    HitlTierEvent,
)
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    ChoiceOption,
    BusinessHours,
    ConsensusMode,
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionStatus,
    InteractionType,
    PromptState,
    TimeoutAction,
)
from .conftest import InMemoryRedis, _RecordingHitlJournal

def test_tier_event_defaults() -> None:
    """Only kind + interaction_id are required; an unknown kind is rejected."""
    event = HitlTierEvent(kind="approved", interaction_id="i-1")

    assert event.tier_level == 0
    assert event.policy_id is None
    assert event.tier_name is None
    assert event.cause is None
    assert event.respondent is None
    assert event.value is None
    assert event.originator is None
    assert event.source_agent is None
    assert event.question is None
    assert event.action_metadata == {}
    assert event.timestamp.tzinfo is not None
    assert event.timestamp.utcoffset() is not None

    with pytest.raises(ValidationError):
        HitlTierEvent(kind="decided", interaction_id="i-1")


async def _drain() -> None:
    """Let detached callback tasks run."""
    for _ in range(3):
        await asyncio.sleep(0)


def _policy(
    policy_id: str,
    *,
    callback=None,
    tier_callback=None,
    action_type: EscalationActionType = EscalationActionType.INTERACT,
) -> EscalationPolicy:
    """Build a two-tier policy suitable for callback tests."""
    return EscalationPolicy(
        policy_id=policy_id,
        name=policy_id,
        on_event=callback,
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(
                level=2,
                name="second",
                target_humans=["alice"] if action_type == EscalationActionType.INTERACT else [],
                action_type=action_type,
                on_event=tier_callback,
            ),
        ],
    )


def _interaction(policy: EscalationPolicy, *, level: int = 1) -> HumanInteraction:
    """Build a policy-bound interaction for callback tests."""
    return HumanInteraction(
        interaction_id=f"interaction-{policy.policy_id}-{level}",
        question="Should this proceed?",
        target_humans=["alice"],
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=level,
        originator="originator@example.test",
        source_agent="agent-1",
    )


@pytest.mark.asyncio
async def test_callback_resolution_order(hitl_manager, tier_events) -> None:
    """A tier callback overrides the policy callback, with a policy fallback."""
    policy_events: list[HitlTierEvent] = []

    async def policy_callback(event: HitlTierEvent) -> None:
        policy_events.append(event)

    policy = _policy("resolution", callback=policy_callback, tier_callback=tier_events)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy)

    await hitl_manager._emit(
        "hitl.tier.entered",
        HitlTierEnteredEvent(
            interaction_id=interaction.interaction_id,
            policy_id=policy.policy_id,
            tier_level=2,
            cause="timeout",
        ),
        interaction=interaction,
    )
    await _drain()
    assert [event.kind for event in tier_events.events] == ["entered"]
    assert policy_events == []

    await hitl_manager._emit(
        "hitl.tier.entered",
        HitlTierEnteredEvent(
            interaction_id=interaction.interaction_id,
            policy_id=policy.policy_id,
            tier_level=3,
            cause="timeout",
        ),
        interaction=interaction,
    )
    await _drain()
    assert [event.kind for event in policy_events] == ["entered"]

    no_callback_policy = _policy("no-callback")
    hitl_manager.register_policy(no_callback_policy)
    await hitl_manager._emit(
        "hitl.tier.entered",
        HitlTierEnteredEvent(
            interaction_id="none",
            policy_id=no_callback_policy.policy_id,
            tier_level=1,
            cause="start",
        ),
        interaction=_interaction(no_callback_policy),
    )
    assert hitl_manager._callback_tasks == set()


@pytest.mark.asyncio
async def test_callback_fires_entered_on_start(hitl_manager, tier_events) -> None:
    """Policy resolution emits an entered callback for the starting tier."""
    policy = _policy("start", callback=tier_events)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy, level=0)

    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    await _drain()

    assert len(tier_events.events) == 1
    event = tier_events.events[0]
    assert (event.kind, event.tier_level, event.cause) == ("entered", 1, "start")
    assert [event.event_name for event in hitl_manager._event_journal.events][:2] == [
        "hitl.interaction.requested",
        "hitl.tier.entered",
    ]


@pytest.mark.asyncio
async def test_preset_start_tier_records_no_skips(hitl_manager) -> None:
    """A caller-supplied cursor must not fabricate skipped-tier evidence."""
    policy = EscalationPolicy(
        policy_id="preset",
        name="preset",
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(level=2, name="second", target_humans=["bob"]),
        ],
    )
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy, level=2)

    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)

    names = [event.event_name for event in hitl_manager._event_journal.events]
    assert "hitl.tier.advanced" not in names
    assert names.count("hitl.tier.entered") == 1


@pytest.mark.asyncio
async def test_last_tier_timeout_keeps_legacy_departure_callback(hitl_manager, tier_events) -> None:
    """Timing out on the last tier still reports the departure, then exhaustion."""
    policy = _policy("last-timeout", callback=tier_events)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy, level=2)
    await hitl_manager._commit_requested(interaction)

    await hitl_manager._escalate_to_next_tier(interaction, "fake", cause="timeout")
    await _drain()

    assert [(event.kind, event.tier_level) for event in tier_events.events] == [
        ("timeout", 2),
        ("exhausted", 2),
    ]


@pytest.mark.asyncio
async def test_retry_commits_timeout_before_redispatch(hitl_manager) -> None:
    """A tier retry durably records its timeout before another send attempt."""
    policy = _policy("retry")
    interaction = _interaction(policy)
    interaction.timeout_action = TimeoutAction.RETRY
    await hitl_manager._commit_requested(interaction)

    await hitl_manager._retry(interaction, "fake")

    names = [event.event_name for event in hitl_manager._event_journal.events]
    assert names[:3] == [
        "hitl.interaction.requested",
        "hitl.tier.timed_out",
        "hitl.dispatch.before",
    ]
    stored = hitl_manager._event_journal.interactions[interaction.interaction_id]
    assert stored.timeout_action == TimeoutAction.CANCEL
    await _cancel_timeout(hitl_manager, interaction.interaction_id)


@pytest.mark.parametrize(
    ("event_name", "payload", "expected"),
    [
        (
            "hitl.tier.entered",
            lambda: HitlTierEnteredEvent(interaction_id="i", policy_id="mapping", tier_level=1, cause="start"),
            ("entered", 1, "start", {}),
        ),
        (
            "hitl.tier.advanced",
            lambda: HitlTierAdvancedEvent(
                interaction_id="i", policy_id="mapping", from_level=1, to_level=2, cause="reject"
            ),
            ("escalated", 1, "reject", {}),
        ),
        (
            "hitl.tier.advanced",
            lambda: HitlTierAdvancedEvent(
                interaction_id="i", policy_id="mapping", from_level=1, to_level=2, cause="timeout"
            ),
            ("timeout", 1, "timeout", {}),
        ),
        (
            "hitl.tier.advanced",
            lambda: HitlTierAdvancedEvent(
                interaction_id="i", policy_id="mapping", from_level=1, to_level=2, cause="action_failed"
            ),
            ("advanced", 1, "action_failed", {}),
        ),
        (
            "hitl.tier.action_executed",
            lambda: HitlTierActionExecutedEvent(
                interaction_id="i",
                policy_id="mapping",
                tier_level=2,
                kind="notify",
                action_metadata={"message_id": "m1"},
            ),
            ("action_executed", 2, None, {"message_id": "m1"}),
        ),
        (
            "hitl.tier.action_failed",
            lambda: HitlTierActionFailedEvent(
                interaction_id="i", policy_id="mapping", tier_level=2, kind="notify", reason="offline"
            ),
            ("action_failed", 2, None, {"reason": "offline"}),
        ),
        (
            "hitl.chain.exhausted",
            lambda: HitlChainExhaustedEvent(interaction_id="i", policy_id="mapping"),
            ("exhausted", 2, None, {}),
        ),
    ],
)
def test_to_tier_event_mapping(event_name, payload, expected) -> None:
    """Every legacy lifecycle emission maps to its specified callback event."""
    manager = HumanInteractionManager()
    policy = _policy("mapping")
    interaction = _interaction(policy, level=2)

    event = manager._to_tier_event(event_name, payload(), interaction)

    assert event is not None
    kind, tier_level, cause, action_metadata = expected
    assert (event.kind, event.tier_level, event.cause, event.action_metadata) == (
        kind,
        tier_level,
        cause,
        action_metadata,
    )
    assert event.tier_name == ("first" if tier_level == 1 else "second")
    assert (event.originator, event.source_agent, event.question) == (
        interaction.originator,
        interaction.source_agent,
        interaction.question,
    )

    direct = HitlTierEvent(kind="approved", interaction_id="i", tier_level=2)
    assert manager._to_tier_event("hitl.tier.decided", direct, interaction) is direct


@pytest.mark.asyncio
async def test_callback_exception_is_swallowed(hitl_manager, caplog) -> None:
    """A failing callback logs its context but does not stop result resolution."""

    async def failing_callback(event: HitlTierEvent) -> None:
        raise RuntimeError("callback failure")

    policy = _policy("failing", callback=failing_callback)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy, level=0)
    request = asyncio.create_task(hitl_manager.request_human_input(interaction, "fake"))
    await _drain()
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="alice",
            value="approved",
            response_type=InteractionType.FREE_TEXT,
        )
    )

    result = await request
    assert result.status == InteractionStatus.COMPLETED
    assert interaction.interaction_id in caplog.text
    assert "kind=entered" in caplog.text


@pytest.mark.asyncio
async def test_slow_callback_does_not_block_result(hitl_manager) -> None:
    """A hanging callback remains detached while a NOTIFY hand-off resolves."""
    callback_started = asyncio.Event()
    callback_release = asyncio.Event()

    async def slow_callback(event: HitlTierEvent) -> None:
        callback_started.set()
        await callback_release.wait()

    policy = _policy("slow", callback=slow_callback, action_type=EscalationActionType.NOTIFY)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy)
    future = asyncio.get_running_loop().create_future()
    hitl_manager._pending_futures[interaction.interaction_id] = future
    hitl_manager._actions[EscalationActionType.NOTIFY].execute = AsyncMock(return_value={"kind": "notify"})
    await hitl_manager._commit_requested(interaction)

    await hitl_manager._escalate_to_next_tier(interaction, "fake")
    await asyncio.wait_for(callback_started.wait(), timeout=1)

    assert future.done()
    assert any(not task.done() for task in hitl_manager._callback_tasks)
    callback_release.set()
    await _drain()


def _approval_interaction(
    policy_id: str,
    *,
    targets: list[str],
    consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE,
    interaction_type: InteractionType = InteractionType.APPROVAL,
) -> HumanInteraction:
    """Build an interaction whose current tier supplies event metadata."""
    policy = EscalationPolicy(
        policy_id=policy_id,
        name=policy_id,
        tiers=[EscalationTier(level=1, name="approvals", target_humans=targets)],
    )
    return HumanInteraction(
        interaction_id=f"decision-{policy_id}",
        question="Approve this request?",
        interaction_type=interaction_type,
        options=(
            [ChoiceOption(key="selected", label="Selected")]
            if interaction_type == InteractionType.SINGLE_CHOICE
            else None
        ),
        target_humans=targets,
        consensus_mode=consensus_mode,
        policy_id=policy_id,
        policy=policy,
        current_tier_level=1,
        originator="requester@example.test",
        source_agent="approval-agent",
    )


async def _complete_interaction(
    manager: HumanInteractionManager,
    interaction: HumanInteraction,
    responses: list[HumanResponse],
) -> object:
    """Dispatch an interaction and submit all responses to terminal completion."""
    await manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    for response in responses:
        await manager.receive_response(response)
    result = await manager.get_result(interaction.interaction_id)
    assert result is not None
    return result


def _approval_response(interaction_id: str, respondent: str, value: object) -> HumanResponse:
    """Build an approval response, including defensive malformed-value cases."""
    fields = {
        "interaction_id": interaction_id,
        "respondent": respondent,
        "response_type": InteractionType.APPROVAL,
        "value": value,
    }
    if isinstance(value, bool):
        return HumanResponse(**fields)
    return HumanResponse.model_construct(**fields)


@pytest.mark.asyncio
async def test_callback_fires_approved_and_rejected(hitl_manager) -> None:
    """Literal approval booleans emit their corresponding decision event."""
    emissions: list[tuple[str, HitlTierEvent]] = []

    async def record(name: str, payload: HitlTierEvent) -> None:
        emissions.append((name, payload))

    hitl_manager._on_event = record
    for value, kind in ((True, "approved"), (False, "rejected")):
        interaction = _approval_interaction(f"decision-{kind}", targets=["reviewer"])
        result = await _complete_interaction(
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

        assert result.consolidated_value is value

    assert [
        (name, payload.kind, payload.respondent, payload.value, payload.tier_name) for name, payload in emissions
    ] == [
        ("hitl.tier.decided", "approved", "reviewer", True, "approvals"),
        ("hitl.tier.decided", "rejected", "reviewer", False, "approvals"),
    ]


@pytest.mark.asyncio
async def test_conflicting_approval_is_not_a_decision(hitl_manager, caplog) -> None:
    """Conflicts and non-booleans retain their values without decision events."""
    emissions: list[tuple[str, HitlTierEvent]] = []

    async def record(name: str, payload: HitlTierEvent) -> None:
        emissions.append((name, payload))

    hitl_manager._on_event = record
    for mode, targets, values in (
        (ConsensusMode.ALL_REQUIRED, ["first", "second"], [True, False]),
        (ConsensusMode.MAJORITY, ["first", "second"], [True, False]),
    ):
        interaction = _approval_interaction(f"conflict-{mode.value}", targets=targets, consensus_mode=mode)
        result = await _complete_interaction(
            hitl_manager,
            interaction,
            [
                _approval_response(interaction.interaction_id, respondent, value)
                for respondent, value in zip(targets, values, strict=False)
            ],
        )
        assert result.consolidated_value == {"conflict": True, "responses": values}

    quorum = _approval_interaction(
        "conflict-quorum",
        targets=["first", "second", "third", "fourth"],
        consensus_mode=ConsensusMode.QUORUM,
    )
    quorum_responses = [
        _approval_response(quorum.interaction_id, respondent, value)
        for respondent, value in zip(quorum.target_humans, [True, False, "abstain", "abstain"], strict=False)
    ]
    reached, consolidated = hitl_manager._evaluate_consensus(quorum, quorum_responses)
    assert reached is True
    assert consolidated == {"conflict": True, "responses": [True, False, "abstain", "abstain"]}

    unexpected = _approval_interaction("unexpected", targets=["reviewer"])
    hitl_manager._evaluate_consensus = lambda *_: (True, "not-a-boolean")
    result = await _complete_interaction(
        hitl_manager,
        unexpected,
        [_approval_response(unexpected.interaction_id, "reviewer", True)],
    )

    assert result.consolidated_value == "not-a-boolean"
    assert emissions == []
    assert "non-boolean approval outcome" in caplog.text


@pytest.mark.asyncio
async def test_no_decision_event_for_non_approval(hitl_manager) -> None:
    """A completed choice interaction does not use approval decision events."""
    emissions: list[tuple[str, HitlTierEvent]] = []

    async def record(name: str, payload: HitlTierEvent) -> None:
        emissions.append((name, payload))

    hitl_manager._on_event = record
    interaction = _approval_interaction(
        "choice",
        targets=["reviewer"],
        interaction_type=InteractionType.SINGLE_CHOICE,
    )
    result = await _complete_interaction(
        hitl_manager,
        interaction,
        [
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="reviewer",
                response_type=InteractionType.SINGLE_CHOICE,
                value="selected",
            )
        ],
    )

    assert result.consolidated_value == "selected"
    assert emissions == []


@pytest.mark.asyncio
async def test_on_event_still_receives_legacy_events() -> None:
    """The manager-wide subscriber receives the original event name and payload."""
    received: list[tuple[str, object]] = []

    async def on_event(event_name: str, payload: object) -> None:
        received.append((event_name, payload))

    redis = InMemoryRedis()
    manager = HumanInteractionManager(
        on_event=on_event,
        event_journal=_RecordingHitlJournal(redis),
    )
    manager._redis = redis
    policy = _policy("legacy")
    interaction = _interaction(policy)
    payload = HitlTierEnteredEvent(
        interaction_id=interaction.interaction_id,
        policy_id=policy.policy_id,
        tier_level=1,
        cause="start",
    )

    await manager._emit("hitl.tier.entered", payload, interaction=interaction)

    assert received == [("hitl.tier.entered", payload)]


@pytest.mark.asyncio
async def test_callback_fires_action_and_exhausted(hitl_manager, tier_events) -> None:
    """Callbacks receive executed, failed, and exhausted lifecycle events."""
    policy = _policy("actions", tier_callback=tier_events, action_type=EscalationActionType.NOTIFY)
    hitl_manager.register_policy(policy)
    hitl_manager._actions[EscalationActionType.NOTIFY].execute = AsyncMock(
        return_value={"kind": "notify", "message_id": "ok"}
    )
    interaction = _interaction(policy)

    await hitl_manager._commit_requested(interaction)
    await hitl_manager._escalate_to_next_tier(interaction, "fake")
    await _drain()
    assert "action_executed" in [event.kind for event in tier_events.events]

    # The NOTIFY hand-off above claimed that interaction's terminal result, so
    # exhaustion needs a second interaction already sitting on the last tier.
    exhausted_interaction = _interaction(policy, level=2)
    await hitl_manager._commit_requested(exhausted_interaction)
    await hitl_manager._escalate_to_next_tier(exhausted_interaction, "fake")
    await _drain()
    assert "exhausted" in [event.kind for event in tier_events.events]

    tier_events.events.clear()
    failing_interaction = _interaction(policy)
    failing_interaction.interaction_id = "interaction-actions-failure"
    hitl_manager._actions[EscalationActionType.NOTIFY].execute = AsyncMock(
        side_effect=RuntimeError("backend unavailable")
    )
    await hitl_manager._commit_requested(failing_interaction)
    await hitl_manager._escalate_to_next_tier(failing_interaction, "fake")
    await _drain()
    assert "action_failed" in [event.kind for event in tier_events.events]


async def _cancel_timeout(manager: HumanInteractionManager, interaction_id: str) -> None:
    """Cancel a timeout task created while advancing a test interaction."""
    timeout_task = manager._timeout_tasks.pop(interaction_id, None)
    if timeout_task is not None:
        timeout_task.cancel()
        await asyncio.gather(timeout_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_callback_fires_escalated_and_timeout(hitl_manager, tier_events) -> None:
    """Manual and timeout advances each emit one source-tier callback."""
    manual_policy = _policy("manual-advance", callback=tier_events)
    hitl_manager.register_policy(manual_policy)
    manual = _interaction(manual_policy)
    manual.channel = "fake"
    await hitl_manager.request_human_input_async(manual, channel="fake", schedule_timeout=False)

    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=manual.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await _drain()
    manual_events = [event for event in tier_events.events if event.interaction_id == manual.interaction_id]
    assert [(event.kind, event.tier_level) for event in manual_events] == [
        ("escalated", 1),
        ("entered", 2),
    ]
    await _cancel_timeout(hitl_manager, manual.interaction_id)

    timeout_policy = _policy("timeout-advance", callback=tier_events)
    hitl_manager.register_policy(timeout_policy)
    timeout = _interaction(timeout_policy)
    timeout.timeout = 0.01
    timeout.timeout_action = TimeoutAction.ESCALATE
    await hitl_manager._commit_requested(timeout)

    await hitl_manager._handle_timeout(timeout, "fake")
    await _drain()
    timeout_events = [event for event in tier_events.events if event.interaction_id == timeout.interaction_id]
    assert [(event.kind, event.tier_level) for event in timeout_events] == [
        ("timeout", 1),
        ("entered", 2),
    ]
    await _cancel_timeout(hitl_manager, timeout.interaction_id)


@pytest.mark.asyncio
async def test_manual_advance_skip_and_exhaustion(hitl_manager, tier_events) -> None:
    """A manual source event is not duplicated by an off-hours skip or exhaustion."""
    off_hours_policy = EscalationPolicy(
        policy_id="manual-off-hours",
        name="manual-off-hours",
        on_event=tier_events,
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(
                level=2,
                name="off-hours",
                target_humans=["bob"],
                business_hours=BusinessHours(tz="UTC", days="mon-sun", hours="00:00-00:00"),
            ),
        ],
    )
    hitl_manager.register_policy(off_hours_policy)
    skipped = _interaction(off_hours_policy)
    skipped.channel = "fake"
    await hitl_manager.request_human_input_async(skipped, channel="fake", schedule_timeout=False)

    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=skipped.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await _drain()
    skipped_events = [event for event in tier_events.events if event.interaction_id == skipped.interaction_id]
    assert [(event.kind, event.tier_level) for event in skipped_events] == [
        ("escalated", 1),
        ("exhausted", 2),
    ]

    final_policy = _policy("manual-final", callback=tier_events)
    hitl_manager.register_policy(final_policy)
    final = _interaction(final_policy, level=2)
    final.channel = "fake"
    await hitl_manager.request_human_input_async(final, channel="fake", schedule_timeout=False)

    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=final.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await _drain()
    final_events = [event for event in tier_events.events if event.interaction_id == final.interaction_id]
    assert [(event.kind, event.tier_level) for event in final_events] == [
        ("escalated", 2),
        ("exhausted", 2),
    ]


@pytest.mark.asyncio
async def test_source_tier_callback_receives_advance(hitl_manager) -> None:
    """Source callbacks receive advances while destination callbacks receive entry only."""
    first_events: list[HitlTierEvent] = []
    second_events: list[HitlTierEvent] = []

    async def record_first(event: HitlTierEvent) -> None:
        first_events.append(event)

    async def record_second(event: HitlTierEvent) -> None:
        second_events.append(event)

    policy = EscalationPolicy(
        policy_id="source-tier",
        name="source-tier",
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"], on_event=record_first),
            EscalationTier(level=2, name="second", target_humans=["bob"], on_event=record_second),
        ],
    )
    hitl_manager.register_policy(policy)

    manual = _interaction(policy)
    manual.interaction_id = "source-tier-manual"
    manual.channel = "fake"
    await hitl_manager.request_human_input_async(manual, channel="fake", schedule_timeout=False)
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=manual.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await _drain()
    await _cancel_timeout(hitl_manager, manual.interaction_id)

    timeout = _interaction(policy)
    timeout.interaction_id = "source-tier-timeout"
    timeout.timeout = 0.01
    timeout.timeout_action = TimeoutAction.ESCALATE
    await hitl_manager._commit_requested(timeout)
    await hitl_manager._handle_timeout(timeout, "fake")
    await _drain()
    await _cancel_timeout(hitl_manager, timeout.interaction_id)

    assert [event.kind for event in first_events] == ["escalated", "timeout"]
    assert [event.kind for event in second_events] == ["entered", "entered"]


@pytest.mark.asyncio
async def test_callback_fires_cancelled(hitl_manager, tier_events) -> None:
    """A winning cancellation sends its reason to the tier callback once."""
    policy = _policy("cancelled", callback=tier_events)
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy)
    await hitl_manager._persist_interaction(interaction)

    assert await hitl_manager.cancel_pending(interaction.interaction_id, reason="requester_withdrew") is True
    await _drain()

    assert [(event.kind, event.action_metadata) for event in tier_events.events] == [
        ("cancelled", {"reason": "requester_withdrew"})
    ]


@pytest.mark.asyncio
async def test_per_policy_notify_action(hitl_manager) -> None:
    """NOTIFY tiers use their policy action when one was registered."""
    first = _policy("first-notify", action_type=EscalationActionType.NOTIFY)
    second = _policy("second-notify", action_type=EscalationActionType.NOTIFY)
    default = _policy("default-notify", action_type=EscalationActionType.NOTIFY)
    hitl_manager.register_policy(first, notify=NotifyConfig(default_from="one@test"))
    hitl_manager.register_policy(second, notify=NotifyConfig(default_from="two@test"))
    hitl_manager.register_policy(default)

    first_action = hitl_manager._policy_actions[first.policy_id]
    second_action = hitl_manager._policy_actions[second.policy_id]
    default_action = hitl_manager._actions[EscalationActionType.NOTIFY]
    first_action.execute = AsyncMock(return_value={"kind": "notify"})
    second_action.execute = AsyncMock(return_value={"kind": "notify"})
    default_action.execute = AsyncMock(return_value={"kind": "notify"})

    for policy in (first, second, default):
        interaction = _interaction(policy)
        await hitl_manager._commit_requested(interaction)
        await hitl_manager._escalate_to_next_tier(interaction, "fake")

    first_action.execute.assert_awaited_once()
    second_action.execute.assert_awaited_once()
    default_action.execute.assert_awaited_once()
    assert first_action._notify_cfg["default_from"] == "one@test"
    assert second_action._notify_cfg["default_from"] == "two@test"


def test_uuid_policy_id_with_callback_warns(hitl_manager, caplog) -> None:
    """Random policy identifiers warn when callbacks are registered."""

    async def callback(event: HitlTierEvent) -> None:
        return None

    policy = EscalationPolicy(name="uuid callback", on_event=callback)

    hitl_manager.register_policy(policy)

    assert "UUID policy_id" in caplog.text


_REPO_ROOT_FOR_DOCS = Path(__file__).resolve().parents[4]
_DOCS_PAGE = _REPO_ROOT_FOR_DOCS / "wiki" / "integrations" / "hitl-tier-callbacks.md"


def test_hitl_tier_callbacks_docs_page() -> None:
    """The FEAT-940 wiki page exists, has a hyphen-free title and names the public symbols."""
    assert _DOCS_PAGE.is_file()
    text = _DOCS_PAGE.read_text(encoding="utf-8")
    title = re.search(r'^title:\s*"?([^"\n]+)"?', text, re.M)

    assert title is not None
    assert "-" not in title.group(1)
    for symbol in (
        "HitlTierEvent",
        "TierCallback",
        "EscalationTier.interact",
        "EscalationTier.notify",
        "EscalationPolicy.build",
        "NotifyConfig",
        "HumanApprovalTool",
        "setup_hitl_policy",
    ):
        assert symbol in text


@pytest.mark.asyncio
async def test_timeout_into_off_hours_tier_reports_one_timeout(hitl_manager, tier_events) -> None:
    """Skipping a closed tier after a timer expiry serves the source tier one callback."""
    closed = BusinessHours(tz="UTC", days="mon-sun", hours="00:00-00:00")
    policy = EscalationPolicy.build(
        "Off hours skip",
        [
            EscalationTier.interact("open", ["first"], channel="fake", timeout=0.05),
            EscalationTier(level=2, name="closed", target_humans=["second"], business_hours=closed),
            EscalationTier.interact("last", ["third"], channel="fake", timeout=0.05),
        ],
        on_event=tier_events,
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        timeout_action=TimeoutAction.ESCALATE,
    )

    await hitl_manager.request_human_input(interaction, channel="fake")
    await asyncio.sleep(0.2)

    assert [event.kind for event in tier_events.events if event.tier_level == 1].count("timeout") == 1


@pytest.mark.asyncio
async def test_tier_after_off_hours_tier_is_entered_normally(hitl_manager, tier_events) -> None:
    """Only the closed tier is skipped; the one after it is entered and dispatched."""
    closed = BusinessHours(tz="UTC", days="mon-sun", hours="00:00-00:00")
    policy = EscalationPolicy.build(
        "Off hours then open",
        [
            EscalationTier.interact("open", ["first"], channel="fake", timeout=0.05),
            EscalationTier(level=2, name="closed", target_humans=["second"], business_hours=closed),
            EscalationTier.interact("last", ["third"], channel="fake", timeout=0.05),
        ],
        on_event=tier_events,
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        policy_id=policy.policy_id,
        timeout_action=TimeoutAction.ESCALATE,
    )

    await hitl_manager.request_human_input(interaction, channel="fake")
    await asyncio.sleep(0.1)

    assert ("entered", 3) in [(event.kind, event.tier_level) for event in tier_events.events]
    assert ("entered", 2) not in [(event.kind, event.tier_level) for event in tier_events.events]
    assert [human for _, human in hitl_manager.channels["fake"].sent] == ["first", "third"]


@pytest.mark.asyncio
async def test_close_drains_detached_tasks(hitl_manager) -> None:
    """close() lets pending callbacks and notices finish before releasing channels."""
    finished: list[str] = []

    async def slow() -> None:
        await asyncio.sleep(0.02)
        finished.append("done")

    hitl_manager._spawn(slow())
    await hitl_manager.close()

    assert finished == ["done"]


@pytest.mark.asyncio
async def test_tier_advance_updates_only_source_tier(hitl_manager) -> None:
    """A manual advance updates only prompts sent by the departed tier."""
    update_interaction = AsyncMock(return_value=True)
    hitl_manager.channels["fake"].update_interaction = update_interaction
    policy = EscalationPolicy(
        policy_id="prompt-update-manual",
        name="prompt-update-manual",
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(level=2, name="second", target_humans=["bob"]),
        ],
    )
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy)
    interaction.channel = "fake"
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    source_record = (await hitl_manager._delivery_records(interaction.interaction_id))[0]

    verdict = await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )
    await _drain()
    await hitl_manager._drain_detached_tasks(1.0)
    await _cancel_timeout(hitl_manager, interaction.interaction_id)

    assert verdict == PromptState.ESCALATED
    update_interaction.assert_awaited_once_with(
        interaction.interaction_id,
        "alice",
        delivery_id=source_record["attempt"],
        state=PromptState.ESCALATED,
        respondent=None,
        decided_at=None,
    )


@pytest.mark.asyncio
async def test_timeout_off_hours_advance_updates_only_departed_tiers(hitl_manager) -> None:
    """A timeout through a closed tier updates only tiers that actually had prompts."""
    update_interaction = AsyncMock(return_value=True)
    hitl_manager.channels["fake"].update_interaction = update_interaction
    closed = BusinessHours(tz="UTC", days="mon-sun", hours="00:00-00:00")
    policy = EscalationPolicy(
        policy_id="prompt-update-timeout",
        name="prompt-update-timeout",
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(level=2, name="closed", target_humans=["bob"], business_hours=closed),
            EscalationTier(level=3, name="third", target_humans=["carol"]),
        ],
    )
    hitl_manager.register_policy(policy)
    interaction = _interaction(policy)
    interaction.channel = "fake"
    interaction.timeout_action = TimeoutAction.ESCALATE
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    source_record = (await hitl_manager._delivery_records(interaction.interaction_id))[0]

    await hitl_manager._apply_timeout(interaction, "fake")
    await _drain()
    await hitl_manager._drain_detached_tasks(1.0)
    await _cancel_timeout(hitl_manager, interaction.interaction_id)

    update_interaction.assert_awaited_once_with(
        interaction.interaction_id,
        "alice",
        delivery_id=source_record["attempt"],
        state=PromptState.ESCALATED,
        respondent=None,
        decided_at=None,
    )
