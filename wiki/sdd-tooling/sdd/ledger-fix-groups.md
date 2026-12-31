---
title: Ledger issue and fix group identifiers
summary: Find issue IDs, source feature IDs and copyable fix groups in ledger listings, and fix a whole group.
---

# Ledger issue and fix-group identifiers (FEAT-934)

## Purpose

`wikitoolkit ledger list` shows three identifiers on every row. Each one answers a different question, and only
two of them can be passed to `/sdd-fix`:

| Identifier | Example | What it names | Selects work in `/sdd-fix`? |
|---|---|---|---|
| Issue ID | `issue:0a1b2c3d4e5f` | One ledger issue. It never changes. | Yes: `/sdd-fix issue:0a1b2c3d4e5f` fixes that issue's whole group. |
| Fix group ID | `fixgroup:f1311c69884d` | The group of **open** issues that share code files, as `ledger plan-fix` groups them right now. | Yes: `/sdd-fix fixgroup:f1311c69884d` fixes exactly that group. |
| Source feature ID | `FEAT-901` | The feature that discovered the issue (its provenance). | No. It is display metadata only. |

The fix group ID is not stored anywhere. Each listing computes it from the current open pool with the same planner
that `/sdd-fix` uses, so a copied group ID names the group that `/sdd-fix` will find, as long as the ledger has not
changed in between.

The source feature ID belongs to each issue on its own. One fix group can hold issues found by different features,
and its rows then show different `feature=` values. No feature ID stands for the whole group.

## Public API

- [`IssueResolution` and `ClosureValidation`](ref:parrot.knowledge.wiki.ledger.resolution_models) — explicit assertions and revision-bound evidence.
- [`collect_resolution_plan` and `record_resolution`](ref:parrot.sdd.scripts.close_resolved_issues) — association and recorded assertions.

- [`enrich_issue_listing` and `render_issue_listing`](ref:parrot.knowledge.wiki.ledger.listing) — add
  `fix_group_id` and `feature_id` to issue rows, and render the text listing with its one-line fix hint.
- [`LedgerService.list_issues`](ref:parrot.knowledge.wiki.ledger.service) — reads one ledger snapshot, applies the
  list filters and returns the enriched rows.
- [`op_ledger_list`](ref:parrot.knowledge.wiki.ledger.operations) — the transport-neutral `ledger_list` operation:
  the same rendered text plus `{"issues": [...]}` data, used by the MCP tool and remote mode.
- [`plan_fix_batch` and `FixGroup.group_id`](ref:parrot.knowledge.wiki.ledger.fix_planner) — the planner whose group
  IDs the listing reuses. The listing never computes its own hash.

## Configuration & Parameters

`ledger list` keeps its options:

| Option | Default | Effect on the identifiers |
|---|---|---|
| `--status open\|claimed\|closed\|superseded\|all` (repeatable) | `open` + `claimed` | Only `open` rows get a group ID. |
| `--kind`, `--severity`, `--about <prefix>` | none | They hide rows but never change a group ID. |
| `--json` | off | Emits the rows with the two extra keys instead of text. |

Each row in `LedgerService.list_issues()` output (and so in `--json`) keeps every existing key and gains two
nullable ones:

```json
{"issue_id": "issue:0a1b2c3d4e5f", "status": "open", "fix_group_id": "fixgroup:f1311c69884d", "feature_id": "FEAT-901"}
```

(Other keys left out here.) The output envelopes stay as they were:

- **Local** `wikitoolkit ledger list --json` prints `{"issues": [...]}` and nothing else: no hint line.
- **Remote** (when the wiki project config sets a remote) `--json` prints the raw MCP result envelope. The rows are
  under `structuredContent.issues`, and `content[0].text` holds the rendered text listing, hint line included.
- The two shapes are left different on purpose; parse each one as what it is. In both, stdout is a single JSON
  document and nothing is printed outside it.

The text listing adds `group=<id|->` and `feature=<id|->` to the end of each row, in that order. IDs are never
shortened, and `-` means "not available". When at least one row shows a group, the listing ends with one hint line.

## Usage Examples

Associating an issue with a task, spec or index does not execute its fix or prove closure. Record a separate
`resolved`, `partial` or `deferred` assertion for each issue. An assertion contains `issue_id`, `outcome`, `reason`,
`task_ids`, full 40-character `commit_shas` and repository-relative `resolution_files`. Validation contains
`head_sha`, `checked_files`, `verdict`, `documentation_only`, `artifacts` and `review`; artifacts and review are
evidence references. Missing legacy evidence is reported, not inferred. A claimed issue also requires a claim binding
for the index `feature_id`; unbound claims, including older ones, are refused.

Inline fixes use an ignored `sdd/state/.brief/<run_id>/closure.index.json`, created exclusively with `type` set to
`inline`, `feature_id` set to `inline:<run_id>`, `base_branch`, `claim_actor`, `ledger_issues`, `tasks: []` and
`issue_resolutions: {}`. Never stage it. It is local to the run; preparation preserves the evidence needed for retry
after the worktree is removed. Index-only follow-ups can associate issues but do not by themselves prove a fix.

```bash
parrot sdd closeout resolve-issues --action record-resolution --worktree "$WORKTREE_PATH" --index "$INDEX" --resolution-file "$RESOLUTION"
parrot sdd closeout resolve-issues --action plan --worktree "$WORKTREE_PATH" --index "$INDEX" --base "origin/$BASE_BRANCH"
```

Inspect each candidate's reason codes. Partial and deferred assertions remain open, even after integration. Plan is
read-only; omitted `--action` is also preview. Exit 2 means invalid input, 3 conflict or blocked, and 4 pending;
inspect the JSON report and recover each issue individually. Event delivery and Jira are independent outcomes.

The identifiers below are **samples** from a synthetic ledger, rendered by the delivered `render_issue_listing`.
They are not issues in any real ledger.

```text
$ wikitoolkit ledger list
issue:0a1b2c3d4e5f [major] open Order total skips discounts (bug) group=fixgroup:f1311c69884d feature=FEAT-901
issue:2c3d4e5f6071 [minor] open Price list ignores currency (feature_gap) group=fixgroup:f1311c69884d feature=FEAT-902
issue:4e5f60718293 [minor] claimed Cancel leaves a stale reservation (bug) — claimed by agent:sdd-fix:1a2b3c4d group=- feature=FEAT-905
issue:1b2c3d4e5f60 [low] open Duplicate rounding helper (tech_debt) group=fixgroup:f1311c69884d feature=FEAT-900
issue:3d4e5f607182 [low] open Unused settings module (tech_debt) group=fixgroup:c055f8d0d3e2 feature=-
Fix a group: $sdd-fix <fixgroup:id> (all open members; list filters do not limit the fix).
```

Here three open issues share files (`orders.py` links the first two, `pricing.py` links the second and third), so
they form one group, `fixgroup:f1311c69884d`, even though three features found them. The claimed issue has no
group. The last issue's provenance (`mystery:import`) is not a form the listing can resolve, so it shows
`feature=-`, but it is still open and forms a group on its own.

To fix the whole group, copy the full `group=` value into the fix workflow on your host:

```text
/sdd-fix fixgroup:f1311c69884d      # Claude Code and Antigravity
$sdd-fix fixgroup:f1311c69884d      # Codex
```

The workflow loads a fresh, unfiltered `wikitoolkit ledger plan-fix --json` plan, checks that `planner_version` is
`"2"`, and selects the one group whose `group_id` is exactly the copied value:

```python
matches = [g for g in plan["groups"] if g["group_id"] == target]
```

No match means the ID is stale. The workflow claims nothing and asks you to run `ledger list` again. More than one
match means the plan is malformed, and the workflow stops before any claim. With exactly one match it schedules
every issue of the group and nothing else.

Plan contract version `"2"` (FEAT-965) adds two keys to every group: `execution` (`inline` or `delegated`) and
`execution_reason`. They say who builds the fix, and they do not change which issues a group holds or its ID. A
Fast-lane group whose issues are all of kind `lint` is `inline`: `/sdd-fix` fixes it in the invoking session. Every
other group is `delegated` to a detached worker. `lint` is a ledger issue kind for findings that the repository's
configured linter fixes by itself; like `tech_debt`, it can take the Fast lane. See
[Delegated fix lane](delegated-fix-lane.md).

The issue forms still work as before: `/sdd-fix issue:2c3d4e5f6071` selects the same group through one of its
members, and `/sdd-fix --top N` and the picker are unchanged.

## Gotchas

- **Filters hide rows, not group members.** The group ID comes from the whole open pool before any display filter.
  With the sample ledger above, `wikitoolkit ledger list --kind tech_debt` shows only
  `issue:1b2c3d4e5f60 … group=fixgroup:f1311c69884d` and `issue:3d4e5f607182 … group=fixgroup:c055f8d0d3e2`.
  Fixing `fixgroup:f1311c69884d` still schedules all three members, including the hidden `bug` and `feature_gap`
  issues. The hint line says so: list filters do not limit the fix.
- **A membership change changes the ID.** The ID is a hash of the group's members. When an issue is opened, claimed,
  closed or superseded, the groups it touches get new IDs. In the sample, once `issue:2c3d4e5f6071` is claimed,
  the two remaining linked issues become `fixgroup:2929c1b83325`, and the old `fixgroup:f1311c69884d` matches
  nothing. `/sdd-fix` then does nothing and asks for a fresh listing. It never falls back to a "close enough" group.
- **Only open rows have a group.** Claimed, closed and superseded rows show `group=-` (`fix_group_id: null`); they
  are not part of the ready-work pool. No historical group ID is kept for them. An open row the planner rejects
  (for example an unknown kind) also has no group.
- **Source feature resolution.** `discovered_from: spec:FEAT-<n>` gives `FEAT-<n>` directly, even when that feature
  has no task index or is already complete. `task:TASK-<n>` and `review:TASK-<n>` look the task up in the shared
  checkout's `sdd/tasks/index/*.json` and use the owning index's `feature_id`. Anything else shows `feature=-`.
  The listing never guesses an owner from the title, the `about` paths or neighbouring issues.
- **Ambiguous or unreadable task indexes.** A task ID that two different features claim gets no feature (`-`) and
  logs a warning; several indexes naming the same feature are fine. Missing, unreadable or malformed index files
  are skipped, so they never make `ledger list` fail. The indexes are scanned at most once per listing, and only
  when a shown row has a task or review source.
- **The feature ID is not a selector.** `/sdd-fix FEAT-901` is not a group target, and a group target is never read
  as an issue ID (it does not go through `normalize_issue_id()`). Copy the whole `fixgroup:` value: lowercase,
  12 hex digits, no shortening.
- **Group targets take no filters.** `/sdd-fix fixgroup:<id>` combined with `--kind`, `--severity`, `--top` or
  `--lane` is refused before any claim, because the group's full membership and its computed lane are used.
- **Claims are still per issue.** Selecting a group only schedules its members. Each issue is claimed on its own; an
  issue whose claim fails (another session holds it) is dropped, and the scope is never widened afterwards. Closing
  requires an explicit resolved assertion, verified evidence, integration proof and a matching claim binding.
  Unfinished issues must be accounted for individually: hand off, release under the ownership guard, or report a blocker.
- **Listing remotely, fixing locally.** In remote mode, `ledger list` shows the remote ledger's groups and never
  reads the local ledger or task indexes. `/sdd-fix` always plans against the ledger it runs on; there is no remote
  fix execution. A group ID copied from a remote listing only matches when the local ledger has the same open pool;
  otherwise it is a no-op like any stale ID.
- **Upgrade together.** Older hosts may not enforce revision guards. Coordinate upgrades of all hosts sharing the
  ledger; these guards are not distributed leases. Unknown activity is not proof of abandonment, and a pending
  closure or delivery must be reconciled before treating work as finished.

## Related

- [Delegated fix lane](delegated-fix-lane.md) — how a selected group is handed to a detached worker.
- [Ledger outbox](ledger-outbox.md) — delivery of recorded ledger events to the base branch.
