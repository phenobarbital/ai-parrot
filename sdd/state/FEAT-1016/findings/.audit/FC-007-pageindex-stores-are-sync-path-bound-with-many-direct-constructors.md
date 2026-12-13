---
id: FC-007
query_id: Q020,Q021
type: read
intent: "PageIndex: public surface of the four stores, toolkit wiring, and who else constructs the stores directly."
executed_at: 2026-12-11T21:32:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — PageIndex stores are synchronous, filesystem-path APIs constructed directly in ~20 places outside the toolkit

## Summary

The four stores are plain synchronous classes with no base/protocol. Their public surface leaks the
filesystem: `NodeContentStore.bodies_dir()/body_path()`, `SegmentStore.segments_dir()/revision_path()`,
`NodeEmbeddingStore._matrix_path()/_order_path()` (numpy matrices on disk), `JSONTreeStore.signature()`
(mtime/size) and `rename()`. `PageIndexToolkit.__init__` wires three stores at L356-358 and the embedding
store at L392 (the brainstorm says "356-392"). But the toolkit is not the only composition root: non-test
source constructs the stores directly in `pageindex/generation.py`, `pageindex/loader.py`,
`bookstore/library.py` (≈14 sites, one calling the private `_path_for`), `bookstore/notebooks.py`,
`bookstore/pageindex.py`, `manuals/library.py`, `contracts/library.py` and
`parrot_tools/multistoresearch/origins/bookstore.py`; 25 test files do the same. A registry consulted only by
`PageIndexToolkit` would leave all of those on the file backend.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`
  lines: 356-358
  symbol: `PageIndexToolkit.__init__`
  excerpt: |
    self._store = JSONTreeStore(storage_dir)
    self._content_store = NodeContentStore(storage_dir, cache_size=content_cache_size)
    self._segment_store = SegmentStore(storage_dir)

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`
  lines: 340-342
  symbol: `PageIndexToolkit.__init__`
  excerpt: |
    if storage_dir is None:
        raise ValueError("PageIndexToolkit requires storage_dir")

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/store.py`
  lines: 23-150
  symbol: `JSONTreeStore`
  excerpt: |
    list_names L44, exists L54, load L57, save L63 -> tuple[int, int], signature L105,
    read_generation L113, delete L128, rename L136   (all sync)

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py`
  lines: 80-390
  symbol: `NodeContentStore`
  excerpt: |
    save L154, bodies_dir L162 -> Path, body_path L166 -> Path, save_body L172 -> Path, load_body L180,
    load_node L211, load_current L271, mark_superseded L286, sweep_unreferenced L322, load L370, has L387

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py`
  lines: 25-175
  symbol: `SegmentStore`
  excerpt: |
    segments_dir L33 -> Path, revision_path L39 -> Path, save_revision L65 -> Path, load_revision L87,
    has_revision L103, list_revisions L106, mark_superseded L129, sweep_unreferenced L146, delete_tree L168

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py`
  lines: 47-457
  symbol: `NodeEmbeddingStore`
  excerpt: |
    content_key L98, _matrix_path L132, _order_path L141, prune_tree_matrices L150, get_or_embed L230,
    build_tree_matrix L264, load_tree_matrix L399 -> Optional[tuple[np.ndarray, list[str]]], invalidate_tree L438

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py`
  lines: 157
  symbol: `SegmentStore`
  excerpt: |
    self._segments = segment_store if segment_store is not None else SegmentStore(self._storage_dir)

- path: `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py`
  lines: 435-2687
  symbol: `JSONTreeStore`
  excerpt: |
    L435 NodeContentStore(self._location(scope).trees_dir)
    L668, L847, L894, L899, L923, L1043, L1074, L2635, L2687  JSONTreeStore(...trees_dir)...
    L912 JSONTreeStore(...)._path_for(tree_name)      # private path access
    L981 SegmentStore(loc.trees_dir).load_revision(...)

- path: `packages/ai-parrot-tools/src/parrot_tools/multistoresearch/origins/bookstore.py`
  lines: 397
  symbol: `SegmentStore`
  excerpt: |
    store = stores[store_key] = SegmentStore(location.trees_dir)

## Notes

- Path-returning methods and `pageindex/generation.py` + `pageindex/locks.py` (file locks, generation
  directories) encode a file-based concurrency model. A "thin registry" is therefore not thin: the protocol
  must first be cut so that it returns content, not `Path`, and callers stop joining paths themselves.
- All four stores are synchronous and are called from sync code paths; a BigQuery implementation is a
  blocking network call per `load()`. Either the callers move to `asyncio.to_thread` or the protocol goes async —
  both touch the ~20 call sites above.
- Lowest-risk alternative already supported by the code: keep the file stores as the serving layer and add a
  one-way sync/export of a tree directory to BigQuery (trees/bodies/segments are immutable-by-generation
  artefacts — `mark_superseded`/`sweep_unreferenced`), i.e. BigQuery as durable copy + hydrate-to-disk on a
  cold worker. No protocol extraction is needed for that.
- [cross-lane: type=git_log, intent=pageindex-llm-walk-guided-descent touches toolkit.py; check for an
  unmerged branch before any toolkit constructor change.]
