---
id: F003
query_id: Q008
type: grep
intent: "Direction of edges_incident in the SQLite and Arango ontology stores."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F003 — edges_incident returns edges in BOTH directions, in both backends

## Summary

Settles the spec's unverified fact: `edges_incident` returns inbound and outbound edges in the SQLite
and the ArangoDB store alike. The two backends match on different fields, though: SQLite filters on
`_from` / `_to` (full document ids), ArangoDB on `source_id` / `target_id` (the node's `node_id`).
The method has four production callers already, all of which use it for incident-edge cleanup.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 96-96
  symbol: `GraphDocumentStore.edges_incident`
  excerpt: |
    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 973-1004
  symbol: `SQLiteOntologyGraphStore.edges_incident`
  excerpt: |
    """Return edges entering or leaving ``node_id`` (either direction).
       node_id: Full document id of the node."""
    "SELECT _id, _key, _from, _to, kind, _active, document FROM _edges "
    "WHERE collection = ? AND (_from = ? OR _to = ?) ORDER BY _id",

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 953-978
  symbol: `ArangoOntologyGraphStore.edges_incident`
  excerpt: |
    """Edges in a collection touching a node (either direction).
       node_id: The node's ``node_id``."""
    FOR e IN @@collection
        FILTER e.source_id == @node_id OR e.target_id == @node_id
        RETURN e

- path: `packages/ai-parrot/src/parrot/knowledge/contracts/graph_sqlite.py`
  lines: 253-253
  symbol: `SQLiteContractGraphStore.edges_incident`
  excerpt: |
    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 1050-1050
  symbol: `SQLiteOntologyGraphStore.is_reachable`
  excerpt: |
    async def is_reachable(

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 326-326
  symbol: `ArangoOntologyGraphStore.is_reachable`
  excerpt: |
    async def is_reachable(

## Notes

- Merged from lanes: FC-005.
- Amendment: replace the spec §6 line "Whether `edges_incident` returns inbound as well as outbound
  edges is (unverified…)" with: both directions, both backends (citations above).
- New risk the spec does not carry: the *identifier* differs per backend (`_from`/`_to` with a full
  `_id` in SQLite vs `source_id`/`target_id` with a `node_id` in ArangoDB). A cross-plane
  `is_reachable` built on `edges_incident` across planes of different backends must normalise which
  id it passes and which edge fields it reads, or it only works for same-backend federations. The
  spec's "a node is identified by its `_id` in every plane" assumption needs this caveat.
- Whether the SQLite store sets the Arango-style `_inbound`/`direction` semantics on `is_reachable`
  was not read (bodies at sqlite_store.py:1050 and graph_store.py:326 not opened).
- Existing callers: `knowledge/contracts/graph_loader.py:655`, `knowledge/graphindex/persist_arango.py:578`,
  `knowledge/manuals/graph_loader.py:495`.
