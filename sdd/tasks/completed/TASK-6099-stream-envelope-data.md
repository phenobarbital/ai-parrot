# TASK-6099: Stream envelope carries `data` (M1)

**Feature**: FEAT-970 — AgentTalk streamed message carries `data`
**Spec**: `sdd/specs/agenttalk-stream-data.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 / §3 Module 1. The final `message` envelope of `AgentTalk._handle_stream_response` is built
inline with a fixed set of keys and has no `data`; the non-streaming response does carry
`"data": response.data`. This task adds a module-level helper `_stream_data_payload` and two
optional envelope keys (`data`, `data_omitted`), shared by both framings (SSE and
`chunked-aimessage`) because they write the same dict.

---

## Scope

**Ladder**: R7 · reuses `_handle_stream_response`, `json_encoder`, `pd`, `BaseModel` (already imported) · est. ~30 LOC

- Implement `_stream_data_payload(message) -> tuple[Any, Optional[str]]` next to `_sse_frame`.
- Call it in `_handle_stream_response` immediately before the `a2ui_envelope` block; set
  `envelope["data"]` when the payload is not `None`; set `envelope["data_omitted"]` and log one
  warning (agent name, turn id, `type(data).__name__` — NEVER the value) when a reason is returned.
- Extend `test_agenttalk_sse_stream.py`: `_message()` gains an optional `data` argument; add the six
  M1 tests of spec §4.

**NOT in scope**: `ask_stream` data fill (TASK-6100); wiki (TASK-6101); the non-streaming response;
size caps; guardrail scanning of `data`; typed error frames (FEAT-973).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_stream_data_payload` helper + call site in `_handle_stream_response` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `_message(data=None)` + six M1 tests |

---

## Codebase Contract (Anti-Hallucination)

Re-verified against `15129dd7b9` (dev, after FEAT-968/969 merged). Line numbers moved vs the spec
(spec said 147/3573/3432; now 149/3633/3492).

### Verified Imports
```python
import pandas as pd                                    # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:20
from pydantic import BaseModel, ValidationError        # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from datamodel.parsers.json import json_encoder        # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:22
# tests (already imported in test_agenttalk_sse_stream.py):
from parrot.models.basic import CompletionUsage        # verified: test_agenttalk_sse_stream.py:22
from parrot.models.responses import AIMessage          # verified: test_agenttalk_sse_stream.py:23
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _suggestions_payload(message: Any) -> Optional[list[dict[str, Any]]]:   # line 141 (pattern to copy)
def _sse_frame(event: str, data: Any) -> bytes:                              # line 149

class AgentTalk(SafeUploadMixin, BaseView):
    async def _handle_stream_response(self, bot, query, session_id, user_id, ..., agent_name="", ..., sse=False, **kwargs)  # line 3492
        # envelope dict built inline, then optional keys:
        a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)           # line 3633
        # then: _suggestions = _suggestions_payload(ai_message); then `if sse: ... _sse_frame("message", envelope)` else `b"\n\x00" + json_encoder(envelope)`

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage(BaseModel):
    data: Optional[Any] = Field(default=None, ...)
    turn_id  # present on the message (used in envelope metadata)

# tests: packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
class _Recorder: ...          # line 31
def _frames(recorder) -> list[tuple[str, dict]]:   # line 63
def _message() -> AIMessage:  # line 78
class _Bot: ...               # line 98
```

### Does NOT Exist
- ~~`_stream_data_payload`~~, ~~`data_omitted`~~ — this task adds them.
- ~~a `data` key in the stream envelope~~ — only the non-streaming response has it.
- ~~a builder method for the stream envelope~~ — the dict is built inline.
- ~~`AIMessage.to_stream_envelope()`~~ — does not exist.
- ~~`self.logger` on the module-level helper~~ — the helper is a pure function; log at the call site with `self.logger`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_sse_frame",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_suggestions_payload",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
  ]
}
```

---

## Implementation Notes

- Optional keys are added only when they have a value, exactly like `a2ui_envelope` / `suggestions`.
- A turn with `data=None` must produce byte-identical output to today (G5 / AC4): existing tests in
  `test_agenttalk_sse_stream.py` must pass unmodified (except `_message` gaining a defaulted arg).
- The payload is trial-encoded with `json_encoder`; any exception → `(None, "not_serializable")`.
  The helper never raises (catch `Exception`, not `BaseException`).
- Never log the value of `data` (AC6).

---

## Implementation Blueprint

### Steps (in order)
1. Add `_stream_data_payload` right after `_sse_frame` — *why*: spec fixes it as a module-level pure helper next to `_sse_frame`.
2. Insert the call immediately above the `a2ui_envelope = getattr(...)` line — *why*: the envelope dict exists there and both framings write it afterwards, giving SSE/chunked parity (AC1, AC2).
3. Give `_message()` an optional `data` kwarg and add the six tests — *why*: spec §4 reuses the existing doubles.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — helper)
```python
# occurrences: 1 (verified: grep -c 'def _sse_frame(event: str, data: Any) -> bytes:' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# AFTER — insert below the whole `_sse_frame` function (verified: agent.py:149-155), before `_SSE_PUMP_STOP_TIMEOUT`


def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:
    """Return ``(payload, omitted_reason)`` for the final stream envelope (FEAT-970).

    ``(None, None)`` when ``message.data`` is None. A DataFrame becomes a list of records and a
    Pydantic model its ``model_dump(mode="json")``; any other value is returned as is. The payload
    is trial-encoded with ``json_encoder``; when that raises, returns
    ``(None, "not_serializable")``. Never raises.
    """
    data = getattr(message, "data", None)
    if data is None:
        return None, None
    # FILL IN: normalize — pd.DataFrame -> data.to_dict(orient="records"); BaseModel -> data.model_dump(mode="json"); else as is (spec §2 table)
    # FILL IN: trial-encode with json_encoder(payload); on Exception return (None, "not_serializable") — bounded by G3/AC5 (never raises)
```
**Why this shape**: signature and docstring are fixed by the spec's Interface Skeleton. Conversions
happen inside the try too (a DataFrame with exotic dtypes may fail in `to_dict`).

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — call site)
```python
# occurrences: 1 (verified: grep -c 'a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# BEFORE — insert above `                a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)` (verified: agent.py:3633), same indentation
                # FEAT-970: carry AIMessage.data in the final envelope (both framings).
                _data_payload, _data_omitted = _stream_data_payload(ai_message)
                if _data_payload is not None:
                    envelope["data"] = _data_payload
                if _data_omitted is not None:
                    envelope["data_omitted"] = _data_omitted
                    self.logger.warning(
                        "AgentTalk stream: data of type %s for agent %s turn %s is not serializable; omitted",
                        type(getattr(ai_message, "data", None)).__name__,
                        agent_name,
                        getattr(ai_message, "turn_id", None),
                    )
```
**Why**: placed before the a2ui block so the envelope is complete before either framing writes it.
The log carries the type name only (AC6).

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _message() -> AIMessage:' packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py)
# REPLACE `def _message() -> AIMessage:` (line 78) with:
def _message(data: Any = None) -> AIMessage:
    # ...existing body, passing data=data to AIMessage(...)

# APPEND at end of file — tests named exactly as spec §4:
# test_stream_message_carries_data, test_stream_data_parity_between_framings,
# test_stream_data_dataframe_becomes_records, test_stream_data_model_becomes_json,
# test_stream_without_data_has_no_data_key, test_stream_unserializable_data_is_omitted
# FILL IN: test bodies — reuse _Recorder/_frames/_Bot and the existing `_stream` driver in this file; use caplog for AC6 (assert type name present, value repr absent)
```

### FILL IN checklist
- [ ] `_stream_data_payload` normalization + trial encode — bounded by spec §2 table, G3
- [ ] six tests — bounded by spec §4 / AC1–AC6; the unserializable test asserts `message` then `done` and no `error` frame

---

## Acceptance Criteria

- [ ] AC1–AC6 of the spec hold.
- [ ] Existing tests in `test_agenttalk_sse_stream.py`, `test_agent_a2ui_stream.py`, `test_stream_tool_events.py` pass unmodified.
- [ ] `ruff check` clean on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py -q`

---

## Test Specification

See spec §4 (M1 rows). Mutation check: remove the call site → the four "carries data" tests go RED;
make the helper always return `(payload, None)` → the unserializable test goes RED.

---

## Agent Instructions

Standard: work in the feature worktree, verify the contract, implement from the blueprint, run the
Validation Commands, commit only the listed files, close with
`parrot sdd task close TASK-6099 agenttalk-stream-data verified`.

---

## Completion Note

Implemented `_stream_data_payload` next to `_sse_frame` and the call site before the `a2ui_envelope` block in `_handle_stream_response`. Added `_message(data=None)` and six M1 tests (plus a parametrized chunked variant of the no-data case). Validation: test_agenttalk_sse_stream.py 73 passed; test_agent_a2ui_stream.py 5 passed; test_stream_tool_events.py 3 passed; ruff clean. Implemented directly (no coder seats). No deviations.
