---
id: FW-006
query_id: Q028
type: wiki_query
intent: "Orient: ontology cache invalidation and refresh pipeline."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-006 — Cross-process ontology invalidation is already built (Redis pub/sub, FEAT-159 TASK-1099); spec Q4 needs a publisher, not a mechanism

## Summary

`OntologyCache` keys entries as `{prefix}:{tenant}:{user}:{pattern}[:e=...]`, invalidates by tenant with a key-pattern delete, and has a long-running `subscribe_invalidation()` that pattern-subscribes to `ontology:invalidate:*`, extracts the tenant id from the channel and calls both `TenantOntologyManager.invalidate(tenant_id)` and `invalidate_tenant(tenant_id)`. The sync workers of FEAT-159 publish on that channel. For FEAT-1008 Q4 ("the cache does not learn that an owner republished a plane") the whole receiving side exists: a plane republish only has to publish `ontology:invalidate:<tenant_id>`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 53-80
  symbol: `OntologyCache.build_key`
  wiki_page_id: file:packages/ai-parrot/src/parrot/knowledge/ontology/cache.py (score 0.86, query "ontology cache invalidation refresh pubsub")
  excerpt: |
    prefix = _get_conf_value("ONTOLOGY_CACHE_PREFIX", _DEFAULT_PREFIX)
    base = f"{prefix}:{tenant_id}:{user_id}:{pattern}"
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 133-142
  symbol: `OntologyCache.invalidate_tenant`
  excerpt: |
    pattern = f"{prefix}:{tenant_id}:*"
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 159-164
  symbol: `OntologyCache.invalidate_all`
  excerpt: |
    pattern = f"{prefix}:*"
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py`
  lines: 177-213
  symbol: `OntologyCache.subscribe_invalidation`
  excerpt: |
    await pubsub.psubscribe("ontology:invalidate:*")
    # channel format: "ontology:invalidate:<tenant_id>"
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

- Gap that is real: the channel is keyed by **tenant**. A shared base plane republished by its owner affects every tenant; the existing options are one message per tenant or `invalidate_all()`. There is no plane-keyed channel and the cache key carries no plane or revision component.
- The cache key has no plane dimension, so a result served from plane A and one from plane B for the same (tenant, user, pattern) collide if an operation can be pinned to different planes; worth a line in the spec.
- Not verified: where (or whether) the application bootstrap starts `subscribe_invalidation`.
- [cross-lane: type=grep, intent=find callers of subscribe_invalidation and publishers of ontology:invalidate: outside tests]
