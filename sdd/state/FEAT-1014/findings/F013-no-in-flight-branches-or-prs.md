---
id: F013
query_id: Q033
type: git_log
intent: "Unmerged branches or open PRs already touching the reviewer or the toolkit (avoid duplicating live work)."
executed_at: 2026-12-11T18:59:00Z
duration_ms: 1500
parent_id: null
depth: 0
merged_from: [FG-004]
---

# F013 — No in-flight branch or open PR touches the reviewer or the toolkit

## Summary

`git log --remotes --not origin/dev --since=30.days.ago -- github_reviewer.py gittoolkit.py` returned no commits: no remote branch carries unmerged work on either file from the last 30 days (as of the local remote-tracking refs; `origin/dev` was fetched at session start, other remotes were not re-fetched). `gh pr list --state open --search "reviewer OR gittoolkit"` returned an empty list. A multi-repo change has no live work to collide with.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  symbol: `(unmerged work)`
  commits: none (0 commits on `--remotes --not origin/dev` in the last 30 days)

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  symbol: `(unmerged work)`
  commits: none (0 commits on `--remotes --not origin/dev` in the last 30 days)

## Notes

- Open PRs matching "reviewer OR gittoolkit": `[]`.
- Remote-tracking refs other than `origin/dev` may be stale; a branch pushed by another session since the last full fetch would not show here.
- Local-only worktree branches were not inspected (not part of `--remotes`).
