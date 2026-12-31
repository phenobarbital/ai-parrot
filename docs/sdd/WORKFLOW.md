# AI-Parrot SDD Workflow — Agent Quick Reference

**Spec-Driven Development (SDD)**: the spec is the single source of truth;
it is decomposed into atomic task files that agents implement, one feature
per worktree. This page is the always-loaded summary — enough to follow the
workflow **without** running the `/sdd-*` commands. Details:

- Full reference: `sdd/WORKFLOW.md` (flow types, taxonomy, release cut, ID ledger, intake mode).
- Branch policy, auto-commit rule, per-spec index schema: `CLAUDE.md` § SDD Workflow & Worktree Policy.
- Worktrees: `.claude/rules/worktree-management.md`.

---

## Where things live

| Path | Contents |
|---|---|
| `sdd/proposals/<slug>.brainstorm.md` / `.proposal.md` | Exploration documents (frontmatter: `type`, `base_branch`, `projects`, `tags`) |
| `sdd/specs/<slug>.spec.md` | Feature specifications |
| `sdd/tasks/active/TASK-<NNN>-<slug>.md` | Tasks not yet closed |
| `sdd/tasks/completed/TASK-<NNN>-<slug>.md` | Closed tasks (with Completion Note) |
| `sdd/tasks/index/<feature-slug>.json` | **Per-spec index** — the task state of ONE feature (FEAT-145) |
| `sdd/tasks/.id_ledger.json` | TASK/FEAT number counter (FEAT-387) — never edit by hand |
| `sdd/templates/` | Templates for brainstorm, proposal, spec, task |
| `.parrot/research/<FEAT-ID>/` | Research / design-research artifacts of a feature |
| `sdd/reviews/` | Feature code-review reports |
| `sdd/ledger/issues.jsonl` | Committed snapshot of the work ledger (written by `/sdd-done`) |
| `sdd/ledger/events.jsonl` / `sdd/ledger/archive/` | Shared ledger event log (FEAT-694) — synced by the `parrot-ledger` git hooks; rotated only by `/sdd-done` |

The primary checkout holds private evidence in `.parrot/research/`.
Resume proposals from `<FEAT-ID>/state.json` there. Keep each intake, design,
brief and unscoped expert run under `.intake/`, `.design_research/`, `.brief/`
and `.contributions/<doc-slug>/` respectively. The daily hook prunes only stale
direct children of `.intake/` after 10 days. Operators clean other runs and the
current checkout’s disposable `artifacts/private/<run-id>/`. Neither location goes
into Git, logs or CI uploads. Publish sanitized documents and applicable Jira intents.

Gone / legacy — never write to them: `sdd/tasks/.index.json` (old monolith,
ignored), `tasks/` at the repo root, `docs/sdd/specs/`, `docs/sdd/proposals/`.

---

## Lifecycle

| Phase | Artifact | Command | Committed on |
|---|---|---|---|
| 0. Explore *(optional)* | brainstorm / proposal | `/sdd-brainstorm`, `/sdd-proposal`, `/sdd-fromjira` | `base_branch` |
| 1. Specify | spec (+ FEAT-ID reservation) | `/sdd-spec` | `base_branch` |
| 2. Decompose | tasks + per-spec index (+ TASK-ID reservation) | `/sdd-task <spec>` | `base_branch` |
| 3. Implement | code + index/task state | `/sdd-start <task>` or the `sdd-worker` agent | feature worktree |
| 4. Review & finish | review, PR / merge, cleanup | `/sdd-codereview`, `/sdd-done <feat>` | feature branch → `base_branch` |

### Acceptance contract

New ordinary feature indexes require `acceptance_contract` and `acceptance_contract_sha`.
Each task records canonical `acceptance_criteria` matching its `Covers:` line.
Only host closeout first stamps a required feature after a fresh check and confirmation.
Keep legacy indexes advisory. Reuse open work and route completed features through `/sdd-fix`.

1. **Specify.** Number the spec §5 criteria `AC1`, `AC2`, ... and keep the IDs stable.
2. **Plan.** Give each task one `Covers:` line and the same `acceptance_criteria` in the index; every
   criterion needs an owner. The index stores the digest of the reviewed §5.
3. **Revise.** Changed criterion text makes the digest stale. Review the ownership it affects, then write the
   new digest. Checkbox state, ID padding and order do not change it; closeout never restamps it.
4. **Implement.** Closing the last task leaves the header `completed_at` null: the feature is ready for
   host acceptance, not closed.
5. **Accept.** The host checks each criterion against its current verification. Uncovered or failed criteria
   block; missing executable evidence warns. After confirmation and an unchanged recheck, completion is
   stamped once. Remediation is recorded append-only in `acceptance_rounds`.

The digest, fields and history are specified in `sdd/WORKFLOW.md` (Per-Spec Index Schema).

Flow types: `feature` bases on `dev` (or `staging` during a freeze), never
`main`; `hotfix` bases on `main`, reserves **no** FEAT/TASK IDs, is keyed by
its Jira issue, and normally skips `/sdd-task`.

**Hotfixes and single-issue fixes** are produced by `/sdd-brief <source>`
(research first, no FEAT/TASK ids, worktree provisioned with
`ensure_worktree --brief-key`), no longer by `/sdd-spec`. Ledger-sourced
briefs base on `dev`; the rest default to `main`.

---

## Implementing a task by hand (no `/sdd-*` commands)

1. **Pick the task.** Find it in `sdd/tasks/index/*.json` (skip `_orphans.json`).
   Its `status` must be `pending`, and every id in `depends_on` must be
   `done` in the index. Otherwise stop.
2. **Enter the feature worktree** (idempotent; never `git worktree add` by hand):
   ```bash
   parrot sdd worktree ensure --slug <slug> --feature-id FEAT-<NNN> \
     --spec sdd/specs/<slug>.spec.md --index sdd/tasks/index/<slug>.json
   ```
   All remaining steps happen **inside** the worktree, never on `base_branch`.
3. **Mark it in progress** in the per-spec index (`status: "in-progress"`,
   `started_at: <UTC ISO-8601>`) and commit only that index file.
4. **Read** the task file and its spec. Check known issues:
   `wikitoolkit ledger context <files the task touches>`.
5. **Verify the Codebase Contract** before writing code: confirm every
   "Verified Import" and "Existing Signature" in the source, never use
   anything under "Does NOT Exist". If an entry is stale, fix the contract in
   the task file first.
6. **Implement** exactly the files and names the task lists — no extra files,
   no redesign, no refactors outside scope (conventions:
   `.claude/rules/codebase-conventions.md`).
7. **Validate**: `parrot sdd lint check --worktree <wt> --base origin/<base_branch>
   --path <file>` (repeat `--path` per owned file); run the task's
   `## Validation Commands` with `PYTHONPATH=packages/<dist>/src`; optionally
   the merge-tier selector
   `parrot sdd tests select --tier merge --base origin/<base_branch> --task-file <task.md> --run`.
   Never run a full-suite `pytest` by hand.
8. **Commit code** — stage only task files (never `git add .` / `-A`):
   `feat(<slug>): TASK-<NNN> — <title>`. Then run `parrot sdd lint apply` with
   the same worktree/base/paths, rerun validation if it changed anything, and use
   the final HEAD for evidence.
9. **Close the task** with the script (never a hand-rolled `mv`/copy — it
   leaves an orphan in `active/`):
   ```bash
   parrot sdd task close TASK-<NNN> <slug> verified   # or partial | forced
   ```
   Fill in the Completion Note of the moved file, then commit the staged SDD
   state: `sdd: complete TASK-<NNN> — <title>`. Push early.
10. **Finish the feature** with `/sdd-done FEAT-<NNN>`: it verifies every task,
    snapshots the ledger, pushes, and opens a PR against `base_branch`
    (`--merge` merges directly). It never pushes to or merges into `main`; it opens the `main` PR for a hotfix brief and merging it is the human act.
    A sandboxed `sdd-worker` commits but never pushes (no route to `github.com`): run `/sdd-done` from the host.
    Checks the sandbox deferred (recorded in Completion Notes) are run there from the feature checkout; a check
    that never ran blocks verification (`sdd/WORKFLOW.md`, Phase 4). A fresh worktree checkout does not
    automatically inherit ignored local config: the operator supplies host prerequisites in the project's normal
    way, without copying credentials, weakening sandbox isolation or adding a global skip.

If a task cannot be completed, set it `done-with-issues` and explain why in
the Completion Note. If the spec is ambiguous, stop and write it down there.

**Never allocate IDs by scanning files.** Reserve them:
`parrot sdd ids reserve --kind task|feature --count N --base-branch dev --label <slug>`.

---

## Task file format

Template: `sdd/templates/task.md`. Header: **Feature**, **Spec**, **Status**,
**Priority**, **Estimated effort**, **Depends-on**, **Assigned-to**. Sections:
Context · Scope (with *NOT in scope*) · Files to Create / Modify ·
**Codebase Contract** (Verified Imports / Existing Signatures / Does NOT
Exist) · Complexity Contract · Delegation Contract *(optional)* ·
Implementation Notes · Implementation Blueprint · Acceptance Criteria ·
Validation Commands · Test Specification · Agent Instructions · Completion Note.

Index `status` values: `pending` → `in-progress` → `done` | `done-with-issues`.

---

## Parallelism

Tasks whose `depends_on` are all `done` may run in parallel; the rest wait.
Parallel **features** never collide because each owns its per-spec index and
its own worktree. Within one feature, tasks run in that feature's worktree
(the `sdd-worker` orchestrator gives each parallel coder a sub-worktree).

---

## Ledger-Driven Fix Lane (`/sdd-fix`)

Findings verified but not fixed (e.g. deferred code-review items) go into the
work ledger: `wikitoolkit ledger open --kind … --severity … --discovered-from spec:FEAT-<NNN> --about sym:<file>#<symbol> --title … --body …`.
`/sdd-fix` drains it (`wikitoolkit ledger plan-fix --json`): `critical`/`major`,
any `vulnerability`, or unscoped groups go through the **SDD lane** (spec →
tasks → worktree → `/sdd-done`); single-file `minor`/`low` `tech_debt` or `lint` go
through the **Fast lane** (worktree `fix-<id>-<slug>` off `origin/dev`). `ledger claim` is authoritative; close with `ledger close --resolved-by`.

**Delegated by default (FEAT-965).** `/sdd-fix` and `/sdd-brief` plan and hand off: they write the brief (or spec
and tasks), run `parrot sdd launch worker <KEY|FEAT-ID> --tmux --detach` and stop. The issues stay claimed, and
`/sdd-done <KEY|FEAT-ID>` closes them (a brief's issues only after the merge). Only a Fast-lane group of `lint` issues, or a run with
`--inline`, is built in the invoking session: always `gh pr create --base dev`, worktree reaped after the PR.
`fix_max_workers` in `sdd/config.json` (default 3) caps the workers one run leaves running. Details:
`wiki/sdd-tooling/sdd/delegated-fix-lane.md`.

---

## Commands

| Command | Purpose |
|---|---|
| `/sdd-brainstorm` | Explore options and write a brainstorm |
| `/sdd-proposal` | Research-first proposal from Jira / text / file |
| `/sdd-fromjira` · `/sdd-tojira` | Brainstorm from a Jira ticket · export a spec to Jira |
| `/sdd-spec` | Write a spec (from exploration, a request, or an intake interview) |
| `/sdd-brief <source>` | Research a bug/alert/issue into a worktree-held brief (hotfix / single-issue fix; no FEAT/TASK ids), then launch its worker (`--inline` opts out); `--plan`: one human-approved plan, implemented by this session or a worker |
| `/sdd-task <spec>` | Decompose a spec into tasks + per-spec index |
| `/sdd-start <task>` | Implement and close one task in the feature worktree |
| `/sdd-codereview <task>` | Review a completed task with adversarial cross-checks |
| `/sdd-done <feat>` | Verify, push, PR/merge, clean up |
| `/sdd-status` · `/sdd-next` | Task board · next unblocked tasks |
| `/sdd-fix [issue]` | Drain the work ledger; groups are handed to detached workers (`--inline` opts out) |
| `/sdd-explain <target>` | Code-grounded architecture map or trace |
| `/sdd-insight` | Collaboration and SDD-adherence report |
| `/remove-worktree` | Safely remove stale or finished worktrees |
| `/sdd-supervision` | Arm, inspect or cancel host suspension after all SDD workers are quiet |

Codex uses the same workflow via `.agents/skills/sdd-*` (`$sdd-*`).

---

## Quality rules

1. Touch only the files the task lists; never refactor outside scope.
2. Verify before you reference — no guessed imports, attributes or methods.
3. Tests for every task; run them before committing.
4. One task = one code commit + one SDD-state commit, both on the feature branch.
5. State changes go through the per-spec index and `close_task.sh` — never the legacy monolith.
6. Ambiguity goes into the Completion Note, not into an improvised design.
