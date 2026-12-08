---
id: FC-003
query_id: Q012
type: grep
intent: "Find SentActivityStore definition, key shape and every use"
executed_at: 2026-12-08T17:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — SentActivityStore is keyed by interaction_id only (one record per interaction)

## Summary

`SentActivityStore` lives in `msteams/proactive.py`. Key `hitl:teams:sent:{interaction_id}` → JSON `{conversation_reference, activity_id, recipient}`, TTL 7 days, API `set/get/delete(interaction_id)`. There is no per-recipient or per-delivery dimension: a second `set` for the same interaction overwrites the first. Its only user is `TeamsHumanChannel` (`_sent_store`, constructed at `teams.py:128`). `ProactiveMessenger.send` picks the warm path (`adapter.continue_conversation(ref, callback, app_id)`) when a convref is cached for `recipient.email`, else a cold `create_conversation`.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 158-166
  symbol: `SentActivityStore`
  excerpt: |
    _SENT_PREFIX = "hitl:teams:sent:"
    _DEFAULT_SENT_TTL = 86_400 * 7  # 7 days (interactions expire well before this)


    class SentActivityStore:
        """Redis-backed map of sent HITL activities.

        Keys: ``hitl:teams:sent:{interaction_id}`` → JSON dict with
        ``{conversation_reference, activity_id, recipient}``.

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 182-191
  symbol: `SentActivityStore.set`
  excerpt: |
    def _key(self, interaction_id: str) -> str:
        return f"{_SENT_PREFIX}{interaction_id}"

    async def set(
        self,
        interaction_id: str,
        conversation_reference: ConversationReference,
        activity_id: str,
        recipient: str,
    ) -> None:

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 214-214
  symbol: `SentActivityStore.get`
  excerpt: |
    async def get(self, interaction_id: str) -> Optional[Dict[str, Any]]:

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 239-239
  symbol: `SentActivityStore.delete`
  excerpt: |
    async def delete(self, interaction_id: str) -> None:

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 290-320
  symbol: `ProactiveMessenger.send`
  excerpt: |
    async def send(
        self,
        recipient: ResolvedTeamsUser,
        build_activity: Callable[[TurnContext], Awaitable[Optional[str]]],
    ) -> str:
        ...
        cached_ref = await self._convref_store.get(recipient.email)

        if cached_ref is not None:
            return await self._warm_send(cached_ref, recipient, build_activity)

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  lines: 370-373
  symbol: `ProactiveMessenger._warm_send`
  excerpt: |
    try:
        await self._adapter.continue_conversation(
            ref, _callback, self._app_id
        )

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 128-128
  symbol: `TeamsHumanChannel.__init__`
  excerpt: |
    self._sent_store = SentActivityStore(redis)

## Notes

- The manager dispatches the same `interaction_id` to every `target_humans` entry (FC-007), so with N recipients only the last successfully stored card is addressable; the other N-1 cards cannot be updated.
- Every card already carries a unique per-recipient `delivery_id` in its submit data (FC-004, FC-007) — a ready-made secondary key.
- `ConversationReferenceStore` key is `hitl:teams:convref:{email}` (lines 69, 93-94), TTL 30 days.
