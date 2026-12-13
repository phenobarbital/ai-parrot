# TASK-6362: Wire the tool-loop guard into AbstractClient

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6361
**Assigned-to**: unassigned

---

## Context

Spec §1 Goals G2 / G6, §2 "Per-request binding (core)" and "Gate (core)", §3 Module 2. `AbstractClient` owns the
guard for every provider:

- the config is a constructor keyword (`tool_loop_guard`), reaching every provider through `**kwargs`;
- `__init_subclass__` wraps concrete `ask` / `ask_stream` with `tool_loop_guard_entry` *inside* `budget_entry`;
- `_execute_tool()` refuses blocked calls without dispatch and records every outcome.

A refusal returned by `_execute_tool()` is an ordinary tool result, so OpenAI, Anthropic, Bedrock and Google loops
forward it to the model with no change of their own — that is what makes G2 provider-independent.

> `.agent/CONTEXT.md`: "Never modify `parrot/clients/base.py` without discussing first". The spec is that discussion
> (§7): this is the ONLY FEAT-1013 task allowed to edit `base.py`, and only at the anchors below.

---

## Scope

**Ladder**: R6 · reuses `AbstractClient.__init_subclass__` + `budget_entry` (`base.py:391-398`), `AbstractClient._execute_tool` (`base.py:1834`), the per-client ContextVar pattern `_request_tools_contextvar` (`base.py:1897`) · est. ~70 LOC

- Add `tool_loop_guard: Optional[ToolLoopGuardConfig] = None` to `AbstractClient.__init__` and store
  `self._tool_loop_guard_config`; raise `TypeError` for any other type.
- Add `_GUARDED_METHODS = ("ask", "ask_stream")` and wrap those with `tool_loop_guard_entry` before `budget_entry`.
- Add `bind_tool_loop_guard`, `reset_tool_loop_guard`, `_current_tool_loop_guard` (+ a private ContextVar accessor).
- Gate `_execute_tool()`: pre-dispatch `check_blocked`, post-dispatch `record_outcome`, exceptions recorded and
  re-raised unchanged, `HumanInteractionInterrupt` / `HitlAuditUnavailable` re-raised without being recorded.
- Re-export `ToolLoopGuard` and `ToolLoopGuardConfig` from `parrot.clients`.
- Create `test_tool_loop_guard_wiring.py` with the 8 Module-2 tests of spec §4 plus a constructor type test.

**NOT in scope**:
- Guarding `resume` / `invoke` (spec §7 Known Shortcuts: only `ask` and `ask_stream`).
- Any provider package (Google → TASK-6363 / TASK-6364). No round limit or forced final turn for OpenAI /
  Anthropic / Bedrock (spec Non-Goals).
- Changing `budget_entry` or `request_scoped_tools`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | Constructor keyword, wrapping, binding methods, `_execute_tool` gate |
| `packages/ai-parrot/src/parrot/clients/__init__.py` | MODIFY | Re-export `ToolLoopGuard`, `ToolLoopGuardConfig` |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` | CREATE | Wiring tests through a fake `AbstractClient` subclass |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# in base.py (relative imports, like its neighbours)
from ..core.exceptions import BudgetUnsupported  # verified: base.py:68 — extend to also import HumanInteractionInterrupt
from ..core.exceptions import HumanInteractionInterrupt  # verified: packages/ai-parrot/src/parrot/core/exceptions.py:12
from .budget_scope import BudgetDefaults, BudgetRequest, budget_entry  # verified: base.py:69
from .tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, tool_loop_guard_entry  # created by TASK-6360/6361
from ..human.journal import HitlAuditUnavailable  # verified: packages/ai-parrot/src/parrot/human/journal.py:18 — import LOCALLY inside the except block, as base.py:2009 does
from contextvars import ContextVar, Token  # verified: base.py:3 (already imported)

# in tests
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/__init__.py:14
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig  # TASK-6360
from parrot.core.exceptions import HumanInteractionInterrupt  # verified: core/exceptions.py:12
from parrot.tools.manager import ToolDefinition, ToolManager  # verified: packages/ai-parrot/tests/clients/test_request_scoped_tools.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/base.py (dev @ 597d2ca771)
_BUDGETED_METHODS: tuple[str, ...] = ("ask", "ask_stream", "resume", "invoke")  # line 101
class AbstractClient(EventEmitterMixin, ABC):  # line 352
    def __init_subclass__(cls, **kwargs: Any) -> None:  # line 391
        super().__init_subclass__(**kwargs)
        for _name in _BUDGETED_METHODS:
            _fn = cls.__dict__.get(_name)
            if _fn is None or getattr(_fn, "__isabstractmethod__", False):
                continue
            setattr(cls, _name, budget_entry(_fn, method_name=_name))  # line 398
    def __init__(self, preset=None, tools=None, use_tools=False, debug=True,
                 tool_manager: Optional[ToolManager] = None,  # line 529
                 **kwargs): ...  # body starts `self.__name__ = self.__class__.__name__` at line 532
    tool_manager = ContextBoundAttribute("_tool_manager")  # line 1079 — tests may assign client.tool_manager = manager
    async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any],
                            tool_context: Optional[Dict[str, Any]] = None) -> Any:  # line 1834
        # docstring ends at line 1855 "Telegram/Teams/etc. user who triggered the conversation." then `"""`, then `try:`
        # line 1881: result = await self.tool_manager.execute_tool(tool_name, merged, permission_context=perm_ctx)
        # line 1882: if isinstance(result, ToolResult):  -> status "error" RAISES ValueError (line 1887) inside the try
        # line 1893-1895: except Exception as e: self.logger.error(f"Error executing tool {tool_name}: {e}"); raise
    def _request_tools_contextvar(self) -> "ContextVar[Optional[Dict[str, Any]]]":  # line 1897 — pattern to copy
    def reset_request_tools(self, token: "Token") -> None:  # line 1910 — cross-context reset pattern to copy
    # abstract methods a concrete test subclass must define: get_client (1366), ask (2140), ask_stream (2181),
    # resume (2209), invoke (2227)

# packages/ai-parrot/src/parrot/clients/budget_scope.py
def budget_entry(fn: Callable, *, method_name: str) -> Callable:  # line 474 — returns fn unchanged if it carries
    ...                                                               # __parrot_budget_wrapped__; uses functools.wraps,
                                                                      # so the outer wrapper COPIES inner __dict__ markers

# packages/ai-parrot/src/parrot/clients/__init__.py
from .base import LLM_PRESETS, AbstractClient, StreamingRetryConfig  # noqa: E402   # line 14
__all__ = ("LLM_PRESETS", "AbstractClient", "OpenAIBaseClient", "StreamingRetryConfig",)  # lines 17-22

# packages/ai-parrot/src/parrot/core/exceptions.py:20
class HumanInteractionInterrupt(ParrotError):
    def __init__(self, prompt: str, interaction_id: Optional[str] = None, policy_id: Optional[str] = None, *args, **kwargs)
```

### Does NOT Exist
- ~~`AbstractClient.tool_loop_guard_scope()`~~ — no context-manager form (spec §6).
- ~~`self._tool_loop_guard` / storing the guard on `self`~~ — forbidden: concurrent requests share the client (spec §2). Only the *config* lives on `self`.
- ~~`max_iterations` on `OpenAIBaseClient.ask()` / `AnthropicClient.ask()` / `BedrockConverseBase.ask()`~~ — this spec adds none.
- ~~`AbstractClient.tool_loop_guard` attribute~~ — the stored attribute is `_tool_loop_guard_config`.
- ~~A module-level `from ..human.journal import HitlAuditUnavailable` in base.py~~ — keep it local (base.py:2009 does).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/clients/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/clients/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.__init_subclass__",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.__init__",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._request_tools_contextvar",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.reset_request_tools",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#budget_entry",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#HumanInteractionInterrupt",
    "sym:packages/ai-parrot/src/parrot/human/journal.py#HitlAuditUnavailable",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolDefinition",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager"
  ]
}
```

---

## Implementation Notes

### Decided behaviour (do not renegotiate)
- **Wrapping order**: `budget_entry(tool_loop_guard_entry(fn))` — the budget adapter may refuse a call before the
  implementation runs, and the guard must not exist for a call that never starts (spec §7).
- **Skip names whose function already carries `__parrot_budget_wrapped__`** before applying the guard adapter —
  because `functools.wraps` would copy that marker onto the guard wrapper and `budget_entry` would then leave the
  budget layer *inside* the guard. Today `budget_entry` returns such a function unchanged, so skipping it keeps
  the current behaviour.
- **The guard keys on `parameters`** (the LLM-provided arguments), never on `merged` — context keys such as
  `user_id` / `session_id` must not make identical model calls look different.
- **Record the raw result once.** `record_outcome` runs on the raw `tool_manager.execute_tool(...)` return value
  (possibly a `ToolResult`) BEFORE the existing `ToolResult` conversion — because `status == "error"` is turned into
  a raised `ValueError` inside the same `try` (base.py:1887). A `recorded` flag stops the `except` block from
  counting that `ValueError` a second time.
- **Interrupts are not failures.** `HumanInteractionInterrupt` and `HitlAuditUnavailable` are re-raised without
  being recorded (spec §2 Gate point 3). `asyncio.CancelledError` is a `BaseException` and never reaches the
  `except Exception` block.
- **No guard / disabled guard → today's behaviour exactly** (G6, AC 8): when `_current_tool_loop_guard()` is `None`
  or `not guard.enabled`, `_execute_tool` must execute the existing body unchanged.
- **Per-instance ContextVar** (`parrot_tool_loop_guard_{id(self)}`), like `_request_tools_contextvar` — so a tool
  that calls *another* client's `ask()` gets that client's own fresh guard instead of reusing the outer one.

### Key Constraints
- Keep every change at the anchors below; no other edit to `base.py`.
- `self.logger` only; Google-style docstrings; `black` 120 columns.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports of `base.py` — *why*: the gate needs `HumanInteractionInterrupt`, the wiring needs the three guard symbols.
2. Add `_GUARDED_METHODS` and change `__init_subclass__` — *why*: one guard per `ask` / `ask_stream` call, budget outermost.
3. Add the constructor keyword and store the config — *why*: every provider forwards `**kwargs` to `AbstractClient.__init__` (openai_base.py:144, anthropic/client.py:264, google/client.py:226, amazon/bedrock.py:370).
4. Add the binding methods above `_request_tools_contextvar` — *why*: the adapter (TASK-6361) calls them through `self`.
5. Gate `_execute_tool` — *why*: the single tool-dispatch point every provider uses (G2).
6. Export from `parrot.clients`, write the wiring tests, run the regression tests — *why*: `base.py` is the foundation.

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from ..core.exceptions import BudgetUnsupported' base.py) — line 68
# REPLACE with:
from ..core.exceptions import BudgetUnsupported, HumanInteractionInterrupt
# occurrences: 1 (verified: grep -c 'from .budget_scope import BudgetDefaults, BudgetRequest, budget_entry' base.py) — line 69
# AFTER — insert below it:
from .tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, tool_loop_guard_entry

# occurrences: 1 (verified: grep -c '_BUDGETED_METHODS: tuple\[str, ...\] = ("ask", "ask_stream", "resume", "invoke")' base.py) — line 101
# AFTER — insert below it:
# FEAT-1013: public text methods that get one ToolLoopGuard per call (inside the budget scope).
_GUARDED_METHODS: tuple[str, ...] = ("ask", "ask_stream")

# occurrences: 1 (verified: grep -c 'setattr(cls, _name, budget_entry(_fn, method_name=_name))' base.py) — line 398
# REPLACE that line with (same indentation, inside the for loop):
            if _name in _GUARDED_METHODS and not getattr(_fn, "__parrot_budget_wrapped__", False):
                _fn = tool_loop_guard_entry(_fn)  # FEAT-1013: per-call ToolLoopGuard, budget_entry stays outermost
            setattr(cls, _name, budget_entry(_fn, method_name=_name))
# and extend the __init_subclass__ docstring (line 392) to say it also installs tool_loop_guard_entry on ask/ask_stream.

# occurrences: 1 (verified: grep -c 'tool_manager: Optional\[ToolManager\] = None,' base.py) — line 529
# AFTER — insert below it:
        tool_loop_guard: Optional[ToolLoopGuardConfig] = None,
# occurrences: 1 (verified: grep -c 'self.__name__ = self.__class__.__name__' base.py) — line 532
# AFTER — insert below it:
        if tool_loop_guard is not None and not isinstance(tool_loop_guard, ToolLoopGuardConfig):
            raise TypeError(f"tool_loop_guard must be a ToolLoopGuardConfig, got {type(tool_loop_guard).__name__}")
        # FEAT-1013: settings for the ToolLoopGuard bound per ask()/ask_stream() call; the guard is never stored here.
        self._tool_loop_guard_config: ToolLoopGuardConfig = tool_loop_guard or ToolLoopGuardConfig()

# occurrences: 1 (verified: grep -c 'def _request_tools_contextvar(self) -> "ContextVar\[Optional\[Dict\[str, Any\]\]\]":' base.py) — line 1897
# BEFORE — insert above it (class-level indentation):
    def _tool_loop_guard_contextvar(self) -> "ContextVar[Optional[ToolLoopGuard]]":
        """Return this instance's tool-loop-guard ContextVar, creating it on first use."""
        var = self.__dict__.get("_tool_loop_guard_var")
        if var is None:
            var = ContextVar(f"parrot_tool_loop_guard_{id(self)}", default=None)
            self.__dict__["_tool_loop_guard_var"] = var
        return var

    def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> "Token":
        """Bind ``guard`` for the current context and return the token that restores the previous one."""
        return self._tool_loop_guard_contextvar().set(guard)

    def reset_tool_loop_guard(self, token: "Token") -> None:
        """Restore the guard that was bound before ``bind_tool_loop_guard``."""
        # FILL IN: copy reset_request_tools (base.py:1910-1921): var.reset(token); on ValueError restore
        #   token.old_value (Token.MISSING -> None) and log at debug — bounded by spec §7 "Per-request isolation"

    def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]:
        """Return the guard bound for the current call, or ``None`` outside a guarded call."""
        return self._tool_loop_guard_contextvar().get()
```
**Why**: every anchor is a §6 Edit Sites row, re-verified at `597d2ca771` with count 1. The private accessor is not
a public symbol (AC 11 counts public ones); it mirrors `_request_tools_contextvar` byte for byte.

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY — `_execute_tool` body)
```python
# occurrences: 1 (verified: grep -c 'Telegram/Teams/etc. user who triggered the conversation.' base.py) — line 1855
# AFTER the docstring's closing `"""` (line 1856) and BEFORE the `try:` (line 1857) — insert:
        guard = self._current_tool_loop_guard()
        if guard is not None and not guard.enabled:
            guard = None
        if guard is not None:
            refusal = guard.check_blocked(tool_name, parameters)
            if refusal is not None:
                self.logger.info("Tool-loop guard refused %s (%s) without dispatch", tool_name, refusal.get("status"))
                return refusal
        recorded = False

# occurrences: 1 (verified: grep -c 'if isinstance(result, ToolResult):' base.py) — line 1882
# BEFORE — insert above it (12-space indentation, after the request-tools if/else that assigns `result`):
            if guard is not None:
                guard.record_outcome(tool_name, parameters, result)
                recorded = True

# occurrences: 1 (verified: grep -c 'self.logger.error(f"Error executing tool {tool_name}: {e}")' base.py) — line 1894
# REPLACE the 3-line `except Exception as e:` block (lines 1893-1895) with:
        except Exception as e:
            from ..human.journal import HitlAuditUnavailable

            if guard is not None and not recorded and not isinstance(e, (HumanInteractionInterrupt, HitlAuditUnavailable)):
                guard.record_outcome(tool_name, parameters, e)
            self.logger.error(f"Error executing tool {tool_name}: {e}")
            raise
```
**Why**: spec §2 Gate. The refusal returns before the `try`, so it is never logged as a tool error. The
`recorded` flag is the fix for the `ToolResult(status="error")` → `ValueError` conversion at line 1887, which would
otherwise count one failure twice. The exception is re-raised unchanged (AC: `test_execute_tool_reraises_and_records_errors`).

### `packages/ai-parrot/src/parrot/clients/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .base import LLM_PRESETS, AbstractClient, StreamingRetryConfig  # noqa: E402' __init__.py) — line 14
# AFTER — insert below it:
from .tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig  # noqa: E402
# occurrences: 1 (verified: grep -c '    "StreamingRetryConfig",' __init__.py) — line 21
# AFTER — insert below it, inside the __all__ tuple:
    "ToolLoopGuard",
    "ToolLoopGuardConfig",
```

### `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` (CREATE)
```python
"""FEAT-1013: AbstractClient binds one ToolLoopGuard per call and gates _execute_tool with it."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

import pytest

from parrot.clients.base import AbstractClient
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.tools.manager import ToolDefinition, ToolManager


class _FakeClient(AbstractClient):
    """Concrete client whose ask() runs a scripted list of tool calls through _execute_tool."""

    client_type = "fake"
    client_name = "fake"

    async def get_client(self) -> Any:
        return None

    async def ask(self, prompt: str = "", calls: Optional[List[tuple]] = None, **kwargs: Any) -> Dict[str, Any]:
        guard = self._current_tool_loop_guard()
        results: List[Any] = []
        for name, params in calls or []:
            try:
                results.append(await self._execute_tool(name, params))
            except Exception as exc:  # noqa: BLE001 — the tests inspect it
                results.append(exc)
        return {"guard": guard, "results": results}

    async def ask_stream(self, prompt: str = "", **kwargs: Any):
        for _ in range(3):
            yield self._current_tool_loop_guard()

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> Any:
        return None

    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        return None


def _client(config: Optional[ToolLoopGuardConfig] = None) -> _FakeClient:
    """Fake client with `search_docs` (always empty), `ok_tool` (always a payload) and `boom` (raises)."""
    # FILL IN: ToolManager + register_tool(ToolDefinition(name=..., description=..., input_schema=..., function=...))
    #   for the three tools, counting dispatches in a dict the tests can read; assign client.tool_manager = manager
    raise NotImplementedError


# FILL IN: the 9 tests below (names fixed by spec §4 Module-2 rows + the constructor check)
# test_entry_binds_fresh_guard_per_call
# test_entry_stream_binds_per_step
# test_execute_tool_refuses_duplicate_failure_without_dispatch
# test_execute_tool_exhausts_tool
# test_execute_tool_reraises_and_records_errors      — compare type/message with a kill-switch client's exception
# test_kill_switch_restores_legacy_behaviour
# test_concurrent_calls_do_not_share_guard           — asyncio.gather two ask() calls on ONE client
# test_subclass_methods_wrapped_once_budget_outermost — cls.ask.__parrot_budget_wrapped__ is True;
#                                                       cls.ask.__wrapped__.__tool_loop_guarded__ is True and has no
#                                                       __parrot_budget_wrapped__; a subclass that does not redefine
#                                                       ask is not re-wrapped
# test_constructor_rejects_non_config_guard          — _FakeClient(tool_loop_guard={"enabled": False}) -> TypeError
```
**Why**: the fake subclass exercises the real `__init_subclass__` wrapping and the real `_execute_tool`; check how
`ToolManager.execute_tool` surfaces a raising tool function (manager.py:1973-2043 / `_execute_tool_impl` 2045) and
assert against that, not against a guess — `test_execute_tool_reraises_and_records_errors` compares the
guarded exception with the kill-switch one so it holds either way.

### FILL IN checklist
- [ ] `base.py::AbstractClient.reset_tool_loop_guard` — copy of `reset_request_tools`; bounded by spec §7 Per-request isolation
- [ ] `test_tool_loop_guard_wiring.py::_client` — the three registered tools and a dispatch counter
- [ ] `test_tool_loop_guard_wiring.py` — the 9 test bodies

---

## Acceptance Criteria

- [ ] An exact duplicate of a failed or empty call is refused inside `AbstractClient._execute_tool()` without dispatch; a repeated successful call executes (spec AC 3).
- [ ] After `max_consecutive_tool_failures` consecutive failures the tool returns `tool_exhausted` without dispatch (spec AC 4).
- [ ] `ToolLoopGuardConfig(enabled=False)` dispatches every call as today; concurrent calls on one client never share a guard (spec AC 8).
- [ ] `HumanInteractionInterrupt` is re-raised and not counted; other exceptions are re-raised unchanged and counted.
- [ ] `from parrot.clients import ToolLoopGuard, ToolLoopGuardConfig` works.
- [ ] All Validation Commands pass.
- [ ] Regression (outside the spec's Validation Contract, so not run by the merge gate — run them by hand because
      this task edits `base.py`): `pytest packages/ai-parrot/tests/clients/test_request_scoped_tools.py -q`,
      `pytest packages/ai-parrot/tests/clients/test_budget_entry_stream_close.py -q` and
      `pytest packages/ai-parrot/tests/clients/test_import_hygiene.py -q` still pass.
- [ ] `ruff check` exits 0 on the three files of this task.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py -q`
- `pytest packages/ai-parrot/tests/clients/test_tool_loop_capability.py -q`

---

## Test Specification

See the test-file block in the Implementation Blueprint (9 tests; 8 named by spec §4 Module 2).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/google-tool-loop-guards.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/google-tool-loop-guards.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6362 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6362
- Feature: google-tool-loop-guards
- Implementation SHA: 95ff5b58a350d014b432a4b2fc839c37e29973df
- Closed at (UTC): 2026-12-11T19:56:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 323.2s · Tokens: 1983879/9857 |
