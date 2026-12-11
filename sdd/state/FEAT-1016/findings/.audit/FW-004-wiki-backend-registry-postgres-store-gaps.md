---
id: FW-004
query_id: Q002
type: wiki_page
intent: "Wiki doc of the FEAT-520 PostgreSQL backend (U1 shared schema, bitemporal log) — the reference the brainstorm wants to mirror."
executed_at: 2026-12-11T21:37:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-004 — Wiki plane: registry with four built-ins; `PostgresWikiStore` is a separate 1113-line module with two documented gaps, and there is no Postgres source-manifest backend

## Summary

`wiki/store.py` holds `BaseWikiStore(ABC)` (16 abstract methods plus optional attrs/symbols/meta/CAS methods), `WikiBackendSpec`, `_BUILTIN_WIKI_BACKENDS` (`sqlite`, `memory` local; `arangodb`, `postgres` server) and `register_wiki_backend(name, factory, *, kind, resolve_options)`. `PostgresWikiStore` lives in its own module `wiki/postgres_store.py`, lazily imported by `_make_postgres`. It documents two gaps versus SQLite: `orphan_sources()` always returns `[]` (no sources table in the shared schema) and `dump_edges()` is not namespace-scoped. The source-manifest registry (`sources_backend.py`) had `sqlite`, `json` and `arangodb` only as of 2026-11-06 — no Postgres one. The brainstorm proposes a `wiki_sources` table and a `BigQuerySourceBackend` to avoid the first gap; the same gap is still open for Postgres, so the fix belongs to a shared design, not a BigQuery-only one. Caller-side residue matters: `wikitoolkit serve` refuses any backend other than `arangodb`, and about fifteen `config.backend == "arangodb"` branches exist in CLI/sync/MCP code — a new server backend does not get those paths by registering.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 764-787
  symbol: `_BUILTIN_WIKI_BACKENDS`
  wiki_page_id: file:sdd/state/FEAT-824/findings/F009-wiki-backend-registry-and-existing-postgres-plane.md (score 0.62, query "graphindex postgres backend U1 shared schema wiki store")
  excerpt: |
    def _make_postgres(*, wiki_name: str = "", **kwargs: Any) -> BaseWikiStore:
        from parrot.knowledge.graphindex.pg_schema import GRAPHINDEX_PG_DSN
        from parrot.knowledge.wiki.postgres_store import PostgresWikiStore
    "postgres": WikiBackendSpec(name="postgres", kind="server", factory=_make_postgres, resolve_options=_no_options),

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 870-1247
  symbol: `BaseWikiStore`
  excerpt: |
    @abstractmethod: upsert_pages, add_edges, replace_source_slice, delete_page, upsert_embedding, get_page, list_pages,
      search_fts, search_vector, neighbors, dump_pages, dump_edges, stats, orphan_sources, broken_edges, missing_bodies
    concrete/optional: get_attrs, list_by_attrs, upsert_attrs, rebuild_index, index_drift, compare_and_swap_page,
      get_meta, set_meta, rebuild_from_tree, upsert_symbols, symbols_for, find_symbols, search_symbols_fts, page_hashes

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py`
  lines: 127-160
  symbol: `PostgresWikiStore`
  excerpt: |
    class PostgresWikiStore(BaseWikiStore):
        """Postgres-backed wiki retrieval plane over the shared ``graphindex.*`` schema.
        def __init__(self, dsn=None, *, wiki_name="", schema="graphindex", pool=None)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py`
  lines: 50-380
  symbol: `SourceManifestBackend`
  excerpt: |
    50:class SourceManifestBackend(Protocol):
    67:class AsyncSourceManifestBackend(Protocol):
    98:def create_source_backend(name: str, **options: Any) -> SourceManifestBackend:
    119:class SqliteSourceBackend:
    213:class JsonSourceBackend:
    380:register_source_backend("arangodb", _create_arango_backend)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/serve.py`
  lines: 137-141
  symbol: `build_server_app`
  excerpt: |
    if effective_config.backend != "arangodb" and not config.allow_sqlite_for_tests:
        raise click.ClickException(f"wiki {name!r}: backend must be arangodb (got {effective_config.backend})")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 589-831
  symbol: `WikiProjectConfig`
  excerpt: |
    backend: Retrieval-plane backend (``sqlite``, ``memory``, or ``arangodb``).
    arango_database / arango_credentials_env / arango_text_analyzer

- path: `sdd/tasks/completed/TASK-2768-postgres-wiki-store.md`
  symbol: `TASK-2768`
  wiki_page_id: file:sdd/tasks/completed/TASK-2768-postgres-wiki-store.md (score 0.84)
  excerpt: |
    TASK-2768: `PostgresWikiStore` — BaseWikiStore over the shared schema

## Notes

- Line numbers are from 2026-11-06; the brainstorm's Code Context places `WikiBackendSpec` at 714 and `BaseWikiStore` at 872, a 2-line drift.
- The brainstorm's Impact table says "`wiki/store.py` modifies — add lazy `bigquery` entry in `_BUILTIN_WIKI_BACKENDS` (or register via `register_wiki_backend`)". The second form needs an import side effect to run; built-in lazy entries are how `postgres` is wired.
- `BaseWikiStore` also carries a symbols surface (`upsert_symbols`, `find_symbols`, `search_symbols_fts`) and `page_hashes`; the brainstorm's BigQuery table list (`wiki_pages_log`, `wiki_edges_log`, `wiki_page_attrs`, `wiki_embeddings`, `wiki_meta`, `wiki_sources_log`) has no symbols table.
- Two more planes ride on the wiki store contract and are SQLite-only: the SDD ledger (`LedgerStore(SQLiteWikiStore)`) and the SQL schema overlay (`SchemaStore(SQLiteWikiStore)`) — unaffected by a BigQuery backend.
- [cross-lane: type=grep, intent=current list of register_source_backend(...) calls in wiki/sources_backend.py — is there a postgres one today]
- [cross-lane: type=grep, intent=count `backend == "arangodb"` / is_server_backend branches under packages/ai-parrot/src/parrot/knowledge/wiki/ that a new server backend must pass through]
