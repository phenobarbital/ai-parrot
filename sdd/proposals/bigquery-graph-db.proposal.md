---
id: FEAT-1016
title: BigQuery as an optional GCP knowledge backend, built on a shared layer and the asyncdb driver
slug: bigquery-graph-db
type: feature
mode: enrichment
status: review
source:
  kind: file
  jira_key: null
  jira_url: null
  file_path: sdd/proposals/bigquery-graph-db.brainstorm.md
  fetched_at: 2026-12-11
  summary_oneline: Evaluate the bigquery-graph-db brainstorm against the code; improve reuse and refactoring
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-embeddings]
tags: [bigquery, graph-backend, knowledge-plane, refactor, asyncdb, duckdb]
research_state: sdd/state/FEAT-1016/
created: 2026-12-11
updated: 2026-12-11
---

# FEAT-1016 — BigQuery as an optional GCP knowledge backend, built on a shared layer and the asyncdb driver

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `file: sdd/proposals/bigquery-graph-db.brainstorm.md`
> **Audit**: [`sdd/state/FEAT-1016/`](../state/FEAT-1016/)

---

## 0. Origin

> evaluate this brainstorm to the code, improve re-utilization and refactor of code

The brainstorm (653 lines, commit `b05273b2c5`) recommends **Option A**: a new
`parrot.knowledge.bigquery` kernel (`BigQueryClientManager`, `BulkLoadWriter`,
`GenerationTracker`, `DuckDBSnapshotCache`) and five BigQuery plane implementations
(GraphIndex, Wiki, Ontology, PageIndex, RAG store), with dataset-per-tenant and
append-only tables. The digest is at `sdd/state/FEAT-1016/source.md`.

**Initial signals** (extracted, not interpreted):
- Verbs: "evaluate", "improve re-utilization", "refactor"
- Named entities: BigQuery, DuckDB, GraphIndex, LLM Wiki, Ontology, PageIndex, `BigQueryStore`, FEAT-540, FEAT-520, FEAT-824
- Acceptance criteria provided: no (the brainstorm lists constraints and five open questions)

---

## 1. Synthesis Summary

The brainstorm's direction is workable, but it writes far more new code than the
repository needs and it contradicts one accepted decision. The plan changes in four
ways. First, BigQuery ships as an **opt-in backend for GCP deployments**, with an
amendment to ADR-0010, not as a replacement for the PostgreSQL + SurrealDB path.
Second, there is **no new client kernel**: the asyncdb `bigquery` driver already does
load jobs and dataset DDL, so its defects are fixed in asyncdb and every BigQuery
caller, `BigQueryStore` included, uses it. Third, a **wave 0 refactor** extracts what
the existing backends duplicate, so that BigQuery is one more consumer of a shared
layer: `ArangoPersistence` already works over any `GraphDocumentStore`, and the SQLite
ontology validator is dialect-neutral apart from two allowlists. Fourth, **PageIndex is
reduced to a one-way export and hydrate**, because its stores are path-bound and built
directly in about 20 places.

---

## 2. Codebase Findings

> All entries are grounded in `sdd/state/FEAT-1016/findings/`.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `docs/decisions/graph-backends-postgres-surrealdb.md` | ADR-0010 | 4-35 | accepted decision this feature must amend | F017 |
| 2 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py` | `ArangoPersistence` | 198-216 | `GraphPersistence` written only against `GraphDocumentStore` | F002 |
| 3 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `NodeVersionRow` (also `TemporalDiff`, `HybridCandidate`) | 114-154 | capability result models behind an asyncpg import | F001 |
| 4 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `_edge_key`, `_assertion_json` | 162-171 | helpers copied per backend | F001 |
| 5 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` | `_edge_key`, `_assertion_json` | 127-136 | second copy | F001 |
| 6 | `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` | `GraphBackendSpec` | 22-52 | registry entry with lazy `module:callable` factory | F002, F003 |
| 7 | `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` | `validate_sqlite_query` | 252-273 | sqlglot allowlist validator, dialect-neutral core | F004 |
| 8 | `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | `SQLiteOntologyGraphStore` | 188-206 | reference store; SQL-agnostic helpers are private to it | F003 |
| 9 | `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | `create_ontology_graph_store` | 199-246 | ontology backend registry | F003 |
| 10 | `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py` | `register_query_validator` | 104-141 | dialect validator registry | F003 |
| 11 | `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` | `FederatedGraphStore.__init__` | 62-116 | one-dialect invariant (check at L111-113) | F003 |
| 12 | `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` | `_BUILTIN_WIKI_BACKENDS` | 714-789 | wiki backend table | F003 |
| 13 | `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py` | `PostgresWikiStore` | 1-50 | U1 precedent and its documented gaps | F003 |
| 14 | `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py` | `register_source_backend` | 87-116 | source manifest registry | F003 |
| 15 | `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | `BigQueryStore.add_documents` | 518-545 | streaming inserts with a sleep/poll loop | F006 |
| 16 | `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | `BigQueryStore.similarity_search` | 612-632 | embedding and filters interpolated into SQL | F006 |
| 17 | `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py` | `bigquery.write` | 297-336 | existing DataFrame load-job path, with defects | F008 |
| 18 | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | `BigQueryGraphAdapter` | 667-706 | existing async REST client with dry-run and bytes-billed limit | F007 |
| 19 | `packages/ai-parrot/src/parrot/interfaces/database.py` | `get_default_credentials` | 560-572 | existing BigQuery credential resolution | F007 |
| 20 | `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py` | `_validate_bq_resource` | 20 | existing project/dataset identifier validation | F003, F007 |
| 21 | `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py` | `DuckDBEngine.register` | 94-138 | Arrow snapshot engine, reusable unchanged | F009 |
| 22 | `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | `resolve_pg_settings` | 31-110 | framework-free settings pattern | F003 |
| 23 | `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` | `ALL_CASES` | 37-147 | the only reusable backend conformance kit | F010 |
| 24 | `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | `PageIndexToolkit.__init__` | 356-358 | one of about 20 direct store constructions | F005, F014 |

### 2.2 Constraints Discovered

- **ADR-0010 is accepted.** It retires ArangoDB for PostgreSQL + SurrealDB; two of its
  four criteria are "no paid SaaS" and "deployable on the AWS services currently in
  use", and it declines to keep extra adapters because of maintenance cost.
  *Implication*: BigQuery is opt-in for GCP deployments and the ADR is amended before the spec is accepted.
  *Evidence*: F017
- **Reuse-first names asyncdb for database drivers.** `BigQueryToolkit`, `BigQuerySource`,
  `handlers/bots.py` and `interfaces/database.py` already use the asyncdb `bigquery`
  driver; only `BigQueryStore` uses the raw client. A third stack, `BigQueryGraphAdapter`,
  drives the REST API through aiogoogle.
  *Implication*: `BigQueryClientManager` and `BulkLoadWriter` are not written; the driver is fixed.
  *Evidence*: F006, F007, F008
- **The knowledge tree is framework-free.** FEAT-540 removed the `parrot.conf` fallback
  and set import ceilings. The brainstorm's "Verified Imports" lists
  `from parrot.conf import BIGQUERY_*` for the kernel.
  *Implication*: settings come from a resolver in the `resolve_pg_settings` style; BigQuery modules load only through lazy factories.
  *Evidence*: F003, F010
- **One dialect per federation, real subclasses only.** `FederatedGraphStore` raises
  unless all planes share a `dialect` and each store is an instance of both ABCs; plane
  options are plain values resolved from `options` / `options_env`.
  *Implication*: a `bqsql` plane federates only with `bqsql` planes; the constructor takes no client objects.
  *Evidence*: F003
- **The SQLite validator rejects recursive CTEs.** The brainstorm asks for
  "depth-bounded recursive CTEs, mirroring `sqlite_validation.py`"; that file deletes
  `max_depth` and rejects recursion. Its expression allowlist also has no window,
  `QUALIFY`, `UNNEST` or array nodes.
  *Implication*: `bqsql` v1 rejects recursion; multi-hop goes through `is_reachable`.
  *Evidence*: F004
- **`DuckDBEngine` has no write path.** Tables are Arrow objects held in Python and
  registered per call; no indexes or FTS can be built on them.
  *Implication*: the cache is a generation-keyed snapshot; a write replaces the affected table.
  *Evidence*: F009
- **Only GraphIndex has a conformance kit.** `ontology/test_contracts.py` tests the
  registry, and wiki has no store contract suite.
  *Implication*: both kits are written in wave 0, run first against the SQLite stores.
  *Evidence*: F010
- **Wiki callers are not backend-neutral.** `wikitoolkit serve` refuses any backend other
  than `arangodb`, about fifteen call sites branch on `backend == "arangodb"`,
  `PostgresWikiStore.orphan_sources()` returns `[]`, and no Postgres source backend exists.
  *Implication*: a BigQuery wiki store works for library use; server mode is outside this feature.
  *Evidence*: F003
- **FEAT-1010 edits `pageindex/toolkit.py`** in a local worktree (38 lines, no remote branch).
  *Implication*: this feature does not touch the PageIndex toolkit.
  *Evidence*: F014

### 2.3 Recent History (Relevant)

| Area | Activity | Evidence |
|------|----------|----------|
| `graphindex/persist_*.py`, `backends.py` | quiet since FEAT-540 (2026-10-15); no commit ever extracted a shared layer | F011 |
| `ontology/` | `sqlite_validation.py` 1 commit (2026-12-09); `federated_store.py` created by FEAT-1008 (2026-12-11); FEAT-824 merged (PR #2027) with `ontology/vocabulary/*` only | F012 |
| `pageindex/` | FEAT-1010 in a local worktree at `90b083b8a8`, 6 files, +331/−62 | F014 |
| `stores/bigquery.py` | 2 commits in 12 months; `7bc50556f1` (2026-12-04) validates numeric search arguments | F015 |
| Branches / PRs | none competes for the registry files; PR #1288 overlap with `wiki/store.py` not measured | F016 |

Status corrections to the brainstorm: FEAT-670 `helixdb-provider` is **superseded by
FEAT-824** (spec line 14), FEAT-824 and FEAT-891 are complete (F016, F018).

---

## 3. Probable Scope

### What's New

**Wave 0 — shared layer (behaviour-preserving, sequential)**

- **Shared graph primitives module** — `_now_iso`, edge key, assertion JSON, row→model
  mappers with a column map, and the temporal/hybrid result models moved out of
  `persist_postgres.py`. *If not built*: BigQuery adds a fourth copy of each helper and
  cannot return temporal or hybrid results without importing asyncpg.
- **Document-store persistence** — `ArangoPersistence` generalized (alias kept) and
  registered per `GraphDocumentStore` backend. *If not built*: `persist_bigquery.py`
  re-implements a commit protocol that existing tests already cover.
- **`make_sql_validator(read=, label=, relations=, functions=, expression_types=)`** —
  `validate_sqlite_query` becomes one call to it. *If not built*: a second 270-line AST
  walker drifts from the first.
- **Shared SQL ontology store helpers** — identifier and limit validation, JSON
  prepare/decode, collection-bind rewrite, pattern/dialect dispatch. *If not built*:
  each SQL ontology store re-implements them (FEAT-824 phase 4 as well).
- **Ontology store and wiki store conformance kits** — `case_*` coroutines in the style
  of `persistence_conformance.py`. *If not built*: parity of two planes is unverifiable.
- **Tenant physical-name helper and `BigQuerySettings` resolver** — one naming rule next
  to `_validate_bq_resource`; settings without `parrot.conf`. *If not built*: a fifth
  tenant-naming rule and an import the FEAT-540 ceilings forbid.

**Prerequisite outside this repository**

- **asyncdb `bigquery` driver fixes** — run `execute`/`query` off the event loop, fix the
  `'WRITE_APPEND',` tuple, await the DataFrame load job, accept pure ADC, add Arrow fetch
  and `pyarrow.Table` write. *If not built*: load jobs and Arrow hydration cannot be used
  from async code and a wrapper in parrot becomes necessary after all.

**Wave 1 — BigQuery planes (parallel after wave 0)**

- **`BigQueryOntologyGraphStore`** (`dialect = "bqsql"`, three ABCs, per-plane tables,
  current-state views) and the `bqsql` validator instance. *If not built*: no BigQuery
  ontology plane, and nothing for GraphIndex to wrap.
- **GraphIndex `bigquery` backend spec** — base contract through document-store
  persistence over that store. *If not built*: GraphIndex has no BigQuery option.
- **`BigQueryWikiStore` + synchronous BigQuery source manifest backend** — own tables,
  including sources and symbols. *If not built*: the wiki plane has no BigQuery option.
- **Generation-keyed snapshot wrapper over `DuckDBEngine`** — `{generation, tables}` per
  tenant, TTL plus a one-row generation check, `cache="duckdb"|"none"`. *If not built*:
  an agent loop pays one BigQuery round trip per call.
- **PageIndex export/hydrate** — one-way sync of a tree directory to BigQuery and
  hydrate-to-disk on a cold worker. *If not built*: trees have no durable cloud copy.
- **ADR-0010 amendment** — BigQuery as an opt-in GCP backend. *If not built*: the feature
  contradicts an accepted decision.

### What Changes

- **`graphindex/persist_arango.py`::`ArangoPersistence`** — generalized, alias kept. *Evidence*: F002
- **`graphindex/persist_postgres.py`, `persist_sqlite.py`** — import the shared helpers and models. *Evidence*: F001
- **`graphindex/backends.py`** — lazy `bigquery` spec. *Evidence*: F003
- **`ontology/sqlite_validation.py`, `ontology/sqlite_store.py`** — consume the shared validator and helpers. *Evidence*: F003, F004
- **`wiki/store.py`::`_BUILTIN_WIKI_BACKENDS`** — lazy `bigquery` entry. *Evidence*: F003
- **`wiki/sources_backend.py`::`AsyncSourceBackendBridge._run`** — error text no longer names `arangodb`. *Evidence*: F003
- **`stores/bigquery.py`::`BigQueryStore`** — connection, dataset DDL and writes through
  asyncdb; load jobs replace `insert_rows_json`; the embedding **and** `metadata_filters`
  become query parameters; vector and search index helpers. *Evidence*: F006, F008
- **`packages/ai-parrot/pyproject.toml`, `packages/ai-parrot-embeddings/pyproject.toml`** —
  `[bigquery]` gains `asyncdb[bigquery]`, `google-cloud-bigquery-storage`, `db-dtypes`. *Evidence*: F003

### What's Untouched (Non-Goals)

- PageIndex stores, `PageIndexToolkit`, and their ~20 direct construction sites.
- `DuckDBEngine`, `BigQueryGraphAdapter`, `parrot/clients/base.py`.
- The FEAT-824 SurrealDB phases and every ArangoDB backend.
- `wikitoolkit serve` and the `backend == "arangodb"` branches in wiki callers.
- Deferred: PageIndex store protocols and backend registry — justified if PageIndex reads must be served from BigQuery without a local tree.
- Deferred: depth-bounded recursive CTEs in `bqsql` — justified by a traversal that `is_reachable` and fixed-API neighbours cannot serve.
- Deferred: write-through local cache and DuckDB FTS — justified by measured staleness or search latency that whole-table replace cannot meet.
- Deferred: backend-neutral read-through cache above the contracts — justified when SurrealDB or Postgres planes show the same latency problem.
- Deferred: `rustworkx` serving over BigQuery snapshots (`SQLiteGraphReader` is the precedent) — justified by graph analytics beyond neighbours and reachability.
- Deferred: ArangoDB removal, AQL→`bqsql` transpiler, cross-dialect federation, GCS/BI Engine/Spanner — as stated in the brainstorm.

### Patterns to Follow

- Lazy `"module:callable"` factories; `_import_factory` already maps a missing driver to the extra's install hint. *Evidence*: F002, F003
- `resolve_pg_settings` + settings model + module `__getattr__` for lazy constants. *Evidence*: F003
- `case_*(store, ctx)` conformance coroutines parametrized per backend. *Evidence*: F010
- Single-writer lock with the commit recorded before mutations: the consistency model of `ArangoPersistence`, which matches load jobs better than the Postgres transaction model the brainstorm cites. *Evidence*: F002
- `rank_by_cosine` over fetched vectors below the vector-index row threshold. *Evidence*: F003
- Separate per-plane tables instead of a shared U1 layout: the Postgres U1 store lost `orphan_sources()` and namespace-scoped `dump_edges()` to sharing. *Evidence*: F003

### Integration Risks

- **asyncdb release is a hard prerequisite**: wave 1 cannot start before a fixed driver is published and pinned. The write-disposition defect is read from source, not reproduced. *Evidence*: F008
- **Per-document persistence**: document-store persistence issues one `get_document` per item and allocates `seq` by read-max-plus-one; over BigQuery that needs batching or the snapshot, or it will be slow and costly. *Evidence*: F002
- **Refactor overlap with FEAT-824**: wave 0 edits `sqlite_store.py`, `sqlite_validation.py` and the persistence files that later SurrealDB phases will also read from; land wave 0 early and in small commits. *Evidence*: F012, F017
- **No offline BigQuery fake**: conformance needs the live project or an emulator; an in-memory `GraphDocumentStore` covers the persistence logic offline. *Evidence*: F010
- **Latent bug on the existing insert path**: `interfaces/database.py` passes `table=` to a driver expecting `table_id=`; fix it with the driver work or record it in the ledger. *Evidence*: F007

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | ADR-0010 is accepted and its criteria exclude a paid SaaS backend | F017 | high | ADR read directly |
| C2 | `ArangoPersistence` depends only on `GraphDocumentStore` | F002 | high | constructor and store calls read |
| C3 | GraphIndex helpers are duplicated and no shared module exists | F001, F011 | high | line-cited copies; no extraction commit in history |
| C4 | The SQLite validator is dialect-neutral apart from the parse dialect, labels and allowlists, and rejects recursion | F004 | high | file read in full |
| C5 | Three BigQuery client stacks exist; only `BigQueryStore` uses the raw client | F006, F007 | high | grep plus reads |
| C6 | The asyncdb driver has the five listed defects | F008 | medium | read from source, not executed |
| C7 | `BigQueryStore` interpolates embedding and filters and uses streaming inserts | F006 | high | lines re-read during the citation check |
| C8 | PageIndex stores are constructed directly in about 20 non-test sites | F005 | high | grep over packages |
| C9 | `DuckDBEngine` needs no change for a snapshot cache | F009 | medium | API fits; hydration cost at real sizes unmeasured |
| C10 | Document-store persistence over BigQuery is fast enough for the base contract | F002 | low | per-document today; batching is an assumption |
| C11 | Separate per-plane tables are safer than shared U1 on BigQuery | F003 | medium | inferred from the Postgres U1 gaps |
| C12 | FEAT-1010 is the only live collision | F014, F016 | medium | PR #1288 overlap not measured |
| C13 | FEAT-824 SurrealDB phases will consume the same shared layer | F012, F017 | medium | programme page dated 2026-11-07 |
| C14 | Ontology and wiki have no store conformance kit | F010 | high | glob plus reads |

Distribution: **8** high, **5** medium, **1** low. C10 is the low claim the design
leans on; the spec must settle it with a measurement or a batching design.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **How does the proposal stand against ADR-0010?** — *Resolved*: Optional GCP backend. *Resolves claims*: C1
- [x] **Which BigQuery client stack does the backend build on?** — *Resolved*: Fix asyncdb driver. *Resolves claims*: C5, C6
- [x] **What is the PageIndex plane in this feature?** — *Resolved*: Export/hydrate only. *Resolves claims*: C8
- [x] **Where does the shared-layer refactor land?** — *Resolved*: Wave 0 of this feature. *Resolves claims*: C3, C13

### Unresolved (defer to spec / implementation)

- [ ] **GraphIndex capabilities in v1 beyond the base contract** — *Owner*: Jesus Lara
  *Blocks claims*: C10
  *Plausible answers*: a) base contract only · b) base + embeddings/hybrid · c) all six protocols
- [ ] **Dataset prefix and location defaults** (brainstorm Q1) — *Owner*: Jesus Lara
  *Plausible answers*: a) `parrot_<tenant>` in `US`, both configurable · b) reuse `BIGQUERY_DATASET` as prefix
- [ ] **Compaction policy for append-only tables** (brainstorm Q2) — *Owner*: Jesus Lara
  *Plausible answers*: a) explicit `compact()` only · b) threshold-triggered
- [ ] **Live-test dataset lifecycle** (brainstorm Q4) — *Owner*: Jesus Lara
  *Plausible answers*: a) `parrot_test_<uuid>` dropped in teardown, plus a default table expiration as a backstop
- [ ] **`BigQueryStore` backward compatibility** (brainstorm Q5) — *Owner*: Jesus Lara
  *Plausible answers*: a) switch unconditionally · b) keep a `legacy_streaming` flag for one release

The brainstorm's Q3 (shared U1 or separate tables) is answered by evidence: separate
per-plane tables (C11).

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1016`** — *Rationale*: the four architectural forks are decided and the
change sites are localized; what remains are spec-level parameters.

Before the spec is accepted: amend ADR-0010, and open the asyncdb driver work in
`/home/jesuslara/proyectos/asyncdb` so that its release does not gate wave 1.

### Alternatives

- **`/sdd-brainstorm FEAT-1016`** — to revise the brainstorm in place with these corrections first.
- **Manual review** — of C10, if the per-document persistence cost should be measured before committing to the wrapper design.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1016/state.json` |
| Source (digest) | `sdd/state/FEAT-1016/source.md` |
| Research plan | `sdd/state/FEAT-1016/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1016/findings/F001-*.md` … `F019-*.md`; lane originals in `findings/.audit/` |
| Synthesis (JSON) | `sdd/state/FEAT-1016/synthesis.json` |

**Budget consumed** (profile `default`):
- Files read: 30 / 40 (codebase lane 30 against its 24 slice)
- Grep calls: 14 / 25
- Git calls: 10 / 10
- Wall time: 390 s / 300 s (longest lane)
- Truncated: **no** — 38 of 38 queries executed

**Parallel research**: three lanes, 28 findings merged to 19. **Citation check**: inline,
118 citations verified against the files; 11 flagged ranges were inspected and are
ranges inside a method body or descriptive labels, not stale references. The plan gate
was not shown for approval; the synthesis gate and Q&A were.

**Mode determination**: `auto` → `enrichment` (the source is a design document for a new capability).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
