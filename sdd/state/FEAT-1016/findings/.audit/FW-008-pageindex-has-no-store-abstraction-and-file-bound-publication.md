---
id: FW-008
query_id: Q006
type: wiki_query
intent: "PageIndex stores and toolkit wiring; any existing store abstraction."
executed_at: 2026-12-11T21:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-008 — PageIndex has four concrete file stores, no protocol or registry, and a file-system publication model (generations, per-tree lock files, immutable revision files) that a store registry alone does not abstract

## Summary

`parrot/knowledge/pageindex/` has 37 entries and no `backends.py`, `protocols.py` or base-class module: `store.py` ("On-disk JSON persistence"), `content_store.py` ("Per-node markdown content store"), `segment_store.py` ("Immutable document-revision files", FEAT-840) and `embedding_store.py` ("Two-tier content-addressed embedding store", generation-keyed matrices). Around them sit modules that assume a filesystem: `generation.py` ("Generation publication primitives", FEAT-831) and `locks.py` ("Cross-process, per-tree writer lock for generation publication"), plus `vacuum_tree` / `rename_tree` revision sweeps (TASK-5329, TASK-5310). The brainstorm's plane 4 ("thin FEAT-540-style registry, `file` + `bigquery`") therefore covers more than four classes: generation publish, locking, vacuum and rename semantics would need a backend-neutral meaning too. There are open ledger issues on exactly this write path. Two earlier decisions point the other way: FEAT-670 chose **projection only** for PageIndex/BookStore, and FEAT-824 says moving Bookstore/PageIndex is "re-platforming, independent of the removal" because they hold no ArangoDB data. PageIndex is not part of the licence problem the brainstorm opens with.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/store.py`
  lines: 23-23
  symbol: `JSONTreeStore`
  wiki_page_id: dir:packages/ai-parrot/src/parrot/knowledge/pageindex (score 0.70, query "pageindex tree store content store segment store embedding store")
  excerpt: |
    store.py — On-disk JSON persistence for PageIndex trees.

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py`
  lines: 80-80
  symbol: `NodeContentStore`
  excerpt: |
    content_store.py — Per-node markdown content store for PageIndex trees.

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py`
  lines: 25-25
  symbol: `SegmentStore`
  wiki_page_id: file:sdd/tasks/completed/TASK-5302-segment-store.md (score 0.56)
  excerpt: |
    segment_store.py — Immutable document-revision files for PageIndex trees (FEAT-840).

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py`
  lines: 47-47
  symbol: `NodeEmbeddingStore`
  wiki_page_id: file:sdd/tasks/completed/TASK-1546-node-embedding-store.md (score 0.63)
  excerpt: |
    embedding_store.py — Two-tier content-addressed embedding store for PageIndex trees.
    tests: "Tests for generation-keyed PageIndex embedding matrices."

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py`
  symbol: generation publication
  excerpt: |
    generation.py — Generation publication primitives for PageIndex trees (FEAT-831).

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/locks.py`
  symbol: per-tree writer lock
  excerpt: |
    locks.py — Cross-process, per-tree writer lock for PageIndex generation publication (FEAT-831).

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`
  lines: 224-224
  symbol: `PageIndexToolkit`
  wiki_page_id: file:sdd/tasks/completed/TASK-1549-toolkit-wiring.md (score 0.44)
  excerpt: |
    toolkit.py — Agent-facing toolkit for PageIndex.   (TASK-1549: Wire NodeEmbeddingStore into PageIndexToolkit)

- path: `sdd/proposals/ontology-backend.proposal.md`
  symbol: `§2.2` ("Bookstore, PageIndex and L1 are not ArangoDB data")
  wiki_page_id: file:sdd/proposals/ontology-backend.proposal.md
  excerpt: |
    Bookstore is SQLite plus PageIndex files, FEAT-670 had decided projection-only for it ...
    Implication: moving them is re-platforming, independent of the rem[oval]

## Notes

- Class line numbers (23 / 80 / 25 / 47 / 224) are the brainstorm's; the wiki gave file summaries only.
- Open ledger issues on the PageIndex write path: `ledger::issue:8f44603ab321` (TOCTOU stale-check, `create_tree`/lockfile races, `import_folder` not retried — FEAT-831), `ledger::issue:b42f99778d5f` (segment store follow-ups, FEAT-840), `ledger::issue:91822a3b8548` (root pageindex tests' `sys.modules` stub poisons `embedding_store`). Extracting protocols over these stores while those are open raises the blast radius.
- Other constructors of the stores exist outside the toolkit: `cli.py` (`parrot pageindex`), `loader.py` (`PageIndexLoader`), Bookstore (`knowledge/bookstore/catalog.py`, SQLite + PageIndex files) and flowtask's `ParrotKnowledgeBuilder` (pageindex mode) in another repository.
  [cross-lane: type=grep, intent=every direct construction of JSONTreeStore / NodeContentStore / SegmentStore / NodeEmbeddingStore across packages/ (toolkit, cli, loader, bookstore, tests) and whether generation.py / locks.py take a Path or a store object]
- A cheaper shape with the same user outcome: keep the file stores authoritative and add a BigQuery **projection/export** (tree + contents + segments + embeddings as tables for search and analytics), as FEAT-670 planned for HelixDB.
- [cross-lane: type=git_log, intent=pageindex-llm-walk-guided-descent — branch/PR state and which pageindex files it touches (toolkit.py, retriever.py)]
