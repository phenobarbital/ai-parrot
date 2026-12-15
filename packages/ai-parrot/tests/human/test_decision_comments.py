"""FEAT-996 M2 — manager comment flow: normalize, enforce, record, propagate and amend."""

from __future__ import annotations

import asyncio

import pytest

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    COMMENT_MAX_LENGTH,
    ChoiceOption,
    ConsensusMode,
    EscalationPolicy,
    EscalationTier,
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionStatus,
    InteractionType,
    PromptState,
)


async def _drain() -> None:
    """Let detached prompt-update and notice tasks run."""
    for _ in range(5):
        await asyncio.sleep(0)


def _interaction(**overrides) -> HumanInteraction:
    """Build an approval interaction that does not time out during a test."""
    values = {
        "question": "Approve this request?",
        "interaction_type": InteractionType.APPROVAL,
        "target_humans": ["alice"],
        "consensus_mode": ConsensusMode.FIRST_RESPONSE,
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


async def _send(manager, interaction: HumanInteraction) -> None:
    """Dispatch an interaction without arming a timer."""
    await manager.request_human_input_async(interaction, channel="fake", schedule_timeout=False)


async def _events(manager, name: str) -> list:
    """Return recorded events of one name."""
    journal = await manager.get_event_journal()
    return [event for event in journal.events if event.event_name == name]


def _policy_with_message(key: str, message: str) -> EscalationPolicy:
    """Build a one-tier policy whose tier overrides one decision message."""
    return EscalationPolicy(
        policy_id="comment-policy",
        name="comment-policy",
        tiers=[
            EscalationTier(
                level=1,
                name="first",
                target_humans=["alice"],
                action_metadata={key: message},
            )
        ],
    )


# ── AC5: normalization ────────────────────────────────────────────────────────


def test_normalize_comment() -> None:
    """Strip, empty → None, non-str → None, >1000 cut + truncated flag."""
    normalize = HumanInteractionManager._normalize_comment
    assert normalize("  hello  ") == ("hello", False)
    assert normalize("") == (None, False)
    assert normalize("   \n\t ") == (None, False)
    assert normalize(None) == (None, False)
    assert normalize(123) == (None, False)
    long_text = "x" * (COMMENT_MAX_LENGTH + 1)
    assert normalize(long_text) == ("x" * COMMENT_MAX_LENGTH, True)
    assert normalize("y" * COMMENT_MAX_LENGTH) == ("y" * COMMENT_MAX_LENGTH, False)


# ── AC6: soft enforcement marks a missing required comment ────────────────────


@pytest.mark.asyncio
async def test_soft_missing_comment_marked(hitl_manager) -> None:
    """Soft enforcement accepts a missing required comment and marks it."""
    interaction = _interaction(comment_mode="required", comment_enforcement="soft")
    await _send(hitl_manager, interaction)

    state = await hitl_manager.receive_response(_reply(interaction, "alice", False))

    assert state == PromptState.REJECTED
    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert receipt.details["comment_missing"] is True
    assert "comment" not in receipt.details
    rejected = (await _events(hitl_manager, "hitl.response.rejected"))[0]
    assert rejected.details["comment_missing"] is True


# ── AC7: strict enforcement refuses before journaling ─────────────────────────


@pytest.mark.asyncio
async def test_strict_missing_comment_refused_before_journal(hitl_manager) -> None:
    """Strict + required + missing raises HitlCommentRequired before any journal write."""
    interaction = _interaction(comment_mode="required_on_reject", comment_enforcement="strict")
    await _send(hitl_manager, interaction)
    journal = await hitl_manager.get_event_journal()
    before = len(journal.events)

    with pytest.raises(HitlCommentRequired) as excinfo:
        await hitl_manager.receive_response(_reply(interaction, "alice", False))

    assert excinfo.value.interaction_id == interaction.interaction_id
    assert excinfo.value.decision is False
    assert len(journal.events) == before
    assert await hitl_manager.get_result(interaction.interaction_id) is None
    stored = await hitl_manager._load_interaction(interaction.interaction_id)
    assert stored.status == InteractionStatus.DELIVERED


@pytest.mark.asyncio
async def test_strict_late_submission_not_refused(hitl_manager) -> None:
    """A late submission (result already persisted) is never refused by the strict rule."""
    interaction = _interaction(comment_mode="required", comment_enforcement="strict")
    await _send(hitl_manager, interaction)
    await hitl_manager.receive_response(_reply(interaction, "alice", True, comment="ok"))
    assert await hitl_manager.get_result(interaction.interaction_id) is not None

    state = await hitl_manager.receive_response(_reply(interaction, "bob", True))

    assert state is None
    assert [event.cause for event in await _events(hitl_manager, "hitl.response.ignored")] == ["late"]


@pytest.mark.asyncio
async def test_escalate_sentinel_ignores_comment_requirement(hitl_manager) -> None:
    """The escalate sentinel is a control signal: comment rules never apply to it."""
    policy = EscalationPolicy(
        policy_id="escalation",
        name="escalation",
        tiers=[
            EscalationTier(level=1, name="first", target_humans=["alice"]),
            EscalationTier(level=2, name="second", target_humans=["bob"]),
        ],
    )
    hitl_manager.register_policy(policy)
    interaction = _interaction(
        comment_mode="required",
        comment_enforcement="strict",
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=1,
    )
    await _send(hitl_manager, interaction)

    state = await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="alice",
            response_type=InteractionType.FREE_TEXT,
            value=ESCALATE_OPTION_KEY,
        )
    )

    assert state == PromptState.ESCALATED
    assert (await _events(hitl_manager, "hitl.response.escalated"))[0].details.get("comment") is None


# ── AC8: response events carry the comment ────────────────────────────────────


@pytest.mark.asyncio
async def test_response_events_carry_comment(hitl_manager) -> None:
    """Receipt and accepted event carry details.comment; reason is never used."""
    interaction = _interaction(comment_mode="optional")
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "alice", False, comment="  not justified  "))

    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert receipt.details["comment"] == "not justified"
    assert "reason" not in receipt.details
    rejected = (await _events(hitl_manager, "hitl.response.rejected"))[0]
    assert rejected.details["comment"] == "not justified"
    assert "reason" not in rejected.details


@pytest.mark.asyncio
async def test_comment_truncated_flag_on_events(hitl_manager) -> None:
    """A comment longer than COMMENT_MAX_LENGTH is cut and flagged on every event."""
    interaction = _interaction(comment_mode="optional")
    await _send(hitl_manager, interaction)
    response = _reply(interaction, "alice", True, comment="z" * (COMMENT_MAX_LENGTH + 5))

    await hitl_manager.receive_response(response)

    assert response.comment == "z" * COMMENT_MAX_LENGTH
    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert receipt.details["comment"] == "z" * COMMENT_MAX_LENGTH
    assert receipt.details["comment_truncated"] is True
    approved = (await _events(hitl_manager, "hitl.response.approved"))[0]
    assert approved.details["comment_truncated"] is True


# ── AC9: decided tier event ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_decided_event_comment_and_comments(hitl_manager) -> None:
    """MAJORITY decided event carries the deciding response's comment and every vote."""
    recorded: list = []

    async def on_event(name, payload) -> None:
        recorded.append((name, payload))

    manager = HumanInteractionManager(
        channels=hitl_manager.channels,
        event_journal=hitl_manager._event_journal,
        on_event=on_event,
    )
    manager._redis = hitl_manager._redis
    interaction = _interaction(
        comment_mode="required_on_reject",
        target_humans=["a", "b", "c"],
        consensus_mode=ConsensusMode.MAJORITY,
    )
    await _send(manager, interaction)
    await manager.receive_response(_reply(interaction, "a", False, comment="too risky"))
    await manager.receive_response(_reply(interaction, "b", True))
    await manager.receive_response(_reply(interaction, "c", False))

    decided = [payload for name, payload in recorded if name == "hitl.tier.decided"]
    assert len(decided) == 1
    event = decided[0]
    assert event.kind == "rejected"
    assert event.respondent == "c"
    assert event.comment is None
    assert event.comment_missing is True
    by_respondent = {vote.respondent: vote for vote in event.comments}
    assert set(by_respondent) == {"a", "b", "c"}
    assert by_respondent["a"].comment == "too risky"
    assert by_respondent["a"].comment_missing is False
    assert by_respondent["b"].comment is None
    assert by_respondent["b"].comment_missing is False
    assert by_respondent["c"].comment_missing is True


# ── AC10: originator notice ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_notice_appends_reason(hitl_manager) -> None:
    """By default the originator notice appends ' Motivo: <comment>'."""
    channel = hitl_manager.channels["fake"]
    interaction = _interaction(
        comment_mode="optional",
        notify_channel="fake",
        originator="user-1",
    )
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "alice", False, comment="budget exceeded"))
    await _drain()

    assert channel.notifications == [("user-1", "Tu solicitud fue rechazada. Motivo: budget exceeded")]


@pytest.mark.asyncio
async def test_notice_opt_out(hitl_manager) -> None:
    """notify_comment=False keeps the reason out of the notice."""
    channel = hitl_manager.channels["fake"]
    interaction = _interaction(
        comment_mode="optional",
        notify_channel="fake",
        originator="user-1",
        notify_comment=False,
    )
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "alice", False, comment="budget exceeded"))
    await _drain()

    assert channel.notifications == [("user-1", "Tu solicitud fue rechazada.")]


@pytest.mark.asyncio
async def test_notice_placeholder(hitl_manager) -> None:
    """A tier override with {comment} gets it substituted (explicit opt-in)."""
    policy = _policy_with_message("rejected_message", "Rechazada: {comment}")
    hitl_manager.register_policy(policy)
    channel = hitl_manager.channels["fake"]
    interaction = _interaction(
        comment_mode="optional",
        notify_channel="fake",
        originator="user-1",
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=1,
    )
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "alice", False, comment="no budget"))
    await _drain()

    assert channel.notifications == [("user-1", "Rechazada: no budget")]


@pytest.mark.asyncio
async def test_notice_placeholder_without_comment(hitl_manager) -> None:
    """The placeholder collapses to an empty string when no comment was given."""
    policy = _policy_with_message("approved_message", "Aprobada. Motivo: {comment}")
    hitl_manager.register_policy(policy)
    channel = hitl_manager.channels["fake"]
    interaction = _interaction(
        comment_mode="optional",
        notify_channel="fake",
        originator="user-1",
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=1,
    )
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(_reply(interaction, "alice", True))
    await _drain()

    assert channel.notifications == [("user-1", "Aprobada. Motivo: ")]


# ── AC19: prompt sync passes the decider's comment ────────────────────────────


@pytest.mark.asyncio
async def test_prompt_sync_passes_comment(hitl_manager, monkeypatch) -> None:
    """FIRST_RESPONSE forwards comment= to update_interaction; MAJORITY does not."""
    calls: list = []

    async def _update(interaction_id, recipient, **kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(hitl_manager.channels["fake"], "update_interaction", _update, raising=False)

    first = _interaction(comment_mode="optional")
    await _send(hitl_manager, first)
    await hitl_manager.receive_response(_reply(first, "alice", True, comment="looks good"))
    await _drain()

    assert calls and all(call["comment"] == "looks good" for call in calls)

    calls.clear()
    majority = _interaction(
        comment_mode="optional",
        target_humans=["a", "b", "c"],
        consensus_mode=ConsensusMode.MAJORITY,
    )
    await _send(hitl_manager, majority)
    await hitl_manager.receive_response(_reply(majority, "a", True, comment="vote a"))
    await hitl_manager.receive_response(_reply(majority, "b", True, comment="vote b"))
    await _drain()

    assert calls and all("comment" not in call for call in calls)

    result = await hitl_manager.get_result(majority.interaction_id)
    assert result.action_metadata["_prompt"]["comment"] is None
    first_result = await hitl_manager.get_result(first.interaction_id)
    assert first_result.action_metadata["_prompt"]["comment"] == "looks good"


# ── AC11: attach_comment ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_attach_comment_success(hitl_manager) -> None:
    """A late comment is journaled once, emits a commented tier event, decision untouched."""
    recorded: list = []

    async def on_event(name, payload) -> None:
        recorded.append((name, payload))

    manager = HumanInteractionManager(
        channels=hitl_manager.channels,
        event_journal=hitl_manager._event_journal,
        on_event=on_event,
    )
    manager._redis = hitl_manager._redis
    interaction = _interaction(comment_mode="optional")
    await _send(manager, interaction)
    response = _reply(interaction, "alice", False, response_id="resp-1")
    await manager.receive_response(response)
    result_before = await manager.get_result(interaction.interaction_id)

    attached = await manager.attach_comment(interaction.interaction_id, "alice", "resp-1", "  late reason  ")

    assert attached is True
    commented = await _events(manager, "hitl.response.commented")
    assert len(commented) == 1
    event = commented[0]
    assert event.details["comment"] == "late reason"
    assert event.value is False
    assert event.actor_id == "alice"
    receipt = (await _events(manager, "hitl.response.received"))[0]
    assert event.causation_id == receipt.event_id
    tier_events = [payload for name, payload in recorded if name == "hitl.tier.commented"]
    assert len(tier_events) == 1
    assert tier_events[0].kind == "commented"
    assert tier_events[0].comment == "late reason"
    assert tier_events[0].respondent == "alice"
    assert [vote.comment for vote in tier_events[0].comments] == ["late reason"]
    result_after = await manager.get_result(interaction.interaction_id)
    assert result_after.consolidated_value == result_before.consolidated_value
    assert result_after.status == result_before.status


@pytest.mark.asyncio
async def test_attach_comment_refusals(hitl_manager) -> None:
    """Unknown receipt, existing comment, repeated amendment and empty text write nothing."""
    interaction = _interaction(comment_mode="optional")
    await _send(hitl_manager, interaction)
    await hitl_manager.receive_response(_reply(interaction, "alice", True, response_id="resp-1"))
    journal = await hitl_manager.get_event_journal()
    before = len(journal.events)

    # Unknown interaction.
    assert await hitl_manager.attach_comment("nope", "alice", "resp-1", "x") is False
    # Unknown receipt (wrong response_id).
    assert await hitl_manager.attach_comment(interaction.interaction_id, "alice", "resp-9", "x") is False
    # Empty / whitespace-only comment.
    assert await hitl_manager.attach_comment(interaction.interaction_id, "alice", "resp-1", "   ") is False
    assert len(journal.events) == before

    # First amendment succeeds; a second one is refused.
    assert await hitl_manager.attach_comment(interaction.interaction_id, "alice", "resp-1", "first") is True
    count = len(journal.events)
    assert await hitl_manager.attach_comment(interaction.interaction_id, "alice", "resp-1", "second") is False
    assert len(journal.events) == count

    # A decision that already carries a comment cannot be amended.
    other = _interaction(comment_mode="optional")
    await _send(hitl_manager, other)
    await hitl_manager.receive_response(_reply(other, "alice", True, response_id="r-1", comment="given"))
    before = len(journal.events)
    assert await hitl_manager.attach_comment(other.interaction_id, "alice", "r-1", "new") is False
    assert len(journal.events) == before


# ── SINGLE_CHOICE option requirement ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_single_choice_option_requirement(hitl_manager) -> None:
    """A SINGLE_CHOICE option with comment='required' is marked missing under soft enforcement."""
    interaction = _interaction(
        interaction_type=InteractionType.SINGLE_CHOICE,
        options=[
            ChoiceOption(key="keep", label="Keep"),
            ChoiceOption(key="drop", label="Drop", comment="required"),
        ],
    )
    await _send(hitl_manager, interaction)

    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent="alice",
            response_type=InteractionType.SINGLE_CHOICE,
            value="drop",
        )
    )

    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert receipt.details["comment_missing"] is True


# ── G1: comment discarded when not requested ──────────────────────────────────


@pytest.mark.asyncio
async def test_comment_discarded_when_not_requested(hitl_manager) -> None:
    """comment_requirement == 'none' discards the comment; default flow is unchanged."""
    interaction = _interaction()
    await _send(hitl_manager, interaction)
    response = _reply(interaction, "alice", True, comment="unsolicited")

    state = await hitl_manager.receive_response(response)

    assert state == PromptState.APPROVED
    assert response.comment is None
    receipt = (await _events(hitl_manager, "hitl.response.received"))[0]
    assert "comment" not in receipt.details
    assert "comment_missing" not in receipt.details
    assert "comment_truncated" not in receipt.details
    approved = (await _events(hitl_manager, "hitl.response.approved"))[0]
    assert "comment" not in approved.details


# ── AC12: startup wires the comment handler ───────────────────────────────────


@pytest.mark.asyncio
async def test_startup_registers_comment_handler() -> None:
    """startup() wires attach_comment into every channel."""

    class _Channel:
        def __init__(self) -> None:
            self.comment_callback = None

        async def register_response_handler(self, callback) -> None:
            self.response_callback = callback

        async def register_cancel_handler(self, callback) -> None:
            self.cancel_callback = callback

        async def register_comment_handler(self, callback) -> None:
            self.comment_callback = callback

    channel = _Channel()
    manager = HumanInteractionManager(channels={"rec": channel})

    await manager.startup()

    assert channel.comment_callback == manager.attach_comment
