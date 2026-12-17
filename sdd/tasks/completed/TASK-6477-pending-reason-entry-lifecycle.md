# TASK-6477: Pending reason entry — expiry, bound prompt, remove-after-success, reply routing

**Feature**: FEAT-1032 — Telegram HITL reason flow: keep, expire and release pending comment state
**Spec**: `sdd/specs/fixgroup-a0c627655385.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:e839a26328d7`

---

## Context

Implements spec §2 Overview items 1–4, 6 and 7 for `issue:e839a26328d7`. This is the first half of
Module 1. FEAT-996's Telegram reason flow keeps one `_PendingComment` per chat in
`TelegramHumanChannel._awaiting_comment`. Today it pops the entry before submitting, so a failed strict submit
loses the held decision. The entry never expires. Every Skip button clears whatever is pending. A pending reason
also swallows text meant for a concurrent free-text prompt. This task makes the entry expire, binds the Skip
button and the reply routing to the prompt the entry sent, and removes the entry only once its submit has an
outcome. The release points (`/cancel`, cancellation, terminal resolution) are TASK-6478.

---

## Scope

**Ladder**: R7 · reuses `_PendingComment` (telegram.py:69), `_receive_response` (telegram.py:1233), stdlib `time.monotonic` / `secrets.compare_digest` / `dataclasses.field` · est. ~70 LOC (of M1's ~110)

- Add `import time` and `field` to the `dataclasses` import.
- Add module constants `_COMMENT_PROMPT_INACTIVE_TEXT` and `_RESPONSE_RETRY_TEXT`. Make `_receive_response` use
  `_RESPONSE_RETRY_TEXT` in place of its identical inline literal.
- Append `prompt_message_id`, `skip_nonce` and `created_at` (all defaulted) to `_PendingComment`.
- Add the class attribute `comment_reply_ttl: float = 900.0`.
- Add `_live_comment(chat_id)` and `_send_comment_prompt(chat_id, pending, *, required)` exactly as in spec §3.
- Use `_live_comment` in `_awaiting_text_filter`, the Skip branch and `_handle_text_reply`.
- Route the three comment-prompt sends (strict hold, soft prompt, empty-text re-send) through `_send_comment_prompt`.
- Bind Skip to `pending.skip_nonce` (spec §2 item 6).
- In `_handle_text_reply`, route to the comment only when it is unambiguous (spec §2 item 7).
- In `_finalize_comment`, remove the entry only after the outcome, with the identity guard (spec §2 item 4).
- Update `TestSkipCallback::test_skip_clears_awaiting_comment` to send the nonce. Add the 12 unit tests listed under Test Specification.

**NOT in scope**: `_has_pending_filter`, `_drop_comment`, `_COMMENT_DISMISSED_TEXT`, `cancel_interaction`,
`_cancel_by_interaction`, `update_interaction`, `_handle_cancel_command` (TASK-6478). The wiki (TASK-6480).
`test_hitl_audit_channels.py` (TASK-6479). Any change to `parrot/human/manager.py` or `channels/base.py`.
Voice replies.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | Entry fields, TTL, `_live_comment`, `_send_comment_prompt`, bound Skip, routing, remove-after-success |
| `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` | MODIFY | Update the Skip test; add the lifecycle tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
import secrets  # verified: telegram.py:25
import tempfile  # verified: telegram.py:26
from dataclasses import dataclass  # verified: telegram.py:27 — becomes "from dataclasses import dataclass, field"
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set  # verified: telegram.py:30
from ..journal import HitlAuditUnavailable  # verified: telegram.py:35
# aiogram names already imported inside the try block (telegram.py:47-58): ForceReply, InlineKeyboardMarkup,
# InlineKeyboardButton, Message, CallbackQuery
# tests
from parrot.human.channels.telegram import TelegramHumanChannel, _PendingComment, _COMMENT_SKIP_DATA  # verified: packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py:29-33
from parrot.human.journal import HitlAuditUnavailable  # verified: packages/ai-parrot/src/parrot/human/journal.py:18 (RuntimeError subclass)
from parrot.human.models import HumanResponse, InteractionType  # verified: packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py:34-39
```

### Existing Signatures to Use
```python
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
_COMMENT_SKIP_DATA = "hitl:comment:skip"  # line 45
_CANCEL_RETRY_TEXT = "⚠️ Cancellation not recorded. Please try again."  # line 65
@dataclass
class _PendingComment:  # line 69
    interaction_id: str; respondent: str; response_id: str
    held: Optional[HumanResponse] = None; token: Optional[str] = None; token_data: Optional[dict] = None
    message: Any = None  # line 78 — last field today
class TelegramHumanChannel(HumanChannel):
    comment_prompt_required: str  # line 106
    comment_prompt_optional: str  # line 107
    comment_skip_label: str  # line 108
    comment_recorded_ack: str = "✅ Comment recorded."  # line 109
    self._awaiting_text: Dict[int, str]  # line 143
    self._awaiting_comment: Dict[int, _PendingComment]  # line 148
    self._comment_callback: Optional[CommentCallback]  # line 149 — (interaction_id, respondent, response_id, comment) -> bool
    def _awaiting_text_filter(self, message: "Message") -> bool:  # line 219
    def _has_pending_filter(self, message: "Message") -> bool:  # line 223 (unchanged here)
    async def _handle_callback(self, callback_query: CallbackQuery) -> None:  # line 727; Skip branch line 745
    async def _handle_text_reply(self, message: Message) -> None:  # line 1014
    async def _finalize_text_response(self, message: Message, text: str) -> None:  # line 1034
    async def _finalize_comment(self, message: "Message", pending: _PendingComment, text: str) -> None:  # line 1087
    def _untrack_pending(self, chat_id: int, interaction_id: str) -> None:  # line 165
    def _superseded(self, chat_id: int, interaction_id: str, delivery_id: Optional[str]) -> bool:  # line 1228
    async def _receive_response(self, response: HumanResponse) -> bool:  # line 1233 — False when no callback; re-raises HitlAuditUnavailable after the retry notice (literal at line 1253)
    async def _tombstone_response_token(self, token: str, data: dict) -> None:  # line 1607
```

### Does NOT Exist
- ~~`TelegramHumanChannel._live_comment` / `._send_comment_prompt` / `.comment_reply_ttl`~~ — created here
- ~~`_PendingComment.skip_nonce` / `.prompt_message_id` / `.created_at` / `.expires_at`~~ — the first three are created here; `expires_at` is never created
- ~~`TelegramHumanChannel._drop_comment`~~ — created by TASK-6478, not here
- ~~`_COMMENT_DISMISSED_TEXT`~~ — created by TASK-6478
- ~~`HumanChannel.clear_comment()`~~ — no base-channel hook exists; do not add one
- ~~`import time` in telegram.py~~ — absent today (added here)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#_PendingComment",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._awaiting_text_filter",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._handle_callback",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._handle_text_reply",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._finalize_comment",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel._receive_response"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Identity guard**: every removal in `_finalize_comment` checks `self._awaiting_comment.get(chat_id) is pending`.
  `_receive_response` awaits the manager, and a newer hold may be installed meanwhile (spec §7).
- Never swallow `HitlAuditUnavailable`. It propagates after user feedback (existing contract).
- Prompt texts, `parse_mode=None` and the markup kinds are unchanged (AC12). Only the Skip `callback_data` gains
  `:<nonce>` (29 bytes; Telegram caps `callback_data` at 64).
- The soft empty-text re-send keeps today's optional prompt and Skip button (`required=False`), even when the
  soft requirement was `required` (spec Non-Goals).
- Logging only via `self.logger`.

### References in Codebase
- `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:105-109` — overridable class-attribute pattern followed by `comment_reply_ttl`
- `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:65` — module-constant pattern for fixed user-facing strings

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports, constants, dataclass fields and the class attribute (blocks A–D). *Why*: every later
   block reads `created_at`, `skip_nonce`, `prompt_message_id` or `comment_reply_ttl`.
2. Replace `_awaiting_text_filter` and insert `_live_comment` + `_send_comment_prompt` after `_has_pending_filter`
   (block E). *Why*: `_live_comment` is the only read path that enforces expiry (spec §2 item 3).
3. Replace the Skip branch (block F) and the two prompt sends in `_handle_callback` (blocks G, H). *Why*: the
   prompt must record its message id, and Skip must check the nonce (AC10, AC12).
4. Rewrite the routing head of `_handle_text_reply` (block I). *Why*: AC11.
5. Rewrite `_finalize_comment` from the empty-text branch to the end of the strict submit (block J), and switch the
   `_receive_response` literal to the constant (block K). *Why*: AC1–AC4.
6. Update the Skip test and add the lifecycle tests (block L). Then run the Validation Commands.

### `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` (MODIFY) — block A, imports
```python
# occurrences: 1 (verified: grep -c 'from dataclasses import dataclass' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the two lines "import tempfile" / "from dataclasses import dataclass" (verified: telegram.py:26-27) with:
import tempfile
import time
from dataclasses import dataclass, field
```

### block B, constants
```python
# occurrences: 1 (verified: grep -c '_CANCEL_RETRY_TEXT = "⚠️ Cancellation not recorded. Please try again."' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# AFTER — insert below that line (verified: telegram.py:65)
_COMMENT_PROMPT_INACTIVE_TEXT = "⌛ This prompt is no longer active."
_RESPONSE_RETRY_TEXT = "⚠️ Response not recorded. Please try again."
```

### block C, `_PendingComment` fields
```python
# occurrences: 1 (verified: grep -c 'message: Any = None  # strict: the original prompt message, edited after submit' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# AFTER — insert below that line (verified: telegram.py:78), inside the dataclass
    prompt_message_id: Optional[int] = None  # the reason prompt this entry waits on (reply routing, FEAT-1032)
    skip_nonce: str = field(default_factory=lambda: secrets.token_urlsafe(8))  # binds the Skip button to this entry
    created_at: float = field(default_factory=time.monotonic)  # expiry clock, compared with comment_reply_ttl
```
**Why**: all three are defaulted, so every existing `_PendingComment(...)` call (code and tests) still works.

### block D, class attribute
```python
# occurrences: 1 (verified: grep -c 'comment_recorded_ack: str = "✅ Comment recorded."' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# AFTER — insert below that line (verified: telegram.py:109)
    # Seconds a reason prompt (soft) or a held decision (strict) stays live (FEAT-1032).
    comment_reply_ttl: float = 900.0
```

### block E, filter + helpers
```python
# occurrences: 1 (verified: grep -c 'def _awaiting_text_filter(self, message: "Message") -> bool:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE _awaiting_text_filter (verified: telegram.py:219-221):
    def _awaiting_text_filter(self, message: "Message") -> bool:
        """Filter: only handle the message when we're awaiting a reply here."""
        chat_id = message.chat.id
        return chat_id in self._awaiting_text or self._live_comment(chat_id) is not None

# occurrences: 1 (verified: grep -c '# ─── HumanChannel interface' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# BEFORE — insert above the "# ─── HumanChannel interface ───" banner (verified: telegram.py:227), after _has_pending_filter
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
```
**Why**: the spec's §3 Interface Skeleton fixes both signatures. `_send_comment_prompt` replaces three inline sends,
so `prompt_message_id` is recorded on every path (AC12).

### block F, bound Skip (inside `_handle_callback`)
```python
# occurrences: 1 (verified: grep -c 'if data == _COMMENT_SKIP_DATA:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the whole Skip branch (verified: telegram.py:744-750) with:
        # ── Skip button for comment prompt (FEAT-996), bound to its prompt by nonce (FEAT-1032) ──
        if data == _COMMENT_SKIP_DATA or data.startswith(_COMMENT_SKIP_DATA + ":"):
            skip_chat = callback_query.message.chat.id
            nonce = data[len(_COMMENT_SKIP_DATA) + 1:]
            pending = self._live_comment(skip_chat)
            # FILL IN: matched = pending is not None and pending.held is None and pending.respondent == telegram_user_id
            #   and bool(nonce) and secrets.compare_digest(nonce, pending.skip_nonce) — bounded by AC10
            if matched:
                self._awaiting_comment.pop(skip_chat, None)
                await callback_query.answer()
            else:
                await callback_query.answer(_COMMENT_PROMPT_INACTIVE_TEXT)
            return
```

### block G, strict hold (inside `_handle_callback`)
```python
# occurrences: 2 for the bare line 'self._awaiting_comment[chat_id] = _PendingComment(' — disambiguated by the line above it,
#   'if requirement == "required" and is_strict:' (verified: telegram.py:814, occurrences 1)
# REPLACE telegram.py:814-836 (the strict branch up to and including its return) with:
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
```

### block H, soft prompt (end of `_handle_callback`)
```python
# disambiguated by 'if requirement != "none":' (verified: telegram.py:866, occurrences 1)
# REPLACE telegram.py:866-895 (the soft prompt block, to the end of _handle_callback) with:
        if requirement != "none":
            pending = _PendingComment(
                interaction_id=interaction_id,
                respondent=telegram_user_id,
                response_id=str(callback_query.id),
            )
            self._awaiting_comment[chat_id] = pending
            await self._send_comment_prompt(chat_id, pending, required=requirement == "required")
```

### block I, routing (`_handle_text_reply`)
```python
# occurrences: 1 (verified: grep -c 'async def _handle_text_reply(self, message: Message) -> None:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the body after the docstring (verified: telegram.py:1020-1032) with:
        chat_id = message.chat.id
        telegram_user_id = str(message.from_user.id)

        # FEAT-996: route reason replies first, only when unambiguous (FEAT-1032)
        pending = self._live_comment(chat_id)
        if pending is not None and telegram_user_id == pending.respondent:
            reply_to = getattr(message, "reply_to_message", None)
            # FILL IN: to_comment = chat_id not in self._awaiting_text or (reply_to is not None
            #   and pending.prompt_message_id is not None and reply_to.message_id == pending.prompt_message_id)
            #   — bounded by AC11 (an open free-text prompt wins unless the reply quotes the reason prompt)
            if to_comment:
                await self._finalize_comment(message, pending, (message.text or "").strip())
                return

        if chat_id not in self._awaiting_text:
            return  # Not waiting for input from this chat — ignore

        await self._finalize_text_response(message, message.text.strip())
```

### block J, `_finalize_comment`
```python
# occurrences: 1 (verified: grep -c 'async def _finalize_comment(self, message: "Message", pending: _PendingComment, text: str) -> None:' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE the body from "chat_id = message.chat.id" through the strict
# "if not await self._receive_response(pending.held): return" (verified: telegram.py:1089-1145).
# Keep the strict success tail that follows (ack, edit the original, tombstone, untrack), dedented one level:
# the old "else:" around the strict branch is gone.
        chat_id = message.chat.id

        def _release() -> None:
            # Identity guard: never remove a newer entry installed while we awaited (spec §7).
            if self._awaiting_comment.get(chat_id) is pending:
                del self._awaiting_comment[chat_id]

        # Empty text: re-send the prompt and keep the state
        if not text:
            await self._send_comment_prompt(chat_id, pending, required=pending.held is not None)
            return

        if pending.held is None:
            # Soft mode: attach the comment via the callback
            if self._comment_callback is None:
                _release()
                await message.reply("⚠️ Comment handler not available.")
                return
            try:
                ok = await self._comment_callback(pending.interaction_id, pending.respondent, pending.response_id, text)
            except Exception:
                # Keep the entry: the reply promises a retry (AC4).
                self.logger.exception("Failed to attach comment for %s", pending.interaction_id)
                await message.reply("⚠️ Could not record comment. Please try again.")
                return
            _release()
            if ok:
                await message.reply(self.comment_recorded_ack)
            else:
                await message.reply("⚠️ Could not record comment. It may have expired.")
            return

        # Strict mode: submit the held decision with the comment
        pending.held.comment = text
        try:
            recorded = await self._receive_response(pending.held)
        except HitlAuditUnavailable:
            raise  # keep the hold: _receive_response already sent the retry notice (AC1)
        except Exception:
            # FILL IN: _release() then re-raise — an unexpected failure cannot be retried (AC3)
            raise
        if not recorded:
            # FILL IN: keep the hold and await message.reply(_RESPONSE_RETRY_TEXT) (AC2)
            return
        _release()
        # existing strict success tail continues here unchanged (ack, edit original, tombstone, untrack)
```
**Why**: spec §2 item 4. The pop moves from before the submit (old line 1120) to after its outcome. A strict
`HitlAuditUnavailable` or a `False` receipt keeps the hold, so the human's next reply retries the same decision.

### block K, `_receive_response` literal
```python
# occurrences: 1 (verified: grep -c 'text="⚠️ Response not recorded. Please try again.",' packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py)
# REPLACE that line (verified: telegram.py:1253) with:
                        text=_RESPONSE_RETRY_TEXT,
```

### `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` (MODIFY) — block L
```python
# 'mock_callback_query.data = _COMMENT_SKIP_DATA' occurs twice (verified: grep -c); change ONLY the one inside
# test_skip_clears_awaiting_comment (verified: packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py:300) to:
        mock_callback_query.data = f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}"
# Extend the telegram import (verified: packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py:29-33) with _COMMENT_PROMPT_INACTIVE_TEXT and _RESPONSE_RETRY_TEXT;
# add "import time" and "from parrot.human.journal import HitlAuditUnavailable" to the imports.

# APPEND at the end of the file:
class TestPendingCommentLifecycle:
    """FEAT-1032 — keep, expire and bind the pending reason entry."""

    @pytest.mark.asyncio
    async def test_strict_audit_failure_keeps_hold(self, channel, mock_message):
        # FILL IN: strict pending in channel._awaiting_comment[12345]; channel._response_callback raises
        #   HitlAuditUnavailable("journal down"); pytest.raises(HitlAuditUnavailable); entry still present (AC1)
        pass

    # FILL IN: the other 11 tests of the Test Specification table below, one method each
```
**Why**: the bare-constant Skip tap is now "no longer active" by design (AC10), so the existing positive test has to
send the entry's nonce.

### FILL IN checklist
- [ ] `_handle_callback` Skip branch — the `matched` predicate; bounded by AC10
- [ ] `_handle_text_reply` — the `to_comment` predicate; bounded by AC11
- [ ] `_finalize_comment` — release-then-raise on an unexpected exception; bounded by AC3
- [ ] `_finalize_comment` — keep the hold and reply `_RESPONSE_RETRY_TEXT` on a `False` receipt; bounded by AC2
- [ ] Test bodies for the 12 new tests; set `mock_message.reply_to_message` explicitly in the routing tests (it is a MagicMock otherwise)

---

## Acceptance Criteria

- [ ] Spec AC1–AC5 and AC10–AC12 hold, each shown by a test below
- [ ] Existing tests in `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` still pass, with only `test_skip_clears_awaiting_comment` updated
- [ ] No linting errors: `ruff check packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py`
- [ ] No class symbol beyond the spec's §3 skeleton (`_finalize_comment`'s local `_release` closure is not one)

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_hitl_telegram_voice.py -q`

---

## Test Specification

| Test (class `TestPendingCommentLifecycle`) | AC | Setup → expectation |
|---|---|---|
| `test_strict_audit_failure_keeps_hold` | AC1 | response callback raises `HitlAuditUnavailable` → raises; entry kept |
| `test_strict_unrecorded_keeps_hold` | AC2 | `_response_callback = None` → entry kept; `message.reply` called with `_RESPONSE_RETRY_TEXT` |
| `test_strict_unexpected_error_drops_hold` | AC3 | response callback raises `RuntimeError` → raises; entry removed |
| `test_strict_success_keeps_newer_hold` | AC3 | the response callback installs a new `_PendingComment` for 12345 → afterwards that newer entry is still present |
| `test_soft_callback_error_keeps_pending` | AC4 | `_comment_callback` raises → entry kept; reply contains "Please try again" |
| `test_expired_entry_falls_through` | AC5 | `pending.created_at = time.monotonic() - channel.comment_reply_ttl - 1` → `_awaiting_text_filter` False; entry removed |
| `test_live_entry_within_ttl_kept` | AC5 | fresh entry → filter True; entry kept |
| `test_skip_with_matching_nonce_clears` | AC10 | data `f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}"` → entry removed |
| `test_skip_with_wrong_or_missing_nonce_keeps_pending` | AC10 | wrong nonce, then bare `_COMMENT_SKIP_DATA` → entry kept; `answer` called with `_COMMENT_PROMPT_INACTIVE_TEXT` |
| `test_text_goes_to_free_text_when_not_replying_to_comment_prompt` | AC11 | soft entry + `_awaiting_text[12345] = "free_1"`, `reply_to_message = None`, `_response_callback` AsyncMock, `_get_interaction_meta` patched to None → the callback receives a response for `free_1`; entry kept |
| `test_reply_to_comment_prompt_goes_to_comment` | AC11 | same, `pending.prompt_message_id = 555` and `reply_to_message.message_id = 555` → comment callback called; response callback not called |
| `test_comment_prompt_records_message_id` | AC12 | `bot.send_message.return_value = MagicMock(message_id=555)` → `pending.prompt_message_id == 555`; the `InlineKeyboardButton` mock was called with `callback_data=f"{_COMMENT_SKIP_DATA}:{pending.skip_nonce}"` |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug fixgroup-a0c627655385 --feature-id FEAT-1032`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/fixgroup-a0c627655385.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/fixgroup-a0c627655385.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=<wt>/packages/ai-parrot-integrations/src:<wt>/packages/ai-parrot/src` (the shared venv imports the main checkout otherwise)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6477 fixgroup-a0c627655385 verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6477
- Feature: fixgroup-a0c627655385
- Implementation SHA: 389cb8ef57f18f0542332386fa8df43b57aaa454
- Closed at (UTC): 2026-12-15T02:11:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 244.9s · Tokens: 1703856 in / 10845 out |
