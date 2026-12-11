# TASK-6327: Router — protected classification hook `_invoke_router_llm`

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 ("small modification owned by M7"), Decision `governed-tools-per-turn`, §9 row 1.
`IntentRouterMixin._llm_route` classifies a query by calling the **public** `self.invoke(...)`
(`intent_router.py:630`, `:661`). For an `OntologyAgent` whose public `invoke` opens a turn scope
and routes (TASK-6324 / TASK-6329) that would recurse into a second turn, persist the
classification and possibly receive tools. This task adds one protected callback,
`_invoke_router_llm(prompt)`, whose default keeps today's behaviour exactly (calls `self.invoke`),
and makes `_llm_route` call it. `OntologyAgent` overrides only that callback (TASK-6328).

---

## Scope

**Ladder**: R7 · `IntentRouterMixin` (bots/mixins/intent_router.py:133); single protected hook replacing the captured `self.invoke` in `_llm_route` (:630, :661) · est. ~20 LOC (part of M7)

- Add `IntentRouterMixin._invoke_router_llm(self, prompt: str) -> Any` (default delegates to
  `self.invoke(prompt)`, returns `None` when `invoke` is absent).
- In `_llm_route` only: replace the captured `invoke` with the hook; keep prompt building,
  `isolated_skill_scope`, `asyncio.wait_for` timeout, error handling and
  `_parse_invoke_response` unchanged.
- Add `test_router_llm_hook_preserves_default_behavior` to
  `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py`.

**NOT in scope**: `_llm_disambiguate_output_mode` (:334) — it also calls the public `invoke`
(:352, :368), but the spec does not cover it; leave it unchanged and mention it in the Completion
Note. The `OntologyAgent` override (TASK-6328).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | `_invoke_router_llm` hook; `_llm_route` uses it |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY | compatibility test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.mixins.intent_router import IntentRouterMixin     # intent_router.py:133 (already imported by the test file, :13)
from parrot.registry.capabilities.models import RoutingType, RouterCandidate, IntentRouterConfig  # test file imports IntentRouterConfig/RoutingType at :20-26
```

### Existing Signatures to Use
```python
# bots/mixins/intent_router.py
class IntentRouterMixin:                                                      # :133
    async def _llm_disambiguate_output_mode(self, query, candidates) -> Optional[str]   # :334 — NOT touched
    async def _llm_route(self, prompt: str, strategies: list[RoutingType],
                         candidates: list[RouterCandidate]) -> Optional[RoutingDecision]  # :609
        # :630  invoke = getattr(self, "invoke", None)
        # :631  if invoke is None:
        # :632      return None
        # :657-663  with isolated_skill_scope(): raw_response = await asyncio.wait_for(invoke(routing_prompt), timeout=self._router_config.strategy_timeout_s)
        # :665  return self._parse_invoke_response(raw_response, strategies)
    def _parse_invoke_response(self, response: Any, available_strategies: list[RoutingType]) -> Optional[RoutingDecision]  # :675

# tests/bots/test_intent_router_ask_routing.py — helpers to reuse
class _RouterBot(IntentRouterMixin, BaseBot)                                  # :257
def _router_bot(*, active: bool) -> _RouterBot                                # :261 — configure_router(IntentRouterConfig(), CapabilityRegistry())
```

### Does NOT Exist
- ~~`IntentRouterMixin._invoke_router_llm`~~ — created by this task
- ~~a second hook for `_llm_disambiguate_output_mode`~~ — out of scope (spec)
- ~~changes to `_parse_invoke_response`, the prompt text or the timeout~~ — behaviour must be identical

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/intent_router.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._llm_route",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._parse_invoke_response"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The default hook must call `self.invoke(prompt)` exactly once with the same positional prompt
  — existing agents mock `invoke` in their tests.
- "Absent invoke" must still return `None` from `_llm_route` without building the prompt: keep the
  early check, done through the hook's capability (`getattr(self, "invoke", None) is None`).

---

## Implementation Blueprint

### Steps (in order)
1. Add the hook directly above `_llm_route` — *why*: one protected seam, discoverable next to its caller.
2. Edit `_llm_route`: early-return when no `invoke` exists, then call the hook inside the existing `wait_for` — *why*: AC44.
3. Add the test — *why*: proves default behaviour unchanged.

### `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` (MODIFY)
```python
# AFTER — insert above `    async def _llm_route(` (verified: intent_router.py:609)
# occurrences: 1 (verified: grep -c '    async def _llm_route(' intent_router.py)
    async def _invoke_router_llm(self, prompt: str) -> Any:
        """Run one routing classification call (FEAT-1007).

        Default: delegate to the public ``self.invoke(prompt)``; ``None`` when the bot has no
        ``invoke``. Subclasses whose public ``invoke`` runs a governed turn override this to call
        the client directly, without tools or history.
        """
        invoke = getattr(self, "invoke", None)
        if invoke is None:
            return None
        return await invoke(prompt)
```
```python
# REPLACE inside _llm_route — the anchor occurs twice; quote the _llm_route context:
# occurrences of `        invoke = getattr(self, "invoke", None)`: 2 (verified: grep -c ... intent_router.py → :352 in
#   _llm_disambiguate_output_mode, :630 in _llm_route). Edit ONLY the one followed by
#   "        if invoke is None:\n            return None\n\n        strategy_names = " (:630-634).
        if getattr(self, "invoke", None) is None:
            return None
# ...and at :661 replace `invoke(routing_prompt),` with `self._invoke_router_llm(routing_prompt),`
# FILL IN: update the _llm_route docstring wording ("via ``self._invoke_router_llm()``") — no behaviour change
```
**Why**: the early check keeps "no invoke → None, no prompt built"; the hook keeps the call
inside the same `isolated_skill_scope` and `wait_for`, so timeout and error handling are unchanged.

### `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (MODIFY)
```python
# AFTER — append at the end of the file (after the last test, `def test_configure_router_warns_on_legacy_prompt` at :337)
@pytest.mark.asyncio
async def test_router_llm_hook_preserves_default_behavior() -> None:
    """AC44: the default hook calls invoke once; absent invoke, timeout and parsing are unchanged."""
    # FILL IN: (1) _router_bot(active=True); bot.invoke = AsyncMock(return_value=AIMessage(... output='{"routing_type": "free_llm", "confidence": 0.9}' ...));
    #          await bot._llm_route("q", [RoutingType.FREE_LLM], []) -> decision parsed; invoke awaited once with the routing prompt
    #          (2) a bot object without invoke -> _llm_route returns None (delete the attribute on an instance of a minimal subclass)
    #          (3) invoke that sleeps past strategy_timeout_s -> None, warning logged
```

### FILL IN checklist
- [ ] `_llm_route` docstring update
- [ ] the three test cases

---

## Acceptance Criteria

- [ ] AC44: non-ontology router callers retain invoke-based classification, timeout and parsing behaviour.
- [ ] Existing tests in `test_intent_router_ask_routing.py` and `test_intent_router.py` still pass.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router.py -q`

---

## Test Specification

`test_router_llm_hook_preserves_default_behavior` — spec §4 (M7 row).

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
9. **Close the task** with `parrot sdd task close TASK-6327 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6327
- Feature: declarative-ontology-agent
- Implementation SHA: fedf2455dab8ac322587d5f2770e197f75c9f89c
- Closed at (UTC): 2026-12-10T23:57:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 175s · Tokens: 84435 in / 11097 out |
