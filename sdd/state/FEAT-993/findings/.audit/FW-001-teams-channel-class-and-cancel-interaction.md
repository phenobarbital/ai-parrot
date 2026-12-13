---
id: FW-001
query_id: Q001
type: wiki_page
intent: "API outline of the Teams HITL channel class; how cancel_interaction swaps a card for a disabled one today (Q001 + Q002)"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-001 — TeamsHumanChannel outline and cancel_interaction (wiki pages)

## Summary

The wiki indexes `TeamsHumanChannel` (teams.py L77-701) with `channel_type = "teams"`, a `_response_callback` and a `_cancel_callback`, a `ConversationReferenceStore` and a `_sent_store`. `cancel_interaction(interaction_id, recipient) -> bool` (L597-677) reads ONE record with `self._sent_store.get(interaction_id)` (keyed by interaction only, not by recipient), requires an existing ConversationReference for the recipient (returns False otherwise, never bootstraps), renders `self._renderer.render_disabled(interaction_id, reason="withdrawn")` and sends an `Activity(id=sent["activity_id"], type=message, attachments=[adaptive_card])` update inside a proactive turn. It is idempotent (False when no sent record).

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 77-701
  symbol: `TeamsHumanChannel`
  wiki_page_id: `sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel`
  excerpt: |
    channel_type = "teams"
    render_reject_button = True
    # Response + cancel callbacks registered by the manager.
    self._response_callback: Optional[ResponseCallback] = None
    self._cancel_callback: Optional[CancelCallback] = None

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 597-677
  symbol: `TeamsHumanChannel.cancel_interaction`
  wiki_page_id: `sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.cancel_interaction`
  excerpt: |
    sent = await self._sent_store.get(interaction_id)
    if sent is None:
        return False
    existing_convref = await self._convref_store.get(recipient)
    ...
    disabled_card = self._renderer.render_disabled(interaction_id, reason="withdrawn")
    update = Activity(id=sent["activity_id"], type=ActivityTypes.message,
                      attachments=[CardFactory.adaptive_card(disabled_card)])

## Notes

Wiki excerpts are truncated; line-level detail of on_turn / send_interaction belongs to the codebase lane.
[cross-lane: type=read, intent=confirm the wiki line ranges L77-701 / L597-677 of teams.py still match the file on origin/dev]
