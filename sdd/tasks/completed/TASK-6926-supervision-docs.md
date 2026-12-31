# TASK-6926: Documentation — worker-supervision.md

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6919, TASK-6920, TASK-6923
**Assigned-to**: unassigned

## Context

§10 requires one operator guide for the helper API and shipped commands. Keep the page self-contained for operators on installed hosts.

## Scope

**Ladder**: R7 · reuses commands table — verified: `docs/sdd/WORKFLOW.md:190`. Does NOT Exist `wiki/sdd-tooling/sdd/worker-supervision.md` (query: `ls wiki/sdd-tooling/sdd/worker-supervision.md`) · est. ~70 LOC

- Publish the operator page for supervision, reports and recovery.

**NOT in scope**: Command tables, generated references, index changes and any live arm or suspend invocation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/worker-supervision.md` | CREATE | Publish the operator page for supervision, reports and recovery. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Link the defining module using `ref:parrot.sdd.scripts.supervision`.

### Existing Signatures to Use

- `sdd/templates/techwiki-page.md:1–35` defines the page structure. The sibling `GUIDE.md` exists.
- `packages/ai-parrot/src/parrot/sdd/scripts/techwiki_check.py:13` defines `main(argv: Sequence[str] | None = None) -> int`. Check the reported decision as well as the exit code.

### Does NOT Exist

- The worker supervision page is new. No extra API module or configuration key is declared.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/worker-supervision.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/techwiki_check.py#main"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6926",
  "spec_path": "sdd/specs/sdd-supervision.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/worker-supervision.md",
      "action": "create",
      "expected_sha256": null,
      "planned_changes": "Publish the operator page for supervision, reports and recovery.",
      "blocks": [
        "impl-supervision-docs-1"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-supervision-docs-1"
  ],
  "acceptance_criteria": [
    "The page covers §10, including the two signals, refused starts, cancellation deadline, vanished workers and retained failures.",
    "`parrot sdd techwiki check --spec sdd/specs/sdd-supervision.spec.md --root .` reports required documentation with status ok."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py::test_moved_names_all_resolve",
      "-q"
    ]
  ]
}
```

## Implementation Notes

TASK-6919 defines main and the run lifecycle, TASK-6920 mounts its CLI verbs and TASK-6923 ships the command and skill documented here.

## Implementation Blueprint

### Steps (in order)

1. Create the page with the sections from `sdd/templates/techwiki-page.md` so the documentation tools can resolve its title and API link.
2. Check spelling against the installed commands without executing the examples. Run `parrot sdd techwiki check --spec sdd/specs/sdd-supervision.spec.md --root .` and require status `ok` because warnings can exit 0.

### `wiki/sdd-tooling/sdd/worker-supervision.md` (CREATE)

```markdown id=impl-supervision-docs-1 path=wiki/sdd-tooling/sdd/worker-supervision.md
---
title: SDD worker supervision
summary: Arm a Linux host to suspend after all SDD workers have been quiet, or inspect a dry run.
---

# SDD worker supervision

## Purpose

Use `/sdd-supervision` when you want the host to suspend after the last worker
goes quiet. An operator must arm it explicitly. It watches every `sdd-` session
on your default tmux server, across repositories, including later arrivals.
Suspension preserves sessions. A quiet worker may still have unfinished work.

## Public API

- [`main`](ref:parrot.sdd.scripts.supervision) handles `arm`, `status` and `cancel`.
  The internal `watch` verb accepts only a matching launch from `arm`.

## Configuration & Parameters

The default quiet interval is 30 minutes. Use `--quiet-minutes N` with a finite
positive value. The CLI accepts `--grace-seconds S`, a finite nonnegative delay
that defaults to 120 seconds. Use `--dry-run` to write a report without suspending.

Every 30 seconds the watcher checks window activity and process-tree CPU.
Output or at least 5% of one core in any live pane resets the session timer.
CPU includes reaped children. New workers, panes and replacement processes
start fresh windows. Dead panes and confirmed departures stop blocking.
Incomplete samples abort grace and show `observation-failed`. The next complete
sample restarts quiet windows. Wall-clock adjustments cannot shorten them.

## Usage Examples

Start with one idle live worker and run `parrot sdd supervision arm --dry-run`.
Inspect progress with `parrot sdd supervision status --json`. Verify the full
quiet interval, grace, report and disarm before relying on real suspension.

To allow suspension, run `/sdd-supervision` or `parrot sdd supervision arm`.
Use `/sdd-supervision --status` or `parrot sdd supervision status` to inspect it.
Use `/sdd-supervision --cancel` or `parrot sdd supervision cancel` to revoke it
before dispatch. Once the phase reaches `suspending` cancellation is too late.

Private state and `report-*.md` files live in `$XDG_STATE_HOME/parrot-sdd/supervision/`
or `~/.local/state/parrot-sdd/supervision/`. Reports include each worktree, presence,
task counts, health, quiet duration and up to 20 lines per surviving pane.
A vanished worker keeps its last known identity and quiet duration. Unavailable
data is marked explicitly. Open tasks mean unfinished. Missing indexes mean unknown.
Treat pane output as sensitive.

## Gotchas

- Use an active local Linux session with tmux, systemctl, busctl, logind permission
  and a live worker. Worker environments, incomplete startup polls and session
  collisions prevent arming. SSH sessions may lack permission. Custom sockets
  are invisible. Only the owned `parrot-supervision` session may run the watcher.
- Report failure prevents suspension. Desktop notification is best effort.
  Activity or a new worker cancels grace. A final complete sample is required
  even at zero grace. Uncertain ownership preserves state for inspection.
- Idle redraws and input may delay suspension. A remote call or a worker waiting
  for a usage reset may look quiet. Check the report for interrupted work on resume.
- Success and dry runs disarm automatically. A failed suspend is never retried.
  Both status formats retain `suspend-failed`, the error and report path until
  explicit cancellation or an accepted new launch.

## Related

- [SDD guide](GUIDE.md)
```

**Why** — Dry-run instructions precede real arming so operators can inspect signal behavior first.

### FILL IN checklist

- [ ] Check the rendered page, local link and module reference. Record the actual techwiki result.

## Acceptance Criteria

Covers: AC18

- [ ] The page covers §10, including the two signals, refused starts, cancellation deadline, vanished workers and retained failures.
- [ ] `parrot sdd techwiki check --spec sdd/specs/sdd-supervision.spec.md --root .` reports required documentation with status ok.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py::test_moved_names_all_resolve -q`

### Required documentation check

Run `parrot sdd techwiki check --spec sdd/specs/sdd-supervision.spec.md --root .` against the actual page and require `Docs: required — ok`.

## Test Specification

Check the documented helper import with the pytest command above. Confirm that there are no missing, empty or untitled pages. Inspect examples as text only.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6926
- Feature: sdd-supervision
- Implementation SHA: 88c1fc6a914747e7b7354ec4eeb073d40a7208e3
- Closed at (UTC): 2026-12-31T02:53:26+00:00
- Fix commits: 88c1fc6a914747e7b7354ec4eeb073d40a7208e3

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 232s · Tokens: 146322 |
