# TASK-5843: Google client — split `invoke()` executes tools before structuring; advertise enforced overlays

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5842
**Assigned-to**: unassigned

---

## Context

Spec §2 "Split structured invocation" (Module 1, ledger issue `be9c556fc62f`). For models outside
`_combined_call_prefixes`, `GoogleGenAIClient.invoke(use_tools=True, output_type=...)` sends tools in a
first call, then feeds that call's TEXT to a second structured call — it never executes the function calls
the model returned. TASK-5844 moves `gemini-3.7-flash` / `gemini-3.8-flash` onto this path, so it must be
repaired first. Once `invoke()` is correct, all three entry points enforce overlays and the client may
advertise `supports_enforced_request_tools = True`.

---

## Scope

- Extract the bounded chat/tool loop that the combined path already has into one helper and use it for the
  split path: execute every returned call through `self._execute_tool` (enforced), send function responses
  back, continue to final text.
- Split path: exhaustion with pending function calls raises `InvokeError`. Then parse the final text against
  the requested output type; if that yields a raw string, recover with `_reformat_to_structured()` on
  `_reformat_model`, validate again, raise `InvokeError` if still unparseable. Recovery never replays tools.
- Preserve `InvokeResult` usage/model metadata across both phases, truncation checks, cancellation.
- Set `supports_enforced_request_tools: bool = True` on `GoogleGenAIClient`.
- Append split-invoke tests to `test_google_request_tools.py`.

**NOT in scope**: changing `_default_combined_call_prefixes`, `_default_reformat_model` or adding the
prompt-schema gate (TASK-5844). Tests here select the split path with `combined_call_prefixes=()` or a
non-whitelisted model, not by editing the defaults.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Tool-loop helper, split path rewrite, capability flag |
| `packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py` | MODIFY | Split-invoke tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.google.client import GoogleGenAIClient  # verified: google/client.py:124
from parrot.exceptions import InvokeError  # verified: google/client.py:75 (`from ...exceptions import InvokeError`)
from parrot.models.responses import InvokeResult  # verified: google/client.py:74
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
_sensitive_tool_result_names: frozenset[str] = frozenset({"python_repl", "python_repl_pandas"})  # line 165
def _supports_combined_tools_and_schema(model, prefixes) -> bool: ...  # staticmethod, line 547
async def _reformat_to_structured(self, text: str, output_config, *, temperature=None, max_tokens=None,
                                  generation_budget=None, history=None) -> Any: ...  # line 1516
def _process_tool_result_for_api(self, result, tool_name: Optional[str] = None) -> dict: ...  # line 1998
def _get_function_calls_from_response(self, response) -> List: ...  # line 3083
def _safe_extract_text(self, response, is_stream_chunk: bool = False) -> str: ...  # line 3140
async def invoke(self, prompt, *, output_type=None, structured_output=None, model=None, system_prompt=None,
                 max_tokens=None, temperature=None, use_tools=False, tools=None, thinking_level=None) -> InvokeResult: ...  # line 6311
    # line 6371: combined_mode = bool(use_tools and config is not None and self._supports_combined_tools_and_schema(...))
    # line 6376: needs_two_call = bool(use_tools and config is not None and not combined_mode)
    # line 6383: `if needs_two_call:` — legacy text-only first call + second structured call (lines 6384-6433)
    # lines 6461-6485: combined-path chat loop: `chat = self.client.aio.chats.create(model=resolved_model)`,
    #   `for _ in range(10):`, asyncio.gather over self._execute_tool(fc.name, args), FunctionResponse parts with fc.id
    # lines 6501-6553: parse via self._parse_structured_output(...), `_raise_if_truncated`, reformat recovery, InvokeError

# packages/ai-parrot/src/parrot/clients/base.py
async def _parse_structured_output(self, ...) -> Any: ...  # line 2705
supports_enforced_request_tools: bool = False  # after TASK-5841
```

### Does NOT Exist
- ~~`GoogleGenAIClient._run_invoke_tool_loop`~~ / ~~`_invoke_max_tool_rounds`~~ — created by this task.
- ~~`_handle_multiturn_function_calls` reuse for invoke~~ — that helper belongs to `ask()` (history, HITL, budget); do not call it from `invoke()`.
- ~~A second structured `generate_content` call on the requested model~~ — removed; recovery uses `_reformat_to_structured()` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._reformat_to_structured",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._get_function_calls_from_response",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._process_tool_result_for_api",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._parse_structured_output"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Tool errors and denials keep today's semantics: `asyncio.gather(..., return_exceptions=True)` and
  `_process_tool_result_for_api(res, tool_name=...)` turn them into function responses the model can read.
  A denied tool's callable never runs (that is enforced by ToolManager, via TASK-5842).
- Preserve call identifiers (`fc.id`) and multiple calls per round.
- `asyncio.CancelledError` must propagate — never swallowed by the loop.
- The combined path keeps its current behaviour on exhaustion (no new raise there).

---

## Implementation Blueprint

### Steps (in order)
1. Add the capability flag and the round limit as class attributes — *why*: bots read the flag from the class.
2. Add `_run_invoke_tool_loop` — *why*: one loop for both paths; the split path adds the exhaustion error.
3. Point the combined path at the helper with `raise_on_exhaustion=False` — *why*: no behaviour change there.
4. Rewrite the `if needs_two_call:` branch — *why*: this is the bug.
5. Make the parse section treat the split path's raw text correctly, then append the tests.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '_sensitive_tool_result_names: frozenset[str]' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# AFTER — insert below the `_sensitive_tool_result_names: frozenset[str] = ...` line (verified: client.py:165)
    # FEAT-931: ask()/ask_stream()/invoke() bind per-call tools in the client-owned ContextVar and dispatch
    # them through ToolManager enforcement (see AbstractClient.supports_enforced_request_tools).
    supports_enforced_request_tools: bool = True
    # Upper bound on tool rounds inside invoke(); the combined path has always used 10.
    _invoke_max_tool_rounds: int = 10
```
```python
# occurrences: 1 (verified: grep -c -F 'async def invoke(' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# BEFORE — insert above `async def invoke(` (verified: client.py:6311)
    async def _run_invoke_tool_loop(
        self,
        *,
        model: str,
        prompt: str,
        gen_config: GenerateContentConfig,
        raise_on_exhaustion: bool,
    ) -> Any:
        """Run invoke()'s bounded chat/tool loop and return the final model response.

        Every returned function call is executed through ``self._execute_tool`` (ToolManager
        enforcement) and its result is sent back before the next round. When ``raise_on_exhaustion``
        is True and the model still requests tools after ``_invoke_max_tool_rounds`` rounds, raise
        ``InvokeError`` — an unfinished tool request is never a final answer.
        """
        chat = self.client.aio.chats.create(model=model)
        current_response = await chat.send_message(prompt, config=gen_config)
        for _ in range(self._invoke_max_tool_rounds):
            fcs = self._get_function_calls_from_response(current_response)
            if not fcs:
                return current_response
            # FILL IN: move the body of the existing combined-path loop here verbatim (client.py:6470-6484):
            # gather self._execute_tool(...) with return_exceptions=True, build FunctionResponse parts
            # (keep `id` when fc.id is set), send them with chat.send_message(response_parts, config=gen_config).
        if raise_on_exhaustion and self._get_function_calls_from_response(current_response):
            raise InvokeError(
                f"GoogleGenAIClient.invoke(): {model} still requested tools after "
                f"{self._invoke_max_tool_rounds} rounds; refusing to structure an unfinished tool request."
            )
        return current_response
```
**Why this shape**: the loop body already exists and is correct for the combined path; extracting it keeps a
single implementation. The keyword-only signature is fixed — tests patch `_invoke_max_tool_rounds` to force exhaustion.

```python
# occurrences: 1 (verified: grep -c -F 'for _ in range(10):' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# In the combined path (verified: client.py:6464-6485): REPLACE from `chat = self.client.aio.chats.create(model=resolved_model)`
# through `final_response = current_response` with:
                        final_response = await self._run_invoke_tool_loop(
                            model=resolved_model, prompt=prompt, gen_config=gen_config, raise_on_exhaustion=False
                        )
```
```python
# occurrences: 1 (verified: grep -c -F 'if needs_two_call:' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# REPLACE the whole body of `if needs_two_call:` (verified: client.py:6384-6433) with:
                    # --- Split path: tools first (no response schema), then parse / reformat ---
                    tool_defs = self._build_tools("custom_functions", model=resolved_model) or self._prepare_tools()
                    first_thinking = self._invoke_thinking_config(
                        resolved_model, structured=False, thinking_level=thinking_level
                    )
                    first_kwargs: Dict[str, Any] = {
                        "system_instruction": resolved_prompt,
                        "max_output_tokens": max_tokens,
                        "tools": tool_defs or None,
                    }
                    if resolved_temp is not None:
                        first_kwargs["temperature"] = resolved_temp
                    if first_thinking is not None:
                        first_kwargs["thinking_config"] = first_thinking
                    # FILL IN: when tool_defs is non-empty also set automatic_function_calling=
                    # types.AutomaticFunctionCallingConfig(disable=True), as the combined path does (client.py:6449).
                    first_config = GenerateContentConfig(**first_kwargs)
                    final_response = await self._run_invoke_tool_loop(
                        model=resolved_model, prompt=prompt, gen_config=first_config, raise_on_exhaustion=True
                    )
                    raw_text = self._safe_extract_text(final_response)
```
**Why**: the old second `generate_content` call is gone. The parse section below `finally:` already parses
`raw_text` with `_parse_structured_output` and, when that returns a non-empty string, calls
`_reformat_to_structured()` and raises `InvokeError` if the result is still a string — that is exactly the
spec's "parse, then recover, then validate again".
- FILL IN: in the split path the free-text answer is EXPECTED to fail strict parsing; make sure the warning
  and `_raise_if_truncated` behave sensibly, and that usage from the reformat call is added to the
  `InvokeResult` usage instead of being dropped — bounded by "Preserve InvokeResult usage/model metadata
  across both phases" (spec M1).

### `packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py` (MODIFY)
```python
# AFTER — append at end of file (file created by TASK-5842)


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
async def test_split_invoke_executes_tools_before_structuring(model: str) -> None:
    """With combined_call_prefixes=() the mocked model returns two function calls, then a second round, then
    text: every call is executed through the enforced manager and function-result messages are sent BEFORE
    parsing/reformatting; the result's .output is the requested Pydantic model."""
    # FILL IN


@pytest.mark.asyncio
async def test_split_invoke_denial_and_iteration_exhaustion() -> None:
    """A denied call never executes and is reported back as a function response; tool errors keep their
    semantics; exhaustion raises InvokeError; reformat recovery never replays tools; a combined-mode
    control model (gemini-3.6-flash) still returns its structured output."""
    # FILL IN


def test_google_advertises_enforced_request_tools() -> None:
    """GoogleGenAIClient.supports_enforced_request_tools is True."""
    assert GoogleGenAIClient.supports_enforced_request_tools is True
```

### FILL IN checklist
- [ ] `_run_invoke_tool_loop` — loop body moved verbatim from the combined path
- [ ] Split path — `automatic_function_calling` disable; usage aggregation across loop + reformat
- [ ] Parse section — split-path logging/truncation behaviour
- [ ] Two test bodies

---

## Acceptance Criteria

- [ ] Structured `invoke(use_tools=True)` on a split-mode model executes all requested tool rounds before parsing/recovery; no unexecuted function response is treated as final content
- [ ] Exhaustion on the split path raises `InvokeError`
- [ ] Recovery (`_reformat_to_structured`) runs at most once and never re-executes tools
- [ ] `GoogleGenAIClient.supports_enforced_request_tools is True`
- [ ] Combined-mode models behave as before

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py -q`

---

## Test Specification

See the MODIFY block. Provider responses mocked; no credentials.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5842 is `done`.
2. Verify the Codebase Contract — TASK-5842 edited this file, so re-locate anchors by text, not line number.
3. Mark `in-progress`, implement, complete every `FILL IN`, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5843 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5843
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: ea863cf9444b688a1d2ec7727e18449d96a0968d
- Closed at (UTC): 2026-12-01T22:24:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
