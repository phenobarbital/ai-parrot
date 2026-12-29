# TASK-6877: finalize refuses an empty diff and shares one ancestry helper

**Feature**: FEAT-1094 — finalize_task and doctor fixes (fenced note heading, empty diff, sandbox-aware checks)
**Spec**: `sdd/specs/scripts-finalize-task-tech-debt-2.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6876
**Assigned-to**: unassigned
**Discovered-from**: `issue:9ff3a224bdbe`
**Discovered-from**: `issue:5c1d4a7c7342`

---

## Context

Spec §1 B and E, §2 M2. The fidelity check passes on an empty changed-file list, so a task that declares files can close
on an empty commit. `_require_in_history` and `_require_review_lineage` each hold a copy of the ancestry git call.

---

## Scope

**Ladder**: R2 · reuses `_run_git` (finalize_task.py:129) · est. 25 LOC

- Add `_is_ancestor`; use it in both functions and delete the inner `is_ancestor`.
- Refuse an empty `changed_files` when `expected_files` is not empty.
- Remove the test comment that points at a task file's Implementation Notes.
- Add one test.

**NOT in scope**: refusing an `implementation_sha` shared by several tasks or binding the review to a merge commit (spec Non-Goals: 92
shared commits in 856 journals); the untested `_check_ruff` branch (TASK-6878).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `_is_ancestor`, empty-diff refusal |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | one test, one comment removed |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py` | MODIFY | the fix commit changes the declared file (added with owner approval) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `783e72f14f`. Locate every edit by its anchor text, not by its line number.

### Verified Imports
```python
# no new import
```

### Existing Signatures to Use
```python
# finalize_task.py (line numbers from before TASK-6876)
class InvalidEvidenceError(FinalizeTaskError)
def _run_git(args, *, cwd: Path, env=None, check: bool = True) -> subprocess.CompletedProcess[str]  # :129
def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None  # :178
def _require_review_lineage(review_head, implementation_sha, expected_head, repo_root, ref_path) -> None  # :201
def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]  # :349
# test_finalize_task.py
def _review_binding_setup(tmp_path, monkeypatch, *, task_id, feature_slug) -> tuple[Path, Path, Path, str]
```

### Does NOT Exist
- ~~`_is_ancestor`~~ — added here.
- ~~a check of who else used `implementation_sha`~~ — deliberately not added.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_require_in_history",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_require_review_lineage",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#finalize_task",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_run_git",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#test_review_after_later_merge_accepts_own_merge_commit"
  ]
}
```

---

## Implementation Notes

- Error texts and classes stay exactly as they are; the existing lineage tests must pass unmodified.
- Not an ancestor in `_require_in_history` is still `TaskEvidenceStaleError`.
- Keep the docstrings of both functions.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_is_ancestor` above `_require_in_history` and rewrite both bodies — *why*: one place decides what an unexpected git exit means.
2. Add the empty-diff refusal after the fidelity report check — *why*: nothing has been mutated at that point.
3. Fix the comment and add the test.

### `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` (MODIFY)
```python
# occurrences: 1 — insert above `def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None:`
def _is_ancestor(older: str, newer: str, repo_root: Path, *, subject: str, against: str, suffix: str = "") -> bool:
    """Whether *older* is an ancestor of (or equal to) *newer* in *repo_root*.

    Args:
        older: The commit expected to come first.
        newer: The commit whose history is searched.
        repo_root: Repository the commits are resolved in.
        subject: What is being checked, for the error message.
        against: What it is checked against, for the error message.
        suffix: Text appended to the error message.

    Raises:
        InvalidEvidenceError: git cannot compare the commits (any exit code other than 0 or 1).
    """
    lineage = _run_git(["merge-base", "--is-ancestor", older, newer], cwd=repo_root, check=False)
    if lineage.returncode not in (0, 1):
        raise InvalidEvidenceError(
            f"{subject} could not be checked against {against} ({lineage.stderr.strip() or 'git error'}){suffix}"
        )
    return lineage.returncode == 0

# REPLACES the body of _require_in_history (below its docstring):
    against = f"expected_head {expected_head!r}"
    if not _is_ancestor(sha, expected_head, repo_root, subject=f"{label} {sha!r}", against=against):
        raise TaskEvidenceStaleError(f"{label} {sha!r} is not an ancestor of {against}")

# In _require_review_lineage: delete the inner `def is_ancestor(...)` and define instead:
    subject, suffix = f"review evidence head_sha {review_head!r}", f": {ref_path!r}"
    # FILL IN: turn the three is_ancestor(older, newer, label) calls into
    # _is_ancestor(older, newer, repo_root, subject=subject, against=label, suffix=suffix) — bounded by AC2: same order,
    # same labels, same raised messages.

# occurrences: 1 — insert above `closed_at = journal.get("closed_at") if journal and journal.get("operation_key") == operation_key else None`
        if expected_files and not changed_files:
            raise InvalidEvidenceError(
                f"{evidence.task_id} declares files but implementation_sha and fix_commits changed none: name this "
                "task's own commit or merge commit as implementation_sha or, when the task needed no commit, close it "
                f"from the host with parrot sdd task close {evidence.task_id} {evidence.feature_slug} verified and "
                "write its Completion Note by hand"
            )
```
**Why**: `expected_files` is a task's declared table; a task that declares nothing may legitimately change nothing.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` (MODIFY)
```python
# occurrences: 1 — DELETE the line `# Build mA and mB per Implementation Notes "later merge"` ; the comments below it stay
```
**Why**: it points at a section of a closed task file.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py` (MODIFY)
```python
# in test_stale_fix_and_full_compatibility — REPLACES the line
# `fix_commit = _ft_git(["commit", "--allow-empty", "-q", "-m", "fix: address review comment"], cwd=repo_root)`
    impl_path = repo_root / "src" / "demo" / "foo.py"
    impl_path.write_text(impl_path.read_text() + "# addressed review comment\n")
    assert _ft_git(["add", "src/demo/foo.py"], cwd=repo_root).returncode == 0
    fix_commit = _ft_git(["commit", "-q", "-m", "fix: address review comment"], cwd=repo_root)
```
**Why**: the task declares `src/demo/foo.py`, so an empty commit is now refused. Change nothing else in that file.

### FILL IN checklist
- [ ] `_require_review_lineage` — the three calls; bounded by AC2.
- [ ] the new test body; bounded by AC1.

---

## Acceptance Criteria

- [ ] AC1 A task that declares files and whose commits changed none is refused with `InvalidEvidenceError` before any
      mutation; a task that declares no files is not refused by this rule.
- [ ] AC2 `"--is-ancestor"` appears once in `finalize_task.py` code and the existing lineage tests pass unmodified.
- [ ] AC3 The comment naming Implementation Notes is gone.
- [ ] The Validation Commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py -q`

---

## Test Specification

- `test_empty_diff_is_refused_when_files_are_declared` (`TASK-9171`, `finalize-empty-a`): `_review_binding_setup`, then
  `git commit --allow-empty` and use that commit as `implementation_sha`, review head and `expected_head`. Expect
  `InvalidEvidenceError` matching `changed none`; the task file is still in `active/` and no journal was written.

---

## Agent Instructions

1. Work in the feature worktree; run tests with `PYTHONPATH=packages/ai-parrot/src`.
2. Verify the Codebase Contract, then implement from the Blueprint; change only the listed files.
3. Commit the code, then close the task as `docs/sdd/WORKFLOW.md` describes.
4. Fill in the note below.

---

## Completion Note

**BLOCKED (not done): the spec conflicts with an existing test outside this task's file list.**

- `test_stale_fix_and_full_compatibility` (`packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py`)
  closes a task that declares files with an empty fix commit as `implementation_sha`, and expects success. AC1 (spec AC4)
  requires that to be refused. Spec AC12 also requires this test file to pass.
- Task-tier validation of attempt `fe6ab175479b484ead802f8b944aceff`: 1 failed (that test), 37 passed.
- Held, not merged: attempts `8d76ecb8a8274c4bbddc0b755b41e2df` and `fe6ab175479b484ead802f8b944aceff` (execution
  `910b7c66-ca33-4194-a12b-0a760dfa080e`). Their recovery reports show the same blobs; the diff read from the second
  one follows this task's blueprint.
- Proposed, needs the owner's approval: add that test file to this task's files and make the fix commit in the test
  change the task's declared file instead of being empty.
