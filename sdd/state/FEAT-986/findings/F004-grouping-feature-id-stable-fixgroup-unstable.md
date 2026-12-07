---
id: F004
query_id: "Q015, Q004, Q004"
type: grep + wiki_page + wiki_query
intent: "plan_fix grouping implementation (group key = feature / discovered_from?)."
executed_at: 2026-12-07T20:25:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-004, FW-004, FW-005]
---

# F004 — Grouping: `fixgroup:` ids are unstable membership hashes; derived `feature_id` (FEAT-934) is the stable feature-group key

## Summary

**[FC-004]** `plan_fix_batch()` groups **open** issues into `FixGroup`s = connected components of issues that share at least
one code file (union-find over `files_for(about)`), NOT by feature. `group_id = "fixgroup:" + sha1("|".join(issue_ids))[:12]`,
so the id **changes whenever a member is added or closed** — it cannot be a durable Jira-epic key. The feature
grouping the request asks for already exists as a listing field: `enrich_issue_listing()` adds `feature_id`
from `discovered_from` (`spec:FEAT-NNN` directly, or `task:/review:TASK-NNN` mapped to its feature through
`LedgerService._task_feature_ids_sync`), and `fix_group_id` only for `status == "open"` rows. Issues whose source is
neither spec nor task (or whose task maps ambiguously) get `feature_id = None` → need an explicit "unassigned" bucket.
`FixGroup.parents` (ParentFeature) also carries feature ids, but only for spec-sourced issues.

**[FW-004]** `fix_planner.group_issues` unions issues that share at least one file (from `about`) into connected components; an
issue with no files is a singleton. `group_id = "fixgroup:" + sha1("|".join(sorted issue ids))[:12]`, so the id changes
whenever a member opens/closes. `enrich_issue_listing` computes it only from `status == "open"` rows; claimed/closed
rows get `fix_group_id: None`. FEAT-934's spec says so explicitly: "A ledger membership change can change the ID, because
current planner IDs hash membership. No historical group identity is invented for non-open rows." A Jira epic/parent
keyed on fixgroup ids would orphan as soon as one issue closes — the exact event the user wants to sync.
Wiki: `mem-b26e2d7a0397` (decision, score 0.91), `sym:...ledger/fix_planner.py#group_issues`, `file:sdd/specs/featgroup-ledger-issue.spec.md`.

**[FW-005]** `enrich_issue_listing` resolves each issue's source feature independently of its fix group: an exact
`spec:FEAT-<digits>` source yields that id; `task:TASK-<d>` / `review:TASK-<d>` resolves through
`shared_root/sdd/tasks/index/*.json` (`LedgerService._task_feature_ids_sync`); unknown forms, missing ownership, or a
task owned by two distinct features yield `feature_id: null` (logged warning, rendered `feature=-`). Unlike
`fix_group_id`, `feature_id` is stable across status changes (it is computed for closed rows too) — the natural key
for "one Jira ticket per feature group". Issues with `feature_id: null` (e.g. `discovered_from: lint:...`) need an
explicit bucket.
Wiki: `mem-a9991f2f299b` (decision, score 0.69), `file:sdd/specs/featgroup-ledger-issue.spec.md` §Source feature identity,
`sym:...ledger/listing.py#enrich_issue_listing`, `sym:...ledger/service.py#LedgerService.list_issues`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py`
  lines: 60-73
  symbol: `FixGroup`
  excerpt: |
    class FixGroup(BaseModel):
        """A connected component of issues sharing at least one code file."""
        group_id: str
        issues: list[FixIssue]
        files: list[str]
        max_severity: IssueSeverity
        parents: list[ParentFeature] = Field(default_factory=list)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py`
  lines: 105-163
  symbol: `group_issues`
  excerpt: |
    """Partition issues into connected components of the issue↔file graph.
    Two issues share a component when they share at least one file, directly or transitively.
    An issue with no files is its own singleton."""
    group_id = "fixgroup:" + hashlib.sha1("|".join(issu...

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py`
  lines: 35-67
  symbol: `enrich_issue_listing`
  excerpt: |
    open_rows = [row for row in rows if row.get("status") == "open"]
    plan = plan_fix_batch(open_rows)
    if match := _SPEC_SOURCE_RE.fullmatch(discovered_from): feature_id = match.group(1)
    elif match := _TASK_SOURCE_RE.fullmatch(discovered_from): mapped_feature = task_features.get(match.group(1))
    copied_row["fix_group_id"] = group_ids.get(row.get("issue_id")) if row.get("status") == "open" else None
    copied_row["feature_id"] = feature_id

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 381-425
  symbol: `LedgerService.list_issues`
  excerpt: |
    async def list_issues(self, statuses=("open", "claimed"), *, kind=None, severity=None, about_prefix=None):
        """Return filtered issue rows with group and source feature identifiers."""
        task_features = await asyncio.to_thread(self._task_feature_ids_sync, task_ids) if task_ids else {}
        rows = [row for row in enrich_issue_listing(snapshot, task_features=task_features) if ...]

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py`
  lines: 11-12
  symbol: `_SPEC_SOURCE_RE`, `_TASK_SOURCE_RE`
  excerpt: |
    _SPEC_SOURCE_RE = re.compile(r"^spec:(FEAT-\d+)$")
    _TASK_SOURCE_RE = re.compile(r"^(?:task|review):(TASK-\d+)$")

- path: `sdd/specs/featgroup-ledger-issue.spec.md`
  lines: 84-100
  symbol: `Group identity and filtering`
  excerpt: |
    A ledger membership change can change the ID, because current planner IDs hash membership.
    No historical group identity is invented for non-open rows.

- path: `sdd/specs/featgroup-ledger-issue.spec.md`
  lines: 49
  excerpt: |
    Feature IDs describe provenance; fix-group IDs select work.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 320-379
  symbol: `LedgerService._task_feature_ids_sync`
  excerpt: |
    """Resolve requested task IDs to unambiguous shared-root feature owners."""

- path: `sdd/specs/featgroup-ledger-issue.spec.md`
  lines: 102-115
  symbol: `Source feature identity`
  excerpt: |
    - An exact `spec:FEAT-<digits>` source yields that `FEAT-<digits>` directly, even when its index is absent or complete.
    - Unknown source forms or missing ownership yield `feature_id: null`.
    - A task claimed by more than one distinct feature is ambiguous: omit its mapping, log a warning, and render `feature=-`.

## Notes

**[FC-004]**
- `list_issues(statuses=("open","claimed","closed"))` already returns `feature_id` for every row — the natural input
  for a "one Jira parent per FEAT-ID, one child per issue" push, including closed rows for the close-sync pass.
- Deferred detail: issues with `feature_id is None` (e.g. discovered_from not spec/task) need a fallback group.
**[FW-004]**
- FEAT-934 (featgroup-ledger-issue) is complete: index `completed_at 2026-12-02T22:08:21Z`, TASK-5860..5864 all `done`.
- Hypothesis spawned: the user's "groups of feature" maps to `feature_id` (FW-005), not `fix_group_id`.
**[FW-005]**
- /sdd-tojira already stores a spec's Jira key in spec frontmatter (`jira: PROJ-123`, FW-006): a feature group's Jira parent could REUSE the spec's existing Story key when present (sub-tasks under the feature's Story) instead of creating a new ticket.
- [cross-lane: type=read, intent=check what fraction of current ledger rows have feature_id null (wikitoolkit ledger list --json)]
