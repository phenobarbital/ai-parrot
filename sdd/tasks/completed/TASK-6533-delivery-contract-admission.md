# TASK-6533: Validate implementation targets before seat allocation

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. Owns the first engine.py edit. Reads existing task files and fidelity parser only.

## Scope

**Ladder**: R2 · reuses parse_task_files — verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:43 · est. 45 LOC (M1 total, AC1, admission checks)

Use the authoritative brief/index lookup in plan (1978), prepare_native (2523), run_chunk (4978) and _reserve_native_attempt (2605). Validate the whole requested chunk before any launch to avoid partial charges. Compare the fresh task digest and authorized target set before each retry and consolidation. Reject drift and request replanning. Preserve read-only inspection. Return the file, section, offending task IDs and a corrected declaration example. Check a prose-only brief, valid bullets/table and mixed direct chunk with a counting dispatcher. Add permanent regression cases with the new M2 test file, as R2 permits no CREATE here.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Engine lifecycle |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Source root packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/ (parrot.flows.dev_loop.sdd_coder). fidelity.py:43 parse_task_files(task_md: str) -> List[str]. SddCoderEngine at engine.py:498 owns plan:1978, prepare_native:2523 and run_chunk:4978.

### Existing Signatures to Use

fidelity.py:43 parse_task_files(task_md: str) -> List[str]. SddCoderEngine at engine.py:498 owns plan:1978, prepare_native:2523 and run_chunk:4978.

### Does NOT Exist

No admission guard currently rejects zero declared paths before launch.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#parse_task_files"
  ]
}
```

## Implementation Notes

Use the same task lookup and parser for briefs and indexed tasks. Surface invalid tasks individually in plan. Re-read before run_chunk, prepare_native and retry reservations, including direct calls bypassing plan. Reject a mixed direct chunk before any launch, identifying offending IDs. Treat every implementation dispatch as requiring at least one concrete permitted path. Read-only inspection remains available. Require one backticked repo-relative file per table row or dash bullet. Reject ambiguous multiple targets, traversal, absolute paths, globs and protected paths. Return task path, section and a valid example. Never infer permissions from prose or from the attempted diff. Only the task owner may correct the declaration. Bind the normalized target set and task content digest to the attempt. A changed contract requires replanning and fresh checks.

## Implementation Blueprint

#### Interface Skeletons

```python
def _require_contract(task_md: str) -> tuple[str, ...]:
    """Validate declared paths before allocation or raise invalid_task_contract without charging a seat."""
```

Reuse parse_task_files (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:43). No attempt, model suspension, feedback or retry charge on invalid input.

### Steps (in order)

1. Use the authoritative brief/index lookup in plan (1978), prepare_native (2523), run_chunk (4978) and _reserve_native_attempt (2605). Validate the whole requested chunk before any launch to avoid partial charges.
2. Compare the fresh task digest and authorized target set before each retry and consolidation. Reject drift and request replanning. Preserve read-only inspection. Return the file, section, offending task IDs and a corrected declaration example.
3. Check a prose-only brief, valid bullets/table and mixed direct chunk with a counting dispatcher. Add permanent regression cases with the new M2 test file, as R2 permits no CREATE here.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Anchor `async def cleanup(` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545). Occurrences: 1, verified with grep -Fc.

Use the authoritative brief/index lookup in plan (1978), prepare_native (2523), run_chunk (4978) and _reserve_native_attempt (2605). Validate the whole requested chunk before any launch to avoid partial charges.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] Valid inputs still dispatch. Invalid inputs never allocate a worktree or penalize a seat.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] Valid inputs still dispatch. Invalid inputs never allocate a worktree or penalize a seat.
- [ ] Check a prose-only brief, valid bullets/table and mixed direct chunk with a counting dispatcher. Add permanent regression cases with the new M2 test file, as R2 permits no CREATE here.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

test_contract_admission — Prose-only hotfix, malformed and protected targets block before allocation. Valid table and bullet tasks pass on both entry points.

Check a prose-only brief, valid bullets/table and mixed direct chunk with a counting dispatcher. Add permanent regression cases with the new M2 test file, as R2 permits no CREATE here.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6533
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: d8aefa793dfd371602f7f7bedbea4a3d6747fc9d
- Closed at (UTC): 2026-12-16T17:34:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| known_gap | invalid_task_contract is not in models.ERROR_CODES; plan-time blocks use complexity_contract_invalid with details.contract_code. TASK-6534 (owns models.py) must add it. Counting-dispatcher regression tests belong to TASK-6534. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 302s · Tokens: n/a |
