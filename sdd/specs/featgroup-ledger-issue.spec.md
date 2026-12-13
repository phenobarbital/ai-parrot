---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [wiki, ledger, cli, sdd]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/ledger-fix-groups.md]
---

# Feature Specification: Ledger Issue Group Visibility

**Feature ID**: FEAT-934
**Date**: 2026-12-02
**Author**: Jesus Lara (drafted with Codex)
**Status**: approved
**Target version**: next release of ai-parrot

---

## 1. Motivation & Business Requirements

### Problem Statement

`wikitoolkit ledger list` displays individual issue IDs but does not expose a
copyable group identifier. Operators need to select related issues together and
fix them as one coordinated unit of work instead of selecting each issue separately.

### Goals

- Show the complete issue ID, computed fix-group ID, and source feature ID together.
- Define the corresponding group-selection contract for the fix workflow.
- Preserve issue-level claims, resolution evidence, filtering, and status visibility.
- Keep local and remote ledger listings consistent in the information they expose.

### Non-Goals (explicitly out of scope)

- Implementing the feature during specification authoring.
- Bulk-closing issues without individual resolution evidence.
- Changing the ledger storage format or introducing persistent grouping records.
- Selecting all issues by source feature, changing the planner's grouping/lane rules,
  or implementing remote fix execution. Feature IDs describe provenance; fix-group IDs select work.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5d512838c7f1b1b9ccf31a4f8e14f4af7203fa158b2cc3b7b8765d7a3d3d0bfa evaluation_digest=sha256:224963e3d0044d444d1c109d902054f8ff41ee7daacc00ae40a6f00e25da9d8b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Enrich the existing issue list with derived `fix_group_id` and `feature_id` fields,
then render those fields through one shared formatter used by the local CLI and
the transport-neutral ledger-list operation. Extend the three SDD fix workflow
documents and their packaged counterparts to accept a full `fixgroup:<id>` target.

Example output (illustrative identifiers):

```text
issue:0123456789ab [major] open Missing validation (bug) group=fixgroup:abcdef012345 feature=FEAT-902
issue:123456789abc [minor] open Missing regression (tech_debt) group=fixgroup:abcdef012345 feature=FEAT-900
issue:23456789abcd [minor] claimed Retry handling (bug) — claimed by agent:other group=- feature=FEAT-902
```

Every row retains the existing issue ID, severity, status, title, kind and claimant
information. Append `group=<value>` and `feature=<value>` in that order. Values are
plain text, complete and untruncated; `-` denotes unavailable. No terminal-width
layout, table wrapping, ANSI styling, or clipboard dependency is needed. When at
least one displayed row has a group ID, append one hint:

```text
Fix a group: $sdd-fix <fixgroup:id> (all open members; list filters do not limit the fix).
```

#### Group identity and filtering

1. Synchronize and read ledger issue state once per `list_issues()` invocation.
2. Derive a fix plan from **all open issue rows in that snapshot**, without kind,
   severity, or about filters, using the existing `plan_fix_batch()` implementation.
   Do not compute a new hash or duplicate file grouping rules.
3. Map each plan member's issue ID to `FixGroup.group_id`. Singletons also receive
   their existing planner-generated group ID.
4. Apply the existing list filters and ordering to the issue rows. Add the group
   mapping only to open rows. Claimed, closed and superseded rows have
   `fix_group_id: null`; these statuses are not members of the ready-work plan.

Thus a filtered listing can show only one member while its group ID still selects
the entire open group. Changing list filters cannot change that ID. A ledger
membership change can change the ID, because current planner IDs hash membership.
No historical group identity is invented for non-open rows. An open row rejected
by the existing planner's validation also has a null group ID.

#### Source feature identity

Resolve each displayed issue's own provenance independently of its group:

- An exact `spec:FEAT-<digits>` source yields that `FEAT-<digits>` directly, even
  when its index is absent or complete.
- An exact `task:TASK-<digits>` or `review:TASK-<digits>` source resolves through
  `shared_root/sdd/tasks/index/*.json`: match a `tasks[].id` and use the owning
  document's `feature_id`. Only valid `FEAT-<digits>` identifiers qualify.
- Unknown source forms or missing ownership yield `feature_id: null`. Do not infer
  ownership from titles, about paths, adjacent issues, or resolution evidence.
- A task claimed by more than one distinct feature is ambiguous: omit its mapping,
  log a warning, and render `feature=-`. Repeated indexes naming the same feature
  are not ambiguous (intentional multi-spec features exist).

Scan task indexes at most once per listing and only when a displayed row needs
task/review resolution. Run filesystem work off the event loop using the existing
service's `asyncio.to_thread` I/O pattern. Missing directories, unreadable or malformed
JSON, and structurally invalid index records cannot fail issue listing; skip them
with bounded warning logging. No cross-call cache that can go stale is introduced.

#### Copy-to-fix contract

`$sdd-fix fixgroup:<12 lowercase hex>` (and `/sdd-fix` on the other hosts) loads a
fresh **unfiltered** `wikitoolkit ledger plan-fix --json` plan, verifies its supported
version, and selects exactly one group by equality with `groups[].group_id`.
No fuzzy matching, prefix matching, slug fallback, or source-feature matching.

The new group-target form is mutually exclusive with `--kind`, `--severity`,
`--top`, and `--lane`: reject such combinations before claiming anything and
explain that the full group's computed lane and membership are used. Existing
issue-target, picker and `--top` invocations retain their current filter behavior.
A missing/stale group is a no-op with a message to rerun `ledger list`; duplicate
matches or malformed plans are errors before any claim. A group target is not
passed through `normalize_issue_id()`.

Selection schedules the group's members together; it never promises all claims
will succeed. Keep the existing per-issue claim, lane, worktree, evidence-based
close, release and handoff rules. Failed claims exclude those issues without
widening scope. A source `FEAT-NNN` remains display metadata, not a new selector.

### Component Diagram

```text
LedgerService: one issue snapshot + optional task-index ownership lookup
    -> listing.enrich_issue_listing (reuse plan_fix_batch over open rows)
    -> existing filters/order -> rows with fix_group_id and feature_id
         -> local CLI -> listing.render_issue_listing
         -> op_ledger_list -> same formatter + structured issue rows -> remote CLI/MCP

copied fixgroup ID -> sdd-fix -> fresh unfiltered plan -> exact group -> existing claim/fix/release
```

### Integration Points

| Component | Change |
|---|---|
| `LedgerService.list_issues` | Derive metadata from one snapshot and shared-root task ownership |
| `plan_fix_batch` | Reuse unchanged; no filters supplied by list enrichment |
| `ledger_list` | Use shared text renderer; preserve existing local/remote JSON envelopes |
| `op_ledger_list` | Return both rendered text and existing structured `issues` payload |
| Three SDD fix workflows | Add exact group-target selection and its argument constraints |

### Data Models and Public Interfaces

The existing public issue dictionaries returned by `list_issues()` gain two
additive fields: `fix_group_id: str | None` and `feature_id: str | None`. All
existing keys remain unchanged. No persistent model, event, database migration,
input-schema change, or planner-version change is required. `ready_work()`,
`get_issue()`, and exported snapshots retain their existing shapes.

Local `--json` remains `{"issues": [...]}`. Remote `--json` retains the raw MCP
envelope, with enriched rows in `structuredContent.issues`; do not silently
normalize this pre-existing transport difference. Both paths remain parseable JSON
without the human hint leaking outside their JSON envelope.

---

## 3. Module Breakdown

### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not |
|---|---|---|---|
| M1: Pure listing projection and renderer | yes | New `listing.py`; signatures below; reuse existing planner; exact row/hint format | — |
| M2: Service integration and ownership lookup | yes | One ledger snapshot; one optional off-thread index scan; null on unknown/ambiguous ownership | — |
| M3: CLI and operation rendering | yes | Shared formatter; unchanged flags/signatures and JSON envelopes | — |
| M4: Fix workflow selection | yes | Exact group equality against unfiltered plan; reject combined selectors/overrides; preserve claim protocol | — |
| M5: Operator documentation | yes | New wiki page; examples and lifecycle/filter caveats fixed in §2 | — |

### M1: Pure listing projection and renderer

- **Paths**: create `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py`
  and `packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py`.
- **Depends on**: existing `fix_planner.plan_fix_batch`, unchanged.
- **Interface Skeleton** (new; signatures/docstrings only):

```python
from collections.abc import Mapping, Sequence
from typing import Any

def enrich_issue_listing(
    rows: Sequence[Mapping[str, Any]], *, task_features: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Copy rows, adding canonical open-pool group IDs and resolved source feature IDs.

    Input must contain the complete issue snapshot, before display filters.
    Preserve row order and values, do not mutate inputs, perform no I/O, and use
    the existing unfiltered planner only for rows whose status is open.
    Missing/invalid provenance or absent task mapping produces feature_id=None.
    """

def render_issue_listing(rows: Sequence[Mapping[str, Any]]) -> str:
    """Render rows and the optional group-fix hint exactly as specified in §2.

    Return 'No matching issues.' for an empty list. Missing additive keys are
    treated as unavailable for compatibility with callers supplying legacy rows.
    Return no trailing newline; click.echo supplies it at the CLI boundary.
    """
```

### M2: Service integration and ownership lookup

- **Paths**: modify `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  and `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py`.
- **Depends on**: M1.
- Retain one `_sync_best_effort()` / `_all_issues()` read sequence. Materialize rows,
  identify display-eligible task/review sources for a bounded lookup, enrich the
  complete snapshot, then return the existing filtered/sorted selection. Do not
  call `ready_work()` separately, which would obtain a second ledger snapshot.
- Leave `_issue_dict()` unchanged so unrelated service methods and snapshots do
  not gain listing-only fields.
- **Interface Skeleton**:

```python
# Existing: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313
async def list_issues(
    self,
    statuses: Sequence[str] = ("open", "claimed"),
    *,
    kind: IssueKind | None = None,
    severity: IssueSeverity | None = None,
    about_prefix: str | None = None,
) -> list[dict[str, Any]]:
    """Return filtered, severity-ordered issue rows with group and source feature IDs."""

# New private helper on LedgerService; called via asyncio.to_thread.
def _task_feature_ids_sync(self, task_ids: Collection[str]) -> dict[str, str]:
    """Read shared-root task indexes once; map requested unambiguous tasks to features.

    Return only uniquely owned valid TASK/FEAT IDs. Skip unreadable or malformed
    indexes and ambiguous owners with bounded warnings. Never mutate the indexes.
    """
```

### M3: Consistent CLI and remote-operation rendering

- **Paths**: modify `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` and
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py`; create
  `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py`.
- **Depends on**: M1, M2.
- Local CLI retains its current service call and `WikiStoreBusy` handling; replace
  only successful text formatting with the shared renderer. `op_ledger_list`
  sets `OperationResult(text=rendered, data={"issues": rows})`. Remote CLI keeps
  using remote text/JSON transport; it never reads the local ledger or task indexes.
- Own the required subprocess end-to-end check in §4 within the same new test
  file. Exercise the installed `wikitoolkit` entry point and parse its stdout;
  in-process `CliRunner` coverage alone does not satisfy this check.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3452
def ledger_list(
    statuses: tuple[str, ...], kind: str | None, severity: str | None,
    about_prefix: str | None, as_json: bool
) -> None:
    """List issues with issue, fix-group and source-feature identifiers."""

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151
async def op_ledger_list(
    service: LedgerService, params: LedgerListInput, **context: Any
) -> OperationResult:
    """Return the enriched issue list as both human text and structured data."""
```

### M4: Fix-group selection in every host workflow

- **Paths**: `.claude/commands/sdd-fix.md`, `.agent/workflows/sdd-fix.md`,
  `.agents/skills/sdd-fix/SKILL.md`, and their three `_assets` counterparts listed
  in §6; create `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py`.
- **Depends on**: M1's identity contract. No production Python signature changes.
- **Interface Skeleton** (workflow interface):

```text
$sdd-fix fixgroup:<12 lowercase hex>
    Select exactly one whole group from a fresh unfiltered supported FixPlan.
    Reject --kind/--severity/--top/--lane combinations before any claims.
    Missing group: explain stale/unavailable selection and ask to refresh the list.
    Multiple matches or malformed plan: stop before any claims.
    Existing per-issue claim, resolution and release rules apply unchanged.
```

Replace the issue-only selection example with separate branches for issue and
group targets. Keep the group selection expression explicit and identical in
all three hosts: `[g for g in plan["groups"] if g["group_id"] == target]`.
Validate the match count before selecting. A group ID is never normalized as an
issue ID. Tests verify the selection example against a multi-group fixture, plus
the associated guards and packaged parity. Packaging must use the existing
`packaged_bytes()` transformation; synchronize only these three changed assets,
then run the asset sync checker. Do not rewrite unrelated packaged files.

### M5: Operator documentation

- **Path**: create `wiki/sdd-tooling/sdd/ledger-fix-groups.md`.
- **Depends on**: M1–M4 contracts.
- **Interface Skeleton** (document interface; no callable API):

```text
Ledger issue identifiers
  wikitoolkit ledger list [existing filters] [--json]
Fixing a whole group
  $sdd-fix fixgroup:<id>
Filters, claimed issues, unavailable provenance and stale identifiers
Local and remote output contracts
```

### Worktree Strategy

- **Isolation**: per-spec, feature branch from `origin/dev` after task decomposition.
- **Module graph**: 5 modules, 8 dependency edges: M1→M2, M1→M3, M2→M3,
  M1→M4, and M1/M2/M3/M4→M5.
- No shared-file ownership between modules. Runtime service/CLI files have broad
  repository use; recheck §6 anchors before editing. Keep packaged workflow edits
  with their sources in M4. No worktree is created during this spec-only run.

---

## 4. Test Specification

### Unit and Integration Tests

| Case | Expected result |
|---|---|
| Two issues sharing a file, transitive third member, separate singleton | IDs equal the existing unfiltered planner's IDs; singleton gets its own ID |
| Reordered input, repeated calls | Same membership IDs; input rows remain unchanged |
| Mixed kind/severity group plus `--about` hiding a bridge member | Every visible open issue retains its unfiltered group ID |
| Open, claimed, closed, superseded rows | Only open rows receive groups; all retain resolved feature provenance |
| Claim/release/close changes the ready pool | Listing and a fresh unfiltered plan agree for the new snapshot |
| `spec:FEAT-NNN`, `task:TASK-NNN`, `review:TASK-NNN` | Direct source or unique task-index owner yields the correct feature |
| Missing, unreadable, malformed and structurally invalid indexes | Listing still succeeds; unresolved feature is null |
| Task in two distinct features; duplicate indexes for one feature | Ambiguous task gives null; same-feature duplicates resolve normally |
| Source feature differs between members of one group | Each row shows its own feature; no group-level feature substitution |
| Arbitrary provenance or completed feature | Unknown gives null; valid completed feature still displays |
| Bounded service reads | One ledger snapshot; at most one index scan, no scan for direct-only sources |
| Local text, operation text, remote text | Same row identifiers and hint; remote path never opens local storage |
| Local JSON and remote MCP JSON | Existing envelopes preserved; additive fields present with nulls as specified |
| Empty result and busy ledger | Existing local messages retained; operation error remains is_error=True |
| Exact fix-group selection across three hosts | All selected members retained; other groups excluded; missing ID selects nothing |
| Group target with filters/overrides or invalid/duplicate matches | Workflow guards prohibit claims; no fuzzy fallback |
| Legacy issue-target and claim lifecycle | Existing contracts preserved, including failed-claim exclusions |

Use temporary ledger/index directories, fixed issue fixtures and fake remote
transports. Never query the operator's real ledger or invoke live fix workflows.
Tests belong under the owning distribution. Existing legacy tests listed below
are regression operands, not new-file locations.

### Required CLI End-to-End Validation

M3 / TASK-5862 must implement
`test_wikitoolkit_ledger_list_end_to_end` in
`packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py`.
Run the real installed command as a subprocess with arguments
`[wikitoolkit_executable, "ledger", "list"]`, capturing stdout, stderr and exit
status with a 60-second timeout per invocation. Resolve the executable from the
active environment; fail if it is absent. Do not substitute `CliRunner`, mock the
service/planner/renderer, or construct expected text with the production renderer.

1. Create a temporary project with local-only wiki configuration, its own ledger,
   and task indexes. Seed a known nonempty fixture through the real ledger service:
   two connected open issues with different kinds/severities and source features,
   a separate open singleton, a claimed issue and a closed issue. Cover direct
   spec provenance, task/review ownership and unknown provenance. Retain the
   actual issue IDs returned by seeding and an independent expected feature map.
2. Set subprocess `cwd` to that project and prevent inherited configuration from
   selecting a remote backend or the operator's ledger. Preserve the active test
   environment and pass absolute source paths for the feature checkout so a
   worktree run cannot silently import the main checkout's implementation.
3. Execute exactly `wikitoolkit ledger list`. Require exit 0 and parse **every**
   issue row: full issue ID at the start, existing severity/status/title/kind and
   claimant content, then terminal `group=<fixgroup:12-lowercase-hex|->` and
   `feature=<FEAT-digits|->` fields in that order. Compare IDs and features with
   the seeded expectations. Reject missing/duplicate/unexpected rows, missing
   fields, truncated IDs, ANSI escapes and wrapped rows. Require the exact §2
   hint once when at least one group is displayed; separate it from issue rows.
4. Execute `wikitoolkit ledger plan-fix --json` against the unchanged fixture.
   Parse its plan and compare each open row's displayed group ID with its actual
   plan membership. The connected issues must share one ID; the singleton must
   have a different ID; claimed rows must display `group=-`. Verify that copying
   the connected group's ID selects exactly all its open members from the plan.
5. Execute `wikitoolkit ledger list --kind bug` with fixture kinds chosen to hide
   one connected member. Parse again and require the visible member to retain
   its original group ID and the hidden member to remain in the selected plan
   group. Execute `ledger list --status all` and check the closed row's `group=-`.
6. Execute `wikitoolkit ledger list --json`; parse the entire stdout as the existing
   `{"issues": [...]}` envelope, compare identifiers with the default text rows,
   and require JSON nulls to correspond to displayed `-`. No human hint may leak
   outside JSON. Also run a no-match filter and require `No matching issues.`
   without a group hint. Empty or skipped fixtures cannot count as a pass.

The existing Validation Contract includes this test's entire file, making it
mandatory at task and feature validation. Save the pytest result and captured
commands, exit statuses, stdout/stderr and parsed assertions under
`artifacts/logs/FEAT-934/TASK-5862/`; include failure diagnostics, without querying
or mutating the operator's ledger. This is a deterministic subprocess CLI test
run by pytest; it does not require the separate `parrot e2e` orchestration gate.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_remote.py
- packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
- packages/ai-parrot/tests/sdd/test_sdd_ledger_mount.py
- tests/knowledge/wiki/test_cli_ledger.py
- tests/knowledge/wiki/test_ledger_fix_planner.py
- tests/knowledge/wiki/test_ledger_fix_lifecycle.py
markers: none

### Additional Validation

New test files above are created by M1/M3/M4; existing operands were verified.
Additional gates: `black --check` and `ruff check` on changed Python files,
`python scripts/sdd/check_asset_sync.py --check`, and the repository techwiki check
for §10. Store command logs in `artifacts/logs/FEAT-934/`. The required subprocess
CLI end-to-end validation above runs through pytest; no separate `parrot e2e`
runner or E2E-plan metadata is introduced.

---

## 5. Acceptance Criteria

- [ ] Default text listing retains issue IDs and shows complete labeled group and source-feature IDs.
- [ ] Group IDs equal the unfiltered ready-work planner's IDs for the same ledger snapshot.
- [ ] Display filtering cannot split or rename a group; hint warns that a fix includes hidden open members.
- [ ] Non-open rows show `group=-`; unresolved provenance shows `feature=-`; JSON uses nulls.
- [ ] Task/review source ownership resolves through shared-root indexes without blocking the event loop.
- [ ] Local and remote human output show the same metadata; JSON envelopes and existing keys remain compatible.
- [ ] All three host workflows accept a copied fix-group ID and select the whole matching group.
- [ ] Stale, malformed, ambiguous or conflicting selections cannot claim unintended work.
- [ ] Existing claims, lane routing, resolution evidence and release behavior remain intact.
- [ ] Required tests, formatter/linter and packaged-asset checks pass.
- [ ] A real `wikitoolkit ledger list` subprocess passes the §4 end-to-end parser checks against a known nonempty isolated ledger, including full issue/group/feature IDs, planner membership, filters, nulls and JSON parity; captured evidence is retained.
- [ ] The §10 wiki page documents all three identifiers and copy-to-fix behavior.

---

## 6. Codebase Contract

Verified against base commit `20866ed761f159e835105348c749bbda908c4bda`.
Source paths below are repository-relative. Revalidate anchors during task creation.

### Verified Imports and Existing Signatures

```python
from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230
from parrot.knowledge.wiki.ledger.service import LedgerService
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:150
from parrot.knowledge.wiki.ledger.operations import LedgerListInput, op_ledger_list
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:69,151
from parrot.knowledge.wiki.operations import OperationResult
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/operations.py:35
```

| Existing contract | Verified at |
|---|---|
| `FixGroup.group_id: str`, `issues: list[FixIssue]`, `parents: list[ParentFeature]` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:58` |
| `plan_fix_batch(issues: Sequence[Mapping[str, Any]], *, kind: IssueKind \| None = None, severity: IssueSeverity \| None = None, lane_override: Lane \| None = None, parent_index_status: Mapping[str, str \| None] \| None = None, generated_at: str \| None = None) -> FixPlan` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230` |
| Group ID hashes sorted member IDs; planner filters before grouping | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:148` and `:261` |
| `_issue_dict(issue_id: str, state: dict[str, Any]) -> dict[str, Any]` contains source and claim fields, no grouping metadata | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:132` |
| `_all_issues(self) -> list[tuple[str, dict[str, Any]]]` is async and returns one decoded materialized snapshot | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:240` |
| Existing `list_issues` signature in M2; filters and sorts materialized rows | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313` |
| `_feature_task_ids(self, feature_id: str) -> list[str]` reads index-level feature_id and tasks[].id; reverse lookup does not exist | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:509` |
| Existing filesystem reads use asyncio.to_thread | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:493` and `:545` |
| `OperationResult` has `text: str`, `data: dict[str, Any] \| None`, `is_error: bool` | `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py:35` |
| `op_ledger_list` currently returns data only, no human text | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151` |
| Local `ledger_list` renders rows; remote branch delegates text/raw JSON | `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3452` |
| MCP serializes text into content and data into structuredContent | `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py:552` |
| Existing fixture creates isolated LedgerService | `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:17` |
| Host workflow sources are packaged by asset sync; paths lose their leading dot directory | `scripts/sdd/check_asset_sync.py:34` and `:110` |
| `packaged_bytes(data: bytes) -> bytes` preserves source bytes except baked guard-hook normalization | `scripts/sdd/check_asset_sync.py:184` |

### Does NOT Exist (Anti-Hallucination)

- A persisted `feature_group` field in the current issue projection.
- A group-target argument in the current `sdd-fix` workflow usage.
- A feature ID as an alias for a computed fix group: provenance and grouping are distinct.
- `LedgerService._task_feature_ids_sync` or the proposed `ledger/listing.py` module;
  both are new, and are not imports that an implementation can assume already exist.
- A `parrot/` source directory at repository root; core source is under `packages/ai-parrot/src/`.

### Edit Sites (Blueprint Anchors)

All MODIFY anchor counts below were verified with `grep -c -F`; each is unique.
The three asset files are generated counterparts, not independent designs.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `    async def list_issues(` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` | MODIFY | `async def op_ledger_list(service: LedgerService, params: LedgerListInput, **context: Any) -> OperationResult:` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `def ledger_list(` | `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3452` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py` | MODIFY | `async def test_ready_work_unchanged(service: LedgerService) -> None:` | `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:63` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py` | CREATE | — | — | — |
| `.claude/commands/sdd-fix.md` | MODIFY | `## Usage` | `.claude/commands/sdd-fix.md:13` | 1 |
| `.agent/workflows/sdd-fix.md` | MODIFY | `## Usage` | `.agent/workflows/sdd-fix.md:17` | 1 |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | `## Usage` | `.agents/skills/sdd-fix/SKILL.md:24` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | `## Usage` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:13` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | `## Usage` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:17` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | `## Usage` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:24` | 1 |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | CREATE | — | — | — |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

- Keep changes restricted to §3/§6 files; no planner algorithm, schema, transport
  input, or ledger mutation changes. Retain the current dictionaries at the service
  boundary; new persistent data models are unnecessary.
- Use standard library and already-declared dependencies. Python functions require
  type hints and Google-style docstrings; format with black and lint with ruff.
- `fix_group_id` is derived from the open snapshot, not persisted. Concurrent
  changes between listing and fixing are expected; exact fresh-plan selection and
  authoritative per-issue claims provide the intended behavior.
- Group membership can cross source features. Showing the first member's feature
  as the entire group's feature would be incorrect.
- Task-index lookup is best-effort provenance only; failures must not hide issues
  or stop fixes. Never use the lookup to alter lane routing or group membership.
- Preserve existing local busy messages and operation error handling. Do not
  create a worktree-local ledger or add per-row index scans.
- All three workflow source files and their packaged versions must agree.

### External Dependencies

| Dependency | Existing declaration | Use |
|---|---|---|
| Python standard library | Existing runtime | Mapping, sequence, regex, JSON and off-thread filesystem reads |
| Pydantic | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | Existing planner and operation models |
| Click | `packages/ai-parrot/pyproject.toml:149`, `>=8.1.7` | Existing CLI and CliRunner tests |
| pytest / pytest-asyncio | `pyproject.toml:64` and `:65` | Existing regression tooling |

No new dependency is required.

---

## Consequences

<!-- decision-audit: input_digest=sha256:5d512838c7f1b1b9ccf31a4f8e14f4af7203fa158b2cc3b7b8765d7a3d3d0bfa evaluation_digest=sha256:224963e3d0044d444d1c109d902054f8ff41ee7daacc00ae40a6f00e25da9d8b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/featgroup-ledger-issue.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, sdd-tooling, skills, tools
- Unmapped tags: cli, ledger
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
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cli",
      "ledger"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/featgroup-ledger-issue.spec.md"
    }
  ],
  "evaluation_digest": "sha256:224963e3d0044d444d1c109d902054f8ff41ee7daacc00ae40a6f00e25da9d8b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:5d512838c7f1b1b9ccf31a4f8e14f4af7203fa158b2cc3b7b8765d7a3d3d0bfa",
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
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Which identifiers should appear? — Owner: Jesus Lara: “both, fixgroup and feat-id and obviously the issue id”.
- [x] Selection contract — copy the fix-group ID to select the whole group; source
  feature IDs remain provenance (§2). Unknown provenance is explicit, never guessed.

No unresolved design blocker remains. Status remains draft for normal specification review.

## 9. Design Research Cross-Check

Status: skipped (direct request with notes; no accepted exploration document or
completed intake, so the independent design research precondition is not met).

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/sdd-tooling/sdd/ledger-fix-groups.md` — create: listing identifiers,
  copying a selection into the fix workflow, filtering, statuses, and stale-group behavior.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara / Codex | All three identifiers, verified contracts, fix-group selection and validation plan |
