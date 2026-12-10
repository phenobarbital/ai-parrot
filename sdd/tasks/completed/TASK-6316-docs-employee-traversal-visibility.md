# TASK-6316: Documentation — empty-result `message` and per-call visibility lookup in the toolkits wiki page

**Feature**: FEAT-1006 — EmployeeToolkit traversal visibility — one lookup per call, explicit empty results
**Spec**: `sdd/specs/tools-employee-toolkit-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6314, TASK-6315
**Assigned-to**: unassigned

---

## Context

Spec §10 (docs policy `required`) and AC6 (wiki part). `wiki/tools/user-employee-toolkits.md` documents the
`EmployeeToolkit` success payloads and its non-disclosure gotchas. After TASK-6314 and TASK-6315 the page must say
that an empty traversal list carries a fixed `message`, and that list visibility is resolved with one hierarchy lookup
per call instead of one query per row.

---

## Scope

**Ladder**: R6 · reuses the existing page `wiki/tools/user-employee-toolkits.md:59-61` (Tools table) and `:134`
(Gotchas) · est. 0 code LOC

- Tools table rows for `employee_get_managers`, `employee_get_colleagues` and `employee_get_reports` (:59-61): the
  "Success value" cell adds "and, when the list is empty, `message`".
- Gotchas (:134, the "Employee list filtering happens before the 200-row cap" bullet), extended or followed by one
  bullet:
  - an empty list carries `message: "No <managers|colleagues|reports> visible within your access scope."`. It is the
    same whether the employee has none or the caller's scope hid them, so it never discloses hidden employees. An
    empty list does not mean the employee has none;
  - visibility for a list is resolved once per call: one `get_subordinates` lookup under `SUBORDINATES`, one
    `get_employee` lookup under `DEPARTMENT`, none under `ALL` / `SELF`. A backend failure there leaves only the
    caller's own row.
- Keep the page's frontmatter and structure; edit only these passages.

**NOT in scope**: any code or test file; other wiki pages; the FEAT-999 spec.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/user-employee-toolkits.md` | MODIFY | three table cells + one Gotchas bullet |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None (documentation only).

### Existing Signatures to Use
```python
# What the page must describe, as implemented by TASK-6314 / TASK-6315 (re-read the merged code first):
# packages/ai-parrot/src/parrot/tools/employee_toolkit.py
async def _visibility_predicate(self, caller, scope) -> Callable[[EmployeeRecord], bool]  # TASK-6314
def _traversal_result(self, employee_id, key, visible, truncated) -> dict[str, Any]      # TASK-6315
#   message text: f"No {key} visible within your access scope." — only when the list is empty
```
```text
wiki/tools/user-employee-toolkits.md:59   "| Employee | `employee_get_managers` | `employee`, `levels=1` | `status: ok`, `managers`, `count`, and `truncated`. |"
wiki/tools/user-employee-toolkits.md:60   "| Employee | `employee_get_colleagues` | `employee` | `status: ok`, `colleagues`, `count`, and `truncated`. |"
wiki/tools/user-employee-toolkits.md:61   "| Employee | `employee_get_reports` | `employee`, `depth=1` | `status: ok`, `reports`, `count`, and `truncated`. |"
wiki/tools/user-employee-toolkits.md:134  "- Employee list filtering happens before the 200-row cap, so even the `truncated` flag does not disclose hidden rows."
```

### Does NOT Exist
- ~~a hidden-row count / `filtered` flag / distinct status~~ — rejected by the spec; do not document one.
- ~~a cross-call visibility cache~~ — deferred; do not document one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/user-employee-toolkits.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe what the merged code does; re-read `employee_toolkit.py` after TASK-6314/6315 and correct any wording
  that drifted from this task's text.
- Repository files are cited by path in backticks, as the page already does.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged `_visibility_predicate`, `_filter_and_cap` and `_traversal_result` — *why*: the page must match
   the code.
2. Edit the three table cells — *why*: AC6, the payload reference readers look up first.
3. Edit the Gotchas bullet — *why*: AC6, non-disclosure and query-cost notes belong with the existing ones.
4. Run the Validation Command — *why*: §10 pages must pass the techwiki check.

### `wiki/tools/user-employee-toolkits.md` (MODIFY)
```markdown
<!-- occurrences: 1 each (verified: grep -c -F '| Employee | `employee_get_managers`' / '`employee_get_colleagues`' /
     '`employee_get_reports`' wiki/tools/user-employee-toolkits.md) — lines 59-61 -->
| Employee | `employee_get_managers` | `employee`, `levels=1` | `status: ok`, `managers`, `count`, `truncated`, and `message` when the list is empty. |
| Employee | `employee_get_colleagues` | `employee` | `status: ok`, `colleagues`, `count`, `truncated`, and `message` when the list is empty. |
| Employee | `employee_get_reports` | `employee`, `depth=1` | `status: ok`, `reports`, `count`, `truncated`, and `message` when the list is empty. |

<!-- occurrences: 1 (verified: grep -c -F -- '- Employee list filtering happens before the 200-row cap' wiki/tools/user-employee-toolkits.md) — line 134
     AFTER that bullet, insert: -->
- An empty employee list carries `message` ("No managers visible within your access scope.", and the `colleagues` /
  `reports` variants). The text is the same whether the employee has none or the caller's scope hid them, so it does
  not disclose hidden employees, and an empty list does not mean the employee has none.
<!-- FILL IN: one more bullet on the per-call visibility lookup (one `get_subordinates` under SUBORDINATES, one
     `get_employee` under DEPARTMENT, none under ALL/SELF; a backend failure leaves only the caller's row) — bounded
     by AC6 and the merged code -->
```

### FILL IN checklist
- [ ] per-call lookup bullet written from the merged code; AC6

---

## Acceptance Criteria

- [ ] Spec AC6 (wiki part): `wiki/tools/user-employee-toolkits.md` documents the `message` key on empty traversal
      lists and the per-call visibility lookup.
- [ ] `parrot sdd techwiki check --spec sdd/specs/tools-employee-toolkit-tech-debt.spec.md --root .` passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/tools-employee-toolkit-tech-debt.spec.md --root .`

---

## Test Specification

Documentation only — no tests.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug tools-employee-toolkit-tech-debt --feature-id FEAT-1006`).
2. TASK-6314 and TASK-6315 must be `done`; read their merged code first.
3. Set this task `in-progress`; edit the page; run the Validation Command; commit only the page; close with the close
   script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6316
- Feature: tools-employee-toolkit-tech-debt
- Implementation SHA: ced769bc36eaec2f15751ce051ec495fd9dfa6e9
- Closed at (UTC): 2026-12-10T00:15:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 51.9s · Tokens: 416623 in / 1417 out |
