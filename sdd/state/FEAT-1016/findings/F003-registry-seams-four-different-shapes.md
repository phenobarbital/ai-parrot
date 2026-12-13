---
id: F003
query_id: Q013,Q014,Q015,Q018
type: read
intent: "Registry seams a new backend plugs into: graph, wiki, wiki sources, ontology store, ontology validators."
executed_at: 2026-12-11T21:24:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-003, FC-004, FC-006, FC-013, FW-003, FW-004, FW-007]
---

# F003 — Five registries, four shapes; three of them need no edit to core files to add a backend

## Summary

**FC-003** — Each plane has its own registry with its own entry shape. GraphIndex: `GraphBackendSpec` with a lazy
`"module:callable"` string. Wiki: `_BUILTIN_WIKI_BACKENDS` dict of `WikiBackendSpec` (factory may be a
callable or a lazy path) plus `register_wiki_backend` for satellites (rejects nothing, but docs say names must
not collide with built-ins). Wiki sources: `register_source_backend(name, factory)` — sync contract, async
backends wrapped in `AsyncSourceBackendBridge`; only `sqlite`, `json`, `arangodb` are registered (there is no
Postgres source backend). Ontology store: `register_ontology_backend` + an if-chain for
`federated`/`sqlite`/`arangodb`. Ontology validators: `register_query_validator(dialect, async fn)`, with
`sqlite` registered as an import side effect of `sqlite_validation.py`. `register_*` calls work from any
module, so a BigQuery package can self-register without editing `contracts.py` or `sources_backend.py`; only
the built-in tables (`backends.py` loop, `_BUILTIN_WIKI_BACKENDS`) need an edit for a lazy built-in entry.

**FC-004** — `wiki/store.py` (3383 lines) holds `BaseWikiStore` (L872), `SQLiteWikiStore` (L1267), `WikiPageRecord` (L608)
and the module-level helpers every backend may import: `rank_by_cosine` (L661, "Shared by every backend"),
`estimate_tokens` (L481), `_fts_query` (L505). `ArangoDBWikiStore` imports `estimate_tokens` and
`rank_by_cosine`; `PostgresWikiStore` imports `estimate_tokens` and uses native pgvector KNN. Each backend file
re-defines `_now_iso` and its own `_row_to_symbol_record`. `PostgresWikiStore` is the U1 precedent: it reads
and writes the SAME `graphindex.*` tables as `PostgresPersistence`, scoping by `nodes.namespace = wiki_name`,
and documents two gaps caused by that sharing: `orphan_sources()` always returns `[]` and `dump_edges()` is
not namespace-scoped.

**FC-006** — `sqlite_store.py` (1471 lines) implements the three ontology contracts over four tables
(`_metadata`, `_collections`, `_documents`, `_edges`) and two active-only views (`documents`, `edges`) — the
exact shape the brainstorm wants to mirror. Its SQL-agnostic helpers are private to the module/class:
`_validate_identifier`, `_validate_limit`, `_json_ready`, `_RESERVED_KEYS`, `_prepare_document`,
`_decode_document`, `_normalize_collection_binds`, `_rewrite_collection_binds`, the dialect check +
template lookup in `execute_pattern`/`execute_query`, and the single shared edge writer `_create_edges_tx`
behind both `create_edges` and `create_edges_with_external_endpoints`. A BigQuery store would re-implement
all of them. `FederatedGraphStore.__init__` raises unless every plane shares one `dialect`, and requires each
plane store to be an instance of both ABCs (duck typing is rejected).

**FC-013** — Extras: core `ai-parrot[bigquery]` = `aiogoogle>=5.17,<6` + `google-cloud-bigquery>=3.30.0`;
`ai-parrot-embeddings[bigquery]` = `google-cloud-bigquery>=3.30.0`; `ai-parrot-semantic[bigquery]` and
`[duckdb]` also exist; core `[duckdb]` = `duckdb>=1.0`; core `[db]` already pulls `asyncdb[bigquery,...]`.
`google-cloud-bigquery-storage` and `db-dtypes` are declared nowhere (brainstorm claim confirmed).
`pyarrow>=25.0` and `sqlglot>=30.1,<31` are core dependencies. Settings: only `BIGQUERY_CREDENTIALS`,
`BIGQUERY_PROJECT_ID` (fallback `"navigator"`), `BIGQUERY_DATASET` (fallback `"navigator"`) in
`parrot/conf.py` L322-324, plus `BIGQUERY_CREDENTIALS_PATH` read in `interfaces/database.py`; none of
`BIGQUERY_LOCATION`, `BIGQUERY_DATASET_PREFIX`, `BIGQUERY_MAX_BYTES_BILLED`, `BIGQUERY_CACHE_*` exist.
Tenant → physical name: every backend has its own rule and there is no shared sanitizer —
SQLite GraphIndex `_db_path`, SQLite ontology `_tenant_path` (`sha256(tenant_id)`.sqlite),
Arango wiki `document_key`, and `validate_schema_name` duplicated in `graphindex/pg_schema.py` and
`ontology/vocabulary/pg_schema.py`.

**FW-003** — `graphindex/backends.py` is the single composition root: `GraphBackendSpec(name, factory="module:callable", required_options, capabilities, extra, project_options)`, `register_graph_backend`, `async create_graph_persistence`. Built-ins: `sqlite` (`incremental`, `source_coherence`), `null`, `postgres` (`temporal`, `embeddings`, `hybrid`, `incremental`, `source_coherence`; extra `graphindex-postgres`), `arangodb` (extra `arangodb`). A BigQuery backend is one more `GraphBackendSpec` with `extra="bigquery"`; no registry change is needed. The conformance suite (`tests/knowledge/graphindex/persistence_conformance.py`) is a set of importable `case_*` coroutines (`ALL_CASES` / `STATELESS_CASES`) that a per-backend test calls with a fresh `persistence` and `ctx` — it is already reusable, not copied per backend. The Postgres plane splits into `pg_schema.py` (settings via `resolve_setting("GRAPHINDEX_PG_*")`, DDL templated on `{schema}`) and `persist_postgres.py` (`PostgresPersistence`, a module-level `_node_content_hash`). `PostgresWikiStore` (`wiki/postgres_store.py`, 1113 lines) is a second contract over the same `graphindex.*` schema (spec U1). The wiki findings do not show any module shared between `persist_sqlite.py` and `persist_postgres.py` for commit/revert logic.

**FW-004** — `wiki/store.py` holds `BaseWikiStore(ABC)` (16 abstract methods plus optional attrs/symbols/meta/CAS methods), `WikiBackendSpec`, `_BUILTIN_WIKI_BACKENDS` (`sqlite`, `memory` local; `arangodb`, `postgres` server) and `register_wiki_backend(name, factory, *, kind, resolve_options)`. `PostgresWikiStore` lives in its own module `wiki/postgres_store.py`, lazily imported by `_make_postgres`. It documents two gaps versus SQLite: `orphan_sources()` always returns `[]` (no sources table in the shared schema) and `dump_edges()` is not namespace-scoped. The source-manifest registry (`sources_backend.py`) had `sqlite`, `json` and `arangodb` only as of 2026-11-06 — no Postgres one. The brainstorm proposes a `wiki_sources` table and a `BigQuerySourceBackend` to avoid the first gap; the same gap is still open for Postgres, so the fix belongs to a shared design, not a BigQuery-only one. Caller-side residue matters: `wikitoolkit serve` refuses any backend other than `arangodb`, and about fifteen `config.backend == "arangodb"` branches exist in CLI/sync/MCP code — a new server backend does not get those paths by registering.

**FW-007** — `ontology/contracts.py` defines `GraphDocumentStore`, `OntologyTraversalStore` (with `dialect: ClassVar[str]`), `ExternalEndpointEdgeStore`, `UpsertResult`, `DynamicQuery`, `register_ontology_backend(name, factory)` and `create_ontology_graph_store(backend, **options)`. The factory checks `_ONTOLOGY_BACKENDS` first and then falls through to hard-coded lazy `if backend == "sqlite"` / `"arangodb"` branches (FEAT-1008 added a `federated` branch the same way). No non-test code calls `register_ontology_backend`. Implementers: `ArangoOntologyGraphStore` (`aql`) and `SQLiteOntologyGraphStore` (`sqlite`); `SQLiteContractGraphStore` is duck-typed and partial. The SQLite validator (`sqlite_validation.py`, FEAT-998 TASK-6276) is a sqlglot AST allowlist: one `SELECT`/`UNION` or non-recursive `WITH`; relations limited to `documents`/`edges` or CTE aliases; qualified names, system tables and writes rejected; a function allowlist (`json_extract`, `lower`, `upper`, `length`, `coalesce`, `cast`, aggregates). Only the parse dialect, the function allowlist and the SQLite-only rejections (`PRAGMA`, `ATTACH`) are dialect-specific. A `validate_bqsql` "mirroring `sqlite_validation.py`" would duplicate the walker; the refactor is a shared validator core parameterized by `(sqlglot dialect, allowed functions, extra rejected node types, recursion policy)`. One difference to settle: the SQLite validator **forbids user recursive CTEs** (`max_depth` does not enable them), while the brainstorm specifies "depth-bounded recursive CTEs" for `bqsql`. A separate vocabulary plane (`ontology/vocabulary/`: `OntologyStore` Protocol, `register_vocabulary_backend`, `PostgresOntologyStore`, snapshot store) exists since FEAT-824 Phase 2 and is not mentioned in the brainstorm.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 22-52
  symbol: `GraphBackendSpec`
  excerpt: |
    name: str
    factory: str            # "module:callable" — imported on first use
    required_options: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    extra: str | None = None
    project_options: str | None = None

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 94-116
  symbol: `create_graph_persistence`
  excerpt: |
    factory = _import_factory(spec)
    result = factory(**options)
    if inspect.isawaitable(result):
        result = await result

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 714-789
  symbol: `_BUILTIN_WIKI_BACKENDS`
  excerpt: |
    "sqlite": WikiBackendSpec(name="sqlite", kind="local", factory=_make_sqlite, resolve_options=_no_options),
    "memory": ..., "arangodb": WikiBackendSpec(name="arangodb", kind="server", factory=_make_arangodb),
    "postgres": WikiBackendSpec(name="postgres", kind="server", factory=_make_postgres, resolve_options=_no_options),

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 796-822
  symbol: `register_wiki_backend`
  excerpt: |
    _EXTRA_BACKENDS[name] = factory
    _EXTRA_SPECS[name] = WikiBackendSpec(name=name, kind=kind, factory=factory, resolve_options=resolve_options)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 765-776
  symbol: `_make_postgres`
  excerpt: |
    from parrot.knowledge.graphindex.pg_schema import GRAPHINDEX_PG_DSN
    from parrot.knowledge.wiki.postgres_store import PostgresWikiStore
    return PostgresWikiStore(dsn=kwargs.get("dsn") or GRAPHINDEX_PG_DSN, wiki_name=wiki_name, schema=...)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py`
  lines: 87-116
  symbol: `register_source_backend`
  excerpt: |
    SourceBackendFactory = Callable[..., SourceManifestBackend]
    def register_source_backend(name: str, factory: SourceBackendFactory) -> None:
        _SOURCE_BACKENDS[name] = factory

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py`
  lines: 281-380
  symbol: `AsyncSourceBackendBridge`
  excerpt: |
    register_source_backend("sqlite", _create_sqlite_backend)
    register_source_backend("json", _create_json_backend)
    register_source_backend("arangodb", _create_arango_backend)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 199-246
  symbol: `create_ontology_graph_store`
  excerpt: |
    factory = _ONTOLOGY_BACKENDS.get(backend)
    if factory is not None:
        return factory(**options)
    if backend == "federated": ...
    if backend == "sqlite": ...
    if backend == "arangodb": ...

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py`
  lines: 104-141
  symbol: `register_query_validator`
  excerpt: |
    _VALIDATORS: dict[str, Callable[[str, int | None], Awaitable[str]]] = {}
    ...
    register_query_validator("aql", validate_aql)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 661-702
  symbol: `rank_by_cosine`
  excerpt: |
    def rank_by_cosine(embedding, candidates: list[tuple[dict, list[float]]], limit: int = 10):
        """... Shared by every backend — brute-force in-process scan, appropriate
        at wiki scale (10³–10⁴ pages)."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 872-893
  symbol: `BaseWikiStore`
  excerpt: |
    class BaseWikiStore(ABC):
        """Contract for wiki retrieval-plane backends. ..."""
        supports_attrs: bool = False

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py`
  lines: 1-50
  symbol: `PostgresWikiStore`
  excerpt: |
    the SECOND contract implemented over the SAME ``graphindex.*`` schema as PostgresPersistence (spec U1)
    ...
    :meth:`orphan_sources` always returns ``[]`` ... and :meth:`dump_edges`
    is not namespace-scoped (``graphindex.edges`` has no ``namespace`` column

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py`
  lines: 61-127
  symbol: `_row_to_symbol_record`
  excerpt: |
    from parrot.knowledge.graphindex.pg_schema import (...)
    from parrot.knowledge.wiki.store import (..., estimate_tokens,)
    def _row_to_symbol_record(row: asyncpg.Record) -> SymbolRecord:   # L77
    def _parse_updated_at(value) -> datetime:                         # L100
    def _fmt_ts(value) -> Optional[str]:                              # L118
    class PostgresWikiStore(BaseWikiStore):                           # L127

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/arango_store.py`
  lines: 36-137
  symbol: `ArangoDBWikiStore`
  excerpt: |
    from parrot.knowledge.wiki.store import (..., estimate_tokens, rank_by_cosine,)
    def _now_iso() -> str:              # L55
    def document_key(identity) -> str:  # L75
    def edge_key(src, dst, rel) -> str: # L119

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 455-560
  symbol: `_row_to_symbol_record`
  excerpt: |
    def _now_iso() -> str:                       # L455
    def estimate_tokens(text: str) -> int:       # L481
    def _fts_query(query: str) -> str:           # L505
    def _row_to_symbol_record(row) -> SymbolRecord:  # L539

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

- path: `packages/ai-parrot/pyproject.toml`
  lines: 245-249
  symbol: `bigquery`
  excerpt: |
    bigquery = [
        "aiogoogle>=5.17,<6",
        "google-cloud-bigquery>=3.30.0",
    ]

- path: `packages/ai-parrot/pyproject.toml`
  lines: 242
  symbol: `db`
  excerpt: |
    "asyncdb[bigquery,mongodb,arangodb,influxdb,boto3,sqlalchemy]>=2.16.2",

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 73-75
  symbol: `bigquery`
  excerpt: |
    bigquery = [
        "google-cloud-bigquery>=3.30.0",

- path: `packages/ai-parrot-semantic/pyproject.toml`
  lines: 15-16
  symbol: `duckdb`
  excerpt: |
    duckdb = ["duckdb>=1.0"]
    bigquery = ["google-cloud-bigquery>=3.30"]

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 322-324
  symbol: `BIGQUERY_PROJECT_ID`
  excerpt: |
    BIGQUERY_CREDENTIALS = config.get("BIGQUERY_CREDENTIALS")
    BIGQUERY_PROJECT_ID = config.get("BIGQUERY_PROJECT_ID", fallback="navigator")
    BIGQUERY_DATASET = config.get("BIGQUERY_DATASET", fallback="navigator")

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 31-110
  symbol: `resolve_pg_settings`
  excerpt: |
    _VALID_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
    def validate_schema_name(schema: str) -> None:                                  # L34
    class PgSettings(BaseModel):                                                    # L69
    def resolve_pg_settings(*, dsn=None, schema=None) -> PgSettings:                # L78
    _LAZY_SETTING_FIELDS = {...}; def __getattr__(name)                             # L107-115

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/pg_schema.py`
  lines: 24
  symbol: `validate_schema_name`
  excerpt: |
    def validate_schema_name(schema: str) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 210-237
  symbol: `SQLiteOntologyGraphStore._tenant_path`
  excerpt: |
    """Resolve the tenant's database file inside the configured root."""   # <root>/<sha256(tenant_id)>.sqlite

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 162-171
  symbol: `SQLitePersistence._db_path`
  excerpt: |
    """Return the path to the tenant's SQLite database file."""

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  lines: 20
  symbol: `_validate_bq_resource`
  excerpt: |
    def _validate_bq_resource(name: str, context: str) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 235-254
  symbol: built-in backend registrations
  excerpt: |
    236:        name="sqlite",
    239:        capabilities=("incremental", "source_coherence"),
    243:        name="postgres",
    245:        capabilities=("temporal", "embeddings", "hybrid", "incremental", "source_coherence"),
    246:        extra="graphindex-postgres",
    249:        name="arangodb",

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 60-126
  symbol: `resolve_pg_settings`
  excerpt: |
    60:DEFAULT_PG_SCHEMA = "graphindex"
    97:    schema_name = str(resolve_setting("GRAPHINDEX_PG_SCHEMA", explicit=schema, default=DEFAULT_PG_SCHEMA))
    100:        dsn=resolve_setting("GRAPHINDEX_PG_DSN", explicit=dsn),

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 211-345
  symbol: Postgres DDL
  excerpt: |
    CREATE TABLE IF NOT EXISTS {schema}.nodes / node_versions (EXCLUDE USING gist) / edges / embeddings vector(dim)
    / symbols / files / commits / commit_items

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 207-226
  symbol: `PostgresPersistence`
  excerpt: |
    class PostgresPersistence:   # __init__(dsn=None, *, pool=None, schema='graphindex') :226

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  symbol: `_node_content_hash`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#_node_content_hash
  excerpt: |
    Compute the stable no-op-detection hash for a node's persisted fields.

- path: `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py`
  lines: 1-45
  symbol: `case_apply_and_revert`
  excerpt: |
    """Reusable GraphPersistence conformance cases (FEAT-540 M7).
    Import the ``case_*`` coroutines (or ``ALL_CASES`` / ``STATELESS_CASES``) from a per-backend test and call each
    with a fresh ``persistence`` and a ``ctx`` that has a ``tenant_id``.

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py`
  lines: 102-191
  symbol: `GraphPersistence`
  excerpt: |
    - ``apply_update`` is atomic ... allocates ``CommitReceipt.seq`` ... strictly monotonic per tenant
      (SQLite: rowid/seq table, Postgres: sequence, Arango: ``_next_seq`` doc; HelixDB: Meta counter);

- path: `sdd/proposals/graphindex-postgres-backend.proposal.md`
  symbol: FEAT-520 proposal
  wiki_page_id: file:sdd/proposals/graphindex-postgres-backend.proposal.md (score 1.00, query "graphindex postgres backend U1 shared schema wiki store")
  excerpt: |
    Postgres backend for GraphIndex — native bitemporal plane + one-pass hybrid retrieval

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

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 174-215
  symbol: `create_ontology_graph_store`
  wiki_page_id: file:sdd/state/FEAT-1008/findings/F002-graph-store-implementers-and-backend-registry.md (score 0.66, query "ontology graph store contracts sqlite federated validators")
  excerpt: |
    _ONTOLOGY_BACKENDS: dict[str, Callable[..., GraphDocumentStore]] = {}
    factory = _ONTOLOGY_BACKENDS.get(backend)
    if factory is not None:
        return factory(**options)
    if backend == "sqlite":
        from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
        return SQLiteOntologyGraphStore(**options)
    if backend == "arangodb":
        from parrot.knowledge.ontology.graph_store import ArangoOntologyGraphStore

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 183-200
  symbol: `SQLiteOntologyGraphStore`
  excerpt: |
    class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):
        dialect: ClassVar[str] = "sqlite"
        def __init__(self, root: Path | str) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  symbol: `validate_sqlite_query`
  wiki_page_id: file:sdd/tasks/completed/TASK-6276-ontology-sqlite-validation.md (score 0.51)
  excerpt: |
    - Aceptar una sentencia SELECT/UNION o WITH no recursivo. Revisar AST completo: solo documents/edges o aliases CTE;
      rechazar nombres calificados, tablas físicas/sistema, escrituras, PRAGMA, ATTACH/DETACH, extensiones y referencias a archivos.
    - Permitir json_extract/lower/upper/length/coalesce/cast/count/sum/avg/min/max ... max_depth no habilita CTE recursivo de usuario.
    async def validate_sqlite_query(text: str, max_depth: int | None = None) -> str:
    register_query_validator("sqlite", validate_sqlite_query)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py`
  lines: 107-120
  symbol: `register_query_validator`
  excerpt: |
    def register_query_validator(dialect: str, validator: Callable[[str, int | None], Awaitable[str]]) -> None   # :107
    async def validate_query(dialect: str, text: str, max_depth: int | None=None) -> str                         # :120

- path: `packages/ai-parrot/src/parrot/knowledge/contracts/graph_sqlite.py`
  lines: 151-274
  symbol: `SQLiteContractGraphStore`
  excerpt: |
    class SQLiteContractGraphStore:          # no ABC base
    # "Only the ten named contracts patterns are supported"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/backends.py`
  lines: 26-55
  symbol: `create_ontology_store`
  excerpt: |
    def register_vocabulary_backend(spec: VocabularyBackendSpec) -> None:
    def create_ontology_store(backend: str | None = None, **options: Any) -> OntologyStore:

- path: `packages/ai-parrot/src/parrot/loaders/graphindex.py`
  lines: 242-242
  symbol: `create_ontology_graph_store`
  excerpt: |
    self.graph_store = create_ontology_graph_store("arangodb", arango_client=db)

- path: `sdd/tasks/completed/TASK-6338-federated-store-traversal.md`
  symbol: `TASK-6338` (FEAT-1008)
  wiki_page_id: file:sdd/tasks/completed/TASK-6338-federated-store-traversal.md (score 0.68)
  excerpt: |
    FederatedGraphStore — traversal surface, cross-plane edges and factory branch

- path: `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py`
  symbol: contract tests
  wiki_page_id: file:packages/ai-parrot/tests/knowledge/ontology/test_contracts.py (score 0.77)
  excerpt: |
    Ontology contracts and validator dispatch tests (FEAT-540 M8).

## Notes

*From FC-003:*
- The brainstorm lists `_BUILTIN_WIKI_BACKENDS` as `{"sqlite","memory","arangodb","postgres"}` at
  store.py:784-789 — confirmed.
- `AsyncSourceBackendBridge._run` error text is hard-coded to `backend='arangodb'` (sources_backend.py
  L303-307); reusing the bridge for BigQuery gives a misleading message unless the text is generalized.
- A sync-client backend (google-cloud-bigquery is sync) does not need the async bridge at all: it can
  implement the synchronous `SourceManifestBackend` Protocol directly. The brainstorm proposes
  `AsyncSourceManifestBackend` + bridge, which adds a thread hop over a sync client.
- Ontology dialects registered today: `aql` (validators.py), `sqlite` (sqlite_validation.py import).
- `PostgresWikiStore` lives in `wiki/postgres_store.py` (1113 lines), `ArangoDBWikiStore` in
  `wiki/arango_store.py` (1350 lines) — not in `wiki/store.py` as the brainstorm's "Existing Code to Reuse"
  implies for the U1 pattern.

*From FC-004:*
- Answer to the brainstorm's open question "shared U1 vs separate tables": the U1 precedent already paid a
  price for sharing (`orphan_sources` blind, `dump_edges` unscoped). The brainstorm itself proposes a
  dedicated `wiki_sources` table "so `orphan_sources()` works" — i.e. it already departs from pure U1.
- `_now_iso` now exists in 4 places (wiki/store.py, wiki/arango_store.py, graphindex/persist_sqlite.py,
  graphindex/persist_arango.py).
- `search_vector` fallback below the vector-index threshold can be `rank_by_cosine` over fetched vectors
  (the Arango pattern, arango_store.py L1170-1194) — already written.
- [cross-lane: type=wiki_query, intent=is there a wiki-store contract test suite a new backend plugs into?
  Only `tests/knowledge/wiki/test_sqlite_benchmark_contract.py` matched `*contract*`.]

*From FC-006:*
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

*From FC-013:*
- Settings precedent to copy: `pg_schema.resolve_pg_settings()` + `PgSettings` + module `__getattr__` for
  lazy `GRAPHINDEX_PG_*` — a framework-free settings resolver that does NOT import `parrot.conf`
  (`backends._create_postgres` docstring: "the graph tree is framework-free and no longer falls back to the
  parrot.conf database default"). The brainstorm's "Verified Imports" lists
  `from parrot.conf import BIGQUERY_CREDENTIALS, ...` for use by the kernel — importing `parrot.conf` from
  the knowledge tree is what FEAT-540 removed. Use a `BigQuerySettings` + `resolve_bigquery_settings()` in the
  same style (and note `BIGQUERY_PROJECT_ID`/`BIGQUERY_DATASET` silently default to `"navigator"` in conf).
- Dependency note: adding `google-cloud-bigquery-storage` + `db-dtypes` to core `[bigquery]` is additive.
  `pandas-gbq` arrives only through `asyncdb[bigquery]` (`[db]` extra), not through core `[bigquery]`; if the
  feature reuses the asyncdb driver, core `[bigquery]` must add `asyncdb[bigquery]` or the plane needs
  `ai-parrot[db,bigquery]`.
- Tenant naming: SQLite ontology hashes the tenant id (opaque but collision-free); the brainstorm proposes
  `<prefix>_<sanitized>` + hash-on-collision. A single helper `tenant_physical_name(tenant_id, *, prefix,
  pattern, max_len)` in `knowledge/common/` would serve BigQuery datasets and replace the two
  `validate_schema_name` copies' callers. BigQuery dataset ids allow `[A-Za-z0-9_]`, max 1024 chars.
- [cross-lane: type=git_log, intent=when/why was aiogoogle added to the core [bigquery] extra (the
  BigQueryGraphAdapter feature id) — to name the owner of the async REST stack.]

*From FW-003:*
- Line numbers come from FEAT-824 findings dated 2026-11-06 and can have drifted; the brainstorm's own Code Context gives `backends.py:22-116`, consistent with these.
- Postgres tenancy is ONE schema (`graphindex`) with rows scoped by tenant/namespace, not a schema per tenant; the brainstorm's dataset-per-tenant is the SQLite model (`<tenant_id>.db`) and the Arango model, not the Postgres one. "Mirror `PostgresPersistence`'s U1" and "dataset per tenant" are two different layouts and the brainstorm asks for both.
- Monotonic `seq` is a hard part of the base contract (`apply_update`). BigQuery has no sequence; the brainstorm proposes a multi-statement transaction on a metadata table.
- [cross-lane: type=read, intent=persist_sqlite.py vs persist_postgres.py — which commit/revert/pre-image helpers are duplicated and could move to a shared module before a third SQL backend is written]
- [cross-lane: type=grep, intent=how PostgresPersistence scopes tenants inside the shared graphindex schema (tenant_id column vs namespace) — packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py]
- Known open issue on this seam: `ledger::issue:dc9271bcf6b3` — `GraphIndexLoader._CapturingPersistence` hides backend capabilities and leaks connections (FEAT-540 review finding).

*From FW-004:*
- Line numbers are from 2026-11-06; the brainstorm's Code Context places `WikiBackendSpec` at 714 and `BaseWikiStore` at 872, a 2-line drift.
- The brainstorm's Impact table says "`wiki/store.py` modifies — add lazy `bigquery` entry in `_BUILTIN_WIKI_BACKENDS` (or register via `register_wiki_backend`)". The second form needs an import side effect to run; built-in lazy entries are how `postgres` is wired.
- `BaseWikiStore` also carries a symbols surface (`upsert_symbols`, `find_symbols`, `search_symbols_fts`) and `page_hashes`; the brainstorm's BigQuery table list (`wiki_pages_log`, `wiki_edges_log`, `wiki_page_attrs`, `wiki_embeddings`, `wiki_meta`, `wiki_sources_log`) has no symbols table.
- Two more planes ride on the wiki store contract and are SQLite-only: the SDD ledger (`LedgerStore(SQLiteWikiStore)`) and the SQL schema overlay (`SchemaStore(SQLiteWikiStore)`) — unaffected by a BigQuery backend.
- [cross-lane: type=grep, intent=current list of register_source_backend(...) calls in wiki/sources_backend.py — is there a postgres one today]
- [cross-lane: type=grep, intent=count `backend == "arangodb"` / is_server_backend branches under packages/ai-parrot/src/parrot/knowledge/wiki/ that a new server backend must pass through]

*From FW-007:*
- Line numbers for `contracts.py` come from a FEAT-1008 finding dated 2026-12-10; the brainstorm (2026-12-11) gives `register_ontology_backend` at 202 and `create_ontology_graph_store` at 212 — FEAT-1008's own merge shifted them. Trust the brainstorm's numbers, verify in the codebase lane.
- The validator is registered as an import side effect of `sqlite_validation.py`. A `bqsql` validator needs the same trigger; the brainstorm leaves "register lazily or on import of `bqsql_validation`" open. Whatever imports the SQLite validator today is the pattern to copy.
  [cross-lane: type=grep, intent=where sqlite_validation is imported so its register_query_validator side effect runs (sqlite_store.py? validators.py lazy hook?)]
- The validator contract is `(text, max_depth) -> text`; it has no hook for a cost guard. `maximum_bytes_billed` belongs in the store's execute path, as the task says for SQLite ("el límite temporal/filas pertenece al backend").
- `test_contracts.py` is described as "contracts and validator dispatch tests", not a backend conformance suite like GraphIndex's `persistence_conformance.py`. A third SQL-ish graph store (BigQuery) and the planned SurrealDB one (FEAT-824 Phase 4) would both need one.
  [cross-lane: type=glob, intent=is there a reusable GraphDocumentStore/OntologyTraversalStore conformance module under packages/ai-parrot/tests/knowledge/ontology/ (FEAT-824 Phase 2 added one for the vocabulary plane only?)]
- Known issues on this seam: `ledger::issue:461b9b14b1c2` (unbuilt SQLite plane reported as `invalid` by `FederatedGraphStore._failure`), `ledger::issue:b1795e59ef40` (`OntologyAgent` reads private `TenantOntologyManager._db_template`), `ledger::issue:39ef1ead652a` (FEAT-540 follow-ups: mixin dialect wiring).
- `TenantContext.arango_db` was a required field as of 2026-11-06 (FEAT-824 F007); a BigQuery store needs a tenant→dataset mapping that does not ride on that field.
  [cross-lane: type=grep, intent=TenantContext fields today in ontology/schema.py:775 — is there a backend-neutral database/namespace field after FEAT-998]
