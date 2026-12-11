---
id: FG-001
query_id: Q030
type: git_log
intent: "Recent activity on the Roost package (hotfix landed? ongoing work?)."
executed_at: 2026-12-11T01:20:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-001 — Roost package history, last 60 days (origin/dev)

## Summary

44 commits touched `packages/ai-parrot/src/parrot/roost/` in the last 60 days, all between
2026-10-26 and 2026-11-07; nothing since (5 weeks quiet). Three themes: (1) FEAT-747
`local-inter-agent` initial build, 2026-10-26/27 (TASK-4713…4726 + review fixes); (2) authority and
budget hotfixes, 2026-10-29 (`59d1cb0c9814`, `5e3bcfe4ea4b`); (3) follow-up fix groups, 2026-11-01/07
(audit role / `expected_schema` / award attenuation, conversation id on `ask_agent`, background
WAKE_LLM / RUN_TOOL turns). `endpoint.py` is the file every post-build commit changes.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  commit: `eda917b658` (2026-11-07)
  message: "feat(fixgroup-51dc704c698c): TASK-5270 — RoostEndpoint runs WAKE_LLM / RUN_TOOL turns in tracked background tasks"
  files: `roost/endpoint.py` (+90), `tests/roost/test_endpoint_background_turns.py` (+261), `wiki/mcp/roost/carriers.md` (+18)

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `9d92c40a61` (2026-11-06)
  message: "feat(fixgroup-e6ea121738c9): TASK-5245 — Roost ask_agent carries the conversation id"

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `f385ed8814` (2026-11-02)
  message: "feat(expert-model-override-and-roost-trace): TASK-5104 — engine-committed coder deliverable"

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  commit: `633abc0566` (2026-11-01)
  message: "feat(fixgroup-5ec878d63905): TASK-5094 — Roost audit role, expected_schema, award attenuation"
  files: `roost/endpoint.py` (+72), `roost/audit.py`, `roost/performatives.py`,
    `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/swarm_toolkit.py`,
    `tests/roost/test_review_fixes_788.py` (+139)

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  commit: `572db7599c` (2026-10-29)
  message: "fix(roost): HOTFIX-59d1cb0c9814-1..3 — caller authority, fail-closed serving, grant on query"

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `5f9aefa7d7` (2026-10-29)
  message: "fix(roost): HOTFIX-5e3bcfe4ea4b-2 — make the conversation token budget enforceable"

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `22bdeed040` (2026-10-29)
  message: "fix(roost): HOTFIX-5e3bcfe4ea4b-1 — route engine-emitted failures to the local waiter"

- path: `packages/ai-parrot/src/parrot/roost/`
  commit: `8ffec9c103` (2026-10-27)
  message: "fix(local-inter-agent): review fixes — hop budget on the wire, expiry sweep, toolkit routing, g..."

- path: `packages/ai-parrot/src/parrot/roost/`
  commits: `4f90706dac` TASK-4725 (endpoint), `f1aa5b5153` TASK-4724 (squawk bridge), `75c43827c2` TASK-4723 (audit ledger),
    `1f76b614d1` TASK-4726 — all 2026-10-26, FEAT-747 `local-inter-agent`

## Notes

- Award attenuation (`633abc0566`) is the only attenuation work in the window; no commit mentions
  per-turn or per-user attenuation of a plain `send`/`query`.
- No commit in the window touches a bot class to mount an endpoint; the only non-roost source files
  touched are `swarm_toolkit.py` (Matrix crew) and `tools/agent.py` (see FG-004).
- [cross-lane: type=read, intent=confirm in endpoint.py what "grant on query" (572db7599c) and "award attenuation" (633abc0566) enforce today]
