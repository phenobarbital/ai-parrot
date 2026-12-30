---
name: sdd-brief
description: Research a bug, code-scanning alert, Jira/GitHub issue, or ledger issue to a root cause and provision a worktree holding an actionable brief — no FEAT/TASK ids; replaces sdd-spec --type hotfix.
---

# SDD Brief

## Full procedure and host adaptations

Before executing, read the [full sdd-brief procedure](../../../.claude/commands/sdd-brief.md)
and your host's adaptation contract: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract)
on Codex, or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
The full procedure holds the detail omitted here; the adaptation contract
overrides Claude runtime syntax. Retain every gate below.

Codex invocation: `$sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline] [--plan]`.

## Purpose

Turn one bug, alert, or ledger issue into a worktree holding an actionable
brief — research first, a short Q&A, no FEAT/TASK id reservation.

## Guardrails

- Write committed artifacts only inside the provisioned worktree. The git-ignored draft staging directory in step 8 is the sole exception under the main checkout's `sdd/`.
- Provision the worktree only through `parrot sdd worktree ensure`.
- Brief task IDs are local `HOTFIX-<KEY>-<N>` IDs; never allocate global IDs.
- With `--plan`, write nothing outside the staging directory and provision no worktree before a human approves the plan. Refuse `--plan` with `--split`, with `--no-interview`, or when questions cannot be asked, before any ledger claim.
- Never push to or merge into the `hotfix_base` branch (`main` by default); never check out a base branch in the main checkout.

## Procedure

1. **Parse** `<source>` and flags. `--base-branch` accepts only a long-lived branch configured in `sdd/config.json` (`hotfix_base`, `base_branch`, and `staging_branch` when it is set; `main` and `dev` by default); `--research` accepts `full|light`. If questions cannot be asked, act as `--no-interview`.
2. **Detect and fetch** the source: `cs:<n>` code-scanning alert (`gh api repos/{owner}/{repo}/code-scanning/alerts/<n>`; refuse when `dismissed` or `fixed`), GitHub issue/PR (`gh issue view` / `gh pr view`), Jira key (the `jira_get_issue` MCP tool when available, else the Jira REST call of `$sdd-fromjira` with `JIRA_INSTANCE`, `JIRA_USERNAME`, `JIRA_API_TOKEN`), ledger (`wikitoolkit ledger show <id>`, `wikitoolkit ledger plan-fix --json`), free text, or a local file.
3. **Resolve base and identity.** Ledger sources base on the configured `base_branch`; if `--base-branch <hotfix_base>` was supplied stop with: `⚠️  Ledger-sourced briefs always base on the configured base_branch; --base-branch <hotfix_base> is refused.` Other sources default to the `hotfix_base` in `sdd/config.json`. `KEY` is the Jira key, the ledger short id, or the slug.
4. **Claim a ledger source** as `ACTOR=agent:sdd-brief:<8 hex>` (mint once): `wikitoolkit ledger claim <id> --actor <ACTOR>`, then bind it at once with `parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>` (recipe: step 4 of the full procedure). An abort before delegation, *Cancel* included, is withdrawn only by the running supervisor: `parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <id> --expected-revision <event> --reason <reason> --owner-binding <binding.json>`. On refusal keep the claim and report the blocker; never fall back to `ledger unclaim`, `--force` or `--reviewed-orphan`. Separate recovery uses `--action audit-claims --root <root>`.
5. **Research wiki-first**: `wikitoolkit symbols lookup`, `symbols blast`, `wikitoolkit query`, and `wikitoolkit ledger context <files>`. `--research light` may bound breadth, never the floor.
6. **Research floor.** Before any worktree exists, STOP unless the draft has the fetched source, a root-cause statement, and at least one verified `path:line` anchor (`test -e <path> && sed -n '<line>p' <path>`). Release any ledger claim and report what is missing.
7. **Bounded Q&A**: at most five questions in one batch, only for decisions research could not settle; under `--no-interview` record them in `## Assumptions`.
   - **Plan lane (`--plan`, step 7b of the full procedure)** replaces steps 8-12: stage `plan.md` from `sdd/templates/plan.md`, ask *Implement here* / *Launch worker* / *Revise* / *Cancel*, then write `sdd/briefs/<slug>.plan.md` with a one-task index and either implement it in this session, one commit per step with the plan kept true, or hand it to the worker of step 12 with one task file.
8. **Stage the draft** under `sdd/state/.brief/<slug>-<RUN_ID>/` (git-ignored).
9. **Provision**: `parrot sdd worktree ensure --json --slug <slug> --brief-key <KEY> --base-branch <base>`; capture `<wt>`.
10. **Write artifacts inside `<wt>`**: `sdd/briefs/<slug>.brief.md` from `sdd/templates/brief.md` (with `ledger_issue`, `ledger_issues: [<id>]` and `claim_actor: <ACTOR>` for ledger sources, every id in its full `issue:<12 hex>` form), task files `sdd/briefs/<slug>/tasks/HOTFIX-<KEY>-<N>-<task-slug>.md`, the per-brief index via `parrot sdd brief write-index <brief.md> --tasks <tasks.json> --worktree-root <wt>` (plus `--max-severity <severity> --kind <kind>` of the issue for a ledger source), then `parrot sdd task graph <wt>/sdd/briefs/<slug>.index.json`.
11. **Commit and push from `<wt>`**: on first publication, run `parrot sdd jira prepare "$brief" --work-kind hotfix` with the actual brief path, passing Jira-source and ledger-source metadata, and capture its optional stdout path; stage only the brief, tasks, index and that returned path; commit `sdd: add brief for <KEY> — <slug>`; `git -C <wt> push -u origin <branch>`; after a successful push run `parrot sdd jira dispatch --ref "$published_branch"` in `<wt>` and then `git -C <wt> pull --ff-only origin <branch>`. Report configuration or pending/conflict status with the retry command, preserve source publication on configuration errors, and skip dispatch on a failed push. Edits to existing artifacts skip prepare and may drain already-published intents after a successful push.
12. **Hand off**: report worktree, brief path, task IDs. For a ledger source persist a `launch_pending` binding before the launch and bind the worker (`handed_off`) after it. Whoever implements records one `resolved`/`partial`/`deferred` assertion per issue with `parrot sdd closeout resolve-issues --action record-resolution --worktree <wt> --index <index> --resolution-file <resolution.json>`; `$sdd-done` prepares and confirms, and an opened PR never closes an issue. Unless `--inline`, start the worker now: open `<wt>` in Codex and ask: "Use the sdd-worker agent to implement <KEY>.", or (sandboxed Claude) run `parrot sdd launch worker <KEY> --tmux --detach`; on a failed launch keep the brief and print that command. With `--inline`, offer manual implementation. Finish with `$sdd-done <KEY>`. Do not launch the Claude CLI from the source procedure.
