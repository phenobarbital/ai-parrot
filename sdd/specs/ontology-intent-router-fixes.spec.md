---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-tools]
tags: [intent-router, ontology, prompt-builder, agenttalk, identity, agents]
docs:
  policy: required
  pages:
    - wiki/bots/agents/ontology-agent.md
    - wiki/architecture/09-ontologic-rag.md
  api_modules:
    - parrot.bots.mixins.intent_router
    - parrot.registry.capabilities.models
---

# Feature Specification: Ontology agent and IntentRouterMixin fixes — routing on ask()/ask_stream(), PromptBuilder migration

**Feature ID**: FEAT-1003
**Date**: 2026-12-09
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-998 shipped the company ontology agent (`agents/ontology_agent.py`, registered as
`ontology-agent`). Its governed core works: called directly, `ontology_process()` matched 21 of
27 scripted questions in two consecutive live runs (`examples/ontology_agent/TEST_SCRIPT.md`).
A user talking to the agent never reaches that core, though, and when the core does run its result
is thrown away:

- **KI-3 — the router never runs on the public entry points.** `IntentRouterMixin` intercepts only
  `conversation()` (`intent_router.py:375-405`). `BaseBot.ask()` / `ask_stream()` — the methods
  AgentTalk calls (`handlers/agent.py:2788`, `:3702`) and the ones `conversation()`'s own
  deprecation note points to (`base.py:482-486`) — neither call the mixin nor delegate to
  `conversation()`. Measured: router ran in 0/4 `ask()` calls. FEAT-070 specified interception of
  `conversation()`/`ask()` (`sdd/specs/intent-router.spec.md:26`); only `conversation()` was built.
- **KI-4 — the routed result is dropped.** The agent passes a custom 111-character `system_prompt`
  (`ontology_agent.py:81-85`), which turns off `BasicAgent`'s default `PromptBuilder`
  (`bots/agent.py:129-133`). On the legacy `Template` path the only slot for routed context is
  `$context` (`abstract.py:5010-5011`), and that prompt has none. Even through `conversation()`, a
  successful `ok` envelope was answered "No dispongo de la información" (0/2 reached the LLM).
- **KI-5 — no identity.** `name` is the generic `Agent`; the prompt names no purpose or chapters, so
  "what can you do?" returns the provider's self-description.
- **Identity over HTTP.** Once routing runs in `ask()`, the agent would still deny every HTTP
  question: AgentTalk drops any client-supplied `permission_context` (`agent.py:2530`) and passes
  none of its own, so `ontology_process()` sees no identity (`ontology_agent.py:220-222`). `ask()`
  also binds the identity only just before the LLM call (`base.py:1983`), after context assembly.
- **KI-1 — no current date in the selection prompt** (`ontology_agent.py:429-435`): "el mes pasado"
  was resolved to 2023-10 and answered `ok` for it.
- **KI-2 — Jira selections are rejected.** For Jira operations Gemini fills `clarification` together
  with `operation_id`, and empty strings for unused fields (`employee_id: ""`, `start_date: ""`).
  `CompanySelection`'s XOR validator and `CompanyArguments`' pattern/date types reject the whole
  selection (`models.py:38-71`), so the Operations chapter is unreachable in connected mode too.
- **KI-6 — demo data disagrees.** The seed maps E001 Ana/Finance, E002 Bruno/People, E003
  Carla/Operations (`company.seed.json:207-209`); the directory fixture says E001 Alex/Operations,
  E002 Sam/Finance and has no E003 (`workforce.fixture.json:4-11`).
- **KI-7 — docs describe the broken path** (`wiki/bots/agents/ontology-agent.md:134`, `:298`).

### Goals

- **G1** — Router-based agents route on `ask()` and `ask_stream()`, after the input guardrail and
  with the caller's identity bound, through one extension hook; agents whose router is inactive
  (or that have no router) behave exactly as before.
- **G2** — The ontology agent renders its prompt with `PromptBuilder` (the `rag` preset), states its
  identity and chapters, and relays every governed outcome (`ok`, `ambiguous`, `denied`,
  `auth_required`, `tool_failed`, unavailable) faithfully.
- **G3** — AgentTalk forwards the server-resolved caller identity (roles from the session, never from
  the request body) to `ask()`, `ask_stream()` and `followup()`.
- **G4** — The selection step resolves relative periods against today's date and accepts the
  structured output the model actually returns for Jira operations.
- **G5** — The demo directory fixture agrees with the seed's identity mapping, and the wiki and the
  test script describe the fixed behavior.

### Non-Goals (explicitly out of scope)

- Changing the governed core: authorization, the policy executor, the graph patterns and the
  terminal states of `ontology_process()` stay as FEAT-998 built them.
- Removing or rewriting the mixin's `conversation()` override. `conversation()` is deprecated
  (`base.py:482-486`); it keeps routing through its override and does not call the new hook.
- Deferred: routing inside `invoke()` — the router's own LLM fallback calls `self.invoke()`
  (`intent_router.py:603`, `:634`); routing there would recurse. Build it only if a router agent
  is served through `invoke()`.
- Deferred: identity forwarding in the legacy chat handler (`handlers/chat.py:449`) — only
  AgentTalk is in scope; extend when a router agent is served through that endpoint.
- Deferred: persisting a HITL clarifying question to conversation history — parity with the
  current `conversation()` behavior, which does not persist it either.
- Deferred: LLM-free rendering of `denied`/`ambiguous` envelopes — the grounding rules (M5) relay
  them; build a deterministic renderer only if live runs show the LLM paraphrasing a denial into
  data.
- Deferred: `PandasAgent` routing — it mixes `IntentRouterMixin` in (`bots/data.py:491`) but never
  calls `configure_router()`, so the new hook is a no-op for it.
- Deferred: `test_ontology_company_policy` resolving `plugins/tools/nextstop/employee.py` from the
  local checkout (FEAT-998 note) — an environment dependency, not a defect of this feature.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:483326b91799c8c01528bf73969da0c693b1811a86f6fec233c651e7407d1bca evaluation_digest=sha256:e11fa17149ecf8af04c4741ca46325c2ad7c18c7144dc42d76e2ce56a214ae6e rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**One routing hook, called by `ask()` and `ask_stream()`.** `AbstractBot` gains
`_resolve_routed_context(question)`, a no-op that returns `None` — the same extension-point
pattern as `_resolve_output_mode()` (`abstract.py:5453`, called at `base.py:1681`), which
`IntentRouterMixin` already overrides. `BaseBot.ask()` and `ask_stream()` call it once per turn,
**immediately after the input-guardrail block** (`base.py:1759`, `:2653`):

1. bind the caller identity first — `bind_ambient_permission_context(permission_context)`
   (`ambient_context.py:22`); both methods are `@scoped_permission_context` (`base.py:1543`,
   `:2478`), so the binding is restored when the call ends. The later bind at `base.py:1983` /
   `:2797` stays as is (idempotent);
2. `routed = await self._resolve_routed_context(_skill_question)` — the question with any
   `/trigger` command already stripped (`base.py:1691`, `:2589`);
3. `routed.direct_reply` set (HITL) → return it with no LLM call: `ask()` returns a zero-token
   `AIMessage` built with `_build_direct_skill_response` (`base.py:1346-1369`) whose `provider` is
   `"intent-router"` and whose metadata carries the routing decision and trace; `ask_stream()`
   yields the text and then that `AIMessage`, the pattern at `base.py:2600-2609`. Because this
   happens before `BeforeInvokeEvent` (`base.py:1764`), the turn emits no invoke events — the same
   as a guardrail-blocked input (`base.py:1742-1758`), and FEAT-971's one-terminal-event rule is
   kept;
4. `routed.context` set → it replaces the vector context: the `_build_vector_context(...)` call
   (`base.py:1830`, `:2709`) is skipped and `vector_context = routed.context`, exactly what
   `conversation()` does with `injected_context` (`base.py:701-717`). Under a `PromptBuilder` it
   lands in `<knowledge_context><documents>` (`abstract.py:2019-2033`); on the legacy path in
   `$context` (`abstract.py:5010-5011`);
5. the final `AIMessage` carries `metadata["routing_decision"]` and `metadata["routing_trace"]`, as
   `conversation()` does (`base.py:856-864`).

Running after the guardrail means a blocked input never executes a business operation, and the
router sees the same question the LLM will. `invoke()` (whose own input pipeline is at
`base.py:1127`) never calls the hook.

**IntentRouterMixin implements the hook.** Inactive → `super()` (returns `None`). Active → one
`self._route(question)` (`intent_router.py:409`); a HITL decision becomes
`RoutedContext(direct_reply=self._build_hitl_question(...))` (`:1221`); anything else becomes
`RoutedContext(context=...)`. Exceptions from `_route` propagate, as they do from
`conversation()` today — a governed agent must not silently fall back to unrouted retrieval.
`configure_router()` also warns once when the bot has no `PromptBuilder` and its
`system_prompt_template` contains neither `$context` nor `${context}`, the silent-drop condition
behind KI-4.

**AgentTalk passes the authenticated identity.** Next to the tenant resolution
(`agent.py:2543`), the handler builds
`permission_context_for(self.request, await get_scope_resolver(app).resolve(self.request))`
(`caller_context.py:29`; roles come from the server session, never from the request) and passes
`permission_context=` to `bot.ask(...)`, `bot.followup(...)` (which forwards to `ask()`,
`bots/agent.py:1519`) and `_handle_stream_response(...)` (whose `**kwargs` reach
`bot.ask_stream(...)`, `agent.py:3702`). Failure handling mirrors `with_request_caller`
(`caller_context.py:65-87`): `web.HTTPException` propagates; any other exception logs a warning
and continues with `permission_context=None` (anonymous — identity failures never widen access).
The client-supplied `permission_context` keeps being dropped (`agent.py:2530`). The a2ui and
deeplink handlers already pass a `permission_context` (`a2ui.py:187`, `deeplink.py:155`).

**The ontology agent moves to PromptBuilder.** Its `__init__` stops setting `system_prompt` and
sets `prompt_preset="rag"` (`builder.py:151`: identity, security, knowledge, user session,
`KNOWLEDGE_SCOPE_LAYER` fed by `$capabilities`, `RAG_GROUNDING_LAYER` with its
`$extra_rag_rules` slot, no tools layer), plus `name`, `role`, `goal` and `capabilities` (the four
chapter descriptions already in `_CHAPTER_DESCRIPTIONS`, `ontology_agent.py:55-60`). A class
attribute `extra_rag_rules` (read at `abstract.py:1958`) tells the model how to relay each
governed outcome; its text is fixed in §3 Module 5.

**Selection robustness.** `_select_operation` adds today's ISO date and an instruction to resolve
relative periods against it. `CompanyArguments` maps blank strings to `None` before validation.
`CompanySelection` gains a required, first-declared `decision: Literal["operation",
"clarification"]`; the side the decision names must be non-empty and the other side is discarded,
so a stray `clarification` next to an `operation` decision no longer rejects the selection, while
a real clarification is still a clarification (the two-chapter guard rail X1 keeps working).
Authorization is untouched: the operation must still be in the caller's catalog
(`ontology_agent.py:237`), have exactly its declared arguments (`:449-456`), and pass the
executor's `AuthorizationChecker`.

### Component Diagram

```
AgentTalk POST ──permission_context_for(request, scope)──┐
                                                         ▼
BaseBot.ask() / ask_stream()   (@scoped_permission_context)
  ├─ _skill_turn_for → input guardrail (blocked → return, no routing)
  ├─ bind_ambient_permission_context(permission_context)
  ├─ _resolve_routed_context(question) ──► IntentRouterMixin._resolve_routed_context
  │        │                                   └─ _route → _fast_path → _run_graph_pageindex
  │        │                                        └─ CompanyOntologyAgent.ontology_process
  │        ├─ direct_reply → zero-token AIMessage (no LLM)
  │        └─ context → vector_context (skip _build_vector_context)
  ├─ create_system_prompt → PromptBuilder "rag" → <knowledge_context><documents>…
  └─ LLM call → AIMessage(metadata: routing_decision, routing_trace)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractBot._resolve_output_mode` | pattern reused | `abstract.py:5453`; the new hook sits next to it |
| `BaseBot.ask` / `ask_stream` | modifies | call the hook after the guardrail; consume `RoutedContext` |
| `IntentRouterMixin` | modifies | implements the hook; warns on the legacy silent-drop prompt |
| `parrot.registry.capabilities.models` | extends | new `RoutedContext` model next to `RoutingDecision`/`RoutingTrace` |
| `bind_ambient_permission_context` | uses | earlier bind in `ask()`/`ask_stream()` |
| `permission_context_for` / `get_scope_resolver` | uses | AgentTalk identity, same as `with_request_caller` |
| `PromptBuilder.rag` + `extra_rag_rules` | uses | ontology agent prompt |
| `CompanySelection` / `CompanyArguments` | modifies | `decision` discriminator, blank-string normalization |

### Data Models

```python
# packages/ai-parrot/src/parrot/registry/capabilities/models.py
class RoutedContext(BaseModel):
    """What intent routing produced for one ask()/ask_stream() turn."""
    context: Optional[str] = None
    direct_reply: Optional[str] = None
    decision: Optional[RoutingDecision] = None
    trace: Optional[RoutingTrace] = None

# agents/ontology_agent_support/models.py
class CompanySelection(BaseModel):
    decision: Literal["operation", "clarification"]
    operation_id: str | None = None
    arguments: CompanyArguments
    clarification: str | None = None
```

### New Public Interfaces

`RoutedContext` (above) is the only new public symbol. `_resolve_routed_context` is a protected
extension point for bot mixins, like `_resolve_output_mode`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: `RoutedContext` model | R7 | `RoutingDecision`, `RoutingTrace` as field types — verified: `registry/capabilities/models.py:89`, `:133`. Nothing carries a routed turn across a hook: Does NOT Exist `RoutedContext` (query: `grep -rn "RoutedContext" packages/*/src agents`) | G1, AC1–AC3 | 1 model + 1 validator | ~20 |
| M2: entry-point routing in `BaseBot` | R7 | hook pattern `_resolve_output_mode` — `abstract.py:5453`, `base.py:1681`; `bind_ambient_permission_context` — `tools/ambient_context.py:22`; `_build_direct_skill_response` — `base.py:1347`; injected-context branch — `base.py:701-717`. Does NOT Exist `_resolve_routed_context` (query: `grep -rn "_resolve_routed_context" packages/*/src`) | G1, AC1–AC7 | default hook + call sites in `ask()` and `ask_stream()` | ~70 |
| M3: `IntentRouterMixin` hook + legacy warning | R7 | `_route` — `intent_router.py:409`; `_build_hitl_question` — `:1221`; `configure_router` — `:166`. Does NOT Exist `IntentRouterMixin.ask` / `.ask_stream` (query: `grep -nE "def ask" intent_router.py`) | G1, AC1, AC3, AC8, AC9 | 1 override, 1 warning | ~35 |
| M4: AgentTalk caller identity | R7 | `permission_context_for` — `handlers/caller_context.py:29`; `get_scope_resolver` — `handlers/scope.py:181`; failure handling of `with_request_caller` — `caller_context.py:65-87`. New: the fail-closed branch and the three call sites. Does NOT Exist: AgentTalk passing `permission_context=` (query: `grep -n "permission_context=" packages/ai-parrot-server/src/parrot/handlers/agent.py` → no lines) | G3, AC10 | compute once with a failure branch, pass 3 kwargs | ~15 |
| M5: ontology agent on `PromptBuilder` | R2 | `PromptBuilder.rag` — `bots/prompts/builder.py:151`; `prompt_preset` — `abstract.py:396`, `:645-648`; identity kwargs — `abstract.py:541-545`; `extra_rag_rules` — `abstract.py:1958`, `RAG_GROUNDING_LAYER` — `prompts/domain_layers.py:194`; `_CHAPTER_DESCRIPTIONS` — `ontology_agent.py:55` | G2, AC11, AC12 | constructor kwargs + one rules constant | ~30 |
| M6: selection robustness | R7 | `CompanyArguments` / `CompanySelection` — `agents/ontology_agent_support/models.py:33`, `:53`; date from stdlib `datetime.date.today` (R3). Does NOT Exist `CompanySelection.decision` (query: `grep -n "decision" agents/ontology_agent_support/models.py`) | G4, AC13–AC16 | 2 validators, 1 field, 2 prompt lines | ~35 |
| M7: demo fixture alignment | R6 | `agents/ontology_agent/workforce.fixture.json:4-11`; seed `company.seed.json:207-209` | G5, AC17 | data only | ~8 |
| M8: documentation and test script | R6 | `wiki/bots/agents/ontology-agent.md:134`, `:298`; `wiki/architecture/09-ontologic-rag.md:293`; `examples/ontology_agent/TEST_SCRIPT.md:144-173` | G5, AC18 | prose | — |

Totals: 8 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 2 · new 5 · deferred 6 · est. new LOC ~213

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model and validator fixed in the skeleton below | — |
| M2 | no | — | edits the `ask()`/`ask_stream()` turn lifecycle (guardrail, events, `finally`); needs judgment at each edit site |
| M3 | yes | override and warning condition fixed below | — |
| M4 | yes | exact call, failure handling and the three call sites fixed below | — |
| M5 | yes | kwargs and the rules text fixed below | — |
| M6 | yes | validators, field order and prompt lines fixed below | — |
| M7 | yes | target names/departments fixed below | — |
| M8 | no | — | prose that must match the implemented behavior |

### Module 1: `RoutedContext` model
- **Path**: `packages/ai-parrot/src/parrot/registry/capabilities/models.py`
- **Responsibility**: carry one turn's routing outcome from the hook to `ask()`/`ask_stream()`.
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # modifies registry/capabilities/models.py — insert before line 147 `class IntentRouterConfig(BaseModel):`
  class RoutedContext(BaseModel):
      """Outcome of intent routing for one ask()/ask_stream() turn (FEAT-1003).

      ``context`` replaces the turn's vector context; ``direct_reply`` is returned to the
      user without an LLM call (HITL clarification). At most one of the two is set; both
      ``None`` means routing produced nothing and normal retrieval runs.
      """
      context: Optional[str] = None
      direct_reply: Optional[str] = None
      decision: Optional[RoutingDecision] = None   # verified: models.py:89
      trace: Optional[RoutingTrace] = None         # verified: models.py:133

      @model_validator(mode="after")
      def _at_most_one_payload(self) -> "RoutedContext":
          """Raise ValueError when both ``context`` and ``direct_reply`` are set."""
  ```

### Module 2: Entry-point routing in `BaseBot`
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`, `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: call the routing hook once per `ask()`/`ask_stream()` turn, after the input
  guardrail and with identity bound; use its result instead of vector retrieval; short-circuit a
  HITL reply; expose routing metadata.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # modifies abstract.py — new method directly after _resolve_output_mode (verified: abstract.py:5453)
  async def _resolve_routed_context(self, question: str) -> "Optional[RoutedContext]":
      """Extension point for pre-LLM intent routing on ask()/ask_stream() (FEAT-1003).

      Default: no-op, returns None, so ask()/ask_stream() behave exactly as before.
      IntentRouterMixin overrides it and chains super() when inactive; it is the
      cooperative-MRO terminal of that chain. Never called from invoke() (the router's
      own LLM fallback calls invoke()) or from conversation() (the mixin's
      conversation() override already routes there).
      """

  # modifies base.py, BaseBot.ask() — after `prompt_for_llm = _input_outcome.content` (base.py:1759)
  #   bind_ambient_permission_context(permission_context)      # verified: ambient_context.py:22
  #   _intent_routed = await self._resolve_routed_context(_skill_question)
  #   if _intent_routed is not None and _intent_routed.direct_reply is not None:
  #       reply = self._build_direct_skill_response(...)        # verified: base.py:1347
  #       reply.provider = "intent-router"; reply.metadata = {"routing_decision": ..., "routing_trace": ...}
  #       return reply                                           # before BeforeInvokeEvent (base.py:1764)
  # at the vector step (base.py:1829-1840): routed context → vector_context, vector_meta = routed, {}
  # after `response.turn_id = turn_id` inside ask() (base.py:2104): attach routing_decision / routing_trace
  #
  # modifies base.py, BaseBot.ask_stream() — same three edits:
  #   after base.py:2653; HITL → yield text, yield AIMessage, return (pattern base.py:2600-2609);
  #   vector step base.py:2708-2718; metadata after `ai_message.turn_id = _turn_id` (base.py:3056)
  ```

### Module 3: `IntentRouterMixin` hook and legacy-prompt warning
- **Path**: `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py`
- **Responsibility**: route `ask()`/`ask_stream()` turns when active; warn when routed context
  cannot reach the LLM.
- **Depends on**: Modules 1 and 2.
- **Interface Skeleton**:
  ```python
  # modifies intent_router.py — new method before `# ── Core Routing ──` (verified: intent_router.py:407)
  async def _resolve_routed_context(self, question: str) -> Optional[RoutedContext]:
      """Route one ask()/ask_stream() turn (FEAT-1003).

      Inactive (`_router_active` False) → ``await super()._resolve_routed_context(question)``.
      Active → exactly one ``self._route(question)`` (verified: intent_router.py:409).
      HITL decision → RoutedContext(direct_reply=self._build_hitl_question(question,
      decision.candidates), decision=..., trace=...) (verified: intent_router.py:1221).
      Otherwise → RoutedContext(context=context, decision=..., trace=...).
      Exceptions from _route propagate (no fallback to unrouted retrieval).
      """

  # modifies configure_router() (verified: intent_router.py:166-181), after the
  # "Intent router configured and active." log line:
  #   when getattr(self, "_prompt_builder", None) is None and neither "$context" nor
  #   "${context}" occurs in getattr(self, "system_prompt_template", "") → logger.warning
  #   naming self.name: routed context will not reach the LLM on the legacy prompt path.
  ```

### Module 4: AgentTalk caller identity
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: pass the server-resolved `PermissionContext` to every bot turn AgentTalk
  starts.
- **Depends on**: nothing new (works with Module 2 to reach the router).
- **Interface Skeleton**:
  ```python
  # modifies agent.py:38 — extend the import:
  from parrot.handlers.caller_context import permission_context_for, with_request_caller
  # get_scope_resolver is already imported (agent.py:54)

  # modifies agent.py — directly after `tenant = await resolve_request_tenant(app, self.request)` (agent.py:2543):
  #   try:
  #       permission_context = await permission_context_for(
  #           self.request, await get_scope_resolver(app).resolve(self.request))
  #   except web.HTTPException:
  #       raise
  #   except Exception:  # identity failures never widen access
  #       self.logger.warning(<agent_name>, exc_info=True); permission_context = None
  # then add `permission_context=permission_context,` to:
  #   `return await self._handle_stream_response(` (agent.py:2748)  → reaches bot.ask_stream via **kwargs (agent.py:3702)
  #   `response: AIMessage = await bot.followup(` (agent.py:2770)   → forwarded to ask() (bots/agent.py:1519)
  #   `response: AIMessage = await bot.ask(` (agent.py:2788)
  # `data.pop("permission_context", None)` (agent.py:2530) stays, so the body can never supply it.
  ```

### Module 5: Ontology agent on `PromptBuilder`
- **Path**: `agents/ontology_agent.py`
- **Responsibility**: render the agent's prompt with the `rag` preset, give it an identity, and fix
  how governed outcomes are relayed.
- **Depends on**: Modules 2–3 (for the context to arrive through `ask()`).
- **Interface Skeleton**:
  ```python
  # modifies ontology_agent.py — module constant after _CHAPTER_DESCRIPTIONS (verified: ontology_agent.py:55-60)
  _GOVERNED_OUTCOME_RULES = """Governed company operations:
  - <knowledge_context> holds the result of exactly one authorized company operation, or the reason none ran. It is the only source of company facts.
  - "Access denied: ..." means the user is not authorized for that request: say so, give no data, do not guess it.
  - "Ambiguous reference ..." means no operation ran: ask the user for one chapter, an explicit period with its year, or an employee id (E###), and list the chapters you cover.
  - "Authorization required for ..." means the user must authenticate first: relay the link exactly.
  - An unavailability or error message means the company source is unavailable now: say so, never answer from memory.
  - Quote amounts, currencies, dates and ids exactly as given; never merge currencies.
  - Never state or infer identity, roles or authorization rules beyond what the context says."""

  class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):  # verified: ontology_agent.py:64
      extra_rag_rules: str = _GOVERNED_OUTCOME_RULES   # read at abstract.py:1958 → RAG_GROUNDING_LAYER

      def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
          """Configure inert services; the prompt comes from the PromptBuilder `rag` preset.

          Replaces the `system_prompt` setdefault (ontology_agent.py:81-85) with
          setdefaults for: name="Company Ontology Agent", prompt_preset="rag",
          role="the governed assistant for the demo company's finance, HR directory,
          labor records and Jira operations", goal="Answer company questions only from
          the governed operation result provided for each request.", capabilities=one
          "- <chapter>: <description>" line per _CHAPTER_DESCRIPTIONS entry.
          A caller-supplied system_prompt still wins (legacy path) — not set here.
          """
  ```

### Module 6: Selection robustness
- **Path**: `agents/ontology_agent.py`, `agents/ontology_agent_support/models.py`
- **Responsibility**: KI-1 (date) and KI-2 (structured output the model really returns).
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # modifies models.py — CompanyArguments (verified: models.py:33)
  @model_validator(mode="before")
  @classmethod
  def _blank_strings_to_none(cls, data: Any) -> Any:
      """Map str values that are empty after strip() to None (dict input only); everything
      else passes through to the existing field validation unchanged."""

  # modifies models.py — CompanySelection (verified: models.py:53-71); `decision` is declared FIRST
  class CompanySelection(BaseModel):
      """One catalog operation or a clarification, chosen explicitly by `decision`."""
      model_config = ConfigDict(extra="forbid")          # unchanged
      decision: Literal["operation", "clarification"]
      operation_id: str | None = None
      arguments: CompanyArguments
      clarification: str | None = None

      @model_validator(mode="after")
      def _validate_decision(self) -> "CompanySelection":
          """Replaces _validate_operation_xor_clarification (models.py:63).
          decision="operation" → operation_id stripped and non-empty, clarification set to None.
          decision="clarification" → clarification stripped and non-empty, operation_id set to None.
          Otherwise ValueError."""

  # modifies ontology_agent.py, _select_operation prompt (verified: ontology_agent.py:429-435):
  #   add f"Today's date: {date.today().isoformat()}.\n" and the sentence
  #   "Resolve relative periods (this month, last month, yesterday) against today's date;
  #    never assume a year the query neither states nor implies relative to today."
  #   plus "Set decision to 'operation' or 'clarification'." ; `from datetime import date` import.
  ```

### Module 7: Demo fixture alignment
- **Path**: `agents/ontology_agent/workforce.fixture.json`, `packages/ai-parrot-tools/tests/test_demo_workforce.py`
- **Responsibility**: the directory fixture's employees match the seed: E001 `Ana Demo` / `Finance`,
  E002 `Bruno Demo` / `People`, and a new E003 `Carla Demo` / `Operations` (no labor records, so
  L6 keeps its "no rows" outcome). Record rows keep their employee ids. Test assertions on the old
  names (`test_demo_workforce.py:85`, `:93`) are updated.
- **Depends on**: nothing.

### Module 8: Documentation and test script
- **Path**: `wiki/bots/agents/ontology-agent.md`, `wiki/architecture/09-ontologic-rag.md`,
  `examples/ontology_agent/TEST_SCRIPT.md`, `examples/ontology_agent/run_test_script.py`
- **Responsibility**: the labor example uses an explicit id ("Muéstrame los contratos del empleado
  E001 vigentes en 2026."); `ask()` binds identity before routing; AgentTalk supplies the
  server-resolved identity; the router intercepts `ask()`/`ask_stream()` through the hook while
  `conversation()` keeps its override; the test script's §4 entry-point table and §5 known
  issues show KI-1–KI-7 resolved, and the runner's known-issue tags are removed.
- **Depends on**: Modules 1–7.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_routed_context_rejects_both_payloads` | M1 | `context` and `direct_reply` together raise |
| `test_ask_uses_routed_context` | M2 | stub hook returns `RoutedContext(context=X)`: `_build_vector_context` not called; X in the system prompt sent to the client; `metadata["routing_decision"]` set |
| `test_ask_stream_uses_routed_context` | M2 | same for `ask_stream()`; final `AIMessage` carries routing metadata |
| `test_ask_direct_reply_skips_llm` | M2 | `direct_reply` → zero-token `AIMessage`, provider `intent-router`, client never called, no `BeforeInvokeEvent` |
| `test_ask_stream_direct_reply_skips_llm` | M2 | yields the text, then the `AIMessage`; client never called |
| `test_blocked_input_never_routes` | M2 | input guardrail blocks → hook not called |
| `test_identity_bound_before_routing` | M2 | inside the hook `ambient_permission_context()` is the `permission_context` passed to `ask()`; the previous binding is restored afterwards |
| `test_hook_default_is_noop` | M2 | bot without the mixin: hook returns `None`, `_build_vector_context` called as before |
| `test_invoke_never_routes` | M2 | `invoke()` does not call the hook |
| `test_mixin_hook_inactive_returns_none` | M3 | `configure_router` not called → `None`, `_route` not called |
| `test_mixin_hook_routes_once` | M3 | active → `_route` called once, context returned |
| `test_mixin_hook_hitl_direct_reply` | M3 | HITL decision → `direct_reply` from `_build_hitl_question` |
| `test_conversation_routes_once` | M3 | `conversation()` on an active router calls `_route` exactly once |
| `test_configure_router_warns_on_legacy_prompt` | M3 | no builder + template without `$context` → one warning; builder present → none |
| `test_agenttalk_passes_caller_identity` | M4 | `ask()` / `ask_stream()` / `followup()` receive the `PermissionContext` from `permission_context_for` |
| `test_agenttalk_ignores_body_permission_context` | M4 | a body `permission_context` is dropped; the server one is passed |
| `test_agenttalk_identity_failure_is_anonymous` | M4 | resolver raises `RuntimeError` → `permission_context=None` + warning; `HTTPForbidden` propagates |
| `test_agent_uses_rag_prompt_builder` | M5 | `prompt_builder` set; configured prompt has the agent name, the four chapters in `<knowledge_scope>` and the governed-outcome rules |
| `test_agent_ask_reaches_governed_context` | M5 | offline `ask()` with the stub selection client and a bound identity: the tool result sits inside `<knowledge_context>` of the prompt sent to the client; a denied case shows `Access denied` there |
| `test_selection_prompt_has_today` | M6 | the recorded `invoke()` prompt contains `date.today().isoformat()` |
| `test_arguments_blank_strings_become_none` | M6 | `employee_id=""`, `start_date="  "` → `None`; `employee_id="employee-1"` still fails |
| `test_selection_decision_discriminator` | M6 | `operation` + stray clarification validates (clarification dropped); `clarification` + operation_id validates (operation_id dropped); empty named side fails; missing `decision` fails; extra field fails |
| `test_recorded_jira_payload_parses` | M6 | the recorded Gemini payload (`jira_count_by_status`, DEMO, 2026-01-01..31, a clarification, blank unused fields) parses and `_selection_arguments_complete` is True |

### Integration Tests
| Test | Description |
|---|---|
| `test_four_chapters_end_to_end` (updated) | existing FEAT-998 flow with `decision` in every stub selection |
| `test_fixture_integrity` (updated) | fixture keeps its shape with the new names and E003 |
| live script (manual, not in the contract) | `python examples/ontology_agent/run_test_script.py` → 27/27; `--ask --case F2 H1 L3 X6` → `router_called=True`, `context_injected=True` |

### Validation Contract

tests:
- packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py
- packages/ai-parrot/tests/bots/test_intent_router.py
- packages/ai-parrot/tests/bots/test_intent_router_no_regression.py
- packages/ai-parrot/tests/bots/test_intent_router_branch.py
- packages/ai-parrot/tests/bots/test_intent_router_output_mode_integration.py
- packages/ai-parrot/tests/bots/test_ask_stream_public_error.py
- packages/ai-parrot/tests/bots/prompts/test_abstractbot_integration.py
- packages/ai-parrot/tests/bots/test_ontology_company_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_policy.py
- packages/ai-parrot-tools/tests/test_demo_workforce.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py
- packages/ai-parrot-server/tests/handlers/test_agent_handler_llm_defaults.py
markers: none

### Test Data / Fixtures

```python
# Recorded Gemini selection for O1 (2026-12-09, gemini-3.5-flash-lite), plus the new field:
RECORDED_JIRA_SELECTION = {
    "decision": "operation",
    "operation_id": "jira_count_by_status",
    "arguments": {"project": "DEMO", "start_date": "2026-01-01", "end_date": "2026-01-31",
                  "employee_id": "", "department": "", "record_kind": None},
    "clarification": "Contaré las incidencias por estado del proyecto DEMO en enero de 2026.",
}
```

The new AgentTalk test follows `packages/ai-parrot-server/tests/handlers/test_agent_handler_llm_defaults.py`,
which monkeypatches `resolve_request_tenant` on the handler module (line 105); patch
`permission_context_for` and `get_scope_resolver` the same way.

---

## 5. Acceptance Criteria

- [ ] **AC1** — With an active router, `ask()` calls `_route` once per turn and the routed context
      reaches the system prompt sent to the client; `_build_vector_context` is not called.
- [ ] **AC2** — Same for `ask_stream()`; both final `AIMessage`s carry `metadata["routing_decision"]`
      and `metadata["routing_trace"]`.
- [ ] **AC3** — A HITL decision returns the clarifying question without any client call: `ask()` as
      a zero-token `AIMessage` (provider `intent-router`), `ask_stream()` as the text followed by
      that `AIMessage`; no invoke events are emitted for that turn.
- [ ] **AC4** — An input blocked by the input guardrail never calls the routing hook.
- [ ] **AC5** — During routing, `ambient_permission_context()` returns the `permission_context`
      given to `ask()`/`ask_stream()`; the caller's previous binding is restored when the call ends.
- [ ] **AC6** — With no router or an inactive one, `ask()`/`ask_stream()` behave as before; the
      existing `test_intent_router*.py` files pass unchanged.
- [ ] **AC7** — `invoke()` never calls `_resolve_routed_context`.
- [ ] **AC8** — `conversation()` on an active router still routes exactly once.
- [ ] **AC9** — `configure_router()` warns once, naming the bot, when there is no `PromptBuilder`
      and `system_prompt_template` has neither `$context` nor `${context}`.
- [ ] **AC10** — AgentTalk passes the `PermissionContext` built by `permission_context_for` to
      `ask()`, `ask_stream()` and `followup()`; a body `permission_context` is still dropped; a
      non-HTTP resolution error yields `permission_context=None` and a warning; an
      `HTTPException` propagates.
- [ ] **AC11** — `CompanyOntologyAgent()` has a `PromptBuilder` from the `rag` preset and no custom
      `system_prompt`; its configured prompt contains `Company Ontology Agent`, the four chapter
      descriptions and the governed-outcome rules.
- [ ] **AC12** — Offline `ask()` with a bound identity puts the governed result inside
      `<knowledge_context>` of the prompt the client receives; a denied request puts
      `Access denied` there and no business data.
- [ ] **AC13** — The selection prompt contains today's ISO date and the relative-period rule.
- [ ] **AC14** — `CompanyArguments` turns blank strings into `None` before validation; non-blank
      invalid values still fail.
- [ ] **AC15** — `CompanySelection` requires `decision`, keeps only the side it names, rejects an
      empty named side, and still forbids extra fields.
- [ ] **AC16** — The recorded Jira payload parses into a complete selection.
- [ ] **AC17** — `workforce.fixture.json` employees match the seed (E001 Ana Demo/Finance, E002
      Bruno Demo/People, E003 Carla Demo/Operations) and `test_demo_workforce.py` passes.
- [ ] **AC18** — The pages in §10 are updated and `parrot sdd techwiki check` passes;
      `TEST_SCRIPT.md` shows KI-1–KI-7 resolved.
- [ ] Every Validation Contract test passes; `ruff check` is clean on every changed file.
- [ ] No breaking change to a public API: `ask()`, `ask_stream()`, `conversation()`, `invoke()`
      and `configure_router()` keep their signatures.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).
- [ ] Manual live check recorded in the task's Completion Note: the runner reports 27/27 on the
      governed path and `router_called=True`, `context_injected=True` for F2, H1, L3 and X6.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.registry.capabilities.models import RoutingDecision, RoutingTrace, RoutingType  # verified: registry/capabilities/models.py:37,89,133
from parrot.tools.ambient_context import bind_ambient_permission_context, ambient_permission_context  # verified: tools/ambient_context.py:22,32; already imported in base.py:64
from parrot.handlers.caller_context import permission_context_for, with_request_caller  # verified: handlers/caller_context.py:29,65; agent.py:38 imports with_request_caller
from parrot.handlers.scope import get_scope_resolver  # verified: handlers/scope.py:181; agent.py:54 imports it as `from .scope import resolve_request_tenant, get_scope_resolver`
from parrot.bots.prompts.builder import PromptBuilder  # verified: bots/agent.py uses PromptBuilder.agent() at :133
from ontology_agent_support.models import CompanyAgentConfig, CompanyPolicy, CompanySelection  # verified: agents/ontology_agent.py:36
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # line 283
    _prompt_builder: Optional[PromptBuilder] = None            # line 308
    # __init__(..., prompt_preset: str = None, ...)            # line 396; installs preset at 645-648
    # self.role / goal / capabilities / backstory / rationale = kwargs.get(...) or ...   # lines 541-545
    async def _configure_prompt_builder(self) -> None:          # line 1906; extra_rag_rules read at 1958
    def _build_prompt(self, user_context: str = "", vector_context: str = "", kb_context: str = "",
                      pageindex_context: str = "", metadata: Optional[Dict[str, Any]] = None, **kwargs)  # line 1989
    async def create_system_prompt(self, user_context: str = "", vector_context: str = "", kb_context: str = "",
                                   pageindex_context: str = "", metadata=None, memory_context=None, **kwargs)  # line 4892; legacy $context at 5010-5011
    async def _resolve_output_mode(self, query: str, ctx: "Optional[RequestContext]") -> "Optional[OutputMode]":  # line 5453

# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):                                     # line 247
    async def conversation(self, question: str, session_id=None, user_id=None, ..., **kwargs) -> AIMessage:  # line 456; pops injected_context 667-669, uses it 701-717, metadata 856-864
    @scoped_permission_context                                  # line 1543
    async def ask(self, question: str, ..., permission_context: Optional[Any] = None, ..., tenant: Optional[str] = None, **kwargs)  # line 1544 / 1558
    #   HITL journal re-entry via BaseBot.ask(self, ...) forwarding **kwargs   1618-1643
    #   _skill_question, _routed_skill_context = await self._skill_turn_for(question)   1691
    #   input guardrail 1735-1758; prompt_for_llm = _input_outcome.content   1759; BeforeInvokeEvent 1764
    #   vector step 1829-1840; client._permission_context = bind_ambient_permission_context(...)  1983
    #   response.session_id / response.turn_id   2103-2104; success AfterInvokeEvent 2354-2361
    @staticmethod
    def _build_direct_skill_response(*, question: str, content: str, user_id: str, session_id: str, turn_id: str) -> AIMessage:  # line 1346-1369
    @scoped_permission_context                                  # line 2478
    async def ask_stream(self, question: str, ...)              # line 2479
    #   _skill_turn_for 2589; direct reply yield pattern 2600-2609; guardrail 2641-2652;
    #   prompt_for_llm 2653; vector step 2708-2718; bind 2797; ai_message.turn_id = _turn_id 3056

# packages/ai-parrot/src/parrot/bots/agent.py
class BasicAgent:  # default PromptBuilder.agent() only when system_prompt is None and no builder (lines 129-133)
    async def followup(self, ..., **kwargs)  # line 1519; returns await self.ask(..., **kwargs)

# packages/ai-parrot/src/parrot/bots/mixins/intent_router.py
class IntentRouterMixin:                                        # line 130
    _router_active: bool = False                                # line 144
    def configure_router(self, config: IntentRouterConfig, registry: CapabilityRegistry) -> None:  # line 166; log at 181
    async def conversation(self, prompt: str, **kwargs: Any) -> Any:  # line 375
    async def _route(self, prompt: str) -> tuple[Optional[str], Optional[RoutingDecision], Optional[RoutingTrace]]:  # line 409
    async def _llm_route(...)                                   # line 582; calls self.invoke at 603/634
    async def _run_graph_pageindex(self, prompt: str, candidates: list[RouterCandidate]) -> Optional[str]:  # line 838
    def _format_non_ok_envelope(envelope: "ContextEnvelope") -> str:  # line 990 (staticmethod)
    def _build_hitl_question(self, prompt: str, candidates: list[RouterCandidate]) -> str:  # line 1221

# packages/ai-parrot/src/parrot/registry/capabilities/models.py
class RoutingType(str, Enum):        # line 37
class RoutingDecision(BaseModel):    # line 89
class RoutingTrace(BaseModel):       # line 133
class IntentRouterConfig(BaseModel): # line 147

# packages/ai-parrot/src/parrot/tools/ambient_context.py
def bind_ambient_permission_context(pctx: Any) -> Any:   # line 22 — None keeps the enclosing binding
def ambient_permission_context() -> Any:                 # line 32
def scoped_permission_context(method)                    # line 37 — restores on exit; generators hold their own

# packages/ai-parrot/src/parrot/bots/prompts/builder.py
class PromptBuilder:
    @classmethod
    def rag(cls) -> PromptBuilder:   # line 151 — default stack minus tools + KNOWLEDGE_SCOPE_LAYER + RAG_GROUNDING_LAYER
# packages/ai-parrot/src/parrot/bots/prompts/domain_layers.py
KNOWLEDGE_SCOPE_LAYER  # line 154 ($capabilities)
RAG_GROUNDING_LAYER    # line 194 ($extra_rag_rules)

# packages/ai-parrot-server/src/parrot/handlers/caller_context.py
async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:  # line 29
def with_request_caller(method)  # line 65 — HTTPException propagates, other errors → anonymous

# packages/ai-parrot-server/src/parrot/handlers/agent.py
#   data.pop("permission_context", None)                          2530
#   tenant = await resolve_request_tenant(app, self.request)      2543
#   return await self._handle_stream_response(                    2748
#   response: AIMessage = await bot.followup(                     2770
#   response: AIMessage = await bot.ask(                          2788
#   async def _handle_stream_response(self, bot, query, ..., tenant=None, sse=False, **kwargs)  3627; bot.ask_stream(..., **kwargs) 3702

# agents/ontology_agent.py
_CHAPTER_DESCRIPTIONS  # line 55
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):  # line 64
    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:  # line 67; system_prompt setdefault 81-85
    def _get_permission_context(self) -> dict[str, Any]:     # line 160 — reads ambient_permission_context()
    async def ontology_process(self, query, user_context, tenant_id, domain=None) -> ContextEnvelope:  # line 208
    async def _select_operation(self, query: str, policies: dict[str, CompanyPolicy]) -> CompanySelection | None:  # line 417; prompt 429-435
    def _selection_arguments_complete(selection: CompanySelection) -> bool:  # line 449 (staticmethod)

# agents/ontology_agent_support/models.py
class CompanyArguments(BaseModel):   # line 33 — extra="forbid"; employee_id pattern ^E[0-9]{3}$; dates are `date`
class CompanySelection(BaseModel):   # line 53 — operation_id, arguments, clarification; XOR validator at 63
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `AbstractBot._resolve_routed_context` | `IntentRouterMixin._resolve_routed_context` | cooperative `super()` | pattern: `abstract.py:5453`, `intent_router.py:279` |
| `BaseBot.ask` hook call | `_resolve_routed_context` | `await self._resolve_routed_context(_skill_question)` | `base.py:1759` |
| `BaseBot.ask_stream` hook call | `_resolve_routed_context` | same | `base.py:2653` |
| `IntentRouterMixin._resolve_routed_context` | `IntentRouterMixin._route` | method call | `intent_router.py:409` |
| AgentTalk | `bot.ask` / `bot.followup` / `bot.ask_stream` | `permission_context=` kwarg | `agent.py:2748`, `:2770`, `:2788` |
| `CompanyOntologyAgent` | `PromptBuilder.rag` | `prompt_preset="rag"` | `abstract.py:645-648` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.registry.capabilities.models.RoutedContext`~~ — created by M1.
- ~~`AbstractBot._resolve_routed_context` / `IntentRouterMixin._resolve_routed_context`~~ — created by M2/M3.
- ~~`IntentRouterMixin.ask()` / `IntentRouterMixin.ask_stream()`~~ — do not exist and are NOT to be
  added; routing reaches `ask()`/`ask_stream()` through the hook only.
- ~~a public getter for the data-catalog request context~~ — `parrot.datacatalog.caller` keeps it
  in the private `_request_context` (caller.py:123); do not import it; use `permission_context_for`.
- ~~`requires_caller_identity`~~ — no opt-in flag; AgentTalk passes identity to every bot (decided).
- ~~`CompanySelection.decision`~~ — created by M6.
- ~~a `governed` / `ontology` prompt preset~~ — presets are `default`, `minimal`, `voice`, `agent`,
  `rag`, `identity` (`bots/prompts/presets.py:28-35`); use `rag`.
- ~~AgentTalk passing `permission_context=` to `ask()`/`ask_stream()`/`followup()`~~ — absent today
  (`grep -n "permission_context=" packages/ai-parrot-server/src/parrot/handlers/agent.py` → no
  lines); added by M4.
- ~~`AgentTalk` building a `PermissionContext` from the request body~~ — never; body values are dropped.

### Edit Sites (Blueprint Anchors)

Verified against: `558da2eb44`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/registry/capabilities/models.py` | MODIFY | `class IntentRouterConfig(BaseModel):` | `models.py:147` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def _resolve_output_mode(` | `abstract.py:5453` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `prompt_for_llm = _input_outcome.content` — the `ask()` one, followed by `# FEAT-176: publish the trace context resolved above and emit` | `base.py:1759` | 3 (1127 invoke, 1759 ask, 2653 ask_stream) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `phase_started = time.perf_counter()` + next line `vector_context, vector_meta = await self._build_vector_context(` (ask) | `base.py:1829-1830` | 1 as a pair |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `response.session_id = session_id` + `response.turn_id = turn_id` inside `ask()` | `base.py:2103-2104` | 3 (`response.turn_id`: 854, 1196, 2104) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `prompt_for_llm = _input_outcome.content` — the `ask_stream()` one, followed by `# FEAT-176: emit BeforeInvokeEvent (FEAT-971: after the INPUT guardrail, as` | `base.py:2653` | 3 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `# Get vector context (method handles use_vectors check internally)` + `vector_context, vector_meta = await self._build_vector_context(` at 12-space indent, no `phase_started` between (ask_stream) | `base.py:2708-2709` | 1 as a pair |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `ai_message.turn_id = _turn_id` | `base.py:3056` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | `    # ── Core Routing ──` | `intent_router.py:407` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | `logger.info("Intent router configured and active.")` | `intent_router.py:181` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `from parrot.handlers.caller_context import with_request_caller` | `agent.py:38` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `tenant = await resolve_request_tenant(app, self.request)` | `agent.py:2543` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `return await self._handle_stream_response(` | `agent.py:2748` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `response: AIMessage = await bot.followup(` | `agent.py:2770` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `response: AIMessage = await bot.ask(` | `agent.py:2788` | 1 |
| `agents/ontology_agent.py` | MODIFY | `from contextvars import ContextVar` | `ontology_agent.py:7` | 1 |
| `agents/ontology_agent.py` | MODIFY | `"system_prompt",` | `ontology_agent.py:82` | 1 |
| `agents/ontology_agent.py` | MODIFY | `class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):` | `ontology_agent.py:64` | 1 |
| `agents/ontology_agent.py` | MODIFY | `"Select exactly one authorized company operation for the user query. "` | `ontology_agent.py:430` | 1 |
| `agents/ontology_agent_support/models.py` | MODIFY | `class CompanyArguments(BaseModel):` | `models.py:33` | 1 |
| `agents/ontology_agent_support/models.py` | MODIFY | `def _validate_operation_xor_clarification(self) -> "CompanySelection":` | `models.py:63` | 1 |
| `agents/ontology_agent/workforce.fixture.json` | MODIFY | `"name": "Alex Demo",` | `workforce.fixture.json:5` | 1 |
| `packages/ai-parrot-tools/tests/test_demo_workforce.py` | MODIFY | `Alex Demo` | `test_demo_workforce.py:85`, `:93` | 2 |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | `class _SelectionClient(AbstractClient):` (every `CompanySelection(` call gains `decision=`) | `test_ontology_company_agent.py:41` | 1 |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | MODIFY | `clarification="Which employee?",` | `test_ontology_company_policy.py:86` | 1 |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py` | CREATE | — | — | — |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | `The public \`ask()\` receives the same object via` | `ontology-agent.md:134` | 1 |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | `Muéstrame mis contratos de 2026.` | `ontology-agent.md:298` | 1 |
| `wiki/architecture/09-ontologic-rag.md` | MODIFY | `` `IntentRouterMixin` (`intent_router.py:118`) intercepts `` | `09-ontologic-rag.md:293` | 1 |
| `examples/ontology_agent/TEST_SCRIPT.md` | MODIFY | `## 5. Known issues` | `TEST_SCRIPT.md:160` | 1 |
| `examples/ontology_agent/run_test_script.py` | MODIFY | (gitignored today — see §8 Q1) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The hook follows `_resolve_output_mode` exactly: a documented no-op on `AbstractBot`, an
  override in the mixin that chains `super()`, a single call site per entry point.
- Early returns in `ask()`/`ask_stream()` happen where the guardrail's early return already does —
  before `BeforeInvokeEvent` — so no new lifecycle path is created.
- Identity in AgentTalk follows `with_request_caller` (`caller_context.py:65-87`) to the letter.
- Pydantic v2 validators; `self.logger` for every log line; no new dependency.

### Known Risks / Gotchas
- **AgentTalk identity reaches every bot's tool loop.** Until now `ask()` received
  `permission_context=None` from AgentTalk, so `bind_ambient_permission_context(None)` kept no
  identity. Tools that read the ambient identity (per-user credential resolvers, PBAC-gated
  tools) now see the real caller. That is the intended behavior (`base.py:1979-1982` documents it),
  but a tool that treated `None` as "allow" may start denying. Run the AgentTalk handler tests and
  report any behavior change in the task's Completion Note.
- **Earlier bind is per task.** The early `bind_ambient_permission_context` in `ask()` relies on
  `@scoped_permission_context` restoring the previous value; never bind outside those methods.
- **HITL re-entry.** `ask()` re-enters itself through `BaseBot.ask(self, ...)` when a HITL journal
  is active (`base.py:1618-1643`). The hook is called inside the method body, so the re-entered
  call routes once and the outer call returns before reaching the hook — verify with a test that
  `_route` runs once with a journal attached.
- **The `rag` preset's empty-context sentence** ("I don't have that information in my knowledge
  base.") never fires for this agent while the router is active: routing always yields text
  (`_build_fallback_prompt`, `ontology_agent.py:376-379`).
- **`decision` is required.** Every `CompanySelection(...)` in the FEAT-998 tests must pass it;
  the structured-output schema then forces the model to commit to one side.
- **Worktrees import the main checkout** unless `PYTHONPATH` lists every changed package:
  `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`,
  and the agent tests add the repo's `agents/` directory the way they already do.

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: ontology-intent-router-fixes
entries:
  - id: router-routes-public-entry-points
    statement: Intent routing runs on ask() and ask_stream() through the AbstractBot._resolve_routed_context hook, after the input guardrail and with the caller identity bound; conversation() keeps its mixin override and invoke() never routes.
    relation: requires
    about: [bots]
    targets: [sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask, sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream]
    contradicts: []
    supersedes: []
    rationale: "AgentTalk and the deprecation note of conversation() both use ask()/ask_stream(); FEAT-070 already required ask() interception."
    rejected_alternatives: ["override ask()/ask_stream() in IntentRouterMixin (runs before the guardrail and before identity is bound)", "route inside _build_vector_context"]
  - id: agenttalk-forwards-server-identity
    statement: AgentTalk passes the server-resolved PermissionContext from permission_context_for to ask(), ask_stream() and followup() for every bot, and never accepts one from the request body.
    relation: requires
    about: [auth, server]
    targets: [sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for]
    contradicts: []
    supersedes: []
    rationale: "Governed agents and per-user tool credentials need the authenticated caller; the request body is untrusted."
    rejected_alternatives: ["opt-in flag per agent", "agent reads the data-catalog request context"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:483326b91799c8c01528bf73969da0c693b1811a86f6fec233c651e7407d1bca evaluation_digest=sha256:e11fa17149ecf8af04c4741ca46325c2ad7c18c7144dc42d76e2ce56a214ae6e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-intent-router-fixes#router-routes-public-entry-points@1; scope: sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask; message: sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask impacts 52 dependent(s): sym:packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py#test_a_deleted_turn_is_not_fed_to_the_llm_by_the_next_ask, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#_run_agent, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_llm_call_metrics_and_span_carry_agent_and_tenant, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_missing_tenant_is_unknown_sentinel, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_nested_ask_restores_outer_tenant, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_plain_bot_sees_tenant_inside_ask_and_stream, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_dataframe_output_does_not_break_ask_and_is_persisted, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_dataframe_output_works_with_no_persistence_at_all, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_failing_message_added_listener_does_not_fail_the_request, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_failing_unit_is_logged_once_and_never_left_unretrieved, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_passing_response_scans_each_distinct_text_once, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_text_answer_beside_a_structured_output_is_redacted_for_the_caller, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_output_different_from_response_is_redacted_everywhere, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persisted_text_carries_an_output_verdict, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persists_through_the_shared_step, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_refuses_a_deleted_session, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_save_failure_returns_the_answer_and_is_logged_at_error, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_redaction_reaches_every_field_in_every_entry_point, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_text_the_pipeline_never_scanned_is_still_redacted_before_it_is_persisted, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#_run, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_after_invoke_carries_question_and_response, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_context_exit_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_conversation_finalization_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_direct_skill_reply_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_question_not_truncated, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_response_is_post_guardrail, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_exporters_drop_failed_question_end_to_end, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_cancelled_carries_question, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_before_turn_id_is_none, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_carries_question_and_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_persisted_empty_text_is_authoritative, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_client_error_emits_after_invoke_fallback, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_event_response_equals_persisted_turn, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_turn_id_is_bot_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_structured_output_never_on_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_terminal_dispatch_survives_cancellation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_bot_ask_translates_budget_exhausted, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_child_bot_reraises_to_owner, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_owner_designated_once_on_execute_llm_call, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_resume_with_envelope_reattaches, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_successful_answer_carries_report, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_typed_errors_still_propagate, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_budget_keywords_stripped_and_scope_bound, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_budget_snapshot_only_on_resume, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_constructor_budget_applies_without_per_call_kwarg, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_nested_super_call_is_child_not_new_root, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_no_budget_pass_through, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestUnsupportedProviders.test_explicit_budget_rejected_before_implementation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestUnsupportedProviders.test_inherited_scope_rejected_even_with_cached_client, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#_Base.resume, sym:packages/ai-parrot/tests/unit/memory/compaction/test_integration_round_trip.py#test_round_trip_chat_session_unchanged, sym:packages/ai-parrot/tests/unit/memory/compaction/test_integration_round_trip.py#test_round_trip_database_agent_session
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-intent-router-fixes#router-routes-public-entry-points@1; scope: sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream; message: sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream impacts 24 dependent(s): sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestBaseBotIngress.test_all_four_entry_boundaries, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestBaseBotIngress.test_generator_close_and_failure, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_plain_bot_sees_tenant_inside_ask_and_stream, sym:packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py#test_ask_stream_partial_save_no_commit, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#_run, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_after_invoke_carries_question_and_response, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_context_exit_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_conversation_finalization_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_direct_skill_reply_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_question_not_truncated, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_response_is_post_guardrail, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_exporters_drop_failed_question_end_to_end, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_cancelled_carries_question, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_before_turn_id_is_none, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_carries_question_and_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_persisted_empty_text_is_authoritative, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_aclose_emits_failed_once, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_client_error_emits_after_invoke_fallback, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_event_response_equals_persisted_turn, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_input_block_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_turn_id_is_bot_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_structured_output_never_on_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_terminal_dispatch_survives_cancellation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_bot_ask_stream_translates_budget_exhausted
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-intent-router-fixes#agenttalk-forwards-server-identity@1; scope: sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for; message: sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for impacts 2 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler._caller_scope, sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler.get

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agents, agenttalk, identity, intent-router, ontology, prompt-builder
- Targets resolved: 3/3
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "agents",
      "agenttalk",
      "identity",
      "intent-router",
      "ontology",
      "prompt-builder"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:e11fa17149ecf8af04c4741ca46325c2ad7c18c7144dc42d76e2ce56a214ae6e",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:478936ba9be7a9dcea36cd4311fef0ab186558f65efc1b7afe65381f1651999c",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask impacts 52 dependent(s): sym:packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py#test_a_deleted_turn_is_not_fed_to_the_llm_by_the_next_ask, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#_run_agent, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_llm_call_metrics_and_span_carry_agent_and_tenant, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_missing_tenant_is_unknown_sentinel, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_nested_ask_restores_outer_tenant, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_plain_bot_sees_tenant_inside_ask_and_stream, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_dataframe_output_does_not_break_ask_and_is_persisted, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_dataframe_output_works_with_no_persistence_at_all, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_failing_message_added_listener_does_not_fail_the_request, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_failing_unit_is_logged_once_and_never_left_unretrieved, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_passing_response_scans_each_distinct_text_once, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_a_text_answer_beside_a_structured_output_is_redacted_for_the_caller, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_output_different_from_response_is_redacted_everywhere, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persisted_text_carries_an_output_verdict, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persists_through_the_shared_step, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_refuses_a_deleted_session, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_save_failure_returns_the_answer_and_is_logged_at_error, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_redaction_reaches_every_field_in_every_entry_point, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_text_the_pipeline_never_scanned_is_still_redacted_before_it_is_persisted, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#_run, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_after_invoke_carries_question_and_response, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_context_exit_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_conversation_finalization_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_direct_skill_reply_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_question_not_truncated, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_response_is_post_guardrail, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_exporters_drop_failed_question_end_to_end, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_cancelled_carries_question, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_before_turn_id_is_none, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_carries_question_and_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_persisted_empty_text_is_authoritative, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_client_error_emits_after_invoke_fallback, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_event_response_equals_persisted_turn, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_turn_id_is_bot_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_structured_output_never_on_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_terminal_dispatch_survives_cancellation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_bot_ask_translates_budget_exhausted, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_child_bot_reraises_to_owner, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_owner_designated_once_on_execute_llm_call, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_resume_with_envelope_reattaches, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_successful_answer_carries_report, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_typed_errors_still_propagate, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_budget_keywords_stripped_and_scope_bound, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_budget_snapshot_only_on_resume, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_constructor_budget_applies_without_per_call_kwarg, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_nested_super_call_is_child_not_new_root, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestPublicEntryCompatibility.test_no_budget_pass_through, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestUnsupportedProviders.test_explicit_budget_rejected_before_implementation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestUnsupportedProviders.test_inherited_scope_rejected_even_with_cached_client, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#_Base.resume, sym:packages/ai-parrot/tests/unit/memory/compaction/test_integration_round_trip.py#test_round_trip_chat_session_unchanged, sym:packages/ai-parrot/tests/unit/memory/compaction/test_integration_round_trip.py#test_round_trip_database_agent_session",
      "participants": [
        {
          "decision_id": "adr:spec:ontology-intent-router-fixes#router-routes-public-entry-points",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:88c86be824349b034cff32ee5e2bc69a862a94437b8bacb7c3d0942c45314c9d",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream impacts 24 dependent(s): sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestBaseBotIngress.test_all_four_entry_boundaries, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestBaseBotIngress.test_generator_close_and_failure, sym:packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py#test_plain_bot_sees_tenant_inside_ask_and_stream, sym:packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py#test_ask_stream_partial_save_no_commit, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#_run, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_after_invoke_carries_question_and_response, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_context_exit_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_conversation_finalization_failure_emits_only_failed, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_direct_skill_reply_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_question_not_truncated, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_event_response_is_post_guardrail, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_exporters_drop_failed_question_end_to_end, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_cancelled_carries_question, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_before_turn_id_is_none, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_invoke_failed_carries_question_and_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_persisted_empty_text_is_authoritative, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_aclose_emits_failed_once, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_client_error_emits_after_invoke_fallback, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_event_response_equals_persisted_turn, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_input_block_emits_no_invoke_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_stream_turn_id_is_bot_turn_id, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_structured_output_never_on_event, sym:packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py#test_terminal_dispatch_survives_cancellation, sym:packages/ai-parrot/tests/unit/clients/test_token_budget_boundaries.py#TestBotBoundary.test_bot_ask_stream_translates_budget_exhausted",
      "participants": [
        {
          "decision_id": "adr:spec:ontology-intent-router-fixes#router-routes-public-entry-points",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:9e4149951eea67858eadf5aac4076841f49c07be460a6417047e078ab512998f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for impacts 2 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler._caller_scope, sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler.get",
      "participants": [
        {
          "decision_id": "adr:spec:ontology-intent-router-fixes#agenttalk-forwards-server-identity",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:483326b91799c8c01528bf73969da0c693b1811a86f6fec233c651e7407d1bca",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:858c07982bd00b90d1738e3f2af52cbdab2dda806cf94f2309092d33101d7804",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How does the caller's identity reach the agent over HTTP? — *Resolved by the user on
      2026-12-09*: AgentTalk passes the server-resolved identity (`permission_context_for`) to
      `ask()`/`ask_stream()` for every bot (M4).
- [ ] **Q1** — `examples/ontology_agent/run_test_script.py` is gitignored (`.gitignore:21`,
      `examples/**/*.py`) and exists only in the main checkout, so a worktree cannot update it.
      Other examples are force-tracked (`git ls-files examples/a2ui/`). Track it with
      `git add -f` on `dev` before `/sdd-task`, or drop it from M8? — *Owner: Jesus Lara*: track it

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted brainstorm or proposal; the spec was written from the
> FEAT-998 live test findings in `examples/ontology_agent/TEST_SCRIPT.md`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/agents/ontology-agent.md` — update: the labor example uses an explicit employee
    id; `ask()` binds identity before routing; AgentTalk supplies the server-resolved identity;
    prompt built by the `rag` preset.
  - `wiki/architecture/09-ontologic-rag.md` — update: the router intercepts `ask()`/`ask_stream()`
    through `_resolve_routed_context`; `conversation()` keeps its override.
- **API modules**:
  - `parrot.bots.mixins.intent_router`
  - `parrot.registry.capabilities.models`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | Jesus Lara | Initial draft from the FEAT-998 live test findings (KI-1–KI-7) |
