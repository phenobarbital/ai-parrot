---
id: F012
query_id: Q004
type: wiki_page
intent: "Read the Roost endpoint authority brief: what the hotfix fixed on the outbound and the serving side (gaps 2 and 4)."
executed_at: 2026-12-11T01:24:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-003]
---

# F012 — Brief 59d1cb0c9814: caller authority on the wire, serving-side fail-closed, grant on query()

## Summary

Covers plan Q004 and Q005 (wiki pages `file:sdd/briefs/roost-endpoint-authority-and-budgets.brief.md`, score
0.00–0.15 on the orientation query but exact id, and
`file:sdd/briefs/roost-endpoint-authority-and-budgets/tasks/HOTFIX-59d1cb0c9814-2-serving-side-fail-closed.md`).
The brief (created 2026-10-29, base `dev`, ledger `issue:59d1cb0c9814`, vulnerability/critical) records that at
that date **no Roost code set `permission_context` / `auth_token` on outbound messages**, the serving side ran
tools with `permission_context=None` (PBAC *passes* on `None`), `query(receiver=...)` had no grant check, and the
served tool name came from the wire. Its tasks: HOTFIX-1 stamps the caller `PermissionContext` on every outbound
message; HOTFIX-2 fails closed without authority and pins the served tool to an advertised capability; HOTFIX-3
adds the grant check on `query()`. The wiki copies of the task files say `Status: pending`, but the current
endpoint page lists `RoostEndpoint._caller_authority` and `RoostEndpoint._advertised_tool`, so at least tasks 1-2
appear to have landed (to confirm in the codebase/git lanes). The serving side described is **deterministic tool
execution** (`ToolManager.execute_tool`), not an LLM turn of the receiving bot.

## Citations

- path: `sdd/briefs/roost-endpoint-authority-and-budgets.brief.md`
  lines: 1-25
  symbol: brief frontmatter / scope
  wiki_page_id: `file:sdd/briefs/roost-endpoint-authority-and-budgets.brief.md`
  excerpt: |
    key: 59d1cb0c9814
    base_branch: dev
    ledger_issue: issue:59d1cb0c9814
    created: "2026-10-29"
    "Roost endpoint does not propagate the caller PermissionContext and does not
    enforce the grant on explicit-receiver paths (AC-12/13/35)"

- path: `sdd/briefs/roost-endpoint-authority-and-budgets.brief.md`
  lines: 60-90
  symbol: Root cause 1 — no authority on the wire
  excerpt: |
    `RoostMessage` carries `permission_context` and `auth_token` fields (`messages.py:75-76`), and the
    serving side already reads them: `_run_tool` passes `squawk_bridge.resolve_authority(msg)` into
    `ToolManager.execute_tool` (`endpoint.py:180`). But no code path in `roost/` ever *sets* either field
    on an outbound message [...]
    # packages/ai-parrot/src/parrot/bots/guardrails/builtin/pbac.py:250-254
    if permission_context is None:
        return GuardrailResult(action=GuardrailAction.PASS)

- path: `sdd/briefs/roost-endpoint-authority-and-budgets.brief.md`
  lines: 92-110
  symbol: Root causes 2 and 3
  excerpt: |
    `request(receiver=...)` now checks it (`endpoint.py:318`), but `query(receiver=...)` (`endpoint.py:372`)
    performs no grant check at all, and `RoostToolkit.send(performative="query", receiver=…)`
    (`toolkit.py:39`) routes a model-chosen receiver straight into it.
    `_run_tool` reads `content.get("tool")` (`endpoint.py:175`) and never checks the result against
    `self.config.capabilities`

- path: `sdd/briefs/roost-endpoint-authority-and-budgets/tasks/HOTFIX-59d1cb0c9814-2-serving-side-fail-closed.md`
  lines: 1-60
  symbol: HOTFIX-2 scope
  wiki_page_id: `file:sdd/briefs/roost-endpoint-authority-and-budgets/tasks/HOTFIX-59d1cb0c9814-2-serving-side-fail-closed.md`
  excerpt: |
    In `_run_tool`, resolve authority once via `squawk_bridge.resolve_authority(msg)`; when it is `None`,
    send `msg.reply(Performative.FAILURE, failure=FailureInfo(code=FailureCode.POLICY, …))` and return
    without calling `execute_tool`.
    Derive the served tool from `msg.capability_filter` only (Decision 3): stop reading `content["tool"]`.
    An endpoint with `config is None` or empty `capabilities` therefore serves nothing (Assumption A3).
    **NOT in scope**: [...] Minting or verifying `auth_token`.

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: null
  symbol: `RoostEndpoint._caller_authority`, `RoostEndpoint._advertised_tool`, `RoostEndpoint._run_tool`, `RoostEndpoint._spawn_turn`, `RoostEndpoint.effective_grant`, `RoostEndpoint.query`, `RoostEndpoint.request`, `RoostEndpoint.find_and_mount`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint._caller_authority` (score=1.00, "Return the caller authority to stamp on an outbound message."); symbol list from `wikitoolkit related file:packages/ai-parrot/src/parrot/roost/endpoint.py`
  excerpt: |
    RoostEndpoint._caller_authority — Return the caller authority to stamp on an outbound message.
    RoostEndpoint._run_tool — Run a deterministic serving tool through the manager's policy guard.
    RoostEndpoint.find_and_mount — Find granted capabilities and mount them when the optional satellite is available.

## Notes

- Relevance to the source's gap 4 ("does B's turn republish the identity in its ContextVar?"): the brief only
  covers the `RUN_TOOL` branch, where authority is passed explicitly as `execute_tool(permission_context=...)`.
  The `WAKE_LLM` branch (an addressed `query` waking the receiver's LLM — see FW-005) is not in the brief; whether
  the wake callback receives/rebinds `msg.permission_context` is unanswered here.
- Line numbers quoted inside the brief (`endpoint.py:175`, `:318`, `:372`) date from 2026-10-29 and are stale by
  construction; do not reuse them as current citations.
- The sibling lane `issue:5e3bcfe4ea4b` (hop limit / token budget / deadline) was briefed separately.
- [cross-lane: type=git_log, intent=confirm HOTFIX-59d1cb0c9814-1..3 merged to origin/dev (plan Q033)]
- [cross-lane: type=read, intent=in endpoint.py read _caller_authority, _run_tool, _spawn_turn and the WAKE_LLM path: is msg.permission_context bound into the ambient ContextVar before wake(...) runs (plan Q016)]
- [cross-lane: type=grep, intent=does query(receiver=...) now call the grant check (HOTFIX-3) — look for effective_grant / GrantPolicy use inside RoostEndpoint.query]
