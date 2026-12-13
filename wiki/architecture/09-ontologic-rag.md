---
title: "9. Ontologic RAG — graph first retrieval, intent routing & multi tenant knowledge"
---

# 9. Ontologic RAG — graph-first retrieval, intent routing & multi-tenant knowledge

> Part of the [Exposure, Interoperability & Hardening](README.md) set.
> Previous: [AgentsFlow](08-agentsflow-dag.md)
>
> Ontologic RAG solves a class of problems that pure vector search cannot:
> structural reasoning over typed relationships.  "Who reports to Jesús?"
> requires traversing an org-chart, not ranking cosine-similar paragraphs.
> This chapter covers the full stack — from YAML ontology definitions
> through graph traversal, entity extraction, authorization, tool dispatch,
> store routing, and the degradation chain that falls back gracefully when
> the graph is unavailable.
>
> Feature lineage: FEAT-053 (foundation), FEAT-070 (intent router),
> FEAT-071 (advisor example), FEAT-111 (store router), FEAT-158 (entity
> extraction & tool dispatch), FEAT-159 (topic-authority curation &
> degradation chain).

## 9.1 High-level architecture

```mermaid
graph TB
    subgraph Input["User query"]
        Q["Natural-language question"]
    end

    subgraph Router["Intent Router — mixins/intent_router.py:118"]
        direction TB
        FP["Fast path<br/>keyword scan ~0 ms"]
        LP["LLM path<br/>structured output ~200-800 ms"]
    end

    subgraph Strategies["Routing strategies"]
        direction LR
        GPI["GRAPH_PAGEINDEX"]
        VS["VECTOR_SEARCH"]
        DS["DATASET"]
        TC["TOOL_CALL"]
        FL["FREE_LLM"]
        MH["MULTI_HOP"]
    end

    subgraph Ontology["Ontology pipeline — knowledge/ontology/"]
        direction TB
        IR["OntologyIntentResolver<br/>intent.py:48"]
        ER["EntityResolver<br/>entity_resolver.py:93"]
        AZ["AuthorizationChecker<br/>authorization.py:43"]
        GS["ArangoOntologyGraphStore<br/>graph_store.py:56"]
        TD["ToolCallDispatcher<br/>tool_dispatcher.py:247"]
    end

    subgraph Stores["Vector stores — stores/"]
        direction LR
        PG["PgVectorStore<br/>postgres.py"]
        AR["ArangoDBStore<br/>arango.py"]
        FA["FAISSStore<br/>faiss_store.py"]
        MV["MilvusStore<br/>milvus.py"]
    end

    subgraph StoreRoute["Store Router — registry/routing/store_router.py:43"]
        SR["StoreRouter<br/>rules → margin → LLM → fallback"]
    end

    subgraph Cache["Caching"]
        RC["OntologyCache<br/>cache.py:38<br/>Redis"]
        LRU["LRU in-memory<br/>(store decisions)"]
    end

    subgraph Tenant["Multi-tenancy"]
        TM["TenantOntologyManager<br/>tenant.py:29"]
        Merger["OntologyMerger<br/>merger.py:26"]
        Parser["OntologyParser<br/>parser.py:19"]
    end

    subgraph External["External systems"]
        ArangoDB["ArangoDB<br/>(per-tenant DB)"]
        PgDB["PostgreSQL<br/>(per-tenant schema)"]
        Redis["Redis"]
        Tools["Jira · Odoo · …"]
    end

    Q --> Router
    FP --> Strategies
    LP --> Strategies

    GPI --> Ontology
    VS  --> StoreRoute
    DS  --> Stores
    TC  --> TD

    IR --> ER
    ER --> AZ
    AZ --> GS
    GS --> TD

    SR --> Stores

    GS  --> ArangoDB
    PG  --> PgDB
    RC  --> Redis
    TD  --> Tools

    TM --> Merger
    Merger --> Parser

    classDef router  fill:#e3f2fd,stroke:#1976d2;
    classDef onto    fill:#ede7f6,stroke:#5e35b1;
    classDef store   fill:#fff3e0,stroke:#ef6c00;
    classDef cache   fill:#e8f5e9,stroke:#2e7d32;
    classDef tenant  fill:#fce4ec,stroke:#c2185b;
    classDef ext     fill:#f5f5f5,stroke:#616161;
    class FP,LP router;
    class IR,ER,AZ,GS,TD onto;
    class PG,AR,FA,MV,SR store;
    class RC,LRU cache;
    class TM,Merger,Parser tenant;
    class ArangoDB,PgDB,Redis,Tools ext;
```

## 9.2 Module map

```
packages/ai-parrot/src/parrot/
├── knowledge/
│   └── ontology/
│       ├── schema.py                    Pydantic models (all features)
│       ├── parser.py                    YAML loader + validation
│       ├── merger.py                    Multi-layer composition engine
│       ├── graph_store.py               ArangoDB tenant-isolated wrapper
│       ├── intent.py                    Dual-path intent resolver (soft-deprecated)
│       ├── entity_resolver.py           Named entity extraction [FEAT-158]
│       ├── authorization.py             Declarative auth rules [FEAT-158]
│       ├── tool_dispatcher.py           Jinja2 tool invocation [FEAT-158]
│       ├── discovery.py                 Relation discovery (exact/fuzzy/AI/composite)
│       ├── mixin.py                     OntologyRAGMixin orchestration
│       ├── tenant.py                    TenantOntologyManager
│       ├── cache.py                     Redis result cache
│       ├── validators.py                AQL safety enforcement
│       ├── refresh.py                   CRON delta-sync pipeline
│       ├── concept_embedding.py         Hash-based concept embedding sync
│       ├── exceptions.py                Custom exceptions
│       ├── concept_catalog/             FEAT-159 concept lifecycle (PG-backed)
│       │   ├── models.py                ConceptRow, IsaEdgeRow, CascadeAlert
│       │   ├── service.py               ConceptCatalogService
│       │   ├── worker.py                Sync worker (PG → ArangoDB)
│       │   ├── reconcile.py             Reconciliation logic
│       │   ├── seed.py                  Seeding utility
│       │   └── http.py                  REST endpoints
│       ├── schema_overlay/              FEAT-159 runtime schema customisation
│       │   ├── models.py                SchemaOverlayRow, DryRunReport
│       │   ├── validator.py             Dry-run gate
│       │   ├── service.py               SchemaOverlayService
│       │   ├── worker.py                Sync worker (cache invalidation)
│       │   └── http.py                  REST endpoints
│       └── defaults/
│           ├── base.ontology.yaml       Shipped base ontology
│           └── domains/
│               └── field_services.ontology.yaml
│
├── bots/mixins/
│   └── intent_router.py                IntentRouterMixin (pre-RAG routing)
│
├── registry/routing/
│   ├── store_router.py                  StoreRouter (per-query store selection)
│   └── ontology_signal.py              OntologyPreAnnotator adapter
│
└── stores/
    ├── abstract.py                      AbstractStore interface
    ├── postgres.py                      PgVectorStore (pgvector)
    ├── arango.py                        ArangoDBStore (graph + vector)
    ├── faiss_store.py                   FAISSStore (in-memory)
    ├── milvus.py                        MilvusStore (distributed)
    └── kb/
        ├── abstract.py                  AbstractKnowledgeBase
        └── store.py                     KnowledgeBaseStore (FAISS-backed)
```

## 9.3 Ontology definition — YAML schema & multi-layer merge

An ontology in AI-Parrot is a declarative YAML document that describes
**entities** (vertex collections), **relations** (edge collections), and
**traversal patterns** (predefined AQL queries).  The schema is validated
by Pydantic v2 models in `schema.py`.

### Core models

| Model | schema.py line | Purpose |
|-------|---------------|---------|
| `PropertyDef` | 18 | Property with type, required, unique, default, enum |
| `EntityDef` | 40 | Vertex: collection, source, key_field, properties, vectorize, extend |
| `RelationDef` | 116 | Edge: from/to entities, edge_collection, discovery config |
| `DiscoveryRule` | 82 | Rule for inferring edges (source_field, target_field, match_type) |
| `DiscoveryConfig` | 102 | Strategy + rules for relation discovery |
| `TraversalPattern` | 263 | Predefined AQL with trigger intents, post-action, entity extraction, auth |
| `OntologyDefinition` | 300 | Single YAML layer (name, version, entities, relations, patterns) |
| `MergedOntology` | 330 | Runtime composition result with helper methods |

### Multi-layer composition

Ontologies compose in a strict chain: **base → domain → client**.
`OntologyMerger` (`merger.py:26`) enforces these rules:

| Layer element | Merge behaviour |
|---------------|-----------------|
| Entity with `extend: true` | Properties concatenated, `vectorize` unioned, `source` overridden, `collection`/`key_field` immutable |
| Entity without `extend` | New → added; duplicate name → error |
| Relation | Same name → endpoints immutable, discovery rules concatenated |
| Traversal pattern | Same name → `trigger_intents` deduped, `query_template` overridden |

```mermaid
graph LR
    B["base.ontology.yaml<br/>(shipped)"] --> M["OntologyMerger<br/>merger.py:26"]
    D["domain/*.ontology.yaml"] --> M
    C["client/*.ontology.yaml"] --> M
    OV["PG overlay<br/>(FEAT-159)"] --> M
    M --> MO["MergedOntology<br/>schema.py:330"]

    classDef yaml  fill:#e3f2fd,stroke:#1976d2;
    classDef merge fill:#ede7f6,stroke:#5e35b1;
    class B,D,C,OV yaml;
    class M,MO merge;
```

The parser (`parser.py:19`) loads YAML, validates against Pydantic with
`extra="forbid"`, and returns an `OntologyDefinition`.  A default base
ontology ships at `defaults/base.ontology.yaml` with `Employee`,
`Department`, and `Role` entities plus `reports_to` and `belongs_to`
relations.

FEAT-159 extends the merge with **PG overlays**: the
`ConceptCatalogService` and `SchemaOverlayService` store tenant-curated
entities and schema changes in PostgreSQL.  At resolution time
`TenantOntologyManager.resolve_with_overlay()` (`tenant.py:208`)
synthesises `OntologyDefinition` objects from the overlay rows and passes
them to `OntologyMerger.merge_with_overlay()` (`merger.py:142`), which
applies a framework-override guard to prevent overlays from mutating
framework-level entities.

## 9.4 Graph store — ArangoDB per-tenant isolation

`ArangoOntologyGraphStore` (`graph_store.py:56`) wraps `python-arango-async`
with tenant isolation: each tenant gets its own ArangoDB database. It implements the
`GraphDocumentStore` and `OntologyTraversalStore` ABCs (see `wiki/knowledge/graphindex/core-seams.md`);
the older free-form `execute_traversal(ctx, aql, bind_vars)` entry point was removed in favour
of typed traversal operations.

### Key operations

| Method | Line | Behaviour |
|--------|------|-----------|
| `initialize_tenant(ctx)` | 96 | Create DB, vertex/edge collections, persistent indexes, named graph |
| `is_reachable(ctx, ...)` | 336 | Typed reachability check between two documents |
| `get_document_by_id(ctx, doc_id)` | 377 | Fetch one document by id |
| `find_by_field(ctx, ...)` | 390 | Equality lookup on a field |
| `search_by_name(ctx, ...)` | 423 | Name search |
| `execute_pattern(ctx, ...)` | 458 | Run a resolved traversal pattern |
| `execute_query(ctx, query: DynamicQuery)` | 488 | Run a `DynamicQuery` (GraphDocumentStore) |
| `_execute_aql(...)` | 276 | Private AQL runner; read-only validation applies (see §9.9) |
| `upsert_nodes(ctx, collection, nodes, key_field)` | 507 | Batch upsert with `_active` flag |
| `create_edges(ctx, edge_collection, edges)` | 607 | Create edges with dedup by `(_from, _to)` |
| `soft_delete_nodes(ctx, collection, keys)` | 713 | Mark nodes `_active: false` |

All AQL is read-only validated before execution (see §9.9).  The
`TenantContext` model (`schema.py:406`) carries `tenant_id`, `arango_db`,
`pgvector_schema`, and the merged ontology, ensuring every operation is
scoped to the correct tenant.

```mermaid
graph TB
    subgraph PerTenant["Per-tenant ArangoDB database"]
        V1["employees<br/>(vertex)"]
        V2["departments<br/>(vertex)"]
        V3["roles<br/>(vertex)"]
        E1["reports_to<br/>(edge)"]
        E2["belongs_to_dept<br/>(edge)"]
        NG["Named graph<br/>(connects all)"]
    end

    GS["ArangoOntologyGraphStore<br/>graph_store.py:56"] --> PerTenant

    classDef gs   fill:#ede7f6,stroke:#5e35b1;
    classDef data fill:#e8f5e9,stroke:#2e7d32;
    class GS gs;
    class V1,V2,V3,E1,E2,NG data;
```

## 9.5 Intent Router — pre-RAG strategy selection

[`IntentRouterMixin`](ref:parrot.bots.mixins.intent_router) (`intent_router.py:130`) routes `ask()` / `ask_stream()`
through `AbstractBot._resolve_routed_context`, once per turn, after the input guardrail and with the caller's
identity bound. A HITL decision returns the clarifying question without an LLM call; otherwise the routed context
replaces vector retrieval. The outcome travels as a [`RoutedContext`](ref:parrot.registry.capabilities.models).
`conversation()` keeps its own override, and `invoke()` never routes.
It decides **which retrieval backend** should handle the query.
It supports eight strategies via `RoutingType`:

| Strategy | Description | Handler |
|----------|-------------|---------|
| `GRAPH_PAGEINDEX` | Ontology graph + PageIndex traversal | `_run_graph_pageindex()` :626 |
| `VECTOR_SEARCH` | Embedding similarity (enhanced by StoreRouter) | `_run_vector_search()` :852 |
| `DATASET` | SQL / structured query | `_run_dataset_query()` :824 |
| `TOOL_CALL` | Direct tool invocation | `_run_tool_call()` :894 |
| `FREE_LLM` | Unconstrained generation | `_run_free_llm()` :935 |
| `MULTI_HOP` | Concurrent graph + vector | `_run_multi_hop()` :954 |
| `HITL` | Human-in-the-loop escalation | `_build_hitl_question()` :1009 |
| `FALLBACK` | Enriched fallback prompt | `_build_fallback_prompt()` :978 |

### Routing flow

```mermaid
flowchart TB
    Q["User query"] --> DISC["_discover_strategies()<br/>auto-detect available backends"]
    DISC --> FP{"Fast path<br/>keyword scan<br/>_fast_path() :332"}
    FP -- match --> EXEC
    FP -- no match --> LLM["LLM path<br/>_llm_route() :373<br/>structured IntentDecision"]
    LLM --> EXEC["_execute_with_cascade()<br/>:489"]
    EXEC --> P["Primary strategy"]
    P -- success --> RES["RoutingDecision +<br/>RoutingTrace"]
    P -- fail --> C{"Cascades<br/>remaining?<br/>(max 3)"}
    C -- yes --> EXEC
    C -- no --> FB["Fallback /<br/>HITL"]

    classDef fast fill:#e8f5e9,stroke:#2e7d32;
    classDef llm  fill:#e3f2fd,stroke:#1976d2;
    class FP fast;
    class LLM llm;
```

**Configuration** (`IntentRouterConfig`):
- `confidence_threshold: 0.7` — minimum for primary strategy
- `hitl_threshold: 0.3` — below this, escalate to human
- `strategy_timeout_s: 30.0` — per-strategy timeout
- `exhaustive_mode: false` — run all strategies concurrently
- `max_cascades: 3` — cascade attempts before fallback
- `custom_keywords: {}` — per-agent YAML overrides

When the chosen strategy is `GRAPH_PAGEINDEX`, the router calls
`OntologyRAGMixin.ontology_process()` and formats the returned
`ContextEnvelope` for the LLM.  The mixin exposes a
`_get_permission_context()` hook (FEAT-158) so subclasses can surface
session data (user_id, channel, roles) into the pipeline.

## 9.6 Ontology RAG pipeline — the full traversal path

`OntologyRAGMixin` (`mixin.py:79`) orchestrates the complete ontology
pipeline.  Its entry point, `ontology_process()` (`mixin.py:159`),
returns a `ContextEnvelope` — a state machine wrapping the enriched
context with error states.

### Pipeline stages

```mermaid
sequenceDiagram
    autonumber
    participant Bot as IntentRouterMixin
    participant Mix as OntologyRAGMixin<br/>mixin.py:79
    participant TM as TenantOntologyManager<br/>tenant.py:29
    participant IR as OntologyIntentResolver<br/>intent.py:48
    participant ER as EntityResolver<br/>entity_resolver.py:93
    participant AZ as AuthorizationChecker<br/>authorization.py:43
    participant Cache as OntologyCache<br/>cache.py:38
    participant GS as ArangoOntologyGraphStore<br/>graph_store.py:56
    participant TD as ToolCallDispatcher<br/>tool_dispatcher.py:247

    Bot->>Mix: ontology_process(query, user_context, tenant_id)
    Mix->>TM: resolve_with_overlay(tenant_id, domain)
    TM-->>Mix: TenantContext

    Mix->>IR: resolve(query, user_context)
    IR-->>Mix: ResolvedIntent (pattern, params, post_action)

    Mix->>ER: extract_and_resolve(pattern, query, user_context, tenant_id)
    alt ambiguous
        ER-->>Mix: EntityAmbiguityError
        Mix-->>Bot: ContextEnvelope(state="ambiguous")
    else not found (required)
        ER-->>Mix: EntityNotFoundError
        Mix-->>Bot: ContextEnvelope(state="entity_not_found")
    else resolved
        ER-->>Mix: resolved_entities

        Mix->>AZ: check(spec, user_context, resolved_entities, tenant_id)
        alt denied
            AZ-->>Mix: (allowed=false, reason)
            Mix-->>Bot: ContextEnvelope(state="denied")
        else allowed
            AZ-->>Mix: (allowed=true)

            Mix->>Cache: get(key)
            alt cache hit
                Cache-->>Mix: cached EnrichedContext
                Mix-->>Bot: ContextEnvelope(state="ok")
            else cache miss
                Mix->>GS: execute_pattern(ctx, ...) / execute_query(ctx, query)
                GS-->>Mix: graph_result

                alt post_action = tool_call
                    Mix->>TD: dispatch(spec, graph_result, user_context)
                    TD-->>Mix: tool_result
                else post_action = vector_search
                    Mix->>Mix: _do_vector_search(graph_result)
                end

                Mix->>Cache: set(key, context, ttl)
                Mix-->>Bot: ContextEnvelope(state="ok")
            end
        end
    end
```

### ContextEnvelope states

| State | Meaning | Key fields |
|-------|---------|------------|
| `ok` | Success | `context` (EnrichedContext), optional `tool_result` |
| `ambiguous` | Multiple entity candidates | `clarification` (rule, mention, candidates) |
| `entity_not_found` | Required entity missing | `clarification` (rule, mention) |
| `denied` | Authorization failed | `denial_reason` |
| `auth_required` | Credentials needed | `auth_prompt` (provider, auth_url, scopes) |
| `render_error` | Jinja2 template failure | `error` |
| `tool_failed` | Tool execution failed | `error` |
| `disabled` | Feature globally off | — |
| `not_configured` | Tenant has no ontology | — |

The `ContextEnvelope` model lives at `schema.py:502`; `EnrichedContext`
at `schema.py:459`.

## 9.7 Entity extraction & resolution (FEAT-158)

`EntityResolver` (`entity_resolver.py:93`) extracts named entities from
the user query and resolves them to ArangoDB node `_id` values.  Each
`TraversalPattern` declares its extraction rules via
`EntityExtractionRule` (`schema.py:144`).

### Resolution strategies

| Strategy | Line | Speed | Method |
|----------|------|-------|--------|
| `exact_id_match` | 343 | ~5-20 ms | Direct field lookup |
| `fuzzy_name_match` | 388 | ~50-200 ms | AQL `LIKE` + scoring |
| `ai_assisted` | 431 | ~500-2000 ms | Fuzzy shortlist → LLM ranking |
| `hybrid_concept_match` | 539 | ~200-1500 ms | Synonym → vector → LLM (3-stage cascade, FEAT-159) |

When multiple candidates match, the `ambiguity_strategy` on the rule
controls behaviour:

| Strategy | Effect |
|----------|--------|
| `ask_user` | Return `ContextEnvelope(state="ambiguous")` with candidates |
| `fail` | Raise `EntityAmbiguityError` |
| `pick_first` | Take highest-scoring candidate |
| `use_context` | Re-rank by user context (same department → manager chain) |
| `rerank_by_authority` | Rank by concept authority score |

The resolver supports **conjunction splitting** (`CONJUNCTION_RE` at
line 32): queries like "Product A vs Product B" or "A y B" are split
into separate resolution passes.

### Scope filtering

Each rule declares a `scope` (`same_tenant`, `same_department`,
`anywhere`) that translates to AQL filter clauses via
`_scope_filter()` (line 315), preventing cross-tenant data leaks.

## 9.8 Authorization (FEAT-158)

`AuthorizationChecker` (`authorization.py:43`) evaluates declarative
rules attached to traversal patterns via `AuthorizationSpec`
(`schema.py:214`).  Rules are **OR-combined** with **default-deny**.

| Rule type | Line | Check |
|-----------|------|-------|
| `always` | — | Unconditional allow |
| `target_is_self` | 180 | Requesting user == target entity |
| `target_in_management_chain` | 196 | AQL `OUTBOUND` traversal on `reports_to` (depth ≤ 10) |
| `has_role` | 273 | `required_role ∈ user_context["roles"]` |
| `same_department` | 293 | Department field match via `DOCUMENT` lookup |

If all rules deny, the envelope returns `state="denied"` with a
human-readable `denial_reason`.

## 9.9 AQL safety validation

`validate_aql()` (`validators.py:36`) is **mandatory** before every
graph query — including LLM-generated dynamic AQL.  It enforces:

| Check | Pattern | Effect |
|-------|---------|--------|
| No mutations | `INSERT`, `UPDATE`, `REMOVE`, `REPLACE`, `UPSERT` | Reject |
| No system collections | `_system`, `_graphs`, `_aqlfunctions` | Reject |
| No JavaScript | `APPLY`, `CALL`, `V8` | Reject |
| Depth limit | Traversal `N..M` where `M >` `ONTOLOGY_MAX_TRAVERSAL_DEPTH` | Reject |

The depth limit defaults to 4 (configurable via
`ONTOLOGY_MAX_TRAVERSAL_DEPTH` in `parrot.conf`).

## 9.10 Tool-call dispatch (FEAT-158)

`ToolCallDispatcher` (`tool_dispatcher.py:247`) converts graph results
into parameterised tool invocations.  Each `TraversalPattern` can
declare a `ToolCallSpec` (`schema.py:231`) specifying the toolkit,
method, credential mode, and Jinja2 parameter templates.

### Jinja2 safety filters

| Filter | Line | Purpose |
|--------|------|---------|
| `jql_quote` | 72 | Escape JQL string literals |
| `jira_accounts` | 94 | Render comma-separated Jira accountIds |
| `join_ids` | 123 | Join extracted key values |
| `map_attr` | 141 | Extract attribute from list of dicts |
| `json` | built-in | JSON serialisation |

The dispatcher renders parameters against a namespace containing
`graph` (traversal results), `ctx` (user context), and `extras`
(additional bindings).  It forwards `_permission_context` to the
toolkit's `_pre_execute` hook so that credential resolution (OAuth
token lookup by channel + user_id) happens transparently.

When credentials are unavailable, the toolkit raises
`AuthorizationRequired` which surfaces as
`ContextEnvelope(state="auth_required")` with the OAuth URL and scopes.

## 9.11 Store Router — adaptive store selection (FEAT-111)

`StoreRouter` (`store_router.py:43`) is a sub-layer beneath the
`VECTOR_SEARCH` strategy.  It selects the **optimal vector store** per
query from the registered pool (PgVector, FAISS, ArangoDB, Milvus).

### Decision pipeline

```mermaid
flowchart LR
    Q["Query"] --> LRU{"LRU cache<br/>hit?"}
    LRU -- hit --> EX["Execute<br/>top-N stores"]
    LRU -- miss --> ONT["OntologyPreAnnotator<br/>ontology_signal.py:30"]
    ONT --> RULES["Fast-path rules<br/>(defaults + YAML)"]
    RULES --> MARGIN{"Margin check<br/>top-1 − top-2<br/>vs threshold"}
    MARGIN -- clear winner --> EX
    MARGIN -- uncertain --> LLM["LLM ranking<br/>_llm_path() :251"]
    LLM --> FLOOR{"Confidence<br/>floor?"}
    FLOOR -- above --> EX
    FLOOR -- below --> FB["Fallback policy<br/>(FAN_OUT · FIRST_AVAILABLE ·<br/>EMPTY · RAISE)"]

    classDef fast fill:#e8f5e9,stroke:#2e7d32;
    classDef llm  fill:#e3f2fd,stroke:#1976d2;
    class RULES fast;
    class LLM llm;
```

**Configuration** (`StoreRouterConfig`):
- `margin_threshold: 0.15` — gap before LLM
- `confidence_floor: 0.2` — drop stores below
- `llm_timeout_s: 1.0`
- `top_n: 1` — stores to query
- `fallback_policy: FAN_OUT`
- `cache_size: 256` — LRU entries (0 = disabled)
- `enable_ontology_signal: true`

The `OntologyPreAnnotator` (`ontology_signal.py:30`) adapts the
soft-deprecated `OntologyIntentResolver` as a signal source for the
router, extracting entity/relation annotations that bias store scores.

## 9.12 Vector stores & knowledge bases

AI-Parrot abstracts vector storage behind `AbstractStore`
(`stores/abstract.py`).  All implementations share the same
`similarity_search()` signature with optional `metadata_filters`,
`search_strategy`, and `similarity_threshold`.

| Store | File | Backed by | Key differentiator |
|-------|------|-----------|--------------------|
| `PgVectorStore` | postgres.py | PostgreSQL + pgvector | BM25 + vector hybrid, MMR, per-tenant schema |
| `ArangoDBStore` | arango.py | ArangoDB | Graph context enrichment, hybrid search, full-text |
| `FAISSStore` | faiss_store.py | FAISS (in-memory) | Fast prototyping, S3 persistence, IVF/HNSW indexes |
| `MilvusStore` | milvus.py | Milvus | Distributed scale-out |

**Knowledge base layer** (`stores/kb/`):
- `AbstractKnowledgeBase` (`kb/abstract.py`) — query-activation
  protocol: `should_activate(query)` returns `(bool, confidence)`,
  `search(query, k)` returns results.
- `KnowledgeBaseStore` (`kb/store.py`) — FAISS-backed fact store with
  lazy embedding loading, tag-based re-ranking, and category/entity
  indexes.

## 9.13 Degradation chain (FEAT-159)

When graph data is unavailable or incomplete, `OntologyRAGMixin`
degrades gracefully through four levels.  This applies to the
`authoritative_doc_for_topic` pattern; all other patterns use a
simpler two-level fallback (graph → vector).

```mermaid
flowchart TB
    L1["Level 1 — Primary authority<br/>graph traversal<br/>source='graph:primary'"]
    L2["Level 2 — Secondary authority<br/>graph traversal<br/>source='graph:secondary'"]
    L3["Level 3 — Filtered vector search<br/>doc_type ∈ (policy, manual)<br/>source='vector:filtered'"]
    L4["Level 4 — Plain vector search<br/>no filter<br/>source='vector:plain'"]

    L1 -- "no results" --> L2
    L2 -- "no results" --> L3
    L3 -- "no results" --> L4

    classDef graph  fill:#ede7f6,stroke:#5e35b1;
    classDef vector fill:#fff3e0,stroke:#ef6c00;
    class L1,L2 graph;
    class L3,L4 vector;
```

The `FILTERED_VECTOR_DOC_TYPES` constant (`mixin.py:115`) controls
which `doc_type` values qualify for Level 3 (default:
`("policy", "manual")`).

## 9.14 Multi-tenant ontology

Every tenant gets full isolation at the data layer:

| Layer | Isolation | Pattern |
|-------|-----------|---------|
| ArangoDB | Database per tenant | `{tenant_id}_ontology` (configurable) |
| PostgreSQL | Schema per tenant | `{tenant_id}` (configurable) |
| Redis | Key prefix | `parrot:ontology:{tenant_id}:…` |
| Ontology YAML | Client overlay file | `clients/{tenant_id}.ontology.yaml` |

`TenantOntologyManager` (`tenant.py:29`) orchestrates resolution:

1. Build YAML chain: base → domain → client
2. Optionally load PG overlays (concept catalog + schema overlay)
3. Merge via `OntologyMerger`
4. Cache in-memory with explicit invalidation
5. Construct `TenantContext` with database names

Invalidation flows through Redis pub/sub
(`OntologyCache.subscribe_invalidation()` at `cache.py:177`): when the
`SchemaOverlaySyncWorker` approves a change it publishes on
`ontology:invalidate:{tenant_id}`, and all connected cache instances
flush their tenant state.

## 9.15 Relation discovery

`RelationDiscovery` (`discovery.py:52`) infers edges between entity
collections using four strategies:

| Strategy | Line | Complexity | Method |
|----------|------|------------|--------|
| `exact` | 181 | O(n+m) | Hash lookup on source/target fields |
| `fuzzy` | 228 | O(n×m) | RapidFuzz string matching (threshold ≥ 0.50) |
| `ai_assisted` | 321 | O(n×m/50) batches | Fuzzy shortlist → LLM resolution (batch_size=50) |
| `composite` | 382 | O(n×m) | Multi-field weighted scoring |

Ambiguous pairs (below confidence threshold) are written to a JSON
**review queue** (`_write_review_queue()` at line 487) for human
curation.  Edges carry a `_confidence` field and are deduped by
`(_from, _to)` keeping the highest confidence.

## 9.16 CRON refresh pipeline

`OntologyRefreshPipeline` (`refresh.py:61`) runs as a scheduled job,
performing delta-sync per entity:

1. **Extract** — pull fresh data from configured `ExtractDataSource`
   (CSV, JSON, SQL, API via `parrot_loaders.extractors`)
2. **Diff** — compare vs existing graph nodes (`_compute_diff()` at
   line 231, O(n+m) by key_field)
3. **Apply** — upsert changed nodes, soft-delete removed ones
4. **Rediscover** — re-run relation discovery for changed nodes
5. **Sync vectors** — update PgVector embeddings for changed
   vectorizable fields

After all entities, the pipeline invalidates the Redis cache and
tenant manager, then returns an aggregate `RefreshReport` with
timings and errors.

## 9.17 Caching strategy

Two cache tiers serve different scopes:

### Redis — pipeline results (`cache.py:38`)

| Aspect | Detail |
|--------|--------|
| Key format | `{prefix}:{tenant}:{user}:{pattern}[:e={k}={v}]` |
| Value | Serialised `ContextEnvelope` |
| TTL | `ONTOLOGY_CACHE_TTL` (default 86400 s) |
| Invalidation | Per-tenant scan via `invalidate_tenant()`, pub/sub channel |

The entity suffix (FEAT-158) prevents cache poisoning across users
querying the same pattern with different target entities.

### LRU — store routing decisions (FEAT-111)

| Aspect | Detail |
|--------|--------|
| Key | `(normalised_query_hash, store_fingerprint)` |
| Size | Configurable (default 256, 0 = disabled) |
| Eviction | LRU, no TTL (lifetime of bot instance) |

## 9.18 Concept embedding pipeline (FEAT-159)

`ConceptEmbeddingPipeline` (`concept_embedding.py:62`) keeps PgVector
in sync with ontology concepts using content-hash-based idempotency:

1. Compute SHA-256 hash of each concept (label + synonyms + description)
2. Load on-disk hash cache (`{ontology_dir}/.concept_hashes/{tenant}.json`)
3. Diff: identify added / updated / removed / unchanged
4. Embed changed concepts via `vector_store.add_documents()`
5. Delete removed concepts via `delete_documents_by_filter()`
6. Atomically write updated hash cache (tmpfile + rename)

Returns `ConceptSyncResult` (line 37) with counts and `duration_ms`.

## 9.19 End-to-end example

**Scenario**: Employee Alice asks *"¿En qué está trabajando el equipo de
Jesús?"* (What is Jesús's team working on?)

```
 1. IntentRouterMixin.conversation(query)
    ├─ Fast path: no keyword match
    └─ LLM path → RoutingType.GRAPH_PAGEINDEX

 2. _run_graph_pageindex(query, candidates)
    └─ ontology_process(query, user_context={user_id: "alice", …}, tenant_id)

 3. TenantOntologyManager.resolve_with_overlay(tenant_id)
    → TenantContext (arango_db, pgvector_schema, merged ontology)

 4. OntologyIntentResolver.resolve(query)
    → ResolvedIntent(pattern="team_work_in_progress", post_action="tool_call")

 5. EntityResolver.extract_and_resolve(pattern, query, user_context, tenant_id)
    ├─ Extract mention: "Jesús"
    ├─ fuzzy_name_match → Employee node employee/123
    └─ resolved_entities = {target_employee_id: "employee/123"}

 6. AuthorizationChecker.check(spec, user_context, resolved_entities, tenant_id)
    ├─ Rule: target_in_management_chain
    ├─ AQL: OUTBOUND traversal alice → reports_to → … → Jesús?
    └─ (allowed=true)

 7. OntologyCache.build_key(…) → "parrot:ontology:tenant1:alice:team_work_in_progress:e=target_employee_id=employee/123"
    → Cache MISS

 8. ArangoOntologyGraphStore.execute_pattern(ctx, …, {target_employee_id: "employee/123"})
    → [employee/456, employee/789] (Jesús's direct reports)

 9. ToolCallDispatcher.dispatch(spec, graph_result, user_context)
    ├─ Jinja2 render: jql="assignee IN (acc456, acc789)"
    ├─ JiraToolkit._pre_execute() reads _permission_context
    ├─ CredentialResolver.resolve(channel="slack", user_id="alice")
    └─ Returns: {issues: [IssueA, IssueB]}

10. ContextEnvelope(state="ok",
        context=EnrichedContext(source="graph:primary", graph_context=[…]),
        tool_result={in_progress_issues: [IssueA, IssueB]})
    → cached in Redis (TTL=86400s)

11. LLM generates: "Jesús's team is working on IssueA (bug fix)
    and IssueB (feature)."
```

## 9.20 Configuration reference

All settings live in `parrot.conf` (or environment variables):

| Variable | Default | Purpose |
|----------|---------|---------|
| `ONTOLOGY_DIR` | `"ontologies"` | Root directory for YAML files |
| `ONTOLOGY_BASE_FILE` | `"base.ontology.yaml"` | Base layer filename |
| `ONTOLOGY_DOMAINS_DIR` | `"domains"` | Domain overlays subdirectory |
| `ONTOLOGY_CLIENTS_DIR` | `"clients"` | Client overlays subdirectory |
| `ENABLE_ONTOLOGY_RAG` | `true` | Global enable/disable |
| `ONTOLOGY_DB_TEMPLATE` | `"{tenant}_ontology"` | ArangoDB database name pattern |
| `ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE` | `"{tenant}"` | PgVector schema pattern |
| `ONTOLOGY_CACHE_PREFIX` | `"parrot:ontology"` | Redis key prefix |
| `ONTOLOGY_CACHE_TTL` | `86400` | Cache TTL (seconds) |
| `ONTOLOGY_MAX_TRAVERSAL_DEPTH` | `4` | AQL depth limit |
| `ONTOLOGY_AQL_MODEL` | `"gpt-4-turbo"` | LLM for dynamic AQL generation |
| `ONTOLOGY_REVIEW_DIR` | — | Directory for entity review queue |

## 9.21 Feature dependency map

```mermaid
graph LR
    F053["FEAT-053<br/>Ontological Graph RAG<br/>(foundation)"]
    F070["FEAT-070<br/>Intent Router &<br/>Capability Registry"]
    F071["FEAT-071<br/>Advisor Example<br/>(Gorilla Sheds)"]
    F111["FEAT-111<br/>Store Router<br/>(adaptive RAG)"]
    F158["FEAT-158<br/>Entity Extraction &<br/>Tool Dispatch"]
    F159["FEAT-159<br/>Topic-Authority<br/>Curation"]

    F053 --> F071
    F053 --> F158
    F053 --> F111
    F070 --> F111
    F158 --> F159
    F070 --> F053

    classDef foundation fill:#ede7f6,stroke:#5e35b1;
    classDef routing    fill:#e3f2fd,stroke:#1976d2;
    classDef extension  fill:#fff3e0,stroke:#ef6c00;
    class F053 foundation;
    class F070,F111 routing;
    class F071,F158,F159 extension;
```

## 9.22 Pointers for reviewers

| Area | Start here |
|------|------------|
| Ontology schema & models | `knowledge/ontology/schema.py` — read top-down |
| Pipeline orchestration | `knowledge/ontology/mixin.py:159` (`ontology_process`) |
| Intent routing | `bots/mixins/intent_router.py:200` (`_route`) |
| Entity resolution | `knowledge/ontology/entity_resolver.py:135` (`extract_and_resolve`) |
| Authorization | `knowledge/ontology/authorization.py:62` (`check`) |
| Tool dispatch | `knowledge/ontology/tool_dispatcher.py:280` (`dispatch`) |
| Graph operations | `knowledge/ontology/graph_store.py:458` (`execute_pattern`), `:488` (`execute_query`) |
| Store routing | `registry/routing/store_router.py:79` (`route`) |
| Multi-tenancy | `knowledge/ontology/tenant.py:92` (`resolve`) |
| Curation overlays | `knowledge/ontology/concept_catalog/service.py`, `schema_overlay/service.py` |
| CRON refresh | `knowledge/ontology/refresh.py:94` (`run`) |
| AQL safety | `knowledge/ontology/validators.py:36` (`validate_aql`) |
| Tests | `tests/knowledge/ontology/` (unit), `tests/integration/rag/` (integration) |
