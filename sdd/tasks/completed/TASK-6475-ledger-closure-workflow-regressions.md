# TASK-6475: Workflow parity and installed-wheel acceptance regressions

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6474
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M4. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Existing CLI at `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349`; Git/gh pattern at `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:438`; no closure merge-proof/retry coordinator (Does NOT Exist N4, query: `rg -g '*.py' -e confirm_closure -e retry_closures packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G2–G3, G6, AC12–AC17 · est. 260 LOC for M4 (shared across its subtasks).

- Create the M4-owned workflow parity regression suite and update only the existing resolve-issues wheel scenario.
- Exercise source/assets and all nine action examples in a wheel-only foreign repository with controlled local inputs.
- Reproduce index-only follow-ups, wrapper-versus-cache evidence and partial timing fixes using synthetic issue IDs.
- Assert required gates remain present and no unsafe automatic close/release fallback reappears.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` | CREATE | Declared implementation/test starting point |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Scoped update described in its blueprint |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from pathlib import Path
import pytest
from parrot.sdd.scripts.close_resolved_issues import main
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349
def main(argv: list[str] | None = None) -> int:
```

### Does NOT Exist

- The new workflow regression file does not exist at base; do not create a second CLI or live-network E2E service.
- SCENARIOS already contains close_resolved_issues; extend that entry instead of inventing a new noun.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#main"
  ]
}
```

## Implementation Notes

Exercise the complete §2 sequences using the public CLI and temporary Git repositories. Begin an inline
run with no index, create its ignored header as the host does, record the assertions, prepare and remove
the worktree before retry. Include a negative feature with empty tasks. Model the signing rewrite with
distinct commits sharing a tree. Reject stale validation and pre-signing SHAs, then accept re-attested
signed evidence. Stop on signing failure and drift after prepare. Exercise Cancel with the verified running
supervisor and reject a copied binding from another session, a reclaim, handoff and pending closure.
Assert that a matching active owner blocks both default recovery and reviewed-orphan recovery.
Keep the existing signing and push-protection suites as read-only regression targets.

**Re-read the wheel suite first.** `test_wheel_only_foreign_repo.py` changed in nine commits after this task was written. The `close_resolved_issues` scenario now seeds a per-brief index and accepts `_ANY_CLEAN`; extend that entry with the new actions and exit codes, and keep its brief case. TASK-6474 owns the edits to the existing document-contract tests; do not change them here.

Consumes the host and packaged command examples updated by TASK-6474 (including .claude/commands/sdd-done.md); exercises their transitive CLI/ledger implementations in isolated fixtures.

M4 owns this new test file per spec §6. M6 owns the documents it exercises; the edge exists because these tests consume their concrete updated command examples.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Bind tests to the declared workflow files and packaged twins — every supported host must carry the corrected sequence.
2. Run isolated feature/brief/inline scenarios with real temporary ledger/Git state — static substring tests alone cannot prove ordering.
3. Extend the wheel-only scenario seeds and placeholders — published examples must parse and produce controlled outcomes.
4. Keep race/crash and process probes local/fake — acceptance must never touch a production issue or worker.

### `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.sdd.scripts.close_resolved_issues import main

class TestClosureWorkflowContract:
    """Exercise the acceptance boundaries owned by this task."""
    def test_host_and_asset_parity(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """every workflow and packaged counterpart uses the same closure and ownership semantics"""
        # FILL IN: construct controlled inputs and assert every workflow and packaged counterpart uses the same closure and ownership semantics
        raise NotImplementedError

    def test_feature_brief_inline_sequence(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """all three lanes stay claimed before merge and close exactly once after confirmed integration"""
        # FILL IN: construct controlled inputs and assert all three lanes stay claimed before merge and close exactly once after confirmed integration
        raise NotImplementedError

    def test_signed_head_before_prepare(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Only refreshed proof for the final signed range may authorize closure."""
        # FILL IN: signing refusal, same-tree rewrite, re-attestation, pre-push drift and pinned retry.
        raise NotImplementedError

    def test_plan_cancel(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The verified supervisor can cancel without weakening abandoned-claim recovery."""
        # FILL IN: exact owner, copied binding, re-claim, launch, handoff and pending closure.
        raise NotImplementedError

    def test_partial_and_unknown_recovery(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """partial timing fixes never close and unknown activity never authorizes release"""
        # FILL IN: construct controlled inputs and assert partial timing fixes never close and unknown activity never authorizes release
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `SCENARIOS: dict[str, Scenario] = {` (verified: packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448)
# Within the existing close_resolved_issues Scenario:
# FILL IN: seed assertion/validation/binding inputs and operation/issue identities for all documented actions.
# Cover --owner-binding and its exclusion with --reviewed-orphan. Include the inline header.
# Accept documented 0/2/3/4 outcomes for controlled states; reject traceback, invalid syntax and unknown flags.
# Keep wheel isolation: no repository scripts import or network dependency; AC17, AC22–AC24.
# Add only private fixture helpers in this existing test file as needed.
```

**Why**: Installed workflows are a separate execution surface; a passing in-repository import does not prove their examples work.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

**Added after code review:** The action list now includes `supersede` (ten actions). Closeout refuses every claimed
issue without a binding for the index `feature_id`, so SDD-lane claims bind as `FEAT-<NNN>`.

## Acceptance Criteria

Covers: AC2, AC4, AC12, AC13, AC14, AC19, AC20, AC21, AC22, AC23, AC24

- [ ] AC22–AC24: all declared workflow pairs preserve semantics and existing gates.
- [ ] Each lane prepares without closure and confirms exactly once after integration; excluded partial work stays unresolved.
- [ ] Installed-wheel action examples run without repository source imports, live credentials or actual worker termination.
- [ ] Synthetic follow-up/partial/unknown-activity regressions fail if old automatic-close or blanket-release behavior returns.
- [ ] Real CLI sequences cover signed history, inline retry without its original file, and voluntary withdrawal versus recovery.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_worktree_signing.py tests/sdd_scripts/test_worktree_push_protection.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q`

## Test Specification

Use the test scaffolds in the per-file blueprint. Complete the assertions and fixtures; test rejection and crash/race cases alongside success. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6475
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 439fc4516fc6bfa895a5ef60295c739d6e0174f0
- Closed at (UTC): 2026-12-30T12:27:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| open_red | test_ledger_workflow_twins TestFixTwins::test_complete_procedure_is_identical_across_hosts: commit b7d89def14 did not update .claude/commands/sdd-fix.md or its packaged copy. |
| review | Self-review only, no independent reviewer. |
| seat_summary | Host session, Claude Sonnet 5.6, /sdd-start |
| validation | Task validation commands: 39 passed. Merge tier: 1 failed, outside this task. |
