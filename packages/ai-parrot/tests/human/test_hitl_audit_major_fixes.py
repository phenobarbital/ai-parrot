"""Regression tests for the major issues deferred by the FEAT-951 code review."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from parrot.bots.data import PandasAgent
from parrot.bots.voice import VoiceBot
from parrot.human.ingress import _stream_in_hitl_scope, current_hitl_message
from parrot.human.journal import HitlTransitionConflict
from parrot.human.models import (
    ConsensusMode,
    HumanInteraction,
    HumanResponse,
    InteractionStatus,
    InteractionType,
)


def _interaction(**overrides) -> HumanInteraction:
    """Build a two-target approval interaction that does not time out during a test."""
    values = {
        "question": "Approve this request?",
        "interaction_type": InteractionType.APPROVAL,
        "target_humans": ["first", "second"],
        "consensus_mode": ConsensusMode.ALL_REQUIRED,
        "timeout": 30,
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


async def _events(manager, name: str) -> list:
    """Return recorded events of one name."""
    journal = await manager.get_event_journal()
    return [event for event in journal.events if event.event_name == name]


async def _send(manager, interaction: HumanInteraction) -> None:
    """Dispatch an interaction without arming a timer."""
    await manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)


async def _redispatch(manager, interaction: HumanInteraction) -> None:
    """Send a second attempt to every target, as a retry does."""
    stored = await manager._load_interaction(interaction.interaction_id)
    await manager._dispatch_to_channel(stored, "fake")


@pytest.mark.asyncio
async def test_reply_without_delivery_id_after_retry_is_ignored(hitl_manager) -> None:
    """The spec forbids guessing which of two attempts was answered."""
    interaction = _interaction()
    await _send(hitl_manager, interaction)
    await _redispatch(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "first"))

    assert [event.cause for event in await _events(hitl_manager, "hitl.response.ignored")] == ["ambiguous_delivery"]


@pytest.mark.asyncio
async def test_one_person_cannot_vote_once_per_attempt(hitl_manager) -> None:
    """Answering both cards of a retried request counts as one vote."""
    interaction = _interaction()
    await _send(hitl_manager, interaction)
    await _redispatch(hitl_manager, interaction)
    journal = await hitl_manager.get_event_journal()
    attempts = [
        item["attempt"] for item in await journal.deliveries(interaction.interaction_id) if item["recipient"] == "first"
    ]

    for attempt in attempts:
        await hitl_manager.receive_response(_reply(interaction, "first", delivery_id=attempt))

    assert len(attempts) == 2
    assert await hitl_manager.get_result(interaction.interaction_id) is None
    assert [event.cause for event in await _events(hitl_manager, "hitl.response.ignored")] == ["duplicate"]


@pytest.mark.asyncio
async def test_redelivery_after_retry_keeps_first_attribution(hitl_manager) -> None:
    """A transport retry is still idempotent once a second attempt exists."""
    interaction = _interaction()
    await _send(hitl_manager, interaction)
    first = _reply(interaction, "first", response_id="activity-1")
    again = first.model_copy(deep=True)
    await hitl_manager.receive_response(first)
    await _redispatch(hitl_manager, interaction)

    await hitl_manager.receive_response(again)

    assert len(await _events(hitl_manager, "hitl.response.received")) == 1


@pytest.mark.asyncio
async def test_open_broadcast_can_be_answered(hitl_manager) -> None:
    """An interaction without targets accepts a reply and says it had no delivery."""
    interaction = _interaction(target_humans=[], consensus_mode=ConsensusMode.FIRST_RESPONSE)
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "anyone"))

    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.COMPLETED
    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert receipt.details["delivery_attribution"] == "open_broadcast"


@pytest.mark.asyncio
@pytest.mark.parametrize(("respondent", "accepted"), [("first", True), ("intruder", False)])
async def test_pre_audit_interaction_accepts_only_its_targets(hitl_manager, respondent, accepted) -> None:
    """An interaction in flight at upgrade stays answerable by a listed target."""
    interaction = _interaction(target_humans=["first"], consensus_mode=ConsensusMode.FIRST_RESPONSE)
    await hitl_manager._persist_interaction(interaction)

    await hitl_manager.receive_response(_reply(interaction, respondent))

    assert (await hitl_manager.get_result(interaction.interaction_id) is not None) is accepted


@pytest.mark.asyncio
@pytest.mark.parametrize("targets", [[], ["first"]])
async def test_tiered_interaction_without_dispatch_stays_closed(hitl_manager, targets) -> None:
    """Neither compatibility path applies where a tier could be guessed."""
    interaction = _interaction(target_humans=targets, policy_id="policy", current_tier_level=2)
    await hitl_manager._persist_interaction(interaction)

    await hitl_manager.receive_response(_reply(interaction, "first"))

    assert [event.cause for event in await _events(hitl_manager, "hitl.response.ignored")] == ["missing_delivery"]


@pytest.mark.asyncio
async def test_new_interaction_without_dispatch_stays_closed(hitl_manager) -> None:
    """The upgrade path never applies to an interaction created with audit evidence."""
    interaction = _interaction(target_humans=["first"], consensus_mode=ConsensusMode.FIRST_RESPONSE)
    await hitl_manager._commit_requested(interaction)

    await hitl_manager.receive_response(_reply(interaction, "first"))

    assert [event.cause for event in await _events(hitl_manager, "hitl.response.ignored")] == ["missing_delivery"]


@pytest.mark.asyncio
async def test_cancel_retries_after_concurrent_change(hitl_manager) -> None:
    """A vote landing during cancellation does not surface to the canceller."""
    interaction = _interaction()
    await _send(hitl_manager, interaction)
    journal = await hitl_manager.get_event_journal()
    commit = journal.commit_terminal

    async def lose_once(**kwargs):
        journal.commit_terminal = commit
        raise HitlTransitionConflict("interaction revision changed")

    journal.commit_terminal = lose_once

    assert await hitl_manager.cancel_pending(interaction.interaction_id) is True
    assert (await hitl_manager.get_result(interaction.interaction_id)).status == InteractionStatus.CANCELLED


@pytest.mark.asyncio
@pytest.mark.parametrize(("outcome", "name"), [(False, "failed"), (True, "sent"), (None, "sent")])
async def test_notification_outcome_is_recorded(hitl_manager, outcome, name) -> None:
    """A channel that reports a refused message is not journaled as sent."""
    hitl_manager.channels["fake"].send_notification = AsyncMock(return_value=outcome)
    interaction = _interaction(notify_channel="fake", notify_recipient="requester")

    await hitl_manager._notify_originator(interaction, "done")

    assert len(await _events(hitl_manager, f"hitl.notification.{name}")) == 1


@pytest.mark.asyncio
async def test_stream_scope_is_invisible_to_the_consumer(hitl_manager) -> None:
    """The context exists while producing and closing, never between chunks."""
    journal = await hitl_manager.get_event_journal()
    seen = []

    async def produce():
        try:
            seen.append(current_hitl_message())
            yield 1
            seen.append(current_hitl_message())
            yield 2
        finally:
            seen.append(current_hitl_message())

    stream = _stream_in_hitl_scope(journal, produce, question="hi", source_agent="bot", user_id="u", session_id=None)
    async for _ in stream:
        assert current_hitl_message() is None
        if len(seen) == 2:
            break
    await stream.aclose()

    assert len(seen) == 3
    assert seen[0] is not None and seen == [seen[0]] * 3
    assert current_hitl_message() is None


class _Reached(Exception):
    """Stops an entry point right after its ingress scope opened."""


@pytest.mark.asyncio
async def test_pandas_agent_records_original_message(hitl_manager) -> None:
    """PandasAgent.ask opens the ingress scope before doing any work."""
    journal = await hitl_manager.get_event_journal()
    agent = PandasAgent.__new__(PandasAgent)
    agent._hitl_journal = journal
    agent.name = "analyst"

    def stop(**kwargs):
        assert current_hitl_message() is not None
        raise _Reached

    agent._memory_request_scope = stop
    agent._memory_key_id = "analyst"

    with pytest.raises(_Reached):
        await PandasAgent.ask(agent, "total sales?", user_id="u")

    receipt = (await _events(hitl_manager, "hitl.message.received"))[0]
    assert receipt.details["question"] == "total sales?"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "argument", "question"),
    [("ask", "hello", "hello"), ("ask_stream", b"pcm", "[audio input: transcript unavailable at receipt]")],
)
async def test_voice_bot_records_ingress(hitl_manager, method, argument, question) -> None:
    """Both voice entry points record one receipt and never store audio."""
    journal = await hitl_manager.get_event_journal()
    bot = VoiceBot.__new__(VoiceBot)
    bot._hitl_journal = journal
    bot.name = "voice"
    bot._memory_key_id = "voice"

    def stop(tenant):
        assert current_hitl_message() is not None
        raise _Reached

    bot._bind_call_identity = stop

    with pytest.raises(_Reached):
        await asyncio.wait_for(anext(getattr(VoiceBot, method)(bot, argument, user_id="u")), timeout=2)

    receipt = (await _events(hitl_manager, "hitl.message.received"))[0]
    assert receipt.details["question"] == question
    assert current_hitl_message() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("respondent", ["first", "intruder"])
async def test_pre_audit_redelivery_after_retry_is_idempotent(hitl_manager, respondent) -> None:
    """A pre-upgrade reply redelivered after new attempts keeps its first receipt."""
    interaction = _interaction()
    await hitl_manager._persist_interaction(interaction)
    reply = _reply(interaction, respondent, response_id="activity-1")
    again = reply.model_copy(deep=True)
    await hitl_manager.receive_response(reply)
    await _redispatch(hitl_manager, interaction)

    await hitl_manager.receive_response(again)

    assert len(await _events(hitl_manager, "hitl.response.received")) == 1


@pytest.mark.asyncio
async def test_approval_without_delivery_is_marked(hitl_manager) -> None:
    """Subscribers to approvals can tell no delivery stood behind one."""
    interaction = _interaction(target_humans=[], consensus_mode=ConsensusMode.FIRST_RESPONSE)
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "anyone"))

    approved = (await _events(hitl_manager, "hitl.response.approved"))[0]
    assert approved.details["delivery_attribution"] == "open_broadcast"


class _ReconnectingClient:
    """Voice client that asks for one reconnect, as a provider limit does."""

    voice_capabilities = None

    def __init__(self) -> None:
        self.contexts = []

    async def stream_voice(self, audio_iterator, **kwargs):
        """Yield one response per connection."""
        self.contexts.append(current_hitl_message())
        yield SimpleNamespace(metadata={"reconnect_required": len(self.contexts) == 1})


@pytest.mark.asyncio
async def test_voice_reconnect_keeps_one_original_message(hitl_manager) -> None:
    """One turn is one receipt, and an unverified user ID is never an actor."""
    handler = pytest.importorskip("parrot.voice.handler")
    journal = await hitl_manager.get_event_journal()
    bot = SimpleNamespace(_hitl_journal=journal, name="voice")
    connection = SimpleNamespace(bot=bot, authenticated=False, user=None, user_id="ceo@example.test")
    session = handler._HandlerVoiceSession.__new__(handler._HandlerVoiceSession)
    session._connection = connection
    session.session_id = "voice-session"
    client = _ReconnectingClient()
    session.client = client
    session.system_prompt = ""
    session.stt_only = False
    session.voice_config = SimpleNamespace(
        to_stream_options=lambda stt_only: None, reconnect_on_limit=True, max_reconnects=3
    )
    session._reconnect_count = 0
    session._check_capability_notices = lambda options: []
    session._send = AsyncMock()
    session._relay = AsyncMock()
    session._queue = asyncio.Queue()
    session._task = None
    session.logger = logging.getLogger(__name__)

    await session._run_turn(1)

    receipts = await _events(hitl_manager, "hitl.message.received")
    assert len(receipts) == 1
    assert (receipts[0].actor_kind, receipts[0].actor_id) == ("unknown", None)
    assert len(client.contexts) == 2
    assert client.contexts[0] is not None and client.contexts[0] is client.contexts[1]
