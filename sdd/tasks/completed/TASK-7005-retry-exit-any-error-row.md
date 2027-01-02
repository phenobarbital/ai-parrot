# TASK-7005: Exit non-zero from closure retry when any row is an invalid-input error

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7003
**Assigned-to**: unassigned
**Discovered-from**: `issue:82e589f82612`

---

## Context

Implements spec §3 Module 3 and the spec's decision `retry-exit-reports-any-invalid-row`.
`parrot sdd closeout resolve-issues --action retry` prints one row per closure operation and one aggregate exit
code. Each row has its own exit: 0 (complete), 4 (pending), 3 (blocked, conflict or unreadable) or 2 (an error whose
text marks invalid input). The aggregate is 3 when any row is 3, otherwise 4 when any row is 4, otherwise 2 **only
when every row is 2**, otherwise 0. So an invalid row next to a complete row exits 0, and a caller that reads only
the exit code misses the rejected operation. The new rule: 2 when **any** row is 2 and no row is 3 or 4.

---

## Scope

**Ladder**: R6 · reuses `_retry_action` (`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:921`) · est. 1 LOC

- Change the aggregate expression in `_retry_action`.
- Update the parametrized test `test_retry_exit_uses_every_row` and make it check the `status` word.

**NOT in scope**: row exits and `_exception_report`; the second store scan and the private import in
`_retry_action` (TASK-7008); the wiki text (TASK-7009); `.claude/`, `.agent/`, `.agents/` and `_assets` workflow files.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | One expression in `_retry_action` |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | One parameter row and the final assertions of `test_retry_exit_uses_every_row` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`. TASK-7003 adds a few lines above them in both files, so
locate every anchor by its text.

### Verified Imports
```python
# already at the top of packages/ai-parrot/tests/sdd/test_close_resolved_issues.py — no new import is needed
from parrot.sdd.scripts.close_resolved_issues import (..., main)  # verified: test_close_resolved_issues.py:15-23
from parrot.sdd.scripts import issue_claims, issue_closure  # verified: test_close_resolved_issues.py:27
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]:  # line 779 — maps error text to exit 2, 3 or 4
async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:  # line 921
#   line 955:    code = 3 if 3 in codes else 4 if 4 in codes else 2 if codes == {2} else 0
#   line 956:    status = {0: "complete", 2: "invalid", 3: "conflict", 4: "pending"}[code]
# packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
def test_retry_exit_uses_every_row(tmp_path, monkeypatch, capsys, errors: list[str], complete: bool, expected: int) -> None:  # line 428
#   parameters (lines 420-427):
#       (["invalid input"], False, 2),
#       (["invalid input"], True, 0),
#       (["invalid input", "command timed out"], True, 4),
#       (["transient failure", "revision conflict"], False, 3),
#   last two lines (445-446):
#       assert main(["--action", "retry", "--root", str(tmp_path)]) == expected
#       assert json.loads(capsys.readouterr().out)["receipts"] == rows
```

### Does NOT Exist
- ~~a `--strict` flag on `--action retry`~~ — the new exit is unconditional
- ~~a new exit code (1, 5, ...)~~ — the CLI uses only 0, 2, 3 and 4
- ~~`_aggregate_exit()` helper~~ — keep the one-line expression

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_retry_action"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the precedence 3, then 4, then 2, then 0. Only `codes == {2}` becomes `2 in codes`.
- The `status` line below the expression stays; it already maps 2 to `"invalid"`.
- Do not touch `test_confirm_and_retry_propagate_phase_exit_precedence` (its rows give exit 3).

---

## Implementation Blueprint

### Steps (in order)
1. Replace the expression in `_retry_action` — *why*: this is the fix.
2. Change the one parameter row and the final assertions of the test — *why*: the test pinned the old exit 0.
3. Run the Validation Command.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    code = 3 if 3 in codes else 4 if 4 in codes else 2 if codes == {2} else 0' close_resolved_issues.py)
# REPLACE the line `    code = 3 if 3 in codes else 4 if 4 in codes else 2 if codes == {2} else 0` (verified: close_resolved_issues.py:955) with
    code = 3 if 3 in codes else 4 if 4 in codes else 2 if 2 in codes else 0
```
**Why**: An invalid row beside complete rows now exits 2 with status `invalid`; every other combination keeps its exit.

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        (["invalid input"], True, 0),' test_close_resolved_issues.py)
# REPLACE the line `        (["invalid input"], True, 0),` (verified: test_close_resolved_issues.py:423) with
        (["invalid input"], True, 2),
```
```python
# occurrences: 1 (verified: grep -cF '    assert json.loads(capsys.readouterr().out)["receipts"] == rows' test_close_resolved_issues.py)
# REPLACE the line `    assert json.loads(capsys.readouterr().out)["receipts"] == rows` (verified: test_close_resolved_issues.py:446) with
    report = json.loads(capsys.readouterr().out)
    assert report["receipts"] == rows
    assert report["status"] == {2: "invalid", 3: "conflict", 4: "pending"}[expected]
```
**Why**: The changed row fails on today's code (exit 0). The status assertion ties the word to the exit.

### FILL IN checklist
- [ ] None. Every block is complete.

---

## Acceptance Criteria

Covers: AC4

- [ ] Rows `invalid input` + complete give exit 2 and status `invalid`
- [ ] Rows `invalid input` + `command timed out` + complete still give exit 4
- [ ] Rows `transient failure` + `revision conflict` still give exit 3
- [ ] `ruff check packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`

---

## Test Specification

The edited `test_retry_exit_uses_every_row` (four parameter rows) is the test set of this task. Every other test in
the file must keep passing unchanged.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7003 must be `"done"` in `sdd/tasks/index/scripts-issue-closure-fixes.json`
4. **Verify the Codebase Contract** — confirm each anchor line with `grep -nF` before editing; if a count is not 1,
   stop and report the drift
5. **Update status** in the per-spec index → `"in-progress"` and commit only that file
6. **Implement** — apply the blueprint blocks as written
7. **Verify** — run the Validation Command with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the two files this task lists
9. **Close the task** with `parrot sdd task close TASK-7005 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7005
- Feature: scripts-issue-closure-fixes
- Implementation SHA: d1ad1c97522db306e0646b9fad41d5e555bd3535
- Closed at (UTC): 2027-01-02T12:10:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 94s · Tokens: n/a |
