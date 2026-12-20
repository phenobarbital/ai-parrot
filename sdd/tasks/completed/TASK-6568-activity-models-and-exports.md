# TASK-6568: Activity models, exports and the activities test file

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models and §3 Module 1 (models) + the models half of Module 4 (exports). Every other task of
FEAT-1044 imports these types. This task also creates `tests/odoo/__init__.py` and the feature's test file
`test_fieldservice_activities.py`, seeded with the model tests (spec §3 Module 5), so later tasks append to it.

---

## Scope

**Ladder**: R7 · reuses `_OdooEntity`, `Many2one` (models/entities.py:19-28), `FsmStageResult` :62, `FsmOrderDetail` :102, `CompleteFsoInput` :203 · est. ~90 LOC (+ ~12 exports)

- Add `FsmActivity(_OdooEntity)` to `fieldservice_entities.py`.
- Add `FsmActivityOutcome` and `FsmActivitiesResult` to `fieldservice_envelopes.py`; extend `FsmStageResult`
  (`status` gains `"partial"`, new fields `activities`, `activities_applied`) and `FsmOrderDetail`
  (`activities`, `activities_pending`).
- Add `MAX_ACTIVITIES = 20`, the shared validator `_unique_positive_ids`, `CompleteFsoInput.activity_ids` and the new
  `CompleteFsoActivitiesInput` to `fieldservice_inputs.py`.
- Export the four new names from `models/__init__.py` (imports + `__all__`).
- Create `tests/odoo/__init__.py` (empty) and `tests/odoo/test_fieldservice_activities.py` with the model tests.

**NOT in scope**: `fieldservice_activities.py` (TASK-6569/6570), any change to `fieldservice.py` (TASK-6571/6572,
including its import blocks), docs (TASK-6573).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | MODIFY | `FsmActivity` |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | MODIFY | outcome/result models; `FsmStageResult` + `FsmOrderDetail` fields |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | MODIFY | `MAX_ACTIVITIES`, validator, `activity_ids`, `CompleteFsoActivitiesInput` |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | exports |
| `packages/ai-parrot-tools/tests/odoo/__init__.py` | CREATE | empty — enables relative imports of the existing fakes |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | CREATE | model tests (later tasks append) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .entities import Many2one, _OdooEntity           # verified: models/fieldservice_entities.py:9
from typing import Literal                            # verified: models/fieldservice_envelopes.py:5
from pydantic import BaseModel, Field                 # verified: models/fieldservice_envelopes.py:7
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator  # verified: models/fieldservice_inputs.py:12
from .inputs import _OdooBaseInput                    # verified: models/fieldservice_inputs.py:14
from parrot_tools.odoo.models import FsmStageResult   # verified: tests/odoo/test_fieldservice_toolkit.py:18
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py
Many2one = Union[tuple[int, str], list[Any], bool, None]          # line 19
class _OdooEntity(BaseModel):                                       # line 22 — extra="allow"; fields id, display_name
# models/fieldservice_entities.py
class FsmLocation(_OdooEntity):                                     # line 23; last field planogram_ref :31
# models/fieldservice_envelopes.py
class FsmStageResult(BaseModel):                                    # line 62
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]  # line 66
    applied: bool                                                   # line 67
    detail: str | None = None  # ...                                # line 73 (last field)
class FsmOrderDetail(BaseModel):                                    # line 102
    returns_pending: bool = False                                   # line 109
    warnings: list[str] = Field(default_factory=list)               # line 110
# models/fieldservice_inputs.py
class CompleteFsoInput(_OdooBaseInput):                             # line 203
    order_id: int = Field(..., ge=1)                                # line 206
class _OdooBaseInput(BaseModel): model_config = ConfigDict(extra="ignore", protected_namespaces=())  # models/inputs.py:19-22
```

### Does NOT Exist
- ~~`FsmActivity`, `FsmActivityOutcome`, `FsmActivitiesResult`, `CompleteFsoActivitiesInput`, `MAX_ACTIVITIES`~~ — created here (`grep -rn "Activit" packages/ai-parrot-tools/src/parrot_tools/odoo/` → nothing).
- ~~`tests/odoo/__init__.py`, `tests/odoo/conftest.py`~~ — neither exists; only `__init__.py` is created.
- ~~`FsmActivityOutcome.already_done` / outcome `"already_done"`~~ — removed by the spec (§2.11).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/odoo/__init__.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmStageResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmOrderDetail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py#CompleteFsoInput"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- All additions are optional fields with defaults or new Literal values: existing consumers keep working (spec §2).
- `activities_applied` is `bool | None` (None = unknowable, spec §2.10).
- Google-style docstrings, black 120, no `print`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `FsmActivity` after `FsmLocation` — *why*: entity models live in `fieldservice_entities.py` (spec §2).
2. Add the outcome/result models BEFORE `FsmStageResult` and extend it — *why*: `FsmStageResult.activities` references `FsmActivityOutcome`, so it must be defined first.
3. Extend `FsmOrderDetail` — *why*: G1 detail fields.
4. Add the inputs — *why*: §2.5, direct calls validate by instantiating these models.
5. Export from `models/__init__.py` — *why*: spec §3 M4; tests import from `parrot_tools.odoo.models`.
6. Create the test package and file — *why*: one shared test file declared by the spec; later tasks append.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    planogram_ref: str | None = None' models/fieldservice_entities.py)
# AFTER — insert below `    planogram_ref: str | None = None` (verified: models/fieldservice_entities.py:31)


class FsmActivity(_OdooEntity):
    """One OCA ``fsm.activity`` of an order (FEAT-1044); ``id`` is the activity id (entity convention)."""

    name: str | None = None
    required: bool = False
    state: Literal["todo", "done", "cancel"] | None = None  # OCA 16.0 selection
    sequence: int | None = None
    completed_by: Many2one = None
    completed_on: str | None = None
```
**Why this shape**: spec §2 Data Models fixes these names and types; `extra="allow"` (inherited) keeps unknown wire
fields. Add `from typing import Literal` to the file's imports. An unknown `state` value fails validation — the
caller (TASK-6569) maps that to `activities_unreadable`.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class FsmStageResult(BaseModel):' models/fieldservice_envelopes.py)
# BEFORE — insert above `class FsmStageResult(BaseModel):` (verified: models/fieldservice_envelopes.py:62)
class FsmActivityOutcome(BaseModel):
    """What happened to one requested activity (FEAT-1044 §2.9)."""

    activity_id: int
    name: str | None = None
    outcome: Literal["done", "error", "unknown", "not_attempted"]
    completed_by: Many2one = None
    warnings: list[str] = Field(default_factory=list)  # §2.9 matrix codes + author codes
    detail: str | None = None  # _user_error_message(exc) when outcome == "error"; never a raw fault


class FsmActivitiesResult(BaseModel):
    """Result of complete_fso_activities (§2.11 tables)."""

    order_id: int
    status: Literal["done", "partial", "denied", "conflict", "blocked", "error"]
    activities: list[FsmActivityOutcome] = Field(default_factory=list)
    activities_applied: bool | None = False  # None = cannot be known (§2.10)
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None


# occurrences: 1 (verified: grep -cF '    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]' ...)
# REPLACE line 66 with:
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error", "partial"]

# occurrences: 1 — AFTER `    detail: str | None = None  # Odoo's user-facing message (UserError/ValidationError…), one line, ≤ 200 chars` (:73)
    activities: list[FsmActivityOutcome] = Field(default_factory=list)  # FEAT-1044: outcomes when activity_ids given
    activities_applied: bool | None = False  # FEAT-1044 §2.10; `applied` keeps its order-only meaning

# occurrences: 1 — AFTER `    returns_pending: bool = False` (:109)
    activities: list[FsmActivity] = Field(default_factory=list)  # FEAT-1044; [] + a warning when unsupported/unreadable
    activities_pending: list[str] = Field(default_factory=list)  # names of required activities still todo
```
**Why**: §2 Data Models. Update the import `from .fieldservice_entities import FsmLocation, FsmOrder` (line 11) to
also import `FsmActivity`. Do NOT change `applied`'s meaning or docstring.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    """Input for complete_fso."""' models/fieldservice_inputs.py) — line 204
# the class becomes (order_id line unchanged):
MAX_ACTIVITIES = 20  # the approval names every activity (FEAT-1044 §2.5) — place above the class


def _unique_positive_ids(value: list[int]) -> list[int]:
    """Require every id >= 1 and no duplicates; the error names the offending id."""
    # FILL IN: raise ValueError naming the first id < 1, then the first duplicate — bounded by spec §2.5
    return value


class CompleteFsoInput(_OdooBaseInput):
    """Input for complete_fso."""

    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(default_factory=list, max_length=MAX_ACTIVITIES)

    @field_validator("activity_ids")
    @classmethod
    def _check_activity_ids(cls, value: list[int]) -> list[int]:
        """Unique, positive ids (FEAT-1044 §2.5)."""
        return _unique_positive_ids(value)


# occurrences: 1 — BEFORE `class GetFsoDetailInput(_OdooBaseInput):` (:209)
class CompleteFsoActivitiesInput(_OdooBaseInput):
    """Input for complete_fso_activities (FEAT-1044)."""

    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(..., min_length=1, max_length=MAX_ACTIVITIES)

    @field_validator("activity_ids")
    @classmethod
    def _check_activity_ids(cls, value: list[int]) -> list[int]:
        """Unique, positive ids (FEAT-1044 §2.5)."""
        return _unique_positive_ids(value)
```
**Why**: §2.5 — one shared validator, the 20 cap keeps the approval text bounded.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` (MODIFY)
```python
# occurrences: 1 each (verified grep -cF): 'from .fieldservice_entities import FsmLocation, FsmOrder' :127,
#   '    FsmStageResult,' :134, '    CompleteFsoInput,' :140, '    "FsmOrderDetail",' :174
from .fieldservice_entities import FsmActivity, FsmLocation, FsmOrder      # replace line 127
    FsmActivitiesResult,                                                   # add to the envelopes import (keep alphabetical)
    FsmActivityOutcome,
    CompleteFsoActivitiesInput,                                            # add to the inputs import, before CompleteFsoInput
    "FsmActivity", "FsmActivityOutcome", "FsmActivitiesResult", "CompleteFsoActivitiesInput",  # after "FsmOrderDetail", one per line
```

### `packages/ai-parrot-tools/tests/odoo/__init__.py` (CREATE)
Empty file. **Why**: `tests/odoo/` has none; with it, later tasks import the existing fakes relatively
(`from .test_fieldservice_toolkit import ...`, precedent `tests/contracts/test_flow.py:25`).

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (CREATE)
```python
"""FEAT-1044 — field-service activities: models, activity module and toolkit wiring."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot_tools.odoo.models import (
    CompleteFsoActivitiesInput,
    CompleteFsoInput,
    FsmActivitiesResult,
    FsmActivity,
    FsmActivityOutcome,
    FsmOrderDetail,
    FsmStageResult,
)
from parrot_tools.odoo.models.fieldservice_inputs import MAX_ACTIVITIES


def test_activity_entity_keeps_extras_and_rejects_unknown_state() -> None:
    # FILL IN: FsmActivity(id=1, name="A", state="todo", foo=1).foo == 1; state="weird" → ValidationError
    ...


def test_input_validation_models() -> None:
    # FILL IN: duplicates, 0, MAX_ACTIVITIES + 1 → ValidationError for both inputs; CompleteFsoInput default [];
    #   CompleteFsoActivitiesInput requires >= 1 id
    ...


def test_result_defaults_are_backward_compatible() -> None:
    # FILL IN: FsmStageResult(order_id=1, status="completed", applied=True) has activities == [] and
    #   activities_applied is False; status "partial" accepted; FsmOrderDetail defaults activities/pending to []
    ...
```

### FILL IN checklist
- [ ] `_unique_positive_ids` — error messages name the id; bounded by §2.5
- [ ] the three model tests — bounded by AC4 and the backward-compatibility note of §2 Data Models

---

## Acceptance Criteria

- [ ] The four new names import from `parrot_tools.odoo.models`.
- [ ] Existing model and toolkit tests still pass unchanged (both odoo test files still collect with the new `__init__.py`).
- [ ] `ruff check` and `black --check --line-length 120` clean on changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py -q`
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py -q`
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`); in
   a worktree prefix pytest with the worktree's package `src` on `PYTHONPATH` (`.agent/rules/codebase-conventions.md`).
2. Re-verify the Codebase Contract, then start from the blueprint and complete every `# FILL IN:`.
3. Run the Validation Commands; commit only the listed files.
4. Close with `parrot sdd task close TASK-6568 odoo-fso-activities verified`.

---

## Completion Note

Implemented as specified (no deviations). Validation: 171 odoo tests pass; ruff clean; black clean on changed files (pre-existing models/{entities,envelopes,inputs}.py are untouched and not black-clean). Sequential fallback (sdd-coder MCP not configured); no reuse alternatives applicable (new models). Close: no omissions.
