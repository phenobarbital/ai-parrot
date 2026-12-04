---
type: feature
base_branch: dev
projects: [ai-parrot-server, ai-parrot]
tags: [agenttalk, sse, streaming, structured-data]
e2e:
  policy: none
  reason: A key added to the final stream envelope and one data-fill rule in ask_stream; covered by deterministic unit tests that drive the real handler method and the real ask_stream with stub bots and clients. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/server/agenttalk-streaming.md]
  api_modules: []
---

# Feature Specification: AgentTalk streamed message carries `data`

**Feature ID**: FEAT-970
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: draft
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

An agent turn can return structured data next to its text: `AIMessage.data` holds the rows of a
`PandasAgent` answer, a query result, or any result object an agent subclass builds. The frontend
uses it to re-think the presentation (table, chart, another layout) or to export it.

The non-streaming AgentTalk response includes it (`"data": response.data`). The streamed response
does not: the final `message` envelope of both stream framings (Server-Sent Events and
`chunked-aimessage`) is built with a fixed set of keys and has no `data`. A client that streams a
turn gets the text and loses the data; to get the data it must give up streaming.

There is a second gap behind the first. `BaseBot.ask()` fills `data` from the last successful tool
result when the model did not set it. `BaseBot.ask_stream()` has no such step, so on a streamed
turn `data` is usually empty even when a tool produced a result.

### Goals

- **G1** — The final stream envelope carries `data` whenever the turn's `AIMessage.data` is set, in
  both framings (SSE `message` event and `chunked-aimessage` envelope).
- **G2** — The value is JSON-ready: a DataFrame becomes a list of records and a Pydantic model
  becomes its JSON dump, as an agent subclass's result object needs.
- **G3** — A value that cannot be serialized never breaks a turn whose text was already streamed:
  the envelope is sent without `data` and says so.
- **G4** — A streamed turn fills `data` from the last successful tool result under the same rule
  as a non-streamed turn.
- **G5** — A turn with no data produces exactly the bytes it produces today.

### Non-Goals (explicitly out of scope)

- Changing `output` in the stream envelope. It stays the text
  (`ai_message.response or str(ai_message.output)`).
- Changing the non-streaming JSON response.
- New SSE events, or changes to `chunk`, `tool_event`, `auth_required`, `suggestions`, `done`.
- Guardrail scanning of `data`. Output guardrails scan text; `data` is not scanned in the
  non-streaming path either.
- Deferred: typed `error` frames (a stable error code and fields instead of the fixed
  `"Internal streaming error"`) — build when an agent needs to report a domain error after the
  stream opened (Q2).
- Deferred: `response`, `output_mode` and `code` in the stream envelope (the other keys the
  non-streaming response has) — build when a streaming client needs one of them.
- Deferred: `PandasAgent` streaming parity (its `ask()` builds `data` in its own post-processing
  and it has no `ask_stream` of its own) — build when PandasAgent turns are streamed in a product.
- Deferred: a size cap on `data` in a stream frame — build when a deployment shows frames large
  enough to hurt a proxy or a client; the non-streaming response has no cap either.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:b101acd938e440832ef26ca7ac291dfb3646dedce7d4cf01b0be6b8601270a69 evaluation_digest=sha256:c650f35a09ecd7281ce2f7e5f4eceadcddf5f511e2578bf617661afe9e4d0bdb rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Two small changes, one per package.

**Server (`AgentTalk._handle_stream_response`).** After the envelope dict is built and before it is
written, the handler asks a new module-level helper for the data payload of the final message:

| `AIMessage.data` | Envelope |
|---|---|
| `None` | unchanged — no `data` key (G5) |
| `pandas.DataFrame` | `data` = `df.to_dict(orient="records")` |
| Pydantic `BaseModel` | `data` = `model.model_dump(mode="json")` |
| anything else `json_encoder` can encode | `data` = the value as is |
| a value `json_encoder` cannot encode | no `data` key; `data_omitted: "not_serializable"`; a warning is logged with the type name |

The envelope is one dict used by both framings, so SSE and `chunked-aimessage` get the same keys.
`data` and `data_omitted` are optional keys, like `a2ui_envelope` and `suggestions` already are.

**Core (`BaseBot.ask_stream`).** Just before the OUTPUT guardrail pipeline runs on the final
`AIMessage`, apply the rule `ask()` already has: when `data` is `None`, the turn used tools and
`return_sources` is true, set `data` to the sanitized result of the last tool call that has a
result and no error.

An agent subclass that builds its own result object sets `ai_message.data` itself (before or after
calling `super().ask_stream`); the rule above never overwrites a value that is already set.

### Component Diagram

```
BaseBot.ask_stream ── final AIMessage (data filled from last tool result when empty)
        │
        ▼
AgentTalk._handle_stream_response
        │  envelope = {input, output, metadata, sources, tool_calls, ...}
        ├─ _stream_data_payload(ai_message) ─→ (payload, omitted_reason)
        │        envelope["data"] = payload            (when payload is not None)
        │        envelope["data_omitted"] = reason     (when reason is not None)
        ├─ sse=True  → event: message
        └─ sse=False → \n\x00 + envelope
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AgentTalk._handle_stream_response` | modified | two optional keys added to the envelope |
| `json_encoder` | uses | trial encoding decides whether the value can be sent |
| `BaseBot.ask_stream` | modified | data fill before the output pipeline |
| `AbstractBot._sanitize_tool_data` | uses | same sanitizer `ask()` uses |
| `AgentVoiceTalk` | inherits | reuses the same stream path; gets the keys with no change |

### Data Models

Stream envelope, keys added by this feature (both optional):

```python
{
    # ... existing keys: input, output, metadata, sources, tool_calls,
    #     a2ui_envelope (optional), suggestions (optional)
    "data": Any,                # JSON-ready value of AIMessage.data; absent when there is none
    "data_omitted": "not_serializable",   # present only when data existed and could not be sent
}
```

### New Public Interfaces

No new public class or function. The wire contract gains the two optional envelope keys above.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Stream envelope data | R7 | `_handle_stream_response` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3432`; `json_encoder` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:22`; `pd`, `BaseModel` already imported — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:20`. Nothing puts data in the stream envelope: Does NOT Exist `_stream_data_payload` (query: `grep -n "_stream_data_payload\|data_omitted" packages/ai-parrot-server/src/parrot/handlers/agent.py`) | G1, G2, G3, G5, AC1–AC6 | 1 module-level function, 1 call site | ~30 |
| M2: Streamed data fill | R6 | the `ask()` rule — verified: `packages/ai-parrot/src/parrot/bots/base.py:2000`; `_sanitize_tool_data` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:5671` | G4, AC7–AC9 | one guarded block | ~8 |
| M3: Documentation | R6 | `wiki/server/agenttalk-streaming.md` exists — verified: `wiki/server/agenttalk-streaming.md:85` | §10 | two list entries, one paragraph | ~0 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 1 · deferred 4 · est. new LOC ~38

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Stream envelope data | yes | Helper signature, the five-row mapping in §2, key names and insertion point fixed | — |
| M2: Streamed data fill | yes | Condition and insertion point fixed; the block mirrors `base.py:2000` | — |
| M3: Documentation | yes | Page and required content fixed in §10 | — |

### Module 1: Stream envelope data
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: normalize `AIMessage.data` to a JSON-ready value and add it to the final
  stream envelope; omit it, with a marker, when it cannot be encoded.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies; new function next to _sse_frame:147)
  def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:
      """Return ``(payload, omitted_reason)`` for the final stream envelope (FEAT-970).

      ``(None, None)`` when ``message.data`` is None. A DataFrame becomes a list of records and a
      Pydantic model its ``model_dump(mode="json")``; any other value is returned as is. The payload
      is trial-encoded with ``json_encoder``; when that raises, returns
      ``(None, "not_serializable")``. Never raises.
      """
  ```
  In `_handle_stream_response`, immediately before the `a2ui_envelope` block (`agent.py:3573`):
  call the helper; set `envelope["data"]` when the payload is not `None`; set
  `envelope["data_omitted"]` and log one warning (agent name, turn id, `type(data).__name__` — never
  the value) when a reason is returned.

### Module 2: Streamed data fill
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: give a streamed turn the same tool-result data fill as a non-streamed turn.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**: no new symbol. Immediately before
  `ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")` (`base.py:2901`):
  when `ai_message.data is None and ai_message.has_tools and return_sources`, walk
  `ai_message.tool_calls` in reverse and set `ai_message.data = self._sanitize_tool_data(tool_call.result)`
  for the first call with `result is not None and error is None`.

### Module 3: Documentation
- **Path**: `wiki/server/agenttalk-streaming.md`
- **Responsibility**: document the two optional keys and the fill rule (§10).
- **Depends on**: M1, M2.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_stream_message_carries_data` | M1 | a final message with `data={"rows": [1, 2]}` yields `message.data == {"rows": [1, 2]}` in SSE |
| `test_stream_data_parity_between_framings` | M1 | the SSE `message` and the chunked envelope are equal, `data` included |
| `test_stream_data_dataframe_becomes_records` | M1 | a DataFrame `data` arrives as a list of row dicts |
| `test_stream_data_model_becomes_json` | M1 | a Pydantic model `data` arrives as its JSON dump (a date field is a string) |
| `test_stream_without_data_has_no_data_key` | M1 | `data=None` → neither `data` nor `data_omitted` in the envelope |
| `test_stream_unserializable_data_is_omitted` | M1 | a value `json_encoder` rejects → no `data`, `data_omitted == "not_serializable"`, `chunk`s, `message` and `done` still sent, one warning logged without the value |
| `test_ask_stream_fills_data_from_last_tool_result` | M2 | final message with two tool calls and `data=None` → `data` is the sanitized result of the last successful one |
| `test_ask_stream_keeps_existing_data` | M2 | `data` already set → unchanged |
| `test_ask_stream_no_fill_without_return_sources` | M2 | `return_sources=False` → `data` stays `None` |
| `test_ask_stream_skips_failed_tool_calls` | M2 | last call has `error` → the previous successful call's result is used |

### Integration Tests

None. The unit tests drive the real `_handle_stream_response` and the real `ask_stream`.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py
- packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py
- packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py
- packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py
markers: none

### Test Data / Fixtures

- M1 tests extend `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` and reuse
  its `_Recorder`, `_frames`, `_message`, `_Bot` and `_stream` doubles; `_message()` gains an
  optional `data` argument.
- M2 tests live in a new `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py` and follow
  the offline `AbstractClient` stub of `test_ask_stream_compaction_commit.py`, with a client whose
  final `AIMessage` carries `tool_calls`.

---

## 5. Acceptance Criteria

- [ ] **AC1** — A streamed turn whose final message has `data` delivers it under `data` in the SSE
      `message` event.
- [ ] **AC2** — The same turn in `chunked-aimessage` framing delivers the same `data` in its envelope.
- [ ] **AC3** — A DataFrame arrives as a list of records; a Pydantic model as its JSON dump.
- [ ] **AC4** — A turn with `data=None` produces an envelope with no `data` and no `data_omitted`
      key; the existing tests of `test_agenttalk_sse_stream.py` pass unmodified.
- [ ] **AC5** — A value that cannot be encoded produces a complete stream (`message`, then `done`)
      with `data_omitted: "not_serializable"` and no `error` frame.
- [ ] **AC6** — The warning logged for AC5 contains the type name and never the value.
- [ ] **AC7** — `ask_stream` sets `data` from the last tool call with a result and no error when
      `data` is `None`, tools ran and `return_sources` is true.
- [ ] **AC8** — `ask_stream` never replaces a `data` that is already set.
- [ ] **AC9** — With `return_sources=False`, or with no tool call, `data` stays `None`.
- [ ] **AC10** — The tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] **AC11** — `wiki/server/agenttalk-streaming.md` documents both keys (`parrot sdd techwiki check`).
- [ ] **AC12** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `91e597ad15` (`dev`, 2026-12-04). `handlers/agent.py` changes often and FEAT-969
> will modify it; `/sdd-task` MUST re-run every anchor.

### Verified Imports

```python
import pandas as pd                                    # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:20
from pydantic import BaseModel, ValidationError        # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from datamodel.parsers.json import json_encoder        # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:22
from parrot.models import AIMessage                    # verified: packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py:11
from parrot.models.responses import CompletionUsage    # verified: packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py:12
```

### Existing Class Signatures

```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _suggestions_payload(message: Any) -> Optional[list[dict[str, Any]]]:   # line 139
def _sse_frame(event: str, data: Any) -> bytes:                              # line 147

class AgentTalk(SafeUploadMixin, BaseView):
    async def _handle_stream_response(self, bot, query, session_id, user_id, search_type, return_sources,
        use_vector_context, use_conversation_history, output_mode, format_kwargs, llm, agent_name="",
        client_message_id=None, avatar_bifurcate=False, suggestions_trailer=False, tenant=None,
        sse=False, **kwargs) -> web.StreamResponse:                          # line 3432
        # envelope dict built inline; optional keys added after it:
        a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)           # line 3573
    # non-streaming response, for reference only (NOT modified):
    #   "data": response.data,                                               # line 3746

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage(BaseModel):                                                  # line 94
    data: Optional[Any] = Field(default=None, ...)                           # line 101
    @property
    def has_tools(self) -> bool:                                             # line 283  (len(self.tool_calls) > 0)

# packages/ai-parrot/src/parrot/models/basic.py
class ToolCall(BaseModel):                                                   # line 23
    result: Optional[Any] = None                                             # line 28
    error: Optional[str] = None                                              # line 29

# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot:
    async def ask(...):
        if response.data is None and response.has_tools and return_sources:  # line 2000 (the rule M2 mirrors)
    async def ask_stream(...):                                               # line 2354 (has a return_sources parameter)
        ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")   # line 2901

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    def _sanitize_tool_data(self, data: Any) -> Any:                         # line 5671
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_stream_data_payload` | `AgentTalk._handle_stream_response` | called before the `a2ui_envelope` block | `handlers/agent.py:3573` |
| data fill block | `BaseBot.ask_stream` | inserted before the output pipeline call | `bots/base.py:2901` |
| data fill block | `AbstractBot._sanitize_tool_data` | method call | `bots/abstract.py:5671` |

### Does NOT Exist (Anti-Hallucination)

- ~~`_stream_data_payload`~~, ~~`data_omitted`~~ — not in the codebase; this feature adds them.
- ~~a `data` key in the stream envelope~~ — only the non-streaming response has it (`agent.py:3746`, `agent.py:4044`).
- ~~a tool-result data fill in `ask_stream`~~ — `grep -n "\.data = " packages/ai-parrot/src/parrot/bots/base.py`
  hits only lines inside `ask()` and earlier methods.
- ~~a builder method for the stream envelope~~ — the dict is built inline in `_handle_stream_response`.
- ~~`PandasAgent.ask_stream`~~ — `PandasAgent` overrides `ask()` only (`bots/data.py:2028`).
- ~~`AIMessage.to_stream_envelope()`~~ or any serializer on the model for the stream — does not exist.

### Edit Sites (Blueprint Anchors)

Verified against: `91e597ad15`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `def _sse_frame(event: str, data: Any) -> bytes:` | `agent.py:147` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)` | `agent.py:3573` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                    ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")` | `base.py:2901` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `def _message() -> AIMessage:` | `test_agenttalk_sse_stream.py:78` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py` | CREATE | — | — | — |
| `wiki/server/agenttalk-streaming.md` | MODIFY | ``   - `a2ui_envelope` (object, optional)`` | `agenttalk-streaming.md:85` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Optional envelope keys are added after the dict is built and only when they have a value, as
  `a2ui_envelope` and `suggestions` are.
- Module-level pure helpers next to `_sse_frame` / `_suggestions_payload`.
- The data fill in `ask_stream` copies the `ask()` block; do not extract a shared method (it would
  touch `ask()`, which is out of scope).
- Log with `self.logger`; never log the data value.

### Known Risks / Gotchas

- **`data` is not scanned by output guardrails.** This is already true of the non-streaming
  response. Tool outputs also already travel in `tool_calls[].output` of the stream envelope, so M2
  exposes nothing new. An agent that must not expose a tool result sets `return_sources=False` or
  sets `data` itself.
- **Frame size.** A large `data` makes one large SSE frame. `json_encoder` emits a single line, so
  the frame stays valid; proxies with small buffers may still struggle. No cap in this feature
  (Non-Goals).
- **Existing clients.** A client that rejects unknown envelope keys would break on turns that carry
  data. Keys are added only when data exists; the documented clients ignore unknown keys.
- **FEAT-969 touches the same handler** (`_run_agent_request`), not `_handle_stream_response`; a
  textual conflict is unlikely, a rebase is still needed.
- **Agents that override `ask_stream`** without calling `super()` do not get M2; they set `data`
  themselves.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | the payload is encoded twice (trial encode, then inside the envelope) | negligible for small results; doubles encode time for large ones | profiling shows envelope encoding on large `data` matters |

---

## Decisions

```yaml
schema_version: 1
document_id: agenttalk-stream-data
entries:
  - id: stream-envelope-carries-data
    statement: The final envelope of an AgentTalk stream carries the turn's AIMessage.data under the optional key data, in both stream framings, whenever it is set and JSON-encodable.
    relation: requires
    about: [server]
    targets: ["file:packages/ai-parrot-server/src/parrot/handlers/agent.py"]
    contradicts: []
    supersedes: []
    rationale: The frontend uses the structured result to re-think the presentation or export it; without it a client must choose between streaming and data.
    rejected_alternatives: ["a separate data SSE event", "carry the result only in tool_calls output", "always-present data key with null"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec.
- **Module dependency graph**: M1 and M2 have no edge between them and can run concurrently;
  M3 → M1, M2.
- **Shared files**: `handlers/agent.py` only by M1; `bots/base.py` only by M2.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none must merge first. FEAT-969 (approved) modifies
  `handlers/agent.py` in a different method; rebase M1 on the current `dev` before starting it.

---

## Consequences

<!-- decision-audit: input_digest=sha256:b101acd938e440832ef26ca7ac291dfb3646dedce7d4cf01b0be6b8601270a69 evaluation_digest=sha256:c650f35a09ecd7281ce2f7e5f4eceadcddf5f511e2578bf617661afe9e4d0bdb rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: agenttalk, sse, streaming, structured-data
- Targets resolved: 1/1
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "agenttalk",
      "sse",
      "streaming",
      "structured-data"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:c650f35a09ecd7281ce2f7e5f4eceadcddf5f511e2578bf617661afe9e4d0bdb",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:b101acd938e440832ef26ca7ac291dfb3646dedce7d4cf01b0be6b8601270a69",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b5082750b82f895ae2ab2bc74112acad354c90a97af243a42c206148336fbba5",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] **Q1** — `data` is omitted when the turn has none, like the other optional envelope keys, so
  existing turns keep their exact bytes. The non-streaming response always sends `"data": null`.
  Should the stream do the same? Default in this spec: omit. — *Owner: Jesus Lara*
- [ ] **Q2** — Typed `error` frames are deferred. navigator-report-builder's design turn reports
  domain errors (timeout, version conflict) after the stream opened and today gets only the generic
  frame. Should that be a follow-up spec now? — *Owner: Jesus Lara*
- [ ] **Q3** — Should M2 (tool-result data fill in `ask_stream`) stay in this spec, or is `data` on
  streamed turns only what an agent sets explicitly? Default in this spec: keep M2, for parity with
  `ask()`. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document and no intake run; the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/agenttalk-streaming.md` — update: add `data` (any JSON value, optional) and
    `data_omitted` (string, optional) to the envelope key list of the chunked body grammar and to
    the SSE `message` row; one paragraph on where `data` comes from (the agent sets it, or the last
    successful tool result when `return_sources` is true), the DataFrame and model conversions, and
    that it is not scanned by guardrails.
- **API modules**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
