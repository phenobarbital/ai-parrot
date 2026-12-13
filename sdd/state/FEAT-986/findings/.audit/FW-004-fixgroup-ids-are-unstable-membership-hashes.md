---
id: FW-004
query_id: Q004
type: wiki_query
intent: "Existing grouping of ledger issues by feature (plan-fix, featgroup)."
executed_at: 2026-12-07T20:24:00Z
duration_ms: 4000
parent_id: null
depth: 0
---

# FW-004 — The only computed "group" (`fixgroup:<12hex>`) is a shared-file connected component over OPEN issues whose id hashes its membership — unstable, unsuitable as a Jira parent key

## Summary

`fix_planner.group_issues` unions issues that share at least one file (from `about`) into connected components; an
issue with no files is a singleton. `group_id = "fixgroup:" + sha1("|".join(sorted issue ids))[:12]`, so the id changes
whenever a member opens/closes. `enrich_issue_listing` computes it only from `status == "open"` rows; claimed/closed
rows get `fix_group_id: None`. FEAT-934's spec says so explicitly: "A ledger membership change can change the ID, because
current planner IDs hash membership. No historical group identity is invented for non-open rows." A Jira epic/parent
keyed on fixgroup ids would orphan as soon as one issue closes — the exact event the user wants to sync.
Wiki: `mem-b26e2d7a0397` (decision, score 0.91), `sym:...ledger/fix_planner.py#group_issues`, `file:sdd/specs/featgroup-ledger-issue.spec.md`.

## Citations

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
    ...
    copied_row["fix_group_id"] = group_ids.get(row.get("issue_id")) if row.get("status") == "open" else None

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

## Notes

- FEAT-934 (featgroup-ledger-issue) is complete: index `completed_at 2026-12-02T22:08:21Z`, TASK-5860..5864 all `done`.
- Hypothesis spawned: the user's "groups of feature" maps to `feature_id` (FW-005), not `fix_group_id`.
