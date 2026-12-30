# TASK-6867: Apply bounded repairs and route completed-feature gaps

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6864, TASK-6866
**Assigned-to**: unassigned

---

## Context

The host must recover missing work exactly once, including when a reservation succeeds but publication is interrupted. See §2 and §3 M4 of the approved spec.

## Scope

**Ladder**: R7 · reuses ID reservation at `packages/ai-parrot/src/parrot/sdd/scripts/reserve_ids.py:468`. Does NOT Exist D4 (query: `rg 'acceptance_rounds' packages/ai-parrot/src/parrot/sdd`) · est. 310 LOC for M4 across all its tasks.

- Implement controlled apply and recovery.
- Connect the apply handler inside the newly created dispatcher.
- Exercise recovery, retries and ledger routing.

**NOT in scope** — No direct implementation, feature release, cleanup or completion stamp.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` | CREATE | Implement controlled apply and recovery. |
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | Wire the apply branch in the dispatcher from TASK-6866. |
| `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` | CREATE | Exercise recovery, retries and ledger routing. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
import subprocess
from pathlib import Path
from pydantic import BaseModel, ConfigDict
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
from parrot.sdd.scripts.check_task_graph import check_graph
import pytest
```

**Planned imports** — Verify these against §3 and the creating task before use. They are unavailable on the planning base.

```python
from parrot.sdd.scripts.converge import HostVerification, check_convergence
from parrot.sdd.scripts.acceptance_actions import RemediationRequest, apply_remediation
from parrot.sdd.scripts.converge import main
```

### Existing Signatures to Use

- `def check_graph(index_path: Path, root: Path) -> GraphReport` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591`.
- `def is_protected_agent_config(path: str) -> bool` — `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22`.

Use `parrot sdd ids reserve --kind task` from the base checkout per `packages/ai-parrot/src/parrot/sdd/scripts/reserve_ids.py:150-163,468-518`. Use `wikitoolkit ledger list --kind feature_gap --json` and `wikitoolkit ledger open` with `--discovered-from spec:FEAT-<N>` per `docs/sdd/WORKFLOW.md:135-142` and `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:166,236-244`.

### Does NOT Exist

- No feature-wide remediation journal or transaction exists. Existing task-level finalizer locking cannot serialize a whole feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/converge.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_acceptance_actions.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#is_protected_agent_config"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Write `acceptance_rounds` with exactly the event schema in spec §2 (Remediation history), append-only; TASK-6866 reads it.

Needs check_acceptance and check_graph for prospective ownership from TASK-6864. Needs ConvergenceReport, HostVerification and the converge.py dispatcher from TASK-6866.

### Key Constraints

Treat the report, packets and paths as untrusted. Never pass packet text to a shell. Keep Git and ledger operations bounded and preserve partial-effect evidence.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:349` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Accept only an explicit apply invocation. Validate packets against the approved spec, supplied files and allowed commands. Resolve both checkouts inside one Git repository, lock by feature in the common Git directory and re-evaluate the report under lock. Refuse stale IDs, unrelated changes, ambiguous inputs and symlink escapes before side effects.
2. Reuse open work by stable original obligation key. For missing work require complete scoped packets, derive IDs and paths locally and validate the whole graph in isolation before reserving. Pause for missing blueprint inputs. Reserve exactly the missing count from a clean base checkout, using bounded argument vectors.
3. Journal intended work and returned IDs outside tracked files. Revalidate with assigned IDs and current inputs. Commit only complete new active files and index together on the feature branch, or only history when appropriate. Recover by checking the journal against committed keys. Reconcile uncertain external outcomes before any retry.
4. Record assignment and recheck events. Only a distinct implementation attempt followed by remaining blockers consumes a round. A repair pass needs original evidence revalidated. Escalate once after two failures, never allocate a third batch, and permit a subsequent successful host check.
5. For a stamped required feature, preserve its files and timestamp. Look up open and claimed feature_gap issues by key, reuse or file one with spec parent and separate report metadata, then hand off to sdd-fix. Keep lookup and write failures visible. Use isolated remotes and mocked ledger requests in tests.

### `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` (CREATE)

```python
"""Apply a fresh acceptance plan under a feature-scoped lock."""
import json
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
from parrot.sdd.scripts.check_task_graph import check_graph
from parrot.sdd.scripts.converge import HostVerification, check_convergence


class RemediationRequest(BaseModel):
    """Bind the host verification and proposed task packets to the expected report and feature."""
    model_config = ConfigDict(extra="forbid", strict=True)
    verification: HostVerification
    # FILL IN: typed packets with unique keys, approved scope and validated dependencies — bounded by AC11


def apply_remediation(worktree: Path, base_checkout: Path, request: RemediationRequest, report_id: str) -> dict[str, object]:
    """Lock, recheck, validate and publish only current obligations. Preserve recoverable failures and return IDs."""
    # FILL IN: common-directory feature lock, fresh input comparison, safe staging — bounded by AC8 and AC11
    # FILL IN: stamped feature issue lookup before open, uncertain writes stop — bounded by AC14
    # FILL IN: current attempt accounting, key reuse and two-round escalation — bounded by AC12 and AC13
    # FILL IN: isolate candidate graph, journal allocator output and commit only allowed files — bounded by AC10 and AC11
```

**Why** — Handle reservation and publication as distinct durable effects. Protect the original obligation from duplicate assignment across restarts.

### `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` (MODIFY)

```python
# Dependency-owned MODIFY. TASK-6866 creates this file from spec §3 M3.
# Expected anchor: def main(argv: list[str] | None = None) -> int:
# Expected occurrences: 1. Verify with grep -Fxc after TASK-6866 lands and record its actual line before editing.
# Within main, replace the closed apply branch after checking the verb.
from parrot.sdd.scripts.acceptance_actions import RemediationRequest, apply_remediation
# FILL IN: validate stdin, feature identity, report ID and checkout arguments — bounded by AC8
# FILL IN: call apply_remediation and emit disposition, IDs and retry guidance using §2 exits — bounded by AC10
```

**Why** — The action module imports the verification models. Only resolve the action handler within apply to avoid an import cycle.

### `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` (CREATE)

```python
"""Fault injection around durable writes verifies idempotence beyond a single clean call."""
import json
import subprocess
from pathlib import Path

import pytest
from parrot.sdd.scripts.acceptance_actions import RemediationRequest, apply_remediation
from parrot.sdd.scripts.converge import main

def test_assignment_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reuse open work, concurrent apply, failed reservation, invalid blueprint, graph error, crash recovery and duplicate prevention."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC11

def test_recheck_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op retries, repair-only pass, restored original obligation, two unsuccessful rounds, escalation and successful recovery."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC11

def test_completed_issue_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claimed and open issues reused, missing issue filed once, failed ledger lookup blocks, completed index unchanged."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC11
```

**Why** — Fault injection around durable writes verifies idempotence beyond a single clean call.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` — Complete scoped publication, recovery and completed-feature issue handoff (AC11).
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` — Keep check side-effect free and test both dispatcher branches (AC9).
- [ ] `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` — Complete fixtures and assertions for test_assignment_replay, test_recheck_budget, test_completed_issue_route (AC11).

## Acceptance Criteria

Covers: AC8, AC9, AC10, AC11, AC12, AC13, AC14

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC10** Open gaps automatically reuse existing work or allocate only missing IDs, commit valid pending tasks and provenance with the index and pause before release.
- [ ] **AC11** Unsupported scope, allocator failure, malformed graph, concurrent writers and interrupted publication cannot produce duplicate or partially published work. Recovery preserves user changes.
- [ ] **AC12** Rechecking the same attempt consumes no round. Two unsuccessful implementation rounds trigger one escalation and no third batch.
- [ ] **AC13** A green repair alone leaves an original failure open. Fresh positive revalidation of all failed obligations permits recovery and keeps failure history.
- [ ] **AC14** Completed features retain their timestamp and task set. One open or claimed ledger issue per obligation routes to sdd-fix using the spec parent. Ledger errors stay visible.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_actions.py -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. For a stamped required feature, preserve its files and timestamp. Look up open and claimed feature_gap issues by key, reuse or file one with spec parent and separate report metadata, then hand off to sdd-fix. Keep lookup and write failures visible. Use isolated remotes and mocked ledger requests in tests.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6867
- Feature: sdd-acceptance
- Implementation SHA: 4200a497e23cef1ff357221d334b340645c22547
- Closed at (UTC): 2026-12-29T14:39:07+00:00
- Fix commits: 4200a497e23cef1ff357221d334b340645c22547

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 520s · Tokens: 213509 |
