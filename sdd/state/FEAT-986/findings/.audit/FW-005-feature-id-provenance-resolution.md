---
id: FW-005
query_id: Q004
type: wiki_page
intent: "Existing grouping of ledger issues by feature (plan-fix, featgroup)."
executed_at: 2026-12-07T20:25:00Z
duration_ms: 3000
parent_id: FW-004
depth: 1
---

# FW-005 — Every ledger row already carries a derived `feature_id` (FEAT-934): direct from `spec:FEAT-NNN`, via the per-spec indexes for `task:`/`review:TASK-NNN`, else null

## Summary

`enrich_issue_listing` resolves each issue's source feature independently of its fix group: an exact
`spec:FEAT-<digits>` source yields that id; `task:TASK-<d>` / `review:TASK-<d>` resolves through
`shared_root/sdd/tasks/index/*.json` (`LedgerService._task_feature_ids_sync`); unknown forms, missing ownership, or a
task owned by two distinct features yield `feature_id: null` (logged warning, rendered `feature=-`). Unlike
`fix_group_id`, `feature_id` is stable across status changes (it is computed for closed rows too) — the natural key
for "one Jira ticket per feature group". Issues with `feature_id: null` (e.g. `discovered_from: lint:...`) need an
explicit bucket.
Wiki: `mem-a9991f2f299b` (decision, score 0.69), `file:sdd/specs/featgroup-ledger-issue.spec.md` §Source feature identity,
`sym:...ledger/listing.py#enrich_issue_listing`, `sym:...ledger/service.py#LedgerService.list_issues`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py`
  lines: 35-67
  symbol: `enrich_issue_listing`
  excerpt: |
    if match := _SPEC_SOURCE_RE.fullmatch(discovered_from):
        feature_id = match.group(1)
    elif match := _TASK_SOURCE_RE.fullmatch(discovered_from):
        mapped_feature = task_features.get(match.group(1))
        if isinstance(mapped_feature, str) and _FEATURE_ID_RE.fullmatch(mapped_feature):
            feature_id = mapped_feature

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

- /sdd-tojira already stores a spec's Jira key in spec frontmatter (`jira: PROJ-123`, FW-006): a feature group's Jira parent could REUSE the spec's existing Story key when present (sub-tasks under the feature's Story) instead of creating a new ticket.
- [cross-lane: type=read, intent=check what fraction of current ledger rows have feature_id null (wikitoolkit ledger list --json)]
