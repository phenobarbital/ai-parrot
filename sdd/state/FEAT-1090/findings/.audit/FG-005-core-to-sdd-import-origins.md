---
id: FG-005
query_id: Q074
type: git_log
intent: "When the module-level core -> SDD imports were introduced (ledger/integration jira_auto, conf)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1670
parent_id: null
depth: 0
---

# FG-005 — When core files started naming parrot.sdd

## Summary

The string `from parrot.sdd.jira_auto import` entered the ledger package on 2026-12-23, four days before this run, in two commits of the `sdd-jira-auto-create` feature (merged as PR #2483, FEAT-1081): one in `service.py`, one in `integration.py`. A wider content search for `parrot.sdd` shows earlier entries: `sdd_meta.py` on 2026-11-02 (FEAT-633 installer commit), `conf.py` and `integration.py` on 2026-11-05 (`worktree-root-under-parrot`), and `integration.py` / `jira_export.py` on 2026-12-08. So the core -> SDD references date from the last eight weeks and the newest are less than a week old.

## Citations

- ce045e6f50 | 2026-12-23 | Jesus Lara | feat(sdd-jira-auto-create): TASK-6769 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (adds `from parrot.sdd.jira_auto import`)
- 3559367df1 | 2026-12-23 | Jesus Lara | feat(sdd-jira-auto-create): TASK-6770 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` (adds `from parrot.sdd.jira_auto import`)
- 4e7c196ee0 | 2026-12-23 | Jesus Lara | fix(sdd): add `parrot sdd jira` and drop bare python from the shipped SDD docs | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` (changes the count of `parrot.sdd`)
- 8564512619 | 2026-12-08 | Jesus Lara | feat(wikitoolkit-ledger-sync-jira): TASK-6205 — jira_export.push and integration tests | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py`
- 1a38d2cb80 | 2026-12-08 | Jesus Lara | fix(ledger): host delivery never inherits the sandbox push guard (issue:f35f51d21b25) | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- 380436e808 | 2026-11-05 | Jesus | feat(worktree-root-under-parrot): TASK-5177 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- cde7df2c6a | 2026-11-05 | Jesus | feat(worktree-root-under-parrot): TASK-5175 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/conf.py`
- 3850087e56 | 2026-11-02 | Juanfran | feat(parrot-installer): FEAT-633 — parrot sdd installer + C30 noun-grouped CLI (TASK-5095..5099) (#1823) | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`

## Notes

- Pickaxe (`-S`) lists commits that change the number of occurrences of the string; it does not say whether an occurrence is a module-level import, a lazy import inside a function, or a string/comment. The diffs were not read.
- The second search covered only `conf.py` and the ledger directory, not the whole core tree.
- `sdd_meta.py` under the ledger directory appears only in the 2026-11-02 commit; whether it still exists was not checked.
- [cross-lane: type=grep, intent=classify each current parrot.sdd reference in packages/ai-parrot/src/parrot/conf.py and packages/ai-parrot/src/parrot/knowledge/wiki/ledger/ as module-level import, lazy import, or string]
