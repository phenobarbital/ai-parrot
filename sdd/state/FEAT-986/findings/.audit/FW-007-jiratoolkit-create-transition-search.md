---
id: FW-007
query_id: Q006
type: wiki_query
intent: "Jira client available in the repo (JiraToolkit create/transition)."
executed_at: 2026-12-07T20:29:00Z
duration_ms: 6000
parent_id: null
depth: 0
---

# FW-007 — JiraToolkit (ai-parrot-tools) already provides async create (with `parent`), JQL search, comment and a workflow-walking `jira_transition_to`

## Summary

`parrot_tools/jiratoolkit.py::JiraToolkit` (L775-4705, `AbstractToolkit` over pycontribs/jira) offers everything a
sync needs: `jira_create_issue(project, summary, issuetype, description, labels, components, parent, fields, ...)`
(L2690-2877, falls back to `JIRA_DEFAULT_*`), `jira_search_issues` (JQL, L3720-3938), `jira_add_comment` (L3028-3099),
`jira_get_transitions` (L3013-3024), `jira_transition_issue` (L1852-1994) and `jira_transition_to(issue, target_status,
fields, assignee, resolution)` (L2371-2459), which walks a declared workflow path (`JIRA_WORKFLOW_PATH` /
`JIRA_WORKFLOW_PATH_<PROJECT>`) hop by hop because Jira only exposes transitions from the current status. Auth modes:
basic_auth, token_auth, oauth; config precedence kwargs > navconfig > env. It lives in the **ai-parrot-tools**
distribution, while the ledger lives in core **ai-parrot** (`parrot.knowledge.wiki`).
Wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit` and per-method symbol pages;
tests `file:packages/ai-parrot/tests/test_jira_transition_to.py` (score 0.98).

## Citations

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
  lines: 3720-3938
  symbol: `JiraToolkit.jira_search_issues`

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 3028-3099
  symbol: `JiraToolkit.jira_add_comment`

## Notes

- Core `ai-parrot` cannot hard-import `parrot_tools` (separate distribution); a ledger→Jira adapter would need a lazy/optional import (or live in ai-parrot-tools and be wired in) — packaging decision for the spec.
- [cross-lane: type=grep, intent=does JiraToolkit wrap the sync pycontribs client in asyncio.to_thread (event-loop safety)]
