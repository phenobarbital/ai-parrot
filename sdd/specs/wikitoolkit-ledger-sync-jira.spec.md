---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, sdd-tooling]
tags: [ledger, jira, wikitoolkit, sync, sdd-done]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/ledger-jira-sync.md]
  api_modules: [parrot.knowledge.wiki.ledger.jira_export]
---

# Feature Specification: Ledger → Jira sync (Epic per feature, Task per ledger issue)

**Feature ID**: FEAT-986
**Date**: 2026-12-07
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

The work ledger groups issues by feature, but nothing sends them to Jira. Every issue row already carries a
stable `feature_id` (derived by `enrich_issue_listing`, served by `LedgerService.list_issues`), so the grouping
exists. What is missing is the Jira side: one ticket per feature group, one Jira task per ledger issue, and the
Jira task marked finished when the ledger issue closes.

Three facts shape the solution:

- A ledger issue has no external-tracker field. The event vocabulary already reserves an unused `issue.linked`
  kind, and every `issue.*` event is shared with all clones through the shared log. That event is the place to
  record "issue → Jira Task (under Epic)".
- Closes reach the ledger through four paths: the CLI, the MCP tool, `/sdd-done`, and events synced in from
  other machines. They all converge on `LedgerIndex.close_issue`, which has no hook and runs in a writer
  transaction. A hook on one path cannot keep Jira in step, so finishing the Jira Task is a reconciliation step.
- The core `JiraInterface` is read-only. Jira writes come from `JiraToolkit` in ai-parrot-tools, which core may
  reach only through a lazy import.

### Goals

- **G1** — `wikitoolkit ledger jira push` creates one Jira Epic per ledger feature group (`feature_id`) and one
  Jira Task per open or claimed ledger issue under that Epic.
- **G2** — Issues with no feature go under one catch-all Epic ("Ledger — unassigned").
- **G3** — Each issue → Task mapping is recorded as an `issue.linked` ledger event, so re-runs and other clones
  never create a second Task for the same issue.
- **G4** — Each push finishes the Jira Task of every linked issue that is closed or superseded in the ledger, and
  comments it with the close reason.
- **G5** — `/sdd-done` runs that close reconciliation automatically after it closes its issues. A Jira failure
  never fails `/sdd-done`.
- **G6** — A first run is safe: `--dry-run` previews every action without calling Jira, and `--feature` /
  `--issue` limit the scope.
- **G7** — `wikitoolkit ledger jira status` reports, without calling Jira, what is linked, unlinked and pending
  a finish.
- **G8** — The Jira project, issue types, done statuses and labels come from a new `jira` block in
  `sdd/config.json`. Credentials come from the existing `JIRA_*` service-account settings and are never written
  to the ledger.

### Non-Goals (explicitly out of scope)

- `wikitoolkit ledger export` stays the snapshot writer and `ledger sync` stays the index rebuild (U1).
- No network call is added to `LedgerIndex.close_issue`, to any reducer, or inside any `ledger_transaction`.
- `shared_log` export/import is unchanged: link events travel through the existing path.
- `fix_planner` / `plan-fix` grouping is unchanged (`fixgroup:` ids are membership hashes and change on close,
  so they are not used as a Jira key).
- `/sdd-tojira` and its spec-level Story are not reused as the feature Epic (U2). `JiraToolkit` is used, not
  changed.
- The `/sdd-done` command text is unchanged: the reconciliation lives in `close_resolved_issues`, which
  `/sdd-done` already runs.
- Deferred: an immediate Jira call after every local close — build it only if waiting for the next push or
  `/sdd-done` proves too slow; it would cover only local closes anyway.
- Deferred: closing the Epic when all its Tasks are done — build it if teams want feature tickets to close
  themselves.
- Deferred: Jira → ledger back-sync — build it if Jira becomes the place issues are resolved.
- Deferred: exporting already-closed historical issues that were never linked — build it if Jira reporting
  needs the history.
- Deferred: an MCP tool or `parrot sdd` wrapper for the push — build it if agents, not people, should trigger it.
- Deferred: reusing a spec's `/sdd-tojira` Story as the parent — build it if spec Stories and ledger Tasks should
  share one ticket.
- Deferred: mapping ledger severity to Jira priority, and feature titles in the Epic summary — build them if the
  Jira board needs them for triage.
- Deferred: concurrent Jira calls — build it if a full push (about 450 creates) is too slow sequentially.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c11cf7328ec1b3cc81f13cb9810a69366092ff3a8eb8e3d486af4327ec4d9f47 evaluation_digest=sha256:a644aff99f73c328a03724df1af1956297932d1b742eab3b01b056f71131131f rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A new `wikitoolkit ledger jira` click subgroup with two commands, `push` and `status` (U1).

`push` reads every issue row from `LedgerService.list_issues` (all four statuses) and builds a plan with a pure
function, `plan_sync`:

- an **open or claimed** issue with no link → `create` (a Task under its group's Epic);
- a **closed or superseded** issue that is linked and not yet marked done → `finish`;
- everything else → no action. A closed issue that was never linked is not exported.

The group key is the row's `feature_id`, or `unassigned` when it is null (U2, U3). `push` then executes the plan
sequentially, outside any ledger transaction:

1. **Epic.** The group's Epic key is taken from an existing link event of any issue in the group. If there is
   none, `push` searches Jira for the group label (`<prefix>-feature-FEAT-<NNN>` or `<prefix>-unassigned`). One
   match is reused; no match creates the Epic; more than one is an error for every issue in that group.
2. **Task.** `push` searches Jira for the issue label (`<prefix>-issue-<12 hex>`). One match is linked without
   creating anything; no match creates the Task with summary `[<12 hex>] <title>`; more than one is an error.
3. **Link.** Right after the create (or the match), `push` records `issue.linked` through
   `LedgerService.link_issue`. The event carries the Task key, the Epic key and the group — never a URL or a
   credential.
4. **Finish.** For a `finish` action, `push` tries each configured status in order with
   `JiraToolkit.jira_transition_to` until one succeeds; a `ValueError` (no path to that status) or a client error
   with HTTP 400 (e.g. the transition screen requires a field) moves on to the next status. Only once a status is
   reached does it comment the Task with the ledger `closed_reason` / `resolved_by`. On success it records a second
   `issue.linked` event with `done: true`, so later runs skip the issue. *Amended 2026-12-08 (`issue:6c33836fdab3`,
   TASK-6245): the original order, comment then transition, re-posted the comment on every run that could not
   reach a status, and a non-`ValueError` transition failure stopped the walk.*

The link event is the primary mapping; the label search is the second guard for two machines pushing before the
shared log is synced (U4, U5).

*Amended 2026-12-08 (review follow-ups):* the writer does not post a close comment the Task already carries
(`issue:1b2bd45d3145`); the `/sdd-done` Jira call has a 300 s limit (`issue:9547ecaa0a80`); a brief's close, which
happens outside `close_resolved_issues`, is followed by its own close-only push (`issue:ee9dd2728fbb`), so the
non-goal about unchanged `/sdd-done` text no longer applies to the brief lane.

Every Jira failure is reported per issue and never raised. The one exception is an authentication failure: it
stops the run, and the remaining actions are reported as `skipped`.

`status` renders the same plan as counts per group. It makes no Jira call.

`/sdd-done` integration (U4): `close_resolved_issues` already runs `wikitoolkit ledger <args>` through an
injectable runner. After its close loop, when `sdd/config.json` has a `jira` block and at least one issue was
closed, it runs `ledger jira push --close-only --json --issue <id>…` for the issues it just closed and stores the
result in its report. It never raises.

Configuration (U5): a new optional `jira` block in `sdd/config.json` (`SddConfig.jira`). It also settles the
three questions the proposal left open by making each one a setting with a default:

| Setting | Default | Answers |
|---|---|---|
| `project` | *(required)* | which Jira project receives the Epics and Tasks |
| `epic_issue_type` / `task_issue_type` | `Epic` / `Task` | U2 |
| `parent_field` | `parent` | `parent` vs. an Epic Link custom field (`customfield_NNNNN`) |
| `done_statuses` | `["Done"]` | which status finishes a Task; tried in order |
| `superseded_statuses` | `null` → same as `done_statuses` | what a superseded issue becomes (e.g. `["Won't Do"]`) |
| `unassigned_epic_title` | `Ledger — unassigned` | U3 |
| `label_prefix` | `ledger` | the dedupe labels |

This repository commits `"jira": {"project": "NAV"}` and keeps every default: `parent` for the Epic link, and
"Done" for both closed and superseded issues (Q1). NAV needs no "Epic Name" field (Q2).

Without the block, `ledger jira push` exits with a clear error and `/sdd-done` skips the step silently.

### Component Diagram

```
wikitoolkit ledger jira push|status      close_resolved_issues (/sdd-done)
        │  (cli.py, lazy imports)                │ runner: ledger jira push --close-only --issue …
        ▼                                        ▼
  jira_export.push / plan_sync  ◄────────────────┘
        │            │
        │            └──► JiraWriter (Protocol) ──► JiraToolkitWriter ──lazy──► parrot_tools.jiratoolkit.JiraToolkit
        ▼
  LedgerService.list_issues ─► rows (+ "jira" link)
  LedgerService.link_issue  ─► append_durably(issue.linked) ─► LedgerIndex._apply_issue_linked ─► issue state
                                        │
                                        └─► shared log (is_shareable) ─► every clone
  load_sdd_config().jira ─► JiraSyncSettings
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LedgerEventKind` `"issue.linked"` | uses | declared, never produced or reduced until now |
| `LedgerIndex.apply_event` | extends | one new `elif` dispatching to `_apply_issue_linked` |
| `LedgerService` | extends | new `link_issue`; `_issue_dict` gains an optional `jira` key |
| `LedgerService.list_issues` | uses | rows with `feature_id` for any status set |
| `append_durably` | uses | the only way the link event is written (FEAT-919) |
| `is_shareable` | uses (unchanged) | `issue.*` events already reach every clone |
| `wikitoolkit ledger` click group | extends | new `jira` subgroup, mounted like `outbox` |
| `SddConfig` | extends | new optional `jira: JiraSyncSettings` field |
| `close_resolved_issues` | extends | best-effort close-only push after the close loop |
| `JiraToolkit` | uses (lazy import) | `jira_create_issue`, `jira_search_issues`, `jira_add_comment`, `jira_transition_to` |

### Data Models

```python
# parrot/knowledge/wiki/ledger/events.py
class IssueLinkedPayload(BaseModel):
    system: Literal["jira"] = "jira"
    key: str                      # Jira Task key, e.g. NAV-1234
    parent_key: str | None = None # Jira Epic key
    group: str                    # FEAT-<NNN> or "unassigned"
    done: bool = False            # True once the Task was finished in Jira

# parrot/sdd/config.py
class JiraSyncSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    epic_issue_type: str = "Epic"
    task_issue_type: str = "Task"
    parent_field: str = "parent"
    done_statuses: list[str] = ["Done"]
    superseded_statuses: list[str] | None = None
    unassigned_epic_title: str = "Ledger — unassigned"
    label_prefix: str = "ledger"

# parrot/knowledge/wiki/ledger/jira_export.py
class SyncAction(BaseModel):
    issue_id: str
    group: str
    action: Literal["create", "finish", "none"]
    status: str                   # ledger status of the issue
    jira_key: str | None = None
    parent_key: str | None = None

class PushOutcome(BaseModel):
    issue_id: str
    group: str
    outcome: Literal["created", "linked-existing", "finished", "would-create", "would-finish", "skipped", "error"]
    jira_key: str | None = None
    detail: str = ""

class PushReport(BaseModel):
    project: str
    dry_run: bool
    epics: dict[str, str] = {}    # group -> Epic key resolved or created in this run
    epics_to_create: list[str] = []  # dry run: groups with no recorded Epic (amended 2026-12-08, issue:c1b0085619cb)
    outcomes: list[PushOutcome] = []
```

Issue state (the JSON header of the issue page) gains one key, `external`, holding the reduced
`IssueLinkedPayload` dict. `_issue_dict` exposes it as `jira` **only when it is set**, so unlinked rows keep
their current key set and `sdd/ledger/issues.jsonl` does not churn.

### New Public Interfaces

```python
# parrot.knowledge.wiki.ledger.service
class LedgerService:
    async def link_issue(self, issue_id: str, link: IssueLinkedPayload, actor: str) -> bool: ...

# parrot.knowledge.wiki.ledger.jira_export
class JiraWriter(Protocol): ...
class JiraSyncUnavailable(RuntimeError): ...
def plan_sync(rows, *, features=(), issue_ids=(), close_only=False) -> list[SyncAction]: ...
async def push(service, writer, settings, *, features=(), issue_ids=(), close_only=False,
               dry_run=False, actor="agent:ledger-jira") -> PushReport: ...
def build_writer(settings: JiraSyncSettings) -> JiraWriter: ...

# CLI
#   wikitoolkit ledger jira push   [--feature FEAT-<NNN>]… [--issue <id>]… [--close-only] [--dry-run] [--json] [--actor A]
#   wikitoolkit ledger jira status [--feature FEAT-<NNN>]… [--json]
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Link event | R7 | `"issue.linked"` kind — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:14`; `append_durably` + `_sync_best_effort` as in `LedgerService.acknowledge` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:484`. Nothing reduces or writes the link: Does NOT Exist `LedgerIndex._apply_issue_linked`, `LedgerService.link_issue` (query: `grep -rn "issue.linked\|linked" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/*.py`) | G3, AC3–AC5 | 1 payload model, 1 reducer, 1 service method, 1 dict key | ~60 |
| M2: `jira` config block | R7 | `SddConfig` + `ProcedureSettings` sub-model pattern — verified: `packages/ai-parrot/src/parrot/sdd/config.py:25`, `:48`. No Jira project settings: Does NOT Exist `SddConfig.jira` (query: `grep -n "jira" packages/ai-parrot/src/parrot/sdd/config.py`) | G8, AC12 | 1 settings model, 1 field | ~30 |
| M3: Exporter | R7 | `LedgerService.list_issues` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:381`; `JiraToolkit.jira_create_issue` / `jira_search_issues` / `jira_add_comment` / `jira_transition_to` — verified: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:2690`, `:3720`, `:3028`, `:2371`. No ledger → Jira code: Does NOT Exist `parrot.knowledge.wiki.ledger.jira_export` (query: `grep -rli "jira" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/*.py`) | G1–G4, G6, AC1–AC2, AC6–AC10 | 1 pure planner, 1 push coroutine, 1 Protocol, 1 toolkit-backed writer, 4 models | ~280 |
| M4: `ledger jira` CLI | R7 | `ledger` group + `outbox` subgroup pattern — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3363`, `:3827`; lazy-import pattern of `ingest-jira` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:6660`. No `jira` subgroup: Does NOT Exist `ledger jira` (query: `grep -n '@ledger\.\(group\|command\)' packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`) | G1, G6, G7, AC1, AC9–AC11, AC13 | 1 group, 2 commands, 1 text renderer | ~110 |
| M5: `/sdd-done` reconciliation | R7 | `close_resolved_issues` runner + report — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:155`; `load_sdd_config` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:305`. No Jira step: Does NOT Exist `CloseReport.jira` (query: `grep -n "jira" packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`) | G5, AC14–AC15 | 1 helper, 2 report fields | ~35 |
| M6: Wiki page | R7 | `wiki/sdd-tooling/sdd/ledger-outbox.md` as the layout model. No page covers the sync: Does NOT Exist `wiki/sdd-tooling/sdd/ledger-jira-sync.md` (query: `ls wiki/sdd-tooling/sdd \| grep -i jira`) | AC16 | 1 page | ~90 (prose) |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 8 · est. new LOC 515 (plus ~90 lines of prose)

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here
  goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Link event | yes | payload fields, reducer rules R-a…R-d, `link_issue` signature, `jira` key only when set | — |
| M2: `jira` config block | yes | field names, defaults and validators fixed in the skeleton | — |
| M3: Exporter | yes | planner rules, push order, labels, summary format, error taxonomy all fixed in §2 and the skeleton | — |
| M4: `ledger jira` CLI | yes | options, exit codes and error messages fixed in the skeleton | — |
| M5: `/sdd-done` reconciliation | yes | runner arguments and report fields fixed in the skeleton | — |
| M6: Wiki page | yes | section list fixed in §10 | — |

### Module 1: Link event

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`, `index.py`, `service.py`
- **Responsibility**: Give `issue.linked` a payload, a reducer and a writer, and expose the link on issue rows.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # parrot/knowledge/wiki/ledger/events.py  (modifies; add after IssueClosedPayload — verified: events.py:69)
  class IssueLinkedPayload(BaseModel):
      """Link a ledger issue to its external tracker ticket (FEAT-986).

      Carries ticket keys only. Never put a URL, a host or a credential here: the event
      is committed to the shared log.
      """
      system: Literal["jira"] = "jira"
      key: str = Field(description="External ticket key, e.g. NAV-1234")
      parent_key: str | None = Field(default=None, description="Parent (Epic) key")
      group: str = Field(description="Feature group: FEAT-<NNN> or 'unassigned'")
      done: bool = Field(default=False, description="True once the ticket was finished in the tracker")

  # parrot/knowledge/wiki/ledger/index.py  (modifies LedgerIndex — verified: index.py:138)
  class LedgerIndex:
      async def _apply_issue_linked(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
          """Store the link on the issue state under ``external``. Pure: no I/O besides the page write.

          Rules:
            R-a. Missing issue page -> no-op.
            R-b. No link yet -> store the payload dict (any issue status).
            R-c. Link exists with the SAME key -> merge: ``done`` becomes true if either is true;
                 ``parent_key`` is kept unless the stored one is null.
            R-d. Link exists with a DIFFERENT key -> no-op (the first link in log order wins).
          The issue ``status`` never changes.
          """
      # apply_event gains:  elif event.kind == "issue.linked": await self._apply_issue_linked(event, conn)
      #   (after the "issue.unclaimed" branch — verified: index.py:172)

  # parrot/knowledge/wiki/ledger/service.py  (modifies)
  def _issue_dict(issue_id: str, state: dict[str, Any]) -> dict[str, Any]:  # verified: service.py:139
      """…unchanged keys… plus ``jira``: the ``external`` link dict, present ONLY when the issue is linked."""

  class LedgerService:  # verified: service.py:157
      async def link_issue(self, issue_id: str, link: IssueLinkedPayload, actor: str) -> bool:
          """Record ``issue.linked`` for an existing issue.

          Appends through ``append_durably`` and then ``_sync_best_effort()``, the same shape as
          ``acknowledge`` (verified: service.py:484). Returns False, appending nothing, when the
          issue does not exist.
          """
  ```

### Module 2: `jira` config block

- **Path**: `packages/ai-parrot/src/parrot/sdd/config.py`, `sdd/config.json`
- **Responsibility**: Validate the `jira` block of `sdd/config.json`, and add `"jira": {"project": "NAV"}` to
  this repository's own file.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # parrot/sdd/config.py  (modifies; new model above SddConfig — verified: config.py:48)
  class JiraSyncSettings(BaseModel):
      """Ledger -> Jira sync settings (``sdd/config.json`` key ``jira`` — FEAT-986). No secrets here."""

      model_config = ConfigDict(extra="forbid")

      project: str                                  # Jira project key; validator: non-blank, upper-cased
      epic_issue_type: str = "Epic"
      task_issue_type: str = "Task"
      #: "parent", or an Epic Link custom field id such as "customfield_10014".
      parent_field: str = "parent"
      #: Statuses tried in order to finish a Task; validator: at least one, none blank.
      done_statuses: list[str] = Field(default_factory=lambda: ["Done"])
      #: Statuses for a superseded issue; None means ``done_statuses``.
      superseded_statuses: list[str] | None = None
      unassigned_epic_title: str = "Ledger — unassigned"
      #: Prefix of the dedupe labels; validator: matches ``[A-Za-z0-9_-]+`` (Jira labels take no spaces).
      label_prefix: str = "ledger"

  class SddConfig(BaseModel):
      #: FEAT-986 — ledger -> Jira sync settings; ``None`` means the sync is not configured.
      jira: JiraSyncSettings | None = None          # added after fix_max_workers — verified: config.py:70
  ```

### Module 3: Exporter

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` (new)
- **Responsibility**: Plan and execute the sync. Holds the only Jira-writing code in core, behind a lazy import.
- **Depends on**: Module 1 (`IssueLinkedPayload`, `LedgerService.link_issue`, the `jira` row key) and Module 2
  (`JiraSyncSettings`).
- **Interface Skeleton**:
  ```python
  # parrot/knowledge/wiki/ledger/jira_export.py  (new)
  UNASSIGNED_GROUP: Final[str] = "unassigned"

  class JiraSyncUnavailable(RuntimeError):
      """ai-parrot-tools / the ``jira`` package is not installed, or the JIRA_* credentials are rejected."""

  class JiraWriter(Protocol):
      """The four Jira writes the exporter needs. Tests inject a fake; production uses JiraToolkitWriter."""
      async def find_by_label(self, label: str) -> list[str]:
          """Return the keys of the project's issues carrying ``label`` (empty when none)."""
      async def create(self, *, issue_type: str, summary: str, description: str,
                       labels: list[str], parent_key: str | None) -> str:
          """Create an issue and return its key."""
      async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
          """Try each status in order; comment once one is reached. Return that status, or None when none applied."""

  class SyncAction(BaseModel): ...   # fields in §2 Data Models
  class PushOutcome(BaseModel): ...
  class PushReport(BaseModel): ...

  def group_label(prefix: str, group: str) -> str:
      """``<prefix>-feature-<FEAT-ID>`` or ``<prefix>-unassigned``."""
  def issue_label(prefix: str, issue_id: str) -> str:
      """``<prefix>-issue-<12 hex>`` (the ``issue:`` prefix stripped)."""

  def plan_sync(rows: Sequence[Mapping[str, Any]], *, features: Collection[str] = (),
                issue_ids: Collection[str] = (), close_only: bool = False) -> list[SyncAction]:
      """Pure. One action per row, in input order.

      create: status open|claimed and no ``jira`` link (never when ``close_only``).
      finish: status closed|superseded, linked, ``done`` false.
      none:   everything else.
      ``features`` / ``issue_ids`` keep only matching rows; "unassigned" selects rows with no feature_id.
      """

  async def push(service: LedgerService, writer: JiraWriter, settings: JiraSyncSettings, *,
                 features: Collection[str] = (), issue_ids: Collection[str] = (),
                 close_only: bool = False, dry_run: bool = False,
                 actor: str = "agent:ledger-jira") -> PushReport:
      """Execute the plan sequentially; never raises for a Jira or ledger error.

      Rows come from ``service.list_issues(("open", "claimed", "closed", "superseded"))``.
      dry_run: no writer call and no ledger write; outcomes are would-create / would-finish.
      create: resolve the group's Epic once per run (link of a sibling -> label search -> create;
        more than one label match = error for the whole group), then the Task (label search:
        one match = linked-existing, more than one = error), then ``service.link_issue``.
        Epic summary ``[FEAT-<NNN>] Ledger issues`` (``unassigned_epic_title`` for the unassigned group)
        — # shortcut: no feature title, upgrade when the board is triaged by people who do not know the ids.
        Calls run one at a time — # shortcut: sequential, upgrade when pushes of ~450 creates become routine.
        Task summary ``[<12 hex>] <title>`` cut to 255 chars; description = body, kind, severity,
        discovered_from, about. With ``parent_field != "parent"`` the Epic key goes in that field.
      finish: ``writer.finish`` with ``superseded_statuses or done_statuses`` for a superseded issue,
        ``done_statuses`` otherwise; on success ``link_issue`` with ``done=True``; None -> error
        "no matching transition".
      Any exception of one action -> that outcome is ``error`` with a 200-char detail, the run goes on.
      ``JiraSyncUnavailable`` -> that outcome is ``error`` and every remaining action is ``skipped``.
      """

  class JiraToolkitWriter:
      """JiraWriter backed by ``parrot_tools.jiratoolkit.JiraToolkit`` (service-account JIRA_* settings)."""
      def __init__(self, toolkit: Any, settings: JiraSyncSettings) -> None: ...
      # find_by_label -> toolkit.jira_search_issues(jql='project = "<P>" AND labels = "<label>"',
      #                                              fields="key", max_results=5)
      # create        -> toolkit.jira_create_issue(project=…, summary=…, issuetype=…, description=…,
      #                                              labels=…, parent=… | fields={parent_field: key})
      # finish        -> toolkit.jira_transition_to(key, status) per status, ValueError or HTTP 400 = try the
      #                  next one; toolkit.jira_add_comment(key, comment) only after a status is reached
      # JiraAuthenticationError (parrot_tools.jiratoolkit) is re-raised as JiraSyncUnavailable.

  def build_writer(settings: JiraSyncSettings) -> JiraWriter:
      """Import JiraToolkit lazily and build the writer with ``default_project=settings.project``.

      Raises:
          JiraSyncUnavailable: ai-parrot-tools or ``jira`` is missing (message names
              ``pip install 'ai-parrot-tools[jira]'``).
      """
  ```

### Module 4: `ledger jira` CLI

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
- **Responsibility**: The `wikitoolkit ledger jira push|status` commands.
- **Depends on**: Module 3.
- **Interface Skeleton**:
  ```python
  # parrot/knowledge/wiki/cli.py  (modifies; new block before @ledger.group("outbox") — verified: cli.py:3827)
  @ledger.group("jira")
  def ledger_jira() -> None:
      """Sync ledger issue groups to Jira: one Epic per feature, one Task per issue (FEAT-986)."""

  @ledger_jira.command("push")
  @click.option("--feature", "features", multiple=True, help="FEAT-<NNN> or 'unassigned'; repeatable.")
  @click.option("--issue", "issue_ids", multiple=True, help="Ledger issue id; repeatable.")
  @click.option("--close-only", is_flag=True, help="Only finish Tasks of closed issues; create nothing.")
  @click.option("--dry-run", is_flag=True, help="Show the plan; call neither Jira nor the ledger.")
  @click.option("--json", "as_json", is_flag=True)
  @click.option("--actor", default="agent:ledger-jira", show_default=True)
  def ledger_jira_push(features, issue_ids, close_only, dry_run, as_json, actor) -> None:
      """Create missing Epics/Tasks and finish the Tasks of closed issues.

      Imports ``jira_export`` and ``parrot.sdd.config`` inside the function (``wikitoolkit --help`` must not
      pay for them). Issue ids go through ``normalize_issue_id``.
      ClickException when: a remote ledger is selected ("not supported with a remote ledger"); the config
      has no ``jira`` block; ``SddConfigError``; ``JiraSyncUnavailable`` from ``build_writer``.
      ``--dry-run`` builds no writer. Prints one line per outcome plus a totals line, or the PushReport JSON.
      Exit code 1 when any outcome is ``error``; 0 otherwise.
      """

  @ledger_jira.command("status")
  @click.option("--feature", "features", multiple=True)
  @click.option("--json", "as_json", is_flag=True)
  def ledger_jira_status(features, as_json) -> None:
      """Per group: linked, unlinked (open/claimed with no Task) and pending-finish counts. No Jira call.

      Needs no ``jira`` block and no credentials. Same remote-ledger refusal as ``push``.
      """
  ```

### Module 5: `/sdd-done` reconciliation

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: After closing issues, finish their Jira Tasks. Best-effort.
- **Depends on**: Module 2 (`SddConfig.jira`) and the Module 4 command line (a fixed contract: it runs through
  the existing runner, with no import of Module 3 or 4).
- **Interface Skeleton**:
  ```python
  # parrot/sdd/scripts/close_resolved_issues.py  (modifies)
  class CloseReport(BaseModel):  # verified: close_resolved_issues.py:76
      #: FEAT-986 — parsed PushReport of the close-only Jira reconciliation; None when it did not run.
      jira: dict | None = None
      #: Why the reconciliation did not run or failed ("" when it ran).
      jira_detail: str = ""

  def _reconcile_jira(worktree: Path, closed: list[str], actor: str, ledger: LedgerRunner) -> tuple[dict | None, str]:
      """Run ``ledger jira push --close-only --json --actor <actor> --issue <id>…`` for ``closed``.

      Returns ``(None, "")`` when ``load_sdd_config(worktree).jira`` is None. Never raises: a config
      error, a non-zero exit with no JSON, or unparseable output becomes ``(None, <200-char detail>)``.
      A non-zero exit that still printed a PushReport returns that report.
      """
  # close_resolved_issues(): after the loop, when not dry_run and at least one outcome is "closed",
  #   report.jira, report.jira_detail = _reconcile_jira(...)   (before the final `return report` — verified: :251)
  ```

### Module 6: Wiki page

- **Path**: `wiki/sdd-tooling/sdd/ledger-jira-sync.md` (new) and its `wiki/_index.yaml` entry
- **Responsibility**: Document the commands, the `jira` config block, the labels, the link event, the first-run
  procedure (dry run, then one feature) and the `/sdd-done` step.
- **Depends on**: Modules 2 and 4 (names only).
- **Interface Skeleton**: none (prose). Sections: Overview · Configuration · Commands · How duplicates are
  avoided · Closing · First run · Troubleshooting.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_issue_linked_sets_external` | M1 | reducing `issue.linked` stores the link; `_issue_dict` shows `jira` |
| `test_unlinked_row_has_no_jira_key` | M1 | an unlinked issue keeps the pinned snapshot key set |
| `test_issue_linked_same_key_merges_done` | M1 | a second event with `done: true` sets `done`, keeps `parent_key` |
| `test_issue_linked_other_key_ignored` | M1 | a different key never replaces the first link |
| `test_issue_linked_keeps_status` | M1 | linking a closed issue leaves it closed |
| `test_link_issue_unknown_issue` | M1 | returns False and appends nothing |
| `test_link_event_is_shareable` | M1 | `is_shareable` is true for the event `link_issue` writes |
| `test_jira_block_defaults` | M2 | only `project` given → defaults applied |
| `test_jira_block_rejects_unknown_key` | M2 | `extra="forbid"` |
| `test_jira_block_validators` | M2 | blank project, empty `done_statuses`, label prefix with a space |
| `test_config_without_jira_block` | M2 | `SddConfig().jira is None`; the repo's own `sdd/config.json` still loads |
| `test_plan_create_finish_none` | M3 | the four statuses × linked / unlinked / done |
| `test_plan_close_only_never_creates` | M3 | `close_only` yields no `create` |
| `test_plan_filters` | M3 | `features` (incl. `unassigned`) and `issue_ids` |
| `test_push_creates_epic_once_per_group` | M3 | two issues, one group → one Epic, two Tasks, two link events |
| `test_push_reuses_epic_from_sibling_link` | M3 | no label search when a sibling is linked |
| `test_push_reuses_epic_found_by_label` | M3 | one label match → no Epic create |
| `test_push_ambiguous_epic_fails_group` | M3 | two label matches → every issue of the group is `error` |
| `test_push_links_existing_task` | M3 | Task label match → `linked-existing`, no create |
| `test_push_unassigned_group` | M3 | null `feature_id` → the unassigned Epic title and label |
| `test_push_parent_field_custom` | M3 | `parent_field` other than `parent` goes through `fields` |
| `test_push_finish_marks_done` | M3 | `finish` → comment + status, then a `done: true` link event |
| `test_push_finish_superseded_statuses` | M3 | a superseded issue uses `superseded_statuses` when set |
| `test_push_finish_no_transition` | M3 | writer returns None → `error`, no `done` event |
| `test_push_dry_run_calls_nothing` | M3 | no writer call, no ledger event |
| `test_push_error_isolated` | M3 | one failing create does not stop the next issue |
| `test_push_unavailable_skips_rest` | M3 | `JiraSyncUnavailable` → the rest is `skipped` |
| `test_toolkit_writer_calls` | M3 | `JiraToolkitWriter` against a stub toolkit: JQL, create arguments, status fallback, auth error mapping |
| `test_build_writer_missing_tools` | M3 | import failure → `JiraSyncUnavailable` with the install hint |
| `test_cli_push_requires_jira_block` | M4 | clear error, non-zero exit |
| `test_cli_push_dry_run_text_and_json` | M4 | no writer built; both output forms |
| `test_cli_push_exit_code_on_error` | M4 | exit 1 when an outcome is `error` |
| `test_cli_push_refuses_remote` | M4 | remote ledger → error |
| `test_cli_status_counts` | M4 | linked / unlinked / pending-finish per group, no config needed |
| `test_close_runs_jira_reconcile` | M5 | config with `jira` + a closed issue → runner called with `jira push --close-only --json --issue …` |
| `test_close_skips_jira_without_block` | M5 | no block → runner not called for `jira` |
| `test_close_skips_jira_on_dry_run_or_no_close` | M5 | neither a dry run nor a run with nothing closed calls it |
| `test_close_jira_failure_never_raises` | M5 | non-zero exit / bad JSON → `jira_detail` set, report returned |

### Integration Tests

| Test | Description |
|---|---|
| `test_push_then_close_then_push` | Real `LedgerService.from_dir` + fake writer: open two issues, push (Epic + two Tasks), close one, push again → one `finished`; a third push does nothing |
| `test_second_clone_does_not_duplicate` | Two ledgers sharing one fake Jira and no shared log: the second push links the existing Tasks by label and creates nothing |

No test calls a real Jira.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_export_snapshot.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py
- packages/ai-parrot/tests/sdd/test_config.py
- tests/sdd_scripts/test_close_resolved_issues.py
markers: none

### Test Data / Fixtures

```python
class FakeJira:
    """In-memory JiraWriter: records calls, hands out PROJ-<n> keys, searchable by label."""
    def __init__(self) -> None:
        self.issues: dict[str, dict] = {}   # key -> {type, summary, labels, parent_key, status, comments}
        self.calls: list[tuple[str, tuple]] = []
        self.finishable: bool = True

@pytest.fixture
def ledger_service(tmp_path):                # as in test_ledger_list_issues.py
    return LedgerService.from_dir(tmp_path / "ledger")

@pytest.fixture
def jira_settings():
    return JiraSyncSettings(project="PROJ")
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — `wikitoolkit ledger jira push` creates one Epic per feature group and one Task per open or
      claimed issue under it; a second run with no ledger change creates nothing.
- [ ] **AC2** — Issues with no `feature_id` go under a single Epic titled by `unassigned_epic_title`.
- [ ] **AC3** — Every created or matched Task is recorded as an `issue.linked` event written through
      `append_durably`; the event holds keys only (no URL, host or credential).
- [ ] **AC4** — `ledger show --json` and `ledger list --json` show a `jira` object for a linked issue; an
      unlinked issue has no `jira` key and `sdd/ledger/issues.jsonl` rows of unlinked issues are unchanged.
- [ ] **AC5** — Replaying the log rebuilds the same links (`ledger rebuild`), and a link with a different key for
      an already linked issue is ignored.
- [ ] **AC6** — Before every create, Jira is searched for the stable label; one match is reused, and more than
      one is reported as an error without creating anything.
- [ ] **AC7** — A push finishes the Task of every linked issue that is closed or superseded: it reaches one of
      the configured statuses and then comments the close reason; it then records `done: true` and later runs
      skip it.
- [ ] **AC8** — When no configured status can be reached, the issue is reported as `error` ("no matching
      transition"), the Task is not commented, and the run continues.
- [ ] **AC9** — `--dry-run` calls neither Jira nor the ledger writer and lists every action it would take.
- [ ] **AC10** — `--feature`, `--issue` and `--close-only` limit the run as documented.
- [ ] **AC11** — `wikitoolkit ledger jira status` reports linked, unlinked and pending-finish counts per group
      with no Jira call and no `jira` block.
- [ ] **AC12** — `sdd/config.json` accepts the `jira` block described in §2 and rejects unknown keys inside it;
      a config without the block loads as before. This repository's `sdd/config.json` carries
      `"jira": {"project": "NAV"}`.
- [ ] **AC13** — Without the `jira` block, without ai-parrot-tools / `jira`, or with rejected credentials,
      `push` exits non-zero with a message that names the cause; `wikitoolkit --help` imports none of them.
- [ ] **AC14** — When `/sdd-done` closes issues and the `jira` block is set, `close_resolved_issues` runs the
      close-only push for exactly those issues and puts the result in its report.
- [ ] **AC15** — No Jira failure makes `close_resolved_issues` raise or changes an issue's `closed` outcome.
- [ ] **AC16** — `wiki/sdd-tooling/sdd/ledger-jira-sync.md` exists and is indexed (`parrot sdd techwiki check`).
- [ ] **AC17** — No Jira call happens inside a reducer or a `ledger_transaction`; `ledger export`, `ledger sync`
      and `plan-fix` behave as before.
- [ ] All tests in the Validation Contract pass.
- [ ] No breaking changes to existing public API.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified against `4317c3f888` (local `dev` = `origin/dev` 874af0a3ef
> plus the proposal commit) on 2026-12-07. Paths below are relative to the repository root.

### Verified Imports

```python
from parrot.knowledge.wiki.ledger.events import LedgerEvent, IssueClosedPayload, LedgerEventKind
#   verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:7, :69, :107
from parrot.knowledge.wiki.ledger.index import LedgerIndex, ClaimHeldByOther, _decode_issue_body
#   verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:138, :48, :110
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
#   verified: imported at packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:34
from parrot.knowledge.wiki.ledger.service import LedgerService, normalize_issue_id
#   verified: imported at packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:128
from parrot.knowledge.wiki.ledger.shared_log import is_shareable
#   verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py:73
from parrot.sdd.config import SddConfig, SddConfigError, load_sdd_config
#   verified: packages/ai-parrot/src/parrot/sdd/config.py:48, :21, :305
from parrot_tools.jiratoolkit import JiraToolkit, JiraAuthenticationError   # LAZY import only, inside build_writer
#   verified: packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:775, :118
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py
LedgerEventKind = Literal["issue.opened", …, "issue.linked", …]            # line 7; "issue.linked" at line 14
class IssueClosedPayload(BaseModel):                                        # line 69
    reason: str
    closed_by: str
    resolved_by: str | None = None
class LedgerEvent(BaseModel):                                               # line 107
    event_id: str; kind: LedgerEventKind; subject: str; actor: str; ts: str; payload: dict[str, Any]

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py
class LedgerIndex:                                                          # line 138
    async def apply_event(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:      # line 155
        # if/elif chain on event.kind; last branch `elif event.kind == "issue.unclaimed":` at line 172;
        # unknown kinds are ignored
    async def _read_issue(self, conn, issue_id: str) -> dict[str, Any] | None:                   # line 178
    async def _write_issue(self, conn, issue_id: str, state: dict[str, Any], actor: str, ts: str) -> None:  # line 186
    async def _apply_issue_unclaimed(self, event: LedgerEvent, conn) -> None:                    # line 284
    async def close_issue(self, issue_id: str, actor: str, reason: str,
                          resolved_by: str | None = None, force: bool = False) -> bool:          # line 566
# issue state keys set by _apply_issue_opened (lines 222-235): title, body, kind, severity, status,
#   acknowledged, discovered_from, about, claimed_by, closed_by, closed_reason, resolved_by

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
def normalize_issue_id(raw: str) -> str:                                    # line 126
def _issue_dict(issue_id: str, state: dict[str, Any]) -> dict[str, Any]:    # line 139 (12 keys; last "resolved_by" at 153)
class LedgerService:                                                        # line 157
    @classmethod
    def from_root(cls, root: Path | None = None) -> "LedgerService":        # line 175
    @classmethod
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy=None) -> "LedgerService":  # line 205
    async def _sync_best_effort(self) -> None:                              # line 228
    async def list_issues(self, statuses: Sequence[str] = ("open", "claimed"), *, kind=None,
                          severity=None, about_prefix: str | None = None) -> list[dict[str, Any]]:  # line 381
        # rows = _issue_dict keys + "fix_group_id" + "feature_id" (str | None)
    async def get_issue(self, issue_id: str) -> dict[str, Any] | None:      # line 427
    async def acknowledge(self, issue_id: str, reason: str, actor: str) -> bool:  # line 484
        # builds LedgerEvent, `await append_durably(self.log, event)`, `await self._sync_best_effort()`
    async def _issue_state(self, issue_id: str) -> dict[str, Any] | None:   # line 506
    async def close_issue(self, issue_id: str, reason: str, actor: str,
                          resolved_by: str | None = None, force: bool = False) -> bool:  # line 513
    async def unclaim(self, issue_id: str, reason: str, actor: str, force: bool = False) -> bool:  # line 519
    async def export_snapshot(self, dest: Path, *, reconcile: bool = True) -> bool:  # line 625 (rows from _issue_dict)

# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
def _run(coro: Any) -> Any:                                                 # line 592
@wiki.group(name="ledger")
def ledger() -> None:                                                       # line 3363-3364
def ledger_close(issue_id, reason, actor, resolved_by, force) -> None:      # line 3610
    # remote = click.get_current_context().obj.get("remote"); service = LedgerService.from_root()
@ledger.group("outbox")
def ledger_outbox() -> None:                                                # line 3827-3828
def ingest_jira(...)                                                        # line 6618; lazy imports at 6660-6663

# packages/ai-parrot/src/parrot/sdd/config.py
class ProcedureSettings(BaseModel):                                         # line 25 (extra="forbid" sub-model)
class SddConfig(BaseModel):                                                 # line 48 (extra="forbid")
    issue_tracker: Literal["jira", "none"] = "none"                         # line 58
    jira_host: str | None = None                                            # line 59
    fix_max_workers: int = Field(default=3, ge=1)                           # line 70
def load_sdd_config(root: Path | None = None) -> SddConfig:                 # line 305 (raises SddConfigError)

# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
LedgerRunner = Callable[[list[str]], subprocess.CompletedProcess]           # line 63
class IssueOutcome(BaseModel):                                              # line 66
    outcome: Literal["closed", "would-close", "skipped", "read-only", "error"]
class CloseReport(BaseModel):                                               # line 76
    feature_id: str | None; base: str; issues: list[IssueOutcome]
def _parse_json(stdout: str) -> dict:                                       # line 143
def close_resolved_issues(*, worktree: Path, index_path: Path, base: str, feature_id: str | None = None,
                          actor: str = "agent:sdd-done", dry_run: bool = False,
                          changed_files: set[str] | None = None,
                          ledger: LedgerRunner = _default_runner) -> CloseReport:  # line 155
    # the runner receives the arguments AFTER `wikitoolkit ledger`, e.g. ["show", issue_id, "--json"]

# packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py
class JiraAuthenticationError(RuntimeError):                                # line 118
class JiraToolkit(AbstractToolkit):                                         # line 775
    def __init__(self, server_url=None, auth_type=None, username=None, password=None, token=None, …,
                 default_project: Optional[str] = None, …, **kwargs):       # line 878
        # server_url falls back to _cfg("JIRA_INSTANCE") (line 938); username/password to
        # JIRA_USERNAME / JIRA_PASSWORD / JIRA_API_TOKEN (lines 944-945)
    async def jira_transition_to(self, issue: str, target_status: str, fields=None, assignee=None,
                                 resolution=None) -> Dict[str, Any]:        # line 2371 (ValueError when the walk stalls)
    async def jira_create_issue(self, project=None, summary: str = "", issuetype=None, description=None,
                                assignee=None, priority=None, labels=None, components=None, due_date=None,
                                parent: Optional[str] = None, original_estimate=None,
                                fields: Optional[Dict[str, Any]] = None, template=None,
                                template_params=None) -> Dict[str, Any]:    # line 2690
        # returns {"ok": True, "id": …, "key": …, "issue": …}   (line 2877)
    async def jira_add_comment(self, issue: str, body: Optional[str] = None, is_internal: bool = False,
                               file_ids=None, template=None, template_params=None) -> Dict[str, Any]:  # line 3028
    async def jira_search_issues(self, jql: str, start_at: int = 0, max_results: Optional[int] = 100,
                                 fields: Optional[str] = None, …) -> JiraToolEnvelope:  # line 3720
        # envelope: {"status": "ok"|"empty"|"not_found"|"error", "data": {"total": int, "issues": [...]}, "message", "query"}
# `@requires_permission` only sets `_required_permissions` on the method
#   (packages/ai-parrot/src/parrot/tools/decorators.py:31-33); a direct call is not gated.
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `IssueLinkedPayload` | `LedgerEvent.payload` | `payload=link.model_dump()` | `ledger/events.py:107` |
| `LedgerIndex._apply_issue_linked` | `LedgerIndex.apply_event` | new `elif` branch | `ledger/index.py:172` |
| `LedgerService.link_issue` | `append_durably`, `_sync_best_effort` | same calls as `acknowledge` | `ledger/service.py:484` |
| `_issue_dict` `jira` key | issue state `external` | conditional key | `ledger/service.py:139` |
| `jira_export.push` | `LedgerService.list_issues` | method call | `ledger/service.py:381` |
| `JiraToolkitWriter` | `JiraToolkit` write methods | lazy import in `build_writer` | `jiratoolkit.py:2371`, `:2690`, `:3028`, `:3720` |
| `ledger_jira` group | `ledger` click group | `@ledger.group("jira")` | `wiki/cli.py:3363` |
| `SddConfig.jira` | `load_sdd_config` | pydantic field | `sdd/config.py:305` |
| `_reconcile_jira` | `LedgerRunner` | `ledger(["jira", "push", …])` | `close_resolved_issues.py:63` |

### Does NOT Exist (Anti-Hallucination)

- ~~`LedgerIndex._apply_issue_linked`~~, ~~`LedgerService.link_issue`~~, ~~`IssueLinkedPayload`~~ — `issue.linked`
  appears only in the `LedgerEventKind` literal (`events.py:14`).
- ~~`parrot.knowledge.wiki.ledger.jira_export`~~ — no file in `ledger/` mentions Jira except `sdd_meta.py`
  (hotfix keys, unrelated).
- ~~`wikitoolkit ledger jira`~~ — the `ledger` group has no `jira` subgroup. `ledger export` is the snapshot
  writer and `ledger sync` the index rebuild; neither talks to Jira.
- ~~`SddConfig.jira`~~, ~~`SddConfig.jira_project`~~ — `SddConfig` has only `issue_tracker` and `jira_host`.
- ~~`CloseReport.jira`~~ — `close_resolved_issues.py` has no Jira code.
- ~~`JiraInterface.create_issue` / `.transition_issue`~~ — the core `parrot.interfaces.jira` client is read-only.
- ~~A close hook on `LedgerIndex.close_issue` / `LedgerService.close_issue`~~ — none exists and none is added.
- ~~`feature_id` in the issue state~~ — it is listing metadata added by `enrich_issue_listing`; only
  `list_issues` rows carry it (`get_issue` rows do not).
- ~~`parrot.knowledge.wiki.jira_sync`~~ as a writer — that module is the Jira → wiki *ingest* (FEAT-454).
- ~~`JIRA_SERVER_URL` as the setting JiraToolkit reads~~ — the docstring says so, the code reads
  `JIRA_INSTANCE` (`jiratoolkit.py:938`).
- ~~`wiki/sdd-tooling/sdd/ledger-jira-sync.md`~~ — to be created.

### Edit Sites (Blueprint Anchors)

Verified against: `4317c3f888`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `class IssueClosedPayload(BaseModel):` | `events.py:69` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | `elif event.kind == "issue.unclaimed":` | `index.py:172` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | `    # Cursor / replay` | `index.py:300` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `"resolved_by": state.get("resolved_by"),` | `service.py:153` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `async def unclaim(self, issue_id: str, reason: str, actor: str, force: bool = False) -> bool:` | `service.py:519` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `@ledger.group("outbox")` | `cli.py:3827` | 1 |
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `class SddConfig(BaseModel):` | `config.py:48` | 1 |
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `fix_max_workers: int = Field(default=3, ge=1)` | `config.py:70` | 1 |
| `sdd/config.json` | MODIFY | `  "jira_host": "trocglobal.atlassian.net",` | `sdd/config.json:6` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `class CloseReport(BaseModel):` | `close_resolved_issues.py:76` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `        outcome.outcome = "read-only" if any(m in err.lower() for m in _READ_ONLY_MARKERS) else "error"` / `        outcome.detail = err[:200]` / `    return report` | `close_resolved_issues.py:249-251` | 2 (`    return report` alone: lines 188, 251) |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_config.py` | MODIFY | append new tests at a named anchor chosen by `/sdd-task` (never EOF) | — | — |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | append new tests at a named anchor chosen by `/sdd-task` (never EOF) | — | — |
| `wiki/sdd-tooling/sdd/ledger-jira-sync.md` | CREATE | — | — | — |
| `wiki/_index.yaml` | MODIFY | `(unverified — check before use)`: the entry of `sdd-tooling/sdd/ledger-outbox.md` | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- **Core → ai-parrot-tools boundary.** Core never imports `parrot_tools` at module level. `jira_export` talks to
  a structural `JiraWriter` Protocol; `build_writer` does the lazy import. The Protocol is required by this
  boundary and by the tests (which inject a fake) — it is not an extension point.
- **Lazy CLI imports**, with dependency and auth errors mapped to `click.ClickException`, as `ingest-jira` does.
- **Writers outside reducers.** A reducer only folds an event into state. Jira calls happen before the event is
  written; the event records the result.
- **Event writes** go through `append_durably` and are followed by `_sync_best_effort()`, as in `acknowledge`.
- **Report per issue, never raise**, as `close_resolved_issues` does.
- **Parent plus one child per unit, `[id]` summary prefix, dedupe before create, stop on an ambiguous match** —
  the `/sdd-tojira` recipe.
- Pydantic v2 models, Google-style docstrings, strict type hints, `logging.getLogger(__name__)`, no `print`
  (the CLI uses `click.echo`).

### Known Risks / Gotchas

- **Two machines push before the shared log syncs.** The label search before every create links the existing
  Task instead of creating a second one. A link event for a different key that still arrives later is ignored
  (reducer rule R-d).
- **Epic → Task parenting differs per project.** Team-managed and recent company-managed projects accept
  `parent`; older ones need the Epic Link custom field. `parent_field` covers both. Some classic projects also
  require an "Epic Name" field on the Epic; NAV does not (Q2), and that case is not covered.
- **No transition reaches a done status.** Reported per issue as "no matching transition"; the fix is in
  `done_statuses` or in the `JIRA_WORKFLOW_PATH*` settings `jira_transition_to` already reads.
- **First-run volume.** On 2026-12-07 a full push meant about 113 Epics and 335 Tasks, with lint and review
  findings making up most of the unassigned group. The wiki page prescribes `--dry-run` first, then one
  `--feature`.
- **`feature_id` can change for an issue** (a task re-attributed to another feature). The link keeps the group
  it was created under; the Task is not moved.
- **Snapshot stability.** `_issue_dict` adds `jira` only when linked, so `issues.jsonl` changes only for linked
  issues. `test_ledger_export_snapshot.py` pins the unlinked key set.
- **Sandboxed `/sdd-done`.** A worker sandbox has no route to Jira; the reconciliation then reports a detail and
  the next host-side `ledger jira push` finishes the Tasks.
- **Remote ledger.** `ledger jira` works on the local ledger only and refuses a remote one.
- **JiraToolkit construction.** It verifies credentials by default; `build_writer` relies on that so a bad
  service account fails once, before any create.
- **`wikitoolkit` without git or without `sdd/config.json`.** `load_sdd_config` returns defaults, so `jira` is
  `None` and `push` reports the missing block.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `jira` | `>=3.10` (already the `jira` extra of ai-parrot-tools, `packages/ai-parrot-tools/pyproject.toml:55`) | used by `JiraToolkit`; no new dependency |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | Jira calls run one at a time | a full first push (~450 creates) takes minutes | pushes become routine at that size |
| M3 | Epic summary is `[FEAT-<NNN>] Ledger issues`, with no feature title | Epics are told apart by id only | the Jira board is used for triage by people who do not know the ids |

---

## Consequences

<!-- decision-audit: input_digest=sha256:c11cf7328ec1b3cc81f13cb9810a69366092ff3a8eb8e3d486af4327ec4d9f47 evaluation_digest=sha256:a644aff99f73c328a03724df1af1956297932d1b742eab3b01b056f71131131f rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/wikitoolkit-ledger-sync-jira.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: jira, ledger, sdd-done, sync, wikitoolkit
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "jira",
      "ledger",
      "sdd-done",
      "sync",
      "wikitoolkit"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/wikitoolkit-ledger-sync-jira.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a644aff99f73c328a03724df1af1956297932d1b742eab3b01b056f71131131f",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c11cf7328ec1b3cc81f13cb9810a69366092ff3a8eb8e3d486af4327ec4d9f47",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **U1 — Command surface** — *Resolved in proposal*: a `ledger jira` subgroup, `wikitoolkit ledger jira
  push|status`; `ledger export` stays snapshot-only.
- [x] **U2 — Jira hierarchy** — *Resolved in proposal*: Epic + Task: a new Epic per feature and a Task per issue,
  independent of `/sdd-tojira` (no Story reuse).
- [x] **U3 — Issues with no feature** — *Resolved in proposal*: one catch-all parent, a single "Ledger —
  unassigned" Epic.
- [x] **U4 — When the Task is finished** — *Resolved in proposal*: reconciliation plus `/sdd-done`. Each `ledger
  jira push` finishes the Tasks of closed issues, and `/sdd-done` runs that step automatically after closing its
  issues.
- [x] **U5 — Identity and config** — *Resolved in proposal*: a service account plus `sdd/config.json`.
  Credentials come from JIRA_* env/navconfig; the project key, issue types and done transitions go in a new
  `jira` block of `sdd/config.json`.
- [x] **Q1 — Which `jira` block does this repository commit?** — *Resolved by Jesus Lara, 2026-12-07*: project
  `NAV`; Tasks link to their Epic with the `parent` field; a closed issue and a superseded issue both end in
  "Done". These are the defaults, so the committed block is `"jira": {"project": "NAV"}`.
- [x] **Q2 — Does the target project require an "Epic Name" field when creating an Epic?** — *Resolved by Jesus
  Lara, 2026-12-07*: no. No extra Epic-field setting is added.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (the proposal's status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/ledger-jira-sync.md` — create: the `ledger jira push|status` commands, the `jira`
    block of `sdd/config.json`, labels and the link event, how closes are reconciled, the `/sdd-done` step, the
    first-run procedure and troubleshooting.
- **API modules** (informational):
  - `parrot.knowledge.wiki.ledger.jira_export`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; each task gets its own sub-worktree inside it.
- **Module dependency graph**:
  - M3 → M1 (imports `IssueLinkedPayload`, calls `LedgerService.link_issue`, reads the `jira` row key)
  - M3 → M2 (imports `JiraSyncSettings`)
  - M4 → M3 (imports `plan_sync`, `push`, `build_writer`)
  - M5 → M2 (reads `SddConfig.jira`)
  - M6 → M4 (documents the final command names)
  - M1 and M2 have no edge between them and run concurrently. M5 has no edge to M3 or M4: it reaches the command
    through the runner, whose arguments are fixed in this spec, so it runs alongside them.
- **Shared files**: none between modules. M1 owns `events.py`, `index.py`, `service.py`; M2 owns `sdd/config.py`
  and `tests/sdd/test_config.py`; M3 owns `jira_export.py`; M4 owns `cli.py`; M5 owns
  `close_resolved_issues.py` and its test.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-07 | Jesus Lara | Initial draft from the FEAT-986 proposal |
| 0.2 | 2026-12-07 | Jesus Lara | Q1/Q2 resolved: project NAV, `parent`, Done for closed and superseded, no Epic Name; `sdd/config.json` gains the `jira` block |
