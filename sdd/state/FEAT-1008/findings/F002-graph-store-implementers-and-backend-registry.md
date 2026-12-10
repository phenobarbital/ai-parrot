---
id: F002
query_id: Q004
type: grep
intent: "Any composite, layered, chained, overlay or routing store over GraphDocumentStore / OntologyTraversalStore."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F002 — No composite graph store exists; a backend registry does

## Summary

Exactly two classes implement both graph contracts: `ArangoOntologyGraphStore` and
`SQLiteOntologyGraphStore`. No class composes, layers or routes over them (a search for
`class (Federated|Layered|Composite|Chained|Overlay|Routing|Multi)…(Store|Reader|Service)` outside
tests returns only `FederatedWikiStore` and an unrelated search toolkit). A third store,
`SQLiteContractGraphStore`, implements part of the surface by duck typing without subclassing either
ABC. `register_ontology_backend` already lets a backend be added without editing
`create_ontology_graph_store`. Covers Q004 and Q014.

FEAT-540 gave the ontology graph a backend-neutral contract (`GraphDocumentStore`, `OntologyTraversalStore`) with an in-process registry: `register_ontology_backend(name, factory)` / `create_ontology_graph_store(backend, **options)`, built-ins `sqlite` and `arangodb`. FEAT-824 (approved) added a **second, different** surface under `ontology/vocabulary/`: the `OntologyStore` Protocol (`version`, `status`, `get`, `resolve`, `expand`, `neighbors`, `canonical`, `export`) with its own registry (`register_vocabulary_backend`, `create_ontology_store`) and a shipped `PostgresOntologyStore`. FEAT-1008's federated store should enter through `register_ontology_backend("federated", ...)` and build each member with `create_ontology_graph_store`; it should not add a third factory. No Postgres implementation of `GraphDocumentStore` is registered in source: the only non-test caller of the registry is `loaders/graphindex.py`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 31-31
  symbol: `GraphDocumentStore`
  excerpt: |
    class GraphDocumentStore(ABC):

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 111-111
  symbol: `OntologyTraversalStore`
  excerpt: |
    class OntologyTraversalStore(ABC):

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 174-184
  symbol: `register_ontology_backend`
  excerpt: |
    _ONTOLOGY_BACKENDS: dict[str, Callable[..., GraphDocumentStore]] = {}

    def register_ontology_backend(name: str, factory: Callable[..., GraphDocumentStore]) -> None:
        """Register or replace an ontology graph-store backend factory."""
        _ONTOLOGY_BACKENDS[name] = factory

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 187-215
  symbol: `create_ontology_graph_store`
  excerpt: |
    factory = _ONTOLOGY_BACKENDS.get(backend)
    if factory is not None:
        return factory(**options)
    if backend == "sqlite":
        from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
        return SQLiteOntologyGraphStore(**options)
    if backend == "arangodb":
        from parrot.knowledge.ontology.graph_store import ArangoOntologyGraphStore
        return ArangoOntologyGraphStore(**options)
    known = ", ".join(repr(name) for name in (*_ONTOLOGY_BACKENDS, "sqlite", "arangodb"))

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 46-46
  symbol: `ArangoOntologyGraphStore`
  excerpt: |
    class ArangoOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 183-200
  symbol: `SQLiteOntologyGraphStore`
  excerpt: |
    class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):
        dialect: ClassVar[str] = "sqlite"
        def __init__(self, root: Path | str) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/contracts/graph_sqlite.py`
  lines: 151-274
  symbol: `SQLiteContractGraphStore`
  excerpt: |
    class SQLiteContractGraphStore:          # no ABC base
        async def initialize_tenant(...)
        async def upsert_nodes(...)
        async def get_all_nodes(...)
        async def edges_incident(...)
        async def execute_pattern(...)
    # "Only the ten named contracts patterns are supported"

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

- Merged from lanes: FC-004, FW-003.
- Reuse verdict, M2: `FederatedOntologyStore` is genuinely new — the spec's "Does NOT Exist" claim
  holds on `origin/dev` at e4e3b7a73b.
- Amendment candidate: the spec modifies `create_ontology_graph_store` with an
  `if backend == "federated"` lazy branch. That mirrors how the two built-ins are wired, so it is
  consistent; the alternative with zero edits to `contracts.py` is
  `register_ontology_backend("federated", …)`, which needs an import side effect somewhere to run.
  Either is defensible — the spec should say why it picked the branch, and note that a registered
  name shadows built-ins (the registry is consulted first).
- Only `"sqlite"` and `"arangodb"` are built in. No `register_ontology_backend(` call exists in
  non-test code under `packages/`, so the "Postgres" backend the user mentioned is not available as an
  ontology graph backend on dev.
  [cross-lane: type=wiki_page, intent=FEAT-824 ontology-backend spec — was a postgres ontology graph backend specified, and is it on an unmerged branch]
- Gotcha for M2: the spec's constructor raises `ValueError` "when a plane's store does not implement
  both contracts". `SQLiteContractGraphStore` (contracts demo) is duck-typed and would be rejected by
  an `isinstance` check, and it lacks `get_document_by_id` / `find_by_field`. State that such stores
  are out of scope, or the check must be structural.
- The `dialect` attribute is a `ClassVar` on the SQLite store; the spec's `dialect` property
  ("dialect of the highest-precedence plane") matters because `TraversalPattern.query_templates` is
  keyed by dialect (schema.py:261-296) — planes with different dialects each need their own template.
- **Naming collision for the spec.** The name `FederatedOntologyStore` reads as an implementation of the vocabulary `OntologyStore` Protocol, which it is not. The spec should either rename it (it federates `GraphDocumentStore` + `OntologyTraversalStore`) or state the distinction explicitly.
- **Programme conflict to resolve.** FEAT-824 is an approved programme that retires ArangoDB plane by plane and whose requirement G1-12 demands "one namespace/database per tenant with no cross-tenant read" for the `GraphDocumentStore` shape. A graph plane shared across tenants (FEAT-1008's base layer) reads across that boundary by design. Not verified here: which FEAT-824 phase owns a Postgres `GraphDocumentStore` and whether it is built — the wiki page is truncated at 253 lines.
- "FEAT-1008 says postgres is a graph-plane backend" needs checking: the registered graph backends are `sqlite` and `arangodb` only.
- [cross-lane: type=grep, intent=find any GraphDocumentStore subclass besides SQLiteOntologyGraphStore and ArangoOntologyGraphStore (Postgres, composite, routing) across packages/]
- [cross-lane: type=git_log, intent=FEAT-824 phase status: which phases are merged, and whether an unmerged branch carries a Postgres GraphDocumentStore]
