# TASK-6118: Success-path emission carries question, response and turn id

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6117
**Assigned-to**: unassigned

---

## Context

Spec Module 2 (BaseBot emission sites) plus the §2 rules "Text-answer capture", "Emission placement"
and the ask_stream `turn_id` stamp. The three `AfterInvokeEvent` emissions in `bots/base.py`
(`conversation`, `ask`, `ask_stream`) gain `**_invoke_content(...)`, go through `_emit_terminal`, and
move to the point where every fallible finalization step (LLM context exit, `_llm.close()`, suggestion
attachment) has already succeeded — so a turn that later fails never emits both events (AC22–AC24).
The failure side (InvokeFailedEvent fields, `_invoke_terminal` guard, GeneratorExit, Before move) is
TASK-6119.

---

## Scope

**Ladder**: R7 · reuses `_invoke_content` / `_emit_terminal` (TASK-6117), `_stored_turn_text` (`abstract.py:3910`), `AIMessage.turn_id` · est. ~50 LOC net (M2)

- Capture `_has_text_answer` in each method from the message exactly as the client returned it, before
  any formatter / output pipeline (spec §2 Text-answer capture).
- `conversation`: hoist the stored text, move `return final` and the After emission below the inner
  `try/finally: await self._llm.close()`.
- `ask`: move the After emission and `return response` below `async with llm` (after the budget scope exits).
- `ask_stream`: stamp `ai_message.turn_id = _turn_id`; move the After emission and the final
  `yield ai_message` below the outer `async with llm`. Suggestion attachment stays inside the context.
- Event `response`: conversation/ask — the persisted text (`_stored_turn_text` result); ask_stream —
  `full_response or None` (Q8).
- Each After emission becomes `await _emit_terminal(self.events, AfterInvokeEvent(..., **_invoke_content(question, msg, text, has_text=_has_text_answer)))`.
- Add the success-path tests to `test_invoke_event_content.py`.

**NOT in scope**: `InvokeFailedEvent` sites, `_invoke_terminal`, Before-event move, GeneratorExit
(TASK-6119); `abstract.py` (no change needed — `_stored_turn_text` is reused as is).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | three After emissions: capture, placement, content |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | MODIFY | success-path bot tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# base.py already imports (verified at HEAD f25cc0b877)
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent, BeforeInvokeEvent  # base.py:52-55
# created by TASK-6117, same module:
_invoke_content, _emit_terminal
# tests
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent  # verified
# fixture: make_bot  — tests/unit/bots/conftest.py:318 (stub client _BudgetStubClient; ask_stream yields self.reply)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
async def _persist_finalized_turn(...)          # line 3167
async def _run_output_pipeline(...)             # line 3750
def _stored_turn_text(...)                      # line 3910 — the text the turn persists
async def _attach_suggestions(...)              # line 5473 (try 5483, except 5506)
async def get_response(...)                     # line 5614

# packages/ai-parrot/src/parrot/bots/base.py (HEAD f25cc0b877)
# conversation: execute_llm_call 754; response.turn_id 774; After block 820-834 (emit 822);
#   `_plain_answer = response.to_text` 837; get_response 838; assistant_text 856; `return final` 858;
#   `finally:` 859; `await self._llm.close()` 860; except CancelledError 862; except Exception 882
# ask: `async with llm` 1867; budget scope 1899; `_plain_answer = response.to_text` 1972;
#   response.turn_id 1996; formatter 2149-2151; output pipeline 2161; `_stored_text` 2169;
#   After block 2244-2261 (emit 2247); `return response` 2262; except CancelledError 2264
# ask_stream: `async with llm` 2651; budget 2665; turn_id in llm_kwargs 2697; _save_stream_turn 2713
#   (turn_id 2726, assistant_response 2729); save call 2842; `if ai_message is None:` 2850;
#   budget line 2887; FEAT-970 data-fill 2898-2904; output pipeline 2909; After block 2924-2938
#   (emit 2926); _attach_suggestions 2941-2948; `yield ai_message` 2949; outer except CancelledError 2951
```

### Does NOT Exist
- ~~`AIMessage.turn_id` set by ask_stream~~ — today only `llm_kwargs["turn_id"]` (2697) and the saved turn carry it; this task stamps it.
- ~~an "emit after finalization" helper~~ — placement is done by moving code, not a new wrapper.
- ~~`to_text` on the event path~~ — `_plain_answer = response.to_text` stays for persistence only; never feed it to `_invoke_content`.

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
`conversation`, `ask`, `ask_stream` already exceed the R4 budgets (grandfathered); this task must not
grow them beyond the moved lines plus the `_has_text_answer` capture and the stamp (~+10 lines each).

---

## Implementation Notes

### Key Constraints
- `_has_text_answer` = the message's `response`/`output` was a non-empty `str` **as the client
  returned it**, read before the formatter (2149) and output pipeline (2161) mutate it.
- Persisted text is authoritative even when `""` (AC28) — pass it as `text`, do not `or None` it
  (except ask_stream, where `full_response or None` is the spec'd value, Q8).
- Direct-skill replies (conversation/ask `_skill_direct_response` short-circuit at 1594, ask_stream
  2461-2470) emit no invoke event today and still emit none (AC: direct_skill_reply_emits_no_invoke_event).
- Moving `return`/`yield` out of the context managers must not change the value returned/yielded.
- **FEAT-973 overlap (parallel worktree)**: FEAT-973 edits `ask_stream`'s inner `except Exception`
  capture around `execute_llm_stream` (`base.py:2821`–`:2828`, it will re-raise a public error),
  mentions the deferred-suggestions region near 2944 and the outer `except Exception` at 2971, and
  edits `abstract.py` `should_switch_on` (1651). Do NOT touch 2814–2828, do NOT restructure
  `_attach_suggestions` (2941-2948) beyond moving the final `yield` out of the context, and do not
  edit `abstract.py`. Keep every edit a local move/insert so a later rebase resolves trivially.

### References in Codebase
- `packages/ai-parrot/tests/unit/bots/test_invoke_event_attribution.py` — the `_ASK_KWARGS` and
  event-capture pattern to copy.

---

## Implementation Blueprint

### Steps (in order)
1. conversation — capture, hoist stored text, move emission + `return final` after the inner finally.
2. ask — capture, move emission + `return response` after `async with llm`.
3. ask_stream — capture, stamp `ai_message.turn_id`, move emission + final `yield` after the outer `async with llm`.
4. Tests.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY) — conversation
```python
# occurrences: 3 (verified: grep -cF '        # FEAT-176: emit AfterInvokeEvent on success.' base.py → 820, 2244, 2924)
# FILL IN: disambiguate — the FIRST occurrence (line 820), inside `conversation`, after
#          `response.turn_id = ...` (774) and before `_plain_answer = response.to_text` (837).
# MOVE the After block (820-834) below the inner `finally:` / `await self._llm.close()` (859-860),
# together with `return final` (858). Hoist the stored text so it is in scope there:
#     _stored_text = <assistant_text computed at 856>        # persisted text
#     _has_text_answer = <computed right after execute_llm_call returns (754), before formatting>
# After the finally:
        await _emit_terminal(self.events, AfterInvokeEvent(
            # ... existing fields of the 822 block unchanged ...
            **_invoke_content(question, response, _stored_text, has_text=_has_text_answer),
        ))
        return final
```

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY) — ask
```python
# occurrences: 3 (same anchor) → the SECOND (2244), inside `ask`.
# occurrences: 2 (verified: grep -cF 'return response' base.py → 1111, 2262) → 2262 is ask's.
# Capture `_has_text_answer` right after `_plain_answer = response.to_text` (3 occurrences: 837/1117/1972 → 1972),
# i.e. before the formatter (2149-2151) and output pipeline (2161).
# MOVE the After block (2244-2261) and `return response` (2262) below `async with llm` (1867) —
# dedent to the `try:` body level so the budget scope (1899) and LLM context have exited.
        await _emit_terminal(self.events, AfterInvokeEvent(
            # ... existing fields unchanged ...
            **_invoke_content(question, response, _stored_text, has_text=_has_text_answer),  # _stored_text: 2169
        ))
        return response
```

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY) — ask_stream
```python
# occurrences: 1 (verified: grep -cF '                    if ai_message is None:' base.py → 2850)
# Capture `_has_text_answer = bool(full_response)` once the stream is drained (before 2850 builds ai_message)
# occurrences: 3 (anchor) → the THIRD (2924), inside `ask_stream`.
# Before the budget line (2887):
                    ai_message.turn_id = _turn_id  # FEAT-971: event and persisted turn share the id
# MOVE the After block (2924-2938) and `yield ai_message` (2949; occurrences: 1) below the OUTER
# `async with llm` (2651). _attach_suggestions (2941-2948) stays inside.
            await _emit_terminal(self.events, AfterInvokeEvent(
                # ... existing fields unchanged ...
                **_invoke_content(question, ai_message, full_response or None, has_text=_has_text_answer),
            ))
            yield ai_message
```
**Why this shape**: spec §2 Emission placement — the event is emitted only once nothing fallible
remains (AC22–AC24); field values per the §2 table.

### `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` (MODIFY)
```python
# APPEND (module created by TASK-6117). Use make_bot (conftest.py:318); subscribe a recorder for
# AfterInvokeEvent and InvokeFailedEvent on bot.events. One test per spec §4 row:
# test_conversation_event_carries_question_and_response / test_ask_... / test_ask_stream_...   (AC2-AC4)
# test_event_question_not_truncated               (AC5: 5000-char question arrives whole)
# test_event_response_is_post_guardrail           (AC: output pipeline result, not raw)
# test_stream_event_response_equals_persisted_turn (Q8, AC: equals saved assistant_response)
# test_structured_output_never_on_event           (AC21/AC25 bot path)
# test_persisted_empty_text_is_authoritative      (AC28 bot path)
# test_context_exit_failure_emits_only_failed     (AC22: client __aexit__ (clients/base.py:1334) raises)
# test_stream_turn_id_is_bot_turn_id              (event.turn_id == ai_message.turn_id == saved turn id)
# test_conversation_llm_close_failure_emits_only_failed (AC23)
# test_stream_cancel_during_suggestions_emits_only_failed (AC24)
# test_conversation_finalization_failure_emits_only_failed
# test_direct_skill_reply_emits_no_invoke_event
# test_stream_client_error_emits_after_invoke_fallback (stream fallback path still emits After once)
# FILL IN: bodies — each bounded by its AC; the "only_failed" tests need TASK-6119's guard to pass
#          fully: write them here, mark nothing xfail; if one depends on the guard, assert the
#          After-side only ("no AfterInvokeEvent") and let TASK-6119 extend it with the Failed side.
```

### FILL IN checklist
- [ ] the three `_has_text_answer` capture points.
- [ ] conversation hoist of the stored text.
- [ ] test bodies — AC2–AC5, AC21–AC25, AC28.

---

## Acceptance Criteria

- [ ] AC2–AC4 — each method's `AfterInvokeEvent` carries `question`, `response`, `turn_id`.
- [ ] AC5 — question not truncated on the After event.
- [ ] AC21/AC25/AC28 — structured output ⇒ `None`; empty persisted text ⇒ `""`.
- [ ] AC22–AC24 — a failure in context exit / `_llm.close()` / suggestions emits no `AfterInvokeEvent`.
- [ ] ask_stream `ai_message.turn_id` equals the event's and the persisted turn's id.
- [ ] Existing `test_invoke_event_attribution.py` still passes.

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
2. Read the spec (§2 Emission placement in full). 3. TASK-6117 must be `done`. 4. Re-run the `grep -c` anchors.
5. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
6. Implement from the blueprint. 7. Run the Validation Commands. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6118 afterinvoke-event-response verified`. 10. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: After emission moved after finalization/context exit in all 3 methods; ask_stream stamps turn_id. Tests in test_invoke_event_content.py (28 pass). Spec line numbers had drifted; anchors matched by text.

**Deviations from spec**: none
