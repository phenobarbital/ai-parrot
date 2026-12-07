# TASK-5998: SSE framing of the AgentTalk stream path (M1)

**Feature**: FEAT-952 — Server-Sent Events framing for AgentTalk HTTP streaming
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

AgentTalk streams only as chunked `text/plain` with a private NUL grammar
(`X-Parrot-Stream: chunked-aimessage`). This task adds the second framing — Server-Sent Events —
inside the existing `AgentTalk._handle_stream_response` loop, behind a new keyword-only `sse`
flag. Same `bot.ask_stream` loop, same envelope dict, same avatar feed and bifurcation side
effects; only the bytes written differ. Implements spec §2 (Overview: response headers, frame
grammar, turn id, errors) and §3 Module 1. The request-side selector (`stream_format` /
`Accept`) is TASK-5999; real-time `tool_event` frames are TASK-6000.

---

## Scope

**Ladder**: R7 · reuses `AgentTalk._handle_stream_response` loop/envelope/side effects (`handlers/agent.py:2856`), trailer dicts (`:2812`, `:2831`), `json_encoder` (`:21`) · est. 45 LOC

- Add the module-level function `_sse_frame(event, data) -> bytes`.
- Add keyword-only `sse: bool = False` to `_write_auth_required_trailer` and
  `_write_suggestions_trailer`; with `sse=True` they write `_sse_frame("auth_required" | "suggestions", trailer)`
  with the same `trailer` dict.
- Add `sse: bool = False` (named, before `**kwargs`) to `_handle_stream_response`. With `sse=True`:
  SSE headers; turn id `client_message_id or str(uuid.uuid4())` passed to `ask_stream`;
  `chunk` frames; `message` frame (the same envelope dict); trailers in SSE form; a final
  `done` frame; on failure one generic `error` frame and no `done`.
- Leave every byte of the `sse=False` path exactly as today.
- Create `test_agenttalk_sse_stream.py` with the eight M1 unit tests of spec §4.

**NOT in scope**: reading `stream_format` / `Accept` in `post` and passing `sse=` (TASK-5999);
`tool_event` frames, lifecycle subscriptions, `turn_scope` (TASK-6000); the wiki page (TASK-6001);
`handlers/stream.py` (never edited); keep-alives, `id:`/`retry:` fields, a `paused` event (deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_sse_frame`; `sse` on the two trailer writers and `_handle_stream_response` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | CREATE | M1 unit tests + shared recorder / frame-parser helpers |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` at `b7f35c6779` (`handlers/` unchanged since the spec's `34cc8ecb4d`).
Line numbers are positions at that commit.

### Verified Imports
```python
# All already imported in handlers/agent.py — add NOTHING for this task.
import contextlib                                                 # verified: handlers/agent.py:9
from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING   # verified: handlers/agent.py:11
import uuid                                                       # verified: handlers/agent.py:16
import asyncio                                                    # verified: handlers/agent.py:17
from aiohttp import web                                           # verified: handlers/agent.py:18
from datamodel.parsers.json import json_encoder  # noqa  pylint: disable=E0611   # verified: handlers/agent.py:21
from navconfig.logging import logging                             # verified: handlers/agent.py:23
from ..models.responses import AIMessage, AgentResponse           # verified: handlers/agent.py:41

# Tests
from parrot.handlers.agent import AgentTalk, _sse_frame           # _sse_frame created by THIS task
from parrot.models.responses import AIMessage                     # verified: tests/handlers/test_suggestions_trailer.py:24
from parrot.models.basic import CompletionUsage                   # verified: tests/handlers/test_suggestions_trailer.py:23
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _suggestions_payload(message: Any) -> Optional[list[dict[str, Any]]]:          # line 120
def _auth_required_from(pending: List[AuthRequiredPayload]) -> Optional[AuthRequiredPayload]:  # line 128
class AgentTalk(SafeUploadMixin, BaseView):                                         # line 139  (NOT `AgentTalk(BaseView)` as spec §3 says)
    async def _write_auth_required_trailer(self, stream_resp: web.StreamResponse, ai_message: AIMessage) -> None:  # line 2812
        #   trailer = {"auth_required": ..., "turn_id": ..., "retry_safe": ...}        # lines 2818-2822
        #   await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))  # line 2824 (inside try)
    async def _write_suggestions_trailer(self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage) -> None:  # line 2831
        #   trailer = {"suggestions": payload, "turn_id": ...}                          # line 2852
        #   await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))  # line 2853
    async def _handle_stream_response(self, bot, query, session_id, user_id, search_type, return_sources,
            use_vector_context, use_conversation_history, output_mode, format_kwargs, llm, agent_name="",
            client_message_id=None, avatar_bifurcate=False, suggestions_trailer=False, tenant=None,
            **kwargs) -> web.StreamResponse:                                         # line 2856
        #   stream_headers = {... "X-Parrot-Stream": "chunked-aimessage", ...}       # lines 2891-2898 (literal pinned by a test)
        #   if suggestions_trailer: stream_headers["X-Parrot-Stream"] = "chunked-aimessage+suggestions"  # 2899-2901
        #   avatar_speaker = await self._maybe_start_avatar_speaker(session_id)      # line 2910
        #   async for chunk in bot.ask_stream(..., turn_id=client_message_id, ...):  # lines 2912-2926
        #   await stream_resp.write(chunk.encode("utf-8"))                           # line 2930
        #   envelope = {...}                                                         # lines 2938-2982
        #   separator = b"\n\x00"                                                    # line 2983 (literal pinned by a test)
        #   await self._write_auth_required_trailer(stream_resp, ai_message)         # line 2986
        #   if suggestions_trailer: await self._write_suggestions_trailer(stream_resp, bot, ai_message)  # 2987-2988
        #   self._detach_avatar_finish(avatar_speaker, agent_name, session_id); avatar_speaker = None     # 3006-3007
        #   except asyncio.CancelledError: ...                                       # line 3009
        #   except Exception as e: error_payload = json_encoder({"error": str(e)})   # lines 3012-3016
        #   finally: avatar_speaker.aclose(); await stream_resp.write_eof()          # lines 3017-3020

# packages/ai-parrot/src/parrot/bots/base.py
#   ask_stream mints a turn id when given none:
#   turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())                   # line 2317 (inside ask_stream at 2252; spec's ":1491" is in ask())

# Test harness to copy (do NOT import from another test module):
# packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py
class _Recorder: ...                    # line 37 — fake StreamResponse recording headers + every write
async def _run(monkeypatch, bot, *, trailer): ...   # line 96 — SimpleNamespace handler; trailer writers bound with types.MethodType
```

### Does NOT Exist
- ~~`_sse_frame`, `stream_format`, `_resolve_stream_format`, `_sse_tool_events`~~ — none exists yet (grep at `b7f35c6779`: 0 hits in `handlers/agent.py`)
- ~~`text/event-stream` in `handlers/agent.py`~~ — 0 hits; there is no SSE branch today
- ~~a module-level `logger` in `handlers/agent.py`~~ — none; methods use `self.logger`
- ~~`aiohttp_sse`, `sse_response`, `EventSourceResponse`~~ — no server-side SSE library; do not add one
- ~~`parrot/handlers/sse.py` or any shared SSE module~~ — does not exist; do not create one
- ~~`_drain` from `handlers/stream.py` for AgentTalk~~ — writes unnamed `data:` frames; do not import it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_suggestions_payload",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._write_auth_required_trailer",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._write_suggestions_trailer",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Chunked bytes are frozen.** `tests/handlers/test_agent_a2ui_stream.py:30-31` reads `agent.py` as
  text and requires the literals `"X-Parrot-Stream": "chunked-aimessage"` and `separator = b"\n\x00"`.
  Keep both lines verbatim (indentation may change). `test_suggestions_trailer.py` and
  `tests/unit/test_agenttalk_auth_required_stream.py` must pass unedited.
- **Chunked path calls nothing new.** `test_suggestions_trailer.py:_run` drives
  `_handle_stream_response` on a `SimpleNamespace` with only a few bound methods. Every new call must be
  a module-level function and sit behind `if sse` — never a new `self.<method>`.
- **One frame, one write.** Build each SSE frame completely and pass it to a single
  `stream_resp.write()` call — TASK-6000 adds a second writer task on the same response.
- `sse` is a named parameter so it is never forwarded to the bot through `**kwargs`.
- The `error` frame carries the fixed text `"Internal streaming error"` and the turn id; the
  exception goes only to `self.logger.error`.
- No new dependency, no new file besides the test file, no new public symbol (AC17).

### References in Codebase
- `handlers/stream.py:114-187` — `StreamHandler.stream_sse`, the other SSE producer (unnamed frames; read only).
- `tests/handlers/test_suggestions_trailer.py:37-125` — recorder + handler harness to copy.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_sse_frame` above `def _auth_required_from(` — *why*: module level keeps the chunked test harness (no `self`) working, and it sits next to the other stream helper `_suggestions_payload`.
2. Add `*, sse: bool = False` to both trailer writers and pick the bytes with one conditional expression — *why*: keyword-only keeps the existing positional calls and tests valid.
3. Add `sse: bool = False` to `_handle_stream_response` and extend its docstring — *why*: named, so `**kwargs` never carries it to the bot.
4. Override the headers for SSE after the `suggestions_trailer` override — *why*: the pinned literal must stay in the dict, and `suggestions_trailer` must not change the header in SSE mode.
5. Compute `stream_turn_id` before `try:` and pass it as `turn_id=` — *why*: the `error` frame (in `except`) and TASK-6000's tool-event scope need it; in chunked mode it is exactly `client_message_id`.
6. Branch the chunk, envelope, trailer and error writes on `sse`; write `done` as the last statement of the `try` block — *why*: any earlier exception must produce `error`, never `done` + `error`.
7. Create the test file and fill the eight test bodies — *why*: spec §4 M1 rows; each maps to an AC.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Block A — new module-level function.
```python
# occurrences: 1 (verified: grep -c 'def _auth_required_from(' handlers/agent.py)
# BEFORE — insert above `def _auth_required_from(` (verified: handlers/agent.py:128), after `_suggestions_payload`
def _sse_frame(event: str, data: Any) -> bytes:
    """Return one Server-Sent Events frame: ``event: <event>\\ndata: <json>\\n\\n`` as UTF-8 bytes.

    ``data`` is serialized with ``json_encoder``, which emits a single line, so a newline inside a
    text chunk can never split the frame (FEAT-952).
    """
    return f"event: {event}\ndata: {json_encoder(data)}\n\n".encode("utf-8")
```
**Why**: spec §3 M1 skeleton, verbatim name and signature.

Block B — trailer writers.
```python
# occurrences: 1 (verified: grep -c 'async def _write_auth_required_trailer(self, stream_resp: web.StreamResponse, ai_message: AIMessage) -> None:' handlers/agent.py)
# REPLACE the signature line at handlers/agent.py:2812 with:
    async def _write_auth_required_trailer(
        self, stream_resp: web.StreamResponse, ai_message: AIMessage, *, sse: bool = False
    ) -> None:
        # FILL IN: extend the one-line docstring — sse=False writes ``\n\x00`` + JSON (unchanged bytes);
        #   sse=True writes _sse_frame("auth_required", trailer). Best-effort in both modes.
# REPLACE `await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))` at :2824 (2 occurrences —
#   this one is the one inside `try:` with 12-space indentation, right after `"retry_safe": bool(retry_safe),` / `}` / `try:`) with:
            frame = _sse_frame("auth_required", trailer) if sse else b"\n\x00" + json_encoder(trailer).encode("utf-8")
            await stream_resp.write(frame)

# occurrences: 1 (verified: grep -c 'async def _write_suggestions_trailer(' handlers/agent.py)
# REPLACE `self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage` (line 2832) with:
        self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage, *, sse: bool = False
# FILL IN: add one docstring sentence: sse=True writes _sse_frame("suggestions", trailer) with the same dict.
# REPLACE the write at :2853 (the occurrence right after `trailer = {"suggestions": payload, ...}`) with:
        frame = _sse_frame("suggestions", trailer) if sse else b"\n\x00" + json_encoder(trailer).encode("utf-8")
        await stream_resp.write(frame)
```
**Why**: same `trailer` dicts in both modes (AC9); the `drain()` and exception handling around them stay.

Block C — `_handle_stream_response` signature, headers, turn id.
```python
# occurrences: 1 (verified: grep -c 'suggestions_trailer: bool = False,' handlers/agent.py) — line 2872
# AFTER `tenant: Optional[str] = None,` that follows it (line 2873; that text occurs 2× — use the one directly below line 2872), insert:
        sse: bool = False,
# FILL IN: rewrite the docstring opener "Stream bot response via HTTP chunked transfer encoding." to the spec §3 M1
#   skeleton docstring (sse=False: unchanged chunked-aimessage contract; sse=True: text/event-stream, frame order,
#   generic error frame, turn id rule). Keep the avatar_bifurcate paragraph.

# occurrences: 1 (verified: grep -c 'stream_headers["X-Parrot-Stream"] = "chunked-aimessage+suggestions"' handlers/agent.py)
# AFTER — insert below that line (verified: handlers/agent.py:2901), at the indentation of `if suggestions_trailer:`
        if sse:
            # FEAT-952: opt-in SSE framing — the chunked literal above stays the public default.
            stream_headers.pop("Transfer-Encoding", None)
            stream_headers["Content-Type"] = "text/event-stream"
            stream_headers["X-Parrot-Stream"] = "sse"

# occurrences: 1 (verified: grep -c 'avatar_speaker = await self._maybe_start_avatar_speaker(session_id)' handlers/agent.py)
# AFTER — insert below that line (verified: handlers/agent.py:2910), before `try:`
        # FEAT-952: SSE needs a turn id for the error frame and the tool-event scope; chunked keeps the client's value.
        stream_turn_id = (client_message_id or str(uuid.uuid4())) if sse else client_message_id
# In the ask_stream call, REPLACE `turn_id=client_message_id,` with `turn_id=stream_turn_id,`
#   occurrences of `turn_id=client_message_id,`: 5 — disambiguate: the one at line 2921, between
#   `output_mode=output_mode,` and `llm=llm,` inside `async for chunk in bot.ask_stream(`.
#   Do NOT touch line 2996 (bifurcation) or 2064 / 3241 / 3267.
```
**Why**: AC2 headers; spec "Turn id" paragraph (`bots/base.py:2317` mints a uuid itself when given none, so the bot sees the same kind of value).

Block D — chunk, envelope, trailers, done, error.
```python
# occurrences: 1 (verified: grep -c 'await stream_resp.write(chunk.encode("utf-8"))' handlers/agent.py) — line 2930
# REPLACE that line with:
                    if sse:
                        await stream_resp.write(_sse_frame("chunk", {"text": chunk}))
                    else:
                        await stream_resp.write(chunk.encode("utf-8"))

# occurrences: 1 (verified: grep -c 'separator = b"\n\x00"' handlers/agent.py) — lines 2983-2988
# REPLACE the two lines `separator = b"\n\x00"` / `await stream_resp.write(separator + json_encoder(envelope)...)` with:
                if sse:
                    await stream_resp.write(_sse_frame("message", envelope))
                else:
                    separator = b"\n\x00"
                    await stream_resp.write(separator + json_encoder(envelope).encode("utf-8"))
# keep `await stream_resp.drain()`, then pass the flag on to both trailer calls:
                await self._write_auth_required_trailer(stream_resp, ai_message, sse=sse)
                if suggestions_trailer:
                    await self._write_suggestions_trailer(stream_resp, bot, ai_message, sse=sse)

# occurrences: 1 (verified: grep -c 'self._detach_avatar_finish(avatar_speaker, agent_name, session_id)' handlers/agent.py)
# AFTER the `if avatar_speaker is not None:` block that holds it (ends with `avatar_speaker = None`, line 3007),
#   at the indentation of that `if` (last statement of the try block):
            if sse:
                await stream_resp.write(_sse_frame("done", {}))
                await stream_resp.drain()

# occurrences: 1 (verified: grep -c 'error_payload = json_encoder({"error": str(e)})' handlers/agent.py) — lines 3014-3015
# REPLACE those two lines with:
            if sse:
                # FEAT-952: generic message only — the exception text goes to the log below, never to the client.
                await stream_resp.write(
                    _sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})
                )
            else:
                error_payload = json_encoder({"error": str(e)})
                await stream_resp.write(f"\n\x00{error_payload}".encode("utf-8"))
```
**Why**: AC7–AC10, AC12. `done` goes last in `try` so a failure in bifurcation or avatar hand-off yields
`error` alone; the `CancelledError` branch writes nothing in either mode (client gone).

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (CREATE)
```python
"""FEAT-952 — Server-Sent Events framing of the AgentTalk stream."""

from __future__ import annotations

import json
import types
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest

agent_module = pytest.importorskip("parrot.handlers.agent")
AgentTalk = agent_module.AgentTalk
_sse_frame = agent_module._sse_frame


class _Recorder:
    """Fake StreamResponse recording headers and every write (copied from test_suggestions_trailer.py:37)."""

    last: "_Recorder | None" = None

    def __init__(self, **kwargs: Any) -> None:
        self.headers = kwargs["headers"]
        self.writes: list[bytes] = []
        self.eof = False
        _Recorder.last = self

    async def prepare(self, request: Any) -> None:
        return None

    async def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def drain(self) -> None:
        return None

    async def write_eof(self) -> None:
        self.eof = True


def _frames(recorder: _Recorder) -> list[tuple[str, dict]]:
    """Parse the recorded SSE body into ``[(event, data), ...]``; asserts the frame grammar (AC7)."""
    # FILL IN: split b"".join(recorder.writes) on b"\n\n"; each frame is exactly two lines
    #   "event: <name>" / "data: <json>"; json.loads the data. Bounded by AC7.
    raise NotImplementedError


async def _stream(monkeypatch: pytest.MonkeyPatch, bot: Any, **kwargs: Any) -> _Recorder:
    """Drive AgentTalk._handle_stream_response on a minimal handler (harness of test_suggestions_trailer.py:96)."""
    monkeypatch.setattr(agent_module.web, "StreamResponse", _Recorder)
    handler = SimpleNamespace(
        request=SimpleNamespace(app={}),
        logger=MagicMock(),
        _maybe_start_avatar_speaker=AsyncMock(return_value=None),
    )
    handler._write_suggestions_trailer = types.MethodType(AgentTalk._write_suggestions_trailer, handler)
    handler._cancel_suggestions_task = AgentTalk._cancel_suggestions_task
    for name in ("_write_auth_required_trailer", "_turn_auth_requirement", "_retry_safe"):
        setattr(handler, name, types.MethodType(getattr(AgentTalk, name), handler))
    params: dict[str, Any] = dict(
        bot=bot, query="hello", session_id="s1", user_id="u1", search_type="similarity",
        return_sources=True, use_vector_context=True, use_conversation_history=True,
        output_mode=agent_module.OutputMode.DEFAULT, format_kwargs={}, llm=None, agent_name="agent-1",
    )
    params.update(kwargs)
    await AgentTalk._handle_stream_response(handler, **params)
    return _Recorder.last


# FILL IN: fake bots — one yielding "Hel", "lo\nworld", then an AIMessage (see test_suggestions_trailer.py:23-35
#   `_message`); one that records the `turn_id` kwarg; one that raises RuntimeError("secret detail") mid-stream;
#   one that sets `_suggestions_task` like test_suggestions_trailer.py's bot. Bounded by spec §4 M1 rows.

# FILL IN: the eight tests of spec §4 (M1 rows), each async except test_sse_frame_shape:
#   test_sse_frame_shape, test_sse_headers, test_sse_frame_order_and_parity, test_sse_auth_required_frame,
#   test_sse_suggestions_frame, test_sse_error_frame_is_generic, test_sse_turn_id_passthrough,
#   test_chunked_default_unchanged. See Test Specification below for what each asserts.
```
**Why this shape**: the harness copies the pinned FEAT-752 one so SSE and chunked runs are compared on the
same recorder; `_frames` is the single place that enforces the frame grammar. TASK-5999 and TASK-6000 append
their tests to this file and reuse `_Recorder`, `_frames` and `_stream` — keep those three names.

### FILL IN checklist
- [ ] `agent.py::_write_auth_required_trailer` / `_write_suggestions_trailer` — docstring sentence for `sse`; bounded by spec §3 M1 skeleton
- [ ] `agent.py::_handle_stream_response` — docstring rewrite; bounded by spec §3 M1 skeleton
- [ ] `test_agenttalk_sse_stream.py::_frames` — parser; bounded by AC7
- [ ] `test_agenttalk_sse_stream.py` — fake bots and the eight test bodies; bounded by spec §4 M1 rows and AC1, AC7–AC10, AC12

---

## Acceptance Criteria

- [ ] AC1 (part) — with `sse=False` the headers and body are byte-identical to today's; `test_agent_a2ui_stream.py`, `test_suggestions_trailer.py`, `test_agenttalk_auth_required_stream.py` pass unedited
- [ ] AC2 (handler side) — `sse=True` → `Content-Type: text/event-stream`, `X-Parrot-Stream: sse`, no `Transfer-Encoding` key, also with `suggestions_trailer=True`
- [ ] AC7 — every frame is `event: <name>\ndata: <single-line JSON>\n\n`; a chunk with newlines is one `chunk` frame
- [ ] AC8 (without tool events) — `chunk`… → `message` → [`auth_required`] → [`suggestions`] → `done`
- [ ] AC9 — `message` data equals the chunked envelope (ignoring `metadata.response_time`); trailer data equal the chunked trailer dicts
- [ ] AC10 — `suggestions_trailer=False`: chips inside `message`; `True`: a `suggestions` event
- [ ] AC12 — a failure yields one final `error` frame `{"error": "Internal streaming error", "turn_id"}`, no exception text in the body, no `done`; chunked error frame unchanged
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent.py packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` passes
- [ ] No public symbol, file or dependency beyond the spec's §3/§6/§7 (AC17)

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_sse_frame_shape` | `_sse_frame("chunk", {"text": "a\nb"})` is `b"event: chunk\ndata: " + <one line> + b"\n\n"` and the JSON decodes back to `{"text": "a\nb"}` |
| `test_sse_headers` | `sse=True` → `Content-Type: text/event-stream`, `X-Parrot-Stream: sse`, `"Transfer-Encoding" not in headers`; same with `suggestions_trailer=True` |
| `test_sse_frame_order_and_parity` | event names are `chunk`, `chunk`, `message`, `done`; `message` data == the envelope decoded from an `sse=False` run of the same bot, after dropping `metadata.response_time` from both |
| `test_sse_auth_required_frame` | `_write_auth_required_trailer(recorder, msg, sse=True)` on an `object.__new__(AgentTalk)` handler whose `_turn_auth_requirement` returns a payload writes one `event: auth_required` frame whose data equals the chunked trailer dict (pattern: `tests/unit/test_agenttalk_auth_required_stream.py:18-19`) |
| `test_sse_suggestions_frame` | with `suggestions_trailer=True` a `suggestions` event follows `message`; with `False` the chips are `message["suggestions"]` and no `suggestions` event exists |
| `test_sse_error_frame_is_generic` | last frame is `("error", {"error": "Internal streaming error", "turn_id": <id>})`; `b"secret detail"` not in the body; no `done` |
| `test_sse_turn_id_passthrough` | `client_message_id="m-1"` → bot receives `turn_id="m-1"`; no `client_message_id` → bot receives a uuid string, the same value as the `error` frame's `turn_id` when that bot raises |
| `test_chunked_default_unchanged` | `sse=False`: headers dict equals the pre-feature literal set; body == `b"Hel" + b"lo\nworld" + b"\n\x00" + <envelope json>` with no `event:` bytes |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug agent-talk-streaming-sse --feature-id FEAT-952`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — re-run each `grep -c` above; a count that changed means the anchor moved: re-locate it, never invent a new attachment point
5. **Update status** in `sdd/tasks/index/agent-talk-streaming-sse.json` → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-5998 agent-talk-streaming-sse verified` (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5998
- Feature: agent-talk-streaming-sse
- Implementation SHA: 9570770b52e8a0e8990f7e82442c6987739192c8
- Closed at (UTC): 2026-12-04T00:43:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | No corrections; merge-tier validation 29 passed. feedback_id coder-review:204f084642d6fcde55be5400 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 443.9s · Tokens: n/a |
