"""
Unit tests for Teams HITL comment inputs and resolved reasons (TASK-6460 / FEAT-996).

Covers spec §4 M5 rows:
  - comment_mode="none" renders byte-identical approval cards (AC1).
  - per-mode comment inputs; required_on_reject renders Reject as Action.ShowCard (AC16).
  - SINGLE_CHOICE comment input labelled with the options that require it (AC17).
  - reject_comment → comment precedence; HitlCommentRequired → reply_comment_required (AC18).
  - clicked and synced resolved cards show "Reason: …" of the canonical decider (AC19).
  - every new string overridable via TeamsCardRenderer(texts=...) (AC29).
  - end-to-end: reject with reason → manager → decided event comment, journal
    details.comment, notice "Motivo:", resolved card "Reason:".
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount

from parrot.human.channels.teams import TeamsHumanChannel
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    COMMENT_MAX_LENGTH,
    ChoiceOption,
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionType,
    PromptState,
)
from parrot.integrations.msteams.graph import GraphClient, ResolvedTeamsUser
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer


# ── Renderer helpers ──────────────────────────────────────────────────────────

def _make_interaction(
    itype: InteractionType = InteractionType.APPROVAL,
    *,
    comment_mode: str = "none",
    options: list | None = None,
) -> HumanInteraction:
    kwargs: dict = {
        "interaction_id": "itr-comment-001",
        "question": "¿Aprobar el gasto?",
        "interaction_type": itype,
        "comment_mode": comment_mode,
    }
    if options is not None:
        kwargs["options"] = options
    return HumanInteraction(**kwargs)


def _body(card: dict) -> list[dict]:
    return card["body"]


def _inputs(card: dict, input_id: str) -> list[dict]:
    return [e for e in _body(card) if e.get("type") == "Input.Text" and e.get("id") == input_id]


# ── AC1 / AC16: approval cards per comment_mode ───────────────────────────────

def test_render_approval_none_unchanged() -> None:
    """comment_mode='none' emits exactly the pre-FEAT-996 card JSON (AC1)."""
    card = TeamsCardRenderer().render(_make_interaction(comment_mode="none"))
    assert _body(card) == [
        {
            "type": "TextBlock",
            "text": "¿Aprobar el gasto?",
            "weight": "Bolder",
            "size": "Medium",
            "wrap": True,
        }
    ]
    assert card["actions"] == [
        {
            "type": "Action.Submit",
            "title": "Approve",
            "style": "positive",
            "data": {
                "hitl": True,
                "interaction_id": "itr-comment-001",
                "delivery_id": None,
                "value": "approve",
            },
        },
        {
            "type": "Action.Submit",
            "title": "Reject",
            "style": "destructive",
            "data": {
                "hitl": True,
                "interaction_id": "itr-comment-001",
                "delivery_id": None,
                "value": "reject",
            },
        },
    ]


def test_render_approval_optional_required() -> None:
    """optional/required add a multiline comment input; isRequired only for required (AC16)."""
    optional_card = TeamsCardRenderer().render(_make_interaction(comment_mode="optional"))
    comment = _inputs(optional_card, "comment")
    assert len(comment) == 1
    assert comment[0]["isMultiline"] is True
    assert comment[0]["maxLength"] == COMMENT_MAX_LENGTH
    assert comment[0]["label"] == "Comment"
    assert "isRequired" not in comment[0]
    # Buttons stay direct submits.
    assert [a["type"] for a in optional_card["actions"]] == ["Action.Submit", "Action.Submit"]

    required_card = TeamsCardRenderer().render(_make_interaction(comment_mode="required"))
    comment = _inputs(required_card, "comment")
    assert len(comment) == 1
    assert comment[0]["isRequired"] is True
    assert comment[0]["label"] == "Reason (required)"
    assert comment[0]["errorMessage"] == "Please write the reason."


def test_render_approval_required_on_reject_showcard() -> None:
    """required_on_reject: Reject is Action.ShowCard with required reject_comment + confirm (AC16)."""
    card = TeamsCardRenderer().render(_make_interaction(comment_mode="required_on_reject"))
    # The main card keeps an optional comment input.
    comment = _inputs(card, "comment")
    assert len(comment) == 1
    assert "isRequired" not in comment[0]

    approve, reject = card["actions"]
    assert approve["type"] == "Action.Submit"
    assert approve["data"]["value"] == "approve"
    assert reject["type"] == "Action.ShowCard"
    assert reject["style"] == "destructive"
    assert "data" not in reject

    inner = reject["card"]
    inner_comment = _inputs(inner, "reject_comment")
    assert len(inner_comment) == 1
    assert inner_comment[0]["isRequired"] is True
    assert inner_comment[0]["isMultiline"] is True
    assert inner_comment[0]["maxLength"] == COMMENT_MAX_LENGTH
    (confirm,) = inner["actions"]
    assert confirm["type"] == "Action.Submit"
    assert confirm["title"] == "Confirm reject"
    assert confirm["data"]["value"] == "reject"
    assert confirm["data"]["interaction_id"] == "itr-comment-001"


# ── AC17: SINGLE_CHOICE comment input ─────────────────────────────────────────

def test_render_single_choice_comment_input() -> None:
    """A comment input appears when any option asks for it, labelled with the required ones (AC17)."""
    options = [
        ChoiceOption(key="a", label="Opción A"),
        ChoiceOption(key="b", label="Opción B", comment="required"),
        ChoiceOption(key="c", label="Opción C", comment="optional"),
    ]
    card = TeamsCardRenderer().render(
        _make_interaction(InteractionType.SINGLE_CHOICE, options=options)
    )
    comment = _inputs(card, "comment")
    assert len(comment) == 1
    assert comment[0]["label"] == "Comment (required for: Opción B)"
    assert "isRequired" not in comment[0]

    optional_only = TeamsCardRenderer().render(
        _make_interaction(
            InteractionType.SINGLE_CHOICE,
            options=[ChoiceOption(key="a", label="A"), ChoiceOption(key="b", label="B", comment="optional")],
        )
    )
    comment = _inputs(optional_only, "comment")
    assert len(comment) == 1
    assert comment[0]["label"] == "Comment"

    none_card = TeamsCardRenderer().render(
        _make_interaction(
            InteractionType.SINGLE_CHOICE,
            options=[ChoiceOption(key="a", label="A"), ChoiceOption(key="b", label="B")],
        )
    )
    assert _inputs(none_card, "comment") == []


# ── AC19: resolved cards show the reason ──────────────────────────────────────

def test_render_resolved_comment() -> None:
    """Decision states show 'Reason: …' (cut at 500 + '…'); non-decision states omit it (AC19)."""
    renderer = TeamsCardRenderer()
    card = renderer.render_resolved(
        "itr-1",
        PromptState.REJECTED,
        respondent="Alice",
        decided_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        comment="No alcanza el presupuesto",
    )
    texts = [e["text"] for e in _body(card) if e.get("type") == "TextBlock"]
    assert "Reason: No alcanza el presupuesto" in texts
    reason = next(e for e in _body(card) if e.get("text", "").startswith("Reason:"))
    assert reason["wrap"] is True

    long_comment = "x" * 600
    card = renderer.render_resolved("itr-1", PromptState.APPROVED, comment=long_comment)
    texts = [e["text"] for e in _body(card) if e.get("type") == "TextBlock"]
    assert f"Reason: {'x' * 500}…" in texts

    # Non-decision states never show the reason.
    card = renderer.render_resolved("itr-1", PromptState.EXPIRED, comment="late")
    texts = [e["text"] for e in _body(card) if e.get("type") == "TextBlock"]
    assert not any(t.startswith("Reason:") for t in texts)

    # No comment → no reason line.
    card = renderer.render_resolved("itr-1", PromptState.APPROVED)
    texts = [e["text"] for e in _body(card) if e.get("type") == "TextBlock"]
    assert not any(t.startswith("Reason:") for t in texts)


# ── AC29: text overrides ──────────────────────────────────────────────────────

def test_texts_override_comment_keys() -> None:
    """Every new string is overridable via TeamsCardRenderer(texts=...) (AC29)."""
    renderer = TeamsCardRenderer(
        texts={
            "comment_label": "Comentario",
            "comment_placeholder": "Agrega un comentario",
            "comment_required_label": "Motivo (obligatorio)",
            "comment_required_error": "Escribe el motivo.",
            "comment_required_for": "Comentario (obligatorio para: {options})",
            "confirm_reject": "Confirmar rechazo",
            "resolved_comment": "Motivo: {comment}",
            "reply_comment_required": "Escribe el motivo en la tarjeta.",
        }
    )
    card = renderer.render(_make_interaction(comment_mode="required"))
    comment = _inputs(card, "comment")[0]
    assert comment["label"] == "Motivo (obligatorio)"
    assert comment["errorMessage"] == "Escribe el motivo."
    assert comment["placeholder"] == "Agrega un comentario"

    card = renderer.render(_make_interaction(comment_mode="required_on_reject"))
    _, reject = card["actions"]
    assert reject["card"]["actions"][0]["title"] == "Confirmar rechazo"

    card = renderer.render(
        _make_interaction(
            InteractionType.SINGLE_CHOICE,
            options=[ChoiceOption(key="b", label="Bee", comment="required")],
        )
    )
    assert _inputs(card, "comment")[0]["label"] == "Comentario (obligatorio para: Bee)"

    resolved = renderer.render_resolved("itr-1", PromptState.REJECTED, comment="sin presupuesto")
    texts = [e["text"] for e in _body(resolved) if e.get("type") == "TextBlock"]
    assert "Motivo: sin presupuesto" in texts

    assert renderer.text("reply_comment_required") == "Escribe el motivo en la tarjeta."


# ── Channel fakes (mirrors test_teams_channel.py) ─────────────────────────────

class _Config:
    app_id = "hitl-app-id"
    app_password = "hitl-secret"
    tenant_id = "test-tenant"
    graph_client_id = "graph-id"
    graph_client_secret = "graph-secret"
    graph_tenant_id = "test-tenant"
    redis_url = "redis://localhost/0"
    route = "/api/teams-hitl/messages"
    convref_ttl = 2_592_000


def _make_redis() -> MagicMock:
    store: dict = {}
    redis = MagicMock()
    redis.get = AsyncMock(side_effect=lambda key: store.get(key))
    redis.setex = AsyncMock(side_effect=lambda key, ttl, value: store.update({key: value}))
    redis.delete = AsyncMock(side_effect=lambda key: store.pop(key, None))
    redis._store = store
    return redis


def _make_channel(redis: MagicMock | None = None) -> TeamsHumanChannel:
    gc = MagicMock(spec=GraphClient)
    gc.get_user_by_email = AsyncMock(return_value=None)
    adapter = MagicMock()
    adapter.continue_conversation = AsyncMock()
    adapter.create_conversation = AsyncMock()
    return TeamsHumanChannel(
        adapter=adapter,
        graph_client=gc,
        redis=redis if redis is not None else _make_redis(),
        config=_Config(),
    )


def _make_turn_context(
    *,
    aad_object_id: str = "sender-aad-001",
    value: dict | None = None,
    reply_to_id: str | None = None,
    from_name: str | None = None,
) -> MagicMock:
    activity = Activity(
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id=aad_object_id, aad_object_id=aad_object_id, name=from_name),
        conversation=ConversationAccount(id="conv-001", is_group=False),
        value=value or {},
        reply_to_id=reply_to_id,
    )
    turn_ctx = MagicMock()
    turn_ctx.activity = activity
    turn_ctx.send_activity = AsyncMock()
    turn_ctx.update_activity = AsyncMock()
    return turn_ctx


# ── AC18: comment parsing and strict refusal ──────────────────────────────────

@pytest.mark.asyncio
async def test_on_turn_reads_comment_precedence() -> None:
    """reject_comment wins over comment; plain comment is used otherwise (AC18)."""
    channel = _make_channel()
    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-comment-001",
        "value": "reject",
        "comment": "main comment",
        "reject_comment": "reject reason",
    }
    await channel.on_turn(_make_turn_context(value=value))
    assert received[0].comment == "reject reason"

    received.clear()
    value = {
        "hitl": True,
        "interaction_id": "itr-comment-001",
        "value": "approve",
        "comment": "looks good",
    }
    await channel.on_turn(_make_turn_context(value=value))
    assert received[0].comment == "looks good"

    received.clear()
    value = {
        "hitl": True,
        "interaction_id": "itr-comment-001",
        "value": "reject",
        "reject_comment": "   ",
        "comment": "fallback",
    }
    await channel.on_turn(_make_turn_context(value=value))
    assert received[0].comment == "fallback"


@pytest.mark.asyncio
async def test_on_turn_strict_refusal_reply() -> None:
    """HitlCommentRequired → reply_comment_required, card untouched, no re-raise (AC18)."""
    channel = _make_channel()

    async def _callback(response: HumanResponse) -> None:
        raise HitlCommentRequired(response.interaction_id, response.value)

    await channel.register_response_handler(_callback)
    value = {"hitl": True, "interaction_id": "itr-comment-001", "value": "reject"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="activity-1")

    await channel.on_turn(turn_ctx)

    turn_ctx.send_activity.assert_awaited_once_with(
        "Please write the reason in the card before deciding."
    )
    turn_ctx.update_activity.assert_not_called()


# ── Integration: reject with reason end to end ────────────────────────────────

class _LocalHitlJournal:
    """Minimal in-memory journal double implementing the interface the manager uses."""

    def __init__(self, redis: Any) -> None:
        self.redis = redis
        self.stream = "test:hitl:events"
        self.events: list = []
        self.interactions: dict = {}
        self.results: dict = {}
        self.responses: dict = {}
        self._event_by_id: dict = {}
        self._sequences: dict = {}

    async def get(self, event_id: str):
        return self._event_by_id.get(event_id)

    async def deliveries(self, interaction_id: str) -> list[dict]:
        return [
            {
                "attempt": event.delivery_id,
                "channel": event.channel,
                "interaction_id": event.interaction_id,
                "recipient": event.recipient,
                "tier_level": event.tier_level,
            }
            for event in self.events
            if event.event_name == "hitl.dispatch.before" and event.interaction_id == interaction_id
        ]

    async def append(self, event):
        existing = self._event_by_id.get(event.event_id)
        if existing is not None:
            return existing
        aggregate = event.interaction_id or f"correlation:{event.correlation_id}"
        sequence = self._sequences.get(aggregate, 0) + 1
        self._sequences[aggregate] = sequence
        stored = event.model_copy(update={"sequence": sequence})
        self.events.append(stored)
        self._event_by_id[stored.event_id] = stored
        return stored

    async def commit_progress(self, *, before, after, responses, events, ttl: int) -> None:
        for event in events:
            await self.append(event)
        after.revision = (before.revision + 1) if before is not None else after.revision
        snapshot = after.model_copy(deep=True)
        self.interactions[after.interaction_id] = snapshot
        self.redis._store[f"hitl:interaction:{after.interaction_id}"] = snapshot.model_dump_json()
        if responses is not None:
            import json as _json

            self.responses[after.interaction_id] = [r.model_copy(deep=True) for r in responses]
            self.redis._store[f"hitl:responses:{after.interaction_id}"] = _json.dumps(
                [r.model_dump(mode="json") for r in responses]
            )

    async def commit_terminal(self, *, interaction, result, events) -> bool:
        if interaction.interaction_id in self.results:
            return False
        for event in events:
            await self.append(event)
        self.results[interaction.interaction_id] = result.model_copy(deep=True)
        self.redis._store[f"hitl:result:{interaction.interaction_id}"] = result.model_dump_json()
        return True


def _make_manager_redis() -> Any:
    redis = AsyncMock()
    redis._store = {}
    redis.get = AsyncMock(side_effect=lambda key: redis._store.get(key))
    redis.setex = AsyncMock(side_effect=lambda key, ttl, value: redis._store.update({key: value}))
    redis.publish = AsyncMock()
    redis.close = AsyncMock()
    return redis


@pytest.mark.asyncio
async def test_teams_reject_with_reason_end_to_end() -> None:
    """submit with reject_comment → manager → decided event comment, journal
    details.comment, notice 'Motivo:', resolved card 'Reason:' (FEAT-996)."""
    # One shared backing store: the channel reads the canonical snapshot the
    # manager's terminal claim writes (hitl:result:{id}).
    mgr_redis = _make_manager_redis()
    channel = _make_channel(redis=mgr_redis)
    mgr = HumanInteractionManager(
        channels={"teams": channel},
        event_journal=_LocalHitlJournal(mgr_redis),
    )
    mgr._redis = mgr_redis
    await channel.register_response_handler(mgr.receive_response)

    interaction = HumanInteraction(
        interaction_id="itr-e2e-comment",
        question="¿Aprobar el gasto?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice@contoso.com"],
        channel="teams",
        comment_mode="required_on_reject",
        notify_channel="teams",
        originator="requester@contoso.com",
    )
    interaction.correlation_id = interaction.interaction_id
    mgr._event_journal.interactions[interaction.interaction_id] = interaction.model_copy(deep=True)
    mgr_redis._store[f"hitl:interaction:{interaction.interaction_id}"] = interaction.model_dump_json()
    dispatch = mgr._dispatch_event(
        event_name="hitl.dispatch.before",
        interaction=interaction,
        channel="teams",
        recipient="alice@contoso.com",
        delivery_id="del-alice",
    )
    await mgr._event_journal.append(dispatch)

    # Channel-side sent record + conversation reference for the delivery.
    from botbuilder.schema import ConversationReference

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=ChannelAccount(id="aad-alice"),
        bot=ChannelAccount(id="bot-id"),
        conversation=ConversationAccount(id="conv-alice", is_group=False),
    )
    await channel._sent_store.set(
        interaction.interaction_id,
        ref,
        "activity-del-alice",
        "alice@contoso.com",
        delivery_id="del-alice",
        question=interaction.question,
    )
    await channel._convref_store.set("alice@contoso.com", ref)

    # Graph resolves the recipient email to the clicker's AAD id.
    def _resolve(email: str) -> ResolvedTeamsUser:
        return ResolvedTeamsUser(
            aad_object_id="aad-alice",
            upn=email,
            email=email,
            service_url="https://smba.trafficmanager.net/",
        )

    channel._graph_client.get_user_by_email = AsyncMock(side_effect=_resolve)

    # Capture the decided tier event and the originator notice.
    decided_events: list = []
    notices: list[str] = []

    async def _on_event(event_name: str, payload: Any) -> None:
        if event_name == "hitl.tier.decided":
            decided_events.append(payload)

    mgr._on_event = _on_event

    async def _notify(interaction_arg, message: str) -> None:
        notices.append(message)

    mgr._notify_originator = _notify

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()
        turn_ctx.update_activity = AsyncMock()
        await build_fn(turn_ctx)
        return ""

    value = {
        "hitl": True,
        "interaction_id": interaction.interaction_id,
        "delivery_id": "del-alice",
        "value": "reject",
        "reject_comment": "No hay presupuesto",
    }
    turn_ctx = _make_turn_context(
        aad_object_id="aad-alice",
        value=value,
        reply_to_id="activity-del-alice",
        from_name="Alice Approver",
    )

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(turn_ctx)
        await mgr._drain_detached_tasks(1.0)

    # The clicked card was replaced in the same turn with the rejected card
    # showing the canonical decider's reason.
    turn_ctx.update_activity.assert_awaited_once()
    clicked_card = turn_ctx.update_activity.await_args.args[0].attachments[0].content
    clicked_texts = [e["text"] for e in clicked_card["body"] if e.get("type") == "TextBlock"]
    assert "Rejected" in clicked_texts
    assert "Reason: No hay presupuesto" in clicked_texts
    assert any("Alice Approver" in t for t in clicked_texts)

    # The decided event carries the decider's comment.
    assert len(decided_events) == 1
    assert decided_events[0].kind == "rejected"
    assert decided_events[0].comment == "No hay presupuesto"

    # The journal receipt keeps the comment in details.
    receipts = [
        e for e in mgr._event_journal.events
        if e.event_name == "hitl.response.rejected"
    ]
    assert len(receipts) == 1
    assert receipts[0].details["comment"] == "No hay presupuesto"

    # The originator notice appends the reason.
    assert any("Motivo: No hay presupuesto" in notice for notice in notices)
