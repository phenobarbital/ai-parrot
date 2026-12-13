---
id: FEAT-986
title: "Ledger → Jira sync: one Epic per feature group, one Task per ledger issue, Jira Task finished when the ledger issue closes"
slug: wikitoolkit-ledger-sync-jira
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-07
  summary_oneline: "Sync ledger issue groups to Jira (ticket per feature group, task per issue) and finish the Jira task when the ledger issue closes"
overall_confidence: high
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, sdd-tooling]
tags: [ledger, jira, wikitoolkit, sync, sdd-done]
research_state: sdd/state/FEAT-986/
created: 2026-12-07
updated: 2026-12-07
---

# FEAT-986 — Ledger → Jira sync: one Epic per feature group, one Task per ledger issue

> **Mode**: enrichment
> **Confidence**: high (medium before Q&A; all five product forks were resolved by the user)
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-986/`](../state/FEAT-986/)

---

## 0. Origin

> wikitoolkit-ledger-sync-jira -- add a "wikitoolkit ledger export --jira" to sync groups of issues
> directly to Jira, the idea is syncing not by issue but by groups of feature and create a jira ticket
> by group of issues, with jira tasks by issue, then when an issue is closed in ledger, also mark that
> jira task as finished

**Initial signals**:
- Verbs: "add", "sync", "create", "mark … finished" → feature-shaped (enrichment).
- Named entities: `wikitoolkit ledger export`, `--jira`, issue groups "by feature", Jira ticket per group, Jira task per issue, ledger close.
- Acceptance criteria provided: no (three implicit: group-level ticket, issue-level task, close propagation).

> **Note on the command name.** The request names `ledger export --jira`. Research found that `ledger export`
> already writes the `sdd/ledger/issues.jsonl` snapshot that `/sdd-done` depends on (F002), and the user chose a
> dedicated `wikitoolkit ledger jira` subgroup instead (§5, U1).

---

## 1. Synthesis Summary

The work ledger has everything needed to group issues by feature, but nothing to talk to Jira. Every issue row
already carries a stable `feature_id` derived by `enrich_issue_listing` (served by `LedgerService.list_issues`),
whereas the only other grouping, `fixgroup:` from `group_issues`, hashes its membership and changes on the very
close event this feature must sync (F004). The issue model has no external-key field, but the event vocabulary
already reserves an unused `issue.linked` kind (`LedgerEventKind`), and every `issue.*` event is shared with all
clones through `is_shareable` (F001, F008). That event is therefore the place to record "issue → Jira Task (under
Epic)". Closes reach the ledger through four paths: the CLI (`ledger_close`), the MCP tool, `/sdd-done`
(`close_resolved_issues`), and events synced in from other machines. They all converge on
`LedgerIndex.close_issue`, which has no hook and runs in a writer transaction (F003). So "finish the Jira Task on
close" becomes a reconciliation step: `ledger jira push` runs it, and `/sdd-done` runs it automatically. Jira
writes come from `JiraToolkit` (`jira_create_issue` with `parent`, `jira_search_issues`, `jira_transition_to`)
through a lazy import, because the core `JiraInterface` is read-only (F005, F006).

---

## 2. Codebase Findings

> Grounded in `sdd/state/FEAT-986/findings/F001`–`F014` (25 lane findings merged into 12, plus 2 follow-ups).
> 146 citation checks: 141 verified, 4 stale, 1 missing (moved) — see §7.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | `ledger` | 3363-3366 | `wikitoolkit ledger` click group (25+ subcommands; `sync` taken) — the new `jira` subgroup mounts here | F002 |
| 2 | `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | `ledger_export` | 3764-3781 | existing snapshot exporter — stays as is | F002 |
| 3 | `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | `ledger_close` | 3599-3632 | CLI close path (remote-proxied or local) | F002, F003 |
| 4 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | `LedgerEventKind` | 7-24 | declares `issue.linked` — no producer, no reducer | F001 |
| 5 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | `IssueOpenedPayload` | 35-41 | issue fields; no external-tracker key | F001 |
| 6 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | `IssueClosedPayload` | 69-72 | reason / closed_by / resolved_by → Jira closing comment | F001 |
| 7 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | `LedgerIndex.apply_event` | 155-176 | pure reducer; ignores unknown kinds → needs `_apply_issue_linked` | F001 |
| 8 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | `LedgerIndex.close_issue` | 566-616 | close transaction (`ledger_transaction("ledger.close")`) | F003 |
| 9 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | `LedgerService.close_issue` | 513-517 | delegate for every local close; no hook | F003 |
| 10 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | `_issue_dict` | 139-154 | public issue row; would expose the Jira key | F001 |
| 11 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | `LedgerService.list_issues` | 381-425 | rows with `feature_id` for any status set — exporter input | F004, F014 |
| 12 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py` | `enrich_issue_listing` | 35-67 | derives the stable `feature_id` | F004 |
| 13 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | `group_issues` | 105-163 | `fixgroup:` ids hash membership — not a Jira key | F004 |
| 14 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py` | `is_shareable` | 73-75 | `issue.*` events travel to every clone | F008 |
| 15 | `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py` | `JiraToolkit.jira_create_issue` | 2690-2877 | async create with `parent`, labels, issuetype | F006 |
| 16 | `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py` | `JiraToolkit.jira_transition_to` | 2371-2459 | walks the workflow to a target status | F006 |
| 17 | `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py` | `JiraToolkit.jira_search_issues` | 3720-3938 | JQL label lookup before create | F006 |
| 18 | `packages/ai-parrot/src/parrot/interfaces/jira/client.py` | `JiraInterface` | 54-65, 102, 175-191 | core LLM-free client — read-only | F005 |
| 19 | `packages/ai-parrot/src/parrot/flows/dev_loop/nodes/base.py` | `transition_issue_with_candidates` | 255-328 | candidate-transition precedent | F011 |
| 20 | `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | `close_resolved_issues` | 155-251 | `/sdd-done` close step; never raises | F003 |
| 21 | `.claude/commands/sdd-tojira.md` | `5. Create Subtasks` | 275-330 | parent + child-per-unit dedupe recipe | F007 |
| 22 | `packages/ai-parrot/src/parrot/sdd/config.py` | `SddConfig` | 48 (class); 58-59 | `issue_tracker` / `jira_host`; `extra="forbid"` | F012 |
| 23 | `packages/ai-parrot-tools/src/parrot_tools/jira_cli.py` | `_load_fresh_token` | 101-126 | per-user OAuth route (not chosen, U5) | F013 |

### 2.2 Constraints Discovered

- **`ledger export` and `ledger sync` are taken.** `export` writes the issues.jsonl snapshot (`/sdd-done` relies
  on it); `sync` rebuilds the index from the event log. *Implication*: the Jira sync gets its own `ledger jira`
  subgroup, and both existing commands stay as they are. *Evidence*: F002
- **Reducers are pure; closes run in a writer transaction.** *Implication*: no Jira call inside a reducer or a
  `ledger_transaction`. Jira work happens outside them, and only its result (the link) is recorded as an event.
  *Evidence*: F001, F003
- **New events go through `append_durably`** (FEAT-919). *Implication*: the `issue.linked` writer uses the same
  path. *Evidence*: F009
- **Closing never fails `/sdd-done`.** *Implication*: Jira errors (auth, network, missing transition) are reported
  per issue and never raised. *Evidence*: F003
- **Four close paths: CLI, MCP, `/sdd-done`, and events synced from other machines.** *Implication*: a CLI-only
  hook cannot keep Jira in step; the fix is reconciliation (issue closed in the ledger, Task linked and not done
  in Jira → transition it). *Evidence*: F002, F003, F008
- **Grouping by `fixgroup:` is unstable; `feature_id` is stable and also set on closed rows.** *Implication*: the
  Epic key is the `feature_id`. *Evidence*: F004
- **Volume.** On 2026-12-07 there were 335 open/claimed issues across 112 features, plus 65 open issues with
  `feature_id: null` (lint 63 and review 60 among all null rows). *Implication*: a first full push creates ~113
  Epics and ~335 Tasks, so a dry run and scope filters are required. *Evidence*: F014
- **The shared log spreads link events only after it is exported and committed.** *Implication*: the link event
  is the primary mapping, and a stable Jira label searched by JQL before every create is the second guard
  against duplicates between machines. *Evidence*: F008
- **Core reaches ai-parrot-tools only through lazy imports; `JiraInterface` is read-only.** *Evidence*: F005, F006
- **Credentials.** JiraToolkit (`_cfg("JIRA_INSTANCE")` at jiratoolkit.py:938; its docstring still says
  `JIRA_SERVER_URL`), `JiraInterface` and `/sdd-tojira` all read the `JIRA_INSTANCE` family. No URL or secret
  may be written to the committed event log. *Evidence*: F005, F006, F007, F008
- **`SddConfig` is `extra="forbid"`** and has no project, issue-type or transition fields, so the `jira` block
  is a schema change. *Evidence*: F012
- **Transition names differ per Jira project.** Reaching "done" needs `jira_transition_to` with a workflow path,
  or a list of candidate transitions. *Evidence*: F006, F011

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched |
|--------|------|---------|---------|
| `5a4b9cd20f` | 2026-12-02 | feat(featgroup-ledger-issue): TASK-5862 — group-aware ledger CLI | `wiki/cli.py`, `ledger/operations.py`, `test_cli_ledger_groups.py` |
| `3d9ca9d9c8` | 2026-12-02 | feat(featgroup-ledger-issue): TASK-5860 — `ledger/listing.py` (feature_id) | `ledger/listing.py`, `test_ledger_listing.py` |
| `ddcc875a00` | 2026-12-01 | feat(ledger-service-fixes-2): TASK-5800 — every async append via append_durably | `ledger/service.py` |
| `cd54e4b7d7` | 2026-11-03 | feat(parrot-installer): TASK-5120 — ledger close/unclaim respect the claimant | `wiki/cli.py` |
| `953b02ab24` | 2026-10-31 | fix(delegated-auth-connections): JiraToolkit per-principal client isolation | `jiratoolkit.py` |
| `267c66b240` | 2026-10-22 | feat(ledger-shared-event-log): TASK-4416 | `ledger/shared_log.py`, `wiki/cli.py` |

No earlier ledger→Jira work exists, and no unmerged branch touches the ledger (F010). *Evidence*: F002, F006, F009, F010

---

## 3. Probable Scope

### What's New

- **Ledger→Jira exporter** (`ledger/` package, e.g. `jira_export.py`): groups open/claimed issues by
  `feature_id`. It resolves or creates one **Epic per feature** and one **"Ledger — unassigned" Epic** for
  `feature_id: null`, creates one **Task per unlinked issue** under its Epic, records each link, then reconciles
  closes. *If not built*: the core request (group-level ticket plus a task per issue) stays manual.
- **`IssueLinkedPayload` + `LedgerIndex._apply_issue_linked`.** The payload holds the system, Task key, Epic key
  and group key. The Jira key also goes on the issue state and in `_issue_dict`, and each group's Epic key rides
  on its children's link events. *If not built*: there is no durable shared mapping, so re-runs and other
  machines create duplicates, and the close pass cannot find the Task.
- **`wikitoolkit ledger jira` subgroup.** `push` takes a feature filter, `--dry-run` and a close-only mode;
  `status` reports linked, unlinked and drifted issues. *If not built*: there is no entry point, and the first
  unscoped run creates ~113 Epics and ~335 Tasks with no preview.
- **Close reconciliation in `push`.** For every linked issue that is closed or superseded in the ledger, move
  the Task to its done status and comment with `closed_reason` / `resolved_by`. *If not built*: "mark that Jira
  task as finished" is unmet.
- **`/sdd-done` integration.** After its close step, `/sdd-done` runs the close-only reconciliation for the
  feature, best-effort and never failing. *If not built*: the main close path leaves Jira Tasks open until a
  manual push.
- **Jira writer adapter.** A small protocol (create, search, transition, comment) backed by a lazily imported
  `JiraToolkit` built from the JIRA_* service-account credentials. *If not built*: core cannot write to Jira.
- **`jira` block in `SddConfig` / `sdd/config.json`.** Project key, Epic/Task issue types, done status or
  transition candidates, unassigned-Epic title and label prefix. *If not built*: the project and workflow have to
  be hard-coded.

### What Changes

- **`packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`::`ledger`**: mount the `jira` subgroup. *Evidence*: F002
- **`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`**: add `IssueLinkedPayload`. *Evidence*: F001
- **`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`::`LedgerIndex.apply_event`**: dispatch
  `issue.linked` to the new reducer. *Evidence*: F001
- **`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`::`_issue_dict` / `LedgerService`**: expose
  the key; add a link writer that uses `append_durably`. *Evidence*: F001, F003, F009
- **`packages/ai-parrot/src/parrot/sdd/config.py`::`SddConfig`**: new `jira` sub-model (schema change).
  *Evidence*: F012
- **`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` and the `/sdd-done` skill twins**: call
  the close-only reconciliation after closing; never raise. *Evidence*: F003, F007

### What's Untouched (Non-Goals)

- `wikitoolkit ledger export` stays the snapshot writer (U1).
- Close semantics and the close transaction: no network call is added to `LedgerIndex.close_issue`.
- `shared_log` export/import: link events use the existing path unchanged.
- `fix_planner` / `plan-fix` grouping (`fixgroup:` ids keep selecting work).
- `/sdd-tojira` and its spec-level Story are not reused as the feature Epic (U2). `JiraToolkit` is used, not
  changed.
- Deferred: an immediate Jira call after every local close. Build it only if waiting for the next push or
  `/sdd-done` proves too slow; it would cover only local closes anyway.
- Deferred: closing the Epic when all its Tasks are done. Build it if teams want feature tickets to close
  themselves.
- Deferred: Jira→ledger back-sync. Build it if Jira becomes the place issues are resolved.
- Deferred: exporting the 1052 already-closed historical issues. Build it if Jira reporting needs the history.
- Deferred: an MCP tool or `parrot sdd` wrapper. Build it if agents, rather than people, should trigger the sync.
- Deferred: reusing a spec's `/sdd-tojira` Story as the parent. Build it if spec Stories and ledger Tasks should
  share one ticket.

### Patterns to Follow

- Parent plus one child per unit, an `[id]` summary prefix, dedupe before create, and stop on an ambiguous
  match. *Evidence*: F007
- A Jira close that never raises: comment first, then try candidate transitions (`DevLoopCloseNode`).
  *Evidence*: F011
- Lazy import of the Jira client inside the command, with auth and dependency errors mapped to
  `ClickException` (`ingest-jira`). *Evidence*: F005
- Report per issue and never raise (`close_resolved_issues`). *Evidence*: F003
- Group-scoped CLI tests modeled on `test_cli_ledger_groups.py`. *Evidence*: F009

### Integration Risks

- **Duplicate Tasks when two machines push before the shared log syncs.** Mitigation: search JQL for a stable
  label (`ledger-issue-<hash>`) before every create, and write the link event right after the create.
  *Evidence*: F008, F006
- **No transition reaches "done" in some project.** Mitigation: a workflow path or candidate list in the `jira`
  block, and a per-issue "no matching transition" report. *Evidence*: F011, F006
- **Epic → Task parenting.** JiraToolkit documents `parent` for "stories under epics"; verify that the target
  project accepts `parent` on Tasks, and fall back to the Epic Link field if not. *Evidence*: F006
- **First-run volume and noisy buckets** (~113 Epics, ~335 Tasks; lint and review make up most of the
  unassigned Epic). Mitigation: dry run plus scope filters. *Evidence*: F014
- **Cross-subsystem config.** The ledger (`parrot.knowledge.wiki`) would read `SddConfig` (`parrot.sdd`), and
  wikitoolkit also runs without git. Mitigation: load the `jira` block lazily, only in the `ledger jira`
  commands, with a clear error when it is missing. *Evidence*: F012
- **ai-parrot-tools missing where wikitoolkit runs.** Mitigation: lazy import with an actionable error.
  *Evidence*: F006

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | `ledger export` already exists and writes the issues.jsonl snapshot | F002 | high | read + probe (cli.py:3764) |
| C2 | `ledger sync` is already a different command | F002 | high | probe (cli.py:4134) |
| C3 | A ledger issue has no external-tracker field | F001 | high | payload + `_issue_dict` read; "jira" absent from `ledger/` |
| C4 | `issue.linked` is declared but never produced or reduced | F001 | high | probe: events.py:14, absent from index.py |
| C5 | Closing has no hook and converges on `LedgerIndex.close_issue` in a transaction | F003 | high | read + probe (index.py:592) |
| C6 | Closes from other machines arrive only as imported events | F003, F008 | medium | inferred from the import + reducer design; import path not traced line by line |
| C7 | `fixgroup:` ids are unstable membership hashes | F004 | high | probe (fix_planner.py:152) + FEAT-934 spec |
| C8 | `feature_id` is stable and the right group key | F004 | high | `enrich_issue_listing` + live list on closed rows |
| C9 | 335 open/claimed in 112 features; 65 open with no feature | F014 | high | live run, 2026-12-07 (point in time) |
| C10 | JiraToolkit has async create-with-parent, search, comment and transition, and is `to_thread`-safe | F006 | high | signatures probe-verified; 24 `to_thread` sites |
| C11 | The core `JiraInterface` cannot create or transition issues | F005 | high | probe: no create/transition in `interfaces/jira/` |
| C12 | An `issue.linked` event reaches every clone through the shared log | F008 | high | `is_shareable` read + probe |
| C13 | All Jira consumers read `JIRA_INSTANCE`-style credentials | F005, F006, F007 | medium | probe at jiratoolkit.py:938; token key names not checked one by one |
| C14 | `/sdd-tojira` already encodes the parent/child dedupe recipe | F007 | high | both twins read |
| C15 | `transition_issue_with_candidates` is a reusable precedent | F011 | medium | lives in `parrot.flows.dev_loop`; reuse means a cross-subsystem import or lifting it |
| C16 | Only reconciliation covers closes from every path | F002, F003, F008 | medium | design inference from C5 + C6, accepted by the user (U4) |
| C17 | `SddConfig` has no Jira project or issue-type settings and rejects unknown keys | F012 | high | probe (config.py:48, :51) |
| C18 | There is no earlier ledger→Jira work and no conflicting branch | F010 | high | origin/dev log + unmerged-branch scan |
| C19 | A spec's `/sdd-tojira` Story could be the parent | F007 | low | hierarchy rules unverified; no longer relevant after U2 (own Epics) |

Distribution: **14** high, **4** medium, **1** low.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **U1 — Command surface: `ledger export --jira` or a `ledger jira` subgroup?** *Resolved*: a `ledger jira`
  subgroup, `wikitoolkit ledger jira push|status`; `ledger export` stays snapshot-only.
  *Resolves claims*: C1, C2
- [x] **U2 — What hierarchy should a feature group become in Jira?** *Resolved*: Epic + Task: a new Epic per
  feature and a Task per issue, independent of `/sdd-tojira` (no Story reuse). *Resolves claims*: C14, C19
- [x] **U3 — What happens to issues with no feature?** *Resolved*: one catch-all parent, a single "Ledger —
  unassigned" Epic. *Resolves claims*: C9
- [x] **U4 — When is the Jira Task finished after a ledger close?** *Resolved*: reconciliation plus `/sdd-done`.
  Each `ledger jira push` finishes the Tasks of closed issues, and `/sdd-done` runs that step automatically after
  closing its issues. *Resolves claims*: C5, C16
- [x] **U5 — Identity and config?** *Resolved*: a service account plus `sdd/config.json`. Credentials come from
  JIRA_* env/navconfig; the project key, issue types and done transitions go in a new `jira` block of
  `sdd/config.json`. *Resolves claims*: C13, C17

### Unresolved (defer to spec / implementation)

- [ ] **Does the target Jira project accept `parent` on a Task under an Epic, or is the Epic Link field
  needed?** *Owner*: tbd (spec). *Blocks claims*: none critical. *Plausible answers*: a) `parent` works
  (team-managed or a recent company-managed project) · b) Epic Link custom field.
- [ ] **Which transition reaches "done" in the target project?** That is, the default candidate list or
  workflow path for the `jira` block. *Owner*: tbd (spec). *Plausible answers*: a) "Done" · b) "Resolved" ·
  c) a workflow path such as `To Do > In Progress > Done`.
- [ ] **What does a superseded ledger issue become in Jira: "Done" or "Won't Do"?** *Owner*: tbd (spec).

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-986`** — *Rationale*: localization is probe-verified (141 of 146 citations) and all five
product forks are resolved, so the scope is clear. The remaining medium claims (C6, C13, C15, C16) and the three
open questions above get settled at spec time.

### Alternatives

- **`/sdd-brainstorm FEAT-986`** if you want to compare adapter placements: a lazy JiraToolkit import, new write
  methods on the core `JiraInterface`, or an exporter that lives in ai-parrot-tools.
- **`/sdd-tojira`** after the spec exists, if the feature itself should be tracked in Jira.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-986/state.json` |
| Source (raw) | `sdd/state/FEAT-986/source.md` |
| Research plan | `sdd/state/FEAT-986/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-986/findings/F001-*.md` … `F014-*.md` (lane originals in `findings/.audit/`) |
| Citation probe sheet | `sdd/state/FEAT-986/citation_probe_sheet.json` |
| Synthesis (JSON) | `sdd/state/FEAT-986/synthesis.json` |
| Synthesis reasoning | `sdd/state/FEAT-986/synthesis.thinking.log` (local only — `*.log` is gitignored) |

**Budget consumed** (default profile, three parallel lanes):
- Files read: 16 / 40
- Grep calls: 22 / 25
- Git calls: 10 / 10
- Wall time: over the 300 s profile (the wiki lane took 408 s against a 255 s slice; merge, follow-ups and gates
  took longer). All planned queries ran.
- Truncated: **no**

**Citation check**: 146 checks across 4 probes. 141 verified; 4 stale (the JiraToolkit docstring at
jiratoolkit.py:800, line drift in `sdd/config.py`, two harmless two-line matches); 1 missing (`docs/auth/jira-credential-ownership.md` moved to
`wiki/integrations/auth/jira-credential-ownership.md`). Three "missing" symbol checks on module-level
assignments were confirmed with text searches instead.

**Mode determination**: `auto` → resolved to `enrichment` (additive verbs, no negation).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara (with Claude Code) |
