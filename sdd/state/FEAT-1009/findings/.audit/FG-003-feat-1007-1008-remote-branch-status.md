---
id: FG-003
query_id: Q032
type: git_log
intent: "Is FEAT-1007 being implemented on a remote feature branch right now (dev index hides feature-branch progress)."
executed_at: 2026-12-11T01:21:00Z
duration_ms: 2500
parent_id: null
depth: 0
---

# FG-003 — FEAT-1007 / FEAT-1008 implementation status on origin

## Summary

FEAT-1007 has a remote branch but **no implementation commits**: `feat-FEAT-1007-declarative-ontology-agent`
points at `96a593c96d`, the "add 15 tasks" commit, which is an ancestor of `origin/dev`
(`git rev-list --count origin/dev..96a593c96d` = 0). FEAT-1008 has no remote branch. No PR, open or
closed, mentions FEAT-1007 or FEAT-1008. Both features are spec + tasks only; any proposal built on
`OntologyAgent`'s guarded-tool turn depends on code that does not exist yet.

## Citations

- ref: `refs/heads/feat-FEAT-1007-declarative-ontology-agent` → `96a593c96dc15c808489c948b7db0877a1992bc2`
  commit: `96a593c96d` (2026-12-10) — "sdd: add 15 tasks for FEAT-1007 — declarative-ontology-agent"
  check: `git merge-base --is-ancestor 96a593c96d origin/dev` → true; 0 commits ahead of origin/dev
- ref: `feat-FEAT-1008*` — no match in `git ls-remote --heads origin`
- ref: `refs/heads/fix-59d1cb0c9814-roost-endpoint-authority-and-budgets` → `5243a2642d05804b94de22cd8beff17b0daee7dc`
  (merged, branch not deleted — see FG-004)
- gh: `gh pr list --state all --search 'FEAT-1007 OR FEAT-1008 OR 59d1cb0c9814'` → 3 PRs, all Roost
  (#1867, #1868, #1905), none for FEAT-1007 / FEAT-1008

## Notes

- Checked from the local remote-tracking state and one `ls-remote`; a local, unpushed worktree for
  FEAT-1007 was not checked (out of this lane's scope).
- [cross-lane: type=grep, intent=confirm no `class OntologyToolBuilder` / `class ToolGrant` exists on dev (plan Q021)]
