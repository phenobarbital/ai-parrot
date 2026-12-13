# TASK-6300: IntentRouterMixin implements the routing hook and warns on a context-less legacy prompt

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6296
**Assigned-to**: unassigned

---

## Context

TASK-6296 adds the no-op hook `AbstractBot._resolve_routed_context()` and calls it from `ask()` /
`ask_stream()`. This task makes `IntentRouterMixin` implement it (spec §3 Module 3, goal G1): inactive →
`super()`; active → exactly one `self._route(question)`, a HITL decision becomes
`RoutedContext(direct_reply=...)`, anything else `RoutedContext(context=...)`. It also adds the warning
for KI-4's silent-drop condition: no `PromptBuilder` and a `system_prompt_template` without `$context`,
where routed context can never reach the LLM. `conversation()` keeps its own override unchanged (AC8).

---

## Scope

**Ladder**: R7 · reuses `_route` (`intent_router.py:409`), `_build_hitl_question` (`:1221`), `configure_router` (`:166`) · est. ~35 LOC

- Import `RoutedContext` in `intent_router.py`.
- Add `IntentRouterMixin._resolve_routed_context(question)` before the `# ── Core Routing ──` banner.
- In `configure_router()`, after the "Intent router configured and active." log line, warn once (naming
  the bot) when there is no `PromptBuilder` and the template has neither `$context` nor `${context}`.
- Append the M3 tests to `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py`.

**NOT in scope**:
- `IntentRouterMixin.conversation()` — unchanged; it does not call the hook.
- `IntentRouterMixin.ask()` / `.ask_stream()` — must NOT be added (spec Does NOT Exist).
- `base.py` / `abstract.py` (TASK-6296); the ontology agent (TASK-6298 / TASK-6301).
- Catching exceptions from `_route` — they propagate (no fallback to unrouted retrieval).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY | import; hook override; legacy-prompt warning |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY | append the M3 tests (file created by TASK-6296) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09. `RoutedContext` and the base hook come from TASK-6296.

### Verified Imports
```python
from parrot.registry.capabilities.models import (  # verified: intent_router.py:31-38 — add RoutedContext to this list
    IntentRouterConfig, RoutingDecision, RoutingTrace, RoutingType, RouterCandidate, TraceEntry,
)
from parrot.registry.capabilities.models import RoutedContext  # created by TASK-6296 (models.py, before IntentRouterConfig)
from parrot.bots.mixins.intent_router import IntentRouterMixin  # verified: tests/bots/test_intent_router_output_mode_integration.py:25
from parrot.registry.capabilities.registry import CapabilityRegistry  # verified: registry.py:21; agents/ontology_agent.py:30
from parrot.registry.capabilities.models import IntentRouterConfig  # verified: models.py:147 — every field has a default
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/mixins/intent_router.py  (`from __future__ import annotations`, line 23)
class IntentRouterMixin:                                     # line 130
    _router_active: bool = False                             # line 144
    def configure_router(self, config: IntentRouterConfig, registry: CapabilityRegistry) -> None:  # line 166
        # logger = getattr(self, "logger", logging.getLogger(__name__))   line 180
        # logger.info("Intent router configured and active.")             line 181
    async def _resolve_output_mode(self, query: str, ctx: Any) -> "Optional[OutputMode]":  # line 279 — super() chain pattern (299, 304)
    async def conversation(self, prompt: str, **kwargs: Any) -> Any:  # line 375 — HITL check at 394: decision.routing_type == RoutingType.HITL
    # ── Core Routing ──────…                                  # line 407 — insert the hook ABOVE this banner
    async def _route(self, prompt: str) -> tuple[Optional[str], Optional[RoutingDecision], Optional[RoutingTrace]]:  # line 409
    def _build_hitl_question(self, prompt: str, candidates: list[RouterCandidate]) -> str:  # line 1221

# packages/ai-parrot/src/parrot/bots/abstract.py (after TASK-6296)
async def _resolve_routed_context(self, question: str) -> "Optional[RoutedContext]":  # no-op, returns None
_prompt_builder: Optional[PromptBuilder] = None   # line 310
system_prompt_template = BASIC_SYSTEM_PROMPT       # line 301 (property at 1409/1414); BASIC_SYSTEM_PROMPT contains `$context` (prompts/__init__.py:281)

# packages/ai-parrot/src/parrot/bots/base.py — conversation() never calls self.ask()/ask_stream() (verified: no such call in 456-1000)
```

### Does NOT Exist
- ~~`IntentRouterMixin.ask()` / `IntentRouterMixin.ask_stream()`~~ — not to be added.
- ~~a "warn once" flag attribute on the mixin~~ — one warning per `configure_router()` call is the contract.
- ~~`RoutedContext` before TASK-6296 lands~~ — this task depends on it.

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
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin.configure_router",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._route",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._build_hitl_question",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin.conversation"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
`IntentRouterMixin._resolve_output_mode` (`intent_router.py:279-304`): chain `super()` when there is
nothing to do; never swallow the base result.

### Key Constraints
- Exactly one `_route` call per hook call (AC1); no `try/except` around it.
- The HITL test is `decision is not None and decision.routing_type == RoutingType.HITL` — the same test
  `conversation()` uses at line 394.
- Use the logger the method already binds (`logger = getattr(self, "logger", ...)`).

---

## Implementation Blueprint

### Steps (in order)
1. Add the import — *why*: the hook returns a `RoutedContext`.
2. Add the hook override — *why*: routes `ask()`/`ask_stream()` turns once (AC1, AC3).
3. Add the warning — *why*: KI-4's silent drop must be visible at configure time (AC9).
4. Append the tests and run the whole intent-router test set — *why*: AC6, AC8.

### `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    RoutingType,' packages/ai-parrot/src/parrot/bots/mixins/intent_router.py)
# AFTER — insert below `    RoutingType,` (verified: intent_router.py:35), inside the models import list:
    RoutedContext,
```
```python
# occurrences: 1 (verified: grep -c 'logger.info("Intent router configured and active.")' intent_router.py)
# AFTER — insert below `        logger.info("Intent router configured and active.")` (verified: intent_router.py:181):
        # FEAT-1003: on the legacy Template path routed context reaches the LLM only through $context.
        if getattr(self, "_prompt_builder", None) is None:
            template = getattr(self, "system_prompt_template", "") or ""
            if "$context" not in template and "${context}" not in template:
                logger.warning(
                    "Agent %s: routed context will not reach the LLM — no PromptBuilder and its "
                    "system_prompt_template has no $context placeholder.",
                    getattr(self, "name", type(self).__name__),
                )
```
```python
# occurrences: 1 (verified: grep -c '    # ── Core Routing ──' intent_router.py)
# BEFORE — insert above `    # ── Core Routing ──────…` (verified: intent_router.py:407), followed by one blank line:
    async def _resolve_routed_context(self, question: str) -> Optional[RoutedContext]:
        """Route one ask()/ask_stream() turn (FEAT-1003).

        Inactive (``_router_active`` False) → chains ``super()`` (``None`` from ``AbstractBot``).
        Active → exactly one ``self._route(question)``. A HITL decision becomes a ``direct_reply``
        built by ``_build_hitl_question``; anything else becomes ``context``. Exceptions from
        ``_route`` propagate: a governed agent must not fall back to unrouted retrieval.

        Args:
            question: The user question with any ``/trigger`` command already stripped.

        Returns:
            The routing outcome for this turn, or ``None`` when the router is inactive.
        """
        if not self._router_active:
            return await super()._resolve_routed_context(question)  # type: ignore[misc]
        context, decision, trace = await self._route(question)
        if decision is not None and decision.routing_type == RoutingType.HITL:
            return RoutedContext(
                direct_reply=self._build_hitl_question(question, decision.candidates),
                decision=decision,
                trace=trace,
            )
        return RoutedContext(context=context, decision=decision, trace=trace)
```
**Why this shape**: fixed by the spec §3 Module 3 skeleton; mirrors `conversation()` (lines 391-404)
so both paths treat HITL and context identically.

### `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (MODIFY — append)
```python
# Append at end of file; add these imports to the file's import block:
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.registry.capabilities.models import IntentRouterConfig
from parrot.registry.capabilities.registry import CapabilityRegistry


class _RouterBot(IntentRouterMixin, BaseBot):
    """BaseBot with the intent-router mixin, for the M3 hook tests."""


def _router_bot(*, active: bool) -> _RouterBot:
    """A _RouterBot on the file's recording client; ``active`` calls configure_router()."""
    bot = _RouterBot(name="router-probe", llm=_RecordingClient(), memory_type="memory",
                     injection_detection=False, model="stub")
    bot.configure_conversation_memory()
    if active:
        bot.configure_router(IntentRouterConfig(), CapabilityRegistry())
    return bot

# FILL IN: test_mixin_hook_inactive_returns_none (bot._route = AsyncMock(); hook → None; _route not awaited),
#   test_mixin_hook_routes_once (patched _route returns ("CTX", decision, trace); hook → context "CTX"; awaited once; also via ask():
#   one await per turn and "CTX" in the client's system prompt), test_mixin_hook_hitl_direct_reply (decision with
#   RoutingType.HITL → direct_reply == bot._build_hitl_question(question, decision.candidates)),
#   test_conversation_routes_once (conversation() on an active router → _route awaited exactly once),
#   test_configure_router_warns_on_legacy_prompt (caplog: no builder + template without $context → one warning naming
#   the bot; with bot._prompt_builder set → none) — bounded by AC1, AC3, AC8, AC9
```
**Why**: the hook is tested on a real `BaseBot` so `super()` resolves to `AbstractBot`'s no-op. The
default `BaseBot` template contains `$context`; the warning test must set a template without it.

### FILL IN checklist
- [ ] Five test bodies; bounded by AC1, AC3, AC8, AC9

---

## Acceptance Criteria

- [ ] AC1 — with an active router, `ask()` calls `_route` once per turn and the routed context reaches
      the system prompt; `_build_vector_context` is not called.
- [ ] AC3 — a HITL decision returns the clarifying question from `_build_hitl_question` without a client call.
- [ ] AC6 — inactive router: hook returns `None`, `_route` not called; existing `test_intent_router*.py` pass unchanged.
- [ ] AC8 — `conversation()` on an active router routes exactly once.
- [ ] AC9 — `configure_router()` warns once, naming the bot, when there is no `PromptBuilder` and the
      template has neither `$context` nor `${context}`; no warning with a builder.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_no_regression.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_branch.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_output_mode_integration.py -q`

---

## Test Specification

Spec §4 rows for M3: `test_mixin_hook_inactive_returns_none`, `test_mixin_hook_routes_once`,
`test_mixin_hook_hitl_direct_reply`, `test_conversation_routes_once`,
`test_configure_router_warns_on_legacy_prompt`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`);
   TASK-6296 must be `done` first.
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`.
3. Commit only the two listed files; close with `parrot sdd task close TASK-6300 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6300
- Feature: ontology-intent-router-fixes
- Implementation SHA: 32a7e6562830968453f9aaeedccfd04fb8b93e7d
- Closed at (UTC): 2026-12-09T19:32:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 938s · Tokens: n/a |
