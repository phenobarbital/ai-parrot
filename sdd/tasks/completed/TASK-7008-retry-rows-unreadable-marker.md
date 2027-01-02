# TASK-7008: Mark unreadable retry rows and drop the second store scan from the retry action

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7005, TASK-7007
**Assigned-to**: unassigned
**Discovered-from**: `issue:d84b6078a126`

---

## Context

Implements spec §3 Module 5 and completes the helper cleanup of the issue above (TASK-7006 did the store-side part:
one operation enumerator, `repository_id` in `_prepare`, UTF-8 in `_git`).

`issue_closure.retry_report` already returns an error row for every operation record the store scan could not read.
`close_resolved_issues._retry_action` does not trust those rows: after `retry_report` it scans the store a second
time, rebuilds the same rows, and imports the private helper `_unreadable_operation_id` to do it. It needs the second
scan only to know which error rows are *unreadable records* (exit 3) without parsing their text.

The fix gives those rows a marker, `error_code: "unreadable_record"`, and makes `retry_report` list every unreadable
`operations/` entry, including one whose file name holds no operation ID (today only the CLI's second scan lists
those, keyed by the store path such as `operations/corrupt`). The retry action then derives its exit from the rows.

---

## Scope

**Ladder**: R7 · reuses `retry_report` (`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:680`) · est. 12 LOC

- Add the constant `UNREADABLE_RECORD` and the exception class `_UnreadableRecord(ValueError)` to `issue_closure.py`.
- In `_retry_pass`, key every unreadable `operations/` entry by its operation ID, or by its store path when the name
  holds none, and record it as `_UnreadableRecord`.
- In `retry_report`, add `error_code: UNREADABLE_RECORD` to the rows of `_UnreadableRecord` failures.
- In `_retry_action`, remove the second scan and the `_unreadable_operation_id` import; use the marker.
- Extend one existing test and append one new test.

**NOT in scope**: the `--dry-run` branch of `_retry_action` (it keeps its own scan: it must not run
`retry_report`); the aggregate exit expression (TASK-7005 already changed it — keep it); `_unreadable_operation_id`
itself (still used by `_retry_pass`); `issue_claims.py`; the wiki page (TASK-7009).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | MODIFY | Constant, exception class, `_retry_pass`, `retry_report` |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `_retry_action` reads the marker; no second scan |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | Two assertions in `test_retry_report_has_one_row_per_operation` |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | Append `test_retry_exit_reads_the_unreadable_marker_not_the_error_text` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`. TASK-7003, TASK-7004, TASK-7005 and TASK-7007 changed these
files before this task runs, so locate every anchor by its text.

### Verified Imports
```python
# already at the top of packages/ai-parrot/tests/sdd/test_close_resolved_issues.py — no new import is needed
from parrot.sdd.scripts.close_resolved_issues import (..., main)  # verified: test_close_resolved_issues.py:15-23
from parrot.sdd.scripts import close_resolved_issues as closeout_cli  # verified: test_close_resolved_issues.py:26
from parrot.sdd.scripts import issue_claims, issue_closure  # verified: test_close_resolved_issues.py:27
# already at the top of packages/ai-parrot/tests/sdd/test_issue_closure.py
from parrot.sdd.scripts import close_resolved_issues, issue_claims, issue_closure  # verified: test_issue_closure.py:27
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
_FETCH_TIMEOUT = 300  # line 57
def _storage(root: Path) -> tuple[Path, Path, ClosureStore]:  # line 83
def _unreadable_operation_id(entry: str) -> str | None:  # line 637 — ID from "operations/<id>" or "operations/.<id>.staging", else None
async def _retry_pass(*, repo_root: Path, operation_id: str | None = None) -> tuple[list[ClosureReceipt], list[tuple[str, Exception]]]:  # line 643
#   lines 651-655 today:
#       unreadable = {
#           unreadable_id: reason
#           for entry, reason in snapshot.unreadable.items()
#           if (unreadable_id := _unreadable_operation_id(entry)) is not None
#       }
#   line 662:        pending.extend(sorted(set(unreadable) - set(pending)))
#   line 667:            failures.append((pending_id, ValueError(unreadable[pending_id])))
async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:  # line 680
#   line 686:    rows = [receipt.model_dump(mode="json") for receipt in receipts]
#   line 687:    rows.extend({"operation_id": failed_id, "phase": "error", "error": str(error)} for failed_id, error in failures)
#   line 688:    return sorted(rows, key=lambda row: str(row["operation_id"]))
async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:  # line 691 — unchanged
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
_PENDING_PHASES = {"prepared", "pending_merge", "confirmed", "applied", "pending_delivery"}  # line 44
def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]:  # line 779
async def _scan_for_cli(store: ClosureStore) -> ClosureScan:  # line 849 — still used by the dry-run branch
async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:  # line 921, body to line 957
# packages/ai-parrot/tests/sdd/test_issue_closure.py
#   TestClosureCoordinator.test_retry_report_has_one_row_per_operation  # line 382; its last line (409) is
#           assert by_id[corrupt_id]["phase"] == "error"
# packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
#   test_audit_and_status_report_unreadable_entries_without_claims  # line 545 — already expects retry to exit 3 with
#   one "error" row for the entry "operations/corrupt"; it must keep passing unchanged
```

### Does NOT Exist
- ~~`UNREADABLE_RECORD`~~, ~~`_UnreadableRecord`~~ — this task creates them in `issue_closure.py`
- ~~a third return value of `_retry_pass`~~ — it keeps returning `(receipts, failures)`
- ~~`row["unreadable"]`~~ — the marker is `row["error_code"] == "unreadable_record"`
- ~~`ClosureScan.operations_unreadable`~~ — filter `snapshot.unreadable` on the prefix `operations/`
- ~~`close_resolved_issues._unreadable_operation_id`~~ — after this task the CLI module does not import it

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
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_retry_pass",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#retry_report",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_unreadable_operation_id",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_retry_action"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Rows of ordinary failures keep exactly three keys (`operation_id`, `phase`, `error`). TASK-7004's test compares such
  a row with `==`; adding the marker to it would break that test.
- Keep the `except (...)` tuple of `_retry_pass` exactly as TASK-7004 left it (it includes `sqlite3.Error`).
- Keep the line `code = 3 if 3 in codes else 4 if 4 in codes else 2 if 2 in codes else 0` exactly as TASK-7005 left it.
- `_UnreadableRecord` subclasses `ValueError`, so `retry_closures` and its callers see the same exception family.
- Accepted difference (spec §7): a full pass (`operation_id=None`) of `retry_closures` now also fails for an
  unreadable `operations/` entry whose name holds no operation ID.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and the class in `issue_closure.py` — *why*: both functions below use them.
2. Change the `unreadable` mapping and the failure type in `_retry_pass` — *why*: every unreadable operations entry gets a row, with a recognisable type.
3. Build the rows with the marker in `retry_report` and extend its docstring — *why*: the CLI needs the marker.
4. Rewrite the non-dry-run part of `_retry_action` — *why*: the rows now carry everything the second scan provided.
5. Edit and add the tests, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '_FETCH_TIMEOUT = 300' issue_closure.py)
# AFTER — insert below `_FETCH_TIMEOUT = 300` (verified: issue_closure.py:57)
#: ``error_code`` of a retry row whose record the store scan could not read.
UNREADABLE_RECORD = "unreadable_record"
```
```python
# occurrences: 1 (verified: grep -cF 'def _unreadable_operation_id(entry: str) -> str | None:' issue_closure.py)
# BEFORE — insert above `def _unreadable_operation_id(entry: str) -> str | None:` (verified: issue_closure.py:637),
# followed by two blank lines
class _UnreadableRecord(ValueError):
    """A closure record that the store scan could not read."""
```
```python
# occurrences: 1 (verified: grep -cF '        if (unreadable_id := _unreadable_operation_id(entry)) is not None' issue_closure.py)
# REPLACE the five lines of the `unreadable = {...}` mapping in _retry_pass (verified: issue_closure.py:651-655) with
    # An entry whose name holds no operation ID keeps its store path as the key.
    unreadable = {
        _unreadable_operation_id(entry) or entry: reason
        for entry, reason in snapshot.unreadable.items()
        if entry.startswith("operations/")
    }
```
```python
# occurrences: 1 (verified: grep -cF '            failures.append((pending_id, ValueError(unreadable[pending_id])))' issue_closure.py)
# REPLACE the line `            failures.append((pending_id, ValueError(unreadable[pending_id])))` (verified: issue_closure.py:667) with
            failures.append((pending_id, _UnreadableRecord(unreadable[pending_id])))
```
```python
# occurrences: 1 (verified: grep -cF '    rows.extend({"operation_id": failed_id, "phase": "error", "error": str(error)} for failed_id, error in failures)' issue_closure.py)
# REPLACE that line in retry_report (verified: issue_closure.py:687) with
    for failed_id, error in failures:
        row: dict[str, object] = {"operation_id": failed_id, "phase": "error", "error": str(error)}
        if isinstance(error, _UnreadableRecord):
            row["error_code"] = UNREADABLE_RECORD
        rows.append(row)
```
```python
# In the docstring of retry_report, AFTER the line
#     A row holds the receipt fields, or ``operation_id``, ``phase`` ``"error"`` and ``error`` for a failure.
# (occurrences: 1, verified: issue_closure.py:683) add
    The row of a record the store could not read also has ``error_code`` ``"unreadable_record"``; when its
    name holds no operation ID, ``operation_id`` is its path inside the closure store.
```
**Why this shape**: `pending.extend(sorted(set(unreadable) - set(pending)))` (unchanged) now also appends the
path-keyed entries, so a full pass lists them. With `--operation <id>` only that ID is looked up, as before.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    from parrot.sdd.scripts.issue_closure import _storage, _unreadable_operation_id, retry_report' close_resolved_issues.py)
# REPLACE the whole function _retry_action (verified: close_resolved_issues.py:921-957) with
async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:
    """Report every result and keep unreadable operations visible beside healthy ones."""
    from parrot.sdd.scripts.issue_closure import UNREADABLE_RECORD, _storage, retry_report

    _, directory, store = await asyncio.to_thread(_storage, root)
    if args.dry_run:
        scan = await _scan_for_cli(store)
        ids = sorted(scan.operations)
        if args.operation and (directory / "closure").is_dir():
            ids = [args.operation]
        return {"action": "retry", "status": "would-retry", "operations": ids, "unreadable": scan.unreadable}, 0

    rows = await retry_report(repo_root=root, operation_id=args.operation)
    codes = set()
    for row in rows:
        # The scan marks an unreadable record; its error text never decides the exit.
        if row.get("error_code") == UNREADABLE_RECORD or row["phase"] == "blocked":
            codes.add(3)
        elif row["phase"] == "error":
            codes.add(_exception_report("retry", ValueError(str(row["error"])))[1])
        else:
            codes.add(4 if row["phase"] in _PENDING_PHASES else 0)
    code = 3 if 3 in codes else 4 if 4 in codes else 2 if 2 in codes else 0
    status = {0: "complete", 2: "invalid", 3: "conflict", 4: "pending"}[code]
    return {"action": "retry", "status": status, "receipts": rows}, code
```
**Why**: The dry-run branch and the last three lines are unchanged. The block between them loses the second
`_scan_for_cli` call, the `unreadable` and `by_operation` dictionaries and the private import.

### `packages/ai-parrot/tests/sdd/test_issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        assert by_id[corrupt_id]["phase"] == "error"' test_issue_closure.py)
# AFTER — insert below `        assert by_id[corrupt_id]["phase"] == "error"` (verified: test_issue_closure.py:409)
        assert by_id[corrupt_id]["error_code"] == issue_closure.UNREADABLE_RECORD
        assert "error_code" not in by_id[first.operation_id]
```

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (MODIFY) — append at the end of the file
```python
def test_retry_exit_reads_the_unreadable_marker_not_the_error_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:d84b6078a126: the retry action trusts the row marker and never scans the store again."""
    rows = [
        {"operation_id": "a" * 64, "phase": "error", "error": "bad manifest", "error_code": "unreadable_record"},
        {"operation_id": "f" * 64, "phase": "complete"},
    ]

    async def fake_retry(**_: object) -> list[dict[str, str]]:
        return rows

    async def no_scan(_store: object) -> None:
        raise AssertionError("the retry action must not scan the store again")

    monkeypatch.setattr(issue_closure, "retry_report", fake_retry)
    monkeypatch.setattr(closeout_cli, "_scan_for_cli", no_scan)
    assert main(["--action", "retry", "--root", str(tmp_path)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "conflict" and report["receipts"] == rows
```
**Why**: The new test fails on today's code (the second scan raises the `AssertionError`). The text `bad manifest`
alone would map to exit 2; exit 3 proves the marker decides.

### FILL IN checklist
- [ ] None. Every block is complete.

---

## Acceptance Criteria

Covers: AC9, AC11

- [ ] The row of a corrupt operation record in `retry_report` has `error_code == "unreadable_record"`; the row of an operation whose confirmation failed has no `error_code` key
- [ ] `_retry_action` calls `_scan_for_cli` only under `--dry-run`, and `close_resolved_issues.py` no longer contains the name `_unreadable_operation_id`
- [ ] `test_audit_and_status_report_unreadable_entries_without_claims` passes unchanged (retry exits 3 with one error row for `operations/corrupt`)
- [ ] `ruff check` passes on both source files
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` is not modified

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_claims.py -q`

---

## Test Specification

The two added assertions and the new test in the blueprint are the test set of this task. `test_issue_claims.py`
runs because `release_claim` calls `retry_closures`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7005 and TASK-7007 must be `"done"` in `sdd/tasks/index/scripts-issue-closure-fixes.json`
4. **Verify the Codebase Contract** — confirm each anchor line with `grep -nF` before editing; if a count is not 1,
   stop and report the drift
5. **Update status** in the per-spec index → `"in-progress"` and commit only that file
6. **Implement** — apply the blueprint blocks as written
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the four files this task lists
9. **Close the task** with `parrot sdd task close TASK-7008 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7008
- Feature: scripts-issue-closure-fixes
- Implementation SHA: 7a409dd21e4c20eff5fec1dfdf115fb4351be1ee
- Closed at (UTC): 2027-01-02T12:17:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 211s · Tokens: n/a |
