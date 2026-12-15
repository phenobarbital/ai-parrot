# TASK-6481: FSM Pydantic models (entities, inputs, envelopes)

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. Creates every FSM domain type used by the toolkit: two entities, the eight tool
inputs plus `ReturnLine`, and six result envelopes. All of them are created now, including the inputs
and envelopes of the three writes that a later batch implements (`create_return_draft`,
`validate_loading_pick`, `validate_returns`, spec §8 Q7). Pure data contracts need no deployment answer.

---

## Scope

**Ladder**: R7 · reuses `_OdooEntity`, `Many2one`, `StockPicking` (`odoo/models/entities.py:22`, `:19`, `:227`), `_OdooBaseInput` (`odoo/models/inputs.py:19`), `BinaryFieldResult` (`odoo/models/envelopes.py:146`) · est. 170 LOC

- Create `fieldservice_entities.py` with `FsmOrder` and `FsmLocation` exactly as the M1 skeleton.
- Create `fieldservice_inputs.py` with `ReturnLine` and the eight `*Input` classes, plus their validators:
  - `date` is strict ISO `YYYY-MM-DD` or `None`;
  - `pin` is a non-empty string of digits; leading zeroes are kept, and the error message never contains
    the value;
  - `reason` is non-blank after strip;
  - `lines` has no duplicate `product_id`;
  - `photo` is an `http(s)://` URL or strict base64; anything else (a local path, free text) is rejected.
- Create `fieldservice_envelopes.py` with the six envelopes exactly as the M1 skeleton.

**NOT in scope**:
- Exports from `models/__init__.py` (TASK-6485).
- Mapping Odoo wire rows into these types (TASK-6482).
- Tests (TASK-6486).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | CREATE | `FsmOrder`, `FsmLocation` |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | CREATE | `ReturnLine` + 8 inputs with validators |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | CREATE | 6 result envelopes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .entities import Many2one, StockPicking, _OdooEntity  # verified: odoo/models/entities.py:19, :227, :22 (relative, inside models/)
from .inputs import _OdooBaseInput                         # verified: odoo/models/inputs.py:19
from .envelopes import BinaryFieldResult                   # verified: odoo/models/envelopes.py:146
from pydantic import BaseModel, Field, field_validator     # pydantic v2 (packages/ai-parrot/pyproject.toml:54)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py
Many2one = Union[tuple[int, str], list[Any], bool, None]  # line 19
class _OdooEntity(BaseModel):  # line 22
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    id: Optional[int] = None
    display_name: Optional[str] = None
class StockPicking(_OdooEntity):  # line 227 — name, state, partner_id, picking_type_id, location_id, location_dest_id, ...

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/inputs.py
class _OdooBaseInput(BaseModel):  # line 19
    model_config = ConfigDict(extra="ignore", protected_namespaces=())

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/envelopes.py
class BinaryFieldResult(BaseModel):  # line 146
```

### Does NOT Exist
- ~~`parrot_tools.odoo.models.fieldservice_*`~~ — none exist yet; this task creates them (spec §6 N1).
- ~~`FsmOrder.person_id` as a declared field~~ — the normalized key is `rep_id`; wire fields stay in extras.
- ~~a shared `IsoDate` / `NumericPin` type in `inputs.py`~~ — write the validators locally in this file.
- ~~`ODOO_FIELDSERVICE_*` settings~~ — not authorized by the spec.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py#_OdooEntity",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py#StockPicking",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/inputs.py#_OdooBaseInput",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/envelopes.py#BinaryFieldResult"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Field names, types and defaults are fixed by the spec §3 M1 skeleton — do not rename or add public fields.
- Validators must run for direct `Model(...)` construction too (Pydantic does that by default).
- A PIN validation error must not echo the PIN: raise `ValueError("pin must be a non-empty numeric string")`
  without interpolating the value. *Why*: AC9 — the PIN must never appear in errors.
- `ReturnLine` arrives either as an instance or as a dict from tool serialization; Pydantic handles both.

### References in Codebase
- `packages/ai-parrot-tools/src/parrot_tools/odoo/models/helpdesk_inputs.py` — domain input file precedent.
- `packages/ai-parrot-tools/src/parrot_tools/odoo/models/helpdesk_envelopes.py` — envelope precedent.

---

## Implementation Blueprint

### Steps (in order)
1. Write `fieldservice_entities.py` verbatim from the block — *why*: the M1 skeleton fixes it.
2. Write `fieldservice_inputs.py`, then fill the validators — *why*: input rules must hold before any RPC (spec §2 Data Models).
3. Write `fieldservice_envelopes.py` verbatim — *why*: statuses are fixed literals that later tasks branch on.
4. Run `ruff check` and `black` on the three files.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` (CREATE)
```python
"""Normalized OCA field-service entities (FEAT-936).

Wire rows keep unknown fields (``extra="allow"``); the declared fields are normalized keys,
not asserted Odoo field names (spec §2 Data Models, §8 Q1/Q3).
"""
from __future__ import annotations

from .entities import Many2one, _OdooEntity


class FsmOrder(_OdooEntity):
    """Normalized OCA field-service order; keeps unknown wire fields without guessing mappings."""

    name: str | None = None
    stage_id: Many2one = None
    rep_id: int  # normalized: fsm.order.person_id[0] (spec §8 Q1)
    location_id: Many2one = None
    scheduled_start: str | None = None  # normalized: scheduled_date_start
    route_sequence: int | None = None  # no route order exists in the target deployment (§8 Q1)


class FsmLocation(_OdooEntity):
    """Kiosk identity, address, coordinates and planogram from the verified relations (§8 Q3)."""

    name: str | None = None
    partner_id: Many2one = None
    address: str | None = None
    latitude: float | None = None  # None when unknown; never a fabricated 0.0
    longitude: float | None = None
    planogram_ref: str | None = None
```
**Why this shape**: verbatim M1 skeleton. `rep_id` is required and the rest are optional, so an
order without a representative cannot be built by mistake (such orders are excluded upstream).

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` (CREATE)
```python
"""Inputs of the eight FEAT-936 field-service tools."""
from __future__ import annotations

import base64
import binascii
import re
from datetime import date as _date

from pydantic import BaseModel, Field, field_validator

from .inputs import _OdooBaseInput

_PIN_RE = re.compile(r"^[0-9]+$")


def _check_iso_date(value: str | None) -> str | None:
    """Return *value* when it is a strict ``YYYY-MM-DD`` date (or None)."""
    # FILL IN: accept None; else require len 10 and date.fromisoformat round-trip — bounded by spec §2 (strict ISO)
    raise NotImplementedError


def _check_pin(value: str) -> str:
    """Return the PIN unchanged when it is a non-empty digit string; never echo it on failure."""
    # FILL IN: _PIN_RE.fullmatch; raise ValueError without the value — bounded by AC9
    raise NotImplementedError


def _check_photo(value: str | None) -> str | None:
    """Accept an http(s) URL or strict base64; reject local paths and free text."""
    # FILL IN: startswith http:// or https:// → ok; else base64.b64decode(value, validate=True) or ValueError — bounded by AC10
    raise NotImplementedError


class ReturnLine(BaseModel):
    """Positive finite return quantity for a product with unambiguous original-move provenance."""

    product_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0, allow_inf_nan=False)


class GetTodayFsosInput(_OdooBaseInput):
    """Input for get_today_fsos: the representative (``fsm.person`` id) whose business-day route is listed."""

    rep_id: int = Field(..., ge=1)


class GetLoadingSummaryInput(_OdooBaseInput):
    """Input for get_loading_summary; ``date`` is strict ISO YYYY-MM-DD, default today in the location timezone."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None
    _v_date = field_validator("date")(classmethod(lambda cls, v: _check_iso_date(v)))


class GetKioskInput(_OdooBaseInput):
    """Input for get_kiosk."""

    location_id: int = Field(..., ge=1)
```
(continued in the next block, same file)

```python
class CreateReturnDraftInput(_OdooBaseInput):
    """Validate order, nonempty lines, nonblank reason and URL/base64 photo before any mutation."""

    order_id: int = Field(..., ge=1)
    lines: list[ReturnLine] = Field(..., min_length=1)
    reason: str
    photo: str | None = None

    @field_validator("lines")
    @classmethod
    def _unique_products(cls, value: list[ReturnLine]) -> list[ReturnLine]:
        """Reject duplicate product lines (ambiguous provenance, spec §2)."""
        # FILL IN: raise ValueError when product_ids repeat — bounded by spec §2 domain invariants
        raise NotImplementedError

    @field_validator("reason")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        """Reject a blank reason."""
        # FILL IN: strip; raise ValueError if empty; return stripped — bounded by spec §2
        raise NotImplementedError

    _v_photo = field_validator("photo")(classmethod(lambda cls, v: _check_photo(v)))


class ValidateLoadingPickInput(_OdooBaseInput):
    """Input for validate_loading_pick; ``pin`` is a numeric string (leading zeroes kept), never echoed."""

    rep_id: int = Field(..., ge=1)
    pin: str
    _v_pin = field_validator("pin")(classmethod(lambda cls, v: _check_pin(v)))


class ValidateReturnsInput(_OdooBaseInput):
    """Input for validate_returns; same PIN rules as ValidateLoadingPickInput."""

    rep_id: int = Field(..., ge=1)
    pin: str
    _v_pin = field_validator("pin")(classmethod(lambda cls, v: _check_pin(v)))


class GetReturnSummaryInput(_OdooBaseInput):
    """Input for get_return_summary; same date rules as GetLoadingSummaryInput."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None
    _v_date = field_validator("date")(classmethod(lambda cls, v: _check_iso_date(v)))


class CompleteFsoInput(_OdooBaseInput):
    """Input for complete_fso."""

    order_id: int = Field(..., ge=1)
```
**Why this shape**: the class and field list is the M1 skeleton. The shared checks are module
functions so the PIN and date rules are written once. If the lambda-validator form fails Pydantic's
validator collection, convert each one to a decorated `@field_validator` classmethod. It is a pure style
change: names and fields stay the same.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` (CREATE)
```python
"""Result envelopes of the FEAT-936 field-service tools."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .entities import Many2one, StockPicking
from .envelopes import BinaryFieldResult


class LoadingSummaryLine(BaseModel):
    """Loaded quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    total_qty: float


class ReturnSummaryLine(BaseModel):
    """Remaining draft-return quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    qty_to_return: float


class FsmReturnDraftResult(BaseModel):
    """Outcome of create_return_draft; ``partial`` keeps the created picking when a later step fails."""

    status: Literal["created", "denied", "conflict", "partial", "error"]
    picking: StockPicking | None = None
    attachment: BinaryFieldResult | None = None
    warnings: list[str] = Field(default_factory=list)


class FsmPickingOutcome(BaseModel):
    """Read-back outcome of one picking; wizard identifiers only, never a raw action/context dump."""

    picking_id: int
    status: Literal["validated", "already_done", "wizard_required", "unchanged", "error", "not_attempted"]
    state: str | None = None
    wizard_model: str | None = None
    wizard_id: int | None = None
    message: str | None = None


class FsmValidationResult(BaseModel):
    """Selected batch plus per-picking outcomes; ``ok`` only when every picking reached the terminal state."""

    ok: bool
    status: Literal["validated", "no_work", "denied", "partial", "blocked", "error"]
    picking_ids: list[int] = Field(default_factory=list)
    outcomes: list[FsmPickingOutcome] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FsmStageResult(BaseModel):
    """Before/after stage of complete_fso; ``applied`` is True only when this call changed state."""

    order_id: int
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]
    applied: bool
    from_stage: Many2one = None
    stage_id: Many2one = None
    stage_name: str | None = None
    method_used: str | None = None
    warnings: list[str] = Field(default_factory=list)
```
**Why this shape**: verbatim M1 skeleton. `FsmStageResult.status="blocked"` with warning
`returns_pending` is how `complete_fso` reports outstanding returns (spec §8 Q5), so no new literal is added.

### FILL IN checklist
- [ ] `fieldservice_inputs.py::_check_iso_date` — strict `YYYY-MM-DD`; bounded by spec §2
- [ ] `fieldservice_inputs.py::_check_pin` — digits only, never echo; bounded by AC9
- [ ] `fieldservice_inputs.py::_check_photo` — URL or strict base64 only; bounded by AC10
- [ ] `CreateReturnDraftInput._unique_products` / `_non_blank` — bounded by spec §2

---

## Acceptance Criteria

- [ ] The three files exist with exactly the skeleton's classes and fields.
- [ ] Invalid ids, empty/duplicate lines, non-finite or negative quantities, blank reasons, malformed dates,
      non-digit PINs and local-path photos raise `ValidationError`.
- [ ] No validation message contains the PIN value.
- [ ] `ruff check` is clean on the three files.
- [ ] `python -c "from parrot_tools.odoo.models.fieldservice_inputs import CompleteFsoInput"` works
      (with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`).

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_json2_transport.py -q`

---

## Test Specification

The model tests are TASK-6486 (`packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py`).
This task only has to keep the existing Odoo tools test file importable and green.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** the acceptance criteria — run the Validation Commands
8. **Commit the code** — only the files this task lists
9. **Close** with `parrot sdd task close TASK-6481 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Three model files created. Validators written as decorated `@field_validator` classmethods
(the blueprint's lambda form was the allowed fallback). `hide_input_in_errors=True` set on the two PIN inputs,
because Pydantic's default error text echoes `input_value` (AC9). `black -l 120` added a blank line after the
module docstring. Validation: test_json2_transport 4 passed; ruff clean; manual checks of each validator.
Ran with another worktree's read-only venv + PYTHONPATH (this worktree has no .venv, no network).

**Deviations from spec**: none
