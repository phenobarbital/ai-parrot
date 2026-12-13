# TASK-5846: BaseBot — request-preparation hook in `ask_stream()`

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 "Streaming integration" (Module 3, ledger issue `cafeee9e16aa`). `PandasAgent` inherits
`BaseBot.ask_stream()`, so a router that only lives in `PandasAgent.ask()` would leave streaming without data
tools (or with all of them). This task adds a protected hook to `BaseBot.ask_stream()` — a no-op for every
other bot — that a subclass overrides to decide, per request, whether tools are enabled, which request-only
tools are sent, and what structured output applies. TASK-5849 implements the override in `PandasAgent`.

---

## Scope

- Add the `RequestToolPreparation` dataclass and `BaseBot._prepare_stream_request()` (no-op default).
- In `ask_stream()`: resolve the effective client BEFORE `create_system_prompt()`, call the hook after
  history/output-mode resolution, and apply its result to `tools_enabled`, the system prompt, `structured_output`
  and the final client kwargs (`use_tools`, `tools`).
- Create `test_pandasagent_dataset_router_stream.py` with the no-op regression test.

**NOT in scope**: any routing logic or `PandasAgent` change (TASK-5847..5849); `BaseBot.ask()`,
`conversation()` or `invoke()`; buffering `ask()` to emulate streaming (forbidden by the spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Dataclass, hook, `ask_stream()` wiring |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | CREATE | `test_default_stream_preparation_is_noop` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.base import BaseBot  # verified: packages/ai-parrot/src/parrot/bots/base.py:144
from dataclasses import dataclass, field  # stdlib — NOT yet imported in bots/base.py
# bots/base.py:8  from typing import Optional, Union, Type, AsyncIterator, Any, List, NamedTuple, Tuple
# bots/base.py:10 from contextvars import Token
# bots/base.py:25 from ..utils.helpers import RequestContext, _current_ctx
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
class CallIdentityTokens(NamedTuple): ...  # line 101
class BaseBot(AbstractBot):  # line 144
    async def ask_stream(self, question: str, session_id=None, user_id=None, ..., ctx=None, permission_context=None,
                         structured_output=None, output_mode: OutputMode = OutputMode.DEFAULT,
                         system_prompt: Optional[str] = None, use_tools: bool = True, trace_context=None,
                         tenant: Optional[str] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...  # line 2141
    # inside ask_stream, in this order today:
    #   line 2200: output_mode = self._apply_default_output_mode(output_mode)
    #   ~2292:     rendered_history, compaction_result = await self.render_context_history(conversation_history)
    #   line 2344: system_prompt_addition = system_prompt
    #   line 2345: system_prompt = await self.create_system_prompt(..., tools_enabled=use_tools, **kwargs)
    #   line 2368: llm = self._llm
    #   line 2369: if new_llm := kwargs.pop("llm", None):
    #   line 2370:     llm = self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))
    #   line 2372: async with llm as client:
    #   line 2388: llm_kwargs = {"prompt": ..., "use_tools": use_tools}   (line 2394)
    #   ~2402:     if structured_output: llm_kwargs["structured_output"] = ...

# packages/ai-parrot/src/parrot/interfaces/tools.py
def configure_llm(self, llm=None, **kwargs) -> AbstractClient: ...  # line 518 — RETURNS a new client; does NOT assign self._llm
```

### Does NOT Exist
- ~~`BaseBot._prepare_stream_request`~~ / ~~`RequestToolPreparation`~~ — created by this task.
- ~~`BaseBot._prepare_request()` called from `ask()`~~ — the hook is invoked from `ask_stream()` only.
- ~~`self._llm` being replaced by a per-call `llm=` override~~ — `configure_llm` returns the client; the local `llm` is the effective one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface.configure_llm"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- With the default hook, `ask_stream()` must produce the same client kwargs, chunks, persistence, guardrail
  and budget behaviour as today. In particular `llm_kwargs` gets a `tools` key ONLY when the hook returned
  `request_tools is not None`.
- Moving the `llm` resolution above `create_system_prompt()` means `kwargs` no longer carries `llm` /
  `llm_config` into `create_system_prompt(**kwargs)`. Confirm `create_system_prompt` and the prompt builder do
  not read those keys before moving; if one does, resolve the client early WITHOUT popping and pop where it is popped today.
- The hook may raise (`ValueError` for an unsupported client). Let it propagate through the existing
  `try/finally` so ContextVars are reset; do not swallow it.
- The hook is awaited once per call; it must not load history a second time (it receives `rendered_history`).

---

## Implementation Blueprint

### Steps (in order)
1. Add the dataclass import and `RequestToolPreparation` — *why*: one typed carrier for the request-local decision.
2. Add the no-op hook on `BaseBot` — *why*: other bots keep today's behaviour by construction.
3. Move the effective-client resolution above the prompt build and call the hook — *why*: spec §2 requires
   the hook after client/history/output-mode resolution and before system-prompt construction.
4. Apply the result to `tools_enabled`, prompt, structured output and `llm_kwargs`.
5. Write the no-op test.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'from contextvars import Token' packages/ai-parrot/src/parrot/bots/base.py)
# AFTER — insert below `from contextvars import Token` (verified: bots/base.py:10)
from dataclasses import dataclass
```
```python
# occurrences: 1 (verified: grep -c -F 'class CallIdentityTokens(NamedTuple):' packages/ai-parrot/src/parrot/bots/base.py)
# BEFORE — insert above `class CallIdentityTokens(NamedTuple):` (verified: bots/base.py:101)
@dataclass
class RequestToolPreparation:
    """Request-local tool/output options a bot decides before a streamed LLM call is built (FEAT-931).

    Attributes:
        use_tools: Effective tool switch for this call (drives ``tools_enabled`` and the client kwarg).
        structured_output: Structured-output request to forward; the caller's value when unchanged.
        request_tools: Request-only tools sent as the client ``tools=`` overlay. ``None`` = send no overlay key.
        prompt_addition: Extra system-prompt text for this call (e.g. a dataset catalog line), or ``None``.
        route: Label of the decision, for logging only.
    """

    use_tools: bool
    structured_output: Any = None
    request_tools: Optional[List[Any]] = None
    prompt_addition: Optional[str] = None
    route: Optional[str] = None


```
```python
# occurrences: 1 (verified: grep -c -F 'async def ask_stream(' packages/ai-parrot/src/parrot/bots/base.py)
# BEFORE — insert above `async def ask_stream(` (verified: bots/base.py:2141)
    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Optional[RequestContext] = None,
    ) -> RequestToolPreparation:
        """Decide request-local tool and output options for one ``ask_stream()`` call.

        Called after the effective client, the rendered history and the output mode are resolved and
        before the system prompt is built. The default returns the caller's options unchanged.
        """
        return RequestToolPreparation(use_tools=use_tools, structured_output=structured_output)

```
**Why this shape**: keyword-only arguments carry exactly what spec §2 says is resolved at that point; the
dataclass (not a dict) lets TASK-5849 return a typed decision. Signature and field names are fixed.

```python
# occurrences: 3 (verified: grep -c -F 'system_prompt_addition = system_prompt' packages/ai-parrot/src/parrot/bots/base.py)
# Disambiguation: edit ONLY the occurrence inside `ask_stream` (bots/base.py:2344), the one preceded by
#     user_context += OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)
# and followed by `system_prompt = await self.create_system_prompt(` with `tools_enabled=use_tools,`.
# BEFORE that line insert:
            llm = self._llm
            if new_llm := kwargs.pop("llm", None):
                llm = self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))
            _prep = await self._prepare_stream_request(
                question,
                llm=llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
                ctx=ctx,
            )
            use_tools = _prep.use_tools
            structured_output = _prep.structured_output
# occurrences: 1 (verified: grep -c -F 'llm = self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))' packages/ai-parrot/src/parrot/bots/base.py)
# then DELETE the original three lines at bots/base.py:2368-2370 (`llm = self._llm` / `if new_llm := ...` / `llm = self.configure_llm(...)`).
```
```python
# After `system_prompt = self._with_prompt_addition(system_prompt, system_prompt_addition)` in ask_stream add:
            if _prep.prompt_addition:
                system_prompt = self._with_prompt_addition(system_prompt, _prep.prompt_addition)
# occurrences: 3 (verified: grep -c -F '"use_tools": use_tools,' packages/ai-parrot/src/parrot/bots/base.py)
# Disambiguation: the ask_stream occurrence is bots/base.py:2394, inside the `llm_kwargs = {` that follows
#     async with self._bind_question_scope(_budget_request) as _budget_scope:
# AFTER that dict's closing `}` insert:
                    if _prep.request_tools is not None:
                        llm_kwargs["tools"] = _prep.request_tools
```
**Why**: `use_tools`/`structured_output` are rebound once, so every later use in the method (prompt layers,
client kwargs, structured-output block) sees the request-local decision without further edits.
- FILL IN: verify `create_system_prompt(**kwargs)` does not consume `llm` / `llm_config` (see Key Constraints).
- FILL IN: `self._with_prompt_addition(system_prompt, system_prompt_addition)` occurrence count inside
  `ask_stream` — locate it by the `self._capture_rendered_prompt(system_prompt)` line that follows it.

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` (CREATE)
```python
"""Streaming request preparation (FEAT-931). Provider calls are mocked."""
from __future__ import annotations

import pytest

from parrot.bots.base import BaseBot, RequestToolPreparation

# FILL IN: a fixture building a plain bot (not PandasAgent) with a fake client whose ask_stream() records its
# kwargs and yields two chunks — pattern: packages/ai-parrot/tests/bots/test_suggestion_stream_deferred.py.


@pytest.mark.asyncio
async def test_default_stream_preparation_is_noop() -> None:
    """With the default hook the client receives the caller's use_tools, no `tools` key, the caller's
    structured_output, and chunks/persistence are unchanged."""
    # FILL IN


@pytest.mark.asyncio
async def test_default_hook_returns_caller_options() -> None:
    """BaseBot._prepare_stream_request returns RequestToolPreparation(use_tools=<caller>, structured_output=<caller>)
    with request_tools None and prompt_addition None."""
    # FILL IN


@pytest.mark.asyncio
async def test_hook_result_drives_client_kwargs() -> None:
    """A subclass hook returning use_tools=False / request_tools=[tool] / prompt_addition is reflected in
    tools_enabled, the system prompt and the client's `use_tools` + `tools` kwargs; a per-call llm override is
    the `llm` the hook receives."""
    # FILL IN
```

### FILL IN checklist
- [ ] Confirm `create_system_prompt` ignores `llm` / `llm_config`
- [ ] Locate and extend the `_with_prompt_addition` line in `ask_stream`
- [ ] Test fixture and three test bodies

---

## Acceptance Criteria

- [ ] `BaseBot._prepare_stream_request` exists, is awaited exactly once per `ask_stream()` call, before `create_system_prompt()`
- [ ] The hook receives the EFFECTIVE client (per-call `llm=` override included)
- [ ] Default hook: client kwargs, chunks, history persistence and budget behaviour are unchanged
- [ ] A hook result controls `tools_enabled`, `structured_output`, `use_tools` and `tools`
- [ ] Existing streaming suites pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`

---

## Test Specification

See the CREATE block. No provider calls.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`.
2. Verify the Codebase Contract, mark the task `in-progress`, commit only the index.
3. Implement, complete every `FILL IN`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5846 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5846
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 889a1f141a37da8b6743f7df991aaf23cfea599c
- Closed at (UTC): 2026-12-01T21:48:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: n/a · Tokens: n/a |
