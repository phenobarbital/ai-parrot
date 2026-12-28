---
id: FC-019
query_id: Q028
type: grep
intent: "Find existing REPL/worker observability (metrics, counters) to extend."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 110
parent_id: null
depth: 0
---

# FC-019 — No metrics/counters exist in repl_worker

## Summary

No matches found for `metric|counter|gauge|prometheus|otel` (case-insensitive) under `packages/ai-parrot/src/parrot/tools/repl_worker/`. The package's only observability surfaces are log lines, `WorkerPool.memory_summary()` (workers / rss_total / host_available), `WorkerPool.restart_count()` and the per-handle `ProcessObserver` samples/verdicts.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 443-447
  symbol: `WorkerPool.memory_summary`
  excerpt: |
            return {
                "workers": len(workers),
                "rss_total": rss_total,
                "host_available": _effective_host_available_bytes(),
            }

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 519-525
  symbol: `WorkerPool.restart_count`
  excerpt: |
            now = time.monotonic()
            recent = [t for t in self._restarts.get(session_id, []) if now - t <= _RESTART_WINDOW_S]
            if recent:
                self._restarts[session_id] = recent
            else:
                self._restarts.pop(session_id, None)
            return len(recent)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 342-347
  symbol: `WorkerPool._top_up_prewarmed (bootstrap_ms log)`
  excerpt: |
                    logger.debug(
                        "WorkerPool: prewarmed worker ready (pid=%s, bootstrap_ms=%d, pool size=%d)",
                        ready.pid,
                        ready.bootstrap_ms,
                        len(self._prewarmed),
                    )

## Notes

- Everything in the proposal's section C observability list (pools/tasks alive, workers by state, borrows, waits, cold starts, spare hits, close reasons, parent-side timings) is net-new.
- The existing ready log reports the WORKER-side `bootstrap_ms` (pool.py:343-346) - plausibly the '320 ms internal counter vs 2.07 s measured from the parent' gap the source describes; a parent-side spawn-to-ready timer does not exist.
- [cross-lane: type=wiki_query, intent=observability two metric planes (OTel with agent.name vs Prometheus) - which plane new REPL pool metrics should use]
