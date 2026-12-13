---
id: F010
query_id: Q027,Q031
type: glob
intent: "Conformance suites the new backend must pass and the import-ceiling tests: parameterizable or copied per backend."
executed_at: 2026-12-11T21:42:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-012]
---

# F010 — Only GraphIndex has a reusable backend conformance kit; ontology and wiki have none

## Summary

`tests/knowledge/graphindex/persistence_conformance.py` is a backend-agnostic kit: eight `case_*(persistence,
ctx)` coroutines grouped as `ALL_CASES` / `STATELESS_CASES`, imported by a per-backend test
(`test_graph_backends.py` parametrizes them for `sqlite` and `null`). A BigQuery backend plugs in with one
parametrized test and a fixture. `tests/knowledge/ontology/test_contracts.py` is NOT a conformance suite — it
tests the registry/dispatch (unregistered dialect fails closed, AQL dispatch, capability ABC separation,
custom backend registry) and does not exercise a store. The glob `tests/knowledge/wiki/*contract*` matches
only `test_sqlite_benchmark_contract.py`. So the brainstorm's "must pass … Wiki store contract tests, and
Ontology contract/validator tests" has a real target only for GraphIndex. Import ceilings are confirmed with
the cited values.

## Citations

- path: `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py`
  lines: 37-147
  symbol: `ALL_CASES`
  excerpt: |
    async def case_apply_and_revert(persistence, ctx)            # L37
    async def case_seq_monotonic(persistence, ctx)               # L48
    async def case_edge_key_identity(persistence, ctx)           # L59
    async def case_incident_edge_preimages(persistence, ctx)     # L68
    async def case_revert_conflict(persistence, ctx)             # L81
    async def case_slice_atomic_idempotent(persistence, ctx, *, stores=True)  # L91
    async def case_missing_store_reads_empty(persistence, ctx)   # L115
    async def case_errors_propagate(broken, ctx)                 # L121
    ALL_CASES: list[Case] = [...]                                # L136
    STATELESS_CASES: list[Case] = [case_missing_store_reads_empty]  # L147

- path: `packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py`
  lines: 85-96
  symbol: `test_sqlite_conformance`
  excerpt: |
    @pytest.mark.parametrize("case", ALL_CASES, ids=lambda c: c.__name__)
    async def test_sqlite_conformance(case: Any, tmp_path: Path) -> None:
    @pytest.mark.parametrize("case", STATELESS_CASES, ids=lambda c: c.__name__)
    async def test_null_conformance(case: Any) -> None:

- path: `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py`
  lines: 22-62
  symbol: `test_unregistered_dialect_fails_closed`
  excerpt: |
    async def test_unregistered_dialect_fails_closed()                    # L22
    async def test_aql_dispatch()                                         # L29
    def test_external_endpoint_capability_is_separate_abc()               # L41
    def test_federated_backend_is_built_in(tmp_path)                      # L50
    def test_dynamic_query_defaults_and_custom_backend_registry()         # L62

- path: `packages/ai-parrot/tests/knowledge/test_import_ceilings.py`
  lines: 16-26
  symbol: `CEILINGS`
  excerpt: |
    pytest.param("parrot.auth.exceptions", 150, id="auth.exceptions"),
    pytest.param("parrot.knowledge.ontology.schema", 240, id="ontology.schema"),
    pytest.param("parrot.knowledge.graphindex", 800, id="graphindex"),
    pytest.param("parrot.knowledge.graphindex.builder", 1200, id="graphindex.builder"),
    pytest.param("parrot.knowledge.wiki.cli", 850, id="wiki.cli"),

## Notes

- Refactor-first item: write `tests/knowledge/ontology/store_conformance.py` (case_* over
  `GraphDocumentStore` + `OntologyTraversalStore` + `ExternalEndpointEdgeStore`, run today against
  `SQLiteOntologyGraphStore`) and a `tests/knowledge/wiki/store_conformance.py` over `BaseWikiStore` (run
  against SQLite + InMemory) BEFORE the BigQuery stores. Without them "parity" is unverifiable, and FEAT-824
  (Postgres ontology) and helixdb-provider need the same kits.
- The conformance cases need a real store: for BigQuery that means either the live project
  (`bigquery_live` marker) or the BigQuery emulator; there is no offline fake. An offline path exists only if
  the backend's SQL layer is thin enough to test with a stubbed client — an argument for the
  `DocumentStorePersistence` reuse in FC-002 (its logic is already covered by the Arango/SQLite parity tests
  through the `GraphDocumentStore` interface, so a fake in-memory `GraphDocumentStore` exercises it offline).
- A sixth ceiling entry is not needed if BigQuery modules are reached only through lazy factories; a
  regression test should assert `google.cloud.bigquery`, `duckdb`, `pandas_gbq` stay out of `sys.modules` after
  importing the four probed modules (the probe already records `loaded_forbidden`).
- [cross-lane: type=wiki_query, intent=`_support/import_probe.py` forbidden-module list — does it already
  include google.cloud / duckdb / asyncdb.drivers?]
