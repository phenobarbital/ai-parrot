# TASK-7009: Documentation — ledger-outbox retry exits, row marker and the claim limit key

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7003, TASK-7005, TASK-7008
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 7 and spec §10. `wiki/sdd-tooling/sdd/ledger-outbox.md` documents
`parrot sdd closeout resolve-issues`. Three statements in it change with this feature:

- TASK-7005: the aggregate exit of `--action retry` is 2 when **any** row is an invalid-input error and no row is a
  conflict or pending. The page says "2 only when every row is 2" and "An invalid row next to complete rows therefore
  still exits 0".
- TASK-7008: the row of an unreadable record carries `error_code: "unreadable_record"`.
- TASK-7003: when the claim directories together hold more entries than the scan may read, the scan reports the key
  `limit:claims` under `unreadable`, and `quarantine` refuses that key.

---

## Scope

**Ladder**: R6 · reuses the `Retry rows and exits` section (`wiki/sdd-tooling/sdd/ledger-outbox.md:55`) · est. 10 LOC

- Edit the three passages listed in the blueprint.
- Run the documentation check.

**NOT in scope**: any code or test file; `wiki/sdd-tooling/sdd/delegated-fix-lane.md`; `.claude/`, `.agent/`,
`.agents/` and `packages/ai-parrot/src/parrot/sdd/_assets/` workflow files (the spec §7 lists their follow-up for the host).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | Retry row table, aggregate exit paragraph, unreadable records, quarantine |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`.

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```python
# Behaviour to describe, as merged by the dependency tasks:
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
CLAIMS_LIMIT_ENTRY = "limit:claims"      # TASK-7003 — key in the `unreadable` map of status / audit-claims / retry --dry-run
_ENUMERATION_LIMIT = 10_000              # line 35 — the shared entry budget of the claim directories
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
UNREADABLE_RECORD = "unreadable_record"  # TASK-7008 — `error_code` of the retry row of an unreadable record
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py — _retry_action, TASK-7005
#     code = 3 if 3 in codes else 4 if 4 in codes else 2 if 2 in codes else 0
```
```markdown
<!-- wiki/sdd-tooling/sdd/ledger-outbox.md today -->
### Retry rows and exits                                                    <!-- line 55 -->
| `error` for an unreadable record | The operation file is corrupt. Retry never reads it; see Unreadable records. | 3 |   <!-- line 67 -->
The command exit code is aggregated from the rows. It is 3 when any row is 3. Otherwise it is 4 when any row is 4.       <!-- line 69 -->
Otherwise it is 2 only when every row is 2, and in every other case, including no rows, it is 0. An invalid row          <!-- line 70 -->
next to complete rows therefore still exits 0, so read each row's `error`. The `status` field follows the exit code:     <!-- line 71 -->
### Unreadable records                                                      <!-- line 74 -->
- `status` exits 4 while any record is unreadable.                          <!-- line 80 -->
- `--entry` must be an exact key from `unreadable`. A readable or unknown entry is refused with exit 2. The reason       <!-- line 95 -->
```

### Does NOT Exist
- ~~a `--strict` flag on `--action retry`~~ — the new exit is unconditional
- ~~a `limit:operations` key~~ — only `limit:claims` exists
- ~~a per-directory limit~~ — the budget is shared by all claim directories
- ~~automatic quarantine~~ — nothing quarantines on its own

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/ledger-outbox.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the page frontmatter, headings and every other sentence as they are.
- Describe behaviour, not history: no "previously", no task or feature IDs in the page text.
- Plain, short sentences, like the rest of the page.

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the three behaviours in the merged code (the symbols in the contract above) — *why*: the page describes what the code does.
2. Apply the four edits below — *why*: they are the only statements that changed.
3. Run `parrot sdd techwiki check --spec sdd/specs/scripts-issue-closure-fixes.spec.md --root .` — *why*: spec AC10.

### `wiki/sdd-tooling/sdd/ledger-outbox.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -cF '| `error` for an unreadable record | The operation file is corrupt. Retry never reads it; see Unreadable records. | 3 |' wiki/sdd-tooling/sdd/ledger-outbox.md)
# REPLACE that table row (verified: wiki/sdd-tooling/sdd/ledger-outbox.md:67) with
| `error` for an unreadable record | The operation record is corrupt. The row also has `error_code: "unreadable_record"`, and a record whose file name holds no operation ID is listed under its path, for example `operations/<file>`. Retry never reads it; see Unreadable records. | 3 |
```
```markdown
# occurrences: 1 (verified: grep -cF 'Otherwise it is 2 only when every row is 2, and in every other case, including no rows, it is 0. An invalid row' wiki/sdd-tooling/sdd/ledger-outbox.md)
# REPLACE these two lines (verified: wiki/sdd-tooling/sdd/ledger-outbox.md:70-71)
#   Otherwise it is 2 only when every row is 2, and in every other case, including no rows, it is 0. An invalid row
#   next to complete rows therefore still exits 0, so read each row's `error`. The `status` field follows the exit code:
# with
Otherwise it is 2 when any row is 2, and in every other case, including no rows, it is 0. An invalid row
next to complete rows therefore exits 2; read each row's `error`. The `status` field follows the exit code:
```
```markdown
# occurrences: 1 (verified: grep -cF -- '- `status` exits 4 while any record is unreadable.' wiki/sdd-tooling/sdd/ledger-outbox.md)
# BEFORE — insert above the bullet `- `status` exits 4 while any record is unreadable.` (verified: wiki/sdd-tooling/sdd/ledger-outbox.md:80),
# as its own paragraph followed by a blank line
The scan reads at most 10,000 claim binding entries in total. Beyond that it stops reading claim bindings and adds
the key `limit:claims` to `unreadable`. That key is not a path and names no record: the bindings it did not read
are not reported as unreadable.
```
```markdown
# occurrences: 1 (verified: grep -cF -- '- `--entry` must be an exact key from `unreadable`. A readable or unknown entry is refused with exit 2. The reason' wiki/sdd-tooling/sdd/ledger-outbox.md)
# AFTER the bullet that starts with `- `--entry` must be an exact key from `unreadable`.` (verified:
# wiki/sdd-tooling/sdd/ledger-outbox.md:95-96; the bullet is two lines long) insert one new bullet
- The key `limit:claims` is refused with exit 2, also under `--dry-run`: it names no record to move.
```
**Why**: Operators read this page when a retry or a status call reports a problem; each edit replaces or adds one
statement that the merged code makes true.

### FILL IN checklist
- [ ] None. The four passages are complete; adjust a word only if the merged code differs from the contract above, and say so in the Completion Note.

---

## Acceptance Criteria

Covers: AC10

- [ ] The page states that retry exits 2 when any row is 2 and no row is 3 or 4
- [ ] The page names `error_code: "unreadable_record"` and the `limit:claims` key, and says `quarantine` refuses that key
- [ ] `parrot sdd techwiki check --spec sdd/specs/scripts-issue-closure-fixes.spec.md --root .` passes
- [ ] No other file is modified

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/scripts-issue-closure-fixes.spec.md --root .`

---

## Test Specification

No new test. The documentation check validates the page frontmatter, links and the spec's `docs` chapter.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7003, TASK-7005 and TASK-7008 must be `"done"` in `sdd/tasks/index/scripts-issue-closure-fixes.json`
4. **Verify the Codebase Contract** — confirm each anchor line with `grep -nF` before editing
5. **Update status** in the per-spec index → `"in-progress"` and commit only that file
6. **Implement** — apply the blueprint blocks as written
7. **Verify** — run the Validation Command
8. **Commit** — stage only the one file this task lists
9. **Close the task** with `parrot sdd task close TASK-7009 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7009
- Feature: scripts-issue-closure-fixes
- Implementation SHA: ab25fe8e87378946869b3554fe21ddb0f55a9f03
- Closed at (UTC): 2027-01-02T12:20:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 46s · Tokens: n/a |
