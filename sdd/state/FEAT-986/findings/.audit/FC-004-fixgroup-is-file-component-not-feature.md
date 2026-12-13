---
id: FC-004
query_id: Q015
type: grep
intent: "plan_fix grouping implementation (group key = feature / discovered_from?)."
executed_at: 2026-12-07T20:25:00Z
duration_ms: 1100
parent_id: null
depth: 0
---

# FC-004 — `fixgroup:` ids are file-connected components hashed from member ids (unstable); feature_id is derived separately

## Summary

`plan_fix_batch()` groups **open** issues into `FixGroup`s = connected components of issues that share at least
one code file (union-find over `files_for(about)`), NOT by feature. `group_id = "fixgroup:" + sha1("|".join(issue_ids))[:12]`,
so the id **changes whenever a member is added or closed** — it cannot be a durable Jira-epic key. The feature
grouping the request asks for already exists as a listing field: `enrich_issue_listing()` adds `feature_id`
from `discovered_from` (`spec:FEAT-NNN` directly, or `task:/review:TASK-NNN` mapped to its feature through
`LedgerService._task_feature_ids_sync`), and `fix_group_id` only for `status == "open"` rows. Issues whose source is
neither spec nor task (or whose task maps ambiguously) get `feature_id = None` → need an explicit "unassigned" bucket.
`FixGroup.parents` (ParentFeature) also carries feature ids, but only for spec-sourced issues.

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
  lines: 105-162
  symbol: `group_issues`
  excerpt: |
    group_id = "fixgroup:" + hashlib.sha1("|".join(issue_ids).encode("utf-8")).hexdigest()[:12]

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

## Notes

- `list_issues(statuses=("open","claimed","closed"))` already returns `feature_id` for every row — the natural input
  for a "one Jira parent per FEAT-ID, one child per issue" push, including closed rows for the close-sync pass.
- Deferred detail: issues with `feature_id is None` (e.g. discovered_from not spec/task) need a fallback group.
