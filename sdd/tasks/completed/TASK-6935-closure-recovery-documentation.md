# TASK-6935: Documentation — delegated-fix-lane and ledger-outbox

**Feature**: FEAT-1101 — Ledger Claim Ownership and Closure Recovery Fixes
**Spec**: `sdd/specs/scripts-issue-claims-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6933
**Assigned-to**: unassigned
**Discovered-from**: `issue:9f283eb62d0a`

---

## Context

Spec §3 Module 6 and §10. Both pages describe a separate first binding and have no repair path for corrupt records.

---

## Scope

**Ladder**: R6 · reuses `bind_claim` section (`delegated-fix-lane.md:39`) · est. 40 LOC

- Document `claim`, `adopt-worker` and what they refuse.
- Document retry rows and exits, unreadable records and `quarantine`.

**NOT in scope**: Any code, test or workflow file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | Claiming, adopting a manual worker, recovery |
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | Retry rows, unreadable records, quarantine |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cccadff893`. Re-check every anchor before editing: dependencies change these files.

### Verified Imports
```python
# No Python imports
```

### Existing Signatures to Use
```python
# Pages only; keep their frontmatter and ref: links
```

### Does NOT Exist
- No automatic takeover, quarantine or time-based release

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/delegated-fix-lane.md",
      "action": "MODIFY"
    },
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

- Check every flag against `parrot sdd closeout resolve-issues --help` in the worktree.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of TASK-6931 to TASK-6933 — *why*: the pages describe behaviour, not the plan.
2. Update both pages and run the check — *why*: it validates links and frontmatter.

### `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -cF 'Bind on the host immediately after claiming.' wiki/sdd-tooling/sdd/delegated-fix-lane.md)
# AT `Bind on the host immediately after claiming.` (verified: wiki/sdd-tooling/sdd/delegated-fix-lane.md:53)
Claim on the host with `--action claim`: it claims the issue and writes the first binding together.
A claim made in any other way stays unbound, and only a reviewed release can free it.
<!-- FILL IN: adopt-worker, its evidence and its refusals — AC14 -->
```
**Why**: Replaces the advice that no longer works.

### `wiki/sdd-tooling/sdd/ledger-outbox.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -cF 'An open PR gives `pending_merge` (exit 4)' wiki/sdd-tooling/sdd/ledger-outbox.md)
# AT `An open PR gives `pending_merge` (exit 4)` (verified: wiki/sdd-tooling/sdd/ledger-outbox.md:48)
<!-- FILL IN after this paragraph: one row per operation, aggregate exits, unreadable records, quarantine — AC14 -->
```
**Why**: Operators look here when a retry reports a problem.

### FILL IN checklist
- [ ] Adoption section; bounded by AC14
- [ ] Retry and quarantine section; bounded by AC14

---

## Acceptance Criteria

Covers: AC14

- [ ] Both pages match the CLI help
- [ ] The documentation check passes

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/scripts-issue-claims-fixes.spec.md --root .`

---

## Test Specification

No test code. The documentation check is the validation.

---

## Agent Instructions

1. Work in the FEAT-1101 worktree. Read the spec and check that every dependency is `done` in `sdd/tasks/index/scripts-issue-claims-fixes.json`.
2. Verify the Codebase Contract before writing code, then implement the blueprint and complete every `FILL IN`.
3. Reproduce each defect with a failing test before fixing it. Run the Validation Commands with every
   `packages/*/src` of the worktree on `PYTHONPATH`.
4. Commit only the listed files. Record one resolution assertion per `Discovered-from` issue only when every task
   citing it is done.

---

## Completion Note

- Task: TASK-6935
- Feature: scripts-issue-claims-fixes
- Implementation SHA: d55426e22175391173e3a75a1dd3a74d636ba3de
- Closed at (UTC): 2026-12-30T23:42:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 177s · Tokens: 125374 total |
