# TASK-7011: Require git status A for `<NNN>` matches in `finalize_task`

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-7010
**Assigned-to**: unassigned

## Context

`finalize_task` re-checks file fidelity when a task is closed. It calls `check_fidelity` with names only,
so a commit that modifies an existing migration still satisfies a `<NNN>` declaration. TASK-7010 added the
`added` keyword to `check_fidelity`; this task makes `finalize_task` pass it (spec Module 2, second entry
point of the `<NNN>` creation rule whose ledger issue is cited by TASK-7010).

## Scope

**Ladder**: R7 · reuses `_collect_changed_files` (`finalize_task.py:390`) · est. 15 LOC

- New private function `_collect_added_files` next to `_collect_changed_files`.
- `finalize_task` passes `added=` to `check_fidelity` and names `placeholder_not_added` in its error message.

**NOT in scope**: `fidelity.py`, the engine, any other validation of `finalize_task`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `_collect_added_files`; pass `added` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | regression test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import. `finalize_task.py` already imports `check_fidelity` and `parse_task_files`, `Iterable`, `Path`.
The test file already imports `finalize_task`, `InvalidEvidenceError`, `pytest`, `Path`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:130` — `def _run_git(args: Sequence[str], *, cwd: Path, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:` (synchronous; `finalize_task` is synchronous code).
- `finalize_task.py:390` — `def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]:` runs `git show --format= --name-only --no-renames --diff-merges=first-parent <sha>` per commit.
- `finalize_task.py:725-726` —
  ```python
  changed_files = _collect_changed_files(repo_root, evidence.implementation_sha, evidence.fix_commits)
  report = check_fidelity(expected_files, changed_files)
  ```
- `check_fidelity(expected, changed, *, added: Optional[Collection[str]] = None)` and `FidelityReport.placeholder_not_added` — created by TASK-7010 in `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`.
- Test helpers (`test_finalize_task.py`): `_build_repo(repo_root, *, task_id, feature_slug, impl_file="src/demo/foo.py", extra_tracked_files: dict[str, bytes] | None = None, declared_file: str | None = None, extra_impl_files=())` → `(task_md_path, index_path, implementation_sha)` (line 94; `extra_tracked_files` are committed BEFORE the implementation commit); `_build_evidence(durable_root, *, task_id, feature_slug, implementation_sha)` (line 221); model test `test_finalize_with_migration_placeholder` (line 1027).

### Does NOT Exist

- `_collect_added_files` — this task creates it.
- `_collect_changed_files(..., diff_filter=)` — it has no filter argument; do not add one.
- `SddCoderEngine.finalize_task` — `finalize_task` is the module-level function of this script.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_collect_changed_files",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#finalize_task",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_fidelity"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`

```python
# 1. AFTER the function `_collect_changed_files` (anchor
#    `def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]:`,
#    verified: finalize_task.py:390, occurrences: 1) insert:
def _collect_added_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> set[str]:
    """Paths that `implementation_sha` or a fix commit adds (git status ``A``).

    Same commits and the same first-parent rule as `_collect_changed_files`. A file added by one commit and
    edited by a later fix commit stays in the set: the delivery as a whole creates it.
    """
    added: set[str] = set()
    for sha in (implementation_sha, *fix_commits):
        out = _run_git(
            ["show", "--format=", "--name-only", "--no-renames", "--diff-filter=A", "--diff-merges=first-parent", sha],
            cwd=repo_root,
        ).stdout
        added.update(line.strip() for line in out.splitlines() if line.strip())
    return added

# 2. Replace the anchor line `        report = check_fidelity(expected_files, changed_files)`
#    (verified: finalize_task.py:726, occurrences: 1) with:
        added_files = _collect_added_files(repo_root, evidence.implementation_sha, evidence.fix_commits)
        report = check_fidelity(expected_files, changed_files, added=added_files)

# 3. In the f-string message right below, after `host_protected={report.host_protected}` add
#    ` placeholder_not_added={report.placeholder_not_added}` (keep the rest of the message).
```

**Why**: the check must see the same commits as the changed-file list, otherwise a path could be "changed"
by one commit set and "added" by another.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py`

Append after `test_finalize_with_migration_placeholder` (end of file):

```python
def test_finalize_refuses_placeholder_match_not_added(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FEAT-1107 AC2: a `<NNN>` declaration does not cover a migration the commit only modifies."""
    task_id, feature_slug = "TASK-9161", "finalize-placeholder-existing"
    task_md_path, _index_path, sha = _build_repo(
        tmp_path / "repo",
        task_id=task_id,
        feature_slug=feature_slug,
        impl_file="migrations/0042_init.py",
        declared_file="migrations/<NNN>_init.py",
        extra_tracked_files={"migrations/0042_init.py": b"# existing migration\n"},
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=sha)

    with pytest.raises(InvalidEvidenceError, match="placeholder_not_added"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)
    assert task_md_path.is_file()
```

### Steps (in order)

1. Add `_collect_added_files`, then change the call and the message.
2. Add the test. Read `_build_repo` (line 94) first: confirm the implementation commit writes different
   bytes to `impl_file` than `extra_tracked_files` committed, so the commit is a modification.
3. Run the Validation Commands; `test_finalize_with_migration_placeholder[concrete-match]` must still pass.

### FILL IN checklist

- [ ] If `_build_repo` would produce an empty implementation commit for a pre-tracked `impl_file`, build the
  modification in the test itself with the file's `_git([...], cwd=...)` helper (line 67) — bounded by AC2: the
  commit named as `implementation_sha` must modify, not add, `migrations/0042_init.py`.

## Acceptance Criteria

Covers: AC2

- [ ] `finalize_task` raises `InvalidEvidenceError` naming `placeholder_not_added` for a commit that modifies an existing migration matched by `<NNN>`.
- [ ] A commit that adds the migration still finalizes.
- [ ] `ruff check` is clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_finalize_refuses_placeholder_match_not_added` | `test_finalize_task.py` | refusal and task file kept |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
