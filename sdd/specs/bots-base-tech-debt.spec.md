---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
docs:
  policy: none
---

# Feature Specification — Router clarification history and invoke event pairing

**Feature ID**: FEAT-1056
**Status**: approved
**Date**: 2026-12-19
**Author**: agent:sdd-fix:a46b5f4a

## 1. Problem

Routing runs before BeforeInvokeEvent. A failed or cancelled route can therefore produce an orphan
InvokeFailedEvent (issue:a43f979e22d4). Direct clarification responses return before the normal
conversation write (issue:8ec31b69a874). The next turn can lose the question that prompted it.

## 2. Scope and worktree

Use a feature worktree from origin/dev. Only BaseBot.ask and BaseBot.ask_stream in
packages/ai-parrot/src/parrot/bots/base.py and their offline routing tests change. Preserve internal
call isolation, input guardrails, normal turn persistence and existing exception propagation.

## 3. Module breakdown and interface skeletons

- BaseBot.ask. Initialize _invoke_open alongside _invoke_terminal. Set it after the awaited
  BeforeInvokeEvent emission. Gate failure and cancellation on open and nonterminal state.
  After routing metadata is populated, persist the direct reply once before returning.
- BaseBot.ask_stream. Use the existing _invoke_open in exception and cancellation paths as the
  GeneratorExit path already does. Build and save the complete direct reply before the first yield
  so a consumer stopping after the text cannot lose the clarification. Yield text then AIMessage.
- Offline tests. Exercise both entry points with AsyncMock and the existing recording client.
  Simulate pre-start failure, cancellation, post-start failure, direct replies and opt-outs.

**Amendment (2026-12-19, approved by the owner).** The failure and cancellation handlers do not gate on
"invocation open". They skip the terminal event only for the router's own turn (the routing call and a
direct reply). Failures before the start event, such as an input guardrail or tenant setup error, still
emit InvokeFailedEvent, as FEAT-971 requires.

## 4. Test specification

Check that clarification writes carry question, answer, routing metadata and original identity.
Exercise history enabled, disabled and persist_turn=False. Assert no duplicate save and no provider
or invocation activity for a direct reply. Verify exactly one failed terminal after a started call.

### Validation Contract

tests:
- packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py
- packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
markers: none

## 5. Acceptance criteria

- [ ] Both methods propagate routing exceptions and cancellation without orphan invoke events.
- [ ] Started invocations retain exactly one terminal event.
- [ ] Clarifications persist once through normal history and publication policy with zero provider calls.
- [ ] Opt-outs and the two-item streaming contract remain intact.

## 6. Codebase contract

Reuse AbstractBot._persist_finalized_turn(response, *, question, user_id, session_id, turn_id,
use_history, assistant_text=...) in bots/abstract.py. It checks conversation_memory and bus publication.
Pass the original question and the router text. Do not initialize a second history or access later locals.
Use turn_id for ask and _turn_id for ask_stream. Preserve public signatures and existing imports.
In test_intent_router_ask_routing.py reuse _bot, _routed, _record, AsyncMock and pytest.mark.asyncio.

## 7. External dependencies

None added. Tests run without network credentials.
