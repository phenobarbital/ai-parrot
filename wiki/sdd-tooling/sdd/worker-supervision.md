---
title: SDD worker supervision
summary: Arm a Linux host to suspend after all SDD workers have been quiet, or inspect a dry run.
---

# SDD worker supervision

## Purpose

Use `/sdd-supervision` (or `parrot sdd supervision arm`) when you want this Linux host to suspend
after the last detached `sdd-` worker has been quiet for a while, for example before you leave a
machine on overnight. An operator must arm it explicitly; nothing runs by default.

The supervisor is a deterministic script running in its own tmux session named `parrot-supervision`.
It is not an agent and spends no tokens. It is the only component that suspends the host. It watches
every `sdd-` session on your default tmux server, across repositories, including workers launched after
arming. When every live worker has been quiet for the quiet window, it writes a report, sends a
best-effort desktop notice, waits through a cancellable grace period and then runs `systemctl suspend`
once.

Suspension keeps the tmux sessions so you can inspect them in the morning. A quiet worker is not
necessarily a finished one: read its entry in the report before you resume work.

Out of scope: power off, hibernate, resuming or relaunching a stalled worker, macOS and Windows.

## Public API

- [`main`](ref:parrot.sdd.scripts.supervision) handles `arm`, `status` and `cancel`
  (`parrot sdd supervision arm|status|cancel`). The internal `watch` verb is started only by `arm`;
  a direct, duplicate or replayed `watch` is refused with exit 2 and changes no state.

## Configuration & Parameters

| Option | Default | Accepted values | Applies to |
|---|---|---|---|
| `--quiet-minutes N` | 30 | finite, positive number of minutes | `arm`, slash command |
| `--grace-seconds S` | 120 | finite, non-negative number of seconds | `arm` (CLI only; not in the slash command) |
| `--dry-run` | off | flag | `arm`, slash command |
| `--json` | off | flag | `status` |

A dry run performs the full quiet window, grace and report, then disarms at the deadline without
calling `systemctl suspend`. Zero grace still takes a final complete poll before any dispatch. That
poll comes at least 5 seconds after the previous one, so a grace below 5 seconds behaves like 5 seconds.

There is no configuration key and no environment variable for these values. The following are fixed
in this release: a poll every 30 seconds, at least 5 seconds between two polls during grace (CPU use is
never judged over a shorter interval), a busy threshold of 5% of one core, 20 lines of pane output
per surviving pane in a report, a 10-second wait for `arm` to reach `watching`, and a 5-second wait for
a revoked watcher to exit.

The state directory is `$XDG_STATE_HOME/parrot-sdd/supervision/` when `XDG_STATE_HOME` is an absolute
path, otherwise `~/.local/state/parrot-sdd/supervision/`. A relative `XDG_STATE_HOME` is ignored. The
directory is created with mode 0700 and must be owned by you. `state.json`, `control.lock`,
`last-failure.json`, the temporary files and every `report-*.md` are mode 0600. `arm` forwards the
resolved absolute state home to the watcher, so both processes use the same directory.

### Refusals and exit codes

`arm` and the watcher refuse with exit 2, and print the reason on stderr prefixed `supervision: `, when:

- the platform is not Linux;
- any `PARROT_SDD_SANDBOX_MODE`, `PARROT_SDD_SANDBOX_BACKEND`, `PARROT_SDD_SANDBOX_ROOTS` or
  `PARROT_SDD_AGY_UNATTENDED` variable is set, even when empty (you are inside a worker session);
- `tmux`, `systemctl`, `busctl` or `env` is missing;
- the logind `CanSuspend` probe does not return `yes`;
- the first worker poll is incomplete, or no live `sdd-` worker session exists;
- a `parrot-supervision` session already exists, or an earlier watcher is not confirmed gone;
- the tmux probe is inconclusive.

The marker check looks at the environment of the process itself. `arm` starts the watcher through
`env -u` for each of the four variables, so markers that a worker launch left in the tmux server's
global environment do not reach it. A `watch` started from a worker session is still refused.

Operational failures exit 1: the launch cannot create or record its session, the watcher does not
acknowledge within 10 seconds, the report cannot be written, the suspend fails, or a cancellation cannot
be verified. `status` and `cancel` exit 0 when nothing is armed.

## Usage Examples

Inspect the behaviour with a dry run before you rely on real suspension. Start with one idle live
worker and nothing else running, then:

```bash
parrot sdd supervision arm --dry-run
parrot sdd supervision status --json
```

On success `arm` prints `Supervisor armed (dry run). Watching:`, one line per worker, the quiet and grace
values, the state directory and the cancel command. After the full quiet window and grace, the dry run
writes a report, disarms itself and does not suspend. Check the report and confirm that no state remains
before you enable a real run.

To allow real suspension, run `/sdd-supervision` or:

```bash
parrot sdd supervision arm
parrot sdd supervision arm --quiet-minutes 45 --grace-seconds 300
```

Inspect it with `parrot sdd supervision status`, and revoke it with `parrot sdd supervision cancel`.
`status` prints `Supervisor: armed (phase <phase>)` or `Supervisor: not armed`, plus the quiet and grace
values, each watched worker's presence, quiet time and last signal, any error, and the report path.
Sessions that have closed follow under `Closed sessions (no longer watched):`, with name and session ID
only. When the last watcher run failed, a `Last watcher failure (<time>): <reason>` line ends the output.
`status --json` prints the state document only.

### Reports

Each quiet period writes `report-<UTC timestamp>.md` in the state directory, for example
`report-20261231T021025123456Z.md`. A report has a header with the generation time and one section per
worker session seen during the run, including workers that disappeared. Each section shows:

- the session name and ID, and the worktree path;
- presence: `live`, `dead` (only exited panes remain) or `vanished`;
- tasks done and total from the worktree's index, or `unavailable`;
- verdict: `finished` when every task is `done` or `done-with-issues`, `unfinished` when any task is
  open, and `unknown` when the index is missing, unreadable or empty;
- tree health: `clean`, `dirty (N changed files)`, or `unavailable`;
- quiet time at the last observation, or `unavailable`;
- up to 20 lines of output for each surviving pane, or `unavailable`.

A vanished worker keeps its last known name, path and quiet duration, which is frozen at its last
observation. Its output is marked `unavailable` because the supervisor never captures the output of a
replacement session. The supervisor never deletes report files; each return to quiet writes a new one.

Pane output can contain anything a tool printed, including secrets. Reports are created with mode 0600
inside the 0700 state directory, so other local users cannot read them through normal file permissions.
That is the only access control the supervisor adds; review the text before you share a report.

### Recovery

- **Cancel before dispatch.** `parrot sdd supervision cancel` (or `/sdd-supervision --cancel`) revokes the
  run, kills only its own session by ID, waits up to 5 seconds for it to exit and then removes that run's
  state. Cancellation during the quiet window or the grace period succeeds.
- **Too late.** Once the watcher has entered phase `suspending` and still owns its pane, `cancel` refuses
  with `too late to cancel: the suspend has already been dispatched` and exits 1. The dispatch point is the
  grace deadline, and cancellation cannot undo it.
- **Revocation not confirmed.** If the kill fails or the exit cannot be confirmed, the run stays revoked
  (phase `cancelling`), and `cancel` prints the reason. Run `cancel` again. If it still fails, find the
  `parrot-supervision` session on the default tmux server yourself and stop only that session.
- **Unverifiable ownership.** `status` and `cancel` report `unknown` or `cannot verify the watcher` and
  leave the state intact when the owner cannot be confirmed. Do not delete `state.json` by hand; resolve
  the ownership question first, then run `cancel`.
- **Failed suspend.** If `systemctl suspend` fails, the phase becomes `suspend-failed`, the state is
  disarmed, and the error and report path are kept. Both `status` and `status --json` keep showing this
  record. The supervisor never retries the suspend. Read the error, fix the cause, then run `cancel` to clear
  the record, or accept a new `arm`, which replaces it.
- **Report write failure.** If a report cannot be written, the watcher does not suspend, removes its own
  state and exits 1. Check the state directory, then arm again.
- **Watcher failed.** A watcher started by `arm` that exits with an error stores its diagnostics in
  `last-failure.json` in the state directory, because its tmux pane closes with it. `arm` prints that reason
  when the watcher dies before `watching`, and `status` shows it until the next launch, which deletes
  the record.

## Gotchas

- **Real suspension has not been exercised.** `arm` without `--dry-run` calls `systemctl suspend`; nothing
  in the code holds it back. Only dry runs have been measured on a host: the second one passed on
  2026-12-31 (`sdd/specs/sdd-supervision.spec.md`, §8). Run a full dry run on the machine you intend to
  use before you arm for real.
- **Two signals, one per session.** For a Claude session with a transcript modified since its tmux session was created, activity is a change in
  the newest transcript modification time. Pane redraws are ignored, because an idle Claude Code screen
  keeps changing. For any other session, or a Claude worker that has not written a transcript yet, activity
  is a change in the pane's window activity. Process-tree CPU counts for every session: a pane whose tree
  (including reaped children) uses at least 5% of one core over the actual interval resets its quiet
  window. Older transcripts belong to earlier work
  and are ignored. Only modification times of transcript files are read, never their contents.
- **A current transcript still hides pane output.** Age is judged against the tmux session, not the process.
  If another Claude session writes in the same worktree, or a Claude worker is replaced by another tool
  inside one tmux session, that worker's output is ignored.
- **A silent low-CPU tool call can be suspended through.** While a command runs, the transcript is not
  written and the process tree uses little CPU. A call that lasts longer than the quiet window and uses
  less than 5% of a core (a network wait, a `sleep`) does not hold suspension back. Suspension does not kill
  it; the call may fail after resume and the worker retries.
- **Remote-model waits look quiet.** A worker that ended its turn while a remote-model call runs produces
  no output and little CPU. A call longer than the quiet window can be cut by the suspend.
- **Usage-limit waits look quiet.** A worker waiting for a usage limit to reset does not hold suspension
  back. Its report entry shows the last pane lines, where the wait is visible.
- **Redraws still count without a transcript.** If the transcript layout changes (it is a Claude Code
  internal), or a worker has not written one yet, pane output becomes the activity signal, so an idle redrawn
  screen keeps the host awake. Typing in an attached pane restarts the window only in this no-transcript
  case.
- **Incomplete polls reset everything.** A poll that fails (tmux timeout, malformed row, a process replaced
  during sampling, an unreadable transcript directory) enters `observation-failed`, discards any grace and
  invalidates every quiet window. The next complete poll starts fresh windows for all live workers. An
  observation gap never counts toward quiet time or grace.
- **Activity and new workers return to watching.** Any activity, or a newly appearing live worker, ends
  grace and restarts the quiet window. A worker that disappears or whose panes all exit no longer blocks
  suspension, because only a complete listing establishes disappearance.
- **Only the default tmux server is watched.** A worker on a custom socket (`tmux -L`) is invisible to the
  supervisor, and it does not block suspension.
- **Permission and session requirements.** Arming needs an active local Linux session with tmux, `systemctl`,
  `busctl`, logind permission and at least one live worker. Polkit allows `systemctl suspend` only for an
  active local session, so a tmux server started over SSH normally fails the `CanSuspend` check, by design.
- **Failures prevent suspension.** A report that cannot be written stops the run. Desktop notification is
  best effort; the report is the record that matters.
- **The session name is reserved.** The watcher session is `parrot-supervision`. It must not start with
  `sdd-`, otherwise worker counting would include it and consume a `fix_max_workers` slot.

## Related

- [SDD guide](GUIDE.md)
