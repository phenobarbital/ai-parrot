# TASK-6971: Add validated conventions actions to install previews

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6969, TASK-6968
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. The installer needs the same immutable evidence as preview. Replanning after asset changes would invalidate ownership decisions.

TASK-6969 supplies _plan_conventions and GeneratedOutcome. TASK-6968 supplies receipt fields and earlier installer.py edit.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Extend PlanAction and share read-only install planning.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Extend PlanAction and share read-only install planning |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.sdd.conventions.generate import _ProjectionPlan, _plan_conventions
from typing import Sequence
from pathlib import Path
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:150` · `PlanAction` · `PlanAction = Literal[`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1139` · `plan_install` · `def plan_install( root: Path, hosts: Sequence[str], *, keep_edits: bool = False, hook: str = GUARD_HOOK_LINE, base_branch: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[PlannedAction]:`

### Does NOT Exist

- PlanAction is a closed Literal. FileState still describes manifest assets only.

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
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#PlanAction",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#plan_install"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Move existing pure planning into private _plan_install with the extended keyword list. Keep selection, host validation and keep_edits unchanged so packaged assets retain their policy. During this intermediate change, never let a newly emitted step reach an unsafe manifest destination. The next installer change consumes the snapshot.
2. Add all projection steps and expose warnings for dry-run without touching disk. Return the plan plus validated snapshot internally. Test the public list and verify planning aborts on invalid sources before dispatch.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/installer.py:150` · occurrences: 1 (verified with `grep -Fc` for ``PlanAction = Literal[``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:1139` · occurrences: 1 (verified with `grep -Fc` for ``def plan_install(``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:1174` · occurrences: 1 (verified with `grep -Fc` for ``    plan.append(PlannedAction(action="gitignore", target=".gitignore"))``).

```python
# Add these six members to PlanAction
"generate", "skip-generated", "skip-empty", "skip-too-large", "retire-generated", "refresh-index",
def plan_install( root: Path, hosts: Sequence[str], *, keep_edits: bool = False, hook: str = GUARD_HOOK_LINE, base_branch: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, regenerate_conventions: bool = False, ) -> list[PlannedAction]:
    """Preview validated asset and projection steps without writing."""
    # FILL IN: forward every keyword to private _plan_install and return only its public steps.
# Keep the existing plan builder under the private name below.
# Import _ProjectionPlan only for annotations to avoid an eager cycle.
def _plan_install(
    root: Path, hosts: Sequence[str], *, keep_edits: bool = False, hook: str = GUARD_HOOK_LINE,
    base_branch: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True,
    agy_permissions: bool = True, regenerate_conventions: bool = False,
) -> tuple[list[PlannedAction], "_ProjectionPlan"]:
    """Return all preview steps plus the snapshot used by application."""
    # FILL IN: keep asset classification and insert the following before the gitignore step.
    from parrot.sdd.conventions.generate import _plan_conventions
    projection = _plan_conventions(root, hosts, receipt, regenerate=regenerate_conventions)
    plan.extend(PlannedAction(**outcome.model_dump()) for outcome in projection.outcomes)
# FILL IN: return (plan, projection) after all existing steps.
```

**Why** — The installer needs the same immutable evidence as preview. Replanning after asset changes would invalidate ownership decisions.

### FILL IN checklist

- [ ] `installer.py` — Extend PlanAction and share read-only install planning. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC14, AC36, AC37, AC38

- [ ] Public planning returns ordered PlannedAction values for all six outcomes and existing asset steps. It validates before mutation, preserves keep_edits and carries a single private projection snapshot.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_dry_run_changes_nothing -q`

## Test Specification

Add all projection steps and expose warnings for dry-run without touching disk. Return the plan plus validated snapshot internally. Test the public list and verify planning aborts on invalid sources before dispatch.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6971
- Feature: memory-design-standing
- Implementation SHA: 8d6835cfb6c89cbabdfb95eaf158ebb79943bcf4
- Closed at (UTC): 2026-12-31T20:42:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 301s · Tokens: n/a |
