# TASK-6492: create_return_draft — gated Reverse Transfer with read-back

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6490, TASK-6491, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 3, §8 Q2 resolved, AC7, AC10). Q2 was settled by a staging write
test: the Reverse Transfer wizard works over RPC with **onchange → create → `create_returns`** (helpers from
TASK-6490), and the new return is an **unvalidated incoming picking in state `assigned`**, linked to the order
by Odoo itself. The method keeps its fixed name `create_return_draft`, but success means "unvalidated return",
never `draft` (spec §2 Return lifecycle).

Order of operations (spec §3 M3 v0.6 docstring):
validate input → resolve the order's single done delivery → open the wizard and plan the lines (refusals here,
before anyone is asked) → `_confirm_rep` → re-open and re-plan (stale → `conflict`) → `create_return` →
post the reason → optional photo → read back.

---

## Scope

**Ladder**: R7 · reuses `_confirm_rep`, `_read_order_stage`, `_search_all`, `_m2o_id` (`fieldservice.py` @ `be613df9a5`), `open_return_wizard`/`plan_return_lines`/`create_return` (TASK-6490), `attach_document` (`odoo/toolkit.py:923`) · est. 150 LOC (M3 v0.6 delta)

- Add `create_return_draft` with `@requires_permission("odoo.write")` and `@tool_schema(CreateReturnDraftInput)`.
- Add private helpers (each ≤ 60 lines, complexity ≤ 10): `_return_refusal`, `_done_delivery`,
  `_plan_return`, `_incoming_ids`, `_finish_return`.
  If `create_return_draft` exceeds 60 lines once filled, move everything after the first plan into a
  private `_approved_create(...)` helper (same file) rather than growing the method.

**NOT in scope**: `validate_returns` / `validate_loading_pick` / `_verify_manager_pin` (blocked by Q4);
lot/serial-tracked products (refused, deferred); backorders; tests (TASK-6495); exports (none new).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | `create_return_draft` + helpers + imports |

---

## Codebase Contract (Anti-Hallucination)

Anchors verified on branch `feat-FEAT-936-odoo-fieldservice-toolkit` at `be613df9a5`; TASK-6491 edits the
same file first (it adds imports and inserts above the summaries marker — anchors below are unaffected).

### Verified Imports
```python
# Already in fieldservice.py @ be613df9a5: OdooError (line 18), requires_permission/tool_schema (line 19).
# EXTEND:
from parrot_tools.odoo.models.entities import StockPicking          # verified: odoo/models/entities.py:227 (dev and branch)
from . import fieldservice_returns as returns                        # created by TASK-6490
from .models.fieldservice_envelopes import FsmReturnDraftResult      # created by TASK-6481 (envelopes line 31)
from .models.fieldservice_inputs import CreateReturnDraftInput, ReturnLine  # created by TASK-6481 (inputs lines 133, 101)
```

### Existing Signatures to Use
```python
# fieldservice.py @ be613df9a5
async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool        # line 332
async def _read_order_stage(self, order_id: int) -> dict[str, Any]                       # line 356 — name, stage_id, person_id, company_id
async def _search_all(self, model, domain, fields, order="id") -> list[dict[str, Any]]   # line 127
@staticmethod def _m2o_id(value: Any) -> int | None                                       # line 164
self._company_id: int | None                                                              # set in __init__ (line 101)

# odoo/toolkit.py (dev and branch)
async def _execute(self, model, method, args=None, kwargs=None) -> Any                   # line 278
async def _read_one(self, model, record_id, fields=None) -> dict[str, Any]               # line 294
async def attach_document(self, res_model: str, res_id: int, name: str, source: str,
                          mimetype: Optional[str] = None, description: Optional[str] = None) -> BinaryFieldResult  # line 923

# odoo/models/fieldservice_envelopes.py @ be613df9a5
class FsmReturnDraftResult(BaseModel):  # line 31
    status: Literal["created", "denied", "conflict", "partial", "error"]
    picking: StockPicking | None = None
    attachment: BinaryFieldResult | None = None
    warnings: list[str] = Field(default_factory=list)

# odoo/fieldservice_returns.py (TASK-6490)
async def open_return_wizard(execute, picking_id: int) -> dict[str, Any]            # {"header": {...}, "lines": [...]}
def plan_return_lines(wizard_lines, requested: list[ReturnLine]) -> tuple[list[dict], list[str]]
async def create_return(execute, picking_id: int, header: dict, lines: list[dict]) -> int
```

**Odoo wire contract (spec §8 Q2, verified live):**
- Done delivery: `stock.picking` with `fsm_order_id = order_id`, `picking_type_code = "outgoing"`, `state = "done"`.
- Tracking: `stock.move.has_tracking` (`"none"` | `"lot"` | `"serial"`) for the wizard lines' `move_id`s.
- Reason: `_execute("stock.picking", "message_post", [[picking_id]], {"body": reason})` — the one call of this
  path **not** exercised live; failure → warning `reason_not_recorded`, status `partial`, never undo.
- Read-back fields: `name`, `state`, `picking_type_code`, `fsm_order_id`, `location_id`, `location_dest_id`,
  `origin`, `move_ids`. Success predicate: incoming, `fsm_order_id == order_id`, state not in `done`/`cancel`
  (observed `assigned`).

### Does NOT Exist
- ~~a `draft` state after `create_returns`~~ — observed `assigned`; never write or report `draft` (spec §2).
- ~~a wizard reason field~~ — post the reason on the picking.
- ~~replaying `create_returns` after an ambiguous failure~~ — forbidden (spec §2); detect a new return instead.
- ~~`ToolManager._confirm_call` as the gate~~ — `_confirm_rep` is the gate (spec §2).
- ~~local-path photos~~ — `CreateReturnDraftInput` already rejects them (TASK-6481); pass the validated value to `attach_document`.

---

## Acceptance Criteria

- [ ] Input is validated as `CreateReturnDraftInput` inside the method (direct calls too; dict or `ReturnLine` lines) before any RPC.
- [ ] Missing order → `error` `not_found`; out-of-company → `error` `out_of_company`; no representative →
      `denied` `no_representative`; zero done deliveries → `conflict` `no_done_delivery`; more than one →
      `conflict` `multiple_done_deliveries`. None of these prompts or writes.
- [ ] `plan_return_lines` warnings (enriched with `has_tracking`) → `conflict` with those warnings, no prompt, no write.
- [ ] Approval summary names the order (name and id), the delivery picking, each product id and quantity, and the reason; anything but approval → `denied` `approval_not_granted`, no write.
- [ ] After approval the wizard is re-opened and re-planned; any warning or a different planned line set → `conflict` `stale_after_approval`, no write.
- [ ] `create_return` exception: if an incoming picking of the order appears that was not there before, `partial` with that picking and `create_returns_unconfirmed`; else `error` `create_failed:<ExceptionType>`. Never retried.
- [ ] Reason post failure → `reason_not_recorded`; photo failure → `attachment_failed:<ExceptionType>`; read-back failure → `verification_failed`; read-back not matching the success predicate → `error` `unexpected_return_state`. Any warning after creation → `partial`; otherwise `created`. The picking is always included once it exists.
- [ ] No quantity, reason or photo content in log lines (ids and exception type names only).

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
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._confirm_rep",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._read_order_stage",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit._search_all",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit.attach_document",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._read_one",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py#StockPicking",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmReturnDraftResult"
  ]
}
```

---

## Implementation Notes

- `_plan_return` = `open_return_wizard` + one `stock.move` read for `has_tracking` + `plan_return_lines`; it is
  called twice (before and after approval) — the second call is the stale-state check (spec §2).
- Compare the two plans by `[(move_id, quantity)]` of lines with quantity > 0.
- Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`.

---

## Implementation Blueprint

### Steps (in order)
1. Extend imports — *why*: only contract symbols.
2. Add the helpers, then `create_return_draft`, at the end of the class below `_verify_completed` — *why*:
   write workflows stay together after `complete_fso`.
3. Fill the FILL INs; `ruff check` + `black`; run the validation command.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# AFTER — insert below `from .transport import AbstractOdooTransport, Protocol`
# occurrences: 1 (verified: grep -c 'from .transport import AbstractOdooTransport, Protocol' fieldservice.py @ be613df9a5)
from . import fieldservice_returns as returns
```
```python
# FILL IN: add `from parrot_tools.odoo.models.entities import StockPicking` next to the existing
#   `from parrot_tools.odoo.models.envelopes import ...` line; add FsmReturnDraftResult to the
#   fieldservice_envelopes import block (TASK-6491 turned it into a parenthesized block) and
#   CreateReturnDraftInput, ReturnLine to the fieldservice_inputs block — keep isort order (ruff I)
```
```python
# AFTER — append at end of class, below the body of
# `    async def _verify_completed(self, order_id: int, before: dict[str, Any]) -> FsmStageResult:`
# occurrences: 1 (verified: grep -c that line, fieldservice.py @ be613df9a5)

    # ------------------------------------------------------------------ returns (v0.6)

    def _return_refusal(self, order_id: int, before: dict[str, Any]) -> FsmReturnDraftResult | None:
        """Read-only refusals before planning; None means "may proceed"."""
        if not before:
            return FsmReturnDraftResult(status="error", warnings=["not_found"])
        if self._company_id is not None and self._m2o_id(before.get("company_id")) != self._company_id:
            return FsmReturnDraftResult(status="error", warnings=["out_of_company"])
        if self._m2o_id(before.get("person_id")) is None:
            return FsmReturnDraftResult(status="denied", warnings=["no_representative"])
        return None

    async def _done_delivery(self, order_id: int) -> tuple[int | None, str | None]:
        """The order's single done delivery picking id, or (None, warning code)."""
        rows = await self._search_all(
            "stock.picking",
            [("fsm_order_id", "=", order_id), ("picking_type_code", "=", "outgoing"), ("state", "=", "done")],
            ["id"],
        )
        if not rows:
            return None, "no_done_delivery"
        if len(rows) > 1:
            return None, "multiple_done_deliveries"
        return int(rows[0]["id"]), None

    async def _plan_return(
        self, picking_id: int, lines: list[ReturnLine]
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
        """Open the wizard, add each line's move tracking, plan the lines: (header, lines, warnings)."""
        wizard = await returns.open_return_wizard(self._execute, picking_id)
        move_ids = [line["move_id"] for line in wizard["lines"]]
        # FILL IN: when move_ids, read stock.move ["has_tracking"] for them via self._execute("stock.move", "read",
        #   [move_ids], {"fields": ["has_tracking"]}) and set line["has_tracking"] per move_id (missing → "none")
        #   — bounded by TASK-6490 contract (onchange lines carry no tracking)
        planned, warnings = returns.plan_return_lines(wizard["lines"], lines)
        return wizard["header"], planned, warnings

    async def _incoming_ids(self, order_id: int) -> set[int]:
        """Ids of the order's incoming pickings (any state) — used to spot a return created by a failed call."""
        rows = await self._search_all(
            "stock.picking", [("fsm_order_id", "=", order_id), ("picking_type_code", "=", "incoming")], ["id"]
        )
        return {int(r["id"]) for r in rows}
```
**Why:** each refusal is decided before anyone is asked to approve, matching `complete_fso`'s
`_refuse_complete` pattern from batch 1.

```python
    async def _finish_return(
        self, order_id: int, picking_id: int, reason: str, photo: str | None, warnings: list[str]
    ) -> FsmReturnDraftResult:
        """Post the reason, attach the photo, read back; the picking is reported whatever fails."""
        attachment = None
        # FILL IN: message_post reason (except → append "reason_not_recorded");
        #   if photo: attachment = await self.attach_document("stock.picking", picking_id, f"return-{picking_id}-photo", photo)
        #   (except → "attachment_failed:<Type>");
        #   row = await self._read_one("stock.picking", picking_id, [name, state, picking_type_code, fsm_order_id,
        #   location_id, location_dest_id, origin, move_ids]) (except → "verification_failed", picking=StockPicking(id=picking_id));
        #   success predicate per Codebase Contract, else warning "unexpected_return_state" and status "error";
        #   status "created" only with no warnings, else "partial"; picking=StockPicking(**row with False → None)
        #   — bounded by AC "Reason post failure..." and spec §2 Mutation outcomes
        ...

    @requires_permission("odoo.write")
    @tool_schema(CreateReturnDraftInput)
    async def create_return_draft(
        self, order_id: int, lines: list[ReturnLine], reason: str, photo: str | None = None,
    ) -> FsmReturnDraftResult:
        """Create an unvalidated return (Reverse Transfer) after the representative's approval (§8 Q2).

        The result is an incoming picking in a non-final state (observed ``assigned``), never ``draft``.
        Refusals happen before approval; nothing is replayed after an ambiguous failure.
        """
        data = CreateReturnDraftInput(order_id=order_id, lines=lines, reason=reason, photo=photo)
        before = await self._read_order_stage(order_id)
        refusal = self._return_refusal(order_id, before)
        if refusal is not None:
            return refusal
        delivery_id, problem = await self._done_delivery(order_id)
        if delivery_id is None:
            return FsmReturnDraftResult(status="conflict", warnings=[problem or "no_done_delivery"])
        header, planned, warnings = await self._plan_return(delivery_id, data.lines)
        if warnings:
            return FsmReturnDraftResult(status="conflict", warnings=warnings)
        # FILL IN: summary naming order name/id, delivery id, "product <id> x <qty>" per requested line, and the reason;
        #   _confirm_rep(rep_id, "create_return_draft", summary) else denied "approval_not_granted";
        #   re-run _plan_return and compare [(move_id, quantity) for quantity > 0] — differs or warnings → conflict
        #   "stale_after_approval"; existing = await self._incoming_ids(order_id);
        #   try picking_id = await returns.create_return(self._execute, delivery_id, header, planned)
        #   except Exception → new = await self._incoming_ids(order_id) - existing: one id → partial with
        #   StockPicking(id=...) and "create_returns_unconfirmed"; none → error "create_failed:<Type>";
        #   finally return await self._finish_return(order_id, picking_id, data.reason, data.photo, [])
        #   — bounded by AC7, AC10 and spec §2 (stale state, no replay)
        ...
```
**Why:** the method reads top to bottom as the spec's order of operations; every branch that can end the
call before a write returns an envelope, never raises (only invalid input raises, before any RPC).

### FILL IN checklist
- [ ] Import additions (StockPicking, FsmReturnDraftResult, CreateReturnDraftInput, ReturnLine).
- [ ] `_plan_return`: tracking enrichment.
- [ ] `_finish_return`: reason, photo, read-back, status.
- [ ] `create_return_draft`: summary, approval, re-plan, create with failure detection.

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
9. **Close the task** with `parrot sdd task close TASK-6492 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Added create_return_draft, _return_refusal, _done_delivery, _plan_return, _incoming_ids, _finish_return, plus two private helpers beyond the listed set: `_approved_create` (the task explicitly allows this to keep the method <= 60 lines) and `_line_set` (static, compares plans). Smoke-checked with stubbed execute: denied / created(assigned) / exceeds_returnable conflict. Existing batch-1 test `test_surface_batch1_and_inherited` now fails because it asserts create_return_draft is hidden — expected, rewritten by TASK-6495 (tests not touched here). Remaining 43 toolkit tests pass.

**Deviations from spec**: none
