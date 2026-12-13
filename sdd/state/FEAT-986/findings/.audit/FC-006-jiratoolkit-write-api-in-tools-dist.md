---
id: FC-006
query_id: Q016
type: grep
intent: "JiraToolkit methods: create issue, subtask, transition, search by label/JQL."
executed_at: 2026-12-07T20:30:00Z
duration_ms: 1600
parent_id: null
depth: 0
---

# FC-006 — JiraToolkit (ai-parrot-tools) has the full write API: create (with parent), transition_to (workflow walk), links

## Summary

`parrot_tools/jiratoolkit.py` (4736 lines, `class JiraToolkit(AbstractToolkit)`) has every write needed:
`jira_create_issue(project, summary, issuetype, description, labels, parent, fields, template, ...)` (parent key
for sub-tasks / stories under epics; falls back to `JIRA_DEFAULT_*`), `jira_transition_issue(issue, transition)`,
`jira_transition_to(issue, target_status, ...)` which walks every intermediate step of a multi-stage workflow using
`JIRA_WORKFLOW_PATH` / `JIRA_WORKFLOW_PATH_<PROJECT>`, `jira_get_transitions`, `jira_update_issue`,
`jira_add_comment`, `jira_search_issues`, `jira_create_issue_link`. Methods are plain `async def` (callable without
an LLM); the constructor reads the same navconfig/env keys and accepts `verify_credentials`, `default_project`,
`workflow_paths`. It lives in the **ai-parrot-tools** distribution; core wiki modules reference `parrot_tools`
only via lazy imports (e.g. `mcp_server.py:436` `from parrot_tools.wiki.glossary import ...`), so a hard import
from the core `wikitoolkit ledger` CLI would add a cross-distribution dependency.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 775, 878-897
  symbol: `JiraToolkit.__init__`
  excerpt: |
    class JiraToolkit(AbstractToolkit):
    def __init__(self, server_url=None, auth_type=None, username=None, password=None, token=None, ...,
                 default_project=None, credential_resolver=None, workflow_paths=None, verify_credentials=True, ...)

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 2690-2709
  symbol: `JiraToolkit.jira_create_issue`
  excerpt: |
    async def jira_create_issue(self, project=None, summary="", issuetype=None, description=None, assignee=None,
        priority=None, labels=None, components=None, due_date=None, parent=None, original_estimate=None,
        fields=None, template=None, template_params=None) -> Dict[str, Any]:
        """Create a new issue. Requires jira.write permission. Omitted fields fall back to configured defaults (JIRA_DEFAULT_* env vars)."""

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 2371-2386
  symbol: `JiraToolkit.jira_transition_to`
  excerpt: |
    async def jira_transition_to(self, issue, target_status, fields=None, assignee=None, resolution=None):
        """Move an issue to *target_status*, walking every intermediate step. ... ``JIRA_WORKFLOW_PATH`` / ``JIRA_WORKFLOW_PATH_<PROJECT>``"""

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

## Notes

- `jira_transition_to` solves the "mark finished" step across custom workflows (Backlog → … → Done/Resolved);
  re-implementing it in core JiraInterface would duplicate the workflow-path logic.
- [cross-lane: type=git_log, intent=recent churn of jiratoolkit.py jira_create_issue/jira_transition_to signatures]
