# TASK-5915: Narration core + HTTP `AgentSpeak` (`POST /api/v1/agents/speak/{agent_id}`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5913
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 2** (goals G3, G6; AC4–AC6). ai-parrot has a server-side TTS engine
(`VoiceSynthesizer`) but no endpoint that turns arbitrary text into audio: narration UIs (the `ProgramAnalyst`
report tour) fall back to the browser's `speechSynthesis`. Narration UIs also draw the sentence being read as a
subtitle, so the response carries the text **and** its audio as ordered per-sentence segments (spec decision
`narration-per-sentence-segments`, owner-approved 2026-12-02).

The pure pieces here (`SpeakRequest`, `SpeechSegment`, `split_speech_segments`, `resolve_tts_config`,
`synthesize_segments`) are reused unchanged by `/ws/speak` (TASK-5917).

---

## Scope

**Ladder**: R7 · reuses `get_shared_synthesizer` (tts/synthesizer.py:186), `VoiceSynthesizer.synthesize` (tts/synthesizer.py:124), `TTSConfig` (tts/models.py:17), `markdown_to_plain` (outputs/formats/text.py:115), `BasicAgent.speech_*` (bots/agent.py:73-78), `_SPEECH_TO_TTS_BACKEND` (bots/agent.py:36), `BaseView` + auth decorators (avatar_fullmode.py:409-411), stdlib `wave` · est. 180 LOC

- Create `agent_speak.py` with `MAX_SPEAK_CHARS`, `MAX_SEGMENT_CHARS`, `TTS_BACKENDS`, `SpeakRequest`,
  `SpeechSegment`, `SpeakResponse`, `split_speech_segments`, `resolve_tts_config`, `synthesize_segments`,
  the `AgentSpeak` view and the private `_speak(request)` it delegates to.
- Create `test_agent_speak.py`.

**NOT in scope**: route registration (TASK-5918); the WebSocket (TASK-5917); concurrent per-segment synthesis
(spec §7 Known Shortcut); per-user bots; importing `SpeakableFlattener` (needs the `[liveavatar]` extra);
changing `AgentVoiceTalk._synthesize`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` | CREATE | Narration models, segmentation, voice resolution, synthesis, HTTP view |
| `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` | CREATE | Unit + end-to-end tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from aiohttp import web
from navconfig.logging import logging                                   # agent_voice.py:42
from navigator.views import BaseView                                    # handlers/avatar_fullmode.py:44
from navigator_auth.decorators import is_authenticated, user_session    # handlers/agent_voice.py:43
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from parrot.auth.agent_guard import AgentAccessDenied                   # auth/agent_guard.py:27
from parrot.bots.agent import _SPEECH_TO_TTS_BACKEND                    # bots/agent.py:36 (private constant: import, do not copy)
from parrot.outputs.formats.text import markdown_to_plain               # outputs/formats/text.py:115
from .agent_voice import _LANGUAGE_TAG_RE, _json_error                  # agent_voice.py:82, :85
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError      # created by TASK-5913 (agent_voice.py, below line 82)
# lazy — ONLY inside functions:
from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer   # tts/synthesizer.py:23,186
from parrot.voice.tts.models import TTSConfig                                       # tts/models.py:17
```

### Existing Signatures to Use
```python
# packages/ai-parrot-integrations/src/parrot/voice/tts/models.py
class TTSConfig(BaseModel):                                   # line 17
    backend: Literal["google", "elevenlabs", "openai", "supertonic", "polly"] = "google"   # line 47
    voice: Optional[str]                                      # line 54
    language: Optional[str]                                   # line 58
    mime_format: str = "audio/ogg"                            # line 62
class SynthesisResult(BaseModel):                             # line 115
    audio: bytes                                              # line 136
    mime_format: str                                          # line 144 — the TRUTHFUL format (Google TTS is always WAV)
    duration_s: Optional[float]                               # line 148
# packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py
class VoiceSynthesizer:                                       # line 23
    def __init__(self, config: TTSConfig)
    async def synthesize(self, text: str, *, language: Optional[str] = None) -> SynthesisResult   # line 124
    async def close(self) -> None
async def get_shared_synthesizer(config: TTSConfig) -> VoiceSynthesizer   # line 186 — cached by config JSON, unbounded; NEVER close it

# packages/ai-parrot/src/parrot/bots/agent.py
_SPEECH_TO_TTS_BACKEND = {"google_tts": "google", "supertonic": "supertonic", "aws_polly": "polly"}   # line 36
class BasicAgent:
    speech_backend: SpeechBackend = "gemini"   # line 73 — "gemini" | "google_tts" | "supertonic" | "aws_polly"
    speech_voice: Optional[str] = None         # line 75
    speech_language: Optional[str] = None      # line 76
    speech_format: Optional[str] = None        # line 77

# packages/ai-parrot/src/parrot/outputs/formats/text.py
def markdown_to_plain(text: str) -> str        # line 115 — never raises; returns the input on error

# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
def _json_error(exc_class: type, message: str, **extra: Any) -> web.HTTPException   # line 85 → {"error": message, **extra}

# packages/ai-parrot-server/src/parrot/manager/manager.py
async def get_bot(self, name, new=False, session_id="", request=None, **kwargs) -> AbstractBot   # line 857
#   AgentAccessDenied on PBAC denial; None for an unknown name; manager at request.app.get("bot_manager")

# View pattern — handlers/avatar_fullmode.py:409-411
@is_authenticated()
@user_session()
class FullmodeStartView(BaseView):
    async def post(self) -> web.Response:
        return await _start_fullmode_session(self.request)
```

### Does NOT Exist
- ~~A text→speech route~~ (`grep -rn "agents/speak" packages/*/src` → empty) — this task adds the view; TASK-5918 mounts it.
- ~~`SpeakableFlattener` without `[liveavatar]`~~ — `parrot.integrations.liveavatar.__init__` imports LiveKit eagerly; use `markdown_to_plain`.
- ~~`TTSConfig.format` / `TTSConfig.audio_format`~~ — the field is `mime_format`.
- ~~`SynthesisResult.duration_ms`~~ — the field is `duration_s` (seconds, optional).
- ~~`"gemini"` as a `TTSConfig.backend`~~ — not a TTS backend; an agent's `speech_backend="gemini"` maps to `google`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent_speak.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agent_speak.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#VoiceSynthesizer.synthesize",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#get_shared_synthesizer",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/models.py#TTSConfig",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/models.py#SynthesisResult",
    "sym:packages/ai-parrot/src/parrot/outputs/formats/text.py#markdown_to_plain",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#_json_error",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot",
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#AgentAccessDenied"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Shared vs ephemeral (AC6):** use `get_shared_synthesizer` only when the request overrode nothing
  (`is_agent_default`); otherwise build a `VoiceSynthesizer` and close it in `finally`. Arbitrary `voice` strings
  would otherwise grow the unbounded shared cache.
- **Status map (AC4):** 400 invalid JSON / `ValidationError` / `VoiceOptionError` / backend `ValueError`
  (`{"error", "field"?, "valid"?}`); 403 `AgentAccessDenied`; 404 agent not found; 502 `RuntimeError` from the
  backend; 503 `ImportError` / `VoiceBackendUnavailable` / no `bot_manager`. All segments or nothing.
- **Agent voice inheritance (AC5 refinement):** inherit the agent's `speech_voice` only when the effective backend
  equals the agent's native mapped backend (`speech_backend` is a key of `_SPEECH_TO_TTS_BACKEND` and the request did
  not pick another backend) — because a `gemini` agent's voice names (`Kore`, `Puck`…) are not Google Cloud TTS
  voices and would make the narration fail. `speech_language` and `speech_format` are inherited always.
- `SpeakResponse.text` is `" ".join(segment texts)` — because the response text must equal what the audio says.
- `SpeakResponse.audio_format` is the first segment's truthful `audio_format`.
- Never log the narrated text (lengths and counts only).

---

## Implementation Blueprint

### Steps (in order)
1. Write the models and constants (block 1) — *why*: TASK-5917 validates `speak` frames with `SpeakRequest`.
2. Write `split_speech_segments` and `resolve_tts_config` (block 2) — *why*: pure, unit-testable, shared by both transports.
3. Write `synthesize_segments`, `_duration_ms`, `_speak` and `AgentSpeak` (block 3) — *why*: AC4/AC6.
4. Write `test_agent_speak.py`; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` (CREATE) — block 1: models
```python
"""Text-to-speech narration for agents (FEAT-941): ``POST /api/v1/agents/speak/{agent_id}``.

Text → speakable sentences → one audio clip per sentence. The response carries each sentence's text (the
subtitle) next to its audio, so narration UIs can show what is being read. ``/ws/speak`` reuses these pieces.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import wave
from typing import Any, AsyncIterator, List, Literal, Optional, Sequence, Tuple

from aiohttp import web
from navconfig.logging import logging
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.bots.agent import _SPEECH_TO_TTS_BACKEND
from parrot.outputs.formats.text import markdown_to_plain

from .agent_voice import _LANGUAGE_TAG_RE, VoiceBackendUnavailable, VoiceOptionError, _json_error

MAX_SPEAK_CHARS: int = 5000
MAX_SEGMENT_CHARS: int = 400
TTS_BACKENDS: frozenset = frozenset({"google", "supertonic", "polly"})
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")
_BLANK_LINE_RE = re.compile(r"\n\s*\n")
logger = logging.getLogger("Parrot.AgentSpeak")


class SpeakRequest(BaseModel):
    """Body of POST /api/v1/agents/speak/{agent_id} and of a /ws/speak ``speak`` frame."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_SPEAK_CHARS)
    tts_backend: Optional[Literal["google", "supertonic", "polly"]] = None
    voice: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    language: Optional[str] = None
    audio_format: Optional[Literal["audio/wav", "audio/mpeg", "audio/ogg"]] = None

    @field_validator("language")
    @classmethod
    def _check_language(cls, value: Optional[str]) -> Optional[str]:
        """Reject anything that is not a language tag (``es``, ``es-ES``)."""
        if value is not None and not _LANGUAGE_TAG_RE.match(value):
            raise ValueError("expected a language tag such as 'es' or 'en-US'")
        return value


class SpeechSegment(BaseModel):
    """One narrated sentence: its subtitle text and its audio."""

    index: int
    text: str
    audio_base64: str
    audio_format: str
    duration_ms: Optional[int] = None


class SpeakResponse(BaseModel):
    """Full speakable text, the audio format, and the ordered segments."""

    text: str
    audio_format: str
    segments: List[SpeechSegment]
```

### `agent_speak.py` (CREATE, continued) — block 2: segmentation and voice resolution
```python
def split_speech_segments(text: str) -> List[str]:
    """Flatten markdown, split into sentences (``.!?…`` + whitespace) and on blank lines, hard-split anything over
    MAX_SEGMENT_CHARS at the last whitespace, drop empty pieces. Pure."""
    pieces: List[str] = []
    for block in _BLANK_LINE_RE.split(markdown_to_plain(text)):
        for sentence in _SENTENCE_END_RE.split(block.strip()):
            current = " ".join(sentence.split())  # single newlines and runs of spaces → one space
            # FILL IN: while len(current) > MAX_SEGMENT_CHARS: cut at current.rfind(" ", 0, MAX_SEGMENT_CHARS + 1)
            #   (no space → cut at MAX_SEGMENT_CHARS), append the stripped head, keep the stripped tail.
            if current:
                pieces.append(current)
    return pieces


def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple["TTSConfig", bool]:
    """Precedence request > agent ``speech_*`` > ``TTSConfig`` defaults; ``gemini``/unknown agent backend → ``google``.

    Returns ``(config, is_agent_default)``; ``is_agent_default`` is True when the request overrode nothing.

    Raises:
        VoiceOptionError: ``tts_backend`` outside TTS_BACKENDS.
    """
    from parrot.voice.tts.models import TTSConfig

    agent_speech = getattr(agent, "speech_backend", None)
    agent_backend = _SPEECH_TO_TTS_BACKEND.get(agent_speech or "", "google")
    backend = request.tts_backend or agent_backend
    if backend not in TTS_BACKENDS:
        raise VoiceOptionError("tts_backend", f"Unknown tts_backend '{str(backend)[:64]}'.", sorted(TTS_BACKENDS))
    kwargs: dict = {"backend": backend}
    # FILL IN: voice — request.voice, else the agent's speech_voice ONLY when agent_speech in _SPEECH_TO_TTS_BACKEND
    #   and backend == agent_backend (see Key Constraints); language — request.language or agent speech_language;
    #   mime_format — request.audio_format or agent speech_format; set only non-empty values — bounded by AC5.
    is_agent_default = all(
        v is None for v in (request.tts_backend, request.voice, request.language, request.audio_format)
    )
    return TTSConfig(**kwargs), is_agent_default
```

### `agent_speak.py` (CREATE, continued) — block 3: synthesis and the HTTP view
```python
def _duration_ms(audio: bytes, mime_format: str, duration_s: Optional[float]) -> Optional[int]:
    """Duration from the backend, else from the WAV header for ``audio/wav``, else None."""
    # FILL IN: duration_s → round(duration_s * 1000); audio/wav → wave.open(io.BytesIO(audio)) frames/rate;
    #   wave.Error / EOFError → None.
    return None


async def synthesize_segments(
    texts: Sequence[str], config: "TTSConfig", *, shared: bool, language: Optional[str] = None
) -> AsyncIterator[SpeechSegment]:
    """Yield one SpeechSegment per text, in order, sequentially (see spec §3 Module 2 for raises)."""
    from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer

    synthesizer = await get_shared_synthesizer(config) if shared else VoiceSynthesizer(config)
    try:
        for index, text in enumerate(texts):
            result = await synthesizer.synthesize(text, language=language)
            if not result.audio:
                raise RuntimeError("The text-to-speech backend returned no audio.")
            yield SpeechSegment(
                index=index, text=text, audio_base64=base64.b64encode(result.audio).decode("ascii"),
                audio_format=result.mime_format,
                duration_ms=_duration_ms(result.audio, result.mime_format, result.duration_s),
            )
    finally:
        if not shared:
            with contextlib.suppress(Exception):
                await synthesizer.close()


async def _speak(request: web.Request) -> web.Response:
    """Validate, resolve the agent (PBAC), narrate, return ``SpeakResponse`` — status map in Key Constraints."""
    # FILL IN: body = await request.json() (JSONDecodeError/ValueError → 400); SpeakRequest.model_validate(body)
    #   (ValidationError → 400 with field = first error's loc[0]); manager = request.app.get("bot_manager") (None → 503);
    #   agent = await manager.get_bot(request.match_info["agent_id"], request=request) (AgentAccessDenied → 403,
    #   None → 404); config, shared = resolve_tts_config(...); texts = split_speech_segments(...) (empty → 400);
    #   segments = [s async for s in synthesize_segments(texts, config, shared=shared)]; map VoiceOptionError → 400
    #   (field, valid), ValueError → 400, (ImportError, VoiceBackendUnavailable) → 503, RuntimeError → 502 — raise
    #   _json_error(web.HTTP..., message, **extra); return web.json_response(SpeakResponse(...).model_dump()).
    raise _json_error(web.HTTPNotImplemented, "not implemented")


@is_authenticated()
@user_session()
class AgentSpeak(BaseView):
    """POST /api/v1/agents/speak/{agent_id} — narrate text with the agent's voice (FEAT-941)."""

    async def post(self) -> web.Response:
        """Return ``SpeakResponse`` as JSON."""
        return await _speak(self.request)
```
**Why this shape**: `_speak(request)` mirrors `avatar_fullmode.py`'s `_start_fullmode_session(request)` so tests drive
the real logic through an aiohttp test client without navigator-auth (mount `_speak` directly with
`app.router.add_post`). Replace the placeholder `raise` at the end of `_speak` with the real flow — it exists only so
the blueprint parses. `synthesize_segments` is an async generator: callers that may stop early (TASK-5917) must
close it (`contextlib.aclosing`) so the ephemeral synthesizer's `finally` runs.

### `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` (CREATE)
```python
"""Narration core and POST /api/v1/agents/speak/{agent_id} (FEAT-941, AC4-AC6)."""
from __future__ import annotations

import base64
import io
import wave

import pytest
from aiohttp import web


def _wav_bytes(frames: int = 1600, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


# FILL IN: a fake voice stack injected into sys.modules for "parrot.voice.tts.synthesizer" / "parrot.voice.tts.models"
#   (pattern: _inject_fake_voice_stack in test_transcribe_stt.py) — a fake VoiceSynthesizer recording configs,
#   synthesize() returning an object with audio=_wav_bytes(), mime_format="audio/wav", duration_s=None, close()
#   recording calls; a fake get_shared_synthesizer recording that it was used; restore sys.modules after each test.
# FILL IN tests:
#   test_split_speech_segments — markdown flattened; sentence and blank-line splits; a 900-char sentence → pieces
#     <= 400 cut at whitespace; no empty pieces.
#   test_resolve_tts_config_precedence — request > agent speech_* > defaults; agent "gemini" → "google" and its
#     speech_voice NOT inherited; agent "aws_polly" → "polly" with its voice; is_agent_default flags.
#   test_synthesize_segments_shared_vs_ephemeral — shared never closed; ephemeral closed also when synthesize raises;
#     duration_ms from the WAV header (1600 frames @16 kHz → 100).
#   test_agent_speak_status_map — 400 (bad JSON, extra field, bad voice/language), 403, 404, 502, 503 (no
#     bot_manager, ImportError) via an aiohttp_client app with app.router.add_post("/speak/{agent_id}", _speak).
#   test_speak_end_to_end — 200: segments in order equal split_speech_segments(text); each audio_base64 decodes.
```

### FILL IN checklist
- [ ] `split_speech_segments` hard split; AC4
- [ ] `resolve_tts_config` voice/language/format inheritance; AC5
- [ ] `_duration_ms`; AC4
- [ ] `_speak` full flow and status map; AC4, AC6
- [ ] Fake TTS stack and the five tests; AC4–AC6

---

## Acceptance Criteria

- [ ] AC4: `POST /api/v1/agents/speak/{agent_id}` returns `SpeakResponse`; segment texts, in order, are `split_speech_segments(text)`; each `audio_base64` decodes; status map 400/403/404/502/503.
- [ ] AC5: request > agent `speech_*` > `TTSConfig`; an agent with `speech_backend="gemini"` narrates with `google`.
- [ ] AC6: the shared synthesizer only when the request overrides nothing; otherwise an ephemeral one, always closed.
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent_speak.py packages/ai-parrot-server/tests/handlers/test_agent_speak.py` clean.
- [ ] `from parrot.handlers.agent_speak import AgentSpeak, SpeakRequest, SpeechSegment, SpeakResponse, split_speech_segments, resolve_tts_config, synthesize_segments` works.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_speak.py -q`

---

## Test Specification

`test_split_speech_segments`, `test_resolve_tts_config_precedence`, `test_synthesize_segments_shared_vs_ephemeral`,
`test_agent_speak_status_map`, `test_speak_end_to_end`. No real TTS provider: the voice stack is faked in
`sys.modules`; the bot manager is a fake on `app["bot_manager"]`.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§2 Data Models, §3 Module 2, §7 Known Risks)
3. **Check dependencies** — TASK-5913 must be `done` (this module imports `VoiceOptionError`, `VoiceBackendUnavailable`)
4. **Verify the Codebase Contract**; fix a stale entry here first
5. **Update status** → `"in-progress"`; commit only the index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — the two files above only
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5915 voice-speak-transcribe-endpoints verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5915
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: b932619fc7007e118c1cb7794dfb19a7f7880515
- Closed at (UTC): 2026-12-02T23:03:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Narration core and AgentSpeak delivered as specified. Worker lint fix: TYPE_CHECKING import of TTSConfig (F821, b932619fc7). Merge-tier: 5 passed. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 485.6s · Tokens: n/a |
