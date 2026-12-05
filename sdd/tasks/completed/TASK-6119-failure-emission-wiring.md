# TASK-6119: Failure-path emission — InvokeFailedEvent content, one terminal event per turn

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6118
**Assigned-to**: unassigned

---

## Context

Spec Module 5 (failure side) and the §2 Terminal-event rule. The six `InvokeFailedEvent` emissions in
`bots/base.py` gain `question` and `turn_id` and go through `_emit_terminal`; an `_invoke_terminal` flag
guarantees exactly one terminal event per turn; ask_stream's `BeforeInvokeEvent` moves after the INPUT
guardrail block (a blocked input emits no invoke event, AC: stream_input_block_emits_no_invoke_event);
a new `except GeneratorExit` in ask_stream emits `InvokeFailedEvent` once when the consumer closes the
generator mid-turn (`_invoke_open`).

---

## Scope

**Ladder**: R7 · reuses `_emit_terminal` / `_invoke_content` (TASK-6117), the existing six `InvokeFailedEvent` blocks · est. ~75 LOC (M5)

- Bind before each method's `try:` (anchors `_task_turn = None  # FEAT-538...` at 596, 1564, 2442):
  `_invoke_terminal = False`; ask: `turn_id = None`; ask_stream: `_turn_id = None`,
  `_trace_ctx_stream`, `_stream_started_ms`, `_invoke_open = False` (remove the in-try 2497 and 2499
  assignments; keep 2498 `self._current_trace_context = _trace_ctx_stream` inside the try).
- Set `_invoke_terminal = True` immediately before each `_emit_terminal(... AfterInvokeEvent ...)`
  placed by TASK-6118.
- In each of the six failure handlers, emit only `if not _invoke_terminal:`, via `_emit_terminal`,
  with `question=_question_or_none(question)` (i.e. `_invoke_content(question, None)["question"]`) and
  `turn_id=<method's turn id or None>`.
- ask_stream: move the `BeforeInvokeEvent` emission (2500-2511) below `prompt_for_llm = _input_outcome.content` (2529);
  set `_invoke_open = True` right after it.
- ask_stream: add `except GeneratorExit:` between the outer `except asyncio.CancelledError` (2951) and
  `except Exception` (2971): if `_invoke_open and not _invoke_terminal`, set `_invoke_terminal = True`
  and emit `InvokeFailedEvent(error_type="GeneratorExit", ...)` via `_emit_terminal`; then `raise`.
- Add the failure-path tests to `test_invoke_event_content.py`.

**NOT in scope**: success-path placement (TASK-6118); exporters; `abstract.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | failure handlers, guard flags, Before move, GeneratorExit |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | MODIFY | failure-path bot tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# base.py (HEAD f25cc0b877) already imports InvokeFailedEvent, BeforeInvokeEvent (base.py:52-55),
# TraceContext, time, asyncio. TASK-6117 adds _emit_terminal / _invoke_content in the same module.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py (HEAD f25cc0b877)
# `        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early`
#     occurrences: 4 → 596 (conversation), 964 (other method — NOT touched), 1564 (ask), 2442 (ask_stream)
# ask: `_trace_ctx = trace_context or TraceContext.new_root()` 1562, `_ask_started_ms` 1563 (already before try),
#      turn_id assigned 1593; input pipeline 1629-1654; Before 1658-1670
# `                InvokeFailedEvent(` occurrences: 6 → 867, 887 (conversation), 2269, 2291 (ask), 2956, 2976 (ask_stream)
# ask_stream: try 2443; `_turn_id` 2460; Before block 2496-2511 (2497 `_trace_ctx_stream = ...`,
#      2498 `self._current_trace_context = _trace_ctx_stream`, 2499 `_stream_started_ms = ...`, emit 2500);
#      input pipeline 2517; blocked 2524-2528; `prompt_for_llm = _input_outcome.content` 2529 (3 occurrences: 1033/1654/2529);
#      outer `except asyncio.CancelledError:` 2951; `except Exception as e:` with
#      `self.logger.error(f"Error in ask_stream: {e}")` 2972 (1 occurrence)
```

### Does NOT Exist
- ~~`_invoke_terminal`~~, ~~`_invoke_open`~~ — introduced here (locals, not attributes).
- ~~an `except GeneratorExit` in ask_stream's outer try~~ — the inner one at 2814 catches it around the stream only.
- ~~`InvokeFailedEvent.response`~~ — never set.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.conversation",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream"
  ]
}
```
The three methods are grandfathered over budget; add only the flags, guards and the one new handler.

---

## Implementation Notes

### Key Constraints
- Exactly one terminal event per turn: After XOR InvokeFailed (AC22–AC24, AC26).
- `question` on `InvokeFailedEvent` is the full question (not truncated), `None` if unset.
- `turn_id` is `None` when the failure precedes its assignment (AC: invoke_failed_before_turn_id_is_none) —
  hence binding it before `try:`.
- A blocked INPUT now emits neither Before nor a terminal event in ask_stream (matches `ask`, which
  already emits Before after the pipeline at 1658).
- `_emit_terminal` shields the dispatch: a second cancellation while emitting the Failed event must not
  truncate it (AC26, terminal_dispatch_survives_cancellation).
- **FEAT-973 overlap (parallel worktree)**: FEAT-973 edits ask_stream's INNER `except Exception`
  around `execute_llm_stream` (`base.py:2821`–`:2828`) to re-raise a public error — that error then
  lands in the OUTER `except Exception` (2971) this task edits. Change only the emission inside
  2971-2990 (guard + fields + `_emit_terminal`); keep the handler's `logger.error` and `raise` lines
  verbatim, do not touch 2814-2828, and do not edit `abstract.py` (`should_switch_on`, 1651). The
  new `except GeneratorExit` goes between 2951's block and 2971 — a pure insertion.

---

## Implementation Blueprint

### Steps (in order)
1. Bind the flags/locals before each `try:`.
2. Set `_invoke_terminal = True` before each After dispatch.
3. Rewrite the six Failed emissions.
4. ask_stream: move Before; add `_invoke_open`; add `except GeneratorExit`.
5. Tests.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 4 (verified: grep -cF '        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early' base.py)
# FILL IN: disambiguate — edit the 1st (596, conversation), 3rd (1564, ask), 4th (2442, ask_stream); NOT 964.
# BEFORE each of those three lines:
        _invoke_terminal = False  # FEAT-971: one terminal invoke event per turn
# ask only, also:
        turn_id = None
# ask_stream only, also (and delete the in-try 2497 / 2499 assignments):
        _turn_id = None
        _trace_ctx_stream = trace_context or TraceContext.new_root()
        _stream_started_ms = time.perf_counter()
        _invoke_open = False

# occurrences: 6 (verified: grep -cF '                InvokeFailedEvent(' base.py → 867, 887, 2269, 2291, 2956, 2976)
# EACH site becomes (fields of the existing block unchanged, two added):
            if not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(self.events, InvokeFailedEvent(
                    # ... existing fields unchanged ...
                    question=_invoke_content(question, None)["question"],
                    turn_id=<turn id local of the method, or None>,
                ))
            raise

# occurrences: 1 (verified: grep -cF '            _trace_ctx_stream = trace_context or TraceContext.new_root()' base.py → 2497)
# MOVE the BeforeInvokeEvent emission (2500-2511) below
# `            prompt_for_llm = _input_outcome.content` (3 occurrences; the THIRD, 2529), then:
            _invoke_open = True

# occurrences: 1 (verified: grep -cF '            self.logger.error(f"Error in ask_stream: {e}")' base.py → 2972)
# INSERT before the `except Exception as e:` that precedes 2972:
        except GeneratorExit:
            # FEAT-971: the consumer closed the stream mid-turn.
            if _invoke_open and not _invoke_terminal:
                _invoke_terminal = True
                # FILL IN: _emit_terminal(... InvokeFailedEvent(error_type="GeneratorExit",
                #          error_message="Stream closed", question=..., turn_id=_turn_id, <same fields as 2956>))
                #          bounded by AC: stream_aclose_emits_failed_once. Awaiting inside GeneratorExit
                #          handling of an async generator is allowed (aclose drives it).
            raise
```
**Why this shape**: spec §2 Terminal-event rule and M5 Interface Skeleton.

### `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` (MODIFY)
```python
# APPEND. Same make_bot / recorder pattern as TASK-6118.
# test_terminal_dispatch_survives_cancellation      (AC26: cancel during Failed dispatch; subscriber still gets it)
# test_stream_input_block_emits_no_invoke_event     (blocked INPUT: no Before, no After, no Failed)
# test_invoke_failed_carries_question_and_turn_id   (AC: full question + bot turn id, all three methods)
# test_invoke_cancelled_carries_question            (CancelledError path)
# test_stream_aclose_emits_failed_once              (aclose() mid-stream → exactly one InvokeFailedEvent GeneratorExit)
# test_invoke_failed_before_turn_id_is_none         (failure before turn_id assignment → turn_id None, no UnboundLocalError)
# Extend the "only_failed" tests TASK-6118 wrote to assert exactly one InvokeFailedEvent.
# FILL IN: bodies — bounded by the ACs named above.
```

### FILL IN checklist
- [ ] disambiguate the 4-occurrence anchor (skip 964).
- [ ] the turn-id local per method at each Failed site.
- [ ] GeneratorExit emission body.
- [ ] test bodies.

---

## Acceptance Criteria

- [ ] Every `InvokeFailedEvent` carries the full `question` and the turn id (or `None` before assignment).
- [ ] Exactly one terminal invoke event per turn in every path (success, failure after success attempt, cancel, aclose).
- [ ] AC26 — terminal dispatch completes when the caller is cancelled.
- [ ] ask_stream blocked INPUT emits no invoke event.
- [ ] `test_invoke_event_attribution.py` still passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_attribution.py -q`

---

## Test Specification

See the blueprint block for `test_invoke_event_content.py`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`).
2. Read the spec (§2 Terminal-event rule, M5). 3. TASK-6118 must be `done`. 4. Re-run the `grep -c` anchors
   (line numbers shift after TASK-6118 — trust the text anchors, not the numbers).
5. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
6. Implement from the blueprint. 7. Run the Validation Commands. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6119 afterinvoke-event-response verified`. 10. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Terminal flag, early bindings, six Failed sites via _emit_terminal, GeneratorExit handler, Before moved after INPUT in ask_stream. Deviation: GeneratorExit error_message is 'Closed by caller' per spec (task blueprint said 'Stream closed').

**Deviations from spec**: none
