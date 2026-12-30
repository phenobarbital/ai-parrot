# TASK-6892: Restrict pruning to the primary intake directory

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6888, TASK-6891
**Assigned-to**: unassigned

## Context

A suffix match accepts unrelated directories. An invalid daily invocation can also take the shared stamp before checking its target.

## Scope

**Ladder**: R6 · reuses `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37`, `tempfile.mkdtemp` · est. ~40 LOC

- Replace DEFAULT_ROOT and enforce the exact intake boundary.
- Use temporary Git metadata and exercise daily deletion and refusal.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | Replace DEFAULT_ROOT and enforce the exact intake boundary |
| `tests/sdd_scripts/test_prune_intake.py` | MODIFY | Use temporary Git metadata and exercise daily deletion and refusal |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

`from parrot.sdd.scripts.worktree_environment import repository_paths, research_root` (resolver from prerequisite). `_directory_components_valid` from the same module (the M1 component check required by spec M2; verified at worktree_environment.py:332). Existing Path and pytest, stdlib subprocess. Tests use the scripts.sdd.prune_intake forwarding module.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:25` — `DEFAULT_ROOT`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:39` — `def _repo_root() -> Path | None`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:47` — `def _check_root(root: Path, repo_root: Path | None=None) -> Path`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:78` — `def find_stale(root: Path, max_age_days: int=DEFAULT_MAX_AGE_DAYS, now: datetime | None=None, repo_root: Path | None=None) -> list[StaleIntake]`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:100` — `def prune(root: Path, max_age_days: int=DEFAULT_MAX_AGE_DAYS, *, apply: bool=False, now: datetime | None=None, repo_root: Path | None=None) -> list[StaleIntake]`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:142` — `def main(argv: list[str] | None=None) -> int`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:120` — `def default_stamp() -> Path | None`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:128` — `def claim_daily_slot(stamp: Path, now: datetime | None=None) -> bool`
- `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:62` — `def run_age(run_dir: Path, now: datetime) -> tuple[timedelta, str]`
- `tests/sdd_scripts/test_prune_intake.py:19` — `def root(tmp_path: Path) -> Path`
- `tests/sdd_scripts/test_prune_intake.py:25` — `def _run(root: Path, name: str, age_days: float | None) -> Path`
- `tests/sdd_scripts/test_prune_intake.py:96` — `def test_prune_rejects_correctly_suffixed_root_outside_repo(tmp_path: Path) -> None`
- `tests/sdd_scripts/test_prune_intake.py:115` — `def test_prune_missing_root_is_noop(tmp_path: Path) -> None`
- `tests/sdd_scripts/test_prune_intake.py:144` — `def test_gitignore_ignores_intake_staging() -> None`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55` — `def repository_paths(cwd: Path) -> tuple[Path, Path | None]`

### Does NOT Exist

- No static checkout-relative default remains. Do not call a directory-creating sandbox grant to validate deletion.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_prune_intake.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#DEFAULT_ROOT",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#_repo_root",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#_check_root",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#find_stale",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#prune",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#default_stamp",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#claim_daily_slot",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py#run_age",
    "sym:tests/sdd_scripts/test_prune_intake.py#root",
    "sym:tests/sdd_scripts/test_prune_intake.py#_run",
    "sym:tests/sdd_scripts/test_prune_intake.py#test_prune_rejects_correctly_suffixed_root_outside_repo",
    "sym:tests/sdd_scripts/test_prune_intake.py#test_prune_missing_root_is_noop",
    "sym:tests/sdd_scripts/test_prune_intake.py#test_gitignore_ignores_intake_staging",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#repository_paths"
  ]
}
```

## Implementation Notes

TASK-6888 supplies research_root and the component validation rules. TASK-6891 provides the consolidated .gitignore checked by the intake regression.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Resolve the default at execution time using the current repository. Require live Git metadata because the lookup fallback alone cannot authorize deletion.
2. Validate before existence checks, stamp acquisition and deletion. Preserve the existing age and direct-child limits.
3. Run from a linked subdirectory twice and verify both the common stamp and untouched siblings, symlinks, scratch and unsafe roots.

### `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:25 · occurrences: 1 (grep -Fc)
# Anchor: DEFAULT_ROOT: Path = Path("sdd/state/.intake")
# packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:54 · occurrences: 1 (grep -Fc)
# Anchor: if resolved.parts[-3:] != ("sdd", "state", ".intake"):
# packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py:153 · occurrences: 1 (grep -Fc)
# Anchor: if args.daily:
# Remove DEFAULT_ROOT. Keep --root optional with default=None.
def _check_root(root: Path, repo_root: Path | None = None) -> Path:
    """Require the exact primary intake directory or raise ValueError."""
    # FILL IN: AC4 require repository_paths metadata. Compare lexical and canonical
    # identity with research_root(repo_root) / ".intake" and reject each redirected component.

# In main before args.daily, derive an omitted root and validate both forms.
# FILL IN: return 2 on unsafe input and 0 for an absent valid root without creating it.
# In find_stale validate before exists. In prune recheck each direct child and root
# just before removal. Preserve dry-run, updated_at, mtime fallback and 24-hour stamp.
```

**Why** — A suffix match accepts unrelated directories. An invalid daily invocation can also take the shared stamp before checking its target.

### `tests/sdd_scripts/test_prune_intake.py` (MODIFY)

```python
# tests/sdd_scripts/test_prune_intake.py:144 · occurrences: 1 (grep -Fc)
# Anchor: def test_gitignore_ignores_intake_staging() -> None:
# Replace the literal ignore-line assertion with a git check-ignore behavior check.
# Adapt root and missing/outside fixtures to isolated Git repositories.
def test_prune_from_linked_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both worktrees use one stamp and stale direct children only."""
    # FILL IN: AC4 run main with --daily --apply in a linked subdirectory and then primary.

def test_prune_requires_exact_primary_intake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No stamp or deletion for an invalid path."""
    # FILL IN: AC4 reject missing metadata, nested lookalikes, linked-local copies,
    # redirected components and dangling links with exit 2, including explicit --root.
```

**Why** — A suffix match accepts unrelated directories. An invalid daily invocation can also take the shared stamp before checking its target.

### FILL IN checklist

- [ ] `prune_intake.py` — Replace DEFAULT_ROOT and enforce the exact intake boundary. Check AC4, AC18 as applicable.
- [ ] `test_prune_intake.py` — Use temporary Git metadata and exercise daily deletion and refusal. Check AC4, AC18 as applicable.

## Acceptance Criteria

Covers: AC4, AC18

- [ ] Unsafe roots fail before any side effect. Missing valid roots succeed without a stamp.
- [ ] Only stale direct children are deleted on apply. Dry-run, symlinks, scratch and shared daily limits are covered.

## Validation Commands

- `pytest tests/sdd_scripts/test_prune_intake.py -q`

## Test Specification

Run from a linked subdirectory twice and verify both the common stamp and untouched siblings, symlinks, scratch and unsafe roots. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6892
- Feature: private-sdd-research
- Implementation SHA: 0d9aa1ba7116dca49c481597a7be09189f214ea1
- Closed at (UTC): 2026-12-30T02:07:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 458s · Tokens: n/a |
