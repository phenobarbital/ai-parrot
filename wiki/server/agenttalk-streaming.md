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

- [`parrot.handlers.agent.AgentTalk`](ref:parrot.handlers.agent.AgentTalk) — `post()` selects the framing via `stream_format` or `Accept`, and `_handle_stream_response()` writes it.
- [`parrot.handlers.stream._tool_event_frame`](ref:parrot.handlers.stream._tool_event_frame) — the shape of each `tool_event` payload.
- [`parrot.handlers.agent_voice.AgentVoiceTalk`](ref:parrot.handlers.agent_voice.AgentVoiceTalk) — inherits the same stream path; `AgentTranscribeOnly` only transcribes and never streams.

## Configuration & Parameters

### Request body fields

| Field | Type | Default | Description |
|---|---|---|---|
| `stream` | boolean | `false` | Enables streaming. When `false`, the response is a normal JSON object. |
| `stream_format` | string | `"chunked"` | Framing selector: `"chunked"` (default) or `"sse"`. Case-insensitive. The body field wins over the `Accept` header. Any other value → HTTP 400. |
| `message_id` | string | `null` | Becomes the turn ID in SSE mode. In chunked mode it is passed unchanged to the bot. |
| `suggestions_trailer` | boolean | `false` | When `true`, the final `suggestions` are sent as a separate NUL-prefixed trailer in chunked mode, or as a `suggestions` event in SSE mode. |

### Accept header negotiation

- `Accept: text/event-stream` → selects SSE when `stream_format` is absent.
- Any other `Accept` value → chunked framing.

### Not streamed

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
     - `model` (string)
     - `provider` (string)
     - `session_id` (string)
     - `turn_id` (string)
     - `response_time` (integer, ms)
     - `usage` (object)
     - `finish_reason` (string)
     - `stop_reason` (string)
   - `sources` (array, optional)
   - `tool_calls` (array, optional)
   - `a2ui_envelope` (object, optional)
   - `suggestions` (array, optional, only when `suggestions_trailer: false`)
4. **Trailer 1** (optional) — `b"\n\x00"` + JSON with keys:
   - `auth_required` (object)
   - `turn_id` (string)
   - `retry_safe` (boolean)
5. **Trailer 2** (optional) — `b"\n\x00"` + JSON with keys:
   - `suggestions` (array)
   - `turn_id` (string)

#### Error frame

When the stream fails, the final frame is `b"\n\x00"` + JSON with key `error` (string). The exception text is logged only; the client receives only the error message.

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
| `tool_event` | `{"call_id": "...", "tool_name": "...", "turn_id": "...", "seq": 1, "at": "ISO-8601", "event": "started" | "finished" | "failed", ...}` | as each tool lifecycle event happens (real-time) |
| `message` | the envelope dict (same keys as chunked mode) | once, after the last `chunk` and the last `tool_event` |
| `auth_required` | `{"auth_required": {...}, "turn_id": "...", "retry_safe": true}` | after `message`, only when the turn collected an auth requirement |
| `suggestions` | `{"suggestions": [...], "turn_id": "..."}` | after `auth_required`, only with `suggestions_trailer: true` and a non-empty list |
| `done` | `{}` | last frame of a successful stream |
| `error` | `{"error": "Internal streaming error", "turn_id": "..."}` | last frame of a failed stream; no `done` follows |

#### Order

Frames are emitted in this order:

1. Zero or more `chunk` events (text deltas).
2. Zero or more `tool_event` events (real-time tool activity).
3. One `message` event (final envelope).
4. Zero or one `auth_required` event (if auth was required).
5. Zero or one `suggestions` event (if `suggestions_trailer: true` and suggestions exist).
6. One `done` event (success) OR one `error` event (failure).

A stream ends with exactly one of `done` or `error`, except when the client disconnects.

#### Tool event fields

The common fields are:

- `call_id` (string) — unique ID for the tool call.
- `tool_name` (string) — name of the tool.
- `turn_id` (string) — turn identifier.
- `seq` (integer) — sequence number of this event in the turn.
- `at` (string, ISO-8601) — timestamp when the event was emitted.

Additional fields per event type:

- **`started`**:
  - `args_summary` (string) — short summary of the arguments.
- **`finished`**:
  - `duration_ms` (integer) — time from `started` to `finished`.
  - `result_status` (string) — `"success"` or `"failed"`.
  - `result_size_bytes` (integer) — size of the result.
- **`failed`**:
  - `duration_ms` (integer) — time from `started` to `failed`.
  - `error_type` (string) — type of the error.
  - `error_message` (string) — human-readable error message.

#### Keep-alive

While the `ask_stream` loop runs, a background task writes the SSE comment `: keep-alive\n\n` each time `KEEPALIVE_SECONDS` (25 s) pass with no tool event to write. The comment is ignored by SSE parsers. The timer is reset by tool events only, not by text chunks. No keep-alive is written after the flush that precedes the `message` event, and none in chunked mode.

#### Turn id

- In SSE mode: `turn_id = client_message_id or str(uuid.uuid4())`.
- In chunked mode: `client_message_id` is passed unchanged to the bot.
- The turn ID is used for tool-event scope, the `error` event, and `message.metadata.turn_id`.

## Usage Examples

### JavaScript (fetch + ReadableStream)

```javascript
async function streamAgentChat(agentId, query, options = {}) {
  const { streamFormat = 'chunked', message_id = null, suggestions_trailer = false } = options;

  const response = await fetch(`/api/v1/agents/chat/${agentId}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': streamFormat === 'sse' ? 'text/event-stream' : 'application/json',
    },
    body: JSON.stringify({
      query,
      stream: true,
      stream_format: streamFormat,
      message_id,
      suggestions_trailer,
    }),
  });

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
  }

  if (streamFormat === 'chunked') {
    // Parse the chunked-aimessage grammar
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let textDeltas = [];
    let envelope = null;
    let authRequired = null;
    let suggestions = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split('\n\x00');
      buffer = parts.pop(); // Keep the last incomplete part

      for (const part of parts) {
        if (part === '') continue; // Skip empty parts

        // Check if this is the envelope
        if (envelope === null) {
          try {
            envelope = JSON.parse(part);
            console.log('Envelope:', envelope);
          } catch (e) {
            // Not an envelope yet, treat as text
            textDeltas.push(part);
          }
        } else {
          // This is a trailer
          const trailer = JSON.parse(part);
          if (trailer.auth_required) authRequired = trailer.auth_required;
          if (trailer.suggestions) suggestions = trailer.suggestions;
        }
      }
    }

    const fullText = textDeltas.join('');
    return { fullText, envelope, authRequired, suggestions };
  } else {
    // Parse SSE events
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let textDeltas = [];
    let toolEvents = [];
    let envelope = null;
    let authRequired = null;
    let suggestions = null;
    let done = false;
    let error = null;

    while (!done) {
      const { done: readerDone, value } = await reader.read();
      if (readerDone) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (line.startsWith('event: ')) {
          const eventName = line.slice(7);
        } else if (line.startsWith('data: ')) {
          const data = line.slice(6);
          if (data === '') continue;

          try {
            const payload = JSON.parse(data);

            switch (eventName) {
              case 'chunk':
                textDeltas.push(payload.text);
                break;
              case 'tool_event':
                toolEvents.push(payload);
                break;
              case 'message':
                envelope = payload;
                break;
              case 'auth_required':
                authRequired = payload;
                break;
              case 'suggestions':
                suggestions = payload;
                break;
              case 'done':
                done = true;
                break;
              case 'error':
                error = payload;
                done = true;
                break;
            }
          } catch (e) {
            console.error('Failed to parse SSE data:', e);
          }
        } else if (line === '') {
          // Blank line ends an event
        }
      }
    }

    if (error) {
      throw new Error(`Streaming error: ${error.error}`);
    }

    const fullText = textDeltas.join('');
    return { fullText, envelope, toolEvents, authRequired, suggestions };
  }
}

// Example usage
const result = await streamAgentChat('my-agent', 'What is the weather?', {
  streamFormat: 'sse',
  message_id: 'my-turn-id',
  suggestions_trailer: true,
});

console.log('Full text:', result.fullText);
console.log('Envelope:', result.envelope);
console.log('Tool events:', result.toolEvents);
console.log('Auth required:', result.authRequired);
console.log('Suggestions:', result.suggestions);
```

### curl

```bash
curl -N -X POST \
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
- **Error messages** — in SSE mode, the `error` event carries a fixed message `"Internal streaming error"` and the turn ID; the exception text is logged only, never sent to the client.
- **Tool events** — are real-time and every `tool_event` precedes the `message` event. They are emitted on the global lifecycle registry and filtered by `in_turn_scope(turn_id)`.
- **Turn ID** — in SSE mode, `message_id` from the request body becomes the turn ID; otherwise the bot generates one. The turn ID is used for tool-event scope and the `error` event.

## Related

- [Server Layer: BotManager and HTTP Handlers](handlers-and-manager.md) — where `AgentTalk` is routed.
- [AgentTalk](../bots/agent.md) — the agent model behind the endpoint.
