# TASK-6980: Verify rule coverage and clean-checkout regeneration

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6979
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

TASK-6979 supplies the migrated receipt, notes and three generated copies.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- Contract tests for migration keeps every rule.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_conventions_migration.py` | CREATE | Contract tests for migration keeps every rule |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pathlib import Path
import pytest
import json
import subprocess
from hashlib import sha256
from parrot.sdd.installer import install_sdd_integration
from parrot.memory.standing.cli import standing
from click.testing import CliRunner
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · `install_sdd_integration` · `def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[str]:`

### Does NOT Exist

- No migration fixture or RETIRED inventory exists. Never run installation against the shared primary checkout.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_conventions_migration.py",
      "action": "CREATE"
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

1. Read git show 10806db002:.agent/rules/codebase-conventions.md to build a static inventory. Require all fingerprints except exactly the three retired import rows and verify language coverage.
2. Use a fresh disposable checkout with an isolated home and package-only packs. Check lint, initial hashes and origin/version. Change one active project note, install without force and assert all copies and hashes refresh, unrelated metadata survives and a second install is stable.
3. Check the package title, ai-parrot fingerprint and neutral fallback separately to prevent an empty repository receiving local policy.

### `packages/ai-parrot/tests/sdd/test_conventions_migration.py` (CREATE)

```python
"""Contract tests for migration keeps every rule."""

from pathlib import Path

import pytest
import json
import subprocess
from hashlib import sha256
from parrot.sdd.installer import install_sdd_integration
from parrot.memory.standing.cli import standing
from click.testing import CliRunner


RETIRED: list[str] = ["requests", "starlette", "langchain"]
# FILL IN: one short distinctive fingerprint per original bullet and data row, including each retired row.
# Compare the regenerated rule against a static inventory, never against itself.

def test_migration_keeps_every_rule(tmp_path: Path) -> None:
    """Migration keeps every rule."""
    # FILL IN: every fingerprint of the pre-migration file is in the regenerated file, or in `RETIRED`


def test_repository_store_lints_clean(tmp_path: Path) -> None:
    """Repository store lints clean."""
    # FILL IN: this repository's `sdd/standing/` passes `lint_store` with no error


def test_migration_refreshes_from_clean_checkout(tmp_path: Path) -> None:
    """Migration refreshes from clean checkout."""
    # FILL IN: committed receipt matches all three copies. A note change refreshes them without force and preserves unrelated receipt data
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `test_conventions_migration.py` — Contract tests for migration keeps every rule. Follow M12 and the criteria below.

## Acceptance Criteria

Covers: AC28, AC29, AC30, AC40, AC42

- [ ] In this repository the three copies of `codebase-conventions.md` are generated, byte-identical and at most 8,000 bytes.
- [ ] Every bullet and table row of the pre-migration conventions file is present in the regenerated file, except the three import rows of "Forbidden", which are listed as retired.
- [ ] This repository's `sdd/standing/` passes lint with no error.
- [ ] The tracked receipt matches all three migrated copies and records the selected packs. In a fresh checkout a changed note refreshes all copies and hashes without regeneration flags and preserves unrelated receipt entries.
- [ ] The package fallback includes `# Codebase conventions` and an ai-parrot-specific rule. A checkout without a local rule still receives the neutral block.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_conventions_migration.py -q`

## Test Specification

- `test_migration_keeps_every_rule` — every fingerprint of the pre-migration file is in the regenerated file, or in `RETIRED`
- `test_repository_store_lints_clean` — this repository's `sdd/standing/` passes `lint_store` with no error
- `test_migration_refreshes_from_clean_checkout` — committed receipt matches all three copies. A note change refreshes them without force and preserves unrelated receipt data

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6980
- Feature: memory-design-standing
- Implementation SHA: 63b19c25d08c9ef52bbdc70a57ed7c3b55918c96
- Closed at (UTC): 2027-01-01T01:46:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 317s · Tokens: 138375 (subagent total) |
