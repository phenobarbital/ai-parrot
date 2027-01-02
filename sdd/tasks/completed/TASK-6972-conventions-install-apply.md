# TASK-6972: Apply the validated plan once before saving the receipt

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6971, TASK-6969
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. _apply_asset writes manifest bytes before its verb lookup. Generated verbs must never reach it.

TASK-6971 supplies _plan_install returning steps and projection in installer.py. TASK-6969 supplies _apply_conventions and GeneratedOutcome.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Consume one snapshot across preview and dispatch.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Consume one snapshot across preview and dispatch |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.sdd.conventions.generate import _apply_conventions
from typing import Sequence
from pathlib import Path
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · `install_sdd_integration` · `def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[str]:`

### Does NOT Exist

- No second receipt save or standalone regeneration call belongs in this loop.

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
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Keep config and branch checks before planning. Propagate source errors as ValueError so dry-run and real installs fail before mutations.
2. Skip all projection verbs before by_target dispatch. Apply once after seed creation with the same receipt and validated bytes, then save once. Verify independent pre-fill and warning propagation without re-rendering.
3. Run existing dry-run, seed and default overwrite tests to guard the old packaged-asset policy.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · occurrences: 1 (verified with `grep -Fc` for ``def install_sdd_integration(``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:1919` · occurrences: 1 (verified with `grep -Fc` for ``    plan = plan_install(``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:1935` · occurrences: 1 (verified with `grep -Fc` for ``        if step.target in by_target:``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:1961` · occurrences: 3 (verified with `grep -Fc` for ``    _save_receipt(root, receipt)``).
  Use this unique context inside the named target.

        _save_receipt(root, receipt)
        actions.append(f"{RECEIPT_PATH} — written; commit it with the installed files (it drives upgrades and uninstall)")
        actions.append(_test_command_warning(config) or "")

```python
def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, regenerate_conventions: bool = False, ) -> list[str]:
    """Install validated assets and generated rules, or preview without mutation."""
    from parrot.sdd.conventions.generate import _apply_conventions

    # FILL IN: retain preflight and pass through every existing planning keyword.
    plan, projection = _plan_install(
        root, hosts, keep_edits=keep_edits, hook=hook, base_branch=config.base_branch,
        dangerous_guard=dangerous_guard, sdd_coder=sdd_coder, agy_permissions=agy_permissions,
        regenerate_conventions=regenerate_conventions,
    )
    if dry_run:
        return [str(step) for step in plan] + projection.warnings
    # In the existing for step in plan loop, BEFORE manifest lookup
        if step.action in {"generate", "skip-generated", "skip-empty", "skip-too-large", "retire-generated", "refresh-index"}:
            continue
    # Immediately before the install receipt save, outside the loop
    actions.extend(_apply_conventions(root, projection, receipt))
```

**Why** — _apply_asset writes manifest bytes before its verb lookup. Generated verbs must never reach it.

### FILL IN checklist

- [ ] `installer.py` — Consume one snapshot across preview and dispatch. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC14, AC15, AC16, AC17, AC18, AC31, AC34, AC36, AC37, AC38

- [ ] The full installer never routes projection actions to the manifest writer, applies one validated snapshot and persists successful ownership changes once.
- [ ] Preview and fatal preflight change no files. The packaged asset keep_edits default and seed lifetime remain compatible.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_dry_run_changes_nothing -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_seeds_written_once_never_overwritten_or_removed -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_edited_file_overwritten_by_default_kept_with_keep_edits -q`

## Test Specification

Run existing dry-run, seed and default overwrite tests to guard the old packaged-asset policy.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6972
- Feature: memory-design-standing
- Implementation SHA: cfa74a253f40adbdd04f79fcc3e23df59db91329
- Closed at (UTC): 2026-12-31T20:52:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 266s · Tokens: n/a |
