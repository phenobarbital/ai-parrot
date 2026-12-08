---
id: FC-011
query_id: Q021
type: grep
intent: "Pattern parity: how the Telegram and web channels edit/withdraw the prompt after a response or cancel"
executed_at: 2026-12-08T17:11:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-011 — Telegram edits the clicked prompt in the same turn after durable receipt; web only pushes a cancel payload

## Summary

Telegram's callback handler awaits `self._receive_response(response)` and then, in the same update, removes the inline keyboard and appends "✅ _Response recorded._" to the ORIGINAL message (`edit_reply_markup(reply_markup=None)` + `edit_text`); edit failures are swallowed. The same keyboard removal appears in two more handlers. `_receive_response` returns `True` whenever a callback is registered — it does not reflect the manager's accept/ignore verdict either. Telegram tracks the sent message per recipient (`hitl:msg:{interaction_id}:{recipient}`), which `cancel_interaction` uses. The web channel's `cancel_interaction` publishes a `hitl:cancel` WebSocket payload.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
  lines: 747-766
  symbol: `_receive_response`
  excerpt: |
    if not await self._receive_response(response):
        return
    ...
    await callback_query.answer("✅ Response recorded.")

    # Update the prompt only after durable receipt succeeds.
    try:
        await callback_query.message.edit_reply_markup(reply_markup=None)
        await callback_query.message.edit_text(
            callback_query.message.text + "\n\n✅ _Response recorded._",

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
  lines: 1022-1031
  symbol: `_receive_response`
  excerpt: |
    async def _receive_response(self, response: HumanResponse) -> bool:
        """Await durable response receipt before mutating delivery state."""
        if self._response_callback is None:
            ...
            return False
        await self._response_callback(response)
        return True

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
  lines: 274-304
  symbol: `cancel_interaction`
  excerpt: |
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

- path: `packages/ai-parrot/src/parrot/human/channels/web.py`
  lines: 130-149
  symbol: `WebHumanChannel.cancel_interaction`
  excerpt: |
    payload: Dict[str, Any] = {
        "type": "hitl:cancel",
        "interaction_id": interaction_id,
        "reason": "interaction_cancelled",
    }

## Notes

- Other `edit_reply_markup(reply_markup=None)` sites: `telegram.py:876`, `telegram.py:1208`. Per-recipient key is also written at `telegram.py:1371`.
- Precedent for the proposal: (1) in-turn edit of the clicked prompt after the callback returns; (2) per-recipient sent-message key `{interaction_id}:{recipient}`. Telegram does NOT update other recipients' prompts on resolve either — the multi-recipient gap is cross-channel, driven by the manager never calling `cancel_interaction` (FC-005).
- The class name `WebHumanChannel` is taken from the log message at `web.py:125-127` ("WebHumanChannel: sending notification…").
