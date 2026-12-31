# TASK-6918: Serialize supervisor startup, status and cancellation

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6917
**Assigned-to**: unassigned

## Context

M1 needs a single authority for starting and revoking a run. Implement the private control operations that TASK-6919 will connect to argparse and the watch loop. Use a simulated child for handshake tests.

## Scope

**Ladder**: R7 · reuses `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) · est. ~550 LOC

- Implement state_dir, preflight and private launch, claim, status and revocation operations.
- Simulate competing arms, replay, timeout, cancellation races and repeated status reads.

**NOT in scope**: Public watch loop, main wiring, real suspension and the CLI registry.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Implement state_dir, preflight and private launch, claim, status and revocation operations. |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Simulate competing arms, replay, timeout, cancellation races and repeated status reads. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import json
import tempfile
import argparse
import fcntl
import logging
import math
import secrets
import shutil
import sys
import time
from parrot.sdd.scripts.worker_notification import DESKTOP_KEYS

# Test module
from collections.abc import Sequence
from pathlib import Path
import subprocess
import pytest
from parrot.sdd.scripts import supervision
```

Load `fcntl` only after checking Linux and `DESKTOP_KEYS` locally. Preserve standard-library-only module import.

### Existing Signatures to Use

- At execution time confirm the predecessor's `WorkerSample` and `Runner` from §3 and `fake_run() -> FakeRun` with `FakeRun.__call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]`. Their symbol IDs below refer to dependency outputs.
- `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21` defines `DESKTOP_KEYS = ("PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")`. Supply the resolved state home separately.
- `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:491` uses `_serialized(lock_path: Path)` as a pattern only. This lock must be private and stable across JSON replacement.
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:41,45–46` and `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:1158,1246,1293,1318` show the markers and launch environment. MODE can be absent.

### Does NOT Exist

- No supervision config key or existing host-wide watcher API exists.
- Neither a session name nor a stale PID authenticates a run.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/supervision.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_supervision.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py#DESKTOP_KEYS",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py#_write",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_serialized",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#MODE_ENV",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#BACKEND_ENV",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#ROOTS_ENV",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#AGY_UNATTENDED_ENV",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#WorkerSample",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#Runner",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#sample_workers",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#fake_run",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#FakeRun.__call__"
  ]
}
```

## Implementation Notes

TASK-6917 extends supervision.py and test_supervision.py. Append to both after its report changes to preserve a single writer.

## Implementation Blueprint

### Steps (in order)

1. Validate finite positive quiet minutes and finite nonnegative grace before side effects. Check Linux, key presence even when empty, tmux, systemctl, busctl and the exact logind `CanSuspend` reply `s "yes"`. Require a complete live sample at startup on both sides.
2. Implement schema 1 (§2) with atomic 0600 state and a stable 0600 `control.lock` in a 0700 directory. Lock transitions with `flock` and re-read state inside the lock. Sleep only outside it so cancellation can make progress.
3. Under lock recheck the exact name and existing owner, generate a fresh run ID and start `tmux -L default new-session -d -P -F` with session and pane IDs, forwarding `DESKTOP_KEYS`, absolute effective `XDG_STATE_HOME` and `PARROT_SUPERVISION_RUN_ID` via separate `-e` arguments. Execute `sys.executable -m parrot.sdd.scripts.supervision watch` directly with validated options. Persist `starting` before releasing the lock.
4. Allow one matching child to claim `starting` after checking run ID, options, exact name, session and pane IDs, pane PID against self and fresh preflight. Wait at most 10 monotonic seconds for this run's `watching`. Ignore stale acknowledgements. On death or timeout revoke and clean up only this launch.
5. Serialize cancellation with the ownership check for dispatch. Revoke before targeted kill, confirm exit before removing state, retain revocation on failure. Preserve evidence on uncertain probes. Distinguish stale active runs from a terminal `suspend-failed` record.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/src/parrot/sdd/scripts/supervision.py. Merge any new imports at the top.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# WORKER_PREFIX = "sdd-"
import argparse
import logging
import math
import secrets
import shutil
import sys
import time

def state_dir(env: Mapping[str, str] | None = None) -> Path:
    """Return $XDG_STATE_HOME/parrot-sdd/supervision, else ~/.local/state/parrot-sdd/supervision (created 0700)."""
    # FILL IN: create or secure the effective state root (AC22).

def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:
    """Return why supervision cannot run here, ``None`` when it can.

    Refuse non-Linux, presence of any WORKER_MARKERS key (even empty), missing tmux,
    systemctl or busctl, and any CanSuspend result other than yes.
    """
    # FILL IN: check the platform, all marker keys, tools and exact CanSuspend reply (AC2–3).
# FILL IN: private control operations only. Use local imports after platform checks.
#   import fcntl
#   from parrot.sdd.scripts.worker_notification import DESKTOP_KEYS
# Serialize launch, claim, status, cancellation and ownership-sensitive writes
# using the same stable control.lock. Implement §2 schema 1 and AC1–3, AC13–14, AC22–23.
# Share duration validation and inject runner, clocks, sleep, env and proc root.
```

**Why** — The stable lock protects ownership while state files change inodes.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/tests/sdd/test_supervision.py, preserving prior tests.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# def fake_run() -> FakeRun:
# Reuse the imports and fixtures defined there.


def test_preflight_refusals(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject each worker marker independently for arm and watch, including Claude and Google without MODE. Cover non-Linux, missing binaries and unavailable logind.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_arm_refuses_when_armed_or_no_workers(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """exit 2, no session started."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_invalid_durations(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both launch paths reject non-finite times, nonpositive quiet minutes and negative grace before any side effects."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_watch_requires_owned_launch(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject direct watch, duplicate claim, wrong PID, replay and no initial live worker. No state mutation or dispatch.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_arm_handshake(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Race two arms, ignore stale state, forward XDG state root despite stale server environment, clean up only this launch on timeout."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_cancel_serializes_with_dispatch(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel during startup, grace or before final dispatch. Verify exit, prevent stale writes and refuse unrelated sessions, kill failures and late cancellation.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_status_and_cancel_handle_stale_state(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove stale active state only on confirmed exit. Keep state on an uncertain probe.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_failed_suspend_survives_status(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated text and JSON reads preserve the disarmed failure. Cancel clears it, rearm replaces it and stale evidence cannot satisfy startup.."""
    # FILL IN: simulate the documented case and assert the result and side effects.
```

**Why** — Script both lock orderings and verify no unrelated process is targeted.

### FILL IN checklist

- [ ] Implement the private operations and bounded subprocess probes described above.
- [ ] Cover stale state, unknown probes, absent server, preserved diagnostics and failure cleanup.
- [ ] Exercise private paths with scripted child acknowledgements and cancellation before and after the dispatch boundary.

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC13, AC14, AC22, AC23

- [ ] Only a matching fresh child can acknowledge. Print workers, thresholds, directory and cancellation command only on success. Refusals exit 2.
- [ ] Both status formats preserve terminal evidence until cancel or accepted rearm. Text shows phase, workers, activity, last signal and newest report where applicable. JSON gives state or null. Confirmed disarm returns 0.
- [ ] Revocation prevents future writes. Late, ambiguous or unconfirmed cancellation exits 1. Confirmed cancellation and confirmed absence exit 0. No unrelated session is killed.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

## Test Specification

For the two files created by TASK-6916, verify the indicated lines with `grep -Fxc` after checkout. Stop on missing or ambiguous anchors. Use temporary proc and state roots, controlled monotonic and UTC clocks, fake sleep and strict argv fixtures. Stub lazy discovery before use. Automated tests must never contact live workers, a desktop or a power manager.

- `test_preflight_refusals` — Reject each worker marker independently for arm and watch, including Claude and Google without MODE. Cover non-Linux, missing binaries and unavailable logind.
- `test_arm_refuses_when_armed_or_no_workers` — exit 2, no session started
- `test_invalid_durations` — Both launch paths reject non-finite times, nonpositive quiet minutes and negative grace before any side effects
- `test_watch_requires_owned_launch` — Reject direct watch, duplicate claim, wrong PID, replay and no initial live worker. No state mutation or dispatch.
- `test_arm_handshake` — Race two arms, ignore stale state, forward XDG state root despite stale server environment, clean up only this launch on timeout
- `test_cancel_serializes_with_dispatch` — Cancel during startup, grace or before final dispatch. Verify exit, prevent stale writes and refuse unrelated sessions, kill failures and late cancellation.
- `test_status_and_cancel_handle_stale_state` — Remove stale active state only on confirmed exit. Keep state on an uncertain probe.
- `test_failed_suspend_survives_status` — Repeated text and JSON reads preserve the disarmed failure. Cancel clears it, rearm replaces it and stale evidence cannot satisfy startup.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6918
- Feature: sdd-supervision
- Implementation SHA: 212b03c42dfd27914c591d02270aa8928e02f7e4
- Closed at (UTC): 2026-12-30T15:42:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 318s · Tokens: 158615 total |
