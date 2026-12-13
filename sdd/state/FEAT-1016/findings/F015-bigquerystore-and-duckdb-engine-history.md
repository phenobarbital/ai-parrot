---
id: F015
query_id: Q037
type: git_log
intent: "History of stores/bigquery.py and duckdb_engine.py."
executed_at: 2026-12-11T21:24:00Z
duration_ms: 500
parent_id: null
depth: 0
merged_from: [FG-005]
---

# F015 — `BigQueryStore` is unmaintained legacy; `DuckDBEngine` is one month old with a single commit

## Summary

Only three commits in 12 months across both files. `stores/bigquery.py` was moved verbatim into
the `ai-parrot-embeddings` satellite on 2026-05-28 (FEAT-201 TASK-1335) and has one later commit,
a security fix on 2026-12-04 (numeric search-argument validation). Nobody has developed it as a
feature in the last year, so rewriting its write and search paths has no competing work.
`interfaces/duckdb_engine.py` was created on 2026-11-12 by the accounting metrics layer
(FEAT-713, TASK-5523, "Core in-process DuckDB engine over Arrow") and has not changed since: it
was written for one consumer and has never been exercised as a long-lived cache.

## Citations

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  symbol: `BigQueryStore`
  commits:
    - `cd320f0c77` 2026-05-28 feat(ai-parrot-embeddings): TASK-1335 — Move vector-store backends (6 files) to satellite
    - `7bc50556f1` 2026-12-04 fix(stream-routes-identity): validate numeric search args and hide exception text

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  symbol: `DuckDBEngine`
  commits:
    - `c802c240c8` 2026-11-12 feat(accounting-metrics-layer): TASK-5523 — Core in-process DuckDB engine over Arrow

## Notes

- `7bc50556f1` means part of the brainstorm's "string-interpolated float literals" concern was
  already hardened on 2026-12-04; the current state of `similarity_search` must be read before the
  proposal repeats the claim.
- [cross-lane: type=read, intent=read stores/bigquery.py similarity_search after 7bc50556f1 to see what validation was added and whether literals are still interpolated]
