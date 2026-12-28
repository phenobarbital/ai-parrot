# TASK-6571: Toolkit wiring — activity snapshot, detail, refusal split and complete_fso(activity_ids)

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6570
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 (first half) + the `fieldservice.py` import half of Module 4: G1 (detail), G2 (gate), G4 (activities
and order under ONE approval), G5 (outcomes kept). Implements §2.1 completeness read, §2.2, §2.3 table, §2.4, §2.5,
§2.6, §2.7 and §2.10 for `complete_fso`. The new tool `complete_fso_activities` is TASK-6572.

---

## Scope

**Ladder**: R7 · reuses `get_fso_detail` :322, `_refuse_complete` :580, `_state_changed_since` :596, `complete_fso` :606, `_confirm_rep` :510, `_get_fields_metadata` (toolkit.py:307), `_read_one` (toolkit.py:294) · est. ~80 LOC of M3's ~110

- Import the activities module and the new models in `fieldservice.py`.
- Add `_activity_snapshot` (capability-aware: probes `fsm.activity` and `fsm.order.order_activity_ids`, reads the
  relation with its OWN `_read_one`, compares ids — §2.1). `_ORDER_FIELDS` and `_read_order_stage` stay UNCHANGED.
- `get_fso_detail`: add `activities`, `activities_pending`, append the snapshot warning (§2.2).
- Split `_refuse_complete` into async `_order_refusal` (shared, §2.3 table) + complete-only checks.
- `_state_changed_since(..., check_returns: bool = True)`.
- `complete_fso(order_id, activity_ids=None)`: validate via `CompleteFsoInput` first; snapshot; refusals; author;
  ONE approval with the §2.6 summary; revalidation (§2.7, `compare_required=True`); `apply_activities`; §2.10 result.
- Toolkit-level tests appended to `test_fieldservice_activities.py`; update the ONE existing detail assertion whose
  expected warnings now include `activities_unsupported`.

**Decomposition clarification (AC2 wins over §2.4's "plus the warning")**: `complete_fso` WITHOUT `activity_ids` on an
Odoo where activities are `unsupported` behaves exactly as today — no extra warning — so the ~12 existing
`complete_fso` tests asserting exact warning lists stay unchanged. `unreadable` without ids proceeds (fail-open, Odoo
stays the authority) and appends `activities_unreadable`. `get_fso_detail` always reports the warning (AC1).

**NOT in scope**: `complete_fso_activities`, BATCH2/permission test edits (TASK-6572); docs (TASK-6573).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | imports, snapshot, detail, refusal split, complete_fso |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | MODIFY | toolkit-level tests |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | MODIFY | one expected-warnings assertion (detail) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any                                            # verified: fieldservice.py:9 — becomes `from typing import Any, Literal`
from collections.abc import Sequence                               # stdlib — for the activity_ids keyword
from . import fieldservice_returns as returns                     # verified: fieldservice.py:26 — add the sibling below it
from . import fieldservice_activities as activities              # NEW import, created by TASK-6569/6570
from .models.fieldservice_entities import FsmLocation, FsmOrder   # verified: fieldservice.py:27 (add FsmActivity)
from .models.fieldservice_envelopes import (                      # verified: fieldservice.py:28 (add FsmActivityOutcome)
from .models.fieldservice_inputs import (                         # verified: fieldservice.py:37 (CompleteFsoInput at :38)
# tests (relative, enabled by tests/odoo/__init__.py from TASK-6568):
from .test_fieldservice_toolkit import _fake_transport, _approval, _make_fieldservice_toolkit, _calls, _complete_routes
#   verified: test_fieldservice_toolkit.py:46, :66, :77, :91, :471
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py
def _server_answered(exc: Exception) -> bool                                 # :106
def _user_error_message(exc: Exception) -> str | None                        # :137
_ORDER_FIELDS = [...]                                                        # :56  — DO NOT CHANGE
async def get_fso_detail(self, order_id: int) -> FsmOrderDetail              # :322; returns_pending kwarg at :340
async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool   # :510
async def _read_order_stage(self, order_id: int) -> dict[str, Any]           # :534 — DO NOT CHANGE
async def _stage_flags(self, stage: Any) -> tuple[str | None, bool]          # :538
def _stage_result(order_id, status, before, **extra) -> FsmStageResult       # :575 (staticmethod)
async def _refuse_complete(self, order_id, before) -> FsmStageResult | None  # :580
async def _returns_pending(self, order_id: int) -> bool                      # :556
async def _state_changed_since(self, order_id, before) -> bool               # :596
async def complete_fso(self, order_id: int) -> FsmStageResult                # :606 (decorators :604-605)
async def _after_failed_complete(self, order_id, before, exc) -> FsmStageResult   # :637 — unchanged
async def _verify_completed(self, order_id, before) -> FsmStageResult        # :662 — unchanged
# toolkit.py
async def _read_one(self, model, record_id, fields=None) -> dict[str, Any]   # :294 ({} when missing)
async def _get_fields_metadata(self, model: str) -> dict[str, Any]           # :307 (cache :314-315, success only)
```

### Does NOT Exist
- ~~`order_activity_ids` in `_ORDER_FIELDS` or in `_read_order_stage`~~ — must stay absent (codex3 28: would break an Odoo without the addon and `create_return_draft` :951).
- ~~input validation by `tool_schema`~~ — instantiate `CompleteFsoInput` yourself (`decorators.py:44`).
- ~~`FsmStageResult.activities` before TASK-6568~~ — now exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit.get_fso_detail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._refuse_complete",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._state_changed_since",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit.complete_fso"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `fieldservice.py` is ~965 lines: logic goes to private helpers (`_activities_gate`, `_complete_activities`),
  `complete_fso` stays ≤ 60 lines and complexity ≤ 10.
- `_confirm_rep` exactly once per call; the summary names order, every activity with id, and the author (§2.6).
- `applied` keeps its FEAT-936 meaning; `activities_applied` per §2.10 (`True` when any done, `False` none
  committed, `None` unknowable).
- Never `action_cancel`; never replay; the existing `action_complete` path is reused unchanged and its result is
  copied with `model_copy(update={"activities": ..., "activities_applied": True})`.

---

## Implementation Blueprint

### Steps (in order)
1. Imports — *why*: §3 M4.
2. `_activity_snapshot` — *why*: §2.1 single evidence path for detail, gate and revalidation.
3. Detail fields — *why*: G1/§2.2.
4. Refusal split + `check_returns` — *why*: §2.3 table must serve both tools.
5. `complete_fso` rework — *why*: G2, G4, §2.10.
6. Tests — *why*: spec §4 M3 rows.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from . import fieldservice_returns as returns' fieldservice.py) — :26
# AFTER:
from . import fieldservice_activities as activities
# occurrences: 1 — 'from .models.fieldservice_entities import FsmLocation, FsmOrder' (:27) → add FsmActivity
# occurrences: 1 — '    FsmStageResult,' (:33) → add '    FsmActivityOutcome,' to that import block (alphabetical)
# occurrences: 1 — '    CompleteFsoInput,' (:38) unchanged (already imported)

# occurrences: 1 — BEFORE `    async def _refuse_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult | None:` (:580)
    async def _activity_snapshot(self, order_id: int) -> tuple[list[FsmActivity], str | None]:
        """(activities, warning) — warning ∈ {None, 'activities_unsupported', 'activities_unreadable'} (§2.1).

        Probes fsm.activity and fsm.order.order_activity_ids via _get_fields_metadata (only successes are cached),
        reads the relation with its own _read_one('fsm.order', order_id, ['order_activity_ids']) and the activities
        with activities.read_activities; returned ids != that list → 'activities_unreadable'.
        Never touches _ORDER_FIELDS or _read_order_stage.
        """
        # FILL IN: exceptions from either probe/read → ([], "activities_unreadable");
        #   support_status unsupported or relation absent → ([], "activities_unsupported") — bounded by §2.1, AC1

    async def _order_refusal(
        self, order_id: int, before: dict[str, Any], *, tool: Literal["complete", "activities"], with_activities: bool
    ) -> tuple[str, list[str]] | None:
        """§2.3 table minus returns_pending; awaits _stage_flags (:538). None = may proceed."""
        # FILL IN: out_of_company; Completed → ("already_complete", []) only for tool=="complete" and not
        #   with_activities, else ("conflict", ["order_closed"]); other closed → complete: ("conflict",
        #   ["order_closed_not_completed"]), activities: ("conflict", ["order_closed"]); no person → ("denied", ["no_representative"])

# _refuse_complete (:580): keep signature + add `activity_ids: Sequence[int] = ()` keyword; body =
#   _order_refusal(tool="complete", with_activities=bool(activity_ids)) → _stage_result(...) (already_complete keeps
#   stage_id=before["stage_id"]); then returns_pending (unchanged); activity gate lives in complete_fso (needs snapshot).
# _state_changed_since (:596): add `*, check_returns: bool = True`; skip _returns_pending when False.

# get_fso_detail (:322): after the pickings read:
#   acts, act_warning = await self._activity_snapshot(order_id)
#   FsmOrderDetail(..., activities=acts, activities_pending=[a.name or "" for a in activities.pending_required(acts)],
#                  warnings=[*warnings, act_warning] if act_warning else warnings)

# complete_fso (:606) — signature becomes:
    async def complete_fso(self, order_id: int, activity_ids: list[int] | None = None) -> FsmStageResult:
        """Complete a field service order, and mark the listed activities done, after ONE approval.

        Refused before approval while a required activity would remain todo (activities_pending). Blocked while
        returns are pending. Activities are completed first (read back, never replayed); only when all are done is
        action_complete called. Never cancels an activity and never writes stage_id directly.
        """
        data = CompleteFsoInput(order_id=order_id, activity_ids=activity_ids or [])
        # FILL IN: existing flow + §2.4 gate (refuse_activities(require_all_required=True), unsupported/unreadable
        #   with ids → error), representative_user when ids, §2.6 summary, one _confirm_rep, _state_changed_since,
        #   re-snapshot + changed_after_approval(compare_required=True) → conflict activities_changed_after_approval,
        #   apply_activities(self._execute, ..., answered=_server_answered, user_message=_user_error_message),
        #   any not done → _stage_result(order_id, "partial", before, activities=..., activities_applied=...),
        #   else existing action_complete path + model_copy — bounded by §2.10 and AC2, AC5–AC8
```
**Why this shape**: the evidence for activities comes from one helper used by detail, gate and revalidation, and the
existing order reads are untouched so an Odoo without the addon behaves exactly as before.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    assert detail.location is None and detail.warnings == ["kiosk_unreadable"]') — :1158
# REPLACE with:
    assert detail.location is None and detail.warnings == ["kiosk_unreadable", "activities_unsupported"]
```
**Why**: the fake transport answers an unrouted `fields_get` with `[]` → unsupported; AC1 requires the detail to say so.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (MODIFY)
```python
# AFTER — append; relative import of the existing fakes goes to the import block:
from .test_fieldservice_toolkit import _approval, _calls, _complete_routes, _fake_transport, _make_fieldservice_toolkit


def _activity_routes(base: dict, acts: list[dict], *, relation: list[int] | None = None) -> dict:
    """Add fsm.activity fields_get/search_read/action_done/write/read, fsm.order fields_get + read of
    order_activity_ids, fsm.person/res.users reads to a routes dict (stateful)."""
    # FILL IN
    ...

# FILL IN one test per spec §4 row owned by M3 here:
#   test_detail_lists_activities_and_pending, test_detail_activities_unsupported, test_detail_activities_unreadable_not_cached,
#   test_detail_zero_activities_supported, test_snapshot_incomplete_is_unreadable,
#   test_existing_complete_unchanged_without_activity_routes, test_no_addon_keeps_existing_reads,
#   test_complete_refused_before_approval_when_required_pending, test_optional_pending_does_not_block,
#   test_activity_ids_with_unreadable_activities_refused, test_input_validation_direct_call (complete_fso path),
#   test_order_refusal_table (complete_fso rows), test_single_approval_names_everything (complete_fso),
#   test_activity_changed_after_approval_is_conflict, test_renamed_activity_after_approval_is_conflict,
#   test_complete_with_activities_then_order, test_activities_kept_when_order_step_fails,
#   test_activities_kept_when_order_commit_then_raise, test_partial_never_completes_order
```

### FILL IN checklist
- [ ] `_activity_snapshot`, `_order_refusal`, the `_refuse_complete`/`_state_changed_since` edits, detail fields, `complete_fso` flow — bounded by §2.1–2.10, AC1–AC8
- [ ] the listed tests — every assertion on writes checks `_calls(transport, "action_done"|"write"|"action_complete")`

---

## Acceptance Criteria

- [ ] All existing tests in `test_fieldservice_toolkit.py` pass with only the one assertion changed above.
- [ ] `complete_fso(order_id)` on an Odoo without activities behaves exactly as before (AC2).
- [ ] One approval per call; nothing written before approval; outcomes kept on every result.
- [ ] `ruff check` and `black --check --line-length 120` clean; `complete_fso` ≤ 60 lines.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py -q`
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`).
2. TASK-6570 must be `done` in `sdd/tasks/index/odoo-fso-activities.json`.
3. Re-verify the contract (line numbers may have moved after TASK-6568), implement, run the Validation Commands,
   commit only the listed files.
4. Close with `parrot sdd task close TASK-6571 odoo-fso-activities verified`.

---

## Completion Note

Implemented per spec; helpers _activities_gate, _activities_applied, _completion_summary, _run_action_complete added to keep complete_fso at 57 lines. Followed the task's AC2 clarification (no extra warning without ids when unsupported). One existing assertion updated as instructed. 197 odoo tests pass; ruff and black clean. Sequential fallback. Close: fail-closed parametrized approval test for both tools lands with TASK-6572 (needs the new tool).
