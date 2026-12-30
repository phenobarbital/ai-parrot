# TASK-6898: Share history traversal and added-line parsing

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

The privacy guard needs line locations and complete history. Existing secret checks also scan commit messages and must keep their report format.

## Scope

**Ladder**: R7 · reuses `load_secrets` and `published_lines` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` and `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130`. Does NOT Exist `check_sdd_privacy` (query: `git grep -n check_sdd_privacy -- packages scripts .github`) · est. ~190 LOC

- Extract published_patches and added_lines and reuse them in published_lines.
- Exercise parser coordinates and the legacy scanner after extraction.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py` | MODIFY | Extract published_patches and added_lines and reuse them in published_lines |
| `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py` | MODIFY | Exercise parser coordinates and the legacy scanner after extraction |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing `from collections.abc import Iterator, Sequence`, `from pathlib import Path`, re and subprocess. Tests import `from parrot.sdd.scripts.check_secret_leaks import added_lines, published_patches` after this extraction.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130` — `def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]`
- `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:118` — `def _git(worktree: Path, *args: str) -> str`
- `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:165` — `def find_leaks(worktree: Path, base: str, secrets: dict[str, set[str]]) -> tuple[list[str], list[str]]`
- `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py:32` — `def repo(tmp_path: Path) -> Path`
- `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py:77` — `def test_leak_removed_by_a_later_commit_still_blocks(repo: Path) -> None`
- `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py:84` — `def test_leak_in_commit_message_blocks(repo: Path) -> None`
- `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py:96` — `def test_leak_in_merge_resolution_blocks(repo: Path) -> None`

### Does NOT Exist

- Neither iterator exists at baseline. _git currently decodes with replacement, so explicitly handle patch read failures.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_check_secret_leaks.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py#published_lines",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py#_git",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py#find_leaks",
    "sym:packages/ai-parrot/tests/sdd/test_check_secret_leaks.py#repo",
    "sym:packages/ai-parrot/tests/sdd/test_check_secret_leaks.py#test_leak_removed_by_a_later_commit_still_blocks",
    "sym:packages/ai-parrot/tests/sdd/test_check_secret_leaks.py#test_leak_in_commit_message_blocks",
    "sym:packages/ai-parrot/tests/sdd/test_check_secret_leaks.py#test_leak_in_merge_resolution_blocks"
  ]
}
```

## Implementation Notes

Extracts Git primitives in check_secret_leaks.py independently of path policy.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Extract traversal before parsing to preserve commit identity even for empty patches.
2. Track result-side hunk counters and the number of parent columns to distinguish merge resolutions from inherited lines.
3. Compare unified and combined patches against synthetic Git history, including a removed leak and a message-only match.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130 · occurrences: 1 (grep -Fc)
# Anchor: def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
# BEFORE published_lines
def published_patches(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
    """Yield every commit and patch in base..HEAD or raise on incomplete history."""
    # FILL IN: AC12 reject missing refs, shallow/incomplete ranges and Git errors.
    # Include side branches, root diffs and combined merge patches. Enable rename
    # detection. Disable color, external diff and text conversion. Reject unreadable patches.

def added_lines(patch: str) -> Iterator[tuple[str, int, str]]:
    """Yield destination, result line number and text for each true addition."""
    # FILL IN: AC9, AC10 parse file headers outside hunks, handle quoted paths,
    # resets and multiple hunks. Only additions relative to every parent at a merge
    # count. Account for context, deletions and no-newline sentinels.

def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
    """Yield each message and added line using the original location convention."""
    for commit, patch in published_patches(worktree, base):
        short = commit[:10]
        # FILL IN: preserve message output, file labels and existing matching semantics.
        # Adapt added_lines here without introducing line numbers into legacy labels.
```

**Why** — The privacy guard needs line locations and complete history. Existing secret checks also scan commit messages and must keep their report format.

### `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_check_secret_leaks.py:77 · occurrences: 1 (grep -Fc)
# Anchor: def test_leak_removed_by_a_later_commit_still_blocks(repo: Path) -> None:
from parrot.sdd.scripts.check_secret_leaks import added_lines, published_patches

def test_added_lines_numbers_and_combined_patch() -> None:
    """Track result coordinates across files and multi-parent hunks."""
    # FILL IN: AC9 and AC10 include added header-like text, renames, resets,
    # inherited lines, merge-only edits and deletions. Assert exact tuples.
# Exercise traversal against the existing repo fixture, including an unknown base.
```

**Why** — The privacy guard needs line locations and complete history. Existing secret checks also scan commit messages and must keep their report format.

### FILL IN checklist

- [ ] `check_secret_leaks.py` — Extract published_patches and added_lines and reuse them in published_lines. Check AC9, AC10, AC12 as applicable.
- [ ] `test_check_secret_leaks.py` — Exercise parser coordinates and the legacy scanner after extraction. Check AC9, AC10, AC12 as applicable.

## Acceptance Criteria

Covers: AC9, AC10, AC12

- [ ] Each published commit is visited even when the net change vanishes. Incomplete history raises.
- [ ] Added text and result lines are accurate for ordinary and combined diffs. Pure renames have no additions.
- [ ] Secret scanning still checks messages and preserves diagnostics.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_check_secret_leaks.py -q`

## Test Specification

Compare unified and combined patches against synthetic Git history, including a removed leak and a message-only match. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6898
- Feature: private-sdd-research
- Implementation SHA: be10a41663052fe91b12cf1085620d1708589f09
- Closed at (UTC): 2026-12-30T00:51:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 161s · Tokens: n/a |
