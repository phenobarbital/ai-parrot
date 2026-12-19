# TASK-6589: REPL pool telemetry, structured aggregates and log redaction

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6585
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 4** (telemetry paragraph), §3 **Module 5** ("Record graceful, terminated, killed and overdue outcomes
plus elapsed time through M4"), §7 External Dependencies (optional OpenTelemetry API, guarded meter pattern), AC6/AC7/AC8.
Stage A and B both need ownership, capacity, latency and recovery to be measurable (Goal 3), and the staging canary
(AC7) reads these numbers. Today `pool.py` logs raw session ids at four places and exports nothing.

---

## Scope

**Ladder**: M4 · R7 · reuses the guarded meter pattern at `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:84-95` · est. ~55 of M4's 180 LOC

- A private `_ReplPoolTelemetry` class plus a module-level private instance in `pool.py` (no new file, no public symbol):
  - Instruments are created lazily on first use through a guarded `from opentelemetry import metrics` (ImportError →
    OTel disabled), meter `metrics.get_meter_provider().get_meter("parrot.repl_worker")`.
  - **Counts**: live pools, live maintenance/refill/stdio tasks, children by state (`starting`, `virgin`, `assigned`,
    `retiring`), active leases, capacity refusals, cold starts, spare hits, reuse, closes by reason, errors, restarts.
  - **Timings** (parent side, `time.monotonic()`): readiness (spawn → ready), first execution (acquire of a fresh worker →
    its first release), refill, close, session lock wait, retirement elapsed by outcome (`graceful` | `terminated` |
    `killed` | `overdue`, read from TASK-6583's `handle._retirement_outcome` / `_retirement_elapsed`).
  - **Dimensions only**: `agent` (registered logical agent, else `"unregistered"`), `scope` (`"turn"` | `"agent"`),
    `process` (pid), and a bounded `state`/`reason` from a private frozenset (anything else → `"other"`). Never user or
    session ids, pool tokens, code, paths or data.
  - Without OTel: keep the same aggregates in memory and emit ONE structured INFO line per maintenance tick when a value
    changed, and on shutdown (spec "structured aggregate logs when unavailable").
  - **Alerts** (ERROR log + counter): budget reservations above the configured cap (cap breach), a child still alive with
    no owner after shutdown (ownerless child), and the "overdue cleanup" warning TASK-6579 emits (overdue private cleanup).
- Private pool labels `_telemetry_agent` (default `"unregistered"`) and `_telemetry_scope` (default `"turn"`); the
  registry sets them on the pools it owns (`"agent"` scope) at `register()`. `WorkerPool.__init__` keeps the spec skeleton
  signature — no new constructor parameter.
- Registry instrumentation in `registry.py`: active leases, session lock waits (time spent waiting on the per-key turn
  lock), capacity refusals, reuse vs fresh assignment, invalidation/retirement closes by reason.
- Redact the four existing log lines that print a session id (:390, :555, :582, :597): keep the message, drop the id.

**NOT in scope**: lease-aware retirement logic (TASK-6590); new configuration settings; dashboards or alert rules outside
the codebase; the AC7 staging run itself (a release check outside pytest).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | `_ReplPoolTelemetry`, pool instrumentation, log redaction |
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | MODIFY | Lease / lock-wait / refusal / close instrumentation, pool labels |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Telemetry and redaction tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import logging, os, time                                   # pool.py:35-37
from typing import Any, Optional                           # pool.py:39
from .handle import WorkerBootstrapError, WorkerHandle     # pool.py:43
from .protocol import WorkerConfig                         # pool.py:44
from opentelemetry import metrics                          # OPTIONAL — guarded try/except ImportError (pyproject.toml:862 extra)
# tests only, guarded with pytest.importorskip("opentelemetry.sdk"):
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader   # used by tests/integration/observability/test_perf.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
logger = logging.getLogger(__name__)                       # :46
class WorkerPool:                                          # :110
    async def _spawn_handle(self) -> WorkerHandle:         # :240  (readiness timing)
    async def _top_up_prewarmed(self) -> None:             # :247  (refill timing)
    async def _maintenance_loop(self) -> None:             # :349  (aggregate log tick)
    async def _evict_idle(self) -> None:                   # :364  (log line :390)
    def memory_summary(self) -> dict[str, int]:            # :426
    async def acquire(self, session_id: str) -> WorkerHandle:   # :527 (log lines :555, :582, :597)
    async def release(self, session_id: str) -> None:      # :607
    async def shutdown(self) -> None:                      # :617
# observability/subscribers/metrics.py:84-95 — guarded import, then meter.create_counter(name, description=...)
# TASK-6583: WorkerHandle._retirement_outcome / _retirement_elapsed (private)
# TASK-6584: ReplWorkerBudget.in_use (property), WorkerPoolExhaustedError raised on refusal
# TASK-6585: ReplPoolRegistry.register / lease / invalidate / retire / shutdown
```

### Does NOT Exist
- ~~`parrot.tools.repl_worker.telemetry`~~ module — do not create it; the spec's M4 file list has no such file
- ~~a public `WorkerPool.metrics` / `WorkerPool(agent=..., scope=...)`~~ — labels are private attributes
- ~~an existing repl-worker meter or counter~~ — nothing in `repl_worker/` imports OpenTelemetry today
- ~~`opentelemetry` as a hard dependency~~ — it is an optional extra; the import must stay guarded

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._spawn_handle",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._top_up_prewarmed",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._maintenance_loop",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._evict_idle",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.acquire",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.release",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.shutdown"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Telemetry never raises into the pool: wrap every record call so an exporter failure is logged at DEBUG and dropped.
- Recording stays inside the short accounting critical sections only as plain counter updates — no I/O and no awaits
  under a lock (spec Data Models "Use short critical sections with no I/O").
- Cardinality is bounded by construction: the agent label comes only from `register()` (trusted settings), never from
  a request.
- Lines :390/:555/:582/:597 may have moved after TASK-6579/6583/6584 — re-locate them by text; if TASK-6583 replaced
  the :390 eviction with a retirement call, redact whatever log line replaced it.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_ReplPoolTelemetry` and its private instance below `logger` — *why*: one guarded meter for pool and registry.
2. Redact the four session-id log lines — *why*: spec "Remove sensitive session keys from existing pool logs".
3. Instrument the pool (spawn, refill, acquire paths, release, eviction, shutdown, maintenance tick) — *why*: AC6/AC7 counts return to baseline.
4. Instrument the registry and set pool labels in `register()` — *why*: per-agent dimensions for B.
5. Tests.

### `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'logger = logging.getLogger(__name__)' pool.py) — :46 ; AFTER — insert
_TELEMETRY_REASONS = frozenset({
    "graceful", "terminated", "killed", "overdue", "idle_ttl", "spare_evicted", "pressure", "crash",
    "reset_failed", "access_changed", "invalidated", "shutdown", "retired", "other",
})


class _ReplPoolTelemetry:
    """Optional OpenTelemetry instruments with an in-memory aggregate fallback. Never raises into callers."""

    def __init__(self) -> None:
        self._meter: Any = None
        self._instruments: dict[str, Any] = {}
        self._aggregates: dict[tuple[str, ...], float] = {}
        self._otel_checked = False

    def _labels(self, agent: str, scope: str, reason: str | None = None) -> dict[str, str]:
        labels = {"agent": agent, "scope": scope, "process": str(os.getpid())}
        if reason is not None:
            labels["reason"] = reason if reason in _TELEMETRY_REASONS else "other"
        return labels

    def count(self, name: str, agent: str, scope: str, reason: str | None = None, value: float = 1) -> None:
        """Add to a counter (or up-down counter for negative values)."""
        # FILL IN: lazy guarded meter (ImportError → OTel off), create_counter / create_up_down_counter per name once,
        #          add(value, self._labels(...)); always update self._aggregates — bounded by spec §3 M4 dimensions
        #          ("Limit dimensions to registered logical agent, process, scope and bounded state/reason")

    def observe(self, name: str, seconds: float, agent: str, scope: str, reason: str | None = None) -> None:
        """Record a monotonic duration in a histogram."""
        # FILL IN: create_histogram per name once (unit "s"); same guard and aggregate update as count()

    def log_aggregates(self) -> None:
        """Emit one structured INFO line with the aggregates when OTel is unavailable and something changed."""
        # FILL IN: logger.info("repl_pool_telemetry %s", json-free sorted key=value pairs) — no ids, no paths


_telemetry = _ReplPoolTelemetry()
```
**Why**: a module-level private instance keeps one meter per process, so the registry and every pool share instruments
and the per-process `process` label stays meaningful.
```python
# occurrences: 1 each (verified: grep -Fc) — :390, :555, :582, :597 — REPLACE the format args, e.g.
            logger.info("WorkerPool: evicting an idle session (TTL exceeded)")
                logger.warning("WorkerPool: a session worker is dead, restarting")
                logger.debug("WorkerPool: session bound to a prewarmed worker")
                logger.debug("WorkerPool: session spawned a fresh worker")
```
```python
# Instrumentation points (FILL IN each — bounded by spec §3 M4 metric list):
#   _spawn_handle (:240)        → observe("readiness", ...), count("cold_starts") on demand spawns, count("errors", reason) on failure
#   _top_up_prewarmed (:247)    → observe("refill", ...)
#   acquire (:527)              → count("spare_hits") / count("reuse") / count("capacity_refusals") before re-raising
#                                 WorkerPoolExhaustedError; count("restarts") at the dead-worker branch
#   release (:607)              → observe("first_execution", ...) for a worker's first release
#   retirement / kill paths     → count("closes", reason) and observe("retirement", handle._retirement_elapsed,
#                                 reason=handle._retirement_outcome)
#   _maintenance_loop (:349)    → children-by-state gauges via up-down deltas, _telemetry.log_aggregates()
#   shutdown (:617)             → alert ERROR + count("ownerless_children") for any child still alive after the drain;
#                                 count("overdue_cleanups") where TASK-6579 logs "overdue cleanup"
#   budget reserve (TASK-6584)  → alert ERROR + count("cap_breaches") if in_use ever exceeds the cap
self._telemetry_agent = "unregistered"   # in WorkerPool.__init__, private
self._telemetry_scope = "turn"
```

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY)
```python
# Anchors exist only after TASK-6584/6585 (file created by TASK-6584) — occurrences not verifiable at task time;
# re-run grep -Fc on the merged file and quote 2–3 lines of context if a count is not 1.
# In register(): after constructing the agent's pool
        pool._telemetry_agent = agent
        pool._telemetry_scope = "agent"
# In _lease(): FILL IN — observe("session_lock_wait", <monotonic wait for the per-key turn lock>), count("active_leases", +1/-1),
#              count("reuse") vs count("cold_starts") per assignment, count("closes", reason) for access_changed /
#              reset_failed / invalidated / crash — bounded by spec §3 M4 "Never include user or session IDs"
```

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def report_dir(tmp_path, monkeypatch):' test_pool.py) — :28 ; add tests at module end
class TestReplPoolTelemetry:
    async def test_pool_logs_never_contain_session_ids(self, caplog, report_dir): ...          # FILL IN
    async def test_aggregate_log_when_opentelemetry_is_missing(self, monkeypatch, caplog): ... # FILL IN
    async def test_otel_counters_and_bounded_dimensions(self, report_dir): ...                 # FILL IN: importorskip("opentelemetry.sdk"),
                                                                                              #   InMemoryMetricReader; only agent/scope/process/reason labels
    async def test_capacity_refusal_and_spare_hit_are_counted(self, report_dir): ...          # FILL IN
    async def test_unknown_reason_maps_to_other(self): ...                                   # FILL IN
```

### FILL IN checklist
- [ ] `_ReplPoolTelemetry.count / observe / log_aggregates` bodies
- [ ] four redacted log lines
- [ ] pool instrumentation points
- [ ] registry instrumentation and pool labels
- [ ] five tests

---

## Acceptance Criteria

- [ ] With OTel installed the pool and registry export the spec's counts and timings with only `agent`, `scope`, `process` and a bounded `state`/`reason` label.
- [ ] Without OTel the same aggregates appear in a structured INFO log line; nothing raises.
- [ ] No pool or registry log record contains a session id, pool token, user id, code, path or data.
- [ ] Retirement outcomes (graceful, terminated, killed, overdue) and elapsed time are recorded.
- [ ] Cap breach, ownerless child and overdue private cleanup produce an ERROR log and a counter.
- [ ] Existing pool tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

Spec §4 Unit "Identity and lifecycle" (redacted metrics); AC7 needs "counts to return to baseline" and "latency
percentiles and spare hit rate" — the timings and counters added here are what the staging canary reads.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6585` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6589 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6589
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 105677c106c8e7b63ab4e977235f80c97d50ca4e
- Closed at (UTC): 2026-12-19T11:30:39+00:00
- Fix commits: 105677c106c8e7b63ab4e977235f80c97d50ca4e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 446.7s · Tokens: 3890809/18893 |
