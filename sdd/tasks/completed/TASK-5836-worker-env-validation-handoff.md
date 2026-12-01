# TASK-5836: Validate worker assignments and secure single-use handoff

**Feature**: FEAT-929 - Worker environment variables for SDD launch
**Spec**: `sdd/specs/env-vars-sdd-worker-launch.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned


## Context

Implement the helper portion of spec section 3 M1 and AC2–AC7/AC12. The CLI and launcher integration consume these helpers in later tasks.

### Approved operator clarification (2026-12-01)

The operator accepted **strict tmux isolation**, including forwarded variables already in the inherited environment and derived notification payloads. The operator also accepted **name-only invalid-input errors**: `--env BAD-NAME=secret` reports `BAD-NAME`, never `secret`. These explicit instructions supersede the contradictory raw-input diagnostic and unchanged-tmux-environment prose in spec section 2/section 4. Apply this correction in implementation, tests and docs. Do not silently restore the contradicted behavior.


## Scope

- Implement `RESERVED_ENV_PREFIXES`, `RESERVED_ENV_NAMES`, `is_reserved_env_name` and `parse_env_assignments`.
- Implement secure JSON handoff creation, read/validation, and best-effort cleanup.
- Create the test file with helper tests and its own fixtures; existing test-module autouse fixtures do not automatically apply here.
- Keep helpers standard-library only for the `python -S` child.

**NOT in scope**: CLI options, modifying `launch`/`main`, tmux transport or documentation; persistent environment configuration; native sandbox or shared conftest changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | Validation and private handoff helpers |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | CREATE | Parser and file-security tests; local fixtures |

## Codebase Contract

Verified at `36b953de26`; recheck after synchronization.

### Verified Imports

```python
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Mapping, Sequence
import pytest
from parrot.flows.dev_loop import feature_launcher as launcher
```

`json/os/Path/re/Mapping/Sequence` are existing imports at `feature_launcher.py:8–22`. `stat` and `tempfile` are standard-library additions. `pytest` and the launcher import match `test_sdd_launch.py:11–15`; pytest is declared in root pyproject dev dependencies. Do not import Click or parrot from the launcher helper implementation.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:55`: `class LaunchError(Exception)`; `__init__(self, exit_code: int, message: str) -> None` stores `exit_code`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:63` begins `_run`; insert helpers between `LaunchError` and `_run`.
- `packages/ai-parrot/tests/sdd/test_sdd_launch.py:602–610`: fixtures patch `launcher._preflight_sandbox` and `launcher.time.sleep`.
- `test_sdd_launch.py:18–26`: fixture restores the launcher's existing direct sandbox-mode mutation.
- Existing symbol ID: `sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#LaunchError`.

### Does NOT Exist

- `parse_env_assignments`, `write_env_handoff`, `read_env_handoff`, `_discard_env_handoff` and `RESERVED_ENV_NAMES` do not exist at planning time.
- `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` does not exist; this task creates it.
- There is no public `--env-file` CLI option or persistent worker-env config.
- Importing a test module's helper does not register its autouse fixtures in this new file.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#LaunchError"
  ]
}
```

## Implementation Notes

Use `LaunchError(2, ...)` for invalid assignments and unreadable/unsafe payloads; do not include raw JSON, values, exception details containing values, or full assignments. Report only the invalid name (before first `=`); represent an empty name as `<empty>`. Reject NUL in values with a name-only diagnostic before launch side effects because exec environments cannot represent it.

Use `re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)`, not a trailing-$ match accepting final newlines. Split on the first equals sign; preserve empty values, embedded equals and last assignment wins. Bare names use only the supplied mapping. Reserved-name validation precedes bare lookup; `PARROT_SDD_SANDBOX_MODE` adds `; use --sandbox`.

Create a new 0700 directory and an exclusive 0600 file; close descriptors on every exit. On read, reject symlinks/nonregular files, foreign ownership and group/other bits. Validate the opened descriptor using `fstat` and a no-follow open with identity checks where needed; avoid a check-then-follow race or blocking on a FIFO. Decode only a flat str→str object, reusing name/reserved checks without treating JSON keys as assignment strings. Delete the file and its directory before returning successfully. Refusal must never follow a symlink or remove its target; clean up only the owned handoff entry/directory, never recursively delete.

## Implementation Blueprint

### Steps (in order)

1. Add constants and pure validation — because CLI rejection must precede launch side effects.
2. Add secure write/read/discard helpers — because the child cannot rely on parrot imports or public environment transport.
3. Create isolated fixtures and adversarial tests — because permissions, ownership and symlink failures are part of the contract.

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY)

```python
# AFTER "import time" (line 21), occurrences: 1.
import stat
import tempfile

# BEFORE the full def _run(...) signature (line 63), occurrences: 1.
ENV_HANDOFF_NAME = "env.json"
RESERVED_ENV_PREFIXES: tuple[str, ...] = ("PARROT_SDD_",)
RESERVED_ENV_NAMES: frozenset[str] = frozenset({
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONSAFEPATH",
    "CLAUDE_CODE_SHELL_PREFIX", "UV_NO_SYNC", "PYTHONDONTWRITEBYTECODE",
    "XDG_CACHE_HOME", "UV_CACHE_DIR", "TIKTOKEN_CACHE_DIR", "TMUX", "TMUX_PANE",
})


def is_reserved_env_name(name: str) -> bool:
    """Return whether the launcher, sandbox, tmux or import path owns this name."""
    return name in RESERVED_ENV_NAMES or name.startswith(RESERVED_ENV_PREFIXES)


def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:
    """Parse assignments or bare snapshot names; raise LaunchError(2) on invalid input."""
    # FILL IN: AC2/AC3/AC4 and approved name-only errors.
    raise NotImplementedError


def write_env_handoff(extra_env: Mapping[str, str]) -> Path:
    """Write a flat JSON mapping to an exclusive 0600 file in a new 0700 directory."""
    # FILL IN: mkdtemp(prefix="parrot-sdd-env-", dir=runtime_dir), then
    # os.open(O_CREAT|O_EXCL|O_WRONLY, 0o600); bounded by AC5/AC6.
    # If XDG_RUNTIME_DIR is forwarded, avoid embedding its value in the argv path:
    # use a host-owned fallback, ignoring forwarded TMPDIR/TEMP/TMP too.
    raise NotImplementedError


def read_env_handoff(path: Path) -> dict[str, str]:
    """Validate ownership, mode and payload; delete file and directory before returning."""
    # FILL IN: descriptor-based checks and safe deletion, bounded by AC5/AC7.
    raise NotImplementedError


def _discard_env_handoff(path: Path) -> None:
    """Remove an owned handoff entry and its directory best-effort, without raising."""
    # FILL IN: nonrecursive, symlink-safe cleanup; bounded by AC6/AC7.
    raise NotImplementedError
```

Full insertion anchor: `def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:`, verified once at line 63. Counts were rechecked at task authoring.

**Why**: These are the spec's public signatures, with the approved error correction and isolation-safe directory selection. FILL IN bodies are planning markers only; completed implementation must contain none.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (CREATE)

```python
"""Worker assignment validation and private handoff regression tests."""
from __future__ import annotations
import json
import os
from pathlib import Path
import stat
import pytest
from parrot.flows.dev_loop import feature_launcher as launcher


@pytest.fixture
def handoff_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep normal handoff creation in a test-owned runtime directory."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _no_real_sandbox_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid real sandbox preflight in launcher tests."""
    monkeypatch.setattr(launcher, "_preflight_sandbox", lambda worktree, domains: None)


@pytest.fixture(autouse=True)
def _no_grace_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid real detach polling delays."""
    monkeypatch.setattr(launcher.time, "sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore the pre-existing sandbox mode after launch tests."""
    monkeypatch.setenv(launcher.native_claude_sandbox.MODE_ENV, "required")
    monkeypatch.delenv(launcher.native_claude_sandbox.MODE_ENV)


def test_parse_env_assignments_sets_and_forwards() -> None:
    """Preserve empty values, equals signs, bare snapshots and last assignment wins."""
    # FILL IN: spec parser matrix, AC2/AC4.
    raise NotImplementedError


def test_parse_env_assignments_rejects_invalid_names() -> None:
    """Reject malformed names without echoing assignment values."""
    # FILL IN: invalid/reserved/unset/NUL cases, AC2/AC3/AC4/AC8.
    raise NotImplementedError


def test_write_and_read_env_handoff_round_trip(handoff_dir: Path) -> None:
    """Check permissions, JSON round-trip and deletion before return."""
    # FILL IN: AC5/AC6, including creation failure cleanup.
    raise NotImplementedError


def test_read_env_handoff_refuses_unsafe_files(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse symlinks, nonregular files, ownership/mode errors and invalid payloads."""
    # FILL IN: AC7 matrix and target-preservation checks.
    raise NotImplementedError
```

**Why**: Local fixtures prevent real preflight and sleep; the last function is an append anchor for the next task. Split parameterized cases into the spec's named tests as needed; retain this anchor.

### FILL IN checklist

- [ ] Complete parser cases and exact name-only errors, including the sandbox hint.
- [ ] Implement exclusive creation and descriptor-based validation/cleanup.
- [ ] Cover every reserved name, malformed JSON/nonobject/nonstring entries and foreign owner.
- [ ] Preserve symlink targets; handle missing files and creation failures.
- [ ] Ensure forwarded runtime/temp directory values cannot leak through the handoff pathname.

## Acceptance Criteria

- [ ] AC2–AC4: parser semantics and approved name-only errors; no launch side effects.
- [ ] AC5–AC7: 0700/0600 round trip; owned file and parent removed before return; unsafe files rejected with exit 2.
- [ ] Values never appear in errors, including malformed JSON and invalid assignment diagnostics.
- [ ] AC12: standard-library helper imports work in script mode under `python -S`.
- [ ] New tests pass; touched Python files pass black/ruff; existing launcher signatures remain unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`

## Test Specification

Implement spec section 4 parser and handoff tests, including separate reserved-name and missing-bare-name cases. Add mode/ownership/nonregular/invalid JSON and key-type tests; simulate foreign uid with stat results instead of privileged chown. Use sentinel secrets and assert absence from exception text. Use task-owned temp files; mark POSIX-only tests on Windows explicitly.

## Agent Instructions

Work only in the feature worktree and declared files. Follow `$sdd-start` for state transitions, verify contracts after dependencies land, and remove all blueprint placeholders from completed implementation. Save validation logs under `artifacts/logs/`. Use the shared venv with `PYTHONPATH=packages/ai-parrot/src`. Finalize via `parrot sdd task finalize` with real completion evidence and the implementation HEAD; never manually move this task.

## Completion Note

Implemented via sequential fallback (parrot-sdd-coder MCP unavailable); closed with `parrot sdd task close`, not `finalize`.
- Helpers added to `feature_launcher.py`; tests in `test_sdd_launch_env.py` (13 pass; `test_sdd_launch.py` + env tests: 128 pass). ruff/black clean.
- Deviation: added module constant `_HANDOFF_FALLBACK_DIR` ("/tmp") so the fallback runtime dir is host-owned and testable.
- Errors are name-only (approved clarification); handoff cleanup only removes dirs named `parrot-sdd-env-*`.
