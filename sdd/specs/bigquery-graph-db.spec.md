---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-embeddings]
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
**Status**: approved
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

<!-- decision-audit: input_digest=sha256:d7b965b44531a47bb46763aaa6170c14cf6cad1153fbd2202491cffa00479082 evaluation_digest=sha256:5025cca4da9ff6b1fdb5f82428498531f32500770be5154a68abab344ef38487 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Wave 0 extracts the existing behavior into shared modules and adds fault-injection
conformance tests. Wave 1 adds opt-in adapters using the repaired asyncdb driver.
No adapter constructs a second SDK client or implements its own thread-offload layer.
SDK configuration objects and query parameters remain permitted, lazily imported.

The four resolved proposal decisions are binding, and so are the eight owner decisions
recorded in §8 (2026-12-12): all six GraphIndex protocols, supported concurrent writers,
`parrot_`/`US`/1 GiB defaults, explicit-only compaction, the proposed live-test lifecycle,
an unconditional bulk-load switch, `cache="auto"`, and wiki attrs with ranked search.
The only remaining gate is external: the asyncdb release that contains the driver fix.

```text
GraphIndex registry -> DocumentStorePersistence -> BigQueryOntologyGraphStore
Ontology registry ------------------------------> BigQueryOntologyGraphStore
Wiki registry -> BigQueryWikiStore       Source registry -> AsyncSourceBackendBridge
                                                        -> BigQuerySourceBackend
PageIndex export/hydrate -> PageIndexArchive
Existing embeddings BigQueryStore -> asyncdb bigquery driver

Knowledge adapters -> settings + publication functions -> asyncdb bigquery driver
Fixed read methods -> optional generation snapshot -> DuckDBEngine.execute(frames=...)
Dynamic bqsql -----> validator -----------------------> asyncdb directly
```

### Integration Points

| Existing component | Integration | Contract |
|---|---|---|
| `GraphDocumentStore` and traversal ABCs | Implement in the new ontology adapter | Full methods in §6; no abstract-method additions to existing stores |
| `ArangoPersistence` | Extract its implementation; retain its import and factory | Own only clients created by its factory; preserve result shapes |
| `GraphBackendSpec` | Add lazy `bigquery` entry | Advertise `incremental`, `source_coherence`, `temporal`, `embeddings` and `hybrid` (§8), each backed by an implemented and tested method |
| `WikiBackendSpec` | Add server backend with explicit `resolve_options` | Tenant/namespace/read-only options cannot disappear at factory dispatch |
| `AsyncSourceBackendBridge` | Reuse unchanged scheduling behavior | Sync calls on its captured event-loop thread continue to fail clearly |
| `DuckDBEngine` | Pass immutable snapshots with per-call `frames=` | Never globally register a tenant's tables |
| PageIndex stores | Consume byte-for-byte hydrated directories | No changes to their constructors or registry/toolkit callers |
| Existing `BigQueryStore` | Replace raw client I/O in place | Preserve public constructor, search results and distance semantics |

### Persistence layout and visibility

Tenant datasets are derived from a validated prefix plus the full SHA-256 of the
UTF-8 tenant ID, avoiding lossy slug collisions. Raw tenant IDs are bound values,
never SQL identifiers. The default prefix is `parrot_` and the default location is `US`
(§8); both are configurable and neither reuses `BIGQUERY_DATASET`, which stays the vector
store's dataset. Project and dataset identifiers have separate validators.
Namespace is a required bound predicate for wiki/source tables, not a second dataset.

Use separate physical tables for each plane. Common publication metadata lives in
`knowledge_batches` (batch ID, plane, published generation, timestamp) and
`knowledge_heads` (plane, current generation, schema version). Provisioning creates
one head row per plane before writes; it must not race through unenforced uniqueness.
Ontology uses `ontology_documents_log`, `ontology_edges_log`, and a collection catalog.
Graph commit headers/items remain document collections in the ontology plane, so one
publication covers graph state and its audit record. The selected GraphIndex capabilities
add two tables to the same plane: `graph_files_log` (source URI, mtime, SHA-1, indexed-at)
for staleness and source coherence, and `graph_embeddings_log` (concept ID, model, the
generation of the node version it embeds, vector). Both follow the common log-row shape
below and publish with the graph batch that produced them. Wiki uses `wiki_pages_log`,
`wiki_edges_log`, `wiki_sources_log`, `wiki_symbols_log`, `wiki_embeddings_log`,
`wiki_meta_log` and `wiki_page_attrs_log`. PageIndex uses
`pageindex_files_log` plus `pageindex_manifests_log`.

Time travel needs no extra version table: `knowledge_batches` records the publication
timestamp of every generation, and superseded log rows are never rewritten. The state at
time `t` is the latest row per logical key among batches published at or before `t`,
with tombstones filtered last. Compaction therefore never removes a superseded
**published** row (§8 compaction decision).

Every log row carries `batch_id`, its logical key, a within-batch ordinal, and a
tombstone flag, plus the plane-specific payload. Typed key/source/collection/namespace
columns support predicates and clustering; document/metadata bodies use JSON text,
embeddings use repeated FLOAT64, archive chunks use BYTES. One batch has at most one
final row per logical key after coalescing mutations. Current-state views first join
**published** batches, then select the latest generation/ordinal for each logical key,
then filter tombstones. Filtering tombstones before choosing the latest row would
resurrect deleted data and is forbidden. `documents` and `edges` are the only ontology
relations exposed to dynamic SQL; physical logs and metadata are not user-queryable.

### Atomic publication and failure handling

The proposal's “commit recorded before mutations” pattern is insufficient for the
atomic `GraphPersistence` contract. The extracted adapter must use an optional
document-store unit of work: capture a generation, batch-read preimages, buffer
mutations, bulk-load every touched physical table, then publish the batch and advance
the head in one short DML transaction. A load failure leaves unpublished rows invisible.
The publication guard checks the expected head generation; conflicting publication
cannot silently reuse a sequence or overwrite newer preimages.

**Concurrent writers are supported (§8).** Several workers may write the same tenant;
publication is optimistic. When the guard finds a different head generation, or BigQuery
aborts the publication transaction because of a concurrent update, the writer first
confirms that its batch was **not** published and then raises `PublicationConflict`.
The caller discards the whole unit of work — buffered mutations, preimages, commit items
and the allocated sequence — and rebuilds it against the new generation under a new batch
ID: preimages are read again and every validation runs again, including the revert
conflict rule and wiki CAS hash check. Nothing computed against the old generation is
replayed. Attempts are bounded by `max_publish_attempts` (default 5) with jittered
exponential backoff through `asyncio.sleep`; when they are exhausted `PublicationConflict`
propagates to the caller. A rebuilt operation may legitimately end differently from the
first attempt: a revert may now be refused, a CAS may now return `False`.

A known conflict and an ambiguous outcome are different cases. Only a batch proven
unpublished may be rebuilt under a new identity; a cancelled or lost publication keeps
its identity and is reconciled first (below). An in-process lock is an optimization
within one worker and never a substitute for the publication guard.

Provisioning is safe under concurrency as well: schema creation uses idempotent
`IF NOT EXISTS` DDL, each plane's head row is created by an insert-if-absent statement,
and provisioning then verifies that exactly one head row exists per plane. A duplicate
head row is a hard error, never a state the adapter repairs by choosing one.

BigQuery supports atomic multi-table DML transactions; permanent-table DDL and load
jobs do not belong inside that transaction. Consequently provisioning happens first,
loads stage immutable rows, and only the publication marker/head update is transactional.
See [BigQuery transactions](https://docs.cloud.google.com/bigquery/docs/transactions).

Reads spanning multiple queries pin the same published generation. A unit of work
provides read-your-writes through its buffered overlay, including deletes. It covers
`persist_graph`, `replace_document_slice`, `apply_update`, and successful revert,
including incident edges, preimages, commit items, header and sequence allocation.
Existing stores without this optional seam retain their existing behavior; this
feature does not claim to retrofit database transactions into ArangoDB. BigQuery
must refuse construction for GraphIndex if the seam is unavailable.

Use a unique batch ID and stable deterministic load-job IDs for retry/reconciliation.
Errors from asyncdb's `(result, error)` boundary become raised exceptions; a nonempty
error is never treated as an empty successful result. `CancelledError` propagates.
Cancellation or a lost response does not imply the remote job stopped: retry the same
operation identity only after checking whether its batch was published. Never publish
from an exception/finally handler. Unpublished garbage is reclaimable only after its
jobs are known terminal and a retention grace period has elapsed.

For standalone document/wiki operations, one method call is one publication boundary.
Wiki CAS tests the expected content hash at publication, with `None` meaning
insert-only. A conflict returns `False` without changing the published page. Infrastructure
errors raise. Generation changes invalidate snapshots in every affected namespace.

### Queries, limits and imports

Dynamic SQL is parsed using `sqlglot`'s BigQuery dialect and a closed allowlist of
SELECT/UNION/nonrecursive CTE expressions. Reject qualified tables, wildcards in table
names, private tables, table functions, remote functions, scripting, DML/DDL, recursion,
and unsafe functions at every nesting level. Bind scalar/array values with SDK query
parameters. Collection placeholders are validated identifiers and rewritten through
SQL tokens/AST nodes, never a regex substitution inside literals or comments.

Every remote query uses the resolved tenant `default_dataset`, location, and a positive
`maximum_bytes_billed`; the default is 1 GiB (1,073,741,824 bytes) per query (§8). Also bound
dynamic queries to 1,000 returned rows and a 30-second client wait, rejecting overflow
instead of returning partial success. These are client limits, not guarantees of remote
job termination. Fixed traversals validate depth and direction and use iterative bounded
frontiers; no unbounded recursion or model-generated SQL bypasses validation.

All network/file I/O runs off the event loop through asyncdb or existing async helpers.
Do not iterate a lazy SDK RowIterator on the loop: use `fetch_arrow` and off-loop
materialization. Arrow encoding/large JSON or vector ranking must also avoid monopolizing
the loop. Settings, registries and shared models import without GCP, asyncpg, DuckDB,
embeddings, tools, clients, loaders, or `parrot.conf`. Optional dependencies load only
when selecting their backend/capability.

### Cache and archive boundaries

Snapshots are immutable Arrow table mappings keyed by project, dataset, tenant,
namespace, plane and generation. Check the head before each cached read; TTL limits
retention, not correctness. Hydration pins a generation for all tables and publishes
the local snapshot only after all tables succeed. A failed refresh never serves a stale
generation as current. Dynamic `bqsql`, CAS and writes always bypass the cache. Use
existing `DuckDBEngine.execute(..., frames=...)`; do not change that engine.

PageIndex archive is an explicit export/hydrate API for a cold worker. Export under
the existing per-tree lock, preserve tree JSON, markdown, immutable segment revisions,
embedding matrices, node order and content-addressed embedding files. Exclude runtime
locks/caches. Each manifest includes relative paths, lengths, SHA-256 checksums and a
format version. Reject symlinks, absolute paths, `..`, duplicate paths and special files.
Chunk large files into at most 4 MiB BYTES rows and reconstruct off-loop; bound file
count and total bytes before allocating disk space.

Hydrate verifies the complete manifest into a sibling staging directory on the same
filesystem, then renames it into an absent/empty target. Nonempty targets require
`overwrite=True` and exclusive offline access: rename the old root to a backup, install
the staged root, and restore the backup on failure. That two-rename replacement is
recoverable but is **not** atomic for concurrent readers; live replacement is out of
scope. Never merge partial files into an existing root. Preserve the backup until the
new root is verified. Recovery instructions must explain a crash between renames.

## 3. Module Breakdown

Paths below use `C = packages/ai-parrot/src/parrot`,
`T = packages/ai-parrot/tests`, and `E = packages/ai-parrot-embeddings/src/parrot`.
§6 lists the exact repository-relative edit paths. Estimates exclude moved code and tests.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) / remaining gap | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 shared graph primitives | R7 | Existing models/mappers in `persist_postgres.py:114,456` and `persist_sqlite.py:527`; N1 search finds no framework-free shared mapper | G2, AC1 | One extraction module, normalization glue | 160 |
| M2 document persistence | R7 | `persist_arango.py:198`; N2 finds no generic adapter or batch/atomic seam | G2–G3, AC2 | Extraction, optional unit-of-work/batch protocols, bounded conflict rebuild, error fixes | 300 |
| M3 SQL validation/helpers | R7 | `sqlite_validation.py:252`, `sqlite_store.py:114,370,1333`; N3 finds no validator factory or shared SQL helpers | G2, AC3 | Two shared modules and dialect instance | 170 |
| M4 conformance cases | R7 | `T/knowledge/graphindex/persistence_conformance.py:37`; vocabulary kit covers a different contract; N4 finds no instance-store/wiki kit | G2, AC1–AC3 | Two kits and deterministic harnesses | 0 production |
| M5 BigQuery settings/publication | R7 | `wiki/project.py:883`, asyncdb upstream; N5 finds no settings or publication functions | G1, G3, AC4–AC5 | Settings, schema/publication functions (including the graph files/embeddings and wiki attrs tables), frozen publication models | 500 |
| M6 ontology adapter | R7 | `ontology/contracts.py:31,111,174`; N6 finds no BigQuery implementation | G1, AC3–AC5 | Complete adapter and fixed traversal SQL | 650 |
| M7 GraphIndex factory and capabilities | R7 | `graphindex/backends.py:95`, M1/M2/M6; signatures of `persist_postgres.py:645,662,1192,1245,1271,1348,1501`; N7 finds no factory | G1, AC2, AC6 | Lazy factory/registry wiring plus the five optional protocols on the shared adapter | 520 |
| M8 wiki/source adapters | R7 | `wiki/store.py:872,891`, `sources_backend.py:67,281`; N8 finds no BigQuery implementations | G1, AC5, AC7 | Two adapters, native attrs, candidate-local ranking, factory/resolver wiring | 950 |
| M9 snapshot reads | R7 | `interfaces/duckdb_engine.py:153`; N9 finds no generation-aware snapshot layer | G4, AC8 | Snapshot lifecycle and fixed-query integration | 220 |
| M10 PageIndex archive | R7 | `pageindex/locks.py:49`, existing file formats; N10 finds no BigQuery archive | G5, AC9 | Export/hydrate with verified manifests | 380 |
| M11 existing vector store | R7 | `E/stores/bigquery.py:23`; SDK/asyncdb primitives do not perform safe adapter conversion (N11) | G6, AC10 | In-place parameterization, bulk I/O, index helpers | 280 |
| M12 extras/docs | R7 | Existing extras and wiki layout; N12 finds neither operational page nor complete dependency declaration | G7–G8, AC11–AC12 | Two documentation pages; manifest/lock edits | 10 configuration |

Totals: **12 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 ·
new 12 · estimated new non-test LOC 4,140**. All rows are R7 because their remaining
adapter/extraction/test/documentation work creates files or symbols; the table does
not count reused asyncdb, DuckDB, SDK or moved persistence logic as new implementation.
The M2, M5, M7 and M8 estimates include the §8 selections (conflict rebuild, extra tables,
five optional GraphIndex protocols, wiki attrs and ranking).

#### Delegation-eligible modules

| Module | Eligible? | Fixed contracts / reason |
|---|---|---|
| M1 | yes | Existing model fields and normalization behavior preserved; wrappers retain compatibility |
| M2 | no | Contracts fixed, but the conflict-rebuild loop is concurrency-critical; keep with the primary implementer |
| M3 | yes | Closed AST policies and unchanged SQLite public API |
| M4 | yes | Reusable cases specify observable behavior, not SQL implementation |
| M5 | no | Contracts fixed; publication, reconciliation and provisioning races are concurrency-critical |
| M6 | no | Public ABCs fixed; overlay, pinned reads and conflict translation are concurrency-critical |
| M7 | yes | Signatures mirror the Postgres adapter; table layout, fusion formula and capability list fixed below |
| M8 | yes | Attrs surface, ranking parameters and CAS-under-conflict behavior fixed below |
| M9 | yes | Snapshot rules and the `auto` cache default fixed |
| M10 | yes | Explicit export/hydrate, cold-root safety and byte-preserving format fixed |
| M11 | yes | Unconditional bulk implementation with unchanged public signatures |
| M12 | no | Blocked until the fixed asyncdb release is published (§8) |

Eligibility is a design assessment; M12 and every Wave 1 task also wait for the asyncdb release.

### Module 1: Shared graph primitives

**Paths:** create `C/knowledge/graphindex/persistence_common.py`; modify the Postgres,
SQLite and extracted document adapter imports. **Depends on:** existing graph schema/protocols.
Move the three Pydantic result models unchanged and re-export them from their original
Postgres location. Retain private wrapper methods in the adapters so Postgres column
names, `_pg_extra`, assertions, tags and evidence round-trip identically. Use canonical
`protocols.edge_key`; Postgres currently still duplicates it despite the proposal's claim.

```python
def now_iso() -> str:
    """Return the existing UTC timestamp representation without driver imports."""
def assertion_json(item: UniversalNode | UniversalEdge) -> str | None:
    """Serialize assertions exactly as the current adapters do; propagate invalid data."""
def row_to_graph_node(row: Mapping[str, Any], *, columns: Mapping[str, str]) -> UniversalNode:
    """Map normalized row fields to a validated node; adapters normalize vendor JSON first."""
def row_to_graph_edge(row: Mapping[str, Any], *, columns: Mapping[str, str]) -> UniversalEdge:
    """Map normalized fields without changing edge identity or dropping evidence."""
class NodeVersionRow(BaseModel):
    """Move fields verbatim from persist_postgres.py:114; keep the old import alias."""
class TemporalDiff(BaseModel):
    """Move fields verbatim from persist_postgres.py:130; retain structured differences."""
class HybridCandidate(BaseModel):
    """Move fields verbatim from persist_postgres.py:145; retain score/signals semantics."""
```

### Module 2: Generalized document persistence

**Paths:** create `C/knowledge/graphindex/persist_document.py`; modify `persist_arango.py`
and `ontology/contracts.py`. **Depends on:** M1. Add structural optional protocols,
not abstract requirements on every existing store. The atomic protocol is required
for the BigQuery factory. `atomic_batch` encompasses reads and writes; `read_snapshot`
pins multi-query reads. No generic transaction manager beyond these contract seams.

```python
class BatchDocumentStore(Protocol):
    """Optional batch I/O used to avoid one load job per commit item."""
    async def get_documents(self, ctx: TenantContext, collection: str,
                            keys: list[str]) -> dict[str, dict[str, Any]]:
        """Return existing keys only; propagate backend errors."""
    async def insert_documents(self, ctx: TenantContext, collection: str,
                               documents: list[dict[str, Any]]) -> None:
        """Stage all inserts; duplicate existing keys fail before publication."""
class AtomicDocumentStore(Protocol):
    """Optional visibility boundary; required by the BigQuery GraphIndex adapter."""
    def atomic_batch(self, ctx: TenantContext) -> AsyncContextManager[None]:
        """Pin a generation, expose staged writes locally, and publish all-or-none on success."""
    def read_snapshot(self, ctx: TenantContext) -> AsyncContextManager[None]:
        """Pin one published generation for every read in the context."""
class AtomicConflict(RuntimeError):
    """An atomic store proved its batch unpublished because another writer advanced the tenant."""
class DocumentStorePersistence:
    """Extract ArangoPersistence's GraphPersistence implementation without its driver factory."""
    def __init__(self, store: GraphDocumentStore, *, max_attempts: int = 5) -> None:
        """Wrap an injected store without taking ownership of its client; reject max_attempts < 1."""
    async def apply_update(self, ctx: TenantContext, update: GraphUpdate) -> CommitReceipt:
        """Batch preimages/items and mutations inside the optional atomic boundary; propagate failures."""
    async def revert_commit(self, ctx: TenantContext, commit_id: str, *,
                            agent_id: str = "system:revert", run_id: str | None = None) -> dict[str, Any]:
        """Preserve legacy results and no-keyword calls while recording supplied actor/run context."""
    async def close(self) -> None:
        """Close only factory-owned clients, once; injected clients remain open."""
```

All remaining GraphPersistence signatures are inherited from the extracted implementation
and listed in §6. Keep `ArangoPersistence = DocumentStorePersistence` and
`create_arango_persistence` at the old import path, including any imported helper aliases
used by existing tests. Missing-tenant reads alone map to empty results; authentication,
transport, schema, serialization and permission failures must not be swallowed.

Every write operation (`persist_graph`, `replace_document_slice`, `apply_update`,
`revert_commit`) runs as one private attempt function inside `atomic_batch`. When the
store raises `AtomicConflict` on leaving the boundary, the adapter runs the whole attempt
again from its first read, up to `max_attempts`, sleeping with jittered exponential
backoff between attempts; the last `AtomicConflict` propagates. No value read in a failed
attempt is carried into the next one. Stores without the atomic seam never raise
`AtomicConflict`, so Arango behavior is unchanged. `AtomicConflict` lives here because
M2 cannot import M5; the BigQuery store (M6) translates `PublicationConflict` into it.

### Module 3: Shared SQL policies and ontology helpers

**Paths:** create `C/knowledge/ontology/sql_validation.py`, `sql_helpers.py`,
`bqsql_validation.py`; modify `sqlite_validation.py`, `sqlite_store.py`, `validators.py`.
**Depends on:** existing schema/exceptions and sqlglot. Move the current walker with
policy arguments; keep SQLite tests and exception messages stable where contractual.

```python
def make_sql_validator(*, read: str, label: str, relations: frozenset[str],
                       functions: frozenset[str], expression_types: frozenset[type]) -> Callable[..., Awaitable[str]]:
    """Create a closed read-only AST validator; reject qualified/private relations and unsafe nesting."""
async def validate_bqsql_query(text: str, max_depth: int | None = None) -> str:
    """Validate BigQuery SELECT/UNION/nonrecursive CTE SQL; raise QueryValidationError on escape."""
def validate_identifier(value: str) -> str:
    """Validate ontology collection/field identifiers using the existing SQL-store grammar."""
def validate_limit(value: int) -> int:
    """Reject booleans and nonpositive/noninteger limits before query construction."""
def json_ready(value: Any) -> Any:
    """Preserve SQLite's JSON conversion behavior for document payloads."""
def prepare_document(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Copy JSON-ready content, stripping store-owned reserved fields."""
def decode_document(row: tuple[Any, ...], *, active: bool | None = None,
                    edge: bool = False) -> dict[str, Any]:
    """Restore reserved fields using the existing SQLite row tuple layouts."""
def rewrite_collection_binds(text: str, binds: Mapping[str, str], *,
                             dialect: str, prefix: str, quote: str) -> str:
    """Rewrite identifier placeholders only; reject missing/invalid binds and preserve literals/comments."""
class TenantNotInitializedError(FileNotFoundError, ValueError):
    """Shared missing-tenant error; re-export from sqlite_store for compatibility."""
```

`validate_query` lazily registers known built-in dialects only; unknown dialects continue
to fail closed. Keep pattern dispatch in each adapter using existing exceptions rather
than introducing a second pattern registry.

### Module 4: Conformance kits

**Paths:** new `T/knowledge/ontology/store_conformance.py`,
`T/knowledge/wiki/store_conformance.py`, and `test_store_conformance.py` beside each;
extend existing graph `persistence_conformance.py`. **Depends on:** existing contracts.

```python
async def case_documents_and_edges(store: GraphDocumentStore, ctx: TenantContext) -> None:
    """Assert upsert counts, identity, soft deletes and incident-edge behavior."""
async def case_tenant_isolation(store: GraphDocumentStore, ctx: TenantContext,
                                other: TenantContext) -> None:
    """Assert records and errors cannot cross tenant boundaries."""
async def case_external_endpoints(store: ExternalEndpointEdgeStore, ctx: TenantContext) -> None:
    """Assert admitted external IDs create no placeholder nodes and invalid batches write nothing."""
async def case_pages_and_source_slice(store: BaseWikiStore) -> None:
    """Assert page, edge, orphan and slice-replacement semantics including repeat calls."""
async def case_compare_and_swap(store: BaseWikiStore) -> None:
    """Assert insert-only, matching-hash update, conflict and read-only behavior."""
async def case_metadata_and_symbols(store: BaseWikiStore) -> None:
    """Assert metadata round trips and native symbol queries agree with page identity."""
```

Run the new generic cases against current SQLite stores and new adapters. Scripted
driver responses test SQL shape and error handling; they are not a BigQuery emulator.
Graph cases additionally verify actual sequence values and inject failures between
staging and publication; existing `case_seq_monotonic` only checks distinct commit IDs.

### Module 5: Settings and publication primitives

**Paths:** create `C/knowledge/bigquery/__init__.py`, `settings.py`, `publication.py`;
modify the existing database-query BigQuery resource validator. **Depends on:** M3's
identifier helpers where applicable and existing `resolve_setting`.

```python
class BigQuerySettings(BaseModel):
    """Validated immutable options with the §8 defaults."""
    project: str
    dataset_prefix: str = "parrot_"
    location: str = "US"
    maximum_bytes_billed: int = 1073741824
    cache: Literal["auto", "none", "duckdb"] = "auto"
    max_publish_attempts: int = 5
def validate_project_id(value: str) -> str:
    """Accept canonical GCP project IDs; reject dots, SQL syntax and malformed names."""
def validate_dataset_id(value: str) -> str:
    """Require a full match of [A-Za-z0-9_]{1,1024}; reject SQL qualification."""
def tenant_dataset(prefix: str, tenant_id: str) -> str:
    """Validate prefix and length, then append the full tenant SHA-256 digest."""
def resolve_bigquery_settings(*, project: str | None = None, dataset_prefix: str | None = None,
                              location: str | None = None, maximum_bytes_billed: int | None = None,
                              cache: str | None = None, max_publish_attempts: int | None = None,
                              project_defaults: Mapping[str, Any] | None = None) -> BigQuerySettings:
    """Use explicit/env/lazy-navconfig/project/default precedence; never import parrot.conf."""
class PublishedBatch(BaseModel):
    """Immutable receipt returned only after a batch is known published."""
    batch_id: str
    generation: int
class PublicationConflict(RuntimeError):
    """Batch proven unpublished after a head change; caller rebuilds the operation from fresh reads."""
async def ensure_plane_schema(driver: Any, settings: BigQuerySettings, *,
                              dataset: str, plane: str) -> None:
    """Idempotently provision allowlisted schemas; reject incompatible schema versions."""
async def read_generation(driver: Any, settings: BigQuerySettings, *, dataset: str, plane: str) -> int:
    """Read the publication head with bounded query configuration; propagate driver errors."""
async def publish_batch(driver: Any, settings: BigQuerySettings, *, dataset: str, plane: str,
                        batch_id: str, expected_generation: int,
                        tables: Mapping[str, Any]) -> PublishedBatch:
    """Bulk-stage allowlisted tables and atomically publish once; reconcile ambiguous outcomes."""
async def compact_plane(driver: Any, settings: BigQuerySettings, *, dataset: str, plane: str) -> int:
    """Reclaim only unreachable terminal batches; preserve published audit/history and pinned snapshots."""
```

The `driver` is the injected asyncdb driver, not a new wrapper. `tables` values are Arrow
tables; imports remain lazy/TYPE_CHECKING. Publication functions own schema/visibility
semantics, not connection pooling, credentials, SDK retries or thread offload. Define
the finite table/column schemas in this module rather than adding a schema registry.
Compaction must never erase graph commit preimages needed by revert; completed archive
generations are retained until an explicitly selected retention policy permits removal.

Setting names, resolved in the precedence above: `BIGQUERY_PROJECT_ID` (existing),
`BIGQUERY_KNOWLEDGE_DATASET_PREFIX`, `BIGQUERY_KNOWLEDGE_LOCATION`,
`BIGQUERY_KNOWLEDGE_MAX_BYTES_BILLED`, `BIGQUERY_KNOWLEDGE_CACHE` and
`BIGQUERY_KNOWLEDGE_MAX_PUBLISH_ATTEMPTS`. `BIGQUERY_DATASET` is not read by this module.
With the default prefix a tenant dataset is `parrot_` plus 64 hexadecimal characters.
`max_publish_attempts` must be at least 1.

`publish_batch` raises `PublicationConflict` only after establishing that `batch_id` is
absent from `knowledge_batches`: on a guard mismatch, or when BigQuery aborts the
publication transaction for a concurrent update. If that check itself cannot complete,
the original error propagates and the outcome stays ambiguous. `ensure_plane_schema`
is safe to call from several workers at once and fails when a plane has more than one
head row. `compact_plane` runs only when a caller invokes it — there is no write-path,
threshold or background trigger (§8) — and in v1 it reclaims only unpublished batches
whose load jobs are terminal and older than the grace period; it never removes a
published row, superseded or not, because history, `as_of`, revert and pinned snapshots
read them.

### Module 6: BigQuery ontology store

**Paths:** create `C/knowledge/ontology/bigquery_store.py`; modify backend dispatch in
`contracts.py`. **Depends on:** M2's optional seams, M3, M5. Implement every method of
the three existing ABCs with the signatures in §6; do not inherit SQLite's connection code.

```python
class BigQueryOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore):
    """Tenant-scoped append-only ontology storage with atomic published generations."""
    dialect: ClassVar[str] = "bqsql"
    def __init__(self, *, settings: BigQuerySettings, driver: Any = None) -> None:
        """Validate options; own a lazily created driver, never close an injected one."""
    def atomic_batch(self, ctx: TenantContext) -> AsyncContextManager[None]:
        """Buffer mutations and pin reads; abort visibility on any validation/load failure."""
    def read_snapshot(self, ctx: TenantContext) -> AsyncContextManager[None]:
        """Pin a generation for multi-query reads; isolate contexts between asyncio tasks."""
    async def get_documents(self, ctx: TenantContext, collection: str,
                            keys: list[str]) -> dict[str, dict[str, Any]]:
        """Read a bounded batch with array parameters and overlay pending mutations."""
    async def insert_documents(self, ctx: TenantContext, collection: str,
                               documents: list[dict[str, Any]]) -> None:
        """Validate the whole batch and stage it with one load per physical table/chunk."""
    async def compact(self, ctx: TenantContext) -> int:
        """Explicit operator call only; reclaim unpublished terminal batches, never published rows."""
    async def close(self) -> None:
        """Close only this store's owned asyncdb connection and optional cache."""
```

`search_by_name` uses bound `CONTAINS_SUBSTR`; `is_reachable` handles outbound/inbound/any
directions with a visited set and bounded frontiers. `create_edges_with_external_endpoints`
validates every local endpoint before staging any edge and admits only the supplied
external set. Reads of an uninitialized tenant raise the shared missing-tenant exception;
the GraphIndex adapter maps it to its distinct empty-read contract.

Leaving `atomic_batch` publishes with the generation pinned on entry. A
`PublicationConflict` is re-raised as M2's `AtomicConflict` (chained), with the buffered
overlay discarded. Standalone methods called outside a batch are their own publication
boundary and rebuild internally up to `settings.max_publish_attempts`: each attempt
re-reads what the method validates (duplicate keys for inserts, endpoints for edges).

### Module 7: BigQuery GraphIndex registration and capabilities

**Paths:** create `C/knowledge/graphindex/persist_bigquery.py`; modify `backends.py`
and its built-in registry test. **Depends on:** M1, M2, M5, M6.

All six protocols are in scope (§8). The base contract comes from the shared adapter; the five
optional protocols are added by one subclass. Signatures mirror `PostgresPersistence`
(`persist_postgres.py:645,662,1192,1245,1271,1348,1501`), because the graphindex callers
already use those shapes; result models come from M1.

```python
class BigQueryGraphPersistence(DocumentStorePersistence):
    """Shared commit logic plus the five optional GraphIndex protocols on BigQuery."""
    def __init__(self, store: BigQueryOntologyGraphStore, *, settings: BigQuerySettings,
                 owns_store: bool = False) -> None:
        """Require the atomic/batch seams; pass settings.max_publish_attempts to the base adapter."""
    async def is_stale(self, ctx: TenantContext, source_uri: str, mtime: float, sha1: str) -> bool:
        """True when the file is unknown or its stored mtime/sha1 differ; missing tenant is stale."""
    async def file_hashes(self, ctx: TenantContext) -> list[tuple[str, str]]:
        """Return every current (source_uri, sha1) sorted by source_uri; empty for a missing tenant."""
    async def as_of(self, ctx: TenantContext, t: datetime) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Return the graph as published at or before t; reject naive datetimes."""
    async def history(self, ctx: TenantContext, concept_id: str) -> list[NodeVersionRow]:
        """Return every published version of a concept, oldest first, tombstones included."""
    async def diff(self, ctx: TenantContext, concept_id: str, t1: datetime, t2: datetime) -> TemporalDiff:
        """Return version rows and edge deltas between two instants; never a raw-text comparison."""
    async def upsert_embeddings(self, ctx: TenantContext, items: list[tuple[str, list[float]]], *,
                                model: str = "") -> int:
        """Bulk-publish vectors for current node versions; skip unknown concepts; return the count stored."""
    async def hybrid_retrieve(self, ctx: TenantContext, *, query_embedding: list[float] | None = None,
                              fts_terms: str | None = None, seeds: list[str] | None = None,
                              as_of: datetime | None = None, weights: dict[str, float] | None = None,
                              limit: int = 20, reranker: Any = None,
                              rerank_top_k: int = 10) -> list[HybridCandidate]:
        """Fuse graph, vector and lexical legs over one pinned generation; reject a call with no leg."""
async def create_bigquery_persistence(*, settings: BigQuerySettings | None = None,
                                      graph_store: GraphDocumentStore | None = None,
                                      **options: Any) -> GraphPersistence:
    """Build BigQueryGraphPersistence; refuse a store without the atomic/batch seams."""
```

Registry entry: `capabilities=("temporal", "embeddings", "hybrid", "incremental",
"source_coherence")`, `extra="bigquery"`. A capability is listed only because its method
is implemented and covered by a test in this module.

- **Incremental / source coherence.** `graph_files_log` rows are derived from node source
  metadata exactly as `_upsert_files` does for Postgres and SQLite, and are staged in the
  same batch as `persist_graph` / `replace_document_slice`, so file state and graph state
  become visible together. A file tombstone follows the slice that removed its last node
  only where the reference SQLite adapter does the same; keep parity, do not invent rules.
- **Temporal.** `as_of`, `history` and `diff` read the logs through `knowledge_batches`
  publication timestamps (§2). `as_of(now)` equals `load_graph`. `history` maps each
  published row of the concept to `NodeVersionRow`; `diff` builds `TemporalDiff` from the
  two `as_of` states and the edge rows published between them. All three pin one generation.
- **Embeddings.** One row per `(concept_id, model)` in `graph_embeddings_log`, recording
  the generation of the node version it embeds. Validate dimension consistency per model
  and finiteness before staging; one bulk load per call, never one job per vector. A
  vector whose node was later superseded or tombstoned is not current and is ignored by
  retrieval; deleting a node tombstones its vectors in the same batch.
- **Hybrid.** Three optional legs, all bound to the same pinned generation (or to `as_of`):
  bounded breadth-first expansion from `seeds` (rank = depth order), nearest neighbours
  over current embeddings (`VECTOR_SEARCH` when a usable index exists, exact `ML.DISTANCE`
  otherwise — the M11 rules apply), and parameterized `SEARCH` over node text. Fusion is
  the Postgres formula `Σ w_leg / (60 + rank_leg)` with the same default weights, ties
  broken by concept ID. Prefer one SQL statement; if BigQuery rejects that shape, separate
  statements are acceptable only when every one names the same generation. `reranker` is
  optional, typed `Any` to keep the module framework-free, and reorders at most
  `rerank_top_k` fused candidates. Every leg carries the billing cap.

Concurrency: `upsert_embeddings` and the file rows publish through the same guarded
boundary as graph writes and follow the same conflict rebuild.

### Module 8: Wiki and source manifests

**Paths:** create `C/knowledge/wiki/bigquery_store.py`, `bigquery_sources.py`; modify
`wiki/store.py`, `sources_backend.py` and `sources.py`. **Depends on:** M3, M5;
M9 only for optional reads.
Implement the BaseWikiStore and async source surfaces listed in §6, including metadata,
read-only enforcement, symbols, page hashes, namespace-scoped edges, orphan sources,
broken edges and missing bodies. `replace_source_slice` publishes pages, incident edges,
symbols and obsolete embeddings as one update. Do not copy the Postgres U1 table layout.

```python
class BigQueryWikiStore(BaseWikiStore):
    """Namespace-scoped wiki plane; all writes enforce read_only before any remote call."""
    def __init__(self, *, settings: BigQuerySettings, tenant_id: str,
                 namespace: str = "default", read_only: bool = False, driver: Any = None) -> None:
        """Bind tenant/namespace and track ownership without eager GCP imports."""
    supports_attrs: bool = True
    async def compare_and_swap_page(self, page: WikiPageRecord, expected_hash: str | None) -> bool:
        """Publish only when the expected hash matches; False is conflict, never an I/O failure."""
    async def get_attrs(self, concept_id: str) -> dict[str, str]:
        """Return the page's current attrs in this namespace; empty when it has none."""
    async def list_by_attrs(self, filters: Mapping[str, str | Sequence[str]], *,
                            date_key: str | None = None, since: str | None = None,
                            until: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        """Return matching page stubs without bodies using bound keys/values; validate limit."""
    async def upsert_attrs(self, concept_id: str, attrs: Mapping[str, str], *, replace: bool = True) -> int:
        """Publish attrs for an existing page; enforce read_only first; return the rows written."""
    async def close(self) -> None:
        """Release owned resources without closing an injected driver."""
def resolve_bigquery_wiki_options(cfg: Any) -> dict[str, Any]:
    """Map WikiNamespaceConfig.database to tenant_id; resolve settings without duplicate factory keywords."""
def create_bigquery_wiki_store(*, storage_dir: Any = None, wiki_name: str = "",
                               read_only: bool = False, settings: BigQuerySettings | None = None,
                               tenant_id: str, **options: Any) -> BaseWikiStore:
    """Adapt the existing registry call shape; map wiki_name to namespace and preserve read_only."""
class BigQuerySourceBackend:
    """Implement all eleven AsyncSourceManifestBackend methods on wiki_sources_log."""
    def __init__(self, *, settings: BigQuerySettings, tenant_id: str,
                 namespace: str = "default", read_only: bool = False, driver: Any = None) -> None:
        """Bind the same namespace as the wiki plane; validate all externally supplied IDs."""
    async def close(self) -> None:
        """Close only an owned driver."""
def create_bigquery_source_backend(**options: Any) -> SourceManifestBackend:
    """Lazily construct the async backend and existing synchronous bridge."""
# Add one optional keyword to the existing sources.py:109 constructor:
class SourceCollectionManager:
    """Existing manager; all current positional arguments and defaults remain unchanged."""
    def __init__(self, sources_dir: Path, db_path: Path | None = None,
                 backend: str = "sqlite", arango_db: Any | None = None,
                 arango_store: Any | None = None, *, busy_timeout: float = 15.0,
                 backend_options: Mapping[str, Any] | None = None) -> None:
        """Forward explicit backend settings; reject reserved manager/arango argument collisions."""
```

Verified dispatch passes `resolver(cfg)` followed by
`factory(storage_dir=None, wiki_name=name, read_only=read_only, **options)`
(`wiki/federation.py:426`). Do not change federation or overload `credentials_env`
with a new credential format. Direct factories and the manager's additive options
support explicit settings; existing CLI/toolkit Arango-specific branches remain out
of scope. Documentation must distinguish programmatic/namespace support from automatic
CLI ingestion wiring. Source manager tests must prove that two namespaces remain separate.

Attrs are native (§8): `wiki_page_attrs_log` holds one row per `(namespace, concept_id,
key)` and follows the log-row rules. The three attrs methods match the base signatures
at `wiki/store.py:893,897,909` and the observable behavior of the SQLite store, which
the existing `test_store_attrs.py` cases define — including `replace=True` tombstoning
keys absent from the new mapping and attrs written with a page in `replace_source_slice`
publishing in that page's batch. Attr keys and values are bound parameters, never SQL text.

Search is ranked (§8). Candidates come from parameterized BigQuery `SEARCH` over
title/summary/body, bounded to 200 rows, then scored with candidate-local BM25
(`k1=1.2`, `b=0.75`, Unicode casefolded word tokens) and ordered by score descending
with a concept-ID tiebreaker. Document frequency and average length are computed over
the candidate set, not the corpus: carry the `# shortcut:` comment from §7, document the
limit, and test against fixtures rather than claiming global BM25 equivalence. Scoring
runs off the event loop when the candidate text is large.

Under concurrent writers a generation conflict during `compare_and_swap_page` is not a
CAS result: re-read the page hash at the new generation and attempt again only if it
still equals `expected_hash`; otherwise return `False`. Other wiki and source writes
rebuild from fresh reads up to `settings.max_publish_attempts`, then raise.
Vectors validate dimension/finiteness and use existing `rank_by_cosine` for small sets.
No new embeddings provider dependency enters the framework-free wiki tree.

### Module 9: Generation snapshots

**Paths:** create `C/knowledge/bigquery/snapshots.py`; integrate in ontology/wiki adapters.
**Depends on:** M5 and existing DuckDBEngine. Concrete wrapper only; no generic cache ABC.

```python
class BigQuerySnapshotCache:
    """Immutable generation snapshots for fixed read methods, isolated by full tenant identity."""
    def __init__(self, *, driver: Any, settings: BigQuerySettings, ttl_seconds: float = 60.0,
                 max_bytes: int = 268435456) -> None:
        """Validate positive bounds and resolve optional DuckDB only when enabled."""
    async def execute(self, *, dataset: str, tenant_id: str, namespace: str, plane: str,
                      sql: str, parameters: Sequence[Any] = ()) -> Any:
        """Run adapter-owned fixed SQL over one complete generation; reject stale/oversized snapshots."""
    async def close(self) -> None:
        """Release the owned DuckDB engine and Arrow references; leave the injected driver open."""
```

`sql` is internal fixed SQL selected by adapter code, never caller bqsql or a transpiled
query. Serialize refresh per key; preserve concurrent tenant isolation. On oversized
snapshots execute the original fixed read remotely with its cost cap. The default is
`cache="auto"` (§8): the availability of DuckDB is checked once, at construction, and the
cache behaves as `none` when the extra is absent; `cache="duckdb"` without the extra
raises `ImportError` naming the extra; `cache="none"` never imports DuckDB. `auto` never
downgrades after construction — a DuckDB or remote/schema error at run time raises
instead of falling back to remote reads or serving stale data.

### Module 10: PageIndex export/hydrate

**Paths:** create `C/knowledge/pageindex/bigquery_archive.py`. **Depends on:** M5 and
existing tree lock/file layouts; no PageIndex store modifications.

```python
class PageIndexArchive:
    """Archive complete tree files without changing PageIndex's local storage contracts."""
    def __init__(self, *, settings: BigQuerySettings, tenant_id: str, driver: Any = None,
                 max_files: int = 100000, max_bytes: int = 10737418240) -> None:
        """Validate tenant and resource limits; lazily own or borrow an asyncdb driver."""
    async def export_tree(self, storage_dir: Path, tree_name: str, *,
                          include_embeddings: bool = True) -> PublishedBatch:
        """Lock, validate, checksum and bulk-publish a complete tree snapshot; reject unsafe paths."""
    async def hydrate_tree(self, target_dir: Path, tree_name: str, *,
                           generation: int | None = None, overwrite: bool = False) -> Path:
        """Verify every file before installing a cold root; preserve/restore existing data on failure."""
    async def close(self) -> None:
        """Close only an owned driver."""
```

Export copies raw file bytes; it does not deserialize/re-encode NumPy arrays or discard
segment scan state. Root manifest paths preserve the existing `<tree>.json` plus
`<tree>/...` layout. Unknown archive format versions fail before filesystem changes.

### Module 11: Existing embeddings BigQueryStore

**Paths:** modify `E/stores/bigquery.py`; create its focused unit test file.
**Depends on:** M5 naming/settings where compatible, published asyncdb driver.
Preserve the constructor and every existing public method signature. Replace client
connection/DDL/query/load/delete/count/disconnect paths together; do not leave a raw SDK
escape hatch. The switch to bulk loads is unconditional (§8): no `legacy_streaming` flag
or other fallback to streaming inserts is added. Use `write(..., table_id=..., dataset_id=..., if_exists=...)` for batches.
Retain explicit key-file credentials and ADC behavior. No broad exception-to-success paths.

```python
# Existing: packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py:98
async def connection(self):
    """Connect through asyncdb using existing credentials/project settings; propagate failures."""
async def create_vector_index(self, *, table: str | None = None) -> None:
    """Validate identifiers and create the configured vector index through asyncdb DDL."""
async def create_search_index(self, *, table: str | None = None) -> None:
    """Create a search index on the configured document column; propagate unsupported configuration."""
```

Similarity queries bind embeddings, values, ID arrays and thresholds. Validate each
table/column name and each metadata path segment before composing SQL. MMR consumes
numeric float arrays directly; it must not subscript a float with `['value']`. Preserve
distance direction and existing `SearchResult` fields, including threshold semantics.
Use `VECTOR_SEARCH` when compatible with the selected metric/filter contract and
`ML.DISTANCE` for exact small-table fallback; never postfilter top-k and silently lose
eligible neighbors. Index creation/population are separate states: docs currently state
a 5,000-row creation minimum and a 10 MB population minimum. Inspect metadata rather
than treating row count as proof an index is usable. Sources:
[quotas](https://docs.cloud.google.com/bigquery/quotas),
[vector indexes](https://docs.cloud.google.com/bigquery/docs/vector-index).

### Module 12: Extras and documentation

**Paths:** modify the two package manifests and `uv.lock`; create the two §10 wiki pages.
**Depends on:** published fixed asyncdb version and accepted M5–M11 operational contracts.
No runtime interface is added by this module.

```python
# Existing configuration interface, not a Python runtime symbol:
# packages/ai-parrot/pyproject.toml:246 and packages/ai-parrot-embeddings/pyproject.toml:73
# bigquery optional dependency group
"""Install the published fixed asyncdb BigQuery driver and Arrow/Storage Read dependencies."""
```

Regenerate the lock through the shared environment's supported uv workflow. Do not run
`uv sync` in a worktree. Documentation examples use registry factories and environment
configuration, and never embed service-account keys.

## 4. Test Specification

### Unit Tests

These are required future implementation tests, not claims that new tests already ran.
Use deterministic clocks, tenant IDs, batch IDs and scripted driver outcomes. Each new
logic-bearing module has behavior tests; no test reimplements the SQL builder merely
to compare identical strings.

| Module | Required behavior tests | File under test tree |
|---|---|---|
| M1 | PostgreSQL/SQLite normalized rows preserve assertions, extras/evidence, nulls and model identity; shared import works without asyncpg | `knowledge/graphindex/test_persistence_common.py` |
| M2 | Original Arango aliases/factory ownership work; store errors propagate; actor/run keywords and legacy revert calls both work; actual sequence values increase; failure leaves no commit/mutation visible; an `AtomicConflict` reruns the attempt from fresh reads, two interleaved writers both commit with distinct increasing sequences, a revert that became conflicting during a rebuild is refused, and exhausted attempts raise | `knowledge/graphindex/test_persist_document.py` |
| M3 | SQLite accepted/rejected corpus unchanged; collection binds inside comments/literals remain untouched; invalid IDs, bool limits, missing binds and malformed payloads follow established errors | `knowledge/ontology/test_sql_helpers.py` |
| M3 | Nested CTE/union/private-table escapes, qualification, table functions, recursion, remote functions, DML and multi-statements rejected; permitted BigQuery JSON/scalar functions and bound arrays accepted | `knowledge/ontology/test_bqsql_validation.py` |
| M4 | New shared cases run on real SQLite stores; fault assertions fail against deliberately broken test doubles | `knowledge/ontology/test_store_conformance.py`, `knowledge/wiki/test_store_conformance.py` |
| M5 | Project/dataset grammars differ; hostile IDs and collisions rejected; precedence preserves explicit falsey values; absent extras leave ordinary imports working; invalid budgets and `max_publish_attempts < 1` rejected; defaults are `parrot_`, `US`, 1 GiB, `auto`, 5; `BIGQUERY_DATASET` is ignored | `knowledge/bigquery/test_settings.py` |
| M5 | Loads fail before marker; duplicate/ambiguous completion reconciles by batch ID; publication conflict preserves winner; cancellation propagates; query config always carries dataset/location/budget; a transaction aborted for a concurrent update becomes `PublicationConflict` only once the batch is proven unpublished, and stays ambiguous otherwise; concurrent provisioning yields one head row and a duplicate head row fails; compaction runs only on an explicit call and cannot erase audit preimages or superseded published rows | `knowledge/bigquery/test_publication.py` |
| M6 | Full document/traversal/external-endpoint conformance; latest-then-tombstone ordering; pinned multi-query reads; task-local overlays; bounded traversal cycles; errors distinguished from missing tenant | `knowledge/ontology/test_bigquery_store.py` |
| M7 | Lazy factory registers the five capabilities and each satisfies its runtime-checkable protocol; missing extras name installation command; injected resources survive close; apply/revert/slice conformance and batched job counts; staleness and file hashes change with the graph batch that produced them; `as_of(now)` equals `load_graph`, `as_of` before a change returns the earlier state, history is ordered and includes tombstones, diff reports version and edge deltas; embeddings validate dimension/finiteness, skip unknown concepts and stop being current when their node changes; hybrid legs share one generation, fusion order matches the formula on fixtures, a call with no leg is rejected | `knowledge/graphindex/test_bigquery_persistence.py` |
| M8 | Pages/edges/sources/symbols/meta/attrs round-trip; attrs cases shared with SQLite pass, including replace semantics and attrs published with their page; CAS race has one winner and a generation conflict re-checks the hash; namespace filters apply to every query; slice failure leaves old generation; ranked search ordering matches candidate-local BM25 on fixtures with the concept-ID tiebreaker | `knowledge/wiki/test_bigquery_store.py` |
| M8 | All eleven source methods, batch lookups, manager options, bridge scheduling/deadlock rejection and read-only writes | `knowledge/wiki/test_bigquery_sources.py` |
| M9 | Cache hit checks generation; same-generation hit performs no Arrow reload; changed generation refreshes all frames once; concurrent tenants never mix; TTL/size and failed refresh; `auto` without DuckDB behaves as `none`, `duckdb` without it raises `ImportError`, `none` never imports it, and a run-time DuckDB error raises instead of falling back | `knowledge/bigquery/test_snapshots.py` |
| M10 | Byte-exact export/hydrate of JSON, markdown, scanned segments and embedding sidecars; checksums, truncation, duplicate/escaping paths, symlinks, oversized manifests, nonempty refusal and backup recovery | `knowledge/pageindex/test_bigquery_archive.py` |
| M11 | Bulk load options/schema, ADC/keyfile, no raw-client I/O and no streaming-insert flag, parameterized vectors/filters/ID arrays, MMR float decoding, threshold/metric semantics, index fallback and disconnect | `packages/ai-parrot-embeddings/tests/test_bigquery_store_asyncdb.py` |
| M12 | Default imports work without extras; optional groups resolve together; documentation examples name real factories/options | Existing import gates plus lock resolution and wiki checks |

Core test paths in the last column are prefixed with `packages/ai-parrot/tests/` unless
already fully qualified. Add mock-driver job-count assertions: for 1,000 mutations
fitting one chunk, load jobs are bounded by touched physical tables, not item count.
No per-item SDK load or read is permitted in the batched GraphIndex path.

### Integration Tests

Offline integration exercises actual DocumentStorePersistence over a transactional
in-memory GraphDocumentStore and actual DuckDB/Arrow when the optional test extra is
installed. It covers publish → load → replace slice → revert → conflict, with two
tenants and injected failures. Existing SQLite/Arango commit tests guard extraction
compatibility. Source bridge tests exercise both worker-thread and event-loop-thread calls.

Live integration is opt-in in `T/knowledge/bigquery/test_live.py` using
`PARROT_TEST_BIGQUERY=1` plus an explicit test project. Refuse non-test dataset prefixes.
Lifecycle (§8): each run uses the dataset prefix `parrot_test_<uuid4 hex>_`, so every
dataset it creates starts with `parrot_test_`; datasets are created with a 24-hour
default table expiration as a backstop and dropped with their contents in teardown.
Teardown drops only datasets carrying the run's own prefix. Run ontology/graph/wiki
conformance, Arrow round-trip, CAS and publication failure/recovery, plus two concurrent
writers on one tenant (both commit, sequences distinct and increasing) and concurrent
first-write provisioning. Report created dataset IDs and cleanup failures in
`artifacts/logs/FEAT-1016/`; never silently leave a production-looking dataset behind.
Mocked tests do not establish Google SQL semantics, transactional races, quota behavior
or IAM permissions; live evidence is required before declaring the feature complete.

### Validation Contract

The operands below exist now and guard behavior affected by extraction and registry
wiring. New tests are declared CREATE sites in §6; each producer task must run its own
new tests, and the final feature validation must run every §4 test file once all
producers have landed. Do not select nonexistent future test files during early tasks.
No real-LLM tests are included.

tests:
- packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py
- packages/ai-parrot/tests/knowledge/graphindex/test_persist_commit_protocol.py
- packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py
- packages/ai-parrot/tests/knowledge/wiki/test_wiki_backend_spec.py
- packages/ai-parrot/tests/knowledge/wiki/test_source_backends.py
- packages/ai-parrot/tests/knowledge/wiki/test_store_attrs.py
- packages/ai-parrot/tests/knowledge/wiki/test_store_cas.py
- packages/ai-parrot/tests/knowledge/test_graph_tree_imports.py
- packages/ai-parrot/tests/knowledge/test_import_ceilings.py
markers: none

### Fixtures and execution

Reuse existing `TenantContext`/minimal ontology fixtures, wiki page records, graph update
models and PageIndex fixture directories. The fake asyncdb driver records `write` and
`fetch_arrow`/`execute` arguments, returns the real `(result, error)` shape and allows
pause/failure injection at every publication boundary. It does not interpret arbitrary SQL.
Use real Arrow tables and a temporary DuckDB engine for snapshot execution.

Activate the shared venv; in a worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src`. Keep pytest and
validation logs in `artifacts/logs/FEAT-1016/`. Run black/ruff for changed Python paths,
the declared pytest operands, extras lock resolution and existing import ceilings.
No wall-clock cloud-latency target is promised; record live timings/job counts as
evidence and enforce deterministic local batching/cache-count assertions.

## 5. Acceptance Criteria

- [ ] **AC1:** Shared graph/SQL extraction preserves existing SQLite, Postgres and Arango
  public imports, result shapes, schema semantics and driver ownership; regression tests pass.
- [ ] **AC2:** BigQuery GraphIndex satisfies base persistence semantics including atomic
  apply/slice/revert, strictly increasing committed sequence, incident edges and failure propagation.
- [ ] **AC3:** Both dialect validators reject tenant escape at every nesting level;
  ontology methods and external-endpoint atomic validation pass shared conformance.
- [ ] **AC4:** All BigQuery paths use asyncdb with lazy credentials/dependencies, bounded
  query billing, safe identifiers/parameters, no blocking lazy result iteration and cancellation propagation.
- [ ] **AC5:** Bulk staged rows become visible only after atomic publication; ambiguous
  outcomes reconcile without duplicate commits; tenant/namespace boundaries hold on every read/write.
- [ ] **AC6:** The BigQuery GraphIndex backend implements and advertises all five optional
  protocols (incremental, source coherence, temporal, embeddings, hybrid) besides the base
  contract; each passes its M7 tests and no advertised capability lacks an implementation.
- [ ] **AC7:** Wiki/source adapters implement the existing contracts, including atomic CAS,
  meta/symbols, source-slice replacement, native attrs (`supports_attrs=True`),
  candidate-local BM25 ranking and bridge behavior.
- [ ] **AC8:** Fixed cached reads return a complete current generation; stale/partial/cross-tenant
  frames cannot be served. Dynamic bqsql bypasses DuckDB; the default `cache="auto"` uses
  DuckDB only when installed and never falls back after a run-time error.
- [ ] **AC13:** Concurrent writers on one tenant are supported: a publication conflict rebuilds
  the operation from fresh reads within `max_publish_attempts`, no sequence is reused, no
  stale preimage is published, and exhausted attempts raise instead of losing or duplicating a write.
- [ ] **AC9:** A complete PageIndex tree hydrates byte-for-byte, with safe paths and checksum
  validation; failed hydration preserves the existing root and supports documented crash recovery.
- [ ] **AC10:** Existing BigQueryStore uses bulk asyncdb I/O, parameterized search/MMR and
  working float-vector decoding; public methods, result ordering and thresholds remain compatible.
- [ ] **AC11:** A published asyncdb release containing PR #1531 is pinned; both optional
  extras and lock resolve; default installs and FEAT-540 import ceilings remain unchanged.
- [ ] **AC12:** Offline tests and opted-in live conformance evidence pass; both §10 pages
  exist and document costs, supported scope, IAM, writer policy, cleanup and known limitations.
- [ ] No public symbol, file or dependency exceeds §3, §6 Edit Sites and §7 without a spec update.
- [x] All §8 design blockers are answered and reflected in skeletons before approval/task decomposition
  (resolved 2026-12-12; the asyncdb release is an external gate on Wave 1, tracked by AC11).

## 6. Codebase Contract

The contracts below were read in this run. They are source verification, not a claim
that importing every optional backend in the current environment succeeds.

### Verified Imports

```python
from parrot.knowledge.graphindex.protocols import GraphPersistence, edge_key
# verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:103,11
from parrot.knowledge.graphindex.schema import UniversalNode, UniversalEdge, GraphUpdate, CommitReceipt
# verified by source; CommitReceipt at packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py:269
from parrot.knowledge.ontology.contracts import GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore, DynamicQuery, UpsertResult
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:31,111,174,22,14
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern
from parrot.knowledge.ontology.exceptions import QueryValidationError, QueryDialectMismatch, TraversalPatternUnavailable
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py:27,42,46
from parrot.knowledge.wiki.store import BaseWikiStore, WikiBackendSpec, WikiPageRecord, rank_by_cosine
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:872,714,608,661
from parrot.knowledge.wiki.sources_backend import AsyncSourceManifestBackend, AsyncSourceBackendBridge
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:67,281
from parrot.knowledge.wiki.models import SourceManifestEntry
# verified import: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:19
from parrot.knowledge.wiki.project import resolve_setting
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:883
from parrot.interfaces.duckdb_engine import DuckDBEngine
# verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:94; lazy optional import only
from parrot.knowledge.pageindex.locks import tree_lock
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/locks.py:49
```

### Existing Class Signatures

The following inventory is extracted from the current source AST. Method bodies are
intentionally omitted. Existing type names/defaults are retained. The ontology adapter
implements all three ABCs; the wiki adapter implements the abstract surface and the
explicitly required optional methods, while retaining unrelated base defaults.

```python
# packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py
class GraphDocumentStore:
    async def initialize_tenant(self, ctx: TenantContext) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:35
    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool=False) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:39
    async def upsert_nodes(self, ctx: TenantContext, collection: str, nodes: list[dict[str, Any]], key_field: str) -> UpsertResult:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:43
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:53
    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:57
    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:61
    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:65
    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:69
    async def insert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:73
    async def remove_document(self, ctx: TenantContext, collection: str, key: str) -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:77
    async def query_documents(self, ctx: TenantContext, collection: str, filters: dict[str, Any] | None=None, sort_desc: str | None=None, limit: int | None=None) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:81
    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:92
    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:96
    async def remove_edge_by_triple(self, ctx: TenantContext, collection: str, source_id: str, target_id: str, kind: str) -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:100
class OntologyTraversalStore:
    async def is_reachable(self, ctx: TenantContext, start_id: str, target_id: str, *, edge_collection: str, max_depth: int, direction: str='outbound') -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:117
    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:130
    async def find_by_field(self, ctx: TenantContext, collection: str, field: str, value: Any, *, filters: Mapping[str, Any] | None=None, limit: int=2) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:134
    async def search_by_name(self, ctx: TenantContext, collection: str, needle: str, *, field: str='name', filters: Mapping[str, Any] | None=None, limit: int=10) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:147
    async def execute_pattern(self, ctx: TenantContext, pattern: TraversalPattern, params: Mapping[str, Any], collection_binds: Mapping[str, str] | None=None) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:160
    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:170
class ExternalEndpointEdgeStore:
    async def create_edges_with_external_endpoints(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]], *, external_endpoint_ids: frozenset[str]) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182
```

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/store.py
class BaseWikiStore:
    async def get_attrs(self, concept_id: str) -> dict[str, str]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:893
    async def list_by_attrs(self, filters: Mapping[str, str | Sequence[str]], *, date_key: str | None=None, since: str | None=None, until: str | None=None, limit: int=200) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:897
    async def upsert_attrs(self, concept_id: str, attrs: Mapping[str, str], *, replace: bool=True) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:909
    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:919
    async def add_edges(self, edges: list[tuple]) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:922
    async def replace_source_slice(self, source_id: str, pages: list[WikiPageRecord], edges: Optional[list[tuple[str, str, str]]]=None) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:925
    async def delete_page(self, concept_id: str) -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:933
    async def upsert_embedding(self, concept_id: str, vector: list[float], model: str='') -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:936
    async def get_page(self, concept_id: str, include_body: bool=True) -> Optional[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:940
    async def list_pages(self, category: Optional[str]=None, limit: int=100, origin: Optional[list[str]]=None) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:943
    async def search_fts(self, query: str, category: Optional[str]=None, limit: int=10) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:951
    async def search_vector(self, embedding: list[float], limit: int=10) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:954
    async def neighbors(self, concept_id: str, rel: Optional[str]=None, direction: str='both') -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:957
    async def dump_pages(self) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:965
    async def dump_edges(self) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:968
    async def stats(self) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:971
    async def orphan_sources(self) -> list[str]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:975
    async def broken_edges(self) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:978
    async def rebuild_index(self) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:980
    async def index_drift(self) -> dict[str, int]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:990
    async def missing_bodies(self) -> list[str]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:995
    async def compare_and_swap_page(self, page: WikiPageRecord, expected_content_hash: Optional[str]) -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:999
    async def get_meta(self, key: str) -> Optional[str]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1033
    async def set_meta(self, key: str, value: str) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1047
    async def rebuild_from_tree(self, tree: dict[str, Any], content_loader: Optional[Callable[[str], Optional[str]]]=None, source_id: Optional[str]=None) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1064
    async def upsert_symbols(self, symbols: list[SymbolRecord], source_id: Optional[str]=None) -> int:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1133
    async def symbols_for(self, rel_path: str) -> list[SymbolRecord]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1153
    async def find_symbols(self, name: Optional[str]=None, qualname_prefix: Optional[str]=None, kind: Optional[str]=None, language: Optional[str]=None, path_prefix: Optional[str]=None, limit: int=50) -> list[SymbolRecord]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1180
    async def search_symbols_fts(self, query: str, limit: int=20) -> list[SymbolRecord]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1228
    async def page_hashes(self, concept_ids: list[str]) -> dict[str, Optional[str]]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1249
```

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py
class AsyncSourceManifestBackend:
    async def upsert(self, entry: SourceManifestEntry) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:70
    async def upsert_many(self, entries: list[SourceManifestEntry]) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:71
    async def list_sources(self) -> list[SourceManifestEntry]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:72
    async def get_source(self, source_id: str) -> SourceManifestEntry | None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:73
    async def remove_source(self, source_id: str) -> bool:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:74
    async def find_id_by_uri(self, source_uri: str) -> str | None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:75
    async def find_by_external_id(self, external_id: str) -> SourceManifestEntry | None:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:76
    async def find_by_uris(self, uris: list[str]) -> dict[str, SourceManifestEntry]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:77
    async def find_by_ids(self, source_ids: list[str]) -> dict[str, SourceManifestEntry]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:78
    async def find_by_external_ids(self, external_ids: list[str]) -> dict[str, SourceManifestEntry]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:79
    async def list_by_external_prefix(self, prefix: str) -> list[SourceManifestEntry]:  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:80
```

```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py
class GraphPersistence:
    async def persist_graph(self, ctx: Any, nodes: list[Any], edges: list[Any]) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:125
    async def replace_document_slice(self, ctx: Any, document_uri: str, nodes: list[Any], edges: list[Any]) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:126
    async def load_graph(self, ctx: Any) -> tuple[list[Any], list[Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:133
    async def apply_update(self, ctx: Any, update: Any) -> Any:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:134
    async def get_commit(self, ctx: Any, commit_id: str) -> dict[str, Any] | None:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:135
    async def list_commits(self, ctx: Any, *, run_id: str | None=None, agent_id: str | None=None, limit: int=50) -> list[dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:136
    async def revert_commit(self, ctx: Any, commit_id: str, *, agent_id: str, run_id: str | None=None) -> Any:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:144
    async def close(self) -> None:  # verified: packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:152
```

```python
# packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py
class DuckDBEngine:
    async def register(self, name: str, table: 'pa.Table', *, replace: bool=True) -> None:  # verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:121
    async def unregister(self, name: str) -> None:  # verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:140
    def registered(self) -> tuple[str, ...]:  # verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:149
    async def execute(self, sql: str, *, frames: Mapping[str, 'pa.Table'] | None=None, parameters: Sequence[Any] | None=None) -> 'pa.Table':  # verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:153
    async def close(self) -> None:  # verified: packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:196
```

Additional verified boundaries:

- `GraphPersistence.revert_commit` requires `agent_id`, while existing concrete adapters
  and conformance callers permit no keyword arguments. M2 adds optional keyword context
  rather than breaking those calls. `CommitReceipt` has **no seq field**; verify sequence
  through stored commit headers, without inventing `receipt.seq`.
- `create_graph_persistence(name: str, **options: Any)` is async
  (`graphindex/backends.py:95`); ontology factory dispatch is synchronous
  (`ontology/contracts.py:212`). Constructors therefore remain network-free.
- `resolve_setting(key: str, *, default: Any = None, explicit: Any = None,
  project_defaults: Mapping[str, Any] | None = None) -> Any` is at `wiki/project.py:883`.
  `resolve_pg_settings` is in `graphindex/pg_schema.py:78`, not a wiki settings module.
- `DuckDBEngine.__init__(*, threads: int = 4, database: str = ":memory:")` opens a
  synchronous connection (`interfaces/duckdb_engine.py:97`); initialize it off-loop.
- `JSONTreeStore(storage_dir: str | Path)` (`pageindex/store.py:31`),
  `NodeContentStore` (`pageindex/content_store.py:80`),
  `SegmentStore(storage_dir: str | Path, cache_size: int = 8)`
  (`pageindex/segment_store.py:28`) and `NodeEmbeddingStore`
  (`pageindex/embedding_store.py:47`) remain unchanged. The segment store is
  `segment_store.py`, not `segments.py` (the latter contains its models).
- asyncdb PR [#1531](https://github.com/phenobarbital/asyncdb/pull/1531) is merged
  at `d0eb31734b884ed7f453b6300013293f341b35e6`, reachable from `origin/master` only
  (checked 2026-12-12).
  Verified implementation commit: `991eeba6c07a27cb1841538de7a1cfc1e71936be`.
  The new `fetch_arrow(sentence, *, bqstorage_client=None,
  create_bqstorage_client=True, **kwargs)` returns `(Table | None, str | None)`.
  `write(data, table_id=None, dataset_id=None, use_streams=False, use_pandas=True,
  use_schema=None, if_exists="append", **kwargs)` accepts Arrow and JSON rows.
  `query`/`execute` retain result/error tuples; native results can still be lazy.
  **No published release contains the fix** (checked 2026-12-12): the newest tag and
  PyPI release, 2.16.5 (uploaded 2026-12-11), does not contain the merge
  (`git merge-base --is-ancestor d0eb3173 2.16.5` fails; `git tag --contains` is empty),
  and `asyncdb/version.py` on `origin/master` still reads 2.16.5. A release newer than
  2.16.5 must be cut. This repository's lock currently resolves asyncdb 2.16.3.
- Optional GraphIndex protocols at `graphindex/protocols.py:156-197` are structural and
  runtime-checkable with loose signatures. The concrete shapes callers use are those of
  `PostgresPersistence`: `file_hashes` (`persist_postgres.py:645`), `is_stale` (`:662`),
  `as_of(ctx, t)` (`:1192`), `history` (`:1245`), `diff` (`:1271`),
  `upsert_embeddings(ctx, items, *, model="")` (`:1348`) and keyword-only
  `hybrid_retrieve` (`:1501`). SQLite implements only `file_hashes`/`is_stale`
  (`persist_sqlite.py:463,478`). Existing registry capability tuples are at
  `graphindex/backends.py:234-252`.
- `BaseWikiStore` attrs surface: `supports_attrs` (`wiki/store.py:891`), `get_attrs`
  (`:893`), `list_by_attrs` (`:897`), `upsert_attrs` (`:909`); the SQLite store sets
  `supports_attrs = True` at `:1308`.

### Does NOT Exist (Anti-Hallucination)

Search root `C` is `packages/ai-parrot/src/parrot`; all searches ran in this checkout.
The named new files are absent and must not be imported before their producer task lands.

| ID | Absent capability and verified search | Why existing code does not cover it |
|---|---|---|
| N1 | `rg -n 'def row_to_graph_node' C/knowledge` returned no matches | Per-driver mappers exist; no framework-free common mapper/models module |
| N2 | `rg -n 'class (DocumentStorePersistence\|BatchDocumentStore\|AtomicDocumentStore)' C/knowledge` returned no matches | Existing Arango adapter lacks a batch/atomic contract and swallows errors |
| N3 | `rg -n 'def make_sql_validator' C/knowledge` returned no matches | SQLite owns the AST walker and SQL helpers; sqlglot alone does not enforce tenant policy |
| N4 | `rg --files packages/ai-parrot/tests/knowledge` shows no `ontology/store_conformance.py` or `wiki/store_conformance.py` | `ontology/vocabulary/store_conformance.py` exists but tests versioned OntologyStore, a different contract |
| N5 | `rg -n 'class BigQuerySettings\|def publish_batch' C/knowledge` returned no matches | PgSettings/resolve_setting provide patterns; asyncdb supplies I/O but no knowledge publication semantics |
| N6 | `rg -n 'class BigQueryOntologyGraphStore' C/knowledge` returned no matches | SQLite and Arango implementations cannot execute BigQuery jobs |
| N7 | `rg -n 'def create_bigquery_persistence' C/knowledge` returned no matches | Existing registry supports lazy factories but has no BigQuery factory |
| N8 | `rg -n 'class (BigQueryWikiStore\|BigQuerySourceBackend)' C/knowledge` and `rg -n 'backend_options' C/knowledge/wiki/sources.py` returned no matches | Base contracts/bridge exist; source manager cannot currently forward tenant-specific backend options |
| N9 | `rg -n 'class BigQuerySnapshotCache' C/knowledge` returned no matches | DuckDBEngine executes Arrow frames; it does not fetch or validate remote generations |
| N10 | `rg -n 'class PageIndexArchive' C/knowledge` returned no matches | Existing tree locks/publication cover local trees, not a cloud archive manifest or cold hydration |
| N11 | `rg -n 'def (create_vector_index\|create_search_index)' packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` returned no matches | Existing store uses a raw SDK client, interpolation and streaming writes; installed SDK primitives do not repair that adapter |
| N12 | The two declared wiki pages are absent; `rg -n 'google-cloud-bigquery-storage\|db-dtypes' --glob '*toml' .` returned no matches | Installed transitive packages are not declared reproducible extras; documentation is new |

Search patterns above use `rg` extended alternation (`|`); the Markdown escaping is
display-only. No `BigQuerySession`, SDK client kernel, PageIndex backend registry,
DuckDB transpiler, or `receipt.seq` is provided by this feature.

### Edit Sites (Blueprint Anchors)

Verified against: `9378d628b3662376b135a507b7378a3bc2519c34`. Source files relevant to this spec are unchanged
from the earlier inspection at `12cdaec473`. Recheck anchors at task decomposition.

| File | Action / owner | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY M1 | `class NodeVersionRow(BaseModel):` | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py:114` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` | MODIFY M1 | `def _now_iso() -> str:` | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py:117` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py` | MODIFY M2 | `class ArangoPersistence:` | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py:198` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY M2/M6 | `class GraphDocumentStore(ABC):` | `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:31` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` | MODIFY M3 | `async def validate_sqlite_query(text: str, max_depth: int \| None = None) -> str:` | `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py:252` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | MODIFY M3 | `class TenantNotInitializedError(FileNotFoundError, ValueError):` | `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py:167` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py` | MODIFY M3 | `async def validate_query(` | `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:120` | 1 |
| `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py` | MODIFY M5 | `def _validate_bq_resource(name: str, context: str) -> str:` | `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py:20` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` | MODIFY M7 | `_BASE = "parrot.knowledge.graphindex"` | `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py:232` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` | MODIFY M8 | `_BUILTIN_WIKI_BACKENDS: dict[str, WikiBackendSpec] = {` | `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:784` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py` | MODIFY M8 | `class AsyncSourceBackendBridge:` | `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:281` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/sources.py` | MODIFY M8 | `class SourceCollectionManager:` | `packages/ai-parrot/src/parrot/knowledge/wiki/sources.py:73` | 1 |
| `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | MODIFY M11 | `class BigQueryStore(AbstractStore):` | `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py:23` | 1 |
| `packages/ai-parrot/pyproject.toml` | MODIFY M12 | `bigquery = [` | `packages/ai-parrot/pyproject.toml:246` | 1 |
| `packages/ai-parrot-embeddings/pyproject.toml` | MODIFY M12 | `bigquery = [` | `packages/ai-parrot-embeddings/pyproject.toml:73` | 1 |
| `uv.lock` | MODIFY M12 | `version = 1` | `uv.lock:1` | 1 |
| `packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py` | MODIFY M7 | `def test_builtin_names() -> None:` | `packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py:37` | 1 |
| `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` | MODIFY M4 | `async def case_seq_monotonic(persistence: Any, ctx: Any) -> None:` | `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py:48` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persistence_common.py` | CREATE M1 | — | — | — |
| `packages/ai-parrot/tests/knowledge/graphindex/test_persistence_common.py` | CREATE M1 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_document.py` | CREATE M2 | — | — | — |
| `packages/ai-parrot/tests/knowledge/graphindex/test_persist_document.py` | CREATE M2 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sql_validation.py` | CREATE M3 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sql_helpers.py` | CREATE M3 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/bqsql_validation.py` | CREATE M3 | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_sql_helpers.py` | CREATE M3 | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_bqsql_validation.py` | CREATE M3 | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/store_conformance.py` | CREATE M4 | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_store_conformance.py` | CREATE M4 | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/store_conformance.py` | CREATE M4 | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_store_conformance.py` | CREATE M4 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/bigquery/__init__.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/bigquery/settings.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/bigquery/publication.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/tests/knowledge/bigquery/test_settings.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/tests/knowledge/bigquery/test_publication.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/tests/knowledge/bigquery/test_live.py` | CREATE M5 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/bigquery_store.py` | CREATE M6 | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_bigquery_store.py` | CREATE M6 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_bigquery.py` | CREATE M7 | — | — | — |
| `packages/ai-parrot/tests/knowledge/graphindex/test_bigquery_persistence.py` | CREATE M7 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/bigquery_store.py` | CREATE M8 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/bigquery_sources.py` | CREATE M8 | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_bigquery_store.py` | CREATE M8 | — | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_bigquery_sources.py` | CREATE M8 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/bigquery/snapshots.py` | CREATE M9 | — | — | — |
| `packages/ai-parrot/tests/knowledge/bigquery/test_snapshots.py` | CREATE M9 | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/bigquery_archive.py` | CREATE M10 | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_bigquery_archive.py` | CREATE M10 | — | — | — |
| `packages/ai-parrot-embeddings/tests/test_bigquery_store_asyncdb.py` | CREATE M11 | — | — | — |
| `wiki/knowledge/bigquery-backend.md` | CREATE M12 | — | — | — |
| `wiki/knowledge/bigquery-operations.md` | CREATE M12 | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keep lazy `module:callable` factories and optional extras. Use Pydantic v2 for new
  settings/receipts, strict hints/docstrings, standard logging and black formatting.
- Optional structural batch/atomic protocols are justified by AC2/AC5: the shared
  adapter must remain compatible with existing stores while BigQuery guarantees a
  stronger publication boundary. Do not add a generic backend hierarchy or client manager.
- Shared row mapping uses `columns` as **model field name → source key**. Driver wrappers
  normalize JSON, enum and reserved extra-field representations before invoking it.
- Factory-created connections are owned; injected connections are borrowed. Closing
  a store/adapter must be idempotent and must not break another plane borrowing the driver.
- Keep structured commit receipts unchanged. Publish sequence is stored in the commit
  document and tied to the ontology generation, not added to `CommitReceipt`.
- SDK load job IDs and publication IDs must remain stable through retry. Never retry
  a stale update with freshly generated identity after an uncertain success.
- Do not add methods to existing required ABCs for batching. Existing third-party
  implementations must still instantiate; use separate optional protocols from M2.
- A current-state view is not a historical snapshot. Pinned reads must use log/batch
  queries constrained to the captured generation, including on cache hydration.
- Tests must preserve the framework-free boundary and existing module ceilings. New
  settings imports must not eagerly import wiki project machinery; resolve settings lazily.
- New importable test directories may require package markers only if repository pytest
  import behavior demands them; declare any such file in a spec revision before adding it.

### Known Risks / Gotchas

| Risk | Required mitigation |
|---|---|
| Fixed asyncdb source is merged but unpublished: 2.16.5 does not contain merge `d0eb3173` | Cut an asyncdb release newer than 2.16.5, verify it contains the merge, pin it before Wave 1 implementation starts |
| Logical bulk writes span load jobs | Invisible staged batches plus one guarded publication; exercise failure at every boundary |
| Multiple workers or ambiguous remote completion | Optimistic publication with bounded rebuild (§2); rebuild only a batch proven unpublished; never treat an in-process lock or cancellation as distributed exclusion |
| Sustained contention on one tenant exhausts attempts or multiplies load-job cost | Bounded attempts with jittered backoff; surface `PublicationConflict`; document that each rebuild repeats its load jobs; record conflict counts in live evidence |
| BigQuery's abort behavior for concurrent publication transactions is assumed, not yet observed | Live two-writer test must confirm the error is detected and mapped; if the provider behaves differently, stop and revise this spec rather than widening the retry |
| Temporal reads and embeddings keep every published row | No published row is compacted in v1; document storage growth and leave retention to a later decision |
| Lazy SDK results block event loop | Fetch Arrow or materialize entirely off-loop; include heartbeat/cancellation tests |
| BigQuery identifiers differ from the existing loose regex | Separate validators, full matches, parameterized values and per-tenant default dataset |
| SQL collection rewriting can touch literal text | Token/AST-aware substitution; test strings/comments and missing collection binds |
| Compaction removes audit preimages or pinned generations | Retain audit/history; only reclaim proven unreachable terminal batches in v1 |
| BigQuery transaction/index behavior cannot be modeled by simple fakes | Require isolated live tests; report provider SQL/quota findings without calling mocks live evidence |
| `BaseWikiStore` has additional meta/symbol/CAS methods beyond abstract methods | Implement the explicit §6 surface and run shared cases; do not rely on silent no-op defaults |
| Wiki namespace/source-manager factory signatures differ | Use `(cfg) -> dict` resolver and registry-shaped factory; additive `backend_options` only |
| PageIndex export races a writer | Use the existing tree lock and copy a stable complete generation; preserve scan-state bytes |
| Replacing a nonempty directory is not one portable atomic rename | Cold-worker-only overwrite, backup/recovery and no concurrent readers |
| Optional dependency installation changes default imports | Lazy imports plus existing import ceilings with extras absent |
| `interfaces/database.py` has a `table=` vs driver `table_id=` mismatch | New paths call driver `write(table_id=...)` directly; unrelated interface repair is outside this spec |
| Broad surface / existing live-feature overlap | Revalidate edit anchors at task creation; one owner per file, small extraction commits, no unrelated refactors |

### External Dependencies

| Package | Existing declaration / required change | Reason and gate |
|---|---|---|
| `asyncdb` | Core `>=2.16.2` at `packages/ai-parrot/pyproject.toml:137`; database extra at `:242` | M12 must set both BigQuery extras to `asyncdb[bigquery]>=` the **actual published fixed release**; no invented version |
| `google-cloud-bigquery` | `>=3.30.0`, core `pyproject.toml:248`, embeddings `pyproject.toml:74` | Existing SDK configuration/parameter types, lazy imports only |
| `google-cloud-bigquery-storage` | Not explicitly declared in repository TOML manifests | M12/R7: required by the accepted Arrow Storage Read path; pin a resolver-compatible lower bound from the fixed asyncdb release's supported dependencies |
| `db-dtypes` | Not explicitly declared in repository TOML manifests | M12/R7: preserves BigQuery conversion support for existing DataFrame paths; declare in both BigQuery extras, verify resolver compatibility |
| `pyarrow` | Core `>=25.0`, `packages/ai-parrot/pyproject.toml:190` | Reuse Arrow tables/load serialization; no second serialization dependency |
| `sqlglot` | Core `>=30.1,<31`, `packages/ai-parrot/pyproject.toml:192` | Reuse installed parser; closed policy is feature-specific |
| `duckdb` | Existing optional `>=1.0`, `packages/ai-parrot/pyproject.toml:270` | Existing DuckDBEngine; no default dependency promotion |

Do not install new dependencies during spec authoring. During M12, resolve the intersection
of asyncdb's `google-cloud-storage>=2.17.0` and navigator-api's `<=3.1.0` constraint.
Store the successful lock/extra resolution evidence; a conflict is a release blocker,
not permission to loosen an unrelated package constraint silently.

### Known Shortcuts

Implementation comments must carry the corresponding `# shortcut:` text.

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M8 | Candidate-local lexical reranking (selected in §8) | Statistics over at most 200 `SEARCH` candidates, not corpus-global BM25 | Measured relevance requires global corpus statistics |
| M5 | Compaction reclaims unpublished garbage only | Published superseded rows accumulate without bound | Measured storage cost justifies a retention policy compatible with history and revert |
| M8/M11 | Exact vector fallback below usable index size | Higher scan cost, bounded by configured billing cap | Real datasets justify index-backed retrieval |
| M9 | Whole-generation Arrow snapshots | 256 MiB cache bound; oversized planes use remote fixed queries | Measured reload cost justifies incremental snapshots |
| M10 | Cold-worker overwrite with recoverable two-rename replacement | No live readers/writers during install | Live tree replacement becomes a separate requirement |

## Decisions

Targets identify the existing integration contracts; new implementation paths are
declared in §6 rather than pretending they already exist in the structural index.

```yaml
schema_version: 1
document_id: bigquery-graph-db
entries:
  - id: optional-asyncdb-backend
    statement: BigQuery is opt-in behind lazy factories and the repaired asyncdb driver while existing default backends remain unchanged.
    relation: constrains
    about: [knowledge-graphindex, knowledge-wiki]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py, file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py, file:packages/ai-parrot/src/parrot/knowledge/wiki/store.py, file:packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py]
    contradicts: []
    supersedes: []
    rationale: Carries the four resolved proposal decisions and the existing ADR-0010 amendment.
    rejected_alternatives: [A second SDK client stack, Replacing the default backends]
  - id: atomic-published-generations
    statement: BigQuery graph mutations and their commit records become visible together only after a complete batch is published.
    relation: requires
    about: [knowledge-graphindex, knowledge-wiki]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py, file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py, file:packages/ai-parrot/src/parrot/knowledge/wiki/store.py]
    contradicts: []
    supersedes: []
    rationale: Batch I/O alone cannot satisfy atomic persistence and CAS contracts.
    rejected_alternatives: [Publishing the commit before its mutations, Treating cancellation as remote rollback]
  - id: optimistic-concurrent-writers
    statement: Several workers may write one BigQuery tenant; a publication conflict rebuilds the whole operation from fresh reads within a bounded number of attempts.
    relation: requires
    about: [knowledge-graphindex, knowledge-wiki]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py, file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py, file:packages/ai-parrot/src/parrot/knowledge/wiki/store.py]
    contradicts: []
    supersedes: []
    rationale: Owner decision of 2026-12-12; a single-writer rule would move correctness into deployment configuration.
    rejected_alternatives: [One writer per tenant enforced by deployment, Replaying stale preimages after a conflict]
  - id: bigquery-graphindex-full-capabilities
    statement: The BigQuery GraphIndex backend implements incremental, source-coherence, temporal, embeddings and hybrid capabilities besides the base contract.
    relation: requires
    about: [knowledge-graphindex]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py, file:packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py]
    contradicts: []
    supersedes: []
    rationale: Owner decision of 2026-12-12 restoring the original brainstorm scope.
    rejected_alternatives: [Base contract only, Base plus embeddings and hybrid]
  - id: pageindex-cold-archive
    statement: PageIndex integration exports and hydrates complete local trees without changing existing store contracts.
    relation: constrains
    about: [knowledge-pageindex]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/pageindex/store.py, file:packages/ai-parrot/src/parrot/knowledge/pageindex/locks.py]
    contradicts: []
    supersedes: []
    rationale: The proposal explicitly chose export/hydrate instead of a new storage registry.
    rejected_alternatives: [Rewiring PageIndex constructors, Live directory replacement]
```

## Consequences

<!-- decision-audit: input_digest=sha256:d7b965b44531a47bb46763aaa6170c14cf6cad1153fbd2202491cffa00479082 evaluation_digest=sha256:5025cca4da9ff6b1fdb5f82428498531f32500770be5154a68abab344ef38487 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:bigquery-graph-db#atomic-published-generations@1, adr:spec:bigquery-graph-db#optimistic-concurrent-writers@1; scope: file:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py, file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py, file:packages/ai-parrot/src/parrot/knowledge/wiki/store.py; message: adr:spec:bigquery-graph-db#atomic-published-generations and adr:spec:bigquery-graph-db#optimistic-concurrent-writers share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: asyncdb, bigquery, duckdb, graph-backend, knowledge-plane, ontology, refactor
- Targets resolved: 7/7
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 7,
    "targets_total": 7,
    "unmapped_tags": [
      "asyncdb",
      "bigquery",
      "duckdb",
      "graph-backend",
      "knowledge-plane",
      "ontology",
      "refactor"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:5025cca4da9ff6b1fdb5f82428498531f32500770be5154a68abab344ef38487",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:f46911aa1f03eb66ba44c934e6fd645323650dc7b9fae5b4eea20392ce1acae7",
      "kind": "possible-supersession",
      "message": "adr:spec:bigquery-graph-db#atomic-published-generations and adr:spec:bigquery-graph-db#optimistic-concurrent-writers share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:bigquery-graph-db#atomic-published-generations",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:bigquery-graph-db#optimistic-concurrent-writers",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py",
        "file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py",
        "file:packages/ai-parrot/src/parrot/knowledge/wiki/store.py"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:d7b965b44531a47bb46763aaa6170c14cf6cad1153fbd2202491cffa00479082",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:90536ed3b4172f815dac385740f84cd03cbbc41cc50f1860b3f6319cc307c63e",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

### Resolved (carried verbatim from proposal)

- [x] **How does the proposal stand against ADR-0010?** — *Resolved*: Optional GCP backend. *Resolves claims*: C1
- [x] **Which BigQuery client stack does the backend build on?** — *Resolved*: Fix asyncdb driver. *Resolves claims*: C5, C6
- [x] **What is the PageIndex plane in this feature?** — *Resolved*: Export/hydrate only. *Resolves claims*: C8
- [x] **Where does the shared-layer refactor land?** — *Resolved*: Wave 0 of this feature. *Resolves claims*: C3, C13

The brainstorm's shared-U1 question is resolved by the revised proposal to separate
per-plane tables. ADR-0010 already contains the optional GCP amendment; this spec must
not create a second amendment. Upstream asyncdb PR #1531 is merged; release/pin remains open.

### Design decisions — resolved by Jesus Lara, 2026-12-12

Each answer was selected by the owner in the resolution session; none was assumed.

- [x] **GraphIndex capabilities** — *Resolved*: all six protocols (base, incremental,
  temporal, embeddings, hybrid, source coherence). Reflected in §2 persistence layout,
  M5 tables, M7 skeleton, the registry capability tuple and AC6.
- [x] **Writer concurrency** — *Resolved*: supported concurrent workers with optimistic
  publication and bounded conflict handling (`max_publish_attempts`, default 5). A
  conflict rebuilds the operation from fresh reads; stale preimages are never replayed.
  Provisioning is idempotent and race-safe instead of requiring exclusive ownership.
  Reflected in §2, M2 (`AtomicConflict`), M5, M6, M8 and AC13.
- [x] **Dataset prefix/location** — *Resolved*: `parrot_` plus the full tenant SHA-256,
  location `US`, billing cap 1 GiB per query, all configurable. `BIGQUERY_DATASET` is
  not reused. Reflected in §2 and M5 defaults and setting names.
- [x] **Compaction policy** — *Resolved*: explicit `compact()` only; no threshold or
  background trigger. Because temporal reads were also selected, v1 reclaims unpublished
  garbage only and keeps every published row.
- [x] **Live-test lifecycle** — *Resolved*: accepted as proposed — per-run
  `parrot_test_<uuid>` datasets in an explicit test project, dropped in teardown, with a
  24-hour default table expiration as a backstop. Reflected in §4.
- [x] **Existing vector-store transition** — *Resolved*: switch to bulk loads
  unconditionally; no `legacy_streaming` flag. Reflected in M11.
- [x] **Cache default** — *Resolved*: `auto` (DuckDB if installed, otherwise `none`;
  explicit `duckdb` without the extra raises `ImportError`; no fallback after run-time
  errors). Reflected in M5, M9 and AC8.
- [x] **Wiki attrs/ranking** — *Resolved*: `supports_attrs=True` with a native
  `wiki_page_attrs_log` table and attrs methods, plus `SEARCH` candidates ranked by
  candidate-local BM25. Reflected in §2, M8, §7 Known Shortcuts and AC7.

### External prerequisite — still open

- [ ] **asyncdb release — owner: asyncdb maintainer (Jesus Lara):** no published release
  contains merge `d0eb3173`. Verified 2026-12-12: 2.16.5 is the newest tag and PyPI
  release and does not contain it; `origin/master` still carries version 2.16.5. Cut a
  release newer than 2.16.5, confirm with `git tag --contains d0eb3173`, then set the
  lower bound in M12. This gates Wave 1 (M5–M12) and AC11. It does not gate Wave 0
  (M1–M4) or task decomposition.

## 9. Design Research Cross-Check

**Status: skipped.** The source brainstorm is `exploration` and the revised proposal
is `review`; neither is accepted, and no intake reached `rounds_complete`. The optional
independent-research prerequisite in `sdd-spec` §3b is therefore unmet. No independent
reviewer transcript or endorsement is claimed. Advisory expert consultation was not run.

Local verification confirmed the optional ADR amendment and upstream PR merge, corrected
the proposed Postgres `edge_key` reuse claim, checked resolver/manager call signatures,
and exposed the batch-versus-atomicity gap. Those findings are incorporated into §2–§8.

### Spec-authoring validation

Passed: flow metadata/taxonomy preservation, all four resolved proposal answers,
12-module/12-ladder coverage, 18 unique MODIFY anchors verified with `grep -Fxc`,
34 absent CREATE paths, 11 existing pytest contract operands, decision-block schema,
valid decision subsystem IDs, existing target paths, and `git diff --check`.
No implementation tests ran because this change contains only the specification.

The initial `wikitoolkit spec governing` call completed before §2 was drafted. The
required consequence **render and check did not complete**: bounded attempts timed out
(exit 124). The render diagnostic reached `TargetResolver.resolve` →
`SQLiteWikiStore.get_page` → `_read` context entry while opening the local wiki plane.
That was an operational audit failure of the draft run, not a passed conflict check.

**Rerun on 2026-12-12, after the §8 resolution: both commands completed with exit 0 and
audit status `pass`.** The rendered sections above are current. The single finding is
advisory (`possible-supersession`) between this spec's own `atomic-published-generations`
and `optimistic-concurrent-writers` entries, which share targets; they are complementary
— the second states how competing writers reach the atomic publication the first
requires — and neither supersedes the other. Rerun after any later edit to the Decisions block:

```bash
parrot sdd spec consequences sdd/specs/bigquery-graph-db.spec.md --render
parrot sdd spec consequences sdd/specs/bigquery-graph-db.spec.md
```

Local evidence: `artifacts/logs/FEAT-1016-spec-validation.json`,
`FEAT-1016-edit-sites.json`, `FEAT-1016-decision-schema.json`,
`FEAT-1016-consequences-render.log` and `FEAT-1016-consequences-check.log` in the same
logs directory. These logs are local validation artifacts, not implementation results.

### Lean Review

| Check | Result |
|---|---|
| L1 coverage | 12 modules, exactly 12 ladder rows |
| L2 reuse evidence | Reuse anchors recorded in §6; no R2–R6 rows claim newly created files |
| L3 new-code proof | N1–N12 record searches and why partial reuse does not cover the remaining work |
| L4 files | Every CREATE site has an R7 owner; modified shared sites have explicit owners |
| L5 dependencies | Existing manifest anchors recorded; absent explicit Storage Read/db-dtypes declarations owned by M12 |
| L6 traceability | All new interfaces serve named goals/ACs in the ladder |
| L7 speculation | No client kernel/cache ABC/PageIndex registry; the five optional protocols are owner-selected scope (§8), each tied to AC6 |
| L8 never cut | Identifier/SQL/path validation, tenant isolation, atomicity, ownership and errors remain explicit |
| L9 tests | Every logic-bearing R7 module has behavior tests; reused engine/driver implementations are not duplicated |
| L10 fidelity | Four resolved decisions preserved; all eight proposal questions answered by the owner and reflected in the skeletons |

The table above was produced for the draft. After the §8 resolution (2026-12-12) rows
L7 and L10 were updated by hand and the M2/M5/M7/M8 estimates revised; the lean review
was **not** run again as a whole. The three larger selections (six protocols, concurrent
writers, attrs with ranking) add about 675 estimated lines over the draft.

## 10. Documentation

| Page | Required contents |
|---|---|
| `wiki/knowledge/bigquery-backend.md` | Supported registries/contracts; programmatic factory and namespace examples; extras/ADC; tenant/namespace mapping; selected capabilities; source-manager options; query safety; cache modes; compatibility and default-backend preservation |
| `wiki/knowledge/bigquery-operations.md` | Dataset locations, IAM and billing caps; bulk load/publication model; selected writer policy; retries and ambiguous completion; compaction/history retention; cache limits; live-test cleanup; index status; PageIndex export/hydrate and crash recovery |

Document the configuration names and defaults fixed in M5, the five GraphIndex
capabilities, the concurrent-writer model (attempt bound, what a caller sees when it is
exhausted, the cost of a rebuild), explicit-only compaction and the resulting storage
growth, and the candidate-local ranking limit. Include examples
for ADC/workload identity and explicit key-file configuration without credential content.
Explain that cold PageIndex hydration is not a remotely queried PageIndex backend and
that arbitrary dynamic BigQuery SQL is neither transpiled nor cached. Use the existing
technical-wiki validation for the declared pages during implementation closeout.

## Worktree Strategy

**Isolation: per-spec.** Create one feature worktree from `origin/dev` after this spec
is approved; the SDD engine may create task sub-worktrees inside it. Current spec
authoring stays on `dev`, per the invoked skill. The existing asyncdb worktree belongs
to the upstream prerequisite, not this implementation.

Module dependencies reflect actual imports/calls:

- M2 → M1: document persistence imports shared graph helpers.
- M5 → M3: shared identifier/JSON policy where applicable.
- M6 → M2/M3/M5: optional store seams, validation/helpers and publication functions.
- M7 → M1/M2/M5/M6: factory constructs settings, store and shared persistence adapter;
  the capability methods import M1's result models.
- M8 → M3/M5: validation and publication; optional cache wiring also imports M9.
- M9 → M5: settings and generation reads; it does not import the adapters.
- M10 → M5: archive schema/publication and settings.
- M11 → M5: reuse framework-free naming/settings for the existing vector adapter.
- M12 consumes accepted operational contracts/release evidence; docs may proceed as
  their interfaces stabilize. M4 depends on existing contracts, not concrete new adapters.

M1/M3/M4 may proceed independently after approval. Wave 1 adapter tasks additionally
require the published fixed asyncdb version. Do not manufacture a dependency chain
between unrelated module files merely to express Wave 0 priority.

Shared-file ownership: M2 owns the optional protocol edits in `ontology/contracts.py`;
M6 owns its registry addition, so their edits serialize. M6/M8 own their new adapters;
M9 cache integration edits serialize with those owners. M7 alone owns graph registry
and built-in-name tests; M8 owns wiki/source registries and source-manager options.
M4 owns shared conformance cases; adapter tasks consume them. M12 alone owns both
manifests and `uv.lock`.

Exclusive resources: lockfile regeneration and live dataset provisioning/cleanup use
`parallel: false` tasks. Never modify the shared editable environment from a worktree.
Each live run has a unique test dataset; no production dataset or shared schema migration
is implicit. Recheck concurrent feature edits before task creation; the inspected
FEAT-824 work is complete and no unverified cross-feature merge dependency is imposed.
