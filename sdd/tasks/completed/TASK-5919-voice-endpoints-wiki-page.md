# TASK-5919: Documentation — `wiki/server/frontend/voice-stt-tts-endpoints.md`

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5913, TASK-5914, TASK-5915, TASK-5916, TASK-5917, TASK-5918
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 7** / §10 (`docs.policy: required`, AC11). The consumer team (the `ProgramAnalyst`
"talk to the report" tour) needs one page that explains both transports for STT and TTS, the WebSocket auth and
close codes, the host auth-middleware exclusions, and the end-to-end flow with the chat endpoint, A2UI and
LiveAvatar FULL mode. The seed already exists, in Spanish, as
`sdd/state/FEAT-941/consumer-integration-guide.md`; the wiki page is the English, implementation-accurate version.

---

## Scope

**Ladder**: R7 (docs) · reuses the consumer guide seed `sdd/state/FEAT-941/consumer-integration-guide.md` · est. 0 code LOC

- Create `wiki/server/frontend/voice-stt-tts-endpoints.md` from `sdd/templates/techwiki-page.md`.
- Document, against the code that TASK-5913–5918 delivered (read it; never copy the seed blindly):
  - STT over HTTP (`POST /api/v1/agents/transcribe/{agent_id}`: `stt_backend`, `stt_model` allowlist + default,
    `language`, errors) and over WS (`/ws/transcribe/{agent_id}` frames, guards, error codes);
  - narration over HTTP (`POST /api/v1/agents/speak/{agent_id}`: `SpeakRequest`, `SpeakResponse`, per-sentence
    segments as subtitles, voice precedence, status map) and over WS (`/ws/speak/{agent_id}`, supersede/cancel);
  - WebSocket auth: `jwt` subprotocol / first `auth` frame, the live navigator session requirement, PBAC, the 30 s
    session re-check (logout closes the socket with 4401 `session_expired`), close codes 4400/4401/4403/4404/4503;
  - host setup: exclude `/ws/transcribe/*` and `/ws/speak/*` from the auth middleware;
  - end-to-end flow: mic → front VAD → STT → `POST /api/v1/agents/chat/{agent_id}` (A2UI envelope unchanged) → TTS
    or LiveAvatar FULL `avatar.speak_text` (ignore FULL-mode `user.transcription` when using ai-parrot STT).

**NOT in scope**: code changes; translating or deleting the seed guide; documenting `/ws/voice` (Gemini Live)
beyond a link.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/frontend/voice-stt-tts-endpoints.md` | CREATE | Consumer guide for FEAT-941 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation task. Public API links use `ref:` with MODULE paths only (spec §10 api_modules):
#   ref:parrot.handlers.agent_voice, ref:parrot.handlers.agent_speak, ref:parrot.handlers.voice_ws,
#   ref:parrot.handlers.transcribe_ws, ref:parrot.handlers.speak_ws
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md                                  — frontmatter (title, summary) + Purpose / Public API /
                                                                  Configuration & Parameters / Usage Examples / Gotchas / Related
sdd/state/FEAT-941/consumer-integration-guide.md                — Spanish seed (flow, TS snippets, checklist)
wiki/server/frontend/liveavatar-fullmode-sveltekit-guide.md     — sibling page to link (FULL mode)
wiki/server/frontend/voicebot-realtime-frontend-guide.md        — sibling page to link (/ws/voice)
```

### Does NOT Exist
- ~~`ref:` links to classes or functions~~ — `ref:` must name a module (`ref:parrot.handlers.agent_speak`).
- ~~A hyphen in the frontmatter `title`~~ — `page_name()` rejects it and drops EVERY authored page from the techwiki
  bundle; write FEAT ids as `(FEAT 941)` in the title (the H1 may keep `FEAT-941`).
- ~~`gemini-3.5-flash-lite` as an `stt_model`~~ — not in the allowlist.
- ~~`/api/v1/speech/transcribe`~~ — consumer-side endpoint being retired; mention it only as "replaced by".

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/frontend/voice-stt-tts-endpoints.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the delivered modules (`agent_voice.py`, `agent_speak.py`, `voice_ws.py`, `transcribe_ws.py`, `speak_ws.py`,
   `manager.py::_register_speech_routes`) — *why*: the page documents what shipped, not what the seed assumed.
2. Write the page from the skeleton below, porting the seed's flow, frames and TS snippets to English.
3. Run `parrot sdd techwiki check --spec sdd/specs/voice-speak-transcribe-endpoints.spec.md --root .` and the
   Validation Command.

### `wiki/server/frontend/voice-stt-tts-endpoints.md` (CREATE)
```markdown
---
title: "Voice STT and TTS Endpoints for Agents (FEAT 941)"
summary: "Transcribe speech and narrate text for an agent over HTTP or WebSocket, with subtitles and PBAC."
---

# Voice STT and TTS Endpoints for Agents (FEAT-941)

## Purpose

<!-- FILL IN: who uses this (narration/tour UIs, voice question UIs), the two jobs (STT, TTS), HTTP vs WS per step. -->

## Public API

- [`parrot.handlers.agent_voice`](ref:parrot.handlers.agent_voice) — `POST /api/v1/agents/transcribe/{agent_id}`, `stt_model`
- [`parrot.handlers.agent_speak`](ref:parrot.handlers.agent_speak) — `POST /api/v1/agents/speak/{agent_id}`
- [`parrot.handlers.voice_ws`](ref:parrot.handlers.voice_ws) — WebSocket auth, session, PBAC, close codes
- [`parrot.handlers.transcribe_ws`](ref:parrot.handlers.transcribe_ws) — `/ws/transcribe/{agent_id}`
- [`parrot.handlers.speak_ws`](ref:parrot.handlers.speak_ws) — `/ws/speak/{agent_id}`

## Configuration & Parameters

<!-- FILL IN: STT options table (stt_backend values + default, stt_model allowlist + default, language); SpeakRequest
     fields and voice precedence; WS auth (subprotocol, auth frame, 10 s), session re-check (30 s), close codes table;
     host auth-middleware exclusions. -->

## Usage Examples

<!-- FILL IN: TypeScript — open /ws/transcribe with ["jwt", token], send PCM16 frames + stop_recording; POST the
     transcript to /api/v1/agents/chat/{agent_id}; narrate a tour step via POST /speak and via /ws/speak (subtitle =
     segment.text); avatar-on path unchanged. -->

## Gotchas

<!-- FILL IN: default backend is faster_whisper (send gemini); Moonshine is English-only; Google TTS always returns
     WAV (trust segment.audio_format); FULL mode: ignore user.transcription when using ai-parrot STT, do not call
     /speak; 4401 session_expired after logout; host must exclude the WS routes from the auth middleware. -->

## Related

- [LiveAvatar FULL mode (SvelteKit)](liveavatar-fullmode-sveltekit-guide.md) — avatar-on narration path
- [VoiceBot realtime (`/ws/voice`)](voicebot-realtime-frontend-guide.md) — Gemini Live, a different engine
```

### FILL IN checklist
- [ ] Every section filled from the delivered code; AC11
- [ ] Every `ref:` names a module; the title has no hyphen; AC11

---

## Acceptance Criteria

- [ ] AC11: `wiki/server/frontend/voice-stt-tts-endpoints.md` exists and `parrot sdd techwiki check --spec sdd/specs/voice-speak-transcribe-endpoints.spec.md --root .` passes.
- [ ] Every frame, field, close code and default on the page matches the delivered code (spot-check against the tests of TASK-5913–5918).
- [ ] The page states the host auth-middleware exclusions for `/ws/transcribe/*` and `/ws/speak/*`.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py -q`

> Documentation task: the registered pytest command re-checks the `stt_model` allowlist and default the page
> documents (extended by TASK-5913); the real check is `parrot sdd techwiki check --spec sdd/specs/voice-speak-transcribe-endpoints.spec.md --root .` (AC11).

---

## Test Specification

Documentation task — validated by `parrot sdd techwiki check` and a manual comparison of every documented frame,
field and default with the delivered code.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§2, §10) and the delivered code of TASK-5913–5918
3. **Check dependencies** — TASK-5913 … TASK-5918 must be `done`
4. **Update status** → `"in-progress"`; commit only the index file
5. **Write the page** from the blueprint; complete every `FILL IN`
6. **Verify** — techwiki check + Validation Command
7. **Commit** — the page only
8. **Close the task** with `scripts/sdd/close_task.sh TASK-5919 voice-speak-transcribe-endpoints verified`
9. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5919
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: 714d91c3a3cc246effd8c25e9b7889c24b2918a4
- Closed at (UTC): 2026-12-02T23:49:55+00:00
- Fix commits: 714d91c3a3cc246effd8c25e9b7889c24b2918a4

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| notes | Wiki page delivered; review fix 714d91c3a3 corrected stt_model, 4400 and 4503 claims. techwiki check ok. Feedback id: coder-feedback:45f0bbd0285812ea5159d30f. |
| seat_summary | Seat: glm5 · Backend: nova · Model: zai.glm-5 · Attempts: 1 · Duration: 164.3s · Tokens: 447k in / 4.3k out |
