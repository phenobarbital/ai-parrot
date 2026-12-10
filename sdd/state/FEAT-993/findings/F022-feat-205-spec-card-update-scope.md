---
id: F022
query_id: Q007
type: read
intent: "Original spec decisions on card update / cancel / multi-recipient for the Teams channel"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F022 — FEAT-205 spec: card update was scoped to cancel only; resolved-state update never specified

## Summary

`sdd/specs/hitl-teams-channel.spec.md` (FEAT-205, v0.1 2026-05-29) specifies exactly one update: `cancel_interaction` calls `update_activity` on the cached `activity_id` to a disabled "expired/withdrawn" state (design §2, Module 4 "build disabled/expired card variant for cancel", unit test `test_cancel_updates_activity`, AC line 279). Updating the card after an accepted response is neither a goal nor a listed non-goal or deferred item — it is simply absent (gap, not a rejected option). The sent record is specified per interaction (`hitl:teams:sent:{interaction_id}`) even though the same spec's integration test expects `send_interaction` once per email in `target_humans` — the multi-recipient overwrite is a latent defect of the original design. The spec fixes `Action.Submit` with `interaction_id` in every action's data as the correlation mechanism (goal + AC); `Action.Execute` is never mentioned. Late replies are handled by the manager tombstone plus an in-thread ack.

## Citations

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 8-8
  symbol: `Feature ID`
  excerpt: |
    **Feature ID**: FEAT-205

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 49-50
  symbol: `Goals`
  excerpt: |
    - Render **all six** `InteractionType` values as Adaptive Cards, embedding
      `interaction_id` in every `Action.Submit.data` for deterministic correlation.

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 57-69
  symbol: `Non-Goals`
  excerpt: |
    - Targeting-by-role / TargetResolver … - Proactive escalation driver (qworker sweep) …
    - BLOCK-vs-suspend wait … - Graph-driven delivery / Outlook Actionable Messages …
    - Runtime cold-create fallback … - Per-agent conversational bot identity …
    (no entry about updating the card after a response)

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 98-108
  symbol: `Architectural Design — send / cancel`
  excerpt: |
    4. Store `{conversation_reference, activity_id, recipient}` under
       `hitl:teams:sent:{interaction_id}` for cancel/update + cross-worker access.
    `cancel_interaction(interaction_id, recipient)` calls `update_activity` on the
    previously-sent card (via cached `activity_id`) to a disabled "expired/withdrawn"
    state. Idempotent.

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 215-217
  symbol: `Module 4: TeamsCardRenderer`
  excerpt: |
    map each InteractionType → Adaptive Card with interaction_id in every Action.Submit.data;
    append "↑ Escalar" when policy-bound; build disabled/expired card variant for cancel.

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 242-250
  symbol: `Test Specification`
  excerpt: |
    | test_cancel_updates_activity | M5 | cancel_interaction calls update_activity on cached activity_id; idempotent. |
    | test_dispatch_loop_over_target_humans | manager _dispatch_to_channel calls send_interaction once per email in target_humans. |
    | test_late_reply_after_expiry_acks | reply after tombstone → in-thread "already expired" ack, no crash. |

- path: `sdd/specs/hitl-teams-channel.spec.md`
  lines: 422-425
  symbol: `Known Risks / Gotchas`
  excerpt: |
    - **Late replies after expiry**: rely on `hitl:result:{id}` tombstone; late-ack in-thread; do not crash.
    - **Cross-worker statelessness**: channel state lives only in Redis maps; the
      waiting Future is owned by the escalation/PTO feature.

## Notes

Constraint carried forward: channel state must live only in Redis (cross-worker) — any per-recipient sent map must stay in Redis, not in process memory. No Open Question in §8 touches card update, i18n or Action.Execute.
- [citation-check: paraphrased] one or more `excerpt` blocks in this finding condense the source text and are not verbatim; the cited paths and line ranges were confirmed by reading them (2026-12-08).
