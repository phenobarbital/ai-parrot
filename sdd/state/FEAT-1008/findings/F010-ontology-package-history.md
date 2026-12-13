---
id: F010
query_id: Q019
type: git_log
intent: "History of the ontology package: recent features and what they added."
executed_at: 2026-12-10T12:44:30Z
duration_ms: 0
parent_id: null
depth: 0
---

# F010 — FEAT-824 already shipped a second, versioned ontology store family (Postgres + distributable snapshots)

## Summary

In the last 120 days the ontology package received three features: graphindex-core-seams (2026-10-15,
removed the `OntologyGraphStore`/`execute_traversal` aliases and made the graph dialect explicit),
FEAT-824 ontology-backend (2026-11-07, ~30 commits) and FEAT-998 ontology-agent (2026-12-09, SQLite graph
store + lazy factory). FEAT-824 is the reuse-relevant one: under `ontology/vocabulary/` it added a
*separate* store contract (`OntologyStore`, keyed by `ontology_id` + version) with a
`PostgresOntologyStore`, a `SnapshotOntologyStore` that serves immutable, checksummed, per-version SQLite
snapshots fetched through a `SnapshotSource` / `HttpSnapshotSource`, a publisher, a backend registry
(`backends.py`, `_create_postgres` / `_create_snapshot` factories), settings and read-only HTTP routes.
That is already "knowledge built by one owner, distributed and read elsewhere" — the motivation FEAT-1008
states for planes — but for the vocabulary (concepts/IRIs), not for the entity/relation/policy graph.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/snapshot.py`
  lines: 263-275
  symbol: `SnapshotSource`
  excerpt: |
    class SnapshotSource(Protocol):
        async def latest_version(self, ontology_id: str) -> int:
        async def fetch(self, ontology_id: str, version: int, dest_root: Path) -> Path:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/snapshot.py`
  lines: 275-340
  symbol: `HttpSnapshotSource`
  excerpt: |
    class HttpSnapshotSource:
        async def latest_version(self, ontology_id: str) -> int:
        async def fetch(self, ontology_id: str, version: int, dest_root: Path) -> Path:
        async def close(self) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/snapshot.py`
  lines: 343-754
  symbol: `SnapshotOntologyStore`
  excerpt: |
    class SnapshotOntologyStore:
        async def refresh(self, ontology_id: str) -> StoreStatus:
        async def version(self, ontology_id: str) -> int:
        async def status(self, ontology_id: str) -> StoreStatus:
        ...
    def _create_snapshot(*, snapshot_dir: Any = None, source: Any = None, **_: Any) -> OntologyStore:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/snapshot.py`
  lines: 95-245
  symbol: `build_snapshot`
  excerpt: |
    def snapshot_path(root: Path, ontology_id: str, version: int) -> Path:
    async def build_snapshot(content: VersionContent, dest_root: Path) -> Path:
    async def _read_checksum(path: Path) -> str | None:
    def _canonical_json(value: object) -> str:
    def _object_hash(value: object) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/postgres_store.py`
  lines: 30-358
  symbol: `PostgresOntologyStore`
  excerpt: |
    class PostgresOntologyStore:
        async def _version_for(self, conn: Any, ontology_id: str, as_of: int | None) -> int:
        async def version(self, ontology_id: str) -> int:
        async def status(self, ontology_id: str) -> StoreStatus:
        async def load_version(self, ontology_id: str, version: int | None = None) -> VersionContent:
    def _create_postgres(*, dsn: str | None = None, schema: str | None = None, pool: Any = None, **_: Any) -> OntologyStore:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/backends.py`
  lines: n/a (file listed on origin/dev, not opened)
  symbol: `backends`
  excerpt: |
    vocabulary/backends.py, contracts.py, publisher.py, settings.py, pg_schema.py, http.py, closure.py,
    catalog_bridge.py, exceptions.py, turtle.py, cli.py

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: n/a (commit 84e915c20d, 2026-12-09)
  symbol: `TASK-6277`
  excerpt: |
    feat(ontology-agent): TASK-6277 — SQLite ontology graph store backend and lazy factory

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: n/a (commit 71ba293198, 2026-10-15)
  symbol: `TASK-4332`
  excerpt: |
    feat(graphindex-core-seams): TASK-4332 — remove OntologyGraphStore/execute_traversal aliases

## Notes

- Merged from lanes: FG-002.
- Reuse candidates for FEAT-1008, to be confirmed by the codebase lane (only def/class outlines were read
  here, not bodies):
  - `SnapshotSource` / `HttpSnapshotSource` — fetch-by-version distribution of a built plane; the spec's
    M-level "plane location" could reuse it instead of defining a new connection scheme (spec Q2).
  - `StoreStatus` + `version()` / `status()` / `refresh()` — an existing staleness/availability vocabulary;
    candidate for the spec's availability rules instead of a new error taxonomy.
  - `_canonical_json` / `_object_hash` / `_read_checksum` — existing checksum helpers (also relevant to
    FEAT-1007 M10 `GraphSeedLoader`'s seed checksum).
  - `vocabulary/backends.py` — a second backend registry beside `register_ontology_backend`; a third
    registry for planes would be the FEAT-998 mistake repeated.
- Two store contracts now coexist in the package: the graph contracts (`contracts.py`,
  `GraphDocumentStore` / `OntologyTraversalStore`, tenant-keyed via `TenantContext`) and the vocabulary
  contract (`vocabulary/contracts.py`, `OntologyStore`, keyed by `ontology_id` + version). FEAT-1008 as
  drafted federates only the first and does not mention the second.
- Also present and not mentioned by the spec: `refresh.py`, `discovery.py`, `sqlite_validation.py`,
  `concept_catalog/` and `schema_overlay/` (each with `service.py`, `worker.py`, `http.py`).
- Commit 342488d604 (2026-11-10) "ontology pgvector binding + schema advisory lock" touches the ontology
  package; not inspected.
  [cross-lane: type=read, intent=read vocabulary/contracts.py (OntologyStore, StoreStatus) and vocabulary/backends.py to decide whether the plane registry and plane availability states can reuse them]
  [cross-lane: type=read, intent=read vocabulary/settings.py for the existing env-indirection of DSN / snapshot_dir / source URL (spec Q2)]
  [cross-lane: type=read, intent=read refresh.py and discovery.py — existing refresh pipeline vs spec Q4 cache invalidation]
