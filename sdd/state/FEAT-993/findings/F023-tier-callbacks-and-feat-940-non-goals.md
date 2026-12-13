---
id: F023
query_id: Q006
type: read
intent: "Tier callbacks / interaction actions (FEAT-940) — hooks fired on tier outcomes that could drive card updates"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# F023 — FEAT-940 tier events exist for every outcome, but the Teams card was an explicit non-goal

## Summary

`wiki/integrations/hitl-tier-callbacks.md` (FEAT-940) documents a typed `HitlTierEvent` with kinds `entered, approved, rejected, escalated, timeout, advanced, action_executed, action_failed, exhausted, cancelled`; `respondent` and `value` are set only on `approved`/`rejected`; each event carries `interaction_id`, `policy_id`, `tier_level`, `tier_name`. Callbacks are per tier/policy, async only, run as detached best-effort tasks (at-most-once scheduling, may be lost), are not serialized, and are looked up in the registry of whichever worker handles the answer; the manager-wide `on_event` subscriber also exists. Terminal ownership is claimed atomically (Redis SET NX, 24 h TTL) so late/losing attempts schedule nothing. The FEAT-940 spec lists "Changing the Teams adaptive card, the consensus logic or the suspend/resume protocol" as an explicit Non-Goal, and records that default requester-notice texts are Spanish with per-tier metadata overrides (`approved_message`, `rejected_message`, `conflict_message`) — the existing precedent for overridable HITL texts (no locale/i18n mechanism).

## Citations

- path: `wiki/integrations/hitl-tier-callbacks.md`
  lines: 29-44
  symbol: `Callbacks`
  excerpt: |
    `EscalationTier.on_event` and `EscalationPolicy.on_event` accept an `async def` callable that takes one `HitlTierEvent`.
    - Callbacks run as detached tasks. A slow or raising callback never changes or delays the interaction result
    - The callback is looked up by the event's `tier_level`, so the tier being left receives its own
      `escalated` or `timeout` event, and the destination tier receives `entered`.
    The manager-wide `on_event` subscriber of `HumanInteractionManager` keeps working and is independent

- path: `wiki/integrations/hitl-tier-callbacks.md`
  lines: 46-63
  symbol: `Event kinds`
  excerpt: |
    | approved | A completed APPROVAL interaction resolves to the literal boolean True |
    | escalated | A tier is left manually (cause="reject", for example the Escalate button) |
    | timeout | A tier is left because its timer expired |
    | exhausted | The chain ends with no tier left, or no tier is applicable at the start |
    | cancelled | A winning cancel_pending() call; action_metadata is {"reason": ...} |
    `respondent` and `value` are set on those two kinds only (approved / rejected).

- path: `wiki/integrations/hitl-tier-callbacks.md`
  lines: 247-259
  symbol: `Gotchas`
  excerpt: |
    - **Terminal ownership.** The first terminal result wins, claimed atomically with Redis `SET NX` and a 24 h TTL.
      Late or losing attempts do not overwrite it or schedule a decision, cancellation or final notice.
      Scheduling is at most once; there is no exactly-once delivery
    - **SUSPEND timers** live in the worker that created the interaction.

- path: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
  lines: 14-14
  symbol: `Feature ID`
  excerpt: |
    **Feature ID**: FEAT-940

- path: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
  lines: 67-73
  symbol: `Non-Goals`
  excerpt: |
    - Changing the Teams adaptive card, the consensus logic or the suspend/resume protocol.
    - Durable callback/notification delivery or exactly-once transport delivery across process crashes.

- path: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
  lines: 968-971
  symbol: `Implementation Notes — default notice texts`
  excerpt: |
    - Default notice texts are Spanish, like the existing ones in `_build_user_escalation_message`:
      approved — "Tu solicitud fue aprobada."; rejected — "Tu solicitud fue rechazada."; …
      Tier metadata overrides are `approved_message`, `rejected_message`, and `conflict_message`

- path: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
  lines: 608-610
  symbol: `Test Specification — late response`
  excerpt: |
    | test_late_response_has_no_terminal_effects | M3 | FIRST_RESPONSE with two targets: a second respondent after
      completion cannot change the result, resolve another outcome, publish rehydration, emit a decision …

## Notes

Design implication: tier events are a possible trigger for card withdrawal, but they are detached/best-effort and per-policy callbacks are user-owned — a card update driven by them inherits "may be lost" semantics. The issue asks for English defaults; the house precedent (FEAT-940, FEAT-194 detector phrases "Spanish + English") is Spanish defaults + overrides — a user decision, not a codebase fact.
[cross-lane: type=grep, intent=find where the manager emits HitlTierEvent / manager-wide on_event so a built-in channel hook can sit at the same point (events.py, manager._terminal_event)]
- [citation-check: paraphrased] one or more `excerpt` blocks in this finding condense the source text and are not verbatim; the cited paths and line ranges were confirmed by reading them (2026-12-08).
