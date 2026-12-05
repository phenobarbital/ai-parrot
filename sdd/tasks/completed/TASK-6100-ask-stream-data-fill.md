# TASK-6100: `ask_stream` fills `data` from the last tool result (M2)

**Feature**: FEAT-970 — AgentTalk streamed message carries `data`
**Spec**: `sdd/specs/agenttalk-stream-data.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 / §3 Module 2. `BaseBot.ask()` fills `response.data` from the last successful tool result
when the model left it empty (`base.py:2000`). `ask_stream()` has no such step, so a streamed turn
usually has `data=None` even when a tool produced a result. This task mirrors the `ask()` rule in
`ask_stream`, just before the OUTPUT guardrail pipeline.

---

## Scope

**Ladder**: R6 · reuses the `ask()` rule (`base.py:2000`) and `_sanitize_tool_data` (`abstract.py:5970`) · est. ~8 LOC

- Insert one guarded block before `ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")`.
- Create `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py` with the four M2 tests.

**NOT in scope**: extracting a shared method (would touch `ask()` — forbidden by spec §7);
`PandasAgent` streaming parity; the server envelope (TASK-6099).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | data-fill block in `ask_stream` |
| `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py` | CREATE | four M2 tests |

---

## Codebase Contract (Anti-Hallucination)

Re-verified against `15129dd7b9`.

### Verified Imports
```python
from parrot.models import AIMessage                    # verified: packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py:11
from parrot.models.responses import CompletionUsage    # verified: packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py:12
# ToolCall for building tool_calls in tests:
from parrot.models.basic import ToolCall               # verified: packages/ai-parrot/src/parrot/models/basic.py:23
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot:
    async def ask(...):
        if response.data is None and response.has_tools and return_sources:   # line 2000 — the rule to mirror (lines 2000-2006)
            for tool_call in reversed(response.tool_calls):
                if tool_call.result is not None and tool_call.error is None:
                    response.data = self._sanitize_tool_data(tool_call.result)
                    break
    async def ask_stream(...):                                                # line 2354 (has `return_sources` parameter)
        ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")   # line 2901

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    def _sanitize_tool_data(self, data: Any) -> Any:                          # line 5970

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage(BaseModel):
    data: Optional[Any]
    @property
    def has_tools(self) -> bool                                               # len(self.tool_calls) > 0

# packages/ai-parrot/src/parrot/models/basic.py
class ToolCall(BaseModel):                                                    # line 23
    result: Optional[Any] = None                                              # line 28
    error: Optional[str] = None                                               # line 29
```

### Does NOT Exist
- ~~a tool-result data fill in `ask_stream`~~ — this task adds it.
- ~~`BaseBot._fill_data_from_tools`~~ or any shared helper — do NOT create one.
- ~~`PandasAgent.ask_stream`~~ — PandasAgent overrides `ask()` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._sanitize_tool_data"
  ]
}
```

---

## Implementation Notes

- Copy the `ask()` block; do not refactor `ask()`.
- Never overwrite a `data` the agent already set (AC8).
- Tests follow the offline `AbstractClient` stub of `test_ask_stream_compaction_commit.py`, with a
  client whose final `AIMessage` carries `tool_calls`. Do not mock `ask_stream` itself — drive the
  real method (ARCHITECTURE Rule 6 spirit: the test must cross the join).

---

## Implementation Blueprint

### Steps (in order)
1. Insert the block above the output-pipeline call — *why*: spec fixes the insertion point so guardrails see the final message with data set.
2. Write the four tests by copying the client stub of `test_ask_stream_compaction_commit.py` — *why*: spec §4 fixture guidance.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_run_output_pipeline(ai_message, method="ask_stream")' packages/ai-parrot/src/parrot/bots/base.py)
# BEFORE — insert above `                    ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")` (verified: base.py:2901), same indentation
                    # FEAT-970: same tool-result data fill as ask() (base.py:2000), so a streamed
                    # turn carries data under the same rule as a non-streamed one.
                    if ai_message.data is None and ai_message.has_tools and return_sources:
                        for tool_call in reversed(ai_message.tool_calls):
                            if tool_call.result is not None and tool_call.error is None:
                                ai_message.data = self._sanitize_tool_data(tool_call.result)
                                break
```
**Why**: verbatim mirror of the `ask()` rule; confirm `return_sources` is the in-scope name inside
`ask_stream` at that point (it is a parameter of `ask_stream`, line 2354).

### `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py` (CREATE)
```python
"""FEAT-970 M2 — ask_stream fills AIMessage.data from the last successful tool result."""

from __future__ import annotations

import pytest

from parrot.models import AIMessage
from parrot.models.basic import ToolCall
from parrot.models.responses import CompletionUsage

# FILL IN: offline client stub + bot fixture, copied from test_ask_stream_compaction_commit.py, whose
#          final AIMessage carries the tool_calls each test needs


async def test_ask_stream_fills_data_from_last_tool_result() -> None:
    """Two successful tool calls, data=None -> data is the sanitized result of the last one (AC7)."""
    # FILL IN


async def test_ask_stream_keeps_existing_data() -> None:
    """data already set -> unchanged (AC8)."""
    # FILL IN


async def test_ask_stream_no_fill_without_return_sources() -> None:
    """return_sources=False -> data stays None (AC9)."""
    # FILL IN


async def test_ask_stream_skips_failed_tool_calls() -> None:
    """Last call has error -> previous successful call's result is used (AC7)."""
    # FILL IN
```

### FILL IN checklist
- [ ] client stub + fixture — bounded by spec §4 fixtures
- [ ] four test bodies — bounded by AC7–AC9; mutation: delete the block → tests 1 and 4 go RED

---

## Acceptance Criteria

- [ ] AC7, AC8, AC9 of the spec hold.
- [ ] `test_ask_stream_compaction_commit.py` still passes.
- [ ] `ruff check` clean on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py -q`

---

## Test Specification

See spec §4 (M2 rows) and the stub above.

---

## Agent Instructions

Standard: work in the feature worktree, verify the contract, implement from the blueprint, run the
Validation Commands, commit only the listed files, close with
`parrot sdd task close TASK-6100 agenttalk-stream-data verified`.

---

## Completion Note

Inserted the `ask()`-mirroring data-fill block before the output pipeline in `ask_stream`. Created test_ask_stream_data_fill.py (four spec tests + a no-tool-calls case). Mutation check (block disabled) turned 2 tests RED as expected. test_ask_stream_compaction_commit.py 2 passed; ruff clean. No deviations.
