---
id: F013
query_id: "Q016-followup (cross-lane from F006/FG-002)"
type: wiki_page
intent: "Is there a non-agent / service-account Jira client in parrot_tools (jira_cli.py, jira_config.py) usable from a CLI?"
executed_at: 2026-12-07T20:52:00Z
duration_ms: 3000
parent_id: F006
depth: 1
merged_from: []
---

# F013 — `parrot_tools/jira_cli.py` is the OAuth-broker login CLI (`parrot connect jira`); no service-account write client exists outside JiraToolkit

## Summary

`wikitoolkit symbols outline` of `parrot_tools/jira_cli.py` shows a click group (`cli`, "Jira toolkit utilities") whose
commands are `auth` (deprecated alias of `parrot connect jira`, FEAT-774), `status`, `logout` and `sync_kb` (generate a
Jira knowledge-base YAML). Its REST helper `_jira_get` does GET only, with a **broker-resolved bearer token**
(`_load_fresh_token`, `_require_login` → a per-user OAuth 3LO login record), over a short-lived `aiohttp` session.
`parrot_tools/jira_config.py` holds only `JiraToolkitConfig` (operator config rendered by Agent Studio). So the repo offers
two auth routes a ledger→Jira command could take: the per-user OAuth connection made with `parrot connect jira`
(the developer acts as themselves), or the env/navconfig basic/token credentials JiraToolkit and JiraInterface read
(service account). Neither module adds a write client beyond JiraToolkit.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/jira_cli.py`
  lines: 58-64
  symbol: `_jira_get`
  excerpt: |
    def _jira_get(session: aiohttp.ClientSession, token: JiraTokenSet, path: str) -> Any:
        """GET a Jira REST path with the broker-resolved bearer token."""

- path: `packages/ai-parrot-tools/src/parrot_tools/jira_cli.py`
  lines: 101-126
  symbol: `_load_fresh_token`
  excerpt: |
    """Resolve a cached or remote Jira access token without a local refresh token."""

- path: `packages/ai-parrot-tools/src/parrot_tools/jira_cli.py`
  lines: 145-174
  symbol: `auth`
  excerpt: |
    """Deprecated alias of `parrot connect jira` (FEAT-774)."""

- path: `packages/ai-parrot-tools/src/parrot_tools/jira_config.py`
  lines: 12-29
  symbol: `JiraToolkitConfig`
  excerpt: |
    """Operator-facing Jira toolkit configuration rendered by Agent Studio."""

## Notes

- Auth route (per-user OAuth vs service account) is a user decision, not a research one — it decides whose name appears
  as reporter on ~hundreds of auto-created tickets (see F014 for volume).
