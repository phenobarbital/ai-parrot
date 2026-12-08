---
id: FG-003
query_id: Q023
type: git_log
intent: "History of the ledger CLI export command."
executed_at: 2026-12-07T20:22:00Z
duration_ms: 300
parent_id: null
depth: 0
---

# FG-003 — Ledger CLI: groups, outbox, shared log and claimant rules all landed recently

## Summary

15 ledger-related commits to `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` in 60 days, in this order. FEAT-694 ledger-shared-event-log (2026-10-22) added `ledger/shared_log.py` and its CLI wiring. FEAT-758 ledger-outbox-integration (2026-10-28) is a durable outbox plus an integrator into dev, with review fixes in wiki-cli-fixes TASK-4895/4896 (2026-10-30: "redundant ledger closes never block delivery"). FEAT-633 parrot-installer (2026-11-02/03) added the noun-grouped `parrot sdd` CLI that re-mounts the `wikitoolkit ledger` group, and TASK-5120 ("ledger close/unclaim respect the claimant"). featgroup-ledger-issue TASK-5862 (2026-12-02) added the group-aware CLI. Separately, TASK-4296 added `ledger export --no-reconcile`, so `ledger export` is a snapshot exporter (wiki lane). Because `export` already means "snapshot to `sdd/ledger/issues.jsonl`", a `--jira` flag would overload it.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  symbol: `ledger_export`
  excerpt: |
    5a4b9cd20f 2026-12-02 feat(featgroup-ledger-issue): TASK-5862
    2d8c9f942c 2026-12-01 feat(ledger-service-fixes-2): TASK-5799 — LedgerService.audit() reports an invalid cursor instead of raising
    cd54e4b7d7 2026-11-03 feat(parrot-installer): TASK-5120 — ledger close/unclaim respect the claimant
    3850087e56 2026-11-02 Juanfran feat(parrot-installer): FEAT-633 — parrot sdd installer + C30 noun-grouped CLI (TASK-5095..5099) (#1823)
    68d2fcf896 2026-10-30 fix(wiki-cli-fixes): TASK-4896 — outbox integrator cleanup and CLI error mapping
    152c5ad116 2026-10-30 feat(wiki-cli-fixes): TASK-4895 — redundant ledger closes never block delivery
    785b48c3f5 2026-10-28 feat(ledger-outbox-integration): TASK-4860 ; 3593d016d4 review fixes for FEAT-758
    7f25c24547 2026-10-22 feat(ledger-coder-feedback-fixes): TASK-4604 — ledger retract-feedback CLI
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  excerpt: |
    267c66b240 2026-10-22 feat(ledger-shared-event-log): TASK-4416
      wiki/cli.py | 22 ++- ; ledger/service.py | 4 +- ; ledger/shared_log.py | 40 +++- ; tests/knowledge/wiki/test_ledger_shared_log.py | 28 +++

## Notes

- Closes reach the ledger along several paths: CLI `ledger close` (claimant-checked, TASK-5120), `/sdd-done` (close_resolved_issues), outbox delivery (FEAT-758), and peer events merged from the shared log (FEAT-694). A "close → Jira transition" hook that sits only in the CLI `close` command would miss closes that arrive by the other three. Either the hook goes in `LedgerService.close` / the event-apply path, or the sync is reconciling (diff ledger state against Jira on each `--jira` run).
- [cross-lane: type=read, intent=read LedgerService.close + shared_log apply path to see where every close converges]
