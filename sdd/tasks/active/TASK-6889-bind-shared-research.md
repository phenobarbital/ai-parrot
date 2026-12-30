# TASK-6889: Bind validated research in Bubblewrap

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6888
**Assigned-to**: unassigned

## Context

The Bubblewrap argument builder is widely called. Isolate its one change so every new writable mount can be reviewed.

## Scope

**Ladder**: R7 · reuses `experience_dirs` pattern — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292`. Does NOT Exist `research_root` (query: `git grep -n research_root -- packages scripts`) · est. ~60 LOC

- Append one bind per validated directory in protected_argv.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | Append one bind per validated directory in protected_argv |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | Add the research bind to the expected list (added at review, owner-approved) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:439` — `def protected_argv(cwd: Path, argv: Sequence[str], *, derive_pythonpath: bool=False) -> list[str]`

### Does NOT Exist

- No independent Bubblewrap research allowlist exists. Use the local helper provided by the prerequisite.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#protected_argv"
  ]
}
```

## Implementation Notes

TASK-6888 adds research_dirs in the same worktree_environment.py file.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Insert the loop after the experience bind to preserve mount ordering and subsequent read-only environment overrides.
2. Inspect --bind pairs for primary, linked and redirected fixtures. Confirm no shared artifacts parent is added.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:507 · occurrences: 1 (grep -Fc)
# Anchor:     for experience_dir in experience_dirs(root, git_dir):
# AFTER the complete experience_dirs loop, before shared_environments
    for directory in research_dirs(root, git_dir):
        command.extend(["--bind", str(directory), str(directory)])
```

**Why** — The Bubblewrap argument builder is widely called. Isolate its one change so every new writable mount can be reviewed.

### FILL IN checklist

- [ ] Verify the single bind loop against both checkout modes. The next sandbox task updates the exact-list test fixtures.

## Acceptance Criteria

Covers: AC2, AC18

- [ ] The validated path occurs once as both source and destination for a linked checkout.
- [ ] No fallback mount is added for an empty result. Primary scratch and parents remain inaccessible through this grant.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py::test_feature_worktree_binds_primary_worktree_admin_dir -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py::test_primary_checkout_has_no_extra_worktree_admin_bind -q`

## Test Specification

Inspect --bind pairs for primary, linked and redirected fixtures. Confirm no shared artifacts parent is added. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

Reserved for the finalizer.
