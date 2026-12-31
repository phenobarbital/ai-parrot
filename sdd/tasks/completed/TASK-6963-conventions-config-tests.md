# TASK-6963: Exercise the extra target configuration boundary

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6962
**Assigned-to**: unassigned

## Context

§3 M10 · Extra targets setting. Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

TASK-6962 supplies SddConfig.conventions_extra_targets.

## Scope

**Ladder**: R6 · reuses `SddConfig` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:102` · est. ~22 LOC

- Regression cases for extra targets reject absolute and parent.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_config.py` | MODIFY | Regression cases for extra targets reject absolute and parent |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pathlib import Path
import pytest
from parrot.sdd.config import SddConfigError, load_sdd_config
```

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_config.py:35` · `_repo` · `def _repo(tmp_path: Path, config: dict | str | None = None) -> Path:`
- `packages/ai-parrot/tests/sdd/test_config.py:60` · `test_extra_keys_rejected` · `def test_extra_keys_rejected() -> None:`
- `packages/ai-parrot/src/parrot/sdd/config.py:22` · `SddConfigError` · `class SddConfigError(ValueError):`
- `packages/ai-parrot/src/parrot/sdd/config.py:361` · `load_sdd_config` · `def load_sdd_config(root: Path | None = None) -> SddConfig:`

### Does NOT Exist

- There is no filesystem collision check at model load. Do not create a new test module.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_config.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_config.py#_repo",
    "sym:packages/ai-parrot/tests/sdd/test_config.py#test_extra_keys_rejected",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfigError",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Reuse _repo and load_sdd_config to check a valid ordered list, defaults and rejected raw paths so the loader error boundary is exercised. Check the direct SddConfig constructor as well as the wrapped SddConfigError.
2. Parameterize duplicate entries, drive paths, empty components, slashes, dots, Git and standing paths, both built-ins and wrong suffixes. Assert the error identifies the entry.

### `packages/ai-parrot/tests/sdd/test_config.py` (MODIFY)

- `packages/ai-parrot/tests/sdd/test_config.py:60` · occurrences: 1 (verified with `grep -Fc` for ``def test_extra_keys_rejected() -> None:``).

```python
def test_extra_targets_reject_absolute_and_parent(tmp_path: Path) -> None:
    """Extra targets reject absolute and parent."""
    # FILL IN: `conventions_extra_targets` rejects an absolute path and a parent segment


def test_extra_targets_reject_reserved_paths(tmp_path: Path) -> None:
    """Extra targets reject reserved paths."""
    # FILL IN: loading the repository config rejects duplicates, non-normalized paths, built-in copies, Git metadata and standing paths
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `test_config.py` — Regression cases for extra targets reject absolute and parent. Follow M10 and the criteria below.

## Acceptance Criteria

Covers: AC26, AC36

- [ ] The two new tests exercise both direct model and config file errors, including built-ins and standing paths.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_config.py -q`

## Test Specification

- `test_extra_targets_reject_absolute_and_parent` — `conventions_extra_targets` rejects an absolute path and a parent segment
- `test_extra_targets_reject_reserved_paths` — loading the repository config rejects duplicates, non-normalized paths, built-in copies, Git metadata and standing paths

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6963
- Feature: memory-design-standing
- Implementation SHA: 0e769df72a39fac621bfd309c12ce149661e6018
- Closed at (UTC): 2026-12-31T20:05:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 101s · Tokens: n/a |
