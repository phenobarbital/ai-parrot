---
id: FC-011
query_id: Q021
type: grep
intent: "Cross-worker invalidation precedent (redis pub/sub, eventbus) for a cached registry."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-011
---

# FC-011 — No registry in the server invalidates a cache across workers; Redis pub/sub and `navigator_eventbus` are used only by the autonomous-jobs plane

## Summary

Grep of `packages/ai-parrot-server/src/parrot` for `pubsub`, `.publish(`, `invalidate_cache`,
`navigator_eventbus`, `psubscribe`: Redis pub/sub appears in `autonomous/redis_jobs.py` (job wake-up) and the
event bus in `autonomous/orchestrator.py` and hooks; no handler or store publishes a "definition changed"
event. The registry-style stores read Postgres per call (`PgMetricDefinitionStore._get_db` opens a fresh
`AsyncDB` each time) and `MetricRegistry` keeps an in-process cache with a freshness stamp and a local
`invalidate()`.

## Citations

- path: `packages/ai-parrot-server/src/parrot/autonomous/redis_jobs.py`
  lines: 114-153
  symbol: `publish`
  excerpt: |
    await self._redis.publish(
    ...
    pubsub = self._subscriber.pubsub()
    await pubsub.subscribe(f"{self.CHANNEL_PREFIX}new_job")

- path: `packages/ai-parrot-server/src/parrot/autonomous/orchestrator.py`
  lines: 27-30
  symbol: `EventBus`
  excerpt: |
    # moved to navigator_eventbus (bus core + hooks now live in the package;
    from navigator_eventbus import EventBus, Event, EventPriority

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 135-135
  symbol: `MetricRegistry._fresh`
  excerpt: |
    def _fresh(self, stamp: float) -> bool:

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 229-229
  symbol: `MetricRegistry.invalidate`
  excerpt: |
    def invalidate(self, tenant: str | None = None) -> None:

## Notes

- Data-catalog meaning: **design choice with a security edge**. The established pattern is "read Postgres per
  request, optional short TTL cache per process" — no cross-worker push. For the catalog that is acceptable for
  additions (a new entry shows up within the TTL) but matters for **revocations**: raising an entry's
  confidentiality or deleting it must not stay readable from another gunicorn worker's cache. Options that fit
  the existing code: no cache on the authorization decision (one indexed query per tool call), or a TTL cache
  keyed by a cheap `max(updated_at)` / version probe.
- `navigator_eventbus` is in the stack ("Reuse first" table of the conventions) and could carry a
  `catalog.changed` event, but nothing in the handlers plane uses it that way today, so it would be a new
  pattern, not a reuse.
- The session-scoped `DatasetManager` copies (FEAT-949) are a second cache: a catalog change does not reach a
  session catalog already built ("Stale profile" gotcha in the FEAT-949 wiki page, seen in the brainstorm).
  The refresh/rebuild rule for session catalogs must be stated.
