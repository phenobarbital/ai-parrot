"""
Telegram Human Channel for AI-Parrot HITL.

Uses aiogram v3 to send interactive messages (inline keyboards, polls)
to humans via Telegram private chat, and captures responses through
callback queries.

Security:
- All interactions are point-to-point (private chat only).
- Callback buttons use secure tokens (not raw interaction IDs).
- Tokens are single-use and bound to a specific human + interaction.
- Respondent identity is verified against the interaction's target_humans.

This channel is designed to work alongside the existing Telegram
integration (TelegramBotManager / TelegramAgentWrapper). It can
share the same aiogram Bot instance or use a dedicated one for HITL.

Usage:
    from aiogram import Bot
    bot = Bot(token="YOUR_BOT_TOKEN")
    channel = TelegramHumanChannel(bot=bot, redis=redis_client)
    await channel.register_response_handler(manager.receive_response)
"""
import json
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from navconfig.logging import logging

from .base import HumanChannel, ESCALATE_OPTION_KEY, CommentCallback
from ..journal import HitlAuditUnavailable
from ..models import (
    HumanInteraction,
    HumanResponse,
    InteractionType,
    ChoiceOption,
    PromptState,
    comment_requirement,
)

_COMMENT_SKIP_DATA = "hitl:comment:skip"

try:
    from aiogram import Bot, Router, F
    from aiogram.filters import Command
    from aiogram.types import (
        CallbackQuery,
        ContentType,
        ForceReply,
        InlineKeyboardMarkup,
        InlineKeyboardButton,
        Message,
        PollAnswer,
    )

    HAS_AIOGRAM = True
except ImportError:
    HAS_AIOGRAM = False


_CANCEL_RETRY_TEXT = "⚠️ Cancellation not recorded. Please try again."
_COMMENT_DISMISSED_TEXT = "🛑 Comment prompt dismissed."
_COMMENT_PROMPT_INACTIVE_TEXT = "⌛ This prompt is no longer active."
_RESPONSE_RETRY_TEXT = "⚠️ Response not recorded. Please try again."


@dataclass
class _PendingComment:
    """A chat waiting for the reason of one decision (FEAT-996)."""

    interaction_id: str
    respondent: str
    response_id: str
    held: Optional[HumanResponse] = None  # strict: the decision not yet submitted
    token: Optional[str] = None  # strict: tombstoned only after the held submit
    token_data: Optional[dict] = None
    message: Any = None  # strict: the original prompt message, edited after submit
    prompt_message_id: Optional[int] = None  # the reason prompt this entry waits on (reply routing, FEAT-1032)
    skip_nonce: str = field(default_factory=lambda: secrets.token_urlsafe(8))  # binds the Skip button to this entry
    created_at: float = field(default_factory=time.monotonic)  # expiry clock, compared with comment_reply_ttl


class TelegramHumanChannel(HumanChannel):
    """Telegram channel for Human-in-the-Loop interactions.

    Translates HumanInteraction objects into Telegram-native UI:
    - Approval → Two inline buttons (✅ Approve / ❌ Reject)
    - Single choice → Inline keyboard with one button per option
    - Multi choice → Toggle buttons + Done button
    - Free text → Text prompt, human replies with a message
    - Poll → Telegram native poll (for consensus/voting)
    - Form → Sequential text prompts (simplified in Telegram)

    All callbacks use secure, single-use tokens stored in Redis
    to prevent unauthorized responses and replay attacks.

    Args:
        bot: aiogram Bot instance (can be shared with TelegramBotManager).
        redis: Async Redis client.
        token_ttl: TTL for callback tokens in seconds (default: 24h).
        parse_mode: Telegram message parse mode.
    """

    channel_type = "telegram"
    render_reject_button = True

    # Comment prompt texts (overridable like render_reject_button)
    comment_prompt_required: str = "✍️ Please reply with the reason for your decision."
    comment_prompt_optional: str = "✍️ Reply with a comment, or tap Skip."
    comment_skip_label: str = "Skip"
    comment_recorded_ack: str = "✅ Comment recorded."
    # Seconds a reason prompt (soft) or a held decision (strict) stays live (FEAT-1032).
    comment_reply_ttl: float = 900.0

    def __init__(
        self,
        bot: Any,  # aiogram.Bot — typed as Any for import safety
        redis: Any,
        token_ttl: int = 86400,
        parse_mode: str = "Markdown",
        voice_config: Optional[Any] = None,  # VoiceTranscriberConfig | None
    ) -> None:
        if not HAS_AIOGRAM:
            raise ImportError(
                "aiogram v3 is required for TelegramHumanChannel. "
                "Install it with: pip install aiogram"
            )

        self.bot: Bot = bot
        self.redis = redis
        self.token_ttl = token_ttl
        self.parse_mode = parse_mode
        self.voice_config = voice_config
        self.logger = logging.getLogger("parrot.human.channels.telegram")

        # Router for handling callback queries
        self.router = Router(name="hitl_telegram")

        # Response + cancel callbacks registered by the manager
        self._response_callback: Optional[Callable] = None
        self._cancel_callback: Optional[Callable] = None

        # Track multi-choice selections in progress: {token: set(keys)}
        self._multi_selections: Dict[str, Set[str]] = {}

        # Track free-text interactions waiting for a reply: {chat_id: interaction_id}
        self._awaiting_text: Dict[int, str] = {}
        self._awaiting_delivery: Dict[int, Optional[str]] = {}
        self._delivery_ids: Dict[tuple[str, str], Optional[str]] = {}

        # Chats waiting for a decision's reason (FEAT-996): {chat_id: _PendingComment}. In-memory only.
        self._awaiting_comment: Dict[int, _PendingComment] = {}
        self._comment_callback: Optional[CommentCallback] = None

        # Track every pending interaction per chat (all types) so /cancel can
        # abort them. Callback interactions live in Redis tokens; this is the
        # in-memory index to reverse-lookup them by chat.
        self._pending_by_chat: Dict[int, Set[str]] = {}

        # Lazy-initialized voice transcriber (shared VoiceTranscriber instance)
        self._transcriber: Optional[Any] = None

        # Register handlers
        self._register_handlers()

    def _track_pending(self, chat_id: int, interaction_id: str) -> None:
        self._pending_by_chat.setdefault(chat_id, set()).add(interaction_id)

    def _untrack_pending(self, chat_id: int, interaction_id: str) -> None:
        bucket = self._pending_by_chat.get(chat_id)
        if not bucket:
            return
        bucket.discard(interaction_id)
        if not bucket:
            self._pending_by_chat.pop(chat_id, None)

    def _register_handlers(self) -> None:
        """Register aiogram callback and message handlers."""
        # Inline button callbacks (approval, single_choice, multi_choice, cancel)
        self.router.callback_query.register(
            self._handle_callback, F.data.startswith("hitl:")
        )

        # /cancel command — must be registered BEFORE the free-text handler
        # so it wins when the user types /cancel while we're awaiting text.
        # Filtered to chats that actually have pending interactions so it
        # falls through to the wrapper otherwise (which may not have its own
        # /cancel and will reply with a generic help message).
        self.router.message.register(
            self._handle_cancel_command,
            F.chat.type == "private",
            Command("cancel"),
            self._has_pending_filter,
        )

        # Free-text replies — only claim the update when we are actually
        # awaiting a text answer for this chat. Otherwise the filter fails
        # and aiogram falls through to the next router (e.g. the regular
        # TelegramAgentWrapper), which prevents user replies from being
        # fed back into the agent loop as fresh prompts.
        self.router.message.register(
            self._handle_text_reply,
            F.chat.type == "private",
            F.text,
            self._awaiting_text_filter,
        )

        # Voice / audio replies during HITL free-text interactions.
        # Registered AFTER the text handler so F.text wins when present.
        # When the user sends a voice note while we're awaiting a free-text
        # response, transcribe it here and route to the same finalization
        # logic — rather than letting it fall through to the wrapper and
        # being treated as a fresh agent query.
        self.router.message.register(
            self._handle_voice_reply,
            F.chat.type == "private",
            F.content_type.in_({ContentType.VOICE, ContentType.AUDIO}),
            self._awaiting_text_filter,
        )

        self.router.poll_answer.register(self._handle_poll_answer)

    def _awaiting_text_filter(self, message: "Message") -> bool:
        """Filter: only handle the message when we're awaiting a reply here."""
        chat_id = message.chat.id
        return chat_id in self._awaiting_text or self._live_comment(chat_id) is not None

    def _has_pending_filter(self, message: "Message") -> bool:
        """Filter: only handle /cancel when there is something to cancel (an interaction or a reason prompt)."""
        chat_id = message.chat.id
        return bool(self._pending_by_chat.get(chat_id)) or self._live_comment(chat_id) is not None

    def _live_comment(self, chat_id: int) -> Optional[_PendingComment]:
        """Return the chat's pending comment entry while it is live, else None.

        An entry older than comment_reply_ttl seconds (monotonic clock) is removed from
        _awaiting_comment, logged at INFO, and None is returned, so the chat's next message is
        routed as if nothing were pending. Removing an expired strict hold submits nothing; its
        decision token stays valid, so the human can tap again.
        """
        pending = self._awaiting_comment.get(chat_id)
        if pending is None:
            return None
        if time.monotonic() - pending.created_at > self.comment_reply_ttl:
            self._awaiting_comment.pop(chat_id, None)
            self.logger.info(
                "Reason prompt for interaction %s in chat %s expired after %.0fs",
                pending.interaction_id,
                chat_id,
                self.comment_reply_ttl,
            )
            return None
        return pending

    def _drop_comment(self, chat_id: int, interaction_id: str, *, held_only: bool = False) -> bool:
        """Remove the chat's pending entry when it belongs to interaction_id.

        With held_only=True only a strict hold (held is not None) is removed. Returns True when an
        entry was removed. Never raises.
        """
        pending = self._awaiting_comment.get(chat_id)
        if pending is None or pending.interaction_id != interaction_id:
            return False
        if held_only and pending.held is None:
            return False
        del self._awaiting_comment[chat_id]
        return True

    async def _send_comment_prompt(self, chat_id: int, pending: _PendingComment, *, required: bool) -> None:
        """Send the reason prompt for pending and record pending.prompt_message_id.

        Strict hold: comment_prompt_required with ForceReply. Soft and required: comment_prompt_required,
        no keyboard. Soft and not required: comment_prompt_optional with a Skip button bound to
        pending.skip_nonce. A send failure is logged and swallowed; prompt_message_id stays unchanged.
        """
        if pending.held is not None:
            text, markup = self.comment_prompt_required, ForceReply()
        elif required:
            text, markup = self.comment_prompt_required, None
        else:
            skip = InlineKeyboardButton(
                text=self.comment_skip_label,
                callback_data=f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}",
            )
            text, markup = self.comment_prompt_optional, InlineKeyboardMarkup(inline_keyboard=[[skip]])
        try:
            sent = await self.bot.send_message(chat_id=chat_id, text=text, reply_markup=markup, parse_mode=None)
        except Exception:
            self.logger.exception("Failed to send comment prompt to %s", chat_id)
            return
        pending.prompt_message_id = sent.message_id

    # ─── HumanChannel interface ──────────────────────────────────────────

    async def register_response_handler(
        self,
        callback: Callable[[HumanResponse], Awaitable[None]],
    ) -> None:
        """Register the manager's response callback."""
        self._response_callback = callback

    async def register_cancel_handler(
        self,
        callback: Callable[[str, str], Awaitable[bool]],
    ) -> None:
        """Register the manager's cancel callback (cancel_pending).

        The callback is invoked as ``await callback(interaction_id, reason)``
        where ``reason`` is ``"slash_cancel"`` for ``/cancel`` and
        ``"button_cancel"`` for the ✕ inline button.
        """
        self._cancel_callback = callback

    async def register_comment_handler(self, callback: CommentCallback) -> None:
        """Store the manager's ``attach_comment`` (soft-mode late reasons)."""
        self._comment_callback = callback

    async def send_interaction(
        self,
        interaction: HumanInteraction,
        recipient: str,
    ) -> bool:
        """Send an interaction to a human via Telegram private chat."""
        chat_id = int(recipient)

        try:
            handler = {
                InteractionType.APPROVAL: self._send_approval,
                InteractionType.SINGLE_CHOICE: self._send_single_choice,
                InteractionType.MULTI_CHOICE: self._send_multi_choice,
                InteractionType.FREE_TEXT: self._send_free_text,
                InteractionType.POLL: self._send_poll,
                InteractionType.FORM: self._send_form,
            }.get(interaction.interaction_type)

            if not handler:
                self.logger.error(
                    "Unsupported interaction type: %s",
                    interaction.interaction_type,
                )
                return False

            # Store provenance before sending so a delivered prompt always has
            # a server-side delivery snapshot to pair with its response.
            await self._store_interaction_meta(interaction, recipient)
            await handler(interaction, chat_id)

            self.logger.info(
                "Sent %s interaction %s... to chat %s",
                interaction.interaction_type.value,
                interaction.interaction_id[:8],
                chat_id,
            )
            return True

        except Exception:
            self.logger.exception(
                "Failed to send interaction to %s", chat_id
            )
            return False

    async def send_notification(self, recipient: str, message: str) -> bool:
        """Send a simple text notification; ``False`` if Telegram did not accept it.

        Comments are free text and can break Markdown entity parsing: on failure with a parse mode set,
        retry once as plain text (FEAT-996 AC22).
        """
        try:
            await self.bot.send_message(
                chat_id=int(recipient),
                text=message,
                parse_mode=self.parse_mode,
            )
        except Exception:
            if self.parse_mode is None:
                self.logger.exception("Failed to send notification to %s", recipient)
                return False
            # Retry once with plain text (AC22)
            try:
                await self.bot.send_message(
                    chat_id=int(recipient),
                    text=message,
                    parse_mode=None,
                )
            except Exception:
                self.logger.exception("Failed to send notification to %s (retry with plain text)", recipient)
                return False
        return True

    async def cancel_interaction(
        self, interaction_id: str, recipient: str
    ) -> bool:
        """Cancel/withdraw an interaction by removing its keyboard.

        Returns ``True`` when a tracked message was found and updated,
        ``False`` when nothing was tracked for ``interaction_id`` or the
        Redis lookup itself raised.
        """
        had_state = False
        try:
            msg_key = f"hitl:msg:{interaction_id}:{recipient}"
            msg_id_raw = await self.redis.get(msg_key)
            if msg_id_raw:
                had_state = True
                msg_id = int(msg_id_raw)
                try:
                    await self.bot.edit_message_reply_markup(
                        chat_id=int(recipient),
                        message_id=msg_id,
                        reply_markup=None,
                    )
                    await self.bot.edit_message_text(
                        chat_id=int(recipient),
                        message_id=msg_id,
                        text="⚠️ _This interaction has been cancelled._",
                        parse_mode=self.parse_mode,
                    )
                except Exception:
                    pass
                await self.redis.delete(msg_key)
        except Exception:
            self.logger.exception("Failed to cancel interaction")
            return False

        # Clean up awaiting text if applicable
        chat_id = int(recipient)
        if self._awaiting_text.get(chat_id) == interaction_id:
            del self._awaiting_text[chat_id]
            self._awaiting_delivery.pop(chat_id, None)

        # FEAT-1032: a cancelled interaction no longer takes a reason
        self._drop_comment(chat_id, interaction_id)

        # Prune the in-memory delivery mapping for this recipient; durable
        # provenance in Redis is left untouched.
        self._delivery_ids.pop((interaction_id, recipient), None)

        return had_state

    # ─── Sending Interactions ─────────────────────────────────────────────

    async def _send_approval(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send approval interaction with Yes/No buttons."""
        token_yes = await self._create_token(
            interaction.interaction_id,
            str(chat_id),
            action="yes",
        )
        token_no = await self._create_token(
            interaction.interaction_id,
            str(chat_id),
            action="no",
        )
        cancel_row = await self._build_cancel_row(
            interaction.interaction_id, chat_id
        )

        rows = [
            [
                InlineKeyboardButton(
                    text="✅ Approve",
                    callback_data=f"hitl:{token_yes}",
                ),
                InlineKeyboardButton(
                    text="❌ Reject",
                    callback_data=f"hitl:{token_no}",
                ),
            ],
            cancel_row,
        ]

        # Append escalate button for policy-bound interactions
        if interaction.policy is not None and self.render_reject_button:
            rows.append(await self._build_escalate_row(interaction.interaction_id, chat_id))

        keyboard = InlineKeyboardMarkup(inline_keyboard=rows)

        text = self._format_message(interaction)
        msg = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode=self.parse_mode,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )
        self._track_pending(chat_id, interaction.interaction_id)

    async def _build_cancel_row(
        self, interaction_id: str, chat_id: int
    ) -> List["InlineKeyboardButton"]:
        """Build a one-button row with ✕ Cancel for any interactive prompt."""
        token = await self._create_token(
            interaction_id,
            str(chat_id),
            action="user_cancel",
        )
        return [
            InlineKeyboardButton(
                text="✕ Cancel",
                callback_data=f"hitl:{token}",
            )
        ]

    async def _build_escalate_row(
        self, interaction_id: str, chat_id: int
    ) -> List["InlineKeyboardButton"]:
        """Build a one-button row with ↑ Escalar for policy-bound interactions.

        The token encodes ``action="escalate"``; the callback handler
        detects this and creates a :class:`~parrot.human.models.HumanResponse`
        with ``value=ESCALATE_OPTION_KEY`` so the manager's
        ``receive_response`` can intercept it and call ``advance_chain``.
        """
        token = await self._create_token(
            interaction_id,
            str(chat_id),
            action=f"pick:{ESCALATE_OPTION_KEY}",
        )
        return [
            InlineKeyboardButton(
                text="↑ Escalar",
                callback_data=f"hitl:{token}",
            )
        ]

    async def _send_single_choice(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send single-choice interaction with one button per option."""
        options = interaction.options or []
        buttons = []

        for opt in options:
            token = await self._create_token(
                interaction.interaction_id,
                str(chat_id),
                action=f"pick:{opt.key}",
            )
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=f"📌 {opt.label}",
                        callback_data=f"hitl:{token}",
                    )
                ]
            )

        buttons.append(await self._build_cancel_row(interaction.interaction_id, chat_id))

        # Append escalate button for policy-bound interactions
        if interaction.policy is not None and self.render_reject_button:
            buttons.append(await self._build_escalate_row(interaction.interaction_id, chat_id))

        keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
        text = self._format_message(interaction)
        msg = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode=self.parse_mode,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )
        self._track_pending(chat_id, interaction.interaction_id)

    async def _send_multi_choice(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send multi-choice interaction with toggle buttons + Done.

        Each option button toggles selection. The Done button submits
        the current selection. Button text updates to show ✅/⬜ state.
        """
        options = interaction.options or []

        # Create a master token for this multi-choice session
        master_token = await self._create_token(
            interaction.interaction_id,
            str(chat_id),
            action="multi_master",
            extra={"options": [o.key for o in options]},
        )

        # Initialize empty selections
        self._multi_selections[master_token] = set()

        # Build initial keyboard (all unchecked)
        keyboard = self._build_multi_keyboard(
            options, master_token, selected=set()
        )

        text = self._format_message(interaction)
        text += "\n\n_Tap to toggle, then press Done_"

        msg = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode=self.parse_mode,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )
        self._track_pending(chat_id, interaction.interaction_id)

    def _build_multi_keyboard(
        self,
        options: List[ChoiceOption],
        master_token: str,
        selected: Set[str],
    ) -> InlineKeyboardMarkup:
        """Build the inline keyboard for multi-choice with toggle state."""
        buttons = []
        for opt in options:
            prefix = "✅" if opt.key in selected else "⬜"
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=f"{prefix} {opt.label}",
                        callback_data=f"hitl:{master_token}:toggle:{opt.key}",
                    )
                ]
            )

        # Done button
        count = len(selected)
        done_text = f"✅ Done ({count} selected)" if count else "✅ Done"
        buttons.append(
            [
                InlineKeyboardButton(
                    text=done_text,
                    callback_data=f"hitl:{master_token}:done",
                )
            ]
        )

        # Cancel button — same master_token, disambiguated by sub-action
        buttons.append(
            [
                InlineKeyboardButton(
                    text="✕ Cancel",
                    callback_data=f"hitl:{master_token}:user_cancel",
                )
            ]
        )

        return InlineKeyboardMarkup(inline_keyboard=buttons)

    async def _send_free_text(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send free-text interaction.

        Simply sends the question as a message and waits for the human
        to reply with a text message. The next text message from this
        chat is captured as the response.
        """
        text = self._format_message(interaction)
        text += "\n\n_Reply with your answer, or send /cancel to abort._"

        # Attach a small inline keyboard with Cancel (and optionally Escalar)
        rows = [await self._build_cancel_row(interaction.interaction_id, chat_id)]
        if interaction.policy is not None and self.render_reject_button:
            rows.append(await self._build_escalate_row(interaction.interaction_id, chat_id))
        keyboard = InlineKeyboardMarkup(inline_keyboard=rows)

        msg = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=self.parse_mode,
            reply_markup=keyboard,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )

        # Register that we're waiting for a text reply from this chat
        self._awaiting_text[chat_id] = interaction.interaction_id
        self._awaiting_delivery[chat_id] = interaction.delivery_id
        self._track_pending(chat_id, interaction.interaction_id)

    async def _send_poll(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send a Telegram native poll.

        Best for consensus/voting scenarios where multiple humans
        vote in a group chat. For private chats, falls back to
        single_choice behavior.
        """
        options = interaction.options or []
        if not options:
            return await self._send_free_text(interaction, chat_id)

        poll_options = [opt.label for opt in options]

        msg = await self.bot.send_poll(
            chat_id=chat_id,
            question=interaction.question[:300],  # Telegram limit
            options=poll_options,
            is_anonymous=False,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )
        self._track_pending(chat_id, interaction.interaction_id)

        # Store mapping of poll option index → key
        await self.redis.set(
            f"hitl:poll:{msg.poll.id}",
            json.dumps(
                {
                    "interaction_id": interaction.interaction_id,
                    "human_id": str(chat_id),
                    "delivery_id": interaction.delivery_id,
                    "message_id": msg.message_id,
                    "options": {str(i): opt.key for i, opt in enumerate(options)},
                }
            ),
            ex=self.token_ttl,
        )

    async def _send_form(
        self, interaction: HumanInteraction, chat_id: int
    ) -> None:
        """Send form interaction.

        Telegram doesn't have native forms, so we present the fields
        as a formatted message and ask the human to reply with values.
        For simple forms, this works well enough. Complex forms should
        use the HTTP channel instead.
        """
        text = self._format_message(interaction)

        if interaction.form_schema and "properties" in interaction.form_schema:
            props = interaction.form_schema["properties"]
            required = interaction.form_schema.get("required", [])

            text += "\n\n*Please provide the following:*\n"
            for field_name, field_def in props.items():
                desc = field_def.get("description", field_name)
                req = " \\*" if field_name in required else ""
                default = field_def.get("default", "")
                default_hint = f" (default: {default})" if default else ""
                text += f"• `{field_name}`: {desc}{req}{default_hint}\n"

            text += "\n_Reply with values as:_\n"
            text += "`field1: value1`\n`field2: value2`"

        text += "\n\n_Send /cancel to abort this form._"
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                await self._build_cancel_row(
                    interaction.interaction_id, chat_id
                )
            ]
        )
        msg = await self.bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=self.parse_mode,
            reply_markup=keyboard,
        )
        await self._store_message_id(
            interaction.interaction_id,
            chat_id,
            msg.message_id,
            interaction.delivery_id,
        )
        self._awaiting_text[chat_id] = interaction.interaction_id
        self._awaiting_delivery[chat_id] = interaction.delivery_id
        self._track_pending(chat_id, interaction.interaction_id)

    # ─── Response Handling ────────────────────────────────────────────────

    async def _handle_callback(self, callback_query: CallbackQuery) -> None:
        """Handle inline button presses.

        Callback data format: ``hitl:{token}`` or ``hitl:{token}:{action}:{data}``
        """
        data = callback_query.data
        parts = data.split(":", maxsplit=3)  # hitl:token[:action[:data]]

        if len(parts) < 2:
            return

        token = parts[1]
        sub_action = parts[2] if len(parts) > 2 else None
        sub_data = parts[3] if len(parts) > 3 else None

        telegram_user_id = str(callback_query.from_user.id)

        # ── Skip button for comment prompt (FEAT-996), bound to its prompt by nonce (FEAT-1032) ──
        if data == _COMMENT_SKIP_DATA or data.startswith(_COMMENT_SKIP_DATA + ":"):
            skip_chat = callback_query.message.chat.id
            nonce = data[len(_COMMENT_SKIP_DATA) + 1 :]
            pending = self._live_comment(skip_chat)
            matched = (
                pending is not None
                and pending.held is None
                and pending.respondent == telegram_user_id
                and bool(nonce)
                and secrets.compare_digest(nonce, pending.skip_nonce)
            )
            if matched:
                self._awaiting_comment.pop(skip_chat, None)
                await callback_query.answer()
            else:
                await callback_query.answer(_COMMENT_PROMPT_INACTIVE_TEXT)
            return

        # ── Multi-choice toggle/done/cancel (master token path) ──
        if sub_action == "toggle" and sub_data:
            await self._handle_multi_toggle(
                callback_query, token, sub_data
            )
            return
        if sub_action == "done":
            await self._handle_multi_done(callback_query, token)
            return
        if sub_action == "user_cancel":
            await self._handle_callback_cancel(
                callback_query, token, telegram_user_id
            )
            return

        # ── Standard token validation (approval, single_choice, cancel) ──
        token_data = await self._validate_token(token, telegram_user_id)
        if not token_data:
            await callback_query.answer(
                "⛔ Not authorized or link expired", show_alert=True
            )
            return

        interaction_id = token_data["interaction_id"]
        action = token_data.get("action", "")

        # Parse the action
        if action == "user_cancel":
            await self._cancel_by_interaction(
                callback_query, interaction_id, token=token
            )
            return
        if action in ("yes", "no"):
            value: Any = action == "yes"
            response_type = InteractionType.APPROVAL
        elif action.startswith("pick:"):
            value = action.split(":", 1)[1]
            response_type = InteractionType.SINGLE_CHOICE
        else:
            await callback_query.answer("Unknown action", show_alert=True)
            return

        response = HumanResponse(
            interaction_id=interaction_id,
            response_id=str(callback_query.id),
            delivery_id=token_data.get("delivery_id"),
            respondent=telegram_user_id,
            response_type=response_type,
            value=value,
            timestamp=datetime.now(timezone.utc).isoformat(),
            metadata={
                "channel": "telegram",
                "chat_id": callback_query.message.chat.id,
                "message_id": callback_query.message.message_id,
            },
        )

        # FEAT-996: Check comment requirement and enforcement mode
        requirement = await self._comment_requirement_for(interaction_id, value)
        is_strict = await self._is_strict(interaction_id)
        chat_id = callback_query.message.chat.id

        if requirement == "required" and is_strict:
            # Strict + required: hold the decision, prompt for comment with ForceReply
            pending = _PendingComment(
                interaction_id=interaction_id,
                respondent=telegram_user_id,
                response_id=str(callback_query.id),
                held=response,
                token=token,
                token_data=token_data,
                message=callback_query.message,
            )
            self._awaiting_comment[chat_id] = pending
            await callback_query.answer()
            await self._send_comment_prompt(chat_id, pending, required=True)
            return

        # Soft path (or no comment required): submit the decision now
        if not await self._receive_response(response):
            return

        if token_data.get("consumed"):
            await callback_query.answer("Response already recorded.")
            return

        # The manager has durably received the individual response.  This is
        # deliberately a receipt acknowledgement, not a consensus decision.
        await callback_query.answer("✅ Response recorded.")

        # Update the prompt only after durable receipt succeeds.
        try:
            await callback_query.message.edit_reply_markup(reply_markup=None)
            await callback_query.message.edit_text(
                callback_query.message.text + "\n\n✅ _Response recorded._",
                parse_mode=self.parse_mode,
            )
        except Exception:
            pass  # Message edit can fail if too old

        # Preserve authenticated provenance for late submissions while marking
        # this token consumed so it cannot reopen the interaction.
        await self._tombstone_response_token(token, token_data)
        if not self._superseded(chat_id, interaction_id, token_data.get("delivery_id")):
            self._untrack_pending(chat_id, interaction_id)

        # FEAT-996: After successful submission, prompt for comment if needed (soft mode)
        if requirement != "none":
            pending = _PendingComment(
                interaction_id=interaction_id,
                respondent=telegram_user_id,
                response_id=str(callback_query.id),
            )
            self._awaiting_comment[chat_id] = pending
            await self._send_comment_prompt(chat_id, pending, required=requirement == "required")

    async def _handle_multi_toggle(
        self,
        callback_query: CallbackQuery,
        master_token: str,
        option_key: str,
    ) -> None:
        """Toggle an option in a multi-choice interaction."""
        if master_token not in self._multi_selections:
            await callback_query.answer("Session expired", show_alert=True)
            return

        selected = self._multi_selections[master_token]

        if option_key in selected:
            selected.discard(option_key)
            await callback_query.answer("❌ Deselected")
        else:
            selected.add(option_key)
            await callback_query.answer("✅ Selected")

        # Rebuild the keyboard with updated state
        token_data = await self._get_token_data(master_token)
        if not token_data:
            return

        option_keys = token_data.get("extra", {}).get("options", [])
        options = [ChoiceOption(key=k, label=k) for k in option_keys]

        # Reconstruct options with labels from stored interaction
        interaction_meta = await self._get_interaction_meta(
            token_data["interaction_id"]
        )
        if interaction_meta and "options" in interaction_meta:
            stored_options = interaction_meta["options"]
            options = [
                ChoiceOption(key=o["key"], label=o.get("label", o["key"]))
                for o in stored_options
            ]

        keyboard = self._build_multi_keyboard(options, master_token, selected)

        try:
            await callback_query.message.edit_reply_markup(
                reply_markup=keyboard
            )
        except Exception:
            pass

    async def _handle_multi_done(
        self,
        callback_query: CallbackQuery,
        master_token: str,
    ) -> None:
        """Submit multi-choice selection."""
        telegram_user_id = str(callback_query.from_user.id)

        token_data = await self._get_token_data(master_token)
        if not token_data:
            await callback_query.answer("Token expired", show_alert=True)
            return

        # Verify identity
        if token_data["human_id"] != telegram_user_id:
            await callback_query.answer("⛔ Not authorized", show_alert=True)
            return

        interaction_id = token_data["interaction_id"]
        if token_data.get("consumed"):
            selected = token_data.get("selected", [])
        elif master_token in self._multi_selections:
            selected = list(self._multi_selections[master_token])
        else:
            await callback_query.answer("Session expired", show_alert=True)
            return

        response = HumanResponse(
            interaction_id=interaction_id,
            response_id=str(callback_query.id),
            delivery_id=token_data.get("delivery_id"),
            respondent=telegram_user_id,
            response_type=InteractionType.MULTI_CHOICE,
            value=selected,
            timestamp=datetime.now(timezone.utc).isoformat(),
            metadata={
                "channel": "telegram",
                "chat_id": callback_query.message.chat.id,
            },
        )

        if not await self._receive_response(response):
            return

        if token_data.get("consumed"):
            await callback_query.answer("Response already recorded.")
            return

        count = len(selected)
        await callback_query.answer(f"✅ Recorded {count} selection(s)")

        try:
            sel_text = ", ".join(selected) if selected else "none"
            await callback_query.message.edit_reply_markup(reply_markup=None)
            await callback_query.message.edit_text(
                callback_query.message.text
                + f"\n\n✅ _Selected: {sel_text}_",
                parse_mode=self.parse_mode,
            )
        except Exception:
            pass

        token_data["selected"] = selected
        await self._tombstone_response_token(master_token, token_data)
        self._multi_selections.pop(master_token, None)
        chat_id = callback_query.message.chat.id
        if not self._superseded(chat_id, interaction_id, token_data.get("delivery_id")):
            self._untrack_pending(chat_id, interaction_id)

    async def _handle_text_reply(self, message: Message) -> None:
        """Handle free-text replies from humans.

        Only processes messages from chats where we're actively
        waiting for a text response or a comment (FEAT-996).
        """
        chat_id = message.chat.id
        telegram_user_id = str(message.from_user.id)

        # FEAT-996: route reason replies first, only when unambiguous (FEAT-1032)
        pending = self._live_comment(chat_id)
        if pending is not None and telegram_user_id == pending.respondent:
            reply_to = getattr(message, "reply_to_message", None)
            to_comment = chat_id not in self._awaiting_text or (
                reply_to is not None
                and pending.prompt_message_id is not None
                and reply_to.message_id == pending.prompt_message_id
            )
            if to_comment:
                await self._finalize_comment(message, pending, (message.text or "").strip())
                return

        if chat_id not in self._awaiting_text:
            return  # Not waiting for input from this chat — ignore

        await self._finalize_text_response(message, message.text.strip())

    async def _finalize_text_response(self, message: Message, text: str) -> None:
        """Complete a HITL free-text interaction with the provided text.

        Shared by ``_handle_text_reply`` (typed input) and
        ``_handle_voice_reply`` (transcribed voice input).
        """
        chat_id = message.chat.id

        if chat_id not in self._awaiting_text:
            return

        interaction_id = self._awaiting_text[chat_id]
        delivery_id = self._awaiting_delivery.get(chat_id)
        telegram_user_id = str(message.from_user.id)

        interaction_meta = await self._get_interaction_meta(interaction_id)

        value: Any = text
        response_type = InteractionType.FREE_TEXT

        if interaction_meta and interaction_meta.get("type") == "form":
            parsed = self._parse_form_response(text)
            if parsed:
                value = parsed
                response_type = InteractionType.FORM

        response = HumanResponse(
            interaction_id=interaction_id,
            response_id=str(message.message_id),
            delivery_id=delivery_id,
            respondent=telegram_user_id,
            response_type=response_type,
            value=value,
            timestamp=datetime.now(timezone.utc).isoformat(),
            metadata={
                "channel": "telegram",
                "chat_id": chat_id,
                "message_id": message.message_id,
            },
        )

        if not await self._receive_response(response):
            return

        # Confirm durable receipt only after the manager accepts it.
        await message.reply("✅ Got it, response recorded.")
        # Processing the answer may already have prompted this chat again.
        if not self._superseded(chat_id, interaction_id, delivery_id):
            if self._awaiting_text.get(chat_id) == interaction_id:
                self._awaiting_text.pop(chat_id, None)
                self._awaiting_delivery.pop(chat_id, None)
            self._untrack_pending(chat_id, interaction_id)

    async def _finalize_comment(self, message: "Message", pending: _PendingComment, text: str) -> None:
        """Deliver a reason reply: attach it (soft) or submit the held decision with it (strict)."""
        chat_id = message.chat.id

        # Empty text: re-send the prompt and keep the state
        if not text:
            await self._send_comment_prompt(chat_id, pending, required=False)
            return

        def _release() -> None:
            # Remove only the entry this call submitted: a newer hold installed
            # while the submit was awaited is never removed by the older submit.
            if self._awaiting_comment.get(chat_id) is pending:
                self._awaiting_comment.pop(chat_id, None)

        if pending.held is None:
            # Soft mode: attach comment via callback
            if self._comment_callback is not None:
                try:
                    ok = await self._comment_callback(
                        pending.interaction_id,
                        pending.respondent,
                        pending.response_id,
                        text,
                    )
                except Exception:
                    # Keep the entry so the human can retry the comment.
                    self.logger.exception("Failed to attach comment for %s", pending.interaction_id)
                    await message.reply("⚠️ Could not record comment. Please try again.")
                    return
                _release()
                if ok:
                    await message.reply(self.comment_recorded_ack)
                else:
                    await message.reply("⚠️ Could not record comment. It may have expired.")
            else:
                _release()
                await message.reply("⚠️ Comment handler not available.")
        else:
            # Strict mode: submit the held decision with the comment
            pending.held.comment = text
            try:
                received = await self._receive_response(pending.held)
            except HitlAuditUnavailable:
                # Keep the hold: the retry notice already went out, so the
                # human's next reply retries the same decision.
                raise
            except Exception:
                _release()
                raise
            if not received:
                await message.reply(_RESPONSE_RETRY_TEXT)
                return
            _release()

            # Acknowledge and edit the original message (mirror tap-path tail)
            try:
                await message.reply("✅ Response recorded.")
                if pending.message is not None:
                    await pending.message.edit_reply_markup(reply_markup=None)
                    await pending.message.edit_text(
                        pending.message.text + "\n\n✅ _Response recorded._",
                        parse_mode=self.parse_mode,
                    )
            except Exception:
                self.logger.debug("Failed to edit original message after strict comment submit")

            # Tombstone the token and untrack
            if pending.token and pending.token_data:
                await self._tombstone_response_token(pending.token, pending.token_data)
            if not self._superseded(
                chat_id, pending.interaction_id, pending.token_data.get("delivery_id") if pending.token_data else None
            ):
                self._untrack_pending(chat_id, pending.interaction_id)

    async def _handle_poll_answer(self, poll_answer: PollAnswer) -> None:
        """Forward an authenticated native-poll answer with delivery provenance."""
        raw = await self.redis.get(f"hitl:poll:{poll_answer.poll_id}")
        if not raw:
            return

        poll_data = json.loads(raw)
        telegram_user_id = str(poll_answer.user.id)
        if poll_data.get("human_id") != telegram_user_id:
            self.logger.warning(
                "Unauthorized poll answer for %s from %s",
                poll_answer.poll_id,
                telegram_user_id,
            )
            return

        option_ids = poll_answer.option_ids
        if not option_ids:
            return
        option_key = poll_data.get("options", {}).get(str(option_ids[0]))
        if option_key is None:
            return

        response = HumanResponse(
            interaction_id=poll_data["interaction_id"],
            response_id=f"{poll_answer.poll_id}:{telegram_user_id}:{option_ids[0]}",
            delivery_id=poll_data.get("delivery_id"),
            respondent=telegram_user_id,
            response_type=InteractionType.POLL,
            value=option_key,
            timestamp=datetime.now(timezone.utc).isoformat(),
            metadata={
                "channel": "telegram",
                "chat_id": int(poll_data["human_id"]),
                "message_id": poll_data.get("message_id"),
                "poll_id": poll_answer.poll_id,
            },
        )

        if not await self._receive_response(response):
            return

        if not poll_data.get("consumed"):
            poll_data["consumed"] = True
            await self.redis.set(
                f"hitl:poll:{poll_answer.poll_id}",
                json.dumps(poll_data),
                ex=self.token_ttl,
            )
            chat_id = int(poll_data["human_id"])
            if not self._superseded(chat_id, response.interaction_id, poll_data.get("delivery_id")):
                self._untrack_pending(chat_id, response.interaction_id)

    def _get_transcriber(self) -> Any:
        """Lazily create the VoiceTranscriber from the configured voice_config."""
        if self._transcriber is None:
            from ...voice.transcriber import VoiceTranscriber

            self._transcriber = VoiceTranscriber(self.voice_config)
        return self._transcriber

    def _superseded(self, chat_id: int, interaction_id: str, delivery_id: Optional[str]) -> bool:
        """Whether a newer delivery of the interaction replaced the answered prompt."""
        current = self._delivery_ids.get((interaction_id, str(chat_id)))
        return current is not None and current != delivery_id

    async def _receive_response(self, response: HumanResponse) -> bool:
        """Report retryable audit failure without consuming input or masking the failure."""
        if self._response_callback is None:
            self.logger.error(
                "No response handler registered for interaction %s",
                response.interaction_id,
            )
            return False
        try:
            await self._response_callback(response)
        except HitlAuditUnavailable:
            # The journal could not durably record the receipt: send best-effort
            # retry feedback through the channel's existing messaging path using
            # the authenticated response metadata, then propagate the original
            # failure. A feedback failure must never mask the journal failure.
            chat_id = (response.metadata or {}).get("chat_id")
            if chat_id is not None:
                try:
                    await self.bot.send_message(
                        chat_id=int(chat_id),
                        text=_RESPONSE_RETRY_TEXT,
                        parse_mode=self.parse_mode,
                    )
                except Exception:  # noqa: BLE001
                    self.logger.exception(
                        "Failed to send retry feedback for %s",
                        response.interaction_id,
                    )
            raise
        return True

    async def update_interaction(
        self,
        interaction_id: str,
        recipient: str,
        *,
        delivery_id: Optional[str],
        state: PromptState,
        respondent: Optional[str] = None,
        decided_at: Optional[datetime] = None,
        comment: Optional[str] = None,
    ) -> bool:
        """Prune matching terminal delivery memory without replacing Telegram cards.

        Telegram card replacement is unchanged, so this always returns False.
        Only terminal states prune the in-memory delivery mapping, and only
        when the stored mapping still points at the same delivery attempt — a
        superseded (newer) delivery mapping is never removed by a stale pass.
        A terminal state also releases a strict reason hold for the recipient.
        Durable provenance in Redis is left untouched.

        Args:
            interaction_id: Interaction the prompt belongs to.
            recipient: Address the prompt was dispatched to.
            delivery_id: The delivery attempt that produced the prompt, when known.
            state: What the prompt must now show.
            respondent: Display name (or id) of who decided, for terminal states.
            decided_at: When the state was reached (UTC).
            comment: Deciding comment (unused: Telegram cards are not replaced).

        Returns:
            ``False`` always: no Telegram card is edited here.
        """
        if state.is_terminal:
            key = (interaction_id, recipient)
            current = self._delivery_ids.get(key)
            if current is not None and current == delivery_id:
                self._delivery_ids.pop(key, None)
            # FEAT-1032: resolution releases a strict reason hold; soft prompts stay for late comments
            self._drop_comment(int(recipient), interaction_id, held_only=True)
        return False

    async def _handle_voice_reply(self, message: Message) -> None:
        """Handle voice/audio messages during HITL free-text interactions.

        When voice_config is set: downloads, transcribes, then routes to
        ``_finalize_text_response`` exactly like a typed reply.
        When voice_config is absent: informs the user to type instead.
        """
        chat_id = message.chat.id

        if chat_id not in self._awaiting_text:
            return

        if not self.voice_config or not self.voice_config.enabled:
            await message.reply(
                "🎙 Voice notes aren't supported for this interaction. "
                "Please type your response as text."
            )
            return

        # Extract file_id, duration, and choose a temporary file suffix
        if message.voice:
            file_id = message.voice.file_id
            duration = message.voice.duration or 0
            suffix = ".ogg"
        elif message.audio:
            file_id = message.audio.file_id
            duration = message.audio.duration or 0
            mt = (message.audio.mime_type or "").lower()
            if "ogg" in mt:
                suffix = ".ogg"
            elif "wav" in mt:
                suffix = ".wav"
            elif "m4a" in mt or "mp4" in mt:
                suffix = ".m4a"
            else:
                suffix = ".mp3"
        else:
            return

        if duration > self.voice_config.max_audio_duration_seconds:
            await message.reply(
                f"⏱ Audio too long ({duration}s). "
                f"Maximum is {self.voice_config.max_audio_duration_seconds}s."
            )
            return

        tmp_path: Optional[Path] = None
        try:
            file = await self.bot.get_file(file_id)
            if not file.file_path:
                await message.reply(
                    "⚠️ Couldn't download the voice note. "
                    "Please try a shorter recording or type your response."
                )
                return
            tg_ext = Path(file.file_path).suffix
            if tg_ext:
                suffix = tg_ext

            tmp = tempfile.NamedTemporaryFile(
                suffix=suffix, prefix="hitl_voice_", delete=False
            )
            await self.bot.download_file(file.file_path, tmp)
            tmp.close()
            tmp_path = Path(tmp.name)

            transcriber = self._get_transcriber()
            result = await transcriber.transcribe_file(
                tmp_path, language=self.voice_config.language
            )

            if not result.text.strip():
                await message.reply(
                    "❓ Sorry, I couldn't understand the voice note. "
                    "Please try again or type your response."
                )
                return

            if self.voice_config.show_transcription:
                safe = result.text.replace("_", "\\_").replace("*", "\\*")
                await message.answer(
                    f"🎙 _{safe}_", parse_mode="Markdown"
                )

            await self._finalize_text_response(message, result.text.strip())

        except HitlAuditUnavailable:
            # Retry feedback already went out: not a transcription error.
            raise
        except Exception as exc:
            self.logger.error(
                "Error transcribing HITL voice reply (chat %d): %s",
                chat_id,
                exc,
                exc_info=True,
            )
            await message.reply(
                "❌ Couldn't process the voice note. Please type your response."
            )
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError as exc:
                    self.logger.debug(
                        "Could not delete HITL temp file %s: %s", tmp_path, exc
                    )

    async def close(self) -> None:
        """Release transcriber resources (call on bot shutdown)."""
        if self._transcriber is not None:
            await self._transcriber.close()
            self._transcriber = None
        # Drop in-memory delivery mappings; durable provenance in Redis is
        # left untouched.
        self._delivery_ids.clear()

    # ─── User-initiated cancellation ──────────────────────────────────────

    async def _handle_cancel_command(self, message: "Message") -> None:
        """Cancel every pending interaction for this chat on /cancel."""
        chat_id = message.chat.id
        pending = set(self._pending_by_chat.get(chat_id, set()))

        if not pending:
            self._awaiting_text.pop(chat_id, None)
            # FEAT-1032: only a reason prompt is left — dismiss it; "/cancel" is never attached as a comment
            if self._live_comment(chat_id) is not None:
                self._awaiting_comment.pop(chat_id, None)
                await message.reply(_COMMENT_DISMISSED_TEXT)
            return  # Filter should prevent the empty case, but be defensive.

        cancelled = 0
        for interaction_id in pending:
            resolved = True
            if self._cancel_callback:
                try:
                    resolved = await self._cancel_callback(interaction_id, "slash_cancel")
                except HitlAuditUnavailable:
                    # Nothing was recorded: keep the prompt so /cancel can be retried.
                    try:
                        await message.reply(_CANCEL_RETRY_TEXT)
                    except Exception:  # noqa: BLE001
                        self.logger.exception("Failed to send retry feedback for %s", interaction_id)
                    raise
                except Exception:
                    self.logger.exception("cancel callback failed for %s", interaction_id)
                    resolved = False
            # Clears this interaction's card, awaiting-text marker and delivery.
            await self.cancel_interaction(interaction_id, str(chat_id))
            self._untrack_pending(chat_id, interaction_id)
            if resolved:
                cancelled += 1

        # FEAT-1032: any reason prompt still pending for this chat goes with the rest
        self._awaiting_comment.pop(chat_id, None)

        await message.reply(
            f"🛑 Cancelled {cancelled} pending interaction(s)."
        )

    async def _handle_callback_cancel(
        self,
        callback_query: "CallbackQuery",
        master_token: str,
        telegram_user_id: str,
    ) -> None:
        """Handle ✕ Cancel button on a multi-choice prompt (master token path)."""
        token_data = await self._get_token_data(master_token)
        if not token_data:
            await callback_query.answer("Session expired", show_alert=True)
            return
        if token_data.get("human_id") != telegram_user_id:
            await callback_query.answer("⛔ Not authorized", show_alert=True)
            return
        await self._cancel_by_interaction(
            callback_query,
            token_data["interaction_id"],
            token=master_token,
        )

    async def _cancel_by_interaction(
        self,
        callback_query: "CallbackQuery",
        interaction_id: str,
        *,
        token: Optional[str] = None,
    ) -> None:
        """Shared cancellation path used by per-interaction cancel tokens."""
        chat_id = callback_query.message.chat.id

        # Resolve with the manager first: report "cancelled" only once it is recorded.
        if self._cancel_callback:
            try:
                await self._cancel_callback(interaction_id, "button_cancel")
            except HitlAuditUnavailable:
                try:
                    await callback_query.answer(_CANCEL_RETRY_TEXT, show_alert=True)
                except Exception:  # noqa: BLE001
                    self.logger.exception("Failed to send retry feedback for %s", interaction_id)
                raise
            except Exception:
                self.logger.exception("cancel callback failed for %s", interaction_id)

        # Edit the original message to reflect the cancel
        try:
            await callback_query.message.edit_reply_markup(reply_markup=None)
            await callback_query.message.edit_text(
                (callback_query.message.text or "")
                + "\n\n🛑 _Cancelled by user._",
                parse_mode=self.parse_mode,
            )
        except Exception:
            pass

        await callback_query.answer("🛑 Cancelled")
        if token:
            await self._invalidate_token(token)

        # Clean up multi-choice in-memory state if applicable
        self._multi_selections.pop(token or "", None)

        # Clean up awaiting-text for this chat if it was the target
        if self._awaiting_text.get(chat_id) == interaction_id:
            self._awaiting_text.pop(chat_id, None)
            self._awaiting_delivery.pop(chat_id, None)

        self._drop_comment(chat_id, interaction_id)

        self._untrack_pending(chat_id, interaction_id)

    @staticmethod
    def _parse_form_response(text: str) -> Optional[Dict[str, str]]:
        """Try to parse a text reply as form field:value pairs.

        Accepts formats:
            field1: value1
            field2: value2
        """
        lines = text.strip().split("\n")
        result: Dict[str, str] = {}
        for line in lines:
            if ":" in line:
                key, _, val = line.partition(":")
                key = key.strip().lower().replace(" ", "_")
                val = val.strip()
                if key and val:
                    result[key] = val

        return result if result else None

    # ─── Token Management (Security) ─────────────────────────────────────

    async def _create_token(
        self,
        interaction_id: str,
        human_id: str,
        action: str,
        extra: Optional[dict] = None,
    ) -> str:
        """Create a secure, single-use callback token.

        The token is bound to a specific interaction + human + action.
        Stored in Redis with TTL for automatic cleanup.
        """
        token = secrets.token_urlsafe(16)
        data: Dict[str, Any] = {
            "interaction_id": interaction_id,
            "human_id": human_id,
            "action": action,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if extra:
            data["extra"] = extra
        delivery_id = self._delivery_ids.get((interaction_id, human_id))
        if delivery_id is not None:
            data["delivery_id"] = delivery_id

        await self.redis.set(
            f"hitl:token:{token}", json.dumps(data), ex=self.token_ttl
        )
        return token

    async def _validate_token(
        self, token: str, telegram_user_id: str
    ) -> Optional[dict]:
        """Validate a callback token and verify the respondent."""
        raw = await self.redis.get(f"hitl:token:{token}")
        if not raw:
            return None

        data = json.loads(raw)
        if data.get("human_id") != telegram_user_id:
            self.logger.warning(
                "Unauthorized callback: token belongs to %s, "
                "but received from %s",
                data.get("human_id"),
                telegram_user_id,
            )
            return None

        return data

    async def _get_token_data(self, token: str) -> Optional[dict]:
        """Get token data without identity validation."""
        raw = await self.redis.get(f"hitl:token:{token}")
        if not raw:
            return None
        return json.loads(raw)

    async def _invalidate_token(self, token: str) -> None:
        """Delete a used token."""
        await self.redis.delete(f"hitl:token:{token}")

    async def _tombstone_response_token(self, token: str, data: dict) -> None:
        """Retain authorized provenance while preventing a second decision."""
        data["consumed"] = True
        await self.redis.set(f"hitl:token:{token}", json.dumps(data), ex=self.token_ttl)

    # ─── Interaction Metadata (Redis) ─────────────────────────────────────

    async def _store_interaction_meta(
        self, interaction: HumanInteraction, recipient: str
    ) -> None:
        """Store interaction metadata for response handling."""
        self._delivery_ids[(interaction.interaction_id, recipient)] = interaction.delivery_id
        meta: Dict[str, Any] = {
            "type": interaction.interaction_type.value,
            "source_agent": interaction.source_agent,
            "target_humans": interaction.target_humans,
            "recipient": recipient,
            "delivery_id": interaction.delivery_id,
            "comment_mode": interaction.comment_mode,
            "comment_enforcement": interaction.comment_enforcement,
        }
        if interaction.options:
            meta["options"] = [o.model_dump() for o in interaction.options]
        if interaction.form_schema:
            meta["form_schema"] = interaction.form_schema

        await self.redis.set(
            f"hitl:meta:{interaction.interaction_id}",
            json.dumps(meta),
            ex=self.token_ttl,
        )

    async def _get_interaction_meta(
        self, interaction_id: str
    ) -> Optional[dict]:
        """Retrieve stored interaction metadata."""
        raw = await self.redis.get(f"hitl:meta:{interaction_id}")
        if not raw:
            return None
        return json.loads(raw)

    async def _comment_requirement_for(self, interaction_id: str, value: Any) -> str:
        """Return the comment requirement ('none' | 'optional' | 'required') for a decision.

        Rebuilds a minimal HumanInteraction from stored meta and calls comment_requirement.
        Returns 'none' on missing meta or validation error.
        """
        meta = await self._get_interaction_meta(interaction_id)
        if meta is None:
            return "none"
        try:
            # Rebuild minimal HumanInteraction for comment_requirement
            from ..models import InteractionType

            interaction = HumanInteraction(
                question="",
                interaction_type=InteractionType(meta.get("type", "approval")),
                options=[ChoiceOption(**o) for o in meta.get("options") or []],
                comment_mode=meta.get("comment_mode", "none"),
                comment_enforcement=meta.get("comment_enforcement", "soft"),
            )
            return comment_requirement(interaction, value)
        except Exception:
            self.logger.exception("Failed to compute comment requirement for %s", interaction_id)
            return "none"

    async def _is_strict(self, interaction_id: str) -> bool:
        """Return True if the interaction's comment_enforcement is 'strict'."""
        meta = await self._get_interaction_meta(interaction_id)
        if meta is None:
            return False
        return meta.get("comment_enforcement") == "strict"

    async def _store_message_id(
        self,
        interaction_id: str,
        chat_id: int,
        message_id: int,
        delivery_id: Optional[str] = None,
    ) -> None:
        """Store the Telegram message ID for later editing/cancellation."""
        await self.redis.set(
            f"hitl:msg:{interaction_id}:{chat_id}",
            str(message_id),
            ex=self.token_ttl,
        )
        await self.redis.set(
            f"hitl:msgmeta:{interaction_id}:{chat_id}",
            json.dumps(
                {
                    "message_id": message_id,
                    "delivery_id": delivery_id,
                }
            ),
            ex=self.token_ttl,
        )

    # ─── Message Formatting ───────────────────────────────────────────────

    def _format_message(self, interaction: HumanInteraction) -> str:
        """Format an interaction into a Telegram message."""
        source = (
            interaction.source_agent
            or interaction.source_flow
            or "Agent"
        )

        parts = [f"🤖 *{self._escape_md(source)}*\n"]

        if interaction.context:
            parts.append(f"_{self._escape_md(interaction.context)}_\n")

        parts.append(f"\n{self._escape_md(interaction.question)}")

        # Add options for choice types
        if (
            interaction.interaction_type
            in (InteractionType.SINGLE_CHOICE, InteractionType.MULTI_CHOICE)
            and interaction.options
        ):
            parts.append("\n")
            for opt in interaction.options:
                desc = f" — {opt.description}" if opt.description else ""
                parts.append(
                    f"  `{opt.key}` {self._escape_md(opt.label)}"
                    f"{self._escape_md(desc)}"
                )

        return "\n".join(parts)

    @staticmethod
    def _escape_md(text: str) -> str:
        """Escape special Markdown characters for Telegram."""
        if not text:
            return ""
        for char in (
            "_", "*", "[", "]", "(", ")", "~", "`", ">",
            "#", "+", "-", "=", "|", "{", "}", ".", "!",
        ):
            text = text.replace(char, f"\\{char}")
        return text


# Auto-register with ChannelRegistry on import
try:
    from parrot.human.channels import ChannelRegistry
    ChannelRegistry.register("telegram", TelegramHumanChannel)
except ImportError:
    pass  # ChannelRegistry not yet available (e.g. during install)
