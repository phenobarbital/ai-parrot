---
id: F014
query_id: "Q001-followup (cross-lane from F004/FW-005)"
type: read
intent: "How many ledger rows / feature groups would a Jira export create, and how many rows have feature_id null?"
executed_at: 2026-12-07T20:53:00Z
duration_ms: 6000
parent_id: F004
depth: 1
merged_from: []
---

# F014 — Live ledger: 1387 issues; 335 open/claimed across 112 features + 65 with `feature_id: null`; null rows are mostly lint/review sources

## Summary

`wikitoolkit ledger list --status open --status claimed --status closed --json` (this checkout's shared ledger, 2026-12-07)
returns **1387 rows** with keys `about, acknowledged, claimed_by, closed_by, closed_reason, discovered_from, feature_id,
fix_group_id, issue_id, kind, resolved_by, severity, status, title`. Status × feature: open 256 with a feature + **65 open
with `feature_id: null`**, claimed 14 (all with a feature), closed 955 + 97 null. The 335 open/claimed issues span **112
distinct FEAT ids plus the null bucket** (largest groups: FEAT-910 10, FEAT-974 10, FEAT-603 9, FEAT-978 8, FEAT-966 8).
Null-feature rows by `discovered_from` prefix: `lint` 63, `review` 60, `issue` 10, `task` 6, `spec` 6, `session` 5,
`brief` 2, `agent` 2. A first full `export --jira` would therefore create ~113 parent tickets and ~335 child tasks (more
if closed history is included), so a scope filter (per feature, severity, kind, or "only new since") matters.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 381-425
  symbol: `LedgerService.list_issues (live run)`
  excerpt: |
    rows 1387; Counter({('closed', has_feature): 955, ('open', has_feature): 256, ('closed', null): 97,
                        ('open', null): 65, ('claimed', has_feature): 14})
    open/claimed groups: 113 (incl. null: 65) top: FEAT-910 10, FEAT-974 10, FEAT-603 9, FEAT-978 8, FEAT-966 8
    null-feature discovered_from prefixes: lint 63, review 60, issue 10, task 6, spec 6, session 5, brief 2, agent 2

## Notes

- `review:` rows resolve through `task_features`; 60 of them stay null (task id not owned by exactly one per-spec index).
- `brief:` sources (hotfix/fix briefs, no FEAT id) are a second natural non-feature bucket next to `lint`.
- Snapshot numbers are point-in-time; the ledger changes daily.
