# Audio Form Voice Modes — Developer Guide

**Feature**: FEAT-236 (extends FEAT-224)
**Package**: `parrot-formdesigner`
**Min version**: 1.x

> **Prerequisites**: read [`formdesigner-audio-renderer.md`](../outputs/formdesigner-audio-renderer.md)
> for the baseline FEAT-224 architecture. This guide documents the FEAT-236
> extensions: SuperTonic TTS, the VoiceMode taxonomy, hybrid answer flows, and the
> low-confidence STT confirmation gate.

---

## Table of Contents

1. [What Changed in FEAT-236](#1-what-changed-in-feat-236)
2. [Architecture — Hybrid Voice Flow](#2-architecture-hybrid-voice-flow)
3. [Server Setup](#3-server-setup)
   - 3.1 [Basic setup (SuperTonic-first, auto-fallback)](#31-basic-setup-supertonic-first-auto-fallback)
   - 3.2 [Full setup with explicit synthesizer override](#32-full-setup-with-explicit-synthesizer-override)
   - 3.3 [Environment variables for SuperTonic](#33-environment-variables-for-supertonic)
4. [REST Endpoint — Audio Manifest](#4-rest-endpoint-audio-manifest)
   - 4.1 [Request](#41-request)
   - 4.2 [Response — full payload with VoiceMode](#42-response-full-payload-with-voicemode)
5. [VoiceMode Taxonomy](#5-voicemode-taxonomy)
   - 5.1 [Classification table](#51-classification-table)
   - 5.2 [Per-field override via meta](#52-per-field-override-via-meta)
6. [start_session — Extended Payload](#6-start_session-extended-payload)
7. [WebSocket Protocol — Complete Message Reference](#7-websocket-protocol-complete-message-reference)
   - 7.1 [Client → Server messages](#71-client-server-messages)
   - 7.2 [Server → Client messages](#72-server-client-messages)
   - 7.6 [Typed post-processors (FEAT-653)](#76-typed-post-processors-feat-653)
   - 7.7 [Barge-in (hands-free interruption)](#77-barge-in-hands-free-interruption)
8. [Flow Diagrams by VoiceMode](#8-flow-diagrams-by-voicemode)
   - 8.1 [VOICE — spoken or typed answer](#81-voice-spoken-or-typed-answer)
   - 8.2 [PROMPT\_SELECT — narrated + UI selection](#82-prompt_select-narrated-ui-selection)
   - 8.3 [VISUAL\_FALLBACK — inline visual render](#83-visual_fallback-inline-visual-render)
   - 8.4 [STT confidence gate](#84-stt-confidence-gate)
9. [Frontend Integration Guide](#9-frontend-integration-guide)
   - 9.1 [Connecting and authenticating](#91-connecting-and-authenticating)
   - 9.2 [Starting a session with TTS config](#92-starting-a-session-with-tts-config)
   - 9.3 [Rendering a question by VoiceMode](#93-rendering-a-question-by-voicemode)
   - 9.4 [VOICE questions — text and speech answers](#94-voice-questions-text-and-speech-answers)
   - 9.5 [PROMPT\_SELECT questions — UI selection](#95-prompt_select-questions-ui-selection)
   - 9.6 [VISUAL\_FALLBACK questions — inline render + payload](#96-visual_fallback-questions-inline-render-payload)
   - 9.7 [STT confirm flow](#97-stt-confirm-flow)
   - 9.8 [Navigation helpers](#98-navigation-helpers)
   - 9.9 [Playing TTS audio (WAV)](#99-playing-tts-audio-wav)
   - 9.10 [Full vanilla JS reference client](#910-full-vanilla-js-reference-client)
   - 9.11 [React / TypeScript component](#911-react-typescript-component)
10. [Error Codes](#10-error-codes)
11. [Security Considerations](#11-security-considerations)
12. [FAQ](#12-faq)

---

## 1. What Changed in FEAT-236

| Area | FEAT-224 (baseline) | FEAT-236 (this guide) |
|------|--------------------|-----------------------|
| **TTS backend** | Google only | SuperTonic (sub-second ONNX) → Google fallback → text-only |
| **TTS audio format** | `audio/ogg` | `audio/wav` (SuperTonic native) |
| **Field handling** | REST, ARRAY, HIDDEN silently dropped | Only HIDDEN dropped; REST/ARRAY get `VISUAL_FALLBACK`; no required field is lost |
| **Question metadata** | `index, field_id, label, required, field_type, audio, options` | + `voice_mode`, `render_mode`, `sensitive`, `fallback_html` |
| **Answer sources** | `text`, `speech` | + `selection` (PROMPT\_SELECT), `text` reused for visual payload |
| **Client message types** | `start_session`, `answer_text`, `answer_audio` (binary), `skip_question`, `go_back`, `repeat_question`, `end_session`, `ping` | + `answer_selection`, `answer_payload`, `confirm_answer` |
| **Server message types** | `session_started`, `question`, `transcription`, `answer_accepted`, `answer_rejected`, `form_complete`, `session_ended`, `error`, `pong` | + `confirm_request` |
| **STT confidence** | Auto-advance always | Below threshold → `confirm_request` → `confirm_answer` gate |
| **Session config** | `form_id`, `locale` only | + `tts_backend`, `tts_voice`, `tts_mime_format`, `auto_advance`, `enumerate_options`, `stt_confirm_threshold` |
| **Sensitive fields** | Not addressed | Password fields delivered without TTS audio; transcript masked as `[hidden]` |

---

## 2. Architecture — Hybrid Voice Flow

```
Frontend                              Backend (parrot-formdesigner)
   │                                             │
   │  GET /api/v1/forms/{id}/render/audio        │
   ├────────────────────────────────────────────►│  AudioFormRenderer
   │◄── AudioFormManifest (voice_mode per Q) ────┤  classify_voice_mode()
   │                                             │
   │  WS wss://…/forms/{id}/audio/ws             │
   ├────────────────────────────────────────────►│  AudioFormWSHandler
   │  Sec-WebSocket-Protocol: <JWT>              │  ↳ JWT auth
   │                                             │
   │  → start_session { tts_backend: "supertonic", … }
   │◄── session_started                          │  build AudioFormManifest
   │◄── question [0] { voice_mode: "voice", … }  │  SuperTonic TTS (lazy)
   │                                             │
   │  ── VOICE question ─────────────────────────│
   │  (play WAV audio)                           │
   │  [binary frame: recorded speech]            │
   ├────────────────────────────────────────────►│  FasterWhisper STT
   │◄── transcription { text, confidence: 0.95 } │
   │◄── answer_accepted { source: "speech" }     │
   │◄── question [1] { voice_mode: "prompt_select", options: […] }
   │                                             │
   │  ── PROMPT_SELECT question ─────────────────│
   │  (display radio buttons / select list)      │
   │  → answer_selection { field_id, value }     │
   ├────────────────────────────────────────────►│
   │◄── answer_accepted { source: "selection" }  │
   │◄── question [2] { voice_mode: "visual_fallback", fallback_html }
   │                                             │
   │  ── VISUAL_FALLBACK question ───────────────│
   │  (inject fallback_html into DOM)            │
   │  → answer_payload { field_id, value }       │
   ├────────────────────────────────────────────►│
   │◄── answer_accepted                          │
   │◄── form_complete { submission_id, answers } │
   │                                             │
   │  ── Low-confidence STT gate (any VOICE Q) ──│
   │  [binary: low-confidence speech]            │
   ├────────────────────────────────────────────►│
   │◄── transcription { confidence: 0.35 }       │
   │◄── confirm_request { transcript }           │
   │  → confirm_answer { confirmed: true/false } │
   ├────────────────────────────────────────────►│
   │◄── answer_accepted  OR  re-sent question    │
   │                                             │
   └─ WS close ─────────────────────────────────►│
```

### Components involved

| Component | Location | Role |
|-----------|----------|------|
| `AudioFormRenderer` | `renderers/audio.py` | Classifies fields into VoiceMode; builds manifest |
| `classify_voice_mode()` | `renderers/audio.py` | FieldType → VoiceMode lookup (with meta override) |
| `build_audio_synthesizer()` | `renderers/audio.py` | Constructs VoiceSynthesizer (SuperTonic → Google → None) |
| `synthesize_with_fallback()` | `renderers/audio.py` | Per-utterance fallback chain (never raises) |
| `AudioFormWSHandler` | `api/audio_ws.py` | WebSocket session state machine |
| `AudioSessionConfig` | `audio/models.py` | Per-session TTS/STT config |
| `VoiceMode` | `audio/models.py` | `VOICE`, `PROMPT_SELECT`, `VISUAL_FALLBACK` enum |
| `setup_form_api()` | `api/routes.py` | Mounts WS + REST routes on aiohttp app |

---

## 3. Server Setup

### 3.1 Basic setup (SuperTonic-first, auto-fallback)

The simplest production setup: provide `transcriber` and `token_validator`;
let the handler pick the TTS backend lazily.

```python
from aiohttp import web
from parrot_formdesigner.api.routes import setup_form_api
from parrot_formdesigner.services.registry import FormRegistry
from parrot.voice.transcriber.faster_whisper_backend import FasterWhisperBackend
from parrot.voice.handler import TokenValidator
import os

app = web.Application()
registry = FormRegistry(require_tenant=False)

setup_form_api(
    app,
    registry,
    # No synthesizer= here → auto_synthesize=True is set internally.
    # The handler will try SuperTonic first, then Google, then text-only.
    # SUPERTONIC_MODEL_PATH env var controls the ONNX weights path.
    transcriber=FasterWhisperBackend(model_size="base"),
    token_validator=TokenValidator(secret_key=os.environ["JWT_SECRET"]),
)

# Routes now available:
# GET  /api/v1/forms/{form_id}/render/audio
# GET  /api/v1/forms/{form_id}/audio/ws     (WebSocket)
```

### 3.2 Full setup with explicit synthesizer override

Use this when you want to pin a specific backend or inject a test synthesizer.

```python
from parrot.voice.tts.synthesizer import VoiceSynthesizer
from parrot.voice.tts.models import TTSConfig

# Pin SuperTonic explicitly (no auto-detect)
synthesizer = VoiceSynthesizer(
    TTSConfig(
        backend="supertonic",
        mime_format="audio/wav",   # SuperTonic native output
    )
)

setup_form_api(
    app,
    registry,
    synthesizer=synthesizer,     # explicit → auto_synthesize is False
    transcriber=FasterWhisperBackend(model_size="base"),
    token_validator=TokenValidator(secret_key=os.environ["JWT_SECRET"]),
    submission_storage=my_submission_storage,
)
```

### 3.3 Environment variables for SuperTonic

SuperTonic uses an ONNX graph pipeline. No ONNX model is loaded at
route-setup time — everything is lazy on the first `synthesize()` call.

| Variable | Required | Description |
|----------|----------|-------------|
| `SUPERTONIC_MODEL_PATH` | Yes (SuperTonic) | Absolute path to the ONNX weights directory |
| `JWT_SECRET` | Yes (production) | HMAC secret for `TokenValidator` |

If `SUPERTONIC_MODEL_PATH` is unset or the ONNX graph fails to load,
the handler automatically falls back to Google TTS (no exception, only a
`WARNING` log). If Google is also unavailable, questions are delivered
text-only (no `audio` field).

---

## 4. REST Endpoint — Audio Manifest

### 4.1 Request

```
GET /api/v1/forms/{form_id}/render/audio
Authorization: Bearer <jwt>
Accept-Language: es          (optional — determines question locale)
```

Query parameters:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `locale` | `"en"` | BCP 47 locale for label resolution |

### 4.2 Response — full payload with VoiceMode

`200 OK`, `Content-Type: application/json`

```json
{
  "form_id": "customer-intake",
  "title": "Customer Intake Form",
  "total_questions": 5,
  "locale": "en",
  "ws_endpoint": "/api/v1/forms/customer-intake/audio/ws",
  "questions": [
    {
      "index": 0,
      "field_id": "full_name",
      "field_type": "text",
      "label": "What is your full name?",
      "description": "Please include first and last name.",
      "required": true,
      "constraints": { "max_length": 100 },
      "options": null,
      "voice_mode": "voice",
      "render_mode": "voice",
      "sensitive": false,
      "fallback_html": null
    },
    {
      "index": 1,
      "field_id": "department",
      "field_type": "select",
      "label": "Which department do you work in?",
      "description": null,
      "required": true,
      "constraints": null,
      "options": [
        { "value": "eng",  "label": "Engineering" },
        { "value": "mkt",  "label": "Marketing" },
        { "value": "ops",  "label": "Operations" },
        { "value": "hr",   "label": "Human Resources" }
      ],
      "voice_mode": "prompt_select",
      "render_mode": "select",
      "sensitive": false,
      "fallback_html": null
    },
    {
      "index": 2,
      "field_id": "satisfaction",
      "field_type": "nps",
      "label": "How likely are you to recommend us? (0–10)",
      "description": null,
      "required": true,
      "constraints": null,
      "options": null,
      "voice_mode": "prompt_select",
      "render_mode": "select",
      "sensitive": false,
      "fallback_html": null
    },
    {
      "index": 3,
      "field_id": "contract",
      "field_type": "file",
      "label": "Please upload your signed contract.",
      "description": "PDF or image format accepted.",
      "required": false,
      "constraints": null,
      "options": null,
      "voice_mode": "visual_fallback",
      "render_mode": "visual",
      "sensitive": false,
      "fallback_html": "<input type=\"file\" name=\"contract\" accept=\".pdf,.jpg,.png\" />"
    },
    {
      "index": 4,
      "field_id": "password",
      "field_type": "password",
      "label": "Create a PIN",
      "description": null,
      "required": true,
      "constraints": null,
      "options": null,
      "voice_mode": "voice",
      "render_mode": "voice",
      "sensitive": true,
      "fallback_html": null
    }
  ]
}
```

> **Note**: `audio_prompt` (TTS bytes) is **never** serialized to JSON.
> TTS audio is delivered in real-time through the WebSocket as base64
> within each `question` message.

---

## 5. VoiceMode Taxonomy

### 5.1 Classification table

Every field in the form is assigned a `VoiceMode`. The renderer classifies
fields by `FieldType`; a per-field `meta` override wins.

| VoiceMode | `render_mode` | FieldTypes | Session behaviour |
|-----------|---------------|------------|-------------------|
| `VOICE` | `"voice"` | `text`, `email`, `phone`, `number`, `date`, `time`, `textarea`, `url`, `audio`, `password`, `integer`, `float`, `currency`, `zipcode`, `rating`, `duration`, `radio`, `checkbox` | Narrate question → accept `answer_text` (keyboard) or binary frame (speech) |
| `PROMPT_SELECT` | `"select"` | `select`, `multi_select`, `dynamic_select`, `boolean`, `ranking`, `likert`, `nps`, `color` | Narrate question + options → accept `answer_selection` only |
| `VISUAL_FALLBACK` | `"visual"` | `rest`, `remote_response`, `file`, `image`, `location`, `signature`, `transfer_list`, `availability`, `array` | Narrate a bridge prompt → send `fallback_html` inline → accept `answer_payload` |
| *(skipped)* | — | `hidden` | Field is omitted from the question list entirely |

### 5.2 Per-field override via meta

Any field can override its VoiceMode by setting `meta.voice_mode` in the
`FormField` definition. This is useful for custom field types or exceptional
cases (e.g. force a `boolean` to become `VOICE` for natural language parsing).

```python
from parrot_formdesigner.core.schema import FormField
from parrot_formdesigner.core.types import FieldType

# Force a boolean to VOICE mode (non-default)
agree_field = FormField(
    field_id="agree",
    field_type=FieldType.BOOLEAN,
    label="Do you agree to the terms?",
    required=True,
    meta={"voice_mode": "voice"},   # override: will accept text answer
)

# Force a text field to visual (e.g. rich text editor)
rich_field = FormField(
    field_id="bio",
    field_type=FieldType.TEXTAREA,
    label="Tell us about yourself",
    meta={"voice_mode": "visual_fallback"},
)
```

Invalid override values are logged as warnings and fall back to the default
FieldType classification.

---

## 6. start_session — Extended Payload

FEAT-236 adds optional TTS/STT configuration keys to `start_session`.
All keys are optional; omitted keys use the model defaults.

```json
{
  "type": "start_session",
  "form_id": "customer-intake",
  "locale": "es",

  "tts_backend": "supertonic",
  "tts_voice": null,
  "tts_mime_format": "audio/wav",
  "auto_advance": true,
  "enumerate_options": true,
  "stt_confirm_threshold": 0.6
}
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `form_id` | string | (from URL) | Form to load. If omitted uses the `{form_id}` URL param. |
| `locale` | string | `"en"` | BCP 47 locale for label resolution and TTS language. |
| `tts_backend` | `"supertonic"` \| `"google"` | `"supertonic"` | Preferred TTS backend. The handler falls back automatically when the preferred backend is unavailable. |
| `tts_voice` | string \| null | `null` | Optional voice name forwarded to the TTS backend. |
| `tts_mime_format` | string | `"audio/wav"` | MIME type of the TTS output. `audio/wav` is the SuperTonic native format. Change to `"audio/ogg"` for the Google backend. |
| `auto_advance` | boolean | `true` | When `true`, advance to the next question immediately after a valid answer. |
| `enumerate_options` | boolean | `true` | When `true`, read option labels aloud for `PROMPT_SELECT` questions: *"Choose one: Engineering, Marketing, Operations."* |
| `stt_confirm_threshold` | float 0–1 | `0.6` | STT confidence below this value triggers a `confirm_request` instead of auto-advancing. |
| `form_uid` | string | (from URL) | v2: form to load (replaces `form_id`). |
| `protocol_version` | int | `1` | `2` enables the additive v2 wire (section 7.3): `audio_segment` binary frames instead of base64 `audio`, strict inbound validation. |
| `prefetch` | boolean | `true` | v2: push the next questions' audio segments ahead of time. `false` keeps base64 `audio` in `question`. |
| `resume_session_id` | string \| null | `null` | v2: resume a saved session (answers, phase, cursor); replies `session_resumed`. Errors: `RESUME_FORBIDDEN`, `RESUME_UNAVAILABLE`, `RESUME_STALE`, `SESSION_ACTIVE` (which now carries the holder's `session_id` + `form_uid`, see section 10). |
| `timezone` | string \| null | `null` | FEAT-653: client IANA timezone (e.g. `America/New_York`). Relative spoken dates ("tomorrow", "next Friday") resolve in it; absent or invalid (logged and ignored) → UTC, and relative dates are sent to confirmation. Send it on every start **and** on resume; it is never restored from a snapshot. |
| `submit_mode` | `"server"` \| `"client"` | `"server"` | v2: `"client"` makes `review_confirm` validate and reply `answers_ready` without persisting anything (the host submits). `client` with `protocol_version: 1` is rejected with `INVALID_MESSAGE`. |

### Form-level voice settings (`FormSchema.voice`)

Form authors configure voice behaviour on `FormSchema.voice` (`VoiceFormConfig`); the client-relevant keys are
below. Hands-free keys reach the client in `session_started.hands_free` (section 7.3).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `hands_free.auto_record` | boolean | `true` | Auto-open the microphone when the last narration segment of a question ends. |
| `hands_free.silence_ms` | int ≥ 0 | `1200` | End-of-speech silence that stops the recording. |
| `hands_free.barge_in` | boolean | `true` | Ceiling for barge-in: the client MAY keep the mic armed during narration and cancel playback on speech onset (section 7.7). |
| `hint_pause_ms` | int ≥ 0 | `600` | `pause:<ms>` between the question label and its hint. |
| `option_pause_ms` | int ≥ 0 | `500` | `pause:<ms>` between enumerated options (not after the intro nor after the last one; `0` removes the pauses). Provisional default, to be calibrated end to end. |
| `max_recording_seconds` | int ≥ 1 | `60` | Maximum length of one recording. |
| `enumerate_options` | boolean | `true` | Narrate options item by item; `false` narrates only a count. |

Per-field overrides live under `meta.voice` of a field: `pause_ms` (label→hint gap), `option_pause_ms`
(gap between options of that field; wins over the form value, `0` allowed) and `enumerate`
(`auto` \| `always` \| `never` \| `count_only`). There is no per-session override of `barge_in` or
`option_pause_ms` in `start_session`.

---

## 7. WebSocket Protocol — Complete Message Reference

### 7.1 Client → Server messages

All text frames are JSON with a `"type"` field. Binary frames are raw audio.

---

#### `start_session`

Opens the audio form session. Must be the first message after authenticating.
See §6 for the full payload.

```json
{
  "type": "start_session",
  "form_id": "customer-intake",
  "locale": "en",
  "tts_backend": "supertonic",
  "enumerate_options": true,
  "stt_confirm_threshold": 0.6
}
```

---

#### `answer_text`

Submits a typed (keyboard) answer to the current `VOICE` question.

```json
{
  "type": "answer_text",
  "field_id": "full_name",
  "value": "Jane Smith"
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `field_id` | Yes | Must match the `field_id` of the current question |
| `value` | Yes | Answer string |

---

#### Binary frame — speech answer (`answer_audio`)

For `VOICE` questions, send a raw binary WebSocket frame containing the
recorded audio. No JSON wrapper — just the bytes directly.

```javascript
ws.send(audioBlob);          // Blob from MediaRecorder
// or
ws.send(audioArrayBuffer);   // ArrayBuffer
```

Supported formats: `audio/webm`, `audio/mp4`, `audio/ogg`.

---

#### `answer_selection`

Submits a UI selection for a `PROMPT_SELECT` question. Supports both
single-select (`value`) and multi-select (`values`).

**Single select:**
```json
{
  "type": "answer_selection",
  "field_id": "department",
  "value": "eng"
}
```

**Multi-select:**
```json
{
  "type": "answer_selection",
  "field_id": "tags",
  "values": ["backend", "python", "async"]
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `field_id` | Yes | Must match current question's `field_id` |
| `value` | One of | Single option value (must be in the question's `options` list) |
| `values` | One of | Array of option values (for `multi_select` fields) |

Multi-select values are stored as a comma-joined string: `"backend,python,async"`.

---

#### `answer_payload`

Submits the value collected from an inline `VISUAL_FALLBACK` field.

```json
{
  "type": "answer_payload",
  "field_id": "contract",
  "value": "https://storage.example.com/uploads/contract-12345.pdf"
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `field_id` | Yes | Must match current question's `field_id` |
| `value` | Yes | Value collected by the inline visual field (URL, blob reference, etc.) |

---

#### `confirm_answer`

Confirms or rejects a low-confidence STT transcript after a `confirm_request`.

```json
{
  "type": "confirm_answer",
  "field_id": "full_name",
  "confirmed": true
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `field_id` | No | Field ID being confirmed (validated against pending answer) |
| `confirmed` | Yes | `true` → store and advance; `false` → discard and re-send question |

---

#### `skip_question`

Skips the current optional question. Returns `answer_rejected` for required fields.

```json
{ "type": "skip_question" }
```

---

#### `go_back`

Navigates to a previous question to re-answer it.

```json
{ "type": "go_back" }
```
```json
{ "type": "go_back", "to_index": 0 }
```

| Field | Required | Description |
|-------|----------|-------------|
| `to_index` | No | Zero-based question index to return to. Omit to go back one question. |

---

#### `repeat_question`

Requests the server to re-send the current question (replay TTS audio).

```json
{ "type": "repeat_question" }
```

---

#### `end_session`

Aborts the session without submitting.

```json
{ "type": "end_session" }
```

---

#### `ping`

Keep-alive heartbeat. The server heartbeats every 30 s; send `ping` every 20 s.

```json
{ "type": "ping" }
```

---

### 7.2 Server → Client messages

---

#### `session_started`

Confirms the session was created. The first `question` follows immediately.

```json
{
  "type": "session_started",
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "total_questions": 5,
  "title": "Customer Intake Form"
}
```

---

#### `question`

Delivers the next question to render. Always includes `voice_mode` and
`render_mode` (FEAT-236). Fields present depend on the question type.

```json
{
  "type": "question",
  "index": 1,
  "field_id": "department",
  "label": "Which department do you work in?",
  "required": true,
  "field_type": "select",
  "description": null,

  "voice_mode": "prompt_select",
  "render_mode": "select",
  "sensitive": false,

  "audio": "UklGRiQAAABXQVZFZm10IBAAAA…",
  "options": [
    { "value": "eng", "label": "Engineering" },
    { "value": "mkt", "label": "Marketing" },
    { "value": "ops", "label": "Operations" }
  ],
  "fallback_html": null
}
```

| Field | Always present | Description |
|-------|---------------|-------------|
| `type` | Yes | `"question"` |
| `index` | Yes | Zero-based question position |
| `field_id` | Yes | ID to use in answer messages |
| `label` | Yes | Question text (resolved to session locale) |
| `required` | Yes | `true` if mandatory |
| `field_type` | Yes | Raw `FieldType` value (`"text"`, `"select"`, `"file"`, …) |
| `voice_mode` | Yes | `"voice"`, `"prompt_select"`, or `"visual_fallback"` |
| `render_mode` | Yes | `"voice"`, `"select"`, or `"visual"` |
| `sensitive` | Yes | `true` for password fields — mute TTS read-back, mask transcript |
| `description` | Only if set | Help text |
| `audio` | Only if TTS succeeded | Base64-encoded WAV bytes |
| `options` | PROMPT\_SELECT only | `[{"value": "...", "label": "..."}]` |
| `fallback_html` | VISUAL\_FALLBACK only | Pre-rendered single-field HTML to inject |

**Audio format note**: SuperTonic outputs `audio/wav` (44.1 kHz, 16-bit PCM).
When Google TTS is active the format is `audio/ogg`. Always decode generically:

```javascript
const mimeType = question.field_type === "audio/wav" ? "audio/wav" : "audio/ogg";
// or just use a generic Blob and let the browser detect
const blob = new Blob([bytes]);
```

---

#### `transcription`

Sent before `answer_accepted` when the answer came from a binary audio frame.
Allows the UI to display the transcript as it was captured.

```json
{
  "type": "transcription",
  "field_id": "full_name",
  "text": "Jane Smith",
  "confidence": 0.97
}
```

> For `sensitive` fields the `text` is `"[hidden]"` regardless of the actual
> transcript. The real value is stored server-side.

---

#### `confirm_request`

Sent instead of `answer_accepted` when the STT `confidence` is below the
`stt_confirm_threshold`. The client must ask the user to confirm or repeat.

```json
{
  "type": "confirm_request",
  "field_id": "full_name",
  "transcript": "Jane Smith",
  "confidence": 0.35
}
```

The session is paused. No other answer is accepted until `confirm_answer` is sent.

> For `sensitive` fields `transcript` is `"[hidden]"`.
>
> FEAT-653 (v2 only): `value` is the post-processed candidate (see §7.6) and `refined_by` is `"rules"` or `"llm"`. Show `value`, not `transcript`, as the editable candidate. Both are omitted for sensitive fields and for answers that were not post-processed.

---

#### `answer_accepted`

Confirms a valid answer was stored. `source` indicates how it was received.

```json
{
  "type": "answer_accepted",
  "field_id": "full_name",
  "value": "Jane Smith",
  "source": "speech"
}
```

`source` values: `"text"` (keyboard), `"speech"` (STT), `"selection"` (UI).

> For `sensitive` fields the `value` field is **omitted** from the response.

---

#### `answer_rejected`

The answer failed validation (required field empty, invalid option, etc.).
The session does not advance — the same question is still active.

```json
{
  "type": "answer_rejected",
  "field_id": "department",
  "reason": "'invalid_dept' is not a valid option"
}
```

FEAT-653: for a spoken value that cannot be valid, `code` is `INVALID_EMAIL` or `INVALID_VALUE` and the optional `value` carries the best-effort candidate (v2 only, omitted for sensitive fields) so the client can prefill an editable input. See §7.6.

NAV-10726 (v2): a `NO_MATCH` rejection is spoken. `audio_keys` lists the segments to play, in order: `sys:no_match` (synthesised at `start_session`), then the valid options:

- yes/no question: its own `q:<field_uid>:options` segment ("Please answer yes or no."), already sent with the question;
- choice question: `q:<field_uid>:reject` — "The options are: <enabled labels>.", or the option count when the field's voice `enumerate` is `count_only` or it has more than 6 enabled options; nothing for `enumerate: never`. The server sends this segment as an `audio_segment` BEFORE the `answer_rejected` frame, again only when its text changed.
- when the rejection says the option count and the question itself already said the same words (its `q:<field_uid>:options` segment), the rejection reuses that segment instead of a new `:reject` one, as long as the audio sent for it still says the same count.

The rejection policy does not follow the question's narration: with `enumerate: auto` and a form-level `enumerate_options = false`, the question says only "There are N options on screen.", but a rejection for a list of 6 or fewer still reads the labels. A rep who answers by ear needs the labels at that point.

`error` carries the same words as text. A client plays only the keys it received audio for, then opens the mic again (hands-free), the same way it does after a question. v1 clients never see `audio_keys`, and their `error` stays the plain no-match phrase, without the options.

```json
{"type": "answer_rejected", "field_id": "field_02", "code": "NO_MATCH",
 "error": "Sorry, I could not match that answer. Please try again. Please answer yes or no.",
 "audio_keys": ["sys:no_match", "q:15ad907e-2359-5306-98fa-94a29a460cce:options"]}
```

---

#### `form_complete`

All questions answered. The form has been submitted to storage (when configured).

NAV-10726 (v2): `audio_keys` is `["sys:submitted"]`, the spoken success line "Your form has been submitted successfully." (synthesised at `start_session`). A client plays it after it closes the session. v1 clients never see `audio_keys`.

```json
{
  "type": "form_complete",
  "submission_id": "sub_a1b2c3d4",
  "answers": {
    "full_name":    { "value": "Jane Smith",     "source": "speech" },
    "department":   { "value": "eng",            "source": "selection" },
    "satisfaction": { "value": "9",              "source": "selection" },
    "contract":     { "value": "https://…/doc",  "source": "text" }
  }
}
```

`submission_id` is `null` if no `submission_storage` was configured or if the
store write failed (a `WARNING` is logged; the session still completes normally).

---

#### `answers_ready`

Terminal message of a session started with `submit_mode: "client"` (protocol v2 only). It replaces
`form_complete`: on `review_confirm` the server runs the same deterministic validation (and the plausibility
rules already applied before submit) but **persists nothing**, then completes the session (snapshot and active
marker are released, as after `form_complete`).

```json
{
  "type": "answers_ready",
  "data": {
    "qty":   { "answer": 520, "transcript": "five hundred twenty", "blob_ref": "voice-…" },
    "email": "a@b.co"
  },
  "plausibility_summary": { "status": "ok", "threshold": 0.7, "items": {} }
}
```

`data` is exactly what the submission pipeline would have stored: validator-sanitized values, voice evidence
envelopes (with `blob_ref` to the stored recording when `store_recordings` is on) and plausibility verdicts
attached to the envelopes. `plausibility_summary` is omitted when no plausibility report exists.
Validation failures behave as in server mode: `validation_errors` and the first failing field is re-asked.

**Host responsibilities**

- The host submits `data` through its own endpoint (for FieldSync, the execution Action submit). There is no
  "submit later" message and parrot knows nothing about Actions, visits or events.
- Idempotency (e.g. a `client_request_id`) and Action/visit linking belong to the host.
- `answers_ready` is terminal like `form_complete`; no `session_ended` follows.
- `data` includes sensitive values the client typed on the same connection (they are never spoken or recorded).
  `answers_ready` is never logged by the server; the host must treat it accordingly.
- `submit_mode: "client"` requires `protocol_version: 2`; with v1 the server replies `INVALID_MESSAGE`
  (`submit_mode client requires protocol v2`). A resumed session keeps the mode it was started with.

---

#### `session_ended`

Confirmation of `end_session` (client abort).

```json
{ "type": "session_ended", "session_id": "550e8400-…" }
```

---

#### `error`

Protocol or internal error. Connection stays open unless `code` is
`AUTH_REQUIRED` (auto-close).

```json
{ "type": "error", "code": "FORM_NOT_FOUND", "message": "Form 'x' not found" }
```

---

#### `pong`

Response to `ping`.

```json
{ "type": "pong" }
```

### 7.3 Protocol v2 — additive messages (FEAT-649)

> **FEAT-654**: `hands_free.barge_in`, per-option narration segments (`options_intro`, `opt:<n>`, kind `option`)
> and `option_pause_ms` are additive; see sections 6 and 7.7.

Negotiated by `start_session.protocol_version: 2`. A client that omits `protocol_version` keeps the v1 wire
(base64 `audio` inside `question`). v2 inbound messages reject unknown keys; v1 messages ignore them.
The source of truth for every shape below is `parrot_formdesigner/audio/events.py`. Optional keys that have no
value are **omitted** from the JSON (never `null`). Sensitive fields never carry their value on the wire (S8) and
no `data_url` is ever sent by the server (AC8).

#### `audio_segment`

Header frame; the **next binary frame** carries the audio bytes for `key`. Buffer by `key` and play the
`audio_keys` of each `question` in order (`pause:<ms>` keys are client-side timers and never get a header
nor a binary frame). `kind` is one of `question`, `hint`, `options`, `option`, `system`, `review`.

Key grammar: `q:<uid>:label | hint | options | options_intro | opt:<n>`, `pause:<ms>`, `sys:*`, `review:*`.
An enumerated select question is narrated one segment per option:
`q:<uid>:label`, [`pause`, `q:<uid>:hint`], `q:<uid>:options_intro` (kind `options`), `q:<uid>:opt:1`,
`pause:<option_pause_ms>`, `q:<uid>:opt:2`, … (kind `option`). Count-only narration, `enumerate: never` and
boolean questions keep the single `q:<uid>:options` segment. Protocol v1 / `prefetch: false` inline audio is
unchanged: one `audio` with the whole narration in order.

```json
{"type": "audio_segment", "key": "q:3f2a…:label", "mime": "audio/wav", "kind": "question", "text": "What is your name?"}
{"type": "audio_segment", "key": "q:3f2a…:opt:2", "mime": "audio/wav", "kind": "option", "text": "2, Beta."}
```

#### `review_confirm`

Client → server. Sent from the review phase: `confirmed: true` submits, `false` keeps reviewing.

```json
{"type": "review_confirm", "confirmed": true}
```

#### `review_edit`

Client → server. Jump back to one field from the review ("Change 3" by voice or a UI button).

```json
{"type": "review_edit", "field_id": "email"}
```

#### `plan_updated`

Emitted when dependencies (`visible_if`, `required_if`, `computed`) change the question plan.

```json
{"type": "plan_updated", "order": ["name", "country", "state"], "hidden": ["company"], "cleared": ["state"],
 "required_changed": {"state": true}, "hidden_by_cap": []}
```

#### `section_enter`

Sent the first time the cursor enters a section.

```json
{"type": "section_enter", "section_uid": "contact", "title": "Contact details"}
```

#### `question_skipped`

```json
{"type": "question_skipped", "field_id": "phone", "reason": "skipped"}
```

#### `answer_cleared`

A previously accepted answer was discarded (its field became hidden, or the user went back).

```json
{"type": "answer_cleared", "field_id": "state"}
```

#### `command_ack`

Sent after a recognised hands-free voice command (see 7.4); the usual effect message follows.

```json
{"type": "command_ack", "command": "repeat", "field_id": "name"}
```

#### `review_start`

Opens the final review. `answer_text` of a sensitive field is masked and `sensitive` is `true`.

```json
{"type": "review_start", "items": [
  {"position": 1, "field_id": "name", "label": "Name", "answer_text": "Ana Pérez", "skipped": false,
   "flagged": false, "sensitive": false},
  {"position": 2, "field_id": "age", "label": "Age", "answer_text": "212", "skipped": false,
   "flagged": true, "sensitive": false}
]}
```

#### `review_item`

One review line, sent when a single item is re-announced or changed (same `ReviewItemData` shape as above).

```json
{"type": "review_item", "item": {"position": 2, "field_id": "age", "label": "Age", "answer_text": "21",
 "skipped": false, "flagged": false, "sensitive": false}}
```

#### `review_prompt`

The closing question of the review ("Say yes to send, or change and a number").

```json
{"type": "review_prompt", "text": "Everything correct? Say send, or change followed by a number.",
 "audio_keys": ["review:intro", "review:1", "review:2", "review:close"]}
```

NAV-10726: `audio_keys` is the review in reading order: `review:intro`, one `review:<position>` per item, then one `review:flag:<position>` per flagged answer, then `review:close`. All of them arrive as `audio_segment` frames before `review_prompt`. A client reads them aloud, then listens for the reply.

A short re-prompt during the review (after an unrecognised reply, after a command such as "help", or after a declined stop) carries `audio_keys: ["sys:review_all_correct"]`, the closing question alone (synthesised at `start_session`). The client plays it and listens again; it does not re-read the items.

#### `plausibility_result`

Informational. `status` is `ok`, `skipped` or `blocked`; `items` is keyed by `field_id`. See 7.5.

```json
{"type": "plausibility_result", "status": "ok",
 "items": {"age": {"plausible": false, "confidence": 0.31, "reason": "Age 212 is not realistic"}}}
```

#### `validation_errors`

The deterministic validator rejected the submission; the server re-asks `first_field_id`.

```json
{"type": "validation_errors", "errors": {"email": ["Invalid email"]}, "first_field_id": "email"}
```

#### `session_resumed`

Reply to `start_session{resume_session_id}` instead of `session_started`'s first question (the question for
`cursor` follows). `phase` is the engine phase the snapshot was taken in.

```json
{"type": "session_resumed", "session_id": "9b1c…", "phase": "asking", "cursor": "email", "answered": ["name"]}
```

#### Active-session marker and resume TTLs (FEAT-655)

A user has one active session at a time. When a second `start_session` is refused, the error carries the
holder (only when it belongs to the same tenant; otherwise, or for a legacy marker, only `code`/`message`):

```json
{"type": "error", "code": "SESSION_ACTIVE", "message": "Another session is already active",
 "session_id": "9b1c…", "form_uid": "7f3a…"}
```

Recommended client flow: show *Continue where you left off* and connect to that `form_uid`'s WS with
`start_session{form_uid, resume_session_id: session_id}`. To discard the session instead, resume it and send `end`.

- The snapshot lives `voice.resume_ttl_seconds` (per form, default 3600 s).
- The active marker lives `active_ttl_seconds` = 600 s after the last saved answer (refreshed on every save), so a
  session lost to a server crash stops blocking within 10 minutes.
- The `/partial` mirror keeps its own TTL (`PartialSaveStore`, 3600 s).
- **Second-device caveat**: continuing on device B while device A's connection is still open puts both on one
  session; the first conflicting save closes one of them with `RESUME_CONFLICT` (no takeover arbitration yet).

#### v2 additions to existing messages

`start_session` keys are listed in section 6.

`session_started`:

| Key | Type | Notes |
|---|---|---|
| `protocol_version` | int | `2` when negotiated, else `1` |
| `hands_free` | `{auto_record: bool, silence_ms: int, barge_in: bool}` | omitted when hands-free is not configured; `barge_in` is a ceiling — see section 7.7 |
| `max_recording_seconds` | int | client must stop recording after this |
| `prefetch_count` | int | number of upcoming questions whose segments are pushed ahead |

`question`:

| Key | Type | Notes |
|---|---|---|
| `audio` | string | base64; **only** for v1 or `prefetch: false` |
| `section_uid` | string | section the field belongs to |
| `hint` | string | field hint text |
| `ui_cue` | `{control, focus, highlight, submit_via}` | which control to focus; `submit_via` is `voice`, `control` or `both` |
| `answer_modes` | string[] | accepted answer channels |
| `narration` | `{text, audio_keys[], segments{}}` | `audio_keys` are played in order; `segments` maps key to text |

`answer_accepted`: adds optional `matched` (`{value, label, method, score}`, `method` one of `exact`, `ordinal`,
`yes_no`, `numeric`, `contains`, `fuzzy`, `llm`) and `blob_ref` (stored recording reference). `value` is omitted for
sensitive fields.

`confirm_request`: adds optional `matched` and `alternatives` (list of the same match shape), FEAT-653 `value` and `refined_by` (§7.6), and `purpose`
(`"answer"` default, or `"stop"` when the server asks the user to confirm a spoken STOP; for `"stop"` answer with
`confirm_answer{confirmed}` — yes ends the session, no resumes; `field_id` may be `""` during review).

`form_complete`: adds optional `stored_in` and `plausibility_summary` (object).

### 7.4 Hands-free commands

In protocol v2 the engine classifies a transcript as a command when the whole utterance (at most 4 words after
normalisation) matches a phrase of the locale lexicon (`audio/narration/templates/<locale>/narration.yaml`;
fuzzy match at 0.9 or better). A recognised command produces `command_ack`, then the effect message.

| Command | en phrases | es phrases | Effect | Phase |
|---|---|---|---|---|
| `repeat` | repeat, say again, again, repeat that | repetir, repite, otra vez, de nuevo | re-send the current `question` | any |
| `back` | back, go back, previous | atrás, regresar, volver, anterior | previous question | any |
| `skip` | skip, skip it, pass | saltar, salta, omitir, paso | skip (required fields answer `REQUIRED`) | any |
| `next` | next, continue | siguiente, continuar | like `skip` for optional fields | any |
| `help` | help | ayuda | repeat the question | any |
| `stop` | stop, cancel, quit | detener, parar, cancelar, salir | `session_ended` | any |
| `yes` / `no` | yes, ok, okay, correct / no, incorrect | sí, si, ok, vale, correcto / no, incorrecto | answer a `confirm_request` | confirming, review |
| `send` | send, submit (+ review confirmations) | enviar, mandar (+ confirmations) | submit from the review | review |
| `change` | change, edit (+ "change N") | cambiar, corregir (+ "cambiar N") | `review_edit` of item N | review |

Precedence: an exact option match always beats a command, so an option labelled "Next" is selected, not
executed. Commands and option answers spoken mid-enumeration (including a barge-in, section 7.7) go through the
same pipeline as any other recording. Commands are not recognised once the session is submitting, complete or aborted, and `yes`, `no`, `send`
and `change` only count in the confirming and review phases. A command that is recognised but cannot run emits
`error` `COMMAND_NOT_AVAILABLE`. Commands can be switched off per form or per field with
`meta.voice.commands: "off"` (default `"on"`); then the utterance is treated as an answer.

### 7.5 LLM answer plausibility

When the form enables `llm_validation` (form level `enabled`, overridable per field), the audio engine runs **one
batched LLM call** after the last question, before the review (phase `plausibility`), and a delta call for only the
changed answers after a `review_edit`. The result is sent as `plausibility_result`; low-confidence answers
(below `threshold`, default 0.7) are marked `flagged: true` in `review_start` and the review prompt mentions them.
Plausibility is advisory: a flag never blocks the submission by itself.

What is sent to the model: label, description, hint, field type, options and the scalar answer. Sensitive fields,
blobs, files and `data_url` values are **never** sent (S8); field types listed in `exclude_field_types` are skipped.

`on_error` decides what happens when the LLM call fails or times out (`timeout_s`):

| `on_error` | Behaviour |
|---|---|
| `skip` (default) | `plausibility_result` with `status: "skipped"` and a `reason`; the review continues |
| `block` | `error` `PLAUSIBILITY_UNAVAILABLE`; nothing is stored and the review stays open, `review_confirm` re-runs the check (it never submits an unchecked answer set) and repeats the error while the LLM stays unavailable |

The same check is available over HTTP (additive, for the visual renderer):

- `POST /api/v1/{tenant}/forms/{form_uid}/validate` with `{"data": {...}, "llm_validation": true}` (or query
  `?llm_validation=true`) returns the usual `{is_valid, errors}` plus a `plausibility` block.
- `POST /api/v1/{tenant}/forms/{form_uid}/data` returns the same `plausibility` block alongside the submission.

```json
{"is_valid": true, "errors": {}, "plausibility": {"status": "ok", "threshold": 0.7, "model": "gemini-3.8-flash",
 "latency_ms": 640, "items": {"age": {"plausible": false, "confidence": 0.31, "reason": "Age 212 is not realistic"}}}}
```

With `on_error: "block"` and an LLM failure these endpoints answer `503` with
`{"error": "...", "code": "PLAUSIBILITY_UNAVAILABLE"}` and a `Retry-After: 30` header. Low confidence never changes
the HTTP status.

### 7.6 Typed post-processors (FEAT-653)

Every **spoken free-form answer** (a transcript that is neither a command nor an option match) goes through a
**post-processor** chosen by the field type. It turns what was heard into the canonical value the submit gate
(`FormValidator`) accepts, so nothing is stored as words and nothing invalid is stored.

- **Spoken answers only.** Typed answers (`answer_text`, including a correction typed while confirming) are stored
  exactly as typed. The one exception is EMAIL: a non-empty typed email that does not match the gate's
  `EMAIL_PATTERN` is rejected with `INVALID_EMAIL`.
- Each normalizer accepts both the written form Whisper usually produces ("0,4,12,523,573", "3/12", "john@gmail.com",
  "$25") and the spoken-word form ("john at gmail dot com", "twenty five", "next Friday"). The spoken-token tables
  live in the `en` / `es` narration YAML (`lexicon.spoken`). A phrase a locale's tables do not cover goes to
  confirmation, never to a wrong value.
- Option fields (SELECT, MULTI_SELECT, BOOLEAN, NPS, LIKERT) keep going through option matching, and TEXT, TEXT_AREA,
  URL, MASKED, LOCATION and other types pass through unchanged.

#### Canonical values

| Field type | Canonical value | Goes to confirmation (`confirm_request.value`) when | Rejected (re-asked) when |
|---|---|---|---|
| `EMAIL` | lowercase `str` matching `EMAIL_PATTERN` | — | not exactly one `@`, or no pattern match (`INVALID_EMAIL`) |
| `PHONE` | optional leading `+`, then digits only (leading zeros kept) | — | fewer than 7 digits, or no digits (`INVALID_VALUE`) |
| `INTEGER` | `int` | — | no number, several numbers, non-integral |
| `NUMBER` | `int` when integral, else `float` | — | no number, several numbers |
| `DATE` | `"YYYY-MM-DD"` | relative phrase with no valid timezone (resolved in UTC); numeric date valid in both orders, e.g. `3/4` (candidate uses the locale order) | no parse, impossible date |
| `TIME` | `"HH:MM"` (24 h) | hour 1–12 with no am/pm (candidate keeps the literal hour) | no parse, out of range |
| `DATETIME` | `"YYYY-MM-DDTHH:MM"` (naive, client local time, like HTML `datetime-local`) | either part needs confirmation | either part rejected |

Examples: phone `"0,4,12,523,573"` → `"0412523573"`; `"plus one 555 0100"` → `"+15550100"`; email
`"john at gmail dot com"` → `"john@gmail.com"`; `"twenty five"` → `25`; with the client in `America/New_York`,
`"next Friday"` said on Monday 2026-10-12 → `"2026-10-16"`.

Weekday phrases (bare, `this <weekday>`, `next <weekday>`) all mean the nearest occurrence **after** today;
`last <weekday>` the nearest one before. Numeric dates follow the locale order (`en` month/day, `es` day/month);
ISO `YYYY-MM-DD` is accepted everywhere. A relative date is certain only when `start_session.timezone` is valid: with a missing or invalid timezone the
server never guesses UTC — any relative phrase (today, tomorrow, yesterday, weekday names, next/this/last …, and
their Spanish equivalents) yields a `confirm_request`; absolute dates and times are unaffected.

#### Decision matrix

| Candidate status | `confirm: "always"` | STT low¹ | LLM low² | Outcome |
|---|---|---|---|---|
| rejected | any | any | any | `answer_rejected` (`INVALID_EMAIL` for EMAIL, else `INVALID_VALUE`) with the candidate in `value`; the question stays active |
| confirm | any | any | any | `confirm_request` with `value` — **even with `confirm: "never"`** |
| accepted | yes | any | any | `confirm_request` |
| accepted | no | yes | any | `confirm_request` (unchanged FEAT-649 rule) |
| accepted | no | no | yes | `confirm_request` |
| accepted | no | no | no | `answer_accepted` with the canonical value |

¹ `confidence < stt_confirm_threshold` and `confirm` ≠ `"never"`. ² the candidate came from the LLM with
`confidence < llm_refine_threshold`.

Behaviour change to be aware of: with `confirm: "never"` a post-processed value that needs confirmation is still
confirmed, and a rejected one is re-asked instead of being stored raw. "Yes" (`confirm_answer{confirmed: true}`)
stores the candidate; a rejected value is **never** offered as a "yes". `raw_transcript` always keeps the words.

#### Settings

| Where | Key | Default | Meaning |
|---|---|---|---|
| field `meta.voice` | `normalize` | `true` | `false` stores the raw transcript for this field (no rules post-processor) |
| field `meta.voice` | `llm_refine` | inherit | `true` / `false` overrides the form-level LLM setting for this field |
| form `voice` | `llm_refine_values` | `false` | opt-in LLM post-processor for spoken answers of typed fields |
| form `voice` | `llm_refine_threshold` | `0.8` | minimum LLM confidence to auto-accept (below it → `confirm_request`) |
| form `voice` | `llm_refine_timeout_s` | `4.0` | per-answer LLM deadline (`0 < x <= 10`; larger values are rejected); on timeout the rules result is used. The wait blocks that session's message queue, so it is capped |

The shipped defaults of `llm_refine_threshold`, `llm_refine_timeout_s` and `stt_confirm_threshold` are provisional
until the calibration run over real field recordings (`scripts/calibrate_voice_postprocessors.py`) sets them.

#### LLM post-processor (opt-in)

When enabled for a field of a typed family (EMAIL, PHONE, NUMBER, INTEGER, DATE, TIME, DATETIME — never TEXT /
TEXT_AREA, never a `sensitive` field), **every** spoken answer of that field runs through the rules first and then the
LLM, which sees the field type and label, locale, timezone, today's date, the transcript and the rules candidate (never
other fields' answers). The LLM's string is **re-normalized by the same rules**: only a value that comes out
accepted/confirm becomes the candidate (`refined_by: "llm"`). The LLM **never turns a rules `confirm` or `rejected`
into an accept**: when the rules said confirm/rejected, a usable LLM value yields at most a `confirm_request` carrying
the refined value; when the rules said accepted, the outcome stays on the table above. It never overrides the
STT-confidence rule or `confirm: "always"`. A failure, timeout or missing LLM client falls back to the
rules result, so the turn is never lost. The client sees no extra message: the answer simply takes up to
`llm_refine_timeout_s` longer.

#### Wire changes (all additive; v1 clients are unaffected)

- `start_session.timezone` (see §6).
- `confirm_request.value`, `confirm_request.refined_by` — v2 only; omitted for sensitive fields and for answers that
  were not post-processed.
- `answer_rejected.value` — v2 only; omitted for sensitive fields.
- Error codes `INVALID_EMAIL`, `INVALID_VALUE` (§10).

#### v1 clients (legacy protocol)

v1 clients never receive `value` / `refined_by` on `confirm_request`, so a v1 client confirms a normalized value
**without seeing it** (it still sees the spoken transcript). This is accepted: v1 is the legacy protocol and
`navigator-svelte` speaks v2. `answer_accepted.value` stays a **string** for v1 (numbers are sent as their decimal
string, e.g. `"2500"`); v2 receives the typed number.

#### Stored evidence

Every non-sensitive spoken answer of a submission carries `normalized_by` (`"rules"`, `"llm"` or `null`) and, when the
LLM produced it, `llm_confidence` in its voice evidence envelope, for all field types. The provenance survives
`confirm_answer`, snapshot/resume and `wrap_voice`. Envelopes stored before FEAT-653 still validate.

> **Rollback.** Snapshots and evidence envelopes written once these fields exist carry `normalized_by` /
> `llm_confidence`, which models from before FEAT-653 (`extra="forbid"`) reject. There is no backward compatibility:
> once voice data with these fields has been stored, do not downgrade below this version.

---
### 7.7 Barge-in (hands-free interruption)

Barge-in lets the user answer (or say a command) while the narration is still playing. It is a **client policy**:
the server needs nothing new — it already accepts a recording at any time during the asking and confirming
phases and never learns that playback was interrupted. The server only announces the policy with
`session_started.hands_free.barge_in` (default `true`).

Client rules:

1. While narration segments play, keep the microphone armed with a VAD. On confirmed speech onset: stop
   playback (the current segment and the remaining `audio_keys`), start recording, and send the complete
   recording as one binary frame, exactly like a normal answer.
2. The user normally interrupts at an option boundary: that is why each option is its own segment with a
   `pause:<option_pause_ms>` gap in between — stop at the segment boundary and listen.
3. Two use cases: (a) the user already knows the answer and speaks over the question/hint/option list;
   (b) the user hears the wanted option ("2, Beta.") and says it right away.
4. After a barge-in the server replies as usual: `transcription`, then `answer_accepted` (next `question`) or
   `confirm_request`. If the reply is `EMPTY_AUDIO` (the speech onset was noise), resume playback where it
   stopped.

```
client                                   server
  |-- playing opt:2 ("2, Beta.") --------|
  |  VAD speech onset (~250 ms)          |
  |  stop playback, start recording      |
  |-- binary frame (one container) ----->|  STT
  |<------------------ transcription ----|
  |<------ answer_accepted + question ---|  (or confirm_request)
```

Acoustic guidance (VAD-agnostic): request `echoCancellation: true` and `noiseSuppression: true` on the
`getUserMedia` audio track; check `getCapabilities()` and request `echoCancellation: "all"` where supported.
Confirm an interruption only after about 250 ms of sustained speech — e.g. `@ricky0123/vad-web`
`onSpeechRealStart` with `minSpeechMs` ≈ 250 and `preSpeechPadMs` ≈ 300 — or use a higher energy threshold
during playback with an energy-based VAD. Prefer a headset over speaker-phone.

**Ceiling rule (normative).** `hands_free.barge_in` is a ceiling, never a floor:

- With `false` the client MUST NOT interrupt narration.
- With `true` the client MUST still disable barge-in when `track.getSettings().echoCancellation !== true` after
  requesting it, or when the user opted out in a per-device preference.
- A client MUST NOT enable barge-in when the form says `false`.

Rationale: without effective echo cancellation the microphone hears the narration itself, and an item such as
"2, Beta." matches the option label exactly — the engine would then accept an answer the user never gave
(`answer_accepted`, with no confirmation).

---

## 8. Flow Diagrams by VoiceMode

### 8.1 VOICE — spoken or typed answer

```
Server                          Client
  │                               │
  │◄── question { voice_mode:"voice", audio }
  │    (play WAV audio)           │
  │                               │
  │    Option A — Type            │
  │◄── answer_text { field_id, value }
  │── answer_accepted ───────────►│
  │── question [next] ───────────►│
  │                               │
  │    Option B — Speak           │
  │◄── [binary audio frame]       │
  │                               │
  │  (confidence ≥ threshold)     │
  │── transcription ─────────────►│
  │── answer_accepted ───────────►│
  │── question [next] ───────────►│
  │                               │
  │  (confidence < threshold)     │
  │── transcription ─────────────►│
  │── confirm_request ───────────►│  ← see §8.4
```

### 8.2 PROMPT\_SELECT — narrated + UI selection

```
Server                          Client
  │                               │
  │── question {                  │
  │     voice_mode: "prompt_select",
  │     render_mode: "select",    │
  │     options: [...],           │
  │     audio: "..." }───────────►│
  │    (play WAV: "Which dept?    │
  │     Options: Eng, Mkt, Ops.") │
  │    (render radio buttons /    │
  │     select dropdown)          │
  │                               │
  │◄── answer_selection {         │
  │     field_id: "department",   │
  │     value: "eng" }            │
  │── answer_accepted ───────────►│
  │── question [next] ───────────►│
```

### 8.3 VISUAL\_FALLBACK — inline visual render

```
Server                          Client
  │                               │
  │── question {                  │
  │     voice_mode: "visual_fallback",
  │     render_mode: "visual",    │
  │     fallback_html: "<input type='file'…>",
  │     audio: "…" }─────────────►│
  │    (play WAV: "Please upload  │
  │     your signed contract.")   │
  │    (inject fallback_html in   │
  │     DOM; user interacts)      │
  │    (collect value from field) │
  │                               │
  │◄── answer_payload {           │
  │     field_id: "contract",     │
  │     value: "https://…/doc" }  │
  │── answer_accepted ───────────►│
  │── question [next] ───────────►│
```

### 8.4 STT confidence gate

```
Server                          Client
  │                               │
  │◄── [binary audio frame]       │
  │  (transcribe with Whisper)    │
  │  (confidence = 0.35 < 0.6)   │
  │                               │
  │── transcription {             │
  │     text: "Jane Smith",       │
  │     confidence: 0.35 } ──────►│
  │── confirm_request {           │
  │     transcript: "Jane Smith", │
  │     confidence: 0.35 } ──────►│
  │    (UI: "Did you say          │
  │     'Jane Smith'?")           │
  │                               │
  │  User confirms:               │
  │◄── confirm_answer { confirmed: true }
  │── answer_accepted ───────────►│
  │── question [next] ───────────►│
  │                               │
  │  User rejects:                │
  │◄── confirm_answer { confirmed: false }
  │── question [same] ───────────►│  (re-sent, nothing stored)
```

---

## 9. Frontend Integration Guide

### 9.1 Connecting and authenticating

```javascript
const token = await getAuthToken(); // your JWT refresh logic

const ws = new WebSocket(
  `wss://api.example.com/api/v1/forms/${formId}/audio/ws`,
  [token]  // pass JWT as WebSocket subprotocol (recommended)
);

ws.binaryType = "arraybuffer"; // needed to receive binary frames

ws.addEventListener("open", () => {
  console.log("WS connected");
});

ws.addEventListener("close", (event) => {
  console.log("WS closed", event.code, event.reason);
});

ws.addEventListener("error", () => {
  console.error("WS error — check network and JWT validity");
});
```

If the `Sec-WebSocket-Protocol` mechanism is blocked by a proxy, fall back
to the `auth` message:

```javascript
ws.addEventListener("open", () => {
  // Send auth as FIRST message
  ws.send(JSON.stringify({ type: "auth", token }));
  // Then start_session normally
});
```

---

### 9.2 Starting a session with TTS config

```javascript
ws.addEventListener("open", () => {
  ws.send(JSON.stringify({
    type: "start_session",
    form_id: formId,
    locale: "en",
    tts_backend: "supertonic",     // prefer sub-second ONNX TTS
    enumerate_options: true,        // read option labels for PROMPT_SELECT
    stt_confirm_threshold: 0.65,    // confirm if confidence < 65%
  }));
});
```

---

### 9.3 Rendering a question by VoiceMode

The central dispatch — branch on `render_mode` (or `voice_mode`) to show
the right input control:

```javascript
function handleQuestion(msg) {
  currentFieldId = msg.field_id;
  currentVoiceMode = msg.voice_mode;

  // Play TTS audio if present
  if (msg.audio) playWavAudio(msg.audio);

  // Show question text
  document.getElementById("question-label").textContent = msg.label;
  document.getElementById("question-label").dataset.required = msg.required;

  // Update progress
  updateProgress(msg.index + 1, totalQuestions);

  // Render the appropriate input control
  switch (msg.render_mode) {
    case "voice":
      renderVoiceInput(msg);
      break;
    case "select":
      renderSelectInput(msg);
      break;
    case "visual":
      renderVisualFallback(msg);
      break;
  }
}
```

---

### 9.4 VOICE questions — text and speech answers

```javascript
function renderVoiceInput(msg) {
  const container = document.getElementById("input-area");
  container.innerHTML = `
    <div class="voice-input ${msg.sensitive ? "sensitive" : ""}">
      <input
        id="text-answer"
        type="${msg.sensitive ? "password" : "text"}"
        placeholder="Type your answer or press the mic button"
        autocomplete="off"
      />
      <button id="mic-btn" class="mic-button" aria-label="Record answer">
        🎤
      </button>
    </div>
  `;

  // Text answer
  document.getElementById("text-answer").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      sendTextAnswer(currentFieldId, e.target.value.trim());
      e.target.value = "";
    }
  });

  // Speech answer
  document.getElementById("mic-btn").addEventListener("mousedown", startRecording);
  document.getElementById("mic-btn").addEventListener("mouseup", stopRecording);
  document.getElementById("mic-btn").addEventListener("touchstart", startRecording);
  document.getElementById("mic-btn").addEventListener("touchend", stopRecording);
}

function sendTextAnswer(fieldId, value) {
  ws.send(JSON.stringify({ type: "answer_text", field_id: fieldId, value }));
}
```

---

### 9.5 PROMPT\_SELECT questions — UI selection

```javascript
function renderSelectInput(msg) {
  const container = document.getElementById("input-area");
  const isMulti = msg.field_type === "multi_select";

  if (msg.options && msg.options.length > 0) {
    // Render radio or checkbox buttons
    const controls = msg.options.map(opt => `
      <label class="option-label">
        <input
          type="${isMulti ? "checkbox" : "radio"}"
          name="voice-option"
          value="${escapeHtml(opt.value)}"
        />
        <span>${escapeHtml(opt.label)}</span>
      </label>
    `).join("");

    container.innerHTML = `
      <div class="select-options" role="group" aria-label="${msg.label}">
        ${controls}
      </div>
      <button id="confirm-selection" class="btn-primary">Confirm</button>
    `;
  } else {
    // NPS / rating — numeric input
    container.innerHTML = `
      <input id="nps-input" type="number"
             min="0" max="10" placeholder="0–10" />
      <button id="confirm-selection" class="btn-primary">Confirm</button>
    `;
  }

  document.getElementById("confirm-selection").addEventListener("click", () => {
    if (isMulti) {
      const selected = [...document.querySelectorAll('[name="voice-option"]:checked')]
        .map(el => el.value);
      sendSelection(msg.field_id, null, selected);
    } else {
      const radio = document.querySelector('[name="voice-option"]:checked');
      const nps = document.getElementById("nps-input");
      const value = radio ? radio.value : (nps ? nps.value : "");
      sendSelection(msg.field_id, value, null);
    }
  });
}

function sendSelection(fieldId, value, values) {
  const msg = { type: "answer_selection", field_id: fieldId };
  if (values !== null) msg.values = values;
  else msg.value = value;
  ws.send(JSON.stringify(msg));
}
```

---

### 9.6 VISUAL\_FALLBACK questions — inline render + payload

The server sends a pre-rendered `fallback_html` fragment for complex
field types (`file`, `image`, `location`, `signature`, etc.). The client
injects it into the DOM, lets the user interact, then collects and sends
the resulting value via `answer_payload`.

```javascript
function renderVisualFallback(msg) {
  const container = document.getElementById("input-area");

  // Inject the server-rendered HTML fragment
  container.innerHTML = `
    <div class="visual-fallback-container">
      <p class="fallback-hint">
        This question requires a visual response.
        Complete the field below then press Continue.
      </p>
      <div id="fallback-field">
        ${msg.fallback_html}
      </div>
      <button id="fallback-submit" class="btn-primary">Continue</button>
    </div>
  `;

  // For file inputs: listen for change and collect a URL/blob ref
  const fileInput = container.querySelector("input[type='file']");
  if (fileInput) {
    fileInput.addEventListener("change", (e) => {
      const file = e.target.files[0];
      if (file) {
        // Option 1: upload to your storage, then answer_payload with URL
        uploadFile(file).then((url) => {
          document.getElementById("fallback-submit").dataset.value = url;
        });
      }
    });
  }

  document.getElementById("fallback-submit").addEventListener("click", () => {
    const value = collectFallbackValue(msg.field_id, container);
    if (value !== null) {
      ws.send(JSON.stringify({
        type: "answer_payload",
        field_id: msg.field_id,
        value: value,
      }));
    }
  });
}

function collectFallbackValue(fieldId, container) {
  // Try named input/select first
  const namedInput = container.querySelector(`[name="${fieldId}"]`);
  if (namedInput) return namedInput.value || null;

  // Fall back to any input
  const anyInput = container.querySelector("input, select, textarea");
  return anyInput ? anyInput.value || null : null;
}
```

---

### 9.7 STT confirm flow

When the server is uncertain about a transcription, it pauses the session
and sends `confirm_request`. Show the transcript to the user and ask them
to confirm or repeat.

```javascript
function handleConfirmRequest(msg) {
  const container = document.getElementById("input-area");
  container.innerHTML = `
    <div class="confirm-transcript">
      <p class="confirm-label">I heard:</p>
      <blockquote class="transcript-text">
        "${escapeHtml(msg.transcript)}"
        <small>(confidence: ${Math.round(msg.confidence * 100)}%)</small>
      </blockquote>
      <div class="confirm-buttons">
        <button id="confirm-yes" class="btn-primary">Yes, that's correct</button>
        <button id="confirm-no" class="btn-secondary">No, let me try again</button>
      </div>
    </div>
  `;

  document.getElementById("confirm-yes").addEventListener("click", () => {
    ws.send(JSON.stringify({
      type: "confirm_answer",
      field_id: msg.field_id,
      confirmed: true,
    }));
  });

  document.getElementById("confirm-no").addEventListener("click", () => {
    ws.send(JSON.stringify({
      type: "confirm_answer",
      field_id: msg.field_id,
      confirmed: false,
    }));
    // Server will re-send the same question — no need to do anything else
  });
}
```

---

### 9.8 Navigation helpers

```javascript
// Skip current optional question
function skipQuestion() {
  ws.send(JSON.stringify({ type: "skip_question" }));
}

// Go back to previous question
function goBack() {
  ws.send(JSON.stringify({ type: "go_back" }));
}

// Jump to specific question by index
function goToQuestion(index) {
  ws.send(JSON.stringify({ type: "go_back", to_index: index }));
}

// Repeat current question's TTS audio
function repeatQuestion() {
  ws.send(JSON.stringify({ type: "repeat_question" }));
}

// Keep-alive (server heartbeat is 30 s; send ping every 20 s)
const pingInterval = setInterval(() => {
  if (ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: "ping" }));
  }
}, 20_000);
```

---

### 9.9 Playing TTS audio (WAV)

SuperTonic outputs `audio/wav`. Decode the base64 payload and play it:

```javascript
function playWavAudio(base64Audio, mimeType = "audio/wav") {
  // Decode base64 → ArrayBuffer
  const binaryStr = atob(base64Audio);
  const bytes = new Uint8Array(binaryStr.length);
  for (let i = 0; i < binaryStr.length; i++) {
    bytes[i] = binaryStr.charCodeAt(i);
  }

  const blob = new Blob([bytes], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);

  audio.onended = () => URL.revokeObjectURL(url);
  audio.onerror = () => {
    URL.revokeObjectURL(url);
    console.warn("Audio playback failed — continuing in text-only mode");
  };

  // Return the promise so callers can await playback completion if needed
  return audio.play().catch((err) => {
    // Autoplay blocked: show a "Tap to hear question" button
    console.warn("Autoplay blocked:", err);
    showPlayButton(url);
  });
}
```

---

### 9.10 Full vanilla JS reference client

> **Superseded (FEAT-649).** Kept as a v1 reference. New clients follow the protocol v2 brief in
> `sdd/proposals/audio-form-interaction-workflow.handoff-navigator-svelte.md`.

A complete, framework-agnostic reference implementation that handles all
VoiceModes, the confirm flow, and graceful TTS degradation.

```javascript
/**
 * AudioFormClientV2 — FEAT-236 reference implementation.
 *
 * Supports VOICE, PROMPT_SELECT, and VISUAL_FALLBACK questions;
 * STT confirm flow; SuperTonic WAV audio; and session navigation.
 *
 * Usage:
 *   const client = new AudioFormClientV2("my-form", jwtToken, {
 *     container: document.getElementById("form-area"),
 *     onComplete: (submissionId, answers) => { ... },
 *     onError: (code, message) => { ... },
 *   });
 *   client.connect("en");
 */
class AudioFormClientV2 {
  constructor(formId, token, options = {}) {
    this.formId = formId;
    this.token = token;
    this.container = options.container || document.body;
    this.onComplete = options.onComplete || (() => {});
    this.onError = options.onError || ((code, msg) => console.error(code, msg));
    this.locale = "en";

    this._ws = null;
    this._sessionId = null;
    this._totalQuestions = 0;
    this._currentIndex = 0;
    this._currentFieldId = null;
    this._currentVoiceMode = null;
    this._pingTimer = null;
    this._mediaRecorder = null;
    this._audioChunks = [];
    this._isRecording = false;
  }

  // ── Public API ─────────────────────────────────────────────────────────────

  connect(locale = "en") {
    this.locale = locale;
    const url = `/api/v1/forms/${this.formId}/audio/ws`;
    this._ws = new WebSocket(url, [this.token]);
    this._ws.binaryType = "arraybuffer";

    this._ws.onopen = () => {
      this._send({
        type: "start_session",
        form_id: this.formId,
        locale: this.locale,
        tts_backend: "supertonic",
        enumerate_options: true,
        stt_confirm_threshold: 0.65,
      });
      this._pingTimer = setInterval(() => this._send({ type: "ping" }), 20_000);
    };

    this._ws.onmessage = (ev) => {
      if (typeof ev.data === "string") this._dispatch(JSON.parse(ev.data));
      // binary frames from server are not expected; ignore
    };

    this._ws.onclose = () => {
      clearInterval(this._pingTimer);
      this._render("closed", {});
    };

    this._ws.onerror = () => {
      this.onError("WS_ERROR", "WebSocket connection failed");
    };
  }

  disconnect() {
    this._ws?.close(1000, "Client disconnect");
  }

  // ── Message dispatcher ─────────────────────────────────────────────────────

  _dispatch(msg) {
    switch (msg.type) {
      case "session_started":
        this._sessionId = msg.session_id;
        this._totalQuestions = msg.total_questions;
        this._renderHeader(msg.title);
        break;

      case "question":
        this._currentFieldId = msg.field_id;
        this._currentVoiceMode = msg.voice_mode;
        this._currentIndex = msg.index;
        this._renderProgress(msg.index + 1);
        this._renderQuestion(msg);
        if (msg.audio) playWavAudio(msg.audio);
        break;

      case "transcription":
        this._showTranscription(msg.text, msg.confidence);
        break;

      case "confirm_request":
        this._renderConfirm(msg);
        break;

      case "answer_accepted":
        this._markAccepted(msg.field_id, msg.value, msg.source);
        break;

      case "answer_rejected":
        this._showError(msg.reason);
        break;

      case "form_complete":
        clearInterval(this._pingTimer);
        this.onComplete(msg.submission_id, msg.answers);
        this._render("complete", msg);
        break;

      case "error":
        this.onError(msg.code, msg.message);
        break;

      case "pong":
        break; // heartbeat — ignore
    }
  }

  // ── Question rendering ─────────────────────────────────────────────────────

  _renderQuestion(msg) {
    this._renderLabel(msg.label, msg.required, msg.description);

    switch (msg.render_mode) {
      case "voice":
        this._renderVoiceInput(msg);
        break;
      case "select":
        this._renderSelectInput(msg);
        break;
      case "visual":
        this._renderVisualFallback(msg);
        break;
    }
  }

  _renderVoiceInput(msg) {
    const inputType = msg.sensitive ? "password" : "text";
    const inputArea = this._el("input-area");
    inputArea.innerHTML = `
      <div class="voice-input-row">
        <input id="voice-text-input" type="${inputType}"
               class="voice-text-input"
               placeholder="Type your answer or tap the mic"
               autocomplete="off" />
        <button id="voice-mic-btn" class="mic-btn" aria-label="Record">🎤</button>
      </div>
      <button id="voice-submit-btn" class="btn-primary">Submit</button>
      <button id="voice-skip-btn" class="btn-secondary"
              ${msg.required ? "disabled" : ""}>Skip</button>
    `;

    this._el("voice-submit-btn").onclick = () => {
      const val = this._el("voice-text-input").value.trim();
      if (val) this._send({ type: "answer_text", field_id: msg.field_id, value: val });
    };

    this._el("voice-text-input").onkeydown = (e) => {
      if (e.key === "Enter") this._el("voice-submit-btn").click();
    };

    this._el("voice-skip-btn").onclick = () => this._send({ type: "skip_question" });

    // Mic recording
    const micBtn = this._el("voice-mic-btn");
    micBtn.onmousedown = micBtn.ontouchstart = (e) => {
      e.preventDefault();
      this._startRecording();
    };
    micBtn.onmouseup = micBtn.ontouchend = (e) => {
      e.preventDefault();
      this._stopRecording();
    };
  }

  _renderSelectInput(msg) {
    const isMulti = msg.field_type === "multi_select";
    const inputArea = this._el("input-area");

    let controls = "";
    if (msg.options?.length) {
      controls = msg.options.map(opt => `
        <label class="option-label">
          <input type="${isMulti ? "checkbox" : "radio"}"
                 name="audio-option" value="${_esc(opt.value)}" />
          <span>${_esc(opt.label)}</span>
        </label>
      `).join("");
    } else {
      controls = `<input id="nps-value" type="number" min="0" max="10"
                         class="nps-input" placeholder="Enter value" />`;
    }

    inputArea.innerHTML = `
      <div class="option-group" role="group">${controls}</div>
      <button id="select-confirm-btn" class="btn-primary">Confirm Selection</button>
    `;

    this._el("select-confirm-btn").onclick = () => {
      if (isMulti) {
        const vals = [...inputArea.querySelectorAll('[name="audio-option"]:checked')]
          .map(el => el.value);
        this._send({ type: "answer_selection", field_id: msg.field_id, values: vals });
      } else if (msg.options?.length) {
        const radio = inputArea.querySelector('[name="audio-option"]:checked');
        if (radio) this._send({ type: "answer_selection", field_id: msg.field_id, value: radio.value });
      } else {
        const val = this._el("nps-value")?.value;
        if (val !== undefined) this._send({ type: "answer_selection", field_id: msg.field_id, value: val });
      }
    };
  }

  _renderVisualFallback(msg) {
    const inputArea = this._el("input-area");
    inputArea.innerHTML = `
      <p class="fallback-hint">Complete the field below, then press Continue.</p>
      <div id="fallback-slot">${msg.fallback_html || ""}</div>
      <button id="fallback-continue-btn" class="btn-primary">Continue</button>
    `;

    this._el("fallback-continue-btn").onclick = () => {
      const slot = this._el("fallback-slot");
      const named = slot.querySelector(`[name="${msg.field_id}"]`);
      const any = slot.querySelector("input, select, textarea");
      const value = (named || any)?.value ?? "";
      this._send({ type: "answer_payload", field_id: msg.field_id, value });
    };
  }

  _renderConfirm(msg) {
    const inputArea = this._el("input-area");
    inputArea.innerHTML = `
      <div class="confirm-box">
        <p>I heard: <strong>"${_esc(msg.transcript)}"</strong>
           <small>(${Math.round(msg.confidence * 100)}% confidence)</small></p>
        <button id="confirm-yes-btn" class="btn-primary">Yes, correct</button>
        <button id="confirm-no-btn"  class="btn-secondary">No, try again</button>
      </div>
    `;
    this._el("confirm-yes-btn").onclick = () =>
      this._send({ type: "confirm_answer", field_id: msg.field_id, confirmed: true });
    this._el("confirm-no-btn").onclick = () =>
      this._send({ type: "confirm_answer", field_id: msg.field_id, confirmed: false });
  }

  // ── Recording ─────────────────────────────────────────────────────────────

  async _startRecording() {
    if (this._isRecording) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : MediaRecorder.isTypeSupported("audio/mp4") ? "audio/mp4" : "";
      this._mediaRecorder = new MediaRecorder(stream, mimeType ? { mimeType } : {});
      this._audioChunks = [];
      this._isRecording = true;

      this._mediaRecorder.ondataavailable = (e) => {
        if (e.data.size > 0) this._audioChunks.push(e.data);
      };
      this._mediaRecorder.onstop = () => {
        const blob = new Blob(this._audioChunks, mimeType ? { type: mimeType } : {});
        this._ws.send(blob);
        stream.getTracks().forEach(t => t.stop());
        this._isRecording = false;
        this._el("voice-mic-btn")?.classList.remove("recording");
      };

      this._mediaRecorder.start();
      this._el("voice-mic-btn")?.classList.add("recording");
    } catch (err) {
      console.warn("Microphone access denied:", err);
    }
  }

  _stopRecording() {
    if (this._mediaRecorder?.state !== "inactive") this._mediaRecorder?.stop();
  }

  // ── UI helpers ────────────────────────────────────────────────────────────

  _renderHeader(title) {
    let h = this.container.querySelector(".audio-form-header");
    if (!h) {
      h = Object.assign(document.createElement("div"), { className: "audio-form-header" });
      this.container.prepend(h);
    }
    h.textContent = title;
  }

  _renderProgress(current) {
    let p = this.container.querySelector(".audio-form-progress");
    if (!p) {
      p = Object.assign(document.createElement("div"), { className: "audio-form-progress" });
      this.container.querySelector(".audio-form-header")?.after(p);
    }
    p.textContent = `Question ${current} of ${this._totalQuestions}`;
  }

  _renderLabel(label, required, description) {
    let q = this._el("question-display");
    if (!q) {
      q = Object.assign(document.createElement("div"), { id: "question-display" });
      this.container.querySelector(".audio-form-progress")?.after(q);
    }
    q.innerHTML = `
      <p class="question-label ${required ? "required" : ""}">
        ${_esc(label)}${required ? " <span aria-hidden='true'>*</span>" : ""}
      </p>
      ${description ? `<p class="question-description">${_esc(description)}</p>` : ""}
    `;
  }

  _showTranscription(text, confidence) {
    let div = this._el("transcription-preview");
    if (!div) {
      div = Object.assign(document.createElement("div"), { id: "transcription-preview" });
      this._el("input-area")?.before(div);
    }
    div.innerHTML = `
      <span class="transcription-text">Heard: "${_esc(text)}"</span>
      <span class="transcription-confidence">${Math.round(confidence * 100)}%</span>
    `;
  }

  _markAccepted(fieldId, value, source) {
    const prev = this._el("transcription-preview");
    if (prev) prev.remove();
    // Optional: add checkmark or "answered" indicator
  }

  _showError(reason) {
    let div = this._el("answer-error");
    if (!div) {
      div = Object.assign(document.createElement("div"), {
        id: "answer-error", className: "answer-error"
      });
      this._el("input-area")?.after(div);
    }
    div.textContent = reason;
  }

  _render(state, data) {
    if (state === "complete") {
      this.container.innerHTML = `
        <div class="form-complete">
          <h2>Form Complete!</h2>
          <p>Submission ID: ${_esc(data.submission_id ?? "N/A")}</p>
        </div>
      `;
    } else if (state === "closed") {
      this.container.querySelector(".audio-form-footer")?.remove();
    }
  }

  _el(id) { return this.container.querySelector(`#${id}`) || document.getElementById(id); }
  _send(msg) { if (this._ws?.readyState === WebSocket.OPEN) this._ws.send(JSON.stringify(msg)); }
}

// ── Utilities ────────────────────────────────────────────────────────────────

function _esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

function playWavAudio(base64, mimeType = "audio/wav") {
  const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  const blob = new Blob([bytes], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  audio.onended = () => URL.revokeObjectURL(url);
  return audio.play().catch(() => URL.revokeObjectURL(url));
}

// ── Bootstrap ────────────────────────────────────────────────────────────────

const client = new AudioFormClientV2("customer-intake", localStorage.getItem("jwt"), {
  container: document.getElementById("audio-form-root"),
  onComplete: (submissionId, answers) => {
    console.log("Submitted:", submissionId, answers);
    showThankYouPage();
  },
  onError: (code, message) => {
    if (code === "AUTH_REQUIRED") window.location.href = "/login";
    else showToast(`Error: ${message}`);
  },
});

client.connect("en");
```

---

### 9.11 React / TypeScript component

> **Superseded (FEAT-649).** Kept as a v1 reference. New clients follow the protocol v2 brief in
> `sdd/proposals/audio-form-interaction-workflow.handoff-navigator-svelte.md`.

A production-ready React hook + component that wraps the WebSocket protocol.

```typescript
// hooks/useAudioForm.ts

import { useCallback, useEffect, useRef, useState } from "react";

export type VoiceMode = "voice" | "prompt_select" | "visual_fallback";
export type RenderMode = "voice" | "select" | "visual";
export type AnswerSource = "text" | "speech" | "selection";

export interface QuestionMessage {
  type: "question";
  index: number;
  field_id: string;
  label: string;
  required: boolean;
  field_type: string;
  voice_mode: VoiceMode;
  render_mode: RenderMode;
  sensitive: boolean;
  description?: string;
  audio?: string;           // base64 WAV
  options?: Array<{ value: string; label: string }>;
  fallback_html?: string;
}

export interface ConfirmRequest {
  type: "confirm_request";
  field_id: string;
  transcript: string;
  confidence: number;
}

export interface FormComplete {
  type: "form_complete";
  submission_id: string | null;
  answers: Record<string, { value: string; source: AnswerSource }>;
}

export type SessionState =
  | "idle"
  | "connecting"
  | "started"
  | "question"
  | "confirming"
  | "complete"
  | "error";

export interface UseAudioFormOptions {
  formId: string;
  token: string;
  locale?: string;
  ttsBackend?: "supertonic" | "google";
  sttConfirmThreshold?: number;
  enumerateOptions?: boolean;
  onComplete?: (submissionId: string | null, answers: FormComplete["answers"]) => void;
}

export function useAudioForm({
  formId,
  token,
  locale = "en",
  ttsBackend = "supertonic",
  sttConfirmThreshold = 0.65,
  enumerateOptions = true,
  onComplete,
}: UseAudioFormOptions) {
  const ws = useRef<WebSocket | null>(null);
  const mediaRecorder = useRef<MediaRecorder | null>(null);
  const audioChunks = useRef<Blob[]>([]);

  const [sessionState, setSessionState] = useState<SessionState>("idle");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [totalQuestions, setTotalQuestions] = useState(0);
  const [currentQuestion, setCurrentQuestion] = useState<QuestionMessage | null>(null);
  const [confirmRequest, setConfirmRequest] = useState<ConfirmRequest | null>(null);
  const [transcription, setTranscription] = useState<{ text: string; confidence: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRecording, setIsRecording] = useState(false);

  const send = useCallback((msg: object) => {
    if (ws.current?.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify(msg));
    }
  }, []);

  useEffect(() => {
    setSessionState("connecting");
    const socket = new WebSocket(
      `/api/v1/forms/${formId}/audio/ws`,
      [token]
    );
    socket.binaryType = "arraybuffer";
    ws.current = socket;

    socket.onopen = () => {
      setSessionState("started");
      send({
        type: "start_session",
        form_id: formId,
        locale,
        tts_backend: ttsBackend,
        enumerate_options: enumerateOptions,
        stt_confirm_threshold: sttConfirmThreshold,
      });
    };

    socket.onmessage = (ev) => {
      if (typeof ev.data !== "string") return;
      const msg = JSON.parse(ev.data) as { type: string } & Record<string, unknown>;

      switch (msg.type) {
        case "session_started":
          setSessionId(msg.session_id as string);
          setTotalQuestions(msg.total_questions as number);
          break;

        case "question":
          setCurrentQuestion(msg as unknown as QuestionMessage);
          setConfirmRequest(null);
          setTranscription(null);
          setError(null);
          setSessionState("question");
          if ((msg as QuestionMessage).audio) {
            playWavAudio((msg as QuestionMessage).audio!);
          }
          break;

        case "transcription":
          setTranscription({ text: msg.text as string, confidence: msg.confidence as number });
          break;

        case "confirm_request":
          setConfirmRequest(msg as unknown as ConfirmRequest);
          setSessionState("confirming");
          break;

        case "answer_accepted":
          setTranscription(null);
          break;

        case "answer_rejected":
          setError(msg.reason as string);
          break;

        case "form_complete": {
          const complete = msg as unknown as FormComplete;
          setSessionState("complete");
          onComplete?.(complete.submission_id, complete.answers);
          break;
        }

        case "error":
          setError(msg.message as string);
          if (msg.code === "AUTH_REQUIRED") setSessionState("error");
          break;
      }
    };

    socket.onclose = () => setSessionState("idle");
    socket.onerror = () => setSessionState("error");

    const pingTimer = setInterval(() => send({ type: "ping" }), 20_000);
    return () => {
      clearInterval(pingTimer);
      socket.close(1000, "Component unmounted");
    };
  }, [formId, token]); // eslint-disable-line react-hooks/exhaustive-deps

  // Answer methods
  const answerText = useCallback((fieldId: string, value: string) => {
    send({ type: "answer_text", field_id: fieldId, value });
  }, [send]);

  const answerSelection = useCallback((fieldId: string, value: string | null, values?: string[]) => {
    const msg: Record<string, unknown> = { type: "answer_selection", field_id: fieldId };
    if (values !== undefined) msg.values = values;
    else msg.value = value;
    send(msg);
  }, [send]);

  const answerPayload = useCallback((fieldId: string, value: string) => {
    send({ type: "answer_payload", field_id: fieldId, value });
  }, [send]);

  const confirmAnswer = useCallback((fieldId: string, confirmed: boolean) => {
    send({ type: "confirm_answer", field_id: fieldId, confirmed });
    setSessionState("question");
  }, [send]);

  const skipQuestion = useCallback(() => send({ type: "skip_question" }), [send]);
  const goBack = useCallback((toIndex?: number) => {
    const msg: Record<string, unknown> = { type: "go_back" };
    if (toIndex !== undefined) msg.to_index = toIndex;
    send(msg);
  }, [send]);
  const repeatQuestion = useCallback(() => send({ type: "repeat_question" }), [send]);

  const startRecording = useCallback(async () => {
    if (isRecording) return;
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm"
      : MediaRecorder.isTypeSupported("audio/mp4") ? "audio/mp4" : "";
    const rec = new MediaRecorder(stream, mimeType ? { mimeType } : {});
    audioChunks.current = [];
    setIsRecording(true);
    rec.ondataavailable = (e) => { if (e.data.size > 0) audioChunks.current.push(e.data); };
    rec.onstop = () => {
      const blob = new Blob(audioChunks.current, mimeType ? { type: mimeType } : {});
      ws.current?.send(blob);
      stream.getTracks().forEach(t => t.stop());
      setIsRecording(false);
    };
    rec.start();
    mediaRecorder.current = rec;
  }, [isRecording]);

  const stopRecording = useCallback(() => {
    if (mediaRecorder.current?.state !== "inactive") mediaRecorder.current?.stop();
  }, []);

  return {
    sessionState, sessionId, totalQuestions, currentQuestion,
    confirmRequest, transcription, error, isRecording,
    answerText, answerSelection, answerPayload, confirmAnswer,
    skipQuestion, goBack, repeatQuestion, startRecording, stopRecording,
  };
}

function playWavAudio(base64: string, mimeType = "audio/wav"): void {
  const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  const blob = new Blob([bytes], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  audio.onended = () => URL.revokeObjectURL(url);
  audio.play().catch(() => URL.revokeObjectURL(url));
}
```

```tsx
// components/AudioFormPlayer.tsx

import React from "react";
import { useAudioForm, QuestionMessage, ConfirmRequest } from "../hooks/useAudioForm";

interface Props {
  formId: string;
  token: string;
  onComplete: (submissionId: string | null) => void;
}

export function AudioFormPlayer({ formId, token, onComplete }: Props) {
  const {
    sessionState, totalQuestions, currentQuestion,
    confirmRequest, transcription, error, isRecording,
    answerText, answerSelection, answerPayload, confirmAnswer,
    skipQuestion, goBack, repeatQuestion, startRecording, stopRecording,
  } = useAudioForm({
    formId, token,
    onComplete: (id) => onComplete(id),
  });

  if (sessionState === "idle" || sessionState === "connecting") {
    return <div className="audio-form-loading">Connecting…</div>;
  }

  if (sessionState === "complete") {
    return <div className="audio-form-complete">Form submitted successfully!</div>;
  }

  if (sessionState === "error") {
    return <div className="audio-form-error">Connection error. Please log in again.</div>;
  }

  return (
    <div className="audio-form-container">
      {currentQuestion && (
        <>
          <div className="audio-form-progress">
            Question {currentQuestion.index + 1} of {totalQuestions}
          </div>

          <QuestionLabel question={currentQuestion} />

          {transcription && (
            <div className="transcription-preview">
              Heard: "{transcription.text}" ({Math.round(transcription.confidence * 100)}%)
            </div>
          )}

          {error && <div className="answer-error">{error}</div>}

          {sessionState === "confirming" && confirmRequest ? (
            <ConfirmPanel
              confirmRequest={confirmRequest}
              onConfirm={(confirmed) => confirmAnswer(confirmRequest.field_id, confirmed)}
            />
          ) : (
            <QuestionInput
              question={currentQuestion}
              isRecording={isRecording}
              onTextAnswer={answerText}
              onSelection={answerSelection}
              onPayload={answerPayload}
              onStartRecording={startRecording}
              onStopRecording={stopRecording}
              onSkip={skipQuestion}
            />
          )}

          <div className="audio-form-nav">
            <button onClick={() => goBack()} className="btn-nav">← Back</button>
            <button onClick={repeatQuestion} className="btn-nav">↺ Repeat</button>
          </div>
        </>
      )}
    </div>
  );
}

function QuestionLabel({ question }: { question: QuestionMessage }) {
  return (
    <div className="question-display">
      <p className={`question-label ${question.required ? "required" : ""}`}>
        {question.label}
        {question.required && <span aria-hidden="true"> *</span>}
      </p>
      {question.description && (
        <p className="question-description">{question.description}</p>
      )}
    </div>
  );
}

function ConfirmPanel({
  confirmRequest,
  onConfirm,
}: {
  confirmRequest: ConfirmRequest;
  onConfirm: (confirmed: boolean) => void;
}) {
  return (
    <div className="confirm-box">
      <p>
        I heard: <strong>"{confirmRequest.transcript}"</strong>{" "}
        <small>({Math.round(confirmRequest.confidence * 100)}% confidence)</small>
      </p>
      <button onClick={() => onConfirm(true)} className="btn-primary">Yes, correct</button>
      <button onClick={() => onConfirm(false)} className="btn-secondary">No, try again</button>
    </div>
  );
}

function QuestionInput({
  question,
  isRecording,
  onTextAnswer,
  onSelection,
  onPayload,
  onStartRecording,
  onStopRecording,
  onSkip,
}: {
  question: QuestionMessage;
  isRecording: boolean;
  onTextAnswer: (fieldId: string, value: string) => void;
  onSelection: (fieldId: string, value: string | null, values?: string[]) => void;
  onPayload: (fieldId: string, value: string) => void;
  onStartRecording: () => void;
  onStopRecording: () => void;
  onSkip: () => void;
}) {
  const [textValue, setTextValue] = React.useState("");
  const [selectedValue, setSelectedValue] = React.useState<string>("");
  const [selectedValues, setSelectedValues] = React.useState<string[]>([]);
  const [payloadValue, setPayloadValue] = React.useState("");

  if (question.render_mode === "select") {
    const isMulti = question.field_type === "multi_select";
    return (
      <div className="select-input">
        {question.options?.map(opt => (
          <label key={opt.value} className="option-label">
            <input
              type={isMulti ? "checkbox" : "radio"}
              name="audio-option"
              value={opt.value}
              checked={isMulti ? selectedValues.includes(opt.value) : selectedValue === opt.value}
              onChange={() => {
                if (isMulti) {
                  setSelectedValues(prev =>
                    prev.includes(opt.value)
                      ? prev.filter(v => v !== opt.value)
                      : [...prev, opt.value]
                  );
                } else {
                  setSelectedValue(opt.value);
                }
              }}
            />
            {opt.label}
          </label>
        ))}
        <button
          className="btn-primary"
          onClick={() => {
            if (isMulti) onSelection(question.field_id, null, selectedValues);
            else onSelection(question.field_id, selectedValue);
          }}
        >
          Confirm
        </button>
      </div>
    );
  }

  if (question.render_mode === "visual") {
    return (
      <div className="visual-fallback-input">
        {question.fallback_html && (
          <div
            className="fallback-html-slot"
            dangerouslySetInnerHTML={{ __html: question.fallback_html }}
          />
        )}
        <input
          type="text"
          value={payloadValue}
          onChange={(e) => setPayloadValue(e.target.value)}
          placeholder="Value from the field above…"
        />
        <button
          className="btn-primary"
          onClick={() => onPayload(question.field_id, payloadValue)}
        >
          Continue
        </button>
      </div>
    );
  }

  // Default: VOICE
  return (
    <div className="voice-input">
      <input
        type={question.sensitive ? "password" : "text"}
        value={textValue}
        onChange={(e) => setTextValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && textValue.trim()) {
            onTextAnswer(question.field_id, textValue.trim());
            setTextValue("");
          }
        }}
        placeholder="Type your answer or use the mic"
        autoComplete="off"
      />
      <button
        className={`mic-btn ${isRecording ? "recording" : ""}`}
        onMouseDown={onStartRecording}
        onMouseUp={onStopRecording}
        onTouchStart={onStartRecording}
        onTouchEnd={onStopRecording}
        aria-label={isRecording ? "Stop recording" : "Start recording"}
      >
        {isRecording ? "⏹" : "🎤"}
      </button>
      <button
        className="btn-primary"
        onClick={() => { onTextAnswer(question.field_id, textValue.trim()); setTextValue(""); }}
      >
        Submit
      </button>
      {!question.required && (
        <button className="btn-secondary" onClick={onSkip}>Skip</button>
      )}
    </div>
  );
}
```

---

## 10. Error Codes

| Code | Cause | Closes WS? | Recovery |
|------|-------|-----------|----------|
| `AUTH_REQUIRED` | JWT absent, expired, or invalid | **Yes** | Redirect to login, refresh token |
| `FORM_NOT_FOUND` | `form_id` not in the registry | No | Check form ID |
| `FORM_NOT_SUPPORTED` | The form has a repeatable group (Loop), which audio cannot fill | **Yes** (1008) | Fill the form on another channel |
| `SESSION_NOT_STARTED` | Message sent before `start_session` | No | Send `start_session` first |
| `SESSION_COMPLETE` | Answer sent after `form_complete` | No | Close connection |
| `TRANSCRIBER_UNAVAILABLE` | Binary frame received, but no STT configured | No | Switch to `answer_text` |
| `TRANSCRIPTION_ERROR` | Internal STT error | No | Retry with binary frame or `answer_text` |
| `INVALID_JSON` | Text frame is not valid JSON | No | Fix message serialization |
| `UNKNOWN_MESSAGE_TYPE` | Unknown `type` field | No | Check message type spelling |
| `INVALID_INDEX` | `to_index` out of range in `go_back` | No | Use a valid index (0–total-1) |
| `NO_PENDING_ANSWER` | `confirm_answer` sent without prior `confirm_request` | No | Don't send `confirm_answer` unless `confirm_request` was received |
| `FIELD_MISMATCH` | `confirm_answer.field_id` ≠ pending field | No | Use the `field_id` from `confirm_request` |
| `WRONG_FIELD` | Answer `field_id` ≠ current question | No | Always use `field_id` from the last `question` message |
| `EMPTY_AUDIO` | Binary frame too short to be audio (< 256 bytes) | No | Record again |
| `UNSUPPORTED_AUDIO` | Binary frame container not recognised (not WebM/Ogg/MP4/WAV) | No | Use a supported recorder format or `answer_text` |
| `AUDIO_DECODE_ERROR` | Audio could not be decoded | No | Record again or use `answer_text` |
| `NO_MATCH` | Transcript matched no option of a select field | No | Answer again or pick the option |
| `INVALID_EMAIL` | A spoken or typed email is not a valid address (FEAT-653) | No | Say it again or type it; `answer_rejected.value` holds the candidate |
| `INVALID_VALUE` | A spoken phone, number, date or time could not be turned into a valid value (FEAT-653) | No | Say it again or type it; `answer_rejected.value` holds the candidate |
| `EMPTY` | Empty transcript or text answer | No | Answer again |
| `REQUIRED` | Required field cannot be skipped | No | Answer the question |
| `INVALID_OPTION` | Selected value is not an option of the field | No | Use a listed option |
| `INVALID_FIELD` | `field_id` unknown or hidden in the current plan | No | Use a `field_id` from a `question` |
| `NO_PREVIOUS` | `go_back` on the first question | No | Ignore |
| `WRONG_PHASE` | Message not valid in the current phase | No | Wait for the expected message |
| `ALREADY_STARTED` | `start_session` sent twice | No | Ignore |
| `UNKNOWN_EVENT` | Engine received an event it does not handle | No | Check the message type |
| `COMMAND_NOT_AVAILABLE` | Voice command recognised but not allowed here | No | Answer normally |
| `INVALID_MESSAGE` | Message failed validation (v2: unknown keys rejected) | No | Fix the payload |
| `TENANT_NOT_DECLARED` | Route has no tenant | **Yes** (1008) | Use a tenant route |
| `TENANT_MISMATCH` | Token tenant differs from the route tenant | **Yes** (1008) | Use the right tenant |
| `SESSION_ACTIVE` | Another live session already holds this user's session slot. Carries `session_id` and `form_uid` of that session when it belongs to the same tenant | No | Offer "Continue where you left off": `start_session{form_uid, resume_session_id: session_id}` on that form's WS; without ids, ask the user to close the other session |
| `RESUME_FORBIDDEN` | `resume_session_id` belongs to another user/tenant (no existence oracle) | No | Start a new session |
| `RESUME_STALE` | Form changed since the snapshot | No | Start a new session |
| `RESUME_UNAVAILABLE` | No session store (Redis) configured, or snapshot expired/not found | No | Start a new session |
| `RESUME_CONFLICT` | Session snapshot modified from another connection (compare-and-set lost) | **Yes** | Start a new connection and resume |
| `PLAUSIBILITY_UNAVAILABLE` | `llm_validation.on_error: block` and the LLM failed | No | `review_confirm` re-runs the check before any submit |
| `BLOB_STORE_FAILED` | Internal: recording could not be stored (best-effort evidence) | No | None, the answer is kept |
| `SUBMIT_FAILED` | Submission pipeline failed | No | Retry `review_confirm` |
| `INTERNAL_ERROR` | Unhandled server exception | No | Log and retry if transient |

---

## 11. Security Considerations

### Authentication

- **Always** configure `token_validator` in production. Without it, all
  connections are accepted as `anonymous` and a `WARNING` is emitted.
- Pass the JWT as a `Sec-WebSocket-Protocol` subprotocol — never in the URL
  (it would appear in server logs and browser history).
- Rotate the JWT signing key periodically and ensure it differs from other
  services.

### Sensitive fields (passwords)

- Password fields (`FieldType.PASSWORD`) have `sensitive: true` in the
  `question` message. The server never sends TTS audio for them.
- Transcriptions of sensitive fields return `"[hidden]"` to the client;
  the real transcript is stored server-side only.
- The `answer_accepted` response for sensitive fields omits the `value` field.

### Frame size

- Default max binary frame: **10 MB** (configurable via `max_msg_size` in
  `AudioFormWSHandler.__init__`).
- Validate on the client side that audio blobs stay under the limit before
  sending.

### Temporary files

- Audio frames are written to a temp file (`/tmp/audio_form_*.ogg`) during
  STT transcription.
- The file is unconditionally deleted in a `finally` block, even if
  transcription fails.
- Ensure the temp directory (`TMPDIR`) has adequate space and is not
  world-readable.

### CORS / Origin

- The WebSocket endpoint does not perform `Origin` validation itself.
  Configure the `aiohttp` CORS middleware to allow only trusted origins.

### Graceful TTS degradation

- If SuperTonic weights are missing or the ONNX runtime fails to load, the
  session falls back to Google TTS with no interruption.
- If both backends are unavailable, questions are delivered text-only (no
  `audio` field). The client must handle absent `audio` gracefully — never
  assume it is present.

---

## 12. FAQ

**What happens if I send `answer_text` for a `PROMPT_SELECT` question?**

It is accepted as-is (`source: "text"`). The validator does not enforce
`answer_selection` for `PROMPT_SELECT` questions at the protocol level;
only `answer_selection` validates the value against the options list. Using
`answer_text` bypasses options validation — useful for accessibility tools
that paste option values programmatically.

**Can the user speak while the options are being read?**

Yes — see section 7.7 (barge-in). A spoken option or command goes through the same pipeline; an exact
option match still beats a command.

**Can I use `enumerate_options: false` to suppress reading option labels?**

Yes. Set `enumerate_options: false` in `start_session`. The TTS will only
narrate the question label, not the option list. The options are still
delivered in the `question` message for the UI to render.

**What is the TTS audio format and sample rate?**

SuperTonic emits **WAV** (`audio/wav`, 44.1 kHz, 16-bit PCM). Google TTS
emits **OGG Vorbis** (`audio/ogg`, 24 kHz). The `tts_mime_format` field in
`AudioSessionConfig` (default `"audio/wav"`) indicates which format the
client should use when creating the `Blob`. Both are natively decoded by
all modern browsers.

**How do I handle a `VISUAL_FALLBACK` field for `location` or `signature`?**

The server renders a generic `<input type="text" name="{field_id}" />` as
the fallback HTML when no specific HTML5 renderer is registered for that
field type. Override it by registering a custom `FieldRenderer` with the
`HTML5Renderer` registry for those `FieldType` values.

**Does the session survive a page reload?**

No. Session state is in-memory on the server. Closing the WebSocket loses
the session. To build resumable sessions, implement a Redis-backed
`SessionStore` keyed by `session_id` (returned in `session_started`) and
pass `session_id` back in `start_session` to restore state.

**How can I test without real TTS/STT hardware?**

Inject mock dependencies in `setup_form_api`:

```python
from unittest.mock import AsyncMock, MagicMock

synth = AsyncMock()
synth.synthesize.return_value = MagicMock(audio=b"fake-audio", mime_format="audio/wav")

transcriber = AsyncMock()
transcriber.transcribe.return_value = MagicMock(
    text="test answer", confidence=0.95, language="en"
)

setup_form_api(app, registry, synthesizer=synth, transcriber=transcriber)
```

**Can I use `answer_payload` for a REST field that uploads a file?**

Yes. The typical flow is:
1. Client receives `VISUAL_FALLBACK` question with a `<input type="file">` in `fallback_html`.
2. User selects a file.
3. Client uploads the file to its own storage (S3, GCS, etc.).
4. Client sends `answer_payload` with the resulting URL or object key.
5. Server stores the URL as the field's answer.

---

*Documentation for parrot-formdesigner — FEAT-236 Audio Renderer Form (Voice Modes).*
*See also: [`formdesigner-audio-renderer.md`](../outputs/formdesigner-audio-renderer.md) (FEAT-224 baseline).*
