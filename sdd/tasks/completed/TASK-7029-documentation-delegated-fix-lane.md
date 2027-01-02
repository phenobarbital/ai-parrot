# TASK-7029: Documentation — delegated-fix-lane

**Feature**: FEAT-1111 — Unbound Claim Conflict Reporting
**Spec**: `sdd/specs/scripts-issue-claims-fixes-2.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7027
**Assigned-to**: unassigned
**Discovered-from**: `issue:67c78430847b`

---

## Context

Spec §3 Module 3 and §10. `wiki/sdd-tooling/sdd/delegated-fix-lane.md` currently says only that if writing the first
binding fails after the claim, the issue stays claimed and unbound and the error names the revision; it does not yet
document the structured `"status": "claimed_unbound"` (exit `3`) JSON report and its `"revision"` field introduced
by TASK-7027 (`issue:67c78430847b`).

---

## Scope

**Ladder**: R6 · reuses `delegated-fix-lane.md` claim section (`wiki/sdd-tooling/sdd/delegated-fix-lane.md:63`) · est. 7 LOC

- Update the `--action claim` Usage Examples paragraph in `wiki/sdd-tooling/sdd/delegated-fix-lane.md` to document
  `"status": "claimed_unbound"` (exit `3`), the top-level `"revision"` field (`null` when unavailable), and removal
  of the unused `--binding-file`.

**NOT in scope**: Any Python code, test file, or workflow twin file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | Document `status: "claimed_unbound"` (exit 3) and `revision` field on post-claim binding failure |

---

## Codebase Contract (Anti-Hallucination)

Verified at `70d3118ea4`. Re-check anchor before editing.

### Verified Imports
```python
# No Python imports
```

### Existing Signatures to Use
```python
# Wiki page only; preserve YAML frontmatter and ref: links
```

### Does NOT Exist
- No automatic unclaim or rollback when the first binding write fails

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/delegated-fix-lane.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Check the exact JSON keys emitted by `_claim_action()` after TASK-7027 (`action`, `status`, `issue`, `revision`, `error`) and verify `parrot sdd techwiki check` exits `0`.

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-7027's merged `_claim_action()` in `close_resolved_issues.py` — *why*: confirms exact field names and exit code.
2. Update `wiki/sdd-tooling/sdd/delegated-fix-lane.md` at line 63 and run `parrot sdd techwiki check` — *why*: validates links, frontmatter, and spec coverage.

### `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -Fc 'first binding fails after the claim, the issue stays claimed and unbound, and the error names the revision. That' wiki/sdd-tooling/sdd/delegated-fix-lane.md)
# AT `first binding fails after the claim, the issue stays claimed and unbound, and the error names the revision. That` (verified: wiki/sdd-tooling/sdd/delegated-fix-lane.md:63)
<!-- FILL IN: document that `--action claim` removes the unused `--binding-file` and exits 3 with
     `status: "claimed_unbound"`, `issue`, and `revision` (`null` if unavailable) when persisting the first
     binding fails after claiming — bounded by AC5 -->
```
**Why this shape**: Keeps the existing claim documentation concise while surfacing the exact machine-readable status
and exit code operators and agents rely on.

### FILL IN checklist
- [ ] `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — document `claimed_unbound`, exit `3`, `revision`, and file removal; bounded by AC5

---

## Acceptance Criteria

Covers: AC5

- [ ] `wiki/sdd-tooling/sdd/delegated-fix-lane.md` matches the CLI output contract from TASK-7027
- [ ] `parrot sdd techwiki check --spec sdd/specs/scripts-issue-claims-fixes-2.spec.md --root .` passes

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/scripts-issue-claims-fixes-2.spec.md --root .`

---

## Test Specification

No test code. `parrot sdd techwiki check` is the validation command.

---

## Agent Instructions

1. Work in the `FEAT-1111` worktree. Verify `TASK-7027` is `done` in `sdd/tasks/index/scripts-issue-claims-fixes-2.json`.
2. Update `wiki/sdd-tooling/sdd/delegated-fix-lane.md` and run the Validation Command.
3. Commit only the listed file, then close with `parrot sdd task close TASK-7029 scripts-issue-claims-fixes-2 verified`.

---

## Completion Note

- Task: TASK-7029
- Feature: scripts-issue-claims-fixes-2
- Implementation SHA: 60738c13653b085034ccc762cad537e9267ac54a
- Closed at (UTC): 2027-01-01T02:42:33+00:00
- Fix commits: 60738c13653b085034ccc762cad537e9267ac54a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 40s · Tokens: 74086 total |
