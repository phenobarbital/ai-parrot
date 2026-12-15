# TASK-6494: Model tests for the batch 2 types and the optional rep_id

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6489, TASK-6486
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 5, §4 `test_fsm_input_validation` / `test_fsm_wire_normalization`).
TASK-6489 adds four types and makes `FsmOrder.rep_id` optional. The batch 1 test
`test_order_requires_representative` asserts the opposite and fails after TASK-6489 — this task replaces it
with the v0.6 contract and covers the new types.

---

## Scope

**Ladder**: R7 · reuses the batch 1 test module layout (`test_fieldservice_models.py` @ `be613df9a5`) · est. 0 non-test LOC

- Replace `test_order_requires_representative` with `test_order_rep_id_optional_never_fabricated`.
- Add `test_fso_detail_input_validation` and `test_detail_envelopes_shape_and_defaults`.

**NOT in scope**: toolkit behaviour (TASK-6495); any production code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py` | MODIFY | replace one test, add two |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Already in test_fieldservice_models.py @ be613df9a5 (lines 5-19):
import pytest
from pydantic import ValidationError
from parrot_tools.odoo.models.fieldservice_entities import FsmLocation, FsmOrder
from parrot_tools.odoo.models.fieldservice_envelopes import FsmStageResult, FsmValidationResult
from parrot_tools.odoo.models.fieldservice_inputs import (CompleteFsoInput, CreateReturnDraftInput,
    GetLoadingSummaryInput, GetTodayFsosInput, ReturnLine, ValidateLoadingPickInput)
# EXTEND (created by TASK-6489):
#   fieldservice_envelopes: FsmMoveLine, FsmOrderDetail, FsmPickingDetail
#   fieldservice_inputs:    GetFsoDetailInput
```

### Existing Signatures to Use
```python
# test_fieldservice_models.py @ be613df9a5
def test_order_requires_representative() -> None:   # line 93 — REPLACED by this task
    with pytest.raises(ValidationError):
        FsmOrder(id=5)
def test_envelope_defaults() -> None:               # line 98 — keep
```

### Does NOT Exist
- ~~a shared conftest fixture for FSM types~~ — fixtures stay local to the file (spec §4 Test Data).

---

## Acceptance Criteria

- [ ] `FsmOrder(id=5).rep_id is None`; `FsmOrder(id=5, rep_id=3).rep_id == 3`; a non-int rep (`"x"`) still raises.
- [ ] `GetFsoDetailInput` rejects `0` and `-1`, accepts `1`.
- [ ] `FsmPickingDetail` rejects `picking_type_code="internal"`; defaults `lines == []`, optional fields `None`.
- [ ] `FsmMoveLine.returned_move_id` defaults to `None`; `FsmOrderDetail` defaults `deliveries == returns == []`, `returns_pending is False`, `location is None`.
- [ ] Mutation check: temporarily make `rep_id` required again → `test_order_rep_id_optional_never_fabricated` goes RED (record it in the completion note).

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py#FsmOrder",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmOrderDetail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmPickingDetail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmMoveLine",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py#GetFsoDetailInput"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Extend the two import statements — *why*: test the new types directly from their modules, like batch 1.
2. Replace the batch 1 test — *why*: spec v0.6 changed the contract; a stale test would block the merge tier.
3. Add the two new tests; run the validation command; do the mutation check.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot_tools.odoo.models.fieldservice_envelopes import FsmStageResult, FsmValidationResult' @ be613df9a5)
# REPLACE that line with:
from parrot_tools.odoo.models.fieldservice_envelopes import (
    FsmMoveLine,
    FsmOrderDetail,
    FsmPickingDetail,
    FsmStageResult,
    FsmValidationResult,
)
# and add `GetFsoDetailInput,` to the fieldservice_inputs import block (alphabetical, after CreateReturnDraftInput)
```
```python
# occurrences: 1 (verified: grep -c 'def test_order_requires_representative() -> None:' @ be613df9a5)
# REPLACE that function (3 lines) with:
def test_order_rep_id_optional_never_fabricated() -> None:
    assert FsmOrder(id=5).rep_id is None
    assert FsmOrder(id=5, rep_id=3).rep_id == 3
    with pytest.raises(ValidationError):
        FsmOrder(id=5, rep_id="x")
```
```python
# AFTER — append at end of file, below `def test_envelope_defaults() -> None:` and its body
# occurrences: 1 (verified: grep -c 'def test_envelope_defaults() -> None:' @ be613df9a5)


@pytest.mark.parametrize("bad", [0, -1])
def test_fso_detail_input_validation(bad: int) -> None:
    with pytest.raises(ValidationError):
        GetFsoDetailInput(order_id=bad)
    assert GetFsoDetailInput(order_id=1).order_id == 1


def test_detail_envelopes_shape_and_defaults() -> None:
    # FILL IN: FsmPickingDetail(picking_id=1, state="assigned", picking_type_code="internal") raises;
    #   a valid one has lines == [] and name/location_id/location_dest_id/date_done None;
    #   FsmMoveLine(move_id=1, product_id=2, product_name="P", uom_id=1, demand_qty=1, done_qty=0, state="done")
    #   has returned_move_id None; FsmOrderDetail(order=FsmOrder(id=5)) has deliveries == returns == [],
    #   returns_pending False, location None — bounded by AC 3-4
    ...
```

### FILL IN checklist
- [ ] `test_detail_envelopes_shape_and_defaults` body.
- [ ] Mutation check evidence in the completion note.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`; batch 2 reuses the
   existing branch `feat-FEAT-936-odoo-fieldservice-toolkit`, synced with `origin/dev` by the host first)
2. **Read the spec** at the path listed above for full context (v0.6)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/odoo-fieldservice-toolkit.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6494 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Replaced test_order_requires_representative with test_order_rep_id_optional_never_fabricated; added test_fso_detail_input_validation (parametrized) and test_detail_envelopes_shape_and_defaults. 25 passed. Mutation check: with rep_id made required again, 2 tests went RED (test_order_rep_id_optional_never_fabricated and test_detail_envelopes_shape_and_defaults); restored afterwards, entities file unchanged.

**Deviations from spec**: none
