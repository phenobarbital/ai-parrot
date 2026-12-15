---
id: F007
query_id: Q007
type: read
intent: "Can the hybrid query use an embedder shipped by ai-parrot?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F007 — The vector leg works with an ai-parrot embedder once the data format is right

## Summary

Probe B stored vectors from `GraphIndexEmbedder` (all-MiniLM-L6-v2, 384 dimensions) and `hybrid_retrieve` fused the vector and text legs correctly. Four obstacles remain: the embedder always asks the registry for a HuggingFace model; its default dimension is 384 while the Postgres default is 1536; a numpy query vector raises (probe B2); and the vector leg does not filter by model, so a node embedded by two models is returned several times (probe J).

## Citations

- path: `packages/ai-parrot/src/parrot/embeddings/graphindex.py`
  lines: 47
  symbol: `GraphIndexEmbedder.__init__`
  excerpt: |
    self.model = EmbeddingRegistry.instance().get_or_create_sync(model_name)

- path: `packages/ai-parrot/src/parrot/embeddings/graphindex.py`
  lines: 26
  symbol: `GraphIndexEmbedder`
  excerpt: |
    class GraphIndexEmbedder:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 63
  symbol: `DEFAULT_EMBEDDING_DIM`
  excerpt: |
    DEFAULT_EMBEDDING_DIM = 1536

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 1605
  symbol: `hybrid_retrieve knn_leg`
  excerpt: |
    knn_leg AS (

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 7
  symbol: `probe B`
  excerpt: |
    ### B. vector leg with an ai-parrot embedder

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 44
  symbol: `probe J`
  excerpt: |
    ### J. two embedding models for one node

## Notes

Only the HuggingFace backend was exercised. OpenAI and Google embedders were not.
