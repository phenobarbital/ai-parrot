---
id: F010
query_id: Q010
type: grep
intent: "Find prior design constraints"
executed_at: 2026-12-18T23:30:13Z
duration_ms: 0
parent_id: null
depth: 0
---

# F010 — Find prior design constraints

## Summary

Earlier specs distinguish catalog and semantic source work. They are historical context.

## Citations

- path: `sdd/specs/data-catalog.spec.md`
  lines: 18
  excerpt: |
    **Feature ID**: FEAT-988
- path: `sdd/specs/request-scope-tenants.spec.md`
  lines: 32
  excerpt: |
    The Data Catalog (FEAT-988, `sdd/proposals/data-catalog.proposal.md`) needs a fourth thing: a read filter over
- path: `sdd/specs/request-scope-tenants.spec.md`
  lines: 51
  excerpt: |
    - The data catalog itself (FEAT-988).
- path: `sdd/specs/accounting-metrics-layer.spec.md`
  lines: 57
  excerpt: |
    short-lived connection per query. FEAT-880 (`datasetmanager-semantic-source`) deferred a DuckDB-backed dataset
- path: `sdd/specs/accounting-metrics-layer.spec.md`
  lines: 237
  excerpt: |
    | FEAT-880 (`datasetmanager-semantic-source`) | coordinates | independent; the dataset store it deferred builds on `DuckDBEngine`. |

## Notes

Bounded search sample, up to 35 results.
