# TASK-5916: Transcription WebSocket (`/ws/transcribe/{agent_id}`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5913, TASK-5914
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 4** (goal G2, AC8). The consumer's browser records the question, its VAD closes the
utterance after ~1.4 s of silence, and today it POSTs a WAV. This socket gives the same transcription over a
WebSocket on top of `VoiceTranscriber`: PCM16LE mono 16 kHz binary frames, client-side endpointing
(`stop_recording`), one `transcription` frame per utterance. It transcribes only — it never calls the agent
(the consumer sends the text to `POST /api/v1/agents/chat/{agent_id}`).

Auth, session, PBAC and the session watcher come from `AuthenticatedVoiceWS` (TASK-5914); option validation from
`resolve_stt_options` / `build_transcriber_config` (TASK-5913).

---

## Scope

**Ladder**: R7 · reuses M1 `resolve_stt_options`/`build_transcriber_config`; M3 `AuthenticatedVoiceWS`; `VoiceTranscriber.transcribe_file` (transcriber/transcriber.py:122); precedent `AudioFormWSHandler._do_transcribe` (audio_ws.py:1048); stdlib `wave`, `tempfile` · est. 170 LOC

- Create `transcribe_ws.py` with `INPUT_SAMPLE_RATE`, `MIN_UTTERANCE_MS`, `TranscribeWSHandler`
  (`serve`, `pcm_to_wav`) and private per-connection state/helpers.
- Implement the §2 wire protocol for `/ws/transcribe` exactly (frames, error codes, guards).
- Create `test_transcribe_ws.py`.

**NOT in scope**: route registration (TASK-5918); server-side VAD; partial transcripts; base64 `audio_data`
JSON frames (binary only); calling the agent; per-user bots.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py` | CREATE | `/ws/transcribe` protocol over `VoiceTranscriber` |
| `packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py` | CREATE | Protocol, guards, ordering, no-transcript-logs tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio, json, tempfile, time, wave, io                # stdlib
from dataclasses import dataclass, field                      # stdlib (private per-connection state)
from pathlib import Path
from aiohttp import WSMsgType
from .agent_voice import (                                    # created by TASK-5913 (agent_voice.py, below line 82)
    STTOptions, VoiceBackendUnavailable, VoiceOptionError, build_transcriber_config, resolve_stt_options,
)
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext    # created by TASK-5914
# lazy — inside the start_session handler only:
from parrot.voice.transcriber.transcriber import VoiceTranscriber   # transcriber/transcriber.py:30
```

### Existing Signatures to Use
```python
# packages/ai-parrot-integrations/src/parrot/voice/transcriber/transcriber.py
class VoiceTranscriber:                                                   # line 30
    def __init__(self, config: VoiceTranscriberConfig)                    # line 64
    async def transcribe_file(self, file_path: Path, language: Optional[str] = None) -> TranscriptionResult   # line 122
    #   result.text: str; raises ValueError when the audio is longer than max_audio_duration_seconds
    async def close(self) -> None                                         # line 305
# packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py
class VoiceTranscriberConfig(BaseModel):                                  # line 34
    backend: TranscriberBackend                                           # enum; `.value` is the wire name
    model: Optional[str]                                                  # line 53
    max_audio_duration_seconds: int = 60   # ge=1, le=300                 # line 68

# From TASK-5913 (agent_voice.py) — fixed names, see that task's blueprint:
def resolve_stt_options(stt_backend, stt_model, language) -> STTOptions  # VoiceOptionError(field, message, valid)
def build_transcriber_config(options: STTOptions) -> VoiceTranscriberConfig   # VoiceBackendUnavailable / ImportError
# From TASK-5914 (voice_ws.py) — fixed names:
class AuthenticatedVoiceWS:
    async def serve(self, ctx: VoiceWSContext) -> None                    # override
    async def send_error(self, ws, code: str, message: str, **extra) -> None
    async def _send_frame(self, ws, payload: dict) -> bool                # never raises on a closed socket
class VoiceWSContext: ws, user, agent, agent_id: str, session_id: str
```

### Does NOT Exist
- ~~A WebSocket over `VoiceTranscriber`~~ (`grep -rn "ws/transcribe" packages/*/src` → empty) — this task adds it.
- ~~Server-side VAD in `VoiceTranscriber`~~ — the client closes each utterance with `stop_recording`.
- ~~`VoiceTranscriber.transcribe_bytes` / `transcribe_pcm`~~ — only `transcribe_file`; write a temp WAV.
- ~~`TranscriptionResult.is_final`~~ — `is_final: true` is a wire field this handler adds.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/transcriber.py#VoiceTranscriber",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/transcriber.py#VoiceTranscriber.transcribe_file",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/transcriber.py#VoiceTranscriber.close",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py#VoiceTranscriberConfig"
  ]
}
```

---

## Implementation Notes

### Protocol decisions (binding; spec §2 "Wire protocols")
- `start_session {stt_backend?, stt_model?, language?}` → validate with `resolve_stt_options` +
  `build_transcriber_config`, create ONE `VoiceTranscriber` for the connection, reply `session_started
  {session_id, input_format: "audio/pcm;rate=16000", stt_backend, stt_model, language}` — `stt_backend` is the
  effective backend (`config.backend.value`, e.g. `faster_whisper` when none was sent), because the client must see
  what will run. A second `start_session` → `BAD_REQUEST`.
- Errors: `VoiceOptionError` → `BAD_REQUEST` with `field` and `valid`; `VoiceBackendUnavailable`/`ImportError` →
  `STT_UNAVAILABLE`; `RuntimeError`/`ValueError` from the backend → `STT_FAILED`; binary before `start_session` →
  `SESSION_NOT_STARTED`; unknown `type` or non-JSON text → `BAD_REQUEST`. Errors never close the socket.
- Utterances: the first binary frame after a closed utterance opens a new one (`utterance_id` = 1, 2, 3…);
  `start_recording` opens one explicitly and is a no-op while one is open; `cancel_recording` discards the open one.
- `stop_recording`: duration = bytes / 2 / 16000; under `MIN_UTTERANCE_MS` → `recording_ignored {utterance_id,
  reason: "too_short"}` right away (nothing to queue); else enqueue `(utterance_id, pcm)`.
- Over `max_audio_duration_seconds × 16000 × 2` bytes → `AUDIO_TOO_LONG` once with `utterance_id`, drop the buffer and
  ignore the rest of that utterance's frames until `stop_recording` (which then emits nothing).
- One worker task drains the queue in arrival order → `transcription {utterance_id, text, is_final: true,
  duration_ms, processing_ms}`; recording continues meanwhile.
- `end_session` → wait for the queue to drain, send `session_ended`, return (the base closes the socket) — because the
  client ends after its last utterance and expects that transcript.
- `ping` → `pong`. On exit: cancel the worker, `await transcriber.close()`.
- Temp WAV: write with `await asyncio.to_thread(...)` (no blocking disk I/O on the loop), always unlink in `finally`.
- Never log transcript text (ids, byte counts and timings only).

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton below — *why*: fixes the names TASK-5918 mounts and the state the helpers share.
2. Implement `serve` dispatch, `_start_session`, `_on_audio`, `_stop_utterance` — *why*: AC8 frames and guards.
3. Implement `_worker` / `_transcribe_one` with the temp-WAV lifecycle — *why*: AC8 ordering, unlinking, no logs.
4. Write `test_transcribe_ws.py`; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py` (CREATE)
```python
"""``/ws/transcribe/{agent_id}`` — speech-to-text over a WebSocket (FEAT-941).

PCM16LE mono 16 kHz binary frames; the client's VAD closes each utterance with ``stop_recording``; one
``transcription`` frame per utterance, in arrival order. Transcription only — the agent is never called.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Tuple

from aiohttp import WSMsgType

from .agent_voice import (
    STTOptions, VoiceBackendUnavailable, VoiceOptionError, build_transcriber_config, resolve_stt_options,
)
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext

INPUT_SAMPLE_RATE: int = 16000
MIN_UTTERANCE_MS: int = 500


@dataclass
class _TranscribeState:
    """Per-connection state (private)."""

    transcriber: Any = None
    options: Optional[STTOptions] = None
    max_bytes: int = 0
    buffer: bytearray = field(default_factory=bytearray)
    utterance_id: int = 0
    recording: bool = False
    overflowed: bool = False
    queue: "asyncio.Queue[Tuple[int, bytes]]" = field(default_factory=asyncio.Queue)
    worker: Optional[asyncio.Task] = None


class TranscribeWSHandler(AuthenticatedVoiceWS):
    """GET /ws/transcribe/{agent_id} — transcription only; never calls the agent (protocol: spec §2)."""

    _logger_name: str = "Parrot.TranscribeWSHandler"

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Message loop for the frames in spec §2."""
        state = _TranscribeState()
        try:
            async for msg in ctx.ws:
                if msg.type == WSMsgType.BINARY:
                    await self._on_audio(ctx, state, msg.data)
                elif msg.type == WSMsgType.TEXT:
                    # FILL IN: json.loads (error → BAD_REQUEST); dispatch ping/start_session/start_recording/
                    #   stop_recording/cancel_recording/end_session (end_session: await state.queue.join(), send
                    #   session_ended, return); unknown type → BAD_REQUEST — see Protocol decisions.
                    pass
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
        finally:
            if state.worker is not None:
                state.worker.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await state.worker
            if state.transcriber is not None:
                with contextlib.suppress(Exception):
                    await state.transcriber.close()

    @staticmethod
    def pcm_to_wav(pcm: bytes, sample_rate: int = INPUT_SAMPLE_RATE) -> bytes:
        """Wrap PCM16LE mono in a WAV container (stdlib ``wave``)."""
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm)
        return buffer.getvalue()
```

### `transcribe_ws.py` (CREATE, continued — append inside `class TranscribeWSHandler`)
```python
    async def _start_session(self, ctx: VoiceWSContext, state: _TranscribeState, data: dict) -> None:
        """Validate options, build the connection's VoiceTranscriber, start the worker, reply session_started."""
        # FILL IN: already started → BAD_REQUEST; resolve_stt_options(data.get("stt_backend"), data.get("stt_model"),
        #   data.get("language")) + build_transcriber_config; lazy `from parrot.voice.transcriber.transcriber import
        #   VoiceTranscriber`; state.max_bytes = config.max_audio_duration_seconds * INPUT_SAMPLE_RATE * 2;
        #   state.worker = asyncio.create_task(self._worker(ctx, state)); errors per Protocol decisions.

    async def _on_audio(self, ctx: VoiceWSContext, state: _TranscribeState, chunk: bytes) -> None:
        """Buffer one binary frame (opens an utterance when none is open)."""
        # FILL IN: no transcriber → SESSION_NOT_STARTED; open a new utterance when not recording; skip while
        #   overflowed; append; over state.max_bytes → AUDIO_TOO_LONG once, clear buffer, overflowed = True.

    async def _stop_utterance(self, ctx: VoiceWSContext, state: _TranscribeState) -> None:
        """Close the open utterance: ignore it when short, else queue it for the worker."""
        # FILL IN: nothing open or overflowed → reset only; duration_ms < MIN_UTTERANCE_MS → recording_ignored
        #   (reason "too_short"); else state.queue.put_nowait((utterance_id, bytes(buffer))); reset buffer/flags.

    async def _worker(self, ctx: VoiceWSContext, state: _TranscribeState) -> None:
        """Transcribe queued utterances one at a time, in arrival order."""
        while True:
            utterance_id, pcm = await state.queue.get()
            try:
                await self._transcribe_one(ctx, state, utterance_id, pcm)
            finally:
                state.queue.task_done()

    async def _transcribe_one(self, ctx: VoiceWSContext, state: _TranscribeState, utterance_id: int, pcm: bytes) -> None:
        """Temp WAV → transcribe_file → ``transcription`` frame; the WAV is always unlinked."""
        handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        handle.close()
        path = Path(handle.name)
        try:
            await asyncio.to_thread(path.write_bytes, self.pcm_to_wav(pcm))
            started = time.monotonic()
            # FILL IN: kwargs = {"language": state.options.language} if set; result = await
            #   state.transcriber.transcribe_file(path, **kwargs); send transcription {utterance_id, text: result.text,
            #   is_final: True, duration_ms, processing_ms}; ImportError → STT_UNAVAILABLE; RuntimeError/ValueError →
            #   STT_FAILED (with utterance_id); log ids/timings only — bounded by AC8.
            _ = started
        finally:
            path.unlink(missing_ok=True)
```
**Why this shape**: one transcriber per connection (created at `start_session`, closed on exit) and one worker give
arrival order without blocking the receive loop. `json` is used by the `serve` FILL IN. Replace each `pass`/`_ =`
stub when you complete its FILL IN. The per-connection dataclass is private (underscore) — the spec declares no
public state class.

### `packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py` (CREATE)
```python
"""/ws/transcribe protocol (FEAT-941, AC8)."""
from __future__ import annotations

import pytest
from aiohttp import web

from parrot.core.ws_auth import TokenValidator
from parrot.handlers import voice_ws
from parrot.handlers.transcribe_ws import MIN_UTTERANCE_MS, TranscribeWSHandler


@pytest.fixture
def pcm_one_second() -> bytes:
    return b"\x00\x00" * 16000  # 1 s of PCM16 silence at 16 kHz


# FILL IN: fake voice stack in sys.modules for "parrot.voice.transcriber.transcriber" / ".models" (copy the
#   _inject_fake_voice_stack pattern of test_transcribe_stt.py; the fake transcribe_file records the temp path and
#   returns an object with .text); fake bot_manager on app["bot_manager"]; monkeypatch voice_ws.get_session to return
#   an object; mount TranscribeWSHandler(token_validator=TokenValidator(validator_func=...),
#   session_recheck_interval=0).handle at "/ws/transcribe/{agent_id}"; connect with protocols=("jwt", "good").
# FILL IN tests:
#   test_transcribe_ws_roundtrip — start_session{stt_backend:"gemini"} → session_started (stt_model gemini-3.6-flash)
#     → binary PCM → stop_recording → one transcription with utterance_id 1, is_final true.
#   test_transcribe_ws_guards — < MIN_UTTERANCE_MS → recording_ignored; over max → AUDIO_TOO_LONG; audio before
#     start_session → SESSION_NOT_STARTED; stt_model "x" → BAD_REQUEST with field "stt_model" and valid.
#   test_transcribe_ws_order_and_no_transcript_logs — two utterances answered in order (ids 1, 2); caplog holds no
#     transcript text; every recorded temp WAV path no longer exists.
#   test_ws_end_to_end — full session incl. end_session → session_ended.
```

### FILL IN checklist
- [ ] `serve` text dispatch; AC8
- [ ] `_start_session`; AC8 (BAD_REQUEST / STT_UNAVAILABLE, session_started fields)
- [ ] `_on_audio`, `_stop_utterance` guards; AC8
- [ ] `_transcribe_one` send + error mapping, no transcript logs; AC8
- [ ] Fixtures and the four tests; AC8

---

## Acceptance Criteria

- [ ] AC8: one `transcription` per `stop_recording`, in order; < 500 ms → `recording_ignored`; over the max duration → `AUDIO_TOO_LONG`; invalid options → `BAD_REQUEST` with `field`/`valid`; transcripts never logged; temp WAVs always unlinked.
- [ ] Errors never close the socket; only `end_session`, the client or the base class (auth/session) do.
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/transcribe_ws.py packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py` clean.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_transcribe_ws.py -q`

---

## Test Specification

`test_transcribe_ws_roundtrip`, `test_transcribe_ws_guards`, `test_transcribe_ws_order_and_no_transcript_logs`,
`test_ws_end_to_end` — aiohttp test client; the transcriber, the token validator, `get_session` and the bot manager
are faked. Session re-check is disabled (`session_recheck_interval=0`) — it is covered by TASK-5914's tests.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§2 Wire protocols, §3 Module 4)
3. **Check dependencies** — TASK-5913 and TASK-5914 must be `done`
4. **Verify the Codebase Contract**; fix a stale entry here first
5. **Update status** → `"in-progress"`; commit only the index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — the two files above only
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5916 voice-speak-transcribe-endpoints verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5916
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: c89cc7686b3195f9f4e5a5471a4e1c9913530bee
- Closed at (UTC): 2026-12-02T23:35:31+00:00
- Fix commits: c89cc7686b3195f9f4e5a5471a4e1c9913530bee

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| notes | Delivered per blueprint. Review fix c89cc7686b: backend errors outside RuntimeError/ValueError no longer kill the worker or hang end_session (blueprint gap, not a model lesson; no feedback recorded). Residual ASYNC240 left for sdd-done. Merge-tier: 5 passed. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 509.5s · Tokens: n/a |
