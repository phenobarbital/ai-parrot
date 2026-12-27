---
id: F039
query_id: Q074
type: git_log
intent: "When the module-level core -> SDD imports were introduced (ledger/integration jira_auto, conf)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1670
parent_id: null
depth: 0
lane_ids: [FG-005]
---

# F039 — When core files started naming parrot.sdd

## Summary

The string `from parrot.sdd.jira_auto import` entered the ledger package on 2026-12-23, four days before this run, in two commits of the `sdd-jira-auto-create` feature (merged as PR #2483, FEAT-1081): one in `service.py`, one in `integration.py`. A wider content search for `parrot.sdd` shows earlier entries: `sdd_meta.py` on 2026-11-02 (FEAT-633 installer commit), `conf.py` and `integration.py` on 2026-11-05 (`worktree-root-under-parrot`), and `integration.py` / `jira_export.py` on 2026-12-08. So the core -> SDD references date from the last eight weeks and the newest are less than a week old.

## Citations



## Notes

- Pickaxe (`-S`) lists commits that change the number of occurrences of the string; it does not say whether an occurrence is a module-level import, a lazy import inside a function, or a string/comment. The diffs were not read.
- The second search covered only `conf.py` and the ledger directory, not the whole core tree.
- `sdd_meta.py` under the ledger directory appears only in the 2026-11-02 commit; whether it still exists was not checked.
- [cross-lane: type=grep, intent=classify each current parrot.sdd reference in packages/ai-parrot/src/parrot/conf.py and packages/ai-parrot/src/parrot/knowledge/wiki/ledger/ as module-level import, lazy import, or string]
