---
description: Export an SDD Specification to a Jira Story (and optionally subtasks). Creates or updates a ticket, updates the spec with the Jira key, and commits the change.
---

# /sdd-tojira — Export Specification to Jira

Export the content of a formal specification file (`sdd/specs/*.spec.md`) to a new
or existing Jira ticket. Optionally creates subtasks from decomposed SDD tasks.

```
/sdd-spec → /sdd-task → /sdd-tojira → Jira Story + Subtasks
```

## Usage
```
/sdd-tojira sdd/specs/jira-oauth.spec.md
/sdd-tojira sdd/specs/jira-oauth.spec.md --ticket PROJ-123   # link to existing ticket
/sdd-tojira sdd/specs/jira-oauth.spec.md --with-subtasks     # also create subtasks from tasks
/sdd-tojira sdd/specs/jira-oauth.spec.md --project=PROJ      # explicit project (wins over sdd/config.json)
/sdd-tojira sdd/specs/jira-oauth.spec.md --component=Backend --ac-field=customfield_12345   # opt-in fields
/sdd-tojira FEAT-071                                         # resolve by Feature ID
/sdd-tojira FEAT-071 --ticket PROJ-123 --with-subtasks       # full combo
```

### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `<spec_path \| FEAT-ID>` | yes | Path to `.spec.md` or Feature ID to resolve |
| `--ticket <JIRA_KEY>` | no | Existing Jira ticket to update instead of creating |
| `--with-subtasks` | no | Create Jira sub-tasks from the feature's per-spec index `sdd/tasks/index/<feature-slug>.json` |
| `--project <KEY>` | no | Target project key. Wins over `jira.project` in `sdd/config.json`; with neither, nothing is searched or created |
| `--component <NAME>` | no | Jira component to set (repeatable). Without it, no component is sent |
| `--ac-field <FIELD_ID>` | no | Custom field that holds acceptance criteria on your Jira site (e.g. `customfield_12345`). Without it, the criteria stay in the description |

## Guardrails
- The input must be a valid path to an existing `.spec.md` file, or a Feature ID.
- Do NOT create duplicate tickets — resolve existing ones first.
- Target project: the project of a ticket named by `--ticket` or the spec, else `--project`,
  else `jira.project` in `sdd/config.json`. With none, STOP before searching or creating
  anything (Step 1b). Issue type: `Story`.
- Confirm before writing: show the Step 1d preview and wait for the user's yes before any
  create, update or subtask. SKIP mode writes nothing to Jira.
- No site defaults: send components only from `--component`, and write acceptance criteria to a
  custom field only for an explicit `--ac-field`. Never guess a project key or a custom field ID.
- **Always commit the spec update** (with Jira key) so worktrees can see it.
- Do NOT modify existing Jira tickets unless the user explicitly requests an update
  OR the ticket was resolved via `--ticket` / spec metadata.

## Jira Access Strategy

Use **mcp-atlassian** if available, falling back to **curl** if not.

### Detect available method
```bash
# Check if mcp-atlassian tools are available
# If jira_create_issue tool exists → use MCP
# Otherwise → use curl with env vars
```

### MCP path (preferred)
```
jira_create_issue(project_key="<PROJECT>", summary="...", ...)
jira_search(jql="...", ...)
```

### curl fallback
```bash
# Requires these environment variables to be exported:
#   JIRA_INSTANCE  — e.g. https://your-org.atlassian.net/
#   JIRA_USERNAME  — email for Jira Cloud
#   JIRA_API_TOKEN — API token (Personal Access Token)
#
# Load them:
#   # Precondition: JIRA_INSTANCE, JIRA_USERNAME and JIRA_API_TOKEN are exported in the environment (see sdd/CONVENTIONS.md).

JIRA_INSTANCE="${JIRA_INSTANCE%/}"
curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -X POST "$JIRA_INSTANCE/rest/api/3/issue" \
  -d '{ ... }'
```

## Steps

### 1. Resolve Spec File and Determine Mode

#### 1a. Resolve the spec

If the user passes a Feature ID instead of a path:
```bash
grep -rl "FEAT-071" sdd/specs/ | head -1
```

Read the spec file and extract all fields (see table in Step 2).

#### 1b. Resolve the target project

Every run resolves the project first. It is the target of the Feature-ID search (Step 1c),
the preview (Step 1d), the Story and every subtask. `TICKET_KEY` is the `--ticket` value, else
the spec's Jira key (`jira:` frontmatter or `**Jira**:` line), else empty. `PROJECT_ARG` is the
`--project` value (empty when it was not passed). A known ticket keeps its own project: Jira
requires a subtask to share its parent's project.
```bash
# Resolve the target project: a known ticket's own project, else --project, else jira.project.
if [[ -n "${TICKET_KEY:-}" ]]; then
    PROJECT="${TICKET_KEY%%-*}"
    if [[ -n "${PROJECT_ARG:-}" && "$PROJECT_ARG" != "$PROJECT" ]]; then
        echo "⚠️  --project $PROJECT_ARG differs from $TICKET_KEY; using its project $PROJECT." >&2
    fi
else
    PROJECT=$(printf '%s' "${PROJECT_ARG:-}" | tr -d '[:space:]')
    if [[ -z "$PROJECT" && -f sdd/config.json ]]; then
        PROJECT=$(jq -r '.jira.project // empty' sdd/config.json | tr -d '[:space:]')
    fi
fi
if [[ -z "$PROJECT" ]]; then
    echo "❌ No Jira project: pass --project <KEY> or set jira.project in sdd/config.json." >&2
    exit 1
fi
```

If it stops, show the message and STOP: do not search, preview or create anything.

#### 1c. Resolve the Jira ticket (tri-mode resolution)

Determine whether to CREATE a new ticket or UPDATE an existing one.
Evaluate these sources in priority order — **first match wins**:

```
Priority 1: --ticket argument
   User passed --ticket PROJ-123
   → MODE = UPDATE, JIRA_KEY = PROJ-123

Priority 2: Spec metadata
   Spec frontmatter contains `jira: PROJ-123`
   OR spec body contains `**Jira**: [PROJ-123](...)`
   → MODE = UPDATE, JIRA_KEY = PROJ-123

Priority 3: Search by Feature ID
   jira_search(jql="project = \"<PROJECT>\" AND summary ~ \"FEAT-071\"")
   → If found:
       ⚠️  Existing ticket found: PROJ-123 — "[FEAT-071] jira-oauth"
           Status: In Progress | Assignee: jleon

           Options:
           1. Update — sync description and AC from spec (recommended)
           2. Skip — do nothing, just link spec to this ticket
           3. Create new — create a separate ticket (not recommended)

       Wait for user choice. Default: update.
   → MODE = UPDATE | SKIP | CREATE based on choice

Priority 4: No match
   → MODE = CREATE
```

#### 1d. Announce mode

```
📋 /sdd-tojira: FEAT-071 — jira-oauth

   Spec: sdd/specs/jira-oauth.spec.md
   Mode: UPDATE existing PROJ-123  |  CREATE new ticket
   Project: <PROJECT>   (from the ticket | --project | sdd/config.json jira.project)
   Components: <--component values | none>   AC field: <--ac-field | description only>

   Proceed? (y/N)
```

Wait for the user's answer. Anything but yes stops the run before any Jira write: no Story is
created or updated and no subtask is created. In SKIP mode nothing is written to Jira either:
skip Steps 3–5 and only link the spec (Step 6).

### 2. Extract Spec Content

| Field | Source in Spec | Maps to Jira |
|-------|---------------|--------------|
| Feature ID | Metadata header | Summary prefix: `[FEAT-NNN]` |
| Feature Name | `# <title>` | Summary |
| Section 1 | Motivation & Business Requirements | Description |
| Section 5 | Acceptance Criteria | Description (plus the `--ac-field` custom field, when given) |
| Components | `--component` values only | Jira components (omitted when none were given) |
| Labels (FEAT-576) | Frontmatter `projects` ∪ `tags` (sorted, deduped) | Jira labels |
| Effort | Worktree Strategy or task index | Original estimate |

**Labels**: Compute the labels from the spec's frontmatter using:
```bash
parrot sdd docs taxonomy "<spec>"   # JSON {"projects": [...], "tags": [...]} — labels = the sorted, deduplicated union of both lists
```

**Description format:**
```markdown
## Motivation

<Section 1 content>

## Architectural Overview

<Section 2 summary — first 2-3 paragraphs only, not full design>

## Acceptance Criteria

<Section 5 content>

---
_Exported from SDD spec: sdd/specs/<feature-name>.spec.md_
_Feature ID: FEAT-<ID>_
```

**Acceptance Criteria format** for the `--ac-field` custom field (when given):
```
# User can authenticate via OAuth 2.0
# Tokens are stored securely in Redis
# Token refresh happens automatically
```

**Estimate** from the per-spec index (if `--with-subtasks`). The index file
is already feature-scoped, so read it directly — no cross-feature filtering
needed:
```bash
INDEX="sdd/tasks/index/<feature-slug>.json"
TOTAL_SECONDS=$(jq '[.tasks[] |
  if .effort=="S" then 14400
  elif .effort=="M" then 28800
  elif .effort=="L" then 57600
  elif .effort=="XL" then 115200
  else 28800 end] | add' "$INDEX")
```
Default: `28800` (8h = 1 day) if the index has no tasks.

### 3. Execute: CREATE or UPDATE

#### If MODE = CREATE

**MCP path:**
```
jira_create_issue(
    project_key="<PROJECT>",
    summary="[FEAT-071] jira-oauth — OAuth 2.0 support for JiraToolkit",
    issue_type="Story",
    description="<formatted description>",
    additional_fields='{"labels": ["ai-parrot", "memory"], "timeoriginalestimate": "<TOTAL_SECONDS>"}'
)
```

**curl fallback:**
```bash
curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -X POST "$JIRA_INSTANCE/rest/api/3/issue" \
  -d '{
    "fields": {
      "project": {"key": "<PROJECT>"},
      "summary": "[FEAT-071] jira-oauth — OAuth 2.0 support for JiraToolkit",
      "issuetype": {"name": "Story"},
      "description": {"type": "doc", "version": 1, "content": [...]},
      "labels": ["ai-parrot", "memory"],
      "timeoriginalestimate": 28800
    }
  }'
```

Set components only when `--component` was given: `components="<NAME>[,<NAME>]"` on the MCP
path, `"components": [{"name": "<NAME>"}]` in the curl body. Otherwise send no component.

Extract the created ticket key: `JIRA_KEY=$(echo "$RESPONSE" | jq -r '.key')`

#### If MODE = UPDATE

Update description and estimate on the existing ticket.

**Important**: In UPDATE mode, do NOT overwrite the summary — the user may have
customized it in Jira. Only update description, AC, estimate, components (only from `--component`), and add labels (never remove).

**MCP path:**
```
jira_update_issue(
    issue_key="PROJ-123",
    description="<formatted description>",
    additional_fields='{"timeoriginalestimate": "<TOTAL_SECONDS>"}',
    update_fields='{"labels": [{"add": "ai-parrot"}, {"add": "memory"}]}'
)
```

**curl fallback:**
```bash
curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -X PUT "$JIRA_INSTANCE/rest/api/3/issue/$JIRA_KEY" \
  -d '{
    "fields": {
      "description": {"type": "doc", "version": 1, "content": [...]},
      "timeoriginalestimate": 28800
    },
    "update": {"labels": [{"add": "ai-parrot"}, {"add": "memory"}]}
  }'
```

### 4. Set Acceptance Criteria

The criteria are already in the description's `## Acceptance Criteria` section. Write them to a
custom field only when the user passed `--ac-field <FIELD_ID>`: field IDs differ between Jira
sites, so never probe or guess one. Without `--ac-field`, skip this step.

**MCP path:**
```
jira_update_issue(issue_key="<JIRA_KEY>", additional_fields='{"<AC_FIELD>": "<formatted AC>"}')
```

**curl fallback** (`AC_FIELD` is the `--ac-field` value, `AC_TEXT` the formatted criteria):
```bash
curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -X PUT "$JIRA_INSTANCE/rest/api/3/issue/$JIRA_KEY" \
  -d "$(jq -n --arg f "$AC_FIELD" --arg ac "$AC_TEXT" '{fields: {($f): $ac}}')"
```

If Jira rejects the field (unknown ID, or not on the issue screen), report the error and keep the
criteria in the description. Do not try other field IDs.

### 5. Create Subtasks (if --with-subtasks)

If tasks exist in the feature's per-spec index `sdd/tasks/index/<feature-slug>.json`:

**Pre-check in UPDATE mode**: Check if subtasks already exist on the ticket.
If they do, only create the missing ones:
```
⚠️  PROJ-123 already has 2 subtasks:
    PROJ-124 — [TASK-001] OAuth callback handler
    PROJ-125 — [TASK-002] CredentialResolver abstraction

    Missing from Jira (will create):
    TASK-003 — JiraToolkit OAuth integration
    TASK-004 — Redis token storage

    Proceed? (y/N)
```

Match tasks by their stored Jira key and the existing subtask's `[TASK-NNN]`
summary. Reuse existing keys even when a previous run created a subtask but
failed before saving the index. Stop on ambiguous matches instead of creating
duplicates. This check also applies after a partially completed CREATE run.

For each task without a Jira subtask:

**MCP path:**
```
jira_create_issue(
    project_key="<PROJECT>",
    summary="[TASK-001] OAuth callback handler",
    issue_type="Sub-task",
    parent="<JIRA_KEY>",
    description="<task description + scope>",
    additional_fields='{"timeoriginalestimate": "<effort_seconds>"}'
)
```

**curl fallback:**
```bash
curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -X POST "$JIRA_INSTANCE/rest/api/3/issue" \
  -d '{
    "fields": {
      "project": {"key": "<PROJECT>"},
      "parent": {"key": "<JIRA_KEY>"},
      "summary": "[TASK-001] OAuth callback handler",
      "issuetype": {"name": "Sub-task"},
      "description": {"type": "doc", "version": 1, "content": [...]},
      "timeoriginalestimate": 14400
    }
  }'
```

Map effort to seconds: S=4h(14400), M=8h(28800), L=16h(57600), XL=32h(115200).

### 6. Update Spec with Jira Key

Ensure the spec file has the Jira key. Skip if already present:

```bash
grep -q "^jira:" sdd/specs/<feature>.spec.md && echo "Already linked"
grep -q "^\*\*Jira\*\*:" sdd/specs/<feature>.spec.md && echo "Already linked"
```

If not present, add after the title:
```markdown
# FEAT-071 — OAuth 2.0 support for JiraToolkit

**Jira**: [PROJ-123](https://your-org.atlassian.net/browse/PROJ-123)
**Status**: approved
```

Or in YAML frontmatter: add `jira: PROJ-123`.

### 7. Update Task Index (if --with-subtasks)

Add Jira keys to each task entry in the per-spec index
`sdd/tasks/index/<feature-slug>.json`:

```json
{
  "id": "TASK-001",
  "feature_id": "FEAT-071",
  "jira_key": "PROJ-124",
  "jira_parent": "PROJ-123"
}
```

### 8. Commit Changes

```bash
# CRITICAL: Unstage everything first — NEVER commit unrelated changes
git reset HEAD
# Stage ONLY the modified SDD files — NEVER use "git add ." or "git add -A"
git add sdd/specs/<feature-name>.spec.md
# If subtasks were created:
git add sdd/tasks/index/<feature-slug>.json
# Verify ONLY the expected files are staged
git diff --cached --name-only
# If ANY unrelated files appear, run "git reset HEAD" and start over
git commit -m "sdd: export FEAT-<ID> to Jira <JIRA_KEY>"
```

Skip commit if nothing changed (spec already had jira key, no new subtasks).

### 9. Output

#### CREATE mode
```
✅ Spec exported to Jira: PROJ-123 (created)
   https://your-org.atlassian.net/browse/PROJ-123

   Project: <PROJECT> | Components: <given or none> | Type: Story
   Estimate: 3d (24h across 4 tasks)
   AC: 3 criteria exported

   Subtasks created:
     PROJ-124 — [TASK-001] OAuth callback handler [S/4h]
     PROJ-125 — [TASK-002] CredentialResolver abstraction [M/8h]
     PROJ-126 — [TASK-003] JiraToolkit OAuth integration [M/8h]
     PROJ-127 — [TASK-004] Redis token storage [S/4h]

   Spec updated and committed.

Next steps:
  1. Review the ticket in Jira.
  2. Assign and prioritize in your sprint.
  3. To implement: /sdd-start or use sdd-autopilot.
```

#### UPDATE mode
```
✅ Spec synced to Jira: PROJ-123 (updated)
   https://your-org.atlassian.net/browse/PROJ-123

   Updated: description, AC, estimate
   Subtasks: 2 existing + 2 created

   Spec already linked — no commit needed.
```

## Reverse Linking

The `jira:` metadata in the spec enables:
- `/pr-review` (optional; `parrot sdd install` does not ship it) to auto-detect the Jira key from the spec
- `sdd-autopilot` to post completion comments back to Jira
- `/sdd-done` to optionally transition the Jira ticket to "Done"
- `/sdd-tojira` itself to detect UPDATE mode on re-runs (idempotent)

## Edge Cases

- **Spec not approved**: Warn and ask for confirmation.
- **No AC in spec**: Create ticket without AC. Warn.
- **mcp-atlassian not configured**: Fall back to curl. If env vars missing, error with setup instructions.
- **No project configured**: Step 1b stops with the setup message. Nothing is searched or created.
  A run that updates a ticket named by `--ticket` or the spec uses that ticket's project instead.
- **--ticket and --project disagree**: Step 1b warns and keeps the ticket's project; the update and
  any subtasks stay there.
- **Subtask type not available**: Fall back to linked Tasks:
  ```
  jira_create_issue(issue_type="Task", ...)
  jira_link_issues(inward="PROJ-123", outward="PROJ-124", link_type="is parent of")
  ```
- **ADF vs Markdown**: Jira Cloud v3 requires ADF. Use v2 with markdown, or construct ADF JSON.
  mcp-atlassian handles conversion internally.
- **No AC field mapped**: Without `--ac-field`, the criteria are exported in the description only.
  Never guess custom field IDs.
- **Idempotent re-runs**: Second run detects existing key (Priority 2) → UPDATE mode. No duplicates.

## Reference
- Jira tool (MCP): `mcp_mcp-atlassian_jira_create_issue`
- Jira tool: `JiraToolkit.jira_create_issue()`
- Spec template: `sdd/templates/spec.md`
- Per-spec task index: `sdd/tasks/index/<feature-slug>.json`
- SDD methodology: `sdd/WORKFLOW.md`
- Auto-commit rule: `sdd/WORKFLOW.md` (section "The SDD Lifecycle")
