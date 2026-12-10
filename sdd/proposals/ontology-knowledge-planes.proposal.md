---
id: FEAT-1008
title: Reuse research for ontology knowledge planes — what the codebase already provides
slug: ontology-knowledge-planes
type: feature
mode: enrichment
status: review
source:
  kind: file
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-10
  summary_oneline: Reuse research over the FEAT-1008 spec (ontology-knowledge-planes)
overall_confidence: medium
base_branch: dev
projects: [ai-parrot]
tags: [ontology, knowledge-planes, federation, reuse, wiki]
research_state: sdd/state/FEAT-1008/
created: 2026-12-10
updated: 2026-12-10
---

# FEAT-1008 — Reuse research for ontology knowledge planes

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `file: sdd/specs/ontology-knowledge-planes.spec.md`
> **Audit**: [`sdd/state/FEAT-1008/`](../state/FEAT-1008/)

This proposal does not replace the spec. It reviews the draft spec of FEAT-1008 against the codebase
and lists what to reuse, what to extend, what is new, and the amendments the spec needs. The FEAT-ID
is the spec's own.

---

## 0. Origin

> Run the research over FEAT-1008 to determine which things in the codebase do not need to be built
> and can be reused. FEAT-998 had exactly this problem: it ended up creating things that already
> existed or were partially declared.

**Initial signals** (extracted, not interpreted):
- Verbs: "reuse", "do not build".
- Named entities: FEAT-1008, FEAT-998, `OntologyRAGMixin`, knowledge planes.
- Acceptance criteria provided: no; the expected result is a per-module verdict and a list of amendments.

---

## 1. Synthesis Summary

The spec's central piece, a store that layers several graph stores, has no counterpart in the
codebase and stays new. Most of what surrounds it already exists: the declaration of a wiki plane
(`WikiNamespaceConfig`), the read-only opener with its stale-schema probe (`open_namespace_store`),
the skip record (`NamespaceSkip`), the `plane::page` id helpers (`split_namespaced_id`), the cache
invalidation subscriber (`OntologyCache.subscribe_invalidation`) and the convention for naming a
connection through an environment variable. The research also found four defects in the spec as
written, listed in §2.2. After the user's answers the estimate moves from about 625 to about 640
new lines: reuse removes about 60 lines from the page resolver, and bringing schema and procedure
planes into scope adds them back.

---

## 2. Codebase Findings

### 2.1 Localization

| Path | Symbol | Lines | Role | Evidence |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | `open_namespace_store` | 368 | Opens one plane read-only, without a repository, and runs the stale-schema probe | F007 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | `NamespaceSkip` | 81-96 | Typed skip record; near duplicate of the spec's `PlaneSkip` | F007 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/project.py` | `WikiNamespaceConfig` | 188-284 | Full declaration of a wiki plane, with `credentials_env` | F001 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | `register_ontology_backend` | 177-184 | Existing registry for graph backends | F002 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | `GraphDocumentStore` | 31 | Contract the federated store implements | F002 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | `GraphDocumentStore.edges_incident` | 96 | Both directions in both backends; id fields differ | F003 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` | `SQLiteWikiStore.get_page` | 2920-2949 | Row keys of a page | F004 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py` | `TenantOntologyManager.resolve` | 92-181 | YAML layer chain; one of two entry points | F005 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py` | `OntologyCache.build_key` | 53-89 | Key has no plane component | F005 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml` | `Document` | 53-100 | Existing node-to-external-body pointer, `pageindex_tree_id` | F006, F013 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py` | `SchemaPlaneService` | 36-72 | Schema plane is read through its own service | F008 |
| `sdd/specs/ontology-backend.spec.md` | `D-P3` | 147 | Programme decision on the instance graph backend | F015 |

### 2.2 Constraints Discovered

- **Three merge entry points.** The merger assembles its result in `merge`, `merge_definitions` and
  `merge_with_overlay`. A `planes` section added to one of them disappears on the overlay path. (F005)
- **Two resolve entry points.** `resolve` and `resolve_with_overlay` cache under different keys; the
  spec must say both carry `planes`. (F005)
- **Base layer is immutable in `merge_with_overlay`.** The spec does not say whether a client layer
  may redeclare a base plane by name and repoint it. (F005)
- **Tenant mapping differs per backend.** The SQLite store uses only `ctx.tenant_id`. The ArangoDB
  store takes the database from `ctx.arango_db` and the graph name from `ctx.tenant_id`, so a remapped
  tenant that keeps `ctx.arango_db` reads the wrong database. (F007)
- **`edges_incident` id fields differ.** SQLite matches `_from` / `_to` with a full `_id`; ArangoDB
  matches `source_id` / `target_id` with a `node_id`. (F003)
- **Registered graph backends are `sqlite` and `arangodb` only.** No Postgres graph store exists. (F002)
- **The wiki federation skips a broken namespace and continues.** The spec's fail-closed rule for
  policy reads has no existing implementation. (F007)
- **A vocabulary contract named `OntologyStore` exists** with its own registry (FEAT-824). The name
  `FederatedOntologyStore` reads as an implementation of it. (F010, F002)
- **The instance graph already has a destination off ArangoDB.** FEAT-824 D-P3 sends it to SurrealDB,
  subject to a spike, and lists PostgreSQL edge tables as a rejected alternative. (F015)

### 2.3 Recent History (Relevant)

- FEAT-824 (2026-11-07) added `ontology/vocabulary/` with `PostgresOntologyStore`,
  `SnapshotOntologyStore` and `SnapshotSource`: distribution of built knowledge, for the vocabulary
  only. (F010)
- FEAT-945 (2026-12-03) is the latest statement of the wiki federation rules, including routing by
  `overlay_prefixes`. (F011)
- No open PR or remote branch carries plane or layered-store work for the ontology graph. (F009)
- The schema plane changed 20 times between 2026-12-04 and 2026-12-08; depend on its public service
  and reader only. (F012)

---

## 3. Probable Scope

### Per module

| Module | Verdict | Reused | New | Est. lines |
|---|---|---|---|---|
| M1 Plane schema | extend (R6) | `WikiNamespaceConfig` as the wiki mapping; `_merge_search_views` as merge model; the `*_env` naming with `resolve_setting` | `PlaneDef` for graph planes: owner, precedence, tenant | ~90 (was ~110) |
| M2 Federated graph store | new (R7) | `register_ontology_backend`; `TenantContext.model_copy`; `make_stub_tenant_context`; `_fan_out` with ContextVar skip recording as the pattern | the composite store: shadowing by `_id`, edge union, fail-closed policy reads, id normalisation | ~340 (was ~320) |
| M3 Plane selection | unchanged (R6) | `PolicyCatalog.resolve` (FEAT-1007) | one changed call | ~15 |
| M4 Plane readers | extend (R6) | `open_namespace_store`; `split_namespaced_id` / `qualify_id`; `NamespaceSkip`; `SchemaPlaneService.from_dir` | hydrate loop, per-plane cache, required/optional rule, readers for schema and procedure planes | ~140 (was ~130) |
| M5 Agent wiring | unchanged (R6) | `OntologyAgent.configure` / `shutdown` (FEAT-1007) | skip `cache.set` on a degraded read | ~55 |
| M6 Documentation | extend | `OntologyCache.subscribe_invalidation`, `invalidate_all` | the republish step | docs |

Total: about 640 new lines (was about 625).

### What's New

- The composite graph store (M2). If not built, layered graph reads do not exist.
- The fail-closed rule for policy reads. If not built, an unavailable tenant plane silently falls
  back to the base policy.
- The hydrate loop of M4. If not built, a graph row keeps only its reference and the agent reads the
  page through a tool call.

### What Changes — amendments to the spec

- **A1.** M1 lists `merge`, `merge_definitions` and `merge_with_overlay` as edit sites; both
  `resolve` and `resolve_with_overlay` carry `planes`.
- **A2.** Plane names declared by the first layer cannot be redeclared by a later layer.
- **A3.** A plane's physical location derives from the plane's own tenant through the manager's
  template, never from the caller's context; the spec shows the mapping per backend.
- **A4.** M4 names `open_namespace_store`, `split_namespaced_id` and `NamespaceSkip` as reused, and
  drops `PlaneSkip` or states why it stays.
- **A5.** The page reference is a typed entity property, as `Document.pageindex_tree_id` is; the spec
  says how the two relate when an entity carries both. (user decision, U2)
- **A6.** M4 reads three plane shapes: page planes through `get_page`, the schema plane through
  `SchemaPlaneService.from_dir` / `SchemaPlaneReader`, the procedure plane through `ProcedurePlane`.
  (user decision, U3)
- **A7.** The two "unverified" lines are replaced: `edges_incident` returns both directions in both
  backends with different id fields; `get_page` row keys are those of F004, confirmed for SQLite only.
- **A8.** Q4 becomes a documented step over the existing invalidation channel; M5 does not cache a
  degraded read; the spec notes that a shared plane has no channel shape today.
- **A9.** `FederatedOntologyStore` is renamed, or the spec states it is unrelated to the vocabulary
  `OntologyStore` Protocol.
- **A10.** Q2 is answered by the `*_env` convention for graph planes; wiki planes already have
  `credentials_env`.
- **A11.** A tenant plane may shadow a base policy (user decision, U1). The fail-closed rule stays.
  A per-policy lock on the model of `global_only` in skills is recommended, not decided.
- **A12.** Nothing targets ArangoDB (user decision, U4): `PlaneDef` carries no ArangoDB-specific
  field or wording, and graph planes are built and tested on `sqlite` (user decision, U5). A server-side
  graph backend is not part of this spec.

### What's Untouched (Non-Goals)

- The graph store contracts and their signatures; FEAT-1007 is unaffected.
- The wiki federation itself.
- Deferred: a wildcard or plane-keyed invalidation channel.
- Deferred: a structural check for duck-typed stores such as `SQLiteContractGraphStore`.
- Deferred: the server-side non-ArangoDB graph backend, owned by FEAT-824.

### Patterns to Follow

- `SkillView.compose` (FEAT-707) for whole-item shadowing with a lock on base items. (F008)
- `_fan_out` with a ContextVar for per-call skips. (F007)
- `from_dir(..., read_only=True)` for opening a plane without a repository. (F008)

### Integration Risks

- A federation over mixed backends needs id normalisation in `is_reachable`. (F003)
- A result computed while an optional plane was skipped is cached until TTL unless M5 prevents it. (F005)
- FEAT-824 G1-12 asks for no cross-tenant read in the future graph store; a shared base plane reads
  across tenants by design. (F015)

---

## 4. Confidence Map

| ID | Claim | Confidence | Evidence |
|---|---|---|---|
| C1 | No composite or layered store exists over the graph contracts | high | F002, F009 |
| C2 | `edges_incident` returns inbound and outbound edges in both backends | high | F003 |
| C3 | `get_page` row keys are as listed | medium — SQLite store only | F004 |
| C4 | The page resolver reduces to a hydrate loop over existing helpers | high | F006, F007, F008 |
| C5 | `planes` vanishes on the overlay path unless all three merge entry points carry it | high | F005 |
| C6 | Keeping `ctx.arango_db` on a remapped tenant reads the wrong database | high | F007 |
| C7 | The existing invalidation channel is enough for republished planes | medium — no publisher found in non-test source; subscriber start-up not located | F005 |
| C8 | A shared graph plane conflicts with FEAT-824's per-tenant isolation requirement | low — neither spec read in full | F002, F014, F015 |
| C9 | The vocabulary snapshot distribution could serve as plane distribution | low — outlines only | F010 |

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] U1 — May a tenant plane shadow a base policy? **Yes.**
- [x] U2 — Typed property or free field for the page reference? **Typed property.**
- [x] U3 — Schema and procedure planes in scope? **Yes, M4 grows.**
- [x] U4 — Is a non-ArangoDB graph backend needed? **Yes; nothing may remain against ArangoDB.**
- [x] U5 — Which backend for graph planes now? **SQLite.** No spec exists yet for the SurrealDB store of
  FEAT-824 D-P3, so the user chose the simplest of PostgreSQL and SQLite for now. `SQLiteOntologyGraphStore`
  is already registered (F002); a PostgreSQL graph store would be a new backend. FEAT-824 D-P3 is not
  reopened: FEAT-1008 stays backend-neutral and a later server-side store plugs in through the registry.

### Unresolved (defer to spec / implementation)

- [ ] How the procedure plane is opened without a repository: `ProcedurePlane` was located, not read.
- [ ] `get_page` key parity across the six wiki stores that were not read.
- [ ] Who publishes to `ontology:invalidate:<tenant>` and where the subscriber is started.

---

## 6. Recommended Next Step

Amend `sdd/specs/ontology-knowledge-planes.spec.md` with A1–A12.

### Alternatives

- Read `ProcedurePlane` before amending M4, to size its reader.

---

## 7. Research Audit

- Plan: 30 queries; 29 executed, 1 skipped (Q015).
- Lanes: codebase 10 findings, git 4, wiki 8; merged to 14, plus F015 added after the review gate.
- Budget (default): files 27/40, grep 19/25, git 19/10, wall time over the 300 s limit. The git lane
  exceeded its call limit and the codebase lane its time limit.
- Citation check: run inline with a script over 91 citations, not with the probe agent. Two were
  flagged because the cited symbol name is outside the cited line range; both paths and ranges exist.
- The design review with an external reviewer was not run.
- State: `sdd/state/FEAT-1008/` (`state.json`, `research_plan.json`, `synthesis.json`,
  `citation_probe.json`, `findings/`).

## 8. Provenance

Research and synthesis by Claude Code on 2026-12-10, against `origin/dev` at `e4e3b7a73b`.
