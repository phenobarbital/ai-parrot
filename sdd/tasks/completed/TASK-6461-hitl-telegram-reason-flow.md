# TASK-6461: Telegram reason flow — prompt + Skip (soft amendment), strict hold, plain-text notice fallback

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6459
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 6**; AC20–AC22 and the Telegram half of AC29. Telegram inline keyboards cannot carry a
text input, so the reason is asked for **after** the tap:

- `soft` (default): the tap records the decision exactly as today; when the requirement is not `none` the
  bot sends a reason prompt with an inline **Skip** button. The reply is attached through the manager's
  `attach_comment` (registered by TASK-6459 `startup()` via `register_comment_handler`).
- `strict` + `required`: the tap **holds** the decision; decision + reason are submitted together when the
  reply arrives (§8 Q1). A restart loses the held decision → the interaction falls to its timeout
  (accepted, documented Known Shortcut).

Depends on TASK-6459: the soft path calls the `CommentCallback` that TASK-6459 wires
(`HumanInteractionManager.attach_comment`), and the strict path relies on the manager accepting
`HumanResponse(value, comment=...)` (normalization/enforcement in TASK-6459).

---

## Scope

**Ladder**: R7 · reuses `_awaiting_text` state machine (telegram.py:119), `_handle_callback` (:682), `_finalize_text_response` (:912), `_store_interaction_meta` (:1410), `send_notification` (:264) · est. 130 LOC

- Class attributes `comment_prompt_required`, `comment_prompt_optional`, `comment_skip_label`,
  `comment_recorded_ack` (English defaults, overridable like `render_reject_button`).
- Private `_PendingComment` dataclass and `self._awaiting_comment: Dict[int, _PendingComment]`,
  `self._comment_callback: Optional[CommentCallback]`.
- `register_comment_handler` override storing the callback.
- `_store_interaction_meta`: add `comment_mode` and `comment_enforcement` to the meta
  (options already serialize `comment` via `model_dump()`).
- `_handle_callback` yes/no & pick: compute the requirement from the stored meta; soft → submit as today,
  then prompt (Skip button, no ForceReply); strict+required → hold, prompt with ForceReply, no submit.
- Skip callback (`hitl:comment:skip`) clears the chat's awaiting-comment state; nothing attached.
- Text replies: a chat in `_awaiting_comment` is routed first (soft → callback; strict → submit held
  decision with `comment=text`); the message filter must also accept chats awaiting a comment.
- `send_notification`: on failure with a parse mode set, retry once with `parse_mode=None` (AC22).
- Write `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py`.

**NOT in scope**: manager logic (TASK-6459), Teams (TASK-6460), docs (TASK-6462), voice-note reasons
(the voice handler keeps routing only free-text interactions), persistence of `_awaiting_comment` across
restarts (Known Shortcut M6).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | reason prompt, Skip, strict hold, comment handler, meta, notice fallback |
| `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` | CREATE | unit tests (spec §4 M6 rows) |

---

## Codebase Contract (Anti-Hallucination)

Verified at `dev` @ `c2cca21c36`.

### Verified Imports
```python
# telegram.py already imports:
from .base import HumanChannel, ESCALATE_OPTION_KEY                       # telegram.py:33
from ..journal import HitlAuditUnavailable                                # :34
from ..models import (HumanInteraction, HumanResponse, InteractionType, ChoiceOption, PromptState)  # :35–41
from aiogram.types import (CallbackQuery, ContentType, InlineKeyboardMarkup, InlineKeyboardButton, Message, PollAnswer)  # :46–53 (inside try)
# ADD:
from dataclasses import dataclass                                         # stdlib
from .base import CommentCallback                                         # channels/base.py:52
from ..models import comment_requirement                                  # models.py:756
from aiogram.types import ForceReply                                      # aiogram v3 public type; add it inside the existing try-import block (telegram.py:43–57).
# NOTE: aiogram is NOT installed in the shared venv (`python -I -c "import aiogram"` → ModuleNotFoundError).
# Tests patch it the way test_telegram_reject_button.py:41–51 does (sys.modules MagicMocks + HAS_AIOGRAM=True).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/channels/base.py
CommentCallback = Callable[[str, str, str, str], Awaitable[bool]]   # line 52 — (interaction_id, respondent, response_id, comment)
async def register_comment_handler(self, callback: CommentCallback) -> None   # line 239 (default no-op)
# packages/ai-parrot/src/parrot/human/models.py
def comment_requirement(interaction: HumanInteraction, value: Any) -> OptionCommentMode   # line 756
class HumanInteraction:  question (required), interaction_type, options, comment_mode, comment_enforcement
class ChoiceOption: key, label, description, metadata, comment

# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
class TelegramHumanChannel(HumanChannel):                 # line ~63
    channel_type = "telegram"; render_reject_button = True   # line 85
    def __init__(self, bot, redis, token_ttl=86400, parse_mode="Markdown", voice_config=None)
        self._awaiting_text: Dict[int, str] = {}           # line 119
        self._awaiting_delivery: Dict[int, Optional[str]] = {}   # line 120
    def _register_handlers(self) -> None                    # line 145; text handler registered with
        #   F.chat.type == "private", F.text, self._awaiting_text_filter   (lines 170–174)
    def _awaiting_text_filter(self, message: "Message") -> bool   # line 191: `return message.chat.id in self._awaiting_text` (line 193)
    async def register_response_handler(self, callback) -> None   # line 201
    async def register_cancel_handler(self, callback) -> None     # line 208
    async def send_notification(self, recipient: str, message: str) -> bool   # line 264 (parse_mode=self.parse_mode)
    async def _handle_callback(self, callback_query: CallbackQuery) -> None   # line 682
        # parts = data.split(":", maxsplit=3) → token=parts[1], sub_action=parts[2] (lines 688–696)
        # sub-action shortcuts before token validation (toggle/done/user_cancel, lines 700–713)
        # token_data = await self._validate_token(token, telegram_user_id) (line 716)
        # `        if action in ("yes", "no"):` line 731; pick: line 734; HumanResponse(... response_id=str(callback_query.id),
        #   delivery_id=token_data.get("delivery_id"), metadata={"channel","chat_id","message_id"}) lines 741–754
        # `        if not await self._receive_response(response):` (4 occurrences: 756 873 953 1004 — edit ONLY line 756)
        # `        await callback_query.answer("✅ Response recorded.")` line 765; edit reply markup / text; tombstone; untrack
    async def _handle_text_reply(self, message: Message) -> None   # line 901 (`if message.chat.id not in self._awaiting_text:` line 907)
    async def _finalize_text_response(self, message: Message, text: str) -> None   # line 912
    def _superseded(self, chat_id, interaction_id, delivery_id) -> bool   # line 1026
    async def _receive_response(self, response: HumanResponse) -> bool    # line 1031 (HitlAuditUnavailable → retry msg, re-raise)
    async def _validate_token(...)                                        # line 1372
    async def _tombstone_response_token(self, token: str, data: dict) -> None   # line 1403
    async def _store_interaction_meta(self, interaction, recipient) -> None     # line 1410 (meta dict; "delivery_id": interaction.delivery_id, line 1420 — 2 occurrences in file: 621 and 1420)
    async def _get_interaction_meta(self, interaction_id) -> Optional[dict]     # line ~1434
```

### Does NOT Exist
- ~~any comment prompt / `_awaiting_comment` / `_comment_callback` in `telegram.py`~~ — this task adds them.
- ~~`comment_mode` in the `hitl:meta:<id>` Redis payload~~ — this task adds it.
- ~~a Telegram text input on inline keyboards~~ — the reason is always a follow-up message.
- ~~`HumanInteractionManager.attach_comment` called directly from the channel~~ — only through the stored
  `CommentCallback` (keeps the channel decoupled from the manager).
- ~~both an inline keyboard and ForceReply on one message~~ — Telegram allows one `reply_markup`; the soft
  prompt carries Skip only, the strict prompt ForceReply only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._handle_callback",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._handle_text_reply",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._store_interaction_meta",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel.send_notification",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._awaiting_text_filter",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel.register_comment_handler",
    "sym:packages/ai-parrot/src/parrot/human/models.py#comment_requirement"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Default behaviour unchanged**: `comment_mode="none"` (requirement `none`) → exactly today's flow, no
  extra message (existing `test_telegram_*` suites must stay green).
- The requirement is computed from the stored meta: rebuild a minimal `HumanInteraction(question="",
  interaction_type=InteractionType(meta["type"]), options=[ChoiceOption(**o) for o in meta.get("options") or []],
  comment_mode=meta.get("comment_mode", "none"), comment_enforcement=meta.get("comment_enforcement", "soft"))`
  and call `comment_requirement(...)` — never re-implement the truth table. Missing meta → `"none"`.
- **Soft**: the prompt is sent only after `_receive_response` succeeded and the token was tombstoned;
  remember `(interaction_id, respondent, response_id=str(callback_query.id))` — the deterministic receipt
  id the manager uses for `attach_comment`.
- **Strict hold**: do NOT call `_receive_response`, do NOT tombstone the token yet; keep the built
  `HumanResponse` (without comment), `token`, `token_data`, and the message for the later edit. On the
  reply: `response.comment = text`, then the same submit → ack → edit → tombstone → untrack sequence as
  the tap path. A `HitlCommentRequired` for an empty reply cannot happen (empty text is ignored and the
  prompt re-sent).
- `_awaiting_text_filter` must return True for chats in `_awaiting_comment` too, so aiogram routes the reply
  to this router instead of the agent wrapper; `_handle_text_reply` routes comment chats first.
  `_finalize_text_response` already returns early for chats not in `_awaiting_text` (voice path unaffected).
- Comments are free text: `send_notification` retries once with `parse_mode=None` on failure (AC22); the
  prompts themselves are sent with `parse_mode=None`.

---

## Implementation Blueprint

### Steps (in order)
1. Imports, `_PendingComment`, class attributes, `__init__` state, `register_comment_handler` — *why*: state
   every later step uses.
2. Meta: add `comment_mode` / `comment_enforcement` — *why*: the callback path only has the meta.
3. `_handle_callback`: Skip shortcut + requirement branch (soft prompt / strict hold) — *why*: AC20, AC21.
4. Filter + `_handle_text_reply` routing — *why*: replies must reach this router.
5. `send_notification` fallback — *why*: AC22.
6. Tests + validation.

### `telegram.py` (MODIFY) — module level, attributes, state
```python
# imports: add `from dataclasses import dataclass` with the stdlib imports (lines 24–29);
# `from .base import HumanChannel, ESCALATE_OPTION_KEY` (line 33) → also import CommentCallback;
# add `comment_requirement,` to the `from ..models import (` block; add `ForceReply,` to the aiogram.types try-block.

_COMMENT_SKIP_DATA = "hitl:comment:skip"


@dataclass
class _PendingComment:
    """A chat waiting for the reason of one decision (FEAT-996)."""

    interaction_id: str
    respondent: str
    response_id: str
    held: Optional[HumanResponse] = None   # strict: the decision not yet submitted
    token: Optional[str] = None            # strict: tombstoned only after the held submit
    token_data: Optional[dict] = None
    message: Any = None                    # strict: the original prompt message, edited after submit

# class attributes — occurrences: 1 (verified line 85) — AFTER `    render_reject_button = True`
    comment_prompt_required: str = "✍️ Please reply with the reason for your decision."
    comment_prompt_optional: str = "✍️ Reply with a comment, or tap Skip."
    comment_skip_label: str = "Skip"
    comment_recorded_ack: str = "✅ Comment recorded."

# __init__ — occurrences: 1 (verified line 120) — AFTER `        self._awaiting_delivery: Dict[int, Optional[str]] = {}`
        # Chats waiting for a decision's reason (FEAT-996): {chat_id: _PendingComment}. In-memory only.
        self._awaiting_comment: Dict[int, _PendingComment] = {}
        self._comment_callback: Optional[CommentCallback] = None

# register_comment_handler — insert BEFORE `    async def register_cancel_handler(` (line 208)
    async def register_comment_handler(self, callback: CommentCallback) -> None:
        """Store the manager's ``attach_comment`` (soft-mode late reasons)."""
        self._comment_callback = callback
```

### `telegram.py` (MODIFY) — meta
```python
# occurrences: 2 for `            "delivery_id": interaction.delivery_id,` (lines 621, 1420) — edit ONLY the one
# inside `_store_interaction_meta` (line 1420). AFTER it add:
            "comment_mode": interaction.comment_mode,
            "comment_enforcement": interaction.comment_enforcement,
```

### `telegram.py` (MODIFY) — `_handle_callback`
```python
# Skip shortcut: the anchor `        telegram_user_id = str(callback_query.from_user.id)` occurs 2 times
# (lines 697 and 838) — use ONLY the one inside `_handle_callback` (line 697, two lines below
#   `        sub_data = parts[3] if len(parts) > 3 else None`, line 695). Insert BELOW it, before the multi-choice shortcuts.
        if data == _COMMENT_SKIP_DATA:
            pending = self._awaiting_comment.get(callback_query.message.chat.id)
            if pending is not None and pending.held is None and pending.respondent == telegram_user_id:
                self._awaiting_comment.pop(callback_query.message.chat.id, None)
            await callback_query.answer()
            return

# requirement branch — after `response = HumanResponse(...)` is built (lines 741–754) and BEFORE
# `        if not await self._receive_response(response):` (the occurrence at line 756 ONLY):
        requirement = await self._comment_requirement_for(interaction_id, value)
        meta_strict = requirement == "required" and await self._is_strict(interaction_id)
        if meta_strict:
            # FILL IN: hold — self._awaiting_comment[chat_id] = _PendingComment(interaction_id, telegram_user_id,
            #   response.response_id, held=response, token=token, token_data=token_data, message=callback_query.message);
            #   await callback_query.answer(); send self.comment_prompt_required with reply_markup=ForceReply(),
            #   parse_mode=None; return — nothing submitted, token not tombstoned (AC21).
            return
# then, at the END of the soft path (after `_untrack_pending`), when requirement != "none":
        # FILL IN: self._awaiting_comment[chat_id] = _PendingComment(interaction_id, telegram_user_id, response.response_id);
        #   send comment_prompt_required/optional (by requirement) with InlineKeyboardMarkup([[InlineKeyboardButton(
        #   text=self.comment_skip_label, callback_data=_COMMENT_SKIP_DATA)]]), parse_mode=None (AC20).
```
Add two small private helpers next to `_get_interaction_meta`: `_comment_requirement_for(interaction_id,
value) -> str` (rebuild the minimal `HumanInteraction` from meta as described in Key Constraints; `"none"`
on missing meta or validation error) and `_is_strict(interaction_id) -> bool`
(`meta.get("comment_enforcement") == "strict"`). # FILL IN: they may share one meta read — bounded by
"no new public symbol" (AC28): keep them underscore-private.

### `telegram.py` (MODIFY) — filter + text routing
```python
# occurrences: 1 (verified line 193) — REPLACE `        return message.chat.id in self._awaiting_text` WITH
        return message.chat.id in self._awaiting_text or message.chat.id in self._awaiting_comment
# occurrences: 1 (verified line 907) — BEFORE `        if message.chat.id not in self._awaiting_text:` insert:
        pending = self._awaiting_comment.get(message.chat.id)
        if pending is not None and str(message.from_user.id) == pending.respondent:
            await self._finalize_comment(message, pending, (message.text or "").strip())
            return
```
```python
    async def _finalize_comment(self, message: "Message", pending: _PendingComment, text: str) -> None:
        """Deliver a reason reply: attach it (soft) or submit the held decision with it (strict)."""
        # FILL IN: empty text → re-send the prompt and keep the state.
        # soft (pending.held is None): ok = await self._comment_callback(pending.interaction_id, pending.respondent,
        #   pending.response_id, text) if a callback is registered; pop the state; reply comment_recorded_ack when ok.
        # strict: pending.held.comment = text; pop the state; `if not await self._receive_response(pending.held): return`;
        #   then the tap-path tail: ack message, edit the original message markup/text, tombstone pending.token with
        #   pending.token_data, untrack (mirror lines 765–788). Log, never raise, on Telegram edit errors.
```

### `telegram.py` (MODIFY) — `send_notification` (line 264)
```python
    async def send_notification(self, recipient: str, message: str) -> bool:
        """Send a simple text notification; ``False`` if Telegram did not accept it.

        Comments are free text and can break Markdown entity parsing: on failure with a parse mode set,
        retry once as plain text (FEAT-996 AC22).
        """
        try:
            await self.bot.send_message(chat_id=int(recipient), text=message, parse_mode=self.parse_mode)
        except Exception:
            if self.parse_mode is None:
                self.logger.exception("Failed to send notification to %s", recipient)
                return False
            # FILL IN: one retry with parse_mode=None; log + return False if it fails too.
        return True
```

### `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` (CREATE)
```python
"""FEAT-996 M6 — Telegram reason flow."""
import pytest

# FILL IN: build the channel with AsyncMock bot / fake redis as the existing Telegram HITL tests do
#   (read packages/ai-parrot/tests/human/channels/test_telegram_reject_button.py and
#   packages/ai-parrot-integrations/tests/test_telegram_integration.py first).
```

### FILL IN checklist
- [ ] `ForceReply` added to the aiogram try-import; tests mock aiogram (not installed)
- [ ] strict hold + later submit tail mirrors the tap path; AC21
- [ ] soft prompt after successful receipt, Skip clears; AC20
- [ ] empty reply re-prompts; `_finalize_comment` both branches
- [ ] `send_notification` single plain retry; AC22
- [ ] tests for every spec §4 M6 row

---

## Acceptance Criteria

- [ ] AC20 soft: tap records as today; prompt with Skip when requirement ≠ none; reply → comment handler with
      the tap's `response_id`; Skip → no handler call.
- [ ] AC21 strict + required: no submit until the reply; then exactly one `HumanResponse(value, comment=text)`.
- [ ] AC22 Markdown failure → one retry with `parse_mode=None`.
- [ ] AC29 the four `comment_*` strings are class attributes (overridable without code changes).
- [ ] Default (`comment_mode="none"`) flow unchanged; existing Telegram tests green.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_telegram_integration.py -q`
- `pytest packages/ai-parrot/tests/human/channels/test_telegram_reject_button.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_hitl_telegram_voice.py -q`

---

## Test Specification

Spec §4 M6 rows: `test_telegram_soft_prompt_then_attach`, `test_telegram_skip_clears_state`,
`test_telegram_strict_holds_decision`, `test_telegram_meta_includes_comment_mode`,
`test_telegram_notification_plain_fallback`, plus `test_telegram_none_mode_unchanged` and the integration
row `test_telegram_soft_amendment_end_to_end` (tap reject → decision recorded → reason reply →
`hitl.response.commented` + `commented` tier event, with a real `HumanInteractionManager` on the in-memory fixtures).

---

## Agent Instructions

Standard (see `sdd/templates/task.md`). Prefix pytest with
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src`.

---

## Completion Note


- Task: TASK-6461
- Feature: reject-reason-adaptive-card
- Implementation SHA: c0d32c98e6ef5e0bded986f88b9fe9480b5adabf
- Closed at (UTC): 2026-12-15T00:46:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 427s · Tokens: 2705106 in / 21418 out |
