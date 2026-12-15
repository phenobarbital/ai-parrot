# TASK-6491: get_fso_detail — one order with kiosk, pickings and move lines

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6489, TASK-6484, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 2, AC17). A consumer that shows one field-service order needs it
with its kiosk, its delivery and return pickings and their stock lines, read live. The batch 1 tools are
rep/day-centric; `get_fso_detail(order_id)` is the per-order read. Read-only: no approval, no write.

---

## Scope

**Ladder**: R7 · reuses `_order_domain`, `_search_all`, `_to_order`, `_to_location`, `_m2o_id`, `_m2o_name`, `_returns_pending`, `_LOCATION_FIELDS` (all in `fieldservice.py` @ `be613df9a5`), `OdooToolkit._read_one`/`_get_fields_metadata` · est. 50 LOC (M2 v0.6 delta)

- Add `get_fso_detail(order_id) -> FsmOrderDetail` with `@tool_schema(GetFsoDetailInput)`.
- Add private helpers `_order_pickings(order_id)` and `_to_picking(row, moves)` to keep each function ≤ 60
  lines / complexity ≤ 10.
- Add module constants `_PICKING_FIELDS` and `_MOVE_FIELDS`.

**NOT in scope**: `create_return_draft` (TASK-6492, same file, runs after this task); exports (TASK-6493);
tests (TASK-6495); the location/date lookup (spec Q7: not added).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | `get_fso_detail`, two helpers, two constants, imports |

---

## Codebase Contract (Anti-Hallucination)

Anchors verified on branch `feat-FEAT-936-odoo-fieldservice-toolkit` at `be613df9a5`.

### Verified Imports
```python
# Already in fieldservice.py @ be613df9a5:
from parrot.interfaces.odoointerface import OdooError                 # line 18
from parrot.tools.decorators import requires_permission, tool_schema  # line 19
from .models.fieldservice_entities import FsmLocation, FsmOrder       # line 23
# EXTEND (created by TASK-6489):
from .models.fieldservice_envelopes import FsmMoveLine, FsmOrderDetail, FsmPickingDetail
from .models.fieldservice_inputs import GetFsoDetailInput
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py @ be613df9a5
_ORDER_FIELDS = ["name", "stage_id", "person_id", "location_id", "scheduled_date_start", "company_id"]  # line 41
_LOCATION_FIELDS = [...]                                                                      # line 42
def _order_domain(self, *clauses: tuple[str, str, Any]) -> list[Any]                          # line 120 — adds company scope
async def _search_all(self, model: str, domain: list[Any], fields: list[str], order: str = "id") -> list[dict[str, Any]]  # line 127
@staticmethod def _m2o_id(value: Any) -> int | None                                            # line 164
@staticmethod def _m2o_name(value: Any) -> str | None                                          # line 169
@classmethod def _to_order(cls, row: dict[str, Any]) -> FsmOrder                               # line 176
@classmethod def _to_location(cls, row: dict[str, Any]) -> FsmLocation                         # line 188
async def get_kiosk(self, location_id: int) -> FsmLocation                                     # line 222 — metadata-filtered fields, raises when missing
async def _returns_pending(self, order_id: int) -> bool                                        # line 373

# packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py
async def _read_one(self, model: str, record_id: int, fields: list[str] | None = None) -> dict[str, Any]  # line 294
async def _get_fields_metadata(self, model: str) -> dict[str, Any]                                       # line 307
```

**Odoo wire contract (verified live, Odoo 16):**
- `stock.picking`: `fsm_order_id`, `picking_type_code` (`outgoing` delivery / `incoming` return), `state`,
  `name`, `location_id`, `location_dest_id`, `date_done`, `move_ids`.
- `stock.move`: `picking_id`, `product_id`, `product_uom`, `product_uom_qty`, `quantity_done`, `state`,
  `origin_returned_move_id`. (No `quantity` field in Odoo 16.)

### Does NOT Exist
- ~~`get_fso_detail`, `_order_pickings`, `_to_picking`~~ — absent at `be613df9a5` (spec §6 N4).
- ~~`stock.picking.return_id`~~ — not a field in the target Odoo 16 (verified with `fields_get`); return provenance is on `stock.move.origin_returned_move_id`.
- ~~reading the order with `_read_one`~~ — it bypasses the company scope; use `_search_all` with `_order_domain(("id", "=", order_id))` so an out-of-company order is "not found" (spec §2, AC17).
- ~~fabricated `rep_id`~~ — an unassigned order keeps `rep_id=None` (TASK-6489 made it optional).

---

## Acceptance Criteria

- [ ] Order read goes through `_order_domain` (company scope); no row → `OdooError` (missing or out of scope, same message, no hint which).
- [ ] Kiosk: when the order has a `location_id`, `location` is the same `FsmLocation` that `get_kiosk` builds
      (reuse `get_kiosk`, do not duplicate its field filtering); no location → `None`.
- [ ] Pickings: every non-cancelled `stock.picking` with `fsm_order_id = order_id`, split into `deliveries`
      (`outgoing`) and `returns` (`incoming`), each sorted by id; other type codes are ignored.
- [ ] Each picking carries its non-cancelled moves as `FsmMoveLine`s: `demand_qty = product_uom_qty`,
      `done_qty = quantity_done`, `uom_id = product_uom[0]`, `returned_move_id = origin_returned_move_id[0]` or `None`.
- [ ] `returns_pending` comes from `_returns_pending(order_id)` (same predicate as `complete_fso`).
- [ ] All reads paginate through `_search_all`; at most 3 searches besides the order and kiosk reads (pickings, moves, nothing per picking).
- [ ] Functions ≤ 60 lines, complexity ≤ 10 (est. ~55 new lines).

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._order_domain",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._search_all",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._to_order",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit.get_kiosk",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._returns_pending",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmOrderDetail"
  ]
}
```

---

## Implementation Notes

- Two searches cover all pickings and all moves of the order (`picking_id in [...]`), then group moves by
  picking in memory — never one RPC per picking.
- Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the two model import statements — *why*: only contract symbols.
2. Add `_PICKING_FIELDS` / `_MOVE_FIELDS` below `_LOCATION_FIELDS` — *why*: one place lists the wire fields.
3. Add `get_fso_detail`, `_order_pickings`, `_to_picking` right before the summaries section marker — *why*:
   keeps the read tools together.
4. Fill the FILL INs; `ruff check` + `black`; run the validation command.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .models.fieldservice_envelopes import FsmStageResult, LoadingSummaryLine, ReturnSummaryLine' fieldservice.py @ be613df9a5)
# REPLACE that line with:
from .models.fieldservice_envelopes import (
    FsmMoveLine,
    FsmOrderDetail,
    FsmPickingDetail,
    FsmStageResult,
    LoadingSummaryLine,
    ReturnSummaryLine,
)
```
```python
# AFTER — insert below `    CompleteFsoInput,` inside the fieldservice_inputs import block
# occurrences: 1 (verified: grep -c '    CompleteFsoInput,' fieldservice.py @ be613df9a5)
    GetFsoDetailInput,
```
```python
# AFTER — insert below `_PAGE = 200`
# occurrences: 1 (verified: grep -c '_PAGE = 200' fieldservice.py @ be613df9a5)
_PICKING_FIELDS = ["name", "state", "picking_type_code", "location_id", "location_dest_id", "date_done"]
_MOVE_FIELDS = [
    "picking_id", "product_id", "product_uom", "product_uom_qty", "quantity_done", "state", "origin_returned_move_id",
]
```
```python
# BEFORE — insert above `    # ------------------------------------------------------------------ summaries`
# occurrences: 1 (verified: grep -c '    # ------------------------------------------------------------------ summaries' fieldservice.py @ be613df9a5)
    @tool_schema(GetFsoDetailInput)
    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail:
        """Read one order within the company scope, its kiosk and its non-cancelled pickings with move lines.

        Raises ``OdooError`` when the order is missing or outside the configured company. ``returns_pending``
        uses the same predicate as ``complete_fso``. Read-only, no approval gate.
        """
        rows = await self._search_all("fsm.order", self._order_domain(("id", "=", order_id)), _ORDER_FIELDS)
        if not rows:
            raise OdooError(f"fsm.order {order_id} not found")
        order = self._to_order(rows[0])
        location_id = self._m2o_id(rows[0].get("location_id"))
        location = await self.get_kiosk(location_id) if location_id else None
        deliveries, returns = await self._order_pickings(order_id)
        return FsmOrderDetail(
            order=order,
            location=location,
            deliveries=deliveries,
            returns=returns,
            returns_pending=await self._returns_pending(order_id),
        )

    async def _order_pickings(self, order_id: int) -> tuple[list[FsmPickingDetail], list[FsmPickingDetail]]:
        """All non-cancelled pickings of the order with their moves, split into (deliveries, returns)."""
        pickings = await self._search_all(
            "stock.picking", [("fsm_order_id", "=", order_id), ("state", "!=", "cancel")], _PICKING_FIELDS
        )
        if not pickings:
            return [], []
        moves = await self._search_all(
            "stock.move",
            [("picking_id", "in", [p["id"] for p in pickings]), ("state", "!=", "cancel")],
            _MOVE_FIELDS,
        )
        # FILL IN: group moves by _m2o_id(move["picking_id"]); build _to_picking(row, its moves) for each picking
        #   whose picking_type_code is "outgoing" (deliveries) or "incoming" (returns), ignore other codes;
        #   both lists sorted by picking id — bounded by AC "Pickings"
        ...

    @classmethod
    def _to_picking(cls, row: dict[str, Any], moves: list[dict[str, Any]]) -> FsmPickingDetail:
        """Normalize one picking row and its move rows (False → None, [id, name] → id)."""
        # FILL IN: FsmMoveLine per move — move_id=move["id"], product_id=_m2o_id(product_id),
        #   product_name=_m2o_name(product_id) or "", uom_id=_m2o_id(product_uom), demand_qty=float(product_uom_qty or 0),
        #   done_qty=float(quantity_done or 0), state, returned_move_id=_m2o_id(origin_returned_move_id);
        #   skip a move without product or uom (log at debug); then FsmPickingDetail(picking_id=row["id"], name,
        #   state, picking_type_code, location_id/location_dest_id (False → None), date_done (False → None), lines)
        #   — bounded by AC "Each picking carries..." and spec §2 (no fabricated values)
        ...
```
**Why:** reusing `get_kiosk` keeps one source of truth for kiosk normalization and its metadata guard; the
company-scoped search is what makes an out-of-company order indistinguishable from a missing one.

### FILL IN checklist
- [ ] `_order_pickings`: grouping, split by type code, sorting.
- [ ] `_to_picking`: move and picking normalization.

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
9. **Close the task** with `parrot sdd task close TASK-6491 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Added get_fso_detail, _order_pickings, _to_picking, _PICKING_FIELDS/_MOVE_FIELDS and imports. Smoke-checked with stubbed _search_all (company-scoped miss raises OdooError, delivery/return split, returned_move_id, returns_pending). Existing 44 toolkit tests pass; new tests are TASK-6495.

**Deviations from spec**: none
