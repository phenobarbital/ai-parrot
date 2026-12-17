# TASK-6539: Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6533, TASK-6534, TASK-6535, TASK-6536, TASK-6537, TASK-6538
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6533 defines admission, TASK-6534 captures layers, TASK-6535 registers both tools, TASK-6536 verifies transfer, TASK-6537 enforces retention and TASK-6538 defines host steps.

## Scope

**Ladder**: R7 · reuses cleanup, gap D in §6 · est. 90 LOC (M5 total, AC7–8, retention guard and workflow)

Use sdd/templates/techwiki-page.md to update the existing page in place. Preserve frontmatter and unrelated guidance. Document valid declarations, error codes, argument and receipt examples, partial recovery, restart ownership, metrics and troubleshooting. Correct the existing fidelity_violation and orphan instructions. Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Operator reference |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No Python imports. Existing outcome table at wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:248. Use the actual registered tools from TASK-6535.

### Existing Signatures to Use

Preserve existing file format and host-specific frontmatter. Existing outcome table at wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:248. Use the actual registered tools from TASK-6535.

### Does NOT Exist

The existing outcome table lacks verified recovery and restart instructions.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Use sdd/templates/techwiki-page.md to update the existing page in place. Preserve frontmatter and unrelated guidance.

Document valid declarations, error codes, argument and receipt examples, partial recovery, restart ownership, metrics and troubleshooting. Correct the existing fidelity_violation and orphan instructions.

Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

## Implementation Blueprint

### Steps (in order)

1. Use sdd/templates/techwiki-page.md to update the existing page in place. Preserve frontmatter and unrelated guidance.
2. Document valid declarations, error codes, argument and receipt examples, partial recovery, restart ownership, metrics and troubleshooting. Correct the existing fidelity_violation and orphan instructions.
3. Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)

Anchor `# sdd-worker as orchestrator of parallel sdd-coder seats (FEAT-549)` (wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:5). Occurrences: 1, verified with grep -Fc.

Use sdd/templates/techwiki-page.md to update the existing page in place. Preserve frontmatter and unrelated guidance. Document valid declarations, error codes, argument and receipt examples, partial recovery, restart ownership, metrics and troubleshooting. Correct the existing fidelity_violation and orphan instructions. Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] The wiki covers the complete operator sequence and passes the configured documentation check.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] The wiki covers the complete operator sequence and passes the configured documentation check.
- [ ] Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/sdd-coder-delivery-recovery.spec.md --root .`

## Test Specification

The wiki covers the complete operator sequence and passes the configured documentation check.

Walk through the zero-commit fixture with a reusable test and forbidden edit. Describe how to verify the transfer and distinguish contract defects from model faults.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6539
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: 692181ae7cc791f93fff90bfa9236736c09cd072
- Closed at (UTC): 2026-12-17T00:56:57+00:00
- Fix commits: 692181ae7cc791f93fff90bfa9236736c09cd072

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| deviation | Coder doc invented unimplemented API (5 decisions, per_path_records, recovery_unavailable); orchestrator rewrote the section against the code (692181ae7c). feedback coder-feedback:f769c3226ef32f79c90cb118. |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 63s · Tokens: 789k/4k |
