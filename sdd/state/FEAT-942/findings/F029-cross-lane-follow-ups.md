---
id: F029
query_id: Q066
type: grep
intent: "Resolve the cross-lane follow-ups left by the three lanes: FEAT-889 phase 2 state, a generic in-process scheduler, category detectors in security.redaction, ArangoDB coupling of GraphIndex, and the three placeholder citations."
executed_at: 2026-12-03T02:20:00Z
duration_ms: 0
parent_id: F028
depth: 1
lane_ids: [parent]
---

# F029 — Cross-lane follow-ups: FEAT-889 phase 2, in-process scheduler, redaction, ArangoDB

## Summary

(1) `sdd/tasks/index/agent-brain.json` (FEAT-889) has 16 tasks, all `done`, `completed_at` 2026-12-01: that is
Phase 1 (M1–M7). Phase 2 (Module 8 page state/versions/lineage, Module 9 dynamics in the cycle) is specified
but gated and NOT decomposed — no tasks exist, so nothing is in flight on `dream/runner.py`, but a change to
its clustering lands in the file Phase 2 will edit. (2) Core has a generic `InProcessScheduler` (APScheduler
wrapper with `start`/`stop`/`add_cron`, FEAT-453) usable by a user-plane runner without `DreamScheduler` or
the brain. (3) `parrot/security/redaction.py` is secret-oriented (`looks_sensitive_key`, `redact_text`,
`redact_secrets`, `OutputScrubber`); it has no special-category (GDPR art. 9) detector. (4) GraphIndex does
reference ArangoDB in five modules and core pulls `asyncdb[...,arangodb,...]`; the dedicated `arango` extra
moved to `ai-parrot-embeddings`. (5) Placeholder citations resolved: the scope builder is
`_memory_request_scope` at `bots/base.py:194`; `_EXPERIENTIAL_TYPES = frozenset({"episodic", "brain"})` is at
`dynamics/ranking.py:13`; `MemoryRef` starts at `dynamics/models.py:196`; the dream re-exports sit in the
`TYPE_CHECKING` block of `memory/__init__.py:83-92`.

## Citations

- path: `sdd/tasks/index/agent-brain.json`
  lines: 1-20
  symbol: `completed_at`
  excerpt: |
    FEAT-889 completed_at 2026-12-01T03:17:17+00:00 tasks 16 — Counter({'done': 16})

- path: `sdd/specs/agent-brain.spec.md`
  lines: 268-273
  symbol: `phase-2-gate`
  excerpt: |
    Phase 1 is modules M1–M7. Phase 2 is modules M8–M9.
    > **Phase 2 gate.** M8 and M9 are not eligible for decomposition until (a) the FEAT-571 gates G1, ...

- path: `packages/ai-parrot/src/parrot/scheduler/inprocess.py`
  lines: 49-83
  symbol: `InProcessScheduler`
  excerpt: |
    class InProcessScheduler:
        async def start(self) -> None:
        async def stop(self) -> None:
        def add_cron(self, name: str, cron: str, callback: Callable[..., Any]) -> str:

- path: `packages/ai-parrot/src/parrot/security/redaction.py`
  lines: 44-60
  symbol: `redact_secrets`
  excerpt: |
    def looks_sensitive_key(key: Any) -> bool:
    def redact_text(text: str) -> str:
    def redact_secrets(value: Any) -> Any:

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 194-211
  symbol: `_memory_request_scope`
  excerpt: |
    def _memory_request_scope(
        self,
        *,
        user_id: Optional[str],

- path: `packages/ai-parrot/src/parrot/memory/dynamics/ranking.py`
  lines: 13-13
  symbol: `_EXPERIENTIAL_TYPES`
  excerpt: |
    _EXPERIENTIAL_TYPES = frozenset({"episodic", "brain"})

- path: `packages/ai-parrot/pyproject.toml`
  lines: 242-242
  symbol: `asyncdb-arangodb`
  excerpt: |
    "asyncdb[bigquery,mongodb,arangodb,influxdb,boto3,sqlalchemy]>=2.16.2",

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 1-1
  symbol: `backends`
  excerpt: |
    grep -il arango → assemble.py, builder.py, communities.py, backends.py, factory.py

## Notes

`InProcessScheduler` runs only while the agent process lives and has no lease: a user-plane runner on it must
be idempotent in SQL. Whether GraphIndex *requires* an ArangoDB 3.12+ server (vs. a local plane) was not
determined — the BUSL question stays open but is outside this feature (projection is deferred).
