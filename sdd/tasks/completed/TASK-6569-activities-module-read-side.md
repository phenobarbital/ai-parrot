# TASK-6569: Activities module — capability probe, snapshot read and pure rules

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6568
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (read side) implementing §2.1 (probe, read, normalization, completeness), §2.4 (activity refusals),
§2.6 (summary text) and §2.7 (the ONE normative revalidation definition). Pure functions plus one read helper; no
toolkit wiring (TASK-6571) and no writes (TASK-6570).

---

## Scope

**Ladder**: R7 · reuses `Execute` (fieldservice_returns.py:15) · est. ~140 LOC (read half of M2's ~260)

- Create `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` with: `ACTIVITY_FIELDS`,
  `NAME_MAX`, `support_status`, `read_activities`, `to_activity`, `pending_required`, `clean_name`,
  `refuse_activities`, `summary_items`, `changed_after_approval`.
- Append their unit tests to `tests/odoo/test_fieldservice_activities.py`.

**NOT in scope**: `representative_user`, `apply_activities` (TASK-6570); `_activity_snapshot` on the toolkit and the
`order_activity_ids` relation read (TASK-6571 — `read_activities` only does the `fsm.activity` search_read).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` | CREATE | private module, read side + pure rules |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | MODIFY | append unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .fieldservice_returns import Execute                         # verified: fieldservice_returns.py:15
from .models.fieldservice_entities import FsmActivity             # created by TASK-6568
from pydantic import ValidationError                              # verified: models/fieldservice_inputs.py:12
from parrot_tools.odoo import fieldservice_activities as activities   # tests; pattern of test_fieldservice_toolkit.py:17
```

### Existing Signatures to Use
```python
# fieldservice_returns.py
Execute = Callable[..., Awaitable[Any]]          # line 15 — called as await execute(model, method, args, kwargs)
# toolkit.py — the toolkit's bound _execute is what gets passed as `execute`:
async def _execute(self, model, method, ...)     # line 278
# OCA fsm.activity fields (spec §6 Odoo contract): name, required, sequence, completed, completed_on, completed_by,
#   ref, fsm_order_id, fsm_template_id, state (todo/done/cancel)
```

### Does NOT Exist
- ~~`fieldservice_activities.py`~~ — created here.
- ~~`fsm.activity.action_todo` / `action_reset`~~ — not in OCA 16.0.
- ~~a `company_id` field on `fsm.activity`~~ — the company check comes from the order read.
- ~~`_search_all` usable from this module~~ — it is a bound toolkit method; this module receives only `execute`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Pure functions stay pure (no I/O); only `read_activities` awaits `execute`.
- `changed_after_approval` is EXACTLY spec §2.7 — the only definition; do not add other comparisons.
- Complexity ≤ 10 per function; module stays under 500 lines together with TASK-6570.

---

## Implementation Blueprint

### Steps (in order)
1. Create the module with constants and `to_activity` — *why*: every other function works on `FsmActivity`.
2. Add `support_status` — *why*: §2.1 distinguishes supported / unsupported (definitive) / unreadable (retry).
3. Add `read_activities`, `pending_required`, `clean_name` — *why*: §2.1–2.2.
4. Add `refuse_activities`, `summary_items`, `changed_after_approval` — *why*: §2.4, §2.6, §2.7.
5. Append tests — *why*: every R7 function with logic gets a test (spec §4).

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` (CREATE)
```python
"""OCA field-service activities (FEAT-1044): probe, snapshot, refusal rules and approval text.

Private helpers of ``OdooFieldServiceToolkit``; no tools live here. Write helpers are added by TASK-6570.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import ValidationError

from .fieldservice_returns import Execute
from .models.fieldservice_entities import FsmActivity

ACTIVITY_FIELDS = ["name", "required", "state", "sequence", "completed_by", "completed_on", "fsm_order_id"]
NAME_MAX = 80
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NULLABLE = ("name", "completed_by", "completed_on", "sequence")


def support_status(metadata: Mapping[str, Any] | Exception) -> Literal["supported", "unsupported", "unreadable"]:
    """Classify the ``fields_get('fsm.activity')`` outcome (§2.1).

    An exception → "unreadable" (never cached by the caller); a mapping missing any ACTIVITY_FIELDS (including an
    empty or non-mapping answer) → "unsupported"; otherwise "supported".
    """
    # FILL IN: three branches — bounded by spec §2.1


def to_activity(row: Mapping[str, Any]) -> FsmActivity:
    """Normalize one wire row: Odoo ``False`` → None for _NULLABLE; drop ``fsm_order_id``; keep other extras."""
    # FILL IN: copy row, apply the rules, FsmActivity.model_validate(...) — bounded by §2.1 normalization


async def read_activities(execute: Execute, order_id: int) -> list[FsmActivity]:
    """ONE unpaginated search_read of the order's activities, ordered ``sequence, id``.

    Raises ``ValueError`` when a row does not validate (e.g. unknown state) so the caller reports "unreadable".
    """
    rows = await execute(
        "fsm.activity",
        "search_read",
        [[("fsm_order_id", "=", order_id)]],
        {"fields": ACTIVITY_FIELDS, "order": "sequence, id"},
    )
    try:
        return [to_activity(row) for row in rows or []]
    except ValidationError as exc:
        raise ValueError("unreadable fsm.activity row") from exc


def pending_required(activities: Sequence[FsmActivity]) -> list[FsmActivity]:
    """Required activities in state ``todo``, snapshot order."""
    return [a for a in activities if a.required and a.state == "todo"]


def clean_name(name: str | None) -> str:
    """Strip control characters, collapse whitespace, cut to NAME_MAX with "…"; "" when nothing is left."""
    # FILL IN: bounded by §2.6 (cut to NAME_MAX - 1 chars + "…" when longer)


def refuse_activities(
    activities: Sequence[FsmActivity], requested: Sequence[int], *, require_all_required: bool
) -> tuple[str, list[str], str | None] | None:
    """§2.4 rules in order; None = may proceed, else ``(status, warnings, detail)``.

    not in snapshot → ("conflict", ["activity_not_in_order:<id>"]); not todo → ("conflict", ["activity_not_todo:<id>"]);
    clean_name empty → ("conflict", ["activity_unreadable:<id>"]); require_all_required and a required todo
    activity not requested → ("blocked", ["activities_pending"], "Pending required activities: <names>") with the
    detail cut to 200 chars. Atomic: the first failing rule decides, nothing is partly accepted.
    """
    # FILL IN: bounded by spec §2.4 and AC2/AC4


def summary_items(activities: Sequence[FsmActivity], requested: Sequence[int]) -> str:
    """``"<a> (#<id>); <b> (#<id>)"`` — clean names in snapshot order, each with its id (§2.6)."""
    # FILL IN: bounded by §2.6


def changed_after_approval(
    before: Sequence[FsmActivity],
    after: Sequence[FsmActivity] | None,
    requested: Sequence[int],
    *,
    compare_required: bool,
) -> bool:
    """Exactly §2.7 (the only definition).

    ``after`` None (unreadable) → True; a requested id missing, its clean_name changed or not ``todo`` → True;
    ``compare_required`` (complete_fso only) and the ``(id, state)`` set of required activities differs → True.
    Unrequested optional activities are ignored.
    """
    # FILL IN: bounded by spec §2.7 and AC6
```
**Why this shape**: signatures are fixed by the spec's M2 Interface Skeleton; `read_activities` converts a
validation failure into `ValueError` so the toolkit maps every read problem to `activities_unreadable`.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (MODIFY)
```python
# AFTER — append at end of file (created by TASK-6568)
from parrot_tools.odoo import fieldservice_activities as activities  # move to the import block


def _act(id_: int, name: str = "A", *, required: bool = False, state: str = "todo") -> FsmActivity:
    return FsmActivity(id=id_, name=name, required=required, state=state)


def test_support_status_branches() -> None:
    # FILL IN: exception → unreadable; {} and [] and a dict missing "fsm_order_id" → unsupported; full → supported
    ...


async def test_read_activities_single_ordered_search_read() -> None:
    # FILL IN: fake execute records args; one call, domain on fsm_order_id, order "sequence, id"; False→None;
    #   fsm_order_id not exposed; unknown state → ValueError
    ...


def test_refusal_rules_in_order() -> None:
    # FILL IN: foreign id, done id (atomic), empty name, required pending (names in detail), optional todo never blocks
    ...


def test_summary_sanitizes_names_and_disambiguates() -> None:
    # FILL IN: multi-line / control chars / 200-char name → one line cut with "…"; two equal names keep both ids
    ...


def test_changed_after_approval_definition() -> None:
    # FILL IN: None → True; renamed, deleted, no longer todo → True; required set change → True only with
    #   compare_required; unrequested optional change → False
    ...
```

### FILL IN checklist
- [ ] `support_status`, `to_activity`, `clean_name`, `refuse_activities`, `summary_items`, `changed_after_approval` bodies — bounded by §2.1, §2.4, §2.6, §2.7
- [ ] five tests above — bounded by spec §4 rows `test_foreign_or_unknown_activity_refused`, `test_not_todo_refused_atomically`, `test_activity_unreadable_name_refused`, `test_summary_sanitizes_names`, `test_summary_ids_disambiguate_names`, `test_revalidation_activities_tool_ignores_required_set`

---

## Acceptance Criteria

- [ ] Every function matches the spec skeleton signature.
- [ ] Unit tests pass; no network, no toolkit instance needed.
- [ ] `ruff check` and `black --check --line-length 120` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`).
2. TASK-6568 must be `done` in `sdd/tasks/index/odoo-fso-activities.json`.
3. Re-verify the contract, implement from the blueprint, run the Validation Commands, commit only the listed files.
4. Close with `parrot sdd task close TASK-6569 odoo-fso-activities verified`.

---

## Completion Note

Implemented as specified; no deviations. 8 tests pass in test_fieldservice_activities.py; ruff and black clean. Sequential fallback (coder MCP not configured). Close: no omissions.
