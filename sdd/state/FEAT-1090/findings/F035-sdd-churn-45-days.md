---
id: F035
query_id: Q070
type: git_log
intent: "Churn in parrot/sdd (how fast the surface grows; who else is editing)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 2498
parent_id: null
depth: 0
lane_ids: [FG-001]
---

# F035 — Churn in parrot/sdd over the last 45 days

## Summary

263 commits reachable from `dev` touched `packages/ai-parrot/src/parrot/sdd` between 2026-11-12 and 2026-12-26 (43 of them merge commits). Non-merge commits account for 451 file-changes, +12,973 / -1,952 lines; 24 files were added in the window, and the tree now holds 177 tracked files (`packages/ai-parrot/tests/sdd` holds 83). Commit author names: Jesus Lara 200, phenobarbital 25 (PR merges), Arturo Martinez 17, Jesus 12, Juan2coder 8, github-actions[bot] 1. Commits by date bucket: Nov 12-14: 37, Nov 15-21: 50, Nov 22-30: 0, Dec 1-7: 17, Dec 8-14: 47, Dec 15-21: 84, Dec 22-26: 28. About 40 distinct FEAT ids / feature slugs appear in the subjects (FEAT-881 ... FEAT-1085).

## Citations



## Notes

- Reproduce: `git log --since=45.days.ago --date=short --format='%h|%ad|%an|%s' -- packages/ai-parrot/src/parrot/sdd` (263 lines) and the same with `--format= --numstat`.
- The top-churn table was cut at 45 rows; the number of distinct files touched was not captured (at least 45).
- A large share of the churn is in `_assets/` (packaged copies of commands, skills and agent definitions): the same change usually lands in 3 to 5 sibling asset files per commit.
- Whether "Jesus Lara", "Jesus" and "phenobarbital" are one person was not checked; the counts are by author name as recorded.
- The Nov 22-30 gap is what the log shows for this path; no reason was looked for.
