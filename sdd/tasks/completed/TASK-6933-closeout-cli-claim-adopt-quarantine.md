# TASK-6933: Closeout CLI: claim, adopt-worker, quarantine and complete reports

**Feature**: FEAT-1101 — Ledger Claim Ownership and Closure Recovery Fixes
**Spec**: `sdd/specs/scripts-issue-claims-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6931, TASK-6932
**Assigned-to**: unassigned
**Discovered-from**: `issue:7b559f3f3fd8`
**Discovered-from**: `issue:434362d826c3`
**Discovered-from**: `issue:8761c068db4e`
**Discovered-from**: `issue:baaaf6eb8d59`
**Discovered-from**: `issue:d6029c95ba10`
**Discovered-from**: `issue:f9942ec169cc`
**Discovered-from**: `issue:ac67579bfbb8`

---

## Context

Spec §3 Module 4. This task exposes the new functions and only then closes the hole of `issue:7b559f3f3fd8`: once `--action claim` exists, `bind_claim` refuses a claim that has no binding. Existing tests that create first bindings through the CLI move to the new action in the same commit.

---

## Scope

**Ladder**: R7 · reuses `_dispatch_action` (`close_resolved_issues.py:912`) · est. 110 LOC

- Add `claim`, `adopt-worker` and `quarantine` with their exact required and allowed flags and `--dry-run`.
- Refuse a first binding in `bind_claim`.
- Print one row per operation for `retry` and derive the exit code from all of them.
- Report unreadable operations and bindings in `status` and `audit-claims`, also with no claims.
- Refuse a verdict with an unexplained failed runner and a review without a summary.
- Delete `_closure_store_for_cli`, `_operation_ids`, `_commit`, `_repository` and `_tree_entry` in favour of the store's helpers.

**NOT in scope**: Workflow documents and wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Three actions, retry rows, unreadable entries, verdict checks, removal of local copies |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | MODIFY | Refuse a first binding in `bind_claim` |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | CLI and evidence tests |
| `packages/ai-parrot/tests/sdd/test_issue_claims.py` | MODIFY | Refusal of a detached binding |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | Tests that bind an unbound claim |
| `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` | MODIFY | Sequences claim through the CLI |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Installed-wheel scenario |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cccadff893`. Re-check every anchor before editing: dependencies change these files.

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore, commit_id, repository_id, tree_entry  # created by TASK-6930
from parrot.sdd.scripts.issue_claims import adopt_worker, claim_and_bind  # created by TASK-6931; import inside the action
from parrot.sdd.scripts.issue_closure import _storage, retry_report  # line 83, and TASK-6932; import inside the action
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _verified_artifacts(worktree: Path, validation: ClosureValidation) -> None:  # line 574
def _require_action_args(action: str, values: argparse.Namespace) -> str | None
def _reject_action_args(action: str, values: argparse.Namespace) -> str | None
def _status_report(root: Path) -> tuple[dict, int]:  # line 890
def _dispatch_action(args: argparse.Namespace, *, migration_warning: bool) -> tuple[dict, int]:  # line 912
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
class RunnerSummary: runner, suite, tests, passed, failed, errors, skipped, cached, duration_s, exit_code, status
class Failure: runner, nodeid, verdict, excerpt
```

### Does NOT Exist
- ~~`--action claim`~~, ~~`--action adopt-worker`~~, ~~`--action quarantine`~~ — this task creates them
- ~~`--force`~~ on any closure or claim action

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
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_claims.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_verified_artifacts",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_status_report",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_dispatch_action",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#bind_claim"
  ]
}
```

---

## Implementation Notes

- `issue_closure` imports this module at import time, so import it only inside an action.
- `status` and dry runs must not create closure storage.
- `claim` writes the binding to `--binding-file` with exclusive creation and checks that path before claiming, so the later voluntary release has its input. A claim that loses the race is exit 3.
- Aggregate retry exit: 3 when any row is blocked, an error with conflict wording, or unreadable; otherwise 4 when any row is pending or a transient error; 2 only when every row is an invalid-input error; else 0. Reuse `_exception_report` to classify.
- A failed runner with a `baseline_red` entry of the same runner is valid. Compare runner names, and never require one entry per count.
- Keep the existing JSON keys; add `unreadable` beside them.

---

## Implementation Blueprint

### Steps (in order)
1. Add the three actions and their argument tables — *why*: tests can then claim through the CLI.
2. Move the existing first bindings in tests to `--action claim`, then add the refusal to `bind_claim` — *why*: the suite stays green at every step.
3. Switch retry, status and audit to the new results — *why*: they share the unreadable map.
4. Tighten evidence checks and delete the duplicated helpers — *why*: callers are already moved.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'if action == "audit-claims":' packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py)
# AT `if action == "audit-claims":` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:956)
    if action == "claim":
        # FILL IN: refuse an existing --binding-file, call claim_and_bind, write the file, exit 3 when not open — AC1
    if action == "adopt-worker":
        # FILL IN: call adopt_worker and report the binding — AC5
    if action == "quarantine":
        # FILL IN: _storage(root), store.quarantine(entry, reason=...), report the new path — AC10
```
**Why**: Insert above the audit branch. Extend `_ACTIONS`, both argument tables and the parser (`--execution-key`, `--supervisor-pid` as int, `--tmux-session`, `--entry`).

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'previous = None' packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py)
# AT `previous = None` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:229)
            raise ValueError(
                "claim binding conflict: this claim has no binding; only --action claim writes the first one"
            ) from None
```
**Why**: In `bind_claim`, replace the handling of a missing binding. A binding file cannot prove who made the claim. Simplify the branches that handled `previous is None`.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'normalized = verdict_from_json(validation.verdict)' packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py)
# AT `normalized = verdict_from_json(validation.verdict)` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:600)
        # FILL IN: any runner with failed + errors > 0, or status "failed", needs a baseline_red failure of that runner
        # FILL IN: next to the stale_review check, require a nonempty string "summary" ("empty_review") — AC11
```
**Why**: Only contradictions are refused. Verdicts with known baseline failures stay valid.

### FILL IN checklist
- [ ] Three action branches; bounded by AC1, AC5 and AC10
- [ ] Retry aggregation; bounded by AC7
- [ ] Status and audit with `unreadable`; bounded by AC9
- [ ] Evidence checks; bounded by AC11

---

## Acceptance Criteria

Covers: AC1, AC2, AC5, AC7, AC9, AC10, AC11, AC12, AC15

- [ ] A stranger's binding file for an unbound claim is refused and nothing is written
- [ ] The whole Validation Contract passes
- [ ] No duplicated storage or Git helper is left in the closeout modules

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_claims.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q`

---

## Test Specification

Add `test_cli_claim_adopt_and_quarantine`, `test_unbound_claim_cannot_be_bound`, `test_contradictory_verdict_and_empty_review_are_refused` and `test_audit_and_status_report_unreadable_entries_without_claims`. The takeover test follows the report: read the expectation from `audit-claims`, bind another live process, expect a refusal and a claim that is still held.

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

- Task: TASK-6933
- Feature: scripts-issue-claims-fixes
- Implementation SHA: 56ed092d0eceb46c3bc2520900b700c318c3bdb7
- Closed at (UTC): 2026-12-30T23:32:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 1000s · Tokens: n/a |
