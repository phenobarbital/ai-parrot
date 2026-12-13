# TASK-5917: Narration WebSocket (`/ws/speak/{agent_id}`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5914, TASK-5915
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 5** (goal G4, AC9). Same narration as `POST /api/v1/agents/speak/{agent_id}`
(TASK-5915) but streamed: one `speech_segment` frame per sentence as soon as it is synthesized, so a tour step
starts playing after the first sentence instead of after the whole step. One narration in flight per socket: a new
`speak` supersedes the running one (the tour moved on), `cancel` stops it.

Auth, session, PBAC and the session watcher come from `AuthenticatedVoiceWS` (TASK-5914); the narration pieces
from `agent_speak.py` (TASK-5915).

---

## Scope

**Ladder**: R7 · reuses M2 `split_speech_segments`/`resolve_tts_config`/`synthesize_segments`/`SpeakRequest`; M3 `AuthenticatedVoiceWS` · est. 110 LOC

- Create `speak_ws.py` with `SpeakWSHandler(AuthenticatedVoiceWS)`: `serve` plus a private `_narrate` task.
- Implement the §2 wire protocol for `/ws/speak` exactly.
- Create `test_speak_ws.py`.

**NOT in scope**: route registration (TASK-5918); parallel synthesis; queueing several narrations (a new `speak`
supersedes, it never queues); calling the agent.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | CREATE | `/ws/speak` protocol over the narration core |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | CREATE | Streaming order, supersede and cancel tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio, contextlib, json, uuid                      # stdlib (contextlib.aclosing: Python >= 3.10)
from aiohttp import WSMsgType
from pydantic import ValidationError
from .agent_speak import (                                   # created by TASK-5915
    SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments,
)
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError   # created by TASK-5913
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext           # created by TASK-5914
```

### Existing Signatures to Use
```python
# From TASK-5915 (agent_speak.py) — fixed names:
class SpeakRequest(BaseModel): text, tts_backend?, voice?, language?, audio_format?   # extra="forbid"
class SpeechSegment(BaseModel): index, text, audio_base64, audio_format, duration_ms?
def split_speech_segments(text: str) -> List[str]
def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple[TTSConfig, bool]    # VoiceOptionError
async def synthesize_segments(texts, config, *, shared: bool, language=None) -> AsyncIterator[SpeechSegment]
#   async generator; closes an ephemeral synthesizer in its finally → callers must aclose() it when stopping early
# From TASK-5914 (voice_ws.py):
class AuthenticatedVoiceWS: serve(ctx) (override), send_error(ws, code, message, **extra), _send_frame(ws, payload) -> bool
class VoiceWSContext: ws, user, agent, agent_id, session_id
```

### Does NOT Exist
- ~~A narration WebSocket~~ (`grep -rn "ws/speak" packages/*/src` → empty) — this task adds it.
- ~~`synthesize_segments(..., cancel_event=...)`~~ — cancellation is task cancellation; do not add parameters.
- ~~`SpeakRequest.request_id`~~ — `request_id` is a wire field of the frame, stripped before validation (extra="forbid").

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/speak_ws.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_speak_ws.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Protocol decisions (binding; spec §2 "Wire protocols")
- `speak {request_id?, text, tts_backend?, voice?, language?, audio_format?}`: `request_id` = the client's value
  (`str(...)[:64]`) or `uuid.uuid4().hex`; the rest validates as `SpeakRequest` (`ValidationError` → `error
  BAD_REQUEST` with `request_id` and `field`). A valid `speak` first cancels the running narration (which emits
  `speech_cancelled` for ITS request id), then starts a new task.
- Each segment → `speech_segment {request_id, index, text, audio_base64, audio_format, duration_ms}`; at the end
  `speech_complete {request_id, segments: <count>}`.
- `cancel {request_id?}` cancels the running narration (whatever its id) → `speech_cancelled {request_id}`; with
  nothing running it is a no-op.
- Errors are per request and never close the socket: `VoiceOptionError` → `BAD_REQUEST` (+ `field`, `valid`);
  `ImportError`/`VoiceBackendUnavailable` → `TTS_UNAVAILABLE`; `RuntimeError`/`ValueError` → `TTS_FAILED`; nothing to
  speak (no segments) → `BAD_REQUEST`.
- `ping` → `pong`; unknown `type` / non-JSON → `BAD_REQUEST`. On exit cancel the running narration.
- Wrap the generator in `contextlib.aclosing(...)` so a cancelled narration closes its ephemeral synthesizer.
- Never log the narrated text.

---

## Implementation Blueprint

### Steps (in order)
1. Write the skeleton below — *why*: TASK-5918 mounts `SpeakWSHandler().handle`.
2. Implement the `serve` dispatch and the supersede/cancel rule — *why*: AC9.
3. Implement `_narrate` streaming + error mapping — *why*: AC9 order and per-request errors.
4. Write `test_speak_ws.py`; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` (CREATE)
```python
"""``/ws/speak/{agent_id}`` — streamed narration over a WebSocket (FEAT-941).

Streams one ``speech_segment`` frame (subtitle text + audio) per sentence as soon as it is synthesized. One
narration in flight per connection: a new ``speak`` supersedes the running one; ``cancel`` stops it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Optional, Tuple

from aiohttp import WSMsgType
from pydantic import ValidationError

from .agent_speak import SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext


class SpeakWSHandler(AuthenticatedVoiceWS):
    """GET /ws/speak/{agent_id} — streams ``speech_segment`` frames as ``synthesize_segments`` yields them."""

    _logger_name: str = "Parrot.SpeakWSHandler"

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Message loop for the frames in spec §2."""
        running: Optional[Tuple[str, asyncio.Task]] = None
        try:
            async for msg in ctx.ws:
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
                if msg.type != WSMsgType.TEXT:
                    continue
                # FILL IN: json.loads (error → BAD_REQUEST); "ping" → pong; "cancel" → await self._stop(running),
                #   running = None; "speak" → request_id, SpeakRequest.model_validate({k: v for k, v in data.items()
                #   if k not in ("type", "request_id")}) (ValidationError → BAD_REQUEST with request_id + field);
                #   await self._stop(running); running = (request_id, asyncio.create_task(self._narrate(ctx,
                #   request_id, speak))); unknown type → BAD_REQUEST — see Protocol decisions.
                pass
        finally:
            await self._stop(running)

    async def _stop(self, running: Optional[Tuple[str, asyncio.Task]]) -> None:
        """Cancel the running narration (if any) and wait for it to emit ``speech_cancelled``."""
        if running is None or running[1].done():
            return
        running[1].cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running[1]

    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:
        """Synthesize ``speak`` sentence by sentence, streaming each segment; errors stay per request."""
        try:
            config, shared = resolve_tts_config(speak, ctx.agent)
            texts = split_speech_segments(speak.text)
            # FILL IN: no texts → BAD_REQUEST; count = 0; async with contextlib.aclosing(synthesize_segments(texts,
            #   config, shared=shared)) as segments: async for segment in segments: send {"type": "speech_segment",
            #   "request_id": request_id, **segment.model_dump()}; count += 1; then speech_complete {request_id,
            #   segments: count} — bounded by AC9.
        except asyncio.CancelledError:
            await self._send_frame(ctx.ws, {"type": "speech_cancelled", "request_id": request_id})
            raise
        except VoiceOptionError as exc:
            await self.send_error(ctx.ws, "BAD_REQUEST", str(exc), request_id=request_id, field=exc.field,
                                  valid=list(exc.valid))
        # FILL IN: (ImportError, VoiceBackendUnavailable) → TTS_UNAVAILABLE; (RuntimeError, ValueError) → TTS_FAILED;
        #   both with request_id; log the exception class and request_id only.
```
**Why this shape**: cancellation is plain task cancellation, so `speech_cancelled` is sent from the cancelled task
itself (after catching `CancelledError`, one more `await` is allowed) and then re-raised; `_stop` awaits it, so the
frame always precedes the next narration's first `speech_segment`. `json` and `uuid` are used by the `serve`
FILL IN. Replace the `pass` stub when you complete it.

### `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` (CREATE)
```python
"""/ws/speak protocol (FEAT-941, AC9)."""
from __future__ import annotations

import asyncio

import pytest

from parrot.core.ws_auth import TokenValidator
from parrot.handlers import voice_ws
from parrot.handlers.speak_ws import SpeakWSHandler


# FILL IN: fake TTS stack in sys.modules for "parrot.voice.tts.synthesizer" / "parrot.voice.tts.models" (same pattern
#   as test_agent_speak.py; a synthesize() that can be slowed with an asyncio.Event to make supersede deterministic);
#   fake bot_manager whose bot has speech_backend "google_tts"; monkeypatch voice_ws.get_session; mount
#   SpeakWSHandler(token_validator=TokenValidator(validator_func=...), session_recheck_interval=0).handle at
#   "/ws/speak/{agent_id}"; connect with protocols=("jwt", "good").
# FILL IN tests:
#   test_speak_ws_streams_in_order — "Uno. Dos. Tres." → three speech_segment frames (index 0,1,2, texts in order)
#     then speech_complete {segments: 3}, all with the same request_id.
#   test_speak_ws_supersede_and_cancel — a second speak while the first is blocked → speech_cancelled for the first
#     request_id BEFORE any segment of the second; cancel → speech_cancelled; cancel with nothing running → no frame.
#   test_ws_end_to_end — bad voice → error BAD_REQUEST with request_id and field; the socket stays usable (ping/pong).
```

### FILL IN checklist
- [ ] `serve` dispatch, request_id, validation; AC9
- [ ] `_narrate` streaming, empty text, error mapping; AC9
- [ ] Fixtures and the three tests; AC9

---

## Acceptance Criteria

- [ ] AC9: `speech_segment` frames in order, then `speech_complete`; a new `speak` or a `cancel` ends the running narration with `speech_cancelled`.
- [ ] Errors are per request (`error` with `request_id`); the socket stays open.
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/speak_ws.py packages/ai-parrot-server/tests/handlers/test_speak_ws.py` clean.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_speak_ws.py -q`

---

## Test Specification

`test_speak_ws_streams_in_order`, `test_speak_ws_supersede_and_cancel`, `test_ws_end_to_end` — aiohttp test client;
TTS stack, token validator, `get_session` and the bot manager faked; session re-check disabled
(`session_recheck_interval=0`, covered by TASK-5914).

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§2 Wire protocols, §3 Module 5)
3. **Check dependencies** — TASK-5914 and TASK-5915 must be `done`
4. **Verify the Codebase Contract**; fix a stale entry here first
5. **Update status** → `"in-progress"`; commit only the index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — the two files above only
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5917 voice-speak-transcribe-endpoints verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5917
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: 4bbb0afa8081c18776eeb5a9eb835ae204d1d004
- Closed at (UTC): 2026-12-02T23:37:43+00:00
- Fix commits: 4bbb0afa8081c18776eeb5a9eb835ae204d1d004

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| notes | All three coder attempts failed (task-tier red twice, one APITimeoutError). Classification standard, so the worker implemented it in 4bbb0afa80. Beyond the blueprint: asyncio.sleep(0) after starting a narration so a back-to-back supersede still emits speech_cancelled; catch-all TTS_FAILED for provider errors; language passed to synthesize_segments. Feedback recorded: unverified-attribute and vacuous-test-assertions (glm), ignored-binding-protocol-detail (mistral). Feedback ids: coder-feedback:269345acf162a228dae08c12, coder-feedback:3f0b3bde4ddce115c52fd816, coder-feedback:9775ec9da8d2e012dba72d4d. Merge-tier: 3 passed. |
| seat_summary | Seat: mistral then glm (rejected), implemented by sdd-worker · Backend: nova · Model: mistral.devstral-2-123b, zai.glm-4.7-flash · Attempts: 3 · Duration: 1716.7s · Tokens: 8.5M in / 51k out |
