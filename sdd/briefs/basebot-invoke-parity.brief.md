---
kind: brief
slug: basebot-invoke-parity
key: 9c6ba3259c6a
base_branch: dev
source:
  type: ledger
  ref: "issue:9c6ba3259c6a"
  url: null
jira_issue_key: null
ledger_issue: "issue:9c6ba3259c6a"
ledger_issues: ["issue:9c6ba3259c6a"]
claim_actor: agent:sdd-brief
created: '2026-12-10'
---

# Brief: BaseBot.invoke() delegates to ask() and reaches parity

## Problem

Ledger `issue:9c6ba3259c6a` (tech_debt, major, discovered from `spec:FEAT-1007`, about
`sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.invoke`), verbatim:

> BaseBot.invoke (bots/base.py:1005) differs from ask (bots/base.py:1544) in two verified ways:
> - It never calls _resolve_routed_context; only ask (:1764) and ask_stream (:2693) do, so the pre-LLM intent
>   router (FEAT-1003) does not run for invoke.
> - It takes no permission_context parameter and is not decorated with scoped_permission_context, so the caller
>   identity is not bound for the call and not restored after it.
>
> Not compared: guardrails, events, skill triggers, memory and tool handling. A full parity audit against ask()
> is part of the work.
>
> Owner decision (Jesus Lara, 2026-12-10): invoke() needs migration and/or replacement.

Callers that reach an agent through `invoke()` (`AgentCrew`, the flows orchestrator, `AgentTool`, the factory
builders, `Agent` report helpers, `DocumentAgent`) get an ungoverned turn: no intent routing, no caller identity
for tools, no invoke lifecycle events.

## Root cause

`BaseBot.invoke` (`packages/ai-parrot/src/parrot/bots/base.py:1005-1270`) is a second, hand-maintained copy of the
turn pipeline, written as the "simplified" entry point. Every feature added to `ask()` afterwards had to be ported
by hand, and most were not. Intent routing was left out on purpose by FEAT-1003 (its AC7,
`sdd/specs/ontology-intent-router-fixes.spec.md:85-87`): the router's own LLM fallbacks call `self.invoke()`
(`packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:368` and `:661`), so routing inside `invoke()` would
recurse. The duplicated body is the cause; the recursion is the reason nobody could close the gap cheaply.

## Research findings

Verified on `origin/dev` @ `502d7e6136`.

**Parity audit, `invoke()` against `ask()`** (line numbers in `packages/ai-parrot/src/parrot/bots/base.py`):

| Concern | `ask()` | `invoke()` |
|---|---|---|
| Caller identity | `permission_context` param, `@scoped_permission_context` (:1543), `bind_ambient_permission_context` (:1763) | none |
| Tool identity on the client | `client._permission_context = ...` (:2010) | never set, although `invoke()` runs tools (`execute_llm_call(client, "ask", ...)` at :1186 with the client's default tool handling) |
| Intent routing (FEAT-1003) | `_resolve_routed_context` (:1764) | never |
| Invoke lifecycle events (FEAT-176/971) | `BeforeInvokeEvent` (:1786), `AfterInvokeEvent`, `InvokeFailedEvent` | none |
| Structured output | continues through the output pipeline and persistence | `return response` at :1205 — skips `get_response`, the OUTPUT guardrail pipeline, `_persist_finalized_turn`, `_complete_agent_memory` and `EVENT_TASK_COMPLETED` |
| Token budget scope (FEAT-550) | `_bind_question_scope` (:2030) | none |
| Skill scope and `/trigger` (FEAT-707) | `enter_active_skill_scope`, `_enter_skill_tenant`, `_skill_turn_for` | none |
| `persist_turn` | supported | not supported |
| `_on_pre_ask` / `_on_post_ask` hooks, tool-activity guard | yes | no |
| KB and user context | `_build_kb_context`, `_build_user_context` | none |
| Vector context, output-mode formatting | yes | none (by design) |

Same in both: HITL journal scope, tenant binding, task-turn scope, agent-memory scope, INPUT guardrail pipeline,
history load and compaction, finalized-turn persistence (non-structured path).

**Internal LLM calls that go through `self.invoke()`** — each becomes a recursion or a mis-routed turn once
`invoke()` runs the `ask()` pipeline:

- `IntentRouterMixin._llm_disambiguate_output_mode` — `intent_router.py:368`, reached from `_resolve_output_mode`,
  which `ask()` calls at `base.py:1681`.
- `IntentRouterMixin._llm_route` — `intent_router.py:661`, reached from `_resolve_routed_context` (`base.py:1764`).
- `AbstractBot` store routing — `packages/ai-parrot/src/parrot/bots/abstract.py:5504` passes
  `invoke_fn=self.invoke` to `self._store_router.route(...)` while building vector context.

**Wrappers around `invoke()`**: `GlossaryMixin.invoke` (`bots/mixins/glossary.py:332`) wraps `super().invoke`, and
`GlossaryMixin.ask` (`:270`) wraps `super().ask` — after delegation the glossary would be entered twice.
`ExpertAgent.invoke` (`experts/agent.py:82`) nests the same `usage_component`, which is harmless.
`DatabaseAgent.invoke` (`bots/database/agent.py:954`) and `PandasAgent.invoke` (`bots/data.py:1247`) already
delegate to `ask()`.

**In-repo callers of a bot's `invoke()`**: `bots/flows/crew/crew.py:1640`, `bots/flows/agents/orchestrator.py:411`,
`tools/agent.py:241`, `bots/factory/builders/base.py:130`, `bots/factory/orchestrator.py:217`, `bots/agent.py:666`,
`bots/document.py:347` and `:660`.

**Related ledger issues on the same file** (not in this brief): `issue:a43f979e22d4` (routing failure emits
`InvokeFailedEvent` without `BeforeInvokeEvent`), `issue:8ec31b69a874` (HITL clarification turn not persisted).
After this brief both also apply to `invoke()`.

**Cross-feature**: `sdd/specs/declarative-ontology-agent.spec.md` (FEAT-1007, not yet decomposed into tasks)
specifies `OntologyAgent.invoke` (M7) as a bridge that binds the caller and runs the router itself, then calls
`super().invoke(question, vector_context=<routed context>, **kwargs)`. Once this brief lands, that override would
route twice; M7 must shrink to the turn-scope wrapper. That spec is not edited here.

## Decisions

Owner answers (Jesus Lara, 2026-12-10):

1. **Approach — delegate `invoke()` to `ask()`.** `invoke()` becomes a thin wrapper; parity by construction.
   Accepted consequences: `invoke()` callers gain KB and user context, skill triggers, output-mode resolution,
   the budget scope and invoke lifecycle events.
2. **Routing — route, with a re-entrancy guard.** The internal LLM calls listed above are marked so they skip
   routing. FEAT-1003's AC7 (`test_invoke_never_routes`) is superseded: `invoke()` routes; only an internal call
   does not.
3. **Scope — every audited gap is in this brief** (tool identity, structured-output early return, lifecycle
   events, budget / skills / `persist_turn`). Delegation closes all of them.

Design choices derived from those answers (mine, not the owner's):

- The guard is a core ContextVar scope (`parrot.bots.internal_call`), honoured in `ask()` / `ask_stream()`
  themselves, so it covers every routing mixin and the store router, not only `IntentRouterMixin`.
- Inside the guard, `ask()` skips intent routing **and** output-mode resolution including the agent default
  mode: an internal call needs the raw LLM text, as the old `invoke()` returned it.
- `invoke()` pins `use_vector_context=False` and `return_sources=False` unless the caller passes them, keeping
  the documented "no vector context" contract.
- `invoke()` returns what `ask()` returns. The `get_response` markdown wrapper on `response.response` and the
  `"invoke"` method label on guardrail calls go away with the duplicated body.

## Fix plan

1. **HOTFIX-9c6ba3259c6a-1** — internal-LLM-call guard: new `parrot/bots/internal_call.py`; `ask()` and
   `ask_stream()` skip output-mode resolution and intent routing inside it; the three internal call sites enter it.
2. **HOTFIX-9c6ba3259c6a-2** — `BaseBot.invoke` delegates to `self.ask` with `permission_context`; abstract
   signature and docstrings updated; `GlossaryMixin.invoke` removed; affected tests updated. Depends on task 1.

## Validation commands

```bash
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_invoke_delegates_to_ask.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_bot_history_wiring.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/test_skill_turn_wiring.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/test_guardrails_input_migration.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/integration/test_guardrails_output.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router.py -q
PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/bots/test_intent_router_output_mode.py -q
```
