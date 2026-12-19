# TASK-6667: Verify router persistence and failure ordering

**Feature**: FEAT-1056 — Router clarification history and invoke event pairing
**Spec**: `sdd/specs/bots-base-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6666
**Assigned-to**: unassigned
**Discovered-from**: `issue:a43f979e22d4`
**Discovered-from**: `issue:8ec31b69a874`

## Context

The router can fail before the invocation opens, or return a direct clarification before history is saved.
Both cases bypass the provider. The normal terminal event and persistence logic assumes a provider turn.

## Scope

Verify router persistence and failure ordering. TASK-6666 supplies the corrected BaseBot.ask_stream in base.py. The new cross-entry regression cases need both corrected methods to pass. Keep provider, guardrail, trace cleanup and public signatures unchanged.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY | Verify router persistence and failure ordering |

## Codebase Contract

### Verified Imports

Existing imports include asyncio, pytest and from unittest.mock import AsyncMock.

### Existing Signatures to Use

_bot() -> tuple[BaseBot, _RecordingClient], _record(bot: Any) -> list, _routed(**kwargs: Any) -> RoutedContext.

### Does NOT Exist

The router branch has no provider completion or prepared history snapshot. Do not use later locals.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#_bot",
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#_record",
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#_routed",
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#test_ask_direct_reply_skips_llm",
    "sym:packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py#test_ask_stream_direct_reply_skips_llm"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Locate the method-specific anchors because neighboring entry points have similar handlers.
2. Apply the block below and preserve the early return to avoid provider work.
3. Validate offline with the recording client to catch event and persistence regressions.

### `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (MODIFY)

Anchor (one occurrence at L150): async def test_ask_direct_reply_skips_llm() -> None:
Append separate cases after the two direct reply tests. Keep their history-disabled defaults unchanged.

```python
@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_router_clarification_history(stream: bool) -> None:
    """Check that the direct response reaches the normal persistence boundary once."""
    bot, client = _bot()
    events = _record(bot)
    bot._resolve_routed_context = AsyncMock(return_value=_routed(direct_reply="Which one?"))
    save = AsyncMock(wraps=bot._persist_finalized_turn)
    bot._persist_finalized_turn = save
    # FILL IN: supply explicit user, session and turn IDs, consume the chosen entry point and assert the save.
```

Add test_router_failure_before_invoke(stream: bool) -> None with the same async decorators.
Use AsyncMock(side_effect=RuntimeError("route")) and asyncio.CancelledError separately and consume
the stream inside pytest.raises. For the post-start control, raise from the recording client after routing.
Check both disabled history and persist_turn=False separately because publication is independent of history.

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

- Task: TASK-6667
- Feature: bots-base-tech-debt
- Implementation SHA: 90c7c43d4bab4ad1a49c7a052e6989f7b01ddb2b
- Closed at (UTC): 2026-12-19T21:36:34+00:00
- Fix commits: 90c7c43d4bab4ad1a49c7a052e6989f7b01ddb2b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review | Tests rewritten (coder-feedback:cd98f9500b5465ba2e268f7a). Review also fixed first-turn clarification loss in bots/base.py (commits 92b90e9765, c6c4ad6060), a step the TASK-6665/6666 blueprints omitted. |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 224.355s · Tokens: 1227951 in / 7099 out |
