# TASK-5778: Groq `ask_stream()` runs the tool loop and accepts BaseBot's kwargs

**Feature**: FEAT-896 — GroqClient fixes: streaming tool loop and default model
**Spec**: `sdd/specs/groq-client-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5777
**Assigned-to**: unassigned
**Discovered-from**: `issue:3e76568cae48`

---

## Context

`GroqClient.ask_stream()` sends tools with `tool_choice="auto"` (`client.py:800-809`) but iterates only
`delta.content` (`client.py:823-841`): streamed tool calls are dropped, the stream yields no text and the final
`AIMessage.output` is empty. It also has no `use_tools` parameter and no `**kwargs` (`client.py:743-757`), while
`BaseBot.ask_stream()` always passes `use_tools=` (`bots/base.py:2350-2357`, call at `:2449`), so every bot that
streams through Groq fails with `TypeError` before any request. Spec §2 Overview B / Module 2.

---

## Scope

- `ask_stream()` signature per spec §3 Module 2 (adds `use_tools: Optional[bool] = None` and `**kwargs: Any`).
  `use_tools=None` → `self.enable_tools or bool(tools)`. Extra kwargs are accepted and ignored; a truthy
  `structured_output` logs one warning and sends no `response_format`.
- Round loop (max 10 rounds): stream text (yield + `ClientStreamChunkEvent`, chunk index across rounds), merge
  `delta.tool_calls` by index via the new static `_accumulate_tool_call_deltas()`, capture `finish_reason` and usage.
- Tool round via the new `_execute_streamed_tool_calls()`: assistant `tool_calls` message, parsed arguments
  (`self._json.loads` → `json_decoder` fallback, `""` → `{}`), `self._execute_tool(name, args)`, one tool message per
  call; `HumanInteractionInterrupt` annotated (`session_id`, `messages`, `tool_call_id`, `agent_name`) and re-raised;
  other exceptions → `tc.error` + `"Error: ..."` tool message; unparseable arguments → `ToolCall` error, not executed.
- Next rounds send `tools` + `tool_choice="auto"` (+ `parallel_tool_calls=True` except Gemma) while
  `round < max_turns - 1`; the last allowed round sends `tool_choice="none"` without `tools`. Tool calls in the forced
  final round or with `finish_reason == "length"` are not executed (warning, stop).
- Usage = sum of rounds' `CompletionUsage.from_groq(...)`, `extra_usage["rounds"]` when > 1 round, zero usage when no
  round reported any. Final `AIMessage`: full streamed text as `output`/`response`, `tool_calls=all_tool_calls`.
  `_emit_before_call(has_tools=<tools offered>)`, `_emit_after_call(finish_reason=<last round>)`; each round's
  `_chat_completion` failure goes through `_emit_failed_call_safe` and re-raises.
- New `packages/ai-parrot-client-groq/tests/unit/test_groq_ask_stream_tools.py` (spec §4, M2 rows).
- `wiki/clients/abstract-client.md`: drop Groq from the two "ask_stream skips the tool loop" known-gap sentences
  (`:155`, `:279-280`); Grok and Meta stay listed.

**NOT in scope**: delegating to `OpenAIBaseClient.ask_stream()`; Grok / Meta streaming gaps; structured output while
streaming; `ClientRoundEvent` from the streaming path; moving `ask()` onto `_run_tool_call_loop`; `base.py` /
`openai_base.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py` | MODIFY | streaming tool loop + 2 helpers |
| `packages/ai-parrot-client-groq/tests/unit/test_groq_ask_stream_tools.py` | CREATE | M2 unit tests |
| `wiki/clients/abstract-client.md` | MODIFY | remove Groq from the known-gap lists |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.groq import GroqClient  # verified: tests/unit/test_groq_multiround_usage.py:19
from parrot.clients.groq.models import GroqModel  # verified: groq/client.py:34
from parrot.core.events.lifecycle.events import ClientStreamChunkEvent  # verified: groq/client.py:775; class events/client.py:148
from parrot.core.exceptions import HumanInteractionInterrupt  # verified: groq/client.py:540 (local import)
from parrot.models import AIMessage, ToolCall, CompletionUsage  # verified: groq/client.py:24-31 (relative)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py  (verified at de3bcddd40, before TASK-5777)
async def _chat_completion(self, model, messages, use_tools=False, stream=False, **kwargs)  # line 128
def _prepare_groq_tools(self) -> List[dict]                                               # line 264
async def ask(...)                     # line 333; tool loop :486-618; error handling :539-559; final round :576-583
async def ask_stream(...)              # line 743; has_tools=False :782; tools block :800-809; stream loop :823; final AIMessage :846-882

# packages/ai-parrot/src/parrot/clients/base.py
async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context=None) -> Any  # line 1704
def register_tool(self, tool=None, name=None, description=None, input_schema=None, function=None)  # line 1479 — does NOT set enable_tools

# packages/ai-parrot/src/parrot/clients/openai_base.py
async def ask_stream(...)  # line 1232; reference loop :1345-1532; delta accumulation :1429-1443

# packages/ai-parrot/src/parrot/models/basic.py
def from_groq(cls, usage) -> "CompletionUsage"  # line 136
```

### Does NOT Exist
- ~~`GroqClient._accumulate_stream_tool_calls`~~: that name exists only on `ZaiClient` (`zai/client.py:585`).
- ~~`supports_stream_tool_loop`~~ or any streaming capability flag (rejected by FEAT-848).
- ~~`GroqClient._run_tool_call_loop`~~: `OpenAIBaseClient._run_tool_call_loop` exists (`openai_base.py:513`) but
  Groq's `ask()` does not use it; do not refactor `ask()` here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-groq/tests/unit/test_groq_ask_stream_tools.py", "action": "CREATE"},
    {"path": "wiki/clients/abstract-client.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py#GroqClient.ask_stream"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep Groq specifics: `_prepare_groq_tools()`, `CompletionUsage.from_groq`, `top_p`, per-chunk `ClientStreamChunkEvent`.
- No memory writes (FEAT-524).
- Stream-chunk mocks: explicit `delta.content`, `delta.tool_calls` (`None` or a list), `finish_reason`, `usage`.
- `black` line length 120; `ruff check` clean.

---

## Implementation Blueprint

Spec §3 Module 2 interface skeleton (`ask_stream`, `_accumulate_tool_call_deltas`, `_execute_streamed_tool_calls`)
and §2 Overview B steps 1-5. Copy the round semantics from Groq's `ask()` (`client.py:486-618`) and the delta merge
from `OpenAIBaseClient.ask_stream()` (`openai_base.py:1429-1443`).

---

## Acceptance Criteria

- [ ] `ask_stream(prompt, model=None, temperature=0, history=None, system_prompt=..., use_tools=True)` binds and runs.
- [ ] A streamed tool call is executed, a next round streams the answer, `AIMessage.output` is non-empty and
      `AIMessage.tool_calls` lists the executed calls.
- [ ] At most 10 rounds; the last sends `tool_choice="none"` and no `tools`.
- [ ] `test_groq_multiround_usage.py` and `test_groq_client.py` still pass.
- [ ] `wiki/clients/abstract-client.md` no longer lists Groq as an `ask_stream()` tool-loop gap (`parrot sdd techwiki check`).
- [ ] `ruff check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-client-groq/tests/unit/test_groq_ask_stream_tools.py -q`
- `pytest packages/ai-parrot-client-groq/tests/unit/test_groq_multiround_usage.py -q`
- `pytest packages/ai-parrot/tests/test_groq_client.py -q`

---

## Test Specification

Spec §4 Unit Tests, rows for M2 (`test_stream_text_only_unchanged`,
`test_stream_executes_tool_call_then_streams_answer`, `test_stream_parallel_tool_calls_by_index`,
`test_stream_use_tools_false_sends_no_tools`, `test_stream_accepts_basebot_kwargs`,
`test_stream_round_cap_forces_tool_choice_none`, `test_stream_usage_sums_rounds`, `test_stream_tool_error_fed_back`,
`test_stream_human_interrupt_propagates`, `test_stream_bad_arguments_not_executed`).

---

## Agent Instructions

When you pick up this task:
1. Confirm TASK-5777 is done (same file); re-verify the Codebase Contract line numbers after it.
2. Implement exactly the Scope; run the Validation Commands with `PYTHONPATH=packages/ai-parrot-client-groq/src:packages/ai-parrot/src`.
3. Commit only the listed files; close the task with `scripts/sdd/close_task.sh` and fill the Completion Note.

---

## Completion Note

**Completed by**: Claude Opus 5.5 (via /sdd-fix, fork for fixgroup:5d7789463a44)
**Date**: 2026-12-01
**Commit**: `d3ab7a7e65` (feat(groq-client-fixes): TASK-5778 — Groq ask_stream() runs the tool loop)

- `ask_stream()` signature gains `use_tools: Optional[bool] = None` and `**kwargs: Any`; `use_tools=None` →
  `self.enable_tools or bool(tools)`; a truthy `structured_output` logs one warning, no `response_format` is sent.
- Round loop (cap 10, `tool_choice="auto"` + `tools` + `parallel_tool_calls` except Gemma; the last round
  `tool_choice="none"` without `tools`), text yielded with `ClientStreamChunkEvent` (index continues across rounds),
  usage summed with `extra_usage["rounds"]` when > 1 round, `_emit_before_call(has_tools=<offered>)`,
  `_emit_after_call(finish_reason=<last round>)`, each round's `_chat_completion` failure via `_emit_failed_call_safe`.
- New static `_accumulate_tool_call_deltas()` and `_execute_streamed_tool_calls()` per the spec skeleton.
- `wiki/clients/abstract-client.md`: Groq removed from both known-gap sentences (`parrot sdd techwiki check` → ok).
- New `tests/unit/test_groq_ask_stream_tools.py`: the 10 M2 tests of spec §4. Against the unfixed origin/dev client,
  14 of the 16 new FEAT-896 tests fail (the 2 that pass are the text-only and `use_tools=False` regressions).

**Validation** (`PYTHONPATH=packages/ai-parrot-client-groq/src:packages/ai-parrot/src`, worktree root):
`pytest test_groq_ask_stream_tools.py test_groq_multiround_usage.py test_groq_client.py test_groq_default_model.py
test_entry_points.py` → 23 passed. `ruff check`: only the pre-existing `B904` in `invoke()`. New code is black-clean
(the file's older black drift — `credential_env` quotes and three `ask()` hunks — was left untouched).

**Deviations** (small, internal):
- Added a private helper `_parse_streamed_tool_arguments()` (not in the spec skeleton). It does the spec's parsing
  (`self._json.loads` → `json_decoder`, `""` → `{}`) and also rejects a non-object JSON value. Both parsers raise
  `datamodel.exceptions.ParserError`, not `json.JSONDecodeError`, so it catches `Exception`.
- A call whose arguments do not parse also gets an `"Error: ..."` tool message (not only a `ToolCall.error`). Every
  `tool_call_id` in the assistant message needs a tool reply, or the next request is invalid.
- A streamed call that arrives without an `id` gets a generated `call_<hex>` id for the same reason.
- Tool calls are executed only when the round's `finish_reason` is `tool_calls` or `stop`, as the spec says. Any
  other value (`length`, `None`, ...) logs a warning and ends the stream.
- The `"traceback"` key that `ask()` adds to error tool messages is not sent from the streaming path.
