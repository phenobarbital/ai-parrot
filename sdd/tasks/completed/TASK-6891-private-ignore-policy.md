# TASK-6891: Align repository and installed ignore rules

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

New installations must reserve private scratch without hiding other projects’ artifacts. Jira publication depends on the two tracked exceptions.

## Scope

**Ladder**: R6 · reuses `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37`, `tempfile.mkdtemp` · est. ~40 LOC

- Replace the staging comment and string in GITIGNORE_BLOCK.
- Consolidate state exclusions and retain the current artifacts policy.
- Exercise the managed block in a clean foreign repository.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Replace the staging comment and string in GITIGNORE_BLOCK |
| `.gitignore` | MODIFY | Consolidate state exclusions and retain the current artifacts policy |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | Exercise the managed block in a clean foreign repository |
| `tests/sdd_scripts/test_prune_intake.py` | MODIFY | Replace the assertion on the removed intake rule (added at review, owner-approved) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:51` — `GITIGNORE_BLOCK`
- `packages/ai-parrot/tests/sdd/test_installer.py:820` — `def test_gitignore_block_ignores_sdd_staging(empty_repo: Path, rel: str) -> None`

### Does NOT Exist

- No operator terms file ships with the installer. Preserve the existing managed markers.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/installer.py",
      "action": "MODIFY"
    },
    {
      "path": ".gitignore",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_installer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#GITIGNORE_BLOCK",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_gitignore_block_ignores_sdd_staging"
  ]
}
```

## Implementation Notes

Updates .gitignore and installer.GITIGNORE_BLOCK without shared runtime mutations.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Replace the four staging entries in the installer while retaining the existing .parrot exclusion.
2. Remove redundant rules in the root file to leave one state policy.
3. Compare git check-ignore outcomes in this repo and an empty installed repo, including similarly named public siblings.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/installer.py:61 · occurrences: 1 (grep -Fc)
# Anchor: "sdd/state/.brief/\nsdd/state/.intake/\nsdd/state/.design_research/\nsdd/state/.contributions/\n"
"# Private scratch and local SDD state\n"
"/artifacts/private/\nsdd/state/*\n!sdd/state/jira-auto/\n!sdd/state/jira-auto-deferred/\n"
```

**Why** — New installations must reserve private scratch without hiding other projects’ artifacts. Jira publication depends on the two tracked exceptions.

### `.gitignore` (MODIFY)

```text
# .gitignore:449 · occurrences: 1 (grep -Fc)
# Anchor: sdd/state/.design_research/
# .gitignore:512 · occurrences: 1 (grep -Fc)
# Anchor: 585/
# .gitignore:513 · occurrences: 1 (grep -Fc)
# Anchor: 1015/
# Remove redundant staging, e2e and both feature-specific exclusions and stale comments.
# Preserve the existing broader artifacts rule in this repository.
sdd/state/*
!sdd/state/jira-auto/
!sdd/state/jira-auto-deferred/
```

**Why** — New installations must reserve private scratch without hiding other projects’ artifacts. Jira publication depends on the two tracked exceptions.

### `packages/ai-parrot/tests/sdd/test_installer.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_installer.py:820 · occurrences: 1 (grep -Fc)
# Anchor: def test_gitignore_block_ignores_sdd_staging(empty_repo: Path, rel: str) -> None:
# Extend the staging parametrization with synthetic research, terms and scratch names.
# FILL IN: AC18 verify a sibling under artifacts is visible, both Jira exceptions remain
# visible, and reinstalling the managed block is idempotent.
```

**Why** — New installations must reserve private scratch without hiding other projects’ artifacts. Jira publication depends on the two tracked exceptions.

### FILL IN checklist

- [ ] `test_installer.py` — Exercise the managed block in a clean foreign repository. Check AC5, AC16, AC18 as applicable.

## Acceptance Criteria

Covers: AC5, AC16, AC18

- [ ] Both Git policies ignore research, terms and local scratch.
- [ ] Installed repositories keep their other artifact paths and both Jira intent folders eligible. No private file is created.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_gitignore_block_ignores_sdd_staging -q`
- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py -q`

## Test Specification

Compare git check-ignore outcomes in this repo and an empty installed repo, including similarly named public siblings. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6891
- Feature: private-sdd-research
- Implementation SHA: 37fab1f48fc3f4a5bb6498cee5638360c89be95c
- Closed at (UTC): 2026-12-30T01:37:05+00:00
- Fix commits: 7ca7f62932bf5dc877e44ed464699fd638177410

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_note | coder-feedback:2e9f254e0d0c0e5346f1419d; fix 7ca7f62932 updated tests/sdd_scripts/test_prune_intake.py |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 91062 total |
