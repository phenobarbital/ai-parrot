---
id: F015
query_id: Q025
type: read
intent: "Follow-up after the user's answer to U4: what the ArangoDB retirement programme already decided for the instance graph backend"
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: F002
depth: 1
---

# F015 — FEAT-824 already names the off-ArangoDB backend of the instance graph

## Summary

`ontology-backend.spec.md` (FEAT-824) is a programme that retires ArangoDB. Its decision D-P3 (user
decision, 2026-11-06) sends the ontology instance graph to SurrealDB, behind the FEAT-540 seam, subject
to a spike verdict; "PostgreSQL edge tables with recursive CTEs" is listed there as a rejected
alternative. Requirement G1-12 asks that store for one namespace or database per tenant with no
cross-tenant read. Only headings and these lines were read, not the whole spec.

## Citations

- path: `sdd/specs/ontology-backend.spec.md`
  lines: 147-147
  symbol: `D-P3`
  excerpt: |
    - **D-P3 — Instance graph goes to SurrealDB** (user decision, 2026-11-06). The SurrealDB store

- path: `sdd/specs/ontology-backend.spec.md`
  lines: 202-202
  symbol: `G1-12`
  excerpt: |
    | G1-12 | `GraphDocumentStore` shape: tables created at runtime, upsert by key, soft delete, equality filters, one namespace/database per tenant with no cross-tenant read | D-P3 |

- path: `sdd/specs/ontology-backend.spec.md`
  lines: 1508-1508
  symbol: `rejected_alternatives`
  excerpt: |
    rejected_alternatives: ["PostgreSQL edge tables with recursive CTEs", "retire traversal patterns and re-model consumers on resolve/expand plus search"]

## Notes

- Read inline by the parent session after the review gate; not part of a lane.
- The status of the spike that D-P3 depends on was not checked.
