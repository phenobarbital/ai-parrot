# TASK-6678: Remove redundant BaseBot.ask_stream ingress re-entry

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6677
**Assigned-to**: unassigned
**Discovered-from**: `issue:d09868c305b0`

## Context

- HITL audit: BaseBot self-call forwarding and AgentTalk reading private agent._hitl_journal

## Scope

Remove redundant BaseBot.ask_stream ingress re-entry. TASK-6677 also modifies bots/base.py. Serialize these overlapping writers. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | BaseBot.ask_stream |
| `packages/ai-parrot/tests/bots/test_linked_surface_lifting.py` | MODIFY | Added at review: reads the moved ask_stream body |
| `packages/ai-parrot/tests/bots/test_suggestion_stream_deferred.py` | MODIFY | Added at review: reads the moved ask_stream body |

## Codebase Contract

### Verified Imports

Reuse current_hitl_message, hitl_message_scope and _stream_in_hitl_scope from parrot.human.ingress. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

The private scoped method in the blueprint is new. Do not assume a superclass implementation.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_linked_surface_lifting.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_suggestion_stream_deferred.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

```python
# BaseBot.ask_stream L2434, 1 occurrence(s)
async def ask_stream(
```

Keep the public signature and decorators. Extract the existing turn body into a private _ask_stream_in_scope method with matching typed arguments. Pass arguments once through a local callable used in both paths. Replace the recursive BaseBot.ask_stream call with this callable. Preserve _stream_in_hitl_scope and explicit async generator closure.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] No recursive ingress call or duplicate subclass dispatch. Preserve all keyword arguments and defaults.
- [ ] Open a single scope only when a journal exists and no current message is bound. Restore context on every exit.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6678
- Feature: handlers-agent-tech-debt
- Implementation SHA: 1f43ab9b063dacf4016e4e3f6a20e8a324f56af7
- Closed at (UTC): 2026-12-19T23:37:07+00:00
- Fix commits: 42412a62e0b9e6c19d85b0c662c02f8c67183b17

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 250s · Tokens: n/a. Review retargeted test_linked_surface_lifting.py and test_suggestion_stream_deferred.py to _ask_stream_in_scope. |
