---
title: "AgentTalk Streaming"
summary: "How to stream an AgentTalk reply over HTTP: the default chunked-aimessage framing and the opt-in Server-Sent Events framing, their headers, frames, order, turn ids and limits."
---

# AgentTalk Streaming

## Purpose

`POST /api/v1/agents/chat/{agent_id}` with `"stream": true` streams the bot's reply over HTTP. Two framings exist:

- **Chunked framing** (`stream_format: "chunked"` or omitted) — the default, byte-identical to the existing contract. Raw text deltas, then a NUL-prefixed JSON envelope, then optional NUL-prefixed trailers (`auth_required`, `suggestions`). Used by the admin UI and any client that can parse the private grammar.
- **Server-Sent Events framing** (`stream_format: "sse"` or `Accept: text/event-stream`) — a standard framing with named events (`chunk`, `tool_event`, `message`, `auth_required`, `suggestions`, `done`, `error`). Preferred when you need real-time tool activity, standard SSE parsing, or a browser-compatible client.

Choose SSE when you want a standard stream with tool events; choose chunked when you need the exact byte contract or are already parsing it.

## Public API

- [`parrot.handlers.agent`](ref:parrot.handlers.agent) — `AgentTalk.post()` selects the framing from `stream_format` or `Accept`, and `AgentTalk._handle_stream_response()` writes it.
- [`parrot.handlers.stream`](ref:parrot.handlers.stream) — `_tool_event_frame()` defines the shape of each `tool_event` payload.
- [`parrot.handlers.agent_voice`](ref:parrot.handlers.agent_voice) — `AgentVoiceTalk` inherits the same stream path; `AgentTranscribeOnly` only transcribes and never streams.

## Configuration & Parameters

### Request body fields

| Field | Type | Default | Description |
|---|---|---|---|
| `stream` | boolean | `false` | Enables streaming. When `false`, the response is a normal JSON object. |
| `stream_format` | string | `"chunked"` | Framing selector: `"chunked"` (default) or `"sse"`. Case-insensitive. The body field wins over the `Accept` header. Any other value → HTTP 400. |
| `message_id` | string | `null` | Becomes the turn ID in SSE mode. In chunked mode it is passed unchanged to the bot. |
| `suggestions_trailer` | boolean | `false` | When `true`, the final `suggestions` are sent as a separate NUL-prefixed trailer in chunked mode, or as a `suggestions` event in SSE mode. |

### Accept header negotiation

- An `Accept` header containing `text/event-stream` selects SSE when `stream_format` is absent, unless that media range carries `q=0` (or an unparsable `q`). Wildcards such as `*/*` do not select SSE.
- Without it, the framing is chunked.

### Not streamed

The selector is still validated on these paths and when `stream` is false or absent.
An invalid `stream_format` returns HTTP 400 before the bot or HITL resume runs.

- `OutputMode.INFOGRAPHIC` and `OutputMode.INTERACTIVE` — streaming is force-disabled; the response is a normal JSON object.
- The HITL resume branch — never streamed today.

### Chunked framing (default)

#### Headers

```
Content-Type: text/plain; charset=utf-8
Transfer-Encoding: chunked
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no
X-Parrot-Stream: chunked-aimessage
```

When `suggestions_trailer: true`:

```
X-Parrot-Stream: chunked-aimessage+suggestions
```

#### Body grammar

1. **Text deltas** — raw UTF-8 text, one chunk per `str` yielded by `bot.ask_stream()`.
2. **Separator** — `b"\n\x00"` (NUL byte after newline).
3. **Envelope** — JSON object with keys:
   - `input` (string)
   - `output` (string)
   - `metadata` (object)
     - `user_id` (string or null)
     - `model` (string)
     - `provider` (string)
     - `session_id` (string)
     - `turn_id` (string)
     - `response_time` (integer, ms)
     - `usage` (object)
     - `finish_reason` (string)
     - `stop_reason` (string)
   - `sources` (array; empty when sources are excluded)
   - `tool_calls` (array; empty when tool calls are excluded)
   - `a2ui_envelope` (object, optional)
   - `data` (any JSON value, optional — only when the turn has data)
   - `data_omitted` (string, optional — `"not_serializable"` when the turn had data that could not be encoded)
   - `suggestions` (array, optional, only when `suggestions_trailer: false`)
4. **Trailer 1** (optional) — `b"\n\x00"` + JSON with keys:
   - `auth_required` (object)
   - `turn_id` (string)
   - `retry_safe` (boolean)
5. **Trailer 2** (optional) — `b"\n\x00"` + JSON with keys:
   - `suggestions` (array)
   - `turn_id` (string)

**Where `data` comes from.** `data` is the turn's `AIMessage.data`. The agent sets it; when it does not, `BaseBot.ask_stream` fills it from the last tool call that has a result and no error, provided `return_sources` is true (the same rule as the non-streaming `ask()`). A DataFrame is sent as a list of row records and a Pydantic model as its JSON dump (`model_dump(mode="json")`); any other value is sent as is. When the turn has no data, neither key is present. When the value cannot be JSON-encoded, `data` is omitted, `data_omitted` is `"not_serializable"`, a warning with the type name (never the value) is logged, and the stream still completes with `message` and `done`. `data` is not scanned by output guardrails.

#### Error frame

When the stream fails, the final frame is `b"\n\x00"` + JSON with key `error` (string). For an unexpected exception that string is the fixed message `"Internal streaming error"` in both framings; the exception text and traceback are logged only, never sent to the client. When the agent raised a `PublicAgentError` (see [Public errors](#public-errors)), the trailer carries its `error` (message), `code` and `details` instead. A successful raw stream ends with the NUL-separated envelope (and any optional trailers) and EOF; raw framing has no `done`. A failed raw stream ends with the NUL `error` trailer and EOF.

#### Public errors

An agent reports a failure to its client on purpose by raising `PublicAgentError`:

```python
from parrot.exceptions import PublicAgentError

raise PublicAgentError(
    "The document changed while the turn ran",
    code="doc_conflict",          # ^[a-z][a-z0-9_]{0,63}$
    details={"revision": 3},      # JSON object, optional
    status=409,                   # 400-599, default 422; used by the non-streaming responses
)
```

`code` and `status` are validated at construction (`ValueError`). **Everything on the error is sent to the client**: never put secrets, internal identifiers, paths or raw exception text in it. `details` that cannot be serialized to JSON are replaced by `{}` and the fact is logged.

`parrot.exceptions.find_public_error(exc)` also finds a public error in the `__cause__` / `__context__` chain of another exception (at most 8 links), so a wrapped one is still delivered.

| Path | Unexpected exception | `PublicAgentError` |
|---|---|---|
| SSE `error` frame | `{"error": "Internal streaming error", "turn_id": ...}` | `{"error": "<message>", "code": "...", "details": {...}, "turn_id": "..."}` |
| raw framing trailer | `\n\x00{"error": "Internal streaming error"}` | `\n\x00{"error": "<message>", "code": "...", "details": {...}}` |
| non-streaming (`ask` / `followup`) | propagates as before | HTTP `status` of the error, JSON `{"message": "<message>", "code": "...", "details": {...}}` |
| agent method (`method_name`, foreground) | HTTP 500 `Error calling method ...: <exc>` (unchanged) | same status and JSON as non-streaming |
| HITL resume | HTTP 500 `resume failed: <exc>` (unchanged) | same status and JSON as non-streaming |

- **Precedence.** `SessionDeletedError`, `HydrationUnavailableError`, `AuthorizationRequired`, `CredentialRequired` and `HumanInteractionInterrupt` keep their dedicated reply even when they wrap a `PublicAgentError` (`find_public_error` returns None for them).
- **Raised inside the model stream.** `BaseBot.ask_stream` saves the partial turn and re-raises a public error, so the client receives the `error` frame, not `message` + `done`. Ordinary model errors keep the fallback `AIMessage`.
- **Model fallback.** With a resilience policy (or contrastive mode) a public error is never absorbed by the secondary model: it reaches the client.
- **`background=true` agent methods** keep their acknowledgement; a later public error is only logged.
- **Scope.** The REST voice endpoint (`AgentVoiceTalk`) inherits all of this. The WebSocket and realtime voice handlers, `A2UIHandler`, `InfographicTalk` and `AgentTranscribeOnly` do not.

### Server-Sent Events framing

#### Headers

```
Content-Type: text/event-stream
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no
X-Parrot-Stream: sse
```

No `Transfer-Encoding` header (aiohttp sets it automatically).

#### Frame grammar

Every frame is:

```
event: <name>
data: <one-line JSON>

```

The JSON is on a single line; `json_encoder` ensures no newline splits the frame.

#### Event table

| Event | `data` | When |
|---|---|---|
| `chunk` | `{"text": "<delta>"}` | once per `str` yielded by `ask_stream()` |
| `tool_event` | `{"call_id": "...", "tool_name": "...", "turn_id": "...", "seq": 1, "at": "ISO-8601", "event": "started" \| "finished" \| "failed", ...}` | as each tool lifecycle event happens (real-time) |
| `message` | the envelope dict (same keys as chunked mode) | once, after the last `chunk` and the last `tool_event` |
| `auth_required` | `{"auth_required": {...}, "turn_id": "...", "retry_safe": true}` | after `message`, only when the turn collected an auth requirement |
| `suggestions` | `{"suggestions": [...], "turn_id": "..."}` | after `auth_required`, only with `suggestions_trailer: true` and a non-empty list |
| `done` | `{}` | last frame of a successful stream |
| `error` | `{"error": "Internal streaming error", "turn_id": "..."}`, or for a public error `{"error": "<message>", "code": "...", "details": {...}, "turn_id": "..."}` | last frame of a failed stream; no `done` follows |

#### Order

Frames are emitted in this order:

1. `chunk` events (text deltas) and `tool_event` events (real-time tool activity), interleaved as they happen; either may be absent.
2. One `message` event (final envelope).
3. Zero or one `auth_required` event (if auth was required).
4. Zero or one `suggestions` event (if `suggestions_trailer: true` and suggestions exist).
5. One `done` event.

A failed stream ends with one `error` event instead, at whatever point the failure happens; tool events not yet written at that point may be missing.

A stream ends with exactly one of `done` or `error`, except when the client disconnects or a stalled writer forces the connection to be aborted.

#### Tool event fields

The common fields are:

- `call_id` (string) — unique ID for the tool call.
- `tool_name` (string) — name of the tool.
- `turn_id` (string) — turn identifier.
- `seq` (integer) — sequence number of this event in the turn.
- `at` (string, ISO-8601) — timestamp when the event was emitted.

Additional fields per event type:

- **`started`**:
  - `args_summary` (object) — truncated, JSON-safe summary of the call arguments.
- **`finished`**:
  - `duration_ms` (number, fractional milliseconds) — time from `started` to `finished`.
  - `result_status` (string) — `"success"` or `"partial"`, from the tool result.
  - `result_size_bytes` (integer) — size of the result.
- **`failed`**:
  - `duration_ms` (number, fractional milliseconds) — time from `started` to `failed`.
  - `error_type` (string) — type of the error.
  - `error_message` (string) — human-readable error message.

#### Keep-alive

While the `ask_stream` loop runs, a background task writes the SSE comment `: keep-alive\n\n` each time `KEEPALIVE_SECONDS` (25 s) pass with no tool event to write. The comment is ignored by SSE parsers. The timer is reset by tool events only, not by text chunks. No keep-alive is written after the flush that precedes the `message` event, and none in chunked mode.

#### Client disconnects

By default, when the client leaves mid-stream the next chunk write raises, the handler stops reading `ask_stream` and the turn is abandoned: the agent never produces its final message nor runs its end-of-turn work.

An agent opts in to finishing the turn with the class attribute `finish_turn_on_disconnect = True` (on `AbstractBot`, default `False`). When a chunk write (or its drain) raises a `ConnectionError` on an opted-in agent, the handler:

- keeps reading `ask_stream` until it ends, so the agent finishes and records the turn;
- writes nothing more: no chunk, `tool_event`, keep-alive, `message`, `auth_required`, `suggestions`, `done` or `error` frame, and it does not call `write_eof`; the avatar speaker is fed nothing more and is closed;
- stops the SSE tool-event writer and drops new lifecycle events;
- cancels a deferred suggestions task (`suggestions_trailer`) and waits for it, since nobody is left to receive the chips;
- logs one INFO line with the agent name and turn id. A failure of the agent after the client left is logged as usual and nothing is written.

Limits: only a `ConnectionError` on a chunk write counts as a disconnect. When the application enables aiohttp `handler_cancellation`, the server cancels the handler on disconnect and the turn is cancelled as before. The server sets no time limit on a turn that continues without a client: the agent needs its own deadline.

#### Turn id

- In SSE mode: `turn_id = client_message_id or str(uuid.uuid4())`.
- In chunked mode: `client_message_id` is passed unchanged to the bot.
- The turn ID appears in `tool_event` frames, the `error` event and `message.metadata.turn_id`.

## Usage Examples

### JavaScript (fetch + ReadableStream)

SSE framing, sent as a POST with an `Authorization` header:

```javascript
async function streamAgentChat(agentId, query, token, onEvent) {
  const response = await fetch(`/api/v1/agents/chat/${agentId}`, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${token}`,
      'Content-Type': 'application/json',
      'Accept': 'text/event-stream',
    },
    body: JSON.stringify({ query, stream: true, stream_format: 'sse' }),
  });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split('\n\n');
    buffer = frames.pop(); // incomplete frame, if any

    for (const frame of frames) {
      if (frame.startsWith(':')) continue; // keep-alive comment
      const [eventLine, dataLine] = frame.split('\n');
      const event = eventLine.slice('event: '.length);
      const data = JSON.parse(dataLine.slice('data: '.length));
      if (event === 'error') throw new Error(`Streaming error: ${data.error}`);
      onEvent(event, data);
      if (event === 'done') return;
    }
  }
  throw new Error('Stream closed before the done event');
}

// Example usage
await streamAgentChat('my-agent', 'What is the weather?', token, (event, data) => {
  if (event === 'chunk') appendText(data.text);
  else console.log(event, data);
});
```

### curl

```bash
curl -N -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: text/event-stream" \
  -d '{
    "query": "What is the weather?",
    "stream": true,
    "stream_format": "sse",
    "message_id": "my-turn-id",
    "suggestions_trailer": true
  }' \
  http://localhost:8000/api/v1/agents/chat/my-agent
```

### Browser EventSource limitation

Browser `EventSource` cannot be used because it only supports GET requests, and this endpoint requires a POST body and an `Authorization` header. Use `fetch` with a `ReadableStream` instead.

## Gotchas

- **`X-Parrot-Stream` header** — tells the client which framing it received. In SSE mode it is `sse`; in chunked mode it is `chunked-aimessage` (or `chunked-aimessage+suggestions` when `suggestions_trailer: true`).
- **`suggestions_trailer` flag** — does not change the header in SSE mode; it only controls whether suggestions are sent as a separate event or inside the `message` envelope.
- **`Accept: text/event-stream` with `stream: false`** — returns the normal JSON response, not an SSE stream.
- **Keep-alives** — exist only in SSE mode and only while the agent runs (before the `message` event). The chunked framing sends no keep-alives.
- **Admin UI** — still uses the chunked framing; it does not support SSE.
- **`AgentTranscribeOnly`** — never streams; it only transcribes and returns a JSON response.
- **Error messages** — for an unexpected exception the `error` event carries the fixed message `"Internal streaming error"` and the turn ID; the exception text is logged only, never sent to the client. A `PublicAgentError` is the exception: its message, `code` and `details` are sent (see [Public errors](#public-errors)).
- **Tool events** — are real-time and every `tool_event` precedes the `message` event. They are emitted on the global lifecycle registry and filtered by a per-request scope the server mints, so requests that reuse a `message_id` never see each other's tools. A call's `started` frame is written before its `finished` or `failed` frame.
- **Slow clients** — shutdown waits up to five seconds for queued tool events and an active keep-alive write. On timeout, the connection is aborted, discarding unsent data, before the writer is cancelled; the client may receive no terminal frame. Normal shutdown never cancels a shared transport drain waiter.
- **Failed tools** — the `tool_event` failure message is `Tool execution failed`; private exception details stay in server logs.
- **Turn ID** — in SSE mode, `message_id` from the request body becomes the turn ID; otherwise the handler generates a UUID and passes it to the bot. The turn ID labels `tool_event` frames and the `error` event; it does not select which events a stream receives.

## Related

- [Server Layer: BotManager and HTTP Handlers](handlers-and-manager.md) — where `AgentTalk` is routed.
- [AgentTalk](../bots/agent.md) — the agent model behind the endpoint.
