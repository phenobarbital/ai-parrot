# TASK-6364: GoogleGenAIClient ask_stream() — ANY→AUTO, in-band loop_note, spiral halt, streamed forced synthesis

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6363
**Assigned-to**: unassigned

---

## Context

Spec §1 defects 3 and 4, Goals G3 / G4, §2 "Spiral halt and streaming parity" point 3, §3 Module 3.
`GoogleGenAIClient.ask_stream()` (`_ask_stream_with_request_tools`) lags behind `ask()`:

- it never relaxes `FunctionCallingConfigMode.ANY → AUTO` after the first tool round;
- it sends no in-band `loop_note`;
- when the `while` loop stops at `max_iterations` with the model still requesting tools, it skips the tool-free
  synthesis turn and falls through to `_create_simple_summary()`, which returned the opaque `LLM_NO_FINAL_ANSWER`
  sentinel on 4/4 Gemini models (`benchmarks/google_roundtrip_verify/results/latest.md`).

This task brings the streaming loop to parity and adds the spiral halt there, reusing the helpers and guard
plumbing TASK-6363 added to `client.py`.

---

## Scope

**Ladder**: R6 · reuses `GoogleGenAIClient._ask_stream_with_request_tools` (`client.py:4923`), TASK-6363's `_relax_any_tool_mode` / `_disable_tool_calling_on_config` / `_has_pandas_repl_tool`, TASK-6361's builders · est. ~50 of Module 3's ~100 LOC

- Before the streaming `while` loop: read the bound guard (suspend it for computer use), build the note formatter,
  compute the pandas hint, and track whether the last round requested tools.
- After each tool round: relax `ANY → AUTO` on `chat._config`, drain the round's decisions, disable tools on a spiral.
- Attach the in-band `loop_note` to each dict `FunctionResponse`.
- After the loop: when it stopped at `max_iterations` with the last round still requesting tools and no assistant
  text emitted, disable tools on `chat._config` and stream one tool-free synthesis turn (usage accumulated) before
  the existing `_create_simple_summary()` fallback.
- Append the stream tests and the concurrency integration test to `test_google_tool_loop_guard.py`.

**NOT in scope**:
- `stop_tools` on `ask_stream()` — deferred (spec Non-Goals).
- `_handle_multiturn_function_calls` (`ask()` path) — done in TASK-6363.
- The tool-free final turn for OpenAI / Anthropic / Bedrock — spec Non-Goals.
- Changing `_create_simple_summary()` or `LLM_NO_FINAL_ANSWER`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Guard use + parity in `_ask_stream_with_request_tools` |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | MODIFY | Append stream and concurrency tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# client.py — all already imported after TASK-6363:
from ..tool_loop_guard import ToolGuardDecision, ToolLoopGuard  # added by TASK-6363 below client.py:61
# Part (client.py:30, google.genai.types), types, CompletionUsage, asyncio — already imported

# tests — already imported at the top of test_google_tool_loop_guard.py by TASK-6363; additionally:
import asyncio  # stdlib
from typing import AsyncIterator  # stdlib
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py (dev @ 597d2ca771; TASK-6363 shifts lines by ~+30)
async def ask_stream(self, prompt: str, ..., max_iterations: int = 15, **kwargs): ...  # line 4837 — delegates to:
async def _ask_stream_with_request_tools(self, prompt: str, model=None, ..., lazy_loading: bool = False,
                                         max_iterations: int = 15, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...  # line 4923
    # line 5146: chat = self.client.aio.chats.create(model=model, history=history, config=GenerateContentConfig(**generation_config_args))
    # line 5150: all_assistant_text = []          line 5151: all_tool_calls_history = []
    # line 5152: accumulated_usage: Optional[CompletionUsage] = None
    # line 5155: _TOOL_ACTIVITY_MARKER = "<tool-activity>"                                   (count 1)
    # line 5157: while keep_looping and retry_count <= retry_config.max_retries and iteration < max_iterations:  (count 1)
    # line 5158:     keep_looping = False                                                     (count 1)
    # line 5175:     async for chunk in await chat.send_message_stream(current_message_content):   (count 1)
    # lines 5176-5178: per-chunk usage capture into round_usage_metadata
    # lines 5242-5252: round usage -> CompletionUsage.from_gemini({...}) -> accumulated_usage  (pattern to copy)
    # line 5294: if collected_function_calls:
    # line 5357: all_tool_calls_history.extend(tool_call_objects)                             (count 1)
    # line 5361: response_content = self._process_tool_result_for_api(result, tool_name=fc.name)  (count 2 — 2848 is ask())
    # line 5362: fr_kwargs: Dict[str, Any] = {                                                 (count 2 — 6768 elsewhere)
    # line 5371: current_message_content = function_response_parts   <- the LAST round's responses are never sent
    #                                                                     when the loop stops at max_iterations
    # line 5400: final_text = "".join(all_assistant_text)                                     (count 1)
    # line 5402: if not final_text and all_tool_calls_history:  -> _create_simple_summary()   (count 1)
    def _create_simple_summary(self, all_tool_calls: List[ToolCall]) -> str: ...  # line 4729 — returns LLM_NO_FINAL_ANSWER (line 4800)
    def _safe_extract_text(self, response, is_stream_chunk: bool = False) -> str: ...  # used at line 5203

# TASK-6363 helpers on GoogleGenAIClient
@staticmethod
def _relax_any_tool_mode(config: Any) -> None: ...
@staticmethod
def _disable_tool_calling_on_config(config: Any) -> None: ...   # None -> no-op
def _has_pandas_repl_tool(self) -> bool: ...

# packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py:26 — the fake to copy
class _FakeAsyncChat:
    def __init__(self, rounds): ...; self.sent_messages = []; self._config = SimpleNamespace(max_output_tokens=None, tools=None)
    async def send_message_stream(self, message): ...   # pops one scripted round per call
# client wiring used there (lines 62-73): client.get_client = _fake_get_client returning
#   SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=_create_chat)))
```

### Does NOT Exist
- ~~`GoogleGenAIClient._stream_forced_synthesis()`~~ — do not create a new method; the synthesis turn is inline (spec §6).
- ~~`stop_tools` parameter on `ask_stream()` / `_ask_stream_with_request_tools()`~~ — only `ask()` has it.
- ~~`chat.send_message_stream(message, config=...)`~~ in the fake — the fake takes only `message`; the real loop never passes `config` either (it mutates `chat._config`).
- ~~A guard gate in this loop~~ — blocking already happened in `AbstractClient._execute_tool`.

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
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask_stream",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._create_simple_summary",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._safe_extract_text"
  ]
}
```

---

## Implementation Notes

### Decided behaviour (do not renegotiate)
- **Guard setup** mirrors TASK-6363: `guard = self._current_tool_loop_guard()`; suspend it when
  `self._computer_use_enabled(model)`; `note_guard = guard or ToolLoopGuard(self._tool_loop_guard_config)`.
- **ANY → AUTO** after every tool round with `self._relax_any_tool_mode(chat._config)` — idempotent, so "after the
  first round" holds (G4, AC 6).
- **Forced synthesis trigger**: `iteration >= max_iterations` AND the last executed round requested tools AND no
  assistant text was emitted (spec §2 point 3). Track the second condition with a `last_round_requested_tools` flag
  reset at the top of every round.
- **The synthesis message carries the unsent tool results.** At that exit the last round's tool calls were executed
  and their `FunctionResponse` parts sit in `current_message_content`, never sent. Send
  `[*current_message_content, Part(text=synthesis_prompt)]` (or the bare prompt when `current_message_content` is not
  a list) — because a text-only turn would drop those results from the synthesis context and leave the model's last
  function call unanswered. This refines spec §2's "`chat.send_message_stream(synthesis_prompt)`"; `ask()` already
  appends a text part after function responses in the same turn (`next_prompt_parts`, client.py:2889-2891). Record
  it in the Completion Note as a spec refinement.
- **Disable tools before the synthesis call** with `self._disable_tool_calling_on_config(getattr(chat, "_config", None))`
  — `chat.send_message_stream` reads `chat._config`, which may be `None` or lack `tool_config` (spec §7).
- **A synthesis failure is logged and falls through** to the existing `_create_simple_summary()` fallback.

---

## Implementation Blueprint

### Steps (in order)
1. Add the guard state before the `while` loop and the flag reset at the top of each round — *why*: the computer-use suspend must precede the first tool call; the flag drives the synthesis trigger.
2. After `all_tool_calls_history.extend(...)`: relax, drain, halt — *why*: G3 / G4, before the `FunctionResponse` parts are built.
3. Attach the `loop_note` to each dict response — *why*: G4 in-band note.
4. Insert the streamed forced-synthesis turn before `final_text = "".join(all_assistant_text)` — *why*: AC 6.
5. Append the tests; run them plus the two existing Google regression files.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY — `_ask_stream_with_request_tools`)
```python
# occurrences: 1 (verified: grep -c '_TOOL_ACTIVITY_MARKER = "<tool-activity>"' client.py) — line 5155
# AFTER — insert below it (12-space indentation):
            # FEAT-1013: the guard bound by tool_loop_guard_entry for this ask_stream() step (None outside it).
            guard = self._current_tool_loop_guard()
            if guard is not None and self._computer_use_enabled(model):
                guard.suspend()  # computer-use calls repeat legitimately (screenshots)
            note_guard = guard if guard is not None else ToolLoopGuard(getattr(self, "_tool_loop_guard_config", None))
            include_pandas_hint = self._has_pandas_repl_tool()
            round_decisions: List[ToolGuardDecision] = []
            last_round_requested_tools = False

# occurrences: 1 (verified: grep -c 'keep_looping = False' client.py) — line 5158
# AFTER — insert below it (16-space indentation):
                last_round_requested_tools = False

# occurrences: 1 (verified: grep -c 'all_tool_calls_history.extend(tool_call_objects)' client.py) — line 5357
# AFTER — insert below it (24-space indentation):
                        last_round_requested_tools = True
                        self._relax_any_tool_mode(chat._config)  # G4: ANY only guaranteed the first tool round
                        round_decisions = guard.drain_round_decisions() if guard is not None else []
                        if guard is not None and guard.should_halt_tools(round_decisions):
                            self.logger.warning(
                                "Tool-loop guard: every call of stream round %d was refused or exhausted; "
                                "disabling tool calls.",
                                iteration,
                            )
                            self._disable_tool_calling_on_config(chat._config)
                        name_map = getattr(self, "_sanitized_name_map", None) or {}

# occurrences: 2 for 'response_content = self._process_tool_result_for_api(result, tool_name=fc.name)'
#   -> disambiguate: the stream one is immediately followed by `fr_kwargs: Dict[str, Any] = {` (line 5362):
#       response_content = self._process_tool_result_for_api(result, tool_name=fc.name)
#       fr_kwargs: Dict[str, Any] = {
# INSERT between those two lines (28-space indentation):
                            decision = next(
                                (d for d in reversed(round_decisions) if d.tool_name == name_map.get(fc.name, fc.name)),
                                None,
                            )
                            note = note_guard.build_loop_note(
                                iteration, max_iterations, decision, include_data_variable_hint=include_pandas_hint
                            )
                            if note and isinstance(response_content, dict):
                                response_content = {**response_content, "loop_note": note}
```
**Why**: same plumbing as TASK-6363 so both loops behave identically (AC 5); `name_map` translation and
reverse lookup are explained in TASK-6363's "Decided behaviour".

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY — streamed forced synthesis)
```python
# occurrences: 1 (verified: grep -c 'final_text = "".join(all_assistant_text)' client.py) — line 5400
# BEFORE — insert above it (12-space indentation):
            # FEAT-1013 G4: stopped at max_iterations while the model still wanted tools -> one tool-free streamed
            # turn instead of falling through to _create_simple_summary() (LLM_NO_FINAL_ANSWER).
            if iteration >= max_iterations and last_round_requested_tools and not "".join(all_assistant_text).strip():
                self.logger.warning(
                    "Reached max_iterations (%d) with the model still requesting tools; streaming a tool-free "
                    "synthesis turn.",
                    max_iterations,
                )
                self._disable_tool_calling_on_config(getattr(chat, "_config", None))
                synthesis_prompt = note_guard.build_forced_synthesis_prompt(
                    reason="max_iterations", include_data_variable_hint=include_pandas_hint
                )
                synthesis_message: Any = (
                    [*current_message_content, Part(text=synthesis_prompt)]
                    if isinstance(current_message_content, list)
                    else synthesis_prompt
                )
                try:
                    synthesis_usage_metadata = None
                    async for chunk in await chat.send_message_stream(synthesis_message):
                        # FILL IN: keep the chunk's usage_metadata in synthesis_usage_metadata (as lines 5176-5178);
                        #   text = self._safe_extract_text(chunk, is_stream_chunk=True); when text: append it to
                        #   all_assistant_text and `yield text` — bounded by AC 6 (real model text, no sentinel)
                        pass
                    # FILL IN: when synthesis_usage_metadata is not None, add it to accumulated_usage exactly as
                    #   lines 5242-5252 do — bounded by AC 6 ("usage accumulated")
                except Exception as e:  # noqa: BLE001 — fall back to _create_simple_summary() below
                    self.logger.error("Streamed forced synthesis turn failed: %s", e)
```
**Why**: the loop exits with the last round's `FunctionResponse` parts unsent (line 5371), so they ride in the
synthesis turn (see "Decided behaviour"). Tools are disabled on `chat._config` first because the streaming call
reads that config. Leaving `final_text` empty on failure keeps today's `_create_simple_summary()` fallback.

### `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` (MODIFY — append)
```python
# AFTER — append at end of file
def _stream_text_chunk(text: str, *, usage: Any = None) -> Any:
    """A streamed text chunk (shape of test_google_stream_tool_activity_guard.py:14)."""
    # FILL IN


def _stream_fc_chunk(name: str, args: Dict[str, Any], *, usage: Any = None) -> Any:
    """A streamed chunk whose single part carries a function_call (text=None)."""
    # FILL IN


class _ScriptedChat:
    """Fake async chat: `send_message_stream` pops scripted rounds and records every message (copy of _FakeAsyncChat)."""

    # FILL IN: __init__(rounds, config) storing `_config`; send_message_stream(message) -> async generator


# FILL IN: the 4 tests below — call client.ask_stream(prompt=..., model="gemini-3.6-flash", use_tools=False,
#   max_iterations=N) so the guard is bound by the real entry adapter; register `search_docs` on client.tool_manager
#   (function calls are executed even with use_tools=False, client.py:5294) and wire get_client as in
#   test_google_stream_tool_activity_guard.py:62-73
# test_ask_stream_relaxes_any_to_auto_after_round_one — _config mode ANY; after round 1 it is AUTO
# test_ask_stream_forced_synthesis_on_max_iterations — 3 tool rounds with max_iterations=3, then a 4th round of text:
#     tools disabled before it, its message holds the round-3 FunctionResponses + the synthesis text, the streamed
#     text is yielded, AIMessage.output is that text (not LLM_NO_FINAL_ANSWER) and usage includes round 4
# test_ask_stream_spiral_halt_and_inband_loop_note — an identical empty search twice: the 2nd is refused, its
#     FunctionResponse carries loop_note, chat._config tool calling is disabled for the next round
# test_multiturn_ask_and_stream_concurrent_guard_isolation — one client, asyncio.gather of an ask_stream() that
#     spirals on search_docs(q="missing") and an ask() that calls search_docs(q="known") successfully every round;
#     the ask() calls are never refused. Route each fake chat's script by its first message (the prompt):
#     chats.create() does not see the prompt.
```
**Why**: going through `client.ask_stream()` exercises the real `tool_loop_guard_entry` binding per streaming
step, which is what the integration test must prove (spec §4 Integration Tests, AC 8).

### FILL IN checklist
- [ ] `client.py` synthesis loop body — text extraction, `all_assistant_text`, `yield`; bounded by AC 6
- [ ] `client.py` synthesis usage — add to `accumulated_usage` like lines 5242-5252; bounded by AC 6
- [ ] `test_google_tool_loop_guard.py` — chunk builders, `_ScriptedChat`, and the 4 test bodies

---

## Acceptance Criteria

- [ ] `ask_stream()` relaxes `ANY → AUTO` after the first tool round (spec AC 6).
- [ ] `ask_stream()` streams a tool-free forced synthesis turn when `max_iterations` is reached with pending tool calls; the answer is real model text, not `LLM_NO_FINAL_ANSWER`, with usage accumulated (spec AC 6).
- [ ] `ask_stream()` disables tool calls when every call of a round is refused or exhausted and attaches the in-band `loop_note` (spec AC 5).
- [ ] Concurrent `ask()` / `ask_stream()` calls on one client never share guard state (spec AC 8).
- [ ] All Validation Commands pass; `ruff check` exits 0 on both files of this task.

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py -q`

---

## Test Specification

See the test-file block in the Implementation Blueprint (3 spec §4 Module-3 stream rows + the integration test).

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
9. **Close the task** with `parrot sdd task close TASK-6364 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6364
- Feature: google-tool-loop-guards
- Implementation SHA: 49b9c76770af524225fe8b2baf9d78aed4b7a1df
- Closed at (UTC): 2026-12-11T20:17:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 496.5s · Tokens: n/a |
