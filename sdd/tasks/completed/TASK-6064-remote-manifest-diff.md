# TASK-6064: Remote manifest and fail-closed diff validation (antigravity_remote)

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (G7, AC-12). The `remote_sync` bridge (TASK-6066) lets the managed agent work in a remote sandbox
and brings changes back. Before **anything** is downloaded or written locally, the remote tree must be compared to a
baseline and every unsafe change must block the whole application. This module is that gate: pure, SDK-free and
fully unit-testable.

---

## Scope

**Ladder**: R7 · reuses `hashlib` (stdlib) · est. 170 LOC

- Create `dispatchers/antigravity_remote.py` with `PROJECT_ROOT`, `SCRATCH_ROOT`, `RemoteFidelityError`,
  `RemoteEntry`, `RemoteManifest`, `RemoteDiff`, `build_baseline`, `diff_manifests`, `validate_remote_diff`.
- Create `test_antigravity_remote_manifest.py`.

**NOT in scope**: building a remote manifest from the provider listing, downloads, environment calls (TASK-6066).
Declared deletions — always rejected as `unsupported_deletion` (spec §7 Known Shortcuts).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | CREATE | Manifest models + diff/validation |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError   # used at dispatchers/google_coding.py:33-43
```

### Existing Signatures to Use
```python
# dispatchers/_shared.py
class DispatchExecutionError(Exception)     # base of every dispatch failure; plain Exception subclass with a message
```

### Does NOT Exist
- ~~`parrot.flows.dev_loop.dispatchers.antigravity_remote`~~ — created here
- ~~any remote manifest helper (`RemoteManifest`, "baseline manifest")~~ — none in the repo today
- ~~a hash field in provider listing items~~ — unverified; this module never parses provider listings

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/_shared.py#DispatchExecutionError"
  ]
}
```

---

## Implementation Notes

### Key Constraints (trust boundary — spec §3 M5, §4c "Never cut")
- Paths are normalized POSIX, relative to `PROJECT_ROOT`; reject absolute paths, `..` components, empty
  segments, and anything under `.git/`, `sdd/`, `.sdd-coder/` (`protected_path`).
- `build_baseline` rejects a path that escapes `cwd` or resolves through a symlink (`unsafe_path`); hashes with
  `hashlib.sha256` streaming in chunks.
- `validate_remote_diff` checks **in this order, before any download is selected**: limits (`limit_exceeded`:
  remote file count > `max_files`, or total size > `max_bytes`) → unsafe paths / `kind != "file"` under the project
  (`unsafe_path`) → protected paths → read-only modified (`readonly_modified`) / deleted (`readonly_deleted`) →
  undeclared additions/modifications (`undeclared_change`) → any deletion (`unsupported_deletion`). The first
  failing check raises; on success return the sorted list of added + modified paths, all of them declared writable.
- Scratch entries (`SCRATCH_ROOT/...`) are ignored by `diff_manifests` — **except** a link from scratch into the
  project, which is `unsafe_path` (spec §4 `test_validate_diff_scratch_link_rejected`).
- `RemoteFidelityError` carries `code` as an attribute and in its message.

---

## Implementation Blueprint

### Steps (in order)
1. Write the models and the error class — *why*: names and fields are fixed by spec §3 M5.
2. Implement `build_baseline`, `diff_manifests`, then `validate_remote_diff` in the stated check order.
3. Write one test per error code plus the scratch and success cases.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` (CREATE)
```python
"""Remote-sandbox manifest and fail-closed diff validation for the Antigravity seat (FEAT-966 M5).

Pure and SDK-free. Nothing returned by the remote sandbox is applied locally unless
``validate_remote_diff`` accepted the complete diff first (AC-12).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
from typing import Dict, List, Literal, Sequence

from pydantic import BaseModel

from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError

PROJECT_ROOT: str = "project"
SCRATCH_ROOT: str = "scratch"  # sibling of PROJECT_ROOT; never overlaps it
_PROTECTED_PREFIXES = (".git/", "sdd/", ".sdd-coder/")
_CHUNK = 1024 * 1024


class RemoteFidelityError(DispatchExecutionError):
    """A remote change the bridge must not apply.

    ``code`` is one of: undeclared_change, readonly_modified, readonly_deleted, protected_path, unsafe_path,
    unsupported_deletion, incomplete_listing, limit_exceeded, unverifiable_hash.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class RemoteEntry(BaseModel):
    """One file of a manifest."""

    path: str  # normalized, POSIX, relative to PROJECT_ROOT
    sha256: str
    size: int
    writable: bool
    kind: Literal["file", "link", "other"] = "file"


class RemoteManifest(BaseModel):
    """Files keyed by normalized path."""

    entries: Dict[str, RemoteEntry]


class RemoteDiff(BaseModel):
    """Project-root changes between a baseline and a remote manifest."""

    added: List[str]
    modified: List[str]
    deleted: List[str]


def _normalize(path: str) -> str:
    """Normalized POSIX relative path, or raise RemoteFidelityError('unsafe_path')."""
    # FILL IN: reject absolute, '..', empty, backslash-smuggled segments — bounded by "Key Constraints"


def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:
    """Hash existing files under cwd. writable = the task's declared files; read_only = contract files.

    A declared writable path that does not exist yet is simply absent from the baseline (it will be an addition).
    Rejects a path that escapes cwd or resolves through a link.
    """
    # FILL IN: streaming sha256; Path.resolve() containment under Path(cwd).resolve(); is_symlink -> unsafe_path


def diff_manifests(baseline: RemoteManifest, remote: RemoteManifest) -> RemoteDiff:
    """Additions, modifications (by sha256) and deletions under PROJECT_ROOT. Scratch entries are ignored."""
    # FILL IN — remote keys are relative to PROJECT_ROOT; deletions = baseline keys absent remotely


def validate_remote_diff(
    diff: RemoteDiff,
    baseline: RemoteManifest,
    remote: RemoteManifest,
    *,
    writable: Sequence[str],
    max_files: int,
    max_bytes: int,
) -> List[str]:
    """Return the paths safe to apply, or raise RemoteFidelityError.

    Checked in this order, before any download is selected: limits -> unsafe paths/links -> protected paths
    (sdd/, .git/, .sdd-coder/) -> read-only modified/deleted -> undeclared additions/modifications ->
    deletions (always unsupported_deletion).
    """
    # FILL IN: the six checks in order; return sorted(added + modified)
```
How scratch is represented: the caller (TASK-6066) builds `remote` with project entries keyed relative to
`PROJECT_ROOT`; a scratch entry keeps a `scratch/` prefix in its key and `kind`. `diff_manifests` skips keys
starting with `SCRATCH_ROOT + "/"`; `validate_remote_diff` still rejects a scratch entry whose `kind == "link"`.
Write this convention into the module docstring.

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` (CREATE)
```python
"""FEAT-966 M5: remote manifest + diff validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.flows.dev_loop.dispatchers.antigravity_remote import (
    RemoteEntry, RemoteFidelityError, RemoteManifest, build_baseline, diff_manifests, validate_remote_diff,
)


def test_validate_diff_readonly_modified(tmp_path: Path) -> None: ...      # FILL IN: blocks even the valid target edit
def test_validate_diff_readonly_deleted(tmp_path: Path) -> None: ...       # FILL IN
def test_validate_diff_undeclared_addition(tmp_path: Path) -> None: ...    # FILL IN
def test_validate_diff_scratch_allowed(tmp_path: Path) -> None: ...        # FILL IN
def test_validate_diff_scratch_link_rejected(tmp_path: Path) -> None: ...  # FILL IN: code == "unsafe_path"
def test_validate_diff_limits(tmp_path: Path) -> None: ...                 # FILL IN: files and bytes
def test_validate_diff_deletion_unsupported(tmp_path: Path) -> None: ...   # FILL IN
def test_validate_diff_protected_path(tmp_path: Path) -> None: ...         # FILL IN: sdd/ and .git/
def test_build_baseline_rejects_symlink(tmp_path: Path) -> None: ...       # FILL IN
def test_validate_diff_accepts_declared_changes(tmp_path: Path) -> None: ...  # FILL IN: returns sorted paths
```

### FILL IN checklist
- [ ] `_normalize`, `build_baseline`, `diff_manifests`, `validate_remote_diff` — bounded by the check order (AC-12)
- [ ] ten tests — each asserts `exc.code`

---

## Acceptance Criteria

- [ ] AC-12 (validation part): contract-file edit/delete, undeclared addition, unsafe link, exceeded limit block
      all application; the check order is the documented one
- [ ] The module imports no provider SDK
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py -q`

---

## Test Specification

Ten tests in the CREATE block (spec §4 M5 rows plus protected path, symlink baseline, success case).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Verify the Codebase Contract before writing code.
3. Implement from the blueprint, complete every `# FILL IN:`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
5. Close with `parrot sdd task close TASK-6064 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6064
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: e40a9cbb564af7626e041bbc20f8b6b589fbb3ff
- Closed at (UTC): 2026-12-04T20:49:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 236.1s · Tokens: 156519 |
