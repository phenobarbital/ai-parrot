---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [agenttalk, streaming, sse, handlers, tool-events]
docs:
  policy: required
  pages:
    - wiki/server/agenttalk-streaming.md
  api_modules:
    - parrot.handlers.agent
---

# Feature Specification: Server-Sent Events framing for AgentTalk HTTP streaming

**Feature ID**: FEAT-952
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

AgentTalk (`POST /api/v1/agents/chat/{agent_id}`) streams only as chunked `text/plain` with a
private grammar: raw text, then `\n\x00` + a JSON envelope, then optional NUL-framed trailers
(`X-Parrot-Stream: chunked-aimessage`). A client that wants a standard stream has to write a
parser for that grammar, and it sees no tool activity while the agent works. The only SSE
endpoint over a bot, `POST /bots/{bot_id}/stream/sse`, runs none of AgentTalk's PBAC, session
tools, auth collection, suggestions or avatar logic, so it is not a substitute.

The request: give AgentTalk's HTTP streaming mode Server-Sent Events support.

### Goals

- **G1** — A client can ask AgentTalk for `text/event-stream` on the existing endpoint, per
  request, with a body field (`stream_format: "sse"`) or with `Accept: text/event-stream`;
  the body field wins.
- **G2** — The SSE stream carries every payload the chunked stream carries today (text, final
  envelope, `auth_required`, `suggestions`, error) as named events.
- **G3** — The SSE stream carries tool lifecycle events (`tool_event`) in real time, and sends a
  keep-alive comment while the agent works and nothing else is written.
- **G4** — The default stream (`chunked-aimessage`) stays byte-identical, and the bot contract
  (`ask_stream`) does not change.
- **G5** — The stream contract, including SSE, is documented.

### Non-Goals (explicitly out of scope)

- Changing or deprecating the `chunked-aimessage` format, its header literal or its tests.
- Changing `bot.ask_stream` or any LLM client.
- Changing StreamHandler beyond the approved ledger follow-ups below, `openai_compat.py`, `a2ui.py`,
  `connection_events.py`, the A2A or MCP SSE producers.
- Migrating the admin UI (`ui/src/lib/api/stream.ts`, `AgentChat.svelte`); it stays on the
  chunked default.
- Streaming for INFOGRAPHIC / INTERACTIVE output modes (stays force-disabled) and for the HITL
  resume branch (never streamed today).
- Fixing `handlers/stream.py:182`, which writes `error: Internal streaming error` (not an SSE
  `data` field).
- Deferred: shared SSE helper module consolidating the eight hand-rolled producers — a second feature needing the same frame grammar.
- Deferred: GET endpoint consumable by browser `EventSource` — a consumer that cannot send POST + Authorization header.
- Deferred: `Last-Event-ID` resume, `id:` and `retry:` fields — a requirement to resume interrupted turns.
- Deferred: `paused` event for HITL suspend in stream mode — confirmation by test that the interrupt is swallowed in stream mode, tracked as its own fix.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3e7c712760db402b991f6ae272a2dfb80e4151983f38f801a7914133e8237a1b evaluation_digest=sha256:53ef270399d7ff9b1ae3f41274bfecc5e0b72eb228ae4f90816e17bd922bf5fe rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

SSE is a second **framing** of the stream AgentTalk already produces, chosen per request. It
lives inside `AgentTalk._handle_stream_response`: the same `bot.ask_stream` loop, the same
envelope dict, the same avatar feed and bifurcation side effects. Only the bytes written
differ. Nothing new is added to the chunked path, which keeps writing exactly what it writes
today.

**Selection** (`AgentTalk.post`). Streaming is still switched on only by `"stream": true`.
A new body field `stream_format` picks the framing: `"chunked"` (default) or `"sse"`,
case-insensitive. When the field is absent, `Accept: text/event-stream` selects SSE. When
both are present the body field wins. Any other `stream_format` value is rejected with HTTP
400 before the agent runs. `stream_format` is popped from the body so it never reaches the
bot. When `stream` is false, or the output mode is INFOGRAPHIC / INTERACTIVE, the response is
the usual JSON and the framing is ignored.

**Response headers in SSE mode**: `Content-Type: text/event-stream`, `Cache-Control: no-cache`,
`Connection: keep-alive`, `X-Accel-Buffering: no`, `X-Parrot-Stream: sse`. No explicit
`Transfer-Encoding` header (aiohttp sets it). The `suggestions_trailer` flag does not change
the header value in SSE mode.

**Frame grammar.** Every frame is `event: <name>\ndata: <JSON>\n\n`, with the JSON on one
line, written with a single `write()` call.

| Event | `data` | When |
|---|---|---|
| `chunk` | `{"text": "<delta>"}` | once per `str` yielded by `ask_stream` |
| `tool_event` | `{"call_id", "tool_name", "turn_id", "seq", "at", "event": "started" \| "finished" \| "failed", …}` — the `data` dict built by `_tool_event_frame` | as each tool lifecycle event happens |
| `message` | the envelope dict the chunked mode writes after `\n\x00` (`input`, `output`, `metadata`, `sources`, `tool_calls`, optional `a2ui_envelope`, optional `suggestions`) | once, after the last `chunk` and the last `tool_event` |
| `auth_required` | `{"auth_required": {...}, "turn_id", "retry_safe"}` — the chunked trailer dict | after `message`, only when the turn collected an auth requirement |
| `suggestions` | `{"suggestions": [...], "turn_id"}` — the chunked trailer dict | after `auth_required`, only with `suggestions_trailer: true` and a non-empty list |
| `done` | `{}` | last frame of a successful stream |
| `error` | `{"error": "Internal streaming error", "turn_id": "<turn id>"}` | last frame of a failed stream; no `done` follows |

A stream ends with exactly one of `done` or `error`, except when the client disconnects or a stalled writer forces the transport to be aborted.
The only bytes outside this grammar are keep-alive comments (`: keep-alive\n\n`), which SSE
parsers ignore.

**Turn id.** In SSE mode the handler computes `turn_id = client_message_id or str(uuid.uuid4())`
(`client_message_id` is the body's `message_id`), passes it to `ask_stream` as `turn_id`, and
uses it for client-visible tool-event correlation and the `error` event. Lifecycle subscription scopes use an independent server-minted UUID per request. `ask_stream` already mints a uuid when
it receives none (`bots/base.py:1491`), so the bot sees the same kind of value it does today,
and `tool_event.turn_id` equals `message.metadata.turn_id`. The chunked path keeps passing
`client_message_id` unchanged.

**Tool events.** `bot.ask_stream` yields no tool events; they are emitted on the global
lifecycle registry. In SSE mode the handler subscribes to `BeforeToolCallEvent`,
`AfterToolCallEvent` and `ToolCallFailedEvent` with the `in_turn_scope(scope_id)` predicate and
runs the `ask_stream` loop inside `turn_scope(scope_id)`, where `scope_id` is server-minted per request — the FEAT-573 mechanism of
`StreamHandler.stream_sse`. The difference is delivery: a background task writes each event
frame as soon as it is queued, so a `started` event reaches the client while the tool is
still running. Before the `message` frame the handler lets pending dispatch tasks run (three
`asyncio.sleep(0)` turns, the race documented at `stream.py:160-170`), waits for the queue to
empty, and stops the task. Subscriptions are removed on every exit. A sentinel stops the task after its current write; a five-second timeout or client cancellation aborts the transport before cancelling the task. If the stream body failed, its exception propagates even when this final flush fails, and is logged if the client cancels during the flush.

**Keep-alive.** While the `ask_stream` loop runs, the same background task writes the SSE
comment `: keep-alive\n\n` each time `KEEPALIVE_SECONDS` (25 s, the constant of
`handlers/connection_events.py`) pass with no tool event to write, so a long tool run or a slow
model does not leave the connection silent for a proxy to cut. The timer is reset by tool events
only, not by text chunks: a comment can be written while text is flowing, which is harmless. No
keep-alive is written after the flush that precedes `message`, and none in chunked mode.

**Errors.** The SSE `error` event carries a fixed message and the turn id; the exception goes
to the server log only. The chunked error frame keeps its current content.

**Subclasses.** `AgentVoiceTalk` reuses `AgentTalk.post` and gains SSE.
`AgentTranscribeOnly` overrides `post` and never streams. `A2UIHandler`
overrides `post`/`get`; `InfographicTalk` has no stream handling.

### Component Diagram

```
POST /api/v1/agents/chat/{agent_id}   {"stream": true, "stream_format": "sse"} | Accept: text/event-stream
        │
AgentTalk.post ── _resolve_stream_format ──► "chunked" | "sse"   (invalid → HTTP 400)
        │
AgentTalk._handle_stream_response(sse=…)
        │
        ├── sse=False ──► text ─ \n\x00{envelope} ─ [\n\x00{auth_required}] ─ [\n\x00{suggestions}]   (unchanged)
        │
        └── sse=True
              ├── _sse_tool_events(stream_resp, turn_id)
              │      global lifecycle registry ──(in_turn_scope)──► queue ──► pump task ──► event: tool_event
              ├── bot.ask_stream(turn_id=…) ──► event: chunk …
              ├── flush() ──► event: message ──► [event: auth_required] ──► [event: suggestions]
              └── event: done        (failure: event: error)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AgentTalk.post` | modifies | pops `stream_format`, resolves the framing, passes `sse=` |
| `AgentTalk._handle_stream_response` | modifies | SSE headers and writes behind `sse`; chunked writes untouched |
| `AgentTalk._write_auth_required_trailer` / `_write_suggestions_trailer` | modifies | keyword-only `sse` selects the frame bytes; positional signature unchanged |
| `parrot.handlers.stream._tool_event_frame` | uses | imported as is; `stream.py` is not edited |
| `parrot.core.events.lifecycle` registry + `turn_scope` | uses | per-request subscription, same as `StreamHandler.stream_sse` |
| `AbstractBot.ask_stream` | uses | unchanged contract: `str` chunks, then one `AIMessage` |
| `AgentVoiceTalk` | inherits | no change |

### Data Models

No new models. The request gains one optional body field:

```python
# POST /api/v1/agents/chat/{agent_id} — body (excerpt)
{
    "query": "…",
    "stream": True,                 # existing: turns streaming on
    "stream_format": "sse",         # new, optional: "chunked" (default) | "sse"
    "suggestions_trailer": False,   # existing
    "message_id": "…",              # existing: becomes the turn id
}
```

### New Public Interfaces

No new public Python symbol. The public surface is the wire contract in the Overview: the
`stream_format` body field, the `Accept: text/event-stream` negotiation, the
`X-Parrot-Stream: sse` response header and the seven named events.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: SSE framing of the stream path | R7 | `AgentTalk._handle_stream_response` loop, envelope and side effects — verified: `handlers/agent.py:2856`; trailer dicts — verified: `handlers/agent.py:2812`, `:2831`; `json_encoder` — verified: `handlers/agent.py:21`. Nothing builds a named SSE frame: Does NOT Exist `_sse_frame`, no server-side SSE library (queries: `grep -rnE '_sse_frame\|stream_format' packages/*/src`, `grep -rnE 'aiohttp_sse\b' packages/*/src packages/*/pyproject.toml`) | G2, G4, AC1, AC6–AC10, AC12 | 1 module-level function, one keyword parameter on 3 methods, an `if sse` branch at each write site | ~45 |
| M2: SSE selector in `post` | R7 | `data.pop` flag pattern — verified: `handlers/agent.py:1810`, `:1847`; Accept parsing — verified: `handlers/agent.py:541`; `self.error(..., status=400)` — verified: `handlers/agent.py:1066`. Nothing resolves a stream framing: Does NOT Exist `stream_format`, `_resolve_stream_format` (query: `grep -rnE 'stream_format\|_resolve_stream_format' packages/*/src`) | G1, AC2–AC5, AC13 | 1 method, 3 call-site lines, docstring | ~25 |
| M3: real-time `tool_event` frames | R7 | `_tool_event_frame` — verified: `handlers/stream.py:21`; registry subscription with `in_turn_scope` / `turn_scope` — verified: `handlers/stream.py:143-151`, `core/events/lifecycle/turn_scope.py:21`, `:30`; late-event race handling — verified: `handlers/stream.py:160-172`; keep-alive interval and comment pattern — verified: `handlers/connection_events.py:15`, `:101-105`. Nothing delivers tool events to an AgentTalk stream: Does NOT Exist `get_global_registry` / `tool_event` in `handlers/agent.py`, `_sse_tool_events` (queries: `grep -nw 'get_global_registry' handlers/agent.py`, `grep -nw 'tool_event' handlers/agent.py`) | G3, AC11, AC14, AC18 | 1 module-level async context manager, 4 imports, one `async with` at the loop | ~50 |
| M4: stream contract documentation | R7 | wiki page template — verified: `sdd/templates/techwiki-page.md:1`. No page documents the stream: `wiki/bots/agent.md` has no streaming section, `wiki/server/API_ENDPOINTS.md` has no `agents/chat` entry (queries: scan of `wiki/bots/agent.md` for stream/sse/chunk, `grep -n 'agents/chat' wiki/server/API_ENDPOINTS.md`) | G5, AC15 | 1 wiki page | ~0 (docs) |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 4 · est. new LOC ~120

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: SSE framing | yes | frame grammar table (§2), signatures below, header set, write-site list in §6 Edit Sites, "chunked bytes unchanged" rule | — |
| M2: SSE selector | yes | resolution rule, 400 message, pop order, signature below | — |
| M3: tool events | no | — | cancellation and ordering under concurrency: the pump task, the flush and the `finally` block interact with the stream path's `CancelledError` handling, changed on 2026-12-01 |
| M4: documentation | yes | page path, sections listed in §10 | — |

### Module 1: SSE framing of the stream path

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`;
  tests in `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (new)
- **Responsibility**: write the stream as named SSE frames when `sse=True`; leave every chunked
  write as it is. Covers headers, `chunk`, `message`, `auth_required`, `suggestions`, `done`,
  `error`, and the SSE turn id.
- **Depends on**: nothing in this spec
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies)

  def _sse_frame(event: str, data: Any) -> bytes:  # new, module level, next to _suggestions_payload — verified: agent.py:120
      """Return one Server-Sent Events frame: ``event: <event>\\ndata: <json>\\n\\n`` as UTF-8 bytes.

      ``data`` is serialized with ``json_encoder`` (verified: agent.py:21), which emits a single
      line, so a newline inside a text chunk can never split the frame.
      """

  class AgentTalk(BaseView):  # verified: agent.py:139

      async def _write_auth_required_trailer(  # modifies agent.py:2812
          self, stream_resp: web.StreamResponse, ai_message: AIMessage, *, sse: bool = False
      ) -> None:
          """Write the collected auth payload after the envelope.

          ``sse=False`` (default): ``b"\\n\\x00" + json`` — unchanged bytes.
          ``sse=True``: ``_sse_frame("auth_required", trailer)`` with the same ``trailer`` dict.
          Best-effort in both modes: a write failure is logged, ``CancelledError`` propagates.
          """

      async def _write_suggestions_trailer(  # modifies agent.py:2831
          self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage, *, sse: bool = False
      ) -> None:
          """Await the deferred chip task and write the suggestions frame.

          ``sse=False`` (default): ``b"\\n\\x00" + json`` — unchanged bytes.
          ``sse=True``: ``_sse_frame("suggestions", trailer)`` with the same ``trailer`` dict.
          Writes nothing when there is no task, it fails or times out, or the list is empty.
          """

      async def _handle_stream_response(  # modifies agent.py:2856
          self,
          bot: AbstractBot,
          query: str,
          session_id: Optional[str],
          user_id: Optional[str],
          search_type: str,
          return_sources: bool,
          use_vector_context: bool,
          use_conversation_history: bool,
          output_mode: OutputMode,
          format_kwargs: Dict[str, Any],
          llm: Optional[Any],
          agent_name: str = "",
          client_message_id: Optional[str] = None,
          avatar_bifurcate: bool = False,
          suggestions_trailer: bool = False,
          tenant: Optional[str] = None,
          sse: bool = False,  # new; named so it is never forwarded to the bot through **kwargs
          **kwargs,
      ) -> web.StreamResponse:
          """Stream the bot response as chunked ``text/plain`` (default) or Server-Sent Events.

          ``sse=False``: headers, bytes and order are exactly the ``chunked-aimessage`` contract.
          ``sse=True``: ``text/event-stream`` with ``X-Parrot-Stream: sse``; frames in the order
          ``chunk``* → ``message`` → [``auth_required``] → [``suggestions``] → ``done``; on failure
          one ``error`` frame ``{"error": "Internal streaming error", "turn_id": …}`` and no
          ``done`` — the exception text is logged, never sent. The turn id is
          ``client_message_id or str(uuid.uuid4())`` and is passed to ``ask_stream``.
          Avatar feed, bifurcated output and client-cancellation handling are the same in both modes.
          """
  ```

### Module 2: SSE selector in `post`

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`;
  tests in `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`
- **Responsibility**: read `stream_format` and the `Accept` header, validate, and pass
  `sse=` to the stream path; update the `post()` docstring.
- **Depends on**: Module 1 (passes the `sse` parameter Module 1 adds to `_handle_stream_response`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies)

  class AgentTalk(BaseView):  # verified: agent.py:139

      def _resolve_stream_format(self, stream_format: Any) -> str:  # new, next to _get_output_format — verified: agent.py:520
          """Return the stream framing for this request: ``"chunked"`` or ``"sse"``.

          ``stream_format`` is the value popped from the request body. A string is compared
          case-insensitively: ``"sse"`` → ``"sse"``, ``"chunked"`` → ``"chunked"``. ``None``
          falls back to the ``Accept`` header: ``text/event-stream`` → ``"sse"``, otherwise
          ``"chunked"``. The body value wins over the header.

          Raises:
              ValueError: ``stream_format`` is neither ``None`` nor one of the two names
                  (request input — the caller answers HTTP 400).
          """

      async def post(self) -> web.Response:  # modifies agent.py:1586
          # after `use_stream = data.pop("stream", False)` — verified: agent.py:1810
          #   stream_format is popped unconditionally (it must never reach the bot) and resolved;
          #   ValueError → `return self.error(<message>, status=400)` — verified pattern: agent.py:1066
          # at the `_handle_stream_response(` call — verified: agent.py:2016
          #   pass `sse=(stream_framing == "sse")`
          # docstring line "When ``stream=true``: HTTP chunked ``text/plain`` response." — verified: agent.py:1625
          #   extended with `stream_format`, the Accept negotiation and the SSE event list
  ```

### Module 3: real-time `tool_event` frames

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`;
  tests in `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`
- **Responsibility**: deliver tool lifecycle events of the current turn as `tool_event` frames
  while the stream is open, guarantee they all precede `message`, and write a keep-alive comment
  when the stream is idle.
- **Depends on**: Module 1 (uses `_sse_frame` and the `sse` branch of `_handle_stream_response`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies)

  @contextlib.asynccontextmanager  # contextlib verified: agent.py:9
  async def _sse_tool_events(  # new, module level — NOT a method (see §7 "Chunked path calls nothing new")
      stream_resp: web.StreamResponse, turn_id: str
  ) -> AsyncIterator[Callable[[], Awaitable[None]]]:
      """Stream the turn's tool lifecycle events as ``tool_event`` SSE frames, in real time.

      On enter: subscribes ``BeforeToolCallEvent`` / ``AfterToolCallEvent`` / ``ToolCallFailedEvent``
      on ``get_global_registry()`` with ``where=in_turn_scope(scope_id)``, sets the lifecycle
      ``turn_scope(scope_id)`` for the body, and starts one background task that writes
      ``_sse_frame("tool_event", _tool_event_frame(event, turn_id=turn_id, seq=n)["data"])`` for
      each event as it arrives (``seq`` starts at 1 and increases by 1 per event). When no event
      arrives for ``KEEPALIVE_SECONDS`` the task writes the comment ``b": keep-alive\\n\\n"`` instead.

      Yields ``flush``: an awaitable callable that lets pending dispatch tasks run (three
      ``asyncio.sleep(0)`` turns), waits until every queued event has been written, and stops
      the task. After ``flush()`` returns no further ``tool_event`` frame or keep-alive is written.

      On exit — normal, error or cancellation: cancels the task if still running and removes
      the three subscriptions. A failed frame write is logged and ends the task; it never
      raises into the stream loop.
      """

  # In AgentTalk._handle_stream_response, only when sse=True:
  #   async with _sse_tool_events(stream_resp, turn_id) as flush_tool_events:
  #       async for chunk in bot.ask_stream(...): ...
  #       await flush_tool_events()        # before the `message` frame
  ```

### Module 4: stream contract documentation

- **Path**: `wiki/server/agenttalk-streaming.md` (new)
- **Responsibility**: document both framings of the AgentTalk stream (see §10).
- **Depends on**: nothing in this spec (documents the contract fixed in §2)
- **Interface Skeleton**: none — a wiki page following `sdd/templates/techwiki-page.md`.

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`.

| Test | Module | Description |
|---|---|---|
| `test_sse_frame_shape` | M1 | `_sse_frame("chunk", {"text": "a\nb"})` is `event: chunk\ndata: <one line>\n\n` and the JSON decodes back |
| `test_sse_headers` | M1 | `sse=True` → `Content-Type: text/event-stream`, `X-Parrot-Stream: sse`, no `Transfer-Encoding` key; unchanged with `suggestions_trailer=True` |
| `test_sse_frame_order_and_parity` | M1 | frames are `chunk`… → `message` → `done`; `message` data equals the envelope the chunked run writes for the same `AIMessage` (ignoring `metadata.response_time`) |
| `test_sse_auth_required_frame` | M1 | `_write_auth_required_trailer(..., sse=True)` writes `event: auth_required` with the chunked trailer dict |
| `test_sse_suggestions_frame` | M1 | with `suggestions_trailer=True` a `suggestions` event follows `message`; without it, chips are inside `message` |
| `test_sse_error_frame_is_generic` | M1 | a bot that raises mid-stream → last frame is `error` with the fixed message and the turn id; the exception text is absent from the body; no `done` |
| `test_sse_turn_id_passthrough` | M1 | `ask_stream` receives `turn_id=<message_id>`; with no `message_id` it receives a generated uuid, the same one in the `error` frame |
| `test_chunked_default_unchanged` | M1 | `sse=False` body and headers equal the pre-feature bytes for a fixed bot (text, `\n\x00` envelope) |
| `test_resolve_stream_format` | M2 | parametrized: `"sse"`, `"SSE"`, `"chunked"`, `None` + Accept SSE, `None` + Accept JSON, `"chunked"` + Accept SSE (body wins) |
| `test_resolve_stream_format_rejects_unknown` | M2 | `"ndjson"`, `1`, `""` raise `ValueError` |
| `test_tool_event_is_real_time` | M3 | a `started` frame is recorded while the tool is still blocked on an `asyncio.Event`, before the next `chunk` |
| `test_tool_events_precede_message` | M3 | `started` and `finished` both appear before `message`; `seq` is 1, 2; `turn_id` equals the request's |
| `test_tool_events_isolated_per_turn` | M3 | two concurrent streams with different turn ids never see each other's events |
| `test_sse_keepalive_when_idle` | M3 | with the interval patched to a few milliseconds and a tool blocked on an `asyncio.Event`, at least one `: keep-alive` comment is written before the tool's `finished` frame; none after `message`; none with `sse=False` |
| `test_tool_event_subscriptions_released` | M3 | after success, after a bot error and after cancellation the registry holds no subscription from the stream and the pump task is done |

### Integration Tests

| Test | Description |
|---|---|
| `test_voice_endpoint_inherits_stream_path` | `AgentVoiceTalk._handle_stream_response is AgentTalk._handle_stream_response` and `AgentVoiceTalk.post` delegates to `AgentTalk.post` (no override of the stream path) |
| existing guard tests | the four files that pin the chunked contract pass without being edited |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py
- packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py
- packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py
- packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py
- packages/ai-parrot-server/tests/handlers/test_stream_identity.py
- packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py
markers: none

### Test Data / Fixtures

Reuse the patterns already in the repository; do not build an aiohttp app for the handler tests.

```python
# Handler without __init__ — verified: tests/unit/test_agenttalk_auth_required_stream.py:16
handler = object.__new__(AgentTalk); handler.logger = Mock()

# Recording StreamResponse + SimpleNamespace handler driving cls._handle_stream_response
# — verified: tests/handlers/test_suggestions_trailer.py:96-125 (`_run`, `_Recorder`)

# Tool that emits real Before/After lifecycle events — verified: tests/handlers/test_stream_tool_events.py:20-45
class _OkTool(AbstractTool):
    async def _execute(self, **kwargs) -> ToolResult: ...
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — With `stream: true` and no SSE selector, the response headers and body are byte-identical to today's; `test_agent_a2ui_stream.py`, `test_suggestions_trailer.py`, `test_agenttalk_auth_required_stream.py` and `test_stream_tool_events.py` pass unmodified.
- [ ] **AC2** — `stream: true` + `stream_format: "sse"` (any letter case) → `Content-Type: text/event-stream` and `X-Parrot-Stream: sse`.
- [ ] **AC3** — `stream: true` + `Accept: text/event-stream` and no `stream_format` → SSE.
- [ ] **AC4** — `stream_format: "chunked"` + `Accept: text/event-stream` → chunked (body wins).
- [ ] **AC5** — A `stream_format` that is not `"chunked"` or `"sse"` → HTTP 400; the agent is not invoked.
- [ ] **AC6** — `stream` false or absent, INFOGRAPHIC / INTERACTIVE output modes and the HITL resume branch answer as they do today when the selector is valid; invalid selectors still return HTTP 400 before those branches.
- [ ] **AC7** — Every SSE frame is `event: <name>\ndata: <single-line JSON>\n\n` (keep-alive comments aside); a text chunk containing newlines yields one `chunk` frame.
- [ ] **AC8** — Frame order on success: `chunk` / `tool_event` (interleaved) → `message` → [`auth_required`] → [`suggestions`] → `done`.
- [ ] **AC9** — `message` data equals the chunked envelope for the same turn; `auth_required` and `suggestions` data equal the chunked trailer dicts.
- [ ] **AC10** — With `suggestions_trailer: false` chips travel inside `message`; with `true` they travel in the `suggestions` event.
- [ ] **AC11** — A tool `started` event is written to the client before that tool finishes; every `tool_event` of the turn precedes `message`; `tool_event.turn_id` equals `message.metadata.turn_id`; concurrent streams never receive each other's events.
- [ ] **AC12** — On a failure inside the stream the last frame is `error` with `{"error": "Internal streaming error", "turn_id"}`; the exception text is not in the body; no `done` frame follows. The chunked error frame is unchanged.
- [ ] **AC13** — `stream_format` is never forwarded to the bot.
- [ ] **AC14** — After success, failure and client cancellation the stream leaves no lifecycle subscription and no running task.
- [ ] **AC15** — Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC16** — `ruff check` passes on the changed files.
- [ ] **AC18** — In SSE mode, while the agent runs and no tool event is written for `KEEPALIVE_SECONDS`, the stream writes `: keep-alive\n\n`; no keep-alive follows `message`; the chunked mode writes none.
- [ ] **AC17** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

Paths below are relative to `packages/ai-parrot-server/src/parrot/` unless they start with `packages/`.

### Verified Imports

```python
# Already present in handlers/agent.py
import contextlib                                                 # verified: handlers/agent.py:9
from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING   # verified: handlers/agent.py:11
import uuid                                                       # verified: handlers/agent.py:16
import asyncio                                                    # verified: handlers/agent.py:17
from aiohttp import web                                           # verified: handlers/agent.py:18
from datamodel.parsers.json import json_encoder                   # verified: handlers/agent.py:21
from ..models.responses import AIMessage, AgentResponse           # verified: handlers/agent.py:41

# To add in handlers/agent.py (Module 3) — each resolves today
from parrot.core.events.lifecycle import (                        # verified: handlers/stream.py:10-15
    AfterToolCallEvent,                                           #   exported: packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py:41
    BeforeToolCallEvent,                                          #   exported: …/lifecycle/__init__.py:40
    ToolCallFailedEvent,                                          #   exported: …/lifecycle/__init__.py:42
    get_global_registry,                                          #   exported: …/lifecycle/__init__.py:22
)
from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope as lifecycle_turn_scope
#   verified: packages/ai-parrot/src/parrot/core/events/lifecycle/turn_scope.py:21 (turn_scope), :30 (in_turn_scope)
#   The alias is REQUIRED: AgentTalk.post has a local ExitStack named `turn_scope` (handlers/agent.py:1897).
from .stream import _tool_event_frame                             # verified: handlers/stream.py:21 (import checked: resolves, no cycle — stream.py does not import agent.py)

from .connection_events import KEEPALIVE_SECONDS                  # verified: handlers/connection_events.py:15 (= 25; connection_events.py does not import agent.py)

# typing names Module 3 needs, to append to the line at handlers/agent.py:11
# AsyncIterator, Awaitable, Callable
```

### Existing Class Signatures

```python
# handlers/agent.py
def _suggestions_payload(...)                                                    # line 120
class AgentTalk(BaseView):                                                       # line 139
    def _get_output_format(self, ...)                                            # line 520; Accept read at line 541:
        #   accept_header = self.request.headers.get("Accept", "application/json")
    async def post(self) -> web.Response:                                        # line 1586 (docstring stream note: line 1625)
        #   use_stream = data.pop("stream", False)                               # line 1810
        #   client_message_id = data.pop("message_id", None)                     # line 1838
        #   suggestions_trailer: bool = bool(data.pop("suggestions_trailer", False))   # line 1847
        #   if output_mode in (OutputMode.INFOGRAPHIC, OutputMode.INTERACTIVE): use_stream = False   # line 1866
        #   turn_scope = contextlib.ExitStack()-style local                      # line 1897 (name collision, see imports)
        #   if use_stream: return await self._handle_stream_response(... suggestions_trailer=suggestions_trailer, tenant=tenant, ...)   # lines 2015-2032
    async def _write_auth_required_trailer(self, stream_resp: web.StreamResponse, ai_message: AIMessage) -> None:   # line 2812
        #   trailer = {"auth_required": payload.model_dump(mode="json"), "turn_id": ..., "retry_safe": bool(retry_safe)}
        #   await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8")); await stream_resp.drain()   # lines 2824-2825
    async def _write_suggestions_trailer(self, stream_resp: web.StreamResponse, bot: Any, ai_message: AIMessage) -> None:   # line 2831
        #   trailer = {"suggestions": payload, "turn_id": ...}
        #   await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8")); await stream_resp.drain()   # lines 2853-2854
    async def _handle_stream_response(self, bot, query, session_id, user_id, search_type, return_sources,
            use_vector_context, use_conversation_history, output_mode, format_kwargs, llm, agent_name="",
            client_message_id=None, avatar_bifurcate=False, suggestions_trailer=False, tenant=None,
            **kwargs) -> web.StreamResponse:                                     # line 2856
        #   stream_headers = {... "X-Parrot-Stream": "chunked-aimessage", ...}   # lines 2891-2898 (literal pinned by a test)
        #   stream_resp = web.StreamResponse(status=200, reason="OK", headers=stream_headers)   # line 2902
        #   async for chunk in bot.ask_stream(question=query, ..., turn_id=client_message_id, ..., defer_suggestions=suggestions_trailer, **kwargs):   # lines 2912-2925
        #       await stream_resp.write(chunk.encode("utf-8")); await stream_resp.drain()          # lines 2930-2931
        #   envelope = {"input", "output", "metadata", "sources", "tool_calls"} (+ a2ui_envelope, suggestions)   # lines 2938-2982
        #   separator = b"\n\x00"                                                # line 2983 (literal pinned by a test)
        #   await stream_resp.write(separator + json_encoder(envelope).encode("utf-8"))   # line 2984
        #   await self._write_auth_required_trailer(stream_resp, ai_message)     # line 2986
        #   if suggestions_trailer: await self._write_suggestions_trailer(stream_resp, bot, ai_message)   # lines 2987-2988
        #   except asyncio.CancelledError: ...                                   # line 3009
        #   except Exception as e: error_payload = json_encoder({"error": str(e)}); write(f"\n\x00{error_payload}")   # lines 3012-3015
        #   finally: avatar_speaker.aclose(); await stream_resp.write_eof()      # lines 3017-3020

# handlers/stream.py  (read-only for this feature)
def _tool_event_frame(event: Any, *, turn_id: str, seq: int) -> Dict[str, Any]:   # line 21
    #   returns {"type": "tool_event", "data": {"call_id", "tool_name", "turn_id", "seq", "at", "event", ...}}
class StreamHandler(BaseHandler):                                                # line 66
    async def stream_sse(self, request: web.Request) -> web.StreamResponse:      # line 114
        #   registry = get_global_registry(); predicate = in_turn_scope(scope_id)                 # lines 137-143
        #   sub_ids = [registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate), ...]  # lines 144-148
        #   with turn_scope(scope_id): async for chunk in bot.ask_stream(...)                     # lines 151-152
        #   for _ in range(3): await asyncio.sleep(0)                                            # lines 168-169
        #   finally: for sid in sub_ids: registry.unsubscribe(sid)                               # lines 183-185

# packages/ai-parrot/src/parrot/core/events/lifecycle/turn_scope.py
@contextlib.contextmanager
def turn_scope(turn_id: str) -> Iterator[None]:                                  # line 21
def in_turn_scope(turn_id: str) -> Callable[[LifecycleEvent], bool]:             # line 30

# packages/ai-parrot/src/parrot/bots/base.py
#   turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())                   # line 1491 (ask_stream mints one when given none)

# handlers/agent_voice.py
class AgentVoiceTalk(AgentTalk):                                                 # line 222 (post at line 536 delegates to AgentTalk.post)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_resolve_stream_format` | request `Accept` header | `self.request.headers.get("Accept", …)` | `handlers/agent.py:541` |
| `post` selector | `_handle_stream_response` | new keyword `sse=` at the existing call | `handlers/agent.py:2016` |
| `_sse_frame` | `json_encoder` | function call | `handlers/agent.py:21` |
| `_sse_tool_events` | lifecycle registry | `get_global_registry().subscribe(Event, callback, where=in_turn_scope(scope_id))` / `.unsubscribe(sub_id)` | `handlers/stream.py:137-148`, `:183-185` |
| `_sse_tool_events` | `_tool_event_frame` | function call, uses the returned `["data"]` | `handlers/stream.py:21` |
| SSE turn id | `bot.ask_stream(turn_id=…)` | existing keyword | `handlers/agent.py:2921` |

### Does NOT Exist (Anti-Hallucination)

- ~~`_sse_frame`, `_sse_tool_events`, `AgentTalk._resolve_stream_format`, `stream_format`~~ — none exists yet (`grep -rnE '_sse_frame|stream_format|_sse_tool_events|_resolve_stream_format' packages/*/src` → no hit)
- ~~`text/event-stream` in `handlers/agent.py`~~ — no hit; AgentTalk has no SSE branch today
- ~~`get_global_registry` / `tool_event` in `handlers/agent.py`~~ — no hit; AgentTalk does not subscribe to lifecycle events today
- ~~`aiohttp_sse`, `sse_response`, `EventSourceResponse`~~ — no server-side SSE library is a dependency (only the client lib `aiohttp_sse_client` in `mcp/transports/sse.py`)
- ~~`parrot/handlers/sse.py` or any shared SSE framing module~~ — does not exist; do not create one
- ~~tool events inside `bot.ask_stream`~~ — the iterator yields only `str` and one final `AIMessage`
- ~~`AgentTalk` opening the lifecycle `turn_scope`~~ — only `handlers/stream.py` and `parrot/cli/session.py` do; the name `turn_scope` in `handlers/agent.py` is an unrelated `ExitStack` local
- ~~a `PausedEnvelope` frame on the stream path~~ — not implemented; out of scope here
- ~~`_drain` from `handlers/stream.py` for AgentTalk~~ — it exists but writes unnamed `data:` frames; do not import it

### Edit Sites (Blueprint Anchors)

Verified against: `34cc8ecb4d` (origin/dev; `packages/` identical to the checkout read)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING` | `agent.py:11` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `from parrot.core.exceptions import HumanInteractionInterrupt` | `agent.py:66` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `def _suggestions_payload(` | `agent.py:120` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `- When ``stream=true``: HTTP chunked ``text/plain`` response.` | `agent.py:1625` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `use_stream = data.pop("stream", False)` | `agent.py:1810` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `suggestions_trailer=suggestions_trailer,` | `agent.py:2031` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _write_auth_required_trailer(self, stream_resp: web.StreamResponse, ai_message: AIMessage) -> None:` | `agent.py:2812` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _write_suggestions_trailer(` | `agent.py:2831` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `suggestions_trailer: bool = False,` | `agent.py:2872` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `stream_headers["X-Parrot-Stream"] = "chunked-aimessage+suggestions"` | `agent.py:2901` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `await stream_resp.write(chunk.encode("utf-8"))` | `agent.py:2930` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `separator = b"\n\x00"` | `agent.py:2983` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `error_payload = json_encoder({"error": str(e)})` | `agent.py:3014` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | CREATE | — | — | — |
| `wiki/server/agenttalk-streaming.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- **Opt-in wire extension (FEAT-752).** A body flag popped before the bot call, and a distinct
  `X-Parrot-Stream` value. Build the headers dict with the literal
  `"X-Parrot-Stream": "chunked-aimessage"` exactly as today and override it afterwards for SSE.
- **Chunked path calls nothing new.** `tests/handlers/test_suggestions_trailer.py:96-125` drives
  `_handle_stream_response` on a `SimpleNamespace` that carries only a handful of bound methods.
  Any `self.<new method>` reached with `sse=False` breaks that pinned test. Therefore `_sse_frame`
  and `_sse_tool_events` are module-level functions, and every new call sits behind `if sse`.
- **One frame, one write.** The tool-event task and the stream loop write to the same
  `StreamResponse` from two tasks. Each frame is built completely and passed to a single
  `stream_resp.write()` call, so frames cannot interleave. aiohttp 3.14.5's
  `BaseProtocol._drain_helper` shares one waiter between concurrent drainers (verified in the
  installed package).
- **Tool-event subscription.** Same calls as `StreamHandler.stream_sse`
  (`handlers/stream.py:137-185`): subscribe three event types with `where=in_turn_scope(scope_id)`,
  run the loop inside the lifecycle `turn_scope`, unsubscribe in `finally`.
- **Keyword-only `sse` on the trailer writers**, so the existing positional calls and the tests
  that call them stay valid.
- Logging through `self.logger` in methods and `logging.getLogger(__name__)`-style module logger
  in module-level functions; no `print`.

### Known Risks / Gotchas

- **Source-regex guard.** `tests/handlers/test_agent_a2ui_stream.py:30-32` reads `agent.py` as
  text and requires `"X-Parrot-Stream": "chunked-aimessage"` and `separator = b"\n\x00"`. Both
  lines stay verbatim.
- **Name collision.** `turn_scope` is already a local `ExitStack` in `post`
  (`handlers/agent.py:1897`, 8 occurrences in the file). Import the lifecycle one as
  `lifecycle_turn_scope`.
- **Late tool events.** A `BeforeToolCallEvent` reaches a global-registry subscriber through two
  nested `create_task` hops (`handlers/stream.py:160-167`). `flush()` must yield to the loop
  three times before it waits for the queue, or a `started` frame can land after `message`.
- **Cancellation.** `_handle_stream_response` swallows `CancelledError` and still runs `finally`
  (`handlers/agent.py:3009-3020`). The `_sse_tool_events` exit must run on that path too, and a
  cancelled pump task must not leave a pending `queue.join()`-style wait behind.
- **Keep-alive and the frame parser.** A keep-alive is a comment line, not an `event:`/`data:`
  frame. Test helpers and clients that split the body on blank lines must skip blocks starting
  with `:`. The pump reads `KEEPALIVE_SECONDS` at call time so a test can patch it on the module.
- **Active file.** `handlers/agent.py` had 25 commits in 90 days and its cancellation handling
  changed on 2026-12-01 (TASK-5832). `/sdd-task` re-verifies every Edit Site anchor; rebase
  before merging.
- **`Accept` and output format.** `_get_output_format` falls back to `json` for an
  unrecognised `Accept` (`handlers/agent.py:551`), so `Accept: text/event-stream` with
  `stream: false` yields the normal JSON response. No change needed.
- **`**kwargs` reaches the bot.** `sse` is a named parameter of `_handle_stream_response` and
  `stream_format` is popped in `post`; neither may be left in `data` / `kwargs`.
- **Wiki page title.** A hyphenated `title:` in a techwiki page frontmatter hides dangling
  references for every authored page; use a title without hyphens and run
  `parrot sdd techwiki check`.

### External Dependencies

None. No package is added.

---

## Decisions

```yaml
schema_version: 1
document_id: agent-talk-streaming-sse
entries:
  - id: agenttalk-sse-is-an-opt-in-framing
    statement: AgentTalk emits Server-Sent Events only when the request selects it; the chunked-aimessage format remains the default stream and its bytes do not change.
    relation: requires
    about: [server]
    targets: ["sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"]
    contradicts: []
    supersedes: []
    rationale: The chunked format is a public wire contract pinned by four tests and parsed by the admin UI and unknown external frontends; a second framing inside the same loop keeps PBAC, session tools, auth collection, suggestions and avatar behaviour identical for both.
    rejected_alternatives: ["switch the default stream to SSE", "route AgentTalk clients to /bots/{bot_id}/stream/sse", "a separate SSE handler class"]
  - id: agenttalk-sse-uses-named-events
    statement: The AgentTalk SSE stream uses named events (chunk, tool_event, message, auth_required, suggestions, done, error) with a JSON data payload, and ends with exactly one of done or error.
    relation: requires
    about: [server]
    targets: ["sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"]
    contradicts: []
    supersedes: []
    rationale: Each payload kind of the chunked stream maps to one event name, so a client dispatches on the event field instead of inspecting payload keys.
    rejected_alternatives: ["unnamed data frames with a type key and a [DONE] sentinel, as StreamHandler.stream_sse"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:3e7c712760db402b991f6ae272a2dfb80e4151983f38f801a7914133e8237a1b evaluation_digest=sha256:53ef270399d7ff9b1ae3f41274bfecc5e0b72eb228ae4f90816e17bd922bf5fe rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events@1; scope: sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response; message: sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response impacts 11 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py#test_stream_handler_forwards_tenant_and_turn_id_and_persists_nothing, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#_run, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_chipless_stream_envelope_keeps_the_pre_feature_key_set, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_off_is_v1_wire, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_on_writes_second_frame, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_empty, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_timeout_and_task_cancelled, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_when_chip_task_fails, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing@1; scope: sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response; message: sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response impacts 11 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py#test_stream_handler_forwards_tenant_and_turn_id_and_persists_nothing, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#_run, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_chipless_stream_envelope_keeps_the_pre_feature_key_set, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_off_is_v1_wire, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_on_writes_second_frame, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_empty, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_timeout_and_task_cancelled, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_when_chip_task_fails, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing@1, adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events@1; scope: sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response; message: adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing and adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: auth, server
- Unmapped tags: agenttalk, handlers, sse, streaming, tool-events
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
      "server"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "agenttalk",
      "handlers",
      "sse",
      "streaming",
      "tool-events"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:53ef270399d7ff9b1ae3f41274bfecc5e0b72eb228ae4f90816e17bd922bf5fe",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:8be746221e5247f19916520a025f326b271d80e8f954d529caf871fbdd393e01",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response impacts 11 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py#test_stream_handler_forwards_tenant_and_turn_id_and_persists_nothing, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#_run, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_chipless_stream_envelope_keeps_the_pre_feature_key_set, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_off_is_v1_wire, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_on_writes_second_frame, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_empty, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_timeout_and_task_cancelled, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_when_chip_task_fails, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request",
      "participants": [
        {
          "decision_id": "adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:c0f1e1918079bbb36b7e2139d678364c402ab93f04222b9ee82033331e3d7cdc",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response impacts 11 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py#test_stream_handler_forwards_tenant_and_turn_id_and_persists_nothing, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#_run, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_chipless_stream_envelope_keeps_the_pre_feature_key_set, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_off_is_v1_wire, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_on_writes_second_frame, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_empty, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_on_timeout_and_task_cancelled, sym:packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py#test_trailer_skipped_when_chip_task_fails, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request",
      "participants": [
        {
          "decision_id": "adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:44e03ef5058e28cb9c877f0477990cab28d2aa402715cef5ebc53810462c3c0b",
      "kind": "possible-supersession",
      "message": "adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing and adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:agent-talk-streaming-sse#agenttalk-sse-is-an-opt-in-framing",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:agent-talk-streaming-sse#agenttalk-sse-uses-named-events",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:3e7c712760db402b991f6ae272a2dfb80e4151983f38f801a7914133e8237a1b",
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
    "structural_revision": "sha256:fcdc85cc7dd8204c233e1a0f72bb29f69c6afd64f8453e56c9c3647840beee5e",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How should a client select SSE on AgentTalk? — *Resolved in proposal (U1)*: both — a body field and `Accept: text/event-stream` (with `stream: true`); the body field wins on conflict.
- [x] Which SSE frame grammar should AgentTalk emit? — *Resolved in proposal (U2)*: named events (`event: chunk / message / auth_required / suggestions / error / done`), each with a JSON `data`.
- [x] Should the SSE mode emit `tool_event` frames in this feature? — *Resolved in proposal (U3)*: yes, in v1.
- [x] Who consumes the SSE mode? — *Resolved in proposal (U4)*: server only; the admin UI stays on the chunked default.
- [x] Does AgentTalk's turn already run inside the lifecycle `turn_scope`, and which `turn_id` scopes the tool-event subscription? — *Resolved in proposal (U5)*: it does not; the SSE branch opens its own `turn_scope` keyed by the request's `client_message_id`, with a generated uuid when the request carries none.
- [x] Do `agent_voice.py` / `infographic.py` override or inherit `_handle_stream_response`? — *Resolved in proposal (U6)*: nobody overrides it; `AgentVoiceTalk` and `AgentTranscribeOnly` gain the SSE mode automatically; the spec covers the voice endpoint in its tests.
- [x] Name and values of the body selector — *Resolved in proposal (U7)*: `stream_format`, with `"chunked"` (default) and `"sse"`, used together with `stream: true`; `stream` stays boolean.
- [x] `X-Parrot-Stream` value for SSE responses — *Resolved in proposal (U8)*: `X-Parrot-Stream: sse`; the default literal is not touched.
- [x] Content of the SSE `error` event — *Resolved in proposal (U9)*: a generic message plus the `turn_id`; exception detail stays in the server log.
- [x] When do `tool_event` frames reach the client? — *Resolved during spec (Jesus Lara, 2026-12-04)*: in real time, written by a background task as each event happens, not batched with the next text chunk as `stream.py` does.
- [x] When the request has no `message_id`, is the generated turn id also passed to `ask_stream`? — *Resolved during spec (code check)*: yes; `ask_stream` mints a uuid itself when given none (`bots/base.py:1491`), so passing one changes nothing for the bot and makes `tool_event.turn_id` equal `message.metadata.turn_id`.
- [x] Does the SSE mode send keep-alives? — *Resolved after task decomposition (Jesus Lara, 2026-12-04)*: yes, for the period the agent is working: the tool-event task writes `: keep-alive` when `KEEPALIVE_SECONDS` pass with no tool event. Previously deferred.

---

## 9. Design Research Cross-Check

> Status: skipped (exploration document status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/agenttalk-streaming.md` — create: the AgentTalk stream contract. How to turn
    streaming on; the two framings and how to select one (`stream_format`, `Accept`, precedence,
    the 400 case); the `chunked-aimessage` grammar (text, `\n\x00` envelope, trailers, header
    values); the SSE grammar (headers, the seven events with their `data`, order, terminators,
    keep-alive comments);
    turn id rules; what is not streamed (INFOGRAPHIC / INTERACTIVE, HITL resume); a fetch +
    `ReadableStream` client example (POST with Authorization header — browser `EventSource` is
    GET-only and cannot be used).
- **API modules**:
  - `parrot.handlers.agent`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the `sdd-coder` engine gives each task its
  own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1: `post` passes `sse=`, the parameter M1 adds to `_handle_stream_response`.
  - M3 → M1: uses `_sse_frame` and attaches inside the `sse` branch M1 creates.
  - M4 has no edge: it documents the contract fixed in §2 and touches only `wiki/`.
  - M2 and M3 have no edge between them.
- **Shared files**: `packages/ai-parrot-server/src/parrot/handlers/agent.py` (M1, M2, M3) and
  `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (M1, M2, M3) — their
  tasks are serialized.
- **Exclusive resources**: none (no lockfile, migration or extension rebuild).
- **Cross-feature dependencies**: none must merge first. FEAT-949
  (agenttalk-dataset-context-profiles) and the `agent-talk-ratelimit` feature reserved on
  2026-12-04 also edit `handlers/agent.py`; expect a rebase, not a design conflict.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from the FEAT-952 proposal |
| 0.2 | 2026-12-04 | Jesus Lara | Keep-alive comments moved from Deferred into Module 3 (G3, AC18) |


## Approved ledger follow-ups (2026-12-04)

User approved amending FEAT-952 to include the claimed streaming-handler group. This section supersedes original non-goals and stale edit anchors only for the listed fixes. No new runtime dependency or public API is required. Existing completed tasks remain completed.

### Necessity Ladder additions

| Module | Rung | Reuse | Scope |
|---|---|---|---|
| ws-bearer-identity | R7 | Existing handler and regression harness | Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP. |
| stream-model-opt-in | R7 | Existing handler and regression harness | Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports. |
| sse-tool-error-boundary | R7 | Existing handler and regression harness | Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames. |
| ws-error-boundary | R7 | Existing handler and regression harness | Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs. |
| stream-error-logging | R7 | Existing handler and regression harness | Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures. |
| sse-pump-shutdown | R7 | Existing handler and regression harness | Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup. |
| sse-recorder-isolation | R7 | Existing handler and regression harness | Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective. |
| sse-post-contract | R7 | Existing handler and regression harness | Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract. |
| sse-contract-alignment | R7 | Existing handler and regression harness | Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec. |

### Follow-up acceptance criteria and interfaces

- **TASK-6014 / issue:77ab3bd99304**: Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.
- **TASK-6015 / issue:45839bb7cd67**: Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.
- **TASK-6016 / issue:6eb581e4a80d**: Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.
- **TASK-6017 / issue:c264d6663d5f**: Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.
- **TASK-6018 / issue:1fb97252ae6f**: Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.
- **TASK-6019 / issue:d41f2951ae7e**: Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.
- **TASK-6020 / issue:afd1b21cdd48**: Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective.
- **TASK-6021 / issue:8c1cb45ff593**: Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract.
- **TASK-6022 / issue:e88f4459dda8**: Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.

`StreamHandler._ws_subprotocol_preauth_middleware(self, request, handler)` remains the adapter. `_restrict_ask_kwargs` keeps its synchronous signature and reads the trusted connection bot. `_sse_tool_events(stream_resp, turn_id, *, transport: asyncio.Transport | None = None)` keeps yielding an async flush callable. The private `_SSE_PUMP_STOP_TIMEOUT` constant bounds shutdown at five seconds; the request transport is passed by the stream handler. No dependency manifests change. Timeout cleanup may close the transport; a timed-out stream must not emit a terminal success frame.

### Follow-up edit sites

| File | Action | Anchor | Occurrences at planning |
|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | `async def _ws_subprotocol_preauth_middleware` | 1 |
| `packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py` | MODIFY | `class TestSubprotocolOnlyUriPolicy:` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | `def _restrict_ask_kwargs(` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` | MODIFY | `async def test_non_superuser_cannot_override_identity_or_server_context` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `def _publish(event: Any) -> None:` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `class _FailureBot:` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | `async def _handle_message(` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` | MODIFY | `class _WebSocket:` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `self._cancel_suggestions_task(ai_message)` | 2 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _sse_tool_events(` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `class _StalledToolWriteRecorder(_Recorder):` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `class _Recorder:` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `def test_sse_frame_shape() -> None:` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `# FEAT-952: framing selector,` | 1 |
| `wiki/server/agenttalk-streaming.md` | MODIFY | `#` | 77 |
