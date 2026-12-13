---
id: ADR-0010
title: Graph backends — retire ArangoDB for PostgreSQL + SurrealDB
status: accepted
---

## Context

Source: `sdd/proposals/SPEC_ontology_backend_postgres_surrealdb.md`; `sdd/specs/ontology-backend.spec.md` (FEAT-824).

The decision to retire ArangoDB and adopt PostgreSQL + SurrealDB addresses licensing issues with ArangoDB Community Edition, which ships under a Community License without commercial-use rights and with a 100 GiB cap. This limitation is incompatible with the distribution MIT license of ai-parrot for commercial use.

Four selection criteria guided the evaluation of graph database engines:
1. Open-source non-enterprise licensing
2. No paid SaaS requirements
3. Deployable on the AWS services currently in use
4. Simpler platform architecture

## Decision

PostgreSQL (vocabulary, GraphIndex, vectors) + SurrealDB 3.3.x server mode (instance graph, wiki knowledge store) will be adopted as the primary graph backends, subject to the G1 verdict.

PostgreSQL with AGE was passed over because the Postgres of production runs on Amazon RDS and AWS does not allow the AGE extension to be installed.

FalkorDB was rejected due to its SSPL license, per-graph write serialization, and lack of BM25 support. It was ranked second by the evaluation criteria.

HelixDB was rejected due to its single writer process limitation and GPL-3.0 Python client license.

The positions established by FEAT-540 and FEAT-670 that ArangoDB stays are hereby reversed.

BSL 1.1 licensing for SurrealDB is acceptable because its binaries carry no commercial-use restriction and ai-parrot does not redistribute them.

## Consequences

Removal of ArangoDB is planned as the last phase (D-P7). The research note's advice to keep ArangoDB as an optional adapter is not followed because maintaining multiple backends increases complexity and the licensing restrictions make it unsuitable for commercial deployments.

FEAT-670 (HelixDB provider) is superseded by this decision.

## Amendment (2026-12-11 — FEAT-1016: Optional GCP BigQuery Backend)

PostgreSQL + SurrealDB remains the primary, default, open-source graph and wiki backend for self-hosted and AWS deployments; none of decisions `d1`–`d6` are relaxed or replaced.

For GCP-native deployments that standardize on serverless managed analytics storage and accept GCP billing, **Google BigQuery** (paired with an optional in-process DuckDB Arrow snapshot cache) is permitted as an **opt-in** backend across the FEAT-540 knowledge registries (`GraphIndex`, `Ontology`, `LLM Wiki`, plus PageIndex export/hydrate and `BigQueryStore`):

1. **Opt-in only**: BigQuery dependencies live exclusively behind the optional `[bigquery]` extra and lazy `"module:callable"` factories; default installs and FEAT-540 import ceilings remain unaffected.
2. **Shared-layer reuse**: BigQuery rides on the existing `asyncdb` driver and shared GraphIndex/Ontology SQL abstractions rather than maintaining an isolated bespoke client stack.
3. **No deprecation of PostgreSQL + SurrealDB**: PostgreSQL + SurrealDB remains the reference implementation and primary supported deployment target.

## Decision Metadata

```yaml
schema_version: 1
document_id: seed-graph-backends-postgres-surrealdb
entries:
  - id: d1
    statement: Ontology in PostgreSQL relational with materialized closure
    relation: requires
    about: [knowledge-graphindex]
    targets: [dir:packages]
    rationale: RDS already exists; AGE not installable; RDF stores lack vector and GraphRAG backends; router needs JOINs, trgm and pgvector, not traversals

  - id: d2
    statement: The ontology is append-only + versioned; never delete an IRI, deprecate it (deprecated, replaced_by)
    relation: requires
    about: [knowledge-graphindex]
    targets: [dir:packages]
    rationale: Integrity referential between stores by convention; allows deterministic propagation

  - id: d3
    statement: Local reads the ontology from a read-only SQLite snapshot by (ontology_id, version)
    relation: requires
    about: [knowledge-graphindex]
    targets: [dir:packages]
    rationale: Read-mostly; eliminates a local daemon; works offline

  - id: d4
    statement: Wiki/Bookstore/L1 in SurrealDB server mode in both modes
    relation: requires
    about: [knowledge-wiki]
    targets: [dir:packages]
    rationale: Only evaluated engine with real BM25 + HNSW + fusion + edges with properties + unlimited namespaces; same SurrealQL local and central

  - id: d5
    statement: OKF bundles live in git; Surreal is derived index + graph. Only entities, syntheses and annotations not derivable from git use delta log
    relation: requires
    about: [knowledge-wiki]
    targets: [dir:packages]
    rationale: Page conflicts resolved in git; re-ingestion is idempotent by (path, commit)

  - id: d6
    statement: Seam between stores by IRI as string in Surreal; retrieval in two steps (expand in ontology → filter in Surreal)
    relation: requires
    about: [knowledge-graphindex, knowledge-wiki]
    targets: [dir:packages]
    rationale: No JOIN between engines; expansion returns dozens of IRIs, filter is cheap

  - id: d7
    statement: Google BigQuery is allowed as an opt-in GCP-only knowledge backend behind lazy FEAT-540 factories and the asyncdb driver; PostgreSQL + SurrealDB remains the primary default backend
    relation: permits
    about: [knowledge-graphindex, knowledge-wiki, knowledge-ontology]
    targets: [dir:packages]
    rationale: Serves serverless GCP deployments without violating AWS/open-source defaults or adding core dependencies (FEAT-1016)
```