---
id: FC-007
query_id: Q009
type: read
intent: "OntologyCache: key shape, invalidation API and pub/sub."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — Cache invalidation by tenant and by pub/sub channel already exists

## Summary

The spec's Q4 ("`OntologyCache` does not find out when an owner republishes a plane") is half answered
by existing code. `OntologyCache` has `invalidate_tenant`, `invalidate_all` and a long-running
`subscribe_invalidation(manager)` that listens on `ontology:invalidate:<tenant_id>` and clears both
the Redis keys and `TenantOntologyManager`'s in-memory cache. What is missing is only the trigger: no
plane-publish event is wired to that channel, and the key carries no plane component.

## Citations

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
  lines: 159-159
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

## Notes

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
