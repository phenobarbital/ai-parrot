---
id: FW-003
query_id: Q025
type: wiki_page
intent: "Orient: ontology backend spec (FEAT-824) — backends, registry, what was specified but not built."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — Two ontology store surfaces and two registries already exist; a federated store is one more registered backend, not a new seam

## Summary

FEAT-540 gave the ontology graph a backend-neutral contract (`GraphDocumentStore`, `OntologyTraversalStore`) with an in-process registry: `register_ontology_backend(name, factory)` / `create_ontology_graph_store(backend, **options)`, built-ins `sqlite` and `arangodb`. FEAT-824 (approved) added a **second, different** surface under `ontology/vocabulary/`: the `OntologyStore` Protocol (`version`, `status`, `get`, `resolve`, `expand`, `neighbors`, `canonical`, `export`) with its own registry (`register_vocabulary_backend`, `create_ontology_store`) and a shipped `PostgresOntologyStore`. FEAT-1008's federated store should enter through `register_ontology_backend("federated", ...)` and build each member with `create_ontology_graph_store`; it should not add a third factory. No Postgres implementation of `GraphDocumentStore` is registered in source: the only non-test caller of the registry is `loaders/graphindex.py`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 177-184
  symbol: `register_ontology_backend`
  wiki_page_id: file:sdd/state/FEAT-824/findings/.audit/FW-001-ontology-graph-store-backend-registry.md (score 1.00, query "decision ontology graph store contract backend neutral")
  excerpt: |
    def register_ontology_backend(name: str, factory: Callable[..., GraphDocumentStore]) -> None:
        _ONTOLOGY_BACKENDS[name] = factory
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 187-215
  symbol: `create_ontology_graph_store`
  excerpt: |
    factory = _ONTOLOGY_BACKENDS.get(backend)
    if factory is not None:
        return factory(**options)
    if backend == "sqlite": ... SQLiteOntologyGraphStore(**options)
    if backend == "arangodb": ... ArangoOntologyGraphStore(**options)
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/contracts.py`
  lines: 147-217
  symbol: `OntologyStore`
  wiki_page_id: file:sdd/tasks/completed/TASK-5261-vocabulary-postgres-store.md (score 1.00, query "PostgreSQL ontology store OntologyStore resolve expand neighbors")
  excerpt: |
    class OntologyStore(Protocol):
        async def version(self, ontology_id: str) -> int:
        async def resolve(
        async def expand(
        async def neighbors(
        async def canonical(self, ontology_id: str, iris: Sequence[str]) -> dict[str, str]:
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/backends.py`
  lines: 26-55
  symbol: `create_ontology_store`
  excerpt: |
    def register_vocabulary_backend(spec: VocabularyBackendSpec) -> None:
    def create_ontology_store(backend: str | None = None, **options: Any) -> OntologyStore:
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/postgres_store.py`
  lines: -
  symbol: `PostgresOntologyStore`
  excerpt: |
    (task TASK-5261) class PostgresOntologyStore — backend_name = "postgres"; store + factory _create_postgres
- path: `packages/ai-parrot/src/parrot/loaders/graphindex.py`
  lines: 242-242
  symbol: `create_ontology_graph_store`
  excerpt: |
    self.graph_store = create_ontology_graph_store("arangodb", arango_client=db)
- path: `sdd/specs/ontology-backend.spec.md`
  lines: -
  wiki_page_id: file:sdd/specs/ontology-backend.spec.md
  excerpt: |
    Feature ID FEAT-824 · Status approved — "Ontology backend — retire ArangoDB (programme) + PostgreSQL OntologyStore"
    Each ArangoDB plane gets one destination and enters through a seam that already exists.
    G1-12 | GraphDocumentStore shape: tables created at runtime, upsert by key, soft delete, equality filters, one namespace/database per tenant with no cross-tenant read

## Notes

- **Naming collision for the spec.** The name `FederatedOntologyStore` reads as an implementation of the vocabulary `OntologyStore` Protocol, which it is not. The spec should either rename it (it federates `GraphDocumentStore` + `OntologyTraversalStore`) or state the distinction explicitly.
- **Programme conflict to resolve.** FEAT-824 is an approved programme that retires ArangoDB plane by plane and whose requirement G1-12 demands "one namespace/database per tenant with no cross-tenant read" for the `GraphDocumentStore` shape. A graph plane shared across tenants (FEAT-1008's base layer) reads across that boundary by design. Not verified here: which FEAT-824 phase owns a Postgres `GraphDocumentStore` and whether it is built — the wiki page is truncated at 253 lines.
- "FEAT-1008 says postgres is a graph-plane backend" needs checking: the registered graph backends are `sqlite` and `arangodb` only.
- [cross-lane: type=grep, intent=find any GraphDocumentStore subclass besides SQLiteOntologyGraphStore and ArangoOntologyGraphStore (Postgres, composite, routing) across packages/]
- [cross-lane: type=git_log, intent=FEAT-824 phase status: which phases are merged, and whether an unmerged branch carries a Postgres GraphDocumentStore]
