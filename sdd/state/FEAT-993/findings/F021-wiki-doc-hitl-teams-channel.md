---
id: F021
query_id: Q005
type: read
intent: "Documented design of the Teams HITL channel (sent-activity store, cancel, known gaps)"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F021 — wiki/integrations/hitl-teams-channel.md: what the docs promise about card update

## Summary

The guide (FEAT-205) documents only ONE card-update path: `cancel_interaction(interaction_id, recipient)` "replaces the live card with a disabled 'expired' card via update_activity" (idempotent). Nothing is documented for updating a card after an accepted response, an escalation, a timeout or exhaustion. The sent-activity map is documented as one key per interaction — `hitl:teams:sent:{interaction_id}` → `{conversation_reference, activity_id, recipient}`, 7-day TTL hard-coded in `SentActivityStore` — so a second recipient of the same interaction overwrites the first. Cards use `Action.Submit` (payload `{"hitl": true, "interaction_id": ...}`); the Escalate button title is the Spanish "↑ Escalar"; the late-reply behaviour is documented as an in-thread ack "solicitud ya expirada" relying on the manager tombstone `hitl:result:{interaction_id}`.

## Citations

- path: `wiki/integrations/hitl-teams-channel.md`
  lines: 67-72
  symbol: `Redis keys`
  excerpt: |
    - `hitl:teams:convref:{email}` — ConversationReference cache (30-day TTL, refreshed on every inbound contact).
    - `hitl:teams:sent:{interaction_id}` — sent-activity map (for cancel/update).

- path: `wiki/integrations/hitl-teams-channel.md`
  lines: 216-236
  symbol: `Policy-bound interactions (escalation)`
  excerpt: |
    "type": "Action.Submit",
    "title": "↑ Escalar",
    "data": {"hitl": true, "interaction_id": "<uuid>", "value": "__escalate__"}
    The ESCALATE_OPTION_KEY sentinel is intercepted by manager.receive_response
    and routed to advance_chain(cause="reject").

- path: `wiki/integrations/hitl-teams-channel.md`
  lines: 260-265
  symbol: `Cancel / Update`
  excerpt: |
    `cancel_interaction(interaction_id, recipient)` replaces the live card with a
    disabled "expired" card via `update_activity`.  Idempotent: calling twice is
    safe (returns `False` on the second call when no sent record exists).

- path: `wiki/integrations/hitl-teams-channel.md`
  lines: 277-281
  symbol: `Sent Activity Map`
  excerpt: |
    - Key: `hitl:teams:sent:{interaction_id}` → `{conversation_reference, activity_id, recipient}`
    - TTL: 7 days (hardcoded in `SentActivityStore`)
    - Used for cross-worker access and cancel/update

- path: `wiki/integrations/hitl-teams-channel.md`
  lines: 310-314
  symbol: `Late replies after timeout`
  excerpt: |
    Expected behavior: the channel sends an in-thread ack ("solicitud ya expirada")
    and discards the response.  The tombstone key `hitl:result:{interaction_id}`
    must be set by the manager when it resolves an interaction.

## Notes

This page must be updated by the feature (new "resolved" card state, per-recipient sent map, language of texts). No ADR/decision about Action.Submit vs Action.Execute or i18n appears in the page — Action.Submit is simply what was shipped.
- [citation-check: paraphrased] one or more `excerpt` blocks in this finding condense the source text and are not verbatim; the cited paths and line ranges were confirmed by reading them (2026-12-08).
