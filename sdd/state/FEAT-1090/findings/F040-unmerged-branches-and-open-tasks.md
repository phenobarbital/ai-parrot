---
id: F040
query_id: Q075
type: git_log
intent: "Remote feature branches with unmerged commits that touch parrot/sdd or its tests."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 3428
parent_id: null
depth: 0
lane_ids: [FG-006]
---

# F040 — Unmerged remote branches and open tasks that touch the SDD paths

## Summary

Of 154 remote-tracking refs not merged into `origin/dev`, exactly one carries unmerged commits on the watched paths: `origin/fix/feat-633-portable-gates` (tip 201a91c5ca, last commit 2026-10-30; 29 non-merge commits dated 2026-10-26 to 2026-10-30; its three-dot diff against `origin/dev` is 135 files, +37,258, all insertions, under `packages/ai-parrot/src/parrot/sdd` and `packages/ai-parrot/tests/sdd`). No unmerged remote branch has commits on those paths newer than 2026-10-30. In the per-spec indexes, 10 features have `completed_at: null` with pending or in-progress tasks; one of them, FEAT-1031 `ledger-issue-closure-reliability` (created 2026-12-15, 10 tasks all pending), has 8 task files that name files under `packages/ai-parrot/src/parrot/sdd`, `packages/ai-parrot/tests/sdd` or `feature_launcher.py`. One further pending task (TASK-5223, FEAT-815) mentions the paths once.

## Citations



## Notes

- The branch looks like the pre-squash source of FEAT-633: the FEAT-633 installer landed on `dev` as a single commit 3850087e56 on 2026-11-02 with "(#1823)" in the subject, three days after the branch tip, and the branch diff is insertions only. This is an inference from dates and shape; the content was not compared with `dev`.
- Method: `git log --source --remotes=origin --not origin/dev --no-merges -- <paths>` (29 commits), then `git for-each-ref --no-merged origin/dev --contains <newest>` and `--contains <oldest>`, both returning only this ref. The per-ref `diff --stat` named in the plan was run for this one ref only.
- Limits: remote-tracking refs are as of the last local fetch (no fetch was run); local-only branches, worktrees under `.parrot/worktrees/` and unpushed worker commits were not inspected, so work in progress that has never been pushed is invisible here. FEAT-1031 has no remote branch with commits on these paths, consistent with its tasks all being pending.
- `sdd/tasks/active/TASK-4701-semantic-rust-proposal.md` also matches the pattern (5 mentions) but its id is not in any open index returned by the scan.
- The task-file match is textual (a path named anywhere in the file, including contract and validation sections), not a list of files each task will modify.
- [cross-lane: type=read, intent=read sdd/specs/ledger-issue-closure-reliability.spec.md scope to see which files under parrot/sdd FEAT-1031 creates or modifies]
