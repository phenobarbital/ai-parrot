"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import json
from datetime import timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount

from parrot.handlers.web_hitl import HITLResponseHandler
from parrot.human import get_default_human_manager, set_default_human_manager
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.channels.cli import CLIHumanChannel
from parrot.human.channels.telegram import TelegramHumanChannel
from parrot.human.channels.teams import TeamsHumanChannel
from parrot.human.channels.web import WebHumanChannel
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import (
    ChoiceOption,
    EscalationPolicy,
    HumanInteraction,
    HumanResponse,
    InteractionType,
)
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer


def _collect_submit_data(value: Any) -> list[dict[str, Any]]:
    """Collect every Adaptive Card submit payload.

    Args:
        value: Card value to inspect recursively.

    Returns:
        The data mappings from all Action.Submit nodes.
    """
    submissions: list[dict[str, Any]] = []
    if isinstance(value, dict):
        if value.get("type") == "Action.Submit":
            submissions.append(value["data"])
        for child in value.values():
            submissions.extend(_collect_submit_data(child))
    elif isinstance(value, list):
        for child in value:
            submissions.extend(_collect_submit_data(child))
    return submissions


def _interaction(interaction_type: InteractionType, *, delivery_id: str) -> HumanInteraction:
    """Build a policy-bound interaction for card rendering.

    Args:
        interaction_type: Interaction type to render.
        delivery_id: Per-recipient delivery attempt identifier.

    Returns:
        A valid interaction for the requested type.
    """
    options = [ChoiceOption(key="one", label="One"), ChoiceOption(key="two", label="Two")]
    kwargs: dict[str, Any] = {
        "interaction_id": f"interaction-{interaction_type.value}",
        "delivery_id": delivery_id,
        "question": "Approve the request?",
        "interaction_type": interaction_type,
        "policy": EscalationPolicy(policy_id="policy-audit", name="Audit policy"),
    }
    if interaction_type in {InteractionType.SINGLE_CHOICE, InteractionType.MULTI_CHOICE, InteractionType.POLL}:
        kwargs["options"] = options
    if interaction_type == InteractionType.FORM:
        kwargs["form_schema"] = {"properties": {"reason": {"type": "string"}}}
    return HumanInteraction(**kwargs)


def _turn_context(*, value: dict[str, Any], activity_id: str = "activity-001") -> MagicMock:
    """Build an authenticated Teams turn context.

    Args:
        value: Adaptive Card submit payload.
        activity_id: Stable Bot Framework activity identifier.

    Returns:
        A turn-context test double containing a real Activity model.
    """
    activity = Activity(
        id=activity_id,
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id="channel-account", aad_object_id="aad-authoritative"),
        conversation=ConversationAccount(id="conversation-001", is_group=False),
        value=value,
    )
    turn_context = MagicMock()
    turn_context.activity = activity
    turn_context.send_activity = AsyncMock()
    return turn_context


def _channel(*, tombstone: bytes | None = None) -> TeamsHumanChannel:
    """Build a narrowly scoped Teams channel test double.

    Args:
        tombstone: Value returned by the interaction tombstone lookup.

    Returns:
        A channel with isolated in-memory collaborators.
    """
    channel = TeamsHumanChannel.__new__(TeamsHumanChannel)
    channel.logger = MagicMock()
    channel._messenger = MagicMock()
    channel._messenger.capture_reference = AsyncMock()
    channel._redis = MagicMock()
    channel._redis.get = AsyncMock(return_value=tombstone)
    channel._renderer = TeamsCardRenderer()
    channel._sent_store = MagicMock()
    channel._sent_store.get = AsyncMock(return_value=None)
    channel._response_callback = None
    return channel


class TestTeamsProvenance:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_card_submit_ids(self) -> None:
        """Verify all card submit ids."""
        renderer = TeamsCardRenderer(render_reject_button=True)

        for interaction_type in InteractionType:
            delivery_id = f"delivery-{interaction_type.value}"
            interaction = _interaction(interaction_type, delivery_id=delivery_id)
            submissions = _collect_submit_data(renderer.render(interaction))

            assert submissions
            assert any(submission.get("value") == ESCALATE_OPTION_KEY for submission in submissions)
            assert all(submission["interaction_id"] == interaction.interaction_id for submission in submissions)
            assert all(submission["delivery_id"] == delivery_id for submission in submissions)

    @pytest.mark.asyncio
    async def test_authenticated_activity_identity(self) -> None:
        """Verify authenticated activity identity."""
        channel = _channel()
        received: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            received.append(response)

        await channel.register_response_handler(record)
        turn_context = _turn_context(
            activity_id="activity-authenticated",
            value={
                "hitl": True,
                "interaction_id": "interaction-form",
                "delivery_id": "delivery-form",
                "field": "form",
                "request_reason": "release",
                "respondent": "forged-card-actor",
            },
        )

        await channel.on_turn(turn_context)

        assert len(received) == 1
        response = received[0]
        assert response.respondent == "aad-authoritative"
        assert response.response_id == "activity-authenticated"
        assert response.delivery_id == "delivery-form"
        assert response.metadata == {"channel": "teams"}
        assert response.value["request_reason"] == "release"
        assert "hitl" not in response.value
        assert "interaction_id" not in response.value
        assert "delivery_id" not in response.value
        assert "field" not in response.value

    @pytest.mark.asyncio
    async def test_late_receipt_and_tombstone(self) -> None:
        """Verify late receipt and tombstone."""
        channel = _channel(tombstone=b"resolved")
        order: list[str] = []
        received: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            order.append("recorded")
            received.append(response)

        await channel.register_response_handler(record)
        turn_context = _turn_context(
            activity_id="activity-late",
            value={
                "hitl": True,
                "interaction_id": "interaction-late",
                "delivery_id": "delivery-late",
                "value": "approve",
            },
        )

        async def acknowledge(message: str) -> None:
            assert message == "Response not recorded."
            order.append("acknowledged")

        turn_context.send_activity = AsyncMock(side_effect=acknowledge)

        await channel.on_turn(turn_context)

        assert order == ["recorded", "acknowledged"]
        assert received[0].response_id == "activity-late"
        assert received[0].delivery_id == "delivery-late"

    @pytest.mark.asyncio
    async def test_audit_failure_does_not_ack(self) -> None:
        """Verify audit failure does not ack."""
        channel = _channel()
        attempts: list[HumanResponse] = []

        async def fail_once(response: HumanResponse) -> None:
            attempts.append(response)
            if len(attempts) == 1:
                raise HitlAuditUnavailable("journal unavailable")

        await channel.register_response_handler(fail_once)
        turn_context = _turn_context(
            activity_id="activity-retry",
            value={
                "hitl": True,
                "interaction_id": "interaction-retry",
                "delivery_id": "delivery-retry",
                "value": "reject",
            },
        )

        with pytest.raises(HitlAuditUnavailable, match="journal unavailable"):
            await channel.on_turn(turn_context)

        # Explicit retry feedback is sent, but no successful acknowledgement.
        turn_context.send_activity.assert_awaited_once_with("Response not recorded. Please try again.")

        await channel.on_turn(turn_context)

        turn_context.send_activity.assert_awaited_with("Response not recorded.")
        assert turn_context.send_activity.await_count == 2
        assert [response.response_id for response in attempts] == ["activity-retry", "activity-retry"]
        assert [response.delivery_id for response in attempts] == ["delivery-retry", "delivery-retry"]

    @pytest.mark.asyncio
    async def test_audit_failure_feedback_failure_does_not_mask(self) -> None:
        """A retry-feedback send failure never masks the journal failure."""
        channel = _channel()

        async def fail(response: HumanResponse) -> None:
            raise HitlAuditUnavailable("journal unavailable")

        await channel.register_response_handler(fail)
        turn_context = _turn_context(
            activity_id="activity-feedback-fail",
            value={
                "hitl": True,
                "interaction_id": "interaction-feedback-fail",
                "delivery_id": "delivery-feedback-fail",
                "value": "approve",
            },
        )
        turn_context.send_activity = AsyncMock(side_effect=RuntimeError("transport down"))

        with pytest.raises(HitlAuditUnavailable, match="journal unavailable"):
            await channel.on_turn(turn_context)

        turn_context.send_activity.assert_awaited_once_with("Response not recorded. Please try again.")

    @pytest.mark.asyncio
    async def test_reply_retry_text_is_configurable(self) -> None:
        """The retry text key participates in the existing override filter."""
        renderer = TeamsCardRenderer(texts={"reply_retry": "Custom retry.", "unknown_key": "ignored"})
        assert renderer.text("reply_retry") == "Custom retry."
        assert TeamsCardRenderer().text("reply_retry") == "Response not recorded. Please try again."


class _TelegramRedis:
    """Small Redis double retaining the channel's durable metadata values."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        """Return a stored value for the requested key."""
        return self.values.get(key)

    async def set(self, key: str, value: str, **_: Any) -> None:
        """Store a value without modelling expiry."""
        self.values[key] = value

    async def delete(self, key: str) -> None:
        """Delete a stored value."""
        self.values.pop(key, None)


def _telegram_channel(redis: _TelegramRedis) -> TelegramHumanChannel:
    """Build a Telegram channel without platform transport setup."""
    channel = TelegramHumanChannel.__new__(TelegramHumanChannel)
    channel.redis = redis
    channel.logger = MagicMock()
    channel.parse_mode = "Markdown"
    channel.token_ttl = 60
    channel._response_callback = None
    channel._cancel_callback = None
    channel._multi_selections = {}
    channel._awaiting_text = {}
    channel._awaiting_delivery = {}
    channel._delivery_ids = {}
    channel._pending_by_chat = {}
    channel._awaiting_comment = {}
    channel._comment_callback = None
    return channel


def _telegram_callback(*, token: str, user_id: int, callback_id: str) -> MagicMock:
    """Build an authenticated callback-query double."""
    callback = MagicMock()
    callback.data = f"hitl:{token}"
    callback.id = callback_id
    callback.from_user.id = user_id
    callback.message.chat.id = user_id
    callback.message.message_id = 500
    callback.message.text = "Approval request"
    callback.answer = AsyncMock()
    callback.message.edit_reply_markup = AsyncMock()
    callback.message.edit_text = AsyncMock()
    return callback


def _telegram_message(*, chat_id: int, user_id: int, message_id: int) -> MagicMock:
    """Build an authenticated Telegram message double."""
    message = MagicMock()
    message.chat.id = chat_id
    message.from_user.id = user_id
    message.message_id = message_id
    message.reply = AsyncMock()
    return message


class TestTelegramProvenance:
    """Verify Telegram provenance and retry-safe receipt handling."""

    @pytest.mark.asyncio
    async def test_callback_and_message_ids(self) -> None:
        """Forward authenticated callback and message identities unchanged."""
        redis = _TelegramRedis()
        redis.values["hitl:token:callback-token"] = (
            '{"interaction_id":"approval-1","human_id":"42","action":"yes",' '"delivery_id":"delivery-callback"}'
        )
        channel = _telegram_channel(redis)
        received: list[HumanResponse] = []

        interaction = HumanInteraction(
            interaction_id="snapshot-1",
            delivery_id="delivery-snapshot",
            question="Approve the request?",
            interaction_type=InteractionType.APPROVAL,
        )
        await channel._store_interaction_meta(interaction, "42")
        snapshot_token = await channel._create_token("snapshot-1", "42", "yes")
        await channel._store_message_id("snapshot-1", 42, 501, "delivery-snapshot")

        assert json.loads(redis.values[f"hitl:token:{snapshot_token}"])["delivery_id"] == "delivery-snapshot"
        assert json.loads(redis.values["hitl:msgmeta:snapshot-1:42"]) == {
            "message_id": 501,
            "delivery_id": "delivery-snapshot",
        }

        async def record(response: HumanResponse) -> None:
            received.append(response)

        channel._response_callback = record
        callback = _telegram_callback(token="callback-token", user_id=42, callback_id="callback-001")
        await channel._handle_callback(callback)

        channel._awaiting_text[42] = "text-1"
        channel._awaiting_delivery[42] = "delivery-message"
        message = _telegram_message(chat_id=42, user_id=42, message_id=701)
        await channel._finalize_text_response(message, "received text")

        assert [(response.respondent, response.response_id, response.delivery_id) for response in received] == [
            ("42", "callback-001", "delivery-callback"),
            ("42", "701", "delivery-message"),
        ]
        callback.answer.assert_awaited_once_with("✅ Response recorded.")
        message.reply.assert_awaited_once_with("✅ Got it, response recorded.")

    @pytest.mark.asyncio
    async def test_form_poll_and_multi_choice_ids(self) -> None:
        """Forward delivery and source identities for every native answer form."""
        redis = _TelegramRedis()
        redis.values["hitl:meta:form-1"] = '{"type":"form"}'
        redis.values["hitl:token:multi-token"] = (
            '{"interaction_id":"multi-1","human_id":"42","action":"multi_master",' '"delivery_id":"delivery-multi"}'
        )
        redis.values["hitl:poll:poll-1"] = (
            '{"interaction_id":"poll-1","human_id":"42","delivery_id":"delivery-poll",'
            '"message_id":900,"options":{"0":"approve"}}'
        )
        channel = _telegram_channel(redis)
        responses: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            responses.append(response)

        channel._response_callback = record
        channel._awaiting_text[42] = "form-1"
        channel._awaiting_delivery[42] = "delivery-form"
        await channel._finalize_text_response(
            _telegram_message(chat_id=42, user_id=42, message_id=702), "reason: release"
        )

        channel._multi_selections["multi-token"] = {"one", "two"}
        multi_callback = _telegram_callback(token="multi-token", user_id=42, callback_id="callback-multi")
        await channel._handle_multi_done(multi_callback, "multi-token")

        poll_answer = MagicMock()
        poll_answer.poll_id = "poll-1"
        poll_answer.user.id = 42
        poll_answer.option_ids = [0]
        await channel._handle_poll_answer(poll_answer)

        assert [(response.response_type, response.response_id, response.delivery_id) for response in responses] == [
            (InteractionType.FORM, "702", "delivery-form"),
            (InteractionType.MULTI_CHOICE, "callback-multi", "delivery-multi"),
            (InteractionType.POLL, "poll-1:42:0", "delivery-poll"),
        ]
        assert responses[0].value == {"reason": "release"}
        assert sorted(responses[1].value) == ["one", "two"]
        assert responses[2].value == "approve"

    @pytest.mark.asyncio
    async def test_retry_does_not_consume_token(self) -> None:
        """Keep a callback token and acknowledgement retryable on journal failure."""
        redis = _TelegramRedis()
        redis.values["hitl:token:retry-token"] = (
            '{"interaction_id":"retry-1","human_id":"42","action":"no",' '"delivery_id":"delivery-retry"}'
        )
        channel = _telegram_channel(redis)
        channel.bot = MagicMock()
        channel.bot.send_message = AsyncMock()
        callback = _telegram_callback(token="retry-token", user_id=42, callback_id="callback-retry")
        attempts: list[HumanResponse] = []

        async def fail_once(response: HumanResponse) -> None:
            attempts.append(response)
            if len(attempts) == 1:
                raise HitlAuditUnavailable("journal unavailable")

        channel._response_callback = fail_once
        with pytest.raises(HitlAuditUnavailable, match="journal unavailable"):
            await channel._handle_callback(callback)

        assert '"consumed"' not in redis.values["hitl:token:retry-token"]
        # Explicit failure feedback went out, but no successful acknowledgement.
        channel.bot.send_message.assert_awaited_once_with(
            chat_id=42,
            text="⚠️ Response not recorded. Please try again.",
            parse_mode="Markdown",
        )
        callback.answer.assert_not_awaited()

        await channel._handle_callback(callback)

        assert '"consumed": true' in redis.values["hitl:token:retry-token"]
        assert [response.response_id for response in attempts] == ["callback-retry", "callback-retry"]
        assert [response.delivery_id for response in attempts] == ["delivery-retry", "delivery-retry"]
        callback.answer.assert_awaited_once_with("✅ Response recorded.")

    @pytest.mark.asyncio
    async def test_late_and_stale_delivery(self) -> None:
        """Retain authenticated late-token provenance while rejecting another actor."""
        redis = _TelegramRedis()
        redis.values["hitl:token:late-token"] = (
            '{"interaction_id":"late-1","human_id":"42","action":"yes",' '"delivery_id":"delivery-original"}'
        )
        channel = _telegram_channel(redis)
        received: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            received.append(response)

        channel._response_callback = record
        accepted = _telegram_callback(token="late-token", user_id=42, callback_id="callback-late")
        await channel._handle_callback(accepted)
        await channel._handle_callback(accepted)

        forged = _telegram_callback(token="late-token", user_id=99, callback_id="callback-forged")
        await channel._handle_callback(forged)

        assert [(response.response_id, response.delivery_id) for response in received] == [
            ("callback-late", "delivery-original"),
            ("callback-late", "delivery-original"),
        ]
        accepted.answer.assert_has_awaits(
            [
                call("✅ Response recorded."),
                call("Response already recorded."),
            ]
        )
        forged.answer.assert_awaited_once_with("⛔ Not authorized or link expired", show_alert=True)

    @pytest.mark.asyncio
    async def test_voice_reply_audit_failure_asks_for_retry_and_propagates(self) -> None:
        """A voice answer is not reported as a transcription error when the journal is down."""
        channel = _telegram_channel(_TelegramRedis())
        channel.bot = MagicMock()
        channel.bot.send_message = AsyncMock()
        channel.bot.get_file = AsyncMock(return_value=MagicMock(file_path="voice.ogg"))
        channel.bot.download_file = AsyncMock()
        channel.voice_config = MagicMock(
            enabled=True, max_audio_duration_seconds=60, show_transcription=False, language=None
        )
        transcriber = MagicMock()
        transcriber.transcribe_file = AsyncMock(return_value=MagicMock(text="yes"))
        channel._get_transcriber = MagicMock(return_value=transcriber)

        async def fail(response: HumanResponse) -> None:
            raise HitlAuditUnavailable("journal unavailable")

        await channel.register_response_handler(fail)
        channel._awaiting_text[42] = "voice-1"
        message = MagicMock()
        message.chat.id = 42
        message.from_user.id = 42
        message.message_id = 7
        message.voice.duration = 1
        message.reply = AsyncMock()

        with pytest.raises(HitlAuditUnavailable, match="journal unavailable"):
            await channel._handle_voice_reply(message)

        message.reply.assert_not_awaited()
        channel.bot.send_message.assert_awaited_once()
        assert channel._awaiting_text[42] == "voice-1"

    @pytest.mark.asyncio
    async def test_cancel_button_audit_failure_keeps_state_for_retry(self) -> None:
        """An unrecorded button cancel is not reported as cancelled."""
        channel = _telegram_channel(_TelegramRedis())
        channel._cancel_callback = AsyncMock(side_effect=HitlAuditUnavailable("down"))
        channel._invalidate_token = AsyncMock()
        channel._awaiting_text[42] = "cancel-2"
        channel._track_pending(42, "cancel-2")
        query = MagicMock()
        query.message.chat.id = 42
        query.message.edit_text = AsyncMock()
        query.answer = AsyncMock()

        with pytest.raises(HitlAuditUnavailable):
            await channel._cancel_by_interaction(query, "cancel-2", token="tok")

        query.answer.assert_awaited_once_with("⚠️ Cancellation not recorded. Please try again.", show_alert=True)
        query.message.edit_text.assert_not_awaited()
        channel._invalidate_token.assert_not_awaited()
        assert channel._awaiting_text[42] == "cancel-2"
        assert channel._pending_by_chat[42] == {"cancel-2"}

    @pytest.mark.asyncio
    async def test_cancel_command_audit_failure_keeps_state_for_retry(self) -> None:
        """An unrecorded /cancel keeps the prompt pending."""
        channel = _telegram_channel(_TelegramRedis())
        channel._cancel_callback = AsyncMock(side_effect=HitlAuditUnavailable("down"))
        channel.cancel_interaction = AsyncMock()
        channel._awaiting_text[42] = "cancel-3"
        channel._track_pending(42, "cancel-3")
        message = MagicMock()
        message.chat.id = 42
        message.reply = AsyncMock()

        with pytest.raises(HitlAuditUnavailable):
            await channel._handle_cancel_command(message)

        message.reply.assert_awaited_once_with("⚠️ Cancellation not recorded. Please try again.")
        channel.cancel_interaction.assert_not_awaited()
        assert channel._awaiting_text[42] == "cancel-3"
        assert channel._pending_by_chat[42] == {"cancel-3"}

    @pytest.mark.asyncio
    async def test_terminal_update_prunes_only_matching_delivery(self) -> None:
        """Terminal cleanup removes the matching entry; stale and nonterminal passes keep it."""
        from parrot.human.models import PromptState

        redis = _TelegramRedis()
        channel = _telegram_channel(redis)
        channel._delivery_ids[("term-1", "42")] = "delivery-old"

        # A stale terminal pass for a superseded delivery never prunes the newer mapping.
        channel._delivery_ids[("term-1", "42")] = "delivery-new"
        updated = await channel.update_interaction(
            "term-1", "42", delivery_id="delivery-old", state=PromptState.APPROVED
        )
        assert updated is False
        assert channel._delivery_ids[("term-1", "42")] == "delivery-new"

        # Escalated/recorded states retain entries.
        updated = await channel.update_interaction(
            "term-1", "42", delivery_id="delivery-new", state=PromptState.ESCALATED
        )
        assert updated is False
        assert channel._delivery_ids[("term-1", "42")] == "delivery-new"

        # A matching terminal pass prunes the entry.
        updated = await channel.update_interaction(
            "term-1", "42", delivery_id="delivery-new", state=PromptState.APPROVED
        )
        assert updated is False
        assert ("term-1", "42") not in channel._delivery_ids

    @pytest.mark.asyncio
    async def test_cancel_and_close_prune_delivery_ids(self) -> None:
        """Cancellation and close remove in-memory delivery entries without touching Redis provenance."""
        redis = _TelegramRedis()
        channel = _telegram_channel(redis)
        channel.bot = MagicMock()
        channel.bot.edit_message_reply_markup = AsyncMock()
        channel.bot.edit_message_text = AsyncMock()
        channel._transcriber = None
        redis.values["hitl:msg:cancel-1:42"] = "900"
        channel._delivery_ids[("cancel-1", "42")] = "delivery-cancel"
        channel._delivery_ids[("other-1", "42")] = "delivery-other"

        cancelled = await channel.cancel_interaction("cancel-1", "42")

        assert cancelled is True
        assert ("cancel-1", "42") not in channel._delivery_ids
        assert channel._delivery_ids[("other-1", "42")] == "delivery-other"

        await channel.close()

        assert channel._delivery_ids == {}

    @pytest.mark.asyncio
    async def test_reprompt_during_receipt_keeps_new_prompt_state(self) -> None:
        """A prompt re-sent while its answer is processed stays answerable."""
        redis = _TelegramRedis()
        channel = _telegram_channel(redis)
        interaction = _interaction(InteractionType.FREE_TEXT, delivery_id="delivery-old")
        await channel._store_interaction_meta(interaction, "42")
        channel._awaiting_text[42] = interaction.interaction_id
        channel._awaiting_delivery[42] = "delivery-old"
        channel._track_pending(42, interaction.interaction_id)

        async def reprompt(response: HumanResponse) -> None:
            """Simulate escalation dispatching the next tier to the same chat."""
            newer = interaction.model_copy(update={"delivery_id": "delivery-new"})
            await channel._store_interaction_meta(newer, "42")
            channel._awaiting_delivery[42] = "delivery-new"

        channel._response_callback = reprompt
        message = _telegram_message(chat_id=42, user_id=42, message_id=7)
        message.text = "I need a human"

        await channel._handle_text_reply(message)

        assert channel._awaiting_text[42] == interaction.interaction_id
        assert channel._awaiting_delivery[42] == "delivery-new"
        assert interaction.interaction_id in channel._pending_by_chat[42]


class TestCliWebProvenance:
    """Verify CLI and Web provenance at their public boundaries."""

    @pytest.mark.asyncio
    async def test_cli_snapshot_and_utc(self) -> None:
        """CLI response retains its recipient snapshot and aware UTC time."""
        channel = CLIHumanChannel.__new__(CLIHumanChannel)
        channel.console = MagicMock()
        channel._pending = {}
        channel._render_interaction = MagicMock()
        channel._capture_response = AsyncMock(return_value="approved")
        responses: list[HumanResponse] = []

        async def record(response: HumanResponse) -> None:
            responses.append(response)

        channel._response_callback = record
        interaction = HumanInteraction(
            interaction_id="cli-snapshot",
            delivery_id="delivery-cli",
            question="Approve?",
            interaction_type=InteractionType.FREE_TEXT,
        )

        delivered = await channel.send_interaction(interaction, "human:cli")

        assert delivered is True
        assert len(responses) == 1
        response = responses[0]
        assert response.response_id is not None
        assert response.delivery_id == "delivery-cli"
        assert response.respondent == "human:cli"
        assert response.value == "approved"
        assert response.timestamp.tzinfo is not None
        assert response.timestamp.utcoffset() == timezone.utc.utcoffset(response.timestamp)

    @pytest.mark.asyncio
    async def test_web_payload_and_authenticated_escalation(self) -> None:
        """Web emits delivery identity and sends escalation through response ingress."""
        socket_manager = MagicMock()
        socket_manager.notify_channel = AsyncMock(return_value=True)
        channel = WebHumanChannel(socket_manager)
        interaction = HumanInteraction(
            interaction_id="web-escalation",
            delivery_id="delivery-web",
            question="Approve?",
            interaction_type=InteractionType.APPROVAL,
        )

        assert await channel.send_interaction(interaction, "human:web") is True
        payload = socket_manager.notify_channel.await_args.args[1]
        assert payload["delivery_id"] == "delivery-web"

        manager = AsyncMock()
        manager.has_pending = MagicMock(return_value=True)
        manager.get_result = AsyncMock(return_value=None)
        manager.is_valid_respondent = AsyncMock(return_value=True)
        manager.receive_response = AsyncMock()
        manager.advance_chain = AsyncMock()
        request = MagicMock()
        request.json = AsyncMock(
            return_value={
                "interaction_id": interaction.interaction_id,
                "value": ESCALATE_OPTION_KEY,
                "delivery_id": "delivery-web",
                "response_id": "response-web",
                "respondent": "forged",
            }
        )
        request.session = {"user_id": "human:web"}
        original = get_default_human_manager()
        try:
            set_default_human_manager(manager)
            http_response = await HITLResponseHandler(request).post()
        finally:
            set_default_human_manager(original)

        assert http_response.status == 200
        submitted = manager.receive_response.await_args.args[0]
        assert submitted.respondent == "human:web"
        assert submitted.response_type == InteractionType.FREE_TEXT
        assert submitted.value == ESCALATE_OPTION_KEY
        assert submitted.delivery_id == "delivery-web"
        assert submitted.response_id == "response-web"
        manager.advance_chain.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_web_503_and_ambiguous_delivery(self) -> None:
        """Audit failure is retryable and a legacy hint is never fabricated."""
        manager = AsyncMock()
        manager.has_pending = MagicMock(return_value=True)
        manager.get_result = AsyncMock(return_value=None)
        manager.is_valid_respondent = AsyncMock(return_value=True)
        manager.receive_response = AsyncMock(side_effect=HitlAuditUnavailable("journal unavailable"))
        request = MagicMock()
        request.json = AsyncMock(
            return_value={
                "interaction_id": "web-ambiguous",
                "value": "answer",
                "response_id": "response-ambiguous",
            }
        )
        request.session = {"user_id": "human:web"}
        original = get_default_human_manager()
        try:
            set_default_human_manager(manager)
            failed = await HITLResponseHandler(request).post()
        finally:
            set_default_human_manager(original)

        assert failed.status == 503
        submitted = manager.receive_response.await_args.args[0]
        assert submitted.delivery_id is None
        assert submitted.respondent == "human:web"
