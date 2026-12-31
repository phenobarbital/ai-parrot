# TASK-6921: Verify the host Claude command and author the Antigravity workflow

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6920
**Assigned-to**: unassigned

## Context

M3 gives the operator explicit control of host supervision. The graph protects Claude configuration. A host session must apply the canonical command in the implementation checkout before this task can pass. The worker verifies that tracked file and writes only the Antigravity workflow.

## Scope

**Ladder**: R7 · reuses layout of `/remove-worktree` — verified: `.claude/commands/remove-worktree.md:1`. Does NOT Exist `.claude/commands/sdd-supervision.md` (query: `ls .claude/commands/sdd-supervision.md`) · est. ~90 LOC

- Verify the host-applied Claude command against the exact text below.
- Create the Antigravity workflow with the same guardrails and steps.

**NOT in scope**: Worker writes to `.claude/`, skill wrapper, package generation, fixture edits and actual CLI execution.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-supervision.md` | CREATE | Create the Antigravity workflow with the same guardrails and steps. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No Python imports. Use the documented CLI argv forms only.

### Existing Signatures to Use

- `.claude/commands/remove-worktree.md:1–7` shows Claude command frontmatter. M3 also requires `disable-model-invocation: true`.
- `.agent/workflows/sdd-status.md:1–5` uses description-only frontmatter.
- The installed helper collector accepts bracketed optional arguments. Keep commands inside inline code.

### Does NOT Exist

- Neither source existed at planning time. The host supplies the Claude source before worker verification. No operator-facing watch command or direct power command is needed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agent/workflows/sdd-supervision.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

TASK-6920 registers parrot sdd supervision arm, status and cancel used by both command bodies.

## Implementation Blueprint

### Steps (in order)

1. Host session only — in the feature checkout, apply the exact Claude source below and commit it separately before the worker takes this task. If the file exists, verify it before making any change. This path is host-protected.
2. Worker — verify `git ls-files --error-unmatch .claude/commands/sdd-supervision.md` and compare its content with the reference. Record the host commit and comparison result. If missing or different, stop for the host to reconcile it. Create only the Antigravity workflow so both hosts preserve the same early exits.
3. Check frontmatter against the command review in `.claude/commands/security-check.md:107–118`. Preserve the explicit invocation flag. Review rendered argv as text without arming.

### Host prerequisite — read-only comparison for `.claude/commands/sdd-supervision.md`

```markdown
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
```

**Why** — The explicit invocation switch prevents an automatic arm request.

### `.agent/workflows/sdd-supervision.md` (CREATE)

```markdown
---
description: Arm, inspect or cancel the SDD worker supervisor on explicit operator request.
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
```

**Why** — The workflow keeps the host's supported header keys.

### FILL IN checklist

- [ ] Verify both bodies match and only the Claude header declares the Bash tool and invocation flag.
- [ ] Review status and cancellation paths for accidental fall-through.

## Acceptance Criteria

Covers: AC16, AC17

- [ ] The host commit is recorded. Both paths exist with their specified headers and no autonomous launch.
- [ ] Each control request stops after relaying its output. Only an explicit arm request can reach the helper's arm verb.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py -q`

## Test Specification

Inspect the two frontmatter blocks and all command examples. Check that the quiet duration and dry-run flag are forwarded as arguments. Packaged installer coverage belongs to TASK-6923.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6921
- Feature: sdd-supervision
- Implementation SHA: 01941e929e0de2e3bbb0675702f3328fc7f38955
- Closed at (UTC): 2026-12-31T02:12:49+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 39s · Tokens: 67253 · Host command commit 400e977e19 verified identical to the task reference |
