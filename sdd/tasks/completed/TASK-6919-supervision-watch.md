# TASK-6919: Run the watch loop and verify the host dry run

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6918
**Assigned-to**: unassigned

## Context

Complete the §2 lifecycle and M1 module entry point. This task owns the §8 field measurement. Real suspension must stay disabled until a passing dry run is recorded. The operator measurement takes at least 32 minutes.

## Scope

**Ladder**: R7 · reuses `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) · est. ~550 LOC

- Complete watch, main and the direct module entry point with gated one-shot dispatch.
- Test poll failures, deadline races, dry runs, one-shot dispatch and durable errors.

**NOT in scope**: CLI registration, automatic worker launch, live suspend tests, or changes to the worker or signal policy.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Complete watch, main and the direct module entry point with gated one-shot dispatch. |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Test poll failures, deadline races, dry runs, one-shot dispatch and durable errors. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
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

Keep platform and project imports local as in TASK-6918.

### Existing Signatures to Use

- At execution time confirm the predecessor's `WorkerSample` and `Runner` from §3 and `fake_run() -> FakeRun` with `FakeRun.__call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]`. Their symbol IDs below refer to dependency outputs.
- Use the M1 signatures in §3 for `sample_workers`, `observe`, `all_quiet` and `write_report`. Verify the dependency's private control operations before wiring.
- `packages/ai-parrot/src/parrot/sdd/scripts/remove_worktree.py:461` defines `main(argv: Sequence[str] | None = None) -> int`. Use this argparse shape only.

### Does NOT Exist

- No external scheduler or worker completion event drives this loop.
- No tunable polling or CPU flags exist. A worker sandbox cannot provide AC24 evidence.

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/remove_worktree.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py#DESKTOP_KEYS",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#WorkerSample",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#Runner",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#state_dir",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#preflight",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#observe",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#all_quiet",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#sample_workers",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#write_report",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#fake_run",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#FakeRun.__call__",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#test_report_failure_prevents_suspend",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#test_arm_handshake",
    "sym:packages/ai-parrot/tests/sdd/test_supervision.py#test_cancel_serializes_with_dispatch"
  ]
}
```

## Implementation Notes

TASK-6918 provides the locked launch, claim, status, revocation and ownership checks in supervision.py and the control tests. Both files are shared writers.

## Implementation Blueprint

### Steps (in order)

1. Wire argparse and the direct module entry point. Validate options before side effects and preserve exit codes 0, 1 and 2. Require the exact launch claim and a live sample before entering `watching`. Use bounded argv execution with the default server, injectable time and proc root throughout.
2. Poll every 30 s. Maintain active baselines separately from session history and freeze vanished durations. Use UTC only for timestamps. On any incomplete observation set `observation-failed` with reason, discard grace and baselines and retry next poll. Restart all live windows at the first complete recovery.
3. On full quiet write the report before best-effort `notify-send`. A failed write stops with 1. Continue polling through grace and shorten sleep to the deadline. Restart watching on activity or a new live worker. Take a distinct complete final poll with positive elapsed even for zero grace. Refresh the report on membership or presence changes and repeat verification.
4. Under the control lock revalidate run, phase and live pane before dispatch. Abort grace on failed identity probes. Recheck every write and cleanup against ownership to prevent stale recreation. Exercise the full path with a fake runner and keep the real dispatch inactive for the field check.
5. Have the operator run `python -m parrot.sdd.scripts.supervision arm --dry-run` on the host with one idle live worker and no other activity. Record UTC start, signal history, report path, result and zero suspend calls. Require 30 uninterrupted minutes plus 120 seconds of grace and successful disarm. If missing or unsuccessful, leave this task open in dry-run testing. If redraws reset the timer, revisit transcript age in the spec.
6. Only after that evidence passes, enable the real runner path. Mark `suspending` and initiate exactly one dispatch under lock. Release before waiting. A dry run always skips dispatch. On success remove only this run's state. On failure retain disarmed `suspend-failed`, error and report path, exit 1 and never retry.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/src/parrot/sdd/scripts/supervision.py. Merge any new imports at the top.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# WORKER_PREFIX = "sdd-"
def watch(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: Runner,
          clock: Callable[[], float] = time.monotonic, wall_clock: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep, proc_root: Path = Path("/proc"),
          env: Mapping[str, str] | None = None) -> int:
    """Claim the matching arm launch and implement the lifecycle in §2.

    Refuse unauthorized startup with 2. Incomplete samples abort grace and reset timing.
    Only dispatch once after a fresh complete poll and locked owner check. A dry run
    never dispatches. Return 0 on success or cancellation and 1 on operational failure.
    Persist suspend-failed on command failure and never overwrite another run's state.
    """
    # FILL IN: claim and fold samples, publish reports and guard dispatch (AC10–13, AC21–24).

def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch ``arm``, ``status``, ``cancel`` and ``watch`` (argparse; ``--help`` exits 0)."""
    # FILL IN: wire parsed options to the control operations and watch (AC1–3, AC14, AC22).

if __name__ == "__main__":
    raise SystemExit(main())
```

**Why** — A separate final observation and locked handoff close distinct activity and cancellation races.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)

```python
# Append at EOF in packages/ai-parrot/tests/sdd/test_supervision.py, preserving prior tests.
# Anchor from TASK-6916, expected occurrences: 1 (verify after checkout)
# def fake_run() -> FakeRun:
# Reuse the imports and fixtures defined there.


def test_incomplete_poll_inhibits_suspend(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Failed or timed-out tmux, malformed worker row, unreadable proc data and regressing ticks during watching, grace or final poll reset timers. A successful empty listing after startup can qualify.."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_final_poll_is_required(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero or partial-poll grace still checks for new workers, activity and observation failure immediately before dispatch."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_watch_suspends_once_and_disarms(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """all quiet → report → grace → `systemctl suspend` called once → `state.json` removed."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_watch_grace_aborts_when_worker_turns_active(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """back to `watching`; suspend not called."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_watch_dry_run_never_suspends(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """report written; no suspend call; exit 0."""
    # FILL IN: simulate the documented case and assert the result and side effects.

def test_watch_records_suspend_failure(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """non-zero suspend ⇒ exit 1, `phase: suspend-failed`."""
    # FILL IN: simulate the documented case and assert the result and side effects.

# Extend test_report_failure_prevents_suspend from TASK-6917 to assert no dispatch.
# Exercise the existing handshake and cancellation tests through the wired entry points.
```

**Why** — Fake time and a scripted runner make boundary cases repeatable without touching host services.

### FILL IN checklist

- [ ] Implement all phase transitions and defaults from §2. Keep the lock free during sleep and while waiting on the dispatched process.
- [ ] Exercise the complete CLI module with both clocks, shortened grace, failed writes and revoked ownership.
- [ ] Record AC24 evidence before enabling real suspension. Never substitute automated test results.

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9, AC10, AC11, AC12, AC13, AC14, AC19, AC20, AC21, AC22, AC23, AC24

- [ ] Incomplete observations cannot lead to dispatch. Recovery restarts full quiet windows. Vanished workers persist in refreshed reports.
- [ ] Activity and cancellation prevent dispatch. At zero or partial grace a distinct final poll is required. Only the matching owner can dispatch once.
- [ ] Dry runs never dispatch. Success disarms, failure remains visible across status calls and no stale run can write.
- [ ] All 25 §4 helper cases pass with fakes. The operator evidence meets AC24 before enabling real suspension.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

## Test Specification

For the two files created by TASK-6916, verify the indicated lines with `grep -Fxc` after checkout. Stop on missing or ambiguous anchors. Use temporary proc and state roots, controlled monotonic and UTC clocks, fake sleep and strict argv fixtures. Stub lazy discovery before use. Automated tests must never contact live workers, a desktop or a power manager.

- `test_incomplete_poll_inhibits_suspend` — Failed or timed-out tmux, malformed worker row, unreadable proc data and regressing ticks during watching, grace or final poll reset timers. A successful empty listing after startup can qualify.
- `test_final_poll_is_required` — Zero or partial-poll grace still checks for new workers, activity and observation failure immediately before dispatch
- `test_watch_suspends_once_and_disarms` — all quiet → report → grace → `systemctl suspend` called once → `state.json` removed
- `test_watch_grace_aborts_when_worker_turns_active` — back to `watching`; suspend not called
- `test_watch_dry_run_never_suspends` — report written; no suspend call; exit 0
- `test_watch_records_suspend_failure` — non-zero suspend ⇒ exit 1, `phase: suspend-failed`

Also extend `test_report_failure_prevents_suspend` to check exit 1 and zero dispatches. Keep the §8 host measurement separate from pytest. At feature validation, verify all six cached §4 targets together after the command and package tasks land. Record regressions under AC19.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Current Work: v0.2 Transcript-Age Signal (approved by the owner 2026-12-30)

Steps 1-4 of the blueprint are already merged. **Implement only this section**, in the same two files.
Do not do step 5 (operator) or step 6: `_HOST_SUSPEND_ENABLED` stays `False`.
This section overrides the "no changes to the signal policy" line under Scope. Read spec §2 and §7 (v0.2).

1. Add `transcript_mtime(worktree: Path, *, env: Mapping[str, str] | None = None) -> int | None`.
   Directory: `<env HOME>/.claude/projects/<slug>/` (`env` defaults to `os.environ`), where `<slug>` is
   `re.sub(r"[^A-Za-z0-9]", "-", str(worktree.resolve()))`. Return the largest `st_mtime_ns` of every
   `*.jsonl` below it, recursively (subagent files included). Absent directory or no file: `None`.
   A file that vanishes during the scan is skipped. Any other read error raises `OSError`.
   Never open a transcript.
2. `WorkerSample` gains a last field `transcript_mtime: int | None = None`.
3. `sample_workers(run, *, proc_root=..., env=None)` fills it from the session path. Every caller that has
   an `env` passes it. An `OSError` here makes the poll incomplete, as for proc data.
4. `observe`: for a session whose previous and current samples both have a transcript, the progress signal
   is `"transcript"` when the mtime differs, and window activity is ignored. With no transcript in either,
   window activity gives `"output"` as today. A change between `None` and not `None` restarts the full
   window. CPU stays unchanged for every session. A dead-only session still cannot signal.
5. `_stronger` ranks `transcript`, `output`, `cpu`, none. `last_signal` may be `transcript` in state,
   status and reports; check no validation or formatting assumes only `output`/`cpu`.
6. Tests: add `test_redraw_does_not_reset_transcript_session` (changed window activity alone does not
   reset; a changed mtime does) and `test_transcript_lookup` (slug, newest of main and subagent files,
   absent directory gives `None`, unreadable entry makes the poll incomplete, source change restarts the
   window). No test may read the real `~/.claude`: point `HOME` at a temporary directory for the whole
   module (autouse fixture).

## Current Work: Enable Real Suspension (blueprint step 6)

Dry run 2 passed (below). **Implement only this section**, in the same two files. It replaces the v0.2 section above,
which is already merged.

1. Tests first: add an autouse fixture that fails any test reaching a real `SUSPEND_COMMAND` process
   (the dispatch path uses `subprocess.Popen` directly, not `run`). No test may arm a real supervisor or touch a
   live tmux server, desktop or power manager, with the flag on or off.
2. Update the test that expects `main(["arm"])` and `main(["watch", ...])` without `--dry-run` to return 2: keep the
   refusal covered by setting `_HOST_SUSPEND_ENABLED` to `False` inside that test.
3. Then set `_HOST_SUSPEND_ENABLED = True` and correct the comment above it (AC24 dry run passed 2026-12-31).
   Keep the gate and `--dry-run` behaviour otherwise unchanged.

## Pending Host Verification

### Dry run 2 result (2026-12-31): PASSED

- `arm --dry-run`, 30 min quiet + 120 s grace. The arm time and run_id were not captured (state is removed on
  success); inferred arm at about 00:36Z from the quiet time below.
- Watched two workers, not one: `sdd-feat-1097-sdd-supervision` (idle throughout) and
  `sdd-feat-1101-scripts-issue-claims-fixes` (finished about 00:37Z, then idle).
- Report `~/.local/state/parrot-sdd/supervision/report-20261231T010733992419Z.md`, generated 01:07:33Z: quiet 1870 s
  and 1810 s.
- Operator's `status` loop (UTC+1): phase `grace`, quiet 1962 s, `last signal transcript`; `not armed` at 02:10:25.
  The state directory last changed at 02:09:35, 122 s after the report.
- Zero suspend calls: the dispatch gate was off, and the system journal (readable, 1180 lines for 23:50-02:30)
  has no suspend entry.

### Earlier notes

v0.2 implemented: attempt `c80c088cd11b451c841a60d9922bb0b9` (codex gpt-6.2-sol), merge `7640058526`, merge tier 157 passed,
reviewed with no fixes. Dry run 2 is the open item.

Code merged and merge-tier green (150 passed); attempt `8567eefd0c38491ebabef9442c31ead9` (codex gpt-6.2-sol).
Open: blueprint step 5 (host dry run, AC24), then step 6 (set `_HOST_SUSPEND_ENABLED = True`).
Do not close this task before the dry run evidence is recorded here.
The watcher imports the main checkout unless the tmux server has `PYTHONPATH=<worktree>/packages/ai-parrot/src`.
Related ledger issues: issue:48331d46c0c9 (major), issue:b93f0985a823 (minor).

### Dry run result (2026-12-30): FAILED

- `arm --dry-run`, armed 2026-12-30T16:46:38Z, run_id `4c192e0608035f50d142b23e60c4d60d`, 30 min quiet + 120 s grace.
  Five workers at arm time; from about 19:30Z only this feature's session was live.
- Operator's `status` loop (local time, UTC+1): quiet 723 s at 22:54:00, climbing about 60 s per minute to 1385 s at
  23:05:01, `last signal output`. So the pane last produced output at about 22:42.
- The session log has no entries between 20:36 and 23:06, and the operator states they did not touch the laptop.
  Inferred cause (not observed directly): the idle Claude Code screen redrew.
- No report was written and the run had not finished, so AC24 is not met. No host suspend: dry run, and
  `_HOST_SUSPEND_ENABLED` stays `False`.
- Spec v0.2 (transcript age) approved by the owner. Repeat the dry run after it is implemented.

## Completion Note

- Task: TASK-6919
- Feature: sdd-supervision
- Implementation SHA: 2226858a7f292c8fb3faeacf3ca0c71f0b3aff75
- Closed at (UTC): 2026-12-31T02:00:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet (step 6; earlier rounds gpt-6.2-sol) · Backend: native · Model: sonnet · Attempts: 1 · Duration: 124s · Tokens: 151757 |
