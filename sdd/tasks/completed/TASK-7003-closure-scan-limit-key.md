# TASK-7003: Report a spent claim entry limit under a key quarantine refuses

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:db7511edc024`

---

## Context

Implements spec §3 Module 1. `ClosureStore._scan` gives all claim directories one shared budget of
`_ENUMERATION_LIMIT` entries. When the budget is spent, `_entries(directory, remaining)` raises
`ValueError("closure enumeration exceeds entry limit: ...")` for the next directory, and the scan reports that
healthy directory as unreadable under `claims/<id>`. `quarantine` accepts any key in `unreadable`, so it would
move a directory of valid claim bindings. The fix reports the condition under one key that is not a path,
`limit:claims`, stops reading claim directories, and makes `quarantine` refuse that key.

---

## Scope

**Ladder**: R7 · reuses `_entries` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:128`) · est. 15 LOC

- Add the constant `CLAIMS_LIMIT_ENTRY` and the exception class `_EntryLimitExceeded(ValueError)` to `closure_store.py`.
- Make `_entries` raise `_EntryLimitExceeded` with the message it has today.
- In the claim loop of `ClosureStore._scan`, catch `_EntryLimitExceeded` before the generic handler: record
  `unreadable[CLAIMS_LIMIT_ENTRY]` and `break`.
- Make `ClosureStore._quarantine` refuse `CLAIMS_LIMIT_ENTRY` as its first statement.
- Make the `quarantine` dry run in `close_resolved_issues._dispatch_action` refuse `CLAIMS_LIMIT_ENTRY`.
- Add the two tests below.

**NOT in scope**: `ClosureStore._bindings` (it also shares a budget, but it raises and nothing quarantines from it);
the operations walk at the top of `_scan`; `ClosureScan` (keeps its two fields); `issue_claims.py`; the wiki page
(TASK-7009); the retry exit (TASK-7005).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | MODIFY | Constant, exception class, `_entries`, `_scan`, `_quarantine` |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Import the constant; refuse it in the quarantine dry run |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | MODIFY | Append `test_scan_limit_is_reported_under_a_key_quarantine_refuses` |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | Import `closure_store`; append `test_quarantine_refuses_the_claim_limit_key` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`.

### Verified Imports
```python
# already at the top of packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py
from parrot.knowledge.wiki.ledger import closure_store as storage  # verified: test_closure_store.py:15
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore  # verified: test_closure_store.py:16
# already at the top of packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: test_close_resolved_issues.py:25
from parrot.sdd.scripts import close_resolved_issues as closeout_cli  # verified: test_close_resolved_issues.py:26
from parrot.sdd.scripts import issue_claims, issue_closure  # verified: test_close_resolved_issues.py:27
# new import for test_close_resolved_issues.py (the module exists; import verified by running it)
from parrot.knowledge.wiki.ledger import closure_store
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
_ENUMERATION_LIMIT = 10_000  # line 35
_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"  # line 38
@dataclass(frozen=True)
class ClosureScan:  # line 57 — fields: operations, unreadable (dict[str, str])
def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:  # line 128
class ClosureStore:  # line 310
    def _scan(self) -> ClosureScan:  # line 518; claim loop starts at line 552
    async def scan(self) -> ClosureScan:  # line 582
    def _quarantine(self, entry: str, reason: str) -> Path:  # line 586
    async def quarantine(self, entry: str, *, reason: str) -> Path:  # line 611
    def _claim_path(self, issue_id: str, revision: str) -> Path:  # line 697
    async def bind_claim(self, binding: ClaimBinding, *, expected_binding_hash: str | None) -> None:  # line 766
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
from parrot.knowledge.wiki.ledger.closure_store import (ClosureScan, ClosureStore, _git, commit_id, repository_id, tree_entry)  # lines 22-29
def main(argv: list[str] | None = None) -> int:  # line 1169
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
def _storage(root: Path) -> tuple[Path, Path, ClosureStore]:  # line 83 — returns (shared root, ledger dir, store)
# packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py — helpers the new test reuses
_ISSUE = "issue:0123456789ab"  # line 19
_REVISION = "abcdef012345"  # line 20
def _repo(tmp_path: Path) -> tuple[Path, Path, str]:  # line 29 — (repo, worktree, base)
def _intent(repo: Path, worktree: Path, base: str) -> ClosureIntent:  # line 47
def _binding(intent: ClosureIntent) -> ClaimBinding:  # line 112
```

### Does NOT Exist
- ~~`CLAIMS_LIMIT_ENTRY`~~, ~~`_EntryLimitExceeded`~~ — this task creates them in `closure_store.py`
- ~~`ClosureScan.truncated`~~ / any third `ClosureScan` field — do not add one
- ~~`ClosureStore.quarantinable()`~~ — no predicate method; the refusals are inline
- ~~`closure_store.CLAIMS_LIMIT`~~ — the only limit constant is `_ENUMERATION_LIMIT`
- ~~`mocker`~~ fixture — use `monkeypatch`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#_entries",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._scan",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._quarantine",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_dispatch_action"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The refusal text in `_quarantine` must map to exit 2 in `_exception_report`: do not use the words `conflict`,
  `stale`, `ambiguous`, `pending`, `lock`, `retry`, `incomplete`, `network` or `transient` in it.
- `_EntryLimitExceeded` subclasses `ValueError`, so `_bindings`, `_pending` and every other caller of `_entries`
  behave as before.
- Catch `_EntryLimitExceeded` **before** `except (OSError, ValueError)` in the claim loop; Python uses the first
  matching handler.
- Do not change the `FileNotFoundError` handler or the per-binding loop below it.

### References in Codebase
- `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py:168` — `test_quarantine_moves_only_unreadable_entries`, the pattern for quarantine tests
- `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py:545` — `test_audit_and_status_report_unreadable_entries_without_claims`, the pattern for CLI storage tests

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and the exception class in `closure_store.py` — *why*: both later edits need them.
2. Change the `raise` in `_entries` — *why*: the scan must tell a spent budget from a symlink or a bad name.
3. Add the handler in `_scan` — *why*: this is the fix of the false "unreadable" report.
4. Add the guard in `_quarantine` — *why*: the key is not a path; without the guard the method would build a path from it.
5. Add the import and the dry-run guard in `close_resolved_issues.py` — *why*: the dry run checks only membership in `unreadable`, and the key is a member.
6. Append the two tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"' closure_store.py)
# AFTER — insert below `_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"` (verified: closure_store.py:38)
#: Scan key for claim bindings left unread once the shared entry limit is spent. Not a path: never quarantined.
CLAIMS_LIMIT_ENTRY = "limit:claims"


class _EntryLimitExceeded(ValueError):
    """A directory holds more entries than the caller may enumerate."""
```
```python
# occurrences: 1 (verified: grep -cF '        raise ValueError(f"closure enumeration exceeds entry limit: {path}")' closure_store.py)
# REPLACE the line `        raise ValueError(f"closure enumeration exceeds entry limit: {path}")` (verified: closure_store.py:137) with
        raise _EntryLimitExceeded(f"closure enumeration exceeds entry limit: {path}")
```
```python
# occurrences: 1 (verified: grep -cF '                entries = _entries(directory, remaining)' closure_store.py)
# In ClosureStore._scan (verified: closure_store.py:557-563) the try block reads today:
#                 entries = _entries(directory, remaining)
#                 remaining -= len(entries)
#             except FileNotFoundError:
#                 continue
#             except (OSError, ValueError) as exc:
#                 report(directory, exc)
#                 continue
# INSERT the new handler between `except FileNotFoundError: continue` and `except (OSError, ValueError) as exc:`
            except _EntryLimitExceeded:
                # The budget is shared: this directory and the ones after it are unread, not unreadable.
                unreadable[CLAIMS_LIMIT_ENTRY] = "claim bindings exceed the enumeration limit; the rest were not read"
                break
```
```python
# occurrences: 1 (verified: grep -cF '        if not isinstance(entry, str) or entry not in self._scan().unreadable:' closure_store.py)
# BEFORE — insert above `        if not isinstance(entry, str) or entry not in self._scan().unreadable:` (verified: closure_store.py:588)
        if entry == CLAIMS_LIMIT_ENTRY:
            raise ValueError("the claim enumeration limit is not a closure entry and cannot be quarantined")
```
**Why**: The scan keeps failing closed (`status` and `audit-claims` exit 4 for any `unreadable` key) while no
healthy directory is named. The guard runs before `_scan()` so nothing is locked, created or moved.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    ClosureScan,' close_resolved_issues.py)
# BEFORE — insert above `    ClosureScan,` inside the closure_store import (verified: close_resolved_issues.py:23)
    CLAIMS_LIMIT_ENTRY,
```
```python
# occurrences: 1 (verified: grep -cF '            if args.entry not in asyncio.run(store.scan()).unreadable:' close_resolved_issues.py)
# REPLACE the line `            if args.entry not in asyncio.run(store.scan()).unreadable:` (verified: close_resolved_issues.py:1036) with
            if args.entry == CLAIMS_LIMIT_ENTRY or args.entry not in asyncio.run(store.scan()).unreadable:
```
**Why**: The next line already returns `_invalid_cli_report(action, "unknown or readable closure entry")` (exit 2);
the dry run must give the same answer as the real run.

### `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` (MODIFY) — append at the end of the file
```python
@pytest.mark.asyncio
async def test_scan_limit_is_reported_under_a_key_quarantine_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue:db7511edc024: a spent entry budget never marks a healthy claim directory unreadable."""
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    first = _binding(_intent(repo, worktree, base))
    second = first.model_copy(update={"issue_id": "issue:ba9876543210"})
    for binding in (first, second):
        await store.bind_claim(binding, expected_binding_hash=None)
    paths = [store._claim_path(binding.issue_id, _REVISION) for binding in (first, second)]
    assert not (await store.scan()).unreadable
    monkeypatch.setattr(storage, "_ENUMERATION_LIMIT", 1)
    scan = await store.scan()
    assert set(scan.unreadable) == {storage.CLAIMS_LIMIT_ENTRY}
    for entry in (storage.CLAIMS_LIMIT_ENTRY, "claims/ba9876543210", "claims/0123456789ab"):
        with pytest.raises(ValueError):
            await store.quarantine(entry, reason="repair")
    assert all(path.is_file() for path in paths)
    assert not (tmp_path / "ledger" / "closure" / "quarantine").exists()
```

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.knowledge.wiki.ledger.service import LedgerService' test_close_resolved_issues.py)
# BEFORE — insert above `from parrot.knowledge.wiki.ledger.service import LedgerService` (verified: test_close_resolved_issues.py:25)
from parrot.knowledge.wiki.ledger import closure_store
```
```python
# append at the end of the file
def test_quarantine_refuses_the_claim_limit_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:db7511edc024: the entry-limit key is reported but can never be quarantined."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    _, ledger_dir, _ = issue_closure._storage(tmp_path)
    limited = closure_store.ClosureScan(operations={}, unreadable={closure_store.CLAIMS_LIMIT_ENTRY: "limit spent"})
    monkeypatch.setattr(closure_store.ClosureStore, "_scan", lambda self: limited)
    command = ["--action", "quarantine", "--root", str(tmp_path), "--reason", "broken record"]
    command += ["--entry", closure_store.CLAIMS_LIMIT_ENTRY]
    for extra in (["--dry-run"], []):
        assert main([*command, *extra]) == 2
        assert json.loads(capsys.readouterr().out)["status"] == "invalid"
    assert main(["--action", "status", "--root", str(tmp_path)]) == 4
    assert closure_store.CLAIMS_LIMIT_ENTRY in json.loads(capsys.readouterr().out)["unreadable"]
    assert not (ledger_dir / "closure" / "quarantine").exists()
```
**Why**: The first test fails on today's code (the second directory is reported as `claims/ba9876543210`). The
second proves the CLI refuses the key in both modes while `status` still shows it.

### FILL IN checklist
- [ ] None. Every block is complete; do not redesign the key name, the message or the handler order.

---

## Acceptance Criteria

Covers: AC1, AC2, AC11

- [ ] With `_ENUMERATION_LIMIT` lowered to 1 and two healthy claim directories, `scan().unreadable` has exactly the key `limit:claims`
- [ ] `quarantine` raises `ValueError` for `limit:claims` and for both healthy claim directories; both binding files remain and no `quarantine/` directory is created
- [ ] `--action quarantine --entry limit:claims` exits 2 with status `invalid`, with and without `--dry-run`
- [ ] `ruff check` passes on the two source files
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` is not modified

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`

---

## Test Specification

The two test functions in the blueprint are the complete test set of this task. Existing tests in both files must
keep passing unchanged.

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
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the four files this task lists
9. **Close the task** with `parrot sdd task close TASK-7003 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7003
- Feature: scripts-issue-closure-fixes
- Implementation SHA: 189e2d5b8c448b11c95860fe72783a3e6b742a13
- Closed at (UTC): 2027-01-02T12:03:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 167s · Tokens: n/a |
