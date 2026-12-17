# TASK-6552: Record escalated_from on attempts

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6, data part. Separate from the ladder change (TASK-6553) so the engine edit stays isolated. Covers the field and view half of AC15.

---

## Scope

**Ladder**: R7 · reuses `AttemptRecord` (`models.py:439`) · est. 5 LOC

- Add `AttemptRecord.escalated_from`.
- Keep it in the compact attempt view.
- Test the projection.

**NOT in scope**: setting the field (TASK-6553).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | New field |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | Compact projection |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py` | MODIFY | Projection test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord  # verified: models.py:439
from parrot.flows.dev_loop.sdd_coder.views import project_response  # verified: test_compact_views.py imports it
```

### Existing Signatures to Use
```python
class AttemptRecord(BaseModel)  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:439; last field validation_status at line 490
def _compact_attempt(attempt: Dict[str, Any]) -> Dict[str, Any]  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py; "turns" at line 129
# test module helper: _job_view_with_heavy_attempts(n_tasks: int, turns_per_task: int) -> CoderJobView
```

### Does NOT Exist
- ~~`AttemptRecord.escalated_from`~~ — created here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py#_compact_attempt"
  ]
}
```

---

## Implementation Notes

- The default is the empty string, so old records still load.

---

## Implementation Blueprint

### Steps (in order)
1. Add the field.
2. Project it.
3. Add the test.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# occurrences: 1 — AFTER `    validation_status: str = ""` (models.py:490) and its docstring line
    escalated_from: str = ""
    """FEAT-1040: label of the plain seat whose failure sent this standard task to a strong seat; empty otherwise."""
```
### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` (MODIFY)
```python
# occurrences: 1 — AFTER `        "turns": attempt.get("turns"),` (views.py:129)
        "escalated_from": attempt.get("escalated_from", ""),
```

### FILL IN checklist
- [ ] none

---

## Acceptance Criteria

- [ ] The field defaults to empty and survives full and compact views.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py -q`

---

## Test Specification

`test_compact_attempt_keeps_escalated_from`, before `test_compact_keeps_native_retry_reservation` (line 215): set the field on one attempt, project with `mode="compact"`, assert the value.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6552
- Feature: sdd-complexity-blast-scope
- Implementation SHA: ae897a1f2e8fe7c585f27ea6a0b26d727b92e762
- Closed at (UTC): 2026-12-17T00:11:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 62.6s · Tokens: 443830/2570 |
