# TASK-6970: Test projection ownership, races and empty renders

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6969, TASK-6968
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

TASK-6969 supplies plan_conventions, generate_conventions and prefill_seed. TASK-6968 supplies load_receipt with both new keys.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Contract tests for generate writes missing targets and records hashes.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_conventions_generate.py` | CREATE | Contract tests for generate writes missing targets and records hashes |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pathlib import Path
import pytest
from hashlib import sha256
from parrot.sdd.installer import load_receipt, _save_receipt
from parrot.sdd.conventions.generate import plan_conventions, generate_conventions, prefill_seed
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:289` · `load_receipt` · `def load_receipt(root: Path) -> dict[str, Any]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:336` · `_save_receipt` · `def _save_receipt(root: Path, receipt: dict[str, Any]) -> None:`

### Does NOT Exist

- No generation test suite exists. Do not patch the real home directory or rely on its packs.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_conventions_generate.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#load_receipt",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_save_receipt"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Compare actual bytes and receipt hashes for missing, owned, edited and foreign rules with both flag values. Include a failed write and a changed-after-plan file so a stale plan cannot acquire ownership.
2. Distinguish empty, invalid and oversized inputs. Assert selected-only retirement, stale hash cleanup, no symlink writes, independent seed ownership, and exact metadata round trips.

### `packages/ai-parrot/tests/sdd/test_conventions_generate.py` (CREATE)

```python
"""Contract tests for generate writes missing targets and records hashes."""

from pathlib import Path

import pytest
from hashlib import sha256
from parrot.sdd.installer import load_receipt, _save_receipt
from parrot.sdd.conventions.generate import plan_conventions, generate_conventions, prefill_seed


# FILL IN: use only isolated repositories, user_packs=None and controlled race injection between planning and apply.

def test_generate_writes_missing_targets_and_records_hashes(tmp_path: Path) -> None:
    """Generate writes missing targets and records hashes."""
    # FILL IN: files, `generated` and `packs` in the receipt


def test_generate_refreshes_unedited_file(tmp_path: Path) -> None:
    """Generate refreshes unedited file."""
    # FILL IN: recorded hash equals disk → rewritten


def test_generate_skips_edited_file_with_warning(tmp_path: Path) -> None:
    """Generate skips edited file with warning."""
    # FILL IN: bytes unchanged; warning line


def test_generate_skips_hand_written_file_with_warning(tmp_path: Path) -> None:
    """Generate skips hand written file with warning."""
    # FILL IN: never recorded → untouched


def test_generate_regenerate_flag_overwrites(tmp_path: Path) -> None:
    """Generate regenerate flag overwrites."""
    # FILL IN: both cases replaced


def test_generate_refuses_symlink_and_outside_root(tmp_path: Path) -> None:
    """Generate refuses symlink and outside root."""
    # FILL IN: nothing written through either


def test_generate_nothing_detected_writes_nothing(tmp_path: Path) -> None:
    """Generate nothing detected writes nothing."""
    # FILL IN: `skip-empty`; neutral block still served


def test_retire_preserves_unowned_and_edited_files(tmp_path: Path) -> None:
    """Retire preserves unowned and edited files."""
    # FILL IN: empty render preserves edits, foreign targets, aliases and unselected targets even with regeneration


def test_invalid_or_oversized_is_not_empty(tmp_path: Path) -> None:
    """Invalid or oversized is not empty."""
    # FILL IN: failed validation or budget overflow cannot retire rules or advance generated hashes


def test_generation_rechecks_ownership(tmp_path: Path) -> None:
    """Generation rechecks ownership."""
    # FILL IN: a target changed after planning survives apply with a warning


def test_load_receipt_keeps_generated_and_packs(tmp_path: Path) -> None:
    """Load receipt keeps generated and packs."""
    # FILL IN: round trip through `_save_receipt`


def test_prefill_seed_only_while_unedited(tmp_path: Path) -> None:
    """Prefill seed only while unedited."""
    # FILL IN: seed filled; edited file untouched; own pre-fill refreshed
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `test_conventions_generate.py` — Contract tests for generate writes missing targets and records hashes. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC13, AC14, AC15, AC16, AC17, AC18, AC31, AC38

- [ ] Every specified standalone case passes with actual byte and receipt assertions, isolated user packs and no real-home reads.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_conventions_generate.py -q`

## Test Specification

- `test_generate_writes_missing_targets_and_records_hashes` — files, `generated` and `packs` in the receipt
- `test_generate_refreshes_unedited_file` — recorded hash equals disk → rewritten
- `test_generate_skips_edited_file_with_warning` — bytes unchanged; warning line
- `test_generate_skips_hand_written_file_with_warning` — never recorded → untouched
- `test_generate_regenerate_flag_overwrites` — both cases replaced
- `test_generate_refuses_symlink_and_outside_root` — nothing written through either
- `test_generate_nothing_detected_writes_nothing` — `skip-empty`; neutral block still served
- `test_retire_preserves_unowned_and_edited_files` — empty render preserves edits, foreign targets, aliases and unselected targets even with regeneration
- `test_invalid_or_oversized_is_not_empty` — failed validation or budget overflow cannot retire rules or advance generated hashes
- `test_generation_rechecks_ownership` — a target changed after planning survives apply with a warning
- `test_load_receipt_keeps_generated_and_packs` — round trip through `_save_receipt`
- `test_prefill_seed_only_while_unedited` — seed filled; edited file untouched; own pre-fill refreshed

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6970
- Feature: memory-design-standing
- Implementation SHA: bc22b805669921e553ee2710a417e44d147bf306
- Closed at (UTC): 2026-12-31T20:39:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 195s · Tokens: n/a |
