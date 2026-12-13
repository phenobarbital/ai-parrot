---
id: FC-002
query_id: Q011
type: read
intent: "send_interaction + cancel_interaction: what is stored per sent card and how update_activity is driven proactively"
executed_at: 2026-12-08T17:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-002 — send_interaction stores one activity id per interaction; cancel_interaction already does a proactive update_activity

## Summary

`send_interaction(interaction, recipient)` renders the card, sends it through `ProactiveMessenger.send` (the callback returns `response.id` from `turn_context.send_activity`) and stores `(interaction_id → convref, activity_id, recipient)` in `SentActivityStore`. `cancel_interaction(interaction_id, recipient)` loads that single record, requires a cached convref for `recipient`, renders `render_disabled(interaction_id, reason="withdrawn")` and calls `turn_context.update_activity(Activity(id=sent["activity_id"], type=message, attachments=[card]))` inside a proactive turn; it deletes the record afterwards. The `reason` is hard-coded and `update_activity` failures are swallowed (method still returns `True`).

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 446-450
  symbol: `TeamsHumanChannel.send_interaction`
  excerpt: |
    async def send_interaction(
        self,
        interaction: HumanInteraction,
        recipient: str,
    ) -> bool:

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 480-489
  symbol: `TeamsHumanChannel.send_interaction`
  excerpt: |
    async def _build_activity(turn_context: TurnContext) -> Optional[str]:
        card_attachment = CardFactory.adaptive_card(card_dict)
        msg = MessageFactory.attachment(card_attachment)
        response = await turn_context.send_activity(msg)
        if response:
            return response.id
        return None

    try:
        act_id = await self._messenger.send(resolved, _build_activity)

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 516-522
  symbol: `TeamsHumanChannel.send_interaction`
  excerpt: |
    stored_act_id = act_id or ""
    await self._sent_store.set(
        interaction.interaction_id,
        convref,
        stored_act_id,
        recipient,
    )

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 597-601
  symbol: `TeamsHumanChannel.cancel_interaction`
  excerpt: |
    async def cancel_interaction(
        self,
        interaction_id: str,
        recipient: str,
    ) -> bool:

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 637-663
  symbol: `TeamsHumanChannel.cancel_interaction`
  excerpt: |
    disabled_card = self._renderer.render_disabled(
        interaction_id, reason="withdrawn"
    )

    async def _build_update(turn_context: TurnContext) -> Optional[str]:
        update = Activity(
            id=sent["activity_id"],
            type=ActivityTypes.message,
            attachments=[CardFactory.adaptive_card(disabled_card)],
        )
        try:
            await turn_context.update_activity(update)

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 704-711
  symbol: `_FakeResolvedUser`
  excerpt: |
    class _FakeResolvedUser:
        """Minimal duck-typed ResolvedTeamsUser for cancel_interaction."""

        def __init__(self, email: str) -> None:
            self.email = email
            self.aad_object_id = ""

## Notes

- `cancel_interaction` ignores `sent["recipient"]`: it uses the `recipient` argument for the convref and the single stored `activity_id`. With several recipients (FC-003, FC-007) the stored id belongs to the LAST recipient sent, so updating another recipient's conversation would target a foreign activity id.
- The update runs through `self._messenger.send(_FakeResolvedUser(email=recipient), _build_update)` (lines 658-661), i.e. the warm `continue_conversation` path (FC-003); the convref pre-check at lines 626-635 prevents a cold bootstrap.
- The stored convref inside the sent record is never used by `cancel_interaction` — it re-reads `_convref_store.get(recipient)`.
