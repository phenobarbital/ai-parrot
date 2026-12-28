---
id: FG-006
query_id: Q075
type: git_log
intent: "Remote feature branches with unmerged commits that touch parrot/sdd or its tests."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 3428
parent_id: null
depth: 0
---

# FG-006 — Unmerged remote branches and open tasks that touch the SDD paths

## Summary

Of 154 remote-tracking refs not merged into `origin/dev`, exactly one carries unmerged commits on the watched paths: `origin/fix/feat-633-portable-gates` (tip 201a91c5ca, last commit 2026-10-30; 29 non-merge commits dated 2026-10-26 to 2026-10-30; its three-dot diff against `origin/dev` is 135 files, +37,258, all insertions, under `packages/ai-parrot/src/parrot/sdd` and `packages/ai-parrot/tests/sdd`). No unmerged remote branch has commits on those paths newer than 2026-10-30. In the per-spec indexes, 10 features have `completed_at: null` with pending or in-progress tasks; one of them, FEAT-1031 `ledger-issue-closure-reliability` (created 2026-12-15, 10 tasks all pending), has 8 task files that name files under `packages/ai-parrot/src/parrot/sdd`, `packages/ai-parrot/tests/sdd` or `feature_launcher.py`. One further pending task (TASK-5223, FEAT-815) mentions the paths once.

## Citations

Branch:

- origin/fix/feat-633-portable-gates | tip 201a91c5ca | last commit 2026-10-30 | authors Jesus Lara, Arturo Martinez, Jesus, Juan2coder | 131 distinct watched files across its 29 unmerged commits, among them `packages/ai-parrot/src/parrot/sdd/installer.py`, `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CODEX.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md`, `packages/ai-parrot/tests/sdd/test_installer.py`, `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (+688 in the diff), `packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py`, `packages/ai-parrot/tests/sdd/test_sdd_cli.py` (+105), `packages/ai-parrot/tests/sdd/test_test_command_fallback.py` (+135)
  - 201a91c5ca | fix(parrot-installer): ignore artifacts/ in the managed .gitignore block
  - 43b753f94a | chore(parrot-installer): re-sync packaged SDD assets after the portable-gate fixes
  - 86df18c869 | fix(sdd): check_task_graph accepts any registered runner's validation command

Open features (per-spec index, `completed_at: null`, with pending/in-progress tasks):

- `sdd/tasks/index/ledger-issue-closure-reliability.json` | FEAT-1031 | base dev | created 2026-12-15 | TASK-6467 to TASK-6476 all pending. Task files that name watched paths:
  - `sdd/tasks/active/TASK-6467-ledger-closure-models.md`: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py`
  - `sdd/tasks/active/TASK-6468-ledger-resolution-planning.md`: `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py`, `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py`, `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py`
  - `sdd/tasks/active/TASK-6471-ledger-closure-coordinator.md`: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py`, `packages/ai-parrot/tests/sdd/test_issue_closure.py`
  - `sdd/tasks/active/TASK-6472-ledger-closure-cli.md`: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py`, `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py`
  - `sdd/tasks/active/TASK-6473-ledger-claim-recovery.md`: `feature_launcher.py` (5 mentions), `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py`, `packages/ai-parrot/tests/sdd/test_issue_claims.py`
  - `sdd/tasks/active/TASK-6474-ledger-closure-workflow-wiring.md`: 11 packaged asset files (`packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/{sdd-brief,sdd-done,sdd-fix}/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/{sdd-brief,sdd-done,sdd-fix}.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/{sdd-brief,sdd-done,sdd-fix}.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md`, `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml`), `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py`
  - `sdd/tasks/active/TASK-6475-ledger-closure-workflow-regressions.md`: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py`, `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py`, `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
  - `sdd/tasks/active/TASK-6476-ledger-closure-documentation.md`: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py`, `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`, `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py`, `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- `sdd/tasks/index/contracts-pilot-signoff-e2e.json` | FEAT-815 | created 2026-11-05 | 7 pending; `sdd/tasks/active/TASK-5223-pilot-cli-commands.md` matches the path pattern once (which path was not extracted)
- Open features with no task file naming the watched paths: FEAT-985 `sdd/tasks/index/a2ui-coverage-parity-catalog.json` (1 pending), FEAT-1082 `sdd/tasks/index/agenttalk-catalog-query-slugs.json` (11), FEAT-1087 `sdd/tasks/index/browsing-cdp-tab-inspection.json` (14), FEAT-481 `sdd/tasks/index/fireflies-wiki-knowledgebase-agent.json` (16 in-progress, created 2026-08-31), FEAT-670 `sdd/tasks/index/helixdb-provider.json` (26), FEAT-589 `sdd/tasks/index/laya-adoption.json` (3), FEAT-1089 `sdd/tasks/index/navigator-auth-1.json` (26, created 2026-12-27), FEAT-1078 `sdd/tasks/index/scheduler-base-fixes.json` (3)

## Notes

- The branch looks like the pre-squash source of FEAT-633: the FEAT-633 installer landed on `dev` as a single commit 3850087e56 on 2026-11-02 with "(#1823)" in the subject, three days after the branch tip, and the branch diff is insertions only. This is an inference from dates and shape; the content was not compared with `dev`.
- Method: `git log --source --remotes=origin --not origin/dev --no-merges -- <paths>` (29 commits), then `git for-each-ref --no-merged origin/dev --contains <newest>` and `--contains <oldest>`, both returning only this ref. The per-ref `diff --stat` named in the plan was run for this one ref only.
- Limits: remote-tracking refs are as of the last local fetch (no fetch was run); local-only branches, worktrees under `.parrot/worktrees/` and unpushed worker commits were not inspected, so work in progress that has never been pushed is invisible here. FEAT-1031 has no remote branch with commits on these paths, consistent with its tasks all being pending.
- `sdd/tasks/active/TASK-4701-semantic-rust-proposal.md` also matches the pattern (5 mentions) but its id is not in any open index returned by the scan.
- The task-file match is textual (a path named anywhere in the file, including contract and validation sections), not a list of files each task will modify.
- [cross-lane: type=read, intent=read sdd/specs/ledger-issue-closure-reliability.spec.md scope to see which files under parrot/sdd FEAT-1031 creates or modifies]
