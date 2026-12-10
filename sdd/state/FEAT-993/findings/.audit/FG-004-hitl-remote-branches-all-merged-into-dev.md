---
id: FG-004
query_id: Q033
type: git_log
intent: "Unmerged remote branches touching HITL Teams cards (in-flight work that could collide)"
executed_at: 2026-12-08T16:54:57Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-004 — The three HITL remote branches are all merged; no in-flight card work

## Summary

All three candidate branches are ancestors of `origin/dev` (`git merge-base --is-ancestor` true, 0 commits ahead), so none carries unmerged work and `git diff --stat origin/dev...<branch>` over the HITL/Teams paths is empty for each. They are stale leftovers: two from June 2026 and the FEAT-940 Q17 fix from 2026-12-03. No remote branch in this set collides with a card-update change.

## Citations

- branch: `origin/claude/agents-hitl-teams-approval-cyvoM`
  ahead/behind vs origin/dev: 0 ahead / 24312 behind · merged: yes
  tip: `67b2ea5687` · 2026-06-01 · Jesus
  message: "fix(hitl): resolve escalate-button, LLM-provider and suspend-without-channel bugs"
  unmerged HITL/Teams files: none
- branch: `origin/claude/hitl-escalation-notifications-n0g1q1`
  ahead/behind vs origin/dev: 0 ahead / 23478 behind · merged: yes
  tip: `49f1101241` · 2026-06-13 · Claude
  message: "feat(hitl): multi-tier escalation user notifications + async-notify channels"
  unmerged HITL/Teams files: none
- branch: `origin/fix-hitl-q17-expense-tier3-user-message`
  ahead/behind vs origin/dev: 0 ahead / 1502 behind · merged: yes
  tip: `2986a7d079` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-interaction-actions-callbacks): expense tier 3 sets its own requester message (FEAT-940 Q17)"
  unmerged HITL/Teams files: none

## Notes

- Checked against the `origin/dev` ref as fetched by the parent at session start (tip `3c6de9d7d9`); this lane did not fetch.
- Not covered here: open PRs or forks by the issue commenter (jelitox), who offered to open a PR on `dev` — the parent's earlier `gh pr list` search found none.
- `origin/feat-FEAT-940-hitl-interaction-actions-callbacks` and `origin/feat-FEAT-951-hitl-audit` were already reported merged by the parent's `branch -r --merged origin/dev` check.
