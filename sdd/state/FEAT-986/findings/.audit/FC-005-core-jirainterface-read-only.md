---
id: FC-005
query_id: Q013
type: grep
intent: "Any existing Jira reference inside the wiki/ledger code."
executed_at: 2026-12-07T20:28:00Z
duration_ms: 1800
parent_id: null
depth: 0
---

# FC-005 — Core already has an LLM-free Jira client (`parrot.interfaces.jira.JiraInterface`) — but it is read-only

## Summary

`grep -i jira` in `parrot/knowledge/wiki/` finds no ledger code, but finds the **FEAT-454 Jira→wiki pull sweep**:
`wiki/jira_sync.py` + `wikitoolkit ingest-jira` (cli.py:6536). It uses the core client
`parrot.interfaces.jira.JiraInterface` (`packages/ai-parrot/src/parrot/interfaces/jira/client.py`, 1049 lines),
wraps the sync python `jira` library (`_import_jira()` → `from jira import JIRA`) with `asyncio.to_thread`, and reads
credentials from navconfig/env: `JIRA_INSTANCE`, `JIRA_AUTH_TYPE` (basic_auth/token_auth/oauth/oauth2_3lo),
`JIRA_USERNAME`, `JIRA_PASSWORD`/`JIRA_API_TOKEN`, `JIRA_SECRET_TOKEN`, `JIRA_OAUTH_*`, `JIRA_SITE_URL`. Its public
API is **read-only**: `get_issue, search_issues, approximate_issue_count, get_changelog, get_projects,
get_remote_links, list_projects, fetch_issue_object, fetch_issues, verify_auth, myself` — **no create / update /
transition**. The `ingest-jira` command imports it lazily ("`wikitoolkit --help` must never pay for `jira`") and
maps `JiraAuthError`/`JiraDependencyError` to click errors; scope defaults to `JIRA_WIKI_JQL` or
`project = <JIRA_DEFAULT_PROJECT>`. `jira_sync.py` persists a sync watermark at `<issues-dir>/.parrot/jira_sync.json`
(`JiraSyncState`) — precedent for a local sync-state file.

## Citations

- path: `packages/ai-parrot/src/parrot/interfaces/jira/client.py`
  lines: 54-65, 102, 175-191
  symbol: `JiraInterface`, `_import_jira`
  excerpt: |
    def _import_jira(): ... from jira import JIRA
    class JiraInterface:
        self.server_url = server_url or _cfg("JIRA_INSTANCE") or ""
        self.username = username or _cfg("JIRA_USERNAME")
        self.password = password or _cfg("JIRA_PASSWORD") or _cfg("JIRA_API_TOKEN")
        self.token = token or _cfg("JIRA_SECRET_TOKEN")

- path: `packages/ai-parrot/src/parrot/interfaces/jira/client.py`
  lines: 354-386, 551-577, 579-629
  symbol: `JiraInterface._ensure_client`, `JiraInterface.get_issue`, `JiraInterface.search_issues`
  excerpt: |
    async def _ensure_client(self) -> Any: ... self._client = await asyncio.to_thread(self._build_client)
    async def get_issue(self, key: str, *, fields=None, expand=None) -> dict[str, Any]:
    async def search_issues(...)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 6536-6545, 6660-6668
  symbol: `ingest_jira`
  excerpt: |
    @wiki.command(name="ingest-jira")
    # Lazy imports: `wikitoolkit --help` must never pay for `jira`
    from parrot.interfaces.jira import JiraAuthError, JiraDependencyError, JiraInterface
    from parrot.knowledge.wiki.jira_sync import (..., sweep_jira_issues)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 6682-6698
  symbol: `ingest_jira`
  excerpt: |
    env_jql = _env_setting("JIRA_WIKI_JQL") ... default_project = _env_setting("JIRA_DEFAULT_PROJECT")
    raise click.ClickException("No JQL scope resolved. Provide --jql, or --project, or set JIRA_WIKI_JQL (or JIRA_DEFAULT_PROJECT)")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/jira_sync.py`
  lines: 1-5, 59, 97-112
  symbol: `JiraSyncState`, `_SYNC_STATE_FILENAME`
  excerpt: |
    """Jira sweep: scope/watermark resolution, render, write, orphans (FEAT-454, M4)."""
    _SYNC_STATE_FILENAME = "jira_sync.json"
    class JiraSyncState(BaseModel): """Persisted at ``<issues-dir>/.parrot/jira_sync.json``."""

## Notes

- Answers Q018 (Jira credential env vars) without a separate grep: the same `JIRA_*` keys serve JiraInterface,
  JiraToolkit (FC-006) and /sdd-tojira's curl path (FC-007).
- Extending JiraInterface with `create_issue` / `transition_to` methods keeps the dependency inside core; reusing
  JiraToolkit instead would make core `wikitoolkit` import the `ai-parrot-tools` distribution (FC-006).
