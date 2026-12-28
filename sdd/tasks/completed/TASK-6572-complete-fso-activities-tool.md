# TASK-6572: New tool `complete_fso_activities` and its surface tests

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6571
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 (second half) and Module 5 surface edits: G3 — mark a batch of activities done under ONE approval,
attributed to the representative, WITHOUT completing the order. Reuses everything TASK-6571 added
(`_activity_snapshot`, `_order_refusal`, `_state_changed_since(check_returns=False)`).

---

## Scope

**Ladder**: R7 · reuses `_order_refusal`, `_activity_snapshot` (TASK-6571), `_confirm_rep` :510, `activities.*` (TASK-6569/6570) · est. ~30 LOC of M3

- Add `complete_fso_activities(order_id, activity_ids)` with `@requires_permission("odoo.write")` and
  `@tool_schema(CompleteFsoActivitiesInput)`; result `FsmActivitiesResult` per §2.11.
- Pending returns do NOT apply (§2.3); revalidation uses `compare_required=False` (§2.7).
- Surface edits in `test_fieldservice_toolkit.py`: `BATCH2` gains `odoo_complete_fso_activities`; the permission test
  asserts its `odoo.write`.
- Tool tests appended to `test_fieldservice_activities.py`, including the fail-closed approval matrix for BOTH
  activity-writing entry points.

**NOT in scope**: changes to `complete_fso` (TASK-6571); docs (TASK-6573); any cancel tool (forbidden).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | new public tool + import of its input/result |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | MODIFY | BATCH2 + permission assertion |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | MODIFY | tool tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.decorators import requires_permission, tool_schema   # verified: fieldservice.py:21
from .models.fieldservice_envelopes import (...)   # verified: fieldservice.py:28 — add FsmActivitiesResult
from .models.fieldservice_inputs import (...)      # verified: fieldservice.py:37 — add CompleteFsoActivitiesInput
from parrot.human import InteractionStatus         # verified: test_fieldservice_toolkit.py:12 (tests)
```

### Existing Signatures to Use
```python
# fieldservice.py (after TASK-6571)
async def _activity_snapshot(self, order_id: int) -> tuple[list[FsmActivity], str | None]
async def _order_refusal(self, order_id, before, *, tool: Literal["complete", "activities"], with_activities: bool) -> tuple[str, list[str]] | None
async def _state_changed_since(self, order_id, before, *, check_returns: bool = True) -> bool
async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool          # :510
async def _read_order_stage(self, order_id: int) -> dict[str, Any]                       # :534
# public async methods become tools named "odoo_<method>" (AbstractToolkit; see BATCH1/BATCH2 in the toolkit tests)
# tests/odoo/test_fieldservice_toolkit.py
BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft"}                              # :107
def test_write_tool_carries_permission_metadata() -> None:                                # :193 (assert at :195)
def _approval(status=InteractionStatus.COMPLETED, value: Any = True, timed_out: bool = False) -> MagicMock   # :66
```

### Does NOT Exist
- ~~`complete_fso_activities`~~, ~~`odoo_complete_fso_activities`~~ — created here.
- ~~`cancel_fso_activity` or any cancel tool~~ — must never exist (AC10).
- ~~an `already_done` outcome~~ — removed (§2.11).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the imports — *why*: §3 M4.
2. Add the tool right after `complete_fso`'s helpers, before the returns section — *why*: keeps completion code together.
3. Edit the surface tests — *why*: spec §6 rows :107 and :195.
4. Append tool tests — *why*: spec §4 rows `test_order_refusal_table` (activities column), `test_single_approval_names_everything` (activities tool), `test_activities_result_table`, `test_activity_tools_fail_closed_on_approval`, `test_surface_includes_new_tool`.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    # ------------------------------------------------------------------ returns (v0.6)' fieldservice.py) — :680
# BEFORE that line:
    @requires_permission("odoo.write")
    @tool_schema(CompleteFsoActivitiesInput)
    async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult:
        """Mark activities of a field service order as done after the representative's approval.

        One approval covers the whole batch and names every activity and the user recorded as having completed
        them. Refused before approval when the order is missing, outside the company, closed or without a
        representative, or when an id is unknown, not todo or unnamed. Activities are read back after each write
        and never replayed. This tool never completes the order and never cancels an activity.
        """
        data = CompleteFsoActivitiesInput(order_id=order_id, activity_ids=activity_ids)
        # FILL IN: _read_order_stage → not_found error; _order_refusal(tool="activities", with_activities=True);
        #   _activity_snapshot (warning → error); activities.refuse_activities(require_all_required=False);
        #   activities.representative_user; summary "Mark activities of field service order <name> (#<id>) as done:
        #   <summary_items>. Recorded as completed by <rep|integration user (representative's user not found)>.";
        #   ONE _confirm_rep(rep_id, "complete_fso_activities", summary) → denied approval_not_granted;
        #   _state_changed_since(check_returns=False) → conflict stage_changed_after_approval;
        #   re-snapshot + changed_after_approval(compare_required=False) → conflict activities_changed_after_approval;
        #   apply_activities(...); status/activities_applied per the §2.11 table — bounded by AC3–AC7, AC9, AC9b
```
**Why**: same building blocks as `complete_fso`, minus the returns gate and the order step (§2.3, §2.11). Add
`FsmActivitiesResult` and `CompleteFsoActivitiesInput` to the existing import blocks (:28, :37).

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` (MODIFY)
```python
# occurrences: 1 — 'BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft"}' (:107) → REPLACE:
BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft", "odoo_complete_fso_activities"}
# occurrences: 1 — '    assert tools["odoo_complete_fso"]._required_permissions == frozenset({"odoo.write"})' (:195) → AFTER:
    assert tools["odoo_complete_fso_activities"]._required_permissions == frozenset({"odoo.write"})
```

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (MODIFY)
```python
# AFTER — append (reuse _activity_routes from TASK-6571)
@pytest.mark.parametrize("approval", ["rejected", "timeout", "no_route", "not_true", "raises"])
@pytest.mark.parametrize("entry", ["complete_fso", "complete_fso_activities"])
async def test_activity_tools_fail_closed_on_approval(entry: str, approval: str) -> None:
    # FILL IN: build the approval double per case; call the method directly; assert no action_done, no write of
    #   completed_by, no action_complete in _calls(...)
    ...

# FILL IN: test_activities_tool_refusal_table, test_activities_tool_single_approval_summary,
#   test_activities_result_table (all done / some then error / first error / first unknown → status + activities_applied),
#   test_activities_tool_ignores_pending_returns, test_surface_has_no_cancel_tool
```

### FILL IN checklist
- [ ] `complete_fso_activities` body — bounded by §2.3–2.11, AC3–AC10
- [ ] tests above — every case asserts the write calls, not only the status

---

## Acceptance Criteria

- [ ] `odoo_complete_fso_activities` is in the tool surface with `odoo.write`; no cancel tool exists.
- [ ] Exactly one approval per call; every non-approval writes nothing (both entry points, direct calls).
- [ ] `ruff check` and `black --check --line-length 120` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py -q`
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`).
2. TASK-6571 must be `done` in `sdd/tasks/index/odoo-fso-activities.json`.
3. Re-verify the contract, implement, run the Validation Commands, commit only the listed files.
4. Close with `parrot sdd task close TASK-6572 odoo-fso-activities verified`.

---

## Completion Note

Implemented per spec: new tool complete_fso_activities with _activities_preflight helper; _completion_summary gained completes_order kw. Surface/permission test edits done. 212 odoo tests pass; ruff clean, black clean on changed files. Fail-closed matrix covers both entry points. Sequential fallback. Close: no omissions.
