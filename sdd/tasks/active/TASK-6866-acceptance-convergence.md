# TASK-6866: Evaluate host evidence and report criterion outcomes

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6864
**Assigned-to**: unassigned

---

## Context

The host needs a reproducible report before it can create work or authorize a completion stamp. See §2 and §3 M3 of the approved spec.

## Scope

**Ladder**: R7 · reuses Record loader at `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487`. Does NOT Exist D3 (query: `rg 'class ConvergenceReport' packages/ai-parrot/src/parrot`) · est. 250 LOC for M3 across all its tasks.

- Implement the read-only CLI and evidence report.
- Verify deterministic outcomes and input binding.

**NOT in scope** — No automatic implementation, ledger mutation, new reviewer or new per-test tagging.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | CREATE | Implement the read-only CLI and evidence report. |
| `packages/ai-parrot/tests/sdd/test_converge.py` | CREATE | Verify deterministic outcomes and input binding. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from pydantic import BaseModel, ConfigDict
from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands
from parrot.flows.dev_loop.test_scope.report import RERUN_RECORD, load_records
from parrot.sdd.scripts.check_task_graph import parse_declared_files
import pytest
```

**Planned imports** — Verify these against §3 and the creating task before use. They are unavailable on the planning base.

```python
from parrot.sdd.scripts.check_task_graph import check_acceptance
from parrot.sdd.scripts.converge import HostVerification, check_convergence, main
```

### Existing Signatures to Use

- `def load_records(feature_id: str) -> tuple[dict[str, TaskTestRecord], list[str]]` — `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487`.
- `class SuiteResult — status, exit_code, passed, errors and failed at lines 41–53` — `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:38`.
- `class TaskTestRecord — task_id, head_sha, attempts, suites and cached at lines 60–70` — `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:57`.
- `def parse_validation_commands(task_md: str) -> list[list[str]]` — `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/contract.py:84`.

Use `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:31-33,413-428,487-507`. RERUN_RECORD is `_rerun`. A task record can inherit suites from earlier attempts. Check local Git identity following `packages/ai-parrot/src/parrot/sdd/scripts/review_checkpoint.py:1-8`.

### Does NOT Exist

- No per-suite revision exists. A green report renderer, feature rerun or current task SHA alone cannot prove suite execution.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/converge.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_converge.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#load_records",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#SuiteResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#TaskTestRecord",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/contract.py#parse_validation_commands"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs CoverageReport and check_acceptance for normalized owners from TASK-6864.

### Key Constraints

Use the input and result keys in §2 lines 111–154. Enforce strict schema 1 and never log raw environments, output or credentials.

Decisions approved by the owner (spec §2):

- **Required checks.** The host builds `required_checks[]`; do not re-derive or look for a stored list. A
  `check_id` is a `host_deferred` test ID or suite, or a Validation Command's `command_sha`. Trust the list.
  A task with `verification: partial` and no `required_checks[]` entry is invalid input (exit 2).
- **Freshness.** `runs[]` has no ordering: a failure in the current input wins over any pass there. A failure
  recorded in the index's `acceptance_rounds` is superseded only by a `source: host` pass whose `head_sha`
  equals the evaluated HEAD.
- **File evidence.** Use `parse_declared_files` for each task's declared CREATE and MODIFY paths.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:325` and §6. Base checked at `ecbe0f8d46`.


## Implementation Blueprint

### Steps (in order)

1. Parse the strict schema-1 host input in §2. Reject duplicate keys, extra fields, inconsistent identities, unsupported enums, nonfinite or contradictory counts and unsafe paths. Resolve the matching worktree, branch, unique index, spec and HEAD locally so a stale handoff cannot bind to a different feature.
2. Reconcile current verdicts with declared files, reachable commits, pending checks, validated command identities and attributable suite records. Only a single matching attempt or fresh attributed host pass proves execution. Ambiguous success warns. Preserve known failures, baseline handling and independent blockers.
3. Apply §2 precedence for every criterion. Keep sorted owners and stable keys derived from original obligations. Emit sanitized diagnostics, rows, proposed actions, input fingerprints and report ID. Return 0 for clear or legacy warnings, 1 for actionable gaps, 2 invalid and 3 stale.
4. Support text and JSON without writes. Own check dispatch and define the apply CLI arguments. Keep apply fail-closed until the dependent action handler is connected, since only that branch may write.
5. Test immutable replay, stale evidence, fresh recovery, unsafe input and captured side effects in temporary worktrees.

### `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` (CREATE)

```python
"""Check one worktree against its approved acceptance contract."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands
from parrot.flows.dev_loop.test_scope.report import RERUN_RECORD, load_records
from parrot.sdd.scripts.check_task_graph import check_acceptance


class HostVerification(BaseModel):
    """Require one current host verdict per task and reject malformed identities, paths and run facts."""
    model_config = ConfigDict(extra="forbid", strict=True)
    # FILL IN: §2 check input and nested strict fields — bounded by AC8


class ConvergenceReport(BaseModel):
    """Freeze fingerprints, rows, action keys and disposition without raw commands or secrets."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    # FILL IN: §2 report fields, unavailable facts and sanitized errors — bounded by AC6 and AC8


def check_convergence(feature: str, worktree: Path, verification: HostVerification) -> ConvergenceReport:
    """Resolve local facts, reject stale input, join attributable outcomes and never mutate state."""
    # shortcut: task-level evidence, upgrade when an audited example needs per-test attribution
    # FILL IN: establish containment, check ancestry, identity and freshness — bounded by AC8
    # FILL IN: classify rows, honor known failures and derive stable actions — bounded by AC6, AC7 and AC13


def main(argv: list[str] | None = None) -> int:
    """Validate the subcommand and stdin envelope. Only apply can mutate. Return §2 codes."""
    # FILL IN: read strict JSON, emit one report and refuse unavailable apply — bounded by AC8 and AC9
```

**Why** — Produce the decision from local evidence and keep the apply handler out of the read-only execution path.

### `packages/ai-parrot/tests/sdd/test_converge.py` (CREATE)

```python
"""Real local Git revisions and isolated suite artifacts distinguish attribution failures from warning-only absences."""
import json
import subprocess
from pathlib import Path

import pytest
from parrot.sdd.scripts.converge import HostVerification, check_convergence, main

def test_evidence_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Multiple owners, failed plus missing records, deferred, forced, mixed suites, cached/skipped, corrupt, zero, baseline and aggregate-only inputs."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC7

def test_report_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic output, invalid identities, path escape, unknown HEAD, changed worktree, contract, index, input and report replay."""
    # FILL IN: set up isolated inputs, exercise the boundary and assert effects — bounded by AC7
```

**Why** — Real local Git revisions and isolated suite artifacts distinguish attribution failures from warning-only absences.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` — Complete schema models, evidence precedence, local validation and stable output (AC7).
- [ ] `packages/ai-parrot/tests/sdd/test_converge.py` — Complete fixtures and assertions for test_evidence_precedence, test_report_binding (AC7).

## Acceptance Criteria

Covers: AC6, AC7, AC8, AC9, AC13

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC6** The host presents every criterion and all covering tasks with reasons and proposed actions before writes. An unowned criterion and any failed or unverified owner block even under force.
- [ ] **AC7** Only verified owners with attributable passing checks yield evidenced. Missing, stale, corrupt, cache-only, skipped-only and zero-test successes warn as unevidenced. Required pending checks and known failures still block.
- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC13** A green repair alone leaves an original failure open. Fresh positive revalidation of all failed obligations permits recovery and keeps failure history.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_converge.py -q`
- `pytest tests/sdd_scripts/test_test_report.py -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. Test immutable replay, stale evidence, fresh recovery, unsafe input and captured side effects in temporary worktrees.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note

**Blocked — needs an owner decision (orchestrator note, 2026-12-29, execution f0f3240c).** Nothing was
implemented. An earlier blocker on required check identity, run freshness and a missing import was resolved by the
owner; see Key Constraints and spec §2. Two attempts (codex gpt-6.1-terra, then gpt-6.2-sol) then stopped on:

1. **Deferred check binding.** A run carries `command_sha`, `head_sha` and `source`, so a pass cannot be tied to
   a deferred test or suite `check_id`.
   Proposed: each host run also lists `check_ids[]`; a deferred check is cleared only by a host pass at the
   evaluated HEAD that lists its ID.
2. **`acceptance_rounds` schema.** Spec §2 and `sdd/WORKFLOW.md` describe the contents but name no JSON fields.
   TASK-6866 reads it and TASK-6867 writes it.
   Proposed: an append-only event array with `event` (assigned or rechecked), `round`, `report_id`, `index_sha`,
   `evidence_sha`, `obligation_key`, `criterion`, `original_task_id`, `check_id` (null for a missing owner),
   `task_ids[]`, `attempt_fingerprint`, `outcome` (failed, passed or null) and `followup_report_id`. An
   obligation stays open until its latest event is a `rechecked` with `outcome: passed`.
