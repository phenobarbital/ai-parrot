# TASK-7006: One operation enumerator, one repository helper and UTF-8 Git decoding in the closure store

**Feature**: FEAT-1109 — Ledger Issue Closure Fixes
**Spec**: `sdd/specs/scripts-issue-closure-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7003
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 4: the store-side half of the helper cleanup that FEAT-1101 left open (the ledger issue
for the whole cleanup is cited by TASK-7008, which finishes it). Three things in
`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py`:

1. `ClosureStore._pending` and `ClosureStore._scan` each walk `operations/` with their own copy of the staging and
   name checks. They must share one walk. `pending()` keeps its FEAT-1101 contract: it **raises** on a malformed entry.
2. `ClosureStore._prepare` repeats the body of `repository_id()` inline.
3. `_git` runs `subprocess.run(..., text=True, errors="surrogateescape")` without `encoding`, so output is decoded
   with the locale encoding. The CLI copy that FEAT-1101 removed decoded UTF-8.

This is a refactor: no result of `scan()`, `pending()` or `prepare()` changes for a healthy store.

---

## Scope

**Ladder**: R7 · reuses `repository_id` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:193`) · est. 10 LOC

- Extract the operations walk of `_scan` into a private method `ClosureStore._scan_operations`.
- Rebuild `_scan` and `_pending` on it.
- Call `repository_id(repo_root)` in `_prepare`.
- Pass `encoding="utf-8"` in `_git`.
- Add the two tests below.

**NOT in scope**: the claim loop of `_scan` (TASK-7003 owns it — keep its lines exactly as you find them);
`_bindings`; `_quarantine`; `ClosureScan`; any file outside the two listed; `issue_claims.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | MODIFY | `_git`, `_prepare`, new `_scan_operations`, `_scan`, `_pending` |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | MODIFY | `import re`; append two tests |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`. TASK-7003 adds about 12 lines above them, so locate every
anchor by its text.

### Verified Imports
```python
# already at the top of closure_store.py — no new import is needed there
import re  # line 10
import stat  # line 11
import subprocess  # line 12
from pathlib import Path  # line 18
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureIntent, ClosureReceipt  # line 25
# already at the top of packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py
import asyncio  # line 5
import multiprocessing  # line 8
import subprocess  # line 9
from parrot.knowledge.wiki.ledger import closure_store as storage  # line 15
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore  # line 16
# new import for the test file
import re
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
def _check_path(path: Path) -> Path:  # line 86
def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:  # line 128 — sorted; [] when the directory is missing
def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None, timeout: float = 15) -> str:  # line 167
#   lines 181-190: return subprocess.run([...], capture_output=True, check=True, input=input_text, text=True,
#                                        errors="surrogateescape", timeout=timeout, env=env).stdout
def repository_id(root: Path) -> Path:  # line 193 — Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")).resolve(strict=True)
class ClosureStore:  # line 310
    def _operation_dir(self, operation_id: str) -> Path:  # line 330 — ValueError("invalid closure operation ID") for a bad name
    def _prepare(self, intent: ClosureIntent, repo_root: Path) -> ClosureIntent:  # line 434
    #   line 443:        repo_root = repo_root.resolve(strict=True)
    #   line 444:        repository = Path(_git(repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
    #   line 445:        repository = repository.resolve(strict=True)
    async def prepare(self, intent: ClosureIntent, *, repo_root: Path) -> ClosureIntent:  # line 481
    def _load_visible(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:  # line 498
    def _scan(self) -> ClosureScan:  # line 518 — operations walk: lines 526-550; claim loop from line 552
    async def scan(self) -> ClosureScan:  # line 582
    def _pending(self) -> list[str]:  # line 615 — body runs to line 639
    async def pending(self) -> list[str]:  # line 641
# packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py — helpers the new tests reuse
def _repo(tmp_path: Path) -> tuple[Path, Path, str]:  # line 29 — (repo, worktree, base)
def _intent(repo: Path, worktree: Path, base: str) -> ClosureIntent:  # line 47
```

### Does NOT Exist
- ~~`ClosureStore._scan_operations`~~ — this task creates it
- ~~`ClosureStore._operation_ids`~~, ~~`ClosureStore._walk`~~ — do not add other helpers
- ~~`ClosureStore.pending()` returning a `ClosureScan`~~ — it returns `list[str]` and raises on a malformed entry
- ~~`locale.getpreferredencoding` calls~~ — pass the literal `encoding="utf-8"`
- ~~`repository_id(root, strict=...)`~~ — it takes one argument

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
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#_git",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#repository_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._prepare",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._scan",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._pending"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The body of the operations walk moves **unchanged** into `_scan_operations`; only its `report` helper stores the
  exception object by path instead of text by relative path.
- `_scan` must produce the same `unreadable` keys and texts as before: `path.relative_to(self._root).as_posix()`
  and `str(exc)`.
- `_pending` raises the stored exception of the lowest path (`min(failures)`), unchanged in type and message.
- Every existing test in `test_closure_store.py` and `packages/ai-parrot/tests/sdd/test_issue_closure.py` passes
  without edits. If one fails, the refactor changed behaviour: fix the code, never the existing test.
- Accepted difference (spec §7): a record that loses a file while it is read used to raise `FileNotFoundError` from
  `pending()`; through the shared walk it raises `ValueError("closure record is incomplete")`, or is skipped when
  the entry is gone.

---

## Implementation Blueprint

### Steps (in order)
1. Add `encoding="utf-8"` in `_git` — *why*: same decoding on every host.
2. Replace the two inline lines in `_prepare` — *why*: one helper names the repository.
3. Turn the head of `_scan` into `_scan_operations` and give `_scan` a new head — *why*: one walk over `operations/`.
4. Replace the body of `_pending` — *why*: it reuses the walk and keeps raising.
5. Add `import re` and the two tests, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        errors="surrogateescape",' closure_store.py)
# BEFORE — insert above `        errors="surrogateescape",` inside _git (verified: closure_store.py:187)
        encoding="utf-8",
```
```python
# occurrences: 1 (verified: grep -cF '        repository = Path(_git(repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))' closure_store.py)
# REPLACE these two consecutive lines in ClosureStore._prepare (verified: closure_store.py:444-445)
#         repository = Path(_git(repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
#         repository = repository.resolve(strict=True)
# with
        repository = repository_id(repo_root)
```
```python
# occurrences: 1 (verified: grep -cF '    def _scan(self) -> ClosureScan:' closure_store.py)
# REPLACE the first nine lines of _scan (verified: closure_store.py:518-526), which read today:
#     def _scan(self) -> ClosureScan:
#         """Read bounded operation and binding snapshots, isolating corrupt entries."""
#         operations: dict[str, tuple[ClosureIntent, ClosureReceipt]] = {}
#         unreadable: dict[str, str] = {}
#
#         def report(path: Path, exc: Exception) -> None:
#             unreadable[path.relative_to(self._root).as_posix()] = str(exc)
#
#         for path in _entries(self._operations):
# with
    def _scan_operations(self) -> tuple[dict[str, tuple[ClosureIntent, ClosureReceipt]], dict[Path, Exception]]:
        """Read every visible operation once; return the readable ones and the failure of each other entry."""
        operations: dict[str, tuple[ClosureIntent, ClosureReceipt]] = {}
        failures: dict[Path, Exception] = {}

        def report(path: Path, exc: Exception) -> None:
            failures[path] = exc

        for path in _entries(self._operations):
```
```python
# The walk ends with these lines, followed by a blank line and the claim loop (verified: closure_store.py:549-552):
#             except (OSError, ValueError) as exc:
#                 report(path, exc)
#
#         remaining = _ENUMERATION_LIMIT
# `        remaining = _ENUMERATION_LIMIT` occurs 2 times in the file (the other one is in _bindings, line 773);
# this is the one directly after the operations walk.
# INSERT between `                report(path, exc)` and the blank line before `        remaining = _ENUMERATION_LIMIT`:
        return operations, failures

    def _scan(self) -> ClosureScan:
        """Read bounded operation and binding snapshots, isolating corrupt entries."""
        operations, failures = self._scan_operations()
        unreadable: dict[str, str] = {}

        def report(path: Path, exc: Exception) -> None:
            unreadable[path.relative_to(self._root).as_posix()] = str(exc)

        for path, exc in failures.items():
            report(path, exc)
```
```python
# occurrences: 1 (verified: grep -cF '    def _pending(self) -> list[str]:' closure_store.py)
# REPLACE the whole method _pending (verified: closure_store.py:615-639, up to the blank line before
# `    async def pending(self) -> list[str]:`) with
    def _pending(self) -> list[str]:
        """Return nonterminal IDs and report malformed operation entries."""
        operations, failures = self._scan_operations()
        if failures:
            raise failures[min(failures)]
        return sorted(
            operation_id
            for operation_id, (_, receipt) in operations.items()
            if receipt.phase not in {"complete", "superseded", "blocked"}
        )
```
**Why this shape**: `_scan_operations` is the old walk with one changed helper, so `_scan` reports exactly what it
reported. `_pending` raises the original exception object, which keeps the messages that existing tests match
(`symlink`, `hash mismatch`). The claim loop of `_scan` still uses the `report` and `unreadable` names defined in the
new head, so its lines need no edit.

### `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF 'import multiprocessing' test_closure_store.py)
# AFTER — insert below `import multiprocessing` (verified: test_closure_store.py:8)
import re
```
```python
# append at the end of the file
def test_git_helper_decodes_utf8_and_prepare_uses_repository_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git output is decoded as UTF-8 whatever the locale, and one helper names the repository."""
    repo, worktree, base = _repo(tmp_path)
    seen: list[dict[str, object]] = []
    run = subprocess.run

    def record(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        seen.append(kwargs)
        return run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", record)
    storage._git(worktree, "rev-parse", "HEAD")
    assert seen[-1]["encoding"] == "utf-8" and seen[-1]["errors"] == "surrogateescape"
    monkeypatch.setattr(subprocess, "run", run)
    calls: list[Path] = []
    original = storage.repository_id

    def counted(root: Path) -> Path:
        calls.append(root)
        return original(root)

    monkeypatch.setattr(storage, "repository_id", counted)
    asyncio.run(ClosureStore(tmp_path / "ledger").prepare(_intent(repo, worktree, base), repo_root=worktree))
    assert calls == [worktree.resolve()]


@pytest.mark.asyncio
async def test_pending_raises_what_scan_reports(tmp_path: Path) -> None:
    """pending() and scan() read operations through one enumerator."""
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    intent = _intent(repo, worktree, base)
    await store.prepare(intent, repo_root=worktree)
    assert await store.pending() == [intent.operation_id]
    (tmp_path / "ledger" / "closure" / "operations" / "stray").write_bytes(b"stray")
    scan = await store.scan()
    assert set(scan.operations) == {intent.operation_id}
    with pytest.raises(ValueError, match=re.escape(scan.unreadable["operations/stray"])):
        await store.pending()
```
**Why**: The first test fails on today's code (`KeyError: 'encoding'`, then `calls == []`). The second passes before
and after: it pins that `pending()` raises the reason `scan()` reports.

### FILL IN checklist
- [ ] None. Every block is complete; the walk body between the new head and `return operations, failures` is moved, not rewritten.

---

## Acceptance Criteria

Covers: AC7, AC8

- [ ] `ClosureStore._scan` and `ClosureStore._pending` both call `_scan_operations`; no second loop over `self._operations` remains in `_pending`
- [ ] `pending()` raises `ValueError` with the text `scan()` reports for a stray operations entry
- [ ] `_git` passes `encoding="utf-8"` and `errors="surrogateescape"` to `subprocess.run`
- [ ] `_prepare` calls `repository_id` exactly once and no longer calls `rev-parse --git-common-dir` itself
- [ ] All existing tests in the two validation files pass without edits; `ruff check` passes on `closure_store.py`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

---

## Test Specification

The two test functions in the blueprint are the new tests. `test_closure_store.py::TestClosureStore` (crash bounds,
concurrent publication) and `test_issue_closure.py` already exercise `pending()` and `scan()` and are the regression
net for the refactor.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-issue-closure-fixes --feature-id FEAT-1109`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7003 must be `"done"` in `sdd/tasks/index/scripts-issue-closure-fixes.json`
4. **Verify the Codebase Contract** — confirm each anchor line with `grep -nF` before editing; if a count differs
   from the one stated, stop and report the drift
5. **Update status** in the per-spec index → `"in-progress"` and commit only that file
6. **Implement** — apply the blueprint blocks as written
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the two files this task lists
9. **Close the task** with `parrot sdd task close TASK-7006 scripts-issue-closure-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7006
- Feature: scripts-issue-closure-fixes
- Implementation SHA: bca4dabf2c4047182c435f884b82d67b3c200452
- Closed at (UTC): 2027-01-02T12:10:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 183s · Tokens: n/a |
