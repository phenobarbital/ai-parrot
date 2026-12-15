# TASK-6483: OdooFieldServiceToolkit — get_loading_summary and get_return_summary

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6482
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2, second half: the two summary reads. Since v0.4 they no longer depend on Q2. Both
read the stock moves of the pickings linked to the day's orders (§8 Q1/Q2 partial evidence):
- **deliveries** are outgoing pickings (`picking_type_code = "outgoing"`), warehouse → kiosk;
- **returns** are incoming pickings (`picking_type_code = "incoming"`), kiosk → warehouse.

The link is `stock.picking.fsm_order_id`.

---

## Scope

**Ladder**: R7 · reuses `OdooToolkit._execute` (`odoo/toolkit.py:278`) and the TASK-6482 helpers `_search_all`, `_order_domain`, `_location_tz`, `_local_date` · est. 220 LOC (M2 total, shared with TASK-6482)

- Add the private helper `_day_rows(rep_id, day)`. It returns the representative's `fsm.order` rows
  whose local scheduled date equals `day`, or today in the location tz when `day is None`.
- Add the private helper `_sum_moves(picking_domain)`. It finds the pickings, reads their non-cancelled moves
  and aggregates `product_uom_qty` per `(product_id, product_uom)`.
- Implement `get_loading_summary(rep_id, date=None)` over outgoing pickings that are not cancelled.
- Implement `get_return_summary(rep_id, date=None)` over incoming pickings that are neither `done` nor `cancel`.

**NOT in scope**:
- Any picking write.
- Return creation (later batch, Q2).
- Exports and tests (TASK-6485/6487).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | Two summary tools and two private helpers |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Add to fieldservice.py's existing import block:
from .models.fieldservice_envelopes import LoadingSummaryLine, ReturnSummaryLine  # created by TASK-6481
from .models.fieldservice_inputs import GetLoadingSummaryInput, GetReturnSummaryInput  # created by TASK-6481
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py (created by TASK-6482)
class OdooFieldServiceToolkit(OdooToolkit):
    def _order_domain(self, *clauses: tuple[str, str, Any]) -> list[Any]
    async def _search_all(self, model: str, domain: list[Any], fields: list[str], order: str = "id") -> list[dict[str, Any]]
    async def _location_tz(self, location_ids: list[int]) -> dict[int, str]
    @staticmethod
    def _local_date(value: str | None, tz_name: str) -> date | None
    @staticmethod
    def _m2o_id(value: Any) -> int | None
    async def get_today_fsos(self, rep_id: int) -> list[FsmOrder]   # reuse its window logic, do not duplicate it
```

**Odoo wire contract (Odoo 16 core `stock` + deployment addon, §8 Q1):**
- `stock.picking`: `fsm_order_id` (m2o `fsm.order`, deployment addon), `picking_type_code`
  (related selection `incoming`/`outgoing`/`internal`), `state`.
- `stock.move`: `picking_id`, `product_id` (m2o `[id, name]`), `product_uom` (m2o `uom.uom`),
  `product_uom_qty` (float), `state`.

### Does NOT Exist
- ~~summing quantities across different `product_uom`~~ — never; one line per `(product_id, uom_id)` (AC5).
- ~~`stock.move.quantity` as the planned quantity in Odoo 16~~ — use `product_uom_qty`. (`quantity_done` is the done quantity; it is not used here.)
- ~~`fsm.order.products_request` as the loading source~~ — a deployment addon; the spec keeps it "to be confirmed". Do not read it.
- ~~an existing aggregation helper for stock moves~~ — `aggregate_records` exists on the base, but its responses vary by version; aggregate in Python here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._execute"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Refactor `get_today_fsos` (TASK-6482) so it and the summaries share `_day_rows`. Its public behavior
  must not change. *Why*: one day-selection rule, tested once (AC5).
- An empty day returns `[]` (a valid empty route). An RPC error propagates (spec §2: never disguise errors as empty).
- Deterministic output: sort lines by `(product_name, product_id, uom_id)`.
- Complexity ≤ 10 and ≤ 60 lines per function.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two imports to the import block — *why*: the contract allows only these new symbols.
2. Add `_day_rows` and make `get_today_fsos` use it — *why*: shared day rule.
3. Add `_sum_moves`, then the two tools.
4. `ruff check` + `black`.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6482: grep -c 'from .models.fieldservice_inputs import GetKioskInput, GetTodayFsosInput' fieldservice.py)
# REPLACE that import line with:
from .models.fieldservice_envelopes import LoadingSummaryLine, ReturnSummaryLine
from .models.fieldservice_inputs import (
    GetKioskInput,
    GetLoadingSummaryInput,
    GetReturnSummaryInput,
    GetTodayFsosInput,
)
```

```python
# AFTER — append inside class OdooFieldServiceToolkit, below get_kiosk (end of class)
    async def _day_rows(self, rep_id: int, day: date | None) -> list[dict[str, Any]]:
        """Return the rep's fsm.order rows whose scheduled date, in the kiosk's tz, equals *day* (today if None)."""
        # FILL IN: move the window+filter logic from get_today_fsos here; for an explicit day use the window
        #          [day-1, day+2) UTC; compare _local_date(...) with day (or now in that tz) — bounded by §8 Q1
        raise NotImplementedError

    async def _sum_moves(self, picking_domain: list[Any]) -> dict[tuple[int, int], dict[str, Any]]:
        """Aggregate non-cancelled moves of the matching pickings per (product_id, uom_id)."""
        pickings = await self._search_all("stock.picking", picking_domain, ["id"])
        if not pickings:
            return {}
        moves = await self._search_all(
            "stock.move",
            [("picking_id", "in", [p["id"] for p in pickings]), ("state", "!=", "cancel")],
            ["product_id", "product_uom", "product_uom_qty"],
        )
        totals: dict[tuple[int, int], dict[str, Any]] = {}
        # FILL IN: key=(product id, uom id); skip moves without either; sum product_uom_qty; keep product name — bounded by AC5
        return totals

    @tool_schema(GetLoadingSummaryInput)
    async def get_loading_summary(self, rep_id: int, date: str | None = None) -> list[LoadingSummaryLine]:
        """Consolidate the day's outbound (delivery) moves by product and unit of measure."""
        order_ids = [r["id"] for r in await self._day_rows(rep_id, self._parse_day(date))]
        if not order_ids:
            return []
        totals = await self._sum_moves(
            [("fsm_order_id", "in", order_ids), ("picking_type_code", "=", "outgoing"), ("state", "!=", "cancel")]
        )
        # FILL IN: build LoadingSummaryLine(product_id, product_name, uom_id, total_qty) sorted deterministically
        raise NotImplementedError

    @tool_schema(GetReturnSummaryInput)
    async def get_return_summary(self, rep_id: int, date: str | None = None) -> list[ReturnSummaryLine]:
        """Summarize the day's pending return moves (incoming pickings not done/cancelled) by product and UoM."""
        order_ids = [r["id"] for r in await self._day_rows(rep_id, self._parse_day(date))]
        if not order_ids:
            return []
        totals = await self._sum_moves(
            [("fsm_order_id", "in", order_ids), ("picking_type_code", "=", "incoming"),
             ("state", "not in", ["done", "cancel"])]
        )
        # FILL IN: build ReturnSummaryLine(product_id, product_name, uom_id, qty_to_return) sorted deterministically
        raise NotImplementedError

    @staticmethod
    def _parse_day(value: str | None) -> date | None:
        """Parse an already-validated ISO date string (the input model checked the format)."""
        return date.fromisoformat(value) if value else None
```
**Why**: both summaries share one picking → move path. They differ only in picking type and state, so
the "draft vs outbound" distinction is a domain, not duplicated code. Pickings and moves are fetched
page by page with `_search_all`.

### FILL IN checklist
- [ ] `_day_rows` — shared day rule; `get_today_fsos` now uses it; bounded by §8 Q1
- [ ] `_sum_moves` — per `(product, uom)` sum, skip incomplete moves; bounded by AC5
- [ ] `get_loading_summary` / `get_return_summary` — deterministic line lists

---

## Acceptance Criteria

- [ ] Both summaries return one line per `(product_id, uom_id)` and never mix units.
- [ ] Loading counts outgoing, non-cancelled pickings. Returns count incoming pickings that are neither done nor cancelled.
- [ ] Moves of other orders or other representatives never appear (the domains are scoped by order ids).
- [ ] An empty day returns `[]`; RPC errors propagate.
- [ ] `get_today_fsos` behaves as before (it now uses `_day_rows`).
- [ ] `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_odoo_toolkit.py -q`

---

## Test Specification

Covered by TASK-6487 (`test_summaries_product_uom_and_provenance`, `test_route_selection_and_day_bounds`).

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
9. **Close** with `parrot sdd task close TASK-6483 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: Added `_day_rows` (now also does the ordering by location name then id, so `get_today_fsos` is just
`_to_order` over its rows), `_sum_moves`, `_parse_day`, plus a small private `_sorted_totals` helper shared by both
summaries. For an explicit date the UTC window is [day-1, day+2) and the comparison target is that date; for
`None` it is today in each kiosk's tz. Validation: test_odoo_toolkit 94-suite green; ruff clean; fake-transport
smoke run (units never merged, product-less moves skipped, picking domains outgoing / incoming-not-done-or-cancel,
an order whose local date differs is excluded, empty day returns []).

**Deviations from spec**: none
