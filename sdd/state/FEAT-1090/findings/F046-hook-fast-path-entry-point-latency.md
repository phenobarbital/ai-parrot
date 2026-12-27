---
id: F046
query_id: Q031
type: read
intent: "Measure what entry-point discovery would add to the hook fast path, which runs on every Bash tool call."
executed_at: 2026-12-27T13:48:44Z
duration_ms: 4700
parent_id: F012
depth: 1
---

# F046 — Entry-point discovery costs more than the whole hook import in this environment

## Summary

Measured in the repository's shared virtualenv (963 installed distributions), three runs each, with
`python -I`: `importlib.metadata.entry_points(group="parrot.migrations")` takes 80-104 ms on the first
call in a process and 44-48 ms on a second call. Importing one of the modules the fast path loads today
(`import parrot.sdd.scripts.dangerous_actions`, a whole interpreter run) takes 0.04 s wall time. A hook
process makes exactly one call, so discovery by entry point would roughly triple the cost of each hook
invocation here. The cost scales with the number of installed distributions; a small foreign virtualenv
would pay less. This is one machine and one environment, not a benchmark.

## Citations

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 400-432
  symbol: `main_parrot`
  excerpt: |
    SDD_HOOK_ARGV = ["sdd", "worktree", "guard", "--hook"]
    DANGEROUS_HOOK_ARGV = ["sdd", "hooks", "dangerous-actions", "--hook"]  # FEAT-633 C32
    EXPERIENCE_HOOK_ARGV = ["sdd", "experience", "hook"]

- path: `packages/ai-parrot/src/parrot/migrations/catalog.py`
  lines: 27-37
  symbol: `_entry_points`
  excerpt: |
    (existing consumer of the group used for the measurement)

## Notes

Run by the parent session before the lanes were dispatched. Not repeated in a clean virtualenv.
