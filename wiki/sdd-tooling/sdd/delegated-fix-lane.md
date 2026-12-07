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

For a brief (the delegated Fast lane and `/sdd-brief`), `/sdd-done <KEY>` closes it in two parts:

1. Before any push it runs `parrot sdd closeout resolve-issues … --dry-run` over the per-brief index, with the
   brief's `claim_actor`. This checks the two keys for every issue the brief's tasks cite, while the diff against
   the base is still there. It keeps the `would-close` ids and unclaims each `skipped` id with the same actor.
2. After a confirmed merge it closes each kept id with
   `wikitoolkit ledger close <id> … --resolved-by commit:<merge-sha> --actor <claim_actor>`. When it only opens a
   PR, it prints one such command per id and closes nothing.

A delegated SDD-lane feature is different: `/sdd-done <FEAT-ID>` closes the issues its verified tasks resolve
during its own closeout, before it pushes, as it did before FEAT-965.

A brief without `claim_actor` (written before FEAT-965) closes with `agent:sdd-brief`, as before.

## Escapes and fallbacks

- **`--inline`** on `/sdd-brief` launches nothing and offers the manual hand-off. On `/sdd-fix` it builds every
  selected group in the invoking session.
- **`lint` issues stay inline.** A Fast-lane group made only of `lint` issues is fixed by the configured linter,
  so a worker would add nothing.
- **No `tmux`.** `/sdd-brief` says so and falls back to the inline hand-off. `/sdd-fix` builds that group inline.
- **Any other launch failure.** The brief and the claim are kept, the exact launch command is printed for the
  owner, and the group is reported as `launch pending`. The launch is never retried in a loop, and a second
  worker is never started for the same key.
- **A worker that dies.** Its issues stay claimed. Release them with
  `wikitoolkit ledger unclaim <id> --reason "<why>" --actor <claim_actor>`, or run the same launch command again to
  start a new worker. While a session for the key is alive, that command reports it and starts nothing.
- **Protected files.** Coder seats cannot change agent, command, skill, hook or settings files. A fix that needs
  one of them has to be applied from a host session.

## Related

- [Ledger issue and fix group identifiers](ledger-fix-groups.md) — how groups are named and selected.
- [Ledger outbox](ledger-outbox.md) — delivery of recorded ledger events to the base branch.
