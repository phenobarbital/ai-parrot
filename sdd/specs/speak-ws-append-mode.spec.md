---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [voice, tts, websocket, streaming, narration]
docs:
  policy: required
  pages: [wiki/server/frontend/voice-stt-tts-endpoints.md]
  api_modules: [parrot.handlers.speak_ws, parrot.handlers.agent_speak]
---

# Feature Specification: Streamed (append-mode) narration on `/ws/speak`

**Feature ID**: FEAT-997
**Date**: 2026-12-08
**Author**: Juan2coder (spec written unattended with Claude, `/sdd-spec --no-interview`)
**Status**: approved (rev 0.4, 2026-12-08 — Juan: all open questions resolved, §8; rev 0.3 Q6 legacy error messages; rev 0.2 Codex review, see §9)
**Target version**: next ai-parrot-server minor

> Review note for Jesús Lara (repo owner): this spec is written for your review. The
> navigator-svelte team implements it (and opens the PR against `dev`); its consumer is the
> navigator-svelte spec `ask-the-data-streamed-voice` (spec 6 of the "Ask the data v7" set),
> which feeds this frame set from the AgentTalk text stream.

---

## 1. Motivation & Business Requirements

### Problem Statement

`GET /ws/speak/{agent_id}` (FEAT-941) narrates **one complete text**: the client sends a single
`speak` frame whose `text` is the whole answer, and every new `speak` cancels the narration in
flight (`speak_ws.py:55-60`, `_stop(running)` at `:59`). That forces the "Ask the data" UI
(FEAT-1102, navigator-svelte) to wait until the agent has finished writing before the first
sentence can be synthesized:

```
time to first audible sentence (today) =
    tools (pokemon_analyst runs its tools before writing)
  + full answer generation
  + TTS of sentence 1 (Gemini TTS: 3-7 s per sentence)
```

Jesús (8-dic): *the only way to get text + audio "in parallel" is to request the answer with
parrot's `ask_stream` and pass each chunk to TTS; websocket or HTTP does not matter, what matters
is asking for it streamed from the start.* The svelte widget already can stream the text
(`streamChatWithAgent`, AgentTalk `stream: true`); what is missing is a way to feed **one**
narration piece by piece while the text arrives, so the first sentence is spoken as soon as it
is complete:

```
time to first audible sentence (target) =
    tools + generation of sentence 1 + TTS of sentence 1
```

A second, smaller problem: `synthesize_segments` (`agent_speak.py:165-187`) synthesizes strictly
one sentence after another. With Gemini TTS at 3-7 s per sentence and a spoken sentence of
roughly the same length, a long answer plays with audible gaps between sentences.

### Goals
- **G1** — A client can open one narration on `/ws/speak` and feed its text incrementally
  (`speak` with `stream: true` → `speak_append`* → `speak_end`), under one `request_id`.
- **G2** — Each sentence is synthesized as soon as it is complete in the received text
  (segmentation over incomplete text), and segments are emitted strictly in order with a
  narration-wide `index`.
- **G3** — Segmentation of a streamed narration is **chunking-independent**: for the same full
  text, any chunking yields the same segment list (texts and indices), which is
  `stream_speech_segments(full_text)` (§2.2). It reads the same text as the legacy splitter
  (same flattening, same sentence/blank-line/400-char rules); the only differences are that it
  never packs by count (`_MAX_SEGMENTS`) and that it joins short sentences (`MIN_STREAM_SEGMENT_CHARS`).
  This is the property a client relies on to re-send accumulated text after a reconnect.
- **G4** — Bounded resources: total text per narration capped, a segment (= TTS call) budget per
  narration, a bounded synthesis window (scheduled-but-not-emitted segments, completed ones
  included), idle streamed narrations end on their own; nothing new is scheduled after a cancel.
- **G5** — Bounded look-ahead synthesis in streamed mode so sentence k+1 is being synthesized
  while sentence k is sent/played (fewer gaps with 3-7 s TTS).
- **G6** — Total backward compatibility: the current `speak` frame (no `stream`), `cancel`,
  `ping`, every server frame and every error **code** behave exactly as today (FEAT-1102 uses them
  unchanged); `POST /api/v1/agents/speak/{agent_id}` is untouched. The one deliberate change on
  the legacy path (rev 0.3, Juan, Q6): its `error` frames get the same **fixed messages** as the
  streamed path (§2.6) instead of `str(exc)` — FEAT-1102 never reads `message`.
- **G7** — No provider-derived error text on `/ws/speak`: neither the legacy nor the streamed
  narration sends or logs `str(exc)` of a TTS/provider exception.

### Non-Goals (explicitly out of scope)
- Server-side combined socket (`ask_stream` + narration in one socket) — evaluated in §2
  "Alternatives" and **not recommended**; not built.
- Changing the HTTP narration endpoint (`AgentSpeak`) or `SpeakRequest` as the HTTP body.
- Changing the text-streaming endpoints (AgentTalk chunked/SSE, `/bots/{id}/stream/*`).
- Resuming a streamed narration across a reconnect (a new socket starts a new narration; see §7).
- Changing the legacy (non-stream) `speak` path to look-ahead synthesis (kept sequential to keep
  FEAT-1102's behaviour byte-identical; see §8 Q3).
- Deferred: a shorter "first segment" cut at a clause (`,;:`) to shave first-audio latency —
  justified if the spec-6 metric shows sentence 1 is routinely long (> ~150 chars).
- Deferred: an explicit client-side flow-control frame (`speech_backlog` / credits) — justified
  only if clients ever append faster than the per-narration char cap allows (they do not: an
  LLM writes ~50-100 chars/s, TTS consumes ~15 chars/s; the cap bounds the gap).
- Count-based packing in streamed mode (the HTTP path packs above 60 pieces,
  `agent_speak.py:102`): it makes segment boundaries depend on how many pieces arrived, which
  breaks G3. Streamed mode bounds TTS calls with a minimum segment length and a per-narration
  segment budget instead (§2.2, §2.4).
- Deferred: a per-user / per-tenant synthesis quota across narrations and sockets — the socket
  admission path (`voice_ws.py:77`) authenticates but has no budget; justified if TTS cost abuse
  is observed. This feature bounds cost per narration only.
- Stopping computation of a TTS call that runs in a worker thread (e.g. Supertonic,
  `supertonic_backend.py:215` `asyncio.to_thread`): cancellation stops delivery and scheduling,
  not a thread already computing (§2.5).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:8ed828fa7d9b66fb663c4cee1e8984343701bee6b35c09e30385f386e0f50aab evaluation_digest=sha256:95bd8bf4c85f4bc6dcd23b65dbcbf59cf2df86ffe8f8310292293ffd62c42e39 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, server

## 2. Architectural Design

### Overview

**Recommendation: Option A — append mode on the existing `/ws/speak` socket.** The client
streams the answer text from AgentTalk exactly as it does today (session, history, widget
context, structured output all unchanged) and tees each text chunk to the speak socket.

New client → server frames (all carry the narration's `request_id`):

| Frame | Fields | Meaning |
|---|---|---|
| `speak` + `"stream": true` | `request_id` (**required**), optional `text` (first chunk, may be `""`), `tts_backend`, `voice`, `language`, `audio_format` | Open a streamed narration. Supersedes any narration in flight (same rule as `speak`). Voice options are fixed here. |
| `speak_append` | `request_id`, `text` (1..4000 chars, raw markdown delta) | Append text to the open streamed narration. |
| `speak_end` | `request_id` | No more text: the tail is flushed and narrated, then `speech_complete`. |
| `cancel` | (unchanged) | Stops the narration in flight, streamed or not. |

Server → client frames are **unchanged**: `speech_segment` (`index` is narration-wide and
monotonic, `0..n-1`), `speech_complete` (gains an optional additive field `truncated: true`, only
when text over the cap was dropped), `speech_cancelled`, `error` (same codes: `BAD_REQUEST`,
`TTS_UNAVAILABLE`, `TTS_FAILED`). No new server frame type — an existing `SpeakChannel` client
parses every frame of a streamed narration.

Behaviour:

1. **Ordered queue.** A streamed narration owns an incremental segmenter and a FIFO of ready
   sentences. `speak_append` is synchronous for the socket loop (no TTS awaited there), so the
   loop keeps reading frames — `cancel`, `ping` and further appends are never blocked by TTS.
2. **Segmentation over incomplete text** (`SpeechSegmenter`, Module 1). The raw markdown is
   buffered and only **safe prefixes** are finalized.
   - *Pieces.* `split_speech_segments` is refactored (no behaviour change) into
     `_speech_pieces(text)` — flatten with `markdown_to_plain`, split on blank lines and sentence
     ends, 400-char whitespace/hard cut, drop pieces without letters/digits — plus the existing
     count packing. The segmenter uses `_speech_pieces` and **never** count-packs.
   - *Safe cut point.* The end of a blank line, or the whitespace after a sentence terminator
     `[.!?…]`, such that the prefix before it is **inline-closed**: outside an open code fence
     (odd count of ```` ``` ```` lines), not on a pipe-table line, and with no open inline
     construct on the current paragraph — balanced `` ` `` code spans, no `[` / `![` without its
     closing `](…)`, no unclosed `(` of a link target, balanced `**`, `__`, `~~`, and single
     `*`/`_` emphasis markers (a marker counts only when it can open/close emphasis: adjacent to a
     non-space character), no unclosed inline `<tag`. A blank line is always safe outside a fence
     (inline constructs do not span paragraphs). Everything before the last safe cut point goes
     to `_speech_pieces`; the rest stays buffered. Codex's counterexample `[Revenue. ` +
     `Growth](https://example.test)` therefore holds the link until it closes.
   - *Short sentences.* Pieces are emitted through a greedy joiner: a piece shorter than
     `MIN_STREAM_SEGMENT_CHARS = 40` is held and joined (with a space) to the following piece(s)
     until the joined text reaches 40 chars or the next join would pass `MAX_SEGMENT_CHARS`. The
     joiner depends only on the piece sequence, so it keeps G3; flush emits what it holds.
   - *Forced cut (bounded buffer).* When the buffer exceeds `MAX_PENDING_CHARS = 2000` raw chars
     with no safe cut point (an unbalanced stray `*`, a huge fence or table, a run with no
     whitespace), the segmenter cuts anyway, in this order of preference: last safe cut point
     ignoring inline balance (fence/table rule still applied) → last sentence-end whitespace →
     last whitespace → hard cut at `MAX_PENDING_CHARS`. The forced prefix still goes through
     `_speech_pieces`, which applies the existing 400-char hard cut (`agent_speak.py:89-96`), so
     every emitted segment is ≤ `MAX_SEGMENT_CHARS`. A forced cut is the **only** case where G3
     may not hold (it depends on where the 2000-char window fell); it is logged at debug.
   - `stream_speech_segments(text)` (public, pure) = feed the whole text in one chunk + flush; it
     is the reference the parity tests compare against, and what a client reconnect reproduces.
3. **Look-ahead synthesis** (G5). The synthesis **window** is the set of segments whose TTS call
   was started and whose `speech_segment` frame has not been sent yet — running *or completed*.
   A new call starts only while the window holds fewer than `STREAM_SYNTH_LOOKAHEAD = 2`
   segments, i.e. `started - emitted < 2`; frames are sent strictly in index order. A blocked
   head therefore holds at most one completed successor in memory, never an unbounded backlog. The process-wide shared synthesizer is already
   called concurrently by every socket today (`synthesizer.py:186-210`), so concurrent calls on it
   are not a new assumption.
4. **Backpressure and budget.** Text is tiny next to audio; the server bounds what matters:
   total appended text per narration (`MAX_STREAM_CHARS = 20000`), segments per narration
   (`MAX_STREAM_SEGMENTS = 120` — one TTS call each), the synthesis window (2), and frame size
   (`max_msg_size`). When either the char cap or the segment budget is reached, further text is
   dropped (not buffered), the drop is logged once, the narration keeps narrating what it has,
   and `speech_complete` carries `truncated: true`. Worst case per narration is therefore 120
   TTS calls (Codex's `a. ` × 6,666 example: 40-char joining makes it ~500 segments, the budget
   stops it at 120). Frame size
   (`max_msg_size`, `voice_ws.py:60`). Audio frames go out through `ws.send_json`, which awaits
   the transport, so a slow client slows the narration rather than growing server memory past
   the look-ahead.
5. **Cancellation.** `cancel`, a new `speak` (any mode) or the socket closing cancels the
   narration task and its in-flight TTS tasks, emits `speech_cancelled` once, starts no further
   TTS call and never sends a later `speech_segment` for that id. **Guarantee scope:** this stops
   *delivery and scheduling*. A backend whose `synthesize` is cooperative (async HTTP, e.g.
   Gemini) is interrupted by the task cancel; a backend that computes in a worker thread
   (Supertonic, `asyncio.to_thread`, `supertonic_backend.py:215`) finishes the call already in
   that thread and its result is discarded — at most `STREAM_SYNTH_LOOKAHEAD` such orphaned calls
   per cancelled narration. The `request_id` joins a small "recently closed" set (16 ids); a
   late `speak_append`/`speak_end` for it (client race after `cancel`) is ignored silently.
   `speak_append`/`speak_end` for any other unknown `request_id`, or for a non-stream narration,
   → `error BAD_REQUEST field=request_id`.
6. **Errors (both paths, G7).** A TTS failure — in a streamed narration or in a legacy `speak`
   (`_narrate`, rev 0.3) — sends a per-request `error` frame with today's **codes**
   and **fixed messages** — never `str(exc)` (today the legacy path sends `str(exc)` for
   `RuntimeError`/`ValueError`/`VoiceBackendUnavailable`, `speak_ws.py:146-149`, and Polly wraps its
   provider text in a `RuntimeError`, `polly_backend.py:157-159`):
   `VoiceOptionError` → `BAD_REQUEST` with its own validated message/`field`/`valid` (server-built,
   no provider text); `ImportError`/`VoiceBackendUnavailable` → `TTS_UNAVAILABLE`
   "Narration is not available."; anything else → `TTS_FAILED` "Narration failed.". Logs carry
   the exception type and `request_id` only. It then cancels the remaining
   look-ahead, closes the narration (its id goes to "recently closed"). Validation errors on
   `speak_append` (`text` missing/too long) → `error BAD_REQUEST field=text` **without** closing
   the narration (the client may continue). A stream that ends with no speakable content →
   the same `BAD_REQUEST field=text "Text contains no speakable content."` as today.
7. **Idle timeout.** Intake activity is tracked with a monotonic `last_intake` (`loop.time()`),
   refreshed by every accepted `speak_append` (even one that completes no sentence) and by the
   open frame. A per-narration watchdog (`loop.call_later`, rescheduled on activity — not the
   consumer's read) fires when `loop.time() - last_intake >= STREAM_IDLE_TIMEOUT_S = 180` s and
   calls `intake.end()` — exactly as `speak_end`: narrate what was received, then
   `speech_complete`. It fires even while synthesis or the transport is blocked; the watchdog is
   cancelled when the narration ends or is cancelled. Tools that run mid-answer (pokemon_analyst queries before and
   sometimes between paragraphs) stay well below that; clients should open the stream on the
   **first text chunk**, not when the question is sent (tools-before-text then costs nothing).
8. **`stream` key on `speak`.** `stream: true` → streamed open (validated as `SpeakStreamOpen`
   after removing `stream`). `stream: false` is **accepted and stripped**, then today's
   `_parse_speak` path runs unchanged (so an explicit `false` behaves like an absent key).
   Absent → today's path byte-for-byte. Any non-boolean → `error BAD_REQUEST field=stream`.

Client recipe (for spec 6): on the first non-empty text chunk of a turn → `speak{stream:true,
request_id, text: chunk}`; each later chunk → `speak_append`; on the stream's `done` →
`speak_end`; user Stop / new question / unmount → `cancel`.

### Alternatives considered

**Option B — combined socket (server runs `ask_stream` and narrates).** E.g. a `speak: true`
flag on `/bots/{bot_id}/stream/ws` or a new `/ws/talk/{agent}` that streams text frames and
`speech_segment` frames on one socket.

| Criterion | A: append mode on `/ws/speak` (recommended) | B: combined socket |
|---|---|---|
| Fit with the svelte widget | The widget already streams through AgentTalk `POST /api/v1/agents/chat/{agent}` with `stream: true` (`stream.ts:259-296`); session_id, history, widget data/context, `output_format: 'json'`, suggestions trailer all stay as they are. | The text path moves to another endpoint: `/bots/{id}/stream/ws` accepts only `_STREAM_BODY_KEYS` (`stream.py:52-76`) — no `data`, `output_format`, `suggestions_trailer`, structured outputs AgentTalk handles (`agent.py:2566-2629`). Re-implementing AgentTalk's turn semantics on a socket is a large, risky change. |
| Cancellation | Already concurrent: narration runs as a task, the loop keeps reading frames (`speak_ws.py:36-63`). | The stream WS runs `ask_stream` inline inside the message loop (`stream.py:977`, called from `:653`), so it cannot even receive a `cancel` mid-answer — would need a loop refactor first. |
| Auth / PBAC / rate limit | Reuses `AuthenticatedVoiceWS` (JWT subprotocol, session watcher, PBAC, close codes) unchanged. | Two auth stacks to reconcile (stream WS pre-auth middleware + AgentTalk rate limit vs voice WS base). |
| Coupling | Text and voice independent: voice off / TTS down never affects the text answer; FEAT-1102's controls (autoplay, pause/stop, history never plays) stay client decisions. | TTS pace and failures live inside the answer stream; needs an internal decoupling queue anyway (as `AvatarTurnSpeaker` does, `speaker.py:17-23`). |
| Latency | One extra client→server hop per chunk (same host, already-open socket): milliseconds, negligible next to 3-7 s TTS. | Saves that hop; no material gain. |
| Bytes | Answer text uploaded once more (≤ 20 kB per answer). | Not uploaded. |
| Prior art | — | `AgentTalk` already narrates streamed replies server-side for avatar sessions (`agent.py:3671`, `:3724`) — but only bound to a LiveAvatar session, not to a browser audio channel. |

Option B would only win if text and audio had to be produced by one server process for a client
that cannot hold two connections; that is not our case. **A is recommended.**

**Option A' — `speak_append` opens implicitly (no `stream: true`).** Rejected: the voice options
need a home, and a typo'd `request_id` would silently open a second narration.

### Component Diagram
```
svelte widget ──POST /api/v1/agents/chat/{agent} stream:true──▶ AgentTalk ──▶ bot.ask_stream   (unchanged)
      │  text chunks
      └──WS /ws/speak/{agent}: speak{stream:true} · speak_append* · speak_end · cancel
                     │
              SpeakWSHandler.serve (loop never awaits TTS)
                     │ append()/end()            ┌─ resolve_tts_config (existing)
                     ▼                           │
              _StreamedNarration ── SpeechSegmenter ──▶ _speech_pieces (extracted from split_speech_segments)
                     │ ready sentences (FIFO)
                     ▼
              _narrate_stream task ── ≤2 concurrent ──▶ VoiceSynthesizer.synthesize (existing)
                     │ in order
                     ▼
              speech_segment* → speech_complete | speech_cancelled | error
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `SpeakWSHandler.serve` (`speak_ws.py:28`) | modifies | dispatch `speak{stream}`, `speak_append`, `speak_end`; track the running narration's stream state |
| `SpeakWSHandler._stop` (`speak_ws.py:96`) | uses | unchanged; cancels streamed narrations too |
| `split_speech_segments` (`agent_speak.py:80`) | modifies (no behaviour change) | its piece loop is extracted as `_speech_pieces`, which the segmenter calls for all flattening/splitting |
| `resolve_tts_config` (`agent_speak.py:116`) | uses | voice options of the opening frame |
| `_duration_ms`, `SpeechSegment` (`agent_speak.py:151`, `:62`) | uses | build each segment exactly like `synthesize_segments` |
| `get_shared_synthesizer` / `VoiceSynthesizer` (`parrot/voice/tts/synthesizer.py:186`, `:23`) | uses | lazy import, same as `synthesize_segments` |
| `AuthenticatedVoiceWS.send_error` / `_send_frame` (`voice_ws.py:188`, `:199`) | uses | unchanged |

### Data Models
```python
# parrot/handlers/speak_ws.py — frame models (WS only; HTTP SpeakRequest untouched)
class SpeakStreamOpen(SpeakRequest):          # SpeakRequest verified: agent_speak.py:42
    """`speak` frame with stream=true: text optional (first chunk)."""
    text: str = Field(default="", max_length=MAX_SPEAK_CHARS)

class SpeakAppend(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_APPEND_CHARS)   # 4000
```

### New Public Interfaces
None beyond the frame protocol and `SpeechSegmenter` (Module 1).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: `SpeechSegmenter` (incremental cut points) | R7 | `split_speech_segments` — verified `agent_speak.py:80`; `MAX_SEGMENT_CHARS` `:34`. `SpeakableFlattener` (`liveavatar/speakable.py:87`) exists but is NOT reused: it drops code/tables (legacy narration reads them, `outputs/formats/text.py` `markdown_to_plain`), splits only on `.!?` (legacy also `…` + blank lines, `agent_speak.py:37-38`), emits a buffer-final `"13."` before `"5 %"` arrives, has no length bound, and lives in the optional `liveavatar` package — reusing it would break G3. Does NOT Exist: an incremental wrapper over `split_speech_segments` (query: `grep -rn "def feed" packages/*/src --include=*.py`) | G2, G3, AC2-AC4 | 1 extracted function, 1 reference function, 1 class (safe cut points, joiner, forced cut) | ~110 |
| M2: streamed narration on `/ws/speak` | R7 | `SpeakWSHandler.serve/_stop/_parse_speak` `speak_ws.py:28,96,69`; `resolve_tts_config` `agent_speak.py:116`; `_duration_ms`/`SpeechSegment` `:151,:62`; `get_shared_synthesizer` `synthesizer.py:186`. Does NOT Exist: `speak_append`/`speak_end` frames (query: `grep -rn "speak_append\|speak_end" packages/*/src` → empty) | G1, G4, G5, G6, G7, AC1, AC5-AC14 | 2 frame models, 1 narration helper (budget, watchdog), 1 narrate coroutine (window, fixed errors), serve dispatch | ~180 |
| M3: docs page update | R6 | `wiki/server/frontend/voice-stt-tts-endpoints.md` | §10 | one section | — |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 2 · deferred 2 · est. new LOC ~290

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | cut-point rule (§2 Overview 2), parity property, constants, skeleton below | — |
| M2 | yes | frame table, error codes/fields, constants, cancellation + "recently closed" rule, look-ahead 2, idle 180 s, skeleton below | — |
| M3 | yes | document the frame table + client recipe | — |

### Module 1: `SpeechSegmenter`
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py`
- **Responsibility**: turn raw markdown arriving in arbitrary chunks into the exact segment list
  `stream_speech_segments` produces for the whole text (same flattening and sentence rules as
  `split_speech_segments`, no count packing, short sentences joined).
- **Depends on**: existing `split_speech_segments`.
- **Interface Skeleton**:
  ```python
  # agent_speak.py  (modifies split_speech_segments, verified agent_speak.py:80-102)
  MIN_STREAM_SEGMENT_CHARS: int = 40
  MAX_PENDING_CHARS: int = 2000

  def _speech_pieces(text: str) -> List[str]:
      """The unpacked pieces of ``split_speech_segments`` (agent_speak.py:85-101, extracted as is).
      ``split_speech_segments`` becomes ``_pack_segments(p) if len(p) > _MAX_SEGMENTS else p`` over it —
      output unchanged for every input (existing tests are the proof)."""

  def stream_speech_segments(text: str) -> List[str]:
      """Reference segmentation of streamed mode: ``SpeechSegmenter().feed(text) + flush()``."""

  class SpeechSegmenter:
      """Incremental, chunking-independent segmentation for text that arrives in chunks.

      ``feed`` buffers raw markdown and returns the segments that became final: everything up to the
      last *safe* cut point (§2.2: end of a blank line, or whitespace after ``[.!?…]``, outside an
      open fence, not on a pipe-table line, with no open inline construct — code span, link/image,
      link target, emphasis, inline tag) goes through ``_speech_pieces`` and the greedy short-piece
      joiner (``MIN_STREAM_SEGMENT_CHARS``, never past ``MAX_SEGMENT_CHARS``). No count packing.
      Past ``MAX_PENDING_CHARS`` with no safe cut point it force-cuts (preference: cut point ignoring
      inline balance → sentence-end whitespace → whitespace → hard cut at ``MAX_PENDING_CHARS``);
      that is the only case where chunking-independence may not hold. ``flush`` emits the rest
      (held short piece included). Invariant: without a forced cut, any chunking of ``text``
      followed by ``flush`` yields exactly ``stream_speech_segments(text)``; every segment is
      ≤ ``MAX_SEGMENT_CHARS``. Pure, synchronous, one instance per narration.
      """

      def feed(self, chunk: str) -> List[str]:
          """Append ``chunk`` and return the newly final segments (possibly empty)."""

      def flush(self) -> List[str]:
          """Return the segments of the remaining buffer and reset it."""
  ```

### Module 2: Streamed narration on `/ws/speak`
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py`
- **Responsibility**: frame dispatch, per-narration text intake, ordered look-ahead synthesis,
  cancellation, limits, idle timeout, errors.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # speak_ws.py  (modifies speak_ws.py:28-153)
  MAX_APPEND_CHARS: int = 4000
  MAX_STREAM_CHARS: int = 20000
  MAX_STREAM_SEGMENTS: int = 120
  STREAM_SYNTH_LOOKAHEAD: int = 2
  STREAM_IDLE_TIMEOUT_S: float = 180.0
  _RECENTLY_CLOSED: int = 16

  class SpeakStreamOpen(SpeakRequest):  # verified: agent_speak.py:42
      """``speak`` frame with ``stream: true``; ``text`` is an optional first chunk."""

  class SpeakAppend(BaseModel):
      """``speak_append`` body (minus type/request_id): ``text`` 1..MAX_APPEND_CHARS."""

  class _StreamedNarration:
      """Text intake of one streamed narration: a SpeechSegmenter, a FIFO of ready segments,
      the accepted-char and produced-segment counts (text past MAX_STREAM_CHARS, and segments past
      MAX_STREAM_SEGMENTS, are dropped and remembered as ``truncated``), the monotonic
      ``last_intake`` time with its idle watchdog (``loop.call_later``, independent of reads) and
      an ended flag. ``append``/``end`` never await TTS."""

      def append(self, text: str) -> None:
          """Feed text; queue newly final segments; wake the narrator."""

      def end(self) -> None:
          """Flush the segmenter into the queue and mark the intake closed."""

      async def next_text(self) -> Optional[str]:
          """Next ready segment; ``None`` once ended and drained (the watchdog may have ended it)."""

      def close(self) -> None:
          """Cancel the idle watchdog (narration finished or cancelled)."""

  class SpeakWSHandler(AuthenticatedVoiceWS):  # verified: speak_ws.py:23
      async def serve(self, ctx: VoiceWSContext) -> None:  # verified: speak_ws.py:28
          """Adds ``speak`` with ``stream: true`` (requires request_id), ``speak_append`` and
          ``speak_end``. A ``speak`` frame whose ``stream`` is ``true`` is validated as ``SpeakStreamOpen`` after
          removing ``stream``; ``stream: false`` is stripped and, like an absent key, takes today's
          ``_parse_speak`` path unchanged; a non-boolean ``stream`` → ``BAD_REQUEST field=stream``. A late append/end for a recently closed id is ignored; any other unknown
          or non-stream id → ``error BAD_REQUEST field=request_id``. Legacy frames unchanged."""

      async def _narrate_stream(
          self, ctx: VoiceWSContext, request_id: str, speak: SpeakStreamOpen, intake: _StreamedNarration
      ) -> None:
          """Synthesize ``intake`` segments keeping ``started - emitted < STREAM_SYNTH_LOOKAHEAD``
          (the window counts completed-but-unsent results), sending ``speech_segment`` frames in
          index order, then ``speech_complete`` (``truncated: true`` when text or segments were
          dropped). Cancellation cancels the TTS tasks, schedules nothing more, sends no later
          segment and sends ``speech_cancelled`` (thread-backed calls may finish; results dropped).
          Errors use today's codes with fixed messages (§2.6) — ``str(exc)`` of a TTS error is never
          sent or logged; ephemeral synthesizers are closed."""
  ```

### Module 3: Documentation
- **Path**: `wiki/server/frontend/voice-stt-tts-endpoints.md`
- **Responsibility**: add "Streamed narration (append mode)" with the frame table, limits,
  error rules and the client recipe; note that the legacy `speak` is unchanged.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_segmenter_parity_any_chunking` | M1 | For a fixture set (plain prose, `…`, blank lines, bullets, **bold**, links, inline code, a fenced block containing `. `, a pipe table with `3.5`, a > 400-char sentence), feeding char-by-char, word-by-word and in random chunks then `flush()` equals `stream_speech_segments(full)` |
| `test_segmenter_inline_spans_sentence_boundary` | M1 | adversarial fixtures — `[Revenue. Growth](https://example.test)`, `![Chart. Q3](x.png)`, `**Total. Up** 5%`, `` `a. b` ``, `<span>A. B</span>`, `_x. y_` — split at every char boundary: result equals `stream_speech_segments(full)` and no segment contains `[`, `](`, `**` left over from a half-flattened construct |
| `test_segmenter_reference_matches_legacy_flattening` | M1 | for fixtures with ≥ 40-char sentences and ≤ 60 pieces, `stream_speech_segments(t) == split_speech_segments(t)` |
| `test_segmenter_no_count_packing` | M1 | `"Alpha beta gamma delta epsilon zeta eta. " * 70` fed sentence-by-sentence and in one chunk → same 70 segments (the legacy splitter would pack) |
| `test_segmenter_joins_short_sentences` | M1 | `"a. " * 30` → segments ≥ 40 chars (except the last), identical for any chunking |
| `test_split_speech_segments_unchanged` | M1 | existing `test_agent_speak.py` passes unchanged after the `_speech_pieces` extraction |
| `test_segmenter_holds_incomplete_sentence` | M1 | `feed("Visits rose 13.")` returns `[]` (no whitespace after terminator yet); `feed("5 % today. Next")` returns `["Visits rose 13.5 % today."]` |
| `test_segmenter_open_fence_not_cut` | M1 | no segment is emitted from inside an unclosed ```` ``` ```` until it closes |
| `test_segmenter_bounds_long_buffer` | M1 | `"x" * 2500` (no whitespace) and a 2500-char paragraph with a stray unbalanced `*` both emit segments ≤ `MAX_SEGMENT_CHARS` **before** `flush` (forced cut; hard cut when no whitespace); nothing inside an open fence is cut before 2000 chars |
| `test_speak_ws_stream_happy_path` | M2 | `speak{stream:true}` + 3 appends + `speak_end` → ordered `speech_segment` indices 0..n-1, then `speech_complete{segments:n}` |
| `test_speak_ws_stream_first_segment_before_end` | M2 | a `speech_segment` for sentence 1 arrives before `speak_end` is sent |
| `test_speak_ws_stream_lookahead_order` | M2 | with sentence 1 blocked in the fake TTS and sentence 2 free, at most 2 synth calls start and frames still arrive 0, 1, 2 |
| `test_speak_ws_stream_window_counts_completed` | M2 | head blocked, 10 fast successors queued: while the head is blocked exactly 2 synth calls have started (1 completed, retained) — no third call until the head's frame is sent |
| `test_speak_ws_stream_segment_budget` | M2 | `MAX_STREAM_SEGMENTS` patched to 3: 6 sentences → 3 segments, `speech_complete{segments:3, truncated:true}`, 3 synth calls |
| `test_speak_ws_stream_cancel_thread_backend` | M2 | a fake backend whose `synthesize` runs `asyncio.to_thread` on a `threading.Event` wait: `cancel` → `speech_cancelled` at once, no later `speech_segment` after the event is set, and a following `speak` narrates normally |
| `test_speak_ws_stream_false_is_legacy` | M2 | `speak{stream:false,text}` narrates exactly like `speak{text}`; `speak{stream:"yes"}` → `BAD_REQUEST field=stream` |
| `test_speak_ws_stream_cancel_and_late_append` | M2 | `cancel` mid-stream → one `speech_cancelled`, blocked TTS cancelled, no more segments; a later `speak_append` with the same id gets no frame (idle check via ping) |
| `test_speak_ws_stream_superseded_by_speak` | M2 | a legacy `speak` during a streamed narration cancels it (`speech_cancelled`) and narrates normally |
| `test_speak_ws_append_unknown_id` | M2 | `speak_append` for an unknown id and for a running non-stream narration → `error BAD_REQUEST field=request_id` |
| `test_speak_ws_stream_requires_request_id` | M2 | `speak{stream:true}` without `request_id` → `error BAD_REQUEST field=request_id` |
| `test_speak_ws_append_validation_keeps_stream` | M2 | an over-long `speak_append` → `error BAD_REQUEST field=text`; following appends still narrate |
| `test_speak_ws_stream_cap_truncates` | M2 | text beyond `MAX_STREAM_CHARS` is not narrated; `speech_complete.truncated is True` |
| `test_speak_ws_stream_tts_error` | M2 | provider error on sentence 2 → `error TTS_FAILED` with generic message (provider text absent), no later segments, later appends ignored |
| `test_speak_ws_legacy_error_sanitized` | M2 | legacy `speak` (no `stream`): the fake backend raises `RuntimeError("Amazon Polly synthesis failed (X): SECRET")`, `ValueError("SECRET")`, `VoiceBackendUnavailable("SECRET")` → `TTS_FAILED "Narration failed."` / `TTS_UNAVAILABLE "Narration is not available."`; `SECRET` in no frame and no log record; a `VoiceOptionError` still carries its message, `field` and `valid` |
| `test_speak_ws_stream_error_sanitized` | M2 | the fake backend raises `RuntimeError("Amazon Polly synthesis failed (X): SECRET")`, `ValueError("SECRET")` and `VoiceBackendUnavailable("SECRET")` in turn → frames carry `TTS_FAILED "Narration failed."` / `TTS_UNAVAILABLE "Narration is not available."`; `SECRET` appears in no frame and no log record (caplog) |
| `test_speak_ws_stream_idle_timeout` | M2 | with the timeout patched to ~0.05 s, a stream without `speak_end` completes with `speech_complete` |
| `test_speak_ws_stream_idle_activity_without_sentence` | M2 | timeout ~0.1 s; appends of `"word "` every 0.03 s for 0.5 s (no sentence end) do not time out; then silence → completes |
| `test_speak_ws_stream_idle_while_synth_blocked` | M2 | head synthesis blocked past the timeout: the watchdog ends the intake; after release the received text is narrated and `speech_complete` arrives, no `error` |
| `test_speak_ws_stream_empty` | M2 | `speak{stream:true,text:""}` + `speak_end` → `error BAD_REQUEST field=text` |

### Integration Tests
| Test | Description |
|---|---|
| existing `test_speak_ws_streams_in_order`, `test_speak_ws_supersede_and_cancel`, `test_ws_end_to_end` (`tests/handlers/test_speak_ws.py:101,114,153`) | must pass unchanged — legacy compatibility (G6) |
| existing `tests/handlers/test_agent_speak.py` | must pass unchanged — HTTP path and `split_speech_segments` output unchanged (only refactored over `_speech_pieces`) |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_speak_ws.py
- packages/ai-parrot-server/tests/handlers/test_agent_speak.py
markers: none

### Test Data / Fixtures
Reuse the fake lazy TTS stack fixture `tts` and the `ws` client fixture in
`tests/handlers/test_speak_ws.py:23-87` (sentences starting with `Bloquea` wait on `release`,
`Falla` raises a provider error). Add a counter of concurrent `synthesize` calls to the fake for
the look-ahead test.

---

## 5. Acceptance Criteria

- [ ] **AC1** `speak` with `stream: true` opens a streamed narration; `speak_append` adds text;
      `speak_end` finishes it with `speech_complete{segments: n}` after segments `0..n-1` in order.
- [ ] **AC2** The first `speech_segment` is sent as soon as sentence 1 is complete and
      synthesized, before `speak_end` arrives.
- [ ] **AC3** Streamed segmentation is chunking-independent: any chunking equals
      `stream_speech_segments(full_text)` (texts and indices), including inline Markdown that
      spans a sentence boundary and answers of more than 60 sentences; it equals
      `split_speech_segments` on ≤ 60-piece texts whose sentences are ≥ 40 chars. Only a forced
      cut (buffer > 2000 chars with no safe cut point) is exempt.
- [ ] **AC4** No segment is cut inside an open code fence or a pipe-table line, or between a
      terminator and the text that follows it in the same chunk boundary (`13.` + `5`).
- [ ] **AC5** At most `STREAM_SYNTH_LOOKAHEAD` (2) segments are started-but-not-emitted per
      narration (completed results included); frames remain in index order; at most
      `MAX_STREAM_SEGMENTS` (120) TTS calls per narration, the rest reported as `truncated`.
- [ ] **AC6** `cancel`, a new `speak` (any mode) or socket close stops a streamed narration:
      exactly one `speech_cancelled`, TTS tasks cancelled, no new TTS call scheduled, no later
      `speech_segment` for that id, buffered text never synthesized. Thread-backed calls already
      computing may finish; their results are discarded.
- [ ] **AC7** Late `speak_append`/`speak_end` for a recently closed id produce no frame; for any
      other unknown or non-stream id → `error BAD_REQUEST field=request_id`.
- [ ] **AC8** Text beyond `MAX_STREAM_CHARS` (or past the segment budget) is dropped and reported as `truncated: true` on
      `speech_complete`; `speak_append.text` > `MAX_APPEND_CHARS` → `BAD_REQUEST field=text` and
      the narration continues.
- [ ] **AC9** TTS failures in a streamed narration use the legacy **codes** (`TTS_UNAVAILABLE`,
      `TTS_FAILED`, `BAD_REQUEST` for `VoiceOptionError`) with **fixed** messages; `str(exc)` of a
      TTS/provider error (`RuntimeError`, `ValueError`, `VoiceBackendUnavailable`, others) is never
      sent to the client or logged — tested with provider-derived `RuntimeError`/`ValueError`.
- [ ] **AC10** A streamed narration with no accepted intake for `STREAM_IDLE_TIMEOUT_S` behaves as
      `speak_end`; appends that complete no sentence count as activity; the timeout fires even
      while synthesis is blocked.
- [ ] **AC13** `speak` with `stream: false` behaves exactly as without `stream`; a non-boolean
      `stream` → `BAD_REQUEST field=stream`.
- [ ] **AC11** Legacy compatibility: existing `test_speak_ws.py` and `test_agent_speak.py` pass
      unchanged; a `speak` frame without `stream` behaves byte-for-byte as before **except** the
      `message` of `TTS_UNAVAILABLE` / `TTS_FAILED` error frames, now fixed (G6, AC14); HTTP
      `POST /api/v1/agents/speak` still rejects a `stream` key (extra=forbid).
- [ ] **AC14** (G7) Legacy `speak`: `RuntimeError` / `ValueError` (e.g. Polly's wrapped provider
      error) → `TTS_FAILED "Narration failed."`; `ImportError` / `VoiceBackendUnavailable` →
      `TTS_UNAVAILABLE "Narration is not available."`; `VoiceOptionError` unchanged (server-built
      message with `field`/`valid`); the exception text appears in no frame and no log record.
- [ ] **AC12** No new server frame type; `speech_complete.truncated` is the only added field and
      only present when true.
- [ ] Documentation page in §10 updated (`parrot sdd techwiki check`).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7.
- [ ] `ruff check` clean on the touched files.

---

## 6. Codebase Contract

Verified against: `060870a9d9` (origin/dev).

### Verified Imports
```python
from .agent_speak import SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments  # speak_ws.py:18
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError   # speak_ws.py:19
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext            # speak_ws.py:20
from pydantic import BaseModel, ConfigDict, Field, ValidationError   # agent_speak.py:22 (speak_ws.py:16 imports ValidationError)
# lazy, inside the narration (as agent_speak.py:169 does):
from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer  # synthesizer.py:23,186
```
New names M2 imports from M1/agent_speak: `SpeechSegmenter`, `SpeechSegment`, `_duration_ms`,
`MAX_SPEAK_CHARS` (`agent_speak.py:33`).

### Existing Class Signatures
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_speak.py
MAX_SPEAK_CHARS: int = 5000                                  # line 33
MAX_SEGMENT_CHARS: int = 400                                 # line 34
_MAX_SEGMENTS: int = 60                                      # line 36
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")             # line 37
_BLANK_LINE_RE = re.compile(r"\n\s*\n")                      # line 38
class SpeakRequest(BaseModel):                               # line 42 — extra="forbid" (45), text min 1 max 5000 (47)
class SpeechSegment(BaseModel):                              # line 62 — index, text, audio_base64, audio_format, duration_ms
def split_speech_segments(text: str) -> List[str]:           # line 80
def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple["TTSConfig", bool]:  # line 116
def _duration_ms(audio: bytes, mime_format: str, duration_s: Optional[float]) -> Optional[int]:  # line 151
async def synthesize_segments(texts, config, *, shared: bool, language=None) -> AsyncIterator[SpeechSegment]:  # line 165

# packages/ai-parrot-server/src/parrot/handlers/speak_ws.py
class SpeakWSHandler(AuthenticatedVoiceWS):                  # line 23
    async def serve(self, ctx: VoiceWSContext) -> None:      # line 28 — running: Optional[Tuple[str, asyncio.Task]] (34)
    async def _parse_speak(self, ctx, data) -> Tuple[str, Optional[SpeakRequest]]:  # line 69 — request_id[:64] or uuid (79-80)
    async def _stop(self, running) -> None:                  # line 96
    async def _narrate(self, ctx, request_id: str, speak: SpeakRequest) -> None:  # line 108 — error map 137-153

# packages/ai-parrot-server/src/parrot/handlers/voice_ws.py
class VoiceWSContext(BaseModel): ws, user, agent, agent_id, session_id   # line 38
class AuthenticatedVoiceWS:                                  # line 50 — max_msg_size 4 MiB (60)
    async def send_error(self, ws, code: str, message: str, **extra) -> None:  # line 188
    async def _send_frame(self, ws, payload: Dict[str, Any]) -> bool:          # line 199

# packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py
class VoiceSynthesizer:                                      # line 23 — synthesize(text, *, language) 124; close() 169
async def get_shared_synthesizer(config: TTSConfig) -> VoiceSynthesizer:  # line 186 (process-wide, shared by all sockets)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `SpeechSegmenter` | `_speech_pieces` (extracted from `split_speech_segments`) | call per final prefix / flush | `agent_speak.py:80-101` |
| `_narrate_stream` | `resolve_tts_config`, `get_shared_synthesizer`/`VoiceSynthesizer`, `_duration_ms`, `SpeechSegment` | same sequence as `synthesize_segments` | `agent_speak.py:116,165-187` |
| `serve` dispatch | `_stop`, `send_error`, `_send_frame` | method calls | `speak_ws.py:96`, `voice_ws.py:188,199` |
| route | unchanged `app.router.add_get("/ws/speak/{agent_id}", SpeakWSHandler().handle)` | — | `manager/manager.py:2265` |

### Does NOT Exist (Anti-Hallucination)
- ~~`speak_append` / `speak_end` frames, `stream` field on `speak`~~ — `grep -rn "speak_append\|speak_end" packages/*/src` → empty.
- ~~an incremental wrapper of `split_speech_segments`~~ — only `SpeakableFlattener.feed` (`liveavatar/speakable.py:108`) and `StreamingGuardrail.feed` (`bots/guardrails/streaming.py:25`) exist; neither is it.
- ~~cancel support on `/bots/{bot_id}/stream/ws`~~ — `ask_stream` is awaited inline in the message loop (`stream.py:977`).
- ~~`SpeakRequest.stream`~~ — not a field; HTTP must keep rejecting it.
- ~~a `speech_backlog` / flow-control frame~~ — not part of this design.
- ~~`_speech_pieces`, `stream_speech_segments`, `MIN_STREAM_SEGMENT_CHARS`, `MAX_PENDING_CHARS`, `MAX_STREAM_SEGMENTS`~~ — new in M1/M2 (`grep -rn "_speech_pieces\|stream_speech_segments" packages/*/src` → empty).
- ~~a per-user/tenant TTS budget on the voice sockets~~ — `voice_ws.py:77` (`handle`) authenticates and resolves the agent only.

### Edit Sites (Blueprint Anchors)

Verified against: `060870a9d9`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` | MODIFY | `def split_speech_segments(text: str) -> List[str]:` (extract `_speech_pieces`) | `agent_speak.py:80` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` | MODIFY | `def _pack_segments(pieces: Sequence[str]) -> List[str]:` (insert `SpeechSegmenter`, `stream_speech_segments` before it) | `agent_speak.py:105` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `                elif frame_type == "speak":` | `speak_ws.py:55` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `        running: Optional[Tuple[str, asyncio.Task]] = None` | `speak_ws.py:34` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:` (add `_narrate_stream` after `_narrate`) | `speak_ws.py:108` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `            await self.send_error(ctx.ws, "TTS_UNAVAILABLE", str(exc), request_id=request_id)` (fixed message, Q6) | `speak_ws.py:146` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | `            await self.send_error(ctx.ws, "TTS_FAILED", str(exc), request_id=request_id)` (fixed message, Q6) | `speak_ws.py:149` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | MODIFY | `async def test_ws_end_to_end(tts: SimpleNamespace, ws: Any) -> None:` (append tests after) | `test_speak_ws.py:153` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` | MODIFY | `def test_split_speech_segments_bounds_the_number_of_tts_calls() -> None:` (segmenter tests after) | `test_agent_speak.py:168` | 1 |
| `wiki/server/frontend/voice-stt-tts-endpoints.md` | MODIFY | `## Configuration & Parameters` (add a section before) | `voice-stt-tts-endpoints.md:26` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Follow `_narrate` for the error **codes**, logging (type only, never message text —
  `speak_ws.py:150-153`) and `speech_cancelled` on `CancelledError` followed by re-raise.
- Cancelling uses `asyncio.wait([task])`, never `await task` (`speak_ws.py:104-106`).
- After creating a narration task, keep the `await asyncio.sleep(0)` so a cancel before its first
  step still emits `speech_cancelled` (`speak_ws.py:61-63`).
- Look-ahead: an ordered deque of `asyncio.Task`s for `synthesizer.synthesize`; start the next only
  while `len(deque) < STREAM_SYNTH_LOOKAHEAD`, where an entry leaves the deque only when its
  `speech_segment` frame has been sent (so completed results count); await the head; on any exit
  cancel the rest and `asyncio.wait` them. Close the synthesizer only when ephemeral
  (`agent_speak.py:184-187`).
- Error messages are module constants (`_MSG_UNAVAILABLE`, `_MSG_FAILED`) used by **both**
  `_narrate` and `_narrate_stream`: replace `_narrate`'s `str(exc)` at `speak_ws.py:146` and `:149`
  (the `VoiceOptionError` branch at `:142` keeps its server-built message). Best done as one shared
  error-mapping helper so the two paths cannot drift.
- Constants live at module level in `speak_ws.py` (tests monkeypatch `STREAM_IDLE_TIMEOUT_S`).

### Known Risks / Gotchas
- **Preamble text before tools.** Some models write a line ("Let me check the visits…") before a
  tool call; the client tees it and it will be narrated. Acceptable (it is part of the answer);
  spec 6 may choose to skip text before the first tool event.
- **Chunk-boundary decimals/abbreviations.** `13.` + `5` is safe (cut needs whitespace after the
  terminator). `e.g. ` splits exactly as the legacy splitter does — parity, not improvement.
- **No count packing in streamed mode.** Count packing would make boundaries depend on chunking
  (G3). TTS calls are bounded instead by the 40-char joiner and `MAX_STREAM_SEGMENTS = 120` per
  narration; typical answers 5-20 calls. No cross-narration quota (Deferred, §1).
- **Thread-backed TTS keeps computing after cancel** (Supertonic). Repeated supersedes on one
  socket can leave up to 2 orphaned thread computations per superseded narration running in the
  default executor; delivery is never affected. Acceptable for the local backend; revisit if
  Supertonic is used with streamed voice under load.
- **Legacy error text — fixed here (Q6).** A client that displayed `message` would now show the
  fixed text instead of the provider's; FEAT-1102 shows its own "Audio unavailable" and never reads
  it. The HTTP `POST /api/v1/agents/speak` still returns `str(exc)` for
  `ValueError` (400, `agent_speak.py:231`), `VoiceBackendUnavailable` (503, `:234`) and
  `RuntimeError` (502, `:237`) — same leak, out of this socket's scope; tracked as ledger `issue:45990f2314d7` (§8 Q7).
- **Gemini TTS concurrency.** Look-ahead doubles peak concurrent TTS calls per user. The shared
  synthesizer is already used concurrently by all sockets; quota impact is the open item §8 Q2.
- **Reconnect.** `SpeakChannel` (navigator-svelte `speak-channel.svelte.ts:196-209`) re-sends the
  active `speak` after a reconnect; a streamed narration cannot be replayed by re-sending its open
  frame (the appends are gone). A client may re-open it on the new socket with all text appended
  so far (in frames of ≤ 4000 chars) — G3 makes the indices identical, so a client that drops
  indices it already played resumes without repeats (forced cuts excepted). Server keeps no state
  across sockets.
- **Idle timeout vs. long mid-answer tools.** If a tool between paragraphs exceeds 180 s, the
  narration completes early and the late text is ignored (recently closed). Rare; §8 Q1.
- **Message order.** WebSocket frames on one socket are ordered; `speak_append` after
  `speak{stream}` with the same id is therefore always processed after the open.

### External Dependencies
None.

## Consequences

<!-- decision-audit: input_digest=sha256:8ed828fa7d9b66fb663c4cee1e8984343701bee6b35c09e30385f386e0f50aab evaluation_digest=sha256:95bd8bf4c85f4bc6dcd23b65dbcbf59cf2df86ffe8f8310292293ffd62c42e39 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/juanfran1512/Documents/navigator/.sdd-clones/ap-speak-stream-spec/sdd/specs/speak-ws-append-mode.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: narration, streaming, tts, voice, websocket
- Targets resolved: 0/0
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
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "narration",
      "streaming",
      "tts",
      "voice",
      "websocket"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/juanfran1512/Documents/navigator/.sdd-clones/ap-speak-stream-spec/sdd/specs/speak-ws-append-mode.spec.md"
    }
  ],
  "evaluation_digest": "sha256:95bd8bf4c85f4bc6dcd23b65dbcbf59cf2df86ffe8f8310292293ffd62c42e39",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:8ed828fa7d9b66fb663c4cee1e8984343701bee6b35c09e30385f386e0f50aab",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** Idle timeout value: 180 s treats a silent stream as ended. Recommendation: keep 180 s
      (above pokemon_analyst's observed tool time); revisit with spec-6 telemetry. — *Owner: Jesús Lara* — *Resolved by Juan (2026-12-08): approved as recommended (180 s).*
- [x] **Q2** Look-ahead 2 doubles peak Gemini TTS concurrency per active narration. Is the TTS
      quota OK with that? Recommendation: yes, keep 2 (one sentence playing + one ready);
      lower to 1 via the constant if quota alarms. — *Owner: Jesús Lara* — *Resolved by Juan (2026-12-08): approved as recommended (look-ahead 2).*
- [x] **Q3** Should the legacy `speak` also get look-ahead synthesis? Recommendation: not in this
      feature (keeps FEAT-1102 byte-identical); a follow-up can switch `_narrate` to the same
      ordered pipeline once streamed mode has run in production. — *Owner: Jesús Lara* — *Resolved by Juan (2026-12-08): approved as recommended (not in this feature).*
- [x] **Q4** `request_id` is truncated to 64 chars today (`speak_ws.py:80`). Streamed frames apply
      the same truncation, so appends must use the same truncated id. Recommendation: keep, and
      document "≤ 64 chars" for clients. — *Owner: implementer* — *Resolved by Juan (2026-12-08): approved as recommended.*
- [x] **Q6** The legacy `speak` path sends provider-derived `str(exc)` on `RuntimeError`/
      `ValueError`/`VoiceBackendUnavailable` (`speak_ws.py:144-149`; Polly embeds provider text,
      `polly_backend.py:157-159`) — *Resolved by Juan (2026-12-08)*: yes, apply the §2.6 fixed
      messages to the legacy `speak` too, in the same PR, within FEAT-997 (G6, G7, AC11, AC14).
- [x] **Q7** The HTTP narration endpoint has the same leak (`agent_speak.py:231`, `:234`, `:237`) —
      *Resolved by Juan (2026-12-08)*: separate ledger issue, out of this feature —
      `issue:45990f2314d7` (vulnerability/minor, about `sym:…/agent_speak.py#_speak`).
- [x] **Q5** Option A (append mode) vs. Option B (combined server socket) — *Resolved in this
      spec (§2 Alternatives)*: A, because the widget's text path (AgentTalk) stays intact, the
      speak socket already narrates concurrently with frame intake, and B would need AgentTalk's
      turn semantics re-implemented on `/bots/{id}/stream/ws`, which cannot even cancel mid-answer.

---

## 9. Design Research Cross-Check

Model: — · Status: skipped at authoring (no accepted exploration document; `--no-interview`) · Transcript: —

**Post-draft adversarial review (rev 0.2).** Codex reviewed rev 0.1 at `a56fb678e8`
(`askdata-v7-inputs/codex/997-speak-append.md`); dispositions set by Juan
(`askdata-v7-inputs/review-dispositions.md`: CONFIRM 1–9). Each finding was re-verified against the
code before folding.

| # | Suggestion (kind) | Disposition | Reason / evidence re-checked | Landed in |
|---|---|---|---|---|
| 1 | Prefix flattening breaks parity on inline Markdown spanning a sentence end (blocker) | CONFIRM | `split_speech_segments` flattens the whole input first (`agent_speak.py:86`); a cut inside `[…](…)` flattens differently | §2.2 safe cut point, M1 skeleton, AC3, test `…_inline_spans_sentence_boundary` |
| 2 | Count packing (>60) makes indices chunking-dependent, breaking reconnect | CONFIRM | `agent_speak.py:102` packs only when `len(pieces) > 60` | G3, §2.2 (`_speech_pieces`, no count packing), Non-Goals, test `…_no_count_packing` |
| 3 | TTS cost bound understated; no per-narration budget | CONFIRM | no minimum length; `voice_ws.py:77` admission has no budget | §2.2 joiner (40 chars), §2.4 `MAX_STREAM_SEGMENTS=120` + exhaustion = truncate, AC5, test `…_segment_budget`; cross-socket quota Deferred |
| 4 | "Legacy error mapping" leaks provider text | CONFIRM | `speak_ws.py:144-149` sends `str(exc)`; Polly embeds provider text (`polly_backend.py:157-159`) | §2.6 fixed messages, AC9, test `…_error_sanitized`; legacy path → §8 Q6 |
| 5 | Task cancel does not stop thread-backed inference | CONFIRM | `supertonic_backend.py:215` `asyncio.to_thread` | §2.5 narrowed guarantee (delivery/scheduling), AC6, Non-Goals, Known Risks, test `…_cancel_thread_backend` |
| 6 | Look-ahead "pending" wording does not bound completed results | CONFIRM | the §7 wording counted pending tasks only | §2.3 window definition, Patterns, AC5, test `…_window_counts_completed` |
| 7 | Idle timeout attached to consumer reads | CONFIRM | rev 0.1 `next_text(idle_timeout)` | §2.7 monotonic watchdog, skeleton, AC10, two tests |
| 8 | `stream:false` contradicts the unchanged parser | CONFIRM | `_parse_speak` pops only `type`/`request_id` (`speak_ws.py:81`), `extra="forbid"` (`agent_speak.py:45`) | §2.8 strip `false`, skeleton, AC13, test `…_stream_false_is_legacy` |
| 9 | Long-buffer rule omits the hard-cut fallback | CONFIRM | `agent_speak.py:90-92` hard-cuts at 400 when no whitespace | §2.2 forced cut + precedence, test `…_bounds_long_buffer` |

Summary: **9** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/frontend/voice-stt-tts-endpoints.md` — update: "Streamed narration (append mode)"
    section — frame table, limits/constants, error and cancellation rules, client recipe,
    compatibility note.
- **API modules**:
  - `parrot.handlers.speak_ws`
  - `parrot.handlers.agent_speak`

---

## Worktree Strategy

- Isolation: one feature worktree (`feat-FEAT-997-speak-ws-append-mode`); the sdd-coder engine
  gives each task its own sub-worktree.
- Module dependency graph: M2 → M1 (M2 imports `SpeechSegmenter`). M3 has no code edge and can
  run concurrently with M1/M2.
- Shared files: none between modules (M1 `agent_speak.py` + `test_agent_speak.py`; M2
  `speak_ws.py` + `test_speak_ws.py`; M3 the wiki page).
- Exclusive resources: none.
- Cross-feature dependencies: none to merge first. Consumer: navigator-svelte
  `ask-the-data-streamed-voice` (spec 6) depends on this being deployed.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Juan2coder (with Claude) | Initial draft for review by Jesús Lara |
| 0.4 | 2026-12-08 | Juan2coder (with Claude) | Approved by Juan: Q1–Q4 resolved as recommended; Q7 → ledger `issue:45990f2314d7`; Status approved |
| 0.3 | 2026-12-08 | Juan2coder (with Claude) | Q6 resolved by Juan: fixed error messages on the legacy `speak` too, same PR (G6 wording, new G7, AC11 note, AC14, legacy test, 2 edit sites); new Q7 (HTTP endpoint leak → ledger) |
| 0.2 | 2026-12-08 | Juan2coder (with Claude) | Codex review folded (9/9 CONFIRM): chunking-independent segmentation (safe inline cut points, no count packing, 40-char joiner, forced cut), segment budget, bounded window, sanitized errors, narrowed cancel guarantee, monotonic idle watchdog, `stream:false`; §8 Q6 |
