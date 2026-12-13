---
id: F005
query_id: Q003
type: read
intent: "Existing ontology layering: resolve_with_overlay, merge_with_overlay, concept_catalog and schema_overlay services (FEAT-159)."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F005 — Ontology *schema* is already layered three ways; ontology *data* is not

## Summary

Layering exists for the ontology definition, not for graph documents. `TenantOntologyManager.resolve`
builds a base → domain → client YAML chain and merges it; `resolve_with_overlay` adds two
Postgres-sourced overlay definitions (approved concepts, approved schema overlays) through
`OntologyMerger.merge_with_overlay`, which also enforces that the framework (first) layer cannot be
redefined (`FrameworkOverrideError`). The merger has THREE entry points (`merge`, `merge_definitions`,
`merge_with_overlay`); a new `planes` section must be carried by all three. Covers Q003 and Q017.

The spec's Q4 ("`OntologyCache` does not find out when an owner republishes a plane") is half answered
by existing code. `OntologyCache` has `invalidate_tenant`, `invalidate_all` and a long-running
`subscribe_invalidation(manager)` that listens on `ontology:invalidate:<tenant_id>` and clears both
the Redis keys and `TenantOntologyManager`'s in-memory cache. What is missing is only the trigger: no
plane-publish event is wired to that channel, and the key carries no plane component.

`TenantOntologyManager` already composes ontology *definitions* in layers per tenant: the YAML chain (base → domain → client) and, through the async `resolve_with_overlay()`, approved concept rows and approved schema-overlay rows, merged by `OntologyMerger.merge_with_overlay()`. Two services with reader interfaces feed it (`ConceptCatalogService`, `SchemaOverlayService`). This is the place where a `planes` section merges per layer for free — a plane declared in a client YAML or in a schema overlay reaches `MergedOntology` through the existing merge. It layers the **schema**, not graph instance data: nothing here shadows a graph document by `_id`.

`OntologyCache` keys entries as `{prefix}:{tenant}:{user}:{pattern}[:e=...]`, invalidates by tenant with a key-pattern delete, and has a long-running `subscribe_invalidation()` that pattern-subscribes to `ontology:invalidate:*`, extracts the tenant id from the channel and calls both `TenantOntologyManager.invalidate(tenant_id)` and `invalidate_tenant(tenant_id)`. The sync workers of FEAT-159 publish on that channel. For FEAT-1008 Q4 ("the cache does not learn that an owner republished a plane") the whole receiving side exists: a plane republish only has to publish `ontology:invalidate:<tenant_id>`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 92-181
  symbol: `TenantOntologyManager.resolve`
  excerpt: |
    merged = self._merger.merge(chain)
    ctx = TenantContext(
        tenant_id=tenant_id,
        arango_db=self._db_template.format(tenant=tenant_id),
        pgvector_schema=self._pgvector_template.format(tenant=tenant_id),
        ontology=merged,
    )
    self._cache[tenant_id] = ctx

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 208-278
  symbol: `TenantOntologyManager.resolve_with_overlay`
  excerpt: |
    """Resolve ontology composing YAML chain + PG overlay (async)."""
    cache_key = f"overlay:{tenant_id}"
    if not self._concept_service and not self._schema_service:
        return self.resolve(tenant_id, domain)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 280-310
  symbol: `TenantOntologyManager._build_yaml_chain`
  excerpt: |
    base_path = self._ontology_dir / self._base_file
    domain_path = self._ontology_dir / self._domains_dir / f"{domain}.ontology.yaml"
    client_path = self._ontology_dir / self._clients_dir / f"{tenant_id}.ontology.yaml"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 338-375
  symbol: `TenantOntologyManager._build_schema_overlay`
  excerpt: |
    return OntologyDefinition(name=f"pg_schema_{tenant_id}", entities=entities, traversal_patterns=patterns)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 54-54
  symbol: `OntologyMerger.merge`
  excerpt: |
    def merge(self, yaml_paths: list[Path]) -> MergedOntology:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 106-106
  symbol: `OntologyMerger.merge_definitions`
  excerpt: |
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 150-276
  symbol: `OntologyMerger.merge_with_overlay`
  excerpt: |
    def merge_with_overlay(self, yaml_paths: list[Path], overlay_defs: list[OntologyDefinition]) -> MergedOntology:
        """... identifying the framework layer (first YAML path) whose entity/relation/pattern keys
        are immutable. Then merges each overlay definition on top, raising
        FrameworkOverrideError if any overlay attempts to redefine a framework item."""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 403-416
  symbol: `OntologyMerger._merge_search_views`
  excerpt: |
    """Name-keyed union: a later layer's same-named view REPLACES the earlier one wholesale"""
    for name, view_def in source.items():
        target[name] = view_def.model_copy(deep=True)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 53-89
  symbol: `OntologyCache.build_key`
  excerpt: |
    def build_key(tenant_id: str, user_id: str, pattern: str, resolved_entities: dict[str, str] | None = None) -> str:
        # '{prefix}:{tenant_id}:{user_id}:{pattern}' [+ ':e={k1}={v1},...']

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 133-157
  symbol: `OntologyCache.invalidate_tenant`
  excerpt: |
    pattern = f"{prefix}:{tenant_id}:*"
    async for key in self._redis.scan_iter(match=pattern):

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 159-164
  symbol: `OntologyCache.invalidate_all`
  excerpt: |
    async def invalidate_all(self) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 177-236
  symbol: `OntologyCache.subscribe_invalidation`
  excerpt: |
    """Subscribe to ontology:invalidate:* and trigger cache + manager invalidation.
    On each pmessage on ontology:invalidate:<tenant_id>:
      1. Extracts tenant_id from the channel name.
      2. Calls manager.invalidate(tenant_id)
      3. Calls self.invalidate_tenant(tenant_id)"""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 183-196
  symbol: `TenantOntologyManager.invalidate`
  excerpt: |
    def invalidate(self, tenant_id: str | None = None) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 48-58
  symbol: `TenantOntologyManager.__init__`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.__init__ (score 0.84)
  excerpt: |
    # FEAT-159 (TASK-1098): optional PG overlay services
    schema_overlay_service: "SchemaOverlayService | None" = None,

- path: `sdd/tasks/completed/TASK-1098-tenant-ontology-manager-extension.md`
  lines: -
  wiki_page_id: file:sdd/tasks/completed/TASK-1098-tenant-ontology-manager-extension.md (score 1.00)
  excerpt: |
    Call merger.merge_with_overlay(yaml_paths, [pg_overlay_concepts, pg_overlay_schema]) instead of merger.merge(yaml_paths).

- path: `sdd/specs/topic-authority-ontology.spec.md`
  lines: -
  wiki_page_id: file:sdd/specs/topic-authority-ontology.spec.md
  excerpt: |
    Existing YAML layering preserved: PG overlay is composed as an additional layer in the merger
    Non-goal: Cross-tenant concept/overlay sharing. Each tenant's catalog and overlay are isolated.

- path: `packages/ai-parrot/tests/knowledge/ontology/test_cache_pubsub.py`
  lines: -
  wiki_page_id: file:packages/ai-parrot/tests/knowledge/ontology/test_cache_pubsub.py (score 1.00)
  excerpt: |
    Unit tests for OntologyCache pub/sub subscriber (TASK-1099).

- path: `sdd/tasks/completed/TASK-1099-ontology-cache-pubsub-subscriber.md`
  lines: -
  wiki_page_id: file:sdd/tasks/completed/TASK-1099-ontology-cache-pubsub-subscriber.md (score 0.86)
  excerpt: |
    Designed to be started by the application bootstrap (long-running task).

## Notes

- Merged from lanes: FC-003, FC-007, FW-002, FW-006.
- Reuse verdict, M1: `_merge_planes` modelled on `_merge_search_views` is the right precedent
  (the spec cites it). What the spec does not say: `merge`, `merge_definitions` and
  `merge_with_overlay` each assemble the result — the M1 task must list all three as edit sites, or
  `planes` silently disappears on the overlay path (`resolve_with_overlay`).
- Policy precedent the spec does not use: `merge_with_overlay` makes the framework layer immutable.
  If a client layer may redeclare a base plane by name (repoint `shared` to another store), that is a
  privilege escalation path for a governed agent. The existing `FrameworkOverrideError` rule is the
  ready-made answer; the spec should state whether plane names from the first layer are locked.
- The Postgres overlays (`concept_catalog`, `schema_overlay`) layer *definitions*, sourced from PG
  rows. They are not a data plane and cannot serve graph documents — no reuse for M2.
- `TenantOntologyManager._cache` is keyed by tenant (and `overlay:<tenant>`); `invalidate(tenant_id)`
  at tenant.py:183 clears it. See FC-007 for the cross-process side.
- Reuse verdict, Q4: no new invalidation mechanism is needed. A plane owner that republishes
  publishes to `ontology:invalidate:<tenant>`; for a plane shared by every tenant the existing
  `invalidate_all` is the matching call. The spec can turn Q4 from "out of scope, maybe follow-up"
  into "documented operator step that reuses the existing channel" at docs cost only.
- Gap that remains real: the channel is per tenant. A *shared* plane has no tenant, so a
  "plane republished" message has no channel shape today (`ontology:invalidate:*` is parsed as a
  tenant id). Whether to publish one message per tenant or add a wildcard is a small decision.
- Who publishes to the channel today was not searched in this lane.
  [cross-lane: type=wiki_query, intent=which component publishes ontology:invalidate:<tenant> (refresh pipeline, schema_overlay/concept_catalog workers) and tests/knowledge/ontology/test_cache_pubsub.py]
- Correctness note for M2: the cache key has no plane or revision component, so a cached
  `EnrichedContext` computed while an optional plane was skipped is served after the plane returns,
  until TTL. The spec's `last_skipped` gives the signal needed to skip `cache.set` on a degraded read;
  the spec does not say so.
- `resolve()` (sync, YAML only) and `resolve_with_overlay()` (async, + PG) are two entry points with two cache keys (`<tenant>` and `overlay:<tenant>`). FEAT-1008 must say which one carries `planes`; if only one does, the other silently serves an ontology without planes.
- FEAT-159 lists cross-tenant sharing as a non-goal. A shared base plane read by every tenant is the opposite stance at the instance level; the spec should state that it does not reopen FEAT-159's isolation for concept/overlay rows.
- [cross-lane: type=read, intent=confirm merge_with_overlay / merge_definitions merge an unknown top-level section such as planes, or whether the merger needs a per-section rule (merger.py:150-280)]
- Gap that is real: the channel is keyed by **tenant**. A shared base plane republished by its owner affects every tenant; the existing options are one message per tenant or `invalidate_all()`. There is no plane-keyed channel and the cache key carries no plane or revision component.
- The cache key has no plane dimension, so a result served from plane A and one from plane B for the same (tenant, user, pattern) collide if an operation can be pinned to different planes; worth a line in the spec.
- Not verified: where (or whether) the application bootstrap starts `subscribe_invalidation`.
- [cross-lane: type=grep, intent=find callers of subscribe_invalidation and publishers of ontology:invalidate: outside tests]
