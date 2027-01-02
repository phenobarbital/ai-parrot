# TASK-6962: Validate extra conventions paths in SddConfig

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M10 · Extra targets setting. Validate raw strings first because path normalization erases empty and dot segments.

Independent work on packages/ai-parrot/src/parrot/sdd/config.py using the approved M10 contract.

## Scope

**Ladder**: R6 · reuses `SddConfig` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:102` · est. ~22 LOC

- Add the extra target field and validator.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | Add the extra target field and validator |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pydantic import Field, field_validator
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/config.py:102` · `SddConfig` · `class SddConfig(BaseModel):`
- `packages/ai-parrot/src/parrot/sdd/config.py:40` · `ProcedureSettings._relative_skill_directories` · `def _relative_skill_directories(cls, values: list[str]) -> list[str]:`

### Does NOT Exist

- No conventions_extra_targets exists. This model has no repository root for resolving aliases.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/config.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfig",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#ProcedureSettings._relative_skill_directories"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Insert the field in SddConfig after model_config. Reject absolute or drive-qualified paths, backslashes, empty or dot components, parents, non-.md suffixes and duplicates without reordering entries.
2. Reject Git metadata, sdd/standing itself and descendants, and both built-in rule locations. Raise ValueError naming the offender so load_sdd_config reports SddConfigError. Leave resolved aliases and manifest ownership to M7.

### `packages/ai-parrot/src/parrot/sdd/config.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/config.py:102` · occurrences: 1 (verified with `grep -Fc` for ``class SddConfig(BaseModel):``).

```python
    conventions_extra_targets: list[str] = Field(default_factory=list)

    @field_validator("conventions_extra_targets")
    @classmethod
    def _validate_conventions_extra_targets(cls, values: list[str]) -> list[str]:
        """Require distinct normalized repository-relative Markdown paths."""
        # FILL IN: reject unsafe raw components and reserved locations before normalization.
```

**Why** — Validate raw strings first because path normalization erases empty and dot segments.

### FILL IN checklist

- [ ] `config.py` — Add the extra target field and validator. Follow M10 and the criteria below.

## Acceptance Criteria

Covers: AC26, AC36

- [ ] The model accepts distinct normalized Markdown paths in order, rejects raw unsafe or reserved spellings and identifies the offending entry. Existing configurations default to an empty list.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_config.py -q`

## Test Specification

Construct the model with an empty list and a package-copy path. Check rejection of duplicate, absolute, parent, dot, reserved and backslash entries. Run the existing configuration suite to verify defaults and extra-field rejection.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6962
- Feature: memory-design-standing
- Implementation SHA: 22a847d26035f923a1b4732508d997b1bd586280
- Closed at (UTC): 2026-12-31T19:49:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: unknown · Tokens: n/a |
