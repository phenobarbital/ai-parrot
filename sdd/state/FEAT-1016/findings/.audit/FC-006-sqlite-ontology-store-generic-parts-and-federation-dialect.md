---
id: FC-006
query_id: Q017,Q019
type: read
intent: "SQLiteOntologyGraphStore: schema, upsert, traversal, external-endpoint edges; what is SQL-generic. FederatedGraphStore dialect invariant."
executed_at: 2026-12-11T21:30:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-006 — `SQLiteOntologyGraphStore` holds ~10 backend-neutral helpers as privates; the federation enforces one dialect

## Summary

`sqlite_store.py` (1471 lines) implements the three ontology contracts over four tables
(`_metadata`, `_collections`, `_documents`, `_edges`) and two active-only views (`documents`, `edges`) — the
exact shape the brainstorm wants to mirror. Its SQL-agnostic helpers are private to the module/class:
`_validate_identifier`, `_validate_limit`, `_json_ready`, `_RESERVED_KEYS`, `_prepare_document`,
`_decode_document`, `_normalize_collection_binds`, `_rewrite_collection_binds`, the dialect check +
template lookup in `execute_pattern`/`execute_query`, and the single shared edge writer `_create_edges_tx`
behind both `create_edges` and `create_edges_with_external_endpoints`. A BigQuery store would re-implement
all of them. `FederatedGraphStore.__init__` raises unless every plane shares one `dialect`, and requires each
plane store to be an instance of both ABCs (duck typing is rejected).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 49-111
  symbol: `_SCHEMA_STATEMENTS`
  excerpt: |
    _IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    SCHEMA_VERSION = "1"
    _RESERVED_KEYS = ("_id", "_key", "_active", "_from", "_to")
    _QUERY_ROW_LIMIT = 1000
    _QUERY_TIMEOUT_SECONDS = 2.0
    CREATE VIEW IF NOT EXISTS documents AS SELECT ... FROM _documents WHERE _active = 1

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 114-164
  symbol: `_validate_identifier`
  excerpt: |
    def _validate_identifier(name: str, context: str) -> str:   # L114-129
    def _validate_limit(limit: int, context: str) -> int:        # L132-147
    def _json_ready(value: Any) -> Any:                          # L150-164

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 188-206
  symbol: `SQLiteOntologyGraphStore`
  excerpt: |
    class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore):
        dialect: ClassVar[str] = "sqlite"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 370-419
  symbol: `SQLiteOntologyGraphStore._decode_document`
  excerpt: |
    _prepare_document(doc) -> dict   # L370-380  JSON-ready copy, reserved keys stripped
    _decode_document(row, *, active=None, edge=False) -> dict   # L383-419

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 868-967
  symbol: `SQLiteOntologyGraphStore._create_edges_tx`
  excerpt: |
    create_edges L868-887; create_edges_with_external_endpoints L889-898;
    _create_edges_tx L900-967  """Shared transactional edge writer behind both public entry points."""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 1306-1471
  symbol: `SQLiteOntologyGraphStore.execute_pattern`
  excerpt: |
    _normalize_collection_binds L1306-1331; _rewrite_collection_binds L1333-1354;
    _execute_readonly L1356-1414 (deadline + row cap); execute_pattern L1416-1449; execute_query L1451-1471

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 1077-1158
  symbol: `SQLiteOntologyGraphStore.is_reachable`
  excerpt: |
    async def is_reachable(self, ctx, start_id, target_id, *, edge_collection, max_depth, direction="outbound") -> bool

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py`
  lines: 62-116
  symbol: `FederatedGraphStore.__init__`
  excerpt: |
    if not isinstance(store, GraphDocumentStore) or not isinstance(store, OntologyTraversalStore):
        raise ValueError(f"Graph plane {name!r} store must implement both ontology store contracts")
    dialects = {getattr(store, "dialect", None) for store in self._stores.values()}
    if len(dialects) != 1 or None in dialects:
        raise ValueError(f"Graph planes must share one dialect, got ...")

## Notes

- The brainstorm cites the invariant at `federated_store.py:80-83`; the check is at L111-113 (docstring
  mention at L80-82). Semantics confirmed.
- Refactor seam: a `ontology/sql_store_common.py` (identifier/limit validation, JSON prep/decode, collection
  bind rewrite, pattern/dialect dispatch, read limits) consumed by SQLite and BigQuery stores. This is the
  same extraction FEAT-824 (Postgres ontology store) will need — [cross-lane: type=wiki_page,
  intent=does the ontology-backend proposal (FEAT-824) already plan a shared SQL ontology base?].
- Read guard precedent: SQLite uses a 2 s progress-handler deadline + 1000-row cap (`_execute_readonly`).
  The BigQuery analogue is `maximum_bytes_billed` + job timeout + `LIMIT`; the row cap constant is reusable.
- Federation options come from `plane.options` + `plane.options_env` resolved with
  `wiki.project.resolve_setting` (L97-104) — the BigQuery store's constructor kwargs must be plain
  JSON-able options (project, dataset_prefix, location…), no client objects.
