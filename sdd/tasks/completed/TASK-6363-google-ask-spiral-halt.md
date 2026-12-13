# TASK-6363: GoogleGenAIClient ask() — spiral halt, neutral loop_note, shared synthesis prompt

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6362
**Assigned-to**: unassigned

---

## Context

Spec §1 Goals G3 / G5, §2 "Spiral halt and streaming parity (`GoogleGenAIClient`)", §3 Module 3. After TASK-6362
every `GoogleGenAIClient.ask()` call already has a `ToolLoopGuard` bound, and `_execute_tool` already refuses blocked
calls (it delegates to `super()._execute_tool`, client.py:2544). This task makes the non-streaming loop
`_handle_multiturn_function_calls()` use that guard:

1. **Spiral halt (G3)**: when every call of a round was refused or exhausted, disable tool calling so the next turn
   is a grounded text answer.
2. **Neutral, budget-aware `loop_note` (G5)**: replace the hardcoded pandas note with `build_loop_note()`.
3. **Shared forced-synthesis prompt (G5)**: replace the hardcoded pandas prompt with `build_forced_synthesis_prompt()`.
4. **Computer use**: suspend the guard — computer-use calls go through `_execute_tool` (client.py:2484) and repeat
   legitimately (screenshots).

It also adds the three helpers TASK-6364 reuses in the streaming loop. The streaming loop itself is TASK-6364.

---

## Scope

**Ladder**: R6 · reuses `GoogleGenAIClient._handle_multiturn_function_calls` (`client.py:2546`), `_computer_use_enabled` (`client.py:510`), `_has_registered_tool` (`client.py:2381`), TASK-6361's builders · est. ~50 of Module 3's ~100 LOC

- Add `_relax_any_tool_mode` (staticmethod), `_disable_tool_calling_on_config` (staticmethod) and
  `_has_pandas_repl_tool` to `GoogleGenAIClient`.
- In `_handle_multiturn_function_calls`: read the bound guard before the loop (suspend it for computer use), drain
  the round's decisions after each tool round, disable tools on a spiral, build the in-band `loop_note` from the
  guard, and use the shared forced-synthesis prompt at `max_iterations`.
- Create `test_google_tool_loop_guard.py` with the `ask()`-path tests.

**NOT in scope**:
- `_ask_stream_with_request_tools` (ANY→AUTO, stream `loop_note`, streamed forced synthesis) → TASK-6364.
- `GoogleGenAIClient.__init__` — not modified (`tool_loop_guard` reaches `AbstractClient.__init__` via `**kwargs`).
- The existing ANY→AUTO block (client.py:2799-2805), the `stop_tools` block and the inline `fcc` disable in the
  forced-synthesis block — leave them as they are.
- `GeminiClient` (v4) — spec Non-Goals. `stop_tools` on `ask_stream()` — deferred (spec Non-Goals).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Three helpers + guard use in `_handle_multiturn_function_calls` |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | CREATE | `ask()`-path guard tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# client.py (package parrot.clients.google — relative imports like line 61)
from ..base import AbstractClient, ToolDefinition, StreamingRetryConfig  # verified: client.py:61
from ..tool_loop_guard import ToolGuardDecision, ToolLoopGuard  # created by TASK-6360/6361 (parrot/clients/tool_loop_guard.py)
from google.genai import types  # verified: client.py uses types.FunctionCallingConfigMode at 2804, 2826, 3083
# Part is already imported in client.py (line 30, from google.genai.types; `Part = None` fallback at line 43)

# tests
from parrot.clients.google import GoogleGenAIClient  # verified: packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py:17
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig  # TASK-6360
from parrot.tools.manager import ToolDefinition  # verified: packages/ai-parrot/tests/clients/test_request_scoped_tools.py:10
from google.genai import types  # verified: client.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py (dev @ 597d2ca771)
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 110
    computer_use: bool = False  # line 508
    def _computer_use_enabled(self, model: str) -> bool: ...  # line 510
    def _build_computer_use_function_response_part(...): ...  # line 2127
    def _process_tool_result_for_api(self, result, tool_name: Optional[str] = None) -> dict: ...  # line 2195
    def _has_registered_tool(self, tool_name: str) -> bool: ...  # line 2381 — request tools first, then ToolManager
    async def _execute_computer_use_call(self, tool_name: str, args: Dict[str, Any], model: Optional[str] = None) -> Any: ...  # line 2438 — dispatches via self._execute_tool (line 2484)
    async def _execute_tool(self, tool_name, parameters, tool_context=None) -> Any: ...  # line 2521
        # maps sanitized aliases back via self._sanitized_name_map (lines 2531-2533) BEFORE super()._execute_tool
        # -> the guard records the TRANSLATED name, so match decisions on name_map.get(fc.name, fc.name)
    async def _handle_multiturn_function_calls(self, chat, initial_response, all_tool_calls: List[ToolCall],
            original_prompt: Optional[str] = None, model: str = None, max_iterations: int = 15,
            config: GenerateContentConfig = None, ..., stop_tools: Optional[set] = None, ...) -> Any: ...  # line 2546
        # line 2614: self.logger.info("Starting simple multi-turn function calling loop")  (after `model = model or self.model`)
        # line 2797: all_tool_calls.extend(tool_call_objects)   (count 2 in file — the other is line 6542)
        # line 2799: # After the first tool round, relax function-calling to AUTO so the   (count 1)
        # line 2848: response_content = self._process_tool_result_for_api(result, tool_name=fc.name)  (count 2 — 5361 is the stream one)
        # lines 2855-2866: the hardcoded pandas loop_note block
        # line 3069: if iteration >= max_iterations and self._get_function_calls_from_response(current_response):
        # lines 3086-3098: synthesis_prompt = ( ...hardcoded pandas prompt... )
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> AIMessage: ...  # line 6577 — calls the loop (6680) WITHOUT a bound guard

# packages/ai-parrot/src/parrot/clients/base.py — added by TASK-6362
def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]: ...
def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> Token: ...
def reset_tool_loop_guard(self, token: Token) -> None: ...
self._tool_loop_guard_config: ToolLoopGuardConfig   # set in AbstractClient.__init__

# packages/ai-parrot/src/parrot/clients/tool_loop_guard.py — TASK-6360/6361
class ToolLoopGuard:
    enabled: bool (property); def suspend(self) -> None
    def drain_round_decisions(self) -> List[ToolGuardDecision]
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool
    def build_loop_note(self, iteration, max_iterations, decision=None, *, include_data_variable_hint=False) -> Optional[str]
    def build_forced_synthesis_prompt(self, *, reason="max_iterations", include_data_variable_hint=False) -> str
```

### Does NOT Exist
- ~~`GoogleGenAIClient._stream_forced_synthesis()`~~ — does not exist and is not created (spec §6).
- ~~`GoogleGenAIClient._tool_loop_guard`~~ / any guard stored on `self` — read it per call with `self._current_tool_loop_guard()`.
- ~~`parrot.clients.google.tool_loop_guard`~~ — the guard is core (`..tool_loop_guard`).
- ~~A guard gate inside the Google loop~~ — blocking happens in `AbstractClient._execute_tool`; the loop adds none (spec §2).
- ~~`stop_tools` on `ask_stream()`~~ — only `ask()` accepts it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._computer_use_enabled",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._has_registered_tool",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._execute_tool",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._execute_computer_use_call",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._handle_multiturn_function_calls",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._process_tool_result_for_api",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolDefinition"
  ]
}
```

---

## Implementation Notes

### Decided behaviour (do not renegotiate)
- **No bound guard** (`resume()`, or tests that call the loop directly): halting is skipped, and notes/prompts are
  formatted by `ToolLoopGuard(self._tool_loop_guard_config)` — because `resume()` reaches this loop outside the
  guarded entry adapter (spec §7 Known Shortcuts) and must still get the neutral wording (G5).
- **Disabled guard** (`enabled=False`): `should_halt_tools` already returns `False`; the builders still format the
  neutral note and prompt (TASK-6361 "Decided behaviour") — the kill switch turns off blocking and halting only.
- **Computer use**: call `guard.suspend()` before the `while` loop when `self._computer_use_enabled(model)` — the
  existing `is_computer_use` flag (line 2830) is computed after execution, too late.
- **Decision lookup per function call**: the last decision in `round_decisions` whose `tool_name` equals
  `name_map.get(fc.name, fc.name)` (`name_map = getattr(self, "_sanitized_name_map", None) or {}`) — because
  `asyncio.gather` completions do not keep call order and `_execute_tool` records the translated name.
- **`loop_note` stays in-band** inside the `FunctionResponse` dict — never an extra text `Part` (spec §7).
- **Helpers mirror today's inline code** (lines 2802-2805 and 2826-2829); `_disable_tool_calling_on_config(None)`
  is a no-op (spec §7 gotcha about `chat._config` being `None`).

---

## Implementation Blueprint

### Steps (in order)
1. Add the import and the three helpers — *why*: TASK-6364 reuses the helpers; the import is needed by both loops.
2. Initialise the guard state before the loop (after the "Starting simple multi-turn" log) — *why*: the computer-use suspend must precede the first `_execute_tool`.
3. Drain + halt after `all_tool_calls.extend(...)` — *why*: G3, and before the per-call `FunctionResponse` loop so each note can see its decision.
4. Replace the pandas `loop_note` block and the pandas synthesis prompt — *why*: G5 / AC 7.
5. Write the tests; run them plus the two regression files — *why*: this loop also serves `resume()` and computer use.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY — import and helpers)
```python
# occurrences: 1 (verified: grep -c 'from ..base import AbstractClient, ToolDefinition, StreamingRetryConfig' client.py) — line 61
# AFTER — insert below it:
from ..tool_loop_guard import ToolGuardDecision, ToolLoopGuard

# occurrences: 1 (verified: grep -c 'def _has_registered_tool(self, tool_name: str) -> bool:' client.py) — line 2381
# BEFORE — insert above it (class-level indentation):
    @staticmethod
    def _relax_any_tool_mode(config: Any) -> None:
        """Relax ``FunctionCallingConfigMode.ANY`` to ``AUTO``; no-op without a function-calling config."""
        fcc = getattr(getattr(config, "tool_config", None), "function_calling_config", None)
        if fcc is not None and getattr(fcc, "mode", None) == types.FunctionCallingConfigMode.ANY:
            fcc.mode = types.FunctionCallingConfigMode.AUTO

    @staticmethod
    def _disable_tool_calling_on_config(config: Any) -> None:
        """Disable further tool calling on ``config`` (``mode = NONE``, else ``tools = None``); ``None`` is a no-op."""
        if config is None:
            return
        fcc = getattr(getattr(config, "tool_config", None), "function_calling_config", None)
        if fcc is not None:
            fcc.mode = types.FunctionCallingConfigMode.NONE
        else:
            config.tools = None

    def _has_pandas_repl_tool(self) -> bool:
        """Return ``True`` if ``python_repl_pandas`` is visible in this request's tools or the ToolManager."""
        return self._has_registered_tool("python_repl_pandas")

```

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY — `_handle_multiturn_function_calls`)
```python
# occurrences: 1 (verified: grep -c 'self.logger.info("Starting simple multi-turn function calling loop")' client.py) — line 2614
# AFTER — insert below it (8-space indentation):
        # FEAT-1013: the guard bound by tool_loop_guard_entry for this ask() (None for resume(), which is unguarded).
        guard = self._current_tool_loop_guard()
        if guard is not None and self._computer_use_enabled(model):
            guard.suspend()  # computer-use calls go through _execute_tool (line 2484) and repeat legitimately
        note_guard = guard if guard is not None else ToolLoopGuard(getattr(self, "_tool_loop_guard_config", None))
        include_pandas_hint = self._has_pandas_repl_tool()
        round_decisions: List[ToolGuardDecision] = []

# occurrences: 2 for 'all_tool_calls.extend(tool_call_objects)' -> disambiguate with the line that follows it:
#     all_tool_calls.extend(tool_call_objects)                                      # line 2797
#
#     # After the first tool round, relax function-calling to AUTO so the          # line 2799 (count 1)
# INSERT between them (12-space indentation):
            # FEAT-1013 spiral circuit breaker: every call of this round was refused or exhausted.
            round_decisions = guard.drain_round_decisions() if guard is not None else []
            if guard is not None and guard.should_halt_tools(round_decisions):
                self.logger.warning(
                    "Tool-loop guard: every call of round %d was refused or exhausted; disabling tool calls.", iteration
                )
                self._disable_tool_calling_on_config(current_config)
            name_map = getattr(self, "_sanitized_name_map", None) or {}

# occurrences: 1 (verified: grep -c 'if iteration >= 2 and isinstance(response_content, dict):' client.py) — line 2855
# REPLACE that `if` and its 11-line body (through the closing `}` at line 2866) with (24-space indentation):
                        decision = next(
                            (d for d in reversed(round_decisions) if d.tool_name == name_map.get(fc.name, fc.name)),
                            None,
                        )
                        note = note_guard.build_loop_note(
                            iteration, max_iterations, decision, include_data_variable_hint=include_pandas_hint
                        )
                        if note and isinstance(response_content, dict):
                            response_content = {**response_content, "loop_note": note}

# occurrences: 1 (verified: grep -c 'synthesis_prompt = (' client.py) — line 3086
# REPLACE the 13-line parenthesised string (lines 3086-3098) with (16-space indentation):
                synthesis_prompt = note_guard.build_forced_synthesis_prompt(
                    reason="max_iterations", include_data_variable_hint=include_pandas_hint
                )
```
**Why**: every anchor was re-verified at `597d2ca771`; line numbers move fast in this file (spec §7), so match the
verbatim lines. The halt reuses the `stop_tools` mechanism (NONE, else `tools = None`), so the existing ANY→AUTO
block right after it becomes a no-op on a halted round. Nothing gates calls here — `_execute_tool` already did.

### `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` (CREATE)
```python
"""FEAT-1013: GoogleGenAIClient tool-loop guard behaviour (ask() path; TASK-6364 appends the stream tests)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from parrot.clients.google import GoogleGenAIClient
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig
from parrot.tools.manager import ToolDefinition


@pytest.fixture
def strict_guard_config() -> ToolLoopGuardConfig:
    """Threshold 3, as in spec §4 Test Data."""
    return ToolLoopGuardConfig(max_consecutive_tool_failures=3)


def _fc_response(name: str, args: Dict[str, Any]) -> Any:
    """A Gemini response requesting one function call (MagicMock shape of test_gemini_multiround_usage.py:52)."""
    # FILL IN


def _text_response(text: str) -> Any:
    """A Gemini response carrying only text."""
    # FILL IN


def _client_with_empty_search() -> tuple[GoogleGenAIClient, Dict[str, int]]:
    """GoogleGenAIClient(api_key="fake_key") with `search_docs` registered, always returning {"hits": [], "total": 0}."""
    # FILL IN: register a ToolDefinition on client.tool_manager; count dispatches


def _tool_config(mode: Any) -> Any:
    """A config whose tool_config.function_calling_config.mode is `mode` and whose tools list is non-empty."""
    return SimpleNamespace(
        tools=["placeholder"],
        tool_config=SimpleNamespace(function_calling_config=SimpleNamespace(mode=mode)),
    )


# FILL IN: the 4 tests below — bind the guard with client.bind_tool_loop_guard(ToolLoopGuard(cfg)) and reset it in
#   `finally`, then call client._handle_multiturn_function_calls(chat, initial_response, [], model=..., config=...)
# test_ask_spiral_halt_disables_tools_before_max_iterations — max_iterations=10; the repeated identical search is
#     refused, fcc.mode becomes NONE before round 10, the next send gets the text answer, search_docs ran once
# test_ask_computer_use_bypasses_guard — client.computer_use = True; stub _execute_computer_use_call to await
#     client._execute_tool(name, args) and _build_computer_use_function_response_part to return a MagicMock;
#     a repeated empty call is dispatched every round and the guard ends suspended
# test_ask_loop_note_omits_data_variable_without_pandas_tool — the FunctionResponse dicts sent to chat.send_message
#     carry a loop_note without "data_variable" (spec AC 7)
# test_tool_config_helpers_relax_and_disable — _relax_any_tool_mode / _disable_tool_calling_on_config on ANY, AUTO,
#     a config without tool_config, and None
```
**Why**: driving `_handle_multiturn_function_calls` directly with a manually bound guard isolates the loop from
`ask()`'s request building; `_execute_tool` stays real so blocking comes from TASK-6362's gate, exactly as in
production. Keep the fixture name `strict_guard_config` — TASK-6364 appends to this file.

### FILL IN checklist
- [ ] `test_google_tool_loop_guard.py::_fc_response` / `_text_response` — MagicMock responses as in `test_gemini_multiround_usage.py:52-67`
- [ ] `test_google_tool_loop_guard.py::_client_with_empty_search` — tool registration + dispatch counter
- [ ] `test_google_tool_loop_guard.py` — the 4 test bodies; bounded by spec AC 5 and AC 7

---

## Acceptance Criteria

- [ ] `GoogleGenAIClient.ask()` disables further tool calls once every call of a round is refused or exhausted (spec AC 5, `ask()` half).
- [ ] Computer-use models bypass the guard (spec AC 5).
- [ ] The in-band `loop_note` and the forced-synthesis prompt omit `data_variable` unless `python_repl_pandas` is registered (spec AC 7).
- [ ] `resume()` still runs the loop (no bound guard → no halting, neutral wording).
- [ ] All Validation Commands pass; `ruff check` exits 0 on both files of this task.
- [ ] Regression (outside the spec's Validation Contract — run it by hand because this task touches the
      computer-use path): `pytest packages/ai-parrot/tests/clients/test_google_computer_use.py -q` still passes.

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py -q`

---

## Test Specification

See the test-file block in the Implementation Blueprint (4 tests; spec §4 rows
`test_ask_spiral_halt_disables_tools_before_max_iterations` and `test_ask_computer_use_bypasses_guard`, plus the
AC 7 and helper checks).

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
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6363 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6363
- Feature: google-tool-loop-guards
- Implementation SHA: f1d0e5c44db561c7349c09c20db08786030848a5
- Closed at (UTC): 2026-12-11T20:06:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 427.8s · Tokens: n/a |
