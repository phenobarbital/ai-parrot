---
id: F008
query_id: Q030
type: git_log
intent: "Recent activity on the Roost package (hotfix landed? ongoing work?)."
executed_at: 2026-12-11T01:20:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-001, FG-004]
---

# F008 — Roost package history, last 60 days (origin/dev)

## Summary

44 commits touched `packages/ai-parrot/src/parrot/roost/` in the last 60 days, all between
2026-10-26 and 2026-11-07; nothing since (5 weeks quiet). Three themes: (1) FEAT-747
`local-inter-agent` initial build, 2026-10-26/27 (TASK-4713…4726 + review fixes); (2) authority and
budget hotfixes, 2026-10-29 (`59d1cb0c9814`, `5e3bcfe4ea4b`); (3) follow-up fix groups, 2026-11-01/07
(audit role / `expected_schema` / award attenuation, conversation id on `ask_agent`, background
WAKE_LLM / RUN_TOOL turns). `endpoint.py` is the file every post-build commit changes.

Yes. PR #1867 ("fix(roost): BRIEF-59d1cb0c9814 — caller authority, fail-closed serving, grant on
query") merged into `dev` on 2026-10-29 (merge `9cc2c549ee`), and the same five commits are reachable
from `origin/main`. The code commit `572db7599c` changed `roost/endpoint.py` (+100) with tests. A
follow-up, PR #1905 (FEAT-786, merged 2026-11-01), made the two existing Roost *callers* —
`tools/agent.py` and the Matrix `swarm_toolkit.py` — bind the call's `PermissionContext` and catch
`GrantDenied`. The sibling budget hotfix `5e3bcfe4ea4b` merged as PR #1868 the same day.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  commit: `eda917b658` (2026-11-07)
  message: "feat(fixgroup-51dc704c698c): TASK-5270 — RoostEndpoint runs WAKE_LLM / RUN_TOOL turns in tracked background tasks"
  files: `roost/endpoint.py` (+90), `tests/roost/test_endpoint_background_turns.py` (+261), `wiki/mcp/roost/carriers.md` (+18)

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `9d92c40a61` (2026-11-06)
  message: "feat(fixgroup-e6ea121738c9): TASK-5245 — Roost ask_agent carries the conversation id"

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

- Award attenuation (`633abc0566`) is the only attenuation work in the window; no commit mentions
  per-turn or per-user attenuation of a plain `send`/`query`.
- No commit in the window touches a bot class to mount an endpoint; the only non-roost source files
  touched are `swarm_toolkit.py` (Matrix crew) and `tools/agent.py` (see FG-004).
- [cross-lane: type=read, intent=confirm in endpoint.py what "grant on query" (572db7599c) and "award attenuation" (633abc0566) enforce today]
- Bearing on the source's gaps: "fail-closed serving" + "grant on query" (gap 4, receiver side) shipped
  six weeks ago; whether the serving turn *republishes* the caller identity for the receiving bot's
  own policies is a code question, not answerable from history.
- FEAT-786 shows the pattern a new Roost caller must follow: bind the call's `PermissionContext`
  before sending and handle `GrantDenied`. A Roost factory in `OntologyAgent` would be the third caller.
- [cross-lane: type=read, intent=read tools/agent.py Roost path (ab43461c98) as the template for binding PermissionContext and catching GrantDenied]
- [cross-lane: type=read, intent=verify in endpoint.py serving path whether the inbound authority is set on the receiver's ContextVar before the bot turn]
