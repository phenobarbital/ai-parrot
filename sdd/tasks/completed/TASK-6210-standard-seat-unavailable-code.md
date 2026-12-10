# TASK-6210: Add the `standard_seat_unavailable` error code

**Feature**: FEAT-987 — Strong models are strong-only in the sdd-coder roster
**Spec**: `sdd/specs/strong-only-seats.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. After FEAT-987 a `standard` task may find no seat (every available seat is strong). The engine
reports that with a routing block and a `CoderFailure`, and both use closed sets of error codes. This task adds
the code to the two sets so TASK-6212 can use it.

---

## Scope

**Ladder**: R6 · reuses `COMPLEXITY_ERROR_CODES` (`sdd_coder/complexity_models.py:298`), `ERROR_CODES` (`sdd_coder/models.py:51`) · est. 2 LOC

- Add `"standard_seat_unavailable"` to `COMPLEXITY_ERROR_CODES`.
- Add `"standard_seat_unavailable"` to `ERROR_CODES`, next to `"complex_model_unavailable"`.
- Add tests that the code is in both sets and that `ComplexityBlock` accepts it.

**NOT in scope**: using the code anywhere (TASK-6212); any change to `roster.py` or `engine.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | add the code to `COMPLEXITY_ERROR_CODES` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | add the code to `ERROR_CODES` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | two tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.models import ERROR_CODES  # verified: sdd_coder/models.py:51
from parrot.flows.dev_loop.sdd_coder.complexity_models import COMPLEXITY_ERROR_CODES, ComplexityBlock  # verified: sdd_coder/complexity_models.py:298, :313
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:298
COMPLEXITY_ERROR_CODES: frozenset[str] = frozenset(
    {
        "complexity_contract_invalid",
        "complexity_plan_stale",
        "complex_model_unavailable",      # line 302
        "complexity_audit_failed",
    }
)

# :313
class ComplexityBlock(BaseModel):
    task_id: str
    assessment_id: Optional[str] = None
    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)
    # _validate_code (line 333) raises ValueError when code is not in COMPLEXITY_ERROR_CODES

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:51
ERROR_CODES: frozenset[str] = frozenset({...})   # contains "complex_model_unavailable"
```

### Does NOT Exist
- ~~`standard_seat_unavailable`~~ — not present anywhere before this task.
- ~~an enum of error codes~~ — both sets are plain `frozenset[str]`; do not introduce an Enum.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityBlock"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The docstring under `COMPLEXITY_ERROR_CODES` says "The four complexity-specific error codes"; change "four" to
  "five" and keep the rest.
- Do not reorder existing entries.

---

## Implementation Blueprint

### Steps (in order)
1. Add the code to `COMPLEXITY_ERROR_CODES` — *why*: `ComplexityBlock._validate_code` rejects any code outside it.
2. Add the code to `ERROR_CODES` — *why*: it is the closed set for `CoderError.code`, and it mirrors the first set.
3. Add the tests — *why*: a code missing from either set fails only at run time, inside the engine.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        "complex_model_unavailable",' complexity_models.py)
# AFTER — insert below `        "complex_model_unavailable",` (verified: complexity_models.py:302)
        "standard_seat_unavailable",
```
**Why**: the routing block for a standard task with no plain seat needs its own code. Also update the docstring
count below the set from "four" to "five".

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# FILL IN: locate the `"complex_model_unavailable",` entry inside `ERROR_CODES` (the set starts at
#   `ERROR_CODES: frozenset[str] = frozenset(`, models.py:51) with `grep -n '"complex_model_unavailable"' models.py`
#   and insert the next line directly below it, with the same indentation.
        "standard_seat_unavailable",
```
**Why**: keeps the two closed sets in step, as the comment under `COMPLEXITY_ERROR_CODES` requires.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` (MODIFY)
```python
# Append at the end of the file. Reuse the file's existing imports; add only the names that are missing.
def test_standard_seat_unavailable_is_a_known_error_code():
    """FEAT-987: the code is in both closed sets."""
    assert "standard_seat_unavailable" in ERROR_CODES
    assert "standard_seat_unavailable" in COMPLEXITY_ERROR_CODES


def test_complexity_block_accepts_standard_seat_unavailable():
    """FEAT-987: a routing block may carry the new code."""
    block = ComplexityBlock(task_id="TASK-1", code="standard_seat_unavailable", message="no plain seat")
    assert block.code == "standard_seat_unavailable"
```
**Why**: both tests are complete; no FILL IN.

### FILL IN checklist
- [ ] `models.py::ERROR_CODES` — find the insertion line; bounded by "directly below `complex_model_unavailable`".

---

## Acceptance Criteria

- [ ] `"standard_seat_unavailable"` is in `ERROR_CODES` and in `COMPLEXITY_ERROR_CODES`.
- [ ] `ComplexityBlock(..., code="standard_seat_unavailable")` validates.
- [ ] `ruff check` is clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`

---

## Test Specification

The two tests in the blueprint are the full specification.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug strong-only-seats --feature-id FEAT-987`).
2. Verify the Codebase Contract before writing code.
3. Implement from the blueprint; complete the FILL IN marker.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
5. Commit only the files this task lists.

---

## Completion Note


- Task: TASK-6210
- Feature: strong-only-seats
- Implementation SHA: e16aacd81f47af0f7a45aaad1b6dd8a14b9d1eb6
- Closed at (UTC): 2026-12-08T01:02:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| contract_note | models.py needed no edit: ERROR_CODES unions COMPLEXITY_ERROR_CODES (models.py:112). |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 2 (attempt 1 on kimi-k3 failed: model not found, 404) · Duration: 158.3s · Tokens: 89376/9790 |
