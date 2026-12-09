# TASK-6271: `SpeechSegmenter` — chunking-independent incremental segmentation

**Feature**: FEAT-997 — Streamed (append-mode) narration on `/ws/speak`
**Spec**: `sdd/specs/speak-ws-append-mode.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2.2 (Module 1), G3, AC3, AC4. A streamed narration receives raw markdown in arbitrary chunks and must cut it
into the **same** segments whatever the chunking — so a client can re-send its accumulated text after a reconnect and
get identical indices (consumer: navigator-svelte FEAT-1110). This task adds the pure segmentation layer; the socket
uses it in TASK-6273.

---

## Scope

**Ladder**: R7 · reuses `split_speech_segments` (`agent_speak.py:80`), `MAX_SEGMENT_CHARS` (`:34`), `markdown_to_plain` (`:26`, `:88`) · est. ~110 LOC

- Extract the piece loop of `split_speech_segments` (`agent_speak.py:85-101`) into `_speech_pieces(text) -> List[str]`
  **without behaviour change**; `split_speech_segments` becomes
  `pieces = _speech_pieces(text); return _pack_segments(pieces) if len(pieces) > _MAX_SEGMENTS else pieces`.
- Add constants `MIN_STREAM_SEGMENT_CHARS = 40`, `MAX_PENDING_CHARS = 2000`.
- Add `class SpeechSegmenter` with `feed(chunk) -> List[str]` and `flush() -> List[str]`:
  - finalizes only up to the last **safe cut point** (spec §2.2): end of a blank line, or the whitespace after
    `[.!?…]`, outside an open code fence (odd count of ```` ``` ```` lines), not on a pipe-table line, with no open
    inline construct in the current paragraph (balanced `` ` `` code spans; no `[`/`![` without closing `](…)`; no
    unclosed link-target `(`; balanced `**`, `__`, `~~` and single `*`/`_` counted only when adjacent to a non-space
    character; no unclosed inline `<tag`). A blank line outside a fence is always safe;
  - passes the finalized prefix through `_speech_pieces`, then a **greedy joiner**: hold a piece shorter than
    `MIN_STREAM_SEGMENT_CHARS` and join it (single space) to the following piece(s) until the joined text reaches 40
    chars or the next join would pass `MAX_SEGMENT_CHARS`; the joiner state persists across `feed` calls;
  - **forced cut** when the buffer exceeds `MAX_PENDING_CHARS` with no safe cut point: preference = last cut point
    ignoring inline balance (fence/table rule still applied) → last sentence-end whitespace → last whitespace → hard
    cut at `MAX_PENDING_CHARS`; log at debug;
  - never count-packs;
  - `flush()` emits the rest of the buffer and the held piece, then resets.
- Add `stream_speech_segments(text) -> List[str]` = `SpeechSegmenter()` fed the whole text in one chunk + `flush()`.
- Unit tests in `test_agent_speak.py` (spec §4, M1 rows).

**NOT in scope**: anything in `speak_ws.py` (TASK-6272/6273/6274); changing `split_speech_segments` output; count
packing in streamed mode; the wiki page (TASK-6275).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` | MODIFY | `_speech_pieces` extraction, constants, `SpeechSegmenter`, `stream_speech_segments` |
| `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` | MODIFY | segmenter unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported in agent_speak.py — reuse, do not re-import
import re                                                   # agent_speak.py:13
from typing import TYPE_CHECKING, Any, AsyncIterator, List, Literal, Optional, Sequence, Tuple   # :16
from navconfig.logging import logging                       # :19
from parrot.outputs.formats.text import markdown_to_plain   # :26
logger = logging.getLogger("Parrot.AgentSpeak")             # :39
# tests (test_agent_speak.py:17-24) import from parrot.handlers.agent_speak:
#   MAX_SEGMENT_CHARS, SpeakRequest, _speak, resolve_tts_config, split_speech_segments, synthesize_segments
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_speak.py
MAX_SEGMENT_CHARS: int = 400                                 # line 34
_MAX_SEGMENTS: int = 60                                      # line 36
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")             # line 37
_BLANK_LINE_RE = re.compile(r"\n\s*\n")                      # line 38
def split_speech_segments(text: str) -> List[str]:           # line 80; piece loop 85-101 (markdown_to_plain at 88,
                                                             # 400-char whitespace cut 89-96, hard cut at 92,
                                                             # alnum filter 100, packing return 101)
def _pack_segments(pieces: Sequence[str]) -> List[str]:      # line 105
```

### Does NOT Exist
- ~~`_speech_pieces`, `SpeechSegmenter`, `stream_speech_segments`, `MIN_STREAM_SEGMENT_CHARS`, `MAX_PENDING_CHARS`~~ — created here (`grep -rn "_speech_pieces\|stream_speech_segments" packages/*/src` → empty).
- ~~an incremental wrapper of `split_speech_segments`~~ — `SpeakableFlattener.feed` (`liveavatar/speakable.py:108`) and `StreamingGuardrail.feed` exist but are NOT reused (spec §3 ladder row M1 explains why).
- ~~a markdown inline parser in the repo to reuse for the balance check~~ — write the minimal scanner here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent_speak.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agent_speak.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#split_speech_segments",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_speak.py#_pack_segments"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Pure, synchronous, no I/O; one instance per narration.
- `split_speech_segments` output must stay identical for every input — the existing tests
  (`test_agent_speak.py:157`, `:168`) are the proof and must pass unchanged.
- Invariant to test: without a forced cut, any chunking of `t` followed by `flush()` yields exactly
  `stream_speech_segments(t)`; every segment ≤ `MAX_SEGMENT_CHARS`.
- Google-style docstrings, type hints, line length 120.

---

## Implementation Blueprint

### Steps (in order)
1. Extract `_speech_pieces` from `split_speech_segments` and rewrite the latter on top of it — *why*: the segmenter
   must reuse the exact flattening/splitting rules but without count packing (G3).
2. Run the existing `test_agent_speak.py` — *why*: proves the extraction changed nothing before you build on it.
3. Add the constants and `SpeechSegmenter` (safe-cut scanner, joiner, forced cut) — *why*: spec §2.2.
4. Add `stream_speech_segments` — *why*: it is the reference the parity tests and the client reconnect rely on.
5. Write the tests below, including the adversarial inline fixtures split at every character boundary.

### `packages/ai-parrot-server/src/parrot/handlers/agent_speak.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def split_speech_segments(text: str) -> List\[str\]:' agent_speak.py)
# REPLACE the body of `def split_speech_segments(text: str) -> List[str]:` (verified: agent_speak.py:80) — keep its docstring
def _speech_pieces(text: str) -> List[str]:
    """Return the unpacked speech pieces of ``text`` (the piece loop of ``split_speech_segments``, moved as is).

    Flattens markdown, splits on blank lines and sentence ends, cuts pieces longer than ``MAX_SEGMENT_CHARS`` at their
    last whitespace (hard cut when there is none) and drops pieces without a letter or digit.
    """
    pieces: List[str] = []
    # FILL IN: move agent_speak.py:86-100 here verbatim (the `for block …` loop and the alnum filter) — bounded by
    # "no behaviour change": test_agent_speak.py must pass unchanged.
    return pieces


def split_speech_segments(text: str) -> List[str]:
    """<keep the existing docstring verbatim>"""
    pieces = _speech_pieces(text)
    return _pack_segments(pieces) if len(pieces) > _MAX_SEGMENTS else pieces
```

```python
# occurrences: 1 (verified: grep -c 'def _pack_segments(pieces: Sequence\[str\]) -> List\[str\]:' agent_speak.py)
# BEFORE — insert above `def _pack_segments(pieces: Sequence[str]) -> List[str]:` (verified: agent_speak.py:105)
MIN_STREAM_SEGMENT_CHARS: int = 40  # streamed mode joins shorter sentences to bound TTS calls (spec §2.2)
MAX_PENDING_CHARS: int = 2000  # raw chars buffered without a safe cut point before a forced cut


class SpeechSegmenter:
    """Incremental, chunking-independent segmentation for text that arrives in chunks (FEAT-997 §2.2).

    ``feed`` buffers raw markdown and returns the segments that became final: everything up to the last *safe* cut
    point goes through ``_speech_pieces`` and the greedy short-piece joiner. No count packing. Past
    ``MAX_PENDING_CHARS`` with no safe cut point it force-cuts; that is the only case where chunking-independence may
    not hold. Without a forced cut, any chunking of ``text`` followed by ``flush`` yields exactly
    ``stream_speech_segments(text)``; every segment is at most ``MAX_SEGMENT_CHARS`` long.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._held: str = ""  # a joined piece still shorter than MIN_STREAM_SEGMENT_CHARS

    def feed(self, chunk: str) -> List[str]:
        """Append ``chunk`` and return the newly final segments (possibly empty)."""
        self._buffer += chunk
        cut = self._last_safe_cut(self._buffer)
        # FILL IN: when cut is None and len(self._buffer) > MAX_PENDING_CHARS, compute the forced cut with the
        # preference order of spec §2.2 and logger.debug it — bounded by AC3 (only exemption) and the 400-char cap.
        if cut is None:
            return []
        prefix, self._buffer = self._buffer[:cut], self._buffer[cut:]
        return self._join(_speech_pieces(prefix), final=False)

    def flush(self) -> List[str]:
        """Return the segments of the remaining buffer (held piece included) and reset."""
        rest, self._buffer = self._buffer, ""
        return self._join(_speech_pieces(rest), final=True)

    @staticmethod
    def _last_safe_cut(buffer: str) -> Optional[int]:
        """Index just after the last safe cut point of ``buffer``, or ``None``."""
        # FILL IN: scan once, tracking fence state (``` lines), pipe-table lines, and per-paragraph inline state
        # (code spans, [ / ![ … ]( … ), **, __, ~~, single * / _ adjacent to non-space, <tag) — bounded by spec §2.2
        # rules and AC4; a blank line outside a fence is always safe and resets inline state.
        return None

    def _join(self, pieces: List[str], *, final: bool) -> List[str]:
        """Greedy joiner: hold pieces under MIN_STREAM_SEGMENT_CHARS; never exceed MAX_SEGMENT_CHARS."""
        # FILL IN: combine self._held with pieces left to right; emit when the joined text reaches
        # MIN_STREAM_SEGMENT_CHARS or the next join would pass MAX_SEGMENT_CHARS; keep the remainder in self._held
        # unless final — bounded by G3 (depends only on the piece sequence).
        return []


def stream_speech_segments(text: str) -> List[str]:
    """Reference segmentation of streamed mode: ``SpeechSegmenter().feed(text) + flush()``."""
    segmenter = SpeechSegmenter()
    return segmenter.feed(text) + segmenter.flush()
```
**Why this shape**: the spec fixes the public names (`SpeechSegmenter.feed/flush`, `stream_speech_segments`,
`_speech_pieces`, the two constants); `_last_safe_cut` and `_join` are private helpers. Do not import anything new.

### `packages/ai-parrot-server/tests/handlers/test_agent_speak.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_split_speech_segments_bounds_the_number_of_tts_calls() -> None:' test_agent_speak.py)
# AFTER — append below the body of `test_split_speech_segments_bounds_the_number_of_tts_calls` (verified: :168-179);
# extend the import block at :17-24 with SpeechSegmenter, stream_speech_segments, MIN_STREAM_SEGMENT_CHARS
def _chunkings(text: str) -> list[list[str]]:
    """Char-by-char, word-by-word, single chunk and a fixed pseudo-random chunking of ``text``."""
    # FILL IN: deterministic (seeded random.Random(7)) — no flaky tests


def _feed_all(chunks: list[str]) -> list[str]:
    segmenter = SpeechSegmenter()
    out: list[str] = []
    for chunk in chunks:
        out += segmenter.feed(chunk)
    return out + segmenter.flush()
```

### FILL IN checklist
- [ ] `_speech_pieces` — verbatim move; existing tests unchanged
- [ ] `SpeechSegmenter._last_safe_cut` — spec §2.2 rules; AC4
- [ ] `SpeechSegmenter._join` — 40-char greedy joiner, ≤ 400; G3
- [ ] forced cut in `feed` — preference order, debug log; AC3 exemption
- [ ] tests (below)

---

## Acceptance Criteria

- [ ] AC3: any chunking equals `stream_speech_segments(full)` (texts and order), including inline Markdown spanning a
      sentence end and > 60 sentences; equals `split_speech_segments` on ≤ 60-piece texts with sentences ≥ 40 chars.
- [ ] AC4: no cut inside an open fence, on a pipe-table line, or between `13.` and `5`.
- [ ] Existing `test_agent_speak.py` tests pass unchanged.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agent_speak.py -q`

---

## Test Specification

```python
def test_segmenter_parity_any_chunking() -> None:
    """Prose, …, blank lines, bullets, **bold**, links, inline code, fence with '. ', table with 3.5, >400-char
    sentence: every chunking == stream_speech_segments(full)."""

def test_segmenter_inline_spans_sentence_boundary() -> None:
    """[Revenue. Growth](https://example.test), ![Chart. Q3](x.png), **Total. Up** 5%, `a. b`, <span>A. B</span>,
    _x. y_ split at every char boundary == stream_speech_segments(full); no leftover '[', '](' or '**'."""

def test_segmenter_reference_matches_legacy_flattening() -> None:
    """≥ 40-char sentences, ≤ 60 pieces: stream_speech_segments(t) == split_speech_segments(t)."""

def test_segmenter_no_count_packing() -> None:
    """'Alpha beta gamma delta epsilon zeta eta. ' * 70 → 70 segments sentence-by-sentence and in one chunk."""

def test_segmenter_joins_short_sentences() -> None:
    """'a. ' * 30 → segments ≥ MIN_STREAM_SEGMENT_CHARS except the last, identical for any chunking."""

def test_segmenter_holds_incomplete_sentence() -> None:
    """feed('Visits rose 13.') == []; feed('5 % today. Next') then flush keeps 'Visits rose 13.5 % today.' whole."""

def test_segmenter_open_fence_not_cut() -> None:
    """Nothing is emitted from inside an unclosed ``` until it closes (below MAX_PENDING_CHARS)."""

def test_segmenter_bounds_long_buffer() -> None:
    """'x' * 2500 and a 2500-char paragraph with a stray '*' emit segments ≤ MAX_SEGMENT_CHARS before flush."""
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug speak-ws-append-mode --feature-id FEAT-997`).
2. Read the spec §2.2 and §3 Module 1.
3. Verify the Codebase Contract (line numbers above) before writing code; fix the contract first if it drifted.
4. Mark the task `in-progress` in `sdd/tasks/index/speak-ws-append-mode.json`.
5. Implement from the blueprint; complete every `FILL IN`.
6. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.
7. Commit only the two listed files; close with `parrot sdd task close TASK-6271 speak-ws-append-mode verified`.

---

## Completion Note

**Completed**: 2026-12-09 — implemented directly by sdd-worker (parrot-sdd-coder MCP server unavailable → sequential fallback).

- `_speech_pieces` extracted verbatim; `split_speech_segments` rebuilt on it (existing tests unchanged).
- `SpeechSegmenter` is a resumable char-level state machine (fence / pipe-table line / code span / link / emphasis stack /
  inline tag). A cut point depends only on the text before it, so every safe cut is a unit boundary and any chunking
  gives the same result as `stream_speech_segments`. It pauses (without consuming) on a trailing char whose meaning
  needs one more char (marker run, `]`, `<`, `\`, partial ```` ``` ````). Forced cut follows the spec preference order.
- Notes / deviations: code spans reset at a newline (as `markdown_to_plain` sees them); intraword `_` is not emphasis.
  Spec §4 row `test_segmenter_holds_incomplete_sentence` says `feed("5 % today. Next")` returns
  `["Visits rose 13.5 % today."]`, but that sentence is 25 chars < `MIN_STREAM_SEGMENT_CHARS`, so the joiner holds it;
  the test asserts the held-then-flushed result and a >=40-char variant instead.
- Env: no repo `.venv` in this sandbox; tests ran with `navigator-report-builder/.venv` python + PYTHONPATH of the
  worktree packages. 15 passed in `test_agent_speak.py`; `ruff check` clean.

