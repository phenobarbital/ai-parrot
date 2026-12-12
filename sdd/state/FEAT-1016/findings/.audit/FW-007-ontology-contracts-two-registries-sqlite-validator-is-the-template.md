---
id: FW-007
query_id: Q005
type: wiki_query
intent: "Ontology backend contracts, SQLite store, FederatedGraphStore, query validators (FEAT-998/1008)."
executed_at: 2026-12-11T21:39:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-007 — Ontology graph plane: two implementers, a registry consulted before two hard-coded lazy branches, and a SQLite validator whose rules are almost all dialect-neutral

## Summary

`ontology/contracts.py` defines `GraphDocumentStore`, `OntologyTraversalStore` (with `dialect: ClassVar[str]`), `ExternalEndpointEdgeStore`, `UpsertResult`, `DynamicQuery`, `register_ontology_backend(name, factory)` and `create_ontology_graph_store(backend, **options)`. The factory checks `_ONTOLOGY_BACKENDS` first and then falls through to hard-coded lazy `if backend == "sqlite"` / `"arangodb"` branches (FEAT-1008 added a `federated` branch the same way). No non-test code calls `register_ontology_backend`. Implementers: `ArangoOntologyGraphStore` (`aql`) and `SQLiteOntologyGraphStore` (`sqlite`); `SQLiteContractGraphStore` is duck-typed and partial. The SQLite validator (`sqlite_validation.py`, FEAT-998 TASK-6276) is a sqlglot AST allowlist: one `SELECT`/`UNION` or non-recursive `WITH`; relations limited to `documents`/`edges` or CTE aliases; qualified names, system tables and writes rejected; a function allowlist (`json_extract`, `lower`, `upper`, `length`, `coalesce`, `cast`, aggregates). Only the parse dialect, the function allowlist and the SQLite-only rejections (`PRAGMA`, `ATTACH`) are dialect-specific. A `validate_bqsql` "mirroring `sqlite_validation.py`" would duplicate the walker; the refactor is a shared validator core parameterized by `(sqlglot dialect, allowed functions, extra rejected node types, recursion policy)`. One difference to settle: the SQLite validator **forbids user recursive CTEs** (`max_depth` does not enable them), while the brainstorm specifies "depth-bounded recursive CTEs" for `bqsql`. A separate vocabulary plane (`ontology/vocabulary/`: `OntologyStore` Protocol, `register_vocabulary_backend`, `PostgresOntologyStore`, snapshot store) exists since FEAT-824 Phase 2 and is not mentioned in the brainstorm.

## Citations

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

- Line numbers for `contracts.py` come from a FEAT-1008 finding dated 2026-12-10; the brainstorm (2026-12-11) gives `register_ontology_backend` at 202 and `create_ontology_graph_store` at 212 — FEAT-1008's own merge shifted them. Trust the brainstorm's numbers, verify in the codebase lane.
- The validator is registered as an import side effect of `sqlite_validation.py`. A `bqsql` validator needs the same trigger; the brainstorm leaves "register lazily or on import of `bqsql_validation`" open. Whatever imports the SQLite validator today is the pattern to copy.
  [cross-lane: type=grep, intent=where sqlite_validation is imported so its register_query_validator side effect runs (sqlite_store.py? validators.py lazy hook?)]
- The validator contract is `(text, max_depth) -> text`; it has no hook for a cost guard. `maximum_bytes_billed` belongs in the store's execute path, as the task says for SQLite ("el límite temporal/filas pertenece al backend").
- `test_contracts.py` is described as "contracts and validator dispatch tests", not a backend conformance suite like GraphIndex's `persistence_conformance.py`. A third SQL-ish graph store (BigQuery) and the planned SurrealDB one (FEAT-824 Phase 4) would both need one.
  [cross-lane: type=glob, intent=is there a reusable GraphDocumentStore/OntologyTraversalStore conformance module under packages/ai-parrot/tests/knowledge/ontology/ (FEAT-824 Phase 2 added one for the vocabulary plane only?)]
- Known issues on this seam: `ledger::issue:461b9b14b1c2` (unbuilt SQLite plane reported as `invalid` by `FederatedGraphStore._failure`), `ledger::issue:b1795e59ef40` (`OntologyAgent` reads private `TenantOntologyManager._db_template`), `ledger::issue:39ef1ead652a` (FEAT-540 follow-ups: mixin dialect wiring).
- `TenantContext.arango_db` was a required field as of 2026-11-06 (FEAT-824 F007); a BigQuery store needs a tenant→dataset mapping that does not ride on that field.
  [cross-lane: type=grep, intent=TenantContext fields today in ontology/schema.py:775 — is there a backend-neutral database/namespace field after FEAT-998]
