# TASK-7004: Keep the other retry rows when one operation raises a sqlite error

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:f7691ad40028`

---

## Context

Implements spec §3 Module 2. `issue_closure._retry_pass` confirms each pending closure operation and turns a
failure into a row, so one bad operation does not hide the others. It catches `OSError`, `RuntimeError`,
`ValueError` and `subprocess.SubprocessError`. `sqlite3.Error` derives from none of them, so a database error from
the ledger (for example `sqlite3.OperationalError("disk I/O error")`) escapes, and the caller gets no row at all.

---

## Scope

**Ladder**: R6 · reuses `_retry_pass` (`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:643`) · est. 2 LOC

- Import `sqlite3` in `issue_closure.py`.
- Add `sqlite3.Error` to the `except` tuple around `confirm_closure` in `_retry_pass`.
- Add the regression test below.

**NOT in scope**: `confirm_closure` and `_confirm` (their own handlers stay as they are); `retry_report` row shape
(TASK-7008); the CLI exit mapping in `close_resolved_issues.py` (TASK-7005); `issue_claims.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | MODIFY | `import sqlite3`; one more exception type in `_retry_pass` |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | `import sqlite3`; append `test_retry_pass_survives_a_sqlite_error` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`.

### Verified Imports
```python
import sqlite3  # standard library; not yet imported in issue_closure.py or test_issue_closure.py
# already at the top of packages/ai-parrot/tests/sdd/test_issue_closure.py
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureIntent, ClosureReceipt, ClosureValidation, GuardedMutationResult  # verified: test_issue_closure.py:18
from parrot.sdd.scripts import close_resolved_issues, issue_claims, issue_closure  # verified: test_issue_closure.py:27
from parrot.sdd.scripts.issue_closure import _prove, confirm_closure, prepare_closure, retry_closures, retry_report, supersede_closure  # verified: test_issue_closure.py:29
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
import subprocess  # line 10 — `import re` is line 9
async def confirm_closure(*, repo_root: Path, operation_id: str, pr_number: int | None = None) -> ClosureReceipt:  # line 456
async def _retry_pass(*, repo_root: Path, operation_id: str | None = None) -> tuple[list[ClosureReceipt], list[tuple[str, Exception]]]:  # line 643
#   line 673:            receipts.append(await confirm_closure(repo_root=root, operation_id=pending_id))
#   line 674:        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:  # line 680
#   a failure row is exactly {"operation_id": <id>, "phase": "error", "error": str(exc)}
async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:  # line 691 — raises the first failure
# packages/ai-parrot/tests/sdd/test_issue_closure.py — helpers the new test reuses
class _Case:  # line 120 — fields repo, worktree, service, issue, index_path; method `async def prepare(self) -> ClosureReceipt` (line 139)
async def _case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, inline: bool = False, bound_to: str | None = "FEAT-900", claimed: bool = True) -> _Case:  # line 173
# pattern to copy: TestClosureCoordinator.test_retry_report_has_one_row_per_operation  # line 382
```

### Does NOT Exist
- ~~`sqlite3` import in `issue_closure.py`~~ — this task adds it
- ~~`aiosqlite.Error` handling~~ — not used by this module; catch `sqlite3.Error` only
- ~~`WikiStoreError`~~ — the only store exception imported here is `WikiStoreBusy` (`issue_closure.py:39`)
- ~~`_Case.retry()`~~ — call `retry_report(repo_root=case.repo)` directly

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_retry_pass"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Change only the `except` tuple at line 674. The `_LOGGER.warning(...)` and `failures.append(...)` lines under it stay.
- `retry_closures` re-raises the first failure. It will now raise `sqlite3.OperationalError` for such an operation;
  the CLI `main` already catches `sqlite3.Error` (`close_resolved_issues.py:1207`). Do not wrap the exception.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import sqlite3` to `issue_closure.py` — *why*: the handler names the type.
2. Extend the `except` tuple — *why*: this is the fix.
3. Add `import sqlite3` and the test to `test_issue_closure.py`, then run the Validation Command.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF 'import subprocess' issue_closure.py)
# BEFORE — insert above `import subprocess` (verified: issue_closure.py:10)
import sqlite3
```
```python
# occurrences: 1 (verified: grep -cF '        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:' issue_closure.py)
# REPLACE the line `        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:` (verified: issue_closure.py:674) with
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
```
**Why**: One more type in the existing handler gives the failing operation its row and lets the loop continue.

### `packages/ai-parrot/tests/sdd/test_issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF 'import subprocess' test_issue_closure.py)
# BEFORE — insert above `import subprocess` (verified: test_issue_closure.py:8)
import sqlite3
```
```python
# append at the end of the file
@pytest.mark.asyncio
async def test_retry_pass_survives_a_sqlite_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:f7691ad40028: a database error on one operation leaves the other rows in the report."""
    case = await _case(tmp_path, monkeypatch)
    first = await case.prepare()
    index = json.loads(case.index_path.read_text(encoding="utf-8"))
    index["issue_resolutions"][case.issue]["reason"] = "A distinct retry operation"
    case.index_path.write_text(json.dumps(index), encoding="utf-8")
    second = await case.prepare()
    original_confirm = issue_closure.confirm_closure

    async def fail_one(*, operation_id: str, **kwargs: object) -> ClosureReceipt:
        """Raise a database error for the first operation only."""
        if operation_id == first.operation_id:
            raise sqlite3.OperationalError("disk I/O error")
        return await original_confirm(operation_id=operation_id, **kwargs)

    monkeypatch.setattr(issue_closure, "confirm_closure", fail_one)
    rows = {row["operation_id"]: row for row in await retry_report(repo_root=case.repo)}
    assert rows[first.operation_id] == {"operation_id": first.operation_id, "phase": "error", "error": "disk I/O error"}
    assert rows[second.operation_id]["phase"] == "pending_merge"
    with pytest.raises(sqlite3.OperationalError):
        await retry_closures(repo_root=case.repo)
```
**Why**: The test fails on today's code with an uncaught `sqlite3.OperationalError` from `retry_report`.

### FILL IN checklist
- [ ] None. Every block is complete.

---

## Acceptance Criteria

Covers: AC3

- [ ] `retry_report` returns an error row for the operation whose confirmation raised `sqlite3.OperationalError`, and the row of the other operation
- [ ] `retry_closures` still raises the original exception
- [ ] `ruff check packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

---

## Test Specification

The test function in the blueprint is the complete test set of this task. Existing tests must keep passing unchanged.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — confirm each anchor line with `grep -nF` before editing; if a count is not 1,
   stop and report the drift
5. **Update status** in `sdd/tasks/index/scripts-issue-closure-fixes.json` → `"in-progress"` and commit only that file
6. **Implement** — apply the blueprint blocks as written
7. **Verify** — run the Validation Command with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the two files this task lists
9. **Close the task** with `parrot sdd task close TASK-7004 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7004
- Feature: scripts-issue-closure-fixes
- Implementation SHA: de12b0e11db1f3dada0b818c5631a7c484dcbf32
- Closed at (UTC): 2027-01-02T12:03:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 201s · Tokens: n/a |
