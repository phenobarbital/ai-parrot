# TASK-6676: Remove redundant BaseBot.ask ingress re-entry

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6675
**Assigned-to**: unassigned
**Discovered-from**: `issue:d09868c305b0`

## Context

- HITL audit: BaseBot self-call forwarding and AgentTalk reading private agent._hitl_journal

## Scope

Remove redundant BaseBot.ask ingress re-entry. TASK-6675 also modifies bots/base.py. Serialize these overlapping writers. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | BaseBot.ask |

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
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask"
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
# BaseBot.ask L1441, 1 occurrence(s)
async def ask(
```

Keep the public signature and decorators. Extract the existing turn body into a private _ask_in_scope method with matching typed arguments. Pass arguments once through a local callable used in both paths. Replace the recursive BaseBot.ask call with this callable. Preserve hitl_message_scope and awaited cleanup.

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

- Task: TASK-6676
- Feature: handlers-agent-tech-debt
- Implementation SHA: f04fd5c07263707faffb5ea2da49b9450b7f1115
- Closed at (UTC): 2026-12-19T23:22:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 448s · Tokens: 3786754 in / 74860 out. Note: delivery adds ask.__wrapped__ = _ask_in_scope for source-inspecting tests. |
