# TASK-6551: Add the complexity policy replay script

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6548, TASK-6549
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. Compares recorded classifications with the current policy, so a change of this kind is measured before merge. Covers AC9.

---

## Scope

**Ladder**: R7 · reuses `evaluate_complexity` (`complexity.py:304`) · est. 90 LOC

- Create `scripts/replay_complexity_policy.py` and its tests.
- Run it over the recorded tasks since 2026-12-13 and report both bounds in your summary.

**NOT in scope**: committing recorded telemetry (git-ignored); charts; token cost.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/replay_complexity_policy.py` | CREATE | Replay script |
| `tests/sdd_scripts/test_replay_complexity_policy.py` | CREATE | Bounds test on a synthetic artifact |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity  # verified: complexity.py:304
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _partition_contract_symbols  # created by TASK-6548
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityEvidence, ComplexityPolicy, MetricEvidence  # verified: complexity_models.py:16,65,103
```

### Existing Signatures to Use
Recorded files: `artifacts/logs/sdd-coder-usage/executions/*/artifacts/*.json` in the MAIN checkout (about 7,100 files, 776 with assessments). A plan snapshot has a top-level `assessments` dict: task id → serialized `ComplexityAssessment` (`classification`, `evidence`, …).
```python
evidence["details"]["blast_details"]  # [{"symbol", "impacted_count", "file_count", "truncated"}]
evidence["metrics"]["blast_symbols"]  # {"state", "value", "reason", "source"}
def _partition_contract_symbols(contract) -> Tuple[edited, referenced, undeclared_modify_paths]
```

### Does NOT Exist
- ~~impacted symbol ids in recorded evidence~~ — only a count per symbol, hence two bounds.
- ~~`scripts/analyze_sdd_coder_usage.py` replay support~~ — it covers token usage only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "scripts/replay_complexity_policy.py",
      "action": "CREATE"
    },
    {
      "path": "tests/sdd_scripts/test_replay_complexity_policy.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py#evaluate_complexity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityEvidence"
  ]
}
```

---

## Implementation Notes

- The telemetry is not in the worktree: pass the main checkout path with `--root`. Read only.
- "Latest" and `--since` use the file modification time.
- CLI output of a repository script: `print` with `# noqa: T201`, as `check_task_graph.py` does.

---

## Implementation Blueprint

### Steps (in order)
1. Write the script.
2. Test both bounds on a two-symbol fixture.
3. Run it on the recorded data and put the output in your summary — *why*: AC9 needs it in the PR.

### `scripts/replay_complexity_policy.py` (CREATE)
```python
"""Re-evaluate recorded complexity assessments with the current policy (FEAT-1040).

Usage:
    python scripts/replay_complexity_policy.py --root artifacts/logs/sdd-coder-usage --since 2026-12-13
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _partition_contract_symbols
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityEvidence, ComplexityPolicy, MetricEvidence

STRONG = ("complex", "unknown")


def load_assessments(root: Path, since: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Return the latest recorded assessment per task; report unreadable files, never hide them."""
    # FILL IN: glob, mtime filter, newest wins, count unreadable files
    raise NotImplementedError


def replay(assessment: Dict[str, Any], bound: Literal["low", "high"]) -> str:
    """Classify recorded evidence under the current policy.

    `low` takes the largest edited symbol; `high` the sum over edited symbols capped at the recorded union.
    """
    evidence = ComplexityEvidence.model_validate(assessment["evidence"])
    recorded = evidence.metrics.get("blast_symbols")
    if evidence.contract.contract_symbols and recorded is not None:
        edited, _referenced, _undeclared = _partition_contract_symbols(evidence.contract)
        # FILL IN: build `blast` (MetricEvidence) from details["blast_details"]
        evidence = evidence.model_copy(update={"metrics": {**evidence.metrics, "blast_symbols": blast}})
    return evaluate_complexity(evidence, ComplexityPolicy()).classification


def main(argv: Optional[List[str]] = None) -> int:
    """Print old/new counts and strong share for both bounds, plus the tasks that changed class."""
    # FILL IN: --root, --since (YYYY-MM-DD); exit 2 when no assessment is found
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
```

### FILL IN checklist
- [ ] `replay` blast — none edited: `not_applicable`. An edited symbol with no detail entry: `unknown`, with the bound of the others as value. Otherwise `ok`.
- [ ] `high` cap — apply it only when the recorded value is not `None`.
- [ ] `main` output — total, recorded strong share, low and high strong share, changed task ids.

---

## Acceptance Criteria

- [ ] AC9 — the output over the recorded tasks since 2026-12-13, with both bounds, is in the task summary so it can go in the PR.
- [ ] The strong share falls at both bounds; a high bound above 60% is explained.
- [ ] `ruff check` passes on both files.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_replay_complexity_policy.py -q`

---

## Test Specification

Load the script with `importlib.util.spec_from_file_location`.

| Test | Asserts |
|---|---|
| `test_replay_bounds` | two edited symbols of 20, recorded union 35: low `standard`, high `complex`; an extra referenced symbol of 300 changes neither |

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6551
- Feature: sdd-complexity-blast-scope
- Implementation SHA: c2342a509bb6a3caa1a2206fdff1813693d2bbc7
- Closed at (UTC): 2026-12-17T00:33:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
