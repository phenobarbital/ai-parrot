---
id: F012
query_id: Q042
type: git_log
intent: "Recent activity on DatasetManager."
executed_at: 2026-12-12T01:12:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-002]
---

# F012 — DatasetManager history, last 45 days

## Summary

26 commits touched `packages/ai-parrot/src/parrot/tools/dataset_manager/` in 45 days, in four merged waves:
FEAT-880 *datasetmanager-semantic-source* (2026-11-12: `add_semantic`, self-governed sources, per-subject frame slots,
semantic metadata in `fetch_dataset`), FEAT-924/931 (2026-12-01: governed frames excluded from shared REPL state),
FEAT-949 (2026-12-03/04: dataset context isolation, fail-closed dataset policy), and FEAT-988 *data-catalog*
(2026-12-08: DatasetManager catalog configuration + replay adapter, forced tenant filters, publish rules).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commit: `5b01f333c3` 2026-12-08 — feat(data-catalog): TASK-6227 — DatasetManager catalog configuration and replay adapter

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commits: `a440221f37`, `711fb629ca`, `d3c59ed37f`, `67f52b6fab`, `4c9f144f6e`, `31f2f6ac0a`, `a0f648adef`, `fa4c72a226`, `c00b3aa4b2` 2026-12-08 — fix(data-catalog): forced slug filters, tenant publish limits, session datasets kept in step with the catalog, confined model SQL, scope-aware CTE check

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commits: `bb16d6210e`, `364f9804ec`, `dce2ce32cc`, `6e5ebc29a7`, `0842b903e9` 2026-12-03/04 — agenttalk-dataset-context-profiles (FEAT-949)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commits: `3af1d904e1` (FEAT-931 TASK-5845), `5af9aa9197` (TASK-5818 exclude governed frames from shared REPL state) 2026-12-01

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commit: `90f8465509` 2026-11-12 — feat(datasetmanager-semantic-source): TASK-5521 — DatasetManager.add_semantic and end-to-end tests

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/`
  commits: `f696ecb97b` (TASK-5518 DatasetEntry per-subject frame slots), `3443d1f645` (TASK-5517 semantic metadata, completeness and runtime guidance in fetch_dataset), `5b8470dcf5` (TASK-5516 self-governed fetch), `fa567941ff` (TASK-5515 DataSource self_governed flag) 2026-11-12

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  diffstat `5f600de..HEAD`: +181 lines

## Notes

<!-- from FG-002 -->
- Implication: **data-catalog (FEAT-988) and semantic source (FEAT-880) are already merged** into DatasetManager. The reference
  report knows neither (it proposes "DatasetManager++ … catalog" and "extend parrot.metrics" as future work). The proposal should
  treat catalog + semantic integration as wiring/reuse, not construction.
- Governance is strict and recent (forced filters, governed frames kept out of shared REPL state, per-subject frame slots). Any new
  analytic tool that materializes a `DatasetEntry` must go through the same governed path; registering derived results with
  `add_dataframe` (VizToolkit M9) needs a check against the governed-frame rules.
- VizToolkit §6 anchors in `tool.py` (`DatasetEntry` :212, `add_dataframe` :1291, `get_dataset_entry` :2644, `materialize` :419,
  `query_slug` :517, `DatasetManager` :668) are **stale**: `tool.py` grew 181 lines after `5f600de` (FEAT-949 fixes + FEAT-988).
- [cross-lane: type=read, intent=re-anchor DatasetEntry / add_dataframe / get_dataset_entry in dataset_manager/tool.py at HEAD and read the FEAT-988 catalog configuration + replay adapter surface]
