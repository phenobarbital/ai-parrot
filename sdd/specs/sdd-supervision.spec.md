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
**Status**: draft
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
- Deferred: transcript-age signal (`~/.claude/projects/<slug>/*.jsonl`) — a case where tmux output
  and tree CPU are both quiet while a worker still progresses. On the five live workers sampled for
  this spec, tmux output was always at least as fresh as the transcript.
- Deferred: worktree file-mtime signal — a seat that writes files while its worker's tree uses no CPU.
- Deferred: `--poll-seconds` and `--busy-cpu-percent` CLI flags — field evidence that the constants
  need per-host tuning.
- Deferred: macOS (`pmset sleepnow`) and Windows support — a user of the SDD tooling on those hosts.
- Deferred: naming the stall cause (usage limit, waiting for input) — the report carries the last
  lines of each pane instead, which show it to a human.
- Deferred: a `sdd/config.json` key for the defaults — a second operator who wants other defaults.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:eb985510a57d5626995e546d1d6ee1f84f2762f7ce43b52f1b57332e7065d6df evaluation_digest=sha256:c810617f3cd0963681a530b6ec6a5cb9de091aa14edc83a51ef8bc532c722b14 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`/sdd-supervision` is a thin slash command over a new helper, `parrot sdd supervision arm|status|cancel|watch`.

- **`arm`** checks the host (Linux, `tmux`, `systemctl`, logind `CanSuspend == yes`, not inside a
  worker sandbox, not already armed, at least one live worker), then starts
  `parrot sdd supervision watch` in a detached tmux session named `parrot-supervision` and waits
  until the watcher has written its state file. It prints the watched workers, the thresholds and
  the cancel command.
- **`watch`** is the loop. Every poll (30 s) it lists the user's worker sessions with one
  `tmux list-panes -a` call and updates each worker's *last active* time. A worker is **active**
  in a poll when either signal holds:
  1. **output** — tmux `#{window_activity}` (last pane output). A working Claude Code TUI redraws
     its spinner every second; sampled live workers showed 0–3 s here while working.
  2. **cpu** — the CPU time of the pane's process tree (`/proc/<pid>/stat`, pane pid and all
     descendants: shell tools, tests, MCP servers, coder seats) grew by at least 5 % of one core
     since the previous poll.
  A worker first seen in a poll starts its quiet window at that moment. A dead pane (worker
  process exited) and a vanished session count as quiet.
  When **every** worker has been quiet for `--quiet-minutes`, the watcher writes the report, sends
  a desktop notification, and waits `--grace-seconds` (default 120) while it keeps polling. A worker
  that turns active, or a cancel, aborts the grace period. Otherwise it runs `systemctl suspend`,
  removes its state file and exits — so it is disarmed when the host resumes.
- **`status`** prints whether a watcher is armed and, per worker, active or quiet-for-how-long and
  which signal last fired. **`cancel`** kills the `parrot-supervision` session and removes the state.
- **`--dry-run`** (on `arm`) does everything except `systemctl suspend`.

Scope is the user's default tmux server, not one repository: suspend is host-wide, so a worker of
another repository must hold it back too.

State lives per user in `$XDG_STATE_HOME/parrot-sdd/supervision/` (fallback
`~/.local/state/parrot-sdd/supervision/`): `state.json` (mode 0600, rewritten atomically each poll)
and `report-<UTC timestamp>.md`.

### Component Diagram

```
/sdd-supervision ──→ parrot sdd supervision arm ──→ tmux session "parrot-supervision"
        │                                                   │
        ├──→ … status ──→ state.json ←── writes ── parrot sdd supervision watch
        └──→ … cancel ──→ tmux kill-session                 │  every 30 s
                                                            ├─ tmux list-panes -a   (output age, pane pid)
                                                            ├─ /proc/<pid>/stat     (tree CPU)
                                              all quiet ──→ ├─ report-<ts>.md + notify-send
                                              grace over ─→ └─ systemctl suspend → remove state → exit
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
  "phase": "watching",
  "quiet_minutes": 30,
  "grace_seconds": 120,
  "dry_run": false,
  "error": null,
  "workers": [
    {"name": "sdd-feat-1096-private-sdd-research", "path": "/…/feat-FEAT-1096-private-sdd-research",
     "dead": false, "quiet_seconds": 12, "last_signal": "output"}
  ]
}
```

`phase` is `watching`, `grace` or `suspend-failed`; `last_signal` is `output`, `cpu` or `null`.

### New Public Interfaces

```
parrot sdd supervision arm [--quiet-minutes N] [--grace-seconds S] [--dry-run]
parrot sdd supervision status [--json]
parrot sdd supervision cancel
parrot sdd supervision watch --quiet-minutes N --grace-seconds S [--dry-run]   # started by arm
/sdd-supervision [--status | --cancel] [--quiet-minutes N] [--dry-run]
```

Exit codes: `0` success (`status` and `cancel` exit 0 also when nothing is armed); `2` refusal
(`arm`/`watch` preflight); `1` watcher failed to start or `systemctl suspend` failed.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Supervision helper | R7 | `discover_worktree_reports` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:311`; `DESKTOP_KEYS` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:21`. Nothing lists workers across repositories with their activity, or suspends: Does NOT Exist `parrot.sdd.scripts.supervision` (query: `ls packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`) | G2–G5, AC1–AC14 | 1 module, 10 functions | ~330 |
| M2: CLI mount | R6 | `VERBS` — verified: `packages/ai-parrot/src/parrot/sdd/cli.py:299` | G1, AC15 | one dict entry | ~8 |
| M3: Slash command and host copies | R7 | layout of `/remove-worktree` — verified: `.claude/commands/remove-worktree.md:1`. Does NOT Exist `.claude/commands/sdd-supervision.md` (query: `ls .claude/commands/sdd-supervision.md`) | G1, AC16, AC17 | 3 authored markdown files; packaged copies generated | ~90 |
| M4: Documentation | R7 | commands table — verified: `docs/sdd/WORKFLOW.md:190`. Does NOT Exist `wiki/sdd-tooling/sdd/worker-supervision.md` (query: `ls wiki/sdd-tooling/sdd/worker-supervision.md`) | AC18 | 1 wiki page, 2 table rows | ~70 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 3 · deferred 6 · est. new LOC 498

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Supervision helper | yes | signatures, state schema, exit codes, constants and refusal messages fixed in this spec | — |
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
  `worker_report`); every external effect goes through the injected `run`, `clock` and `sleep`, so
  tests never call tmux, `/proc` of real workers or `systemctl`.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/supervision.py  (new)
  """Arm, inspect and cancel the supervisor that suspends the host once every sdd-worker is quiet."""

  SESSION_NAME = "parrot-supervision"  # never "sdd-…": live_worker_sessions counts those as workers
                                       # verified: packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:854
  WORKER_PREFIX = "sdd-"
  SANDBOX_ENV = "PARROT_SDD_SANDBOX_MODE"  # verified: packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:46
  POLL_SECONDS = 30.0
  BUSY_CPU_PERCENT = 5.0          # of one core, averaged between two polls
  SUSPEND_COMMAND = ("systemctl", "suspend")
  Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


  @dataclass(frozen=True)
  class WorkerSample:
      """One worker tmux session as seen in a single poll."""

      name: str
      path: Path            # tmux #{session_path}: the worker's worktree
      pane_pid: int
      dead: bool            # tmux #{pane_dead}
      last_output_at: float  # tmux #{window_activity}, epoch seconds
      cpu_ticks: int        # tree_cpu_ticks(pane_pid)


  def state_dir(env: Mapping[str, str] | None = None) -> Path:
      """Return $XDG_STATE_HOME/parrot-sdd/supervision, else ~/.local/state/parrot-sdd/supervision (created 0700)."""

  def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:
      """Sum utime+stime of ``pid`` and all its descendants; an unreadable process counts 0; no /proc ⇒ 0."""

  def sample_workers(run: Runner, *, proc_root: Path = Path("/proc")) -> list[WorkerSample]:
      """List the default tmux server's sessions whose name starts with ``sdd-`` (every repository).

      One ``tmux list-panes -a -F`` call. No tmux, no server or a non-zero exit ⇒ ``[]``. A malformed
      row is skipped. ``SESSION_NAME`` is never returned.
      """

  def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:
      """Return why supervision cannot run here, ``None`` when it can.

      Refuses: not Linux; ``SANDBOX_ENV`` set (worker sandbox); ``tmux`` or ``systemctl`` missing;
      logind ``CanSuspend`` is not ``yes``.
      """

  def observe(last_active: dict[str, float], previous: Mapping[str, WorkerSample],
              samples: Sequence[WorkerSample], *, now: float, elapsed: float) -> dict[str, str | None]:
      """Fold one poll into ``last_active`` and return each worker's signal (``output``, ``cpu`` or ``None``).

      Drops workers that are no longer listed. A worker absent from ``previous`` gets ``last_active = now``.
      ``cpu`` fires when the tick delta is at least ``BUSY_CPU_PERCENT`` of one core over ``elapsed``.
      A dead pane never fires a signal.
      """

  def all_quiet(last_active: Mapping[str, float], samples: Sequence[WorkerSample], *, now: float,
                quiet_seconds: float) -> bool:
      """True when every live worker has been inactive for ``quiet_seconds``; also true with no worker left."""

  def worker_report(sample: WorkerSample, *, quiet_seconds: float, run: Runner) -> dict[str, object]:
      """Describe one worker for the report: tasks done/total, dirty tree, verdict, last pane lines.

      Tasks come from ``discover_worktree_reports`` for a feature worktree, else from the worktree's
      ``sdd/briefs/*.index.json``. Verdict: ``finished`` (every task ``done``/``done-with-issues``),
      ``unfinished`` (open tasks, or pane dead with open tasks) or ``unknown`` (no index).
      """

  def write_report(samples: Sequence[WorkerSample], last_active: Mapping[str, float], *, now: float,
                   run: Runner, directory: Path) -> Path:
      """Write ``report-<UTC timestamp>.md`` (one section per worker, unfinished ones marked) and return its path."""

  def watch(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: Runner,
            clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
            env: Mapping[str, str] | None = None) -> int:
      """Run the loop until the host is suspended. Returns 0 after suspend (or dry run), 1 when suspend failed, 2 on refusal.

      Writes ``state.json`` every poll. On all-quiet: report, ``notify-send`` (best effort), grace period
      with polling; any active worker returns to ``watching``. Runs ``SUSPEND_COMMAND`` once, then removes
      ``state.json``. On a non-zero suspend exit keeps ``state.json`` with ``phase: suspend-failed`` and ``error``.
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
          "watch": ("supervision", ("watch",), "Run the supervision loop in the foreground (started by `arm`)."),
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
| `test_sample_workers_keeps_only_worker_sessions` | M1 | `sdd-` sessions of any path are kept; other names and `parrot-supervision` are dropped; malformed rows skipped |
| `test_sample_workers_without_tmux_server_is_empty` | M1 | non-zero tmux exit ⇒ `[]` |
| `test_tree_cpu_ticks_sums_descendants` | M1 | parent + child + grandchild summed; unrelated and unreadable processes ignored |
| `test_observe_output_signal_resets_quiet_window` | M1 | fresh `last_output_at` ⇒ `output` |
| `test_observe_cpu_signal_resets_quiet_window` | M1 | tick delta ≥ 5 % ⇒ `cpu`; below ⇒ `None` |
| `test_observe_new_worker_starts_full_window` | M1 | a worker first seen now is not quiet, whatever its output age |
| `test_all_quiet_requires_every_worker` | M1 | one active worker blocks; dead pane and no workers count as quiet |
| `test_preflight_refusals` | M1 | non-Linux, sandbox env, missing binary, `CanSuspend` ≠ `yes` each return a reason |
| `test_arm_refuses_when_armed_or_no_workers` | M1 | exit 2, no session started |
| `test_watch_suspends_once_and_disarms` | M1 | all quiet → report → grace → `systemctl suspend` called once → `state.json` removed |
| `test_watch_grace_aborts_when_worker_turns_active` | M1 | back to `watching`; suspend not called |
| `test_watch_dry_run_never_suspends` | M1 | report written; no suspend call; exit 0 |
| `test_watch_records_suspend_failure` | M1 | non-zero suspend ⇒ exit 1, `phase: suspend-failed` |
| `test_worker_report_verdicts` | M1 | finished / unfinished / unknown; brief index fallback |
| `test_status_and_cancel_handle_stale_state` | M1 | state file without a live session ⇒ "not armed", file removed |

M3 and M4 add markdown only (no branch, loop or parser), so they have no unit-test rows; the
existing asset and installer tests below cover them.

### Integration Tests

| Test | Description |
|---|---|
| `test_sdd_cli_mounts_every_helper` (existing) | the new module is mounted and every verb answers `--help` with exit 0 |
| `test_installer.py` (existing) | the three new asset targets install on their hosts |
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
    """Records argv and answers tmux/busctl/systemctl/git from a scripted table; fails on any other binary."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** `parrot sdd supervision arm` starts a detached tmux session named `parrot-supervision` that runs the watch loop, and prints the watched workers, the quiet and grace thresholds and the cancel command.
- [ ] **AC2** `arm` exits 2 without starting a session when a supervisor is already armed, when no live worker session exists, on a non-Linux host, when `tmux` or `systemctl` is missing, or when logind reports that the user cannot suspend.
- [ ] **AC3** `arm` and `watch` exit 2 when `PARROT_SDD_SANDBOX_MODE` is set in their environment.
- [ ] **AC4** The watcher counts every tmux session of the user's default server whose name starts with `sdd-`, whatever repository it belongs to, and never counts `parrot-supervision`.
- [ ] **AC5** A worker whose pane produced output, or whose process tree used at least 5 % of one core between two polls, within the quiet window is active, and the host is not suspended while any worker is active.
- [ ] **AC6** A worker session that appears after arming is watched, and its quiet window starts when it is first seen.
- [ ] **AC7** A dead worker pane and a worker session that no longer exists count as quiet.
- [ ] **AC8** When every worker has been quiet for `--quiet-minutes` (default 30), the watcher writes `report-<UTC timestamp>.md` in the state directory with one section per worker: session name, worktree, tasks done/total, dirty or clean tree, quiet time and the last lines of the pane.
- [ ] **AC9** The report marks as unfinished every worker that has open tasks, and as unknown every worker without a readable index.
- [ ] **AC10** After the report the watcher sends a desktop notification when `notify-send` is available and waits `--grace-seconds` (default 120); a worker that turns active during the wait returns the watcher to watching without suspending.
- [ ] **AC11** At the end of the grace period the watcher runs `systemctl suspend` exactly once, removes `state.json` and exits 0, so no supervisor is armed when the host resumes.
- [ ] **AC12** With `--dry-run` the watcher writes the report and exits 0 without running `systemctl suspend`.
- [ ] **AC13** When `systemctl suspend` exits non-zero the watcher exits 1 and `state.json` keeps `phase: suspend-failed` with the error text.
- [ ] **AC14** `status` prints "not armed" (and the newest report path when one exists) or, when armed, the phase and one line per worker with active or quiet-for time and the last signal; `status --json` prints the state document; `cancel` ends the `parrot-supervision` session and removes `state.json`; both exit 0 when nothing is armed.
- [ ] **AC15** `parrot sdd supervision arm|status|cancel|watch --help` each exit 0 and `test_sdd_cli_mounts_every_helper` passes.
- [ ] **AC16** `/sdd-supervision` exists for Claude Code, with `.agents` and `.agent` copies, declares `disable-model-invocation: true`, and `python scripts/sdd/check_asset_sync.py --check` passes.
- [ ] **AC17** The command text never runs `systemctl` itself: every suspend goes through `parrot sdd supervision watch`.
- [ ] **AC18** `wiki/sdd-tooling/sdd/worker-supervision.md` exists, both command tables list `/sdd-supervision`, and `parrot sdd techwiki check` passes.
- [ ] **AC19** Every test in the Validation Contract passes, and no existing `parrot sdd` command changes behaviour.
- [ ] **AC20** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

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
MODE_ENV = "PARROT_SDD_SANDBOX_MODE"   # line 46 — set in worker sessions; absent in a host session (checked 2026-12-30)
def shell_prefix_state_root() -> Path:  # line 1119 — precedent for $XDG_STATE_HOME/parrot-sdd/<name>
```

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

Verified against: `29358341a8`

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
- Start the watcher with `sys.executable -m parrot.sdd.scripts.supervision watch …`, and wait for
  `state.json` (or the session's death) before reporting success, as `_await_worker_start` does
  for workers (`feature_launcher.py:919`).
- `logging` for diagnostics; the operator-facing lines of `arm`, `status` and `cancel` go to stdout.
- Resolve a worker's repository with `git -C <path> rev-parse --path-format=absolute --git-common-dir`.

### Known Risks / Gotchas

- **Idle TUI output is not proven silent for 30 minutes.** Samples showed 27–38 s gaps at an idle
  prompt, not a full window. If an idle Claude Code session redraws periodically, the watcher never
  suspends (the safe direction) and `status` shows `last_signal: output` for that worker. The first
  M1 task measures a 30-minute idle session with `--dry-run` and records the result; see §8.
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
- Typing in an attached worker pane counts as output and restarts its quiet window.
- `feature_launcher` must not be imported: its import loads the project's settings into the environment.

### External Dependencies

None. Host tools used at run time: `tmux`, `systemctl`, `busctl`, `git`, and `notify-send` when present.

---

## Consequences

<!-- decision-audit: input_digest=sha256:eb985510a57d5626995e546d1d6ee1f84f2762f7ce43b52f1b57332e7065d6df evaluation_digest=sha256:c810617f3cd0963681a530b6ec6a5cb9de091aa14edc83a51ef8bc532c722b14 rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:c810617f3cd0963681a530b6ec6a5cb9de091aa14edc83a51ef8bc532c722b14",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:eb985510a57d5626995e546d1d6ee1f84f2762f7ce43b52f1b57332e7065d6df",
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

- [ ] Does an idle Claude Code TUI stay silent in tmux for a full 30-minute window? Measure in the
      first M1 task with `arm --dry-run`; if it does not, replace the `output` signal with the
      deferred transcript-age signal through a spec revision — *Owner: Jesus Lara*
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
    and the known limits of §7.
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
