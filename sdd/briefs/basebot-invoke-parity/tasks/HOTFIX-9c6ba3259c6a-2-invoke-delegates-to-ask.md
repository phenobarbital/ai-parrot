# HOTFIX-9c6ba3259c6a-2: BaseBot.invoke() delegates to ask()

**Feature**: basebot-invoke-parity — BaseBot.invoke() delegates to ask() and reaches parity
**Spec**: `sdd/briefs/basebot-invoke-parity.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-9c6ba3259c6a-1
**Assigned-to**: unassigned
**Discovered-from**: issue:9c6ba3259c6a

---

## Context

`BaseBot.invoke` is a hand-maintained copy of the turn pipeline that fell behind `ask()` (brief, Research
findings: no caller identity, no intent routing, no invoke lifecycle events, a structured-output early return
that skips the output pipeline and persistence, no budget scope, no skill scope). The owner decided
(2026-12-10) that `invoke()` delegates to `ask()`, routes like `ask()` does, and that every audited gap closes in
this brief. Task 1 already made internal LLM calls safe from recursion.

## Scope

1. In `packages/ai-parrot/src/parrot/bots/base.py`, replace the body of `BaseBot.invoke` (lines 1005-1270) with a
   thin wrapper:
   - Signature: the current parameters, plus `permission_context: Optional[Any] = None` after `response_model`,
     then `**kwargs`. Decorate the method with `@scoped_permission_context`.
   - Body: `kwargs.setdefault("use_vector_context", False)`, `kwargs.setdefault("return_sources", False)`; when
     `response_model` is not `None` and `kwargs` has no `structured_output`, set
     `kwargs["structured_output"] = response_model`; then
     `return await self.ask(question, session_id=session_id, user_id=user_id,
     use_conversation_history=use_conversation_history, memory=memory, ctx=ctx,
     permission_context=permission_context, **kwargs)`.
   - Call `self.ask`, not `BaseBot.ask(self, ...)`: subclass and mixin `ask()` overrides must apply.
   - No HITL journal block, no ContextVar binding, no guardrail call in `invoke()` — `ask()` owns all of it.
   - Rewrite the docstring: what the wrapper pins (`use_vector_context=False`, `return_sources=False`,
     `response_model` → `structured_output`), that every other keyword of `ask()` is accepted, that intent routing
     runs unless the call is made inside `internal_llm_call()`, and the `permission_context` argument.
2. In `packages/ai-parrot/src/parrot/bots/abstract.py`:
   - Abstract `invoke` (line 6148): add the `permission_context: Optional[Any] = None` parameter and document it.
   - `_resolve_routed_context` docstring (line 5697): replace "on ask()/ask_stream()" and the sentence "Never
     called from ``invoke()`` (the router's own LLM fallback calls ``invoke()``) ..." with the new contract:
     `invoke()` delegates to `ask()` and therefore routes; an internal LLM call made inside
     `parrot.bots.internal_call.internal_llm_call()` does not. Keep the `conversation()` part.
3. In `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py`: update the docstring of
   `IntentRouterMixin._resolve_routed_context` (line 415, "Route one ask()/ask_stream() turn") to include
   `invoke()`. Docstring only.
4. In `packages/ai-parrot/src/parrot/bots/mixins/glossary.py`: delete the `invoke` override (lines 332-349).
   `GlossaryMixin.ask` (line 270) now covers `invoke()` through the delegation; keeping both would match and bind
   the glossary twice per turn.
5. Tests (see Test Specification): one new file, plus the existing files listed below, changed **only** where an
   assertion encodes the old `invoke()` body.

**NOT in scope**: `ask()`, `ask_stream()` and `conversation()` bodies; `DatabaseAgent.invoke`,
`PandasAgent.invoke`, `ExpertAgent.invoke`; the callers of `invoke()` (crew, orchestrator, `AgentTool`, factory,
`Agent`, `DocumentAgent`); `AbstractClient.invoke` and everything under `parrot/clients/`; any file under
`sdd/specs/` (FEAT-1007's M7 is amended by its owner, not here); the ledger issues `issue:a43f979e22d4` and
`issue:8ec31b69a874`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `invoke()` becomes a wrapper over `self.ask` |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | abstract `invoke` signature, `_resolve_routed_context` docstring |
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | docstring of `_resolve_routed_context` |
| `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` | MODIFY | remove the `invoke` override |
| `packages/ai-parrot/tests/bots/test_invoke_delegates_to_ask.py` | CREATE | delegation tests |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY | replace `test_invoke_never_routes` (AC7 superseded) |
| `packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py` | MODIFY | only if it fails: `invoke` entry now has `ask`'s shape |
| `packages/ai-parrot/tests/unit/bots/test_bot_history_wiring.py` | MODIFY | only if it fails |
| `packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py` | MODIFY | only if it fails |
| `packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py` | MODIFY | only if it fails |
| `packages/ai-parrot/tests/unit/test_skill_turn_wiring.py` | MODIFY | only if it fails |
| `packages/ai-parrot/tests/unit/test_guardrails_input_migration.py` | MODIFY | only if it fails (`method="invoke"` label is now `"ask"`) |
| `packages/ai-parrot/tests/integration/test_guardrails_output.py` | MODIFY | only if it fails |
| `packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py` | MODIFY | only if it fails |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ 502d7e6136, 2026-12-10)

- `packages/ai-parrot/src/parrot/bots/base.py:1005-1015` —
  `async def invoke(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None,
  use_conversation_history: bool = True, memory: Optional[Callable] = None, ctx: Optional[RequestContext] = None,
  response_model: Optional[Type[BaseModel]] = None, **kwargs) -> AIMessage:`; the body ends at line 1270
  (`current_agent_name.reset(_agent_token)  # FEAT-228`); line 1272 starts `# ── ask() lifecycle hooks`.
- `packages/ai-parrot/src/parrot/bots/base.py:1543-1570` — `@scoped_permission_context` / `async def ask(self,
  question, session_id=None, user_id=None, search_type="similarity", search_kwargs=None, metric_type=None,
  use_vector_context=True, use_conversation_history=True, return_sources=True, memory=None, ensemble_config=None,
  ctx=None, permission_context=None, a2ui_surface_state=None, structured_output=None, system_prompt=None,
  output_mode=OutputMode.DEFAULT, format_kwargs=None, use_tools=True, trace_context=None, tenant=None, *,
  persist_turn=True, **kwargs) -> AIMessage`. `scoped_permission_context` is already imported in `base.py`.
- `ask()` accepts everything the old `invoke()` read from `kwargs`: `tenant` (parameter), `turn_id` (popped at
  line 1698), `_trusted_source` (1728), `llm` / `llm_config` / `model` (1995-1996), `temperature`, `tool_type`,
  `max_tokens` (2035-2044). `structured_output` accepts a `BaseModel` subclass (2060-2062).
- `ask()` already wraps the HITL journal scope (lines 1609-1643) and checks `current_hitl_message() is None`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:6147-6158` — `@abstractmethod` / `async def invoke(` with the
  same parameters as `BaseBot.invoke`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:5697-5712` — `_resolve_routed_context` and its docstring.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:415-416` —
  `async def _resolve_routed_context(self, question: str) -> Optional[RoutedContext]:` /
  `"""Route one ask()/ask_stream() turn (FEAT-1003).`
- `packages/ai-parrot/src/parrot/bots/mixins/glossary.py:332-349` — `async def invoke(self, question: str, *args:
  Any, **kwargs: Any) -> Any:` ending with `self._unbind_glossary_tenant(tenant_token)`; `ask` wrapper at 270.
- `packages/ai-parrot/src/parrot/tools/ambient_context.py:22,32,37` — `bind_ambient_permission_context`,
  `ambient_permission_context`, `scoped_permission_context`.
- `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py:230-243` — `test_invoke_never_routes`;
  helpers `_RecordingClient` (33), `_bot()` (73), `_routed()` (82), `_record()` (101), `_KWARGS` (30).
- `packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py:57` and `:287` — the two tests parametrized
  over `["ask", "invoke", "conversation"]`; the second pins `("invoke", 2)` output-pipeline runs (the old
  `get_response` wrapper scan).
- From task 1: `parrot.bots.internal_call.internal_llm_call` / `in_internal_llm_call`.

### Does NOT Exist

- `ask()` has no `response_model` parameter — map it to `structured_output`.
- There is no `invoke`-specific output path left to call: do not call `get_response()` from the wrapper.
- No `route=` / `use_router=` flag on `invoke()` or `ask()` — routing is unconditional outside the guard.

## Implementation Notes

- Before deleting the old body, check that no `ask()` override on a `BaseBot` subclass lacks `**kwargs` in a way
  that rejects `use_vector_context` / `return_sources` / `permission_context`
  (`wikitoolkit symbols lookup ask`, then read the overrides under `packages/*/src`). If one does, stop and
  record it in the Completion Note instead of widening this task.
- Imports that only the old `invoke()` body used may become unused in `base.py`; remove exactly those that
  `ruff check` flags (F401), nothing else.
- Test updates: an existing assertion may change only when it encodes the old body (the `get_response` markdown
  wrapper on `response.response`, the second output-pipeline scan, the `"invoke"` method label, the absence of
  routing, a patched internal that `ask()` does not use). Name every changed assertion and its reason in the
  Completion Note. A failure that is not explained by the delegation is a finding: stop and report it.
- Never run the full suite; run the validation commands below.

## Acceptance Criteria

- [ ] **AC-1**: `BaseBot.invoke` awaits `self.ask` exactly once and returns its result unchanged; its body
      contains no guardrail, memory, event or LLM-client code.
- [ ] **AC-2**: Defaults — `ask` receives `use_vector_context=False` and `return_sources=False` when the caller
      passes neither, and the caller's values when it passes them.
- [ ] **AC-3**: `invoke(q, response_model=M)` reaches `ask` as `structured_output=M`; an explicit
      `structured_output=` in `kwargs` wins.
- [ ] **AC-4**: `invoke(q, permission_context=P)` — inside `_resolve_routed_context` the ambient permission
      context is `P`; after the call it equals the value bound before the call.
- [ ] **AC-5**: `invoke()` routes: with `_resolve_routed_context` returning a routed context, the context reaches
      the system prompt and `response.metadata["routing_decision"]` is set; a `direct_reply` returns the
      zero-token `intent-router` message without calling the client.
- [ ] **AC-6**: `invoke()` called inside `internal_llm_call()` does not await `_resolve_routed_context`.
- [ ] **AC-7**: `invoke()` emits one `BeforeInvokeEvent` and one `AfterInvokeEvent`; a failing client emits one
      `InvokeFailedEvent`.
- [ ] **AC-8**: With `response_model`, the turn is persisted to conversation memory and passes the OUTPUT
      guardrail pipeline (no early return).
- [ ] **AC-9**: A bot using `GlossaryMixin` enters the glossary once per `invoke()` call.
- [ ] **AC-10**: Abstract `invoke` carries `permission_context`; the two docstrings state the new contract.
- [ ] **AC-11**: `ruff check` passes on the touched files and every validation command below passes.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_invoke_delegates_to_ask.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_bot_history_wiring.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/test_skill_turn_wiring.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/test_guardrails_input_migration.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/integration/test_guardrails_output.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router.py -q`

## Test Specification

New `packages/ai-parrot/tests/bots/test_invoke_delegates_to_ask.py` (copy the offline helpers from
`test_intent_router_ask_routing.py`; do not import them):

- `test_invoke_delegates_once_with_lean_defaults` — `bot.ask = AsyncMock(return_value=sentinel)`; assert the
  result is the sentinel and the keyword arguments — AC-1, AC-2.
- `test_invoke_caller_overrides_defaults` — AC-2.
- `test_invoke_maps_response_model` / `test_invoke_explicit_structured_output_wins` — AC-3.
- `test_invoke_binds_and_restores_identity` — mirror `test_identity_bound_before_routing` (line 202) — AC-4.
- `test_invoke_uses_routed_context` / `test_invoke_direct_reply_skips_llm` — mirror the `ask` tests at lines
  119 and 149 — AC-5.
- `test_invoke_inside_internal_guard_never_routes` — AC-6.
- `test_invoke_emits_invoke_events` / `test_invoke_failure_emits_failed_event` — use `_record(bot)` — AC-7.
- `test_invoke_structured_turn_is_persisted` — a client returning a `BaseModel` instance as `output`; assert one
  stored turn for the session — AC-8.

In `test_intent_router_ask_routing.py`: replace `test_invoke_never_routes` with `test_invoke_routes` (the hook is
awaited once) and keep the module docstring accurate.

In `test_glossary_mixin.py`: add or adapt one test asserting `_enter_glossary` is awaited once for an
`invoke()` call — AC-9.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (task 1 shifts `base.py` lines slightly).
2. `ruff check --fix` and `black -l 120` on the touched Python files; run the validation commands.
3. Commit only the listed files:
   `fix(basebot-invoke-parity): HOTFIX-9c6ba3259c6a-2 — BaseBot.invoke() delegates to ask()`.

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 661s · Tokens: 7818265 in / 25597 out

Implemented in commit `52f34ebfe0`. Status **done-with-issues**.

**Issue — `VoiceBot.invoke()` is broken** (`issue:a964c443709e`, major): `VoiceBot.ask` is an async generator and
`VoiceBot` inherits `BaseBot.invoke`, which now awaits `self.ask`, so the call raises `TypeError`. Not fixed here:
`bots/voice.py` is outside this task, and the Implementation Notes say to record an incompatible override.

Changed assertions, each caused by the delegation:
- `test_intent_router_ask_routing.py`: `test_invoke_never_routes` → `test_invoke_routes` (FEAT-1003 AC7 superseded).
- `test_finalize_persist_turn.py`: `invoke` no longer renders the `get_response` markdown wrapper (three tests now
  assert it only for `conversation`; with structured output `response.response` is `None`), and the output
  guardrails run once instead of twice.
- `test_glossary_mixin.py`: the fake base's `invoke` delegates to `ask`; added `test_invoke_enters_glossary_once`.
- `test_guardrails_input_migration.py`: a blocked input now returns `ask()`'s refusal text.

Validation:
- Task tier (engine-run, on the attempt worktree): 197 passed.
- The merge-tier selection from task 1 (the engine run times out on it) was run by hand with and without this
  task's source change: no new failures.

### Follow-up (requested by the operator): issue resolved, status now done

`c1f8562920` fixes `issue:a964c443709e` (`VoiceBot.invoke()` runs a text turn) together with `issue:e354f1de1646`
(internal LLM calls are one bare client call, tools off), `issue:3d407b630336`, `issue:454b14c3166f` and
`issue:6b337dba898a`. `2f848dac67` fixes `issue:cc5ece209be8` (review checkpoint accepts a `feature_id`).

Validation: 248 related core test files, one process each; the 57 with failures re-run on the pre-fix source
(`a26848491d`). The only two differences were load-related and pass on re-run. `test_jira_standup.py` hits the
150 s limit on both sides. These commits have had no independent code review.
