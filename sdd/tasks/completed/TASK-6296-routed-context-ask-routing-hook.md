# TASK-6296: RoutedContext model and the routing hook in ask() / ask_stream()

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

KI-3: `IntentRouterMixin` intercepts only `conversation()`, so the public entry points `ask()` and
`ask_stream()` (the ones AgentTalk calls) never route. This task builds the base half of the fix
(spec §2 Overview steps 1–5, §3 Modules 1 and 2): a `RoutedContext` model, a no-op extension hook
`AbstractBot._resolve_routed_context()` next to `_resolve_output_mode()`, and the call sites in
`BaseBot.ask()` / `BaseBot.ask_stream()` that bind the caller identity, call the hook once per turn
after the input guardrail, short-circuit a HITL reply without an LLM call, replace vector retrieval
with routed context, and expose the routing metadata. `IntentRouterMixin` overrides the hook in
TASK-6300.

---

## Scope

**Ladder**: M1 — R7 · reuses `RoutingDecision`, `RoutingTrace` (`registry/capabilities/models.py:89`, `:133`) · est. ~20 LOC
**Ladder**: M2 — R7 · reuses the `_resolve_output_mode` hook pattern (`abstract.py:5476`), `bind_ambient_permission_context` (`tools/ambient_context.py:22`), `_build_direct_skill_response` (`base.py:1347`), the `injected_context` branch of `conversation()` (`base.py:701-705`) · est. ~70 LOC

- Add `RoutedContext` (4 optional fields + an at-most-one-payload validator) to
  `parrot/registry/capabilities/models.py`, before `IntentRouterConfig`.
- Add the no-op `AbstractBot._resolve_routed_context(question)` directly after `_resolve_output_mode`.
- In `BaseBot.ask()`, right after the input-guardrail block: bind `permission_context`, call the hook
  with `_skill_question`, return a zero-token `AIMessage` (provider `"intent-router"`) on
  `direct_reply`; at the vector step use routed `context` instead of `_build_vector_context`; after
  `response.turn_id = turn_id` attach `routing_decision` / `routing_trace` metadata.
- The same three edits in `BaseBot.ask_stream()` (HITL: yield the text, then the `AIMessage`, return).
- Create `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` with the M1/M2 tests.

**NOT in scope**:
- `IntentRouterMixin._resolve_routed_context` and the legacy-prompt warning (TASK-6300).
- `invoke()` and `conversation()` — neither calls the hook (spec Non-Goals; AC7, AC8).
- AgentTalk identity forwarding (TASK-6297); the ontology agent (TASK-6298, TASK-6301).
- Removing the later `client._permission_context = bind_ambient_permission_context(...)` binds in
  `ask()`/`ask_stream()` — they stay (idempotent).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/registry/capabilities/models.py` | MODIFY | `model_validator` import; new `RoutedContext` model |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | TYPE_CHECKING import; no-op `_resolve_routed_context` hook |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | hook call, HITL short-circuit, routed vector context, routing metadata in `ask()` and `ask_stream()` |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | CREATE | M1/M2 unit tests (TASK-6300 appends the M3 tests) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09. Line numbers drifted from the spec's
> `558da2eb44` snapshot (`abstract.py` +23, `ask_stream()` +1–2); the numbers below are current.

### Verified Imports
```python
from pydantic import BaseModel, Field  # verified: registry/capabilities/models.py:18 (extend with model_validator)
from parrot.registry.capabilities.models import RoutingDecision, RoutingTrace, RoutingType  # verified: models.py:89,133,37
from ..tools.ambient_context import bind_ambient_permission_context, scoped_permission_context  # verified: base.py:64 (already imported)
from parrot.tools.ambient_context import ambient_permission_context, bind_ambient_permission_context  # verified: tools/ambient_context.py:22,32 (tests)
from parrot.bots.base import BaseBot  # verified: base.py:247
from parrot.clients.base import AbstractClient  # verified: used by tests/unit/bots/conftest.py:274
from parrot.models import AIMessage  # verified: tests/unit/bots/conftest.py:275
from parrot.models.responses import CompletionUsage  # verified: tests/unit/bots/conftest.py:276
from parrot.human.journal import HitlEventJournal  # verified: tests/human/test_hitl_audit_ingress.py:19
from parrot.human.events import HitlLifecycleEvent  # verified: tests/human/test_hitl_audit_ingress.py:17
from parrot.core.events.lifecycle.events import BeforeInvokeEvent, AfterInvokeEvent, InvokeFailedEvent  # verified: tests/unit/bots/test_invoke_event_content.py:17,132
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/registry/capabilities/models.py
class RoutingType(str, Enum):        # line 37; HITL = "hitl" at line 47
class RoutingDecision(BaseModel):    # line 89 — routing_type, candidates, cascades, confidence, reasoning
class RoutingTrace(BaseModel):       # line 133 — mode, entries, elapsed_ms
class IntentRouterConfig(BaseModel): # line 147 — insert RoutedContext BEFORE this class

# packages/ai-parrot/src/parrot/bots/abstract.py  (has `from __future__ import annotations`, line 5)
if TYPE_CHECKING:                    # line 100; last plain import `    from .suggestions import SuggestionEngine, SuggestionProvider` line 106
async def _resolve_output_mode(self, query: str, ctx: "Optional[RequestContext]") -> "Optional[OutputMode]":  # line 5476; body `return None` at 5504
def register_suggestion_provider(self, provider: "SuggestionProvider", *, prepend: bool = False) -> None:  # line 5507 — insert the hook BEFORE it

# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):                                  # line 247
@staticmethod
def _build_direct_skill_response(*, question: str, content: str, user_id: str, session_id: str, turn_id: str) -> AIMessage:  # line 1347
    # returns AIMessage(model="system", provider="skills", usage=CompletionUsage(0,0,0), metadata={"skill_command": True}, ...)
@scoped_permission_context                                   # line 1543
async def ask(self, question, session_id=None, user_id=None, ..., permission_context: Optional[Any] = None, ...)  # 1544; permission_context at 1558
    # HITL journal re-entry `return await BaseBot.ask(self, ...)` at 1609-1643 (before the hook)
    # _skill_question, _routed_skill_context = await self._skill_turn_for(question)   1691
    # session_id / user_id / turn_id defaulted at 1696-1698
    # input guardrail 1735-1758; `prompt_for_llm = _input_outcome.content` 1759; BeforeInvokeEvent emitted 1763-
    # vector step 1828-1840 (comment, `phase_started = time.perf_counter()`, `_build_vector_context(` call)
    # client._permission_context = bind_ambient_permission_context(permission_context)   1984 (stays)
    # response.context_sources = ... 2102; response.session_id 2104; response.turn_id = turn_id 2105
@scoped_permission_context                                   # line 2479
async def ask_stream(self, question, ..., permission_context: Optional[Any] = None, ...)  # 2480; permission_context at 2494
    # _skill_turn_for 2590; direct-reply yield pattern 2601-2610; guardrail 2641-2653
    # `prompt_for_llm = _input_outcome.content` 2654; vector step 2709-2721 (no phase_started)
    # client._permission_context = bind_ambient_permission_context(permission_context)   2799 (stays)
    # `ai_message.turn_id = _turn_id` 3058 (ai_message.metadata is a dict there: `.get(...)` at 3059)

# conversation() (pattern only — do NOT edit): injected_context branch base.py:701-705,
#   metadata attach base.py:856-864 uses `routing_trace.model_dump()` / `routing_decision.model_dump()`

# packages/ai-parrot/src/parrot/tools/ambient_context.py
def bind_ambient_permission_context(pctx: Any) -> Any:   # line 22 — None keeps the enclosing binding
def ambient_permission_context() -> Any:                 # line 32
def scoped_permission_context(method)                    # line 37 — coroutine: restores on exit; generator: per-step binding

# Test harness to copy (do not import across test packages):
#   packages/ai-parrot/tests/unit/bots/conftest.py:280-339 — _BudgetStubClient + make_bot (BaseBot(name=..., llm=client,
#   memory_type="memory", injection_detection=False, model="stub"); bot.configure_conversation_memory())
#   packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py:134 — _CONV_KWARGS
#   = {"use_conversation_history": False, "use_tools": False, "use_vector_context": False}; _record() at 137
#   packages/ai-parrot/tests/human/test_hitl_audit_ingress.py:23-45 — RecordingJournal(HitlEventJournal); bot.bind_hitl_journal(journal) (base.py:266)
```

### Does NOT Exist
- ~~`parrot.registry.capabilities.models.RoutedContext`~~ — created by this task.
- ~~`AbstractBot._resolve_routed_context` / `BaseBot._resolve_routed_context`~~ — created by this task.
- ~~`IntentRouterMixin._resolve_routed_context`~~ — TASK-6300; this task tests the hook with a stub override.
- ~~`IntentRouterMixin.ask()` / `.ask_stream()`~~ — do not exist and must NOT be added.
- ~~`BaseBot._routing_metadata` or any other new helper~~ — write the metadata dict inline.
- ~~a `make_bot` fixture under `packages/ai-parrot/tests/bots/`~~ — there is no `tests/bots/conftest.py`;
  `make_bot` lives in `tests/unit/bots/conftest.py` and is not visible to the new file: build the harness locally.
- ~~`invoke()` calling the hook~~ — `invoke()`'s own input pipeline is at `base.py:1127`; leave it alone.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/registry/capabilities/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RoutingDecision",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RoutingTrace",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#IntentRouterConfig",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._resolve_output_mode",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._build_direct_skill_response",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#bind_ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
`_resolve_output_mode` (`abstract.py:5476`) is the exact template: a documented no-op on
`AbstractBot`, overridden by `IntentRouterMixin` with a `super()` chain, called once per entry point.
`conversation()`'s `injected_context` branch (`base.py:701-705`) is the template for replacing
retrieval; its metadata block (`base.py:856-864`) is the template for the `model_dump()` metadata.

### Key Constraints
- The hook runs AFTER the input guardrail block and BEFORE `BeforeInvokeEvent` in both methods, so a
  blocked input never routes (AC4) and a HITL reply emits no invoke event (AC3, FEAT-971).
- Bind identity with `bind_ambient_permission_context(permission_context)` immediately before the hook
  (AC5). Never bind outside `ask()`/`ask_stream()`: the `@scoped_permission_context` decorator is what
  restores the caller's binding.
- Hook exceptions propagate — do not wrap the hook call in `try/except` (a governed agent must not
  silently fall back to unrouted retrieval).
- A routed `context` replaces retrieval only when truthy, exactly like `conversation()`'s
  `if injected_context:`; `None`/`""` keeps the normal `_build_vector_context` call.
- `self.logger` only; no `print`. Keep every existing line of the two methods; only add.
- HITL re-entry: `ask()` re-enters `BaseBot.ask(self, ...)` when a journal is bound (`base.py:1609-1643`)
  and returns before the hook, so the hook runs once — prove it with `test_hitl_journal_reentry_routes_once`.

### References in Codebase
- `packages/ai-parrot/tests/unit/bots/conftest.py:280-339` — offline stub client + BaseBot factory to copy.
- `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py:389-405`, `:535-556` — how direct
  replies and blocked inputs are asserted to emit no invoke event.

**Regression check** (outside the spec's Validation Contract; run by hand before closing, report any failure in the Completion Note):
- `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py`
- `packages/ai-parrot/tests/unit/bots/test_current_tenant_binding.py`

---

## Implementation Blueprint

### Steps (in order)
1. Add `RoutedContext` to `models.py` — *why*: the hook needs one typed carrier for context, HITL reply, decision and trace.
2. Add the no-op hook to `abstract.py` — *why*: `ask()`/`ask_stream()` must work for every bot, router or not (AC6).
3. Edit `ask()` at its three sites, then `ask_stream()` at its three sites — *why*: the routing step must
   sit between the guardrail and `BeforeInvokeEvent`, and its outcome must reach the prompt and the metadata.
4. Write the tests and run the regression set below — *why*: `ask()`/`ask_stream()` have 70+ dependents
   (spec Consequences, blast-radius findings).

### `packages/ai-parrot/src/parrot/registry/capabilities/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from pydantic import BaseModel, Field' packages/ai-parrot/src/parrot/registry/capabilities/models.py)
# REPLACE line 18 `from pydantic import BaseModel, Field` with:
from pydantic import BaseModel, Field, model_validator
```
```python
# occurrences: 1 (verified: grep -c 'class IntentRouterConfig(BaseModel):' packages/ai-parrot/src/parrot/registry/capabilities/models.py)
# BEFORE — insert above `class IntentRouterConfig(BaseModel):` (verified: models.py:147), followed by two blank lines
class RoutedContext(BaseModel):
    """Outcome of intent routing for one ask()/ask_stream() turn (FEAT-1003).

    ``context`` replaces the turn's vector context; ``direct_reply`` is returned to the
    user without an LLM call (HITL clarification). At most one of the two is set; both
    ``None`` means routing produced nothing and normal retrieval runs.

    Args:
        context: Routed context that replaces vector retrieval for the turn.
        direct_reply: Clarifying question returned without an LLM call.
        decision: The routing decision that produced this outcome.
        trace: The routing trace of this turn.
    """

    context: Optional[str] = None
    direct_reply: Optional[str] = None
    decision: Optional[RoutingDecision] = None
    trace: Optional[RoutingTrace] = None

    @model_validator(mode="after")
    def _at_most_one_payload(self) -> "RoutedContext":
        """Raise ValueError when both ``context`` and ``direct_reply`` are set."""
        if self.context is not None and self.direct_reply is not None:
            raise ValueError("RoutedContext carries context or direct_reply, never both")
        return self
```
**Why this shape**: fixed by the spec §3 Module 1 skeleton; `Optional` is already imported (line 16).
Do not add fields, do not make it frozen.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    from .suggestions import SuggestionEngine, SuggestionProvider' packages/ai-parrot/src/parrot/bots/abstract.py)
# AFTER — insert below `    from .suggestions import SuggestionEngine, SuggestionProvider` (verified: abstract.py:106), inside `if TYPE_CHECKING:`
    from parrot.registry.capabilities.models import RoutedContext
```
```python
# occurrences: 1 (verified: grep -c '    def register_suggestion_provider(self, provider: "SuggestionProvider", *, prepend: bool = False) -> None:' packages/ai-parrot/src/parrot/bots/abstract.py)
# BEFORE — insert above `    def register_suggestion_provider(...)` (verified: abstract.py:5507), i.e. directly after _resolve_output_mode
    async def _resolve_routed_context(self, question: str) -> "Optional[RoutedContext]":
        """Extension point for pre-LLM intent routing on ask()/ask_stream() (FEAT-1003).

        Default: **no-op** — returns ``None``, so ``ask()``/``ask_stream()`` behave exactly as
        before. ``IntentRouterMixin`` overrides it and chains ``super()`` when inactive; this is
        the cooperative-MRO terminal of that chain. Never called from ``invoke()`` (the router's
        own LLM fallback calls ``invoke()``) or from ``conversation()`` (the mixin's
        ``conversation()`` override already routes there).

        Args:
            question: The user question with any ``/trigger`` command already stripped.

        Returns:
            The routing outcome for this turn, or ``None`` when no routing happened.
        """
        return None
```
**Why**: string annotation + TYPE_CHECKING import keeps the import graph unchanged at runtime.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY) — `ask()`, site 1 of 3
```python
# occurrences: 3 (verified: grep -c 'prompt_for_llm = _input_outcome.content' packages/ai-parrot/src/parrot/bots/base.py → 1127 invoke, 1759 ask, 2654 ask_stream)
# FILL IN: disambiguate — the ask() occurrence is the one followed by:
#             prompt_for_llm = _input_outcome.content
#
#             # FEAT-176: publish the trace context resolved above and emit
#             # BeforeInvokeEvent.
# AFTER `prompt_for_llm = _input_outcome.content` (verified: base.py:1759), before the FEAT-176 comment:

            # FEAT-1003: pre-LLM intent routing, after the INPUT guardrail (a blocked input never
            # routes) and with the caller identity bound (restored by @scoped_permission_context).
            bind_ambient_permission_context(permission_context)
            _intent_routed = await self._resolve_routed_context(_skill_question)
            if _intent_routed is not None and _intent_routed.direct_reply is not None:
                # HITL clarification: no LLM call, and returned before BeforeInvokeEvent so the
                # turn emits no invoke event (FEAT-971), like a guardrail-blocked input.
                _hitl_reply = self._build_direct_skill_response(
                    question=question,
                    content=_intent_routed.direct_reply,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=turn_id,
                )
                _hitl_reply.provider = "intent-router"
                _hitl_reply.metadata = {}
                # FILL IN: add "routing_decision" / "routing_trace" via .model_dump() when not None — bounded by AC3, base.py:856-864
                return _hitl_reply
```

### `base.py` — `ask()`, site 2 of 3 (vector step)
```python
# occurrences: 1 as a 3-line group (verified: grep -c '# Get vector context (method handles use_vectors check internally)' → 3 at 706/1828/2709;
#   only 1828 is followed by `phase_started = time.perf_counter()` then `vector_context, vector_meta = await self._build_vector_context(`)
# REPLACE base.py:1829-1840 (`phase_started = ...` through the call's closing `)`) with:
            phase_started = time.perf_counter()
            if _intent_routed is not None and _intent_routed.context:
                # FEAT-1003: routed context replaces retrieval, as conversation() does with injected_context.
                vector_context, vector_meta = _intent_routed.context, {}
            else:
                vector_context, vector_meta = await self._build_vector_context(
                    question,
                    use_vectors=use_vector_context,
                    search_type=search_type,
                    search_kwargs=search_kwargs,
                    ensemble_config=ensemble_config,
                    metric_type=metric_type,
                    limit=limit,
                    score_threshold=score_threshold,
                    return_sources=return_sources,
                )
```

### `base.py` — `ask()`, site 3 of 3 (metadata)
```python
# occurrences: 3 (verified: grep -c 'response.turn_id = turn_id' → 854 conversation, 1196 invoke, 2105 ask)
# FILL IN: disambiguate — the ask() occurrence follows `response.context_sources = vector_info.get("context_sources", [])` (base.py:2102, occurrences 1)
#   and a blank line + `response.session_id = session_id` (2104). AFTER `response.turn_id = turn_id` (base.py:2105):

                # FEAT-1003: expose the routing outcome, as conversation() does.
                if _intent_routed is not None:
                    if response.metadata is None:
                        response.metadata = {}
                    # FILL IN: set "routing_decision" / "routing_trace" via .model_dump() when not None — bounded by AC2
```

### `base.py` — `ask_stream()`, sites 1–3
```python
# Site 1 — AFTER the ask_stream() `prompt_for_llm = _input_outcome.content` (base.py:2654), the occurrence followed by
#   `# FEAT-176: emit BeforeInvokeEvent (FEAT-971: after the INPUT guardrail, as`:
            # FEAT-1003: same routing step as ask().
            bind_ambient_permission_context(permission_context)
            _intent_routed = await self._resolve_routed_context(_skill_question)
            if _intent_routed is not None and _intent_routed.direct_reply is not None:
                yield _intent_routed.direct_reply
                _hitl_reply = self._build_direct_skill_response(
                    question=question,
                    content=_intent_routed.direct_reply,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=_turn_id,
                )
                _hitl_reply.provider = "intent-router"
                _hitl_reply.metadata = {}
                # FILL IN: routing metadata exactly as in ask() site 1
                yield _hitl_reply
                return

# Site 2 — REPLACE base.py:2710-2720 (the `vector_context, vector_meta = await self._build_vector_context(` call directly
#   under `# Get vector context ...` at 12-space indent, no phase_started between; 1 occurrence as a pair) with the same
#   `if _intent_routed is not None and _intent_routed.context: ... else: <original call>` as ask() site 2 (no phase_started here).

# Site 3 — AFTER `ai_message.turn_id = _turn_id` (verified: base.py:3058, occurrences 1):
                    # FEAT-1003: expose the routing outcome on the final AIMessage.
                    # FILL IN: same metadata block as ask() site 3, on `ai_message` (guard `ai_message.metadata is None`)
```
**Why**: the three sites mirror `ask()` so both public entry points behave the same (AC1–AC3). The
`yield text → yield AIMessage → return` order is the existing direct-reply contract (`base.py:2601-2610`).

### `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (CREATE)
```python
"""FEAT-1003: intent routing on ask()/ask_stream() through _resolve_routed_context."""

from __future__ import annotations

import uuid
from typing import Any, Optional
from unittest.mock import AsyncMock

import pytest

from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.registry.capabilities.models import RoutedContext, RoutingDecision, RoutingTrace, RoutingType
from parrot.tools.ambient_context import ambient_permission_context, bind_ambient_permission_context

_KWARGS = {"use_conversation_history": False, "use_tools": False}


class _RecordingClient(AbstractClient):
    """Offline client that records every system prompt it receives."""

    client_type = "stub"
    supported_models = ["stub"]

    def __init__(self, reply: str = "ok", **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.reply = reply
        self.system_prompts: list[str] = []

    async def get_client(self) -> "_RecordingClient":
        return self

    async def _ensure_client(self) -> "_RecordingClient":
        return self

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        self.system_prompts.append(str(kwargs.get("system_prompt") or ""))
        return AIMessage(input=prompt, output=self.reply, model="stub", provider="stub",
                         usage=CompletionUsage(), turn_id=str(uuid.uuid4()))

    async def ask_stream(self, prompt: str, **kwargs: Any):
        self.system_prompts.append(str(kwargs.get("system_prompt") or ""))
        yield self.reply

    async def resume(self, session_id: str, user_input: str, state: dict) -> Any:
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        raise NotImplementedError


def _bot() -> tuple[BaseBot, _RecordingClient]:
    """A BaseBot with the recording client and in-memory conversation memory."""
    client = _RecordingClient()
    bot = BaseBot(name="routing-probe", llm=client, memory_type="memory", injection_detection=False, model="stub")
    bot.configure_conversation_memory()
    return bot, client


def test_routed_context_rejects_both_payloads() -> None:
    with pytest.raises(ValueError):
        RoutedContext(context="x", direct_reply="y")


@pytest.mark.asyncio
async def test_ask_uses_routed_context() -> None:
    # FILL IN: hook returns RoutedContext(context="ROUTED-MARKER", decision=RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX),
    #   trace=RoutingTrace()); bot._build_vector_context = AsyncMock(...); assert not awaited, marker in client.system_prompts[-1],
    #   response.metadata["routing_decision"] set — bounded by AC1, AC2
    ...

# FILL IN: test_ask_stream_uses_routed_context, test_ask_direct_reply_skips_llm (no client call, provider "intent-router",
#   zero tokens, no BeforeInvokeEvent), test_ask_stream_direct_reply_skips_llm (text then AIMessage), test_blocked_input_never_routes
#   (patch bot._run_input_pipeline to a blocked outcome, see test_invoke_event_content.py:535-556), test_identity_bound_before_routing
#   (inside the hook ambient_permission_context() is the passed object; after ask() the outer binding is back),
#   test_hook_default_is_noop, test_invoke_never_routes, test_hitl_journal_reentry_routes_once — bounded by AC1–AC7
```
**Why**: `use_vector_context` is left at its default so `_build_vector_context` would run without
routing — the assertion that it is NOT awaited is meaningful. Patch the hook per instance
(`bot._resolve_routed_context = AsyncMock(return_value=...)`) — no mixin here (that is TASK-6300).

### FILL IN checklist
- [ ] `base.py` `ask()` site 1 — routing metadata dict on the HITL reply; bounded by AC3
- [ ] `base.py` `ask()` site 3 — `routing_decision` / `routing_trace` via `.model_dump()`; bounded by AC2
- [ ] `base.py` `ask_stream()` sites 1 and 3 — same metadata; bounded by AC2, AC3
- [ ] Anchor disambiguation for the 3-occurrence `prompt_for_llm` and `response.turn_id` lines
- [ ] Test bodies listed in the test-file block; bounded by AC1–AC7

---

## Acceptance Criteria

- [ ] AC1 — with a hook returning `RoutedContext(context=X)`, `ask()` puts X in the system prompt sent to
      the client and never awaits `_build_vector_context`.
- [ ] AC2 — same for `ask_stream()`; both final `AIMessage`s carry `metadata["routing_decision"]` and
      `metadata["routing_trace"]`.
- [ ] AC3 — `direct_reply` returns without any client call: `ask()` as a zero-token `AIMessage` with
      provider `intent-router`; `ask_stream()` as the text then that `AIMessage`; no invoke events.
- [ ] AC4 — an input blocked by the input guardrail never calls the hook.
- [ ] AC5 — inside the hook `ambient_permission_context()` is the `permission_context` passed to the
      call; the previous binding is restored when the call ends.
- [ ] AC6 — a bot with the default hook behaves as before; the existing `test_intent_router*.py` files
      and the regression files below pass unchanged.
- [ ] AC7 — `invoke()` never calls `_resolve_routed_context`.
- [ ] `ruff check` clean on the three source files and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_no_regression.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_branch.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_output_mode_integration.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ask_stream_public_error.py -q`

---

## Test Specification

See the CREATE block above; the spec §4 rows for M1/M2 are the required test names, plus
`test_hitl_journal_reentry_routes_once` (spec §7 "HITL re-entry" risk).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`).
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`.
3. Re-verify every anchor above with `grep -n` before editing; `base.py` moves often.
4. Commit only the four listed files; close with `parrot sdd task close TASK-6296 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6296
- Feature: ontology-intent-router-fixes
- Implementation SHA: 6e89c4586526e66acbfa0b0aaad261196d8374cb
- Closed at (UTC): 2026-12-09T19:13:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 448s · Tokens: n/a |
