---
title: "Ledger Jira sync (FEAT 986)"
summary: Push ledger issue groups to Jira — one Epic per feature, one Task per issue — and finish the Task when the issue closes.
---

# Ledger Jira sync (FEAT-986)

## Purpose

The ledger Jira sync feature exports ledger issues to Jira, creating one Epic per feature group and one Task per ledger issue. This provides visibility into ledger-discovered work on Jira boards and keeps Jira tickets in sync with ledger issue closures.

The sync is one-way: ledger → Jira. Ledger issues are grouped by their `feature_id` (or "unassigned" for issues without a feature), and each group becomes a Jira Epic. Each open or claimed ledger issue under that feature becomes a Jira Task under the Epic. When a ledger issue closes, its corresponding Jira Task is finished and commented with the close details.

## Public API

- [`IssueLinkedPayload`](ref:parrot.knowledge.wiki.ledger.events.IssueLinkedPayload) — the payload of the `issue.linked` event that records the Jira mapping
- [`LedgerService.link_issue`](ref:parrot.knowledge.wiki.ledger.service.LedgerService.link_issue) — record a link event for an issue
- [`plan_sync`](ref:parrot.knowledge.wiki.ledger.jira_export.plan_sync) — decide what a push would do (pure function)
- [`push`](ref:parrot.knowledge.wiki.ledger.jira_export.push) — execute the sync plan
- [`build_writer`](ref:parrot.knowledge.wiki.ledger.jira_export.build_writer) — build a `JiraWriter` backed by `JiraToolkit`
- [`JiraWriter`](ref:parrot.knowledge.wiki.ledger.jira_export.JiraWriter) — the Jira-write protocol
- [`JiraSyncUnavailable`](ref:parrot.knowledge.wiki.ledger.jira_export.JiraSyncUnavailable) — raised when Jira support is missing, the credentials are missing or rejected, or the client cannot be built
- [`SyncAction`](ref:parrot.knowledge.wiki.ledger.jira_export.SyncAction) — what one push would do with one issue
- [`PushOutcome`](ref:parrot.knowledge.wiki.ledger.jira_export.PushOutcome) — what happened to one issue during a push
- [`PushReport`](ref:parrot.knowledge.wiki.ledger.jira_export.PushReport) — the result of one `ledger jira push`

## Configuration & Parameters

The `jira` block in `sdd/config.json` configures the sync:

| Key | Default | Meaning |
|---|---|---|
| `project` | *(required)* | Jira project key that receives the Epics and Tasks (e.g., `"NAV"`) |
| `epic_issue_type` | `"Epic"` | Jira issue type for feature groups |
| `task_issue_type` | `"Task"` | Jira issue type for ledger issues |
| `parent_field` | `"parent"` | Field that links a Task to its Epic (`"parent"` or a custom field id like `"customfield_10014"`) |
| `done_statuses` | `["Done"]` | Statuses tried in order to finish a Task |
| `superseded_statuses` | `null` | Statuses for superseded issues; `null` means use `done_statuses` |
| `unassigned_epic_title` | `"Ledger — unassigned"` | Title of the Epic for issues without a feature |
| `label_prefix` | `"ledger"` | Prefix of the deduplication labels (must match `[A-Za-z0-9_-]+`) |

This repository commits:

```json
{
  "jira": {"project": "NAV"}
}
```

Credentials come from environment variables (service account):

- `JIRA_AUTH_TYPE` — required; `basic_auth` for a username and API token
- `JIRA_INSTANCE` — Jira host (e.g., `"https://trocglobal.atlassian.net"`)
- `JIRA_USERNAME` — service-account username
- `JIRA_API_TOKEN` — API token (never written to the ledger or `sdd/config.json`)

Labels used for deduplication:

- `<prefix>-feature-FEAT-<NNN>` — Epic label for a feature group
- `<prefix>-unassigned` — Epic label for the unassigned group
- `<prefix>-issue-<12 hex>` — Task label for a ledger issue (the `issue:` prefix stripped)

The `issue.linked` ledger event records the mapping:

```json
{
  "system": "jira",
  "key": "NAV-1234",
  "parent_key": "NAV-123",
  "group": "FEAT-986",
  "done": false
}
```

## Usage Examples

### First run

Preview what would be created without calling Jira:

```bash
wikitoolkit ledger jira status
wikitoolkit ledger jira push --dry-run
```

Push one feature group:

```bash
wikitoolkit ledger jira push --feature FEAT-986
```

Push all groups:

```bash
wikitoolkit ledger jira push
```

### Closing issues

Finish the Jira Tasks of closed issues only (no creates):

```bash
wikitoolkit ledger jira push --close-only
```

The `/sdd-done` command runs this automatically after closing its issues:

```bash
wikitoolkit ledger jira push --close-only --json --issue issue:0a1b2c3d4e5f...
```

The result appears in the `/sdd-done` report under `jira` and `jira_detail`. The step is limited to 300 seconds.

A brief (hotfix or fast-lane fix) closes its ledger issue after the merge, outside that script. Finish its Task with the same command after the close:

```bash
wikitoolkit ledger jira push --close-only --issue <ledger_issue>
```

## Gotchas

- **Duplicate avoidance**: The link event is the primary guard. When two machines push before the shared log syncs, the label search is the second guard. An ambiguous Epic label (more than one match) is an error for every issue of that group; an ambiguous Task label is an error for that issue only.
- **"no matching transition"**: When `done_statuses` does not match the Jira workflow, the finish fails. Fix it by setting `done_statuses` to the statuses your workflow accepts. For a multi-step workflow, `JIRA_WORKFLOW_PATH` declares the ordered statuses to walk, e.g. `Backlog > To Do > Done`.
- **`/sdd-done` without Jira access**: a Jira failure never fails `/sdd-done` and does not change a `closed` outcome. The report shows it in `jira_detail`, or as `error` outcomes under `jira`. Run `wikitoolkit ledger jira push --close-only` later from a host that can reach Jira.
- **Remote ledgers**: `ledger jira push` and `ledger jira status` refuse a remote ledger ("not supported with a remote ledger", non-zero exit).
- **First-run volume**: A full push of ~450 creates runs sequentially. Upgrade to concurrent calls when it becomes routine.
- **Upgrading `wikitoolkit`**: an older version skips `issue.linked` events but still moves past them. After upgrading, restart long-running MCP servers and run `wikitoolkit ledger rebuild`, or a closed issue can look unlinked and its Task is never finished.
- **Dry run and Epics**: a dry run lists `new-epic` for each group with no recorded Epic. It does not call Jira, so an Epic that Jira already has is still listed.
- **Repeated pushes**: an identical close comment is not posted twice. This does not hold with a Jira `comment.j2` template (`JIRA_TEMPLATES_DIR`): the posted text then differs from the one compared, so a retry can comment again.
- **Epic stability**: An issue keeps the Epic it was created under, even when its `feature_id` changes later.

## Related

- [Ledger outbox](ledger-outbox.md) — how ledger events (including `issue.linked`) reach `origin/dev`
- [Ledger fix groups](ledger-fix-groups.md) — the `fixgroup:` ids, which are not used as Jira keys
