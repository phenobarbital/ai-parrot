---
id: F015
query_id: Q015
type: read
intent: "Does any approved work depend on these contracts?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F015 — FEAT-1016 (BigQuery) will copy the Postgres signatures, broken one included

## Summary

FEAT-1016 is approved and has no task index on dev. Its module M7 declares `upsert_embeddings` with a list of pairs and mirrors `hybrid_retrieve`. The conformance suite has no case for embeddings or hybrid retrieval, so a second backend would repeat the fault unnoticed.

## Citations

- path: `sdd/specs/bigquery-graph-db.spec.md`
  lines: 575
  symbol: `M7 upsert_embeddings`
  excerpt: |
    async def upsert_embeddings(self, ctx: TenantContext, items: list[tuple[str, list[float]]], *,

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py`
  lines: 179
  symbol: `HybridRetrievalPersistence`
  excerpt: |
    class HybridRetrievalPersistence(Protocol):

- path: `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py`
  lines: 37
  symbol: `case_apply_and_revert`
  excerpt: |
    async def case_apply_and_revert(persistence: Any, ctx: Any) -> None:

## Notes

The protocol declares `hybrid_retrieve(ctx, query, *, top_k)`, which Postgres does not implement either; `runtime_checkable` compares names only.
