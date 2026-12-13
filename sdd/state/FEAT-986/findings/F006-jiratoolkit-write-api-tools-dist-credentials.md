---
id: F006
query_id: "Q016, Q006, Q006, Q022"
type: git_log + grep + wiki_page + wiki_query
intent: "JiraToolkit methods: create issue, subtask, transition, search by label/JQL."
executed_at: 2026-12-07T20:30:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-006, FW-007, FW-008, FG-002]
---

# F006 — JiraToolkit (ai-parrot-tools) has the full write API; cross-distribution import; credential env names; recent auth rework

## Summary

**[FC-006]** `parrot_tools/jiratoolkit.py` (4736 lines, `class JiraToolkit(AbstractToolkit)`) has every write needed:
`jira_create_issue(project, summary, issuetype, description, labels, parent, fields, template, ...)` (parent key
for sub-tasks / stories under epics; falls back to `JIRA_DEFAULT_*`), `jira_transition_issue(issue, transition)`,
`jira_transition_to(issue, target_status, ...)` which walks every intermediate step of a multi-stage workflow using
`JIRA_WORKFLOW_PATH` / `JIRA_WORKFLOW_PATH_<PROJECT>`, `jira_get_transitions`, `jira_update_issue`,
`jira_add_comment`, `jira_search_issues`, `jira_create_issue_link`. Methods are plain `async def` (callable without
an LLM); the constructor reads the same navconfig/env keys and accepts `verify_credentials`, `default_project`,
`workflow_paths`. It lives in the **ai-parrot-tools** distribution; core wiki modules reference `parrot_tools`
only via lazy imports (e.g. `mcp_server.py:436` `from parrot_tools.wiki.glossary import ...`), so a hard import
from the core `wikitoolkit ledger` CLI would add a cross-distribution dependency.

**[FW-007]** `parrot_tools/jiratoolkit.py::JiraToolkit` (L775-4705, `AbstractToolkit` over pycontribs/jira) offers everything a
sync needs: `jira_create_issue(project, summary, issuetype, description, labels, components, parent, fields, ...)`
(L2690-2877, falls back to `JIRA_DEFAULT_*`), `jira_search_issues` (JQL, L3720-3938), `jira_add_comment` (L3028-3099),
`jira_get_transitions` (L3013-3024), `jira_transition_issue` (L1852-1994) and `jira_transition_to(issue, target_status,
fields, assignee, resolution)` (L2371-2459), which walks a declared workflow path (`JIRA_WORKFLOW_PATH` /
`JIRA_WORKFLOW_PATH_<PROJECT>`) hop by hop because Jira only exposes transitions from the current status. Auth modes:
basic_auth, token_auth, oauth; config precedence kwargs > navconfig > env. It lives in the **ai-parrot-tools**
distribution, while the ledger lives in core **ai-parrot** (`parrot.knowledge.wiki`).
Wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit` and per-method symbol pages;
tests `file:packages/ai-parrot/tests/test_jira_transition_to.py` (score 0.98).

**[FW-008]** JiraToolkit's recognized keys are `JIRA_SERVER_URL, JIRA_AUTH_TYPE, JIRA_USERNAME, JIRA_PASSWORD, JIRA_TOKEN, ...`
(navconfig then env). The /sdd-tojira (and /sdd-fromjira, /sdd-proposal Phase 0) curl fallback reads `JIRA_INSTANCE`,
`JIRA_USERNAME`, `JIRA_API_TOKEN`. A CLI command that reuses JiraToolkit inherits the first convention; one that copies
the /sdd-tojira curl recipe inherits the second. The spec must pick one (or map both) and document it.
Wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit`, `file:.agent/workflows/sdd-tojira.md`.

**[FG-002]** `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py` had 11 commits in 60 days, the last on 2026-11-01. The themes were delegated or per-principal auth (OAuth connections, MS Teams, a local MCP for the connections CLI), issue links built from the site URL rather than the API gateway, and the jiratoolkit-upgrades wave (2026-10-16/17, which added a KB fast-path for issue-type validation to `create_issue`). The directory also has sibling modules `jira_cli.py`, `jira_config.py` and `jira_kb.py`. Nothing has touched the toolkit in the last 5 weeks, so its create/transition surface is a reasonably stable dependency, but the client is now **context-scoped per principal** (953b02ab24). A CLI-side sync would have to build a service-account client, not reuse a per-user context.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 775, 878-897
  symbol: `JiraToolkit.__init__`
  excerpt: |
    class JiraToolkit(AbstractToolkit):
    def __init__(self, server_url=None, auth_type=None, username=None, password=None, token=None, ...,
                 default_project=None, credential_resolver=None, workflow_paths=None, verify_credentials=True, ...)

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 2690-2877
  symbol: `JiraToolkit.jira_create_issue`
  excerpt: |
    async def jira_create_issue(self, project=None, summary="", issuetype=None, description=None, assignee=None,
        priority=None, labels=None, components=None, due_date=None, parent=None, original_estimate=None,
        fields=None, template=None, template_params=None) -> Dict[str, Any]:

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 2371-2459
  symbol: `JiraToolkit.jira_transition_to`
  excerpt: |
    async def jira_transition_to(self, issue: str, target_status: str, fields=None, assignee=None, resolution=None):
        """Move an issue to *target_status*, walking every intermediate step. ..."""

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 485-528
  symbol: `CreateIssueInput`
  excerpt: |
    issuetype: str = Field(default="Task", description="Issue type, e.g. 'Task', 'Story', 'Bug', 'Epic', 'Sub-task'")
    labels: Optional[List[str]]
    parent: Optional[str] = Field(description="Parent issue key for sub-tasks or stories under epics")

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 1852, 3013, 3028, 3720, 4457
  symbol: `jira_transition_issue`, `jira_get_transitions`, `jira_add_comment`, `jira_search_issues`, `jira_create_issue_link`
  excerpt: |
    async def jira_transition_issue(  # L1852
    async def jira_get_transitions(self, issue: str, expand: Optional[str] = None)  # L3013

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py`
  lines: 436-442
  symbol: `lazy parrot_tools import`
  excerpt: |
    from parrot_tools.wiki.glossary import create_glossary_tools
    from parrot_tools.wiki.procedure import create_procedure_tools

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 775-4705
  symbol: `JiraToolkit`
  excerpt: |
    Recognized config/env keys:
        JIRA_SERVER_URL, JIRA_AUTH_TYPE, JIRA_USERNAME, JIRA_PASSWORD, JIRA_TOKEN, ..., JIRA_DEFAULT_PROJECT, JIRA_TEMPLATES_DIR
    Custom-workflow keys (used by :meth:`jira_transition_to`):
        JIRA_WORKFLOW_PATH — e.g. ``"Backlog > Open > To Do > In Progress > Resolved"``
        JIRA_WORKFLOW_PATH_<PROJECT> — per-project override keyed by the issue key prefix

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 3720-3938
  symbol: `JiraToolkit.jira_search_issues`

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 3028-3099
  symbol: `JiraToolkit.jira_add_comment`

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  symbol: `JiraToolkit (git history)`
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

**[FC-006]**
- `jira_transition_to` solves the "mark finished" step across custom workflows (Backlog → … → Done/Resolved);
  re-implementing it in core JiraInterface would duplicate the workflow-path logic.
- [cross-lane: type=git_log, intent=recent churn of jiratoolkit.py jira_create_issue/jira_transition_to signatures]
**[FW-007]**
- Core `ai-parrot` cannot hard-import `parrot_tools` (separate distribution); a ledger→Jira adapter would need a lazy/optional import (or live in ai-parrot-tools and be wired in) — packaging decision for the spec.
- [cross-lane: type=grep, intent=does JiraToolkit wrap the sync pycontribs client in asyncio.to_thread (event-loop safety)]
**[FW-008]**
- [cross-lane: type=grep, intent=JIRA_INSTANCE|JIRA_API_TOKEN usage in packages/ (Q018) to see which convention Python code uses]
**[FG-002]**
- Living in `parrot.knowledge.wiki` (core ai-parrot), the ledger cannot import from `parrot_tools` (a satellite) without a cross-package dependency. An optional or lazy import, or a small dedicated aiohttp Jira client, is a design decision for the proposal.
- [cross-lane: type=read, intent=read jira_cli.py + jira_config.py — is there a service-account / env-var Jira client (JIRA_INSTANCE/JIRA_USERNAME/JIRA_API_TOKEN) usable outside an agent context?]
- [cross-lane: type=read, intent=read docs/auth/jira-credential-ownership.md for which credential store a non-interactive CLI sync must use]
- [merge] FW-008 citation `.agent/workflows/sdd-tojira.md` `(no symbol)` deduplicated; held by F007 (`.agent/workflows/sdd-tojira.md` lines 50-78).
- [citation-check: stale] packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:800 — the class docstring lists `JIRA_SERVER_URL`/`JIRA_TOKEN`, but `__init__` reads `self.server_url = server_url or _cfg("JIRA_INSTANCE")` at :938 (2nd hit :3307 is an error message). The FW-008 "two credential conventions" claim reflects a stale docstring; JiraToolkit, JiraInterface (F005) and /sdd-tojira (F007) all read `JIRA_INSTANCE`.
- [citation-check: missing] docs/auth/jira-credential-ownership.md — no longer at that path; moved to `wiki/integrations/auth/jira-credential-ownership.md` by 321c9883a3 (TASK-5172).
- [follow-up resolved] jiratoolkit.py:25 — "Methods are async but the underlying jira client is sync, so calls run via asyncio.to_thread" (24 `asyncio.to_thread` call sites, e.g. :2685, :3022, :3086): JiraToolkit is event-loop safe from an async CLI.
