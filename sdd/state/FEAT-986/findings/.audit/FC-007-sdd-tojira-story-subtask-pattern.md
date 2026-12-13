---
id: FC-007
query_id: Q017
type: read
intent: "/sdd-tojira command: Jira access strategy (MCP vs curl + navconfig), issue types, idempotency."
executed_at: 2026-12-07T20:31:00Z
duration_ms: 1300
parent_id: null
depth: 0
---

# FC-007 — /sdd-tojira: Story + Sub-tasks per spec; idempotency by stored key + `[TASK-NNN]` summary prefix

## Summary

`.claude/commands/sdd-tojira.md` (447 lines) is an **agent-driven** (not code) exporter: a spec becomes a Jira
**Story**, its per-spec index tasks become **Sub-tasks** (`--with-subtasks`), via **mcp-atlassian** when available
else **curl** with `$JIRA_USERNAME:$JIRA_API_TOKEN` against `$JIRA_INSTANCE/rest/api/3/issue`. CREATE vs UPDATE is
decided from `--ticket`, or a spec frontmatter `jira: PROJ-123` / `**Jira**:` line. Idempotency: match tasks "by
their stored Jira key and the existing subtask's `[TASK-NNN]` summary", reuse keys when a prior run created a
subtask but failed before saving, and **stop on ambiguous matches instead of creating duplicates**. Labels =
spec frontmatter `projects ∪ tags` (`parrot sdd docs taxonomy`). The spec is then updated with the Jira key and
committed. It never transitions issues and never touches ledger issues — the ledger→Jira path does not exist yet.

## Citations

- path: `.claude/commands/sdd-tojira.md`
  lines: 1-30
  symbol: `/sdd-tojira usage`
  excerpt: |
    description: Export an SDD Specification to a Jira Story (and optionally subtasks). Creates or updates a ticket,
    updates the spec with the Jira key, and commits the change.
    | `--with-subtasks` | no | Create Jira sub-tasks from the feature's per-spec index |

- path: `.claude/commands/sdd-tojira.md`
  lines: 43-69
  symbol: `Jira access strategy`
  excerpt: |
    Use **mcp-atlassian** if available, falling back to **curl** if not.
    curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" ...

- path: `.claude/commands/sdd-tojira.md`
  lines: 90-115, 140-145
  symbol: `CREATE vs UPDATE; labels`
  excerpt: |
    Spec frontmatter contains `jira: PROJ-123` → MODE = UPDATE, JIRA_KEY = PROJ-123
    | Labels (FEAT-576) | Frontmatter `projects` ∪ `tags` (sorted, deduped) | Jira labels |

- path: `.claude/commands/sdd-tojira.md`
  lines: 275-330
  symbol: `5. Create Subtasks`
  excerpt: |
    Match tasks by their stored Jira key and the existing subtask's `[TASK-NNN]` summary. Reuse existing keys even
    when a previous run created a subtask but failed before saving the index. Stop on ambiguous matches instead of
    creating duplicates.
    jira_create_issue(project_key="NAV", summary="[TASK-001] ...", issue_type="Sub-task", parent="<JIRA_KEY>", ...)

- path: `.claude/commands/sdd-tojira.md`
  lines: 332-345
  symbol: `6. Update Spec with Jira Key`
  excerpt: |
    grep -q "^jira:" sdd/specs/<feature>.spec.md && echo "Already linked"
    **Jira**: [PROJ-123](https://your-org.atlassian.net/browse/PROJ-123)

## Notes

- Direct precedent for the requested shape: group → parent ticket, member → Sub-task, summary prefix carries the
  local id (`[issue:<id>]` would play the role of `[TASK-NNN]`), dedupe before create.
- A feature that already ran /sdd-tojira has a Story key in its spec (`jira:` / `**Jira**:`); the ledger group for
  that FEAT-ID could reuse it as parent instead of creating a second ticket — design question for synthesis.
