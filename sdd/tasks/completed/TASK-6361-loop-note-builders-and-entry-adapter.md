# TASK-6361: Loop-note / forced-synthesis builders and the per-call entry adapter

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6360
**Assigned-to**: unassigned

---

## Context

Spec §1 Goals G1 / G5, §2 "Per-request binding (core)", §3 Module 1. Second half of Module 1, in the file
TASK-6360 created:

- `ToolLoopGuard.build_loop_note()` — a domain-neutral, budget-aware in-band note. Today `GoogleGenAIClient`
  hardcodes a pandas `data_variable` note for every agent (spec §1 defect 5).
- `ToolLoopGuard.build_forced_synthesis_prompt()` — one tool-free final prompt shared by `ask()` and `ask_stream()`.
- `tool_loop_guard_entry()` — the adapter `AbstractClient.__init_subclass__` installs on `ask` / `ask_stream`
  (TASK-6362) so each call gets its own `ToolLoopGuard`, bound in a client-owned `ContextVar` exactly the way
  `request_scoped_tools` binds the request-tools overlay.

---

## Scope

**Ladder**: R7 · reuses the adapter shape of `request_scoped_tools` (`packages/ai-parrot/src/parrot/clients/base.py:306-349`), stdlib `functools` / `inspect` · est. ~80 of Module 1's ~210 LOC

- Add `ToolLoopGuard.build_loop_note()` and `ToolLoopGuard.build_forced_synthesis_prompt()`.
- Add the module function `tool_loop_guard_entry(method)`.
- Append tests to `test_tool_loop_guard.py`: the spec's `test_build_loop_note_escalation_and_pandas_hint_gating`,
  plus `test_build_forced_synthesis_prompt_reason_and_hints` and three adapter tests against a fake owner object.

**NOT in scope**:
- `AbstractClient.bind_tool_loop_guard` / `reset_tool_loop_guard` / `_current_tool_loop_guard` and the
  `__init_subclass__` wiring → TASK-6362. The adapter only calls these through `self`; it never imports
  `AbstractClient`.
- Using the builders inside `GoogleGenAIClient` → TASK-6363 / TASK-6364.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY | Add the two builders and `tool_loop_guard_entry` |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | Append builder and adapter tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# All already in tool_loop_guard.py after TASK-6360, plus stdlib:
import functools  # stdlib
import inspect  # stdlib
from typing import Callable, Literal  # stdlib — add to the existing typing import line
from parrot.clients.tool_loop_guard import ToolGuardDecision, ToolLoopGuard, ToolLoopGuardConfig  # created by TASK-6360
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/tool_loop_guard.py (TASK-6360)
class ToolLoopGuard:
    _config: ToolLoopGuardConfig            # nudge_from_iteration, extra_loop_hint read by the builders
    @property
    def enabled(self) -> bool: ...
class ToolGuardDecision:                    # frozen dataclass
    tool_name: str; is_error: bool; is_empty: bool; duplicate_blocked: bool
    consecutive_failures: int; exhausted: bool; reason: str

# packages/ai-parrot/src/parrot/clients/base.py:306 — the pattern to copy (stream branch lines 320-341)
def request_scoped_tools(method: Callable) -> Callable:
    if inspect.isasyncgenfunction(method):
        @functools.wraps(method)
        async def stream_wrapper(self, *args, **kwargs):
            stream = method(self, *args, **kwargs)
            try:
                while True:
                    # Bound around each step, not across the yield ...
                    with self.request_tools_scope(tools):
                        try:
                            item = await stream.__anext__()
                        except StopAsyncIteration:
                            return
                    yield item
            finally:
                with self.request_tools_scope(tools):
                    await stream.aclose()
        stream_wrapper.__request_scoped_tools__ = True
        return stream_wrapper
    ...

# packages/ai-parrot/src/parrot/clients/budget_scope.py:474 — applied AFTER this adapter by TASK-6362
def budget_entry(fn: Callable, *, method_name: str) -> Callable:
    # dispatches on inspect.isasyncgenfunction(fn): the stream wrapper below MUST itself be an async generator
```

The adapter calls these owner methods, which TASK-6362 adds to `AbstractClient` (spec §2 New Public Interfaces):
```python
def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> Token: ...
def reset_tool_loop_guard(self, token: Token) -> None: ...
def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]: ...
# and reads the attribute self._tool_loop_guard_config (may be missing: use getattr(..., None))
```

### Does NOT Exist
- ~~`AbstractClient.tool_loop_guard_scope()`~~ — no context-manager form (spec §6); bind/reset through the two methods.
- ~~`budget_entry` call inside `tool_loop_guard_entry`~~ — wrapping order is TASK-6362's job.
- ~~`ToolLoopGuard.loop_note`~~ attribute — notes are built on demand.
- ~~`from parrot.clients.base import AbstractClient`~~ in this module — forbidden (import cycle).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/clients/tool_loop_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_tool_loop_guard.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/base.py#request_scoped_tools",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#budget_entry"
  ]
}
```

---

## Implementation Notes

### Decided behaviour (do not renegotiate)
- **The builders do not check `enabled`.** The budget nudge and the forced-synthesis prompt exist today without any
  guard; the kill switch (G6) turns off blocking and halting, not the wording fixes (G5). Clients call the builders
  even when the guard is disabled or absent.
- **`build_loop_note` returns `None`** only when `iteration < nudge_from_iteration` and `decision` is `None` or
  carries no failure (`is_error`, `is_empty`, `duplicate_blocked`, `exhausted` all false) — spec §3 docstring.
- **Escalation** (the urgent sentence) applies when `max_iterations - iteration <= 1`, or `decision.exhausted`, or
  `decision.duplicate_blocked`.
- **The `data_variable` sentence** is appended only when `include_data_variable_hint=True`; `extra_loop_hint` is
  appended whenever it is set (G5, AC 7).
- **Adapter, nested call**: when `self._current_tool_loop_guard()` already returns a guard, the adapter runs the
  method without binding or resetting anything (spec §3: "reused and not reset").

### Key Constraints
- The stream wrapper binds around each `__anext__()` and around `aclose()`, never across a `yield` — a ContextVar
  set inside a generator belongs to whichever task pulled the chunk (spec §7 Patterns).
- Mark both wrappers `__tool_loop_guarded__ = True` and return `method` unchanged when it already carries the marker.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports of `tool_loop_guard.py` — *why*: the adapter needs `functools`/`inspect`, the builder signature needs `Literal`, the adapter needs `Callable`.
2. Add the two builder methods at the end of `ToolLoopGuard` — *why*: TASK-6363/6364 call them with these exact signatures.
3. Add `tool_loop_guard_entry` at module end — *why*: TASK-6362 installs it from `AbstractClient.__init_subclass__`.
4. Append the tests and run them — *why*: the adapter is first exercised against a fake owner because `AbstractClient` is wired only in TASK-6362.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY)
```python
# occurrences: 1 (verify: grep -c 'from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple' <file>)
# REPLACE the TASK-6360 import block head with:
import functools
import inspect
import json
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Set, Tuple

# AFTER — append inside class ToolLoopGuard, below `def should_halt_tools(` (occurrences: 1; verify with grep -c)
    def build_loop_note(
        self,
        iteration: int,
        max_iterations: int,
        decision: Optional[ToolGuardDecision] = None,
        *,
        include_data_variable_hint: bool = False,
    ) -> Optional[str]:
        """Build the in-band ``loop_note`` for a dict tool-response payload, or ``None`` when no nudge applies."""
        failing = decision is not None and (
            decision.is_error or decision.is_empty or decision.duplicate_blocked or decision.exhausted
        )
        if iteration < self._config.nudge_from_iteration and not failing:
            return None
        remaining = max(max_iterations - iteration, 0)
        parts: List[str] = [f"[{iteration}/{max_iterations} tool rounds used, {remaining} left]"]
        # FILL IN: append, in this order — the exhausted sentence (decision.exhausted), else the duplicate sentence
        #   (decision.duplicate_blocked), else the "failed or returned nothing: change the arguments or the approach"
        #   sentence (is_error/is_empty); then the urgent "answer now with what you have, say what you could not find"
        #   sentence when remaining <= 1 or exhausted/duplicate_blocked, else "if you already have what the user asked
        #   for, stop calling tools and answer now" — bounded by "Decided behaviour" + G5 (no domain words)
        if include_data_variable_hint:
            parts.append(
                "If your response format includes data_variable, set it to the exact variable name "
                "your executed code assigned the result to."
            )
        if self._config.extra_loop_hint:
            parts.append(self._config.extra_loop_hint)
        return " ".join(parts)

    def build_forced_synthesis_prompt(
        self,
        *,
        reason: Literal["max_iterations", "spiral_guard"] = "max_iterations",
        include_data_variable_hint: bool = False,
    ) -> str:
        """Return the tool-free final synthesis prompt shared by ``ask()`` and ``ask_stream()``."""
        lead = (
            "You have used every tool round allowed for this request."
            if reason == "max_iterations"
            else "Tool calling is now disabled: the last tool calls were refused or kept failing."
        )
        parts: List[str] = [
            lead,
            "Do NOT request any more tools. Using ONLY the information already gathered from the tool outputs "
            "above, write your final answer to the user's original question now. If what you gathered is not "
            "enough to fully answer, say so explicitly and summarize what you did find.",
        ]
        if include_data_variable_hint:
            parts.append(
                "If your Python code already ASSIGNED the result to a variable, set data_variable (or "
                "data_variables) to that exact variable name — the system will attach the full DataFrame for you; "
                "do NOT re-print or inline the table. Only declare variables your executed code actually created."
            )
        if self._config.extra_loop_hint:
            parts.append(self._config.extra_loop_hint)
        return " ".join(parts)
```
**Why**: the forced-synthesis wording is today's `GoogleGenAIClient` prompt (client.py:3086-3098) split into a
neutral core plus the optional pandas sentence (G5); the note keeps today's round counter but drops the
unconditional `data_variable` text. Signatures are spec §3's skeleton — TASK-6363/6364 call them by keyword.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY — module end)
```python
# AFTER — append at end of module (below class ToolLoopGuard)
def tool_loop_guard_entry(method: Callable) -> Callable:
    """Bind one fresh ``ToolLoopGuard`` for the duration of a client ``ask()`` / ``ask_stream()`` call.

    A coroutine is bound for its whole duration; an async generator around each ``__anext__()`` and ``aclose()``,
    never across a ``yield``. A guard already bound in the current context (nested call) is reused, not reset.
    """
    if getattr(method, "__tool_loop_guarded__", False):
        return method

    def _guard_for(client: Any) -> Tuple[ToolLoopGuard, bool]:
        current = client._current_tool_loop_guard()
        if current is not None:
            return current, False
        return ToolLoopGuard(getattr(client, "_tool_loop_guard_config", None)), True

    if inspect.isasyncgenfunction(method):

        @functools.wraps(method)
        async def stream_wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            guard, owns = _guard_for(self)
            stream = method(self, *args, **kwargs)
            try:
                while True:
                    token = self.bind_tool_loop_guard(guard) if owns else None
                    try:
                        try:
                            item = await stream.__anext__()
                        except StopAsyncIteration:
                            return
                    finally:
                        if token is not None:
                            self.reset_tool_loop_guard(token)
                    yield item
            finally:
                token = self.bind_tool_loop_guard(guard) if owns else None
                try:
                    await stream.aclose()
                finally:
                    if token is not None:
                        self.reset_tool_loop_guard(token)

        stream_wrapper.__tool_loop_guarded__ = True  # type: ignore[attr-defined]
        return stream_wrapper

    @functools.wraps(method)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        guard, owns = _guard_for(self)
        if not owns:
            return await method(self, *args, **kwargs)
        token = self.bind_tool_loop_guard(guard)
        try:
            return await method(self, *args, **kwargs)
        finally:
            self.reset_tool_loop_guard(token)

    wrapper.__tool_loop_guarded__ = True  # type: ignore[attr-defined]
    return wrapper
```
**Why**: a mechanical copy of `request_scoped_tools` (base.py:320-349) with a guard object instead of a tools
mapping. The stream wrapper must stay an `async def` containing `yield`, because `budget_entry` (applied outside
it by TASK-6362) picks its generator path with `inspect.isasyncgenfunction`. `_guard_for` runs on the first
`__anext__()`, i.e. in the consumer's context, which is what makes nested reuse work.

### `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` (MODIFY — append)
```python
# AFTER — append at end of file; add `from contextvars import ContextVar, Token` and
#         `from typing import Any, List, Optional` and `tool_loop_guard_entry` to the imports at the top
class _Owner:
    """Minimal stand-in for AbstractClient's three guard methods (wired for real in TASK-6362)."""

    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
        self._tool_loop_guard_config = config
        self._var: ContextVar = ContextVar("tool_loop_guard_test", default=None)

    def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> Token:
        return self._var.set(guard)

    def reset_tool_loop_guard(self, token: Token) -> None:
        self._var.reset(token)

    def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]:
        return self._var.get()


def test_build_loop_note_escalation_and_pandas_hint_gating(strict_guard_config: ToolLoopGuardConfig) -> None:
    """No data_variable by default; included on request; escalates on the last round and on exhaustion."""
    # FILL IN: None at iteration 1 with no decision; "data_variable" absent/present; urgent wording when
    #   iteration == max_iterations - 1 and for an exhausted decision; extra_loop_hint appended


def test_build_forced_synthesis_prompt_reason_and_hints(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Both reasons produce different leads; data_variable only on request; extra_loop_hint appended."""
    # FILL IN


async def test_entry_adapter_coroutine_binds_fresh_guard_and_resets() -> None:
    """Two calls see two different guards; nothing is bound after each call returns."""
    # FILL IN: wrap `async def ask(self): return self._current_tool_loop_guard()` with tool_loop_guard_entry


async def test_entry_adapter_stream_binds_per_step() -> None:
    """Inside each step the guard is bound; between consumer steps the consumer context has none."""
    # FILL IN: async-generator `ask_stream(self)` yielding self._current_tool_loop_guard() three times


async def test_entry_adapter_reuses_bound_guard_and_is_idempotent() -> None:
    """A nested call reuses the outer guard; wrapping an already-wrapped method returns it unchanged."""
    # FILL IN
```
**Why**: the fake owner reproduces only the three methods the adapter calls, so this task tests the adapter in
isolation; `test_tool_loop_guard_wiring.py` (TASK-6362) re-tests it through a real `AbstractClient` subclass.
`asyncio_mode = "auto"` is set in `packages/ai-parrot/pyproject.toml:1130`, so async tests need no marker.

### FILL IN checklist
- [ ] `ToolLoopGuard.build_loop_note` — sentence selection and order; bounded by "Decided behaviour" + G5 / AC 7
- [ ] `test_tool_loop_guard.py` — the 5 new test bodies

---

## Acceptance Criteria

- [ ] `from parrot.clients.tool_loop_guard import tool_loop_guard_entry` works and the module still imports nothing from `parrot.clients.base`.
- [ ] `build_loop_note()` and `build_forced_synthesis_prompt()` omit `data_variable` unless `include_data_variable_hint=True` (spec AC 7).
- [ ] `tool_loop_guard_entry` binds a fresh guard per coroutine call, per step for async generators, reuses a bound guard, and is idempotent.
- [ ] All tests pass: `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`.
- [ ] `ruff check packages/ai-parrot/src/parrot/clients/tool_loop_guard.py packages/ai-parrot/tests/clients/test_tool_loop_guard.py` exits 0.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`

---

## Test Specification

See the test-file block in the Implementation Blueprint (5 new tests appended to TASK-6360's file).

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
9. **Close the task** with `parrot sdd task close TASK-6361 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6361
- Feature: google-tool-loop-guards
- Implementation SHA: a9ee5f3f88516451d4aa01880d53755dccb3c64b
- Closed at (UTC): 2026-12-11T19:46:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 146.5s · Tokens: 779558/7632 |
