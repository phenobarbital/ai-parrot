---
id: FC-004
query_id: Q004
type: grep
intent: "Any composite, layered, chained, overlay or routing store over GraphDocumentStore / OntologyTraversalStore."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — No composite graph store exists; a backend registry does

## Summary

Exactly two classes implement both graph contracts: `ArangoOntologyGraphStore` and
`SQLiteOntologyGraphStore`. No class composes, layers or routes over them (a search for
`class (Federated|Layered|Composite|Chained|Overlay|Routing|Multi)…(Store|Reader|Service)` outside
tests returns only `FederatedWikiStore` and an unrelated search toolkit). A third store,
`SQLiteContractGraphStore`, implements part of the surface by duck typing without subclassing either
ABC. `register_ontology_backend` already lets a backend be added without editing
`create_ontology_graph_store`. Covers Q004 and Q014.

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

## Notes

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
