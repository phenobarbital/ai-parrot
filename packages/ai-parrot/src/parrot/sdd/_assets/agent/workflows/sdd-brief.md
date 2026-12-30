---
description: Research a bug, alert, or issue and provision a worktree with an actionable brief and local HOTFIX tasks.
---

# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix

Turn one bug, alert, or ledger issue into a worktree holding an actionable
brief — research first, a short Q&A, no FEAT/TASK id reservation (FEAT-698).
Replaces `/sdd-spec --type hotfix`.

## Usage

```
/sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline] [--plan]
```

## Guardrails

- Never write or commit under the main checkout's `sdd/`; brief artifacts are
  written only after provisioning the target worktree.
- Never manually create a worktree; provision it only through
  `parrot sdd worktree ensure`.
- Never call `reserve_ids.py`; brief task IDs are local `HOTFIX-<KEY>-<N>` IDs.
- Never push to or merge into the `hotfix_base` branch (`main` by default).
- Never run `git checkout <base>` in the main checkout; it remains on its
  current branch.

## Steps

### 1. Parse Input

Parse `<source>` and the optional flags from the usage line. Accept for
`--base-branch` only a long-lived branch configured in `sdd/config.json`
(`hotfix_base`, `base_branch`, and `staging_branch` when it is set; `main`
and `dev` by default), and only `full` or `light` for `--research`. If questions cannot be asked, behave as though
`--no-interview` was supplied. `--inline` keeps the pre-FEAT-965 hand-off: step 12 launches nothing.

`--plan` selects the plan lane (step 7b): one approved plan instead of a brief plus task files. Refuse these
combinations here, before any ledger claim:

- `--plan --split`: `⚠️  A plan is one task; use /sdd-brief <source> --split for several.`
- `--plan --no-interview`, or questions cannot be asked:
  `⚠️  --plan needs a human approval; use /sdd-brief <source> without --plan.`

### 2. Detect and Fetch the Source

Detect the source before researching it and retain the fetched payload in the
draft. Use the following source-specific fetch operation:

| Source kind | Detection | Fetch operation |
| --- | --- | --- |
| Code-scanning alert | `cs:<n>` or a GitHub `/security/code-scanning/<n>` URL | `gh api repos/{owner}/{repo}/code-scanning/alerts/<n>` |
| GitHub issue | issue URL or `owner/repo#<n>` | `gh issue view <n> --repo <owner>/<repo> --json number,title,body,labels,state,url` |
| GitHub pull request | PR URL or `owner/repo!<n>` | `gh pr view <n> --repo <owner>/<repo> --json number,title,body,files,state,url` |
| Jira | Jira key | Fetch with the `jira_get_issue` MCP tool when available, else the Jira REST call of `/sdd-fromjira` (`JIRA_INSTANCE`, `JIRA_USERNAME`, `JIRA_API_TOKEN`) |
| Ledger | `issue:<hex>` or a bare hex id | `wikitoolkit ledger show <id>` and `wikitoolkit ledger plan-fix --json` |
| Text | any other non-file input | Record the supplied text verbatim |
| File | an existing local file path | Read the file and record its path and contents |

For a code-scanning alert, refuse to continue when the fetched alert has
`state` `dismissed` or `fixed`. Preserve the source type, reference, URL when
available, and fetched details for the brief frontmatter and body.

### 3. Resolve Base and Identity

For a ledger source, select the `base_branch` from `sdd/config.json`. If the user explicitly supplied
`--base-branch <hotfix_base>` (the `hotfix_base` in `sdd/config.json`), stop with this exact message:

```
⚠️  Ledger-sourced briefs always base on the configured base_branch; --base-branch <hotfix_base> is refused.
```

For every other source, default to the `hotfix_base` in `sdd/config.json`
(`main` unless configured otherwise) unless `--base-branch` overrides
it. Set `KEY` to the Jira key when present, the ledger short id for a ledger
source, or the slug otherwise. Derive a safe kebab-case `slug` from the
source title or text.

### 4. Claim a Ledger Source

For a ledger source only, claim the issue before research:

```bash
wikitoolkit ledger claim <id> --actor agent:sdd-brief
```

Record that claim. Every abort after this claim and before step 8 must release
it with the verified ledger subcommand:

```bash
wikitoolkit ledger unclaim <id> --reason "<why>" --actor agent:sdd-brief
```

If release fails, print that exact recovery command and the reason; do not
silently leave the issue claimed.

### 5. Research

Research wiki-first: run `wikitoolkit symbols lookup` for named code symbols,
then `wikitoolkit symbols blast` for their blast radius, then
`wikitoolkit query` for related repository knowledge. For affected files, run
`wikitoolkit ledger context <files>`. Use the fetched source to trace a
root cause and relevant tests. `--research light` may bound breadth, but never
the research floor in the next step.

### 6. Enforce the Research Floor

Before creating any worktree, inspect the draft and STOP unless it contains:

- the fetched or identified source;
- a root-cause statement; and
- at least one verified `path:line` anchor.

Verify every proposed anchor before accepting it:

```bash
test -e <path> && sed -n '<line>p' <path>
```

On a missing floor item, refuse to create the worktree, release any ledger
claim as required by step 4, and report which evidence is missing.

### 7. Run Bounded Q&A

Ask at most five questions, as one batch, and only for decisions that research
could not settle. With `--no-interview`, do not ask; record each unresolved
decision beneath `## Assumptions` in the draft instead.

### Private files

Resolve these roots on entry, on resume and in each independent shell that uses them.

```bash
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
```

Before each write or move, check every selected path, including the final file.
Reject traversal, symlinks (including dangling links) and non-directory parents.
For research use `owner="$PRIMARY"` and for scratch use `owner="$CHECKOUT"`.
Require an owner-relative path under the corresponding root, a successful
`git -C "$owner" check-ignore -q -- "$relative"` and a successful
`git -C "$owner" --literal-pathspecs ls-files -- "$relative"` with **empty** output.
Stop on unsafe paths or Git failure and report the path without its contents.

Keep resume, handoff and audit evidence in `$RESEARCH` from the start. Only disposable
inputs may use `$SCRATCH/<run-id>/`. Create each new run with exclusive `mkdir` after
checking its parents. The operator cleans scratch. Never copy a scratch tree, depend
on it for resume, stage private files, send them to logs or upload them to CI.
Restate technical facts in public documents without customer names, email addresses
or data rows. Private paths are optional local audit information only.

For both plan and draft modes create `$RESEARCH/.brief/<slug>-<RUN_ID>/` once.
Keep the plan, source and resumable files together. Pass the exact run directory
to the next session and reopen it from any checkout after rechecking the paths.
Only stale intake runs are pruned automatically. The operator removes old briefs.
Render only approved, sanitized content into the tracked worktree files below.

### 7b. Plan Lane (`--plan`)

Only with `--plan`; otherwise continue at step 8. This lane has no size or severity limit: whoever passes the flag
owns that call. Until the approval below, write nothing outside the git-ignored staging directory and provision
no worktree.

1. **Stage the plan.** Render `sdd/templates/plan.md` to `$RESEARCH/.brief/<slug>-<RUN_ID>/plan.md` (this replaces
   step 8). Number the requirements; each step cites the ones it serves and ends with a **Demo:** line naming an
   observable check. Someone who has not seen this conversation must be able to implement the change from the plan
   alone. Print the whole plan.
2. **Ask for approval**, one question with these answers:
   - *Implement here* — this session implements the plan.
   - *Launch worker* — a detached `sdd-worker` implements it. Do not offer it with `--inline`.
   - *Revise* — apply the correction to the staged plan, print it and ask again, as often as needed.
   - *Cancel* — release any ledger claim as step 4 requires, leave the staged plan for inspection and stop.
3. **Materialize the approved plan** with steps 9-11 and these differences:
   - The document is `<wt>/sdd/briefs/<slug>.plan.md`, not `<slug>.brief.md`. Use that path in `write-index`, in
     `parrot sdd jira prepare` and in `git add`. The `ledger_issue`, `ledger_issues` and `claim_actor` rules of
     step 10 apply unchanged.
   - Set `approved_at` (UTC ISO-8601), `approved_by` (`git config user.name`) and `execution` (`inline` or
     `worker`) in its frontmatter.
   - The index has exactly one task, `HOTFIX-<KEY>-1`. For *Implement here* its `file` is the plan itself and
     nothing is written under `sdd/briefs/<slug>/tasks/`. For *Launch worker* write one task file from
     `sdd/templates/task.md` as step 10 does and point `file` at it: the coder engine cannot read a plan.
   - Step 11 stages `sdd/briefs/<slug>.plan.md`, `sdd/briefs/<slug>.index.json` and the Jira intent, plus
     `sdd/briefs/<slug>/tasks/` only for *Launch worker*: `git add` refuses a missing path and then stages
     nothing. When `git add` or `git commit` fails, stop and do not push.
   - The commit message is `sdd: add plan for <KEY> — <slug>`.
4. ***Launch worker***: continue at step 12, unchanged.
5. ***Implement here***, inside `<wt>`:
   1. Set the task's `status` to `in-progress` and its `started_at` in the index; commit only the index.
   2. For each step in order: implement it, run its **Demo** check, tick its checkbox, and commit the code and the
      plan together as `fix(<slug>): HOTFIX-<KEY>-1 step <N> — <title>`. When a step cannot be done as planned,
      rewrite it in that same commit and add one line under `## Decisions` saying why. Stage only the files the
      plan lists; a new file is a departure and is added to its table first.
   3. Run every `## Validation Commands` entry, then `parrot sdd lint check --worktree <wt> --base
      origin/<base_branch> --path <file>` (repeat `--path` per listed file) and `parrot sdd lint apply` with the
      same arguments. `lint apply` commits its own edits: read its report and exit code, then rerun the
      validation commands.
   4. When the index header says `review_profile: full`, run one `code-reviewer` subagent with a neutral brief: the
      diff, the plan's requirements and the question whether the diff satisfies them, never your own assessment.
      Mark each finding CONFIRM (fix it), REJECT (with the reason) or ESCALATE (ask the owner). `light` skips this.
      Commit the fixes and run step 3 again. Do not go on while an escalated finding is unanswered.
   5. Fill in `## Completion Note`, run `parrot sdd task close HOTFIX-<KEY>-1 <slug> verified` from `<wt>`, and
      check that `git -C <wt> status --short` lists the plan and the index as staged and no other tracked change.
      Commit
      `sdd: complete HOTFIX-<KEY>-1 — <title>` and push the branch.
   6. Skip step 12 and finish with `/sdd-done <KEY>`, which opens the PR; never open it here.

   When a **Demo** check, a validation command or lint is still red after one fix attempt, stop: leave the task
   `in-progress`, do not push, and report the failing command and its output.

### 8. Stage the Draft

Stage the validated draft at:

```text
$RESEARCH/.brief/<slug>-<RUN_ID>/
```

This location is git-ignored. It is staging only: do not write the committed
brief or task files into the main checkout.

### 9. Provision the Worktree

Provision exactly one target worktree through the shared CLI:

```bash
parrot sdd worktree ensure --json --slug <slug> --brief-key <KEY> --base-branch <base>
```

Capture the returned worktree path as `<wt>`. The new worktree has no
upstream; do not add one until step 11.

### 10. Write the Brief Artifacts Inside the Worktree

Inside `<wt>`, render `sdd/briefs/<slug>.brief.md` from
`sdd/templates/brief.md`, including `ledger_issue` in its frontmatter for a
ledger source. For a ledger source also write `ledger_issues: [<id>]` and `claim_actor: agent:sdd-brief` (the actor of the
step 4 claim). Write every ledger id in its full `issue:<12 hex>` form, as `wikitoolkit ledger show` prints it, even
when the source was given as a bare hex id: `/sdd-done` finds the issues to close by that form. Pass the issue's severity and kind to the index writer —
`parrot sdd brief write-index <brief.md> --tasks <tasks.json> --worktree-root <wt> --max-severity <severity> --kind <kind>` —
so it records the worker's review profile; omit both flags for any other source. Materialize one task file for every fix chunk from
`sdd/templates/task.md` at:

```text
sdd/briefs/<slug>/tasks/HOTFIX-<KEY>-<N>-<task-slug>.md
```

Create several task files when `--split` was requested or research found more
than one independent chunk. Build the per-brief index with
`parrot sdd brief write-index <brief.md> --tasks <tasks.json> --worktree-root <wt>`, then validate its graph:

```bash
parrot sdd task graph <wt>/sdd/briefs/<slug>.index.json
```

### 11. Commit and Push from the Worktree

Stage only the generated brief, task files, per-brief index and the returned Jira intent path (if any) in `<wt>`,
then commit and set the branch's upstream to itself:

On first publication, run `parrot sdd jira prepare "$brief" --work-kind hotfix` from the brief
worktree using the actual brief path. Pass through Jira-source and ledger-source metadata for adoption or group
references. Capture stdout as a single optional path while leaving diagnostics visible; if it is returned, stage
exactly that path with the existing artifacts. A configuration error reports the setting but does not prevent
publication of the source. After a successful push, run `parrot sdd jira dispatch --ref
"$published_branch"` in the same checkout, then fast-forward it with `git -C <wt> pull --ff-only origin <branch>` because dispatch may push a metadata commit. Report pending/conflict status with that retry command and continue the
existing handoff. A failed push stops before dispatch. Edits to existing artifacts skip prepare and may drain
already-published intents after a successful push.

```bash
# Prepare the optional Jira intent before staging (first publication only; prints nothing for historical sources)
git -C <wt> diff --cached --quiet || exit 1
brief="sdd/briefs/<slug>.brief.md"   # relative to <wt>
intent="$(cd <wt> && parrot sdd jira prepare "$brief" --work-kind hotfix)" || {
  echo "⚠️  Jira intent preparation failed; preserve source publication and inspect the reported setting."
  intent=""
}
git -C <wt> add sdd/briefs/<slug>.brief.md sdd/briefs/<slug>/tasks/ sdd/briefs/<slug>.index.json || exit 1
if [ -n "$intent" ]; then
  git -C <wt> add -- "$intent" || exit 1
fi
git -C <wt> diff --cached --name-only || exit 1
# Stop on any unexpected path. Preserve the shared draft if publication fails.
git -C <wt> commit -m "sdd: add brief for <KEY> — <slug>" || exit 1
published_branch="<branch>"
if git -C <wt> push -u origin "$published_branch"; then
  if ! (cd <wt> && parrot sdd jira dispatch --ref "$published_branch"); then
    echo "⚠️  Jira publication is pending/conflicted. Retry: parrot sdd jira dispatch --ref \"$published_branch\""
  fi
  # dispatch may push a metadata commit to the branch: fast-forward before any later push
  git -C <wt> pull --ff-only origin "$published_branch" || echo "⚠️  Fast-forward failed; run git -C <wt> pull --ff-only origin \"$published_branch\" before the next push."
else
  echo "⚠️  The source push failed; Jira dispatch was not attempted."
  exit 1
fi
```

Do not push to or merge into the `hotfix_base` branch (`main` by default).

### 12. Hand Off

Report the worktree path, brief path (the plan path with `--plan`) and materialized task IDs. Unless `--inline`
was given, launch the worker yourself, detached:

```bash
parrot sdd launch worker <KEY> --host google --tmux --detach
```

If the launcher refuses with `network domain restrictions are not supported with --host google`, no agy worker was started:
run the same command once without `--host google`. That starts a Claude worker, whose sandbox enforces the configured
domains; report that a Claude worker is building, and treat a failure of that launch like any other launch failure.
Never remove or override the configured domains to get an agy worker.

On success print the tmux session it names, `tmux attach -t <session>`, and `/sdd-done <KEY>` as the closing
step, then stop: the worker builds the brief. If `tmux` is not installed, say so and fall back to the
`--inline` hand-off. If the launch fails for any other reason, keep the brief and any ledger claim, print the
exact command above for the owner to run, and report `launch pending`. Never retry the launch in a loop and
never start a second worker for the same KEY. With `--inline`, launch nothing and offer manual
implementation or that same command.

Finish by directing the owner to run `/sdd-done <KEY>` after implementation: it verifies the
brief's tasks, opens the PR against `base_branch`, and removes this worktree. `/sdd-brief`
itself opens no PR and removes nothing — the worktree must survive for implementation.

## Output

Return:

- Worktree: `<wt>`
- Brief: `<wt>/sdd/briefs/<slug>.brief.md`
- Tasks: `HOTFIX-<KEY>-<N>` list
- Next step: the worker's tmux session — or, when the launch is pending,
  `parrot sdd launch worker <KEY> --host google --tmux --detach`, or manual implementation with `--inline` —
  then `/sdd-done <KEY>`

With `--plan`, once the plan is approved, return the same list with these differences:

- Plan, instead of Brief: `<wt>/sdd/briefs/<slug>.plan.md`
- Tasks: `HOTFIX-<KEY>-1`
- Next step: after *Implement here*, only `/sdd-done <KEY>` — the plan is already implemented and pushed. After
  *Launch worker*, the same next step as above.
