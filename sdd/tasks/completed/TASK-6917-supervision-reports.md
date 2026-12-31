# TASK-6917: Render private reports for live and vanished workers

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6916
**Assigned-to**: unassigned

## Context

§2 and M1 retain report history even after a successful worker exits. The caller supplies history, current IDs and frozen durations. This increment owns rendering and error propagation.

## Scope

**Ladder**: R7 · reuses `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) · est. ~550 LOC

- Add worker_report and write_report with report-local discovery caching.
- Test verdicts, frozen history, unavailable output and report I/O failure.

**NOT in scope**: Maintaining the watcher's live maps, invoking notification or dispatching suspend.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Add worker_report and write_report with report-local discovery caching. |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Test verdicts, frozen history, unavailable output and report I/O failure. |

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
from datetime import datetime, timezone
from parrot.sdd.scripts.worktree_status import discover_worktree_reports

# Test module
from collections.abc import Sequence
from pathlib import Path
import subprocess
import pytest
from parrot.sdd.scripts import supervision
```

Import discovery inside `worker_report` only. Patch the defining module in tests.

### Existing Signatures to Use

- At execution time confirm the predecessor's `WorkerSample` and `Runner` from §3 and `fake_run() -> FakeRun` with `FakeRun.__call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]`. Their symbol IDs below refer to dependency outputs.
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311` defines `discover_worktree_reports(repo_root: Path) -> list[WorktreeReport]`. Lines 65–99 expose `worktree_path`, `flow_type`, `index_found`, `tasks[].status`, `health.dirty_count` and `health.dirty_unknown`. Restate the two terminal values from line 488.
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:559` shows the local brief index lookup. Do not import the launcher.
- `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:71` shows the private temporary-file pattern. Here write errors must propagate.

### Does NOT Exist

- No completion event or global brief index supplies a reliable verdict.
- No new report module or dependency is authorized.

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#discover_worktree_reports",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#WorktreeReport",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#WorktreeTaskStatus",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#WorktreeHealth",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#_TERMINAL_STATUSES",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_resolve_briefs",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py#_write",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#WorkerSample",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#Runner",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#fake_run",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#FakeRun.__call__"
  ]
}
```

## Implementation Notes

TASK-6916 supplies WorkerSample, Runner, FakeRun and both files extended here.

## Implementation Blueprint

### Steps (in order)

1. Resolve the common Git directory using `git -C PATH rev-parse --path-format=absolute --git-common-dir`. Match resolved worktree paths and cache discovery per repository for one report to avoid repeated scans. Keep the public signatures unchanged.
2. Count only `done` and `done-with-issues` as terminal. Match a brief only to its own `sdd/briefs/<slug>.index.json` in that worktree. Return unknown for missing, unreadable, ambiguous or empty indexes. Keep unknown health distinct from clean.
3. Capture at most 20 lines per surviving pane after checking session and pane IDs to avoid replacement output. Never capture vanished panes. Use UTC filenames, a 0600 temporary file in the same directory and atomic replacement. Propagate write failures to inhibit dispatch.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/src/parrot/sdd/scripts/supervision.py. Merge any new imports at the top.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# WORKER_PREFIX = "sdd-"
import json
import tempfile
from datetime import datetime, timezone

def worker_report(sample: WorkerSample, *, vanished: bool, quiet_seconds: float | None,
                  run: Runner) -> dict[str, object]:
    """Report one last-known worker, using its worktree and exact surviving pane IDs only.

    Match discover_worktree_reports by resolved worktree path. For a brief, match its own
    sdd/briefs/<slug>.index.json. Missing, unreadable, ambiguous or empty indexes are unknown.
    Every task done or done-with-issues means finished. Any open task means unfinished.
    Respect dirty_unknown. Mark unavailable output explicitly, including for vanished workers.
    """
    from parrot.sdd.scripts.worktree_status import discover_worktree_reports
    # FILL IN: resolve and match only this worktree and its surviving panes (AC8–9).

def write_report(history: Mapping[str, WorkerSample], current_ids: set[str],
                 quiet_seconds: Mapping[str, float | None], *, wall_now: float,
                 run: Runner, directory: Path) -> Path:
    """Write one section per observed session, including history IDs absent from current_ids.

    Use a private atomic file. Propagate write errors so the watcher cannot suspend.
    """
    # FILL IN: scope the discovery cache to this report and atomically publish it (AC8).
```

**Why** — Report data can be unavailable while the report itself must be durably written.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/tests/sdd/test_supervision.py, preserving prior tests.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# def fake_run() -> FakeRun:
# Reuse the imports and fixtures defined there.


def test_worker_report_verdicts(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """finished / unfinished / unknown; brief index fallback."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_vanished_workers_remain_in_report(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Last worker exits successfully before or during grace. Preserve identity and task verdict, show unavailable output and avoid capturing a replacement.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_report_failure_prevents_suspend(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Failed private report write exits 1 with no dispatch."""
    # FILL IN: simulate the documented case and assert the result and side effects.
```

**Why** — Fake discovery avoids real Git or proc reads. Test the watcher response to the propagated error in TASK-6919.

### FILL IN checklist

- [ ] Resolve brief identity and handle unavailable metadata safely.
- [ ] Exercise every report field, permissions, cache lifetime and write failures.

## Acceptance Criteria

Covers: AC8, AC9, AC20

- [ ] Each historical session gets one section with name, worktree, presence, counts, verdict, health, quiet time and last lines or explicit unavailability.
- [ ] A reused name never exposes a replacement pane. Open tasks yield unfinished. Missing data yields unknown.
- [ ] Private report publication succeeds atomically or raises an error. Tests assert one discovery per repository per report.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

## Test Specification

For the two files created by TASK-6916, verify the indicated lines with `grep -Fxc` after checkout. Stop on missing or ambiguous anchors. Use temporary proc and state roots, controlled monotonic and UTC clocks, fake sleep and strict argv fixtures. Stub lazy discovery before use. Automated tests must never contact live workers, a desktop or a power manager.

- `test_worker_report_verdicts` — finished / unfinished / unknown; brief index fallback
- `test_vanished_workers_remain_in_report` — Last worker exits successfully before or during grace. Preserve identity and task verdict, show unavailable output and avoid capturing a replacement.
- `test_report_failure_prevents_suspend` — Failed private report write exits 1 with no dispatch

At this stage assert the propagated write failure. TASK-6919 extends that case through dispatch.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6917
- Feature: sdd-supervision
- Implementation SHA: 57240c84b4a705a7d08c4a11b04a90fef6bdac40
- Closed at (UTC): 2026-12-30T15:33:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 140s · Tokens: 122241 total |
