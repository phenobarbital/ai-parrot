"""
Unit tests for TeamsHumanChannel (TASK-005 / FEAT-205).

Covers:
  - send_interaction returns False on resolution failure.
  - Inbound demux builds a correct HumanResponse (respondent from activity).
  - respondent always comes from activity.from_property, not payload.
  - cancel_interaction calls update_activity; idempotent on no-record.
  - ChannelRegistry registers "teams" at import.
  - _LAZY_EXPORTS entry resolves to TeamsHumanChannel.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.models import (
    ChoiceOption,
    ConsensusMode,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    PromptState,
)
from parrot.integrations.msteams.graph import GraphClient, ResolvedTeamsUser
from parrot.integrations.msteams.proactive import (
    ConversationReferenceStore,
    ProactiveDeliveryError,
    ProactiveMessenger,
    SentActivityStore,
)
from parrot.human.channels.teams import TeamsHumanChannel


# ── Config stub ───────────────────────────────────────────────────────────────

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


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_redis() -> MagicMock:
    store: dict = {}
    redis = MagicMock()
    redis.get = AsyncMock(side_effect=lambda key: store.get(key))
    redis.setex = AsyncMock(side_effect=lambda key, ttl, value: store.update({key: value}))
    redis.delete = AsyncMock(side_effect=lambda key: store.pop(key, None))
    redis._store = store
    return redis


def _make_graph_client(resolved: ResolvedTeamsUser | None = None) -> GraphClient:
    gc = MagicMock(spec=GraphClient)
    gc.get_user_by_email = AsyncMock(return_value=resolved)
    return gc


def _make_adapter() -> MagicMock:
    adapter = MagicMock()
    adapter.continue_conversation = AsyncMock()
    adapter.create_conversation = AsyncMock()
    adapter.process_activity = AsyncMock(return_value=None)
    return adapter


def _make_channel(
    resolved_user: ResolvedTeamsUser | None = None,
    redis: MagicMock | None = None,
) -> TeamsHumanChannel:
    if redis is None:
        redis = _make_redis()
    gc = _make_graph_client(resolved_user)
    adapter = _make_adapter()
    return TeamsHumanChannel(
        adapter=adapter,
        graph_client=gc,
        redis=redis,
        config=_Config(),
    )


def _make_resolved_user(email: str = "manager@contoso.com") -> ResolvedTeamsUser:
    return ResolvedTeamsUser(
        aad_object_id="aad-001",
        upn=email,
        email=email,
        service_url="https://smba.trafficmanager.net/",
    )


def _make_basic_interaction(
    itype: InteractionType = InteractionType.FREE_TEXT,
) -> HumanInteraction:
    kwargs: dict = {
        "interaction_id": "test-interaction-001",
        "question": "¿Confirmas?",
        "interaction_type": itype,
    }
    if itype in (InteractionType.SINGLE_CHOICE, InteractionType.MULTI_CHOICE, InteractionType.POLL):
        kwargs["options"] = [ChoiceOption(key="a", label="A"), ChoiceOption(key="b", label="B")]
    return HumanInteraction(**kwargs)


# ── send_interaction ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_send_interaction_false_on_resolve_fail() -> None:
    """Unresolved recipient → send_interaction returns False."""
    channel = _make_channel(resolved_user=None)
    interaction = _make_basic_interaction()
    result = await channel.send_interaction(interaction, "nobody@contoso.com")
    assert result is False


@pytest.mark.asyncio
async def test_send_interaction_false_on_delivery_fail() -> None:
    """ProactiveDeliveryError → send_interaction returns False (never raises)."""
    channel = _make_channel(resolved_user=_make_resolved_user())

    with patch.object(
        channel._messenger,
        "send",
        side_effect=ProactiveDeliveryError("BotNotInstalled"),
    ):
        result = await channel.send_interaction(
            _make_basic_interaction(), "manager@contoso.com"
        )
    assert result is False


@pytest.mark.asyncio
async def test_send_interaction_true_on_success() -> None:
    """Successful proactive send → True."""
    channel = _make_channel(resolved_user=_make_resolved_user())

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()
        resp = MagicMock()
        resp.id = "activity-123"
        turn_ctx.send_activity = AsyncMock(return_value=resp)
        await build_fn(turn_ctx)
        return "activity-123"

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.send_interaction(
            _make_basic_interaction(), "manager@contoso.com"
        )
    assert result is True


# ── on_turn / inbound demux ───────────────────────────────────────────────────


def _make_turn_context(
    aad_object_id: str = "sender-aad-001",
    value: dict | None = None,
    activity_type: str = ActivityTypes.message,
    reply_to_id: str | None = None,
    from_name: str | None = None,
) -> MagicMock:
    """Build a minimal TurnContext mock for on_turn tests."""
    activity = Activity(
        type=activity_type,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(
            id=aad_object_id,
            aad_object_id=aad_object_id,
            name=from_name,
        ),
        conversation=ConversationAccount(id="conv-001", is_group=False),
        value=value or {},
        reply_to_id=reply_to_id,
    )
    turn_ctx = MagicMock()
    turn_ctx.activity = activity
    turn_ctx.send_activity = AsyncMock()
    turn_ctx.update_activity = AsyncMock()
    return turn_ctx


async def _seed_sent_record(
    channel: TeamsHumanChannel,
    interaction_id: str,
    delivery_id: str | None,
    *,
    recipient: str = "manager@contoso.com",
    activity_id: str = "sent-activity-1",
    question: str = "¿Confirmas?",
) -> None:
    """Seed the sent-activity store with one delivery record."""
    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._sent_store.set(
        interaction_id,
        ref,
        activity_id,
        recipient,
        delivery_id=delivery_id,
        question=question,
    )


def _seed_canonical_result(
    channel: TeamsHumanChannel,
    interaction_id: str,
    *,
    state: PromptState,
    respondent: str | None,
    decided_at: datetime | None,
) -> None:
    """Seed Redis with a terminal result carrying the manager's ``_prompt`` snapshot."""
    prompt: dict[str, Any] = {
        "state": state.value,
        "respondent": respondent,
        "decided_at": decided_at.isoformat() if decided_at is not None else None,
    }
    result = InteractionResult(
        interaction_id=interaction_id,
        status=InteractionStatus.COMPLETED,
        action_metadata={"_prompt": prompt},
    )
    channel._redis._store[f"hitl:result:{interaction_id}"] = result.model_dump_json()


def _updated_card_texts(turn_ctx: MagicMock) -> list[str]:
    """Return the TextBlock texts of the card passed to ``update_activity``."""
    update = turn_ctx.update_activity.await_args.args[0]
    attachment = update.attachments[0]
    body = attachment.content["body"]
    return [element["text"] for element in body if element.get("type") == "TextBlock"]


@pytest.mark.asyncio
async def test_inbound_demux_builds_human_response() -> None:
    """activity.value.hitl=True → correct HumanResponse built and callback called."""
    channel = _make_channel()
    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "test-interaction-001",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(aad_object_id="sender-aad-001", value=value)

    with patch.object(
        channel._messenger, "capture_reference", new=AsyncMock()
    ):
        await channel.on_turn(turn_ctx)

    assert len(received) == 1
    resp = received[0]
    assert resp.interaction_id == "test-interaction-001"
    assert resp.respondent == "sender-aad-001"
    assert resp.value is True  # "approve" parsed to bool True


@pytest.mark.asyncio
async def test_respondent_from_activity_not_payload() -> None:
    """Respondent is always from activity.from_property.aad_object_id, not payload."""
    channel = _make_channel()
    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)

    await channel.register_response_handler(_callback)

    # Payload tries to inject a different respondent.
    value = {
        "hitl": True,
        "interaction_id": "test-002",
        "value": "reject",
        "forged_respondent": "attacker@evil.com",  # must be ignored
    }
    turn_ctx = _make_turn_context(aad_object_id="real-aad-id", value=value)

    with patch.object(
        channel._messenger, "capture_reference", new=AsyncMock()
    ):
        await channel.on_turn(turn_ctx)

    assert received[0].respondent == "real-aad-id"


@pytest.mark.asyncio
async def test_late_reply_after_expiry_acks_not_crashes() -> None:
    """Late reply after tombstone → sends in-thread ack, no callback invoked."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)

    # Pre-populate tombstone.
    tombstone_key = "hitl:result:expired-interaction"
    redis.get = AsyncMock(
        side_effect=lambda key: (
            b"1" if key == tombstone_key else None
        )
    )

    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "expired-interaction",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value)

    with patch.object(
        channel._messenger, "capture_reference", new=AsyncMock()
    ):
        await channel.on_turn(turn_ctx)

    # No response dispatched; in-thread ack sent.
    assert received == []
    turn_ctx.send_activity.assert_called_once()


@pytest.mark.asyncio
async def test_non_hitl_activity_ignored() -> None:
    """Activity without hitl=True is silently ignored."""
    channel = _make_channel()
    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)

    await channel.register_response_handler(_callback)

    value = {"some_other": "data"}
    turn_ctx = _make_turn_context(value=value)

    with patch.object(
        channel._messenger, "capture_reference", new=AsyncMock()
    ):
        await channel.on_turn(turn_ctx)

    assert received == []


# ── cancel_interaction ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancel_updates_activity_idempotent() -> None:
    """cancel_interaction returns False when no sent record exists (idempotent)."""
    channel = _make_channel()
    # No sent record in the store.
    result = await channel.cancel_interaction("nonexistent-id", "user@contoso.com")
    assert result is False


@pytest.mark.asyncio
async def test_cancel_updates_activity_when_record_exists() -> None:
    """cancel_interaction calls update_activity when sent record and convref exist."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)

    from botbuilder.schema import ConversationReference, ConversationAccount, ChannelAccount as CA
    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    # Populate both the sent-activity store and the convref store; cancel_interaction
    # now checks that a convref exists before attempting to update (Issue 6 fix).
    await channel._sent_store.set("cancel-test-id", ref, "activity-to-cancel", "user@contoso.com")
    await channel._convref_store.set("user@contoso.com", ref)

    update_called = []

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()
        turn_ctx.update_activity = AsyncMock()
        update_called.append(True)
        await build_fn(turn_ctx)
        return ""

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.cancel_interaction("cancel-test-id", "user@contoso.com")

    assert result is True
    assert update_called


# ── Registry ──────────────────────────────────────────────────────────────────

def test_registry_registers_teams() -> None:
    """ChannelRegistry should have a 'teams' entry after importing the channel."""
    from parrot.human.channels import ChannelRegistry
    # Import the teams module (should have registered already via module-level code)
    import parrot.human.channels.teams  # noqa: F401 — import for side effect

    # Check registry has 'teams'
    assert "teams" in ChannelRegistry._channels, (
        f"'teams' not in ChannelRegistry._channels; "
        f"registered: {list(ChannelRegistry._channels)!r}"
    )
    assert ChannelRegistry._channels["teams"] is TeamsHumanChannel


def test_lazy_export_resolves() -> None:
    """from parrot.human import TeamsHumanChannel resolves lazily."""
    import parrot.human as ph
    cls = ph.TeamsHumanChannel
    assert cls is TeamsHumanChannel


# ── CORS on the webhook route ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_start_enrols_webhook_in_app_cors() -> None:
    """start() adds the webhook to the app's CORS table, so a preflight OPTIONS is answered."""
    import aiohttp_cors
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    app = web.Application()
    aiohttp_cors.setup(
        app,
        defaults={"*": aiohttp_cors.ResourceOptions(allow_methods="*", allow_headers="*")},
    )
    channel = _make_channel()
    channel._app = app
    await channel.start()

    async with TestClient(TestServer(app)) as client:
        response = await client.options(
            _Config.route,
            headers={"Origin": "https://teams.microsoft.com", "Access-Control-Request-Method": "POST"},
        )
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == "https://teams.microsoft.com"


@pytest.mark.asyncio
async def test_start_without_app_cors_only_registers_post() -> None:
    """Without a CORS table on the app, start() still registers the POST route."""
    from aiohttp import web

    app = web.Application()
    channel = _make_channel()
    channel._app = app
    await channel.start()

    methods = {route.method for route in app.router.routes()}
    assert methods == {"POST"}


# ── FEAT-993: card replacement on verdict ─────────────────────────────────────


@pytest.mark.asyncio
async def test_on_turn_replaces_clicked_card() -> None:
    """callback returns APPROVED: `update_activity` is called with `reply_to_id`, no text is sent, the per-delivery record is deleted."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-replace", "del-1")

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-replace",
        "delivery_id": "del-1",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    update = turn_ctx.update_activity.await_args.args[0]
    assert update.id == "clicked-activity-1"
    turn_ctx.send_activity.assert_not_called()
    # Terminal state: the per-delivery record is deleted (the legacy latest-send
    # record is intentionally kept for other lifecycle calls).
    assert "hitl:teams:sent:itr-replace:del-1" not in redis._store


@pytest.mark.asyncio
async def test_on_turn_terminal_without_record_still_closes_card() -> None:
    """A terminal verdict replaces the clicked card even when no sent record exists."""
    channel = _make_channel(redis=_make_redis())

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-norecord", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    assert turn_ctx.update_activity.await_args.args[0].id == "clicked-activity-1"
    turn_ctx.send_activity.assert_not_called()


@pytest.mark.asyncio
async def test_non_terminal_state_never_replaces_a_closed_card() -> None:
    """Once a result exists, ESCALATED neither updates in the turn nor through the hook."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-closed", "del-1")
    redis._store["hitl:result:itr-closed"] = "{}"

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.ESCALATED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-closed", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_not_called()
    with patch.object(channel, "_replace_card", new=AsyncMock(return_value=True)) as replace:
        updated = await channel.update_interaction(
            "itr-closed", "manager@contoso.com", delivery_id="del-1", state=PromptState.ESCALATED
        )

    assert updated is False
    replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_on_turn_ignored_response_leaves_card() -> None:
    """callback returns None: no `update_activity`, the "not recorded" text is sent."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-ignored", "del-1")

    async def _callback(response: HumanResponse) -> None:
        return None

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-ignored",
        "delivery_id": "del-1",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_not_called()
    turn_ctx.send_activity.assert_awaited_once_with(channel._renderer.text("reply_not_recorded"))
    # Card record untouched.
    assert await channel._sent_store.get("itr-ignored", "del-1") is not None


@pytest.mark.asyncio
async def test_on_turn_update_failure_falls_back_to_text() -> None:
    """`update_activity` raises: the "recorded" text is sent, no exception escapes."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-fail", "del-1")

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-fail",
        "delivery_id": "del-1",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")
    turn_ctx.update_activity = AsyncMock(side_effect=RuntimeError("card gone"))

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.send_activity.assert_awaited_once_with(channel._renderer.text("reply_recorded"))
    # Failed replacement keeps the record so lifecycle calls can retry.
    assert await channel._sent_store.get("itr-fail", "del-1") is not None


@pytest.mark.asyncio
async def test_on_turn_recorded_keeps_record() -> None:
    """RECORDED updates the card and keeps the per-delivery record."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-recorded", "del-1")

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.RECORDED

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-recorded",
        "delivery_id": "del-1",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    turn_ctx.send_activity.assert_not_called()
    # Non-terminal state: the record is kept for the final outcome.
    assert await channel._sent_store.get("itr-recorded", "del-1") is not None


@pytest.mark.asyncio
async def test_on_turn_sets_respondent_name() -> None:
    """`from_property.name` reaches `HumanResponse.metadata`."""
    channel = _make_channel()
    received: list[HumanResponse] = []

    async def _callback(response: HumanResponse) -> None:
        received.append(response)
        return None

    await channel.register_response_handler(_callback)

    value = {
        "hitl": True,
        "interaction_id": "itr-name",
        "value": "approve",
    }
    turn_ctx = _make_turn_context(value=value, from_name="Alice Approver")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    assert len(received) == 1
    assert received[0].metadata["respondent_name"] == "Alice Approver"
    assert received[0].respondent == "sender-aad-001"


@pytest.mark.asyncio
async def test_update_interaction_updates_one_delivery() -> None:
    """the card of the given delivery is replaced; a recipient mismatch or missing convref returns False."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-update", "del-1")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("manager@contoso.com", ref)

    updated: list[str] = []

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()

        async def _update(activity):
            updated.append(activity.id)

        turn_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(turn_ctx)
        return ""

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.update_interaction(
            "itr-update",
            "manager@contoso.com",
            delivery_id="del-1",
            state=PromptState.APPROVED,
            respondent="Alice Approver",
        )

    assert result is True
    assert updated == ["sent-activity-1"]
    # Terminal state deletes the per-delivery record.
    assert "hitl:teams:sent:itr-update:del-1" not in redis._store

    # Recipient mismatch returns False without sending.
    await _seed_sent_record(channel, "itr-update-2", "del-2")
    result = await channel.update_interaction(
        "itr-update-2",
        "other@contoso.com",
        delivery_id="del-2",
        state=PromptState.APPROVED,
    )
    assert result is False

    # Missing convref returns False without sending.
    await _seed_sent_record(channel, "itr-update-3", "del-3", recipient="noconv@contoso.com")
    result = await channel.update_interaction(
        "itr-update-3",
        "noconv@contoso.com",
        delivery_id="del-3",
        state=PromptState.APPROVED,
    )
    assert result is False


@pytest.mark.asyncio
async def test_cancel_interaction_recipient_guard() -> None:
    """a record of another recipient is not updated."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-guard", None, recipient="owner@contoso.com")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("intruder@contoso.com", ref)

    send_called = False

    async def _fake_send(recipient, build_fn):
        nonlocal send_called
        send_called = True
        return ""

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.cancel_interaction("itr-guard", "intruder@contoso.com")

    assert result is False
    assert send_called is False
    # The record survives the refused cancel.
    assert await channel._sent_store.get("itr-guard") is not None


# ── FEAT-995 M2: canonical terminal context, shared lock, withdrawal text ─────


@pytest.mark.asyncio
async def test_clicked_terminal_card_uses_canonical_snapshot_over_clicker() -> None:
    """A FIRST_RESPONSE terminal click renders the persisted snapshot, not the clicker."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-canon", "del-1")
    _seed_canonical_result(
        channel,
        "itr-canon",
        state=PromptState.APPROVED,
        respondent="Canonical Decider",
        decided_at=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
    )

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-canon", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1", from_name="Clicker Name")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    texts = _updated_card_texts(turn_ctx)
    assert "Decided by Canonical Decider" in texts
    assert "Decided at 2026-12-08T13:30:00+00:00" in texts
    assert not any("Clicker Name" in text for text in texts)


@pytest.mark.asyncio
async def test_clicked_terminal_card_collective_snapshot_omits_attribution() -> None:
    """A collective (QUORUM) snapshot has no decider: the opposing last clicker is not named."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-quorum", "del-1")
    _seed_canonical_result(
        channel,
        "itr-quorum",
        state=PromptState.APPROVED,
        respondent=None,
        decided_at=datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc),
    )

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    # The last clicker voted against the winning value; the card must not name them.
    value = {"hitl": True, "interaction_id": "itr-quorum", "delivery_id": "del-1", "value": "reject"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1", from_name="Opposing Voter")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    texts = _updated_card_texts(turn_ctx)
    assert not any(text.startswith("Decided by") for text in texts)
    assert not any("Opposing Voter" in text for text in texts)
    assert "Decided at 2026-12-08T14:00:00+00:00" in texts


@pytest.mark.asyncio
async def test_clicked_terminal_card_legacy_result_omits_attribution() -> None:
    """An old result without the ``_prompt`` snapshot never invents a decider."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-legacy", "del-1")
    legacy = InteractionResult(
        interaction_id="itr-legacy",
        status=InteractionStatus.COMPLETED,
    )
    redis._store["hitl:result:itr-legacy"] = legacy.model_dump_json()

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-legacy", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1", from_name="Clicker Name")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    texts = _updated_card_texts(turn_ctx)
    assert not any(text.startswith("Decided by") for text in texts)
    # The supplied terminal timestamp is still trustworthy and preserved.
    assert any(text.startswith("Decided at ") for text in texts)


@pytest.mark.asyncio
async def test_clicked_terminal_card_unavailable_result_omits_attribution() -> None:
    """An unreadable result never invents a decider; the card still closes."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-unavail", "del-1")

    real_get = redis.get

    async def _flaky_get(key: str):
        if key == "hitl:result:itr-unavail":
            raise ConnectionError("redis down")
        return await real_get(key)

    redis.get = AsyncMock(side_effect=_flaky_get)

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-unavail", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1", from_name="Clicker Name")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    texts = _updated_card_texts(turn_ctx)
    assert not any(text.startswith("Decided by") for text in texts)
    assert any(text.startswith("Decided at ") for text in texts)


@pytest.mark.asyncio
async def test_clicked_terminal_card_malformed_result_omits_attribution() -> None:
    """A persisted result that is not valid JSON never invents a decider."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-malformed", "del-1")
    redis._store["hitl:result:itr-malformed"] = "{not-json"

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-malformed", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1", from_name="Clicker Name")

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    turn_ctx.update_activity.assert_awaited_once()
    texts = _updated_card_texts(turn_ctx)
    assert not any(text.startswith("Decided by") for text in texts)
    assert any(text.startswith("Decided at ") for text in texts)


@pytest.mark.asyncio
async def test_clicked_recorded_race_with_terminal_update_terminal_wins() -> None:
    """A clicked RECORDED write blocked on transport cannot overwrite a terminal card."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-race", "del-1")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("manager@contoso.com", ref)

    gate = asyncio.Event()
    clicked_inside = asyncio.Event()
    call_order: list[str] = []

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.RECORDED

    await channel.register_response_handler(_callback)

    value = {"hitl": True, "interaction_id": "itr-race", "delivery_id": "del-1", "value": "approve"}
    turn_ctx = _make_turn_context(value=value, reply_to_id="clicked-activity-1")

    async def _gated_update(activity):
        clicked_inside.set()
        await gate.wait()
        call_order.append("recorded")

    turn_ctx.update_activity = AsyncMock(side_effect=_gated_update)

    async def _proactive_send(recipient, build_fn):
        proactive_ctx = MagicMock()

        async def _update(activity):
            call_order.append("terminal")

        proactive_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(proactive_ctx)
        return ""

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_proactive_send),
    ):
        clicked = asyncio.create_task(channel.on_turn(turn_ctx))
        await clicked_inside.wait()
        # The clicked RECORDED write now holds the lock, blocked on transport.
        terminal = asyncio.create_task(
            channel.update_interaction(
                "itr-race",
                "manager@contoso.com",
                delivery_id="del-1",
                state=PromptState.APPROVED,
                respondent="Canonical Decider",
            )
        )
        await asyncio.sleep(0)
        # The terminal write has NOT happened while the clicked write holds the lock.
        assert call_order == []
        gate.set()
        await asyncio.gather(clicked, terminal)

    # Serialized through the shared lock: the clicked write finishes first,
    # then the terminal write replaces the card and wins the final display.
    assert call_order == ["recorded", "terminal"]
    # Terminal state deleted the per-delivery record.
    assert "hitl:teams:sent:itr-race:del-1" not in redis._store


@pytest.mark.asyncio
async def test_lifecycle_escalated_after_terminal_is_skipped() -> None:
    """A lifecycle ESCALATED pass blocked behind a terminal write is rechecked and skipped."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_sent_record(channel, "itr-esc-race", "del-1")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("manager@contoso.com", ref)

    gate = asyncio.Event()
    terminal_inside = asyncio.Event()
    call_order: list[str] = []

    async def _proactive_send(recipient, build_fn):
        proactive_ctx = MagicMock()

        async def _update(activity):
            terminal_inside.set()
            await gate.wait()
            call_order.append("write")

        proactive_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(proactive_ctx)
        return ""

    with patch.object(channel._messenger, "send", side_effect=_proactive_send):
        terminal = asyncio.create_task(
            channel.update_interaction(
                "itr-esc-race",
                "manager@contoso.com",
                delivery_id="del-1",
                state=PromptState.APPROVED,
                respondent="Canonical Decider",
            )
        )
        await terminal_inside.wait()
        # The terminal write holds the lock, blocked on transport.
        escalated = asyncio.create_task(
            channel.update_interaction(
                "itr-esc-race",
                "manager@contoso.com",
                delivery_id="del-1",
                state=PromptState.ESCALATED,
            )
        )
        await asyncio.sleep(0)
        # The terminal write has NOT completed while the gate is closed.
        assert call_order == []
        # The terminal result lands while the ESCALATED pass waits for the lock.
        _seed_canonical_result(
            channel,
            "itr-esc-race",
            state=PromptState.APPROVED,
            respondent="Canonical Decider",
            decided_at=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
        )
        gate.set()
        terminal_result, escalated_result = await asyncio.gather(terminal, escalated)

    assert terminal_result is True
    # Rechecked inside the lock: the stale ESCALATED pass never wrote.
    assert escalated_result is False
    assert call_order == ["write"]


@pytest.mark.asyncio
async def test_cancel_uses_configurable_withdrawal_reason() -> None:
    """cancel_interaction resolves the withdrawal reason through renderer texts."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    channel._renderer = type(channel._renderer)(
        render_reject_button=True,
        texts={"reason_withdrawn": "retirada", "disabled": "Closed: {reason}"},
    )
    await _seed_sent_record(channel, "itr-withdraw", None, recipient="user@contoso.com")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("user@contoso.com", ref)

    seen_texts: list[str] = []

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()

        async def _update(activity):
            body = activity.attachments[0].content["body"]
            seen_texts.extend(
                element["text"] for element in body if element.get("type") == "TextBlock"
            )

        turn_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(turn_ctx)
        return ""

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.cancel_interaction("itr-withdraw", "user@contoso.com")

    assert result is True
    assert "Closed: retirada" in seen_texts


@pytest.mark.asyncio
async def test_cancel_render_failure_returns_false_and_retains_record() -> None:
    """A malformed disabled template returns False before any delete or transport."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    channel._renderer = type(channel._renderer)(
        render_reject_button=True,
        texts={"disabled": "Closed: {unknown_placeholder}"},
    )
    await _seed_sent_record(channel, "itr-bad-template", None, recipient="user@contoso.com")

    from botbuilder.schema import (
        ChannelAccount as CA,
        ConversationAccount,
        ConversationReference,
    )

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=CA(id="user-aad"),
        bot=CA(id="bot-id"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
    )
    await channel._convref_store.set("user@contoso.com", ref)

    send_called = False

    async def _fake_send(recipient, build_fn):
        nonlocal send_called
        send_called = True
        return ""

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.cancel_interaction("itr-bad-template", "user@contoso.com")

    assert result is False
    assert send_called is False
    # The sent record survives so the cancellation stays retryable.
    assert await channel._sent_store.get("itr-bad-template") is not None
