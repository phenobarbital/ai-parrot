---
id: FG-004
query_id: Q033
type: git_log
intent: "Was the roost-endpoint-authority-and-budgets hotfix merged (commits mentioning 59d1cb0c9814 on origin/dev and origin/main)."
executed_at: 2026-12-11T01:21:00Z
duration_ms: 700
parent_id: null
depth: 0
---

# FG-004 — Roost authority hotfix 59d1cb0c9814 landed on dev and main

## Summary

Yes. PR #1867 ("fix(roost): BRIEF-59d1cb0c9814 — caller authority, fail-closed serving, grant on
query") merged into `dev` on 2026-10-29 (merge `9cc2c549ee`), and the same five commits are reachable
from `origin/main`. The code commit `572db7599c` changed `roost/endpoint.py` (+100) with tests. A
follow-up, PR #1905 (FEAT-786, merged 2026-11-01), made the two existing Roost *callers* —
`tools/agent.py` and the Matrix `swarm_toolkit.py` — bind the call's `PermissionContext` and catch
`GrantDenied`. The sibling budget hotfix `5e3bcfe4ea4b` merged as PR #1868 the same day.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  commit: `572db7599c` (2026-10-29)
  message: "fix(roost): HOTFIX-59d1cb0c9814-1..3 — caller authority, fail-closed serving, grant on query"
  files: `roost/endpoint.py` (+100/-9), `tests/roost/test_endpoint.py` (+117),
    `tests/roost/test_salary_flow_end_to_end.py` (+5), `tests/roost/test_toolkit.py` (+37)

- commit: `9cc2c549ee` (2026-10-29) — "Merge pull request #1867 from phenobarbital/fix-59d1cb0c9814-roost-endpoint-authority-and-budgets"
  on: `origin/dev` and `origin/main`
  pr: #1867, base `dev`, state MERGED, mergedAt 2026-10-29T21:58:57Z

- commits: `5243a2642d` (sdd: complete HOTFIX-59d1cb0c9814-1..3), `5f95261d35` (un-fold issue:5e3bcfe4ea4b from the brief),
  `d88e07d3da` (add brief) — 2026-10-29, on `origin/dev` and `origin/main`

- path: `packages/ai-parrot/src/parrot/tools/agent.py`
  commit: `ab43461c98` (2026-11-01)
  message: "feat(fixgroup-0a1d456b8ed9): TASK-5083 — Roost callers bind the call's PermissionContext and catch GrantDenied"
  files: `packages/ai-parrot/src/parrot/tools/agent.py`,
    `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/swarm_toolkit.py`,
    `packages/ai-parrot/tests/roost/test_agent_tool_roost.py`,
    `packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py`
  pr: #1905 (merge `f7394517ce`), base `dev`, MERGED 2026-10-31T23:52:32Z

- pr: #1868 — "fix(roost-runtime-budget-enforcement): 5e3bcfe4ea4b — route emitted failures locally, make token budget enforceable",
  base `dev`, MERGED 2026-10-29T22:06:59Z

## Notes

- Bearing on the source's gaps: "fail-closed serving" + "grant on query" (gap 4, receiver side) shipped
  six weeks ago; whether the serving turn *republishes* the caller identity for the receiving bot's
  own policies is a code question, not answerable from history.
- FEAT-786 shows the pattern a new Roost caller must follow: bind the call's `PermissionContext`
  before sending and handle `GrantDenied`. A Roost factory in `OntologyAgent` would be the third caller.
- [cross-lane: type=read, intent=read tools/agent.py Roost path (ab43461c98) as the template for binding PermissionContext and catching GrantDenied]
- [cross-lane: type=read, intent=verify in endpoint.py serving path whether the inbound authority is set on the receiver's ContextVar before the bot turn]
