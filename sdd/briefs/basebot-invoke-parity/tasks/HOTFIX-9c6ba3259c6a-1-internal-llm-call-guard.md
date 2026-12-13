# HOTFIX-9c6ba3259c6a-1: Internal-LLM-call guard for ask() / ask_stream()

**Feature**: basebot-invoke-parity — BaseBot.invoke() delegates to ask() and reaches parity
**Spec**: `sdd/briefs/basebot-invoke-parity.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: issue:9c6ba3259c6a

---

## Context

Task 2 of this brief turns `BaseBot.invoke` into a thin wrapper over `ask()`. Three places in the framework make
an *internal* LLM call through `self.invoke()` while a turn is being prepared (two in the intent router, one in
store routing). Once `invoke()` runs the `ask()` pipeline, those calls would re-enter output-mode resolution and
intent routing and recurse. This task adds the guard that marks such a call, and makes `ask()` / `ask_stream()`
honour it. It lands first and is inert on its own: today's `invoke()` never routes.

## Scope

1. Create `packages/ai-parrot/src/parrot/bots/internal_call.py`:
   - a module-private `ContextVar[bool]` (default `False`);
   - `internal_llm_call()` — a `contextlib.contextmanager` that sets it to `True` and resets it with the token
     on exit (also on error); nesting is allowed;
   - `in_internal_llm_call() -> bool`.
   Module and function docstrings (Google style), full type hints. No other names.
2. In `packages/ai-parrot/src/parrot/bots/base.py`, in **both** `ask()` and `ask_stream()`:
   - Output-mode step (in `ask()`: the `if output_mode == OutputMode.DEFAULT:` block at lines 1680-1689):
     when `in_internal_llm_call()` is true, skip the whole block — neither `_resolve_output_mode` nor
     `_apply_default_output_mode` runs, `output_mode` and `ctx.output_mode` stay as passed.
   - Intent-routing step (`ask()`: line 1764; `ask_stream()`: line 2693): when `in_internal_llm_call()` is true,
     set `_intent_routed = None` without calling `_resolve_routed_context`. The
     `bind_ambient_permission_context(permission_context)` line just above stays unconditional.
   Find the `ask_stream()` output-mode block by its `_resolve_output_mode` call; apply the same change.
3. Enter the guard at the three internal call sites — only around the call, nothing else changes:
   - `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:368` — inside the existing
     `with isolated_skill_scope():`, wrap `await asyncio.wait_for(invoke(prompt), timeout=timeout)`.
   - `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:661` — same, around the
     `asyncio.wait_for(invoke(routing_prompt), ...)` await.
   - `packages/ai-parrot/src/parrot/bots/abstract.py` — around
     `decision = await self._store_router.route(question, available, invoke_fn=invoke_fn)` (the line after the
     `invoke_fn = getattr(self, "invoke", None)` assignment at 5504).
4. Tests: new `packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py` (see Test Specification).

**NOT in scope**: `BaseBot.invoke` itself (task 2), `conversation()`, `_resolve_routed_context` implementations,
`IntentRouterMixin._route`, persistence or event behaviour of internal calls, any spec file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/internal_call.py` | CREATE | `internal_llm_call()`, `in_internal_llm_call()` |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `ask()` and `ask_stream()` skip output-mode resolution and intent routing inside the guard |
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | two internal `invoke()` calls enter the guard |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | store-router `route(...)` call enters the guard |
| `packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py` | CREATE | guard tests |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ 502d7e6136, 2026-12-10)

- `packages/ai-parrot/src/parrot/bots/base.py:1543-1544` — `@scoped_permission_context` / `async def ask(`.
- `packages/ai-parrot/src/parrot/bots/base.py:1680-1689` — in `ask()`:
  `if output_mode == OutputMode.DEFAULT:` → `_resolved_mode = await self._resolve_output_mode(question, ctx)` →
  `else: output_mode = self._apply_default_output_mode(output_mode)`.
- `packages/ai-parrot/src/parrot/bots/base.py:1763-1764` — in `ask()`:
  `bind_ambient_permission_context(permission_context)` /
  `_intent_routed = await self._resolve_routed_context(_skill_question)`.
- `packages/ai-parrot/src/parrot/bots/base.py:2693` — in `ask_stream()`:
  `_intent_routed = await self._resolve_routed_context(_skill_question)`.
- `packages/ai-parrot/src/parrot/bots/base.py:1852` — `if _intent_routed is not None and _intent_routed.context:`
  (a `None` value is already handled everywhere it is read).
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:365-368` —
  `from parrot.skills.tenancy import isolated_skill_scope` / `with isolated_skill_scope():` /
  `raw = await asyncio.wait_for(invoke(prompt), timeout=timeout)` in `_llm_disambiguate_output_mode`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:657-662` — the same pattern in `_llm_route`:
  `raw_response = await asyncio.wait_for(invoke(routing_prompt), timeout=self._router_config.strategy_timeout_s, ...)`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:5504` — `invoke_fn = getattr(self, "invoke", None)`; a few
  lines below: `decision = await self._store_router.route(question, available, invoke_fn=invoke_fn)`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:5697` —
  `async def _resolve_routed_context(self, question: str) -> "Optional[RoutedContext]":` (default returns `None`).
- `packages/ai-parrot/src/parrot/bots/abstract.py:5795` —
  `def _apply_default_output_mode(self, output_mode: OutputMode) -> OutputMode:` (reads `self.default_output_mode`).
- Test helpers to copy from `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py`: `_RecordingClient`
  (line 33), `_bot()` (line 73), `_routed()` (line 82), `_KWARGS` (line 30). `asyncio_mode` is already configured
  for that directory (its tests use `@pytest.mark.asyncio`).
- `from parrot.models.outputs import OutputMode` — `class OutputMode(str, Enum)` at `models/outputs.py:23`.

### Does NOT Exist

- No `parrot/bots/internal_call.py`, no `internal_llm_call`, no `in_internal_llm_call`, no existing
  re-entrancy ContextVar in `intent_router.py` — this task introduces them.
- `_resolve_routed_context` takes only `question`; there is no `ctx` or `internal` parameter. Do not add one.

## Implementation Notes

- Import `in_internal_llm_call` at module top in `base.py` (`from .internal_call import in_internal_llm_call`);
  `internal_call.py` imports only the standard library, so there is no cycle. In `intent_router.py` and
  `abstract.py` import `internal_llm_call` at module top as well.
- A ContextVar set inside `asyncio.wait_for(coro)` would not be visible if set outside *after* the task is
  created; enter the guard **before** the `asyncio.wait_for(invoke(...))` expression is evaluated, so the task
  copies a context where the flag is already `True`.
- Keep the diff minimal: no reformatting of surrounding code, no renames.

## Acceptance Criteria

- [ ] **AC-1**: `in_internal_llm_call()` is `False` by default, `True` inside `with internal_llm_call():`, and
      `False` again after the block, including when the block raises and when two blocks are nested.
- [ ] **AC-2**: `ask()` called inside `internal_llm_call()` never awaits `_resolve_routed_context` nor
      `_resolve_output_mode`, and the LLM client is still called.
- [ ] **AC-3**: Same as AC-2 for `ask_stream()`.
- [ ] **AC-4**: Inside the guard, a bot whose `default_output_mode` is not `OutputMode.DEFAULT` still runs the
      turn with `OutputMode.DEFAULT` (`_apply_default_output_mode` is not called).
- [ ] **AC-5**: Outside the guard `ask()` behaves as before: `_resolve_routed_context` is awaited once.
- [ ] **AC-6**: `IntentRouterMixin._llm_route` and `_llm_disambiguate_output_mode` call `invoke` with
      `in_internal_llm_call()` true (observed from inside a stub `invoke`), and the flag is `False` afterwards.
- [ ] **AC-7**: `ruff check` passes on the five files; the existing files
      `test_intent_router_ask_routing.py`, `test_intent_router.py` and `test_intent_router_output_mode.py` under
      `packages/ai-parrot/tests/bots/` pass unchanged.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router_output_mode.py -q`

## Test Specification

`packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py` (copy the offline helpers named in the contract;
do not import them from the other test module):

- `test_guard_default_and_scope` / `test_guard_resets_on_error` / `test_guard_nests` — AC-1.
- `test_ask_inside_guard_skips_routing_and_output_mode` — `bot._resolve_routed_context` and
  `bot._resolve_output_mode` replaced with `AsyncMock`; `await bot.ask("q", **_KWARGS)` inside the guard;
  both `assert_not_awaited()`, `client.system_prompts` non-empty — AC-2.
- `test_ask_stream_inside_guard_skips_routing_and_output_mode` — AC-3.
- `test_ask_inside_guard_ignores_agent_default_output_mode` — set `bot.default_output_mode = OutputMode.TEXT`,
  replace `bot._apply_default_output_mode` with a `MagicMock`; inside the guard it is not called — AC-4.
- `test_ask_outside_guard_still_routes` — AC-5.
- `test_router_internal_calls_enter_the_guard` — build the smallest `IntentRouterMixin` host the existing
  `test_intent_router.py` uses for `_llm_route`, give it an `invoke` stub that records `in_internal_llm_call()`
  and returns a parseable routing reply; assert the recorded value is `True` and the flag is `False` after.
  Cover `_llm_disambiguate_output_mode` the same way — AC-6.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (line numbers may drift a few lines).
2. `ruff check --fix` and `black -l 120` on the five files; run the validation commands.
3. Commit only the five listed files:
   `fix(basebot-invoke-parity): HOTFIX-9c6ba3259c6a-1 — internal-LLM-call guard for ask()/ask_stream()`.

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 278s · Tokens: 3109248 in / 11792 out

Implemented as specified in commit `1108ee9f12` (merged as `dde632cb14`). Reviewed with no corrections needed.

Validation:
- Task tier (engine-run, on the attempt worktree): 58 passed.
- Merge tier (engine-run): `timed_out` — the core batch exceeded the runner cap, so it is not a green receipt.
  The same selection was then run by hand with and without this task's source change: no new failures
  (core 64 failed + 14 errors on both sides, integrations 12 + 3, server 16, tools 2, root 5).
