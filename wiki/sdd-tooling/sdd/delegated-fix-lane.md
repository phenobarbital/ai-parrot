---
title: Delegated fix lane
summary: How /sdd-brief and /sdd-fix hand a fix to a detached sdd-worker and its sdd-coder seats.
---

# Delegated fix lane (FEAT-965)

## Purpose

Before FEAT-965, `/sdd-brief` stopped after writing the brief and `/sdd-fix` built every fix itself, in the
session that invoked it. That session is the expensive thinking model, it runs outside the worker sandbox, and it
stays busy until the fix is done.

Now both commands stop at the plan. They write the brief, start a detached `sdd-worker` for it and end. The worker
builds the fix in its sandbox through its `sdd-coder` seats, and `/sdd-done` closes the ledger issues: a
brief's issues only once the fix has merged. The invoking session only researches, claims and hands off.

Claims are bound to an issue lifecycle revision and execution key, with host, boot, process-start and optional tmux
pane identity. `launch_pending` protects an attempted handoff; after successful handoff the claim stays with the
worker. The execution key is the index `feature_id`: `BRIEF-<KEY>`, `inline:<run_id>`, or `FEAT-<NNN>` for an
SDD-lane group (bound under the session actor first, then renamed by the same supervisor). Closeout refuses a claim
bound to any other key. Outside the host's initial PID namespace the audit cannot establish inactivity.

Only the original launching session can change `launch_pending` to `handed_off`. If the owner starts a worker
from another shell after a failed launch, the audit still reports `handoff_pending`. Once the launcher is gone,
`release-claim --reviewed-orphan` can release the claim even while that worker runs. Check `tmux ls` on the
launch host before starting a replacement or considering release. Keep the claim if the worker is running or
its status is uncertain.

An unreadable binding leaves the claim ineligible for release. If a pending closure covers that revision,
the audit reports `closure_pending` with the binding error and the operation ID. An unreadable closure operation
blocks release across all claims.
Feature, brief and inline flows use the same explicit assertion, evidence, integration and guarded release
rules. An actor string alone is not release authority.

## Public API

- [`ClaimBinding`, `ClaimAudit` and `IssueExpectation`](ref:parrot.knowledge.wiki.ledger.resolution_models) — revision-bound ownership and observations.
- [`bind_claim`, `audit_claims` and `release_claim`](ref:parrot.sdd.scripts.issue_claims) — host binding, audit and guarded recovery.
- [`ClosureStore`](ref:parrot.knowledge.wiki.ledger.closure_store) and [`confirm_closure`](ref:parrot.sdd.scripts.issue_closure) — durable handoff to closure.
- [`collect_resolution_plan`](ref:parrot.sdd.scripts.close_resolved_issues) — per-issue closure candidates.

## Configuration & Parameters

The host CLI has ten actions: `plan`, `record-resolution`, `prepare`, `confirm`, `retry`, `supersede`, `status`,
`bind-claim`, `audit-claims` and `release-claim`. Action-specific flags are validated; `--dry-run` is supported for
mutations, while `status` and `audit-claims` are read-only. Results are JSON: exit 0 means success, 2 invalid input,
3 conflict or blocked, and 4 pending. Bindings must be regular JSON files at most 2 MiB. Release reasons must be
nonempty, trimmed and at most 4096 characters.

## Usage Examples

Claim on the host with `--action claim`: it claims the issue and writes the first binding together.
A claim made in any other way stays unbound, and only a reviewed release can free it.

```bash
parrot sdd closeout resolve-issues --action claim --root "$MAIN_ROOT" --issue "$ISSUE" --actor "$ACTOR" --execution-key "$EXECUTION_KEY" --supervisor-pid "$SUPERVISOR_PID" --binding-file "$BINDING"
```

`claim` is refused in a worker sandbox (exit 2). `--binding-file` must name a new file (exit 2 otherwise). When
`--supervisor-pid` is not the calling process or one of its live ancestors, the claim is refused with exit 3 before
the issue is claimed. An issue that is not open gives exit 3, and the new binding file is removed. If writing the
first binding fails after the claim, the binding file is removed, the issue stays claimed and unbound, and the command
exits 3 with one JSON report: `"status": "claimed_unbound"`, `"issue"` (the claimed issue ID), `"revision"` (the claim
revision, or `null` when it could not be read) and `"error"` (the failure detail, which also names the revision). That
claim can then be freed only by `release-claim --reviewed-orphan`, after a human review. The same `--binding-file`
flag is still required for `--action claim`; it is the new file the first binding is written to.

### Adopting a manual worker

`adopt-worker` records a live tmux worker against a claim whose launch failed, so the claim moves from
`launch_pending` to `handed_off` and is no longer `handoff_pending`. It takes `--root`, `--issue`,
`--expected-revision`, `--tmux-session` and `--reason`:

```bash
parrot sdd closeout resolve-issues --action adopt-worker --root "$MAIN_ROOT" --issue "$ISSUE" --expected-revision "$REVISION" --tmux-session "$SESSION" --reason "<reason>"
```

It refuses, with exit 3, when:

- the issue is no longer claimed, or its current revision is not `--expected-revision`;
- the claim has no binding file, or its binding is no longer `launch_pending`;
- the recorded launcher is still live and the calling process is not its supervisor;
- `--tmux-session` is not a live worker session of this repository, or it did not start in a registered worktree;
- the worktree name does not match the execution key: `feat-<FEAT-ID>-…` for `FEAT-<NNN>`, or `fix-<KEY>-…` or
  `hotfix-<KEY>-…` for `BRIEF-<KEY>`;
- the session's pane is dead, or the pane's worktree changed during verification, or the pane's process start or
  boot identity cannot be read.

It refuses with exit 2 in a worker sandbox, and for an invalid `--reason` (nonempty, trimmed, at most 4096
characters). On success it writes the pane, process and host identity into the binding and exits 0 with
`status: adopted`. The claim then stays with the worker. `--dry-run` only reports `would-adopt`; it runs none of
the checks above.

The binding is the evidence: adoption never proves the worker is healthy, so check `tmux ls` on the launch host.
Adopt the session when it is running. Do not release the claim while it is running or its status is uncertain.

### Binding updates and release

`bind-claim` only updates a binding that already exists. It refuses a claim that has no binding (`only --action
claim writes the first one`) and any replacement of a binding whose owner may still be live. The invoking verified
supervisor can voluntarily withdraw its own running claim before handoff using the saved binding and the current
lifecycle revision:

```bash
parrot sdd closeout resolve-issues --action release-claim --root "$MAIN_ROOT" --issue "$ISSUE" --expected-revision "$REVISION" --reason "cancelled" --owner-binding "$BINDING"
parrot sdd closeout resolve-issues --action audit-claims --root "$MAIN_ROOT"
```

For separate recovery, omit `--owner-binding` only after audit positively identifies an inactive owner. Unknown
activity does not establish inactivity. Only a human operator may request `--reviewed-orphan` after checking
the worker. It cannot be combined with `--owner-binding` or override an observed active owner, changed revision
or pending closure. For example, a prepared closure causes `closure_pending` (exit 3):
resolve or review/supersede that operation first, then audit and retry with the current revision.

## How it works

**`/sdd-brief`.** Step 12 launches the worker unless `--inline` is given:

```bash
parrot sdd launch worker <KEY> --tmux --detach
```

On success the command prints the tmux session, `tmux attach -t <session>` and `/sdd-done <KEY>`, then stops. For a
ledger source the brief frontmatter also records `ledger_issues: [<id>]` and `claim_actor: agent:sdd-brief`, and
`parrot sdd brief write-index` receives `--max-severity` and `--kind` so it can record the review profile.

**`/sdd-fix`.** The plan (`wikitoolkit ledger plan-fix --json`) is contract version `"2"`. Each group carries
`execution` and `execution_reason` next to its lane:

| Group | `execution` | What `/sdd-fix` does |
|---|---|---|
| Fast lane, every issue of kind `lint` | `inline` | Builds the fix in this session and opens the PR, as before. |
| Fast lane, any other issue | `delegated` | Writes a one-task mini-brief in the `fix-<issue-short-id>-<suggested_slug>` worktree and launches a worker for it. |
| SDD lane | `delegated` | Writes the spec and tasks, then launches `parrot sdd launch worker FEAT-<NNN> --tmux --detach`. |

The mini-brief follows `/sdd-brief` steps 5–11 in no-interview, light-research mode. Its key is the issue short id
and its slug is the plan's `suggested_slug`. Its frontmatter names every claimed issue of the group in
`ledger_issues` and this session's actor in `claim_actor`, and its task carries one `Discovered-from` line per
issue. A delegated group ends with a pushed brief, a running worker and claimed issues: no source edit, no PR and
no close.

**Worker cap.** One `/sdd-fix` run may not leave more workers running than `fix_max_workers` in `sdd/config.json`
(default `3`, minimum `1`). Before claiming each delegated group the command reads:

```bash
parrot sdd launch workers --json     # {"live": [...], "cap": 3, "available": 2}
```

When `available` is `0` it claims nothing more and reports the remaining groups as `not started (worker cap)`. The
next run picks them up. Inline groups use no slot.

The cap is best-effort. The count is a snapshot of the live tmux sessions, so two `/sdd-fix` runs started at the
same time, or a worker launched by hand in between, can take the total above the cap.

## Review profile

The per-brief index records `review_profile`, and the worker reads it instead of deciding for itself.

- `light`: the brief has exactly one task, its base is not the `hotfix_base`, its highest severity is `minor` or
  `low` (or unknown), and no issue is a `vulnerability`. The worker skips the checkpoint review and runs one
  `code-reviewer` pass without the external cross-check.
- `full`: everything else. The worker also uses `full` whenever the index does not hold exactly one task, whatever
  the recorded value says.

The orchestrator is Sonnet in both profiles. The profile changes the review depth, not the model.

## Hand-off and closing

A delegated issue stays claimed for the whole hand-off. `/sdd-fix` reports it as
`handed off to /sdd-done <KEY|FEAT-ID> (tmux: <session>)` and never closes it.

For brief and feature lanes, `/sdd-done` plans, records explicit assertions and prepares validated evidence before
push. Confirmation closes eligible issues only after integration is proved. An opened PR remains pending; host
retry resumes the durable operation. Excluded claims are individually handed off, released under the guard, or
reported as blockers. A claimed issue without a binding for the index feature key is refused, including legacy claims.

## Escapes and fallbacks

- **`--inline`** on `/sdd-brief` launches nothing and offers the manual hand-off. On `/sdd-fix` it builds every
  selected group in the invoking session.
- **`lint` issues stay inline.** A Fast-lane group made only of `lint` issues is fixed by the configured linter,
  so a worker would add nothing.
- **No `tmux`.** `/sdd-brief` says so and falls back to the inline hand-off. `/sdd-fix` builds that group inline.
- **Any other launch failure.** The brief and the claim are kept, the exact launch command is printed for the
  owner, and the group is reported as `launch pending`. The launch is never retried in a loop, and a second
  worker is never started for the same key.
- **A worker that dies.** Its issues stay claimed. Audit on the host and use guarded recovery only when authorized;
  a process observation that is unknown does not establish that the worker died.
- **Protected files.** Coder seats cannot change agent, command, skill, hook or settings files. A fix that needs
  one of them has to be applied from a host session.

## Gotchas

Partial or deferred assertions do not close issues. A stale revision or unknown owner blocks recovery; a pending
closure also blocks release. Event delivery may remain pending after local closure, and Jira is advisory. Coordinate
upgrades across hosts sharing a ledger: older versions may bypass guards, and there is no distributed lease or TTL.

## Related

- [Ledger issue and fix group identifiers](ledger-fix-groups.md) — how groups are named and selected.
- [Ledger outbox](ledger-outbox.md) — delivery of recorded ledger events to the base branch.
