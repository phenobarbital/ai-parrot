# TASK-6495: Toolkit tests — get_fso_detail, wizard helpers, create_return_draft

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6491, TASK-6492, TASK-6493, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 5, §4 `test_fso_detail_read`, `test_return_wizard_helpers`,
`test_return_draft_provenance_and_partial_failure`, `test_fieldservice_surface_and_exports`,
`test_fieldservice_json2_call_contracts`). Everything runs against the batch 1 fakes in the same file
(`_fake_transport` dispatching on `(model, method)`, `_approval`, `_make_fieldservice_toolkit`, `_calls`).
No live Odoo, Redis, channel or LLM.

---

## Scope

**Ladder**: R7 · reuses the batch 1 fakes in `test_fieldservice_toolkit.py` @ `be613df9a5` (lines 43–96) · est. 0 non-test LOC

- Update the surface constants: `get_fso_detail` and `create_return_draft` are now exposed; only the two
  PIN-gated writes remain deferred.
- Extend `test_exports_are_importable` with the four batch 2 types.
- Extend the JSON-2 tests with the onchange / create / create_returns / message_post tuples.
- Add the new behaviour tests listed in the acceptance criteria.

**NOT in scope**: any production code; model-only tests (TASK-6494); live tests.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | MODIFY | surface/export/json2 updates + new tests |

---

## Codebase Contract (Anti-Hallucination)

Anchors verified on branch `feat-FEAT-936-odoo-fieldservice-toolkit` at `be613df9a5`.

### Verified Imports
```python
# Already in test_fieldservice_toolkit.py @ be613df9a5 (lines 5-17): pytest, AsyncMock, MagicMock,
#   InteractionStatus, InteractionResult, OdooConfig, OdooError, ToolManager, ToolNameCollisionError,
#   OdooFieldServiceToolkit, OdooToolkit, FsmLocation, FsmOrder, FsmStageResult, Json2Transport
# EXTEND:
from parrot_tools.odoo import fieldservice_returns as returns            # created by TASK-6490
from parrot_tools.odoo.models import (FsmOrderDetail, FsmReturnDraftResult, GetFsoDetailInput,
                                      FsmMoveLine, FsmPickingDetail, ReturnLine)  # TASK-6493 / TASK-6485
```

### Existing Signatures to Use
```python
# test_fieldservice_toolkit.py @ be613df9a5
def _fake_transport(routes: dict[tuple[str, str], Handler] | None = None, uid: int = 2241) -> MagicMock  # line 43
def _approval(status=InteractionStatus.COMPLETED, value: Any = True, timed_out: bool = False) -> MagicMock  # line 63
def _make_fieldservice_toolkit(transport=None, human_manager=None, approval_targets=None, company_id=None)  # line 74
def _calls(transport: MagicMock, method: str, model: str | None = None) -> list[tuple]  # line 88
BATCH1 = {...}                                                     # line 97
DEFERRED = {"odoo_create_return_draft", "odoo_validate_loading_pick", "odoo_validate_returns"}  # line 104
def test_surface_batch1_and_inherited() -> None                    # line 108
def test_exports_are_importable() -> None                          # line 117
def test_json2_call_contracts() -> None                            # line 657
async def test_every_emitted_call_maps_through_json2(frozen_now)   # line 672
def test_default_prefix_collision() -> None                        # line 694
# Json2Transport._build_body(method, args, kwargs) raises OdooRPCError on an unmappable tuple
```

**Fake wire shapes to use (spec §8 Q2, verified live):**
- onchange result: `{"value": {"location_id": [8, "WH/Stock"], "original_location_id": [8, "WH/Stock"], "parent_location_id": [7, "WH"], "company_id": [1, "Co"], "product_return_moves": [[0, 0, {"product_id": [42, "Cola"], "quantity": 5.0, "move_id": [900, "m"], "uom_id": [1, "Units"], "to_refund": False}]]}}`
- create_returns result: `{"type": "ir.actions.act_window", "res_model": "stock.picking", "res_id": 777}`
- read-back row: `{"id": 777, "name": "WH/RET/1", "state": "assigned", "picking_type_code": "incoming", "fsm_order_id": [1, "FO1"], "location_id": [9, "Customers"], "location_dest_id": [8, "WH/Stock"], "origin": "Return of WH/OUT/1", "move_ids": [901]}`
  (generic identifiers only — ai-parrot is public).

### Does NOT Exist
- ~~live fixtures or deployment ids in tests~~ — fake, generic data only (spec §4 Test Data).
- ~~`pytest-asyncio` markers per test~~ — follow the file's existing async test style (bare `async def`, as batch 1).

---

## Acceptance Criteria

- [ ] Surface: `odoo_get_fso_detail` and `odoo_create_return_draft` exposed; `odoo_validate_loading_pick` and `odoo_validate_returns` not; private helpers (`_plan_return`, `_done_delivery`, `_order_pickings`, `_finish_return`) not exposed.
- [ ] Exports: the four batch 2 types import from `parrot_tools.odoo.models`; `fieldservice_returns` is not in `parrot_tools.odoo.models.__all__`.
- [ ] `test_fso_detail_read`: company-scoped order search (`("company_id", "=", 9)` in the domain when `company_id=9`); empty → `OdooError`; deliveries/returns split, cancelled excluded by domain, moves mapped (`demand_qty`, `done_qty`, `uom_id`, `returned_move_id`); `returns_pending` true with a non-done incoming; unassigned order → `order.rep_id is None`; no location → `location is None`.
- [ ] `test_return_wizard_helpers`: `open_return_wizard` call tuple is `("stock.return.picking", "onchange", [[]], {values, field_name, field_onchange, context})` with the `active_*` context and normalizes `[id, name]`; `plan_return_lines` each warning code + zeroing of other lines + `has_tracking` key removed; `create_return` returns `res_id`, raises `OdooError` on a non-picking action, sends no second `create_returns`.
- [ ] `create_return_draft` refusals with no `create` / `create_returns` / `message_post` call and no prompt: not_found, out_of_company, no_representative, no_done_delivery, multiple_done_deliveries, product_not_delivered, exceeds_returnable, tracked_product_unsupported.
- [ ] Approval: denied → no write; stale re-plan after approval → `conflict` `stale_after_approval`, no write; summary contains order name/id, product id, quantity and reason.
- [ ] Success: `created`, picking state `assigned` (never relabeled `draft`), `message_post` called with the reason, `attach_document` called only with a photo.
- [ ] Partial/ambiguous: message_post failure → `partial` + `reason_not_recorded`; photo failure → `partial` + `attachment_failed:*`; `create_returns` raises but a new incoming picking appears → `partial` + `create_returns_unconfirmed`; raises with none → `error` + `create_failed:*`; `create_returns` awaited exactly once in both.
- [ ] Direct call with dict lines works; a blank reason raises before any RPC.
- [ ] JSON-2: every tuple emitted by `get_fso_detail` and a successful `create_return_draft` passes `Json2Transport._build_body`.
- [ ] Mutation checks recorded in the completion note: (a) positional `onchange` in TASK-6490 → the call-tuple test goes RED; (b) dropping the post-approval re-plan → the stale test goes RED; (c) removing the company clause → the scope test goes RED.

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit.get_fso_detail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py#OdooFieldServiceToolkit.create_return_draft",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py#open_return_wizard",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py#plan_return_lines",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py#create_return"
  ]
}
```

---

## Implementation Notes

- Build routes with the existing `_fake_transport(routes)` dict; for "a new incoming picking appears after the
  failed call", make the `("stock.picking", "search_read")` handler stateful (a closure counter) — do not
  add a new fake class.
- `attach_document` is inherited: patch it on the instance with `AsyncMock` (it is not a transport call).
- Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`.

---

## Implementation Blueprint

### Steps (in order)
1. Update `DEFERRED` and the surface test — *why*: batch 1's test asserts `create_return_draft` is hidden and
   would fail once TASK-6492 lands.
2. Extend the export test.
3. Add a `_return_routes(...)` helper and the new tests below `test_default_prefix_collision`.
4. Extend the JSON-2 coverage; run; perform and record the three mutation checks.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'DEFERRED = {"odoo_create_return_draft", "odoo_validate_loading_pick", "odoo_validate_returns"}' @ be613df9a5)
# REPLACE that line with:
BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft"}
DEFERRED = {"odoo_validate_loading_pick", "odoo_validate_returns"}
# and in test_surface_batch1_and_inherited change the first assert to:
#     assert (BATCH1 | BATCH2) <= names and not (DEFERRED & names)
# and add "_plan_return", "_done_delivery", "_order_pickings", "_finish_return" to its `private` set
```
```python
# FILL IN: in test_exports_are_importable add FsmMoveLine, FsmOrderDetail, FsmPickingDetail, GetFsoDetailInput
#   to the import and the all([...]) list, and assert "fieldservice_returns" not in parrot_tools.odoo.models.__all__
#   — bounded by AC "Exports"
```
```python
# AFTER — append at end of file, below `def test_default_prefix_collision() -> None:` and its body
# occurrences: 1 (verified: grep -c 'def test_default_prefix_collision() -> None:' @ be613df9a5)


def _return_routes(*, deliveries: int = 1, tracking: str = "none", create_raises: bool = False,
                   appears_after_failure: bool = False) -> dict[tuple[str, str], Handler]:
    """Routes for one order (#1, rep 7, company 9) with ``deliveries`` done delivery pickings."""
    # FILL IN: fsm.order read → {"id": 1, "name": "FO1", "stage_id": [1, "New"], "person_id": [7, "Rep"],
    #   "company_id": [9, "Co"]}; stock.picking search_read → outgoing/done rows (ids 500..) for the delivery
    #   domain and incoming rows for the _incoming_ids domain (stateful when appears_after_failure);
    #   stock.return.picking onchange/create/create_returns per "Fake wire shapes"; stock.move read →
    #   [{"id": 900, "has_tracking": tracking}]; stock.picking read → the read-back row; message_post → True
    #   — bounded by Codebase Contract "Fake wire shapes"
    ...


async def test_fso_detail_read() -> None:
    # FILL IN: per AC "test_fso_detail_read" (may be split into several test functions)
    ...


async def test_return_wizard_helpers() -> None:
    # FILL IN: per AC "test_return_wizard_helpers"; call the module functions with an AsyncMock `execute`
    ...


@pytest.mark.parametrize("case", ["not_found", "out_of_company", "no_representative", "no_done_delivery",
                                  "multiple_done_deliveries", "product_not_delivered", "exceeds_returnable",
                                  "tracked_product_unsupported"])
async def test_return_draft_refusals_never_write(case: str) -> None:
    # FILL IN: build routes per case; assert status/warning and that _calls(t, "create"), "create_returns",
    #   "message_post" are empty and the approval manager was never awaited — bounded by AC "refusals"
    ...


async def test_return_draft_success_approval_stale_and_partials() -> None:
    # FILL IN: success, denied, stale-after-approval, reason/photo failure, ambiguous create failure (both
    #   branches), dict lines, blank reason — may be split; bounded by the remaining ACs
    ...
```
**Why:** one routes builder keeps every scenario on the same fake order, so each test only states what
differs; the refusal matrix is parametrized because the "no write" assertion is identical for all eight.

### FILL IN checklist
- [ ] Surface and export updates.
- [ ] `_return_routes`.
- [ ] `test_fso_detail_read`, `test_return_wizard_helpers`, refusal matrix, success/approval/partial tests.
- [ ] JSON-2 coverage for the new tuples.
- [ ] Three mutation checks recorded.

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
9. **Close the task** with `parrot sdd task close TASK-6495 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Updated surface/export tests (BATCH2, DEFERRED, private set, four new exports, fieldservice_returns not in models.__all__); added _return_routes/_detail_routes builders, get_fso_detail tests (3), wizard-helper test, 8-case refusal matrix, success/denied+stale/partial/ambiguous/read-back/validation tests, and a JSON-2 mapping test for the new tuples. 62 passed; ruff/black clean.
Mutation checks (all RED, sources restored, git status clean): (a) positional onchange in fieldservice_returns -> test_return_wizard_helpers + json2 test fail; (b) dropping the post-approval re-plan -> test_return_draft_denied_and_stale_never_write fails; (c) removing the company clause -> test_fso_detail_company_scope_and_missing (and batch-1 test_today_fsos_local_day_company_and_pages) fail.
Env note: no ai-parrot venv existed in this sandbox; tests ran with the user's active fieldsync venv, read-only, with PYTHONPATH set to the worktree packages.

**Deviations from spec**: none
