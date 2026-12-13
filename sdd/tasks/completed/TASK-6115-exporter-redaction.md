# TASK-6115: Fan-out and ledger drop invoke content

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6114
**Assigned-to**: unassigned

---

## Context

Spec §2 (exporters), Module 3, G3, AC7–AC9, AC15, AC20. The usage fan-out to the EventBus and the
autonomous ledger serialize whole events; they must not publish/store the new `question`/`response`
content, while keeping `turn_id`, and the ledger must keep storing `BeforeInvokeEvent.question`
exactly as today (Q7, resolved).

---

## Scope

**Ladder**: R6 · reuses `FORWARD_DENYLIST` (`fanout.py:28`) and `LedgerEvent.from_lifecycle` (`ledger.py:139`) · est. ~8 LOC

- `fanout.py`: `FORWARD_DENYLIST` becomes `frozenset({"error_message"}) | INVOKE_CONTENT_FIELDS`.
- `ledger.py`: in `LedgerEvent.from_lifecycle`, after `d = evt.to_dict()`, when
  `isinstance(evt, INVOKE_CONTENT_EVENTS)`, drop every key of `INVOKE_CONTENT_FIELDS` from `d`.
- Tests: `test_fanout_drops_invoke_content`, the fan-out half of `test_exporters_drop_failed_question`
  in `test_event_fanout.py`; `test_ledger_event_drops_invoke_content`,
  `test_ledger_event_keeps_before_invoke_question`, the ledger half of
  `test_exporters_drop_failed_question` in `test_ledger_models.py`.

**NOT in scope**: the webhook exporter (TASK-6116); filling the fields (TASK-6117..6119); any change to
`redact_usage_event`'s logic or `FORWARDED_EVENTS`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/observability/fanout.py` | MODIFY | denylist union |
| `packages/ai-parrot-server/src/parrot/autonomous/ledger.py` | MODIFY | class-scoped key removal |
| `packages/ai-parrot/tests/unit/observability/test_event_fanout.py` | MODIFY | fan-out tests |
| `packages/ai-parrot-server/tests/test_ledger_models.py` | MODIFY | ledger tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.core.events.lifecycle.events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS  # created by TASK-6114
from parrot.core.events.lifecycle import LifecycleEvent, get_global_registry   # verified: ledger.py:40
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent, BeforeInvokeEvent  # verified: fanout.py:18-23 / test_event_fanout.py:12-16
from parrot.observability.fanout import redact_usage_event                     # verified: test_event_fanout.py:18
from navigator_eventbus.lifecycle.base import TraceContext                     # verified: test_ledger_models.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/observability/fanout.py
FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})          # line 28
FORWARDED_EVENTS: tuple[type, ...] = (AfterInvokeEvent, InvokeFailedEvent, AfterClientCallEvent, ClientCallFailedEvent)  # lines 29-34
def redact_usage_event(event: Any) -> Optional[dict[str, Any]]:          # line 41 — filters FORWARD_DENYLIST keys

# packages/ai-parrot-server/src/parrot/autonomous/ledger.py
class LedgerEvent(BaseModel):
    @classmethod
    def from_lifecycle(cls, evt: LifecycleEvent) -> "LedgerEvent":     # line 126
        d = evt.to_dict()                                                # line 139
        ...                                                              # event_data=d at line 151
# LedgerRecorder.start subscribes to every LifecycleEvent               # line 752
```

### Does NOT Exist
- ~~a content denylist in `ledger.py`~~ — added here, scoped by `INVOKE_CONTENT_EVENTS`.
- ~~`BeforeInvokeEvent` in `FORWARDED_EVENTS`~~ — the fan-out never forwards it.
- ~~`question`/`response` fields on `AfterClientCallEvent`/`ClientCallFailedEvent`~~ — so a global denylist is safe for the fan-out.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/observability/fanout.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/autonomous/ledger.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/observability/test_event_fanout.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_ledger_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/observability/fanout.py#redact_usage_event",
    "sym:packages/ai-parrot-server/src/parrot/autonomous/ledger.py#LedgerEvent.from_lifecycle"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Ledger: filter ONLY for `INVOKE_CONTENT_EVENTS`; every other class (BeforeInvokeEvent included) keeps
  `event_data` byte-for-byte (G3, AC8, AC20).
- `turn_id` is never dropped (AC9, AC15).
- FEAT-973 does not touch these files.

---

## Implementation Blueprint

### Steps (in order)
1. fanout.py: import the constant and widen `FORWARD_DENYLIST` — *why*: `redact_usage_event` already filters by it.
2. ledger.py: import both constants; filter `d` for invoke events only — *why*: the recorder sees every event class.
3. Add the tests — *why*: AC7–AC9, AC15, AC20.

### `packages/ai-parrot/src/parrot/observability/fanout.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'FORWARD_DENYLIST: frozenset\[str\] = frozenset({"error_message"})' fanout.py)
# REPLACE `FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})` (verified: fanout.py:28)
FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"}) | INVOKE_CONTENT_FIELDS  # FEAT-971
# and add to the imports (below the `from parrot.core.events.lifecycle.events import (...)` block, fanout.py:18-23):
from parrot.core.events.lifecycle.events.invoke import INVOKE_CONTENT_FIELDS
```
**Why**: spec M3 — the fan-out forwards only After/Failed invoke and client-call events.

### `packages/ai-parrot-server/src/parrot/autonomous/ledger.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        d = evt.to_dict()' ledger.py)
# AFTER — insert below `        d = evt.to_dict()` (verified: ledger.py:139)
        if isinstance(evt, INVOKE_CONTENT_EVENTS):
            # FEAT-971: conversation content stays in-process; BeforeInvokeEvent.question is still stored (G3).
            for key in INVOKE_CONTENT_FIELDS:
                d.pop(key, None)
# and below `from parrot.core.events.lifecycle import LifecycleEvent, get_global_registry` (ledger.py:40):
from parrot.core.events.lifecycle.events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS
```
**Why**: spec M3 Interface Skeleton, class-scoped (Codex round 1, finding 6).

### `packages/ai-parrot/tests/unit/observability/test_event_fanout.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_redaction_drops_error_message() -> None:' test_event_fanout.py)
# AFTER the body of `def test_redaction_drops_error_message() -> None:` (verified: test_event_fanout.py:73-76)
def test_fanout_drops_invoke_content() -> None:
    """FEAT-971 AC7/AC9: no question/response on the bus; turn_id kept."""
    # FILL IN: redact_usage_event(AfterInvokeEvent(trace_context=None, question="q", response="r", turn_id="t"))
    #          → payload has no "question"/"response" and payload["turn_id"] == "t"


def test_exporters_drop_failed_question() -> None:
    """FEAT-971 AC15 (fan-out half): InvokeFailedEvent question dropped, turn_id kept."""
    # FILL IN: same with InvokeFailedEvent(trace_context=None, question="q", turn_id="t")
```
Add `AfterInvokeEvent`, `InvokeFailedEvent` to the import block at `test_event_fanout.py:12-16`.

### `packages/ai-parrot-server/tests/test_ledger_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_from_lifecycle_event_data_contains_event_class_key(self):' test_ledger_models.py)
# AFTER the body of that method (test_ledger_models.py:81-89), inside class TestLedgerEvent:
    def test_ledger_event_drops_invoke_content(self):
        """FEAT-971 AC8/AC9: After event stored without question/response, with turn_id."""
        # FILL IN: LedgerEvent.from_lifecycle(AfterInvokeEvent(trace_context=TraceContext(trace_id="t", span_id="s"),
        #          question="q", response="r", turn_id="T")).event_data — no question/response, turn_id == "T"

    def test_exporters_drop_failed_question(self):
        """FEAT-971 AC15 (ledger half)."""
        # FILL IN: same for InvokeFailedEvent(question="q", turn_id="T")

    def test_ledger_event_keeps_before_invoke_question(self):
        """FEAT-971 AC20 / Q7: BeforeInvokeEvent.question is still stored."""
        # FILL IN: LedgerEvent.from_lifecycle(BeforeInvokeEvent(..., question="q")).event_data["question"] == "q"
```
Import `AfterInvokeEvent, InvokeFailedEvent, BeforeInvokeEvent` from `parrot.core.events.lifecycle.events`
inside the tests (the file does local `from parrot.autonomous.ledger import LedgerEvent`, e.g. line 83).

### FILL IN checklist
- [ ] fan-out test bodies — AC7, AC9, AC15.
- [ ] ledger test bodies — AC8, AC9, AC15, AC20.

---

## Acceptance Criteria

- [ ] AC7 — bus payload of `AfterInvokeEvent` has neither `question` nor `response`.
- [ ] AC8 — ledger `event_data` of After/InvokeFailed has neither; other classes unchanged.
- [ ] AC9 / AC15 — both exporters keep `turn_id`; drop InvokeFailedEvent `question`.
- [ ] AC20 — `BeforeInvokeEvent.question` still stored by the ledger.
- [ ] `ruff check` clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/observability/test_event_fanout.py -q`
- `pytest packages/ai-parrot-server/tests/test_ledger_models.py -q`

---

## Test Specification

See the blueprint blocks (five tests).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`).
2. Read the spec. 3. TASK-6114 must be `done`. 4. Verify the Codebase Contract.
5. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
6. Implement from the blueprint. 7. Run the Validation Commands. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6115 afterinvoke-event-response verified`. 10. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Denylist union + class-scoped ledger filter; 5 tests.

**Deviations from spec**: none
