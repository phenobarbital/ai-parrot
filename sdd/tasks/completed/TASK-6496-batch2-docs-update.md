# TASK-6496: Documentation — update wiki/tools/odoo-fieldservice.md for batch 2

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6491, TASK-6492, TASK-6493, TASK-6488
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §10, AC15). Batch 1 (TASK-6488) created the page and lists
`create_return_draft` as "not available yet". Batch 2 ships `get_fso_detail` and `create_return_draft`; the
page must document both, the unvalidated-return semantics and the optional `rep_id`, while
`validate_loading_pick` / `validate_returns` stay listed as unavailable (Q4).

---

## Scope

**Ladder**: R7 · reuses the existing page `wiki/tools/odoo-fieldservice.md` (TASK-6488) · est. 0 code LOC

- Public API: add `odoo_get_fso_detail(order_id)` → `FsmOrderDetail` and `odoo_create_return_draft(order_id, lines, reason, photo=None)` → `FsmReturnDraftResult`.
- Configuration & Parameters / Result statuses: add the `FsmReturnDraftResult` statuses and warning codes; note `FsmOrder.rep_id` can be `None` (unassigned order).
- Usage Examples: a detail read and a return creation with fake ids.
- Gotchas: replace the "Not available yet" bullet; add "Returns are unvalidated, not draft", "One delivery per call", "Tracked products refused", "Rep permissions are a deployment prerequisite".

**NOT in scope**: code; the PIN-gated writes beyond listing them as unavailable.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/odoo-fieldservice.md` | MODIFY | batch 2 API, statuses, examples, gotchas |

---

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use
```python
# Document exactly what TASK-6491/6492 implement (re-read the merged code before writing):
async def get_fso_detail(self, order_id: int) -> FsmOrderDetail
async def create_return_draft(self, order_id: int, lines: list[ReturnLine], reason: str,
                              photo: str | None = None) -> FsmReturnDraftResult
# FsmReturnDraftResult.status: created | denied | conflict | partial | error
# warning codes (TASK-6492 ACs): not_found, out_of_company, no_representative, no_done_delivery,
#   multiple_done_deliveries, product_not_delivered:<id>, ambiguous_product:<id>, exceeds_returnable:<id>,
#   tracked_product_unsupported:<id>, approval_not_granted, stale_after_approval, create_returns_unconfirmed,
#   create_failed:<Type>, reason_not_recorded, attachment_failed:<Type>, verification_failed, unexpected_return_state
```
Page anchors @ `be613df9a5`: `## Public API` (1), `## Usage Examples` (1), `## Gotchas` (1); the bullet
starting `- **Not available yet.**` (1).

### Does NOT Exist
- ~~a `draft` return state~~ — document "unvalidated (`assigned`)".
- ~~validate_returns / validate_loading_pick~~ — still unavailable (spec §8 Q4).
- ~~deployment names, hosts, real ids~~ — ai-parrot is public; fake identifiers only.

---

## Acceptance Criteria

- [ ] `parrot sdd techwiki check --spec sdd/specs/odoo-fieldservice-toolkit.spec.md --root .` passes.
- [ ] Every status and warning code on the page matches the merged code (re-read it; do not copy this task blindly).
- [ ] No deployment-specific names, hosts or real ids.
- [ ] The two PIN-gated writes are listed as unavailable, not documented as working.

## Validation Commands
- `pytest packages/ai-parrot/tests/test_odoo_toolkit.py -q`

---

## Test Specification

Documentation task: `parrot sdd techwiki check` is its gate; the validation command is a base-toolkit regression run (same as TASK-6488).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/odoo-fieldservice.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Re-read `fieldservice.py`, `fieldservice_returns.py` and the envelopes as merged — *why*: the page documents
   real behaviour, not this task's summary.
2. Update the front-matter `summary:` to mention the per-order detail and gated returns.
3. Edit the four sections; run the techwiki check.

### `wiki/tools/odoo-fieldservice.md` (MODIFY)
```markdown
<!-- AFTER — under `## Public API`, below the `odoo_complete_fso(order_id)` bullet -->
- `odoo_get_fso_detail(order_id)` — one order with its kiosk, delivery and return pickings and their move lines, as `FsmOrderDetail`; raises when the order is missing or outside `company_id`
- `odoo_create_return_draft(order_id, lines, reason, photo=None)` — creates an **unvalidated** return (Reverse Transfer) after approval, returns `FsmReturnDraftResult`
```
```markdown
<!-- REPLACE the `- **Not available yet.** ...` bullet under `## Gotchas` with: -->
- **Returns are unvalidated, not draft.** `create_return_draft` keeps its historical name, but Odoo creates the
  return already reserved (`assigned`). `created` means: an incoming picking of the order, not done or cancelled.
- FILL IN: "One delivery per call", "Tracked products refused", "Approval and stale re-check", "Partial
  outcomes keep the picking id and are never replayed", "Representative permissions are a deployment
  prerequisite (verified with an administrator user only)" — bounded by spec §2 and §8 Q2
- **Not available yet.** `validate_loading_pick` and `validate_returns` wait on a server-side manager-PIN
  method in the target Odoo (spec §8 Q4). They are not exposed as tools.
```
```markdown
<!-- FILL IN: under `## Configuration & Parameters` › Result statuses, add an FsmReturnDraftResult bullet with
     statuses + warning codes, and note `FsmOrder.rep_id` may be None for an unassigned order;
     under `## Usage Examples`, add get_fso_detail and create_return_draft calls with fake ids
     — bounded by AC 2-3 -->
```

### FILL IN checklist
- [ ] Gotchas bullets.
- [ ] Result statuses and `rep_id` note.
- [ ] Usage examples.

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
9. **Close the task** with `parrot sdd task close TASK-6496 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Updated wiki/tools/odoo-fieldservice.md: API bullets, result statuses and warning codes (checked against merged code), rep_id None note, FsmOrderDetail description, usage examples (fake ids), gotchas replacing the "Not available yet" bullet; PIN-gated writes still listed unavailable. `parrot sdd techwiki check` -> "Docs: required — ok"; test_odoo_toolkit.py 55 passed.

**Deviations from spec**: none
