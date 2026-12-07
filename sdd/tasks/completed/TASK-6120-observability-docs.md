# TASK-6120: Document invoke-event content in the observability wiki

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6115, TASK-6116, TASK-6119
**Assigned-to**: unassigned

---

## Context

Spec §10 Documentation (policy `required`). Once the fields, exporters, webhook and emission rules are
in place, `wiki/architecture/10-observability.md` must describe them so a host (navigator-report-builder
FEAT-36 M8) can build its audit subscriber from the page. The API module
`parrot.core.events.lifecycle.events.invoke` is documented by its docstrings (TASK-6114).

---

## Scope

**Ladder**: R1 · documentation only, reuses the existing chapter · est. ~60 lines of Markdown

- Add `## 10.5 Invoke events carry the turn (question, response, turn id)` after
  `## 10.4 Lifecycle & graceful flush` (line 130; the file has 164 lines), covering every bullet of
  spec §10 Pages:
  - `AfterInvokeEvent.question/response/turn_id`, `InvokeFailedEvent.question/turn_id`; in-process only.
  - `response` = persisted answer (post-OUTPUT in `ask`/`conversation`, streamed text in `ask_stream`),
    `None` for structured output; `turn_id` = the bot's persisted turn id.
  - Exporters: usage fan-out drops `question`/`response`; the ledger drops them only for
    After/InvokeFailed (`BeforeInvokeEvent.question` still stored); exported
    `parrot.core.events.lifecycle.WebhookSubscriber` posts them as `null` — import it from there, not
    from `navigator_eventbus`; a host that serializes whole events must drop them or accept storing them.
  - Terminal-event rule: exactly one of After/Failed per invocation; absorbed stream errors are
    `AfterInvokeEvent`; caller close is `InvokeFailedEvent(error_type="GeneratorExit")`; slash-command /
    direct-skill replies emit nothing; terminal events reach every subscriber even under cancellation.
  - Why `TurnCompletedEvent` is not the audit event.
  - A short example subscriber that writes a turn log.

- Append `test_observability_page_documents_invoke_content` to `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` (the feature's Validation Contract file; precedent for the shape: `packages/ai-parrot/tests/bots/test_resilience_docs.py`, FEAT-968). It lives there, not in a new docs test module, because the approved spec's Validation Contract lists that file and not a docs one.

**NOT in scope**: any code change; other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/architecture/10-observability.md` | MODIFY | new §10.5 |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | MODIFY | append the documentation contract test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# used in the doc example (verify each exists after TASK-6114/6116 merged)
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent
from parrot.core.events.lifecycle import WebhookSubscriber        # FEAT-971 subclass (TASK-6116)
```

### Existing Signatures to Use
```python
# navigator_eventbus EventRegistry.subscribe(event_type, callback, *, where=None, forward_to_bus=False, ...)
# bot.events — the bot's EventRegistry (used by base.py `await self.events.emit(`)
```

### Does NOT Exist
- ~~`AfterInvokeEvent.data`~~ — never document it.
- ~~`InvokeFailedEvent.response`~~.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/architecture/10-observability.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Match the chapter's existing style (numbered `## 10.x` headings, short paragraphs, fenced examples).
- Describe what shipped; if an implementation task recorded a deviation in its Completion Note, follow
  the code, not the spec.
- FEAT-973 does not touch this file.

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-6114..6119 Completion Notes for deviations.
2. Insert §10.5 after the §10.4 section body (before end of file if §10.4 is last).
3. Append the documentation contract test.
4. Run the Validation Commands and the techwiki check.

### `wiki/architecture/10-observability.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^## 10.4 Lifecycle & graceful flush' wiki/architecture/10-observability.md → line 130) -->
<!-- AFTER the §10.4 section body (file ends at line 164): -->
## 10.5 Invoke events carry the turn (question, response, turn id)

<!-- FILL IN: prose + a value table + the exporter table + the terminal-event rule + the example
     subscriber, bounded by spec §10 Pages (every bullet listed in Scope). -->
```

### `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` (MODIFY)
```python
# APPEND at end of file (module created by TASK-6117, extended by TASK-6118/6119).
# Add `from pathlib import Path` to the top import block.
_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "wiki").is_dir())
_OBS_PAGE = _ROOT / "wiki/architecture/10-observability.md"


def test_observability_page_documents_invoke_content() -> None:
    """FEAT-971 AC11: §10.5 of the observability page names the shipped behaviour."""
    text = _OBS_PAGE.read_text()
    assert "## 10.5" in text
    for symbol in ("AfterInvokeEvent", "InvokeFailedEvent", "turn_id", "INVOKE_CONTENT_FIELDS",
                   "WebhookSubscriber", "GeneratorExit", "TurnCompletedEvent", "BeforeInvokeEvent"):
        assert symbol in text
```
**Why**: the techwiki check is not a registered test runner; this test is the task's runnable gate (same shape as TASK-6082).

### FILL IN checklist
- [ ] §10.5 content — every bullet of spec §10 Pages.

---

## Acceptance Criteria

- [ ] Every bullet of spec §10 Pages is covered.
- [ ] The example imports resolve against the merged code.
- [ ] `parrot sdd techwiki check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py::test_observability_page_documents_invoke_content -q`

Also run (acceptance, not a registered test runner):
`parrot sdd techwiki check --spec sdd/specs/afterinvoke-event-response.spec.md --root .`

---

## Test Specification

`test_observability_page_documents_invoke_content` (blueprint above) plus the techwiki check.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`).
2. Read the spec §10. 3. TASK-6115, TASK-6116, TASK-6119 must be `done`.
4. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
5. Write §10.5. 6. Run the Validation Commands. 7. Commit only the listed files.
8. `parrot sdd task close TASK-6120 afterinvoke-event-response verified`. 9. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Section 10.5 added; techwiki check ok.

**Deviations from spec**: none
