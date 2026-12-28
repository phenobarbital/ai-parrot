# TASK-6644: finalize accepts a review recorded after the task's commit; the fidelity error names host_protected

**Feature**: FEAT-1052 — finalize_task fixes (review lineage, host-applied paths, ruff for the merge gate)
**Spec**: `sdd/specs/scripts-finalize-task-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:801b22685410`
**Discovered-from**: `issue:082ff53dccfa`
**Discovered-from**: `issue:30d89e58b90c`
**Discovered-from**: `issue:ff4409b74c35`
**Discovered-from**: `issue:2dbafd651d08`

---

## Context

Spec §1 A and B, §2 M1. Since `446e16489b` (FEAT-1050) `_collect_changed_files` diffs a merge commit against its first
parent, so a task can no longer be finalized on the post-merge HEAD when HEAD is another task's merge. Its own commit or
merge commit is refused too, because `_verify_evidence_refs` only accepts a review `head_sha` that is an ancestor of
`implementation_sha`, and both review producers record the worktree HEAD at record time (after the later merge, or after a
host commit). The fidelity error also hides `host_protected` (FEAT-1043 TASK-6565 saw `unexpected=[] sdd_touched=[]`).

---

## Scope

**Ladder**: R7 · reuses `_run_git` (finalize_task.py:109), `FidelityReport.host_protected` (fidelity.py:40) · est. 45 LOC + tests

- New private helper `_require_review_lineage` (spec §2 M1, rules 1-5) replaces the inline lineage check at
  finalize_task.py:223-238. Accepted: review head an ancestor of (or equal to) `implementation_sha` (today), or a
  descendant of `implementation_sha` that is an ancestor of (or equal to) `expected_head`. Refused: unrelated history,
  a descendant outside `expected_head`'s history, or a sha git cannot compare.
- `_verify_evidence_refs` gains the 4th parameter `expected_head: str`; its only caller (:612) passes it; docstring updated.
- The fidelity `InvalidEvidenceError` (:627-632) lists `host_protected`, carries the merge-commit hint, and, when
  `host_protected` is non-empty, names the host path (spec §2 M1 texts, verbatim).
- Four new tests in `test_finalize_task.py`.

**NOT in scope**: `_collect_changed_files` (fixed by `446e16489b`; `issue:aaa3334b2118` is excluded); binding the review to
the merge commit inside `engine.py` (FEAT-1047 is editing it); an "excluded refs" evidence field or a `--host` option;
the worker guidance wording (host-applied, deferred); the `host-protected-target` graph warning (TASK-6645); anything
in `fidelity.py` (TASK-6646).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `_require_review_lineage`, `_verify_evidence_refs(..., expected_head)`, fidelity error text |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | four tests appended |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `485704e511` (target files identical to `548a164d2d`). Use these exact
> names. Locate every edit by its anchor text.

### Verified Imports
```python
# finalize_task.py already defines or imports everything the blueprint uses: InvalidEvidenceError (:71), _run_git (:109),
# Path, check_fidelity / parse_task_files (:49). No new import.
# test_finalize_task.py already imports (:21-32):
from scripts.sdd.finalize_task import InvalidEvidenceError, TaskEvidenceStaleError, finalize_task
# and defines _git (:65), _build_repo (:92), _build_evidence (:213), _replace_review (:378), _review_binding_setup (:400)
```

### Existing Signatures to Use
```python
class InvalidEvidenceError(FinalizeTaskError)  # finalize_task.py:71 ; exit 2, error_code "invalid_input"
def _run_git(args: Sequence[str], *, cwd: Path, env: dict[str, str] | None = None, check: bool = True)  # :109
def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None  # :158 ; returncode 0 / 1 / other pattern :171-178
def _verify_evidence_refs(durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path) -> None  # :181 ; lineage block :223-238
def finalize_task(*, evidence: TaskCompletionEvidence, worktree: Path, expected_head: str) -> dict[str, object]  # :577
    # _validate_expected_head(evidence, expected_head, repo_root) :588 (HEAD must equal expected_head; impl and fixes in its history)
    # _verify_evidence_refs call :612 ; fidelity error :627-632
class FidelityReport(BaseModel)  # fidelity.py:32 ; unexpected :38, sdd_touched :39, host_protected :40
def is_protected_agent_config(path: str) -> bool  # protected_paths.py:22 ; .claude/agents|commands|hooks|skills|workflows/, .claude/settings*.json
# test helpers (test_finalize_task.py)
def _build_repo(repo_root, *, task_id, feature_slug, impl_file="src/demo/foo.py", extra_tracked_files=None) -> tuple[Path, Path, str]  # :92 ; base commit holds task file + index, then one impl commit = HEAD
def _build_evidence(durable_root, *, task_id, feature_slug, implementation_sha, completion_facts=None) -> TaskCompletionEvidence  # :213 ; review head_sha = implementation_sha
def _replace_review(evidence, durable_root, name, **artifact_fields) -> None  # :378 ; implementation_sha=<sha> sets the review head_sha; file executions/<id>/artifacts/<name>.json
def _review_binding_setup(tmp_path, monkeypatch, *, task_id, feature_slug) -> tuple[Path, Path, Path, str]  # :400 ; (task_md_path, repo_root, durable_root, implementation_sha), sets SDD_CODER_TELEMETRY_DIR
```

### Does NOT Exist
- ~~`_require_review_lineage`~~ — added by this task.
- ~~a descendant-review rule~~ anywhere: the only `is-ancestor` checks under `parrot/sdd` are finalize_task.py:171 and :224.
- ~~an evidence field for host commits~~ on `TaskCompletionEvidence`, ~~a `parrot sdd task finalize --host` option~~: do not add them.
- No test pins the current fidelity error text (`git grep "fidelity check failed"` hits only finalize_task.py:629).
- Test ids TASK-9101..9115 and TASK-9199, slugs `finalize-demo-a`..`-n` are taken: use TASK-9116..9119, `finalize-demo-o`..`-r`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_verify_evidence_refs",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#finalize_task",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_run_git",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_require_in_history",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#InvalidEvidenceError",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_build_repo",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_build_evidence",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_replace_review",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_review_binding_setup"
  ]
}
```

---

## Implementation Notes

- **Baseline on dev**: `test_finalize_task.py` is 15 passed. The three existing lineage tests must stay green unchanged:
  `test_review_head_must_be_ancestor_of_implementation` (a parentless commit: neither direction, rule 4; its match
  `head_sha.*not an ancestor.*review-side-branch` holds), `test_review_head_unknown_to_repo_is_refused` (git exit 128 on
  the first check, rule 5), `test_review_head_older_ancestor_is_accepted` (rule 1).
- **Test recipes** (real git, like the rest of the file; never mock git):
  - *later merge* (TASK-9116, `finalize-demo-o`): `_review_binding_setup` → the impl commit is HEAD on the default
    branch (changes `src/demo/foo.py`). `checkout -q -b feature HEAD~1` (the base commit, which holds the task file and
    index); `merge -q --no-ff -m "merge task A" <default>` → mA; `checkout -q -b task-b`, add `src/demo/bar.py`, commit;
    `checkout -q feature`; `merge -q --no-ff -m "merge task B" task-b` → mB = HEAD. Evidence `implementation_sha=mA`,
    review `implementation_sha=mB` (via `_replace_review`), `expected_head=mB` → finalized. On dev: "not an ancestor".
  - *host commit* (TASK-9117, `finalize-demo-p`): `_review_binding_setup`; write and commit `.claude/commands/demo.md`
    → host_sha = HEAD. Evidence on the impl commit, review on host_sha, `expected_head=host_sha` → finalized and
    `result["implementation_sha"] == impl` (the host file is never diffed).
  - *unmerged descendant* (TASK-9118, `finalize-demo-q`): `_review_binding_setup`; `checkout -q -b side`, commit a file
    → side_sha; `checkout -q <default>`. Review on side_sha, `expected_head=impl` → `InvalidEvidenceError` matching
    `not an ancestor of expected_head.*review-unmerged-descendant`; task file still in `active/`, no `completed/`.
  - *host_protected message* (TASK-9119, `finalize-demo-r`): `_build_repo(tmp_path / "repo", ..., impl_file=".claude/commands/demo.md")`
    (the task declares the path, so `unexpected` is empty), `repo_root = task_md_path.parents[3]`, set
    `SDD_CODER_TELEMETRY_DIR` to `tmp_path / "durable"` with `monkeypatch.setenv` (as `_review_binding_setup` does).
- The helper stays private and module-level (no class); it raises `InvalidEvidenceError` only, never
  `TaskEvidenceStaleError`: a review bound to other history is invalid evidence, not a moved HEAD.
- Run git only through `_run_git(..., check=False)`. `expected_head` is the raw parameter `finalize_task` received;
  `_validate_expected_head` already proved it equals HEAD.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_require_review_lineage` — *why*: issue 801b22685410 (the review-lineage remainder), 082ff53dccfa, 30d89e58b90c.
2. Thread `expected_head` into `_verify_evidence_refs` and replace the inline check — *why*: rule 2 is bounded by it.
3. Rewrite the fidelity error — *why*: issues ff4409b74c35 and 2dbafd651d08 (host_protected hidden, no finalize path named).
4. Append the four tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _verify_evidence_refs(durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path) -> None:' finalize_task.py) - :181
# BEFORE it (after _require_in_history, which ends at :178), insert the helper:
def _require_review_lineage(
    review_head: str, implementation_sha: str, expected_head: str, repo_root: Path, ref_path: str
) -> None:
    """Bind a review to the task's line of history (issue:801b22685410, issue:ff4409b74c35).

    Accepts *review_head* when it is an ancestor of (or equal to) *implementation_sha* (a later lint commit moved HEAD
    past the review), or when *implementation_sha* is an ancestor of *review_head* and *review_head* is an ancestor of
    (or equal to) *expected_head* (the review was recorded after another task's merge or a host commit on the same
    branch).

    Args:
        review_head: The review artifact's ``head_sha``.
        implementation_sha: The commit the evidence attributes to the task.
        expected_head: The verified worktree HEAD.
        repo_root: Repository the commits are resolved in.
        ref_path: The review artifact's relative path; every error ends with it.

    Raises:
        InvalidEvidenceError: *review_head* is on unrelated history, descends from *implementation_sha* outside
            *expected_head*'s history, or git cannot compare the commits.
    """

    def is_ancestor(older: str, newer: str, label: str) -> bool:
        """``git merge-base --is-ancestor older newer``; any exit other than 0 or 1 is invalid evidence."""
        lineage = _run_git(["merge-base", "--is-ancestor", older, newer], cwd=repo_root, check=False)
        if lineage.returncode not in (0, 1):
            raise InvalidEvidenceError(
                f"review evidence head_sha {review_head!r} could not be checked against {label} "
                f"({lineage.stderr.strip() or 'git error'}): {ref_path!r}"
            )
        return lineage.returncode == 0

    impl_label = f"implementation_sha {implementation_sha!r}"
    if is_ancestor(review_head, implementation_sha, impl_label):
        return
    if not is_ancestor(implementation_sha, review_head, impl_label):
        raise InvalidEvidenceError(
            f"review evidence head_sha {review_head!r} is not an ancestor of implementation_sha "
            f"{implementation_sha!r} and does not descend from it: {ref_path!r}"
        )
    if not is_ancestor(review_head, expected_head, f"expected_head {expected_head!r}"):
        raise InvalidEvidenceError(
            f"review evidence head_sha {review_head!r} descends from implementation_sha {implementation_sha!r} "
            f"but is not an ancestor of expected_head {expected_head!r}: {ref_path!r}"
        )


# occurrences: 1 (same anchor, :181) ; REPLACES that line:
def _verify_evidence_refs(
    durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path, expected_head: str
) -> None:
# occurrences: 1 (verified: grep -cF 'by the evidence, and a `head_sha` that is an ancestor of (or equal to)' finalize_task.py) - :189
# occurrences: 1 (verified: grep -cF 'past the review, so equality is not required). Validation references' finalize_task.py) - :191
# REPLACES the docstring lines :189-191 (:192-193 "remain neutral raw evidence ..." stay):
    by the evidence, and a `head_sha` that `_require_review_lineage` accepts:
    an ancestor of (or equal to) `implementation_sha` in *repo_root* (later
    lint commits may move HEAD past the review), or a descendant of
    `implementation_sha` that is an ancestor of (or equal to) *expected_head*
    (the review was recorded after another task's merge or a host commit).
    Validation references
# occurrences: 1 (verified: grep -cF '["merge-base", "--is-ancestor", review_artifact.head_sha, evidence.implementation_sha],' finalize_task.py) - :224
# REPLACES :223-238 (from "    lineage = _run_git(" through the ")" closing the second raise; the blank line and
# "for ref in evidence.validation_refs:" at :239-240 stay). Do not anchor on "lineage = _run_git(": it occurs twice (:171, :223).
    _require_review_lineage(
        review_artifact.head_sha, evidence.implementation_sha, expected_head, repo_root, review_ref.relative_path
    )
# occurrences: 1 (verified: grep -cF '_verify_evidence_refs(durable_root, evidence, repo_root)' finalize_task.py) - :612 ; REPLACES it:
        _verify_evidence_refs(durable_root, evidence, repo_root, expected_head)
# occurrences: 1 (verified: grep -cF 'f"fidelity check failed for {evidence.task_id}: unexpected={report.unexpected} "' finalize_task.py) - :629
# REPLACES :627-632 (the whole "if not report.ok:" block):
        if not report.ok:
            message = (
                f"fidelity check failed for {evidence.task_id}: unexpected={report.unexpected} "
                f"sdd_touched={report.sdd_touched} host_protected={report.host_protected} (only implementation_sha "
                "and fix_commits are diffed, a merge commit against its first parent: name this task's own commit or "
                "merge commit as implementation_sha, never HEAD when HEAD holds another task's merge or an unrelated "
                "commit)"
            )
            if report.host_protected:
                message += (
                    "; host_protected paths are host-applied agent configuration that no coder commit may change: "
                    "leave the host commit out of implementation_sha and fix_commits and name the coder's own commit "
                    "(a review recorded after the host commit is accepted), or, when the task has no coder commit, "
                    f"close it from the host with parrot sdd task close {evidence.task_id} {evidence.feature_slug} "
                    "verified and write its Completion Note by hand"
                )
            raise InvalidEvidenceError(message)
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'assert _collect_changed_files(tmp_path, head, []) == ["delivered.txt"]' test_finalize_task.py) - :756 (last line)
# AFTER it (end of file), two blank lines, then:
def test_review_after_later_merge_accepts_own_merge_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:801b22685410: the earlier task names its own merge commit while its review names the later merge."""
    task_id, feature_slug = "TASK-9116", "finalize-demo-o"
    task_md_path, repo_root, durable_root, _impl = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # FILL IN: build mA and mB per Implementation Notes "later merge"; finalize with implementation_sha=mA, review
    #          head mB, expected_head=mB; assert replayed is False and the task moved to completed/ — bounded by AC-1


def test_host_commit_after_coder_commit_finalizes_on_coder_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue:ff4409b74c35: a host commit after the coder commit no longer blocks finalizing the coder commit."""
    task_id, feature_slug = "TASK-9117", "finalize-demo-p"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # FILL IN: host commit of .claude/commands/demo.md; review head = host commit; expected_head = host commit;
    #          assert finalized and result["implementation_sha"] == implementation_sha — bounded by AC-2


def test_review_descendant_outside_expected_head_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review recorded on an unmerged branch that descends from the task commit is still refused."""
    task_id, feature_slug = "TASK-9118", "finalize-demo-q"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # FILL IN: side-branch commit, back to the default branch; review head = side commit; expected_head =
    #          implementation_sha; pytest.raises(InvalidEvidenceError, match=...); nothing moved — bounded by AC-3


def test_fidelity_failure_names_host_protected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:ff4409b74c35, issue:2dbafd651d08: the error lists host_protected and the host close path."""
    task_id, feature_slug = "TASK-9119", "finalize-demo-r"
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug, impl_file=".claude/commands/demo.md"
    )
    # FILL IN: durable root + SDD_CODER_TELEMETRY_DIR; finalize raises InvalidEvidenceError whose message contains
    #          "host_protected=['.claude/commands/demo.md']" and f"parrot sdd task close {task_id} {feature_slug} verified";
    #          the task file is still in active/ — bounded by AC-4
```

### FILL IN checklist
- [ ] later-merge repository and its finalize assertions — bounded by AC-1
- [ ] host-commit scenario — bounded by AC-2
- [ ] unmerged-descendant refusal — bounded by AC-3
- [ ] host_protected message assertions — bounded by AC-4

---

## Acceptance Criteria

- [ ] AC-1 `_require_review_lineage` exists with the spec's signature and rules; a review head that descends from
      `implementation_sha` and is an ancestor of (or equal to) `expected_head` is accepted
      (`test_review_after_later_merge_accepts_own_merge_commit` passes, and fails on dev).
- [ ] AC-2 A host commit after the coder commit does not block finalizing the coder commit
      (`test_host_commit_after_coder_commit_finalizes_on_coder_commit` passes, and fails on dev).
- [ ] AC-3 Still refused before any mutation: unrelated history, an unknown sha, a descendant outside `expected_head`'s
      history (`test_review_descendant_outside_expected_head_is_refused`); the three existing lineage tests pass unchanged.
- [ ] AC-4 The fidelity error carries `host_protected=[...]` and the merge-commit hint, and, when `host_protected` is
      non-empty, `parrot sdd task close <task> <slug> verified` (`test_fidelity_failure_names_host_protected`).
- [ ] AC-5 `_verify_evidence_refs` takes `expected_head` as its 4th parameter and its only caller passes it;
      `_collect_changed_files` and `_validate_expected_head` are unchanged.
- [ ] AC-6 The Validation Commands pass (15 existing + 4 new); `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
def test_review_after_later_merge_accepts_own_merge_commit(tmp_path, monkeypatch) -> None:
    """issue:801b22685410: own merge commit + review on the later merge. RED on dev (not an ancestor)."""
def test_host_commit_after_coder_commit_finalizes_on_coder_commit(tmp_path, monkeypatch) -> None:
    """issue:ff4409b74c35: coder commit + review after the host commit. RED on dev."""
def test_review_descendant_outside_expected_head_is_refused(tmp_path, monkeypatch) -> None:
    """Descendant review outside expected_head's history is refused. RED on dev (other message)."""
def test_fidelity_failure_names_host_protected(tmp_path, monkeypatch) -> None:
    """issue:ff4409b74c35, issue:2dbafd651d08: message names host_protected and the host close. RED on dev."""
```

---

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6644
- Feature: scripts-finalize-task-fixes
- Implementation SHA: 6d0a1f2f1700d118c5d22d796c3cf22c2464b59f
- Closed at (UTC): 2026-12-19T10:26:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 242s · Tokens: 1443494 in / 7158 out |
