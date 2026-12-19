# TASK-6666: Pair stream events and store clarifications before yielding

**Feature**: FEAT-1056 — Router clarification history and invoke event pairing
**Spec**: `sdd/specs/bots-base-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6665
**Assigned-to**: unassigned
**Discovered-from**: `issue:a43f979e22d4`
**Discovered-from**: `issue:8ec31b69a874`

## Context

The router can fail before the invocation opens, or return a direct clarification before history is saved.
Both cases bypass the provider. The normal terminal event and persistence logic assumes a provider turn.

## Scope

Pair stream events and store clarifications before yielding. TASK-6665 also writes base.py. Serialize the two edits. Keep provider, guardrail, trace cleanup and public signatures unchanged.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Pair stream events and store clarifications before yielding |

## Codebase Contract

### Verified Imports

Existing imports include asyncio, BeforeInvokeEvent and InvokeFailedEvent. No new imports.

### Existing Signatures to Use

AbstractBot._persist_finalized_turn(response, *, question, user_id, session_id, turn_id, use_history, assistant_text=None) in bots/abstract.py L3712 accepts these keywords and checks the configured memory and bus.

### Does NOT Exist

The router branch has no provider completion or prepared history snapshot. Do not use later locals.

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
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._persist_finalized_turn"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Locate the method-specific anchors because neighboring entry points have similar handlers.
2. Apply the block below and preserve the early return to avoid provider work.
3. Validate offline with the recording client to catch event and persistence regressions.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

Anchor (one occurrence at original L2635): yield _hitl_reply.
Insert after metadata and before this line. Move the earlier yield _intent_routed.direct_reply (one occurrence) below the save so early close retains the turn.

```python
if persist_turn:
    await self._persist_finalized_turn(
        _hitl_reply,
        question=question,
        user_id=user_id,
        session_id=session_id,
        turn_id=_turn_id,
        use_history=bool(use_conversation_history),
        assistant_text=_intent_routed.direct_reply,
    )
```

Reuse the existing _invoke_open flag set after BeforeInvokeEvent at original L2652.
Replace both exception guards inside BaseBot.ask_stream (original L3149 and L3198) with
`if _invoke_open and not _invoke_terminal:`. Anchor `if not _invoke_terminal:` appears twice in this method.
Keep status changes, cleanup and raises outside this guard. Never move BeforeInvokeEvent ahead of input checks.

### FILL IN checklist

- [ ] Verify cancellation and exception propagation separately.
- [ ] Check one save with history enabled, no history write when disabled and no persistence with persist_turn=False.

## Acceptance Criteria

- [ ] No failed invoke event before start. A started failure emits exactly one terminal event.
- [ ] Clarifications preserve user, session, turn, text and metadata with no provider call or invoke event.
- [ ] Direct responses keep their original shape and streaming order.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`

## Test Specification

Use the in-memory bot and async mocks. Cover a direct response, early stream close, opt-outs, router failure,
cancellation and a failure after the start event. Never use live clients.

## Completion Note

- Task: TASK-6666
- Feature: bots-base-tech-debt
- Implementation SHA: 072196fbc901e576b2eb9073cc45f85e45bb85e3
- Closed at (UTC): 2026-12-19T21:27:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| recovery | Attempt 1 rejected (fidelity_violation: undeclared test edit); salvaged bots/base.py. Feedback coder-feedback:acbd5f7a031eaa90b0fd1db0. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 321.19s · Tokens: 7766976 in / 21391 out |
