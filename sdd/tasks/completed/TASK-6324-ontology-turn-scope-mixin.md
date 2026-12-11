# TASK-6324: Turn scope — OntologyTurnToolsMixin

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6320, TASK-6322
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (Goal G3). Moves the example's turn machinery — `_OntologyTurnState` /
`_OntologyTurnScope` (agents/ontology_agent.py:66, :72) and the `ask` / `conversation` /
`ask_stream` / `execute_llm_call` / `_prepare_stream_request` overrides (:209-:264) — into a
reusable core mixin, with the review corrections (spec §9 rows 1 and 3):

- `invoke()` is wrapped too, and the mixin is its **sole** public owner: it opens exactly one scope
  and calls the protected hook `_invoke_in_turn`, which `OntologyAgent` overrides (TASK-6329). The
  default hook reaches `BaseBot.invoke` with the scope and bundle still active (Q5, AC36).
- `execute_llm_call` stamps the shared client with the ambient permission **marker**
  (`bind_ambient_permission_context(None)`), the same protocol `BaseBot.ask` uses at
  `bots/base.py:2010` — that supplies the client binding `BaseBot.invoke` lacks.
- scope exit always awaits `bundle.cleanup()`; cleanup errors never mask the turn error, and
  cancellation propagates only after release completes.

---

## Scope

**Ladder**: R3 · moves `_OntologyTurnState`, `_OntologyTurnScope` and five overrides (agents/ontology_agent.py:66, :72, :209-:264); reuses `RequestToolPreparation` (bots/base.py:116) and `execute_llm_call` (bots/abstract.py:1650) · est. ~145 LOC

- Create `packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py` with `OntologyTurnState`,
  `OntologyTurnScope`, `OntologyTurnToolsMixin` (all methods of the spec skeleton).
- Create `packages/ai-parrot/tests/bots/test_ontology_turn_tools.py`.

**NOT in scope**: routing, identity binding, `ontology_process` (TASK-6328/6329); exporting the
mixin from `parrot/bots/mixins/__init__.py` (not declared by the spec — import it by module path).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py` | CREATE | state, scope, mixin |
| `packages/ai-parrot/tests/bots/test_ontology_turn_tools.py` | CREATE | turn-scope tests on a `BaseBot` double |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.base import BaseBot, RequestToolPreparation                         # bots/base.py:116 (dataclass)
from parrot.tools.ambient_context import bind_ambient_permission_context, scoped_permission_context  # ambient_context.py:22, :37
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle                # TASK-6322
from parrot.knowledge.ontology.principal import Principal                             # TASK-6320
```

### Existing Signatures to Use
```python
# bots/base.py
@dataclass
class RequestToolPreparation:                       # :116
    use_tools: bool; structured_output: Any = None; request_tools: Optional[List[Any]] = None
async def conversation(self, question: str, ..., use_tools: Optional[bool] = None, trace_context=None, **kwargs) -> AIMessage   # :456
async def invoke(self, question: str, session_id=None, user_id=None, use_conversation_history: bool = True,
                 memory=None, ctx=None, response_model=None, **kwargs) -> AIMessage   # :1005 — no permission_context, no routing;
    #   forwards **kwargs to create_system_prompt (:1157) and calls self.execute_llm_call(client, "ask", **llm_kwargs)
    #   WITHOUT use_tools / tools
async def ask(self, question: str, ..., permission_context=None, ..., use_tools: Optional[bool] = None, ...) -> AIMessage   # :1544
async def _prepare_stream_request(self, question: str, *, llm, rendered_history, output_mode, use_tools: bool,
                                  structured_output, ctx=None) -> RequestToolPreparation   # :2496
@scoped_permission_context  # :2514
async def ask_stream(self, question: str, ..., use_tools: bool = True, ...) -> AsyncIterator[Union[str, AIMessage]]  # :2515
#   applies the overlay at :2878: if _prep.request_tools is not None: llm_kwargs["tools"] = _prep.request_tools
#   binds the client marker at :2010 / :2859: client._permission_context = bind_ambient_permission_context(permission_context)

# bots/abstract.py
async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any   # :1650

# bots/agent.py
def _get_default_tools(self, tools: Optional[list], *, use_tools: bool = True) -> List[AbstractTool]   # :572

# tools/ambient_context.py
def bind_ambient_permission_context(pctx: Any) -> Any        # :22 — None keeps the enclosing binding; returns the marker
def scoped_permission_context(method)                        # :37 — restores the binding after a coroutine

# Behaviour being moved: agents/ontology_agent.py:66-96 (state + scope), :205-:264 (overrides).
```

### Does NOT Exist
- ~~`parrot.bots.mixins.ontology_tools`~~ / ~~`OntologyTurnToolsMixin`~~ — created by this task
- ~~`OntologyTurnToolsMixin._invoke_in_turn`~~ — new protected seam created here (no prior implementation)
- ~~a `permission_context` parameter on `BaseBot.invoke`~~ — it has none (:1005); identity binding is TASK-6329's hook
- ~~`@asynccontextmanager` for the scope~~ — explicit `__aenter__`/`__aexit__` is required (spec §7)
- ~~reentrant scopes~~ — every public turn gets a fresh scope; do not make scopes reentrant to work around MRO

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_turn_tools.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.invoke",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._prepare_stream_request",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.execute_llm_call",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent._get_default_tools",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#bind_ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#scoped_permission_context"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- One `ContextVar` per instance, created in a cooperative `__init__(self, *args, **kwargs)` after
  `super().__init__(*args, **kwargs)` (name it `f"ontology_turn_{id(self)}"`).
- Tool rule inside a turn (both LLM entry points): `tools = list(bundle.tools)` or `[]`;
  `use_tools = enable_tools and state.use_tools and <caller use_tools> and bool(tools)`; when not
  allowed, `tools = []` and `use_tools = False`. Outside a turn: delegate unchanged.
- `invoke`: capture the caller's `use_tools` on the state (`kwargs.pop("use_tools", True)`) because
  `BaseBot.invoke` does not forward it to `execute_llm_call`.
- `__aexit__`: reset the ContextVar first, then always await `bundle.cleanup()`; if the turn raised,
  an ordinary cleanup error is logged and the turn error propagates; `CancelledError` from cleanup
  propagates (the bundle already finished releasing before raising it).
- `ask_stream` keeps the scope open until exhaustion or close, and explicitly `aclose()`s the
  delegated generator in `finally`.
- `_set_turn_bundle`: store the bundle in the active state, cleaning a previous one first; no-op
  (but release the new bundle) when no state is active.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: names fixed by the spec skeleton.
2. Fill `OntologyTurnScope.__aexit__` — *why*: AC13 turn half.
3. Fill the two LLM hooks with the shared rule — *why*: AC15.
4. Write the tests on `class _Bot(OntologyTurnToolsMixin, BaseBot)` built like `_bot()` in `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py:73-79` — *why*: proves behaviour on the real `BaseBot` paths.

### `packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py` (CREATE)
```python
"""Request-local ontology tools bound to one bot turn (FEAT-1007 M5)."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any

from parrot.bots.base import RequestToolPreparation
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.principal import Principal
from parrot.tools.ambient_context import bind_ambient_permission_context, scoped_permission_context

logger = logging.getLogger(__name__)


@dataclass
class OntologyTurnState:
    """Per-turn holder of the guarded tools and the resolved principal."""

    bundle: OntologyToolBundle | None = None
    principal: Principal | None = None
    use_tools: bool = True


class OntologyTurnScope:
    """Async context manager installing a fresh turn state and releasing its bundle on exit."""

    def __init__(self, scope_var: ContextVar[OntologyTurnState | None]) -> None:
        self._scope_var = scope_var
        self._state: OntologyTurnState | None = None
        self._token: Token[OntologyTurnState | None] | None = None

    async def __aenter__(self) -> OntologyTurnState:
        self._state = OntologyTurnState()
        self._token = self._scope_var.set(self._state)
        return self._state

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        # FILL IN: reset token; await bundle.cleanup() if any; ordinary cleanup errors never mask a turn
        #          error (log type name); CancelledError propagates after release — AC13
        raise NotImplementedError


class OntologyTurnToolsMixin:
    """Place before the bot class in the MRO. One ContextVar per instance."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._ontology_turn_var: ContextVar[OntologyTurnState | None] = ContextVar(
            f"ontology_turn_{id(self)}", default=None
        )

    def _ontology_turn_scope(self) -> OntologyTurnScope:
        return OntologyTurnScope(self._ontology_turn_var)

    def _current_turn_state(self) -> OntologyTurnState | None:
        return self._ontology_turn_var.get()

    async def _set_turn_bundle(self, bundle: OntologyToolBundle) -> None:
        """Store the bundle in the active state, cleaning a previous one; no-op with no state."""
        # FILL IN — bounded by Key Constraints
        raise NotImplementedError

    async def ask(self, *args: Any, **kwargs: Any) -> Any:
        async with self._ontology_turn_scope():
            return await super().ask(*args, **kwargs)

    async def conversation(self, *args: Any, **kwargs: Any) -> Any:
        async with self._ontology_turn_scope():
            return await super().conversation(*args, **kwargs)

    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        """Keep the scope open until exhaustion or close; close the delegated stream in finally."""
        async with self._ontology_turn_scope():
            stream = super().ask_stream(*args, **kwargs)
            try:
                async for chunk in stream:
                    yield chunk
            finally:
                await stream.aclose()

    @scoped_permission_context
    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        """The sole public invoke override: one fresh scope, caller use_tools on the state."""
        async with self._ontology_turn_scope() as state:
            state.use_tools = bool(kwargs.pop("use_tools", True))
            return await self._invoke_in_turn(*args, **kwargs)

    async def _invoke_in_turn(self, *args: Any, **kwargs: Any) -> Any:
        """Protected extension point; default reaches BaseBot.invoke inside the open scope."""
        return await super().invoke(*args, **kwargs)

    async def execute_llm_call(self, client: Any, method: str = "ask", **llm_kwargs: Any) -> Any:
        """Inside a turn: exactly the bundle tools, the ambient marker on the client; else unchanged."""
        state = self._current_turn_state()
        if state is not None:
            # FILL IN: shared tool rule (Key Constraints) -> llm_kwargs["tools"], llm_kwargs["use_tools"];
            #          client._permission_context = bind_ambient_permission_context(None) — AC15, AC33
            pass
        return await super().execute_llm_call(client, method, **llm_kwargs)

    async def _prepare_stream_request(
        self, question: str, *, llm: Any, rendered_history: Any, output_mode: Any,
        use_tools: bool, structured_output: Any, ctx: Any = None,
    ) -> RequestToolPreparation:
        state = self._current_turn_state()
        if state is None:
            return await super()._prepare_stream_request(
                question, llm=llm, rendered_history=rendered_history, output_mode=output_mode,
                use_tools=use_tools, structured_output=structured_output, ctx=ctx,
            )
        # FILL IN: same rule; return RequestToolPreparation(use_tools=..., structured_output=structured_output, request_tools=...)
        raise NotImplementedError

    def _get_default_tools(self, tools: list[Any] | None, *, use_tools: bool = True) -> list[Any]:
        """Only the tools passed in; the global tool_manager gets no default tools."""
        del use_tools
        return list(tools) if tools else []
```
**Why this shape**: all public/protected names come from the spec skeleton. `invoke` carries the
decorator so the identity bound later by `_invoke_in_turn` (TASK-6329) is restored after cleanup.
`_invoke_in_turn` calls `super().invoke`, which skips this mixin's own `invoke` — no second scope.

### `packages/ai-parrot/tests/bots/test_ontology_turn_tools.py` (CREATE)
```python
"""FEAT-1007 M5: ontology turn scope on a BaseBot double."""

from __future__ import annotations

import asyncio

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.mixins.ontology_tools import OntologyTurnToolsMixin
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle


class _Bot(OntologyTurnToolsMixin, BaseBot):
    """BaseBot with the turn mixin; tests install a bundle via _set_turn_bundle inside the turn."""


# FILL IN: a recording AbstractClient like test_intent_router_ask_routing.py:33-71 and a builder like :73-79

async def test_turn_scope_releases_on_success_error_cancel() -> None: ...         # FILL IN
async def test_turn_scopes_isolated_between_concurrent_asks() -> None: ...        # FILL IN
async def test_execute_llm_call_passes_only_bundle_tools() -> None: ...           # FILL IN: tools in turn; disabled with none; untouched outside
async def test_stream_request_uses_request_tools_overlay() -> None: ...           # FILL IN
async def test_ask_stream_scope_open_until_exhausted() -> None: ...               # FILL IN: close the stream explicitly
async def test_invoke_runs_inside_turn_scope() -> None: ...                       # FILL IN: also on error
async def test_invoke_hook_uses_one_scope() -> None: ...                          # FILL IN: same state from _invoke_in_turn to the client call; nested public turn isolated
async def test_invoke_disabled_tools_and_ambient_client_marker() -> None: ...     # FILL IN: use_tools=False survives; client gets the marker; concurrent callers keep identities
```

### FILL IN checklist
- [ ] `OntologyTurnScope.__aexit__`; bounded by AC13
- [ ] `_set_turn_bundle`; bounded by Key Constraints
- [ ] `execute_llm_call` / `_prepare_stream_request` tool rule and marker; bounded by AC15, AC33
- [ ] client double and eight tests with real bodies

---

## Acceptance Criteria

- [ ] AC13 (turn half): the bundle is released on success, failure, timeout and cancellation.
- [ ] AC14: two concurrent turns on one instance never see each other's tools.
- [ ] AC15: inside a turn the client receives exactly the bundle's tools; with none, tools are disabled; the global `tool_manager` holds no business tool.
- [ ] AC36 (mixin half): one public invoke has one scope; its bundle survives delegation to `BaseBot.invoke`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_turn_tools.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M5 rows and the M5 half of the M5/M7 rows).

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
9. **Close the task** with `parrot sdd task close TASK-6324 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6324
- Feature: declarative-ontology-agent
- Implementation SHA: c7ad2774b18c1a20122dd67d246e6b8653614b96
- Closed at (UTC): 2026-12-11T00:13:56+00:00
- Fix commits: c7ad2774b18c1a20122dd67d246e6b8653614b96

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 443s · Tokens: n/a · Review fix: bundle leak on cross-task stream close (coder-feedback:134212973dd506fca68d1c62; 9 passed) |
