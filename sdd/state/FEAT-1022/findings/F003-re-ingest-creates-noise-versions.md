---
id: F003
query_id: Q003
type: read
intent: "Does re-ingesting identical content create a version?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 1
---

# F003 — A new FAISS position alone creates a new version and loses the vector

## Summary

`_node_content_hash` covers `embedding_ref`, which embedders set to `faiss:<position>`. Probe F re-ingested an identical node with another position: it got a second version. Because vectors belong to a version, the node also left the vector leg until it is embedded again.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 174
  symbol: `_node_content_hash`
  excerpt: |
    def _node_content_hash(node: UniversalNode) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 199
  symbol: `_node_content_hash field`
  excerpt: |
    str(node.embedding_ref or ""),

- path: `packages/ai-parrot/src/parrot/embeddings/graphindex.py`
  lines: 100
  symbol: `embed_nodes`
  excerpt: |
    node.embedding_ref = f"faiss:{faiss_pos}"

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 30
  symbol: `probe F`
  excerpt: |
    ### F. re-ingest with only a new faiss position

## Notes

The docstring explains why the hash is broad (metadata-only edits must not be dropped); only the volatile position should leave it.
