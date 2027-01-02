# TASK-6973: Report drift between selected and recorded packs

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6972, TASK-6960, TASK-6958
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. Compare metadata instead of rendered prose so user pack replacements and removals are visible.

TASK-6972 supplies preceding installer.py edit and persisted pack selection. TASK-6960 supplies load_packs and select_packs. TASK-6958 supplies tracked_files and detect_stack.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Extend project_conventions_gaps.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Extend project_conventions_gaps |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.sdd.conventions.detect import detect_stack, tracked_files
from parrot.sdd.conventions.packs import load_packs, select_packs
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:1730` · `project_conventions_gaps` · `def project_conventions_gaps(root: Path) -> tuple[str, str] | None:`

### Does NOT Exist

- No stack-drift cause exists. Avoid generating or linting the store as part of this diagnostic.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/installer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#project_conventions_gaps"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

### Steps (in order)

1. Keep the existing missing-rule and unfilled-template checks, joined causes, tuple return and non-throwing read-only behavior.
2. Append “the detected stack differs from the generated conventions” only on a real difference. Verify no drift for an empty selection and absent metadata, and drift for a newly tracked stack.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/installer.py:1730` · occurrences: 1 (verified with `grep -Fc` for ``def project_conventions_gaps(root: Path) -> tuple[str, str] | None:``).

```python
# Inside the existing read-only try block, after seed checks
from parrot.sdd.conventions.detect import detect_stack, tracked_files
from parrot.sdd.conventions.packs import load_packs, select_packs
paths = tracked_files(root)
selected = select_packs(load_packs()[0], detect_stack(root, files=paths), paths or ())
# FILL IN: compare name, version and origin with receipt packs. Append the §3 cause on mismatch.
```

**Why** — Compare metadata instead of rendered prose so user pack replacements and removals are visible.

### FILL IN checklist

- [ ] `installer.py` — Extend project_conventions_gaps. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC19

- [ ] After a new stack appears in the repository, `project_conventions_gaps` reports that the detected stack differs from the generated conventions.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_project_conventions_gaps_none_when_filled -q`
- `pytest packages/ai-parrot/tests/self_/test_doctor_sdd.py::test_project_conventions_check_is_informational -q`

## Test Specification

Append “the detected stack differs from the generated conventions” only on a real difference. Verify no drift for an empty selection and absent metadata, and drift for a newly tracked stack.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6973
- Feature: memory-design-standing
- Implementation SHA: d4fa505d47d46b7f0da9143a36aed8a7c05a04bc
- Closed at (UTC): 2026-12-31T20:58:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 155s · Tokens: n/a |
