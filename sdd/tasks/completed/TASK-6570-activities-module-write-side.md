# TASK-6570: Activities module — representative user and the per-activity write

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6569
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (write side) implementing §2.8 (author resolution) and §2.9 (the exhaustive `action_done` /
read-back matrix and the author write). This is the only code that writes `fsm.activity`. It never asks for approval
(the outer tool does, once) and never cancels (Decision `toolkit-never-cancels-activities`).

---

## Scope

**Ladder**: R7 · reuses `Execute` (fieldservice_returns.py:15), `_server_answered` (fieldservice.py:106) and `_user_error_message` (fieldservice.py:137) passed in as callables · est. ~120 LOC (write half of M2)

- Append `representative_user` and `apply_activities` to `fieldservice_activities.py`.
- Append their stateful tests to `test_fieldservice_activities.py`.

**Deviation recorded at decomposition**: `apply_activities` takes one more keyword than the spec skeleton,
`user_message: Callable[[Exception], str | None]`, because §2.9 requires `detail = _user_error_message(exc)` and that
helper is private to `fieldservice.py` (importing it here would be circular). The toolkit passes it exactly like
`answered`.

**NOT in scope**: toolkit wiring, summary/approval, order completion (TASK-6571/6572).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` | MODIFY | `representative_user`, `apply_activities` |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | MODIFY | stateful write tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections.abc import Callable                       # stdlib
from .models.fieldservice_envelopes import FsmActivityOutcome   # created by TASK-6568
from parrot.interfaces.odoointerface import OdooRPCError   # verified: fieldservice.py:20 (tests raise it with error_data)
from parrot_tools.odoo.fieldservice import _server_answered, _user_error_message  # tests only; verified fieldservice.py:106, :137
```

### Existing Signatures to Use
```python
# fieldservice.py
def _server_answered(exc: Exception) -> bool        # line 106 — any XML-RPC faultCode or JSON-RPC error.data ⇒ True
def _user_error_message(exc: Exception) -> str | None   # line 137 — cleaned, ≤ 200 chars, None for technical faults
# transport/xmlrpc.py:185-188 — xmlrpc Fault → OdooRPCError(error_data={"faultCode": ..., "faultString": ...})
# OCA: fsm.activity.action_done(ids) returns None (XML-RPC then faults AFTER commit — F008)
# fsm.person.partner_id (m2o res.partner); res.users: partner_id, share, active
```

### Does NOT Exist
- ~~`fsm.activity.action_todo`~~, ~~a supported way to cancel~~ — never call `action_cancel`, never write `state`.
- ~~a resolver from rep to `res.users` in the toolkit~~ — created here (`representative_user`).
- ~~retry/replay of `action_done`~~ — forbidden; each id gets exactly one `action_done` call.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Every exception inside the loop is caught and mapped by the §2.9 table — outcomes already collected are never lost.
- Stop at the first `error`/`unknown`; remaining requested ids become `not_attempted` in snapshot order.
- Author problems never undo or fail a verified `done`.
- Keep `apply_activities` ≤ 60 lines / complexity ≤ 10 by extracting `_one_activity` and `_attribute` helpers (private).

---

## Implementation Blueprint

### Steps (in order)
1. Add `representative_user` — *why*: §2.8; the author is resolved BEFORE approval so the summary can name it.
2. Add private `_read_state` and `_one_activity` implementing the §2.9 matrix — *why*: keeps `apply_activities` small.
3. Add private `_attribute` (write + always read back) — *why*: §2.9 step 2.
4. Add `apply_activities` (loop, stop rule, not_attempted) — *why*: §2.9.
5. Append the stateful tests — *why*: spec §4 matrix/author rows.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` (MODIFY)
```python
# AFTER — append at end of file (created by TASK-6569); add `from collections.abc import Callable` and
#   `from .models.fieldservice_envelopes import FsmActivityOutcome` to the imports

async def representative_user(execute: Execute, person_id: int) -> tuple[int | None, str | None, str | None]:
    """``(user_id, display name, warning)`` for the order's fsm.person (§2.8).

    fsm.person.partner_id → res.users [("partner_id", "=", partner), ("share", "=", False)] (active by default).
    Exactly one → that user; zero/several or no partner → (None, None, "completed_by_unresolved");
    any read exception → (None, None, "completed_by_unreadable").
    """
    # FILL IN: two reads, bounded by §2.8 and AC9


async def _read_state(execute: Execute, activity_id: int) -> str | None:
    """The activity's state after action_done; None when the record is missing. Raises on read failure."""
    # FILL IN: execute("fsm.activity", "read", [[activity_id]], {"fields": ["state"]})


async def _one_activity(
    execute: Execute,
    activity: FsmActivity,
    *,
    answered: Callable[[Exception], bool],
    user_message: Callable[[Exception], str | None],
) -> FsmActivityOutcome:
    """One action_done + mandatory read-back, mapped by the §2.9 matrix (never retried)."""
    raised: Exception | None = None
    try:
        await execute("fsm.activity", "action_done", [[activity.id]])
    except Exception as exc:  # noqa: BLE001 — XML-RPC faults AFTER committing (F008): read back decides
        raised = exc
    # FILL IN: read back via _read_state; map every row of the §2.9 table:
    #   done → done (+ action_done_no_response if raised); returned+todo → error action_done_no_effect;
    #   raised+answered+todo → error, detail=user_message(raised); raised+no answer+todo → unknown outcome_unknown;
    #   cancel/other/missing → unknown unexpected_state:<s> / activity_missing; read raised → unknown verification_failed


async def _attribute(execute: Execute, outcome: FsmActivityOutcome, author_id: int) -> FsmActivityOutcome:
    """Write completed_by after a verified done, ALWAYS read it back (§2.9 step 2)."""
    # FILL IN: write may raise — still read back; equals author_id → attributed (completed_by set, no warning);
    #   other value → author_not_set; read raised → author_unverified. Never changes outcome.outcome.


async def apply_activities(
    execute: Execute,
    activities: Sequence[FsmActivity],
    requested: Sequence[int],
    *,
    author_id: int | None,
    answered: Callable[[Exception], bool],
    user_message: Callable[[Exception], str | None],
) -> list[FsmActivityOutcome]:
    """§2.9. Never retries; always reads back after action_done; stops at the first error/unknown;
    never calls action_cancel. Requested ids are processed in snapshot order."""
    # FILL IN: loop over snapshot activities whose id is requested; after a stop, append not_attempted outcomes;
    #   call _attribute only after outcome == "done" and author_id is not None
```
**Why this shape**: the matrix lives in one helper so it can be tested row by row; `answered`/`user_message` are
injected so this module never imports `fieldservice.py` (which imports this module).

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (MODIFY)
```python
# AFTER — append at end of file
from parrot.interfaces.odoointerface import OdooRPCError  # move to the import block
from parrot_tools.odoo.fieldservice import _server_answered, _user_error_message  # move to the import block


def _stateful_execute(states: dict[int, str], *, on_done=None, on_write=None, users=None, person_partner=None):
    """In-memory fsm.activity / fsm.person / res.users double; ``on_done(id)`` may mutate states then raise."""
    # FILL IN: async callable(model, method, args=None, kwargs=None) recording calls in .calls
    ...


async def test_action_done_matrix() -> None:
    # FILL IN: one case per §2.9 row, incl. OdooRPCError(error_data={"faultCode": 1, "faultString": "cannot marshal None"})
    #   after setting state done → done + action_done_no_response; earlier outcomes kept; exactly one action_done per id
    ...


async def test_batch_stops_and_marks_not_attempted() -> None:
    ...


async def test_author_resolution_and_write() -> None:
    # FILL IN: one user → written + read back; write raises but reads back uid → attributed, no warning;
    #   other value → author_not_set; read raises → author_unverified; 0/2 users / no partner → unresolved;
    #   read error → unreadable; outcome stays done in every case
    ...


async def test_activity_error_detail_is_safe() -> None:
    # FILL IN: technical fault (faultCode 1) → detail None; UserError (faultCode 2) → cleaned message
    ...


async def test_never_cancels() -> None:
    # FILL IN: across the cases above no call has method "action_cancel" and no write touches "state"
    ...
```

### FILL IN checklist
- [ ] `representative_user`, `_read_state`, `_one_activity`, `_attribute`, `apply_activities` — bounded by §2.8, §2.9, AC7, AC9, AC10
- [ ] five tests — bounded by spec §4 rows `test_action_done_*`, `test_author_*`, `test_activity_error_detail_is_safe`, `test_no_cancel_path`

---

## Acceptance Criteria

- [ ] Every §2.9 row is produced by a test; outcomes collected before a failure are never lost.
- [ ] No `action_cancel`, no write of `state`, one `action_done` per id.
- [ ] `ruff check` and `black --check --line-length 120` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`).
2. TASK-6569 must be `done` in `sdd/tasks/index/odoo-fso-activities.json`.
3. Re-verify the contract, implement from the blueprint, run the Validation Commands, commit only the listed files.
4. Close with `parrot sdd task close TASK-6570 odoo-fso-activities verified`.

---

## Completion Note

Implemented as specified. Deviation recorded in the task (user_message callable). 13 tests in test_fieldservice_activities.py pass; ruff and black clean. Sequential fallback. Close: no omissions.
