---
id: F025
query_id: Q006
type: read
intent: "Follow-up: audit events (FEAT-951) fired on tier outcomes and the per-recipient delivery mapping"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: F023
depth: 1
---

# F025 — FEAT-951 audit: per-recipient delivery_id mapping and response classification already exist server-side

## Summary

`wiki/integrations/hitl-audit.md` documents that every recipient send has its own `delivery_id` (`hitl.dispatch.before/sent/failed` carry `recipient`, `delivery_id`, `channel`; Redis key `hitl:audit:delivery:<delivery_id>` maps recipient, channel, tier and attempt), and that "native channels echo delivery_id" in replies. Responses are classified before acceptance: `hitl.response.ignored` has causes `late, unknown_delivery, missing_delivery, ambiguous_delivery, respondent_mismatch, stale_tier, incompatible, duplicate`; accepted individual answers emit `hitl.response.approved/rejected/escalated`; terminal outcomes emit `hitl.interaction.approved/rejected/completed/cancelled/timed_out`, plus `hitl.tier.timed_out`, `hitl.tier.advanced` and `hitl.chain.exhausted`. So the manager already knows, per response, whether it was accepted or ignored and why — the information the channel needs to choose between a "resolved" card and a "no longer valid" card — and a per-recipient/per-delivery identity already exists that a per-recipient sent-activity record could be keyed on.

## Citations

- path: `wiki/integrations/hitl-audit.md`
  lines: 76-76
  symbol: `hitl:audit:delivery:<delivery_id>`
  excerpt: |
    | `hitl:audit:delivery:<delivery_id>` | recipient, channel, tier and attempt mapping | none |

- path: `wiki/integrations/hitl-audit.md`
  lines: 405-437
  symbol: `Event Catalogue and Ordering`
  excerpt: |
    | hitl.dispatch.sent | channel returned true (delivered or accepted, never "read") | recipient, delivery_id, channel |
    | hitl.response.ignored | cause: late, unknown_delivery, missing_delivery, ambiguous_delivery, respondent_mismatch, stale_tier, incompatible, duplicate | cause |
    | hitl.response.approved | accepted individual APPROVAL answer True | value=True |
    | hitl.tier.timed_out | timer fired on a policy tier | tier_level, tier_name |
    | hitl.chain.exhausted | no applicable starting tier, or end of chain | |
    | hitl.interaction.cancelled | winning cancellation; cause and details.reason | |

- path: `wiki/integrations/hitl-audit.md`
  lines: 536-545
  symbol: `Gotchas — delivery mapping`
  excerpt: |
    - A response needs a matching server delivery mapping. Without `delivery_id` it is
      accepted only if exactly one attempt matches recipient and current tier; … Native channels echo
      `delivery_id`, so their replies are unaffected.
    - One person has one vote per tier, whichever of their delivery attempts they answer.
    - The respondent must be the dispatched recipient.

- path: `wiki/integrations/hitl-audit.md`
  lines: 611-612
  symbol: `Current limitations`
  excerpt: |
    - A reply without `delivery_id` is ignored after a `RETRY` re-dispatch, and a tiered
      interaction that was never dispatched cannot be answered.

## Notes

A RETRY re-dispatch sends a second card to the same recipient for the same interaction — one more reason a sent record keyed only by interaction_id (F021/F022) loses cards; key by delivery_id (or recipient+delivery) to update every card.
[cross-lane: type=grep, intent=check whether the Teams card Action.Submit data and send_interaction already carry delivery_id (teams.py / hitl_cards.py), and whether receive_response returns an accepted/ignored verdict to the channel]
- [citation-check: paraphrased] one or more `excerpt` blocks in this finding condense the source text and are not verbatim; the cited paths and line ranges were confirmed by reading them (2026-12-08).
