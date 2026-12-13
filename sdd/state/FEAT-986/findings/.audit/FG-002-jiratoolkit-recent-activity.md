---
id: FG-002
query_id: Q022
type: git_log
intent: "Recent JiraToolkit activity (API stability)."
executed_at: 2026-12-07T20:22:00Z
duration_ms: 300
parent_id: null
depth: 0
---

# FG-002 — JiraToolkit: auth reworked recently, API otherwise stable

## Summary

`packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py` had 11 commits in 60 days, the last on 2026-11-01. The themes were delegated or per-principal auth (OAuth connections, MS Teams, a local MCP for the connections CLI), issue links built from the site URL rather than the API gateway, and the jiratoolkit-upgrades wave (2026-10-16/17, which added a KB fast-path for issue-type validation to `create_issue`). The directory also has sibling modules `jira_cli.py`, `jira_config.py` and `jira_kb.py`. Nothing has touched the toolkit in the last 5 weeks, so its create/transition surface is a reasonably stable dependency, but the client is now **context-scoped per principal** (953b02ab24). A CLI-side sync would have to build a service-account client, not reuse a per-user context.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  symbol: `JiraToolkit`
  excerpt: |
    953b02ab24 2026-10-31 fix(delegated-auth-connections): JiraToolkit per-principal client isolation (context-scoped client, call-local read interface)
      jiratoolkit.py | 52 +++ ; tests/unit/test_jiratoolkit_oauth.py | 47 +++
    1251029234 2026-10-28 fix(jira): build issue links from the site URL, not the API gateway
    6bc8b3779e 2026-10-17 fix(jiratoolkit-upgrades): KB fast-path in create_issue issue-type validation (AC7)
    ab111eb4b1 / deb2f3a61a 2026-10-16 feat(jiratoolkit-upgrades): TASK-4420/4421
    9570124757 2026-11-01 feat(connections-msteams): TASK-5062
    69489e56f3 2026-10-31 feat(connections-cli-local-mcp): TASK-4980
- path: `packages/ai-parrot-tools/src/parrot_tools/jira_cli.py`
  excerpt: "sibling module (ls) — possibly an existing CLI-oriented Jira client"
- path: `packages/ai-parrot-tools/src/parrot_tools/jira_config.py`
  excerpt: "sibling module (ls) — Jira configuration"
- path: `docs/auth/jira-credential-ownership.md`
  excerpt: |
    f34ad250f8 2026-10-23 docs(services-vault-token-sync-tech-debt): TASK-4672 — write the Jira credential ownership down
    "the owner table, what a reader must call (decrypt_credential is synchronous) and the G4 warning
     against putting a Postgres read on the per-call tool path ..."

## Notes

- Living in `parrot.knowledge.wiki` (core ai-parrot), the ledger cannot import from `parrot_tools` (a satellite) without a cross-package dependency. An optional or lazy import, or a small dedicated aiohttp Jira client, is a design decision for the proposal.
- [cross-lane: type=read, intent=read jira_cli.py + jira_config.py — is there a service-account / env-var Jira client (JIRA_INSTANCE/JIRA_USERNAME/JIRA_API_TOKEN) usable outside an agent context?]
- [cross-lane: type=read, intent=read docs/auth/jira-credential-ownership.md for which credential store a non-interactive CLI sync must use]
