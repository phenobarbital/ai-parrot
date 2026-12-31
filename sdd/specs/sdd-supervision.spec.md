---
jira: NAV-11089
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-worker, tmux, supervision, suspend]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/worker-supervision.md
  api_modules:
    - parrot.sdd.scripts.supervision
---

# Feature Specification: SDD Worker Supervision (suspend the host when every worker is quiet)

**Feature ID**: FEAT-1097
**Date**: 2026-12-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.5

---

## 1. Motivation & Business Requirements

### Problem Statement

Detached `sdd-worker` sessions (`parrot sdd launch worker <KEY> --tmux --detach`) run for hours.
The operator either stays up to watch them or goes to bed and leaves the computer on all night,
although the last worker often stops an hour later. Nothing today turns "no worker is making
progress any more" into an action.

A worker cannot be trusted to announce its own end: it may crash, hit a usage limit, end its turn
mid-job or stop to wait for an answer. The existing completion receipt
(`worker_notification.record_completion`) fires only when every task is `done`. The signal that
matters is observed from outside: nothing is progressing.

### Goals

1. **G1** — The operator arms a supervisor on demand with `/sdd-supervision`; it never runs by default.
2. **G2** — The supervisor is a deterministic script in its own tmux session, not an LLM agent. It
   spends no tokens and it is the only component that suspends the host.
3. **G3** — It watches every live worker tmux session of the user (all repositories), including
   workers launched after arming, and suspends the host with `systemctl suspend` once all of them
   have been quiet for N minutes (default 30).
4. **G4** — Before suspending it writes a per-worker report that tells finished workers from
   stalled ones, and gives a cancellable grace period.
5. **G5** — The operator can inspect (`--status`) and disarm (`--cancel`) it; it disarms itself
   when it suspends.

### Non-Goals (explicitly out of scope)

- Workers do not emit "finished" events; no change to `worker_notification` or to the worker agent.
- Power-off or hibernate: suspend keeps the tmux sessions for inspection in the morning.
- Resuming, relaunching or unblocking a stalled worker.
- Deferred: worktree file-mtime signal — a seat that writes files while its worker's tree uses no CPU.
- Deferred: `--poll-seconds` and `--busy-cpu-percent` CLI flags — field evidence that the constants
  need per-host tuning.
- Deferred: macOS (`pmset sleepnow`) and Windows support — a user of the SDD tooling on those hosts.
- Deferred: naming the stall cause (usage limit, waiting for input) — the report carries the last
  lines of each pane instead, which show it to a human.
- Deferred: a `sdd/config.json` key for the defaults — a second operator who wants other defaults.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5fdca13fa7c5926a000ee3dd121973e2e44a1e528cd60bfa7fa03a711913f75e evaluation_digest=sha256:2516fee10ae236aa2e1f1fc00134367370f8e3a8304bde66ef96cc3486ff2433 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`/sdd-supervision` is a thin slash command over a new helper, `parrot sdd supervision arm|status|cancel|watch`.

### Ownership and cancellation

- `arm` checks Linux, worker markers, tools, logind and a complete poll with at least one live
  worker. Target the user's default tmux server explicitly for every operation. Refuse an
  existing watcher or a collision with the exact session name `parrot-supervision`. Repeat
  the collision check under the lock before creating the session.
- Resolve `$XDG_STATE_HOME/parrot-sdd/supervision/` once (fallback
  `~/.local/state/parrot-sdd/supervision/`). Forward the effective absolute `XDG_STATE_HOME`
  alongside `DESKTOP_KEYS`. Use a private directory (0700), atomic state writes and private
  files (0600). Serialize transitions with `flock` on a stable `control.lock`. Release before
  sleeping. Locking the replaced JSON inode would leave concurrent writers unprotected.
- Under the lock, generate a fresh random run ID, create the detached session and record its
  tmux session and pane IDs and options in `state.json` as `starting`. Pass the run ID via
  the child environment. The watcher takes the lock and verifies the IDs, exact session name,
  pane PID against its own PID, run ID and options. Only this process can claim `starting`
  once. A direct, duplicate or replayed `watch` exits 2 without changing state. Repeat
  preflight and require a complete initial sample with a live worker before publishing `watching`.
- `arm` waits up to 10 seconds for this run's `watching` state. On death or timeout revoke
  only that launch and clean up its owned session. On success print workers, thresholds,
  state directory and cancel command.
- Each watcher write and final dispatch must revalidate the run ID and phase under the lock.
  Verify the live pane identity again before dispatch. If this probe fails, abort grace.
  `cancel` marks the verified run `cancelling` under the same lock, targets only the owned
  session ID, confirms exit and removes that run's state. Retain the revocation on kill failure.
  A revoked watcher exits without recreating state. If cancellation wins the lock before
  dispatch it prevents suspension. Once dispatch starts, report that cancellation is too late.
  Ambiguous ownership, failed kill or unverified exit returns 1 with a diagnostic.

### Activity and reporting

1. Poll every 30 seconds with one `tmux list-panes -a -F` call across repositories. Group
   panes by session ID. Any live active pane keeps its `sdd-` session active. A new session,
   pane or replacement process starts a full quiet window, even on name or PID reuse. Dead
   panes cease blocking suspension.
2. Use monotonic time for durations and UTC wall time for timestamps. Tree CPU usage of at least
   5% of one core over the actual interval resets quiet time. So does one progress signal, chosen
   per session at each poll:
   - **Claude session** (its worktree has a transcript modified since the tmux session was
     created): a change in the newest such modification time. `#{window_activity}` is ignored, because an idle Claude Code screen redraws.
   - **No current transcript** (other hosts, or a Claude worker that has not written one yet): a
     change in `#{window_activity}`, as before.

   The transcripts of a session are every `*.jsonl` below
   `~/.claude/projects/<slug>/`, subagent files included, where `<slug>` is the resolved session
   path with each non-alphanumeric character replaced by `-`. Only modification times are read,
   never contents. A file last modified before the session's `#{session_created}` belongs to
   earlier work and is ignored. An absent directory or no current file means no transcript. Any other read error makes
   the observation incomplete. A change of signal source restarts the full quiet window.
   Only a complete successful listing establishes disappearance or emptiness.
3. On an incomplete observation enter `observation-failed`, record the reason, discard grace
   and invalidate quiet baselines. Retry next poll. The first complete poll starts fresh
   windows for all live workers. Never count an observation gap toward quiet or grace.
4. Keep separate report history keyed by session ID. Retain the last name, path, pane identity,
   signal and quiet duration after disappearance. Mark the worker `vanished` and freeze its
   duration at the last observation. Refresh task and Git data where available. Mark missing
   output or tree health unavailable. Never capture a replacement session's output.
5. When all live workers are quiet for `--quiet-minutes` (default 30), write a private
   `report-<UTC timestamp>.md` covering the entire history. A write failure stops the run
   without suspending. Notify via `notify-send` (best effort) and poll through grace (default
   120 seconds), shortening the last sleep to the deadline. Activity or a new live worker
   returns to `watching`.
6. At the deadline, including zero grace, take a fresh complete poll and recheck all quiet
   conditions. If membership or presence changed during grace, refresh the report and repeat
   the check. Under the control lock verify ownership. A dry run skips dispatch. Otherwise
   record `suspending` as the cancellation deadline and issue `systemctl suspend` once.
   Release the lock before waiting for the result. Success or dry run
   removes this run's state and exits. Failure persists a disarmed `suspend-failed` record
   with the error and report path. Never retry suspension automatically.

### Component Diagram

```
/sdd-supervision ──→ parrot sdd supervision arm ──→ tmux session "parrot-supervision"
        │                                                   │
        ├──→ … status ──→ state.json ←── writes ── parrot sdd supervision watch
        └──→ … cancel ──→ revoke + verify exit               │  every 30 s
                                                             ├─ incomplete → reset and retry
                                                             ├─ active → restart quiet window
                                                  all quiet ─→ report + notify-send → grace
                                                             └─ final poll + ownership check
                                                                → dry run or one suspend attempt
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.sdd.cli.VERBS` | one new noun | `supervision` → `arm`, `status`, `cancel`, `watch` |
| `worktree_status.discover_worktree_reports` | uses | task counts and dirty state for the report |
| `worker_notification.DESKTOP_KEYS` | uses | desktop variables `arm` forwards to the watcher session |
| tmux session naming (`sdd-…`) | reads | worker sessions are recognised by the `sdd-` prefix |
| `scripts/sdd/check_asset_sync.py` | runs | `sdd-*` globs already cover the new command files |

### Data Models

`state.json` (schema 1):

```json
{
  "schema_version": 1,
  "pid": 12345,
  "armed_at": "2026-12-30T02:10:00+00:00",
  "updated_at": "2026-12-30T02:40:30+00:00",
  "run_id": "f21aaeef306d471eb6f2a88f6684807c",
  "session_id": "$12",
  "pane_id": "%19",
  "phase": "watching",
  "report_path": null,
  "quiet_minutes": 30,
  "grace_seconds": 120,
  "dry_run": false,
  "error": null,
  "workers": [
    {"session_id": "$8", "name": "sdd-feat-1096-private-sdd-research", "path": "/…/feat-FEAT-1096-private-sdd-research",
     "presence": "live", "quiet_seconds": 12, "last_signal": "output"}
  ]
}
```

Active phases are `starting`, `watching`, `observation-failed`, `grace` and `suspending`.
`pid` may be null until the child claims the run. `presence` is `live`, `dead` or `vanished`.
`last_signal` retains the last `transcript`, `output` or `cpu` signal across quiet polls, initially null.
Use null for unknown quiet time. `cancelling` revokes dispatch permission and permits a
cleanup retry. `suspend-failed` is terminal and disarmed.

`status` and `status --json` preserve failure evidence across reads. Explicit `cancel` clears
it. A new accepted launch replaces it. Remove stale active state only after confirming the
owner is gone. For status and cancel, a confirmed absent server means no session survives.
If the probe is inconclusive, report unknown and leave state intact. With no state and no
watcher, JSON output is `null`.

### New Public Interfaces

```
parrot sdd supervision arm [--quiet-minutes N] [--grace-seconds S] [--dry-run]
parrot sdd supervision status [--json]
parrot sdd supervision cancel
parrot sdd supervision watch --quiet-minutes N --grace-seconds S [--dry-run]   # internal, requires an owned launch
/sdd-supervision [--status | --cancel] [--quiet-minutes N] [--dry-run]
```

Exit codes: `0` success (`status` and `cancel` exit 0 also when nothing is armed); `2` refusal
(`arm`/`watch` preflight); `1` operational failure, including unverified cancellation or a failed suspend.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Supervision helper | R7 | `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) | G2–G5, AC1–AC14, AC21–AC24 | 1 module | ~550 |
| M2: CLI mount | R6 | `VERBS` — verified: `packages/ai-parrot/src/parrot/sdd/cli.py:299` | G1, AC15 | one dict entry | ~8 |
| M3: Slash command and host copies | R7 | layout of `/remove-worktree` — verified: `.claude/commands/remove-worktree.md:1`. Does NOT Exist `.claude/commands/sdd-supervision.md` (query: `ls .claude/commands/sdd-supervision.md`) | G1, AC16, AC17 | 3 authored markdown files; packaged copies generated | ~90 |
| M4: Documentation | R7 | commands table — verified: `docs/sdd/WORKFLOW.md:190`. Does NOT Exist `wiki/sdd-tooling/sdd/worker-supervision.md` (query: `ls wiki/sdd-tooling/sdd/worker-supervision.md`) | AC18 | 1 wiki page, 2 table rows | ~70 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 3 · deferred 6 · est. new LOC 718

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Supervision helper | no | §2 lifecycle and §3 sampling contracts | Requires review of CPU accounting and cancellation races, plus the §8 idle measurement. |
| M2: CLI mount | yes | exact dict entry in the skeleton | — |
| M3: Slash command and host copies | yes | frontmatter and steps fixed below; twins follow `sdd-status` | — |
| M4: Documentation | yes | page outline in §10 | — |

### Module 1: Supervision helper
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`,
  `packages/ai-parrot/tests/sdd/test_supervision.py`
- **Also edits**: one `SCENARIOS` entry in `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- **Responsibility**: preflight, arm, watch loop, status, cancel, report.
- **Depends on**: `worktree_status`, `worker_notification` (existing).
- **Rules**: standard library only at import time (`worktree_status` is imported inside
  `worker_report`). Pass the runner, monotonic and wall clocks, sleep, state root via environment,
  and proc root through all paths. In tests replace the lazy worktree discovery call with a fake.
  Its production implementation performs its own Git and proc reads. Never exercise live workers,
  notifications or the real suspend command in automated tests.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/supervision.py  (new)
  """Arm, inspect and cancel the supervisor that suspends the host once every sdd-worker is quiet."""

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
      # Newest current transcript mtime in nanoseconds; None when the session has none.
      transcript_mtime: int | None = None


  def transcript_mtime(worktree: Path, *, since: int, env: Mapping[str, str] | None = None) -> int | None:
      """Return the newest mtime (ns) of the worktree's Claude transcripts modified at or after
      ``since`` (the tmux session's creation, epoch seconds), None when there are none.

      Read under $HOME/.claude/projects/<slug>/ recursively. Raise OSError when an existing
      directory or file cannot be read. Never open a transcript.
      """


  def state_dir(env: Mapping[str, str] | None = None) -> Path:
      """Return $XDG_STATE_HOME/parrot-sdd/supervision, else ~/.local/state/parrot-sdd/supervision (created 0700)."""

  def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:
      """Sum utime, stime, cutime and cstime for each live tree member once.

      Include waited children to retain CPU between polls. Identify a process by PID and
      starttime. Retry a changing tree once. Raise OSError for unreadable required data,
      inconsistent ancestry or an unstable snapshot. Never substitute zero for missing data.
      """

  def sample_workers(run: Runner, *, proc_root: Path = Path("/proc")) -> list[WorkerSample]:
      """Group all sdd- panes on the default server by session ID, excluding SESSION_NAME.

      Return [] only on a complete successful listing with no workers. Raise OSError on
      tmux failure, timeout, malformed worker or unclassifiable row, or incomplete CPU data.
      """


  def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:
      """Return why supervision cannot run here, ``None`` when it can.

      Refuse non-Linux, presence of any WORKER_MARKERS key (even empty), missing tmux,
      systemctl or busctl, and any CanSuspend result other than yes.
      """

  def observe(last_active: dict[str, float], previous: Mapping[str, WorkerSample],
              samples: Sequence[WorkerSample], *, now: float, elapsed: float) -> dict[str, str | None]:
      """Fold one poll into ``last_active``; return each signal (``transcript``, ``output``, ``cpu`` or ``None``).

      Key both maps by session ID. Drop vanished sessions only from active tracking.
      A new live pane, changed (PID, starttime) or changed signal source starts at now. For
      stable live panes compare CPU deltas and the transcript mtime, or window activity when
      there is no transcript. A pane is busy when delta ticks reach
      elapsed * SC_CLK_TCK * BUSY_CPU_PERCENT / 100. Read SC_CLK_TCK via os.sysconf.
      Raise OSError on clock or counter regression or nonpositive elapsed. A dead pane
      cannot signal. Keep the last non-null signal separately for status and reports.
      """

  def all_quiet(last_active: Mapping[str, float], samples: Sequence[WorkerSample], *, now: float,
                quiet_seconds: float) -> bool:
      """Require a known full window for every live session in a complete poll.

      Only a successfully observed absence of live workers qualifies immediately.
      Never call on failed observations or before the initial live-worker check.
      """

  def worker_report(sample: WorkerSample, *, vanished: bool, quiet_seconds: float | None,
                    run: Runner) -> dict[str, object]:
      """Report one last-known worker, using its worktree and exact surviving pane IDs only.

      Match discover_worktree_reports by resolved worktree path. For a brief, match its own
      sdd/briefs/<slug>.index.json. Missing, unreadable, ambiguous or empty indexes are unknown.
      Every task done or done-with-issues means finished. Any open task means unfinished.
      Respect dirty_unknown. Mark unavailable output explicitly, including for vanished workers.
      """

  def write_report(history: Mapping[str, WorkerSample], current_ids: set[str],
                   quiet_seconds: Mapping[str, float | None], *, wall_now: float,
                   run: Runner, directory: Path) -> Path:
      """Write one section per observed session, including history IDs absent from current_ids.

      Use a private atomic file. Propagate write errors so the watcher cannot suspend.
      """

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

  def main(argv: Sequence[str] | None = None) -> int:
      """Dispatch ``arm``, ``status``, ``cancel`` and ``watch`` (argparse; ``--help`` exits 0)."""
  ```

### Module 2: CLI mount
- **Path**: `packages/ai-parrot/src/parrot/sdd/cli.py`
- **Responsibility**: expose the helper as `parrot sdd supervision <verb>`.
- **Depends on**: Module 1 (the mount test imports the module).
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/sdd/cli.py:299 (VERBS), inserted before `"coder": {` (cli.py:433)
      "supervision": {
          "arm": ("supervision", ("arm",), "Arm the worker supervisor: suspend the host once every worker is quiet."),
          "status": ("supervision", ("status",), "Show whether the supervisor is armed and each worker's activity."),
          "cancel": ("supervision", ("cancel",), "Disarm the worker supervisor."),
          "watch": ("supervision", ("watch",), "Run the internal watcher for an owned arm launch."),
      },
  ```

### Module 3: Slash command and host copies
- **Path**: `.claude/commands/sdd-supervision.md`, `.agents/skills/sdd-supervision/SKILL.md`,
  `.agent/workflows/sdd-supervision.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md`
- **Also edits**: `manifest.json` and the three packaged copies are produced by
  `python scripts/sdd/check_asset_sync.py --write`; `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json`
  gains the three targets.
- **Responsibility**: the operator-facing entry point.
- **Depends on**: Module 2 (the command calls `parrot sdd supervision`).
- **Interface Skeleton**:
  ```markdown
  ---
  description: Arm, inspect or cancel the worker supervisor that suspends this computer once every sdd-worker is quiet
  argument-hint: "[--status | --cancel] [--quiet-minutes N] [--dry-run]"
  allowed-tools: Bash
  disable-model-invocation: true
  ---
  # /sdd-supervision — Suspend the Host When Every Worker Is Quiet
  ## Guardrails   (only the user starts it; never run `systemctl suspend` yourself; never arm from a worker)
  ## Steps
  1. `--status` → `parrot sdd supervision status`; stop.
  2. `--cancel` → `parrot sdd supervision cancel`; stop.
  3. Otherwise: `parrot sdd supervision status`, then `parrot sdd supervision arm [flags]`.
  4. Relay the helper's output verbatim: watched workers, thresholds, state directory, cancel command.
  ```
  The `.agents` skill follows `.agents/skills/sdd-status/SKILL.md` (summary + link to the command
  body); the `.agent` workflow carries the same steps without Claude frontmatter keys.

### Module 4: Documentation
- **Path**: `wiki/sdd-tooling/sdd/worker-supervision.md`
- **Also edits**: `docs/sdd/WORKFLOW.md` and `sdd/WORKFLOW.md` (its packaged copy is regenerated by
  `check_asset_sync.py --write`).
- **Responsibility**: operator page and the two command tables.
- **Depends on**: Module 3 (documents the command as shipped).

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot/tests/sdd/test_supervision.py`, with a fake `run`, a fake clock and a
temporary `proc_root` / state directory.

| Test | Module | Description |
|---|---|---|
| `test_sample_workers_keeps_only_worker_sessions` | M1 | Group multiple panes across repositories, exclude supervisor, distinguish dead panes from vanished sessions |
| `test_incomplete_poll_inhibits_suspend` | M1 | Failed or timed-out tmux, malformed worker row, unreadable proc data and regressing ticks during watching, grace or final poll reset timers. A successful empty listing after startup can qualify. |
| `test_tree_cpu_ticks_sums_descendants` | M1 | Sum parent, child and grandchild, exclude unrelated PIDs and reject unreadable required data |
| `test_reaped_child_cpu_counts` | M1 | At 100 ticks/s a reaped child's 165 ticks over 30 s exceed 150. A live child transferring to waited totals is counted once. |
| `test_process_replacement_resets_window` | M1 | Reused PID with new starttime, session name reuse and new pane each restart timing |
| `test_observe_output_signal_resets_quiet_window` | M1 | Changed window activity resets monotonic quiet time. Wall-clock jumps cannot shorten quiet or grace. |
| `test_redraw_does_not_reset_transcript_session` | M1 | With a transcript, changed window activity alone does not reset the window; a changed transcript mtime does |
| `test_transcript_lookup` | M1 | Path to slug, newest of main and subagent files, absent directory gives None, unreadable file is an incomplete poll, a change of source restarts the window |
| `test_stale_transcript_is_ignored` | M1 | A transcript older than the session gives None and pane output resets the window; a write after creation switches the source and restarts the window |
| `test_observe_cpu_signal_resets_quiet_window` | M1 | tick delta ≥ 5 % ⇒ `cpu`; below ⇒ `None` |
| `test_observe_new_worker_starts_full_window` | M1 | a worker first seen now is not quiet, whatever its output age |
| `test_all_quiet_requires_every_worker` | M1 | one active worker blocks; dead pane and no workers count as quiet |
| `test_preflight_refusals` | M1 | Reject each worker marker independently for arm and watch, including Claude and Google without MODE. Cover non-Linux, missing binaries and unavailable logind. |
| `test_arm_refuses_when_armed_or_no_workers` | M1 | exit 2, no session started |
| `test_invalid_durations` | M1 | Both launch paths reject non-finite times, nonpositive quiet minutes and negative grace before any side effects |
| `test_watch_requires_owned_launch` | M1 | Reject direct watch, duplicate claim, wrong PID, replay and no initial live worker. No state mutation or dispatch. |
| `test_arm_handshake` | M1 | Race two arms, ignore stale state, forward XDG state root despite stale server environment, clean up only this launch on timeout |
| `test_cancel_serializes_with_dispatch` | M1 | Cancel during startup, grace or before final dispatch. Verify exit, prevent stale writes and refuse unrelated sessions, kill failures and late cancellation. |
| `test_final_poll_is_required` | M1 | Zero or partial-poll grace still checks for new workers, activity and observation failure immediately before dispatch |
| `test_watch_suspends_once_and_disarms` | M1 | all quiet → report → grace → `systemctl suspend` called once → `state.json` removed |
| `test_watch_grace_aborts_when_worker_turns_active` | M1 | back to `watching`; suspend not called |
| `test_watch_dry_run_never_suspends` | M1 | report written; no suspend call; exit 0 |
| `test_watch_records_suspend_failure` | M1 | non-zero suspend ⇒ exit 1, `phase: suspend-failed` |
| `test_worker_report_verdicts` | M1 | finished / unfinished / unknown; brief index fallback |
| `test_vanished_workers_remain_in_report` | M1 | Last worker exits successfully before or during grace. Preserve identity and task verdict, show unavailable output and avoid capturing a replacement. |
| `test_report_failure_prevents_suspend` | M1 | Failed private report write exits 1 with no dispatch |
| `test_status_and_cancel_handle_stale_state` | M1 | Remove stale active state only on confirmed exit. Keep state on an uncertain probe. |
| `test_failed_suspend_survives_status` | M1 | Repeated text and JSON reads preserve the disarmed failure. Cancel clears it, rearm replaces it and stale evidence cannot satisfy startup. |

M3 and M4 add markdown only (no branch, loop or parser), so they have no unit-test rows; the
existing asset and installer tests below cover them.

### Integration Tests

| Test | Description |
|---|---|
| `test_sdd_cli_mounts_every_helper` (existing) | the new module is mounted and every verb answers `--help` with exit 0 |
| `test_installer.py` (existing) | the three new asset targets install on their hosts; `test_packaged_skills_match_repo` resolves paths from the repository root, not the working directory (v0.3) |
| `test_check_asset_sync.py` (existing) | the pinned packaged-target count rises from 96 to 99 (v0.3) |
| `test_wheel_only_foreign_repo.py` (existing) | documented `parrot sdd supervision` invocations run from a wheel in a foreign repository |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_supervision.py
- packages/ai-parrot/tests/sdd/test_sdd_cli.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
- tests/sdd_scripts/test_check_asset_sync.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def fake_run() -> FakeRun:
    """Script tmux, busctl, systemctl, git and notify-send. Reject unexpected calls."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** `arm` creates one detached `parrot-supervision` session. It prints the workers, thresholds, state directory and cancel command only after a matching fresh `watching` handshake within 10 seconds.
- [ ] **AC2** `arm` exits 2 without launching on a session collision, incomplete initial poll, no live worker, non-Linux host, missing tmux, systemctl or busctl, or a logind result other than `yes`.
- [ ] **AC3** `arm` and `watch` exit 2 if any of `PARROT_SDD_SANDBOX_MODE`, `PARROT_SDD_SANDBOX_BACKEND`, `PARROT_SDD_SANDBOX_ROOTS` or `PARROT_SDD_AGY_UNATTENDED` is present, including an empty value.
- [ ] **AC4** The watcher counts every tmux session of the user's default server whose name starts with `sdd-`, whatever repository it belongs to, and never counts `parrot-supervision`.
- [ ] **AC5** Progress or at least 5% of one core over a poll interval in any live pane resets the session's quiet window. Progress is a newer transcript for a session that has one modified since the session was created, and pane output only for a session that has none. CPU includes waited children. A replaced process starts a full window even if its PID is reused.
- [ ] **AC6** A worker session that appears after arming is watched, and its quiet window starts when it is first seen.
- [ ] **AC7** Dead panes and sessions confirmed absent by a complete poll cease blocking suspension. A failed poll never establishes absence.
- [ ] **AC8** After the quiet interval (default 30 minutes), the report includes one section per session seen during the run, including dead and vanished workers. Show name, worktree, presence, tasks done/total, tree health, quiet time and last pane lines, explicitly marking unavailable values. Report write failure prevents suspension.
- [ ] **AC9** The report marks as unfinished every worker that has open tasks, and as unknown every worker without a readable index.
- [ ] **AC10** After writing the report, attempt desktop notification and poll through grace (default 120 seconds). New live workers or activity abort grace. A fresh complete poll must confirm quiet at the deadline, even for zero grace.
- [ ] **AC11** After the final check, only the current owner may dispatch `systemctl suspend` once under the §2 cancellation protocol. On success remove that run's state and exit 0.
- [ ] **AC12** With `--dry-run` the watcher writes the report and exits 0 without running `systemctl suspend`.
- [ ] **AC13** A failed suspend exits 1 without retry. Both status formats preserve and display the disarmed `suspend-failed` state, error and report path until explicit cancellation or an accepted rearm.
- [ ] **AC14** `status` displays the phase, each worker's presence, activity or quiet time and last signal, or “not armed” and the newest report path when available. `status --json` returns the state or `null`. Both status and cancel exit 0 when confirmed disarmed. An uncertain probe preserves state and exits 1.
- [ ] **AC15** `parrot sdd supervision arm|status|cancel|watch --help` each exit 0 and `test_sdd_cli_mounts_every_helper` passes.
- [ ] **AC16** `/sdd-supervision` exists for Claude Code, with `.agents` and `.agent` copies, declares `disable-model-invocation: true`, and `python scripts/sdd/check_asset_sync.py --check` passes.
- [ ] **AC17** The command text never runs `systemctl` itself: every suspend goes through `parrot sdd supervision watch`.
- [ ] **AC18** `wiki/sdd-tooling/sdd/worker-supervision.md` exists, both command tables list `/sdd-supervision`, and `parrot sdd techwiki check` passes.
- [ ] **AC19** Every test in the Validation Contract passes, and no existing `parrot sdd` command changes behaviour.
- [ ] **AC20** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC21** Incomplete polls during watching, grace or final verification enter `observation-failed`, cancel grace and inhibit suspension. Recovery restarts full quiet windows. Wall-clock changes cannot shorten either timer.
- [ ] **AC22** Concurrent arms produce at most one owner. A direct, duplicate, mismatched or replayed `watch` exits 2. A stale file cannot acknowledge startup. Parent and child use the same state directory even with a different tmux server environment.
- [ ] **AC23** Successful cancellation before dispatch revokes ownership, confirms termination and prevents state recreation or suspension. Late cancellation, ambiguous ownership or unconfirmed termination returns 1. Unrelated sessions remain untouched.
- [ ] **AC24** Before enabling real suspension, record the §8 host dry run for a full idle window and grace. Without a passing measurement keep the feature in dry-run testing and revise the signal if needed.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.sdd.scripts.worktree_status import discover_worktree_reports  # verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311
from parrot.sdd.scripts.worker_notification import DESKTOP_KEYS           # verified: packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py
class WorktreeTaskStatus(_IndexTask):   # line 65 — fields: id: str, status: str, completed_at: str | None
class WorktreeHealth(BaseModel):        # line 71 — dirty_count: int, dirty_unknown: bool, unpushed_count: int, live_process_count: int
class WorktreeReport(BaseModel):        # line 85 — feature_slug, feature_id, flow_type, worktree_path: str, branch,
                                        #           health: WorktreeHealth, tasks: list[WorktreeTaskStatus], index_found, ready_for_done
def discover_worktree_reports(repo_root: Path) -> list[WorktreeReport]:   # line 311
_TERMINAL_STATUSES = ("done", "done-with-issues")                         # line 488 (private: restate the two values, do not import)

# packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py
DESKTOP_KEYS = ("PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")  # line 21

# packages/ai-parrot/src/parrot/sdd/cli.py
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {          # line 299 — noun → verb → (module, argv prefix, help)
_UNMOUNTED: frozenset[str] = frozenset({...})                               # line 446 — do not add the new module here
def _mount(noun, verb, module, prefix, help_) -> None:                      # line 455 — calls parrot.sdd.scripts.<module>.main([*prefix, *args])

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py  (read for behaviour; do NOT import — it loads navconfig)
def tmux_session_name(feature_id: str, slug: str) -> str:   # line 765 — "sdd-<feature id>-<slug>", lower-cased
def live_worker_sessions(primary: Path) -> list[str]:        # line 828 — repository-scoped, names only
        if not name.startswith("sdd-"):                      # line 854
command = ["tmux", "new-session", "-d", "-s", name, "-c", str(worktree)]   # line 1246; "-e" assignments at line 1248

# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
BACKEND_ENV = "PARROT_SDD_SANDBOX_BACKEND"  # line 41, exported at line 1511
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"      # line 45, exported through native_root_env at line 1512
MODE_ENV = "PARROT_SDD_SANDBOX_MODE"        # line 46, optional override
def shell_prefix_state_root() -> Path:  # line 1119 — precedent for $XDG_STATE_HOME/parrot-sdd/<name>
```

Launcher and reuse constraints verified for M1:

- `packages/ai-parrot/src/parrot/sdd/launch_cli.py:36` defaults `--sandbox` to `None`.
  `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:1155–1159` sets MODE for
  explicit Claude options. Lines 1293 and 1316–1318 identify unattended Google workers via
  `PARROT_SDD_AGY_UNATTENDED` and BACKEND. Lines 1273–1275 set `remain-on-exit failed`,
  so a successful worker can disappear before report generation.
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:202–235` reads real proc and Git
  state. Stub discovery in tests and distinguish `dirty_unknown` from clean.
- `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:491–502` demonstrates
  `fcntl.flock` on a separate lock file. Its private task lock uses mode 0644. Use the
  stdlib primitive with a 0600 per-user lock here. Import `fcntl` only after the Linux check.

Host facts checked on 2026-12-30 (tmux 3.4, five live workers):

- `tmux display-message -p -t "=<session>:" "#{window_activity}|#{pane_pid}|#{pane_dead}|#{session_path}"`
  returns epoch seconds, the pane pid, `0`/`1` and the worker's worktree.
- Working workers showed an output age of 0–3 s, detached sessions included; a worker waiting at
  its prompt showed gaps of 27–38 s.
- `busctl call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager CanSuspend`
  prints `s "yes"`.
- Brief workers run in `fix-<key>-<slug>` worktrees, which `discover_worktree_reports` reports
  without tasks (`flow_type: "non-sdd"`); their index is `sdd/briefs/<slug>.index.json` in the
  worktree (`feature_launcher.py:559`, `_resolve_briefs`).

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `supervision.main` | `parrot sdd` CLI | `VERBS` entry → `_mount` | `packages/ai-parrot/src/parrot/sdd/cli.py:299`, `:455` |
| `supervision.worker_report` | `discover_worktree_reports` | function call, matched on `worktree_path` | `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311` |
| `supervision` `arm` | tmux | `tmux new-session -d -s parrot-supervision -e KEY=VALUE …` | pattern at `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:1246` |
| `.claude/commands/sdd-supervision.md` | asset packaging | glob `.claude/commands/sdd-*.md` | `scripts/sdd/check_asset_sync.py:36` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.sdd.scripts.supervision`~~ — does not exist yet (this feature creates it)
- ~~`.claude/commands/sdd-supervision.md`~~, ~~`.agents/skills/sdd-supervision/`~~, ~~`.agent/workflows/sdd-supervision.md`~~ — do not exist yet
- ~~`wiki/sdd-tooling/sdd/worker-supervision.md`~~ — does not exist yet
- ~~`packages/ai-parrot/tests/sdd/test_supervision.py`~~ — does not exist yet
- ~~`feature_launcher.all_worker_sessions()`~~ / a host-wide worker listing — not a real function; `live_worker_sessions` takes a `primary` and filters to that repository
- ~~a worker "finished" event or heartbeat file~~ — only the completion receipt `notify-complete.json` inside the per-launch cache exists, and only when every task is `done`
- ~~`parrot sdd launch workers --all`~~ — no such flag
- ~~a `supervision` key in `sdd/config.json`~~ — not read by `parrot.sdd.config`

### Edit Sites (Blueprint Anchors)

Verified against: `0e733c5275`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `test_wheel_only_foreign_repo.py:448` | 1 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `    "coder": {` | `cli.py:433` | 1 |
| `.claude/commands/sdd-supervision.md` | CREATE | — | — | — |
| `.agents/skills/sdd-supervision/SKILL.md` | CREATE | — | — | — |
| `.agent/workflows/sdd-supervision.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-supervision.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-supervision/SKILL.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-supervision.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` | MODIFY | `      "source": "claude/commands/remove-worktree.md",` | `manifest.json:392` | 1 |
| `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` | MODIFY | `  ".claude/commands/sdd-status.md",` | `asset_targets.json:70` | 1 |
| `wiki/sdd-tooling/sdd/worker-supervision.md` | CREATE | — | — | — |
| `docs/sdd/WORKFLOW.md` | MODIFY | ``| `/remove-worktree` | Safely remove stale or finished worktrees |`` | `docs/sdd/WORKFLOW.md:190` | 1 |
| `sdd/WORKFLOW.md` | MODIFY | ``| `/sdd-status` | `sdd-status` | Show task index status board across all per-spec indexes |`` | `sdd/WORKFLOW.md:462` | 1 |

- The three `_assets/…/sdd-supervision…` files, `manifest.json` and the packaged copy of
  `sdd/WORKFLOW.md` are written by `python scripts/sdd/check_asset_sync.py --write`, never by hand.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Helper shape: `argparse` subcommands and `main(argv) -> int`, like `remove_worktree.py`
  (`cmd_list` at `:265`, `main` at `:461`).
- State files: mode 0600, written to a temporary file and renamed, like `worker_notification._write` (`:71`).
- Start the watcher as a direct tmux pane process with `sys.executable -m parrot.sdd.scripts.supervision watch …`.
  Use argv, exact tmux IDs and bounded subprocess timeouts. Request the new session and pane IDs
  from `new-session -P -F`. Pass `PARROT_SUPERVISION_RUN_ID` and the resolved state home via
  `-e`. Guard every transition as in §2. A failed launch must never leave an authorized watcher.
- Treat non-finite durations, nonpositive quiet minutes and negative grace seconds as usage
  errors (exit 2). On zero grace perform a distinct final poll with positive elapsed time.
- Bound captured pane text to the last 20 lines per surviving pane. Cache discovery once per
  repository per report. Missing Git metadata affects the report only.
- `logging` for diagnostics; the operator-facing lines of `arm`, `status` and `cancel` go to stdout.
- Resolve a worker's repository with `git -C <path> rev-parse --path-format=absolute --git-common-dir`.

### Known Risks / Gotchas

- **An idle Claude Code screen is not silent.** The first host dry run (§8) failed: an untouched
  idle session printed after about two hours. Claude sessions are therefore judged by their
  transcripts. The transcript layout is a Claude Code internal; if it moves, the watcher falls back
  to pane output and never suspends (the safe direction).
- **A transcript written during the session still hides pane output.** Age is judged against the
  tmux session, not the process. If another Claude session writes in the same worktree, or a
  Claude worker is replaced by another host inside one tmux session, that worker's output is
  still ignored.
- **A silent tool call now counts as quiet.** While a command runs, the screen keeps changing but
  the transcript does not. A call longer than the quiet window that also uses under 5% CPU (a
  network wait, a `sleep`) no longer holds the suspend back.
- **A worker that ended its turn while a remote-model seat still runs** produces no output and
  little CPU. With the 30-minute default a seat call longer than that can be cut by the suspend.
  Suspend does not kill it; the call may fail on resume and the worker retries.
- **A worker waiting for a usage-limit reset is quiet** and does not hold the suspend back. The
  report shows it through the pane's last lines.
- The session name must not start with `sdd-`, or `live_worker_sessions` would count the watcher
  as a worker and consume a `fix_max_workers` slot.
- Polkit allows `systemctl suspend` only from an active local session. A tmux server started over
  SSH fails the `CanSuspend` preflight, by design.
- Only the default tmux server is watched; a worker on a custom socket (`tmux -L`) is invisible.
- Typing in an attached worker pane restarts the quiet window only for a session without a transcript.
- `feature_launcher` must not be imported: its import loads the project's settings into the environment.

### External Dependencies

None. Host tools used at run time: `tmux`, `systemctl`, `busctl`, `git`, and `notify-send` when present.

---

## Consequences

<!-- decision-audit: input_digest=sha256:5fdca13fa7c5926a000ee3dd121973e2e44a1e528cd60bfa7fa03a711913f75e evaluation_digest=sha256:2516fee10ae236aa2e1f1fc00134367370f8e3a8304bde66ef96cc3486ff2433 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-supervision.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: sdd-worker, supervision, suspend, tmux
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "sdd-worker",
      "supervision",
      "suspend",
      "tmux"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-supervision.spec.md"
    }
  ],
  "evaluation_digest": "sha256:2516fee10ae236aa2e1f1fc00134367370f8e3a8304bde66ef96cc3486ff2433",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:5fdca13fa7c5926a000ee3dd121973e2e44a1e528cd60bfa7fa03a711913f75e",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Does an idle Claude Code TUI stay silent for the full quiet window? — *Owner: Jesus Lara*.
      During M1, have the operator run `python -m parrot.sdd.scripts.supervision arm --dry-run`
      on the host with one idle live worker and no other activity. Record the start time, signal
      history, report path and outcome in the task evidence. Require 30 uninterrupted quiet
      minutes plus 120 seconds of grace, a report, successful disarm and zero suspend calls.
      A worker sandbox cannot perform this check. If idle redraws keep resetting the timer,
      revise the spec to evaluate transcript age before enabling real suspension.
      **Run 1 (2026-12-30): failed** — pane output at about 22:42 local on an untouched session.
      §2 now uses transcript age (v0.2).
      **Run 2 (2026-12-31): passed** with the transcript signal: report at 01:07:33Z, disarmed 122 s later,
      no suspend. Two workers were watched and the arm time was not captured; evidence in TASK-6919.
      A real `systemctl suspend` has not been exercised.
- [ ] Is `disable-model-invocation: true` accepted by every check that parses command frontmatter
      (`/security-check`, installer tests)? Verify in the M3 task — *Owner: implementing task*
- [x] Scope: one repository or the whole host? — *Resolved by the author*: the whole host (the
      user's default tmux server), because suspend is host-wide.
- [x] Do stalled workers (crashed, waiting for input or for a usage limit) hold the suspend back? —
      *Resolved in the request*: no; they are marked in the report.
- [x] Suspend or power off? — *Resolved in the request*: suspend.

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec was written from
> direct notes)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/worker-supervision.md` — create: what the supervisor does, how to arm,
    inspect and cancel it, the two activity signals, the report, the state directory, the refusals
    and the known limits of §7. Explain incomplete polls, vanished workers, the cancellation
    deadline, retained failures and how to clear them.
- **API modules**:
  - `parrot.sdd.scripts.supervision`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M2 → M1 (the mount test imports `parrot.sdd.scripts.supervision`);
  M3 → M2 (the command calls `parrot sdd supervision`); M4 → M3 (documents the shipped command).
- **Shared files**: `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` is regenerated by M3
  (new command assets) and by M4 (packaged `sdd/WORKFLOW.md`).
- **Exclusive resources**: `python scripts/sdd/check_asset_sync.py --write` rewrites `_assets/`;
  tasks that run it are `parallel: false`.
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-30 | Jesus Lara | Transcript age replaces pane output for Claude sessions after the failed host dry run (§2, §3, §4, AC5, §7, §8) |
| 0.2 | 2026-12-30 | Codex | Require reliable polls, owned launch and cancellation, worker guards, reaped CPU accounting, complete report history and durable suspend errors. |
| 0.3 | 2026-12-31 | Jesus Lara | Owner approved two test-only edits in the M3 packaging task: the asset count in `tests/sdd_scripts/test_check_asset_sync.py` and repository-root paths in `packages/ai-parrot/tests/sdd/test_installer.py` (§4). |
| 0.4 | 2026-12-31 | Claude (proposed, awaiting owner approval) | Only transcripts modified since the tmux session was created count, so an old Claude transcript cannot hide a Codex or AGY worker's output (issue:d69b31c31068; §2, §3, §4, AC5, §7). |
