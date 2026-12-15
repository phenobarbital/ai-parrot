# TASK-6490: Reverse Transfer wizard helpers (fieldservice_returns.py)

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6481, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 3, §8 Q2 resolved). `create_return_draft` (TASK-6492) runs the
standard Odoo 16 Reverse Transfer wizard `stock.return.picking`. A staging write test proved the path and
one trap: **`create` with only the `active_*` context yields an empty wizard**, because the lines come from
the `picking_id` onchange, which an RPC `create` never runs. The working sequence is:

1. `onchange` with **named** arguments → header values + one line create-command per returnable move;
2. `create` the wizard with those values (requested line set, every other line 0);
3. `create_returns` → a `stock.picking` action whose `res_id` is the new return.

This task puts those three steps in a new private module of pure functions over an injected `execute`,
so the wizard mechanics are testable without the toolkit class and stay out of `fieldservice.py`. No tools
live here; nothing is exported.

---

## Scope

**Ladder**: R7 · reuses `OdooToolkit._execute` call shape (`odoo/toolkit.py:278`), `ReturnLine` (TASK-6481), `OdooError` (`parrot.interfaces.odoointerface`, already imported by `fieldservice.py`) · est. 110 LOC

- Create `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py` with `Execute`,
  `_RETURN_ONCHANGE_SPEC`, `open_return_wizard`, `plan_return_lines`, `create_return` (spec §3 M3 v0.6
  skeleton) plus two private helpers `_context` and `_rel_id`.

**NOT in scope**: approval, reason, photo, read-back (TASK-6492); tests (TASK-6495); exports (none: private module).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py` | CREATE | Wizard helpers |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections.abc import Awaitable, Callable          # stdlib
from typing import Any                                    # stdlib
from parrot.interfaces.odoointerface import OdooError     # verified: imported the same way at fieldservice.py:18 @ be613df9a5
from .models.fieldservice_inputs import ReturnLine        # created by TASK-6481 (fieldservice_inputs.py:101 @ be613df9a5)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py (dev and be613df9a5)
async def _execute(self, model: str, method: str, args: list[Any] | None = None,
                   kwargs: dict[str, Any] | None = None) -> Any:   # line 278 — the toolkit passes its bound method as `execute`

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py (be613df9a5)
class ReturnLine(BaseModel):   # line 101
    product_id: int            # ge=1
    quantity: float            # gt=0, finite
```

**Odoo wire contract (spec §6 RPC shape, §8 Q2 — verified live):**
- `onchange`: `execute("stock.return.picking", "onchange", [[]], {"values": {"picking_id": pid}, "field_name": "picking_id", "field_onchange": _RETURN_ONCHANGE_SPEC, "context": ctx})`
  with `ctx = {"active_model": "stock.picking", "active_id": pid, "active_ids": [pid]}`. The named form was
  re-verified read-only on production. Result: `{"value": {...}, ...}`; `value` holds `location_id`,
  `original_location_id`, `parent_location_id`, `company_id` and `product_return_moves`, a list of
  `[0, 0, {"product_id", "quantity", "move_id", "uom_id", "to_refund"}]` commands. Relational values arrive as
  `[id, name]` pairs. Odoo decides the line set (only returnable moves get a line; a 14-move delivery
  produced 1 line in one production sample).
- `create`: `execute("stock.return.picking", "create", [values], {"context": ctx})` → an int id (XML-RPC) or a
  one-element list (JSON-2 `vals_list`); accept both.
- `create_returns`: `execute("stock.return.picking", "create_returns", [[wizard_id]], {"context": ctx})` →
  `{"res_model": "stock.picking", "res_id": <int>, "type": "ir.actions.act_window", ...}`.

### Does NOT Exist
- ~~defaults from `stock.return.picking.create` with context only~~ — verified: empty wizard, no lines (spec §8 Q2 step 1).
- ~~positional `onchange([], values, field, spec)`~~ — JSON-2 maps at most one positional id collection (spec S6, `Json2Transport._build_body`); always the named form.
- ~~a `reason` field on `stock.return.picking`~~ — the reason is posted on the new picking by TASK-6492.
- ~~`has_tracking` in the onchange line values~~ — not returned; TASK-6492 adds it to each line from a `stock.move` read before calling `plan_return_lines`.
- ~~`_onchange_picking_id` via RPC~~ — private methods are not callable over RPC; use the public `onchange`.

---

## Acceptance Criteria

- [ ] `open_return_wizard` sends exactly the named-argument tuple above and returns
      `{"header": {...ids...}, "lines": [{product_id, move_id, uom_id: int, quantity: float, to_refund: bool, ...}]}`;
      `[id, name]` pairs become ids; `False`/missing header values are dropped.
- [ ] `plan_return_lines` returns adjusted lines (requested quantity on its single line, `0.0` elsewhere,
      no `has_tracking` key) and `[]` warnings, or warning codes `product_not_delivered:<pid>`,
      `ambiguous_product:<pid>`, `tracked_product_unsupported:<pid>`, `exceeds_returnable:<pid>`.
- [ ] `create_return` returns the int `res_id`; raises `OdooError` when the action is not a `stock.picking`
      action with an int `res_id`. It never retries.
- [ ] Every function ≤ 60 lines, complexity ≤ 10; `ruff check` + `black --check` pass.

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py#ReturnLine"
  ]
}
```

---

## Implementation Notes

- Pure functions over an injected `execute`: no class, no state, no logging of quantities beyond ids — so
  TASK-6495 can test them with a fake `execute` and no toolkit.
- Quantity comparison uses a small tolerance (`1e-9`) so a float echo of the same number is not "exceeds".
- Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`.

---

## Implementation Blueprint

### Steps (in order)
1. Create the module with imports, constants and `_context`/`_rel_id` — *why*: one context builder so the
   three calls can never disagree on the active record.
2. Write `open_return_wizard` — *why*: it is the only way to get the lines (spec §8 Q2 step 1–2).
3. Write `plan_return_lines` and fill its FILL IN — *why*: every refusal happens before approval and before
   any write (spec §2: conflict, no write).
4. Write `create_return` — *why*: one place validates the action shape; ambiguous failures propagate to the
   caller, which reports and never replays.
5. `ruff check` + `black`.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py` (CREATE)
```python
"""Reverse Transfer (``stock.return.picking``) helpers for ``create_return_draft`` (FEAT-936 v0.6).

Private module: no tools, no exports. Verified call path in spec §8 Q2 and §6 "RPC shape constraints".
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from parrot.interfaces.odoointerface import OdooError

from .models.fieldservice_inputs import ReturnLine

Execute = Callable[..., Awaitable[Any]]

_WIZARD = "stock.return.picking"
_HEADER_FIELDS = ("location_id", "original_location_id", "parent_location_id", "company_id")
_TOLERANCE = 1e-9

#: onchange spec for the wizard header and its product_return_moves sub-fields; module-private.
_RETURN_ONCHANGE_SPEC: dict[str, str] = {
    "picking_id": "1",
    "location_id": "",
    "original_location_id": "",
    "parent_location_id": "",
    "company_id": "",
    "product_return_moves": "",
    "product_return_moves.product_id": "",
    "product_return_moves.quantity": "",
    "product_return_moves.move_id": "",
    "product_return_moves.uom_id": "",
    "product_return_moves.to_refund": "",
}


def _context(picking_id: int) -> dict[str, Any]:
    """Context that makes the wizard act on *picking_id* (Odoo's ``active_*`` convention)."""
    return {"active_model": "stock.picking", "active_id": picking_id, "active_ids": [picking_id]}


def _rel_id(value: Any) -> Any:
    """``[id, name]`` → ``id``; ``False`` → ``None``; anything else unchanged."""
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return None if value is False else value


async def open_return_wizard(execute: Execute, picking_id: int) -> dict[str, Any]:
    """Run ``stock.return.picking.onchange`` for ``picking_id`` with named arguments (§6 RPC shape) and the
    active_model/active_id/active_ids context.

    Returns ``{"header": {...}, "lines": [...]}`` with relational values normalized to ids. A plain ``create``
    with only the context yields an empty wizard in the verified deployment; never rely on it.
    """
    result = await execute(
        _WIZARD,
        "onchange",
        [[]],
        {
            "values": {"picking_id": picking_id},
            "field_name": "picking_id",
            "field_onchange": _RETURN_ONCHANGE_SPEC,
            "context": _context(picking_id),
        },
    )
    value = (result or {}).get("value") or {}
    header = {key: _rel_id(value[key]) for key in _HEADER_FIELDS if value.get(key)}
    lines: list[dict[str, Any]] = []
    for command in value.get("product_return_moves") or []:
        # FILL IN: keep only [0, 0, {...}] create-commands; normalize product_id/move_id/uom_id with _rel_id,
        #   quantity to float (missing → 0.0), to_refund to bool; skip a command whose product_id or move_id is None
        #   — bounded by AC "open_return_wizard" and spec §6 (relational values arrive as [id, name])
        ...
    return {"header": header, "lines": lines}
```
**Why:** named arguments keep the tuple mappable by JSON-2 (one positional id collection). Normalizing here
means `create` later receives plain ids, which Odoo requires for a `[0, 0, vals]` command.

```python
def plan_return_lines(
    wizard_lines: list[dict[str, Any]], requested: list[ReturnLine],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Map each requested product to exactly one wizard line; set its quantity, zero every other line.

    Returns the adjusted lines and warning codes (``product_not_delivered``, ``ambiguous_product``,
    ``exceeds_returnable``, ``tracked_product_unsupported``, each suffixed ``:<product_id>``); any warning
    means the caller writes nothing.
    """
    by_product: dict[int, list[dict[str, Any]]] = {}
    for line in wizard_lines:
        by_product.setdefault(int(line["product_id"]), []).append(line)
    wanted: dict[int, float] = {}
    warnings: list[str] = []
    for item in requested:
        # FILL IN: no line → "product_not_delivered:<pid>"; >1 lines → "ambiguous_product:<pid>";
        #   line.get("has_tracking", "none") != "none" → "tracked_product_unsupported:<pid>";
        #   item.quantity > line["quantity"] + _TOLERANCE → "exceeds_returnable:<pid>"; else wanted[line move_id] = item.quantity
        #   — bounded by spec §2 "One call returns against one done delivery picking" and AC10
        ...
    adjusted = [
        {key: val for key, val in line.items() if key != "has_tracking"}
        | {"quantity": wanted.get(int(line["move_id"]), 0.0)}
        for line in wizard_lines
    ]
    return adjusted, warnings
```
**Why:** keying `wanted` by `move_id` (not product) keeps the mapping exact even when Odoo returns one line
per move; refusing ambiguity is the spec's rule, never a guess.

```python
async def create_return(
    execute: Execute, picking_id: int, header: dict[str, Any], lines: list[dict[str, Any]],
) -> int:
    """Create the wizard with ``header`` + ``lines``, call ``create_returns``, return the action's ``res_id``.

    Raises ``OdooError`` when the response is not a ``stock.picking`` action with an integer ``res_id``.
    """
    context = _context(picking_id)
    values = {"picking_id": picking_id, **header, "product_return_moves": [[0, 0, line] for line in lines]}
    created = await execute(_WIZARD, "create", [values], {"context": context})
    wizard_id = created[0] if isinstance(created, list) else created
    action = await execute(_WIZARD, "create_returns", [[wizard_id]], {"context": context})
    # FILL IN: return action["res_id"] when action is a dict, action.get("res_model") == "stock.picking" and
    #   res_id is an int; otherwise raise OdooError("create_returns did not return a stock.picking action")
    #   without echoing the action — bounded by AC "create_return" and spec §2 (no replay, sanitized errors)
    ...
```
**Why:** the caller needs one unambiguous picking id to read back and report; anything else is an error the
caller turns into a non-replayed outcome.

### FILL IN checklist
- [ ] `open_return_wizard`: command filter and normalization loop.
- [ ] `plan_return_lines`: the four refusal rules and the `wanted` map.
- [ ] `create_return`: action-shape validation.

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
9. **Close the task** with `parrot sdd task close TASK-6490 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Created fieldservice_returns.py with open_return_wizard, plan_return_lines, create_return per blueprint; FILL INs completed. Smoke-checked with a fake execute; ruff/black clean. Unit tests belong to TASK-6495.

**Deviations from spec**: none
