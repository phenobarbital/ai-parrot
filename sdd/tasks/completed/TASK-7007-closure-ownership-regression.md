# TASK-7007: Regression test — a claim of another execution is reported by prepare and never closed

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7004
**Assigned-to**: unassigned
**Discovered-from**: `issue:6e61209ffe6d`
**Discovered-from**: `issue:d992b81fbdd3`

---

## Context

Implements spec §3 Module 6. Both issues are **already fixed on `dev`**; this task adds the end-to-end proof that
lets them close with evidence. It changes no source file.

- `issue:d992b81fbdd3` — feature closeout could close an issue that another session had claimed, because ownership
  was checked only when the index carried `claim_actor`. Fixed by commits `d3d6220e4e` and `b7d89def14`:
  `issue_closure._expectation` now calls `_require_claim_owner` for every claimed issue of a non-inline index, and
  that function needs a claim binding whose `execution_key` is this feature.
- `issue:6e61209ffe6d` — `prepare` exited 0 when claimed issues were left out for ownership, so the worktree could
  be reaped. Fixed by commit `7760c4a04e`: `close_resolved_issues._receipt_report` returns exit 3 and adds
  `unowned_claims` when a reason in `issue_closure.OWNERSHIP_REASONS` excluded an issue.

Existing unit tests (`test_closeout_takes_only_its_own_claim`, `test_prepare_with_an_unowned_claim_is_not_a_success`,
`test_cli_prepare_keeps_owned_work_and_reports_the_unowned_claim`) stop at `prepare`. None shows the whole path for
an index **without** `claim_actor` whose only issue is unowned: `prepare` through the CLI, then the merge, then
`confirm` and `retry`. The new test does, and it passes on current `dev`.

---

## Scope

**Ladder**: R6 · reuses `_require_claim_owner` (`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:194`) · est. 0 LOC outside tests

- Append one parametrized test to `packages/ai-parrot/tests/sdd/test_issue_closure.py`.
- Record in the Completion Note that the test passed without any source change, and the three fixing commits above.

**NOT in scope**: any file under `packages/ai-parrot/src/`. If the new test fails, do **not** edit source code to
make it pass: set the task `done-with-issues`, paste the failure in the Completion Note and stop — a failure means a
regression that needs its own review.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | Append `test_claim_of_another_execution_is_never_closed` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`. TASK-7004 adds one import line near the top and one test at
the end of this file.

### Verified Imports
```python
# already at the top of packages/ai-parrot/tests/sdd/test_issue_closure.py — no new import is needed
import asyncio  # line 5
import json  # line 7
from pathlib import Path  # line 10
import pytest  # line 12
from parrot.sdd.scripts import close_resolved_issues, issue_claims, issue_closure  # line 27
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/sdd/test_issue_closure.py
def _write(root: Path, name: str, content: str) -> Path:  # line 49 — writes root/name, returns the path
@dataclass
class _Case:  # line 120
    repo: Path; worktree: Path; remote: Path; service: LedgerService; issue: str; excluded: str
    base: str; head: str; index_path: Path; validation: ClosureValidation
    def merge(self, kind: str) -> str:  # line 145 — "ancestry" fast-forwards dev to the feature branch
    def publish(self) -> None:  # line 160 — pushes dev to the temporary remote
    def close_events(self) -> list[str]:  # line 164 — issue.closed event IDs of case.issue
async def _case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, inline: bool = False,
                bound_to: str | None = "FEAT-900", claimed: bool = True) -> _Case:  # line 173
#   the index feature_id is "FEAT-900"; the issue is claimed by _ACTOR; `bound_to` is the execution key of the
#   binding it writes (None writes no binding)
def _set_claim_actor(case: _Case, actor: str | None) -> None:  # line 612 — None removes claim_actor from the index
# pattern to copy for the CLI call: test_cli_prepare_keeps_owned_work_and_reports_the_unowned_claim  # line 806
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def main(argv: list[str] | None = None) -> int:  # line 1169 — prints one JSON report, returns the exit code
def _receipt_report(action: str, receipt: object) -> tuple[dict, int]:  # line 806 — adds "unowned_claims" for prepare
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
async def _require_claim_owner(store, intent, expected, issue_id, actor) -> None:  # line 194
#   raises ValueError("claim_owner_unverified") without a binding, ValueError("claim_bound_elsewhere") for another key
# _confirm (line 503-504): an operation without expectations is saved as phase "blocked", error_code "no_eligible_issues"
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
#   LedgerService.issue_expectation(issue_id) -> IssueExpectation with .status ("open" | "claimed")
```

### Does NOT Exist
- ~~`_Case.confirm()`~~, ~~`_Case.retry()`~~ — call `close_resolved_issues.main([...])`
- ~~`report["unowned"]`~~ — the key is `unowned_claims`
- ~~error code `no_eligible_issue`~~ (singular) — it is `no_eligible_issues`
- ~~a `--feature-id` argument on `--action confirm`~~ — confirm takes `--root`, `--operation` and optionally `--pr`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_require_claim_owner",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_expectation",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_receipt_report"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Append the test at the end of the file, after the test TASK-7004 added. Do not move or edit existing tests.
- The test is synchronous and uses `asyncio.run`, like `test_cli_prepare_keeps_owned_work_and_reports_the_unowned_claim`.
- Call `capsys.readouterr()` once before the first `main(...)` so earlier output does not reach `json.loads`.

---

## Implementation Blueprint

### Steps (in order)
1. Append the test below — *why*: it is the whole deliverable.
2. Run the Validation Command — *why*: the test must pass with no source change.
3. Write the fixing commits (`d3d6220e4e`, `b7d89def14`, `7760c4a04e`) and the passing test ID in the Completion Note
   — *why*: closeout uses them as the evidence for both issues.

### `packages/ai-parrot/tests/sdd/test_issue_closure.py` (MODIFY) — append at the end of the file
```python
@pytest.mark.parametrize(
    ("bound_to", "reason"), [(None, "claim_owner_unverified"), ("FEAT-901", "claim_bound_elsewhere")]
)
def test_claim_of_another_execution_is_never_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bound_to: str | None,
    reason: str,
) -> None:
    """issue:d992b81fbdd3, issue:6e61209ffe6d: no claim_actor, no own binding: exit 3 and nothing closes after merge."""
    case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=bound_to))
    _set_claim_actor(case, None)
    validation = _write(tmp_path, "validation.json", case.validation.model_dump_json())
    capsys.readouterr()
    code = close_resolved_issues.main(
        ["--action", "prepare", "--worktree", str(case.worktree), "--index", str(case.index_path)]
        + ["--base", "origin/dev", "--validation-file", str(validation)]
    )
    prepared = json.loads(capsys.readouterr().out)
    assert code == 3 and prepared["phase"] == "prepared" and not prepared.get("error_code")
    assert prepared["unowned_claims"] == {case.issue: reason}
    case.merge("ancestry")
    case.publish()
    for action in ("confirm", "retry"):
        code = close_resolved_issues.main(
            ["--action", action, "--root", str(case.repo), "--operation", prepared["operation_id"]]
        )
        report = json.loads(capsys.readouterr().out)
        assert code == 3
        row = report if action == "confirm" else report["receipts"][0]
        assert row["phase"] == "blocked" and row["error_code"] == "no_eligible_issues"
    assert case.close_events() == []
    assert asyncio.run(case.service.issue_expectation(case.issue)).status == "claimed"
```
**Why this shape**: The index has no `claim_actor`, which is the exact case `issue:d992b81fbdd3` described. With no
binding, or a binding of `FEAT-901`, the only issue is left out for ownership, which is the case
`issue:6e61209ffe6d` described: `prepare` must not look like a success, and after the merge neither `confirm` nor
`retry` may close the issue.

### FILL IN checklist
- [ ] None. The test body is complete.

---

## Acceptance Criteria

Covers: AC5, AC6

- [ ] Both parameter rows pass with no change under `packages/ai-parrot/src/`
- [ ] `prepare` exits 3 and `unowned_claims` names the issue with `claim_owner_unverified` or `claim_bound_elsewhere`
- [ ] `confirm` and `retry` exit 3 with phase `blocked` and error code `no_eligible_issues`; no `issue.closed` event exists and the issue is still `claimed`
- [ ] The Completion Note records commits `d3d6220e4e`, `b7d89def14` and `7760c4a04e`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

---

## Test Specification

The test function in the blueprint is the complete test set of this task.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7004 must be `"done"` in `sdd/tasks/index/scripts-issue-closure-fixes.json`
4. **Verify the Codebase Contract** — confirm `_case`, `_set_claim_actor` and `_write` exist in the test file
5. **Update status** in the per-spec index → `"in-progress"` and commit only that file
6. **Implement** — append the blueprint block as written
7. **Verify** — run the Validation Command with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the one file this task lists
9. **Close the task** with `parrot sdd task close TASK-7007 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7007
- Feature: scripts-issue-closure-fixes
- Implementation SHA: b18903a034423076f5c2f0d53d20744c49ead7a4
- Closed at (UTC): 2027-01-02T12:10:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 202s · Tokens: n/a |
