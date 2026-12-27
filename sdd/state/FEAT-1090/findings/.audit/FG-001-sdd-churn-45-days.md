---
id: FG-001
query_id: Q070
type: git_log
intent: "Churn in parrot/sdd (how fast the surface grows; who else is editing)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 2498
parent_id: null
depth: 0
---

# FG-001 — Churn in parrot/sdd over the last 45 days

## Summary

263 commits reachable from `dev` touched `packages/ai-parrot/src/parrot/sdd` between 2026-11-12 and 2026-12-26 (43 of them merge commits). Non-merge commits account for 451 file-changes, +12,973 / -1,952 lines; 24 files were added in the window, and the tree now holds 177 tracked files (`packages/ai-parrot/tests/sdd` holds 83). Commit author names: Jesus Lara 200, phenobarbital 25 (PR merges), Arturo Martinez 17, Jesus 12, Juan2coder 8, github-actions[bot] 1. Commits by date bucket: Nov 12-14: 37, Nov 15-21: 50, Nov 22-30: 0, Dec 1-7: 17, Dec 8-14: 47, Dec 15-21: 84, Dec 22-26: 28. About 40 distinct FEAT ids / feature slugs appear in the subjects (FEAT-881 ... FEAT-1085).

## Citations

Most-touched files (commits in window, lines added+deleted):

- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` — 30 commits, 368 lines
- path: `packages/ai-parrot/src/parrot/sdd/cli.py` — 18 commits, 138 lines
- path: `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` — 17 commits, 181 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` — 17 commits, 486 lines
- path: `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` — 14 commits, 121 lines
- path: `packages/ai-parrot/src/parrot/sdd/installer.py` — 14 commits, 401 lines
- path: `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` — 12 commits, 628 lines
- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` — 10 commits, 144 lines
- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` — 10 commits, 85 lines
- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py` — 9 commits, 905 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` — 8 commits, 1028 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure_advice.py` — 8 commits, 966 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` — 8 commits, 163 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` — 8 commits, 235 lines
- path: `packages/ai-parrot/src/parrot/sdd/experts_cli.py` — 7 commits, 426 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/experience_hook.py` — 6 commits, 583 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` — 6 commits, 196 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` — 6 commits, 151 lines
- path: `packages/ai-parrot/src/parrot/sdd/config.py` — 5 commits, 85 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py` — 4 commits, 1023 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py` — 4 commits, 168 lines
- path: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` — 4 commits, 253 lines

Representative commits (newest first; file lists were not collected per commit):

- 1e211575a3 | 2026-12-26 | Jesus Lara | fix(sdd): prune delivered coder branches during feature closeout
- 4e7c196ee0 | 2026-12-23 | Jesus Lara | fix(sdd): add `parrot sdd jira` and drop bare python from the shipped SDD docs
- 2a67da1fc2 | 2026-12-23 | phenobarbital | Merge pull request #2485 (feat-FEAT-1048-sdd-coder-utility-seat)
- e016064157 | 2026-12-23 | phenobarbital | Merge pull request #2483 (feat-FEAT-1081-sdd-jira-auto-create)
- c099bf95bb | 2026-12-22 | phenobarbital | Merge pull request #2466 (feat-FEAT-1076-fixgroup-764bb104c9e3)
- 9a77a4d55d | 2026-12-21 | Jesus Lara | feat(sdd): block /sdd-done when a commit would publish a credential
- 247d5eab6a | 2026-12-20 | Jesus Lara | feat(FEAT-1064): TASK-6693 — Frozen project root and validated engine mark for the coder fallback gate
- 298a38961f | 2026-12-20 | Jesus Lara | feat(dev-loop-feature-launcher-fixes-2): TASK-6684 — Worktree commit-signing module and re-sign in push-protection disable
- 9cc544211e | 2026-12-20 | phenobarbital | Merge pull request #2441 (feat-FEAT-1054-agents-sdd-autopilot-fixes)
- 4408a62277 | 2026-12-19 | Jesus Lara | feat(FEAT-1052): TASK-6644 — finalize accepts a review recorded after the task's commit
- c0c2adcd02 | 2026-12-19 | Jesus Lara | feat(FEAT-909): TASK-6543 — Synchronize packaged sdd-spec instructions
- 2a8eafd168 | 2026-11-12 | Jesus | feat(sandbox): FEAT-881 — harden MCP config loading and variable expansion (oldest in window)

## Notes

- Reproduce: `git log --since=45.days.ago --date=short --format='%h|%ad|%an|%s' -- packages/ai-parrot/src/parrot/sdd` (263 lines) and the same with `--format= --numstat`.
- The top-churn table was cut at 45 rows; the number of distinct files touched was not captured (at least 45).
- A large share of the churn is in `_assets/` (packaged copies of commands, skills and agent definitions): the same change usually lands in 3 to 5 sibling asset files per commit.
- Whether "Jesus Lara", "Jesus" and "phenobarbital" are one person was not checked; the counts are by author name as recorded.
- The Nov 22-30 gap is what the log shows for this path; no reason was looked for.
