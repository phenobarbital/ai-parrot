# TASK-6273: Streamed narration intake — frame models and `_StreamedNarration`

**Feature**: FEAT-997 — Streamed (append-mode) narration on `/ws/speak`
**Spec**: `sdd/specs/speak-ws-append-mode.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6271, TASK-6272
**Assigned-to**: unassigned

---

## Context

Spec §2 Overview items 1, 4, 7; Data Models; Module 2 skeleton (`SpeakStreamOpen`, `SpeakAppend`, `_StreamedNarration`).
This is the socket-independent half of Module 2: the per-narration text intake that the socket loop feeds
synchronously (no TTS awaited there) and that `_narrate_stream` (TASK-6274) drains. Splitting it out keeps each
`speak_ws.py` change under the blueprint size cap and makes the budget/watchdog testable without a socket.

---

## Scope

**Ladder**: R7 (part of M2) · reuses `SpeakRequest` `agent_speak.py:42`, `SpeechSegmenter` (TASK-6271) · est. ~80 LOC

- Add module constants in `speak_ws.py`: `MAX_APPEND_CHARS = 4000`, `MAX_STREAM_CHARS = 20000`,
  `MAX_STREAM_SEGMENTS = 120`, `STREAM_SYNTH_LOOKAHEAD = 2`, `STREAM_IDLE_TIMEOUT_S = 180.0`, `_RECENTLY_CLOSED = 16`
  (module level: tests monkeypatch them).
- Add `SpeakStreamOpen(SpeakRequest)` (`text: str = Field(default="", max_length=MAX_SPEAK_CHARS)`) and
  `SpeakAppend(BaseModel)` (`extra="forbid"`, `text` 1..`MAX_APPEND_CHARS`).
- Add `_StreamedNarration` with `append`, `end`, `async next_text`, `close` per the spec skeleton:
  - `append` feeds the `SpeechSegmenter`, queues new segments, wakes the narrator, refreshes `last_intake`
    (`loop.time()`) and reschedules the idle watchdog — even when no segment completes;
  - text past `MAX_STREAM_CHARS` (counted on accepted raw chars) is dropped, logged once, and sets `truncated`;
  - segments past `MAX_STREAM_SEGMENTS` are dropped and set `truncated`;
  - the watchdog is `loop.call_later(STREAM_IDLE_TIMEOUT_S, …)` and on firing calls `end()`;
  - `end` flushes the segmenter into the queue, marks ended, wakes the narrator; idempotent;
  - `next_text` returns the next ready segment, or `None` once ended and drained;
  - `close` cancels the watchdog.
- Unit tests for the intake (no socket) in `test_speak_ws.py`.

**NOT in scope**: `serve` dispatch, `_narrate_stream`, the "recently closed" set (all TASK-6274); docs (TASK-6275).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | constants, frame models, `_StreamedNarration` |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | MODIFY | intake unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio                                                        # speak_ws.py:9 (already)
from typing import Any, Dict, Optional, Tuple                         # speak_ws.py:13 — add List if needed
from pydantic import ValidationError                                  # speak_ws.py:16 — extend to: BaseModel, ConfigDict, Field, ValidationError
from .agent_speak import SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments  # speak_ws.py:18
# extend that import with names that exist after TASK-6271:
#   MAX_SPEAK_CHARS (agent_speak.py:33), SpeechSegmenter (created by TASK-6271)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_speak.py
MAX_SPEAK_CHARS: int = 5000                                           # line 33
class SpeakRequest(BaseModel):                                        # line 42 — extra="forbid", text min 1 max 5000
# created by TASK-6271 (same file):
class SpeechSegmenter:
    def feed(self, chunk: str) -> List[str]: ...
    def flush(self) -> List[str]: ...
```

### Does NOT Exist
- ~~`SpeakRequest.stream`~~ — not a field; HTTP keeps rejecting it. `stream` is stripped by `serve` (TASK-6274) before
  validation.
- ~~`SpeakStreamOpen`, `SpeakAppend`, `_StreamedNarration`, the six constants~~ — created here.
- ~~an `asyncio.Queue`-based helper in `voice_ws.py`~~ — none; use `collections.deque` + `asyncio.Event` (or an
  `asyncio.Queue`) locally.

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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#SpeakRequest"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports — *why*: the models and intake need `BaseModel`, `ConfigDict`, `Field`, `MAX_SPEAK_CHARS`,
   `SpeechSegmenter`.
2. Add the constants and the two models after `_MSG_FAILED` (TASK-6272) — *why*: module level, monkeypatchable.
3. Add `_StreamedNarration` before `class SpeakWSHandler` — *why*: `serve` (TASK-6274) instantiates it.
4. Write the intake tests.

### `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class SpeakWSHandler(AuthenticatedVoiceWS):' speak_ws.py)
# BEFORE — insert above `class SpeakWSHandler(AuthenticatedVoiceWS):` (verified: speak_ws.py:23; shifts after TASK-6272)
MAX_APPEND_CHARS: int = 4000
MAX_STREAM_CHARS: int = 20000
MAX_STREAM_SEGMENTS: int = 120
STREAM_SYNTH_LOOKAHEAD: int = 2
STREAM_IDLE_TIMEOUT_S: float = 180.0
_RECENTLY_CLOSED: int = 16


class SpeakStreamOpen(SpeakRequest):
    """``speak`` frame with ``stream: true``; ``text`` is an optional first chunk."""

    text: str = Field(default="", max_length=MAX_SPEAK_CHARS)


class SpeakAppend(BaseModel):
    """``speak_append`` body (minus type/request_id): ``text`` 1..MAX_APPEND_CHARS."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_APPEND_CHARS)


class _StreamedNarration:
    """Text intake of one streamed narration (FEAT-997 §2): segmenter, FIFO of ready segments, char and segment
    budgets (overflow dropped and remembered as ``truncated``), monotonic ``last_intake`` with an idle watchdog
    independent of reads, and an ended flag. ``append``/``end`` never await TTS."""

    def __init__(self, request_id: str, logger: Any) -> None:
        self.request_id = request_id
        self.truncated: bool = False
        self._logger = logger
        self._segmenter = SpeechSegmenter()
        self._loop = asyncio.get_running_loop()
        # FILL IN: ready deque, wake asyncio.Event, accepted-char and produced-segment counters, ended flag,
        # last_intake = self._loop.time(), watchdog handle scheduled via self._loop.call_later(STREAM_IDLE_TIMEOUT_S, …)
        # — read STREAM_IDLE_TIMEOUT_S at call time (module global), because tests monkeypatch it.

    def append(self, text: str) -> None:
        """Feed text; queue newly final segments; wake the narrator."""
        # FILL IN: ignore when ended; refresh last_intake + reschedule watchdog; apply MAX_STREAM_CHARS (drop the
        # overflow, log once at info, truncated=True); feed; queue via _push — bounded by §2.4, §2.7.

    def end(self) -> None:
        """Flush the segmenter into the queue and mark the intake closed."""
        # FILL IN: idempotent; flush → _push; ended=True; cancel watchdog; wake.

    async def next_text(self) -> Optional[str]:
        """Next ready segment; ``None`` once ended and drained (the watchdog may have ended it)."""
        # FILL IN: wait on the event while empty and not ended.
        return None

    def close(self) -> None:
        """Cancel the idle watchdog (narration finished or cancelled)."""
        # FILL IN

    def _push(self, segments: List[str]) -> None:
        # FILL IN: enforce MAX_STREAM_SEGMENTS (drop + truncated=True), append, set the event.
        pass
```
**Why this shape**: names and public methods are fixed by the spec skeleton; the constructor's parameters are a
decision of this task (keep them private to the module). `_push` is private.

### `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6272: grep -c 'async def test_speak_ws_legacy_error_sanitized' test_speak_ws.py)
# AFTER — append at end of file
# FILL IN: tests below; import _StreamedNarration and the constants from parrot.handlers.speak_ws
```

### FILL IN checklist
- [ ] `_StreamedNarration.__init__/append/end/next_text/close/_push`; §2.4, §2.7
- [ ] intake tests (below)

---

## Acceptance Criteria

- [ ] AC8 (intake half): text past `MAX_STREAM_CHARS` / segments past `MAX_STREAM_SEGMENTS` are dropped and
      `truncated` is set.
- [ ] AC10 (intake half): the watchdog ends the intake after `STREAM_IDLE_TIMEOUT_S` with no accepted append, and an
      append with no sentence end still refreshes it.
- [ ] `append`/`end` are synchronous (no `await`).
- [ ] Existing `test_speak_ws.py` tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_speak_ws.py -q`

---

## Test Specification

```python
async def test_intake_queues_segments_in_order() -> None:
    """append twice + end → next_text yields stream_speech_segments(full) then None."""

async def test_intake_char_cap_truncates(monkeypatch) -> None:
    """MAX_STREAM_CHARS patched small: overflow not segmented, truncated is True."""

async def test_intake_segment_budget(monkeypatch) -> None:
    """MAX_STREAM_SEGMENTS patched to 3: 6 sentences → 3 segments, truncated is True."""

async def test_intake_idle_watchdog(monkeypatch) -> None:
    """STREAM_IDLE_TIMEOUT_S ~0.05: without end(), next_text drains then returns None; 'word ' appends every 0.02 s
    keep it open."""
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug speak-ws-append-mode --feature-id FEAT-997`).
2. TASK-6271 and TASK-6272 must be `done`; re-locate anchors (line numbers shifted).
3. Run Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.
4. Commit only the two files; close with `parrot sdd task close TASK-6273 speak-ws-append-mode verified`.

---

## Completion Note

**Completed**: 2026-12-09 — implemented directly by sdd-worker (MCP coder server unavailable → sequential fallback).

- Added the six module constants, `SpeakStreamOpen`, `SpeakAppend` and `_StreamedNarration` (deque + Event intake,
  char cap counted on accepted raw chars — the overflow is cut at the cap —, segment budget in `_push`, watchdog via
  `call_later` re-armed on every accepted append and read from the module global at call time).
- Additions beyond the skeleton (private/needed by TASK-6274): `ended` property, public `last_intake`, and a `_closed`
  flag so an append after `close()` cannot re-arm the watchdog. `truncated` is public.
- 4 intake tests added; 9 passed in `test_speak_ws.py`; ruff clean.

