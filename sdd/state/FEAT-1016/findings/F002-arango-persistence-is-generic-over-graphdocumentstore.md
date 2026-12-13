---
id: F002
query_id: Q030,Q013
type: read
intent: "persist_arango.py: how a remote backend is wrapped — closest precedent for a remote per-tenant backend."
executed_at: 2026-12-11T21:22:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-002]
---

# F002 — `ArangoPersistence` contains no Arango code: it is a GraphPersistence written against `GraphDocumentStore`

## Summary

`ArangoPersistence.__init__` takes a `GraphDocumentStore` (the ontology contract) and all 32 store calls in the
file go through that ABC's 13 methods (`ensure_collection`, `get_document`, `query_documents`,
`upsert_document`, `upsert_nodes`, `create_edges`, `soft_delete_nodes`, `get_all_nodes`, `get_all_edges`,
`edges_incident`, `remove_document`, `remove_edge_by_triple`, `insert_document`). Only the factory
`create_arango_persistence` names Arango. Consequence: any backend that implements `GraphDocumentStore`
(the brainstorm's `BigQueryOntologyGraphStore` does) gets the base `GraphPersistence` contract
(persist/slice/load/apply_update/commits/revert) by wrapping it in this class — no `persist_bigquery.py`
needed for the base contract. Limits: it is per-document (6 `get_document` calls, single-writer
`asyncio.Lock`, `_next_seq` = read max+1), so over BigQuery it would issue one query per document; it gives
no temporal/embeddings/hybrid/incremental capability (the `arangodb` registry spec declares none).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  lines: 198-216
  symbol: `ArangoPersistence.__init__`
  excerpt: |
    def __init__(self, store: "GraphDocumentStore") -> None:
        self.store = store
        self._tenant_locks = defaultdict(asyncio.Lock)
        self._commit_ready: set[str] = set()

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  lines: 418-476
  symbol: `ArangoPersistence._next_seq`
  excerpt: |
    await self.store.ensure_collection(ctx, COMMITS_COLLECTION)
    ...
    rows = await self.store.query_documents(ctx, COMMITS_COLLECTION, sort_desc="seq", limit=1)
    return int(rows[0].get("seq") or 0) + 1

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  lines: 856-888
  symbol: `create_arango_persistence`
  excerpt: |
    async def create_arango_persistence(*, graph_store=None, arango_params=None, tenant_ctx=None):
        if graph_store is None:
            from parrot.knowledge.ontology.graph_store import ArangoOntologyGraphStore
            ...
        return ArangoPersistence(graph_store)

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  lines: 20-24
  symbol: `ArangoPersistence`
  excerpt: |
    ArangoDB exposes no multi-statement transactions through the store, so
    ``apply_update`` is serialized by the per-tenant ``asyncio.Lock`` ... and records the commit + items
    BEFORE applying mutations, so a crash mid-apply is at least visible in the audit trail.

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 31-108
  symbol: `GraphDocumentStore`
  excerpt: |
    class GraphDocumentStore(ABC):
        """Collection, document, and edge CRUD needed by GraphIndex persistence."""

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 228-254
  symbol: `register_graph_backend`
  excerpt: |
    GraphBackendSpec(name="postgres", factory=f"{_BASE}.backends:_create_postgres",
        capabilities=("temporal", "embeddings", "hybrid", "incremental", "source_coherence"),
        extra="graphindex-postgres"),
    GraphBackendSpec(name="arangodb", factory=f"{_BASE}.persist_arango:create_arango_persistence", extra="arangodb"),

## Notes

- Refactor seam: rename/extract the class as a `DocumentStorePersistence` (keep `ArangoPersistence` as an
  alias) and register `GraphBackendSpec(name=<x>, factory=...)` per document-store backend. The SQLite
  ontology store (`SQLiteOntologyGraphStore`) could already be plugged in the same way.
- The "no multi-statement transactions → single-writer lock, commit recorded before mutations" compromise
  described in the module docstring (L20-24) is exactly the consistency model BigQuery load jobs impose; the
  brainstorm instead cites `PostgresPersistence` (one engine transaction) as the model to mirror.
- `GraphBackendSpec.capabilities` vocabulary (backends.py L28-29): `incremental | source_coherence |
  temporal | embeddings | hybrid`. `project_options` is a lazy `"module:callable"`.
- `_import_factory` (backends.py L77-91) already maps a missing third-party driver to the extra's install
  hint via `parrot._imports.lazy_import` — no new lazy-import machinery is needed for BigQuery.
