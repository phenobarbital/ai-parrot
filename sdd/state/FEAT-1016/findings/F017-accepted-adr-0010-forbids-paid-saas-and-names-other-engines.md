---
id: F017
query_id: Q008
type: wiki_page
intent: "ontology-backend proposal (FEAT-824): overlap with the ontology plane proposed here."
executed_at: 2026-12-11T21:36:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-001]
---

# F017 — An accepted ADR (ADR-0010, FEAT-824) already assigns every ArangoDB plane to PostgreSQL or SurrealDB, and lists "no paid SaaS" and "deployable on the AWS services in use" as selection criteria

## Summary

FEAT-824 (`ontology-backend`, spec approved) is a seven-phase programme that retires ArangoDB. Its ADR-0010 (`status: accepted`) names the engines per plane: PostgreSQL (vocabulary, GraphIndex, vectors) and SurrealDB 3.3.x server mode (instance graph with dialect `surrealql`, wiki, source manifest, Bookstore, L1 cache). The four selection criteria are: open-source non-enterprise, **no paid SaaS**, **deployable on the AWS services currently in use**, simpler platform. Binding decision D-P2 says every new backend is a registered implementation of an existing FEAT-540 contract. Phase 1 is complete (G1 = GO), Phase 2 (PostgreSQL `OntologyStore` under `ontology/vocabulary/`) is delivered in code, Phases 3–7 are not started. The brainstorm cites FEAT-824 only as "exploring a PostgreSQL + SurrealDB direction" and does not mention the ADR, its criteria, or D-P1…D-P7. BigQuery is a paid GCP SaaS, so the brainstorm contradicts criteria 2 and 3 unless it is framed as an opt-in coexisting backend outside the retirement programme, or the ADR is amended.

## Citations

- path: `docs/decisions/graph-backends-postgres-surrealdb.md`
  symbol: `ADR-0010` (Context, criteria 1–4; Decision; Decision Metadata d1–d6)
  wiki_page_id: file:docs/decisions/graph-backends-postgres-surrealdb.md (direct wiki_page)
  excerpt: |
    status: accepted
    Four selection criteria guided the evaluation of graph database engines:
    1. Open-source non-enterprise licensing
    2. No paid SaaS requirements
    3. Deployable on the AWS services currently in use
    4. Simpler platform architecture
    PostgreSQL (vocabulary, GraphIndex, vectors) + SurrealDB 3.3.x server mode (instance graph, wiki knowledge store)

- path: `wiki/knowledge/ontology-backend-programme.md`
  symbol: `Plane-to-destination map` / `Binding decisions` / `Phases and gates`
  wiki_page_id: file:wiki/knowledge/ontology-backend-programme.md (score 64.40, query "ontology-backend spec FEAT-824 phases SurrealDB spike G1 verdict")
  excerpt: |
    | Ontology instance graph | ArangoOntologyGraphStore, dialect aql | SurrealDB store, dialect surrealql | register_ontology_backend, TraversalPattern.query_templates, register_query_validator | 4 |
    | Wiki, source manifest, Bookstore, L1 synthesis cache | ... | SurrealDB KnowledgeStore | register_wiki_backend, SourceManifestBackend | 3 |
    | GraphIndex structural plane | sqlite, postgres, arangodb | sqlite, postgres (shipped) | register_graph_backend | 7 |
    D-P2 — Seams, not parallel abstractions. Every new backend is a registered implementation of an existing FEAT-540 contract.
    Phase 1 complete, G1 = GO · Phase 2 delivered in code · Phases 3 to 7 not started. Each one needs a follow-on spec.

- path: `sdd/specs/ontology-backend.spec.md`
  lines: 147-147
  symbol: `D-P3`
  wiki_page_id: file:sdd/state/FEAT-1008/findings/F015-arangodb-retirement-programme-graph-backend.md
  excerpt: |
    - **D-P3 — Instance graph goes to SurrealDB** (user decision, 2026-11-06).
    | G1-12 | GraphDocumentStore shape: ... one namespace/database per tenant with no cross-tenant read | D-P3 |   (line 202)
    rejected_alternatives: ["PostgreSQL edge tables with recursive CTEs", ...]   (line 1508)

- path: `sdd/proposals/ontology-backend.proposal.md`
  symbol: `§2.2 Constraints Discovered` ("Engine selection criteria")
  wiki_page_id: file:sdd/proposals/ontology-backend.proposal.md (direct wiki_page, truncated)
  excerpt: |
    Engine selection criteria. Stated by the user and backed by the research note: open-source, non-enterprise editions only;
    no paid SaaS; deployable on the AWS services in use ...
    Implication: any backend the spec proposes is checked against these four criteria

## Notes

- The wiki programme page is dated 2026-11-07; later phase progress was not checked.
  [cross-lane: type=git_log, intent=FEAT-824 phases 3-7 — any follow-on spec, branch or merged code (surrealdb store, surrealql dialect) since 2026-11-07]
- Reuse consequence: Phases 3 and 4 will add a SurrealDB wiki store, source backend, ontology graph store, a `surrealql` validator and pattern templates through the same four registries the brainstorm targets. Any shared layer extracted for BigQuery (conformance cases, SQL validator core, tenant-name sanitizer, registry lazy-entry pattern) has a second consumer there.
- The ADR's Consequences section says "maintaining multiple backends increases complexity" as the reason not to keep ArangoDB as an optional adapter — the same argument applies to adding a fifth engine across five planes.
- G1-12 (one database per tenant, no cross-tenant read) matches the brainstorm's dataset-per-tenant constraint.
