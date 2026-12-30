# TASK-6872: Exercise host parity and the full acceptance lifecycle

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6868, TASK-6870, TASK-6871
**Assigned-to**: unassigned

---

## Context

Isolated examples cannot catch a broken handoff between a real worktree, automatic repair, a host recheck and feature completion. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Exercise source and installed host contracts and lifecycle.

**NOT in scope** — No real feature release, external issue writes, credentials or live model calls.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_acceptance_workflow.py` | CREATE | Exercise source and installed host contracts and lifecycle. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
import subprocess
from pathlib import Path
import pytest
from click.testing import CliRunner
from parrot.cli import cli
```

### Existing Signatures to Use

- `VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]` — `packages/ai-parrot/src/parrot/sdd/cli.py:299`.
- `def cli()` — `packages/ai-parrot/src/parrot/cli/__init__.py:165`.

Mount coverage is exercised by `packages/ai-parrot/tests/sdd/test_sdd_cli.py:276-295`. Use `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json:33-34,226-227,428-429` to locate source and installed closeout contracts.

### Does NOT Exist

- No pre-existing host acceptance workflow fixture. No live ledger, provider or real origin is needed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_acceptance_workflow.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/src/parrot/cli/__init__.py#cli"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs registered CLI invocations for integration fixtures from TASK-6868. Needs updated planning procedures and template examples from TASK-6870. Needs host closeout handoff and PR table contract from TASK-6871.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Exercise all three hosts and installed copies. Check ordering, verbs, flags, template examples, issue handoff and PR text, including the protected source updates performed by the host.
2. Create a private bare origin and linked worktree. Run the approved four-criterion example through real CLI entry points with temporary reports. Verify finalizing the last task leaves the feature open, the read-only check repeats safely and one apply publishes only allowed paths.
3. Recheck after an actual repair and verify the original obligation against its failed checks. Check the prescribed host confirmation and stamp sequence, including a second invocation preserving the timestamp.
4. Test dry run and force in the host procedures. Drive stale input, missing blueprint, retry and escalation cases through the CLI. Capture allocator and ledger requests and assert no actual remote or shared state is touched.
5. At merge tier, run test_install_then_every_documented_helper_invocation in a clean foreign repo against the installed wheel and confirm the registry exercises both new helpers.

### `packages/ai-parrot/tests/sdd/test_acceptance_workflow.py` (CREATE)

```python
"""Observe real CLI outputs and committed paths in private repositories. Assert host procedure order separately from CLI behavior."""
import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner
from parrot.cli import cli

def test_host_contracts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check verb registration, three source and installed host flows, templates, gate order, dry run and PR text."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC16

def test_feature_acceptance_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In a private Git origin with linked worktree, check §5 and graph, finalize last task, run check twice, apply missing work, implement a repair, reverify original checks and stamp once. Assert commit paths, ledger-only reservation and no feature push on blocked runs."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC16

def test_blocked_closeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Swap HEAD or evidence after preview, exercise force, dry run, two failed batches and completed-feature issue routing. Snapshot all paths and side effects around each invocation."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC16
```

**Why** — Observe real CLI outputs and committed paths in private repositories. Assert host procedure order separately from CLI behavior.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/sdd/test_acceptance_workflow.py` — Complete fixtures and assertions for test_host_contracts, test_feature_acceptance_lifecycle, test_blocked_closeout (AC16).

## Acceptance Criteria

Covers: AC3, AC4, AC5, AC6, AC7, AC8, AC9, AC10, AC11, AC12, AC13, AC14, AC15, AC16

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.
- [ ] **AC6** The host presents every criterion and all covering tasks with reasons and proposed actions before writes. An unowned criterion and any failed or unverified owner block even under force.
- [ ] **AC7** Only verified owners with attributable passing checks yield evidenced. Missing, stale, corrupt, cache-only, skipped-only and zero-test successes warn as unevidenced. Required pending checks and known failures still block.
- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC10** Open gaps automatically reuse existing work or allocate only missing IDs, commit valid pending tasks and provenance with the index and pause before release.
- [ ] **AC11** Unsupported scope, allocator failure, malformed graph, concurrent writers and interrupted publication cannot produce duplicate or partially published work. Recovery preserves user changes.
- [ ] **AC12** Rechecking the same attempt consumes no round. Two unsuccessful implementation rounds trigger one escalation and no third batch.
- [ ] **AC13** A green repair alone leaves an original failure open. Fresh positive revalidation of all failed obligations permits recovery and keeps failure history.
- [ ] **AC14** Completed features retain their timestamp and task set. One open or claimed ledger issue per obligation routes to sdd-fix using the spec parent. Ledger errors stay visible.
- [ ] **AC15** Existing test selection, E2E, lint, documentation, hook, Jira, approval and release gates are preserved. The PR contains the criterion table, warnings and evaluated HEAD.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_workflow.py -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. Test dry run and force in the host procedures. Drive stale input, missing blueprint, retry and escalation cases through the CLI. Capture allocator and ledger requests and assert no actual remote or shared state is touched.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6872
- Feature: sdd-acceptance
- Implementation SHA: 76a88c1c88a7678e72518cd5074067c66ce9bd0e
- Closed at (UTC): 2026-12-29T16:38:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=package index access |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 569s · Tokens: n/a |
