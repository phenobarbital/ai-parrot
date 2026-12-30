---
description: Arm, inspect or cancel the worker supervisor that suspends this computer once every sdd-worker is quiet
argument-hint: "[--status | --cancel] [--quiet-minutes N] [--dry-run]"
allowed-tools: Bash
disable-model-invocation: true
---
# /sdd-supervision — Suspend the Host When Every Worker Is Quiet

## Guardrails

- Act only on an explicit operator request. Never arm from a worker.
- Never invoke the internal watcher or run `systemctl suspend` yourself.
- Accept only `--status`, `--cancel`, `--quiet-minutes N` and `--dry-run`.
  Reject unknown or conflicting options. Keep status and cancellation separate
  from arming. Pass values as arguments and never evaluate input as shell code.

## Steps

1. For `--status` run `parrot sdd supervision status`, relay its output and stop.
2. For `--cancel` run `parrot sdd supervision cancel`, relay its output and stop.
3. Otherwise run `parrot sdd supervision status` first. Stop on failure or an
   existing active run. Run `parrot sdd supervision arm [--quiet-minutes N] [--dry-run]`
   with only the supplied options. Omit the brackets and replace N with the
   supplied positive, finite number of minutes.
4. Relay the helper's output verbatim, including the workers, thresholds,
   state directory and cancel command on success. Report refusals without retrying.
