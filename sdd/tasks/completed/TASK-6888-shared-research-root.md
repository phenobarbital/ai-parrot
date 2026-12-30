# TASK-6888: Resolve and validate the shared research directory

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Resumption needs a stable path across checkouts. A lookup must never create a directory, while a writable grant must reject redirected paths.

## Scope

**Ladder**: R7 · reuses `experience_dirs` pattern — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292`. Does NOT Exist `research_root` (query: `git grep -n research_root -- packages scripts`) · est. ~60 LOC

- Add the root resolver and grant helper before load_extra_write_paths.
- Add shared-root and fail-closed grant tests after the experience contract.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | Add the root resolver and grant helper before load_extra_write_paths |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | Add shared-root and fail-closed grant tests after the experience contract |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing `from pathlib import Path`, `import pytest` and `from parrot.flows.dev_loop import worktree_environment as policy`. The latter forwards to the stdlib-only script.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55` — `def repository_paths(cwd: Path) -> tuple[Path, Path | None]`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292` — `def experience_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:147` — `EXPERIENCE_PLANE_DIR`
- `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py:373` — `def _registered_feature_worktree(tmp_path: Path, relative_root: Path=Path('.parrot') / 'worktrees') -> tuple[Path, Path]`
- `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py:657` — `def test_experience_dirs_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None`

### Does NOT Exist

- No research_root, research_dirs or RESEARCH_DIR exists at baseline. Keep private validation internal.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#repository_paths",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#experience_dirs",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#EXPERIENCE_PLANE_DIR",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py#_registered_feature_worktree",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py#test_experience_dirs_contract"
  ]
}
```

## Implementation Notes

Uses repository_paths and the existing synthetic worktree fixture independently.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Define the literal path and resolve its primary checkout through repository_paths to support nested working directories.
2. Check components before creation and again before return to exclude redirects even inside the primary tree.
3. Exercise primary, linked, orphan, non-repository, file, symlink and mkdir failure cases under temporary roots.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:147 · occurrences: 1 (grep -Fc)
# Anchor: EXPERIENCE_PLANE_DIR = Path(".parrot") / "experience"
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:324 · occurrences: 1 (grep -Fc)
# Anchor: def load_extra_write_paths(primary: Path) -> tuple[Path, ...]:
# AFTER the experience constant
RESEARCH_DIR = Path(".parrot") / "research"

# BEFORE load_extra_write_paths
def research_root(cwd: Path) -> Path:
    """Return the primary research path without creating it."""
    root, git_dir = repository_paths(cwd)
    # FILL IN: AC1 use the common parent, falling back to root when Git metadata is absent.

def research_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]:
    """Return a validated linked-worktree grant, or an empty tuple on any failure."""
    # FILL IN: AC2 walk literal components without following links. Reject non-directories,
    # dangling links and canonical mismatches. Catch resolution and creation errors.
    # Return () for primary or missing metadata. Keep validation reusable by non-creating callers.
```

**Why** — The experience helper supplies the calling convention. Blindly resolving the proposed destination would authorize a symlink target. Leave protected_argv for its isolated edit.

### `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py:657 · occurrences: 1 (grep -Fc)
# Anchor: def test_experience_dirs_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
def test_research_root_is_shared_by_worktrees(tmp_path: Path) -> None:
    """Lookups agree and never create the directory."""
    main, linked = _registered_feature_worktree(tmp_path)
    # FILL IN: AC1 compare both nested paths and check the orphan and outside fallbacks.

def test_research_dirs_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only linked callers can obtain the exact validated grant."""
    # FILL IN: AC2 assert idempotence, failures and absence of target-side changes.
```

**Why** — The fixture returns primary first. Keep exact bind-list changes with the later sandbox tests.

### FILL IN checklist

- [ ] `worktree_environment.py` — Add the root resolver and grant helper before load_extra_write_paths. Check AC1, AC2, AC17 as applicable.
- [ ] `test_worktree_environment.py` — Add shared-root and fail-closed grant tests after the experience contract. Check AC1, AC2, AC17 as applicable.

## Acceptance Criteria

Covers: AC1, AC2, AC17

- [ ] Lookup is side-effect free from both trees including subdirectories.
- [ ] Only the literal primary research directory can be created or returned. Errors yield an empty tuple.
- [ ] The policy module still loads under Python with -S.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`

## Test Specification

Exercise primary, linked, orphan, non-repository, file, symlink and mkdir failure cases under temporary roots. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6888
- Feature: private-sdd-research
- Implementation SHA: 33d20b03747a4e697d340475be8b12b86a9630e4
- Closed at (UTC): 2026-12-30T00:50:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 253s · Tokens: n/a |
