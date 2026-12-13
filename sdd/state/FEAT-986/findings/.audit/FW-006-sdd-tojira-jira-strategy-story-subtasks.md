---
id: FW-006
query_id: Q005
type: wiki_page
intent: "Existing spec->Jira export pattern (story + subtasks) in /sdd-tojira."
executed_at: 2026-12-07T20:27:00Z
duration_ms: 5000
parent_id: null
depth: 0
---

# FW-006 — /sdd-tojira is the existing "parent ticket + one child per unit" exporter: Story per spec, Sub-task per TASK, MCP-first with curl fallback, idempotent by stored key + `[TASK-NNN]` summary match

## Summary

`/sdd-tojira <spec> --with-subtasks` creates (or updates) a Jira `Story` (default project `NAV`, component `Nav-AI`)
and one `Sub-task` per task in the per-spec index (`parent: <JIRA_KEY>`, summary `[TASK-NNN] <title>`,
`timeoriginalestimate` from effort S/M/L/XL). Access: `mcp-atlassian` (`jira_create_issue`, `jira_search`) when
available, else `curl` against `$JIRA_INSTANCE/rest/api/3/issue` with `JIRA_USERNAME:JIRA_API_TOKEN`. Idempotency:
CREATE vs UPDATE is decided by `--ticket`, spec frontmatter `jira: PROJ-123`, or a JQL `summary ~ "FEAT-NNN"` search;
sub-tasks are matched "by their stored Jira key and the existing subtask's `[TASK-NNN]` summary", reusing keys even
after a partial run, and stopping on ambiguity instead of duplicating. Labels = spec `projects ∪ tags`. It is an
agent-driven prompt (markdown command), not Python — there is no reusable Python Jira-export module behind it.
Wiki: `file:.agent/workflows/sdd-tojira.md` (score 0.74), twins `file:.agents/skills/sdd-tojira/SKILL.md` (1.00),
`file:packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-tojira/SKILL.md` (0.99).

## Citations

- path: `.agent/workflows/sdd-tojira.md`
  lines: 36-45
  excerpt: |
    | `--ticket <JIRA_KEY>` | no | Existing Jira ticket to update instead of creating |
    | `--with-subtasks` | no | Create Jira sub-tasks from the feature's per-spec index ... |
    | `--project <KEY>` | no | Override default project key (default: `NAV`) |
    - Default target: Project `NAV`, Component `Nav-AI`, Issue Type `Story`.

- path: `.agent/workflows/sdd-tojira.md`
  lines: 50-78
  excerpt: |
    Use **mcp-atlassian** if available, falling back to **curl** if not.
    #   JIRA_INSTANCE  — e.g. https://your-org.atlassian.net/
    #   JIRA_USERNAME  — email for Jira Cloud
    #   JIRA_API_TOKEN — API token (Personal Access Token)

- path: `.agent/workflows/sdd-tojira.md`
  lines: 97-122
  excerpt: |
    Spec frontmatter contains `jira: PROJ-123` → MODE = UPDATE
    jira_search(jql="project = NAV AND summary ~ \"FEAT-071\"")

- path: `.agent/workflows/sdd-tojira.md`
  lines: 282-330
  excerpt: |
    Match tasks by their stored Jira key and the existing subtask's `[TASK-NNN]` summary. Reuse existing keys even
    when a previous run created a subtask but failed before saving the index. Stop on ambiguous matches ...
    issue_type="Sub-task", parent="<JIRA_KEY>",

## Notes

- Twin files exist (`.agent/workflows/`, `.agents/skills/`, `.claude/commands/`, packaged `_assets/`) — any new ledger-Jira flag documented in /sdd-done or /sdd-fix must update all twins (asset-sync check).
- [cross-lane: type=read, intent=.claude/commands/sdd-tojira.md — confirm where the per-task Jira key is stored in the per-spec index (field name)]
