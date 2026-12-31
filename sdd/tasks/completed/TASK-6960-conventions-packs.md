# TASK-6960: Load, validate and select packaged and user packs

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6957, TASK-6958, TASK-6959
**Assigned-to**: unassigned

## Context

§3 M4 · Rule packs. Validate a candidate completely before replacing a usable pack.

TASK-6957 supplies the exported StandingNote for pack validation. TASK-6958 supplies StackProfile for select_packs. TASK-6959 supplies the four YAML resources for load_packs. Changing packages/ai-parrot/pyproject.toml affects shared packaging metadata. Do not sync the shared environment.

## Scope

**Ladder**: R7 · reuses `yaml` (PyYAML) — `packages/ai-parrot/pyproject.toml:58`; `importlib.resources.files` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:57`. Does NOT Exist `parrot/sdd/conventions/` (query: `ls packages/ai-parrot/src/parrot/sdd`) · est. ~110 LOC

- Validate and select rule packs.
- Include pack resources in wheel data.
- Contract tests for load packs ships four valid packs.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/conventions/packs.py` | CREATE | Validate and select rule packs |
| `packages/ai-parrot/pyproject.toml` | MODIFY | Include pack resources in wheel data |
| `packages/ai-parrot/tests/sdd/test_conventions_packs.py` | CREATE | Contract tests for load packs ships four valid packs |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Literal
import yaml
from pydantic import BaseModel, ConfigDict, model_validator
from parrot.memory.standing import StandingNote
from parrot.flows.conventions import _glob_match  # conventions.py:62 — match `detect.any_files` globs with this
from .detect import StackProfile
import pytest
from parrot.sdd.conventions.packs import RulePack, load_packs, select_packs
from parrot.sdd.conventions.detect import StackProfile, detect_stack, tracked_files
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/conventions.py:56` · `_package_rule` · `def _package_rule(name: str) -> str:`

### Does NOT Exist

- No RulePack loader or manifest target for generated rules exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/packs.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_conventions_packs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#_package_rule"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Run exclusively. Changing packages/ai-parrot/pyproject.toml affects shared packaging metadata. Do not sync the shared environment.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Load package resources with importlib.resources.files and safe YAML. Use the actual directory to set origin and validate defaults with Template.is_valid and get_identifiers before applying a user replacement.
2. Stamp note sources and inherited globs, sort names and require all signals plus any optional tracked match so selection remains deterministic.
3. Run isolated tests with user_dir=None or a temporary directory. Verify the package-data glob includes the four YAML files and no generated rule enters the manifest.
4. Use the implicit namespace until M7 creates the declared __init__.py with all nine exports. Avoid an eager dependency on the installer.

### `packages/ai-parrot/src/parrot/sdd/conventions/packs.py` (CREATE)

```python
"""Validate and select rule packs."""

from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator
from parrot.memory.standing import StandingNote
from .detect import StackProfile


USER_PACKS_DIR: Path = Path.home() / ".parrot" / "rules" / "packs"

class PackDetect(BaseModel):
    """Required signals and optional tracked-file filters."""
    model_config = ConfigDict(extra="forbid")
    signals: list[str] = []
    any_files: list[str] = []

class RulePack(BaseModel):
    """One pack. `extra="forbid"`. Every note gets `source = f"pack:{name}@{version}"` and,
    when it declares none, the pack's `applies_to`. Every `$name` placeholder used by a note
    must have a default in `params`. Validate both rule and body with string.Template
    syntax, including `${name}`. Reject malformed placeholders. An escaped `$$` means a
    literal dollar and needs no default."""

    model_config = ConfigDict(extra="forbid")
    name: str
    version: int
    title: str
    detect: PackDetect         # signals: list[str], any_files: list[str]
    applies_to: list[str] = []
    params: dict[str, str] = {}
    notes: list[StandingNote]
    origin: Literal["package", "user"] = "package"

def load_packs(user_dir: Path | None = USER_PACKS_DIR) -> tuple[list[RulePack], list[str]]:
    """Packaged packs (`importlib.resources.files("parrot.sdd.conventions") / "packs"`), then
    user packs from `user_dir` (None disables them). Returns the packs sorted by name and a
    list of warnings. A valid user pack whose name equals a packaged pack replaces it, with a
    warning naming the pack. A file that is not safe YAML or fails validation is skipped with a
    warning and replaces nothing; never raises.
    User pack files are untrusted input: `yaml.safe_load` only."""

def select_packs(packs: Sequence[RulePack], profile: StackProfile,
                 tracked_files: Sequence[str]) -> list[RulePack]:
    """Packs whose `detect.signals` are all in `profile.signals` and whose `detect.any_files`
    is empty or matches at least one tracked file. Sorted by name."""
# FILL IN: Load package resources with importlib.resources.files and safe YAML. Use the actual directory to set origin and validate defaults with Template.is_valid and get_identifiers before applying a user replacement.
```

**Why** — Validate a candidate completely before replacing a usable pack.

### `packages/ai-parrot/pyproject.toml` (MODIFY)

- `packages/ai-parrot/pyproject.toml:1036` · occurrences: 1 (verified with `grep -Fc` for ``"parrot.sdd" = [``).

```toml
    "conventions/packs/*.yaml",
```

**Why** — The resource directory is outside the installable assets tree.

### `packages/ai-parrot/tests/sdd/test_conventions_packs.py` (CREATE)

```python
"""Contract tests for load packs ships four valid packs."""

from pathlib import Path

import pytest
from parrot.sdd.conventions.packs import RulePack, load_packs, select_packs
from parrot.sdd.conventions.detect import StackProfile, detect_stack, tracked_files


# FILL IN: user_packs fixture under tmp_path. Check both kinds of placeholders, malformed templates and literal $$ in both fields.

def test_load_packs_ships_four_valid_packs(tmp_path: Path) -> None:
    """Load packs ships four valid packs."""
    # FILL IN: the four packaged packs validate


def test_load_packs_user_pack_added_and_same_name_replaces(tmp_path: Path) -> None:
    """Load packs user pack added and same name replaces."""
    # FILL IN: new name added; same name replaces the packaged pack, with a warning and `origin == "user"`


def test_load_packs_invalid_user_pack_skipped(tmp_path: Path) -> None:
    """Load packs invalid user pack skipped."""
    # FILL IN: bad YAML and bad schema give warnings, no raise; the packaged pack of that name stays


def test_pack_placeholder_without_default_fails(tmp_path: Path) -> None:
    """Pack placeholder without default fails."""
    # FILL IN: `$x` with no param default fails validation


def test_select_packs_by_signals_and_files(tmp_path: Path) -> None:
    """Select packs by signals and files."""
    # FILL IN: all signals required; `any_files` needs one match
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `packs.py` — Validate and select rule packs. Follow M4 and the criteria below.
- [ ] `test_conventions_packs.py` — Contract tests for load packs ships four valid packs. Follow M4 and the criteria below.

## Acceptance Criteria

Covers: AC7, AC8, AC41

- [ ] Packaged resources validate, invalid user replacements preserve originals and a valid replacement reports its name and origin.
- [ ] Template checks handle escapes, missing defaults and malformed rule and body placeholders. Selection covers both signal and file filters.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_conventions_packs.py -q`

## Test Specification

- `test_load_packs_ships_four_valid_packs` — the four packaged packs validate
- `test_load_packs_user_pack_added_and_same_name_replaces` — new name added; same name replaces the packaged pack, with a warning and `origin == "user"`
- `test_load_packs_invalid_user_pack_skipped` — bad YAML and bad schema give warnings, no raise; the packaged pack of that name stays
- `test_pack_placeholder_without_default_fails` — `$x` with no param default fails validation
- `test_select_packs_by_signals_and_files` — all signals required; `any_files` needs one match

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6960
- Feature: memory-design-standing
- Implementation SHA: d89e650d6d6be48ba6962d24c84664fca5a098fe
- Closed at (UTC): 2026-12-31T20:18:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 3 (2 empty deliveries: contract lacked the _glob_match import) · Duration: 268s · Tokens: n/a |
