# TASK-6864: Validate bidirectional ownership in check_graph

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6862
**Assigned-to**: unassigned

---

## Context

The graph must flag omitted requirements while the planner can still correct ownership. Isolate check_graph because the wiki lists 41 impacted symbols. See §2 and §3 M2 of the approved spec.

## Scope

**Ladder**: R7 · reuses Graph and task closure at `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591` and `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`. Does NOT Exist D2 (query: `rg 'acceptance_contract' packages/ai-parrot/src/parrot/sdd`) · est. 120 LOC for M2 across all its tasks.

- Append ownership diagnostics and expose CoverageReport.

**NOT in scope** — Only the graph module. No consumers, tests, documentation, cache writes or automatic restamping.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | Append ownership diagnostics and expose CoverageReport. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pathlib import Path
from pydantic import BaseModel
```

**Planned imports** — Verify these against §3 and the creating task before use. They are unavailable on the planning base.

```python
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, parse_criteria
```

### Existing Signatures to Use

- `def check_graph(index_path: Path, root: Path) -> GraphReport` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591`.
- `class Finding(BaseModel) — level, code, tasks and message` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:94`.
- `class GraphReport(BaseModel) — findings and errors` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:103`.

Preserve `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:601-614,771-777`. Use the diagnostics in spec lines 320–323. Consume the approved M1 canonicalizer and report after TASK-6862.

### Does NOT Exist

- No acceptance_contract reader or criterion-uncovered diagnostic exists. Existing validation_contract is independent.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#Finding",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#GraphReport"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs canonical_id and parse_criteria for §5 and Covers from TASK-6862.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:296` and §6. Base checked at `ecbe0f8d46`.
- `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:776` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. Use raw index entries alongside the existing projection because _Task omits acceptance fields. Reject unsafe paths, repeated IDs and malformed values before resolving files or projecting tasks into a dictionary.
2. Compare canonical sets from exactly one Covers line in each task acceptance section and the index list. Collect sorted owners per criterion and preserve §5 order, with findings for duplicates, unknown IDs, missing tasks, empty coverage, disagreement and missing or stale digest.
3. Expose uncovered as a distinct actionable finding even on a required graph. Emit errors for required policy, a single useful warning for unmappable legacy data and no acceptance finding for briefs or hotfixes. Reject an unknown explicit policy. Invert an unambiguous legacy map for display only if lists are absent.
4. Append findings to the existing report without suppressing existing checks. Run graph regressions and manually verify a temporary required graph with zero owners, since new test code belongs to its own task.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` (MODIFY)

```python
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:776)
# occurrences: 1 (verified: grep -Fxc -- '    report.findings.extend(_check_test_contract(data, root, tasks))' packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py)
#     report.findings.extend(_check_test_contract(data, root, tasks))
# Add the following dependency to the existing imports after TASK-6862.
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, parse_criteria

# Add before check_graph, after Finding and GraphReport.
class CoverageReport(BaseModel):
    """Retain policy, canonical criteria, digest, owner lists and typed graph findings."""
    # FILL IN: strict fields and explicit distinction between invalid and uncovered — bounded by AC3


def check_acceptance(index_path: Path, root: Path) -> CoverageReport:
    """Validate contained paths, unique tasks, mapping and digest. Distinguish uncovered from invalid."""
    # FILL IN: normalize and compare owners, parse task lines and diagnose stale input — bounded by AC3 and AC4

# In check_graph, insert directly AFTER the quoted anchor, before return report.
    report.findings.extend(check_acceptance(index_path, root).findings)
```

**Why** — The projection loses ownership keys. Validate from the original entries and preserve existing graph error aggregation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` — Validate the mapping, diagnostic identity, policy and graph severity without new files (AC3).

## Acceptance Criteria

Covers: AC3, AC4

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_task_graph.py -q`

## Test Specification

Exercise the targeted regression commands and the following observable case. Append findings to the existing report without suppressing existing checks. Run graph regressions and manually verify a temporary required graph with zero owners, since new test code belongs to its own task.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6864
- Feature: sdd-acceptance
- Implementation SHA: 48b0aeed9ac22ed6ea9c02123fb806d727b3a8b0
- Closed at (UTC): 2026-12-29T12:58:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 460s · Tokens: n/a |
