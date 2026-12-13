---
id: FC-001
query_id: Q010
type: read
intent: "on_turn: how a card submit becomes a HumanResponse, what is replied, whether the callback result is used"
executed_at: 2026-12-08T17:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — on_turn forwards the submit and replies with plain text; the clicked card is never touched

## Summary

`TeamsHumanChannel.on_turn` only handles `ActivityTypes.message` activities whose `activity.value` has `hitl: True`. It builds a `HumanResponse` (respondent = BF-validated AAD object id) and awaits `self._response_callback(human_response)` **discarding its result** (the callback type returns `None`). It then always sends a separate text message: "Respuesta registrada." or, when a `hitl:result:{id}` tombstone exists, a Spanish "already expired/resolved" text. `activity.reply_to_id` is not read anywhere and no `update_activity` happens in this turn.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 257-257
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    async def on_turn(self, turn_context: TurnContext) -> None:

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 290-296
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    # Only process message-type activities with HITL value payloads.
    if activity.type != ActivityTypes.message:
        return

    value = activity.value or {}
    if not isinstance(value, dict) or not value.get("hitl"):
        return

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 307-332
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    tombstone_key = f"{_TOMBSTONE_PREFIX}{interaction_id}"
    ...
    raw_delivery_id = value.get("delivery_id")
    delivery_id = raw_delivery_id if isinstance(raw_delivery_id, str) and raw_delivery_id else None

    if tombstone and delivery_id is None:
        await turn_context.send_activity(
            "Esta solicitud ya ha vencido o fue resuelta. " "No se registrará esta respuesta."
        )
        return

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 353-367
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    if self._response_callback is not None:
        await self._response_callback(human_response)
    else:
        ...
        return

    if tombstone:
        await turn_context.send_activity(
            "Esta solicitud ya ha vencido o fue resuelta. " "La respuesta se registró como tardía."
        )
    else:
        await turn_context.send_activity("Respuesta registrada.")

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 74-74
  symbol: `_TOMBSTONE_PREFIX`
  excerpt: |
    _TOMBSTONE_PREFIX = "hitl:result:"

## Notes

- `reply_to_id` has zero occurrences under `packages/ai-parrot-integrations/src/parrot` (grep, see FC-010).
- "Respuesta registrada." is sent even when the manager silently ignored the response (duplicate, stale tier, wrong recipient, incompatible type — see FC-007): the channel has no accept/ignore signal.
- The tombstone is read BEFORE the callback, so the first accepted click of a race still gets "Respuesta registrada." while a second click gets the "tardía" text.
- An Escalate click (`value == ESCALATE_OPTION_KEY`) goes through the same path; the clicker's card also stays live.
