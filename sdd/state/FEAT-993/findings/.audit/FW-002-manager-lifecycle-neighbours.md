---
id: FW-002
query_id: Q003
type: wiki_query
intent: "Locate the manager-side lifecycle (response, escalate, timeout, cancel) and the neighbours of _escalate (Q003 + Q004)"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-002 — Manager lifecycle symbols around escalation and terminal claims

## Summary

`wiki_related` on `HumanInteractionManager._escalate` shows it calls `_build_timeout_result`, `_persist_result`, `_reconcile_local_waiter`, `_terminal_event`, `_tier_timed_out_event`, `_trigger_rehydration`, `_update_status`, `get_result` and `request_human_input`, and is called by `_run_timeout_action`. None of the listed edges is a channel `cancel_interaction` call — escalation does not withdraw the previous tier's prompt according to the graph. The wiki query also surfaced TASK-5925 (atomic terminal claim: `_persist_result` NX, response, cancellation) and the test files that cover terminal ownership.

## Citations

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  symbol: `HumanInteractionManager._escalate`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate`
  excerpt: |
    → (calls) _build_timeout_result, _persist_result, _reconcile_local_waiter, _terminal_event,
      _tier_timed_out_event, _trigger_rehydration, _update_status, get_result, request_human_input
    ← (calls) HumanInteractionManager._run_timeout_action

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  symbol: `HumanInteractionManager._persist_result`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._persist_result`

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  symbol: `HumanInteractionManager._terminal_event`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._terminal_event`

- path: `sdd/tasks/completed/TASK-5925-hitl-terminal-claim-response-cancel.md`
  wiki_page_id: `file:sdd/tasks/completed/TASK-5925-hitl-terminal-claim-response-cancel.md`
  excerpt: |
    TASK-5925: Atomic terminal claim — _persist_result NX, response, cancellation and no-applicable-tier paths

- path: `packages/ai-parrot/tests/test_human_manager.py`
  symbol: `TestTerminalClaims.test_timeout_finish_and_legacy_escalation_respect_claim`
  wiki_page_id: `file:packages/ai-parrot/tests/test_human_manager.py`

- path: `packages/ai-parrot/tests/human/test_tier_callbacks.py`
  symbol: `test_source_tier_callback_receives_advance`

- path: `packages/ai-parrot/tests/human/test_requester_confirmation.py`
  wiki_page_id: `file:packages/ai-parrot/tests/human/test_requester_confirmation.py`

## Notes

Absence of a cancel_interaction edge is graph-level evidence only (call edges may be incomplete for dynamic dispatch).
[cross-lane: type=grep, intent=confirm in manager.py whether any path (escalate, timeout, cancel_pending, response) calls channel.cancel_interaction]
