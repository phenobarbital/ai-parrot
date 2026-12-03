---
title: "Voice STT and TTS Endpoints for Agents (FEAT 941)"
summary: "Transcribe speech and narrate text for an agent over HTTP or WebSocket, with subtitles and PBAC."
---

# Voice STT and TTS Endpoints for Agents (FEAT-941)

## Purpose

This page documents the voice endpoints for **speech-to-text (STT)** and **text-to-speech (TTS)** introduced in FEAT-941. These endpoints enable:

- **Narration UIs** (e.g., "talk to the report" tour guides) to transcribe user questions and narrate agent responses with synchronized subtitles.
- **Voice question UIs** to capture speech, transcribe it, and send the text to the agent chat endpoint.
- **Avatar-off narration** where the browser's `speechSynthesis` is replaced by server-side TTS with per-sentence audio and subtitle text.

Both **HTTP** and **WebSocket** transports are available for each operation. The consumer chooses per step; both return the same data models.

## Public API

- [`parrot.handlers.agent_voice`](ref:parrot.handlers.agent_voice) — `POST /api/v1/agents/transcribe/{agent_id}` (STT over HTTP)
- [`parrot.handlers.agent_speak`](ref:parrot.handlers.agent_speak) — `POST /api/v1/agents/speak/{agent_id}` (TTS over HTTP)
- [`parrot.handlers.voice_ws`](ref:parrot.handlers.voice_ws) — WebSocket authentication, session management, PBAC, and close codes
- [`parrot.handlers.transcribe_ws`](ref:parrot.handlers.transcribe_ws) — `GET /ws/transcribe/{agent_id}` (STT over WebSocket)
- [`parrot.handlers.speak_ws`](ref:parrot.handlers.speak_ws) — `GET /ws/speak/{agent_id}` (TTS over WebSocket)

## Configuration & Parameters

### STT Options

| Parameter | Type | Description |
|-----------|------|-------------|
| `stt_backend` | string | Backend: `gemini` (alias `google`), `moonshine`, `faster_whisper`, `openai_whisper` (alias `openai`). Default: `faster_whisper` if not specified. |
| `stt_model` | string | **Gemini only**. Values: `gemini-3.6-flash` (default, ~2.5x faster), `gemini-3.8-flash`. Rejected (HTTP `400` / WS `BAD_REQUEST`) with any other or no backend. |
| `language` | string | BCP-47 language tag (e.g., `es`, `en-US`). Recommended for better accuracy and latency. |

**Backend notes:**

| Backend | Notes |
|---------|-------|
| `gemini` | Recommended. Uses `gemini-3.6-flash` by default. |
| `moonshine` | Local ONNX model. **English only**. Very fast. |
| `faster_whisper` | Local Whisper. Default when `stt_backend` is not sent. |
| `openai_whisper` | Requires `OPENAI_API_KEY` on the server. |

### TTS Options (SpeakRequest)

| Field | Type | Description |
|-------|------|-------------|
| `text` | string | 1–5000 characters. Markdown is flattened to plain text. |
| `tts_backend` | string | `google`, `supertonic`, or `polly`. Default: agent's `speech_backend` or `google`. |
| `voice` | string | Voice ID for the backend (e.g., `Charon`, `Kore`). Pattern: `^[A-Za-z0-9_.-]{1,64}$`. |
| `language` | string | BCP-47 language tag (e.g., `es-ES`). |
| `audio_format` | string | Preferred output: `audio/wav`, `audio/mpeg`, `audio/ogg`. **Google TTS always returns WAV**. |

**Voice precedence:** request > agent `speech_*` attributes > TTS backend default.

### WebSocket Authentication

Both `/ws/transcribe/{agent_id}` and `/ws/speak/{agent_id}` authenticate via:

1. **Subprotocol:** `new WebSocket(url, ['jwt', token])` — the server echoes only `jwt`, never the token.
2. **First-frame auth:** Send `{"type": "auth", "token": "<jwt>"}` within 10 seconds of opening.

The server validates the JWT, loads the **navigator session** from the token payload, and resolves the agent with PBAC (same as HTTP). A valid session is required — not just a valid JWT.

**Session re-check:** While the socket is open, the server re-checks the session every 30 seconds. If the user logs out or the session expires, the socket closes with `4401` (reason: `session_expired`).

### WebSocket Close Codes

| Code | Meaning | Client action |
|------|---------|---------------|
| `4400` | Malformed handshake: the first frame is not a JSON `auth` object | Fix client bug |
| `4401` | Invalid token, no session, auth timeout, or session ended (`session_expired`) | Re-authenticate / re-login |
| `4403` | PBAC denied (user cannot access this agent) | Hide voice feature |
| `4404` | Agent not found | Check `{agent_id}` |
| `4503` | Bot manager unavailable or the agent failed to load (a missing voice backend is an `error` frame: `STT_UNAVAILABLE` / `TTS_UNAVAILABLE`) | Degrade to text |

### Host Auth-Middleware Exclusions

The host server must exclude the WebSocket routes from its auth middleware, exactly as for `/ws/voice` and `/api/v1/forms/*/audio/ws`:

```python
auth.add_exclude_list('/ws/transcribe/*')
auth.add_exclude_list('/ws/speak/*')
```

Without these exclusions, the handshake receives `401` from the middleware before reaching the handler.

## Usage Examples

### STT over HTTP: `POST /api/v1/agents/transcribe/{agent_id}`

```ts
const form = new FormData();
form.append('audio', wavBlob, 'question.wav');  // WAV, WebM, OGG, MP3, M4A, or FLAC
form.append('stt_backend', 'gemini');
form.append('language', 'es');
// form.append('stt_model', 'gemini-3.6-flash');  // Optional: default for gemini

const res = await fetch(`/api/v1/agents/transcribe/${agent}`, {
  method: 'POST',
  headers: { Authorization: `Bearer ${token}` },
  body: form,
});
const { text } = await res.json();  // {"text": "..."} ("" if nothing was said)
```

**Errors:** `400` (invalid backend/model/language, no audio), `502` (backend failed), `503` (backend not installed).

### STT over WebSocket: `/ws/transcribe/{agent_id}`

```ts
const ws = new WebSocket(`${WS_BASE}/ws/transcribe/${agent}`, ['jwt', token]);
ws.binaryType = 'arraybuffer';

ws.onopen = () =>
  ws.send(JSON.stringify({ type: 'start_session', stt_backend: 'gemini', language: 'es' }));

// While recording: send PCM16 16 kHz frames (~100 ms intervals)
recorder.onFrame = (pcm: Int16Array) => ws.send(pcm.buffer);

// When front VAD detects 1.4 s of silence
vad.onSilence = () => ws.send(JSON.stringify({ type: 'stop_recording' }));

ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === 'transcription' && msg.text) {
    askAgent(msg.text);  // POST to /api/v1/agents/chat/{agent}
  }
  if (msg.type === 'error') showError(msg.code, msg.message);
};

ws.onclose = (ev) => { if (ev.code === 4401) reauthenticate(); };
```

**Frame protocol:**

| Direction | Frame | Fields |
|-----------|-------|--------|
| ← server | `connected` | `session_id`, `authenticated` |
| → client | `start_session` | `stt_backend?`, `stt_model?`, `language?` |
| ← server | `session_started` | `session_id`, `input_format: "audio/pcm;rate=16000"`, `stt_backend`, `stt_model`, `language` |
| → client | *binary* | PCM16LE mono 16 kHz |
| → client | `stop_recording` | Closes the utterance (client VAD) |
| → client | `cancel_recording` | Discards the open utterance |
| ← server | `transcription` | `utterance_id`, `text`, `is_final: true`, `duration_ms`, `processing_ms` |
| ← server | `recording_ignored` | `utterance_id`, `reason: "too_short"` |
| ← server | `error` | `code`, `message`, `utterance_id?`, `field?`, `valid?` |

**Error codes:** `BAD_REQUEST`, `SESSION_NOT_STARTED`, `AUDIO_TOO_LONG`, `QUEUE_FULL`, `STT_UNAVAILABLE`, `STT_FAILED`.

**Guards:**

- Utterances under 500 ms are ignored (`recording_ignored`).
- Utterances over `max_audio_duration_seconds` are rejected (`AUDIO_TOO_LONG`).
- At most 8 utterances wait for transcription; the next one is dropped (`QUEUE_FULL`). Resend it once a `transcription` arrives.
- After `end_session`, keep the socket open until `session_ended`: closing earlier discards the pending utterances.
- Transcripts are never logged.

### TTS over HTTP: `POST /api/v1/agents/speak/{agent_id}`

```ts
const res = await fetch(`/api/v1/agents/speak/${agent}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
  body: JSON.stringify({ text: step.text, language: 'es-ES' }),
});
const { text, segments } = await res.json();
await playSegments(segments, (s) => showSubtitle(s.text));

function b64ToBlob(b64: string, type: string): Blob {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

async function playSegments(segments: Segment[], onSegment: (s: Segment) => void) {
  for (const s of segments) {
    onSegment(s);  // Show subtitle for this sentence
    const url = URL.createObjectURL(b64ToBlob(s.audio_base64, s.audio_format));
    const audio = new Audio(url);
    const ended = new Promise((r) => (audio.onended = r));
    await audio.play();
    await ended;
    URL.revokeObjectURL(url);
  }
}
```

**Response (`SpeakResponse`):**

```json
{
  "text": "Las ventas subieron un 12 %.",
  "audio_format": "audio/wav",
  "segments": [
    { "index": 0, "text": "Las ventas subieron un 12 %.", "audio_base64": "UklGR…", "audio_format": "audio/wav", "duration_ms": 1840 }
  ]
}
```

**Errors:** `400` (empty/long text, invalid option), `403` (PBAC), `404` (agent not found), `502` (backend failed), `503` (backend not installed).

### TTS over WebSocket: `/ws/speak/{agent_id}`

```ts
const tts = new WebSocket(`${WS_BASE}/ws/speak/${agent}`, ['jwt', token]);
const queue: Segment[] = [];

function narrate(step: Step) {
  tts.send(JSON.stringify({ type: 'speak', request_id: step.id, text: step.text, language: 'es-ES' }));
}

tts.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === 'speech_segment') {
    queue.push(msg);
    pump();  // Play immediately
  }
  if (msg.type === 'speech_complete') markStepNarrated(msg.request_id);
};
```

**Frame protocol:**

| Direction | Frame | Fields |
|-----------|-------|--------|
| → client | `speak` | `request_id`, plus `SpeakRequest` fields |
| ← server | `speech_segment` | `request_id` + `SpeechSegment` fields (streamed as synthesized) |
| ← server | `speech_complete` | `request_id`, `segments` (count) |
| → client | `cancel` | `request_id?` |
| ← server | `speech_cancelled` | `request_id` |
| ← server | `error` | `code`, `message`, `request_id?`, `field?`, `valid?` |

**Error codes:** `BAD_REQUEST`, `TTS_UNAVAILABLE`, `TTS_FAILED`.

**Supersede rule:** One narration per connection. A new `speak` cancels the running one (emits `speech_cancelled`).

### End-to-End Flow

```
mic → [front VAD, 1.4 s silence] → STT (POST /api/v1/agents/transcribe/{agent} | WS /ws/transcribe/{agent})
                                      └─▶ text → POST /api/v1/agents/chat/{agent} → response + a2ui_envelope

tour step text → TTS (POST /api/v1/agents/speak/{agent} | WS /ws/speak/{agent})
                   └─▶ segments {text, audio} → audio + subtitle + highlight
                   └─▶ (avatar on: LiveAvatar FULL avatar.speak_text, unchanged)
```

## Gotchas

- **Default STT backend is `faster_whisper`.** Send `stt_backend=gemini` explicitly for Gemini transcription.
- **`stt_model` only works with `gemini`.** Sending it with another backend returns `400`.
- **Moonshine is English-only.** Use `gemini` or `faster_whisper` for other languages.
- **Google TTS always returns WAV.** Trust `segment.audio_format` from the response, not the request's `audio_format` preference.
- **Agent voice.** The agent's `speech_voice` applies when narrating with the agent's own backend (`google` for a `gemini` agent). Another `tts_backend` uses its default voice unless you send `voice`.
- **Segments are not always single sentences.** Punctuation-only pieces are skipped, and very choppy texts (over 60 pieces) are packed into longer segments.
- **FULL mode with avatar:** When using ai-parrot STT, **ignore `user.transcription` events** from the avatar to avoid duplicate agent turns. Do not call `/speak` when the avatar is active — use `avatar.speak_text` instead.
- **Session expiry closes the socket.** A navigator logout or session expiry triggers `4401` with reason `session_expired`. Handle this in `onclose` to re-authenticate.
- **Host must exclude WS routes.** Without `/ws/transcribe/*` and `/ws/speak/*` in the auth middleware exclusion list, the handshake fails with `401`.
- **Barge-in:** When the user starts speaking during narration, cancel the current narration (`cancel` on `/ws/speak`, pause local audio, or `avatar.interrupt` with avatar).

## Related

- [LiveAvatar FULL mode (SvelteKit)](liveavatar-fullmode-sveltekit-guide.md) — Avatar-on narration path using `avatar.speak_text`
- [VoiceBot realtime (`/ws/voice`)](voicebot-realtime-frontend-guide.md) — Gemini Live bidirectional audio (different engine)
