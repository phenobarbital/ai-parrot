# TASK-6531: Exercise pre-edit ordering, output rules and host parity

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6526, TASK-6527, TASK-6528, TASK-6529, TASK-6530
**Assigned-to**: unassigned

## Context

Marker presence alone can pass when the rule is only in the footer. Exercise placement and distribution.

## Scope

**Ladder**: R2 · reuses Existing suite verified: `tests/sdd_scripts/test_necessity_ladder_contract.py:66` · est. 35 LOC · M7 Contracts and docs · G6 · Tests and wiki examples

Only the existing contract suite. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/sdd_scripts/test_necessity_ladder_contract.py` | MODIFY | Add two section-aware regression tests |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

Existing `from pathlib import Path` at `tests/sdd_scripts/test_necessity_ladder_contract.py:3`. No new imports.

### Existing Signatures to Use

- `def _read(rel: str) -> str:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:32`
- `def _body(text: str) -> str:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:37`
- `def _section(text: str, heading: str) -> str:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:45`
- `def _assert_contains(text: str, markers: tuple[str, ...], where: str) -> None:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:54`
- `def _assert_order(text: str, markers: tuple[str, ...], where: str) -> None:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:60`
- `class TestNecessityLadderContract:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:66`

### Does NOT Exist

Neither of the two §3 M7 test methods exists at this base. No live model fixtures.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/sdd_scripts/test_necessity_ladder_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#_read",
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#_body",
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#_section",
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#_assert_contains",
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#_assert_order",
    "sym:tests/sdd_scripts/test_necessity_ladder_contract.py#TestNecessityLadderContract"
  ]
}
```

## Implementation Notes

Needs TASK-6526 for .claude/commands/sdd-reuse-first.md and skill manifest. Needs TASK-6527 for .claude/commands/sdd-start.md direct execution hook. Needs TASK-6528 for .claude/agents/sdd-coder.md bounded fallback. Needs TASK-6529 for .claude/agents/code-reviewer.md review checks. Needs TASK-6530 for .claude/rules/codebase-conventions.md catalog. Only the existing contract suite.

## Implementation Blueprint

### Steps (in order)

1. Use the existing test helpers and the two §3 M7 method signatures. Check the command, adapter and each installed target. Compare source and packaged bytes and verify manifest host mappings.
2. Scope checks to real sections. Verify pre-edit ordering, JSON summary, worker handoff, reviewer safeguards, catalog and seed isolation. Remove or move an instruction in memory to prove a footer-only match fails.
3. Run the whole contract file and asset check. Record the §4 behavioral replay separately from static tests at feature acceptance.

### `tests/sdd_scripts/test_necessity_ladder_contract.py` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: tests/sdd_scripts/test_necessity_ladder_contract.py:66)
class TestNecessityLadderContract:
```

**FILL IN**: Add two section-aware regression tests. Preserve surrounding rules and apply the ordered steps above.

```python
    def test_reuse_first_procedure(self) -> None:
        """Check rung order, required evidence, safeguards and scope conflict handling."""

    def test_reuse_first_delivery(self) -> None:
        """Check pre-edit ordering, output constraints, review coverage and packaged parity."""
```

**Why**: Marker presence alone can pass when the rule is only in the footer. Exercise placement and distribution.

### FILL IN checklist

- [ ] Use the existing test helpers and the two §3 M7 method signatures. Check the command, adapter and each installed target. Compare source and packaged bytes and verify manifest host mappings.
- [ ] Scope checks to real sections. Verify pre-edit ordering, JSON summary, worker handoff, reviewer safeguards, catalog and seed isolation. Remove or move an instruction in memory to prove a footer-only match fails.
- [ ] Run the whole contract file and asset check. Record the §4 behavioral replay separately from static tests at feature acceptance.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC1–7. Both new methods catch a missing or misplaced instruction and a divergent mirror. All seven existing tests remain green.
- [ ] AC6. Record baseline drift separately. Document observed and unexecuted cases and avoid claiming model behavior from string checks.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py -q`

## Test Specification

Run the complete test file. For feature acceptance use disposable worktrees and at least one local worker and one delegated coder. Record input, seat, searches, changed paths, summary and verdict.

| Scenario | Expected observation |
|---|---|
| Legacy task, inherited method and one caller | R2 cites the method and caller, no new helper, affected fixture checked. |
| Mandatory CREATE duplicates a service | STOP before edits, owner receives proposed correction, clean diff, no success. Reconciled task resumes with a new check. |
| Brief with one config change | R6 after checking R2–R5, no wrapper or new config surface. |
| Similar helper loses authorization checks | Reject unsafe candidate, preserve validation and add a focused negative test for the uncovered behavior. |
| Partial coverage, new branch needed | Reuse existing path, justify only the R7 gap, exercise both outcomes, record any bounded shortcut. |
| Delegation with inaccessible source or a stale retry | Use permitted reads, refresh changed evidence or STOP. No invented search result or invalid JSON. |
| Duplicate logic inside an allowed file | Reviewer identifies both locations even below the LOC estimate. A distinct lifecycle is a valid reason to reject reuse. |

Additional required asset check: `python scripts/sdd/check_asset_sync.py --check`. Compare to baseline. Static checks do not prove execution behavior.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note


- Task: TASK-6531
- Feature: sdd-worker-reuse-first
- Implementation SHA: e2b29c6ad412eae9c0449b7d6268d10d406983bc
- Closed at (UTC): 2026-12-17T00:40:02+00:00
- Fix commits: e2b29c6ad412eae9c0449b7d6268d10d406983bc

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 170s · Tokens: 1241241 in / 4473 out |
