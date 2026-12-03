---
type: feature
base_branch: dev
projects: [ai-parrot-server, ai-parrot-integrations]
tags: [voice, stt, tts, websocket, pbac]
resolves: ["issue:58d2e1ff0530", "issue:1f5d81f3f617", "issue:beccceb6349f", "issue:558521d09037", "issue:4da4af39cc03", "issue:3e168b51c84c", "issue:4bd1426c050e"]
docs:
  policy: required
  pages: [wiki/server/frontend/voice-stt-tts-endpoints.md]
  api_modules: [parrot.handlers.agent_voice, parrot.handlers.agent_speak, parrot.handlers.voice_ws, parrot.handlers.transcribe_ws, parrot.handlers.speak_ws]
---

# Feature Specification: Voice Speak & Transcribe Endpoints (HTTP + WebSocket)

**Feature ID**: FEAT-941
**Date**: 2026-12-02
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: TBD (next minor)

---

## 1. Motivation & Business Requirements

### Problem Statement

A module that consumes ai-parrot (an agent of class `ProgramAnalyst`, a "talk to the report"
tour UI) built its own voice round trip outside ai-parrot:

1. **STT outside ai-parrot.** The browser records the question, closes it after 1.4 s of silence
   and POSTs a WAV to a hand-written `/api/v1/speech/transcribe` in the consumer's server, which
   calls Gemini `gemini-3.8-flash` directly. ai-parrot already ships the same thing as
   `AgentTranscribeOnly` (`POST /api/v1/agents/transcribe/{agent_id}`), but:
   - it is **HTTP only** — there is no WebSocket transport, and the consumer justified the POST
     with "a browser cannot send `Authorization` on a WebSocket handshake" (ai-parrot solves that
     with the `jwt` `Sec-WebSocket-Protocol` subprotocol, `parrot.core.ws_auth.TokenValidator`);
   - the Gemini **model cannot be chosen**: `_transcribe_attachment` never sets
     `VoiceTranscriberConfig.model`, so every Gemini transcription falls through to
     `GoogleGenAIClient.transcribe_audio`'s default, `gemini-3.8-flash`. `gemini-3.6-flash` has a
     ~2.5x lower time-to-first-token and is the model this product wants.
2. **TTS in the browser.** Without the avatar, the tour narrates each step with the browser's
   `speechSynthesis`. ai-parrot has a server-side TTS engine (`VoiceSynthesizer`: Google,
   Supertonic, Polly), but **no endpoint turns arbitrary text into audio**: `AgentVoiceTalk`
   synthesizes only the reply to an audio question, as one blob, and the FEAT-256 avatar-off
   path needs a LiveKit room. Narration UIs also draw what is being read as subtitles, so the
   endpoint must return the text alongside the audio.

The agent call (`POST /api/v1/agents/chat/{agent_id}`, A2UI envelope) and the avatar path
(LiveAvatar FULL mode, `avatar.speak_text`) are already correct and stay as they are.

### Goals

- **G1** — `AgentTranscribeOnly` (and the shared `AgentVoiceTalk` STT path) accepts a
  per-request `stt_model` for the `gemini` backend, validated against an allowlist, and
  defaults to `gemini-3.6-flash` when the backend is `gemini` and no model is sent.
- **G2** — A transcription WebSocket, `GET /ws/transcribe/{agent_id}`, on top of
  `VoiceTranscriber`: `jwt` subprotocol auth, PCM16 16 kHz binary frames, client-side
  endpointing (`stop_recording`), one `transcription` frame per utterance. It transcribes only;
  it never calls the agent.
- **G3** — `POST /api/v1/agents/speak/{agent_id}` wraps `VoiceSynthesizer` and returns the
  narrated text **and** its audio as per-sentence segments (subtitle text + audio per sentence).
- **G4** — `GET /ws/speak/{agent_id}` gives the same narration over a WebSocket, streaming one
  `speech_segment` frame per sentence as soon as it is synthesized.
- **G5** — Both WebSockets authenticate with the `jwt` subprotocol, load the navigator session
  from the token payload and resolve the agent through `BotManager.get_bot(..., request=...)` so
  the same PBAC as HTTP applies; a socket without a valid session is closed (fail closed). The
  session is re-checked while the socket is open: a navigator logout or expiry closes it (`4401`).
- **G6** — The consumer chooses HTTP or WebSocket per step; both transports return the same
  data model (`SpeechSegment`, `transcription` text).

### Non-Goals (explicitly out of scope)

- Changing the agent call: consumers keep calling `POST /api/v1/agents/chat/{agent_id}`
  (`AgentTalk`, A2UI envelope unchanged).
- Changing LiveAvatar FULL mode, `/ws/voice` (Gemini Live), `AgentVoiceTalk`'s reply TTS or the
  FEAT-256 avatar-off LiveKit path.
- Changing `GoogleGenAIClient.transcribe_audio`'s default model (`gemini-3.8-flash`): the new
  default applies only to the ai-parrot-server voice handlers, so Telegram / MS Teams voice notes
  are unaffected.
- Changing `AgentTranscribeOnly`'s default backend (`faster_whisper`); clients send
  `stt_backend=gemini` explicitly.
- Registering auth-middleware exclusions automatically: hosts exclude `/ws/transcribe/*` and
  `/ws/speak/*` exactly as they already exclude `/ws/voice` and `/api/v1/forms/*/audio/ws`.
- Deferred: server-side VAD / automatic endpointing on `/ws/transcribe` — the batch backends
  (Gemini `transcribe_audio`, Moonshine) take a closed clip and the client already runs VAD;
  build it when a client cannot run VAD.
- Deferred: an in-process "transcribe and ask" mode on `/ws/transcribe` — consumers call the chat
  endpoint with the transcript; build it if the extra hop measurably hurts latency.
- Deferred: partial transcripts (`is_final: false`) — none of the batch backends produce them.
- Deferred: a server-wide default STT model setting (env / navconfig) — the per-request
  `stt_model` plus the constant default covers G1; build it when two deployments need different
  defaults.
- Deferred: concurrent per-segment synthesis on the HTTP endpoint — see §7 Known Shortcuts.
- Deferred: per-user (user-defined) bots on the new endpoints — they resolve system bots via
  `BotManager.get_bot`; build it when a user bot needs narration.
- Deferred: base64 `audio_data` JSON frames on `/ws/transcribe` — binary frames only.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3d066b7f680c6052274ddbee75f5d6fa87d2fbc0f8ad4214eccf7108780291b9 evaluation_digest=sha256:f7e63a329a1673fbc0a0b5b880f8adf1744d9a0e77f4e985d82a814cff397d2a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Four additions on the ai-parrot-server side, all mounted by `BotManager` under the same
optional-integration guard as the existing voice routes:

1. **STT model selection (HTTP, existing endpoint).** A pure `resolve_stt_options()` in
   `agent_voice.py` validates `stt_backend` (existing alias map), the new `stt_model` and
   `language` (existing tag regex) and raises `VoiceOptionError` on bad input — never a silent
   fallback. For `gemini` without `stt_model` it returns `gemini-3.6-flash`; the value reaches
   `VoiceTranscriberConfig.model`, which `GeminiTranscriberBackend` already honours. The HTTP
   handlers map the errors to 400/503 as today; the WebSocket maps them to `error` frames.
2. **Shared WebSocket base (`voice_ws.py`).** `AuthenticatedVoiceWS` does the handshake once for
   both sockets: token from `Sec-WebSocket-Protocol: jwt, <token>` (echoing only `jwt`, never
   the token) or a first `{"type":"auth","token"}` frame; `TokenValidator.validate()`; navigator
   session loaded from the token payload with `navigator_session.get_session(request, payload,
   new=False)` (the same call navigator-auth's middleware makes); agent resolved with
   `BotManager.get_bot(agent_id, request=request)` so PBAC (`enforce_agent_access` →
   `build_eval_context`, which then finds the session on the request) runs as for HTTP. No
   session → close `4401`; PBAC denial → `4403`; unknown agent → `4404`. While the socket is
   open a watcher re-reads the session from the session storage every `session_recheck_interval`
   seconds (default 30) and closes the socket with `4401` once it is gone (logout or expiry).
3. **Transcription WebSocket (`transcribe_ws.py`).** `start_session` carries the STT options
   (validated by `resolve_stt_options`), one `VoiceTranscriber` lives for the connection,
   binary PCM16LE mono 16 kHz frames accumulate per utterance, the client closes each utterance
   with `stop_recording` (its VAD decides), the server wraps the PCM in a WAV (stdlib `wave`),
   transcribes it and answers `transcription`. Guards: utterances under 500 ms are ignored, an
   utterance over the transcriber's `max_audio_duration_seconds` is rejected, utterances are
   transcribed in arrival order, transcripts are never logged.
4. **Narration (`agent_speak.py` + `speak_ws.py`).** `split_speech_segments()` flattens
   markdown (`markdown_to_plain`) and splits it into sentences; `resolve_tts_config()` merges
   request > agent `speech_*` attributes > `TTSConfig` defaults; `synthesize_segments()` yields
   one `SpeechSegment` per sentence (subtitle text + base64 audio + truthful format + duration).
   `AgentSpeak` (HTTP) collects all segments into one `SpeakResponse`; `SpeakWSHandler` streams
   them as `speech_segment` frames, one narration in flight per socket (a new `speak` supersedes
   the running one).

**User-facing behaviour** (the consumer picks HTTP or WS for each of STT and TTS):

```
mic ─▶ [front VAD, 1.4 s silence] ─▶ STT  (POST /api/v1/agents/transcribe/{agent}  |  WS /ws/transcribe/{agent})
                                         └─▶ text ─▶ POST /api/v1/agents/chat/{agent} ─▶ response + a2ui_envelope
tour step text ─▶ TTS (POST /api/v1/agents/speak/{agent}  |  WS /ws/speak/{agent}) ─▶ segments {text, audio}
                                         └─▶ (avatar on: LiveAvatar FULL avatar.speak_text, unchanged)
```

### Component Diagram

```
Browser ──WS jwt──▶ TranscribeWSHandler ─┐                 ┌─▶ resolve_stt_options ─▶ VoiceTranscriber ─▶ Gemini 3.6 / Moonshine / …
                                          ├─ AuthenticatedVoiceWS ─▶ TokenValidator
Browser ──WS jwt──▶ SpeakWSHandler ──────┘        │          └─▶ navigator_session.get_session(payload) ─▶ BotManager.get_bot(request) (PBAC)
                         │                        │
Browser ──HTTP──▶ AgentSpeak ────────────┴──────▶ split_speech_segments ─▶ resolve_tts_config ─▶ synthesize_segments ─▶ VoiceSynthesizer
Browser ──HTTP──▶ AgentTranscribeOnly ──▶ resolve_stt_options ─▶ VoiceTranscriber
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AgentVoiceTalk` / `AgentTranscribeOnly` (`agent_voice.py`) | modifies | `stt_model` read + `resolve_stt_options`; HTTP error bodies keep their shape |
| `VoiceTranscriber` / `VoiceTranscriberConfig.model` | uses | the model field already exists and is honoured by the Gemini backend |
| `VoiceSynthesizer`, `get_shared_synthesizer`, `TTSConfig` | uses | shared synthesizer only for the agent-default config |
| `parrot.core.ws_auth.TokenValidator` | uses | JWT validation for both sockets |
| `navigator_session.get_session` | uses | loads the session from the JWT payload, as navigator-auth's middleware does |
| `BotManager.get_bot(name, request=)` | uses | agent resolution + PBAC |
| `BasicAgent.speech_*` attributes | reads | per-agent voice defaults |
| `markdown_to_plain` | uses | speakable text for segmentation |
| `BotManager` route setup | modifies | one `_register_speech_routes` method + one call |

### Data Models

```python
class STTOptions(BaseModel):
    backend: Optional[str] = None      # TranscriberBackend value; None = transcriber default
    model: Optional[str] = None        # only for gemini; default gemini-3.6-flash
    language: Optional[str] = None     # BCP-47 / ISO 639-1 tag

class SpeakRequest(BaseModel):         # POST body and /ws/speak "speak" frame (minus type/request_id)
    text: str                          # 1..MAX_SPEAK_CHARS (5000)
    tts_backend: Optional[Literal["google", "supertonic", "polly"]] = None
    voice: Optional[str] = None        # ^[A-Za-z0-9_.-]{1,64}$
    language: Optional[str] = None     # validated with _LANGUAGE_TAG_RE
    audio_format: Optional[Literal["audio/wav", "audio/mpeg", "audio/ogg"]] = None

class SpeechSegment(BaseModel):
    index: int
    text: str                          # subtitle for this audio
    audio_base64: str
    audio_format: str                  # truthful SynthesisResult.mime_format
    duration_ms: Optional[int] = None

class SpeakResponse(BaseModel):
    text: str                          # full speakable text (markdown flattened)
    audio_format: str
    segments: List[SpeechSegment]
```

### Wire protocols

**`GET /ws/transcribe/{agent_id}`** — subprotocol `["jwt", <token>]` (or first frame `{"type":"auth","token"}`).

| Direction | Frame | Fields |
|---|---|---|
| server → client | `connected` | `session_id`, `authenticated` |
| client → server | `start_session` | `stt_backend?`, `stt_model?`, `language?` |
| server → client | `session_started` | `session_id`, `input_format: "audio/pcm;rate=16000"`, `stt_backend`, `stt_model`, `language` |
| client → server | *binary* | PCM16LE mono 16 kHz; the first frame after a closed utterance opens a new one |
| client → server | `start_recording` | optional explicit start |
| client → server | `stop_recording` | closes the utterance (client VAD) |
| client → server | `cancel_recording` | discards the open utterance |
| server → client | `transcription` | `utterance_id`, `text`, `is_final: true`, `duration_ms`, `processing_ms` |
| server → client | `recording_ignored` | `utterance_id`, `reason: "too_short"` |
| server → client | `error` | `code` (`BAD_REQUEST`, `SESSION_NOT_STARTED`, `AUDIO_TOO_LONG`, `QUEUE_FULL`, `STT_UNAVAILABLE`, `STT_FAILED`), `message`, `utterance_id?`, `field?`, `valid?` |
| both | `ping` / `pong`, `end_session` / `session_ended` | |

**`GET /ws/speak/{agent_id}`** — same auth.

| Direction | Frame | Fields |
|---|---|---|
| client → server | `speak` | `request_id`, plus the `SpeakRequest` fields |
| server → client | `speech_segment` | `request_id` + `SpeechSegment` fields |
| server → client | `speech_complete` | `request_id`, `segments` (count) |
| client → server | `cancel` | `request_id?` |
| server → client | `speech_cancelled` | `request_id` |
| server → client | `error` | `code` (`BAD_REQUEST`, `TTS_UNAVAILABLE`, `TTS_FAILED`), `message`, `request_id?`, `field?`, `valid?` |

**Close codes** (both sockets): `4400` malformed handshake, `4401` unauthenticated / no
session / auth timeout / session ended mid-connection (close reason `session_expired`), `4403` PBAC denied, `4404` agent not found, `4503` voice stack or
`bot_manager` unavailable, or the agent failed to load.

**Review amendments (post-implementation):** at most 8 utterances wait for transcription per socket (the next one is
dropped with `QUEUE_FULL`); the socket is still read while `end_session` drains, and a departed client discards the
backlog. A `gemini` agent's `speech_voice` applies to `google` narration. `split_speech_segments` drops pieces with
no letter or digit and, above 60 pieces, packs neighbours up to `MAX_SEGMENT_CHARS`. `POST /speak` answers 502 for
any other backend exception.

### New Public Interfaces

```python
# HTTP
POST /api/v1/agents/speak/{agent_id}            -> SpeakResponse
POST /api/v1/agents/transcribe/{agent_id}       # + form field stt_model (existing route)
# WebSocket
GET  /ws/transcribe/{agent_id}                  # TranscribeWSHandler
GET  /ws/speak/{agent_id}                       # SpeakWSHandler
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: STT model selection | R7 | `_STT_BACKEND_ALIASES` — verified: `agent_voice.py:76`; `_LANGUAGE_TAG_RE` — `agent_voice.py:82`; `VoiceTranscriberConfig.model` — `transcriber/models.py:53`; `GeminiTranscriberBackend(model=self.config.model)` — `transcriber/transcriber.py:108`. Nothing selects the model: Does NOT Exist `stt_model` (query: `grep -rn "stt_model" packages/ai-parrot-server/src packages/ai-parrot-integrations/src` → empty) | G1, AC1–AC3 | 1 pure function, 1 model, 2 exception classes, 2 constants, 2 call-site edits | ~90 |
| M2: Narration core + HTTP `AgentSpeak` | R7 | `get_shared_synthesizer` — `tts/synthesizer.py:186`; `VoiceSynthesizer.synthesize` — `tts/synthesizer.py:124`; `TTSConfig` — `tts/models.py:17`; `markdown_to_plain` — `outputs/formats/text.py:115`; `BasicAgent.speech_*` — `bots/agent.py:73-78`; `_SPEECH_TO_TTS_BACKEND` — `bots/agent.py:36`; `BaseView` + auth decorators — `avatar_fullmode.py:409-411`; stdlib `wave`. Does NOT Exist: a text→speech route (query: `grep -rn "agents/speak" packages/*/src` → empty); `SpeakableFlattener` cannot be imported without the `[liveavatar]` extra (`liveavatar/__init__.py:9-24` imports the LiveKit stack eagerly) | G3, G6, AC4–AC6 | 4 models, 3 functions, 1 view | ~180 |
| M3: Authenticated voice WS base | R7 | `TokenValidator` — `core/ws_auth.py:44`; `navigator_session.get_session` — already imported at `handlers/agent.py:24`; `BotManager.get_bot` — `manager/manager.py:857`; `AgentAccessDenied` — `auth/agent_guard.py:27`. Does NOT Exist: a shared subprotocol-token helper (query: `grep -rn "Sec-WebSocket-Protocol" packages/*/src` → only the private `VoiceChatHandler._authenticate_from_protocol` `voice/handler.py:1080` and `AudioFormWSHandler._authenticate` `audio_ws.py:440`) | G5, AC7 | 1 base class (+ session-recheck watcher via `RedisStorage.load_session` — `navigator_session/storages/redis.py:111`), 1 context model, close-code constants | ~150 |
| M4: Transcription WebSocket | R7 | M1 `resolve_stt_options`/`build_transcriber_config`; M3; `VoiceTranscriber.transcribe_file` — `transcriber/transcriber.py:122`; precedent `AudioFormWSHandler._do_transcribe` — `audio_ws.py:1048`; stdlib `wave`, `tempfile`. Does NOT Exist: a WS over `VoiceTranscriber` (query: `grep -rn "ws/transcribe" packages/*/src` → empty) | G2, AC8 | 1 handler class | ~170 |
| M5: Narration WebSocket | R7 | M2 `split_speech_segments`/`resolve_tts_config`/`synthesize_segments`; M3. Does NOT Exist (query: `grep -rn "ws/speak" packages/*/src` → empty) | G4, AC9 | 1 handler class | ~110 |
| M6: Route registration | R6 | pattern `_register_transcribe_route` — `manager/manager.py:1956`; call site `manager.py:2669`; `close_shared_synthesizers` — `tts/synthesizer.py:213` | G2–G4, AC10 | 1 method + 1 call | ~40 |
| M7: Wiki page | R7 (docs) | — | §10 | 1 page | 0 code |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 6 (one docs-only) · deferred 7 · est. new LOC ~740

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | allowlist, default, error classes, HTTP body shapes fixed below | — |
| M2 | yes | models, precedence, shared-vs-ephemeral rule, error→status map fixed below | — |
| M3 | no | — | auth/session/PBAC ordering is security-sensitive; implement and review with the thinking model |
| M4 | yes | wire protocol and guards fixed in §2 | — |
| M5 | yes | wire protocol and supersede rule fixed in §2 | — |
| M6 | yes | mirrors `_register_transcribe_route` | — |
| M7 | yes | page outline in §10 | — |

### Module 1: STT model selection
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` (modify)
- **Responsibility**: validate client STT options once for every transport; select the Gemini model; default it to `gemini-3.6-flash`.
- **Depends on**: existing `parrot.voice.transcriber` (lazy import, unchanged)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent_voice.py  (modifies; insert after _LANGUAGE_TAG_RE, verified: agent_voice.py:82)

  #: Gemini models accepted as ``stt_model`` (FEAT-941).
  GEMINI_STT_MODELS: frozenset = frozenset({"gemini-3.6-flash", "gemini-3.8-flash"})
  #: Used for ``stt_backend=gemini`` without ``stt_model``: ~2.5x lower time-to-first-token than 3.8.
  DEFAULT_GEMINI_STT_MODEL: str = "gemini-3.6-flash"


  class VoiceOptionError(ValueError):
      """A client-supplied voice option is invalid (maps to HTTP 400 / WS error ``BAD_REQUEST``).

      Attributes:
          field: The offending option (``stt_backend``, ``stt_model``, ``language``, ``tts_backend``, ``voice``…).
          valid: Sorted accepted values when the option is an enumeration, else an empty tuple.
      """

      def __init__(self, field: str, message: str, valid: Sequence[str] = ()) -> None:
          """Store the field, message and accepted values."""


  class VoiceBackendUnavailable(RuntimeError):
      """The selected backend is not installed or not configured (HTTP 503 / WS ``STT_UNAVAILABLE``)."""


  class STTOptions(BaseModel):
      """Validated speech-to-text options shared by the HTTP and WebSocket transcribers."""

      backend: Optional[str] = None
      model: Optional[str] = None
      language: Optional[str] = None


  def resolve_stt_options(
      stt_backend: Optional[str], stt_model: Optional[str], language: Optional[str]
  ) -> STTOptions:
      """Validate STT options at the trust boundary.

      backend: case-insensitive, aliases from ``_STT_BACKEND_ALIASES``; must be a ``TranscriberBackend`` value
      (lazy import). model: allowed only with backend ``gemini`` and only from ``GEMINI_STT_MODELS``; defaults to
      ``DEFAULT_GEMINI_STT_MODEL`` for ``gemini``. language: must match ``_LANGUAGE_TAG_RE``.

      Raises:
          VoiceOptionError: unknown backend (``valid`` = backends + aliases), unknown model (``valid`` = models),
              ``stt_model`` with a non-gemini or absent backend, invalid language. Never falls back silently.
          ImportError: the voice stack is not installed.
      """


  def build_transcriber_config(options: STTOptions) -> "VoiceTranscriberConfig":
      """Build the ``VoiceTranscriberConfig`` (backend, model, OpenAI key for ``openai_whisper``).

      Raises:
          VoiceBackendUnavailable: ``openai_whisper`` without ``OPENAI_API_KEY``.
          ImportError: the voice stack is not installed.
      """


  class AgentVoiceTalk(AgentTalk):  # verified: agent_voice.py:101
      def _read_voice_options(self, data: dict) -> None:  # verified: agent_voice.py:182
          """Also pops ``stt_model`` into ``self._stt_model`` (new attribute, set in post_init)."""

      async def _transcribe_attachment(self, file_info: dict) -> str:  # verified: agent_voice.py:242
          """Uses resolve_stt_options + build_transcriber_config. VoiceOptionError → 400 with
          ``{"error", "field"}`` plus ``valid_backends`` (backend errors, existing key kept) or
          ``valid_models`` (model errors); VoiceBackendUnavailable / ImportError → 503 (unchanged)."""

      def _resolve_stt_backend(self, backend_enum: Any) -> Optional[Any]:  # verified: agent_voice.py:331
          """Kept with its current contract (tests call it directly); may delegate to resolve_stt_options."""


  class AgentTranscribeOnly(AgentVoiceTalk):  # verified: agent_voice.py:553
      """Docstring gains the ``stt_model`` form field and its default. Response stays ``{"text": ...}``."""
  ```

### Module 2: Narration core + HTTP `AgentSpeak`
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` (new)
- **Responsibility**: text → speakable sentences → per-sentence audio; the HTTP endpoint.
- **Depends on**: M1 (`VoiceOptionError`, `VoiceBackendUnavailable`, `_LANGUAGE_TAG_RE`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent_speak.py  (new)
  MAX_SPEAK_CHARS: int = 5000
  MAX_SEGMENT_CHARS: int = 400
  TTS_BACKENDS: frozenset = frozenset({"google", "supertonic", "polly"})


  class SpeakRequest(BaseModel):
      """Body of POST /api/v1/agents/speak/{agent_id} and of a /ws/speak ``speak`` frame.

      ``extra="forbid"``; ``text`` 1..MAX_SPEAK_CHARS; ``voice`` ``^[A-Za-z0-9_.-]{1,64}$``;
      ``language`` checked with ``_LANGUAGE_TAG_RE`` (agent_voice.py:82).
      """


  class SpeechSegment(BaseModel):
      """One narrated sentence: its subtitle text and its audio."""


  class SpeakResponse(BaseModel):
      """Full speakable text, the audio format, and the ordered segments."""


  def split_speech_segments(text: str) -> List[str]:
      """Flatten markdown (``markdown_to_plain``, verified: outputs/formats/text.py:115), split into sentences on
      ``.!?…`` + whitespace and on blank lines, hard-split anything over MAX_SEGMENT_CHARS at the last whitespace,
      drop empty pieces. Pure; stdlib ``re`` only."""


  def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple["TTSConfig", bool]:
      """Precedence: request > agent ``speech_*`` (verified: bots/agent.py:73-78; ``speech_backend`` mapped through
      ``_SPEECH_TO_TTS_BACKEND``, bots/agent.py:36; ``gemini`` or unknown → ``google``) > ``TTSConfig`` defaults.
      Returns ``(config, is_agent_default)``; ``is_agent_default`` is True when the request overrode nothing.

      Raises:
          VoiceOptionError: ``tts_backend`` outside TTS_BACKENDS.
      """


  async def synthesize_segments(
      texts: Sequence[str], config: "TTSConfig", *, shared: bool, language: Optional[str] = None
  ) -> AsyncIterator[SpeechSegment]:
      """Yield one SpeechSegment per text, in order, sequentially.

      ``shared=True`` → ``get_shared_synthesizer(config)`` (verified: tts/synthesizer.py:186), never closed here;
      ``shared=False`` → an ephemeral ``VoiceSynthesizer`` closed in ``finally``. ``duration_ms`` from
      ``SynthesisResult.duration_s``, else from the WAV header (stdlib ``wave``) for ``audio/wav``, else None.

      Raises:
          ValueError: backend rejects the text or is not implemented.
          RuntimeError: the backend failed or returned no audio.
          ImportError: the voice stack is not installed.
      """


  @is_authenticated()
  @user_session()
  class AgentSpeak(BaseView):  # pattern verified: handlers/avatar_fullmode.py:409-411
      """POST /api/v1/agents/speak/{agent_id} — narrate text with the agent's voice.

      Agent via ``BotManager.get_bot(agent_id, request=self.request)`` (PBAC). Status map: 400 invalid JSON / pydantic
      error / VoiceOptionError (``{"error", "field", "valid"?}``); 403 AgentAccessDenied; 404 agent not found;
      502 RuntimeError from a backend; 503 ImportError / VoiceBackendUnavailable / no bot_manager. All segments or
      nothing: a failing segment fails the request.
      """

      async def post(self) -> web.Response:
          """Return ``SpeakResponse`` as JSON."""
  ```

### Module 3: Authenticated voice WebSocket base
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` (new)
- **Responsibility**: handshake, JWT auth, navigator session from the token, agent + PBAC, close codes, error frames.
- **Depends on**: existing only
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/voice_ws.py  (new)
  JWT_SUBPROTOCOL: str = "jwt"
  WS_CLOSE_BAD_REQUEST, WS_CLOSE_UNAUTHORIZED, WS_CLOSE_FORBIDDEN, WS_CLOSE_NOT_FOUND, WS_CLOSE_UNAVAILABLE = (
      4400, 4401, 4403, 4404, 4503,
  )


  class VoiceWSContext(BaseModel):
      """What a voice socket knows after the handshake (``arbitrary_types_allowed``)."""

      ws: Any                  # aiohttp WebSocketResponse
      user: Any                # parrot.core.ws_auth.AuthenticatedUser
      agent: Any               # AbstractBot
      agent_id: str
      session_id: str          # uuid4 per connection


  class AuthenticatedVoiceWS:
      """Base for agent-scoped voice WebSockets (FEAT-941).

      Order (each step fails closed):
        1. Token from ``Sec-WebSocket-Protocol: jwt, <token>`` → ``TokenValidator.validate`` (core/ws_auth.py:77);
           the handshake echoes only ``jwt`` — never the token. Without it, the first text frame must be
           ``{"type":"auth","token"}`` within ``auth_timeout`` (else close 4401). Binary before auth is dropped.
        2. ``navigator_session.get_session(request, user.raw_payload, new=False)``; None or RuntimeError → 4401.
        3. ``request.app["bot_manager"]`` missing → 4503; ``get_bot(agent_id, request=request)``:
           AgentAccessDenied → 4403, None → 4404.
      Then ``connected`` / ``auth_success`` frames and ``await self.serve(ctx)``.
        4. While ``serve`` runs, a watcher task re-reads the session every ``session_recheck_interval`` seconds with
           ``request[SESSION_STORAGE].load_session(request=request, userdata=user.raw_payload, new=False,
           ignore_cookie=True)`` — the storage, not ``get_session``, because ``get_session`` returns the
           per-request cached ``request[SESSION_OBJECT]`` and would never see a logout. None or any exception →
           close 4401 with reason ``session_expired`` (fail closed). The watcher never saves the session, so it
           does not extend the session's lifetime. ``session_recheck_interval <= 0`` disables the watcher.
      """

      def __init__(
          self, *, token_validator: Optional[TokenValidator] = None, auth_timeout: float = 10.0,
          max_msg_size: int = 4 * 1024 * 1024, session_recheck_interval: float = 30.0,
      ) -> None:
          """``token_validator`` defaults to ``TokenValidator(allow_anonymous=False)``."""

      async def handle(self, request: web.Request) -> web.WebSocketResponse:
          """aiohttp GET handler: run steps 1–3, then ``serve`` alongside the step-4 watcher; always cancels the
          watcher and closes the socket on exit."""

      async def serve(self, ctx: VoiceWSContext) -> None:
          """Subclass hook: the message loop. ``ping`` → ``pong`` is handled by subclasses' loops."""

      async def send_error(self, ws: Any, code: str, message: str, **extra: Any) -> None:
          """Send ``{"type": "error", "code", "message", **extra}``; never raises on a closed socket."""
  ```

### Module 4: Transcription WebSocket
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py` (new)
- **Responsibility**: the `/ws/transcribe/{agent_id}` protocol in §2.
- **Depends on**: M1, M3
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py  (new)
  INPUT_SAMPLE_RATE: int = 16000
  MIN_UTTERANCE_MS: int = 500


  class TranscribeWSHandler(AuthenticatedVoiceWS):
      """GET /ws/transcribe/{agent_id} — transcription only; never calls the agent.

      One ``VoiceTranscriber`` (``build_transcriber_config(resolve_stt_options(...))``) per connection, created at
      ``start_session`` and closed when the socket ends. Binary frames before ``start_session`` → error
      ``SESSION_NOT_STARTED``. An utterance under MIN_UTTERANCE_MS → ``recording_ignored``; a buffer over
      ``max_audio_duration_seconds`` × 16000 × 2 bytes → error ``AUDIO_TOO_LONG`` and the utterance is dropped.
      Closed utterances go to a per-connection queue drained by one worker task (arrival order); recording may
      continue meanwhile. WAV written to a ``tempfile`` and always unlinked. VoiceOptionError → ``BAD_REQUEST``
      (``field``/``valid``); VoiceBackendUnavailable/ImportError → ``STT_UNAVAILABLE``;
      RuntimeError/ValueError from the backend → ``STT_FAILED``. Transcript text is never logged.
      """

      async def serve(self, ctx: VoiceWSContext) -> None:
          """Message loop for the frames in §2."""

      @staticmethod
      def pcm_to_wav(pcm: bytes, sample_rate: int = INPUT_SAMPLE_RATE) -> bytes:
          """Wrap PCM16LE mono in a WAV container (stdlib ``wave``)."""
  ```

### Module 5: Narration WebSocket
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` (new)
- **Responsibility**: the `/ws/speak/{agent_id}` protocol in §2.
- **Depends on**: M2, M3
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/speak_ws.py  (new)
  class SpeakWSHandler(AuthenticatedVoiceWS):
      """GET /ws/speak/{agent_id} — streams ``speech_segment`` frames as ``synthesize_segments`` yields them.

      ``speak`` frames validate as ``SpeakRequest`` (+ ``request_id``, generated when absent). One narration in
      flight per connection: a new ``speak`` cancels the running task, which ends with ``speech_cancelled``;
      ``cancel`` does the same without starting another. Errors are per request (``error`` with ``request_id``);
      the socket stays open.
      """

      async def serve(self, ctx: VoiceWSContext) -> None:
          """Message loop for the frames in §2."""
  ```

### Module 6: Route registration
- **Path**: `packages/ai-parrot-server/src/parrot/manager/manager.py` (modify)
- **Responsibility**: mount the three routes under the voice import guard; close shared synthesizers on cleanup.
- **Depends on**: M2, M4, M5
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/manager/manager.py  (modifies; new method before _build_broadcast_service, verified: manager.py:2028)
  class BotManager:
      def _register_speech_routes(self, router, app: web.Application) -> bool:
          """Mount POST /api/v1/agents/speak/{agent_id} (AgentSpeak), GET /ws/transcribe/{agent_id}
          (TranscribeWSHandler().handle) and GET /ws/speak/{agent_id} (SpeakWSHandler().handle).

          ImportError → warning naming 'ai-parrot-integrations[voice]', return False (boot continues), mirroring
          _register_transcribe_route (verified: manager.py:1956). On success appends close_shared_synthesizers to
          app.on_cleanup when it imports. Returns True when the routes were registered.
          """
  # call site: after `self._register_voice_chat_routes(self.app)` (verified: manager.py:2669)
  ```

### Module 7: Wiki page
- **Path**: `wiki/server/frontend/voice-stt-tts-endpoints.md` (new)
- **Responsibility**: consumer guide: both transports, protocols, close codes, errors, auth exclusions, the
  end-to-end flow (STT → chat → A2UI → TTS / avatar). Seeded from
  `sdd/state/FEAT-941/consumer-integration-guide.md`.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_resolve_stt_options_gemini_default_model` | M1 | `gemini`/`google` without model → `gemini-3.6-flash` |
| `test_resolve_stt_options_model_allowlist` | M1 | allowlisted model passes; unknown → VoiceOptionError(field=stt_model, valid=models) |
| `test_resolve_stt_options_model_requires_gemini` | M1 | `stt_model` with `moonshine` or no backend → VoiceOptionError |
| `test_transcribe_only_passes_model_to_config` | M1 | HTTP form `stt_model` reaches `VoiceTranscriberConfig.model`; 400 body has `valid_models` |
| `test_split_speech_segments` | M2 | markdown flattened; sentence and blank-line splits; hard split > 400 chars; no empties |
| `test_resolve_tts_config_precedence` | M2 | request > agent `speech_*` > defaults; agent `gemini` → `google`; unknown backend → error |
| `test_synthesize_segments_shared_vs_ephemeral` | M2 | shared path never closes; ephemeral closed even on error; `duration_ms` from WAV header |
| `test_agent_speak_status_map` | M2 | 400 / 403 / 404 / 502 / 503 per §3 M2 |
| `test_voice_ws_subprotocol_echoes_jwt_only` | M3 | handshake protocol is `jwt`; the token is never echoed |
| `test_voice_ws_first_message_auth_and_timeout` | M3 | `auth` frame works; no auth within timeout → 4401 |
| `test_voice_ws_fail_closed` | M3 | invalid token / no session → 4401; PBAC deny → 4403; unknown agent → 4404; no bot_manager → 4503 |
| `test_voice_ws_session_recheck_closes_on_logout` | M3 | storage `load_session` returns None (or raises) after connect → socket closed 4401 `session_expired`; a live session keeps it open; interval `0` never re-checks |
| `test_transcribe_ws_roundtrip` | M4 | start_session → PCM → stop_recording → one `transcription` with utterance_id |
| `test_transcribe_ws_guards` | M4 | < 500 ms ignored; over max → AUDIO_TOO_LONG; audio before start → SESSION_NOT_STARTED; bad option → BAD_REQUEST |
| `test_transcribe_ws_order_and_no_transcript_logs` | M4 | two utterances answered in order; caplog holds no transcript text |
| `test_speak_ws_streams_in_order` | M5 | N `speech_segment` frames in order, then `speech_complete` |
| `test_speak_ws_supersede_and_cancel` | M5 | new `speak` → previous `speech_cancelled`; `cancel` stops the running one |
| `test_speech_routes_registered` | M6 | three routes mounted; ImportError → warning, False, boot continues |

### Integration Tests
| Test | Description |
|---|---|
| `test_agent_speak.py::test_speak_end_to_end` | aiohttp test client, fake bot_manager + patched synthesizer: POST → SpeakResponse |
| `test_transcribe_ws.py::test_ws_end_to_end` | aiohttp test client WS with subprotocol, patched TokenValidator / get_session / VoiceTranscriber |
| `test_speak_ws.py::test_ws_end_to_end` | same for `/ws/speak` |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py
- packages/ai-parrot-server/tests/handlers/test_agent_voice.py
- packages/ai-parrot-server/tests/handlers/test_agent_speak.py
- packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py
- packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py
- packages/ai-parrot-server/tests/handlers/test_speak_ws.py
- packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def pcm_one_second() -> bytes:
    return b"\x00\x00" * 16000          # 1 s of PCM16 silence at 16 kHz

@pytest.fixture
def fake_synthesis_result():
    # SynthesisResult(audio=<valid WAV bytes>, mime_format="audio/wav")
    ...
```

No real provider is called: `VoiceTranscriber`, `VoiceSynthesizer`, `TokenValidator`,
`navigator_session.get_session` and `BotManager.get_bot` are patched.

---

## 5. Acceptance Criteria

- [ ] **AC1** `POST /api/v1/agents/transcribe/{agent_id}` with `stt_backend=gemini` and no `stt_model` builds `VoiceTranscriberConfig(model="gemini-3.6-flash")`.
- [ ] **AC2** `stt_model` from `GEMINI_STT_MODELS` is passed through; an unknown model → 400 `{"error", "field": "stt_model", "valid_models": [...]}`; `stt_model` with a non-gemini or absent backend → 400.
- [ ] **AC3** Existing behaviour holds: no `stt_backend` → `faster_whisper` (transcriber config built with no kwargs); unknown backend → 400 with `valid_backends`; `test_agent_voice.py`, `test_agent_voice_integration.py` and `test_avatar_endpoint.py` pass unchanged. In `test_transcribe_stt.py` only what AC1 forces changes: the two Gemini config assertions (`test_gemini_backend_and_aliases`, `test_post_returns_the_transcript`) gain `"model": "gemini-3.6-flash"`, and the fake handler gains `_stt_model`.
- [ ] **AC4** `POST /api/v1/agents/speak/{agent_id}` returns `SpeakResponse`; the segments' texts, in order, are the sentences of `split_speech_segments(text)`; each `audio_base64` decodes; status map 400/403/404/502/503 as in §3 M2.
- [ ] **AC5** Voice defaults follow request > agent `speech_*` > `TTSConfig`; an agent with `speech_backend="gemini"` narrates with `google`.
- [ ] **AC6** The shared synthesizer is used only when the request overrides nothing; otherwise an ephemeral synthesizer is created and closed.
- [ ] **AC7** Both sockets: the handshake echoes only `jwt`; invalid token, missing session or auth timeout → close 4401; PBAC denial → 4403; unknown agent → 4404; missing `bot_manager` → 4503; an open socket whose navigator session disappears (logout or expiry) is closed with 4401 (`session_expired`) within `session_recheck_interval` (default 30 s).
- [ ] **AC8** `/ws/transcribe` follows the §2 protocol: one `transcription` per `stop_recording`, in order; < 500 ms → `recording_ignored`; over the max duration → `AUDIO_TOO_LONG`; invalid options → `BAD_REQUEST` with `field`/`valid`; transcripts never logged; temp WAVs always unlinked.
- [ ] **AC9** `/ws/speak` streams `speech_segment` frames in order and ends with `speech_complete`; a new `speak` or a `cancel` ends the running narration with `speech_cancelled`.
- [ ] **AC10** `BotManager` mounts the three routes under the import guard; a missing voice stack logs a warning and boot continues; `close_shared_synthesizers` runs on app cleanup.
- [ ] **AC11** `wiki/server/frontend/voice-stt-tts-endpoints.md` exists (`parrot sdd techwiki check`).
- [ ] **AC12** `ruff check` clean on every changed file; no new dependency; no public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified against `origin/dev` 956ad11a0b
> (`packages/` identical to f7e407900a).

### Verified Imports
```python
from parrot.handlers.agent import AgentTalk                       # agent_voice.py:46 (relative: from .agent import AgentTalk)
from navigator.views import BaseView                              # handlers/avatar_fullmode.py:44
from navigator_auth.decorators import is_authenticated, user_session  # handlers/agent_voice.py:43
from navigator_session import get_session                         # handlers/agent.py:24
from navigator_session.conf import SESSION_STORAGE                # navigator_session/conf.py:25 (request key of the storage)
from parrot.core.ws_auth import TokenValidator, AuthenticatedUser # core/ws_auth.py:30 (__all__)
from parrot.auth.agent_guard import AgentAccessDenied             # auth/agent_guard.py:27
from parrot.outputs.formats.text import markdown_to_plain         # outputs/formats/text.py:115
from parrot.bots.agent import _SPEECH_TO_TTS_BACKEND              # bots/agent.py:36 (private constant — import, do not copy)
# lazy (inside functions only — server boot must not require ai-parrot-integrations):
from parrot.voice.transcriber.transcriber import VoiceTranscriber                     # used at agent_voice.py:267
from parrot.voice.transcriber.models import TranscriberBackend, VoiceTranscriberConfig  # transcriber/models.py:16,34
from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer, close_shared_synthesizers  # tts/synthesizer.py:23,186,213
from parrot.voice.tts.models import TTSConfig, SynthesisResult                       # tts/models.py:17
```

### Existing Class Signatures
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
_STT_BACKEND_ALIASES: Dict[str, str] = {"openai": "openai_whisper", "google": "gemini"}   # line 76
_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8}){0,3}$")           # line 82
class AgentVoiceTalk(AgentTalk):                                         # line 101 (@is_authenticated @user_session)
    def post_init(self, *args, **kwargs) -> None                         # sets _stt_backend/_stt_language/_tts_backend/_tts_format
    def _read_voice_options(self, data: dict) -> None                    # line 182; `stt = data.pop("stt_backend", None)` line 191
    async def _transcribe_attachment(self, file_info: dict) -> str       # `config_kwargs: Dict[str, Any] = {}` line 286
    def _resolve_stt_backend(self, backend_enum: Any) -> Optional[Any]   # line 331 (called directly by test_transcribe_stt.py:136)
    def _openai_api_key(self) -> str                                     # raises HTTP 503 without OPENAI_API_KEY
    async def _synthesize(self, text: str) -> Tuple[str, str]            # TTSConfig(backend=..., mime_format=...) line 539
class AgentTranscribeOnly(AgentVoiceTalk):                               # line 553; post() returns {"text": ...}

# packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py
class TranscriberBackend(str, Enum): FASTER_WHISPER, OPENAI_WHISPER, MOONSHINE, GEMINI   # line 16
class VoiceTranscriberConfig(BaseModel):                                 # line 34
    backend: TranscriberBackend = FASTER_WHISPER
    model: Optional[str] = None                                          # line 53 — gemini model id
    language: Optional[str] = None
    max_audio_duration_seconds: int = 60  # ge=1, le=300                 # line 68
    openai_api_key: Optional[str] = None
# packages/ai-parrot-integrations/src/parrot/voice/transcriber/transcriber.py
class VoiceTranscriber:                                                  # line 30
    def __init__(self, config: VoiceTranscriberConfig)                   # line 64
    # gemini: GeminiTranscriberBackend(model=self.config.model)          # line 108
    async def transcribe_file(self, file_path: Path, language: Optional[str] = None) -> TranscriptionResult  # line 122; ValueError if duration > max
    async def close(self) -> None                                        # line 305
# packages/ai-parrot-client-google/src/parrot/clients/google/analysis.py
async def transcribe_audio(self, audio, mime_type=None, language=None,
                           model=GoogleModel.GEMINI_3_8_FLASH, prompt=None, timeout=120) -> AIMessage   # line 836
# packages/ai-parrot-client-google/src/parrot/clients/google/models.py
GoogleModel.GEMINI_3_6_FLASH = "gemini-3.6-flash"                        # line 31

# packages/ai-parrot-integrations/src/parrot/voice/tts/models.py
class TTSConfig(BaseModel):                                              # line 17
    backend: Literal["google", "elevenlabs", "openai", "supertonic", "polly"] = "google"   # line 47
    voice: Optional[str]; language: Optional[str]; mime_format: str = "audio/ogg"           # lines 54, 58, 62
    total_step: int; speed: float; polly_engine; polly_region
class SynthesisResult(BaseModel): audio: bytes; mime_format: str; duration_s: Optional[float]   # mime_format line 144
# packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py
class VoiceSynthesizer:                                                  # line 23
    async def synthesize(self, text: str, *, language: Optional[str] = None) -> SynthesisResult   # line 124
    async def close(self) -> None
async def get_shared_synthesizer(config: TTSConfig) -> VoiceSynthesizer  # line 186 — callers must not close it
async def close_shared_synthesizers() -> None                            # line 213

# packages/ai-parrot/src/parrot/bots/agent.py
_SPEECH_TO_TTS_BACKEND = {"google_tts": "google", "supertonic": "supertonic", "aws_polly": "polly"}   # line 36
class BasicAgent(...):
    speech_backend: SpeechBackend = "gemini"      # line 73 ("gemini" | "google_tts" | "supertonic" | "aws_polly")
    speech_voice: Optional[str] = None            # line 75
    speech_language: Optional[str] = None         # line 76
    speech_format: Optional[str] = None           # line 77
    speech_tts_options: Dict[str, Any] = {}       # line 78

# packages/ai-parrot/src/parrot/core/ws_auth.py
class AuthenticatedUser: user_id: str; username: str; email: str; roles; permissions; raw_payload: Dict[str, Any]   # line 34
class TokenValidator:                                                    # line 44
    def __init__(self, *, secret_key=None, algorithm="HS256", validator_func=None, allow_anonymous=False)   # line 54
    async def validate(self, token: str) -> Optional[AuthenticatedUser]  # line 77

# navigator_session/__init__.py (site-packages)
async def get_session(request, userdata: dict = None, new: bool = False, ignore_cookie: bool = True) -> Optional[SessionData]   # line 55
#   caches the session in request[SESSION_OBJECT]; raises RuntimeError without session storage
#   returns the cached request[SESSION_OBJECT] when set → cannot be used to re-check a live socket
# navigator_session/storages/redis.py (site-packages)
async def load_session(self, request, userdata: dict = None, response=None, new: bool = False,
                       ignore_cookie: bool = True, merge_userdata: bool = False) -> SessionData   # line 111
#   reads session:{request[SESSION_ID]} from Redis on every call; None once logout deleted the key; never saves

# packages/ai-parrot/src/parrot/auth/eval_context.py
async def build_eval_context(request) -> object | None   # line 23 — reads request.session, else get_session(request)

# packages/ai-parrot-server/src/parrot/manager/manager.py
async def get_bot(self, name: str, new: bool = False, session_id: str = "", request: Optional[web.Request] = None, **kwargs) -> AbstractBot   # line 857
def _register_transcribe_route(self, router) -> bool        # line 1956 (pattern to mirror)
def _register_voice_chat_routes(self, app: web.Application) -> bool   # line 1988
def _build_broadcast_service(self, app: web.Application)    # line 2028
self._register_voice_chat_routes(self.app)                  # line 2669 (setup call site)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `resolve_stt_options` | `TranscriberBackend`, `_STT_BACKEND_ALIASES`, `_LANGUAGE_TAG_RE` | lazy import / module constants | `transcriber/models.py:16`, `agent_voice.py:76,82` |
| `build_transcriber_config` | `VoiceTranscriberConfig(model=...)` | constructor | `transcriber/models.py:53` |
| `AuthenticatedVoiceWS` | `TokenValidator.validate` | method call | `core/ws_auth.py:77` |
| `AuthenticatedVoiceWS` | `navigator_session.get_session(request, payload, new=False)` | function call | `navigator_session/__init__.py:55` |
| `AuthenticatedVoiceWS`, `AgentSpeak` | `BotManager.get_bot(agent_id, request=request)` | method call | `manager.py:857` |
| `synthesize_segments` | `get_shared_synthesizer` / `VoiceSynthesizer.synthesize` | function / method call | `tts/synthesizer.py:186,124` |
| `TranscribeWSHandler` | `VoiceTranscriber.transcribe_file` | method call | `transcriber/transcriber.py:122` |
| `_register_speech_routes` | `router.add_view`, `app.router.add_get`, `app.on_cleanup` | aiohttp | `manager.py:1956-1986` pattern |

### Does NOT Exist (Anti-Hallucination)
- ~~`stt_model`~~ anywhere in ai-parrot-server / ai-parrot-integrations — introduced by M1.
- ~~`POST /api/v1/agents/speak/...`~~, ~~`/ws/transcribe/...`~~, ~~`/ws/speak/...`~~ — no such routes before this feature.
- ~~`/api/v1/speech/transcribe`~~ — lives only in the consumer's server; ai-parrot never had it.
- ~~`ProgramAnalyst`~~ — not in this repository (consumer class).
- ~~A shared function that extracts the `jwt` subprotocol token~~ — only private methods in `VoiceChatHandler` and `AudioFormWSHandler`; do not import them.
- ~~`SpeakableFlattener` without `[liveavatar]`~~ — `parrot.integrations.liveavatar.__init__` imports the LiveKit stack eagerly (lines 9-24); do not import it from the new modules.
- ~~Server-side VAD for batch transcribers~~ — `VoiceTranscriber` has none (faster-whisper's internal `vad_filter` is backend-private).
- ~~`TokenValidator` revocation check~~ — it only decodes the JWT; revocation is covered by requiring an existing navigator session.
- ~~A `SPEECH_TO_TEXT_MODEL` setting in ai-parrot~~ — that env var belongs to the consumer's code.
- ~~A navigator_session call that re-validates an already-loaded session~~ — `get_session` returns the cached
  `request[SESSION_OBJECT]`; the M3 watcher calls `request[SESSION_STORAGE].load_session(...)` directly.
- ~~`gemini-3.5-flash-lite` in `GEMINI_STT_MODELS`~~ — dropped by the owner (2026-12-02).

### Edit Sites (Blueprint Anchors)

Verified against: 956ad11a0b

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` | MODIFY | `_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8}){0,3}$")` | `agent_voice.py:82` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` | MODIFY | `        stt = data.pop("stt_backend", None)` | `agent_voice.py:191` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` | MODIFY | `            config_kwargs: Dict[str, Any] = {}` | `agent_voice.py:286` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` | MODIFY | `class AgentTranscribeOnly(AgentVoiceTalk):` | `agent_voice.py:553` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `    def _build_broadcast_service(self, app: web.Application):` | `manager.py:2028` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `        self._register_voice_chat_routes(self.app)` | `manager.py:2669` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py` | MODIFY | `def _patch_multipart(files: dict, form: dict, seen: list):` | `test_transcribe_stt.py:376` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py` | CREATE | — | — | — |
| `wiki/server/frontend/voice-stt-tts-endpoints.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Lazy-import the voice stack inside functions, exactly as `agent_voice.py` does: server boot never requires
  `ai-parrot-integrations[voice]`; the import guard in `_register_speech_routes` is defence in depth.
- HTTP views: `@is_authenticated()` + `@user_session()` on a `BaseView`, as `FullmodeStartView`.
- WebSocket: `web.WebSocketResponse(heartbeat=30.0, max_msg_size=..., protocols=("jwt",) only when the client
  offered it)`; mirror `VoiceChatHandler.handle_websocket` (`voice/handler.py:1127`) for frame dispatch.
- Error bodies keep the existing `_json_error` shape (`{"error": message, **extra}`, `agent_voice.py:85`).
- Logging via `self.logger`; never log transcripts or narration text (lengths and ids only).
- `black` (line length 120) and `ruff check`.

### Known Risks / Gotchas
- **PBAC fails open without a session.** `enforce_agent_access` returns early when `build_eval_context` yields
  None. M3 therefore loads the session **before** `get_bot` and closes 4401 when it cannot — the socket fails
  closed even though the helper underneath does not.
- **Session storage on excluded routes.** `get_session` needs `request[SESSION_STORAGE]` from navigator-session's
  middleware; the WS routes are excluded from the *auth* middleware only. Verify in the M3 tests that the storage
  is present (RuntimeError → 4401, never an unauthenticated socket).
- **`TokenValidator` fallback.** Without navigator-auth and without a secret it accepts any token "for testing";
  the mandatory session load still closes such a socket (no session storage → 4401).
- **Token revocation.** `TokenValidator` does not check revocation; requiring a live navigator session means a
  logged-out user's token stops opening sockets, and the M3 watcher closes an already-open socket within
  `session_recheck_interval` (one Redis GET per socket per interval).
- **Host auth exclusions.** Without `/ws/transcribe/*` and `/ws/speak/*` in the host's exclude list
  (`auth.add_exclude_list`, or navigator-auth `ROUTES_EXCLUDED`) the handshake gets 401 from the middleware.
- **Shared-synthesizer cache growth.** `get_shared_synthesizer` caches by config with no bound; per-request
  overrides must use an ephemeral synthesizer or arbitrary `voice` strings would grow the cache (AC6).
- **Google TTS output is always WAV** whatever `audio_format` asks (`google_backend.py:205`); segments report the
  truthful `mime_format`.
- **Moonshine is English-only**; a `language` hint is recorded, not used to switch models.
- **Max utterance** follows `VoiceTranscriberConfig.max_audio_duration_seconds` (default 60 s ≈ 1.92 MB of PCM).

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none new: aiohttp, pydantic, navigator-api, navigator-auth, navigator-session and the voice stack are already declared |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | HTTP `AgentSpeak` synthesizes segments sequentially | latency = sum of sentence syntheses | a step regularly has > 3 sentences and HTTP latency matters (the WS already streams the first sentence early) |
| M4 | whole-utterance batch transcription, no partials | no live captions while speaking | a backend with streaming STT is added |

---

## Decisions

```yaml
schema_version: 1
document_id: voice-speak-transcribe-endpoints
entries:
  - id: voice-ws-session-from-jwt
    statement: Agent-scoped voice WebSockets authenticate with the jwt Sec-WebSocket-Protocol token, load the navigator session from its payload and resolve the agent through BotManager.get_bot(request=...); a socket without a session is closed, never served.
    relation: requires
    about: [server]
    targets: [file:packages/ai-parrot/src/parrot/core/ws_auth.py, sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot]
    contradicts: []
    supersedes: []
    rationale: "enforce_agent_access fails open when no session is found, and WebSocket routes bypass navigator-auth's middleware; loading the session from the token restores HTTP-equivalent PBAC."
    rejected_alternatives: ["JWT identity only, no PBAC on the socket", "allow only agents without PBAC policies over WebSocket"]
  - id: gemini-stt-default-model
    statement: Gemini speech-to-text requested through the ai-parrot-server voice handlers defaults to gemini-3.6-flash and accepts other models only from an allowlist via stt_model.
    relation: constrains
    about: [server]
    targets: [sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentTranscribeOnly, sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment]
    contradicts: []
    supersedes: []
    rationale: "gemini-3.8-flash has ~2.5x higher time-to-first-token than gemini-3.6-flash for short voice questions."
    rejected_alternatives: ["change GoogleGenAIClient.transcribe_audio's default (would also move Telegram/MS Teams voice notes)"]
  - id: narration-per-sentence-segments
    statement: Text-to-speech narration endpoints return the narrated text as ordered per-sentence segments, each with its own audio, identically over HTTP and WebSocket.
    relation: constrains
    about: [server]
    targets: [sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer]
    contradicts: []
    supersedes: []
    rationale: "Narration UIs draw the sentence being read as a subtitle; per-sentence segments give subtitle sync without timing math and let the WebSocket stream the first sentence early."
    rejected_alternatives: ["one audio plus start/end offsets (server-side audio concatenation, fragile for MP3)", "one audio plus the full text (no sentence-level subtitles)"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:3d066b7f680c6052274ddbee75f5d6fa87d2fbc0f8ad4214eccf7108780291b9 evaluation_digest=sha256:f7e63a329a1673fbc0a0b5b880f8adf1744d9a0e77f4e985d82a814cff397d2a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:voice-speak-transcribe-endpoints#voice-ws-session-from-jwt@1; scope: sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot; message: sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot impacts 262 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._get_agent, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_a2a_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msagent_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msagentsdk_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msteams_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_slack_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_telegram_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_whatsapp_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_message, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_roost_wake, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_task, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py#MatrixCrewTransport._attach_swarm_toolkits, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py#MatrixCrewTransport.start, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/manager.py#TelegramBotManager._get_agent, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/manager.py#TelegramBotManager._start_bot, sym:packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py#navigator, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestHandleSlackJiraCallback.test_claim_conflict_keeps_success_page_and_schedules_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestHandleSlackJiraCallback.test_fires_dm_notification_when_notifier_available, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_connected_sends_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_connected_swallows_exceptions, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_failure_sends_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestStatePayloadShapeParity.test_manager_payload_drives_identity_and_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackAgentConfigJiraFields.test_config_accepts_jira_fields, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackAgentConfigJiraFields.test_config_jira_fields_default_to_none, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackWrapperJiraWiring.test_handle_command_dispatches_connect_jira, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackWrapperJiraWiring.test_handle_command_fallthrough_for_unknown, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#_make_minimal_wrapper, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_post_auth_capability_gate.py#_make_wrapper, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_logout_after_restart_still_removes_the_persisted_link, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_logout_with_no_session_and_no_link_changes_nothing, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_picker_callback_resolves_the_clicking_user, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_telegram_restart_retains_link, sym:packages/ai-parrot-integrations/tests/integrations/test_jira_oauth_integration.py#TestIntegrationManagerJiraWiring.test_slack_bot_no_oauth_manager_without_config, sym:packages/ai-parrot-integrations/tests/integrations/test_jira_oauth_integration.py#TestIntegrationManagerJiraWiring.test_slack_bot_passes_oauth_manager_when_configured, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_bot_error_yields_failed_result, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_correlation_falls_back_to_task_id, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_emits_result_with_correlation, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_handles_aimessage_response, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_schema_in_prompt, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#_wake, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#test_messages_that_are_not_addressed_queries_are_not_served, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_an_unresolvable_bot_gets_neither_toolkit_nor_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_each_swarm_toolkit_receives_its_agents_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_without_a_factory_the_swarm_toolkit_keeps_the_tunnel_path, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_includes_jira_commands_when_handlers_are_registered, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_omits_jira_commands_when_handlers_are_not_registered, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_wrapper_discovers_agent_commands_without_manager_input, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_menu_failure_does_not_abort_startup, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_registers_menu_when_enabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_skips_menu_when_disabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestNavigatorAuthClient.test_login_failure, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestNavigatorAuthClient.test_login_success, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestTelegramBotManagerMenuDelegation.test_start_bot_delegates_menu_when_enabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestTelegramBotManagerMenuDelegation.test_start_bot_skips_menu_when_disabled, sym:packages/ai-parrot-integrations/tests/test_telegram_jira_principal.py#test_build_principal_resolver_registers_authdb, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#_make_wrapper, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_handle_voice_degrades_on_tts_error, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_handle_voice_replies_with_voice, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_audio_to_ogg_decodes_container_by_mime, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_audio_to_ogg_keeps_unknown_mime_as_raw_pcm, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_disabled_synth_never_invoked, sym:packages/ai-parrot-integrations/tests/voice/tts/test_tts_integration.py#_make_wrapper_for_integration, sym:packages/ai-parrot-integrations/tests/voice/tts/test_tts_integration.py#test_voice_in_voice_out_flow, sym:packages/ai-parrot-server/src/parrot/handlers/a2ui.py#A2UIHandler._authenticate, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_mcp_servers, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_mcp_servers_to_tool_manager, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._check_pbac_agent_access, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._extract_infographic_explanation, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_datasets_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_mcp_servers_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_tools_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_infographic_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_to_output_mode, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_agent_name, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_output_format, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_output_mode, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_user_session, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_attachments, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._hydrate_cold_session, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._maybe_start_avatar_speaker, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._notify_ws_channel, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._push_voice_answer_audio, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._resolve_bot, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._sync_brain_admin_tools, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.get, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.put, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#BotManagement.put, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.get, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler._toolkit, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler.get, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler.post, sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._a2ui_deeplink_invoker, sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._a2ui_deeplink_runtime_factory, sym:packages/ai-parrot-server/tests/handlers/test_prompt_library_handler.py#TestPromptLibraryHandler.test_patch_dict_keeps_author_and_stamps_updated_at, sym:packages/ai-parrot-server/tests/manager/test_load_bots_experts.py#test_expert_reachable_through_get_bot, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_guards.py#test_get_bot_refuses_studio_prefixes, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_guards.py#test_get_bot_still_resolves_legacy_names, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_denied_caller_triggers_no_configure_or_build_on_any_path, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_enforces_pbac_on_the_bare_name, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_needs_the_runtime, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_refused_build_is_not_served, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_get_bot_global_fallback, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_warm_cache_unreachable_from_legacy, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#_patch, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#_FakeVault.retrieve, sym:packages/ai-parrot-server/tests/test_teams_connections_wiring.py#test_teams_connect_end_to_end, sym:packages/ai-parrot-server/ui/src/lib/api/passkey.ts#renamePasskey, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#TestObscuraSetupGetDriver.test_builds_correct_playwright_config, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#TestObscuraSetupGetDriver.test_ignores_browser_field_always_chromium, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#test_registry_forwards_recording_only_to_playwright, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_cdp_derives_endpoint_from_obscura_port, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_connects_over_cdp, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_quit_does_not_close_external_browser_unless_owned, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraRendererNavigationWorkarounds.test_wait_for_load_state_polls_ready_state, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestLegacyAdvancedActionDelegation.test_exec_conditional_uses_advanced_actions, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestLegacyAdvancedActionDelegation.test_exec_loop_uses_advanced_actions, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_auto_generate, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_cached_plan, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_explicit_plan, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_plan_dict, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_raw_steps, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestComparePRVersions.test_compare_pr_versions_added_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestComparePRVersions.test_compare_pr_versions_happy, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_compare_pr_versions_uses_cache, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_404, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_cache_populated_by_first_call, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_full_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_large_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_line_slice, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestRepoDirectoryListing.test_list_repo_directory_offloads_sync_helper, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_default_max_results, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_rate_limited, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_respects_max_results, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_scopes_to_repo, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_delegation.py#toolkit, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestGetProjectsAuthProbe._toolkit, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_atlassian_url_no_longer_implies_basic_auth, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_env_credentials_not_used_without_explicit_auth_type, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_explicit_basic_auth_with_env_creds_still_works, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_explicit_static_mode_missing_creds_defers_to_llm, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_no_auth_type_enters_unauthenticated_state, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_tool_call_raises_authorization_required, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_client_cache_invalidated_when_token_hash_changes, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_client_is_cached_when_token_unchanged, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_different_users_get_separate_clients, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_jiratoolkit_cache_keyed_by_principal, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_legacy_modes_are_noop, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_pre_execute_sets_jira_client, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPrincipalIsolation.test_interleaved_principals_never_see_each_others_client, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPrincipalIsolation.test_read_interface_is_call_local_in_3lo, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_site_url.py#_make, sym:packages/ai-parrot/tests/auth/test_dataset_guard.py#TestFilterDatasets.test_filter_datasets_fail_open_on_importerror, sym:packages/ai-parrot/tests/auth/test_integrations_service_authorizer.py#test_list_for_principal_uses_authorizer, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_connected_descriptor_contains_channel_neutral_fields, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_disconnected_descriptor_does_not_probe_owner, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_needs_reconnect_preserves_account_metadata, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_cache_ttl_applied, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_empty_dir_initializes_zero_policies, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_with_policies_loads_and_registers, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_bare_devloop_invokes_run, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_revise_flag_passthrough, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_run_brief_yes_invokes_console, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_inline_batch_does_not_import_tui, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_list_unchanged_exit_zero, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_non_tty_without_name_exit_2, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_session_last_resolves_pointer, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_ui_tui_on_non_tty_exit_2, sym:packages/ai-parrot/tests/cli/test_repl_identity_matrix.py#_invoke, sym:packages/ai-parrot/tests/cli/test_repl_identity_matrix.py#test_standalone_broker_client_closed_on_exit, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_new_execution_after_expiry, sym:packages/ai-parrot/tests/knowledge/wiki/test_wiki_tools.py#TestWikiNoteTool.test_note_survives_bookkeeper_failure, sym:packages/ai-parrot/tests/knowledge/wiki/test_wiki_tools.py#TestWikiRememberTool.test_remember_survives_bookkeeper_failure, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_deny_raises_agent_access_denied, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_empty_permissions_allows_anyone, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_propagates_access_denied_not_swallowed, sym:packages/ai-parrot/tests/registry/test_remote_kind.py#test_remote_entry_is_pbac_checked_before_the_remote_refusal, sym:packages/ai-parrot/tests/test_jira_specialist_grounding.py#_make_agent, sym:packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py#_build_tool_output_pipelines, sym:packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py#_make_guardrail, sym:packages/ai-parrot/tests/unit/test_oauth_callback_routes.py#TestJiraOAuthCallback.test_jira_callback_alias_path, sym:packages/ai-parrot/tests/unit/test_oauth_callback_routes.py#TestJiraOAuthCallback.test_provider_denial_consumes_nonce_and_writes_nothing, sym:tests/integration/oauth2/test_e2e_o365_device_and_web_share_record.py#test_e2e_o365_device_and_web_share_record, sym:tests/integration/oauth2/test_e2e_slack_link.py#test_e2e_slack_link_then_connect, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_list_default_and_status_all, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_list_json, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_show_text_and_json, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_show_unknown_exit_1, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_acknowledge_accepts_human, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_acknowledge_restricts_human, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_audit_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_blockers_exit_0_when_none, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_blockers_exit_1_when_blocking, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_claim_busy_exit_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_busy_soft_success, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_force_is_passed_through, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_refuses_a_foreign_claim, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_compact_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_compact_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_context_empty, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_context_with_issues, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_export_changed, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_export_unchanged, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ingest_sdd_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ingest_sdd_calls_checkpoint, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_busy_soft_success, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_read_only_shared_root_is_reported, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ready_cli_prints_severity_order, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ready_lists_issues, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_calls_checkpoint, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_checkpoint_busy_nonfatal, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_re_ingests_sdd_graph, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_sync_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_sync_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_unclaim_refuses_a_foreign_claim, sym:tests/knowledge/wiki/test_cli_ledger_shared_log.py#test_cli_export_log_stage_is_rejected_without_writes, sym:tests/knowledge/wiki/test_cli_ledger_shared_log.py#test_cli_import_log_outputs_and_exit_codes, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_close_accepts_resolved_by, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_busy_falls_back_to_snapshot, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_dedupes_slug_against_existing_specs, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_json_matches_fixplan_schema, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_refuses_fast_override_on_vulnerability, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_survives_unreadable_index_dir, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_unclaim_roundtrip, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_no_key_skipped, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_no_matching_transition_fails, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_sends_basic_auth_and_accepts_any_2xx, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_transition_matches_status_and_comments, sym:tests/sdd_scripts/test_closeout_builtins.py#test_non_2xx_is_fail, sym:tests/sdd_scripts/test_closeout_builtins.py#test_push_gotify_request_shape, sym:tests/sdd_scripts/test_closeout_builtins.py#test_push_ntfy_request_shape, sym:tests/sdd_scripts/test_closeout_builtins.py#test_run_builtin_exception_becomes_fail, sym:tests/sdd_scripts/test_closeout_builtins.py#test_telegram_missing_token_skipped, sym:tests/sdd_scripts/test_closeout_builtins.py#test_telegram_payload, sym:tests/sdd_scripts/test_closeout_builtins.py#test_webhook_posts_context, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_invalid_return_origin_renders_error_template, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_web_branch_calls_persist_credential, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_web_branch_renders_postmessage_html, sym:tests/unit/integrations/oauth2/test_service.py#test_descriptor_updated_at_bumps_on_reconnect, sym:tests/unit/integrations/oauth2/test_service.py#test_list_for_principal_fails_closed_without_pdp, sym:tests/unit/integrations/oauth2/test_service.py#test_list_for_user_is_principal_alias, sym:tests/unit/integrations/oauth2/test_service.py#test_reconnect_with_different_account_resets_connected_at, sym:tests/unit/integrations/oauth2/test_service.py#test_service_list_for_principal_cross_channel, sym:tests/unit/integrations/oauth2/test_service.py#test_service_pbac_on_connect_and_disconnect, sym:tests/unit/integrations/oauth2/test_service.py#test_web_connect_requires_allowed_origin_after_pbac, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_active_immediately_skips_polling, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_failed_state_raises_value_error, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_polls_processing_to_active
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:voice-speak-transcribe-endpoints#narration-per-sentence-segments@1; scope: sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer; message: sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer impacts 19 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#get_shared_synthesizer, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_close_shared_synthesizers_best_effort, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_shared_synthesizer_concurrent_first_call, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_shared_synthesizer_same_config_same_instance, sym:packages/ai-parrot-integrations/tests/voice/tts/test_supertonic_backend.py#test_synthesizer_dispatches_supertonic, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_backend_cached, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_close_no_op_if_no_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_close_releases_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_creates_polly_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_default_config, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_delegates_to_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_lazy_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_no_backend_created_on_error, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_rejects_elevenlabs_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_rejects_openai_backend, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_build_honors_config_backend, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_build_prefers_supertonic, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_falls_back_to_google, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_returns_none_when_no_backend; inferred: sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py#build_audio_synthesizer, sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py#synthesize_with_fallback
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:voice-speak-transcribe-endpoints#gemini-stt-default-model@1; scope: sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment; message: sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment impacts 5 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentTranscribeOnly.post, sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk.handle_upload, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_duplicate_upload_names_are_independent, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_upload_filename_cannot_select_path, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_upload_filter_fields_and_default_extension

Diagnostics:
- none

Coverage:
- Subsystems: auth, integrations, server
- Unmapped tags: pbac, stt, tts, voice, websocket
- Targets resolved: 5/5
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
      "integrations",
      "server"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "pbac",
      "stt",
      "tts",
      "voice",
      "websocket"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:f7e63a329a1673fbc0a0b5b880f8adf1744d9a0e77f4e985d82a814cff397d2a",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:4ae47217cd6ad66ae3c1c467311137d7ca97d88893223996e6b5a2a02a5109b8",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot impacts 262 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._get_agent, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_a2a_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msagent_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msagentsdk_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_msteams_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_slack_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_telegram_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager._start_whatsapp_bot, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_message, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_roost_wake, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py#MatrixCrewAgentWrapper.handle_task, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py#MatrixCrewTransport._attach_swarm_toolkits, sym:packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py#MatrixCrewTransport.start, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/manager.py#TelegramBotManager._get_agent, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/manager.py#TelegramBotManager._start_bot, sym:packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py#navigator, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestHandleSlackJiraCallback.test_claim_conflict_keeps_success_page_and_schedules_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestHandleSlackJiraCallback.test_fires_dm_notification_when_notifier_available, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_connected_sends_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_connected_swallows_exceptions, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestSlackOAuthNotifier.test_notify_failure_sends_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_oauth_callback.py#TestStatePayloadShapeParity.test_manager_payload_drives_identity_and_dm, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackAgentConfigJiraFields.test_config_accepts_jira_fields, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackAgentConfigJiraFields.test_config_jira_fields_default_to_none, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackWrapperJiraWiring.test_handle_command_dispatches_connect_jira, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#TestSlackWrapperJiraWiring.test_handle_command_fallthrough_for_unknown, sym:packages/ai-parrot-integrations/tests/integrations/slack/test_slack_wrapper_jira.py#_make_minimal_wrapper, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_post_auth_capability_gate.py#_make_wrapper, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_logout_after_restart_still_removes_the_persisted_link, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_logout_with_no_session_and_no_link_changes_nothing, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_picker_callback_resolves_the_clicking_user, sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_principal_link_lifecycle.py#test_telegram_restart_retains_link, sym:packages/ai-parrot-integrations/tests/integrations/test_jira_oauth_integration.py#TestIntegrationManagerJiraWiring.test_slack_bot_no_oauth_manager_without_config, sym:packages/ai-parrot-integrations/tests/integrations/test_jira_oauth_integration.py#TestIntegrationManagerJiraWiring.test_slack_bot_passes_oauth_manager_when_configured, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_bot_error_yields_failed_result, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_correlation_falls_back_to_task_id, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_emits_result_with_correlation, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_handles_aimessage_response, sym:packages/ai-parrot-integrations/tests/test_matrix_handle_task.py#test_schema_in_prompt, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#_wake, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#test_messages_that_are_not_addressed_queries_are_not_served, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_an_unresolvable_bot_gets_neither_toolkit_nor_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_each_swarm_toolkit_receives_its_agents_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_transport_roost.py#test_without_a_factory_the_swarm_toolkit_keeps_the_tunnel_path, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_includes_jira_commands_when_handlers_are_registered, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_omits_jira_commands_when_handlers_are_not_registered, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestGetBotCommands.test_wrapper_discovers_agent_commands_without_manager_input, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_menu_failure_does_not_abort_startup, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_registers_menu_when_enabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestIntegrationBotManagerMenuRegistration.test_integration_path_skips_menu_when_disabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestNavigatorAuthClient.test_login_failure, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestNavigatorAuthClient.test_login_success, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestTelegramBotManagerMenuDelegation.test_start_bot_delegates_menu_when_enabled, sym:packages/ai-parrot-integrations/tests/test_telegram_integration.py#TestTelegramBotManagerMenuDelegation.test_start_bot_skips_menu_when_disabled, sym:packages/ai-parrot-integrations/tests/test_telegram_jira_principal.py#test_build_principal_resolver_registers_authdb, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#_make_wrapper, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_handle_voice_degrades_on_tts_error, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_handle_voice_replies_with_voice, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_audio_to_ogg_decodes_container_by_mime, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_audio_to_ogg_keeps_unknown_mime_as_raw_pcm, sym:packages/ai-parrot-integrations/tests/test_telegram_voice_reply.py#test_tts_disabled_synth_never_invoked, sym:packages/ai-parrot-integrations/tests/voice/tts/test_tts_integration.py#_make_wrapper_for_integration, sym:packages/ai-parrot-integrations/tests/voice/tts/test_tts_integration.py#test_voice_in_voice_out_flow, sym:packages/ai-parrot-server/src/parrot/handlers/a2ui.py#A2UIHandler._authenticate, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_mcp_servers, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_mcp_servers_to_tool_manager, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._check_pbac_agent_access, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._extract_infographic_explanation, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_datasets_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_mcp_servers_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_tools_for_user, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_infographic_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._format_to_output_mode, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_agent_name, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_output_format, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_output_mode, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_user_session, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_attachments, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._hydrate_cold_session, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._maybe_start_avatar_speaker, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._notify_ws_channel, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._push_voice_answer_audio, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._resolve_bot, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._sync_brain_admin_tools, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.get, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.put, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#BotManagement.put, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.get, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler._toolkit, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler.get, sym:packages/ai-parrot-server/src/parrot/handlers/semantic.py#SemanticLayerHandler.post, sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._a2ui_deeplink_invoker, sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._a2ui_deeplink_runtime_factory, sym:packages/ai-parrot-server/tests/handlers/test_prompt_library_handler.py#TestPromptLibraryHandler.test_patch_dict_keeps_author_and_stamps_updated_at, sym:packages/ai-parrot-server/tests/manager/test_load_bots_experts.py#test_expert_reachable_through_get_bot, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_guards.py#test_get_bot_refuses_studio_prefixes, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_guards.py#test_get_bot_still_resolves_legacy_names, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_denied_caller_triggers_no_configure_or_build_on_any_path, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_enforces_pbac_on_the_bare_name, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_needs_the_runtime, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_fallback_refused_build_is_not_served, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_get_bot_global_fallback, sym:packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py#test_warm_cache_unreachable_from_legacy, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#_patch, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#_FakeVault.retrieve, sym:packages/ai-parrot-server/tests/test_teams_connections_wiring.py#test_teams_connect_end_to_end, sym:packages/ai-parrot-server/ui/src/lib/api/passkey.ts#renamePasskey, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#TestObscuraSetupGetDriver.test_builds_correct_playwright_config, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#TestObscuraSetupGetDriver.test_ignores_browser_field_always_chromium, sym:packages/ai-parrot-tools/tests/scraping/test_driver_context.py#test_registry_forwards_recording_only_to_playwright, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_cdp_derives_endpoint_from_obscura_port, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_connects_over_cdp, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraCDPMode.test_playwright_driver_quit_does_not_close_external_browser_unless_owned, sym:packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py#TestObscuraRendererNavigationWorkarounds.test_wait_for_load_state_polls_ready_state, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestLegacyAdvancedActionDelegation.test_exec_conditional_uses_advanced_actions, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestLegacyAdvancedActionDelegation.test_exec_loop_uses_advanced_actions, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_auto_generate, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_cached_plan, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_explicit_plan, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_plan_dict, sym:packages/ai-parrot-tools/tests/scraping/test_toolkit.py#TestScrape.test_scrape_with_raw_steps, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestComparePRVersions.test_compare_pr_versions_added_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestComparePRVersions.test_compare_pr_versions_happy, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_compare_pr_versions_uses_cache, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_404, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_cache_populated_by_first_call, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_full_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_large_file, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestGetFileContentAtRef.test_get_file_content_line_slice, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestRepoDirectoryListing.test_list_repo_directory_offloads_sync_helper, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_default_max_results, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_rate_limited, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_respects_max_results, sym:packages/ai-parrot-tools/tests/test_gittoolkit_pr_context.py#TestSearchRepoCode.test_search_scopes_to_repo, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_delegation.py#toolkit, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestGetProjectsAuthProbe._toolkit, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_atlassian_url_no_longer_implies_basic_auth, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_env_credentials_not_used_without_explicit_auth_type, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_explicit_basic_auth_with_env_creds_still_works, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_explicit_static_mode_missing_creds_defers_to_llm, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_no_auth_type_enters_unauthenticated_state, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestNoSilentDefaultAuth.test_tool_call_raises_authorization_required, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_client_cache_invalidated_when_token_hash_changes, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_client_is_cached_when_token_unchanged, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_different_users_get_separate_clients, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_jiratoolkit_cache_keyed_by_principal, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_legacy_modes_are_noop, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPreExecute.test_pre_execute_sets_jira_client, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPrincipalIsolation.test_interleaved_principals_never_see_each_others_client, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_oauth.py#TestPrincipalIsolation.test_read_interface_is_call_local_in_3lo, sym:packages/ai-parrot-tools/tests/unit/test_jiratoolkit_site_url.py#_make, sym:packages/ai-parrot/tests/auth/test_dataset_guard.py#TestFilterDatasets.test_filter_datasets_fail_open_on_importerror, sym:packages/ai-parrot/tests/auth/test_integrations_service_authorizer.py#test_list_for_principal_uses_authorizer, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_connected_descriptor_contains_channel_neutral_fields, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_disconnected_descriptor_does_not_probe_owner, sym:packages/ai-parrot/tests/auth/test_integrations_status.py#test_needs_reconnect_preserves_account_metadata, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_cache_ttl_applied, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_empty_dir_initializes_zero_policies, sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_with_policies_loads_and_registers, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_bare_devloop_invokes_run, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_revise_flag_passthrough, sym:packages/ai-parrot/tests/cli/devloop/test_click_wiring.py#test_run_brief_yes_invokes_console, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_inline_batch_does_not_import_tui, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_list_unchanged_exit_zero, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_non_tty_without_name_exit_2, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_session_last_resolves_pointer, sym:packages/ai-parrot/tests/cli/test_agent_command.py#test_ui_tui_on_non_tty_exit_2, sym:packages/ai-parrot/tests/cli/test_repl_identity_matrix.py#_invoke, sym:packages/ai-parrot/tests/cli/test_repl_identity_matrix.py#test_standalone_broker_client_closed_on_exit, sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py#test_new_execution_after_expiry, sym:packages/ai-parrot/tests/knowledge/wiki/test_wiki_tools.py#TestWikiNoteTool.test_note_survives_bookkeeper_failure, sym:packages/ai-parrot/tests/knowledge/wiki/test_wiki_tools.py#TestWikiRememberTool.test_remember_survives_bookkeeper_failure, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_deny_raises_agent_access_denied, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_empty_permissions_allows_anyone, sym:packages/ai-parrot/tests/registry/test_get_instance_pbac.py#TestGetInstancePBAC.test_get_instance_propagates_access_denied_not_swallowed, sym:packages/ai-parrot/tests/registry/test_remote_kind.py#test_remote_entry_is_pbac_checked_before_the_remote_refusal, sym:packages/ai-parrot/tests/test_jira_specialist_grounding.py#_make_agent, sym:packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py#_build_tool_output_pipelines, sym:packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py#_make_guardrail, sym:packages/ai-parrot/tests/unit/test_oauth_callback_routes.py#TestJiraOAuthCallback.test_jira_callback_alias_path, sym:packages/ai-parrot/tests/unit/test_oauth_callback_routes.py#TestJiraOAuthCallback.test_provider_denial_consumes_nonce_and_writes_nothing, sym:tests/integration/oauth2/test_e2e_o365_device_and_web_share_record.py#test_e2e_o365_device_and_web_share_record, sym:tests/integration/oauth2/test_e2e_slack_link.py#test_e2e_slack_link_then_connect, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_list_default_and_status_all, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_list_json, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_show_text_and_json, sym:tests/knowledge/wiki/test_cli_ledger.py#test_cli_ledger_show_unknown_exit_1, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_acknowledge_accepts_human, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_acknowledge_restricts_human, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_audit_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_blockers_exit_0_when_none, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_blockers_exit_1_when_blocking, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_claim_busy_exit_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_busy_soft_success, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_force_is_passed_through, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_close_refuses_a_foreign_claim, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_compact_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_compact_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_context_empty, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_context_with_issues, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_export_changed, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_export_unchanged, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ingest_sdd_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ingest_sdd_calls_checkpoint, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_busy_soft_success, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_open_read_only_shared_root_is_reported, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ready_cli_prints_severity_order, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_ready_lists_issues, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_calls_checkpoint, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_checkpoint_busy_nonfatal, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_rebuild_re_ingests_sdd_graph, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_sync_busy_exits_2, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_sync_command, sym:tests/knowledge/wiki/test_cli_ledger.py#test_ledger_unclaim_refuses_a_foreign_claim, sym:tests/knowledge/wiki/test_cli_ledger_shared_log.py#test_cli_export_log_stage_is_rejected_without_writes, sym:tests/knowledge/wiki/test_cli_ledger_shared_log.py#test_cli_import_log_outputs_and_exit_codes, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_close_accepts_resolved_by, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_busy_falls_back_to_snapshot, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_dedupes_slug_against_existing_specs, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_json_matches_fixplan_schema, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_refuses_fast_override_on_vulnerability, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_plan_fix_survives_unreadable_index_dir, sym:tests/knowledge/wiki/test_cli_plan_fix.py#test_cli_unclaim_roundtrip, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_no_key_skipped, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_no_matching_transition_fails, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_sends_basic_auth_and_accepts_any_2xx, sym:tests/sdd_scripts/test_closeout_builtins.py#test_jira_transition_matches_status_and_comments, sym:tests/sdd_scripts/test_closeout_builtins.py#test_non_2xx_is_fail, sym:tests/sdd_scripts/test_closeout_builtins.py#test_push_gotify_request_shape, sym:tests/sdd_scripts/test_closeout_builtins.py#test_push_ntfy_request_shape, sym:tests/sdd_scripts/test_closeout_builtins.py#test_run_builtin_exception_becomes_fail, sym:tests/sdd_scripts/test_closeout_builtins.py#test_telegram_missing_token_skipped, sym:tests/sdd_scripts/test_closeout_builtins.py#test_telegram_payload, sym:tests/sdd_scripts/test_closeout_builtins.py#test_webhook_posts_context, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_invalid_return_origin_renders_error_template, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_web_branch_calls_persist_credential, sym:tests/unit/integrations/oauth2/test_callback_web.py#TestWebCallbackBranch.test_web_branch_renders_postmessage_html, sym:tests/unit/integrations/oauth2/test_service.py#test_descriptor_updated_at_bumps_on_reconnect, sym:tests/unit/integrations/oauth2/test_service.py#test_list_for_principal_fails_closed_without_pdp, sym:tests/unit/integrations/oauth2/test_service.py#test_list_for_user_is_principal_alias, sym:tests/unit/integrations/oauth2/test_service.py#test_reconnect_with_different_account_resets_connected_at, sym:tests/unit/integrations/oauth2/test_service.py#test_service_list_for_principal_cross_channel, sym:tests/unit/integrations/oauth2/test_service.py#test_service_pbac_on_connect_and_disconnect, sym:tests/unit/integrations/oauth2/test_service.py#test_web_connect_requires_allowed_origin_after_pbac, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_active_immediately_skips_polling, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_failed_state_raises_value_error, sym:tests/unit/test_google_document_understanding.py#TestUploadDocument.test_upload_polls_processing_to_active",
      "participants": [
        {
          "decision_id": "adr:spec:voice-speak-transcribe-endpoints#voice-ws-session-from-jwt",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:95ced9c31e832ef17a70d1938ee186fe3c7398a33ee4f056b9084e46675f9e72",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer impacts 19 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#get_shared_synthesizer, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_close_shared_synthesizers_best_effort, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_shared_synthesizer_concurrent_first_call, sym:packages/ai-parrot-integrations/tests/voice/tts/test_shared_synthesizer.py#test_shared_synthesizer_same_config_same_instance, sym:packages/ai-parrot-integrations/tests/voice/tts/test_supertonic_backend.py#test_synthesizer_dispatches_supertonic, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_backend_cached, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_close_no_op_if_no_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_close_releases_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_creates_polly_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_default_config, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_delegates_to_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_lazy_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_no_backend_created_on_error, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_rejects_elevenlabs_backend, sym:packages/ai-parrot-integrations/tests/voice/tts/test_synthesizer.py#test_synthesizer_rejects_openai_backend, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_build_honors_config_backend, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_build_prefers_supertonic, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_falls_back_to_google, sym:packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py#TestBuildAudioSynthesizer.test_returns_none_when_no_backend; inferred: sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py#build_audio_synthesizer, sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py#synthesize_with_fallback",
      "participants": [
        {
          "decision_id": "adr:spec:voice-speak-transcribe-endpoints#narration-per-sentence-segments",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:fec07fc3aac6a746fa2287291ebef508bdd2224299ebcee9ae94fcd9ffcba74c",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment impacts 5 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentTranscribeOnly.post, sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk.handle_upload, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_duplicate_upload_names_are_independent, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_upload_filename_cannot_select_path, sym:packages/ai-parrot-server/tests/handlers/test_agent_uploads.py#test_upload_filter_fields_and_default_extension",
      "participants": [
        {
          "decision_id": "adr:spec:voice-speak-transcribe-endpoints#gemini-stt-default-model",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:3d066b7f680c6052274ddbee75f5d6fa87d2fbc0f8ad4214eccf7108780291b9",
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
    "structural_revision": "sha256:4cfba02c7554cdbc1d8d33d2e705c1edbdc6bec4a3ac2eaca366043073ea021d",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How is PBAC enforced on the WebSocket handshake? — *Resolved by Jesus Lara (2026-12-02)*: load the navigator session from the JWT payload and resolve the agent with `get_bot(request=...)`; no session → close (fail closed).
- [x] Shape of the HTTP narration response? — *Resolved by Jesus Lara (2026-12-02)*: per-sentence segments `{index, text, audio_base64, audio_format, duration_ms}`, same model as the `/ws/speak` frames.
- [x] Default Gemini STT model? — *Resolved by Jesus Lara (2026-12-02)*: `gemini-3.6-flash` (3.8 is ~2.5x slower to first token); model selectable per request.
- [x] HTTP or WebSocket for the consumer? — *Resolved by Jesus Lara (2026-12-02)*: both are offered; the `ProgramAnalyst` consumer chooses per step.
- [x] Should a mid-connection navigator logout close open voice sockets (periodic session re-check)? — *Resolved by Jesus Lara (2026-12-02)*: yes — M3 step 4, `session_recheck_interval` (default 30 s), close 4401 `session_expired`.
- [x] Is `gemini-3.5-flash-lite` worth keeping in `GEMINI_STT_MODELS` after a latency/quality check on Spanish questions? — *Resolved by Jesus Lara (2026-12-02)*: no — the allowlist is `gemini-3.6-flash` (default) and `gemini-3.8-flash`.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document: the spec was written from a code-grounded
> conversation, not a brainstorm/proposal; intake mode not run) · Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/frontend/voice-stt-tts-endpoints.md` — create: consumer guide for STT (HTTP + WS), narration
    (HTTP + WS), auth (subprotocol, session, close codes), host auth exclusions and the end-to-end flow with the
    chat endpoint, A2UI and LiveAvatar FULL mode. Seed: `sdd/state/FEAT-941/consumer-integration-guide.md`.
- **API modules**: `parrot.handlers.agent_voice`, `parrot.handlers.agent_speak`, `parrot.handlers.voice_ws`,
  `parrot.handlers.transcribe_ws`, `parrot.handlers.speak_ws`

---

## Worktree Strategy

- **Isolation**: one feature worktree (`feat-FEAT-941-voice-speak-transcribe-endpoints`); the coder engine gives
  each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (imports `VoiceOptionError`, `VoiceBackendUnavailable`, `_LANGUAGE_TAG_RE`)
  - M4 → M1 (`resolve_stt_options`, `build_transcriber_config`), M4 → M3 (`AuthenticatedVoiceWS`)
  - M5 → M2 (`SpeakRequest`, `split_speech_segments`, `resolve_tts_config`, `synthesize_segments`), M5 → M3
  - M6 → M2 (`AgentSpeak`), M6 → M4, M6 → M5
  - M7 → M1–M6
  - M1 and M3 have no edge between them and run concurrently; so do M4 and M5 once their parents land.
- **Shared files**: `agent_voice.py` only M1; `manager.py` only M6; no shared test file.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none. Builds on PR #2206 (Gemini backend for `AgentTranscribeOnly`, merged) and
  PR #2204 (`/ws/voice` require_auth, merged).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (with Claude) | Initial draft |
| 0.2 | 2026-12-02 | Jesus Lara (with Claude) | Fold the resolved open questions: mid-connection session re-check (M3 step 4, AC7) and `gemini-3.5-flash-lite` dropped from the allowlist; AC3 corrected — the AC1 default model changes two Gemini config assertions in `test_transcribe_stt.py` |
