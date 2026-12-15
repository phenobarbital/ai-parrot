"""FEAT-996 M6 — Telegram reason flow.

Tests for TASK-6461: Telegram reason flow — prompt + Skip (soft amendment),
strict hold, plain-text notice fallback.
"""

from __future__ import annotations

import sys
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Mock aiogram before importing TelegramHumanChannel
mock_aiogram = MagicMock()
mock_aiogram_filters = MagicMock()
mock_aiogram_types = MagicMock()
mock_aiogram_types.ContentType = MagicMock()
mock_aiogram_types.ContentType.VOICE = "voice"
mock_aiogram_types.ContentType.AUDIO = "audio"
mock_aiogram_types.ForceReply = MagicMock(return_value=MagicMock())
mock_aiogram_types.InlineKeyboardMarkup = MagicMock(return_value=MagicMock())
mock_aiogram_types.InlineKeyboardButton = MagicMock(return_value=MagicMock())

sys.modules["aiogram"] = mock_aiogram
sys.modules["aiogram.filters"] = mock_aiogram_filters
sys.modules["aiogram.types"] = mock_aiogram_types

from parrot.human.channels.telegram import (
    TelegramHumanChannel,
    _PendingComment,
    _COMMENT_SKIP_DATA,
    _COMMENT_PROMPT_INACTIVE_TEXT,
    _RESPONSE_RETRY_TEXT,
)
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import (
    HumanInteraction,
    HumanResponse,
    InteractionType,
    ChoiceOption,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def channel():
    """TelegramHumanChannel with mocked aiogram imports."""
    with patch("parrot.human.channels.telegram.HAS_AIOGRAM", True):
        mock_bot = AsyncMock()
        mock_redis = AsyncMock()

        # Patch the Router so __init__ doesn't fail
        with patch(
            "parrot.human.channels.telegram.Router",
            return_value=MagicMock(
                callback_query=MagicMock(register=MagicMock()),
                message=MagicMock(register=MagicMock()),
                poll_answer=MagicMock(register=MagicMock()),
            ),
        ):
            ch = TelegramHumanChannel(bot=mock_bot, redis=mock_redis)
            ch.bot = mock_bot
            ch.redis = mock_redis
            return ch


@pytest.fixture
def mock_callback_query():
    """Create a mock CallbackQuery for testing."""
    cq = MagicMock()
    cq.id = "callback_query_123"
    cq.from_user.id = 12345
    cq.from_user.username = "testuser"
    cq.message = MagicMock()
    cq.message.chat.id = 12345
    cq.message.message_id = 100
    cq.message.text = "Test question"
    cq.data = "hitl:test_token"
    cq.answer = AsyncMock()
    return cq


@pytest.fixture
def mock_message():
    """Create a mock Message for testing."""
    msg = MagicMock()
    msg.chat.id = 12345
    msg.from_user.id = 12345
    msg.from_user.username = "testuser"
    msg.message_id = 101
    msg.text = "This is a comment"
    msg.reply = AsyncMock()
    return msg


# ── Tests: Class attributes ───────────────────────────────────────────────────


class TestCommentClassAttributes:
    def test_comment_prompt_required_default(self):
        assert TelegramHumanChannel.comment_prompt_required == "✍️ Please reply with the reason for your decision."

    def test_comment_prompt_optional_default(self):
        assert TelegramHumanChannel.comment_prompt_optional == "✍️ Reply with a comment, or tap Skip."

    def test_comment_skip_label_default(self):
        assert TelegramHumanChannel.comment_skip_label == "Skip"

    def test_comment_recorded_ack_default(self):
        assert TelegramHumanChannel.comment_recorded_ack == "✅ Comment recorded."


# ── Tests: State initialization ───────────────────────────────────────────────


class TestCommentStateInitialization:
    def test_awaiting_comment_dict_initialized(self, channel):
        assert hasattr(channel, "_awaiting_comment")
        assert channel._awaiting_comment == {}

    def test_comment_callback_initialized_none(self, channel):
        assert hasattr(channel, "_comment_callback")
        assert channel._comment_callback is None


# ── Tests: register_comment_handler ───────────────────────────────────────────


class TestRegisterCommentHandler:
    @pytest.mark.asyncio
    async def test_register_comment_handler_stores_callback(self, channel):
        callback = AsyncMock()
        await channel.register_comment_handler(callback)
        assert channel._comment_callback is callback


# ── Tests: _awaiting_text_filter includes comments ────────────────────────────


class TestAwaitingTextFilter:
    def test_filter_returns_true_for_awaiting_text(self, channel):
        mock_msg = MagicMock()
        mock_msg.chat.id = 12345
        channel._awaiting_text[12345] = "interaction_123"
        assert channel._awaiting_text_filter(mock_msg) is True

    def test_filter_returns_true_for_awaiting_comment(self, channel):
        mock_msg = MagicMock()
        mock_msg.chat.id = 12345
        channel._awaiting_comment[12345] = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
        )
        assert channel._awaiting_text_filter(mock_msg) is True

    def test_filter_returns_false_when_not_awaiting(self, channel):
        mock_msg = MagicMock()
        mock_msg.chat.id = 12345
        assert channel._awaiting_text_filter(mock_msg) is False


# ── Tests: _store_interaction_meta with comment fields ────────────────────────


class TestStoreInteractionMeta:
    @pytest.mark.asyncio
    async def test_meta_includes_comment_mode_and_enforcement(self, channel):
        interaction = HumanInteraction(
            question="Test?",
            interaction_type=InteractionType.APPROVAL,
            comment_mode="required",
            comment_enforcement="strict",
            target_humans=["12345"],
        )

        channel.redis.set = AsyncMock()
        await channel._store_interaction_meta(interaction, "12345")

        # Check that redis.set was called with the correct meta
        call_args = channel.redis.set.call_args
        key = call_args[0][0]
        value_json = call_args[0][1]

        import json

        meta = json.loads(value_json)
        assert meta["comment_mode"] == "required"
        assert meta["comment_enforcement"] == "strict"


# ── Tests: _comment_requirement_for ───────────────────────────────────────────


class TestCommentRequirementFor:
    @pytest.mark.asyncio
    async def test_returns_none_when_no_meta(self, channel):
        channel.redis.get = AsyncMock(return_value=None)
        result = await channel._comment_requirement_for("interaction_123", True)
        assert result == "none"

    @pytest.mark.asyncio
    async def test_returns_required_for_strict_approval_reject(self, channel):
        import json

        meta = {
            "type": "approval",
            "comment_mode": "required",
            "comment_enforcement": "strict",
            "options": [],
        }
        channel.redis.get = AsyncMock(return_value=json.dumps(meta).encode())
        result = await channel._comment_requirement_for("interaction_123", False)
        assert result == "required"

    @pytest.mark.asyncio
    async def test_returns_optional_for_optional_mode(self, channel):
        import json

        meta = {
            "type": "approval",
            "comment_mode": "optional",
            "comment_enforcement": "soft",
            "options": [],
        }
        channel.redis.get = AsyncMock(return_value=json.dumps(meta).encode())
        result = await channel._comment_requirement_for("interaction_123", True)
        assert result == "optional"


# ── Tests: _is_strict ─────────────────────────────────────────────────────────


class TestIsStrict:
    @pytest.mark.asyncio
    async def test_returns_false_when_no_meta(self, channel):
        channel.redis.get = AsyncMock(return_value=None)
        result = await channel._is_strict("interaction_123")
        assert result is False

    @pytest.mark.asyncio
    async def test_returns_true_for_strict_enforcement(self, channel):
        import json

        meta = {"comment_enforcement": "strict"}
        channel.redis.get = AsyncMock(return_value=json.dumps(meta).encode())
        result = await channel._is_strict("interaction_123")
        assert result is True

    @pytest.mark.asyncio
    async def test_returns_false_for_soft_enforcement(self, channel):
        import json

        meta = {"comment_enforcement": "soft"}
        channel.redis.get = AsyncMock(return_value=json.dumps(meta).encode())
        result = await channel._is_strict("interaction_123")
        assert result is False


# ── Tests: send_notification with parse_mode fallback ─────────────────────────


class TestSendNotificationFallback:
    @pytest.mark.asyncio
    async def test_successful_send_returns_true(self, channel):
        channel.bot.send_message = AsyncMock()
        result = await channel.send_notification("12345", "Test message")
        assert result is True

    @pytest.mark.asyncio
    async def test_fallback_to_plain_text_on_failure(self, channel):
        # First call fails, second call succeeds
        channel.bot.send_message = AsyncMock(side_effect=[Exception("Markdown error"), None])
        channel.parse_mode = "Markdown"
        result = await channel.send_notification("12345", "Test message")
        assert result is True
        # Should be called twice - once with Markdown, once without
        assert channel.bot.send_message.call_count == 2
        # Second call should have parse_mode=None
        second_call = channel.bot.send_message.call_args_list[1]
        assert second_call.kwargs.get("parse_mode") is None

    @pytest.mark.asyncio
    async def test_returns_false_when_both_attempts_fail(self, channel):
        channel.bot.send_message = AsyncMock(side_effect=Exception("Both failed"))
        channel.parse_mode = "Markdown"
        result = await channel.send_notification("12345", "Test message")
        assert result is False


# ── Tests: Skip callback handling ─────────────────────────────────────────────


class TestSkipCallback:
    @pytest.mark.asyncio
    async def test_skip_clears_awaiting_comment(self, channel, mock_callback_query):
        # Setup pending comment (soft mode - held is None)
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending
        mock_callback_query.data = f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}"

        await channel._handle_callback(mock_callback_query)

        # Should clear the awaiting comment state
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_skip_does_not_clear_if_wrong_user(self, channel, mock_callback_query):
        # Setup pending comment for different user
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="99999",  # Different user
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending
        mock_callback_query.data = _COMMENT_SKIP_DATA

        await channel._handle_callback(mock_callback_query)

        # Should NOT clear because respondent doesn't match
        assert 12345 in channel._awaiting_comment


# ── Tests: _finalize_comment (soft mode) ──────────────────────────────────────


class TestFinalizeCommentSoft:
    @pytest.mark.asyncio
    async def test_empty_text_re_sends_prompt(self, channel, mock_message):
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,  # Soft mode
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "")

        # Should re-send the prompt
        channel.bot.send_message.assert_called_once()
        # Should NOT remove from awaiting (still waiting)
        assert 12345 in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_comment_attached_via_callback(self, channel, mock_message):
        callback = AsyncMock(return_value=True)
        channel._comment_callback = callback

        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,  # Soft mode
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My reason")

        # Should call the comment callback
        callback.assert_called_once_with("interaction_123", "12345", "response_123", "My reason")
        # Should remove from awaiting
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_no_callback_shows_warning(self, channel, mock_message):
        channel._comment_callback = None

        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My reason")

        # Should reply with warning
        mock_message.reply.assert_called_once()
        assert "not available" in mock_message.reply.call_args[0][0]


# ── Tests: _finalize_comment (strict mode) ────────────────────────────────────


class TestFinalizeCommentStrict:
    @pytest.mark.asyncio
    async def test_strict_submits_held_response(self, channel, mock_message):
        channel._response_callback = AsyncMock()

        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
            token="test_token",
            token_data={"delivery_id": "delivery_123"},
            message=MagicMock(),
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My strict reason")

        # Should set the comment on the held response
        assert held_response.comment == "My strict reason"
        # Should call _receive_response (via _response_callback)
        channel._response_callback.assert_called_once()
        # Should remove from awaiting
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_empty_text_re_sends_required_prompt(self, channel, mock_message):
        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "")

        # Should re-send required prompt with ForceReply
        channel.bot.send_message.assert_called_once()
        call_kwargs = channel.bot.send_message.call_args.kwargs
        assert call_kwargs.get("reply_markup") is not None
        # Should NOT remove from awaiting
        assert 12345 in channel._awaiting_comment


# ── Tests: _PendingComment dataclass ──────────────────────────────────────────


class TestPendingCommentDataclass:
    def test_creation_with_all_fields(self):
        held = HumanResponse(
            interaction_id="i1",
            response_id="r1",
            respondent="u1",
            response_type=InteractionType.APPROVAL,
            value=True,
        )
        msg = MagicMock()
        pc = _PendingComment(
            interaction_id="i1",
            respondent="u1",
            response_id="r1",
            held=held,
            token="tok1",
            token_data={"key": "value"},
            message=msg,
        )
        assert pc.interaction_id == "i1"
        assert pc.respondent == "u1"
        assert pc.response_id == "r1"
        assert pc.held is held
        assert pc.token == "tok1"
        assert pc.token_data == {"key": "value"}
        assert pc.message is msg

    def test_creation_soft_mode_no_held(self):
        pc = _PendingComment(
            interaction_id="i1",
            respondent="u1",
            response_id="r1",
        )
        assert pc.held is None
        assert pc.token is None
        assert pc.token_data is None
        assert pc.message is None


# ── Tests: FEAT-1032 pending-comment lifecycle ────────────────────────────────


class TestPendingCommentLifecycle:
    """FEAT-1032 — keep, expire and bind the pending reason entry."""

    @pytest.mark.asyncio
    async def test_strict_audit_failure_keeps_hold(self, channel, mock_message):
        """AC1: HitlAuditUnavailable propagates and the strict hold is kept."""
        channel._response_callback = AsyncMock(side_effect=HitlAuditUnavailable("journal down"))

        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        with pytest.raises(HitlAuditUnavailable):
            await channel._finalize_comment(mock_message, pending, "My strict reason")

        assert channel._awaiting_comment.get(12345) is pending

    @pytest.mark.asyncio
    async def test_strict_unrecorded_keeps_hold(self, channel, mock_message):
        """AC2: a False receipt keeps the hold and replies _RESPONSE_RETRY_TEXT."""
        channel._response_callback = None  # _receive_response returns False

        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My strict reason")

        assert channel._awaiting_comment.get(12345) is pending
        mock_message.reply.assert_called_once_with(_RESPONSE_RETRY_TEXT)

    @pytest.mark.asyncio
    async def test_strict_unexpected_error_drops_hold(self, channel, mock_message):
        """AC3: an unexpected exception removes the entry and propagates."""
        channel._response_callback = AsyncMock(side_effect=RuntimeError("boom"))

        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        with pytest.raises(RuntimeError):
            await channel._finalize_comment(mock_message, pending, "My strict reason")

        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_strict_success_keeps_newer_hold(self, channel, mock_message):
        """AC3: a successful submit removes only its own entry (identity guard)."""
        newer = _PendingComment(
            interaction_id="interaction_456",
            respondent="12345",
            response_id="response_456",
        )

        async def install_newer(response):
            channel._awaiting_comment[12345] = newer

        channel._response_callback = AsyncMock(side_effect=install_newer)

        held_response = HumanResponse(
            interaction_id="interaction_123",
            response_id="response_123",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My strict reason")

        assert channel._awaiting_comment.get(12345) is newer

    @pytest.mark.asyncio
    async def test_soft_callback_error_keeps_pending(self, channel, mock_message):
        """AC4: a soft entry survives an exception from the comment callback."""
        channel._comment_callback = AsyncMock(side_effect=RuntimeError("boom"))

        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending

        await channel._finalize_comment(mock_message, pending, "My reason")

        assert channel._awaiting_comment.get(12345) is pending
        mock_message.reply.assert_called_once()
        assert "Please try again" in mock_message.reply.call_args[0][0]

    @pytest.mark.asyncio
    async def test_expired_entry_falls_through(self, channel, mock_message):
        """AC5: an entry older than comment_reply_ttl is dropped on lookup."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
        )
        pending.created_at = time.monotonic() - channel.comment_reply_ttl - 1
        channel._awaiting_comment[12345] = pending

        assert channel._awaiting_text_filter(mock_message) is False
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_live_entry_within_ttl_kept(self, channel, mock_message):
        """AC5: a fresh entry keeps the filter True and stays in place."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
        )
        channel._awaiting_comment[12345] = pending

        assert channel._awaiting_text_filter(mock_message) is True
        assert channel._awaiting_comment.get(12345) is pending

    @pytest.mark.asyncio
    async def test_skip_with_matching_nonce_clears(self, channel, mock_callback_query):
        """AC10: Skip with the entry's nonce removes the entry."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending
        mock_callback_query.data = f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}"

        await channel._handle_callback(mock_callback_query)

        assert 12345 not in channel._awaiting_comment
        mock_callback_query.answer.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_skip_with_wrong_or_missing_nonce_keeps_pending(self, channel, mock_callback_query):
        """AC10: a wrong or missing nonce keeps the entry and answers inactive."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending

        mock_callback_query.data = f"{_COMMENT_SKIP_DATA}:wrong-nonce"
        await channel._handle_callback(mock_callback_query)

        assert channel._awaiting_comment.get(12345) is pending
        mock_callback_query.answer.assert_called_with(_COMMENT_PROMPT_INACTIVE_TEXT)

        mock_callback_query.answer.reset_mock()
        mock_callback_query.data = _COMMENT_SKIP_DATA
        await channel._handle_callback(mock_callback_query)

        assert channel._awaiting_comment.get(12345) is pending
        mock_callback_query.answer.assert_called_with(_COMMENT_PROMPT_INACTIVE_TEXT)

    @pytest.mark.asyncio
    async def test_text_goes_to_free_text_when_not_replying_to_comment_prompt(self, channel, mock_message):
        """AC11: with a free-text prompt open, plain text goes to the free-text prompt."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )
        channel._awaiting_comment[12345] = pending
        channel._awaiting_text[12345] = "free_1"
        mock_message.reply_to_message = None
        channel._response_callback = AsyncMock()
        channel.redis.get = AsyncMock(return_value=None)  # _get_interaction_meta → None

        await channel._handle_text_reply(mock_message)

        channel._response_callback.assert_called_once()
        response = channel._response_callback.call_args[0][0]
        assert response.interaction_id == "free_1"
        assert channel._awaiting_comment.get(12345) is pending

    @pytest.mark.asyncio
    async def test_reply_to_comment_prompt_goes_to_comment(self, channel, mock_message):
        """AC11: a reply quoting the reason prompt goes to the comment."""
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
            prompt_message_id=555,
        )
        channel._awaiting_comment[12345] = pending
        channel._awaiting_text[12345] = "free_1"
        reply_to = MagicMock()
        reply_to.message_id = 555
        mock_message.reply_to_message = reply_to
        channel._response_callback = AsyncMock()
        channel._comment_callback = AsyncMock(return_value=True)

        await channel._handle_text_reply(mock_message)

        channel._comment_callback.assert_called_once_with(
            "interaction_123", "12345", "response_123", mock_message.text.strip()
        )
        channel._response_callback.assert_not_called()

    @pytest.mark.asyncio
    async def test_comment_prompt_records_message_id(self, channel):
        """AC12: the prompt send records prompt_message_id and binds the Skip nonce."""
        channel.bot.send_message = AsyncMock(return_value=MagicMock(message_id=555))
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,
        )

        await channel._send_comment_prompt(12345, pending, required=False)

        assert pending.prompt_message_id == 555
        from parrot.human.channels import telegram as telegram_module

        telegram_module.InlineKeyboardButton.assert_called_with(
            text=channel.comment_skip_label,
            callback_data=f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}",
        )


# ── Tests: FEAT-1032 pending-comment release points ───────────────────────────


class TestPendingCommentRelease:
    """FEAT-1032 — /cancel, cancellation and resolution release the pending reason entry."""

    @pytest.mark.asyncio
    async def test_cancel_dismisses_soft_comment(self, channel, mock_message):
        """AC6: soft entry, nothing tracked → _has_pending_filter True; _handle_cancel_command removes it and replies _COMMENT_DISMISSED_TEXT."""
        from parrot.human.channels.telegram import _COMMENT_DISMISSED_TEXT

        # Setup: soft entry for 12345, no _pending_by_chat entry
        pending = _PendingComment(
            interaction_id="interaction_123",
            respondent="12345",
            response_id="response_123",
            held=None,  # soft mode
        )
        channel._awaiting_comment[12345] = pending
        # Ensure no tracked interaction
        assert 12345 not in channel._pending_by_chat

        # Verify filter passes
        assert channel._has_pending_filter(mock_message) is True

        # Execute cancel command
        await channel._handle_cancel_command(mock_message)

        # Entry should be gone
        assert 12345 not in channel._awaiting_comment
        # Reply should be the dismissed text
        mock_message.reply.assert_called_once_with(_COMMENT_DISMISSED_TEXT)

    @pytest.mark.asyncio
    async def test_cancel_command_clears_strict_hold(self, channel, mock_message):
        """AC7: tracked interaction + strict hold, cancel callback returns True → entry removed."""
        channel._cancel_callback = AsyncMock(return_value=True)
        channel.redis.get = AsyncMock(return_value=None)

        # Setup: track pending interaction
        channel._track_pending(12345, "i1")

        # Setup: strict hold for i1
        held_response = HumanResponse(
            interaction_id="i1",
            response_id="r1",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        await channel._handle_cancel_command(mock_message)

        # Entry should be removed
        assert 12345 not in channel._awaiting_comment
        mock_message.reply.assert_called_once_with("🛑 Cancelled 1 pending interaction(s).")

    @pytest.mark.asyncio
    async def test_cancel_audit_failure_keeps_hold(self, channel, mock_message):
        """AC7: cancel callback raises HitlAuditUnavailable → propagates; entry kept."""
        channel._cancel_callback = AsyncMock(side_effect=HitlAuditUnavailable("journal down"))
        channel.redis.get = AsyncMock(return_value=None)

        # Setup: track pending interaction
        channel._track_pending(12345, "i1")

        # Setup: strict hold for i1
        held_response = HumanResponse(
            interaction_id="i1",
            response_id="r1",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        with pytest.raises(HitlAuditUnavailable):
            await channel._handle_cancel_command(mock_message)

        # Entry should still be there (retryable)
        assert channel._awaiting_comment.get(12345) is pending

    @pytest.mark.asyncio
    async def test_cancel_interaction_drops_only_matching_comment(self, channel):
        """AC8: entry for i1; cancel_interaction("i2", ...) → kept; cancel_interaction("i1", ...) → removed."""
        channel.redis.get = AsyncMock(return_value=None)

        # Setup: entry for i1
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
        )
        channel._awaiting_comment[12345] = pending

        # Cancel i2 (non-matching)
        await channel.cancel_interaction("i2", "12345")
        assert channel._awaiting_comment.get(12345) is pending

        # Cancel i1 (matching)
        await channel.cancel_interaction("i1", "12345")
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_callback_cancel_drops_comment(self, channel, mock_callback_query):
        """AC8: _cancel_by_interaction for the entry's interaction → removed."""
        channel.redis.get = AsyncMock(return_value=None)
        channel._cancel_callback = AsyncMock(return_value=True)

        # Setup: entry for i1
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
        )
        channel._awaiting_comment[12345] = pending

        await channel._cancel_by_interaction(mock_callback_query, "i1")

        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_terminal_update_drops_strict_hold(self, channel):
        """AC9: update_interaction(state=PromptState.CANCELLED) → strict hold removed; returns False."""
        from parrot.human.models import PromptState

        # Setup: strict hold for i1
        held_response = HumanResponse(
            interaction_id="i1",
            response_id="r1",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        result = await channel.update_interaction(
            "i1", "12345", delivery_id=None, state=PromptState.CANCELLED
        )

        assert result is False
        assert 12345 not in channel._awaiting_comment

    @pytest.mark.asyncio
    async def test_terminal_update_keeps_soft_comment(self, channel):
        """AC9: update_interaction(state=PromptState.APPROVED) → soft entry kept."""
        from parrot.human.models import PromptState

        # Setup: soft entry for i1
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
            held=None,  # soft mode
        )
        channel._awaiting_comment[12345] = pending

        result = await channel.update_interaction(
            "i1", "12345", delivery_id=None, state=PromptState.APPROVED
        )

        assert result is False
        assert channel._awaiting_comment.get(12345) is pending

    @pytest.mark.asyncio
    async def test_nonterminal_update_keeps_hold(self, channel):
        """AC9: update_interaction(state=PromptState.RECORDED) → strict hold kept."""
        from parrot.human.models import PromptState

        # Setup: strict hold for i1
        held_response = HumanResponse(
            interaction_id="i1",
            response_id="r1",
            respondent="12345",
            response_type=InteractionType.APPROVAL,
            value=False,
        )
        pending = _PendingComment(
            interaction_id="i1",
            respondent="12345",
            response_id="r1",
            held=held_response,
        )
        channel._awaiting_comment[12345] = pending

        result = await channel.update_interaction(
            "i1", "12345", delivery_id=None, state=PromptState.RECORDED
        )

        assert result is False
        assert channel._awaiting_comment.get(12345) is pending
