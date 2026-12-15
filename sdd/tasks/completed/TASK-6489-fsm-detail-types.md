# TASK-6489: FSM detail types (GetFsoDetailInput, FsmMoveLine, FsmPickingDetail, FsmOrderDetail; optional rep_id)

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: high
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6481, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 1). `get_fso_detail(order_id)` (TASK-6491) returns one order with
its kiosk, its delivery and return pickings and their move lines. This task adds only the four Pydantic
types it needs. Batch 1 (TASK-6481) created both model files; this task appends to them on the same
feature branch `feat-FEAT-936-odoo-fieldservice-toolkit`.

---

## Scope

**Ladder**: R7 · reuses `_OdooBaseInput` (`odoo/models/inputs.py:19`), `Many2one` (`odoo/models/entities.py:19`), `FsmOrder`/`FsmLocation` (TASK-6481) · est. 40 LOC (M1 v0.6 delta)

- Append `GetFsoDetailInput` to `fieldservice_inputs.py`.
- Append `FsmMoveLine`, `FsmPickingDetail`, `FsmOrderDetail` to `fieldservice_envelopes.py`, exactly as in
  the spec §3 Module 1 skeleton (v0.6 block).
- Update the module docstring of `fieldservice_inputs.py` from "eight" to "nine" tools.
- Make `FsmOrder.rep_id` optional (`int | None = None`) in `fieldservice_entities.py` (spec v0.6 §2 Data
  Models: orders exist before a representative is assigned; `None` = unassigned, never a fabricated id).

**NOT in scope**: exports (TASK-6493), tests (TASK-6494), any toolkit method.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | MODIFY | `GetFsoDetailInput`; docstring "nine" |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | MODIFY | `FsmMoveLine`, `FsmPickingDetail`, `FsmOrderDetail` |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | MODIFY | `FsmOrder.rep_id: int \| None = None` |

---

## Codebase Contract (Anti-Hallucination)

Anchors verified on branch `feat-FEAT-936-odoo-fieldservice-toolkit` at `be613df9a5` (not on `dev`, where
these files do not exist yet).

### Verified Imports
```python
# fieldservice_envelopes.py already imports (verified be613df9a5):
from typing import Literal
from pydantic import BaseModel, Field
from .entities import Many2one, StockPicking
from .envelopes import BinaryFieldResult
# ADD:
from .fieldservice_entities import FsmLocation, FsmOrder  # created by TASK-6481 (fieldservice_entities.py)

# fieldservice_inputs.py already imports Field and _OdooBaseInput (verified be613df9a5:12-14).
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py (be613df9a5)
class CompleteFsoInput(_OdooBaseInput):   # last class of the file, line 187
    order_id: int = Field(..., ge=1)

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py (be613df9a5)
class FsmStageResult(BaseModel):          # last class of the file, line 61

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py (be613df9a5)
class FsmOrder(_OdooEntity): ...          # rep_id: int required
class FsmLocation(_OdooEntity): ...
```

### Does NOT Exist
- ~~`FsmOrderDetail`, `FsmPickingDetail`, `FsmMoveLine`, `GetFsoDetailInput`~~ — absent at `be613df9a5` (spec §6 N4); this task creates them.
- ~~`StockMove` entity in `odoo/models/entities.py`~~ — there is none; `FsmMoveLine` is a plain `BaseModel`, not an `_OdooEntity`.
- ~~a `quantity` field on Odoo 16 `stock.move`~~ — the wire field is `quantity_done` (verified live, spec §8 Q2); the model's normalized key is `done_qty`.

---

## Acceptance Criteria

- [ ] The four types exist with exactly the fields, types and defaults of the spec §3 Module 1 v0.6 block.
- [ ] `FsmPickingDetail.picking_type_code` accepts only `"outgoing"` / `"incoming"`.
- [ ] `GetFsoDetailInput(order_id=0)` raises `ValidationError`.
- [ ] Module docstring of `fieldservice_inputs.py` says "nine".
- [ ] `FsmOrder(id=5)` validates with `rep_id is None`. The batch 1 test `test_order_requires_representative`
      will fail until TASK-6494 rewrites it — that is expected; do not edit tests here (TASK-6494 owns that file).
- [ ] `ruff check` and `black --check` pass on both files.

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py#FsmOrder",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py#FsmLocation"
  ]
}
```

---

## Implementation Notes

- Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`; never `uv sync` in the worktree.
- `fieldservice_envelopes.py` uses `from __future__ import annotations`; Pydantic resolves the
  `FsmOrder`/`FsmLocation` annotations because they are imported at module level — keep the import there,
  not under `TYPE_CHECKING`.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the docstring line of `fieldservice_inputs.py` — *why*: the toolkit now has nine tools (spec G1).
2. Append `GetFsoDetailInput` after `CompleteFsoInput` — *why*: one input type per tool (spec §2 Data Models).
3. Add the `fieldservice_entities` import to `fieldservice_envelopes.py`, then append the three types after
   `FsmStageResult` — *why*: `FsmOrderDetail` embeds the batch 1 entities.
4. Relax `FsmOrder.rep_id` — *why*: `get_fso_detail` (TASK-6491) must return unassigned orders (spec v0.6).
5. `ruff check` + `black` on the three files; run the validation command (the toolkit tests must stay green;
   the models test file changes in TASK-6494).

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"""Inputs of the eight FEAT-936 field-service tools."""' fieldservice_inputs.py @ be613df9a5)
# REPLACE line 1 with:
"""Inputs of the nine FEAT-936 field-service tools."""
```
```python
# AFTER — append at end of file, below `class CompleteFsoInput(_OdooBaseInput):` and its body
# occurrences: 1 (verified: grep -c 'class CompleteFsoInput(_OdooBaseInput):' fieldservice_inputs.py @ be613df9a5)


class GetFsoDetailInput(_OdooBaseInput):
    """Input for get_fso_detail (v0.6)."""

    order_id: int = Field(..., ge=1)
```
**Why:** same positive-id rule as `CompleteFsoInput`; direct calls and tool calls both validate (spec §2).

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` (MODIFY)
```python
# AFTER — insert below `from .envelopes import BinaryFieldResult`
# occurrences: 1 (verified: grep -c 'from .envelopes import BinaryFieldResult' fieldservice_envelopes.py @ be613df9a5)
from .fieldservice_entities import FsmLocation, FsmOrder
```
```python
# AFTER — append at end of file, below `class FsmStageResult(BaseModel):` and its body
# occurrences: 1 (verified: grep -c 'class FsmStageResult(BaseModel):' fieldservice_envelopes.py @ be613df9a5)


class FsmMoveLine(BaseModel):
    """One stock move of an order's picking (v0.6); quantities are in the move's own unit of measure."""

    move_id: int
    product_id: int
    product_name: str
    uom_id: int
    demand_qty: float
    done_qty: float
    state: str
    returned_move_id: int | None = None


class FsmPickingDetail(BaseModel):
    """One non-cancelled delivery or return picking of the order with its move lines (v0.6)."""

    picking_id: int
    name: str | None = None
    state: str
    picking_type_code: Literal["outgoing", "incoming"]
    location_id: Many2one = None
    location_dest_id: Many2one = None
    date_done: str | None = None
    lines: list[FsmMoveLine] = Field(default_factory=list)


class FsmOrderDetail(BaseModel):
    """Read-only view of one order (v0.6): order, kiosk, deliveries, returns and the returns_pending flag."""

    order: FsmOrder
    location: FsmLocation | None = None
    deliveries: list[FsmPickingDetail] = Field(default_factory=list)
    returns: list[FsmPickingDetail] = Field(default_factory=list)
    returns_pending: bool = False
```
**Why:** fields are fixed by the spec skeleton (not renegotiable). `returned_move_id` carries
`origin_returned_move_id` so a consumer can tie each return line to its delivery line.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    rep_id: int  # normalized: fsm.order.person_id[0] (spec §8 Q1)' fieldservice_entities.py @ be613df9a5)
# REPLACE that line with:
    rep_id: int | None = None  # normalized: fsm.order.person_id[0]; None = unassigned (spec v0.6 §2)
```
**Why:** `_to_order` already maps a missing `person_id` to `None` via `_m2o_id`; only the type refused it.

### FILL IN checklist
- [ ] None beyond the blocks above — this task is fully mechanical.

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
9. **Close the task** with `parrot sdd task close TASK-6489 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Added GetFsoDetailInput, FsmMoveLine, FsmPickingDetail, FsmOrderDetail; FsmOrder.rep_id optional; docstring "nine". ruff/black clean; toolkit tests 44 passed. Tests run with the `fieldservice` venv (no ai-parrot venv available). Lint apply skipped envelopes file (out_of_scope formatter expansion) — black --check clean anyway.

**Deviations from spec**: none
