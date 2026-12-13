# TASK-6329: OntologyAgent II — governed turn (ontology_process, graph boundary, invoke hook)

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6328, TASK-6325
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 (second half), §2 Overview steps 2–5, Decisions `governed-tools-per-turn` and
`governed-identity-from-session`. Adds the three per-turn members to `OntologyAgent`:

- `ontology_process` — projection → principal → authorized policies → knowledge/titles/skills →
  guarded bundle (materialized only inside a turn) → `build_governed_context`. Every ordinary
  error is a terminal `tool_failed`; denied/failed outcomes drop any bundle already installed.
- `_run_graph_pageindex` — the terminal graph boundary: the base implementation
  (`intent_router.py:861-967`) falls back to direct graph queries and PageIndex on errors and on
  empty/disabled envelopes; a governed agent must never do that (AC18, AC38).
- `_invoke_in_turn` — the M5 hook: binds the caller, routes once, and hands the routed context to
  `BaseBot.invoke` as `vector_context`, inside the scope `OntologyTurnToolsMixin.invoke` already
  opened (Q5, AC33, AC34, AC36).

Generalizes `CompanyOntologyAgent.ontology_process` (agents/ontology_agent.py:395-445) without its
company literals; the context assembly itself is `build_governed_context` (TASK-6325).

---

## Scope

**Ladder**: R7 · same evidence as TASK-6328; reuses `_resolve_routed_context` (intent_router.py:415), `_build_direct_skill_response` (bots/base.py:1347), `_format_envelope_context` / `_format_non_ok_envelope` (intent_router.py:968, :1007) · est. ~130 LOC

- Add to `OntologyAgent` (bots/ontology.py): `ontology_process`, `_run_graph_pageindex`,
  `_invoke_in_turn`, and private helpers (skill loading, dropping the turn bundle).
- Add the turn tests to `packages/ai-parrot/tests/bots/test_ontology_agent.py`.

**NOT in scope**: the end-to-end SQLite test (TASK-6330); company specifics (TASK-6332).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/ontology.py` | MODIFY | turn members |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | MODIFY | turn tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.governed import build_governed_context      # TASK-6325
from parrot.knowledge.ontology.principal import principal_from_ambient     # TASK-6320
from parrot.knowledge.ontology.schema import ContextEnvelope               # schema.py:629
from parrot.models import AIMessage                                        # used by tests/bots/test_intent_router_ask_routing.py:18
from parrot.tools.ambient_context import bind_ambient_permission_context   # ambient_context.py:22
```

### Existing Signatures to Use
```python
# bots/mixins/intent_router.py
async def _resolve_routed_context(self, question: str) -> Optional[RoutedContext]      # :415 — None when the router is inactive
async def _run_graph_pageindex(self, prompt: str, candidates: list[RouterCandidate]) -> Optional[str]   # :861 — base: falls back (do NOT call super)
def _format_envelope_context(self, envelope: ContextEnvelope) -> str                   # :968 — renders tool_hint (:998)
@staticmethod
def _format_non_ok_envelope(envelope: ContextEnvelope) -> str                          # :1007 — nonempty for every state
# registry/capabilities/models.py: RoutedContext(context: str|None, direct_reply: str|None, decision, trace)  :147-164

# bots/base.py
async def invoke(self, question, session_id=None, user_id=None, use_conversation_history=True,
                 memory=None, ctx=None, response_model=None, **kwargs) -> AIMessage   # :1005; kwargs -> create_system_prompt (:1157)
@staticmethod
def _build_direct_skill_response(*, question: str, content: str, user_id: str, session_id: str, turn_id: str) -> AIMessage  # :1347
# ask's routing pattern to mirror: :1763 bind_ambient_permission_context(permission_context);
#   :1764 routed = await self._resolve_routed_context(...); :1765-1782 direct reply (provider "intent-router",
#   metadata routing_decision/trace); :1852-1854 routed.context -> vector_context

# bots/abstract.py
async def create_system_prompt(self, user_context: str = "", vector_context: str = "", ...)   # :5033

# TASK-6324 OntologyTurnToolsMixin: _current_turn_state(), _set_turn_bundle(bundle), _invoke_in_turn(*args, **kwargs)
# TASK-6328 OntologyAgent: _tenant_id, _ontology_configured, _ontology_tenant_ctx, _policy_catalog,
#   _tool_builder, _skill_toolkit, _resolve_principal(), context_extra(), governed_only
# TASK-6321 PolicyCatalog: authorized(principal), knowledge(policies), groups()
# TASK-6323 OntologyToolBuilder.build(policies, principal, *, materialize=True)
# skills/tools.py:477 SkillFileToolkit.load_skill(name) -> ToolResult (.status == "done", .success, .result: str)
```

### Does NOT Exist
- ~~a public `invoke` override in `bots/ontology.py`~~ — only `_invoke_in_turn` (TASK-6324 owns `invoke`)
- ~~`super()._run_graph_pageindex(...)`~~ — never call it; it falls back to `graph.query` / PageIndex
- ~~`OntologyCache` reads/writes~~ in the governed path
- ~~a `permission_context` parameter on `BaseBot.invoke`~~ — consumed by the hook, never forwarded

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/ontology.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._resolve_routed_context",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._format_envelope_context",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._format_non_ok_envelope",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._build_direct_skill_response",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.invoke",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#bind_ambient_permission_context"
  ]
}
```

---

## Implementation Notes

### Key Constraints — `ontology_process`
1. Ignore `query`, `user_context`, `domain`. Not configured → `tool_failed` (terminal).
2. `projection = principal_from_ambient()` (keeps `login`); empty → `denied`
   ("Authenticated identity is required."). `tenant_id` or `projection["tenant_id"]` ≠ `self._tenant_id`
   → `denied` ("Tenant identity is missing or mismatched.") **before** `_resolve_principal`.
3. `principal = await self._resolve_principal(projection)`; `None` or `principal.tenant_id` ≠ agent
   tenant → `denied`. Store it in the current turn state (presentation).
4. `policies = await catalog.authorized(principal)`; empty → `denied` ("No operation is authorized.").
5. `knowledge`, `groups` (titles: the row's `governance.group_title_field` when it is a non-empty
   str), skills of the authorized operations' `OperationDef.skill` via `_skill_toolkit.load_skill`
   (a failed load raises → terminal).
6. `materialize = state is not None and self.enable_tools`; `bundle = await builder.build(...)`;
   inside a turn `await self._set_turn_bundle(bundle)`.
7. `return build_governed_context(..., extra=self.context_extra(), today=date.today())`.
8. `CancelledError` propagates. Any other exception: log `type(exc).__name__` only, drop the turn
   bundle, return `ContextEnvelope(state="tool_failed", error="Ontology information is unavailable.")`.
   Every `denied` also drops a previously installed bundle (AC38).

### Key Constraints — `_run_graph_pageindex`
Call `ontology_process` once with `tenant_id=self._tenant_id`. `ok` with non-empty
`context.graph_context` → `_format_envelope_context`; `ok` but empty, `disabled`, `not_configured`
or a non-envelope → the fixed unavailable text; other states → `_format_non_ok_envelope`. Ordinary
exceptions → the fixed `tool_failed` text. Never `None`/empty (the router would cascade).

### Key Constraints — `_invoke_in_turn(question, *, permission_context=None, **kwargs)`
`bind_ambient_permission_context(permission_context)`; discard `kwargs["vector_context"]`; `routed =
await self._resolve_routed_context(question)`; a `direct_reply` returns
`_build_direct_skill_response(...)` (mirror bots/base.py:1765-1782; for missing `user_id` /
`session_id` use the same defaults `BaseBot.invoke` uses); `routed is None` or no context → the
fixed unavailable text; then `return await super()._invoke_in_turn(question, vector_context=context, **kwargs)`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the imports and a module constant `_UNAVAILABLE = "Ontology information is unavailable; no operation was executed."` reused by `_build_fallback_prompt` (TASK-6328) — *why*: one terminal text.
2. Add `ontology_process` and its helpers — *why*: AC17, AC20, AC38.
3. Add `_run_graph_pageindex` — *why*: AC18, AC38.
4. Add `_invoke_in_turn` — *why*: AC33, AC34, AC36.
5. Add the tests — *why*: spec §4 M7 turn rows.

### `packages/ai-parrot/src/parrot/bots/ontology.py` (MODIFY)
```python
# AFTER — insert below the `_invoke_router_llm` method of OntologyAgent (created by TASK-6328)
# occurrences: 1 (verify: grep -c '    async def _invoke_router_llm' bots/ontology.py)
    async def _invoke_in_turn(self, question: str, *, permission_context: Any = None, **kwargs: Any) -> AIMessage:
        """Governed invoke inside the scope opened by OntologyTurnToolsMixin.invoke."""
        bind_ambient_permission_context(permission_context)
        kwargs.pop("vector_context", None)
        routed = await self._resolve_routed_context(question)
        # FILL IN: direct_reply branch; terminal unavailable context — Key Constraints (_invoke_in_turn)
        return await super()._invoke_in_turn(question, vector_context=context, **kwargs)

    async def _run_graph_pageindex(self, prompt: str, candidates: list[RouterCandidate]) -> str:
        """Terminal governed graph branch: no graph.query, no PageIndex, never empty."""
        # FILL IN — Key Constraints (_run_graph_pageindex)
        raise NotImplementedError

    async def ontology_process(
        self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None = None
    ) -> ContextEnvelope:
        """Resolve the caller's authorized operations and build this turn's guarded tools."""
        del query, user_context, domain
        state = self._current_turn_state()
        try:
            # FILL IN: steps 1-7 — Key Constraints (ontology_process)
            raise NotImplementedError
        except Exception as exc:  # noqa: BLE001 — terminal boundary; CancelledError is BaseException
            self.logger.warning("Governed ontology turn failed: %s", type(exc).__name__)
            await self._drop_turn_bundle()
            return ContextEnvelope(state="tool_failed", error="Ontology information is unavailable.")

    async def _drop_turn_bundle(self) -> None:
        """Release and clear the current turn's bundle, if any."""
        state = self._current_turn_state()
        if state is None or state.bundle is None:
            return
        bundle, state.bundle = state.bundle, None
        await bundle.cleanup()

    async def _load_operation_skills(self, names: list[str]) -> dict[str, str]:
        """Load the named skills; raise RuntimeError when one cannot be loaded."""
        # FILL IN: mirror agents/ontology_agent.py:554-563, raising instead of skipping
        raise NotImplementedError
```
**Why this shape**: signatures fixed by the spec skeleton. `_drop_turn_bundle` /
`_load_operation_skills` are private. The `except Exception` sits inside `ontology_process` so the
router never sees an exception it could recover from by switching strategy.

### `packages/ai-parrot/tests/bots/test_ontology_agent.py` (MODIFY)
```python
# AFTER — append at the end of the file (after the last test created by TASK-6328)
async def test_agent_denies_without_principal_or_tenant(governed_ontology_dir) -> None: ...         # FILL IN: both denials; no resolver call on mismatch
async def test_agent_graph_failures_never_retrieve_elsewhere(governed_ontology_dir) -> None: ...   # FILL IN: resolver/skill/guard factory/render errors; empty/unconfigured envelopes; spies on graph.query and a fake _pageindex_retriever never called; no surviving bundle
async def test_agent_no_tools_outside_turn(governed_ontology_dir, recording_toolkit) -> None: ...   # FILL IN: direct ontology_process -> factory count 0
async def test_agent_invoke_routes_and_grants_tools(governed_ontology_dir, recording_toolkit) -> None: ...  # FILL IN: routed context in system prompt; only bundle tools reach the client; released after
async def test_agent_invoke_without_identity_denied(governed_ontology_dir) -> None: ...            # FILL IN: denied envelope text; tools disabled
async def test_agent_invoke_restores_ambient_identity(governed_ontology_dir) -> None: ...          # FILL IN: ambient context after == before
async def test_invoke_hook_uses_one_scope(governed_ontology_dir) -> None: ...                # FILL IN: M7 half of test_invoke_hook_uses_one_scope
async def test_invoke_disabled_tools_and_ambient_client_marker(governed_ontology_dir) -> None: ...  # FILL IN: M7 half
```

### FILL IN checklist
- [ ] `ontology_process` steps 1-7 + denial bundle drop; bounded by AC17, AC20, AC38
- [ ] `_run_graph_pageindex`; bounded by AC18, AC38
- [ ] `_invoke_in_turn` direct reply and terminal context; bounded by AC33, AC34, AC36
- [ ] `_load_operation_skills`; bounded by AC38
- [ ] eight tests with real bodies

---

## Acceptance Criteria

- [ ] AC17: denies when no principal is bound or tenants differ.
- [ ] AC18: no governed outcome carries a vector-sourced context; the graph strategy never falls back to vector/PageIndex.
- [ ] AC20: `ontology_process` outside a turn scope instantiates no toolkit.
- [ ] AC33: `invoke` with an authorized caller hands the client exactly that turn's tools and releases them.
- [ ] AC34: `invoke` with no identity runs with no tools and restores the ambient permission context.
- [ ] AC36: one public invoke has one scope; its bundle survives delegation to `BaseBot.invoke`.
- [ ] AC38: every governed failure is terminal even with PageIndex/direct graph attached; no failed route keeps a previous bundle.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_agent.py -q`

---

## Test Specification

See the MODIFY block above (spec §4, M7 turn rows and the M7 half of the M5/M7 rows).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6329 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6329
- Feature: declarative-ontology-agent
- Implementation SHA: 56c3b0e1323b2f78d04e65e683b6db699fcae09f
- Closed at (UTC): 2026-12-11T00:58:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 747s · Tokens: n/a |
