---
id: F009
query_id: "Q021"
type: git_log
intent: "Recent ledger package activity (active development, conflicts)."
executed_at: 2026-12-07T20:22:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F009 — Ledger package: heavy, steady activity over the last 60 days

## Summary

About 25 commits in 60 days touch `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/`. All are by Jesus Lara, most are coder deliverables from the engine, and they come in feature waves. The most recent wave is **featgroup-ledger-issue** (2026-12-02). It added `ledger/listing.py` and changed `ledger/operations.py` plus the CLI, so feature-grouped listing of issues already exists and is the natural group key for a Jira sync. Before that came FEAT-919 ledger-service-fixes-2 (2026-12-01: every async append now goes through `append_durably`; `audit()` reports an invalid cursor instead of raising) and wiki-ledger-sqlite-hardening (2026-11-16). No commit mentions Jira or an external tracker.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py`
  symbol: (module, new in featgroup-ledger-issue)
  excerpt: |
    3d9ca9d9c8 2026-12-02 feat(featgroup-ledger-issue): TASK-5860 — engine-committed coder deliverable
      ledger/listing.py | 81 +++ ; tests/knowledge/wiki/test_ledger_listing.py | 208 +++

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py`
  excerpt: |
    5a4b9cd20f 2026-12-02 feat(featgroup-ledger-issue): TASK-5862 — engine-committed coder deliverable
      wiki/cli.py | 11 +- ; ledger/operations.py | 14 +- ; tests/knowledge/wiki/test_cli_ledger_groups.py | 298 +++

- excerpt: |
    eab4bcfb90 2026-12-02 feat(featgroup-ledger-issue): TASK-5861
    3e8d09fd0b 2026-12-02 fix(featgroup-ledger-issue): skip task indexes that json.loads rejects with ValueError or RecursionError
    f36f021b8c 2026-12-02 fix(ledger): keep each ledger list issue on one rendered line
    b802c86aed 2026-12-05 fix(wiki): make SQLite timing records opt-in; keep mcp-local logging at WARNING

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  excerpt: |
    ddcc875a00 2026-12-01 feat(ledger-service-fixes-2): TASK-5800 — route every async ledger append through append_durably
    2d8c9f942c 2026-12-01 feat(ledger-service-fixes-2): TASK-5799 — LedgerService.audit() reports an invalid cursor instead of raising
    f9e2541fe5 2026-12-01 style(ledger-service-fixes-2): FEAT-919 — full lint pass

- excerpt: |
    b46ac1d870..bd53f92910 2026-11-16 feat(wiki-ledger-sqlite-hardening): TASK-5713..5716
    321b23b5f8 / 711baf39d5 2026-12-04 feat(sdd-brief-worker-coder): TASK-6037/6038 (touch ledger/)

## Notes

- New events must go through `append_durably`, the FEAT-919 rule. A Jira-link event or a close-sync event would need to follow it.
- `test_cli_ledger_groups.py` (298 lines) is the closest existing test pattern for a group-scoped ledger CLI command.
- [cross-lane: type=read, intent=read ledger/listing.py + operations.py to learn the featgroup group key (feature_id? discovered_from spec:FEAT-?) that --jira should group by]
