# TASK-6916: Sample worker panes and measure quiet windows

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§2 and M1 need positive evidence of inactivity. A failed sample must never look like an empty server. Keep suspension unavailable until the §8 operator gate in TASK-6919.

## Scope

**Ladder**: R7 · reuses `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) · est. ~550 LOC

- Implement WorkerSample, tree_cpu_ticks, sample_workers, observe and all_quiet.
- Create the strict fake runner and the sampling and timing tests.

**NOT in scope**: Launch, reporting, CLI registration, notifications and suspend dispatch.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | CREATE | Implement WorkerSample, tree_cpu_ticks, sample_workers, observe and all_quiet. |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | CREATE | Create the strict fake runner and the sampling and timing tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

# Test module
from collections.abc import Sequence
from pathlib import Path
import subprocess
import pytest
from parrot.sdd.scripts import supervision
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:828,854` defines `live_worker_sessions(primary: Path) -> list[str]` with repository filtering. Read the prefix only. Importing the launcher loads project settings.
- §3 fixes the map value as (PID, start ticks, window activity, tree CPU ticks). Dead pane IDs are stored separately.

### Does NOT Exist

- No `feature_launcher.all_worker_sessions` or worker heartbeat exists.
- The supervision module and its tests are new. The test import resolves after creating the helper.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/supervision.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_supervision.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions"
  ]
}
```

## Implementation Notes

Creates the shared helper and test fixtures. No predecessor writes either path.

## Implementation Blueprint

### Steps (in order)

1. Create the frozen sample and one default-server `tmux -L default list-panes -a -F` request per poll to observe all repositories together. Include session ID, name, path, pane ID, dead flag, PID and window activity. Reject ambiguous records so bad input cannot erase workers.
2. Parse proc stat fields after the final closing parenthesis. Check parentage and start ticks, include fields 14–17 once per process and field 22 for identity. Recheck membership and identities to catch reaping or replacement during traversal. Retry an unstable tree once, then raise `OSError`.
3. Use monotonic elapsed time and `os.sysconf('SC_CLK_TCK')` to compare each stable pane against 5% of one core. Group by session ID, reset on any busy or replacement pane and reject counter regressions before mutating baselines. Only complete observations may reach `all_quiet`.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (CREATE)

```python
"""Arm, inspect and cancel the supervisor that suspends the host once every sdd-worker is quiet."""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

SESSION_NAME = "parrot-supervision"  # never "sdd-…": live_worker_sessions counts those as workers
                                     # verified: packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:854
WORKER_PREFIX = "sdd-"
WORKER_MARKERS = ("PARROT_SDD_SANDBOX_MODE", "PARROT_SDD_SANDBOX_BACKEND",
                  "PARROT_SDD_SANDBOX_ROOTS", "PARROT_SDD_AGY_UNATTENDED")  # verified in §6
POLL_SECONDS = 30.0
BUSY_CPU_PERCENT = 5.0          # of one core, averaged between two polls
SUSPEND_COMMAND = ("systemctl", "suspend")
Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class WorkerSample:
    """One worker tmux session as seen in a single poll."""

    session_id: str
    name: str
    path: Path
    # Each live pane maps to (PID, process start ticks, window_activity epoch, tree CPU ticks).
    # An empty mapping denotes a session with only dead panes.
    panes: Mapping[str, tuple[int, int, int, int]]
    dead_pane_ids: tuple[str, ...]

def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:
    """Sum utime, stime, cutime and cstime for each live tree member once.

    Include waited children to retain CPU between polls. Identify a process by PID and
    starttime. Retry a changing tree once. Raise OSError for unreadable required data,
    inconsistent ancestry or an unstable snapshot. Never substitute zero for missing data.
    """
    # FILL IN: consistent proc snapshots and one retry per AC5, AC21.

def sample_workers(run: Runner, *, proc_root: Path = Path("/proc")) -> list[WorkerSample]:
    """Group all sdd- panes on the default server by session ID, excluding SESSION_NAME.

    Return [] only on a complete successful listing with no workers. Raise OSError on
    tmux failure, timeout, malformed worker or unclassifiable row, or incomplete CPU data.
    """
    # FILL IN: group the complete tmux listing per AC4, AC7.

def observe(last_active: dict[str, float], previous: Mapping[str, WorkerSample],
            samples: Sequence[WorkerSample], *, now: float, elapsed: float) -> dict[str, str | None]:
    """Fold one poll into ``last_active`` and return each worker's signal (``output``, ``cpu`` or ``None``).

    Key both maps by session ID. Drop vanished sessions only from active tracking.
    A new live pane or changed (PID, starttime) starts at now. For stable live panes
    compare window activity and CPU deltas. A pane is busy when delta ticks reach
    elapsed * SC_CLK_TCK * BUSY_CPU_PERCENT / 100. Read SC_CLK_TCK via os.sysconf.
    Raise OSError on clock or counter regression or nonpositive elapsed. A dead pane
    cannot signal. Keep the last non-null signal separately for status and reports.
    """
    # FILL IN: validate first and fold deltas atomically per AC5–AC7.

def all_quiet(last_active: Mapping[str, float], samples: Sequence[WorkerSample], *, now: float,
              quiet_seconds: float) -> bool:
    """Require a known full window for every live session in a complete poll.

    Only a successfully observed absence of live workers qualifies immediately.
    Never call on failed observations or before the initial live-worker check.
    """
    # FILL IN: check every live session per AC7.
```

**Why** — Tracking identity separately from activity retains short-lived child CPU and prevents inherited quiet time.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (CREATE)

```python
"""Isolated tests for SDD worker supervision."""

# Test module
from collections.abc import Sequence
from pathlib import Path
import subprocess
import pytest
from parrot.sdd.scripts import supervision


class FakeRun:
    """Script argv, collect calls and reject unexpected subprocesses."""

    def __init__(self) -> None:
        """Start with no permitted calls."""
        self.calls: list[tuple[str, ...]] = []
        # FILL IN: queue expected argv and completed results or errors per case.

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Match one exact invocation without executing any program."""
        self.calls.append(tuple(argv))
        # FILL IN: fail on unexpected calls, consume the scripted result or error.


@pytest.fixture
def fake_run() -> FakeRun:
    """Provide an isolated runner per test."""
    return FakeRun()

def test_sample_workers_keeps_only_worker_sessions(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Group multiple panes across repositories, exclude supervisor, distinguish dead panes from vanished sessions."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_tree_cpu_ticks_sums_descendants(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sum parent, child and grandchild, exclude unrelated PIDs and reject unreadable required data."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_reaped_child_cpu_counts(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """At 100 ticks/s a reaped child's 165 ticks over 30 s exceed 150. A live child transferring to waited totals is counted once.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_process_replacement_resets_window(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reused PID with new starttime, session name reuse and new pane each restart timing."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_observe_output_signal_resets_quiet_window(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Changed window activity resets monotonic quiet time. Wall-clock jumps cannot shorten quiet or grace.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_observe_cpu_signal_resets_quiet_window(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """tick delta ≥ 5 % ⇒ `cpu`; below ⇒ `None`."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_observe_new_worker_starts_full_window(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """a worker first seen now is not quiet, whatever its output age."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_all_quiet_requires_every_worker(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """one active worker blocks; dead pane and no workers count as quiet."""
    # FILL IN: simulate the documented case and assert the result and side effects.
```

**Why** — Scripted snapshots allow exact CPU boundary tests with no real processes.

### FILL IN checklist

- [ ] Complete proc handling for spaces in names, reaping, PID reuse and unreadable required data.
- [ ] Cover dead-only panes, empty listings, malformed rows, command failure and timeout, and verify invalid deltas cause no partial update.
- [ ] Exercise the cases below and remove all blueprint gaps.

## Acceptance Criteria

Covers: AC4, AC5, AC6, AC7, AC20, AC21

- [ ] A fresh worker blocks for its full window. One active pane blocks the session. A complete empty poll can qualify only after a live baseline.
- [ ] At 100 Hz over 30 s, 149 ticks are quiet, 150 are busy and 165 waited ticks count. A child moving into parent totals is counted once.
- [ ] All sample tests pass with no external I/O beyond temporary fixtures. Only the declared public API is added.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

## Test Specification

Use temporary proc and state roots, controlled monotonic and UTC clocks, fake sleep and strict argv fixtures. Stub lazy discovery before use. Automated tests must never contact live workers, a desktop or a power manager.

- `test_sample_workers_keeps_only_worker_sessions` — Group multiple panes across repositories, exclude supervisor, distinguish dead panes from vanished sessions
- `test_tree_cpu_ticks_sums_descendants` — Sum parent, child and grandchild, exclude unrelated PIDs and reject unreadable required data
- `test_reaped_child_cpu_counts` — At 100 ticks/s a reaped child's 165 ticks over 30 s exceed 150. A live child transferring to waited totals is counted once.
- `test_process_replacement_resets_window` — Reused PID with new starttime, session name reuse and new pane each restart timing
- `test_observe_output_signal_resets_quiet_window` — Changed window activity resets monotonic quiet time. Wall-clock jumps cannot shorten quiet or grace.
- `test_observe_cpu_signal_resets_quiet_window` — tick delta ≥ 5 % ⇒ `cpu`; below ⇒ `None`
- `test_observe_new_worker_starts_full_window` — a worker first seen now is not quiet, whatever its output age
- `test_all_quiet_requires_every_worker` — one active worker blocks; dead pane and no workers count as quiet

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6916
- Feature: sdd-supervision
- Implementation SHA: 8142e0676db5927240defc58e273b841612af533
- Closed at (UTC): 2026-12-30T15:28:25+00:00
- Fix commits: fb6e9b640dc3a5deba39d6113735a3da5305d244, 8142e0676db5927240defc58e273b841612af533

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 2 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 270s · Tokens: 139195 total |
