# TASK-5837: Isolate worker environment transport across tmux and foreground launches

**Feature**: FEAT-929 - Worker environment variables for SDD launch
**Spec**: `sdd/specs/env-vars-sdd-worker-launch.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5836
**Assigned-to**: unassigned


## Context

Complete M1 launch integration (spec section 2/section 3) after the validation/handoff helpers. This task carries the approved strict transport isolation instead of the original assumption that leaving baseline environment untouched is sufficient.

### Approved operator clarification (2026-12-01)

The operator accepted **strict tmux isolation**, including forwarded variables already in the inherited environment and derived notification payloads. The operator also accepted **name-only invalid-input errors**: `--env BAD-NAME=secret` reports `BAD-NAME`, never `secret`. These explicit instructions supersede the contradictory raw-input diagnostic and unchanged-tmux-environment prose in spec section 2/section 4. Apply this correction in implementation, tests and docs. Do not silently restore the contradicted behavior.


## Scope

- Add optional `extra_env: Mapping[str, str] | None = None` to `launch` and merge only into the foreground worker mapping.
- Route nonempty extras to the tmux child through a single-use handoff and apply them before either host launch.
- Isolate **every tmux client created by this invocation**, including existing-session probes, status polls, new-session, switch and attach, from forwarded names already in the operator environment.
- Exclude forwarded names from `-e` and derived `PARROT_SDD_NOTIFY_DESKTOP` JSON. Keep unrelated notification keys.
- Retain the exact old code path when extras are None/empty. Reattach warns and ignores new worker overrides.
- Add focused transport/security tests, subprocess coverage and a manual AC15 completion requirement.

**NOT in scope**: CLI option, persistent config, native sandbox changes, dispatcher changes, mutation of unrelated tmux sessions/global environment, live worker environment changes, or a tmux-server-wide secret cleanup.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | Launch routing, child handoff consumption and isolated tmux transport |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | Launcher, subprocess and transport regression coverage |

## Codebase Contract

Verified at `36b953de26`. TASK-5836 changes the source and tests first; refresh line numbers/anchors after it lands.

### Verified Imports

```python
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Iterator, Literal, Mapping, Sequence
import pytest
from parrot.flows.dev_loop import feature_launcher as launcher
```

Existing launcher imports: lines 8–22; contextlib/contextvars/Iterator are stdlib additions. Test imports follow `test_sdd_launch.py:8–15`. Preserve launcher sibling-import dispatch at lines 24–29; never introduce a module-level parrot import. `native_claude_sandbox` is already bound there and is not a new import.

### Existing Signatures to Use

- `LaunchError(exit_code: int, message: str)` at `feature_launcher.py:55`.
- `_run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]` at line 63.
- `_attach_session(name: str) -> int` at line 613 currently uses inherited-environment `os.execvp` when outside tmux.
- `_tmux_environment(env: Mapping[str, str]) -> list[str]` at line 622 selects `PARROT_SDD_*`, `PATH` and `VIRTUAL_ENV`.
- `launch(key: str, *, tmux: bool, detach: bool, sandbox: str | None, allowed_domains: Sequence[str], no_upstream: bool, claude_args: Sequence[str], base_env: Mapping[str, str] | None = None, gh_token: bool = True, host: Literal["claude", "google"] = "claude") -> int` at line 645.
- `main(argv: Sequence[str] | None = None) -> int` at line 927.
- `launch_agy_worker(agy_args: Sequence[str], *, cwd: Path, initial_prompt: str, base_env: Mapping[str, str] | None = None) -> int` at line 814.
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1335`: `launch_worker(argv: Sequence[str], *, cwd: Path | None = None, initial_prompt: str | None = None, base_env: Mapping[str, str] | None = None) -> int`.
- Existing symbol IDs are exactly the above source-qualified names listed in the Complexity Contract.
- Dependency-created interfaces: TASK-5836 provides `parse_env_assignments(values, base_env)`, `write_env_handoff(extra_env) -> Path`, `read_env_handoff(path) -> dict[str, str]` and `_discard_env_handoff(path) -> None`. These are planned dependency contracts, not claimed present in the baseline.

### Verified Edit Sites

Counts rechecked at authoring; multiline context is intentional.

| Anchor | Baseline line | Count |
|---|---:|---:|
| `def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:` | 63 | 1 |
| `def _attach_session(name: str) -> int:` | 613 | 1 |
| `def _tmux_environment(env: Mapping[str, str]) -> list[str]:` | 622 | 1 |
| `gh_token: bool = True,` followed by `host: Literal["claude", "google"] = "claude",` and `) -> int:` | 655–657 | 1 with context |
| `name = _existing_session(primary, ref)` followed by `if tmux_session_exists(name):` | 682–683 | 1 with context |
| `print(_enable_push_protection(worktree), file=sys.stderr)` | 722 | 1 |
| `*token_args,` | 768 | 1 |
| `_require(_run(command, cwd=worktree, env=env))` | 777 | 1 |
| `AGY_UNATTENDED_ENV = "PARROT_SDD_AGY_UNATTENDED"` | 785 | 1 |
| `parser.add_argument("--no-gh-token", action="store_true", default=False)` | 935 | 1 |
| `args = parser.parse_args(argv)` | 937 | 1 |

The spec's bare `host`/`if tmux_session_exists` lines are not unique; use the complete multiline anchors above.

### Does NOT Exist

- No scoped tmux transport context or `extra_env` parameter exists in the baseline.
- Existing `_run(env=None)` inherits process environment; leaving probes unmodified defeats isolation.
- Existing `_attach_session` has no explicit environment path.
- `--env-file` exists only after this task, as a private child argument; never expose it on Click.
- No safe API can retroactively make an already-running shared tmux server forget values it received before this invocation without changing unrelated state. Do not promise such cleanup.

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
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#LaunchError",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_run",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_attach_session",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_tmux_environment",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#main",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch_agy_worker",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#launch_worker"
  ]
}
```

## Implementation Notes

**Transport design.** Use a stdlib ContextVar carrying the host-resolved absolute tmux executable, sanitized baseline mapping and excluded-name set. Scope it with a context manager whose token resets in finally. Activate it only for nonempty extras, but before all session probes even when `tmux=False` (the duplicate-worker guard also probes tmux). Keep public helper signatures stable so the no-env test seams remain unchanged. Extract the existing launch body into a private `_launch` with the same full signature plus extras; public `launch` owns the context and delegates. This localized extraction is needed to reset context on every return/exception without process-global environment mutation.

Resolve tmux from the operator snapshot PATH before filtering; use `os.defpath` when absent. A missing executable must preserve foreground launch viability and normal tmux prerequisite errors. In `_run`, override only tmux invocations under an active context: use the resolved executable and a fresh mapping from explicit env (if supplied) or sanitized baseline, remove every excluded name again, and never fall back to `env=None`. Non-tmux host preparation commands keep their existing behavior.

Build new-session env from the prepared baseline **minus forwarded names before constructing notification JSON or -e assignments**. Do not move forwarded desktop values into another exported key. For attach/switch, use the sanitized context environment and disable tmux's update-environment application (`-E`, confirmed in installed tmux 3.4 manual); use explicit-env exec for attach. Keep existing no-env commands byte-identical. Newly created session entries for forwarded names must be absent/marked removed, including inherited server defaults: use name-only, session-scoped `set-environment -r` commands if needed. Never transmit values through those commands or clear global state. Existing sessions with ignored extras must not have their environments rewritten.

This guarantee concerns transmission by this invocation and its newly created session. A shared server can already hold independently supplied values; document this limit explicitly, not as permission to pass baseline values from this invocation.

**Worker routing.** Warn immediately inside the existing-session branch without writing a handoff. On a new worker print sorted names only after push protection. Use `sys.stderr.write` for new exact CLI diagnostics. Foreground: `worker_env = {**env, **extra_env}` to either host without changing `os.environ`. Tmux: after platform/availability checks, write a handoff; add `--env-file PATH` before the separator introducing Claude args. Catch creation/poll launch errors and discard owned handoffs; no cleanup of a successfully consumed file is required. Child `main` validates and deletes handoff before `os.environ.update` and before resolving/launching either host. Convert handoff LaunchError to prefixed stderr plus its exit code. This child-only mutation is intentional.

## Implementation Blueprint

### Steps (in order)

1. Add a scoped tmux transport and adapt `_run`/attach — because probes and attach leak inherited values even if new-session is clean.
2. Wrap/extract launch and route extras — because every return must reset context and foreground must retain a separate worker mapping.
3. Consume the private child argument before host launch — because both executable lookup and the final worker need the same overrides.
4. Add transport/subprocess regression tests — because inspecting only `-e` misses environment and derived-metadata leaks.

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY)

```python
# Add stdlib imports near "import time" (line 21), occurrences: 1.
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

# Insert near def _tmux_environment(...) (line 622), occurrences: 1.
_TMUX_TRANSPORT: ContextVar[
    tuple[str | None, Mapping[str, str], frozenset[str]] | None
] = ContextVar("sdd_tmux_transport", default=None)


@contextmanager
def _isolated_tmux_transport(
    base_env: Mapping[str, str], extra_env: Mapping[str, str],
) -> Iterator[None]:
    """Scope explicit, sanitized client environments without mutating os.environ."""
    # FILL IN: absolute executable, exclusions and token reset; approved isolation.
    raise NotImplementedError


# Replace launch header at line 645; move existing body into _launch.
# _launch must have the identical full signature below, including defaults.
def launch(
    key: str, *, tmux: bool, detach: bool, sandbox: str | None,
    allowed_domains: Sequence[str], no_upstream: bool, claude_args: Sequence[str],
    base_env: Mapping[str, str] | None = None, gh_token: bool = True,
    host: Literal["claude", "google"] = "claude",
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Launch a worker with overrides isolated from tmux and the parent environment."""
    # FILL IN: delegate to _launch; activate context only for nonempty extra_env.
    # Preserve the no-env path and pass every named argument explicitly.
    raise NotImplementedError


# MODIFY _run at its unique signature (line 63).
# FILL IN: consult _TMUX_TRANSPORT only for tmux argv; explicit env + absolute
# executable, preserving all non-tmux and no-context behavior (AC5/AC10).
# MODIFY _attach_session at its unique signature (line 613).
# FILL IN: under context use explicit-env exec and -E for attach/switch (AC5).
# MODIFY _launch at the reverified anchors in the table above.
# FILL IN: ignored warning, sorted names, foreground merge, filtered desktop
# metadata, private handoff argv, session removal markers and failure cleanup.

# AFTER parser.add_argument("--no-gh-token", action="store_true", default=False)
# at original line 935, occurrences: 1.
# Insert this statement inside main:
# parser.add_argument("--env-file", type=Path, default=None)
# AFTER args = parser.parse_args(argv), original line 937, occurrences: 1:
# FILL IN: validate required in-session mode; read/delete then update os.environ;
# catch LaunchError, write name-only launch-worker diagnostic, return exit_code.
```

**Why**: Scoped transport preserves existing helper signatures and prevents inherited environment leaks without changing the host process. The table fixes all integration anchors; dependency edits require fresh line numbers, not invented replacement anchors.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)

Append after the complete function `def test_read_env_handoff_refuses_unsafe_files(` created by TASK-5836. Expected occurrences after that dependency: **1**; baseline file is absent. Re-read and count at execution, and update this contract if its scaffold changed. Existing fixture patterns verified at `test_sdd_launch.py:995–1020`; copy the small stub shapes locally.

```python
# Additional imports, all listed in Verified Imports:
import subprocess
import sys


def test_launch_non_tmux_merges_extra_env_into_worker_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """Both hosts get overrides without parent mutation or value diagnostics."""
    # FILL IN: parameterize hosts and features/brief refs; AC1/AC8/AC11.
    raise NotImplementedError


def test_tmux_launch_hands_off_env_without_argv_or_client_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Probe, start, poll and attach never transmit forwarded inherited values."""
    # FILL IN: intercept subprocess.run and execvpe, not only _run.
    # Include bare inherited SCRATCH_DSN, PATH/VIRTUAL_ENV and desktop metadata.
    raise NotImplementedError


def test_tmux_child_applies_env_file_and_deletes_it(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both child hosts see values only after the private handoff has been deleted."""
    # FILL IN: AC1/AC5/AC7, invalid file launches neither host.
    raise NotImplementedError


def test_tmux_new_session_failure_removes_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Creation failure and detached dead-worker failure leave no owned handoff."""
    # FILL IN: AC6, including exceptions before successful new-session.
    raise NotImplementedError


def test_tmux_transport_context_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Subsequent launches do not retain exclusions after returns or exceptions."""
    # FILL IN: no-env identical command, reattach warning, ContextVar reset.
    raise NotImplementedError
```

**Why**: Subprocess-level observation catches leaks hidden by a mocked `_run`. The final function is the next task's append anchor. Add separate spec-named tests and a real `python -S` subprocess variant as required below.

### FILL IN checklist

- [ ] Context isolation/reset across every probe, failure, attach and switch.
- [ ] Foreground mapping merge, both hosts and brief/feature metadata.
- [ ] Filter inherited names and derived notification payloads before any tmux transmission.
- [ ] Child parse/read/delete/apply ordering and safe error conversion.
- [ ] New-session and detached-failure cleanup; ignored-override reattach.
- [ ] No-env exact regression, real script subprocess and AC15 manual evidence.

## Acceptance Criteria

- [ ] AC1/AC5/AC11/AC12: both hosts and launch modes receive the extras; only the child applies them globally.
- [ ] All launcher-created tmux client envs, argv and derived metadata omit forwarded values/names as specified, including already-exported bare names.
- [ ] PATH/VIRTUAL_ENV remain allowed; tmux binary resolution remains correct after excluding them.
- [ ] AC6/AC7: cleanup on start failure and dead poll; malformed handoff launches neither host.
- [ ] AC8/AC9: sorted names only; reattach warns, writes no handoff and preserves running worker state.
- [ ] AC10: None/empty extras retain exact tmux commands and all existing launch tests pass unchanged.
- [ ] Context and parent environment restoration verified after both normal return and errors.
- [ ] AC15 manual launch against a running tmux server recorded with names-only evidence: worker sees the sentinel, new session reports the name unset/removed, handoff disappears. Record coder-seat observation separately without claiming a guarantee.
- [ ] Focused tests plus spec-wide cached regressions pass; black/ruff clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`

## Test Specification

Cover every M1 launcher case in spec section 4, plus inherited-value leaks on has-session/display-message/attach/switch; explicit and inherited PATH/VIRTUAL_ENV; forwarded DISPLAY/HOME/XDG_RUNTIME_DIR excluded from desktop JSON; optional tmux update-environment configured to include a forwarded name; context reset and missing tmux behavior. Test command equality for None and empty extras against the existing construction.

Add a subprocess that loads the launcher script under `python -S`, stubs the final host exec, consumes a real handoff and verifies deletion before host entry. Pin source to the worktree, as `test_sdd_launch.py:976–992` does. For manual AC15 use only an owned session and dummy secret, against both a pre-existing clean server and a newly started isolated test server; do not log values or disturb other sessions. Existing server-global values from before this invocation are not a cleanup target.

## Agent Instructions

Work only in the feature worktree and declared files. Follow `$sdd-start` for state transitions, verify contracts after dependencies land, and remove all blueprint placeholders from completed implementation. Save validation logs under `artifacts/logs/`. Use the shared venv with `PYTHONPATH=packages/ai-parrot/src`. Finalize via `parrot sdd task finalize` with real completion evidence and the implementation HEAD; never manually move this task.

## Completion Note

Implemented via sequential fallback (MCP coder unavailable); closed with `parrot sdd task close`.
- `launch` now wraps `_launch` and activates a ContextVar tmux transport only for nonempty extras; `_run` and `_attach_session` consult it (explicit sanitized env, resolved tmux path, `-E` on switch/attach). None/empty extras build byte-identical commands (tested).
- Forwarded names are removed from the launch env before `-e` and the desktop JSON are built; new sessions get name-only `set-environment -r`; handoff passed as private `--env-file`, consumed by `main` before either host starts; discarded on new-session/poll failure.
- Tests: 21 in test_sdd_launch_env.py + existing test_sdd_launch.py = 136 pass; ruff/black clean; includes a real `python -S` child test.
- NOT done by the worker: manual AC15 against a live tmux server (not run in its sandbox). Brief-key variant of the foreground test not added (feature key only).
- AC15 manual evidence (host, 2026-12-01, tmux 3.8, recorded during /sdd-codereview after commit 81168ad5d0):
  launched from the worktree venv against an already-running server (an unrelated `ac15-keepalive`
  session was up first) with `--tmux --detach --env SCRATCH_DSN=<dummy sentinel>`.
  - Launcher stderr: `launch-worker: worker environment: SCRATCH_DSN` (name only).
  - Worker Bash tool: `printenv SCRATCH_DSN` printed the sentinel, rc=0. The `claude` process and its
    `socat` child both carry it in `/proc/<pid>/environ`.
  - `tmux show-environment -t <session> SCRATCH_DSN` → `-SCRATCH_DSN` (removed);
    `tmux show-environment -g SCRATCH_DSN` → unknown variable; the keepalive pane does not have it.
  - No process argv carried the sentinel; `$XDG_RUNTIME_DIR/parrot-sdd-env-*` was gone about a second
    after launch.
  - Newly-started-server variant (no tmux server running before the launch, second dummy sentinel):
    worker Bash tool `printenv SCRATCH_DSN` exits 0 with the value; the `claude` process and its `socat`
    child carry it; `show-environment -t` → `-SCRATCH_DSN`, `show-environment -g` → unknown variable;
    a new window opened in the same session does not have it; the handoff directory was gone.
  - Coder-seat observation: not separately exercised (the worker was interrupted before dispatching coders).
