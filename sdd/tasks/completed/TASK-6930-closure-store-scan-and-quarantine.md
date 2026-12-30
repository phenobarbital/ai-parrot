# TASK-6930: Closure store: tolerant scan, quarantine and shared Git helpers

**Feature**: FEAT-1101 — Ledger Claim Ownership and Closure Recovery Fixes
**Spec**: `sdd/specs/scripts-issue-claims-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:baaaf6eb8d59`
**Discovered-from**: `issue:d6029c95ba10`
**Discovered-from**: `issue:53cc280c196d`
**Discovered-from**: `issue:ac67579bfbb8`

---

## Context

Spec §3 Module 1. `_pending()` raises on the first malformed entry, so one corrupt record hides every healthy operation. A stored receipt can claim `confirmed` or `complete` without its proof. `_git` has one 15 s limit. The commit, repository and tree-entry helpers exist twice with different checks.

---

## Scope

**Ladder**: R7 · reuses `ClosureStore._load_visible` (`closure_store.py:462`) · est. 150 LOC

- Add `ClosureScan` and `ClosureStore.scan()`: every operation (published or staged) and every binding, with unreadable ones reported by their path relative to the closure root.
- Add `ClosureStore.quarantine(entry, reason=...)` for one entry that `scan()` reports unreadable.
- Reject receipts that lack the evidence of their phase.
- Add `timeout` to `_git`, decode with `surrogateescape`, and add `repository_id`, `commit_id` and `tree_entry`.

**NOT in scope**: CLI actions (TASK-6933); switching callers to the new helpers (TASK-6931 to TASK-6933); changing the raising contract of `pending()`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | MODIFY | `scan`, `quarantine`, `_git` timeout and decoding, three shared Git helpers |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` | MODIFY | Phase-dependent receipt validation |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | MODIFY | Regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cccadff893`. Re-check every anchor before editing: dependencies change these files.

### Verified Imports
```python
from dataclasses import dataclass  # stdlib
from pydantic import model_validator  # verified: already used in resolution_models.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None) -> str:  # line 157
def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:  # line 118
def _locked(path: Path) -> Iterator[None]:  # line 148, synchronous, non-blocking
def _load_visible(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:  # line 462
def _binding_lock_path(self, path: Path) -> Path:  # line 572
def _operation_lock(self, operation_id: str) -> Path
```

### Does NOT Exist
- ~~`ClosureStore.scan`~~, ~~`ClosureStore.quarantine`~~, ~~`ClosureScan`~~ — this task creates them
- No existing repair or quarantine command for closure records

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
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#_git",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py#ClosureStore._pending",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py#ClosureReceipt"
  ]
}
```

---

## Implementation Notes

- `_confirm` saves `applied` without events just before `blocked`; that receipt must still load. `blocked`, `superseded`, `prepared` and `pending_merge` need no proof.
- `scan()` must not create directories. A staging directory without a manifest is an interrupted write, not corruption: skip it as `_pending` does. A record that disappears between listing and reading was just published or replaced: read it again once.
- Quarantine is a rename inside the closure root. Take the lock that writers of that record use, scan the entry again under it, and refuse if it became readable. Accept only a string that is exactly a key of `unreadable`; that also rules out traversal. Keep Git pins.

---

## Implementation Blueprint

### Steps (in order)
1. Write failing tests for a corrupt manifest, corrupt receipt, stray name and corrupt binding next to healthy records — *why*: they define the scan contract.
2. Add the helpers and the `_git` parameters — *why*: later tasks import them.
3. Add `scan()`, then `quarantine()` on top of it — *why*: quarantine may act only on what the scan reports.
4. Add the receipt validator last and run the whole test file — *why*: it affects every load.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None) -> str:' packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py)
# AT `def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None) -> str:` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:157)
def _git(
    directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None, timeout: float = 15
) -> str:
    """Run a bounded local Git command with explicit repository selection."""
    # keep the body; pass timeout=timeout and errors="surrogateescape" to subprocess.run


def repository_id(root: Path) -> Path:
    """Resolve the Git directory shared by every linked worktree."""
    return Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")).resolve(strict=True)


def commit_id(root: Path, ref: str) -> str:
    """Resolve an exact commit without accepting ref text as an option."""
    # FILL IN: body of issue_closure._commit, with a 40-hex check


def tree_entry(root: Path, commit: str, path: str) -> tuple[str, str] | None:
    """Read one literal file's Git mode and blob, or None when absent."""
    # FILL IN: body of issue_closure._tree_entry, raising ValueError for a non-regular file
```
**Why**: One definition with the stricter checks of both copies. The default timeout stays 15 s, so only a caller that asks gets longer.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _pending(self) -> list[str]:' packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py)
# AT `def _pending(self) -> list[str]:` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:482)
    def _scan(self) -> ClosureScan:
        """Read every record once; report unreadable entries instead of raising."""
        # FILL IN: enumerate operations as _pending does and bindings as _bindings does — bounded by AC10

    async def scan(self) -> ClosureScan:
        """Read a bounded snapshot without creating storage."""
        return await asyncio.to_thread(self._scan)

    def _quarantine(self, entry: str, reason: str) -> Path:
        """Move one unreadable entry, unchanged, under the lock its writers use."""
        # FILL IN: lock, re-scan, rename to quarantine/<utc>-<name>, write note.json, fsync — bounded by AC10

    async def quarantine(self, entry: str, *, reason: str) -> Path:
        """Set one unreadable record aside; ValueError when it is readable or unknown."""
        return await asyncio.to_thread(self._quarantine, entry, reason)
```
**Why**: Insert above `_pending`, whose behaviour stays unchanged. Define the frozen dataclass `ClosureScan(operations, unreadable)` next to `_Snapshot`.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class ClosureReceipt(BaseModel):' packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py)
# AT `class ClosureReceipt(BaseModel):` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py:236)
    # at the end of the class
    @model_validator(mode="after")
    def _phase_evidence(self) -> "ClosureReceipt":
        """Require the integration proof and events that the recorded phase depends on."""
        proven = self.integration_sha is not None and self.observed_base_sha is not None
        if self.phase in {"confirmed", "applied", "pending_delivery", "complete"} and not proven:
            raise ValueError(f"closure receipt phase {self.phase} requires its integration proof")
        if self.phase in {"pending_delivery", "complete"} and not self.event_ids:
            raise ValueError(f"closure receipt phase {self.phase} requires applied events")
        return self
```
**Why**: An edited or truncated receipt cannot skip the proof. `applied` keeps loading without events.

### FILL IN checklist
- [ ] `closure_store.py::_scan` — staged, published and binding records; bounded by AC10
- [ ] `closure_store.py::_quarantine` — lock choice per record type and crash-safe order; bounded by AC10
- [ ] `commit_id` / `tree_entry` — merged bodies

---

## Acceptance Criteria

Covers: AC10, AC11, AC15

- [ ] A corrupt record is reported while every healthy record is still returned
- [ ] Quarantine preserves the bytes and refuses readable, unknown and traversal entries
- [ ] Receipts without the evidence of their phase do not load; receipts written by the current code do

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py -q`

---

## Test Specification

Extend the existing file with `test_scan_reports_corrupt_entries_and_keeps_healthy_ones`, `test_quarantine_moves_only_unreadable_entries` and `test_receipt_requires_phase_evidence`. Use real files under `tmp_path`.

---

## Agent Instructions

1. Work in the FEAT-1101 worktree. Read the spec and check that every dependency is `done` in `sdd/tasks/index/scripts-issue-claims-fixes.json`.
2. Verify the Codebase Contract before writing code, then implement the blueprint and complete every `FILL IN`.
3. Reproduce each defect with a failing test before fixing it. Run the Validation Commands with every
   `packages/*/src` of the worktree on `PYTHONPATH`.
4. Commit only the listed files. Record one resolution assertion per `Discovered-from` issue only when every task
   citing it is done.

---

## Completion Note

- Task: TASK-6930
- Feature: scripts-issue-claims-fixes
- Implementation SHA: 43a05675cfe36033b2732feed3c1f78683117ec1
- Closed at (UTC): 2026-12-30T22:46:26+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 203s · Tokens: n/a |
