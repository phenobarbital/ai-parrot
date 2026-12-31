# TASK-6958: Detect tracked stack signals and configured commands

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M5 · Stack detection. A tracked census excludes ignored files and avoids model calls.

Independent work on packages/ai-parrot/src/parrot/sdd/conventions/detect.py using the approved M5 contract.

## Scope

**Ladder**: R7 · reuses `_read_pyproject` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1615`; `_git_out` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1225`; `tomllib`, `json` (stdlib). Does NOT Exist `detect_stack` (query: `grep -rl detect_stack packages/ai-parrot/src/parrot`) · est. ~150 LOC

- Detect repository stack and tool settings.
- Contract tests for detect python uv workspace.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/conventions/detect.py` | CREATE | Detect repository stack and tool settings |
| `packages/ai-parrot/tests/sdd/test_conventions_detect.py` | CREATE | Contract tests for detect python uv workspace |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from collections.abc import Sequence
import json
from pathlib import Path
import subprocess
import tomllib
from pydantic import BaseModel, ConfigDict
import pytest
from parrot.sdd.conventions.detect import StackProfile, detect_stack, tracked_files
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:1615` · `_read_pyproject` · `def _read_pyproject(root: Path) -> dict[str, Any]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1225` · `_git_out` · `def _git_out(root: Path, *args: str) -> str:`
- `packages/ai-parrot/src/parrot/sdd/config.py:102` · `SddConfig` · `class SddConfig(BaseModel):`

### Does NOT Exist

- No detect_stack or non-Python installer detector exists. _git_out alone conflates empty output with failure.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/detect.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_conventions_detect.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_read_pyproject",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_git_out",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfig"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Use the installer’s Git and TOML reading patterns locally so detection never imports the installer. Preserve None outside Git separately from an empty tracked census.
2. Derive the eight signals, sorted roots and parameter precedence from the skeleton. Ignore malformed values and unreadable files independently so one broken config cannot suppress other facts.
3. Test SddConfig.test_command precedence, mixed managers, nested manifests, root-only fallback and ignored files with no dependence on the developer checkout.

### `packages/ai-parrot/src/parrot/sdd/conventions/detect.py` (CREATE)

```python
"""Detect repository stack and tool settings."""

from collections.abc import Sequence
import json
from pathlib import Path
import subprocess
import tomllib

from pydantic import BaseModel, ConfigDict


class StackProfile(BaseModel):
    """Sorted unique signals and discovered project settings."""
    model_config = ConfigDict(extra="forbid")
    signals: list[str]
    params: dict[str, str]
    source_roots: list[str] = []
    test_roots: list[str] = []

def tracked_files(root: Path) -> list[str] | None:
    """`git ls-files` under `root` as posix paths, or None outside a git repository."""

def detect_stack(root: Path, *, files: Sequence[str] | None = None) -> StackProfile:
    """Profile `root` without a model. `files` defaults to `tracked_files(root)`; when that is
    None only root-level configuration files are read. Never raises on an unreadable or
    malformed configuration file: the signal or param is simply absent.

    Signals:
      python      pyproject.toml, setup.py or setup.cfg at the root or in a tracked path
      cython      a tracked *.pyx or *.pxd
      rust        a tracked Cargo.toml
      pyo3        a Cargo.toml with a `pyo3` dependency, or build-backend `maturin`
      svelte5     a package.json whose (dev)dependencies pin svelte major 5
      typescript  a tracked tsconfig.json
      uv          uv.lock, or a [tool.uv] table
      pnpm        pnpm-lock.yaml

    Params:
      line_length     [tool.black] line-length, else ruff `line-length` (pyproject or ruff.toml)
      format_command  "black" when [tool.black] exists
      lint_command    "ruff check" when ruff is configured (pyproject or ruff.toml)
      test_command    `SddConfig.test_command` when set, else "pytest" when pytest is configured
      package_manager "uv" | "pnpm" | both joined by ", "

    source_roots / test_roots: `packages/*/src` and `packages/*/tests` for a uv workspace,
    else `src` and `tests` when tracked.
    """
# FILL IN: Use the installer’s Git and TOML reading patterns locally so detection never imports the installer. Preserve None outside Git separately from an empty tracked census.
```

**Why** — A tracked census excludes ignored files and avoids model calls.

### `packages/ai-parrot/tests/sdd/test_conventions_detect.py` (CREATE)

```python
"""Contract tests for detect python uv workspace."""

from pathlib import Path

import pytest
import subprocess
from parrot.sdd.conventions.detect import StackProfile, detect_stack, tracked_files


# FILL IN: local git_repo fixture with tracked files, ignored decoys and configurations in nested workspace members.

def test_detect_python_uv_workspace(tmp_path: Path) -> None:
    """Detect python uv workspace."""
    # FILL IN: signals, `line_length` from `[tool.black]`, roots


def test_detect_ruff_toml_line_length_and_lint(tmp_path: Path) -> None:
    """Detect ruff toml line length and lint."""
    # FILL IN: values read from a root `ruff.toml`


def test_detect_rust_with_and_without_pyo3(tmp_path: Path) -> None:
    """Detect rust with and without pyo3."""
    # FILL IN: `pyo3` only with the dependency or maturin


def test_detect_svelte_major_version(tmp_path: Path) -> None:
    """Detect svelte major version."""
    # FILL IN: svelte 5 sets `svelte5`; svelte 4 does not


def test_detect_ignores_untracked_files(tmp_path: Path) -> None:
    """Detect ignores untracked files."""
    # FILL IN: an ignored `*.pyx` does not set `cython`


def test_detect_malformed_config_is_tolerated(tmp_path: Path) -> None:
    """Detect malformed config is tolerated."""
    # FILL IN: broken TOML or JSON: no signal, no raise


def test_detect_outside_git(tmp_path: Path) -> None:
    """Detect outside git."""
    # FILL IN: root configuration only
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `detect.py` — Detect repository stack and tool settings. Follow M5 and the criteria below.
- [ ] `test_conventions_detect.py` — Contract tests for detect python uv workspace. Follow M5 and the criteria below.

## Acceptance Criteria

Covers: AC9, AC10

- [ ] `detect_stack` sets `python`, `cython`, `rust`, `pyo3`, `svelte5`, `typescript`, `uv` and `pnpm` from tracked files and configuration only; a file ignored by git sets nothing.
- [ ] The line length and the lint, format and test commands in the profile come from the repository's configuration (`pyproject.toml`, `ruff.toml`, `sdd/config.json`), and a malformed configuration file raises nothing.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_conventions_detect.py -q`

## Test Specification

- `test_detect_python_uv_workspace` — signals, `line_length` from `[tool.black]`, roots
- `test_detect_ruff_toml_line_length_and_lint` — values read from a root `ruff.toml`
- `test_detect_rust_with_and_without_pyo3` — `pyo3` only with the dependency or maturin
- `test_detect_svelte_major_version` — svelte 5 sets `svelte5`; svelte 4 does not
- `test_detect_ignores_untracked_files` — an ignored `*.pyx` does not set `cython`
- `test_detect_malformed_config_is_tolerated` — broken TOML or JSON: no signal, no raise
- `test_detect_outside_git` — root configuration only

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6958
- Feature: memory-design-standing
- Implementation SHA: ea58b720042f3c27224ffeca8783232f831d7c73
- Closed at (UTC): 2026-12-31T19:49:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 172s · Tokens: n/a |
