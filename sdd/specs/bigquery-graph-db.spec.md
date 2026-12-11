---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-embeddings, ai-parrot-tools]
tags: [bigquery, graph-backend, knowledge-plane, refactor, asyncdb, duckdb, ontology, pageindex]
docs:
  policy: required
  pages:
    - wiki/knowledge/bigquery-backend.md
    - wiki/knowledge/bigquery-operations.md
---

# Feature Specification: BigQuery knowledge backends through shared contracts and asyncdb

**Feature ID**: FEAT-1016
**Date**: 2026-12-12
**Author**: Jesus Lara (with Codex)
**Status**: draft
**Target version**: next feature release after the fixed asyncdb driver is published
**Source**: `sdd/proposals/bigquery-graph-db.brainstorm.md`, refined by
`sdd/proposals/bigquery-graph-db.proposal.md` and its four resolved architecture decisions.
**Identity**: carries the already assigned FEAT-1016 from the proposal and
`sdd/state/FEAT-1016/state.json`; this is the same feature, not a second reservation or a multi-spec split.

## 1. Motivation & Business Requirements

### Problem Statement

GCP deployments need an opt-in serverless persistence option across the knowledge planes,
without operating an always-on graph cluster. Existing FEAT-540 contracts already separate
GraphIndex, ontology and wiki behavior from their backends. BigQuery should implement those
contracts and reuse the existing asyncdb driver rather than create another SDK client layer.
PostgreSQL and SurrealDB remain the primary default deployment direction under ADR-0010.

### Goals

1. G1: Add tenant-isolated, opt-in BigQuery ontology, GraphIndex and wiki/source backends.
2. G2: Extract shared persistence, SQL validation and conformance code before adding consumers.
3. G3: Use bulk load jobs and atomic publication, propagate errors and cancellation, and enforce query cost limits.
4. G4: Provide optional generation-validated DuckDB snapshots for fixed read APIs.
5. G5: Export and hydrate PageIndex directories without changing PageIndex store contracts.
6. G6: Migrate the existing BigQuery vector store to asyncdb, parameterized search and bulk loads.
7. G7: Preserve existing public APIs, backend defaults, framework-free imports and import ceilings.
8. G8: Deliver offline conformance coverage, opt-in live validation and operational documentation.

### Non-Goals (explicitly out of scope)

- Replacing PostgreSQL/SurrealDB defaults, removing ArangoDB, or changing the FEAT-824 programme.
- A separate BigQuery client manager or bulk-load SDK wrapper; asyncdb owns SDK I/O.
- PageIndex registry/toolkit rewiring; the proposal resolves this plane to export/hydrate only.
- Modifying DuckDBEngine, the existing BigQueryGraphAdapter, or AbstractClient.
- Deferred: AQL transpilation, cross-dialect federation, GCS/BI Engine/Spanner integration,
  SQLite cache mode and rustworkx serving; each needs a separately measured use case.
- Deferred: recursive dynamic bqsql, write-through caching and DuckDB FTS; fixed traversals
  and immutable snapshots are the v1 scope established by the revised proposal.

## Governing Decisions

## 2. Architectural Design
