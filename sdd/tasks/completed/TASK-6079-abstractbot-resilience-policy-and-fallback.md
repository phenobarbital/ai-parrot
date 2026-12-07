# TASK-6079: AbstractBot resilience policy — deadline, client hand-down and cross-provider fallback

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6074
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 — the core of FEAT-968. `AbstractBot` gains a `resilience` declaration (class
attribute or ctor kwarg), hands `retry` / `fallback_model` to every client it builds, owns the
secondary client (code relocated from `ModelSwitchingMixin`), and enforces the deadline and the
cross-provider fallback in `execute_llm_call`. Not delegation-eligible: relocation across a 6k-line
class with MRO interplay needs judgement.

The mixin is NOT edited here (TASK-6080 does it). Until then the mixin keeps overriding the moved
names; this task must keep `test_model_switching_mixin.py` green.

---

## Scope

**Ladder**: M7 R7 · `execute_llm_call` (`bots/abstract.py:1422`), code relocated from `ModelSwitchingMixin` (`:115`, `:150`, `:166`, `:216`, `:432-481`, `:483`), `asyncio.timeout` (stdlib, Python ≥3.11.4) · est. ~90 new + ~130 moved

- Class attrs: `resilience: Optional[ResiliencePolicy] = None`, `EVENT_MODEL_SWITCHED = "model_switched"`,
  `_secondary_client: Optional[AbstractClient] = None`.
- `__init__`: `resilience` kwarg (model or dict) overrides the class attribute; a dict is validated (AC2).
- `_create_llm_client`: forward `retry_policy=` / `fallback_model=` to the client ctor unless
  `config.extra` already names them; for an injected `client_instance` assign them on the instance
  (bot declaration wins, logged at INFO).
- `post_configure`: build `_secondary_client` from `resilience.secondary_llm` via `configure_llm`, once
  (idempotent — `post_configure` can run more than once).
- `tool_clients`, `should_switch_on`, `_fallback_client`, `cleanup` (secondary close), and the helpers
  `_client_label`, `_client_info`, `_response_info`, `_annotate`, `_emit_switch_event` (moved unchanged).
- `execute_llm_call`: no policy → today's body, same calls in the same order (AC1). With a policy → the
  existing body under `asyncio.timeout(policy.timeout)` when set; on failure, cross-provider fallback once.
- Create `packages/ai-parrot/tests/bots/test_resilience_policy.py` (M7 unit rows + the integration row
  `test_agent_ask_with_full_policy`).

**NOT in scope**: `bots/mixins/model_switching.py` (TASK-6080); streaming (TASK-6081); DB-backed bot
model columns (deferred); flow/crew/tool timeouts (non-goal).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | policy, client hand-down, secondary lifecycle, deadline + fallback |
| `packages/ai-parrot/tests/bots/test_resilience_policy.py` | CREATE | M7 unit tests + full-policy integration test |
| `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` | MODIFY | Keep `FakeBase` in step with the split `execute_llm_call` (moved-symbol edits only) |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`.

### Verified Imports
```python
from parrot.clients.models import LLMConfig, ResiliencePolicy   # LLMConfig verified: clients/models.py:8; ResiliencePolicy from TASK-6074
from parrot.core.exceptions import BudgetError                  # verified: core/exceptions.py:40 (abstract.py:28 imports BudgetExhausted only)
from ..exceptions import ConfigError                            # verified: bots/abstract.py:27
import asyncio                                                  # verified: bots/abstract.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
from __future__ import annotations                                              # :5 (annotations are strings)
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # :281
    __slots__ = ("name", "_llm", "_llm_config", "_llm_kwargs", "_prompt_pipeline")  # :288 — parents have __dict__, class attrs + instance assignment work
    durable_floor_timeout_s: float = 5.0                                         # :363
    # __init__ kwarg pattern: self.durable_floor_timeout_s = float(kwargs.get("durable_floor_timeout_s", ...))  # :704
    def _create_llm_client(self, config: LLMConfig) -> AbstractClient:           # :1206
        # :1219-1225 client_instance branch (tool_manager + enable_redaction assigned, returned)
        # :1230-1238 client = config.client_class(model=..., temperature=..., top_k=..., top_p=..., max_tokens=..., tool_manager=..., **config.extra)
    def _trigger_event(self, event_name: str, **kwargs) -> None:                 # :1301
    async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:  # :1422-1464
        # :1444-1453 current_budget_scope() block (designate owner, forward budget_scope) — MUST stay inside the guarded body
        # :1454-1455 non-ask passthrough ; :1458-1464 last_call_cost / client.ask / backfill_estimated_cost
    async def post_configure(self) -> None:                                      # :2010 — no-op today; may run more than once
    async def cleanup(self) -> None:                                             # :6246 — closes self._llm first

# packages/ai-parrot/src/parrot/interfaces/tools.py
    def tool_clients(self) -> List[AbstractClient]:                              # :394 — [self._llm] or []
    def configure_llm(self, llm: Union[str, Callable] = None, **kwargs) -> AbstractClient:  # :541 → _resolve_llm_config → _create_llm_client (:546)

# packages/ai-parrot/src/parrot/bots/mixins/model_switching.py — SOURCE of the relocated code (copy, do not edit)
    async def post_configure(self) -> None:          # :115-148
    def tool_clients(self) -> List[AbstractClient]:  # :150-163
    def should_switch_on(self, error) -> bool:       # :166-181
    async def _fallback_call(self, client, method, **llm_kwargs):  # :216-276 — metadata payload shape to reproduce
    _client_info :432 · _response_info :442 · _client_label :450 · _annotate :459 · _emit_switch_event :470 · cleanup :483
```

### Does NOT Exist
- ~~`AbstractBot.resilience`~~, ~~`.should_switch_on`~~, ~~`._secondary_client`~~, ~~`._fallback_client`~~ — this task adds them
- ~~`AbstractBot.tool_clients`~~ defined in `abstract.py` — inherited from `interfaces/tools.py:394`; this task adds the override
- ~~`AbstractBot.configure_llm`~~ in `abstract.py` — inherited from `interfaces/tools.py:541`
- ~~`asyncio.timeout(` under `parrot/bots/`~~ — not used today
- ~~`LLMTimeoutError`~~ — use built-in `TimeoutError`
- ~~importing `ModelSwitchMode` into `abstract.py`~~ — use the literal `"fallback"` for `mode` (avoid a bots→mixins import)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_policy.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/bots/test_model_switching_mixin.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._create_llm_client",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.execute_llm_call",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.post_configure",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.cleanup",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface.tool_clients",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface.configure_llm",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/model_switching.py#ModelSwitchingMixin"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the class attributes after `durable_floor_timeout_s` — *why*: G1, declaration point.
2. Parse the `resilience` kwarg in `__init__` next to `:704` — *why*: AC2, kwarg wins over class attr.
3. Forward `retry_policy` / `fallback_model` in `_create_llm_client` — *why*: G3; with no policy nothing is passed (AC1).
4. Relocate secondary lifecycle (`post_configure`, `tool_clients`, `cleanup`) and helpers — *why*: G4.
   **Key every bot-level secondary piece off `self.resilience.secondary_llm`, not off `self._secondary_client`** —
   *because* until TASK-6080 lands, mixin users still build `_secondary_client` themselves and the mixin still
   appends it in its own `tool_clients`; keying off the policy prevents a duplicate entry and a double build.
5. Wrap `execute_llm_call` — *why*: G2, AC5, AC8.
6. Write the tests; run them plus the existing mixin tests.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# --- (a) occurrences: 1 (verified: grep -c '    durable_floor_timeout_s: float = 5.0' abstract.py → :363)
# AFTER — insert below the docstring line that follows it (:364)
    resilience: Optional["ResiliencePolicy"] = None
    """Timeout, retry and fallback of the bot's LLM calls (FEAT-968). None = today's behaviour."""
    EVENT_MODEL_SWITCHED = "model_switched"
    _secondary_client: Optional[AbstractClient] = None

# --- (b) AFTER `self.durable_floor_timeout_s = float(kwargs.get(...))` (verified: abstract.py:704)
        if "resilience" in kwargs:
            from ..clients.models import ResiliencePolicy

            _res = kwargs.get("resilience")
            self.resilience = ResiliencePolicy.model_validate(_res) if isinstance(_res, dict) else _res

# --- (c) occurrences: 1 (verified: grep -c '        client = config.client_class(' → :1230)
# In the client_instance branch (:1219-1225), before `return config.client_instance`:
            self._apply_policy_to_instance(config.client_instance)
# REPLACE `**config.extra,` in the ctor call with `**self._policy_client_kwargs(config),`
# and add these two helpers right after _create_llm_client:
    def _policy_client_kwargs(self, config: LLMConfig) -> Dict[str, Any]:
        """``config.extra`` plus ``retry_policy`` / ``fallback_model`` from the policy; ``extra`` wins."""
        extra = dict(config.extra)
        policy = self.resilience
        if policy is not None:
            if policy.retry is not None:
                extra.setdefault("retry_policy", policy.retry)
            if policy.fallback_model is not None:
                extra.setdefault("fallback_model", policy.fallback_model)
        return extra

    def _apply_policy_to_instance(self, client: AbstractClient) -> None:
        """Assign the policy's client-side parts on an injected instance (bot declaration wins)."""
        # FILL IN: no-op without a policy; otherwise set client.retry_policy / client._fallback_model
        #          for the parts that are set, logging at INFO (self.logger) — bounded by spec §7 "Shared client instance"

# --- (d) occurrences: 1 (verified: grep -c '    async def post_configure(self) -> None:' → :2010)
# REPLACE `return None` at the end of post_configure with:
        policy = self.resilience
        if policy is None or policy.secondary_llm is None or self._secondary_client is not None:
            return None
        try:
            if isinstance(policy.secondary_llm, dict):
                self._secondary_client = self.configure_llm(model_config=policy.secondary_llm)
            else:
                self._secondary_client = self.configure_llm(llm=policy.secondary_llm)
        except Exception as exc:
            raise ConfigError(f"resilience: cannot resolve secondary_llm {policy.secondary_llm!r}: {exc}") from exc
        # FILL IN: self.logger.info with primary/secondary labels (copy model_switching.py:143-148 wording)
        return None
```
**Why (d)**: mirrors `model_switching.py:115-148`. NOTE — spec says the secondary gets "the same retry/fallback_model".
`configure_llm` routes through `_create_llm_client`, so it WILL receive `fallback_model` — a same-provider model name
handed to a different provider. **ESCALATE in the Completion Note** if that breaks a test; the conservative fix is to
pass only `retry_policy` to the secondary (e.g. a `for_secondary` flag on `_policy_client_kwargs`). Do not silently pick.

```python
# --- (e) new methods — place them right after execute_llm_call
    def tool_clients(self) -> List[AbstractClient]:
        """``super().tool_clients()`` plus the bot-level secondary client once configured."""
        clients = list(super().tool_clients())
        if self._secondary_client is not None and self.resilience is not None and self.resilience.secondary_llm is not None:
            clients.append(self._secondary_client)
        return clients

    def should_switch_on(self, error: Exception) -> bool:
        """True for any exception except ``asyncio.CancelledError`` and ``BudgetError``; ``TimeoutError`` switches."""
        from ..core.exceptions import BudgetError

        return not isinstance(error, (asyncio.CancelledError, BudgetError))

    def _fallback_client(self) -> Optional[AbstractClient]:
        """The client used for cross-provider fallback; default ``self._secondary_client``."""
        return self._secondary_client

    # FILL IN: copy _client_info, _response_info, _client_label, _annotate (staticmethods) and
    #          _emit_switch_event verbatim from model_switching.py:431-481 — bounded by AC6 (same payload/event)

# --- (f) occurrences: 1 (verified: grep -c '    async def execute_llm_call(' → :1422)
# RENAME the current body into `async def _execute_llm_call_once(self, client, method, **llm_kwargs)` (unchanged,
# including the current_budget_scope() block) and make execute_llm_call:
    async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:
        """<spec §3 M7 docstring>"""
        policy = self.resilience
        if policy is None:
            return await self._execute_llm_call_once(client, method, **llm_kwargs)
        secondary = self._fallback_client() if method == "ask" else None
        try:
            response = await self._with_deadline(self._execute_llm_call_once(client, method, **llm_kwargs))
        except (asyncio.CancelledError, BudgetError):
            raise
        except Exception as primary_err:  # noqa: BLE001
            if secondary is None or not self.should_switch_on(primary_err):
                raise
            return await self._switch_to_secondary(secondary, client, method, primary_err, **llm_kwargs)
        # FILL IN: when secondary is not None, _annotate(response, {"mode": "fallback", "switched": False,
        #          "served_by": self._response_info(response)}) — same as model_switching.py:268-275
        return response

    async def _with_deadline(self, coro: Any) -> Any:
        """Await ``coro`` under ``asyncio.timeout(self.resilience.timeout)`` when a timeout is set."""
        # FILL IN: if timeout None → await coro; else `async with asyncio.timeout(t): return await coro`

    async def _switch_to_secondary(self, secondary, client, method, primary_err, **llm_kwargs) -> Any:
        """Run the call once on the secondary under a fresh deadline; raise the PRIMARY error ``from`` the secondary one."""
        # FILL IN: port model_switching.py:233-266 — warning log, `async with secondary as s:` call
        #          `getattr(s, method)(**llm_kwargs)` under _with_deadline, annotate switched=True with primary info,
        #          _emit_switch_event, return. Do NOT re-run the budget-owner designation (spec §7 "Budget scope").
```
**Why (f)**: keeping the old body intact as `_execute_llm_call_once` guarantees AC1 (same calls, same order) and keeps the
budget-scope block inside the guarded body. Import `BudgetError` at module top next to `BudgetExhausted` (`:28`) —
`from ..core.exceptions import BudgetError, BudgetExhausted` — and use it in (e) too instead of the local import.

```python
# --- (g) occurrences: 1 (verified: grep -c '    async def cleanup(self) -> None:' → :6246)
# AFTER the `_llm` close block (before "# Close vector store if exists."):
        if self._secondary_client is not None and self.resilience is not None and self.resilience.secondary_llm is not None:
            # FILL IN: close like model_switching.py:485-494 (close(), await if coroutine, log errors), then set None
            pass
```

### `packages/ai-parrot/tests/bots/test_resilience_policy.py` (CREATE)
```python
"""FEAT-968 M7: AbstractBot resilience policy (deadline, client hand-down, cross-provider fallback)."""
import asyncio

import pytest

from parrot.clients.models import LLMRetryPolicy, ResiliencePolicy
from parrot.core.exceptions import BudgetExhausted


class FakeClient:
    """Async-context client double: scripted results/exceptions/delays per call, records calls; ask/ask_stream only."""
    # FILL IN: per spec §4 Test Data — no network, no SDK


async def test_no_policy_is_passthrough(): ...                 # FILL IN (AC1)
def test_resilience_kwarg_overrides_class_attr(): ...          # FILL IN (AC2, model and dict, invalid dict raises)
def test_policy_forwarded_to_client(): ...                     # FILL IN (ctor kwargs; config.extra wins; injected instance)
async def test_timeout_raises_timeout_error(): ...             # FILL IN (AC5)
async def test_timeout_switches_to_secondary(): ...            # FILL IN (switched True, event emitted)
async def test_budget_error_never_switches(): ...              # FILL IN (AC8)
async def test_secondary_failure_raises_primary_error(): ...   # FILL IN (__cause__ is the secondary error)
async def test_secondary_in_tool_clients_and_cleanup(): ...    # FILL IN
async def test_agent_ask_with_full_policy(): ...               # FILL IN: BasicBot, fake primary/secondary; one save_conversation_turn
```

### `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^class FakeBase:' test_model_switching_mixin.py → :72)
# FakeBase borrows the REAL unbound hooks: `_execute_llm_call = _RealAbstractBot.execute_llm_call` (:21).
# After (f) that hook reads `self.resilience` and calls `self._execute_llm_call_once`, which FakeBase lacks.
# ADD next to :21:
_execute_llm_call_once = _RealAbstractBot._execute_llm_call_once
# ADD to the FakeBase class body:
    resilience = None
    _execute_llm_call_once = _execute_llm_call_once
```
**Why**: spec §4 allows edits to this file only for symbols that moved to `AbstractBot`; this is exactly that. No assertion changes.

### FILL IN checklist
- [ ] `_apply_policy_to_instance` — INFO log; bounded by spec §7
- [ ] secondary log line in `post_configure`
- [ ] moved helpers verbatim (AC6)
- [ ] `switched: False` annotation; `_with_deadline`; `_switch_to_secondary` (AC5, AC8, primary-error chaining)
- [ ] cleanup close block
- [ ] all test bodies; use a real `BasicBot` (`parrot/bots/basic.py:3`) with injected FakeClient instances — NOT the fake base class `test_model_switching_mixin.py` uses (that file mixes the mixin into a stub, never into `AbstractBot`)
- [ ] Completion Note: CONFIRM/ESCALATE the secondary `fallback_model` question in (d)

---

## Acceptance Criteria

- [ ] AC1: `resilience=None` → identical calls/order/kwargs; no timeout, no secondary, no `retry_policy` passed
- [ ] AC2: class attr and ctor kwarg (model or dict); invalid dict raises at construction
- [ ] AC5: deadline → `TimeoutError`, or secondary answers when configured
- [ ] AC8: `BudgetError` / `CancelledError` never switch
- [ ] `post_configure` idempotent (second run builds nothing)
- [ ] `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` still passes unchanged
- [ ] `ruff check` clean on touched files; new functions ≤ 60 lines

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_resilience_policy.py -q`
- `pytest packages/ai-parrot/tests/bots/test_model_switching_mixin.py -q`

---

## Test Specification

Spec §4 M7 rows + integration row `test_agent_ask_with_full_policy` (see CREATE block).

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6074 must be `done`. Before starting, check for an open branch touching `bots/abstract.py::execute_llm_call` (spec Worktree Strategy).
3. Verify the contract, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6079 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint; mixin untouched. Tests: bots/test_resilience_policy.py 9 passed; bots/test_model_switching_mixin.py 21 passed (only FakeBase/_execute_llm_call_once wiring edited); unit/bots/test_turn_publish_after_save.py passed; ruff clean. ESCALATE (as the task requested, not silently chosen): configure_llm routes the secondary through _create_llm_client, so the secondary client ALSO receives resilience.fallback_model (a model name that belongs to the primary provider) and retry_policy. No test broke, so the blueprint behaviour was kept; the conservative alternative is a for_secondary flag on _policy_client_kwargs passing only retry_policy. Owner should decide. Also: BudgetError/ResiliencePolicy imported at module top of abstract.py (clients.models was already imported there).
