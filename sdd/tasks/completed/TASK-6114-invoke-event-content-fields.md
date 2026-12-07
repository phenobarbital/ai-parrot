# TASK-6114: Invoke event content fields and constants

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models / New Public Interfaces, Module 1 and the dataclass half of Module 5.
`AfterInvokeEvent` gains `question`, `response`, `turn_id`; `InvokeFailedEvent` gains `question`,
`turn_id`; the module gains `INVOKE_CONTENT_FIELDS` and `INVOKE_CONTENT_EVENTS`, the two constants
every exporter (TASK-6115, TASK-6116) and the bot (TASK-6117..6119) use. Everything else in the
feature depends on this task.

---

## Scope

**Ladder**: R6 · reuses `AfterInvokeEvent` (`invoke.py:34`) and `InvokeFailedEvent` (`invoke.py:61`) · est. ~14 LOC (M1 ~10 + the two M5 fields)

- Add `question`, `response`, `turn_id` (all `Optional[str] = None`) to `AfterInvokeEvent`, after
  `session_id`, with docstring `Attributes:` lines.
- Add `question`, `turn_id` (both `Optional[str] = None`) to `InvokeFailedEvent`, after `session_id`,
  with docstring lines.
- Add the module constants `INVOKE_CONTENT_FIELDS` and `INVOKE_CONTENT_EVENTS` at the end of
  `invoke.py`.
- Add tests to `test_concrete_events.py`: the new fields default to `None`, an event built with them
  passes `to_dict()` strict JSON, the constants have the exact values.

**NOT in scope**: filling the fields from the bot (TASK-6117..6119); exporter redaction (TASK-6115,
TASK-6116); re-exporting the constants from `parrot.core.events.lifecycle.events.__init__` (not in the
spec — consumers import from `...events.invoke`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | 5 dataclass fields, 2 constants |
| `packages/ai-parrot/tests/unit/events/lifecycle/test_concrete_events.py` | MODIFY | field / serialization / constant tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from dataclasses import dataclass                                   # verified: invoke.py:7
from typing import Optional                                         # verified: invoke.py:8
from navigator_eventbus.lifecycle.base import LifecycleEvent         # verified: invoke.py:10
from navigator_eventbus.lifecycle.trace import TraceContext          # verified: test_concrete_events.py:7
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent, BeforeInvokeEvent  # verified: test_concrete_events.py:8-15
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py
@dataclass(frozen=True)
class BeforeInvokeEvent(LifecycleEvent):        # line 14 — NOT modified
@dataclass(frozen=True)
class AfterInvokeEvent(LifecycleEvent):         # line 34
    session_id: Optional[str] = None  # FEAT-710: per-session correlation   # line 57 (last field)
@dataclass(frozen=True)
class InvokeFailedEvent(LifecycleEvent):        # line 61
    session_id: Optional[str] = None            # line 84 (last line of the module)

# navigator_eventbus.lifecycle.base.LifecycleEvent (navigator-eventbus 0.4.1)
#   fields trace_context, event_id, timestamp, source_type, source_name — all init=True
#   def to_dict(self) -> dict[str, Any]   # strict json.dumps pass
```

### Does NOT Exist
- ~~`AfterInvokeEvent.question` / `.response` / `.turn_id`~~, ~~`InvokeFailedEvent.question` / `.turn_id`~~ — added here.
- ~~`INVOKE_CONTENT_FIELDS`~~, ~~`INVOKE_CONTENT_EVENTS`~~ — added here.
- ~~`AfterInvokeEvent.data`~~ — never added (spec Non-Goals).
- ~~`InvokeFailedEvent.response`~~ — never added (a failed turn has none).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/events/lifecycle/test_concrete_events.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py#AfterInvokeEvent",
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py#InvokeFailedEvent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- New fields go LAST with `None` defaults (positional order of existing fields unchanged — spec §2).
- `INVOKE_CONTENT_EVENTS` must be defined after both classes (end of module).
- Keep strict JSON: only `Optional[str]` values.

### References in Codebase
- `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` — the FEAT-710 comment style.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the three `AfterInvokeEvent` fields below its `session_id` line — *why*: spec §2 Data Models fixes names, types, order.
2. Insert the two `InvokeFailedEvent` fields below its `session_id` line (the module's last line) — *why*: M5 fields.
3. Append the two constants at the end of the module — *why*: exporters key their redaction on them (spec §3 M3/M6).
4. Add the docstring `Attributes:` lines for every new field — *why*: these are public, documented event fields.
5. Add the tests — *why*: AC1 and `test_after_invoke_event_serializes`.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    session_id: Optional\[str\] = None  # FEAT-710: per-session correlation' invoke.py)
# AFTER — insert below `    session_id: Optional[str] = None  # FEAT-710: per-session correlation` (verified: invoke.py:57)
    question: Optional[str] = None  # FEAT-971: full question of the turn
    response: Optional[str] = None  # FEAT-971: persisted answer text (None for structured-only output)
    turn_id: Optional[str] = None  # FEAT-971: turn identifier for correlation

# occurrences: 3 (verified: grep -c '    session_id: Optional\[str\] = None' invoke.py → lines 30, 57, 84)
# FILL IN: disambiguate — the anchor is the LAST line of the module, inside InvokeFailedEvent:
#     tenant: Optional[str] = None
#     user_id: Optional[str] = None
#     session_id: Optional[str] = None      <- invoke.py:84, insert below
    question: Optional[str] = None  # FEAT-971: full question of the failed turn
    turn_id: Optional[str] = None  # FEAT-971: turn id when assigned before the failure


#: FEAT-971 — conversation-content fields that every exporter ai-parrot ships drops.
INVOKE_CONTENT_FIELDS: frozenset[str] = frozenset({"question", "response"})
#: FEAT-971 — the events whose INVOKE_CONTENT_FIELDS exporters drop (BeforeInvokeEvent is NOT one).
INVOKE_CONTENT_EVENTS: tuple[type, ...] = (AfterInvokeEvent, InvokeFailedEvent)
```
Docstring lines to add — `AfterInvokeEvent` `Attributes:` (after `session_id:` line):
```
        question: Full question of the turn (FEAT-971); in-process only.
        response: Persisted answer text, None for structured-only output (FEAT-971); in-process only.
        turn_id: Turn identifier, equal to the persisted turn's id (FEAT-971).
```
`InvokeFailedEvent` `Attributes:`:
```
        question: Full question of the failed turn (FEAT-971); in-process only.
        turn_id: Turn identifier when assigned before the failure, else None (FEAT-971).
```
**Why this shape**: spec §2 Data Models and New Public Interfaces fix every name, type and default.
`BeforeInvokeEvent` is not touched (its `question` stays truncated at emission).

### `packages/ai-parrot/tests/unit/events/lifecycle/test_concrete_events.py` (MODIFY)
```python
# APPEND at end of file (module-level tests; the file imports AfterInvokeEvent, InvokeFailedEvent,
# TraceContext and json already — verified: test_concrete_events.py:3-15)
from parrot.core.events.lifecycle.events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS


def test_invoke_content_fields_default_none() -> None:
    """FEAT-971 AC1: the new fields default to None; old constructions are unchanged."""
    # FILL IN: build AfterInvokeEvent / InvokeFailedEvent without the new fields; assert each is None


def test_after_invoke_event_serializes() -> None:
    """FEAT-971: to_dict() of an event carrying the three fields passes strict JSON."""
    # FILL IN: AfterInvokeEvent(trace_context=TraceContext.new_root(), question="q"*2000, response="r", turn_id="t");
    #          json.dumps(evt.to_dict()) round-trips; same for InvokeFailedEvent(question=..., turn_id=...)


def test_invoke_content_constants() -> None:
    """FEAT-971: exporters key redaction on these exact values."""
    assert INVOKE_CONTENT_FIELDS == frozenset({"question", "response"})
    assert INVOKE_CONTENT_EVENTS == (AfterInvokeEvent, InvokeFailedEvent)
```
**Why**: AC1 + the M1 test row. Place the import at the top import block if ruff asks (E402).

### FILL IN checklist
- [ ] `invoke.py` — disambiguate the InvokeFailedEvent `session_id` anchor (third occurrence, line 84).
- [ ] `test_invoke_content_fields_default_none` / `test_after_invoke_event_serializes` bodies — bounded by AC1.

---

## Acceptance Criteria

- [ ] AC1 — `AfterInvokeEvent` has `question`, `response`, `turn_id` (`Optional[str]`, default `None`); `InvokeFailedEvent` has `question`, `turn_id`.
- [ ] `INVOKE_CONTENT_FIELDS == frozenset({"question", "response"})`, `INVOKE_CONTENT_EVENTS == (AfterInvokeEvent, InvokeFailedEvent)`.
- [ ] Existing tests in `test_concrete_events.py` still pass.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/events/lifecycle/test_concrete_events.py -q`

---

## Test Specification

See the blueprint block for `test_concrete_events.py` (three tests).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/afterinvoke-event-response.json` → `"in-progress"`
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6114 afterinvoke-event-response verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Fields and constants added; 3 tests added, file passes (76).

**Deviations from spec**: none
