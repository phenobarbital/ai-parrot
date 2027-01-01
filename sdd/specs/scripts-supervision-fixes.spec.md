---
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-worker, tmux, supervision, suspend, bugfix]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/worker-supervision.md
  api_modules:
    - parrot.sdd.scripts.supervision
---

# Feature Specification: SDD worker supervision — ledger fixes (FEAT-1097 follow-up)

**Feature ID**: FEAT-1108
**Date**: 2027-01-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch release

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-1097 shipped `parrot sdd supervision` (`packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`):
a watcher that suspends the host once every `sdd-` worker session has been quiet. Its reviews
left eight ledger issues. Each was re-checked against `origin/dev` at `24c1eed180`:

| Issue | Severity | State on `dev` | What is wrong |
|---|---|---|---|
| `issue:1658d923370e` | major | present | `_report_grace` runs `write_report` (Git discovery for every worktree, tmux captures) while holding `control.lock`, so `cancel` and `status` block with no output |
| `issue:48331d46c0c9` | major | present | A tmux server started by a worker launch keeps `PARROT_SDD_*` markers in its global environment; the watcher pane inherits them, `_claim` refuses and `arm` fails until the server restarts |
| `issue:d69b31c31068` | major | **fixed** by `dfba6fb73e` | An old Claude transcript hid a non-Claude worker's pane output. `transcript_mtime(..., since=)` now ignores transcripts older than the tmux session; `test_stale_transcript_is_ignored` covers it |
| `issue:426c3c865a1c` | minor | present | The watcher's stderr goes to a pane that closes on exit; `arm` can only say "exited before watching" and a report-write failure leaves only "not armed" |
| `issue:b93f0985a823` | minor | present | With `--grace-seconds 0` (or a short remainder) the final poll follows 0.1 s after the previous one, so one CPU tick exceeds the 5 % threshold and resets the quiet window |
| `issue:c12173930dcc` | minor | present | `_scan` and `_start_ticks` decode `/proc/<pid>/stat` strictly; one process name with invalid UTF-8 fails every poll while that process lives |
| `issue:55dd4a3ca03e` | low | present | Brief key lookup by regex next to `brief_meta.parse_brief`; `_HOST_SUSPEND_ENABLED` / `_DRY_RUN_REQUIRED` are a gate that can no longer close; `worker_notification._write` is imported as a private name |
| `issue:f8231a4a9f4d` | low | present | `status` lists closed sessions beside live ones as `vanished, quiet 0 s, last signal output`, which reads as a session still being waited on |

Supervision decides when the host may suspend. Every change below either keeps the current
decision or moves it toward staying awake; none makes suspension more likely for a busy worker.

### Goals
- G1: a process name that is not valid UTF-8 never fails a poll.
- G2: the transcript-age rule of `dfba6fb73e` has a boundary regression test, so the issue can be closed with evidence.
- G3: CPU activity is never judged over an interval shorter than 5 seconds.
- G4: `status` and `cancel` are never blocked by report generation.
- G5: `arm` works on a tmux server whose global environment carries worker markers, without weakening the refusal for a process that really runs inside a worker.
- G6: the reason a watcher stopped survives its pane: it is stored in the state directory, printed by `arm` and shown by `status`.
- G7: `status` separates closed sessions from watched ones.
- G8: the three cleanup items of `issue:55dd4a3ca03e` are resolved.

### Non-Goals (explicitly out of scope)
- No change to the quiet-window rule, the 5 % CPU threshold, the 30-second poll or the suspend command.
- No change to `state.json` (schema 1) or to the output of `status --json`.
- No change to `worktree_status.py`.
- `_brief_indexes` keeps its regex lookup (see §2, item 5).
- Deferred: a timeout inside `worktree_status._git` — a confirmed watcher that stays stuck in report generation. With G4 such a hang blocks only the watcher, which then never suspends.
- Deferred: the failure record in `status --json` — a consumer that needs it in machine-readable form.
- Deferred: verdict lookup for a plan-lane brief, whose document is `<slug>.plan.md` and not `<slug>.brief.md` — a report that shows `unknown` for a finished plan-lane worker.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:df6c2927b2251ccd35fa4ebc6117a7b2a22de77e0fd7068106186f3df207901f evaluation_digest=sha256:e23770a73c1fe8c01c9e729f48d084e5e95c8441e05f1dcd251f1e9d43478a2f rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

All code changes are in `supervision.py`, plus one rename in `worker_notification.py`. No new
module, no new dependency, no new public function in `supervision.py`.

1. **Tolerant stat decoding (G1).** `_start_ticks` and `_scan` call
   `read_text(encoding="utf-8", errors="replace")`. `_parse_stat` splits after the last `)`, so a
   replaced character inside the command name cannot move a numeric field.

2. **Transcript age (G2).** Already on `dev`. This feature adds one direct boundary test of
   `transcript_mtime(..., since=)`: an mtime one nanosecond before the session's creation second
   is ignored, an mtime equal to it counts.

3. **Minimum sampling interval (G3).** A new constant `_MIN_SAMPLE_SECONDS = 5.0`. In
   `_watch_claimed` the delay before the next poll in grace becomes
   `max(_MIN_SAMPLE_SECONDS, min(POLL_SECONDS, remaining))`. Consequences: with a grace below 5
   seconds, or when the deadline is reached by a poll that had to rewrite the report, the final
   poll (and so the dispatch) comes 5 seconds after the previous poll instead of 0.1 seconds.
   At `SC_CLK_TCK` 100 the busy threshold over 5 seconds is 25 ticks. `observe` is unchanged.
   The change only delays a suspend.

4. **Report outside the lock (G4).** `_report_grace` calls `write_report` with no lock held, then
   takes `control.lock`, re-reads the state and publishes `grace` only when the run id still
   matches and the phase is still a sampling phase. Otherwise it deletes the report it just wrote
   and returns `None` (the watcher exits 0, as today for a revoked run). A report failure still
   propagates and still prevents the suspend.

5. **Watcher launch without inherited markers (G5).** `arm` checks the operator environment with
   `preflight` (unchanged). It then starts the watcher as
   `env -u <marker> ... <python> -m parrot.sdd.scripts.supervision watch ...`, with one `-u` per
   entry of `WORKER_MARKERS`, so a marker left in the tmux server's global environment does not
   reach the watcher. `env` joins `_TOOLS`, so both `arm` and the watcher refuse with exit 2 when
   it is missing. The watcher's own `preflight` is unchanged: a `watch` started directly from a
   worker session still sees its markers and exits 2, and it still needs the run id of an `arm`
   launch and the pane of the launched session. FEAT-1097 AC3 and AC22 keep holding for the
   environment each process really has.

6. **Cleanup (G8).**
   - `worker_notification._write` becomes the public `write_json`; its two internal callers and
     `supervision._save_state` use the new name. No alias is kept (no other caller exists).
   - `_HOST_SUSPEND_ENABLED`, `_DRY_RUN_REQUIRED` and their two checks (`watch`, `main`) are
     removed. The gate has been open since the operator's dry run passed on 2026-12-31 and no
     code path can close it. `test_supervision_main_requires_host_dry_run` goes with it; its one
     remaining assertion (a bad duration exits 2 before any process) moves to a new small test.
   - `_brief_indexes` keeps the regex and records why: the watcher runs with the state directory
     as its working directory and reports workers of any repository, while `parse_brief` loads
     the SDD configuration of the current repository to validate `base_branch`; it would also
     pull `yaml`, `pydantic` and the ledger models into a stdlib-only watcher. The report needs
     only `key`. `test_worker_report_brief_index_fallback` already runs a brief that `BriefMeta`
     would reject (no `source`, no `created`).

7. **Failure record (G6).** A watcher that was started by `arm` (its environment carries
   `PARROT_SUPERVISION_RUN_ID`) and ends with a non-zero exit code writes
   `last-failure.json` (mode 0600, atomic) in the state directory:
   `{"schema_version": 1, "run_id": "...", "recorded_at": "<UTC ISO-8601>", "message": "..."}`.
   The message is every diagnostic the watcher printed, joined with `"; "` and cut at 2000
   characters. Diagnostics are collected through a `ContextVar` sink that `_complain` feeds while
   `watch` runs (the pattern `_DISCOVERY_CACHE` already uses). A `watch` without a run id records
   nothing and creates no state directory, so a worker cannot plant a record. Writing the record
   is best effort and never changes the exit code. `watch` also turns
   `subprocess.SubprocessError` into a diagnostic and exit 1. Any other unexpected exception is
   added to the record and re-raised, so the traceback and the exit status stay what they are.
   - `arm`: when the watcher exited or timed out before `watching`, the message becomes
     `the watcher exited before watching: <message>` if the record's `run_id` is this launch's.
   - `arm`: a launch that passes `_launch_refusal` deletes an older record before it starts the
     session, so a record always belongs to the most recent launch or to a run after it.
   - `status` (text): prints `Last watcher failure (<recorded_at>): <message>` whenever a
     readable record exists. `status --json` is unchanged. An unreadable record is ignored.

8. **Closed sessions in `status` (G7).** `_describe_workers` renders live and dead sessions as
   today, then, when any worker has presence `vanished`, the line
   `Closed sessions (no longer watched):` followed by `- <name> (<session id>)` per closed
   session, without quiet time or signal. The state and the report keep their data.

### Component Diagram
```
arm ── preflight(operator env) ── tmux new-session … env -u <markers> python -m supervision watch
                                                     │
watch ── _FAILURE_SINK ── _claim ── _watch_claimed ──┤ delay >= _MIN_SAMPLE_SECONDS in grace
   │                                                 └ _report_grace: write_report (no lock)
   │                                                        └ lock → re-check run id/phase → publish | delete report
   └ exit != 0 and run id ── _record_failure ── last-failure.json
status ── _describe_workers (watched, then closed) ── _load_failure
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `worker_notification._write` | renamed to `write_json` | Two internal callers and `supervision._save_state` |
| `_locked` / `_load_state` / `_save_state` | used | `_report_grace` keeps the re-check-then-publish rule under the lock |
| `_complain` | extended | Feeds the failure sink when one is set |
| `WORKER_MARKERS`, `_TOOLS` | used / extended | `env` added to `_TOOLS` |

### Data Models
`last-failure.json` (new file in the state directory, described in item 7). No Pydantic model:
the module is stdlib-only and reads the record with the same tolerant checks as `state.json`.

### New Public Interfaces
`parrot.sdd.scripts.worker_notification.write_json(path, document) -> bool` — the existing
`_write`, renamed. Nothing new in `supervision.py`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: tolerant stat decoding and transcript regression | R3 | `Path.read_text(encoding="utf-8", errors="replace")` | G1, G2, AC1, AC2 | two argument lists | ~2 |
| M2: minimum sampling interval | R6 | MODIFY row `supervision.py:1734` in §6 Edit Sites | G3, AC3 | one constant, one expression | ~4 |
| M3: report outside the lock | R6 | MODIFY row `supervision.py:1575` in §6 Edit Sites | G4, AC4, AC5 | reordered body of `_report_grace` | ~8 |
| M4: watcher launch without inherited markers | R6 | MODIFY rows `supervision.py:72` and `supervision.py:1170` in §6 Edit Sites | G5, AC6, AC7 | one tuple entry, four lines in `_arm` | ~6 |
| M5: cleanup | R6 | MODIFY rows `worker_notification.py:71`, `supervision.py:94`, `supervision.py:62` in §6 Edit Sites | G8, AC8, AC9, AC10 | a rename, removals, one comment | ~6 |
| M6: failure record | R7 | `write_json` (today `_write` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:71`); Does NOT Exist: `supervision._record_failure`, `last-failure.json` (query: `grep -rn "last-failure\|_record_failure\|_FAILURE" packages/ai-parrot/src/parrot/sdd` — no hit) | G6, AC11, AC12, AC13 | `_FAILURE_SINK`, `_record_failure`, `_load_failure`, wiring in `watch`, `_arm`, `_await_watching`, `_status` | ~60 |
| M7: closed sessions in status | R6 | MODIFY row `supervision.py:1064` in §6 Edit Sites | G7, AC14 | body of `_describe_workers` | ~10 |
| M8: documentation | R6 | MODIFY rows of `wiki/sdd-tooling/sdd/worker-supervision.md` in §6 Edit Sites | AC15 | edited paragraphs | ~0 |

Totals: 8 modules — reuse 0 · stdlib/platform 1 · dependency 0 · single change 6 · new 1 · deferred 3 · est. new LOC 96

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: tolerant stat decoding and transcript regression | yes | Both call sites and the two tests are fixed in §2 item 1–2 and §4 | — |
| M2: minimum sampling interval | yes | Constant name, value and expression fixed in §2 item 3 | — |
| M3: report outside the lock | yes | Order of operations fixed in §2 item 4 | — |
| M4: watcher launch without inherited markers | yes | Argument order fixed in §2 item 5 | — |
| M5: cleanup | yes | Names and removals fixed in §2 item 6 | — |
| M6: failure record | yes | File name, fields, sink and the four wiring points fixed in §2 item 7 and the skeleton below | — |
| M7: closed sessions in status | yes | Output lines fixed in §2 item 8 | — |
| M8: documentation | yes | Paragraphs listed in §10 | — |

### Module 1: tolerant stat decoding and transcript regression
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: decode proc stat records with replacement; add the boundary test for the transcript-age rule already on `dev`.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures unchanged)*:
  ```python
  def _start_ticks(proc_root: Path, pid: int) -> int:  # verified: supervision.py:166
      """Return the start ticks (field 22) of ``pid``; OSError when it is unreadable."""
  def _scan(proc_root: Path) -> dict[int, _Proc]:  # verified: supervision.py:171
      """Read every process once; a command name that is not valid UTF-8 is decoded with replacement."""
  ```

### Module 2: minimum sampling interval
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: never schedule a grace poll sooner than `_MIN_SAMPLE_SECONDS` after the previous one.
- **Depends on**: nothing in this spec (same file as Module 1).
- **Interface Skeleton**:
  ```python
  _MIN_SAMPLE_SECONDS = 5.0  # shortest interval a CPU comparison may cover

  def _watch_claimed(claim: _Claim, *, quiet_seconds: float, grace_seconds: float, dry_run: bool, run: Runner,
                     clock: Callable[[], float], wall_clock: Callable[[], float], sleep: Callable[[float], None],
                     proc_root: Path, env: Mapping[str, str]) -> int:  # verified: supervision.py:1656 — unchanged
      """Poll an owned run until cancellation, verified quiet or an operational error."""
  ```

### Module 3: report outside the lock
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: generate the report without `control.lock`; publish or discard it under the lock.
- **Depends on**: nothing in this spec (same file).
- **Interface Skeleton**:
  ```python
  def _report_grace(
      claim: _Claim, history: _WatchHistory, *, run: Runner, wall_clock: Callable[[], float]
  ) -> Path | None:  # verified: supervision.py:1575 — signature unchanged
      """Write the report with no lock held, then publish it only while this run still owns a sampling phase.

      A run that was revoked or replaced meanwhile gets its report deleted and ``None``.

      Raises:
          OSError: The report or the state could not be written; the caller must not suspend.
      """
  ```

### Module 4: watcher launch without inherited markers
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: start the watcher through `env -u` for every worker marker; require `env`.
- **Depends on**: nothing in this spec (same file).
- **Interface Skeleton**:
  ```python
  _TOOLS = ("tmux", "systemctl", "busctl", "env")

  def _arm(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: Runner = _run, ...) -> int:
      # verified: supervision.py:1121 — signature unchanged
      """Launch one owned watcher session, without the worker markers of the tmux server, and wait for ``watching``."""
  ```

### Module 5: cleanup
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py`, `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: public `write_json`; remove the open gate; record why the brief key lookup is lenient.
- **Depends on**: nothing in this spec (same files).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py
  def write_json(path: Path, document: Mapping[str, object]) -> bool:  # today `_write`, verified: worker_notification.py:71
      """Atomically replace a JSON state file with mode 0600; False when it cannot be written."""
  ```

### Module 6: failure record
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: collect the watcher's diagnostics, persist them on a failed owned run, show them in `arm` and `status`.
- **Depends on**: Module 5 (`write_json`).
- **Interface Skeleton** *(all private)*:
  ```python
  _FAILURE_NAME = "last-failure.json"
  _FAILURE_LIMIT = 2000  # characters of diagnostics kept
  _FAILURE_SINK: ContextVar[list[str] | None] = ContextVar("supervision_failure_sink", default=None)

  def _complain(text: str) -> None:  # verified: supervision.py:781 — signature unchanged
      """Write one operator diagnostic and keep it for the running watcher's failure record."""

  def _record_failure(
      env: Mapping[str, str], run_id: str, messages: Sequence[str], wall_clock: Callable[[], float]
  ) -> None:
      """Persist why an owned watcher run stopped. Best effort: it never raises and never changes the exit code."""

  def _load_failure(directory: Path) -> dict[str, str] | None:
      """Return ``run_id``, ``recorded_at`` and ``message`` of the last failure; ``None`` when absent or unreadable.

      Never raises. The file is opened with ``O_NOFOLLOW``; any field that is not a string makes it unreadable.
      """
  ```

### Module 7: closed sessions in status
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`
- **Responsibility**: list `vanished` workers separately, with name and session id only.
- **Depends on**: nothing in this spec (same file).
- **Interface Skeleton**:
  ```python
  def _describe_workers(state: Mapping[str, object]) -> list[str]:  # verified: supervision.py:1064 — signature unchanged
      """Render one line per watched worker, then the closed sessions without quiet time or signal."""
  ```

### Module 8: documentation
- **Path**: `wiki/sdd-tooling/sdd/worker-supervision.md`
- **Responsibility**: describe the behaviour Modules 2, 4, 5, 6 and 7 change (§10).
- **Depends on**: Modules 2, 4, 5, 6, 7.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_tree_cpu_ticks_tolerates_non_utf8_process_name` (new) | M1 | A root and an unrelated process whose stat record holds bytes `\xff\xfe` in the command name: `tree_cpu_ticks` and `_start_ticks` return the numeric fields |
| `test_transcript_since_boundary` (new) | M1 | `transcript_mtime(..., since=2)`: mtime `1_999_999_999` ns → `None`; mtime `2_000_000_000` ns → that value |
| `test_stale_transcript_is_ignored` (existing, `test_supervision.py:146`) | M1 | Regression evidence for `issue:d69b31c31068` |
| `test_final_interval_is_long_enough_for_cpu` (new) | M2 | Grace 0, `SC_CLK_TCK` 100: one CPU tick in the final interval does not reset the window; one suspend at `clock == 30 + _MIN_SAMPLE_SECONDS` |
| `test_final_poll_is_required`, `test_watch_reports_workers_that_vanish` (existing, expectation updated) | M2 | The short final delay is `_MIN_SAMPLE_SECONDS`, not `_WAIT_STEP_SECONDS` |
| `test_report_is_written_without_the_control_lock` (new) | M3 | `status` called from another thread while `write_report` runs returns 0 within 2 seconds |
| `test_cancel_during_report_discards_it` (new) | M3 | `cancel` during `write_report` returns 0; the watcher exits 0, leaves no `report-*.md`, no state and dispatches nothing |
| `test_arm_starts_watcher_without_worker_markers` (new) | M4 | The `new-session` argv ends with `env -u <each marker> <python> -m parrot.sdd.scripts.supervision watch …`, after every `-e` option |
| `test_preflight_refusals` (existing, parameter `env` added) | M4 | Missing `env` refuses with exit 2 |
| `test_preflight_refuses_worker_markers` (existing, unchanged) | M4 | A marker in the process's own environment still refuses `arm` and `watch` |
| `test_supervision_main_rejects_bad_durations_before_any_process` (new, replaces `test_supervision_main_requires_host_dry_run`) | M5 | `main(["arm", "--quiet-minutes", "nan"])` and the `watch` form exit 2 with no runner call |
| `test_supervision_has_no_suspend_gate` (new) | M5 | `supervision` has neither `_HOST_SUSPEND_ENABLED` nor `_DRY_RUN_REQUIRED`; `worker_notification` has `write_json` and no `_write` |
| `test_watch_failure_is_recorded_and_shown` (new) | M6 | A report-write failure: exit 1, `last-failure.json` mode 0600 with the run id and `disk full`; text `status` prints `Supervisor: not armed` and `Last watcher failure`; `status --json` prints `null` |
| `test_arm_reports_the_watcher_reason_and_rearm_clears_it` (new) | M6 | `arm` prints `exited before watching: <reason>` for its own run, not for another run's record; a launch that reaches `watching` leaves no record |
| `test_direct_watch_records_nothing` (new) | M6 | `watch` without a run id exits 2 and creates neither the state directory nor a record |
| `test_unreadable_failure_record_is_ignored` (new) | M6 | A malformed `last-failure.json`: `status` exits 0 and prints no failure line |
| `test_status_lists_closed_sessions_separately` (new) | M7 | Live line unchanged; `Closed sessions (no longer watched):` then `- sdd-feat-b ($2)`; no `vanished`, quiet time or signal for it |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/sdd/test_supervision.py` (whole file) | Every existing control, watch and report test still passes |
| `packages/ai-parrot/tests/sdd/test_worker_notification.py` (whole file) | Receipts still write through the renamed `write_json` |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_supervision.py
- packages/ai-parrot/tests/sdd/test_worker_notification.py
markers: none

### Validation Notes
Every test uses the doubles of `test_supervision.py` (`FakeRun`, `Host`, `FakeClock`, `run_watch`).
The autouse `host_processes` fixture fails any test that starts a real process, so no test can
reach tmux, logind or `systemctl suspend`.

The ladder check warns `test-for-reused-code` for M1–M5 and M7. That is accepted: each of those
rows is the regression test of a ledger bug fixed at an existing site, not a test of reused code.

### Test Data / Fixtures
Reuse `write_proc`, `pane_row`, `Host`, `host`, `watch_host`, `run_watch`, `clock_100`,
`stub_discovery` and `worktree_report` of `test_supervision.py`. No new fixture module.

---

## 5. Acceptance Criteria

- [ ] **AC1** `tree_cpu_ticks`, `_start_ticks` and therefore `sample_workers` succeed when a `/proc/<pid>/stat` record holds a command name that is not valid UTF-8, for the pane's own process and for an unrelated process.
- [ ] **AC2** `transcript_mtime(worktree, since=S)` ignores a transcript whose mtime is before `S` seconds and counts one at exactly `S` seconds; `test_stale_transcript_is_ignored` passes unchanged (regression evidence for `issue:d69b31c31068`, fixed by `dfba6fb73e`).
- [ ] **AC3** In grace the watcher never sleeps less than `_MIN_SAMPLE_SECONDS` (5.0) before a poll; with `--grace-seconds 0` and `SC_CLK_TCK` 100 a single CPU tick in the final interval does not reset the quiet window, and the suspend is still dispatched only after a final complete poll.
- [ ] **AC4** `control.lock` is not held while `write_report` runs: `status` completes while a report is being generated.
- [ ] **AC5** When the run is cancelled or replaced while its report is generated, the watcher deletes that report, writes no state, dispatches nothing and exits 0.
- [ ] **AC6** `arm` starts the watcher as `env -u PARROT_SDD_SANDBOX_MODE -u PARROT_SDD_SANDBOX_BACKEND -u PARROT_SDD_SANDBOX_ROOTS -u PARROT_SDD_AGY_UNATTENDED <python> -m parrot.sdd.scripts.supervision watch …`, and `arm` exits 2 when `env` is missing.
- [ ] **AC7** `arm` and a directly started `watch` still exit 2 when any worker marker is present in their own environment, including an empty value.
- [ ] **AC8** `supervision.py` contains neither `_HOST_SUSPEND_ENABLED` nor `_DRY_RUN_REQUIRED`; `arm` and `watch` still exit 2 on an invalid duration before any process is started.
- [ ] **AC9** `worker_notification.write_json` exists, `worker_notification._write` does not, and `supervision.py` imports the public name.
- [ ] **AC10** `_brief_indexes` states in a comment why it does not use `brief_meta.parse_brief`, and a brief whose frontmatter has only `kind`, `slug` and `key` still yields a verdict from its index.
- [ ] **AC11** A watcher whose environment carries `PARROT_SUPERVISION_RUN_ID` and that exits non-zero writes `last-failure.json` (mode 0600) with `schema_version`, `run_id`, `recorded_at` and `message`; a `watch` without a run id writes nothing and creates no state directory.
- [ ] **AC12** When the watcher exits or times out before `watching`, `arm` prints the recorded message if the record belongs to this launch; a launch that passes the launch check deletes an older record.
- [ ] **AC13** Text `status` prints `Last watcher failure (<recorded_at>): <message>` when a readable record exists, armed or not; `status --json` output is unchanged; an unreadable record is ignored and never changes the exit code.
- [ ] **AC14** `status` and the `arm` confirmation list workers with presence `vanished` under `Closed sessions (no longer watched):` with name and session id only; lines of live and dead workers are unchanged; `state.json` is unchanged.
- [ ] **AC15** `wiki/sdd-tooling/sdd/worker-supervision.md` describes the 5-second minimum interval, the `env` requirement and the marker-free watcher launch, `last-failure.json` and the failure line of `status`, the closed-sessions block, and no longer mentions a real-suspend gate.
- [ ] **AC16** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC17** Both files of the Validation Contract pass and `ruff check` is clean on `supervision.py`, `worker_notification.py` and `test_supervision.py`.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
from parrot.sdd.scripts.worker_notification import _write  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:910 (function-local import; becomes write_json)
from parrot.sdd.scripts.worker_notification import DESKTOP_KEYS  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:1156 (function-local import)
from contextvars import ContextVar  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:6
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py  (1832 lines at 24c1eed180)
WORKER_MARKERS = ("PARROT_SDD_SANDBOX_MODE", "PARROT_SDD_SANDBOX_BACKEND", "PARROT_SDD_SANDBOX_ROOTS", "PARROT_SDD_AGY_UNATTENDED")  # line 30
POLL_SECONDS = 30.0  # line 36
BUSY_CPU_PERCENT = 5.0  # line 37
_BRIEF_KEY = re.compile(r"^key:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)  # line 62
_RUN_ERRORS = (OSError, subprocess.SubprocessError, UnicodeError)  # line 65
_MODULE = "parrot.sdd.scripts.supervision"  # line 67
_RUN_ID_ENV = "PARROT_SUPERVISION_RUN_ID"  # line 68
_SCHEMA_VERSION = 1  # line 69
_STATE_NAME = "state.json"  # line 70
_TOOLS = ("tmux", "systemctl", "busctl")  # line 72
_SAMPLING_PHASES = ("watching", "observation-failed", "grace")  # line 86
_WAIT_STEP_SECONDS = 0.1  # line 90
_HOST_SUSPEND_ENABLED = True  # line 94 (comment on line 93)
_DRY_RUN_REQUIRED = "host suspension is disabled pending dry-run verification; use arm --dry-run"  # line 95
_DISCOVERY_CACHE: ContextVar[dict[Path, "list[WorktreeReport] | None"] | None]  # line 98 — the ContextVar pattern to copy
def _parse_stat(text: str) -> _Proc:  # line 147 — splits after text.rfind(")")
def _start_ticks(proc_root: Path, pid: int) -> int:  # line 166; body line 168 uses .read_text()
def _scan(proc_root: Path) -> dict[int, _Proc]:  # line 171; line 179 uses .read_text()
def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:  # line 228
def transcript_mtime(worktree: Path, *, since: int, env: Mapping[str, str] | None = None) -> int | None:  # line 286
def observe(last_active, previous, samples, *, now: float, elapsed: float) -> dict[str, str | None]:  # line 411
def _brief_indexes(worktree: Path, branch: str) -> list[tuple[str, Path]]:  # line 550
def write_report(history, current_ids, quiet_seconds, *, wall_now: float, run: Runner, directory: Path) -> Path:  # line 715
def _say(text: str) -> None:  # line 776
def _complain(text: str) -> None:  # line 781 — sys.stderr.write(f"supervision: {text}\n")
def state_dir(env: Mapping[str, str] | None = None) -> Path:  # line 795 — creates the directory (0700)
def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:  # line 825
def _locked(directory: Path) -> Iterator[None]:  # line 857 (context manager; flock on control.lock)
def _load_state(directory: Path) -> dict[str, object] | None:  # line 875
def _save_state(directory: Path, state: dict[str, object], wall_clock: Callable[[], float]) -> None:  # line 904
def _describe_workers(state: Mapping[str, object]) -> list[str]:  # line 1064
def _launch_refusal(directory: Path, run: Runner, proc_root: Path) -> str | None:  # line 1088
def _arm(*, quiet_minutes, grace_seconds, dry_run, run=_run, clock=time.monotonic, wall_clock=time.time, sleep=time.sleep, proc_root=Path("/proc"), env=None, platform=sys.platform) -> int:  # line 1121
def _await_watching(directory: Path, run_id: str, *, run, clock, wall_clock, sleep, proc_root) -> int:  # line 1212
def _claim(*, quiet_minutes, grace_seconds, dry_run, run=_run, wall_clock=time.time, proc_root=Path("/proc"), env=None, platform=sys.platform, pid=None) -> _Claim | None:  # line 1265
def _publish(directory: Path, run_id: str, *, wall_clock=time.time, **changes: object) -> bool:  # line 1324
def _finish(directory: Path, run_id: str) -> bool:  # line 1381
def _status(*, as_json: bool, run=_run, proc_root=Path("/proc"), env=None, platform=sys.platform) -> int:  # line 1402
def _cancel(*, run=_run, clock=time.monotonic, wall_clock=time.time, sleep=time.sleep, proc_root=Path("/proc"), env=None, platform=sys.platform) -> int:  # line 1470
class _WatchHistory:  # line 1532 — .samples, .current, .quiet, .entries(incomplete=False)
def _report_grace(claim: _Claim, history: _WatchHistory, *, run: Runner, wall_clock: Callable[[], float]) -> Path | None:  # line 1575
def _watch_claimed(claim, *, quiet_seconds, grace_seconds, dry_run, run, clock, wall_clock, sleep, proc_root, env) -> int:  # line 1656; delay expression on line 1734
def watch(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: Runner, clock=time.monotonic, wall_clock=time.time, sleep=time.sleep, proc_root=Path("/proc"), env=None) -> int:  # line 1750
def main(argv: Sequence[str] | None = None) -> int:  # line 1796

# packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py
DESKTOP_KEYS = ("PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")  # line 21
def _write(path: Path, document: Mapping[str, object]) -> bool:  # line 71; called on lines 200 and 238

# packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py
def parse_brief(doc_path: Path, *, config: SddConfig | None = None) -> BriefMeta:  # line 184 — config=None calls load_sdd_config() for the current repository

# packages/ai-parrot/tests/sdd/test_supervision.py
class FakeRun:  # line 13
def clock_100(monkeypatch) -> None:  # line 90 (fixture) — SC_CLK_TCK = 100
def write_proc(root, pid, *, ppid=1, start=1000, utime=0, stime=0, cutime=0, cstime=0, comm="bash") -> None:  # line 102
def pane_row(session_id, name, pane_id, *, dead="0", pid="100", activity="1000", path="/repo/a", created="0") -> str:  # line 127
class FakeClock:  # line 865
class Host:  # line 884 — .env, .proc, .directory, .state(), .created, .killed, .clock, .workers, .broken,
             #   .arm(**options), .claim(...), .watching(), .cancel(), .status(as_json=False), .end(session_id)
def host(tmp_path, monkeypatch) -> Host:  # line 1038 (fixture)
def watch_host(host, monkeypatch) -> Host:  # line 1420 (fixture)
def run_watch(host, monkeypatch, *, grace: float = 15.0, dry_run: bool = False, cli: bool = False) -> int:  # line 1426
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_record_failure` | `worker_notification.write_json` | function-local import, as `_save_state` does | `supervision.py:910` |
| `_FAILURE_SINK` | `_complain` | `ContextVar.get()` inside `_complain` | `supervision.py:781` |
| failure line | `_status`, `_await_watching` | `_load_failure(directory)` | `supervision.py:1402`, `supervision.py:1212` |
| `env -u` prefix | tmux `new-session` argv built in `_arm` | `argv.append` / `argv.extend` | `supervision.py:1170` |

### Does NOT Exist (Anti-Hallucination)
- ~~`supervision._record_failure`, `supervision._load_failure`, `supervision._FAILURE_SINK`, `last-failure.json`~~ — created by Module 6
- ~~`supervision._MIN_SAMPLE_SECONDS`~~ — created by Module 2
- ~~`worker_notification.write_json`~~ — created by Module 5 (today the function is `_write`)
- ~~a log file or a `logging.FileHandler` for the watcher~~ — the only persistent files are `state.json`, `control.lock`, `report-*.md`
- ~~`tmux new-session --unset` / a tmux option that removes a variable for one command~~ — `-e` can only set; use `env -u`
- ~~`supervision.Host`, `supervision.FakeRun`~~ — the doubles live in `test_supervision.py`
- ~~`WorkerSample.presence`~~ — presence is a key of the state's worker dictionaries, not a sample attribute
- ~~`brief_meta.parse_brief_key` / a lenient parser in `brief_meta`~~ — only `parse_brief`, which validates the whole `BriefMeta`
- ~~a `--log-file` or `--verbose` option of `parrot sdd supervision`~~ — the verbs are `arm`, `status`, `cancel` and the internal `watch`

### Edit Sites (Blueprint Anchors)

Verified against: 24c1eed180

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `    return _parse_stat((proc_root / str(pid) / "stat").read_text()).start` | `supervision.py:168` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `            text = (entry / "stat").read_text()` | `supervision.py:179` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `_WAIT_STEP_SECONDS = 0.1` | `supervision.py:90` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `                delay = min(POLL_SECONDS, remaining) if remaining > 0 else _WAIT_STEP_SECONDS` | `supervision.py:1734` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `def _report_grace(` | `supervision.py:1575` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `_TOOLS = ("tmux", "systemctl", "busctl")` | `supervision.py:72` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `    argv.extend((sys.executable, "-m", _MODULE, "watch"))` | `supervision.py:1170` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `_HOST_SUSPEND_ENABLED = True` | `supervision.py:94` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `_BRIEF_KEY = re.compile(r"^key:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)` | `supervision.py:62` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `    from parrot.sdd.scripts.worker_notification import _write` | `supervision.py:910` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `def _complain(text: str) -> None:` | `supervision.py:781` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `def _describe_workers(state: Mapping[str, object]) -> list[str]:` | `supervision.py:1064` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `def watch(` | `supervision.py:1750` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py` | MODIFY | `def _write(path: Path, document: Mapping[str, object]) -> bool:` | `worker_notification.py:71` | 1 |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | `        assert host.clock.now == 30 + (grace or supervision._WAIT_STEP_SECONDS)` | `test_supervision.py:1532` | 1 |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | `        assert host.clock.now == 45 + supervision._WAIT_STEP_SECONDS` | `test_supervision.py:1693` | 1 |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | `def test_supervision_main_requires_host_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:` | `test_supervision.py:1717` | 1 |
| `wiki/sdd-tooling/sdd/worker-supervision.md` | MODIFY | `calling ` + "`systemctl suspend`" + `. Zero grace still takes a final complete poll before any dispatch.` | `worker-supervision.md:42` | 1 |
| `wiki/sdd-tooling/sdd/worker-supervision.md` | MODIFY | `- ` + "`tmux`, `systemctl` or `busctl`" + ` is missing;` | `worker-supervision.md:62` | 1 |
| `wiki/sdd-tooling/sdd/worker-supervision.md` | MODIFY | `- **Real suspension has not been exercised.** This release has the real-suspend gate enabled, so ` + "`arm`" | `worker-supervision.md:144` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Dependencies of `supervision.py` stay stdlib plus function-local imports of sibling SDD scripts.
- Clocks, the runner, the proc root and the environment stay injectable; every new behaviour is
  tested through the existing doubles, never through a real process.
- Keep every `_locked` block free of subprocesses that can take long and of sleeps (its docstring
  says so); Module 3 removes the one exception.
- `black` at 120 columns; Google-style docstrings; no `print`.

### Known Risks / Gotchas
- **Module 2 lengthens two existing test expectations** (`test_final_poll_is_required` for grace 0,
  `test_watch_reports_workers_that_vanish` for the deadline poll). `run_watch`'s fake `sleep`
  asserts `0 < seconds <= 30`, which still holds.
- **Module 3 and same-process locks.** `flock` is per open file description, so a second
  `_locked` in the same process blocks while the first is held. Tests that prove the lock is free
  call `status` / `cancel` from a thread and join with a timeout, as
  `test_watch_dispatch_releases_lock_before_waiting` does.
- **Module 4 cannot be reproduced in pytest**: the inherited markers come from a real tmux server.
  The test pins the argv. Operator check after merge, on a server started by
  `parrot sdd launch worker <FEAT-ID> --tmux --detach` with the sandbox on:
  `parrot sdd supervision arm --dry-run` reaches `watching`.
- **Module 5 removes three test lines**, not only one test: two
  `monkeypatch.setattr(supervision, "_HOST_SUSPEND_ENABLED", True)` calls
  (`test_supervision.py:1670` and `:1735`) would raise `AttributeError` once the constant is gone.
- **Module 6 must not create the state directory for an unowned `watch`**:
  `test_preflight_refuses_worker_markers` and `test_invalid_durations` assert that it does not exist.
- **Module 6 must re-raise unexpected exceptions.** The test doubles raise `AssertionError` from
  inside the watcher (scripted events, unexpected argv). Turning those into an exit code would let
  a test that expects exit 1 pass for the wrong reason. Only `_RUN_ERRORS` and `ValueError` become
  exit 1; anything else is recorded and re-raised.

### External Dependencies
None. `env` is coreutils, already present wherever `systemctl` and `busctl` are.

### Known Shortcuts
None.

---

## Decisions

```yaml
schema_version: 1
document_id: scripts-supervision-fixes
entries:
  - id: watcher-launch-drops-server-markers
    statement: arm starts the supervision watcher with every worker marker removed from its environment, after arm has checked the operator environment; the watcher keeps refusing markers in its own environment.
    relation: requires
    about: [sdd-tooling]
    targets: ["sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm"]
    contradicts: []
    supersedes: []
    rationale: "A tmux server started by a worker launch keeps the markers in its global environment, so the watcher pane inherited them and arm could never succeed on that server. The markers of the server say nothing about the watcher; the operator environment does."
    rejected_alternatives:
      - "Keep refusing and ask the operator to clean the tmux global environment: the feature stays unusable on every server a sandboxed worker started."
      - "Drop the marker check from the watcher: a watch started from a worker session would no longer be refused."
  - id: report-generated-outside-control-lock
    statement: The supervision control lock is never held while a report is generated; the watcher re-checks run id and phase under the lock before it publishes the report.
    relation: forbids
    about: [sdd-tooling]
    targets: ["sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace"]
    contradicts: []
    supersedes: []
    rationale: "Report generation runs Git and tmux for every worktree. Holding the lock meanwhile blocks cancel and status, which are the operator's only way to disarm."
    rejected_alternatives:
      - "Add timeouts to every Git call and keep the lock: cancel would still wait for the sum of those timeouts."
```

## Consequences

<!-- decision-audit: input_digest=sha256:df6c2927b2251ccd35fa4ebc6117a7b2a22de77e0fd7068106186f3df207901f evaluation_digest=sha256:e23770a73c1fe8c01c9e729f48d084e5e95c8441e05f1dcd251f1e9d43478a2f rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:scripts-supervision-fixes#watcher-launch-drops-server-markers@1; scope: sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm; message: sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm impacts 0 dependent(s): none; inferred: sym:packages/ai-parrot/tests/sdd/test_supervision.py#Host.arm
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:scripts-supervision-fixes#report-generated-outside-control-lock@1; scope: sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace; message: sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_watch_claimed, sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#watch

Diagnostics:
- none

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: bugfix, sdd-worker, supervision, suspend, tmux
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "sdd-tooling"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "bugfix",
      "sdd-worker",
      "supervision",
      "suspend",
      "tmux"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:e23770a73c1fe8c01c9e729f48d084e5e95c8441e05f1dcd251f1e9d43478a2f",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:4a30d48650298a20dd80c86ccd1ea1a2c1b2c6647b4a791517a1b30c2b51e38a",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm impacts 0 dependent(s): none; inferred: sym:packages/ai-parrot/tests/sdd/test_supervision.py#Host.arm",
      "participants": [
        {
          "decision_id": "adr:spec:scripts-supervision-fixes#watcher-launch-drops-server-markers",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:ef2326fb54363a4f5cfc22b5f289eeaf6fac3d02beb6eff4ef913c1c807b017a",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_watch_claimed, sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#watch",
      "participants": [
        {
          "decision_id": "adr:spec:scripts-supervision-fixes#report-generated-outside-control-lock",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:df6c2927b2251ccd35fa4ebc6117a7b2a22de77e0fd7068106186f3df207901f",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:411f63a07181dae9195ad01ce4badf10031920f3fe88e8eb51b7eb71da9e41a5",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] `issue:48331d46c0c9` asked for a spec decision: may `arm` strip the worker markers from the watcher's environment? — *Resolved (default chosen for the unattended run)*: yes, only at the `arm` launch, after `arm` checked the operator environment. The watcher's own refusal is untouched, so a `watch` started from a real worker session still exits 2. The alternative (keep refusing and tell the operator to clean the tmux global environment) keeps the feature unusable on any server a sandboxed worker started. Owner review welcome.
- [x] Shortest CPU sampling interval — *Resolved*: 5 seconds, the value the issue suggests. It delays the dispatch by at most 5 seconds and never advances it.
- [x] Remove or keep the always-open `_HOST_SUSPEND_ENABLED` gate — *Resolved*: remove, as `issue:55dd4a3ca03e` asks; behaviour is unchanged because the constant is `True` and nothing sets it. Owner review welcome: restoring a kill switch would be a new, configurable feature.
- [x] Reuse `brief_meta.parse_brief` or keep the regex — *Resolved*: keep the regex and record why (§2 item 6).
- [x] Should `status --json` carry the failure record — *Resolved*: no; the JSON stays the state document or `null`. Listed as Deferred.
- [x] Should `cancel` delete `last-failure.json` — *Resolved*: no; only a launch that passes the launch check deletes it, so the reason of the last failed run stays visible until the operator arms again.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document — spec authored from eight ledger issues by /sdd-fix)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/worker-supervision.md` — update:
    - *Configuration & Parameters*: zero or short grace still waits at least 5 seconds for the final poll; add the 5-second minimum to the fixed values; list `last-failure.json` among the 0600 files.
    - *Refusals and exit codes*: `env` joins the required tools; a marker left in the tmux server's environment by a worker launch does not affect the watcher.
    - *Usage Examples*: `status` lists closed sessions in their own block and prints the last watcher failure.
    - *Recovery*: a failed watcher leaves its reason in `last-failure.json`; `arm` prints it; the next launch clears it.
    - *Gotchas*: reword "Real suspension has not been exercised" without the gate.
- **API modules** (informational):
  - `parrot.sdd.scripts.supervision`

---

## Worktree Strategy

- **Isolation**: one feature worktree `feat-FEAT-1108-scripts-supervision-fixes`.
- **Module dependency graph**: M6 → M5 (M6 imports `write_json`, which M5 creates). M8 → M2, M4, M5, M6, M7 (the page documents their behaviour).
- **Shared files**: `supervision.py` and `test_supervision.py` are modified by M1–M7, so their tasks are serialized in module order.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-1097 (merged to `dev`).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Jesus Lara | Initial spec from ledger issues 1658d923370e, 48331d46c0c9, d69b31c31068, 426c3c865a1c, b93f0985a823, c12173930dcc, 55dd4a3ca03e, f8231a4a9f4d |
