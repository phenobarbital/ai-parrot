---
id: F022
query_id: Q007
type: wiki_query
intent: "Find how forget / derivative forget is implemented across memory planes, and recorded decisions about it."
executed_at: 2026-12-03T02:12:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-007]
---

# F022 — Derivative forget is a principal-keyed queue drained asynchronously; a recorded decision required end-to-end forget before brain launch

## Summary

`wikitoolkit query "derivative forget user memory cascade"` returns a saved decision `mem-e4683d0414ff` (score 1.00, 2026-12-01): "Brain launch requires completing derivative forget integration" — at review time `UserMemoryStore.forget` inserted `user_derivative_forgets` rows with no consumer. The current wiki (FW-004) documents the consumer as implemented since: `UnifiedMemoryManager.forget_user_knowledge` → queue keyed by `(tenant, agent, user, episode)` → `process_pending_forgets()` on every `configure()`/toolkit open → episodes flagged `forgotten` → `BrainService.drain_forgotten()`. The second hit is the regression test for cross-user isolation of that queue (issue:88963719257b). For FEAT-942 this fixes the pattern: derived data is invalidated via a durable queue keyed by the forgetting principal, tolerant of retries, and existing derivative lineage is expressed in EPISODE ids — schema/intention lineage is in knowledge ids, same store, so it can be transactional instead of queued.

## Citations

- path: `packages/ai-parrot/tests/memory/user/test_forget.py`
  lines: wiki symbol page (no line range read)
  symbol: `test_derivative_queue_is_keyed_by_the_forgetting_principal`
  excerpt: |
    Two users citing one episode under one forget event id each queue their own entry (issue:88963719257b).

- path: `wiki/memory/agent-brain.md`
  lines: 168-181
  symbol: `process_pending_forgets`
  excerpt: |
    A hand-off that fails leaves the entries queued. The principal's next forget finishes them, and so does
    `UnifiedMemoryManager.process_pending_forgets()`. It runs on every `configure()` (the agent mixin) and
    every time `AgentMemoryToolkit` opens its manager.
    User-memory schema 3 brought this keying. Opening a schema-2 database moves each queued entry to every principal ...

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 189
  symbol: `forget-semantics`
  excerpt: |
    Explicit forgetting is distinct from recoverable FSRS exclusion; retained messages, episodes and brain
    derivatives must not silently re-extract forgotten user facts. Q2 freezes suppression/erasure scope before shipping this capability.

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 177
  symbol: `F5-deleted-conversations`
  excerpt: |
    A conversation delete is not a Q2 forget: it neither deletes user facts nor writes suppression markers.
    Evidence references that resolve to a tombstoned session or turn are unavailable evidence — never re-read, never re-extracted.
    ... FEAT-892 adds no deletion cascade.

## Notes

- Memory page: `mem-e4683d0414ff` [decision] agent:mcp @ 2026-12-01 — "AgentMemoryToolkit.memory_forget calls UserMemoryStore.forget, which inserts user_derivative_forgets rows; current core has no queue consumer and no production forget_derived call. Before brain activation, assign ownership for derivative invalidation draining/retries and test actual user forgetting end-to-end." Treat as historical: verify the drain on `dev` before relying on it.
- Consequences for the proposal:
  1. A suppression marker must also block re-induction: a retracted/forgotten schema must not be re-proposed from retained evidence (same rule as "must not silently re-extract").
  2. The demotion path "expired intention → `UserKnowledge(kind=fact, value='tenía previsto X')`" creates a NEW derived user fact with lineage; forgetting the intention must delete that fact too, and the fact must not be re-extractable.
  3. F5: deleting a conversation tombstones evidence but deletes nothing learned. A schema whose `evidence_refs` include `chatstorage/v1/...` refs can lose evidence availability without any atom changing status — the source's support recalculation only reacts to atom status changes.
- [cross-lane: type=grep, intent=confirm on dev that `drain_forgotten` and `process_pending_forgets` exist in memory/dream/service.py and memory/unified/manager.py (the saved decision predates or contradicts the wiki)]
