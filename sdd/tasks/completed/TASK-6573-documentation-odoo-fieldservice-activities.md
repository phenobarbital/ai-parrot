# TASK-6573: Documentation — wiki/tools/odoo-fieldservice.md and CHANGELOG

**Feature**: FEAT-1044 — Field-service activities in OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fso-activities.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6572
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 and §10 (`docs.policy: required`). Documents the symbols TASK-6568..6572 created. Public repository:
no deployment identifiers (hosts, companies, people, order numbers, consuming products).

---

## Scope

**Ladder**: R6 · reuses `wiki/tools/odoo-fieldservice.md:29,127-137`, `CHANGELOG.md:8-12` · est. ~50 LOC

- Tool list (`:29`): document `odoo_complete_fso(order_id, activity_ids=None)` and add
  `odoo_complete_fso_activities(order_id, activity_ids)`.
- "Completion is gated and verified" (`:127`): add the activity gate (`activities_pending`), `partial`,
  `activities_applied` (True/False/None) versus `applied`.
- New "Activities" section under `## Gotchas` (or before `## Related`): detail fields, refusals before approval, one
  approval per batch naming every activity and the recorded author, `completed_by` attribution (write_uid stays the
  integration user), the XML-RPC Fault-after-commit read-back, snapshot completeness against `order_activity_ids`,
  unsupported vs unreadable, no cancel.
- `CHANGELOG.md` `[Unreleased]` → `### Added`: one entry for FEAT-1044.

**NOT in scope**: code or tests.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/odoo-fieldservice.md` | MODIFY | tool list, completion gate, Activities section |
| `CHANGELOG.md` | MODIFY | `[Unreleased]` Added entry |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None (documentation only).

### Existing Signatures to Use
```text
wiki/tools/odoo-fieldservice.md:29   - `odoo_complete_fso(order_id)` — completes an order after approval, returns `FsmStageResult`
wiki/tools/odoo-fieldservice.md:127  - **Completion is gated and verified.** ...
wiki/tools/odoo-fieldservice.md:185  ## Related
CHANGELOG.md:8                       ## [Unreleased]   (### Added at :10)
Template: sdd/templates/techwiki-page.md
```

### Does NOT Exist
- ~~a cancel tool, an `already_done` outcome~~ — never document them.
- ~~any deployment name/host/company id~~ — must not appear.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/odoo-fieldservice.md", "action": "MODIFY"},
    {"path": "CHANGELOG.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the final code of TASK-6568..6572 — *why*: document what exists, not the plan.
2. Edit the tool list and the completion bullet — *why*: they are stale otherwise (review A10).
3. Add the Activities section — *why*: §10.
4. Add the CHANGELOG entry — *why*: repo convention (FEAT-936 has one).
5. Run the techwiki check.

### `wiki/tools/odoo-fieldservice.md` (MODIFY)
```markdown
<!-- occurrences: 1 — line 29 → REPLACE with two lines: -->
- `odoo_complete_fso(order_id, activity_ids=None)` — completes an order (and, under the same approval, the listed activities) after approval, returns `FsmStageResult`
- `odoo_complete_fso_activities(order_id, activity_ids)` — marks activities done after one approval, never completes the order, returns `FsmActivitiesResult`
<!-- occurrences: 1 — the bullet starting '- **Completion is gated and verified.**' (:127): FILL IN the activity gate, partial,
     activities_applied — bounded by spec §2.4, §2.10 -->
<!-- FILL IN: "### Activities" section — bounded by spec §2.1–2.12 and Decisions; follow sdd/templates/techwiki-page.md -->
```

### `CHANGELOG.md` (MODIFY)
```markdown
<!-- occurrences: 1 — AFTER the '### Added' line under '## [Unreleased]' (:10) -->
- `OdooFieldServiceToolkit`: field-service activities (OCA `fieldservice_activity`). `get_fso_detail` returns the
  order's activities and pending required ones; `complete_fso` refuses before approval while a required activity
  would stay open and accepts `activity_ids` to complete them under the same approval; new
  `complete_fso_activities` tool. Activity writes are read back and attributed to the representative's Odoo user.
```

### FILL IN checklist
- [ ] completion bullet and Activities section — bounded by spec §2 and §10

---

## Acceptance Criteria

- [ ] Docs match the merged code (names, statuses, warnings).
- [ ] No deployment identifier and no local path in either file.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/odoo-fso-activities.spec.md --root .`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug odoo-fso-activities --feature-id FEAT-1044`).
2. TASK-6572 must be `done` in `sdd/tasks/index/odoo-fso-activities.json`.
3. Edit, run the Validation Command, commit only the listed files.
4. Close with `parrot sdd task close TASK-6573 odoo-fso-activities verified`.

---

## Completion Note

Wiki tool list, completion gate bullet and new Activities section plus CHANGELOG entry; techwiki check ok. No deployment identifiers or local paths. Close: no omissions.
