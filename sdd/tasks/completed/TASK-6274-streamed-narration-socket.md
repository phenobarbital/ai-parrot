# TASK-6274: Streamed narration on the socket — `serve` dispatch and `_narrate_stream`

**Feature**: FEAT-997 — Streamed (append-mode) narration on `/ws/speak`
**Spec**: `sdd/specs/speak-ws-append-mode.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6273
**Assigned-to**: unassigned

---

## Context

Spec §2 Overview items 3, 5, 6, 8; Module 2 skeleton (`serve`, `_narrate_stream`); AC1, AC2, AC5-AC7, AC9, AC12, AC13.
Wires the intake from TASK-6273 into the socket: opens a streamed narration on `speak{stream:true}`, routes
`speak_append`/`speak_end`, and narrates with an ordered look-ahead window of 2 (completed-but-unsent results count).

---

## Scope

**Ladder**: R7 (M2) · reuses `serve/_stop/_parse_speak` `speak_ws.py:28,96,69`, `resolve_tts_config` `agent_speak.py:116`,
`SpeechSegment`/`_duration_ms` `:62,:151`, `get_shared_synthesizer` `synthesizer.py:186`, `_send_narration_error`
(TASK-6272) · est. ~110 LOC

- `serve`:
  - track the running narration as before plus its `_StreamedNarration` (or `None` for legacy) and a bounded
    "recently closed" set of the last `_RECENTLY_CLOSED` request ids (closed = completed, errored or cancelled);
  - `speak` frame: `stream` absent → today's path byte-for-byte; `stream is False` → strip it, then today's path;
    `stream is True` → require `request_id` (else `BAD_REQUEST field=request_id`), strip `stream`, validate as
    `SpeakStreamOpen` (errors as `_parse_speak` reports them), `_stop(running)`, create the intake, feed the first
    `text` if non-empty, start `_narrate_stream` as a task, keep `await asyncio.sleep(0)`; any other `stream` value →
    `BAD_REQUEST field=stream`;
  - `speak_append`: id is the open streamed narration → validate `SpeakAppend` (error `BAD_REQUEST field=text`
    without closing) then `intake.append`; id in recently closed → ignore silently; else → `BAD_REQUEST
    field=request_id` (also for a running non-stream narration);
  - `speak_end`: same id routing; `intake.end()`;
  - `cancel` and a new `speak` stop it as today (`_stop`).
- `_narrate_stream(ctx, request_id, speak, intake)`: `resolve_tts_config`; lazy import of the synthesizer as
  `synthesize_segments` does; ordered `deque` of `asyncio.Task`s of `synthesizer.synthesize(text, language=…)`, start
  the next only while `len(deque) < STREAM_SYNTH_LOOKAHEAD`, an entry leaves only after its `speech_segment` was sent;
  index narration-wide `0..n-1`; empty audio → `RuntimeError` as `synthesize_segments` does; no segment at all →
  `BAD_REQUEST field=text "Text contains no speakable content."`; finish with `speech_complete{segments}` plus
  `truncated: true` only when `intake.truncated`; `CancelledError` → `speech_cancelled` + re-raise; any other exception
  → `_send_narration_error`; `finally`: cancel and `asyncio.wait` pending TTS tasks, `intake.close()`, close the
  synthesizer only when not shared; record the id as recently closed.
- Socket tests from spec §4 (M2 rows except the legacy-error one, done in TASK-6272).

**NOT in scope**: changing `_narrate`, `_parse_speak` or legacy frames; HTTP; docs.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `serve` dispatch, `_narrate_stream` |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | MODIFY | streamed socket tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio, contextlib, json, uuid                                # speak_ws.py:9-12
from .agent_speak import SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments  # speak_ws.py:18
# extend with: SpeechSegment (agent_speak.py:62), _duration_ms (agent_speak.py:151)
import base64                                                         # stdlib — needed for audio_base64 (as agent_speak.py:180)
# lazy, inside _narrate_stream (as agent_speak.py:169):
from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer
```

### Existing Signatures to Use
```python
# speak_ws.py (line numbers before TASK-6272/6273 shifted them — re-locate by anchor)
async def serve(self, ctx: VoiceWSContext) -> None:                    # line 28; running at 34; speak branch 55-63
async def _parse_speak(self, ctx, data) -> Tuple[str, Optional[SpeakRequest]]:  # 69 — request_id = str(id)[:64] (80)
async def _stop(self, running) -> None:                               # 96 — cancel + asyncio.wait
async def _narrate(...)                                               # 108 — model for flow and cancel branch
# agent_speak.py
def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple["TTSConfig", bool]:   # 116
class SpeechSegment(BaseModel): index, text, audio_base64, audio_format, duration_ms     # 62
def _duration_ms(audio: bytes, mime_format: str, duration_s: Optional[float]) -> Optional[int]:  # 151
# synthesize_segments 165-187: synthesizer = await get_shared_synthesizer(config) if shared else VoiceSynthesizer(config);
#   result = await synthesizer.synthesize(text, language=language); result.audio / .mime_format / .duration_s;
#   finally: if not shared → suppress(Exception): await synthesizer.close()
# voice_ws.py
async def send_error(self, ws, code: str, message: str, **extra) -> None   # 188
async def _send_frame(self, ws, payload: Dict[str, Any]) -> bool          # 199
# created by TASK-6272/6273: _send_narration_error, SpeakStreamOpen, SpeakAppend, _StreamedNarration, constants
```

### Does NOT Exist
- ~~`speak_append` / `speak_end` handling~~ — created here.
- ~~a `speech_backlog` / flow-control frame, a new server frame type~~ — not in the design (AC12).
- ~~reusing `synthesize_segments` for streamed mode~~ — it is sequential over a fixed list; the window needs its own loop.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/speak_ws.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_speak_ws.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/speak_ws.py#SpeakWSHandler.serve",
    "sym:packages/ai-parrot-server/src/parrot/handlers/speak_ws.py#SpeakWSHandler._parse_speak",
    "sym:packages/ai-parrot-server/src/parrot/handlers/speak_ws.py#SpeakWSHandler._stop",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#resolve_tts_config",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#SpeechSegment",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#_duration_ms"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `_narrate_stream` after `_narrate` — *why*: spec §6 Edit Sites row `speak_ws.py:108`.
2. Change `serve`: state next to `running` (anchor `running: Optional[Tuple[str, asyncio.Task]] = None`), then the
   `speak` branch and two new `elif` branches (anchor `elif frame_type == "speak":`) — *why*: dispatch stays in one loop.
3. Run the legacy tests first, then add the streamed ones.

### `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        running: Optional\[Tuple\[str, asyncio.Task\]\] = None' speak_ws.py)
# AFTER — insert below it (verified: speak_ws.py:34)
        intake: Optional[_StreamedNarration] = None  # set while ``running`` is a streamed narration
        recently_closed: "collections.deque[str]" = collections.deque(maxlen=_RECENTLY_CLOSED)
        # FILL IN: how _narrate_stream reports its id as closed (e.g. pass recently_closed in, or a done-callback) —
        # bounded by AC7 (late append/end for a closed id → no frame).
```
```python
# occurrences: 1 (verified: grep -c '                elif frame_type == "speak":' speak_ws.py)
# REPLACE the `speak` branch (speak_ws.py:55-63) — keep the legacy body for stream absent/False:
                elif frame_type == "speak":
                    stream = data.pop("stream", None)
                    # FILL IN: stream not in (None, True, False) → BAD_REQUEST field=stream; True → streamed open per
                    # Scope (require request_id, SpeakStreamOpen, _stop, intake, first text, task, sleep(0));
                    # None/False → existing legacy lines unchanged — bounded by AC13.
                elif frame_type in ("speak_append", "speak_end"):
                    # FILL IN: routing per Scope — bounded by AC1, AC7, AC12.
                    pass
```
```python
# occurrences: 1 (verified: grep -c '    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:' speak_ws.py)
# AFTER — insert below the end of `_narrate`
    async def _narrate_stream(
        self, ctx: VoiceWSContext, request_id: str, speak: SpeakStreamOpen, intake: _StreamedNarration
    ) -> None:
        """Synthesize ``intake`` segments keeping ``started - emitted < STREAM_SYNTH_LOOKAHEAD``, sending
        ``speech_segment`` frames in index order, then ``speech_complete`` (``truncated: true`` when text or segments
        were dropped). Cancellation cancels the TTS tasks and sends ``speech_cancelled``; other errors go through
        ``_send_narration_error``; ephemeral synthesizers are closed.
        """
        pending: "collections.deque[Tuple[str, asyncio.Task]]" = collections.deque()
        synthesizer = None
        shared = True
        try:
            config, shared = resolve_tts_config(speak, ctx.agent)
            from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer

            synthesizer = await get_shared_synthesizer(config) if shared else VoiceSynthesizer(config)
            # FILL IN: window loop — fill `pending` from intake.next_text() while len < STREAM_SYNTH_LOOKAHEAD (do not
            # block on next_text while a head result is ready to send), await head, send SpeechSegment frame, pop;
            # count==0 at the end → BAD_REQUEST field=text; else speech_complete (+ truncated) — bounded by AC2, AC5, AC8.
        except asyncio.CancelledError:
            await self._send_frame(ctx.ws, {"type": "speech_cancelled", "request_id": request_id})
            raise
        except Exception as exc:  # noqa: BLE001 - the client must always learn that its narration ended
            await self._send_narration_error(ctx, request_id, exc)
        finally:
            # FILL IN: cancel + asyncio.wait pending tasks; intake.close(); close synthesizer if not shared (suppress);
            # mark request_id recently closed — bounded by AC6.
            pass
```
**Why**: the window must never block a ready head on `next_text` (a long tool pause would delay audio already
synthesized); use `asyncio.wait(..., return_when=FIRST_COMPLETED)` over the head task and a `next_text` task, or an
equivalent — the choice is yours as long as AC2/AC5 hold. Add `import collections` at the top.

### `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` (MODIFY)
```python
# AFTER — append at end of file (after TASK-6273's intake tests)
# FILL IN: spec §4 M2 tests (all except test_speak_ws_legacy_error_sanitized); extend the fake synthesizer with a
# concurrent-call counter and a to_thread-backed variant for the cancel test.
```

### FILL IN checklist
- [ ] recently-closed bookkeeping; AC7
- [ ] `speak` branch (stream True/False/absent/invalid); AC1, AC13
- [ ] `speak_append`/`speak_end` routing; AC1, AC7
- [ ] `_narrate_stream` window loop; AC2, AC5, AC8
- [ ] `finally` cleanup; AC6
- [ ] tests

---

## Acceptance Criteria

- [ ] AC1, AC2, AC5, AC6, AC7, AC8, AC9, AC10, AC12, AC13 as written in spec §5.
- [ ] AC11: existing `test_speak_ws.py` and `test_agent_speak.py` pass unchanged.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_speak_ws.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_speak.py -q`

---

## Test Specification

Spec §4 rows: `test_speak_ws_stream_happy_path`, `_first_segment_before_end`, `_lookahead_order`,
`_window_counts_completed`, `_segment_budget`, `_cancel_thread_backend`, `_false_is_legacy`,
`_cancel_and_late_append`, `_superseded_by_speak`, `test_speak_ws_append_unknown_id`, `_stream_requires_request_id`,
`_append_validation_keeps_stream`, `_stream_cap_truncates`, `_stream_tts_error`, `_stream_error_sanitized`,
`_stream_idle_timeout`, `_stream_idle_activity_without_sentence`, `_stream_idle_while_synth_blocked`, `_stream_empty`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug speak-ws-append-mode --feature-id FEAT-997`).
2. TASK-6273 must be `done`; re-locate anchors.
3. Run Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.
4. Commit only the two files; close with `parrot sdd task close TASK-6274 speak-ws-append-mode verified`.

---

## Completion Note

**Completed**: 2026-12-09 — implemented directly by sdd-worker (MCP coder server unavailable → sequential fallback).

- `serve`: tracks the streamed intake + a bounded recently-closed deque (cancel, supersede, and lazy reaping of a task
  that finished on its own); `speak` handles `stream` absent/False (legacy path unchanged), True (request_id required,
  `SpeakStreamOpen`) and non-boolean (`BAD_REQUEST field=stream`); `speak_append`/`speak_end` routing per spec.
- `_narrate_stream`: ordered window loop over `asyncio.wait({head, next_text task})`, so a ready head is never delayed
  by a quiet intake; `started - emitted < STREAM_SYNTH_LOOKAHEAD` counts completed-but-unsent results; `finally`
  cancels/awaits leftover tasks (exceptions retrieved, never logged), closes the intake and ephemeral synthesizers.
- New private helpers (same file, not in the skeleton): `_send_request_error`, `_parse_stream_open`, `_parse_append`
  (`_parse_speak` left untouched as the task requires).
- 19 socket tests added (all spec §4 M2 rows). 43 passed across `test_speak_ws.py` + `test_agent_speak.py`, stable over
  3 runs; ruff clean. Env: navigator-report-builder venv python (has pytest-aiohttp) + worktree PYTHONPATH.

