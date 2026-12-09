"""Regression tests for the defects confirmed by the FEAT-951 code review."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from parrot.clients.base import AbstractClient
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.ingress import hitl_message_scope
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import (
    ConsensusMode,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
)
from parrot.tools.abstract import AbstractTool


def _interaction(**overrides) -> HumanInteraction:
    """Build a one- or two-target approval interaction."""
    values = {
        "question": "Approve this request?",
        "interaction_type": InteractionType.APPROVAL,
        "target_humans": ["first", "second"],
        "consensus_mode": ConsensusMode.ALL_REQUIRED,
        "timeout": 0.05,
    }
    values.update(overrides)
    return HumanInteraction(**values)


def _reply(interaction: HumanInteraction, respondent: str, value=True, **overrides) -> HumanResponse:
    """Build one approval reply."""
    values = {
        "interaction_id": interaction.interaction_id,
        "respondent": respondent,
        "response_type": InteractionType.APPROVAL,
        "value": value,
    }
    values.update(overrides)
    return HumanResponse(**values)


async def _recorded_events(manager, name: str) -> list:
    """Return recorded events through the public journal accessor."""
    journal = await manager.get_event_journal()
    return [event for event in journal.events if event.event_name == name]


@pytest.mark.asyncio
async def test_caller_cancellation_while_waiting_is_durable(hitl_manager) -> None:
    """Cancelling a blocking caller commits one terminal result and cleans up."""
    interaction = _interaction(timeout=30)
    dispatched = asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    waiter.cancel()

    result = await waiter
    await asyncio.sleep(0)

    assert result.status == InteractionStatus.CANCELLED
    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.CANCELLED
    cancellations = await _recorded_events(hitl_manager, "hitl.interaction.cancelled")
    assert len(cancellations) == 1
    assert cancellations[0].cause == "caller_cancelled"
    assert interaction.interaction_id not in hitl_manager._pending_futures
    assert interaction.interaction_id not in hitl_manager._timeout_tasks


@pytest.mark.asyncio
async def test_caller_cancellation_during_dispatch_is_durable(hitl_manager) -> None:
    """Cancellation during transport dispatch uses the same durable terminal path."""
    interaction = _interaction(timeout=30)
    dispatch_started = asyncio.Event()

    async def blocked_dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatch_started.set()
        await asyncio.Event().wait()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=blocked_dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatch_started.wait()
    waiter.cancel()

    result = await waiter
    await asyncio.sleep(0)

    assert result.status == InteractionStatus.CANCELLED
    assert len(await _recorded_events(hitl_manager, "hitl.interaction.cancelled")) == 1
    assert interaction.interaction_id not in hitl_manager._pending_futures
    assert interaction.interaction_id not in hitl_manager._timeout_tasks


@pytest.mark.asyncio
async def test_caller_cancellation_propagates_journal_failure(hitl_manager) -> None:
    """The blocking API never reports cancellation when its audit claim fails."""
    interaction = _interaction(timeout=30)
    dispatched = asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    journal = await hitl_manager.get_event_journal()
    journal.commit_terminal = AsyncMock(side_effect=HitlAuditUnavailable("down"))
    waiter.cancel()

    with pytest.raises(HitlAuditUnavailable, match="down"):
        await waiter
    await asyncio.sleep(0)

    assert await hitl_manager.get_result(interaction.interaction_id) is None
    assert await _recorded_events(hitl_manager, "hitl.interaction.cancelled") == []
    assert interaction.interaction_id not in hitl_manager._pending_futures
    assert interaction.interaction_id not in hitl_manager._timeout_tasks


@pytest.mark.asyncio
async def test_caller_cancellation_returns_concurrent_terminal_winner(hitl_manager) -> None:
    """A decision that wins the terminal claim is returned to the cancelled caller."""
    interaction = _interaction(timeout=30)
    dispatched = asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    journal = await hitl_manager.get_event_journal()
    commit_terminal = journal.commit_terminal
    winner = InteractionResult(
        interaction_id=interaction.interaction_id,
        status=InteractionStatus.COMPLETED,
        consolidated_value=True,
    )

    async def commit_concurrent_winner(**kwargs) -> bool:
        terminal_event = hitl_manager._terminal_event(interaction=kwargs["interaction"], result=winner)
        assert await commit_terminal(interaction=kwargs["interaction"], result=winner, events=[terminal_event])
        return False

    journal.commit_terminal = AsyncMock(side_effect=commit_concurrent_winner)
    waiter.cancel()

    result = await waiter

    assert result == winner
    assert (await hitl_manager.get_result(interaction.interaction_id)) == winner
    assert len(await _recorded_events(hitl_manager, "hitl.interaction.approved")) == 1
    assert await _recorded_events(hitl_manager, "hitl.interaction.cancelled") == []


@pytest.mark.asyncio
async def test_second_cancel_does_not_abort_the_durable_commit(hitl_manager) -> None:
    """A repeated task.cancel() during the journal write still records the cancellation."""
    interaction = _interaction(timeout=30)
    dispatched, committing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    journal = await hitl_manager.get_event_journal()
    commit_terminal = journal.commit_terminal

    async def slow_commit(**kwargs) -> bool:
        committing.set()
        await release.wait()
        return await commit_terminal(**kwargs)

    journal.commit_terminal = AsyncMock(side_effect=slow_commit)
    waiter.cancel()
    await committing.wait()
    waiter.cancel()
    await asyncio.sleep(0)
    release.set()

    assert (await waiter).status == InteractionStatus.CANCELLED
    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.CANCELLED


@pytest.mark.asyncio
async def test_manager_close_does_not_journal_a_cancellation(hitl_manager) -> None:
    """Shutdown drops the local waiter without deciding the interaction."""
    interaction = _interaction(timeout=30)
    dispatched = asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    journal = await hitl_manager.get_event_journal()
    await hitl_manager.close()

    assert (await waiter).status == InteractionStatus.CANCELLED
    assert interaction.interaction_id not in journal.results
    assert [event for event in journal.events if event.event_name == "hitl.interaction.cancelled"] == []


@pytest.mark.asyncio
async def test_caller_cancellation_during_legacy_escalation_does_not_rehydrate(hitl_manager) -> None:
    """A waiter taken by ``_escalate`` is resolved directly, never rehydrated."""
    interaction = _interaction(timeout=30)
    dispatched = asyncio.Event()

    async def dispatch(interaction_arg: HumanInteraction, channel: str) -> None:
        dispatched.set()

    hitl_manager._dispatch_to_channel = AsyncMock(side_effect=dispatch)
    hitl_manager._trigger_rehydration = AsyncMock()
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await dispatched.wait()
    hitl_manager._pending_futures.pop(interaction.interaction_id)  # what ``_escalate`` does
    waiter.cancel()

    assert (await waiter).status == InteractionStatus.CANCELLED
    hitl_manager._trigger_rehydration.assert_not_awaited()
    assert interaction.interaction_id not in hitl_manager._pending_futures


@pytest.mark.asyncio
async def test_legacy_escalation_child_keeps_parent_ingress_correlation(hitl_manager) -> None:
    """A legacy escalation child keeps ingress identity but not delivery identity."""
    received_at = datetime.now(timezone.utc)
    parent = _interaction(
        target_humans=["first"],
        escalation_targets=["second"],
        correlation_id="correlation-1",
        source_message_id="message-1",
        source_message_received_at=received_at,
        session_id="session-1",
        delivery_id="parent-delivery",
    )
    original_future = asyncio.get_running_loop().create_future()
    hitl_manager._pending_futures[parent.interaction_id] = original_future
    hitl_manager._update_status = AsyncMock()
    hitl_manager._persist_result = AsyncMock(return_value=True)
    child_result = InteractionResult(interaction_id="child-result", status=InteractionStatus.COMPLETED)
    hitl_manager.request_human_input = AsyncMock(return_value=child_result)

    await hitl_manager._escalate(parent, "fake")

    child = hitl_manager.request_human_input.await_args.args[0]
    assert child.interaction_id != parent.interaction_id
    assert child.correlation_id == parent.correlation_id
    assert child.source_message_id == parent.source_message_id
    assert child.source_message_received_at == parent.source_message_received_at
    assert child.session_id == parent.session_id
    assert child.delivery_id is None


@pytest.mark.asyncio
async def test_timeout_after_partial_vote_resolves_waiter(hitl_manager) -> None:
    """A vote that moves the revision cannot disarm the deadline."""
    interaction = _interaction(timeout=0.1)
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await asyncio.sleep(0.02)
    await hitl_manager.receive_response(_reply(interaction, "first"))

    result = await asyncio.wait_for(waiter, timeout=2)

    assert result.status == InteractionStatus.TIMEOUT


@pytest.mark.asyncio
async def test_timeout_journal_failure_fails_waiter(hitl_manager) -> None:
    """A timer that cannot record its outcome surfaces the error to the caller."""
    interaction = _interaction()
    waiter = asyncio.create_task(hitl_manager.request_human_input(interaction, channel="fake"))
    await asyncio.sleep(0.01)
    journal = await hitl_manager.get_event_journal()
    journal.commit_terminal = AsyncMock(side_effect=HitlAuditUnavailable("down"))

    with pytest.raises(HitlAuditUnavailable):
        await asyncio.wait_for(waiter, timeout=2)


@pytest.mark.asyncio
async def test_escalation_losing_to_terminal_winner_stops(hitl_manager) -> None:
    """An escalation overtaken by a terminal result returns without recursing."""
    policy = EscalationPolicy.build(
        "Two tiers",
        [
            EscalationTier.interact("one", ["first"], channel="fake", timeout=30),
            EscalationTier.interact("two", ["second"], channel="fake", timeout=30),
        ],
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve?", interaction_type=InteractionType.APPROVAL, policy_id=policy.policy_id
    )
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    stale = await hitl_manager._load_interaction(interaction.interaction_id)
    winner = InteractionResult(interaction_id=interaction.interaction_id, status=InteractionStatus.COMPLETED)
    assert await hitl_manager._persist_result(winner, interaction=stale, events=[])

    await hitl_manager._escalate_to_next_tier(stale, "fake", cause="reject")

    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.COMPLETED


@pytest.mark.asyncio
async def test_escalation_for_superseded_tier_is_ignored(hitl_manager) -> None:
    """A manual escalation never advances a tier it was not submitted on."""
    policy = EscalationPolicy.build(
        "Three tiers",
        [EscalationTier.interact(str(level), [f"human-{level}"], channel="fake", timeout=30) for level in (1, 2, 3)],
    )
    hitl_manager.register_policy(policy)
    interaction = HumanInteraction(
        question="Approve?", interaction_type=InteractionType.APPROVAL, policy_id=policy.policy_id
    )
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    escalate = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="human-1",
        response_type=InteractionType.FREE_TEXT,
        value=ESCALATE_OPTION_KEY,
    )
    await hitl_manager.receive_response(escalate)

    await hitl_manager.advance_chain(interaction.interaction_id, cause="reject", response=escalate)

    current = await hitl_manager._load_interaction(interaction.interaction_id)
    assert current.current_tier_level == 2


@pytest.mark.asyncio
async def test_message_scope_keeps_tool_source_agent(hitl_manager) -> None:
    """A tool asking under its own name is not rejected inside a message scope."""
    interaction = _interaction(source_agent="jira-specialist", timeout=30)
    journal = await hitl_manager.get_event_journal()

    async with hitl_message_scope(journal, question="hi", source_agent="bot", user_id="u", session_id=None):
        await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)

    stored = await hitl_manager._load_interaction(interaction.interaction_id)
    assert stored.source_agent == "jira-specialist"
    assert stored.correlation_id is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("same_person", [True, False])
async def test_channel_decides_recipient_identity(hitl_manager, same_person: bool) -> None:
    """A platform ID is accepted only when the channel proves it is the recipient."""
    channel = hitl_manager.channels["fake"]
    channel.is_recipient_identity = AsyncMock(return_value=same_person)
    interaction = _interaction(target_humans=["ada@example.test"], consensus_mode=ConsensusMode.FIRST_RESPONSE)
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    delivery_id = await hitl_manager.delivery_id_for(interaction.interaction_id)
    assert delivery_id is not None

    await hitl_manager.receive_response(_reply(interaction, "aad-object-id", delivery_id=delivery_id))

    assert (await hitl_manager.get_result(interaction.interaction_id) is not None) is same_person
    channel.is_recipient_identity.assert_awaited_once_with("ada@example.test", "aad-object-id")


@pytest.mark.asyncio
async def test_redelivered_submission_is_idempotent(hitl_manager) -> None:
    """A transport retry with a rebuilt timestamp reuses the stored receipt."""
    interaction = _interaction(timeout=30)
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)
    first = _reply(interaction, "first", response_id="activity-1")
    retry = first.model_copy(update={"timestamp": first.timestamp + timedelta(seconds=5), "delivery_id": None})

    await hitl_manager.receive_response(first)
    await hitl_manager.receive_response(retry)

    assert len(await _recorded_events(hitl_manager, "hitl.response.received")) == 1


@pytest.mark.asyncio
async def test_same_transport_id_from_two_people_is_distinct(hitl_manager) -> None:
    """Per-chat message numbers do not collide across respondents."""
    interaction = _interaction(timeout=30)
    await hitl_manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)

    for respondent in ("first", "second"):
        await hitl_manager.receive_response(
            _reply(interaction, respondent, response_id="7", timestamp=datetime.now(timezone.utc))
        )

    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.COMPLETED


class _FailingAuditTool(AbstractTool):
    """Tool whose durable audit write fails."""

    name = "failing_audit"
    description = "Fails while writing HITL evidence."

    async def _execute(self, **kwargs):
        raise HitlAuditUnavailable("down")


@pytest.mark.asyncio
async def test_audit_failure_is_not_a_tool_result() -> None:
    """The tool layer propagates audit failures instead of reporting them to the model."""
    with pytest.raises(HitlAuditUnavailable):
        await _FailingAuditTool().execute()


@pytest.mark.asyncio
async def test_audit_failure_stops_client_tool_loop() -> None:
    """The generic client loop does not turn an audit failure into a tool error."""
    client = SimpleNamespace(_execute_tool=AsyncMock(side_effect=HitlAuditUnavailable("down")))

    with pytest.raises(HitlAuditUnavailable):
        await AbstractClient._execute_tool_call(client, {"name": "ask_human", "input": {}, "id": "call-1"})


@pytest.mark.asyncio
@pytest.mark.parametrize(("object_id", "expected"), [("aad-1", True), ("aad-2", False), (None, False)])
async def test_teams_matches_email_to_object_id(object_id, expected) -> None:
    """Teams proves identity through Graph and fails closed when it cannot."""
    teams = pytest.importorskip("parrot.human.channels.teams")
    resolved = None if object_id is None else SimpleNamespace(aad_object_id=object_id)
    channel = SimpleNamespace(_graph_client=SimpleNamespace(get_user_by_email=AsyncMock(return_value=resolved)))

    matched = await teams.TeamsHumanChannel.is_recipient_identity(channel, "ada@example.test", "aad-1")

    assert matched is expected
