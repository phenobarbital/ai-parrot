---
id: F012
query_id: Q012
type: read
intent: "How is a PDF tree linked from its graph node?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F012 — LoaderExtractor already writes a tree per document and links it

## Summary

`LoaderExtractor` walks a persisted PageIndex tree, emits a document root plus its sections, and stores `pageindex_tree_id` on them with `pageindex://` content references. An email extractor can delegate each PDF to it and add one edge from the email to the document root.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py`
  lines: 142
  symbol: `LoaderExtractor`
  excerpt: |
    class LoaderExtractor:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py`
  lines: 240
  symbol: `pageindex_tree_id`
  excerpt: |
    root.domain_tags["pageindex_tree_id"] = tree_name

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py`
  lines: 139
  symbol: `pageindex uri`
  excerpt: |
    return f"pageindex://{tree_name}/{node_id}"
