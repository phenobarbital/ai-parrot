---
title: "Ledger Jira sync (FEAT 986)"
summary: Push ledger issue groups to Jira — one Epic per feature, one Task per issue — and finish the Task when the issue closes. Also covers automatic Jira tickets for new specs, hotfix briefs and ledger feature groups.
---

# Ledger Jira sync (FEAT-986)

## Purpose

The ledger Jira sync feature exports ledger issues to Jira, creating one Epic per feature group and one Task per ledger issue. This provides visibility into ledger-discovered work on Jira boards and keeps Jira tickets in sync with ledger issue closures.

The sync is one-way: ledger → Jira. Ledger issues are grouped by their `feature_id` (or "unassigned" for issues without a feature), and each group becomes a Jira Epic. Each open or claimed ledger issue under that feature becomes a Jira Task under the Epic. When a ledger issue closes, its corresponding Jira Task is finished and commented with the close details.

Automatic publication (FEAT-1081) is a separate path that runs alongside the manual export and does not change it. It creates one Jira ticket for each *new* piece of SDD work:

| Source | Created when | Ticket type (default) |
|---|---|---|
| Feature spec | Its first publication, on a new spec path | `Feature` |
| Enhancement spec | Its first publication, with work kind `enhancement` | `Enhancement` |
| Hotfix brief | Its first publication, on a new brief | `Hotfix` |
| Ledger feature group | The first eligible ledger opening of a named feature group on the shared destination | `Bug` |

Automatic tickets use their own labels (`<prefix>-sdd-…`, see below), so they never match the Epic and Task labels of the manual export.

## Public API

- [`IssueLinkedPayload`](ref:parrot.knowledge.wiki.ledger.events) — the payload of the `issue.linked` event that records the Jira mapping
- [`LedgerService.link_issue`](ref:parrot.knowledge.wiki.ledger.service) — record a link event for an issue
- [`plan_sync`](ref:parrot.knowledge.wiki.ledger.jira_export) — decide what a push would do (pure function)
- [`push`](ref:parrot.knowledge.wiki.ledger.jira_export) — execute the sync plan
- [`build_writer`](ref:parrot.knowledge.wiki.ledger.jira_export) — build a `JiraWriter` backed by `JiraToolkit`
- [`JiraWriter`](ref:parrot.knowledge.wiki.ledger.jira_export) — the Jira-write protocol
- [`JiraSyncUnavailable`](ref:parrot.knowledge.wiki.ledger.jira_export) — raised when Jira support is missing, the credentials are missing or rejected, or the client cannot be built
- [`SyncAction`](ref:parrot.knowledge.wiki.ledger.jira_export) — what one push would do with one issue
- [`PushOutcome`](ref:parrot.knowledge.wiki.ledger.jira_export) — what happened to one issue during a push
- [`PushReport`](ref:parrot.knowledge.wiki.ledger.jira_export) — the result of one `ledger jira push`
- [`prepare`](ref:parrot.sdd.jira_auto) — write the publication intent for a new spec or brief
- [`dispatch`](ref:parrot.sdd.jira_auto) — publish or reconcile pending intents of a published ref
- [`reconcile`](ref:parrot.sdd.jira_auto) — settle one uncertain claim after an operator has checked Jira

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
- `<prefix>-sdd-<repository hash>-<namespace>-<16 hex>` — label of an automatic ticket; `<namespace>` is `spec`, `brief` or `group`, and the hash is taken from the identity (the spec slug, the brief key or the FEAT id)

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

### Repository activation

Automatic publication runs only when the repository's `sdd/config.json` selects Jira. Both keys below are required; `issue_tracker: "jira"` without `jira_host` is a configuration error.

```json
{
  "issue_tracker": "jira",
  "jira_host": "trocglobal.atlassian.net",
  "jira": {"project": "NAV"}
}
```

When the tracker is not Jira, or the `jira` block is absent, `prepare` writes nothing and the ledger omits the eligibility marker. The manual export is unaffected by these keys.

#### Local switch (`.parrot/config.json`)

The switch lives in the **primary checkout**'s `.parrot/config.json`. The file is Git-ignored (the `.parrot/` rule in `.gitignore`), so it is local to one clone. Linked worktrees read the primary checkout's file, not a copy in the worktree, so one edit covers every worktree of that clone.

```json
{"sdd_jira_auto_create": false}
```

| File state | Behaviour |
|---|---|
| File or key absent | Enabled (`true`). This is the default. |
| `true` | Enabled. |
| `false` | No new intents are written, and `dispatch` returns without calling Jira. Pending intents wait until the switch is enabled again. |
| Malformed JSON, not a JSON object, or a non-boolean value | Configuration error. `prepare` and `dispatch` exit `1` without any Jira call, and the message names `sdd_jira_auto_create`. The ledger omits the marker. Publication of the source itself still succeeds. |

The switch is only read. Other keys in the file are ignored.

#### Issue type overrides

Each automatic ticket type is a key in the `jira` block. The defaults suit most Jira schemes, so set only the keys that differ:

| Key | Default | Used for |
|---|---|---|
| `feature_issue_type` | `"Feature"` | A feature spec |
| `enhancement_issue_type` | `"Enhancement"` | A spec whose work kind is `enhancement` |
| `hotfix_issue_type` | `"Hotfix"` | A standalone hotfix brief |
| `bug_issue_type` | `"Bug"` | A ledger feature group |

Example for a project whose scheme uses `Story` for features:

```json
{
  "issue_tracker": "jira",
  "jira_host": "trocglobal.atlassian.net",
  "jira": {"project": "NAV", "feature_issue_type": "Story"}
}
```

The type is copied into the intent when it is prepared. A project that rejects a type reports the project and the type (see Gotchas); it is never silently replaced by another type.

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

### First publication of a spec or brief

The authoring procedures call the publication entry point; you can run the same steps by hand. From the publishing checkout, `prepare` runs before the initial commit and prints the intent path (or nothing when the source is not eligible). The intent is committed with the source:

```bash
python -m parrot.sdd.jira_auto prepare sdd/specs/<slug>.spec.md --work-kind feature
```

For an enhancement spec the work kind is `enhancement`; for a hotfix brief it is `hotfix`, and the source is the `.brief.md` file. After the push of `<branch>` succeeds, dispatch that published branch:

```bash
python -m parrot.sdd.jira_auto dispatch --ref <branch>
```

Dispatch prints `handled` and exits `0` when nothing is pending, or prints `pending` and exits `1` when a ticket is still outstanding. The ticket key is recorded in the receipt, and the source gets a focused link commit (see Gotchas).

### Two groups from three ledger openings

The worked example below is the one covered by the tests. Three issues are opened from a team with the switch enabled and Jira configured:

| Opening | `discovered_from` | Group |
|---|---|---|
| Issue A | `spec:FEAT-1201` | FEAT-1201 |
| Issue B (concurrent sibling clone) | `task:TASK-1201` | FEAT-1201 |
| Issue C | `review:TASK-1202` | FEAT-1202 |

```bash
wikitoolkit ledger open --discovered-from spec:FEAT-1201 --title "First issue" --body "…"
```

Each opening carries `jira_auto_eligible: true` in its `issue.opened` payload, because the origin repository had the switch enabled and Jira configured when the issue was opened.

When the batches are delivered to the shared destination, the integrator creates **one** group intent per new feature group, not per issue. Issue B adds no intent because FEAT-1201 already has one from issue A. The result is exactly two Bugs:

- `[FEAT-1201] FEAT-1201` — a `Bug` ticket, with the group's dedupe label
- `[FEAT-1202] FEAT-1202` — a `Bug` ticket, with the group's dedupe label

Each group intent lives at `sdd/state/jira-auto/group/<FEAT>.json` on the shared ref, and its receipt at `receipts/group/<FEAT>.json` on `sdd-jira-receipts` shows `status: confirmed` with the key. Dispatch runs after the shared push is verified, so a Jira failure never causes the ledger to redeliver the batch.

### Retry

Any pending intent is retried by dispatching the published ref again. This is the retry command the authoring procedures print when dispatch reports `pending`:

```bash
python -m parrot.sdd.jira_auto dispatch --ref dev
```

Retry only one source by passing its identity (the spec slug, the brief key, or the group FEAT id):

```bash
python -m parrot.sdd.jira_auto dispatch --ref dev --identity FEAT-1201
```

Re-running dispatch never creates a second ticket for a source that already has a confirmed receipt. It only re-attempts the link commit, if that was what failed.

### Inspecting receipts

Each receipt is one JSON file on the `sdd-jira-receipts` journal branch, at `receipts/<namespace>/<identity>.json`. Fetch the branch and read it:

```bash
git fetch origin sdd-jira-receipts
git show origin/sdd-jira-receipts:receipts/spec/<slug>.json
```

The `status` field is one of:

| Status | Meaning |
|---|---|
| `sending` | A claim was written before the Jira request. The outcome is not yet known. |
| `confirmed` | Jira returned the key (or dispatch adopted a matching ticket). `key` is set. |
| `rejected` | The create was refused before a ticket existed. `detail` names the project and type, or records `released by operator`. |

Receipts hold no credentials and no raw Jira payloads.

### Recovery

Find the row that matches what happened, then do the listed action.

| What happened | Receipt after the failure | Safe to do | Action |
|---|---|---|---|
| The Jira search failed (outage, auth) | unchanged | Re-run `dispatch`. No request was sent. | Re-run `dispatch --ref <ref>` later. |
| The search found more than one matching ticket | unchanged | Re-run `dispatch`. No request was sent. | Close or relabel the duplicate in Jira until one match remains, then re-run. |
| The create was refused: unknown issue type, bad template or HTTP 400, or the Jira client was unavailable or unauthorized (401, 403) | `rejected` with `detail` | Re-run once the cause is fixed. No ticket was created. | Correct the type or credential, then re-run `dispatch --ref <ref>`. |
| The create was sent but the response was lost or timed out | `sending` | Re-running `dispatch` is safe: it searches and never sends again while the claim is open. | Re-run `dispatch --ref <ref>`. If it still reports `pending`, check Jira, then use the matching `reconcile` below. Do not create the ticket by hand. |
| Jira has the ticket, but the search cannot find it | `sending` | Only `reconcile` | `reconcile --namespace <ns> --identity <id> --key <KEY>`, then re-run `dispatch`. |
| Jira has no ticket for the claim | `sending` | Only `reconcile` | `reconcile --namespace <ns> --identity <id> --release`, then re-run `dispatch`. This allows the next dispatch to send one new create. |
| The ticket was created but writing the link failed | `confirmed` | Re-running `dispatch` never creates another ticket | Re-run `dispatch --ref <ref>`. Only the link commit is retried. |

`reconcile` is the only way to settle an uncertain claim. It refuses (exit `1`) unless the receipt is `sending`, and it accepts exactly one of `--key` or `--release`. Run it only when no `dispatch` is running for that source, and only after you have checked Jira yourself. The two outcomes are:

```bash
python -m parrot.sdd.jira_auto reconcile --namespace spec --identity <slug> --key NAV-1234
python -m parrot.sdd.jira_auto reconcile --namespace spec --identity <slug> --release
```

`--key` marks the claim `confirmed`; a following `dispatch` links the source. `--release` marks it `rejected` with `released by operator`, so the following `dispatch` may send a new create.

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
- **Historical suppression**: Automatic publication is forward-only. Only a producer running the new creation path stamps an intent: regeneration, approval, decomposition, checkout, import, closeout and manual export never do. `prepare` writes nothing for a spec or brief whose path, or whose current content, already appears in any reachable history (any ref), or that was renamed without being committed. Enabling the switch later does not backfill those sources.
- **Ledger openings are marked at origin**: `jira_auto_eligible: true` is written when an issue is opened, before the batch is sealed or exported. Openings without the marker (legacy, or opened while disabled) stay ineligible when delivered later.
- **A group gets at most one Bug, ever**: when a shared delivery is applied, the destination's complete pre-batch history is checked, including archived and terminal issues. A group already present there (even closed, superseded or archived) never gets a new Bug, and later members or reopenings never make it eligible. If a group's ownership cannot be resolved from history, the group is deferred and re-evaluated on later deliveries rather than guessed. Unassigned issues have no group and never create a Bug.
- **Rejected type is not silently remapped**: a project that rejects a type gets a `rejected` receipt with the project and type in `detail`. An intent whose type is no longer configured is not posted; dispatch never rewrites an intent, so restore the mapping it was prepared with. When the project has no such type at all, changing the mapping does not release the intent: there is no supported way yet to change the type of a published intent. Confirm the type names of your project before the first publication.
- **Independent source linking**: the link to the source (`jira:` in a spec's frontmatter, `jira_issue_key:` in a brief) is a separate commit, `sdd: link <identity> to <KEY>`, pushed to the published ref after the ticket is confirmed. A failed link never causes a second create. If the source has since been removed from the ref, the ticket stays confirmed and unlinked. Group Bugs are not written into any source file, except that a repair brief prepared before publication gets a `**Jira group**:` line when its group Bug is already confirmed. A published repair brief is not updated.
- **Manual export coexists**: `ledger jira push` keeps its Epic and Task labels and semantics. Automatic tickets use separate labels, so the two never match each other. A spec records its automatic key in `jira:` frontmatter, which closeout already reads; a brief records it in `jira_issue_key:`.

## Related

- [Ledger outbox](ledger-outbox.md) — how ledger events (including `issue.linked`) reach `origin/dev`
- [Ledger fix groups](ledger-fix-groups.md) — the `fixgroup:` ids, which are not used as Jira keys
