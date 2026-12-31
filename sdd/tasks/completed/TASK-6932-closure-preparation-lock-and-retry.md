# TASK-6932: Closure coordination: hold claims through preparation and report every retry

**Feature**: FEAT-1101 — Ledger Claim Ownership and Closure Recovery Fixes
**Spec**: `sdd/specs/scripts-issue-claims-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6930
**Assigned-to**: unassigned
**Discovered-from**: `issue:49cc338b4427`
**Discovered-from**: `issue:8761c068db4e`
**Discovered-from**: `issue:3d91db11ea13`
**Discovered-from**: `issue:53cc280c196d`
**Discovered-from**: `issue:ac67579bfbb8`

---

## Context

Spec §3 Module 3. `prepare_closure` reads ownership and publishes later without a lock, so a release can run in between. `retry_closures` raises the first failure and drops the other receipts. An `unknown_revision` ends the operation as `blocked`, and the proof fetch has the 15 s limit of local commands.

---

## Scope

**Ladder**: R7 · reuses `ClosureStore._binding_lock` (`closure_store.py:577`) · est. 80 LOC

- Hold the binding lock of every eligible claimed issue from the ownership read until the operation and its receipt are saved.
- Add `retry_report` with one row per operation; build `retry_closures` on the same loop and keep its contract.
- Keep an operation `confirmed` with `error_code` `revision_unavailable` when any result is `unknown_revision`.
- Fetch with `_FETCH_TIMEOUT = 300`; use `repository_id`, `commit_id` and `tree_entry` from the store.

**NOT in scope**: CLI output (TASK-6933) and `release_claim`, which already takes the lock and rechecks pending closures.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | MODIFY | Claim locks, `retry_report`, retryable `unknown_revision`, fetch timeout, shared helpers |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | Regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cccadff893`. Re-check every anchor before editing: dependencies change these files.

### Verified Imports
```python
from contextlib import AsyncExitStack  # stdlib
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore, _git  # verified: closure_store.py:274, :157
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
async def _expectation(service, store, intent, index, issue_id) -> IssueExpectation:  # line 222
async def prepare_closure(*, worktree: Path, index_path: Path, base: str, validation: ClosureValidation) -> ClosureReceipt:  # line 257
def _prove(root: Path, intent: ClosureIntent, number: int | None) -> tuple[str, str]:  # line 344
async def _confirm(root, directory, store, intent, receipt, number) -> ClosureReceipt:  # line 489
async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:  # line 627
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
async def _binding_lock(self, issue_id: str, revision: str) -> AsyncIterator[None]:  # line 577
```

### Does NOT Exist
- ~~`retry_report`~~ — this task creates it
- ~~A waiting binding lock~~ — it raises `BlockingIOError` at once
- ~~A binding lock in `confirm_closure`~~ — `release_claim` calls the retry while holding it, so confirmation must never take one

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_expectation",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#prepare_closure",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_prove",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#_confirm",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py#retry_closures"
  ]
}
```

---

## Implementation Notes

- `flock` conflicts between two descriptors of one process, so `_expectation` must stop taking the inline lock once its caller holds it.
- The lock name needs the revision: read the expectation, lock, read it again and exclude the issue if it changed. Take locks in sorted issue order. An issue that is `open` has no claim to lock.
- A busy lock publishes nothing and propagates, as today, so the CLI reports pending.
- A repeated confirmation of a partly applied operation must reuse the recorded events: `apply_guarded_resolution` answers `already_applied` for the same operation ID.
- `_tree_entry` must keep raising `_ProofBlocked`; wrap the shared helper.

---

## Implementation Blueprint

### Steps (in order)
1. Write the interleaving test with a hook between the ownership read and `store.prepare`, in both orders — *why*: timing-based tests would be flaky.
2. Move locking to `prepare_closure` and run the inline case — *why*: it would block itself first.
3. Add the retryable `unknown_revision` and complete the operation on a second pass — *why*: the receipt must stay resumable.
4. Add `retry_report` over `scan()` — *why*: unreadable operations need a row as well.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def prepare_closure(' packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py)
# AT `async def prepare_closure(` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:257)
    # inside prepare_closure, around the ownership loop, store.prepare and the final _save
    async with AsyncExitStack() as claims:
        for row in sorted(eligible, key=lambda item: item.issue_id):
            # FILL IN: read, enter store._binding_lock(issue_id, revision) for a claimed issue, re-read — AC3, AC4
            intent.expectations[row.issue_id] = await _expectation(service, store, intent, index, row.issue_id)
        # publication stays inside this block
```
**Why**: The release check for pending closures runs under the same lock, so it sees either no preparation or a published operation.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:' packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py)
# AT `async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:627)
async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:
    """Retry each pending operation once and return one row for every one of them.

    A row holds the receipt fields, or ``operation_id``, ``phase`` ``"error"`` and ``error`` for a failure.
    """
    # FILL IN: share one loop with retry_closures; add scan().unreadable operations as error rows — AC7
```
**Why**: Insert above `retry_closures`, which keeps returning receipts and raising the first failure for its existing callers.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'results[resolution.issue_id] = applied.outcome' packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py)
# AT `results[resolution.issue_id] = applied.outcome` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:562)
        # after the loop, before saving phase="applied"
        if "unknown_revision" in results.values():
            return await _save(
                store, receipt, issue_results=results, error_code="revision_unavailable",
                detail="Lifecycle history is unavailable; retry this operation.",
            )
```
**Why**: The phase stays `confirmed`, so the next retry repeats only this step. Clear `error_code` and `detail` when it succeeds, because `_confirm` parses `detail` as JSON later.

### FILL IN checklist
- [ ] `prepare_closure` — lock scope and changed expectation; bounded by AC3 and AC4
- [ ] `retry_report` — shared loop and unreadable rows; bounded by AC7
- [ ] `_confirm` — reset of `detail` after a retry; bounded by AC8

---

## Acceptance Criteria

Covers: AC3, AC4, AC7, AC8

- [ ] A release can never land between the ownership read and publication
- [ ] Inline, brief and feature preparation still succeed
- [ ] One failing operation does not hide the others

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

---

## Test Specification

Add `test_release_cannot_run_between_ownership_and_publication`, `test_unknown_revision_stays_retryable`, `test_retry_report_has_one_row_per_operation` and `test_proof_fetch_uses_its_own_timeout` on top of the `_case` fixture helper.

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

- Task: TASK-6932
- Feature: scripts-issue-claims-fixes
- Implementation SHA: ac76deb58090a1027f71c5d224e0642788224ea1
- Closed at (UTC): 2026-12-30T23:02:30+00:00
- Fix commits: 9630aef67e8541a21a3ba57832f6b8553162ebbd

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 625s · Tokens: n/a |
