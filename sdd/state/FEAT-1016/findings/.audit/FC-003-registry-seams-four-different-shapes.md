---
id: FC-003
query_id: Q013,Q014,Q015,Q018
type: read
intent: "Registry seams a new backend plugs into: graph, wiki, wiki sources, ontology store, ontology validators."
executed_at: 2026-12-11T21:24:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — Five registries, four shapes; three of them need no edit to core files to add a backend

## Summary

Each plane has its own registry with its own entry shape. GraphIndex: `GraphBackendSpec` with a lazy
`"module:callable"` string. Wiki: `_BUILTIN_WIKI_BACKENDS` dict of `WikiBackendSpec` (factory may be a
callable or a lazy path) plus `register_wiki_backend` for satellites (rejects nothing, but docs say names must
not collide with built-ins). Wiki sources: `register_source_backend(name, factory)` — sync contract, async
backends wrapped in `AsyncSourceBackendBridge`; only `sqlite`, `json`, `arangodb` are registered (there is no
Postgres source backend). Ontology store: `register_ontology_backend` + an if-chain for
`federated`/`sqlite`/`arangodb`. Ontology validators: `register_query_validator(dialect, async fn)`, with
`sqlite` registered as an import side effect of `sqlite_validation.py`. `register_*` calls work from any
module, so a BigQuery package can self-register without editing `contracts.py` or `sources_backend.py`; only
the built-in tables (`backends.py` loop, `_BUILTIN_WIKI_BACKENDS`) need an edit for a lazy built-in entry.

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

## Notes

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
