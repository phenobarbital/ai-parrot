---
id: F015
query_id: Q062
type: git_log
intent: "Recent activity in the agent-memory facade, unified manager and FSRS dynamics."
executed_at: 2026-12-03T01:54:33Z
duration_ms: 500
parent_id: null
depth: 0
lane_ids: [FG-003]
---

# F015 — agent_memory/ and unified/: 51 commits in three weeks; dynamics/: 24 (covers Q062 and Q063)

## Summary

`agent_memory/` and `dynamics/` were both created by FEAT-892 (agent-memory-mixin, 40 tasks, 2026-11-13..16); `unified/` is older (monorepo migration 2026-03-23, originally FEAT-055 long-term-memory) but was rewritten in the same wave. Since then: FEAT-903 (episodic-store-fixes), FEAT-904 (user-memory-recall-e2e), FEAT-907 (agent-memory-factory-fixes, config contracts), FEAT-889 (agent-brain), FEAT-930 (episodic-cache-fixes), a hotfix brief (tool-episode-user-text) and FEAT-921 (bots-base-fixes, dynamics feedback import). Last change 2026-12-01. All of these are completed.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/`
  commit: dfe60a561f 2026-11-13 — feat(agent-memory-mixin): TASK-5653 (FEAT-892) — first commit
- path: `packages/ai-parrot/src/parrot/memory/unified/`
  commit: 4953611047 2026-03-23 — feat(monorepo-migration): TASK-398 — first commit in this layout
- path: `packages/ai-parrot/src/parrot/memory/agent_memory/models.py`
  commit: 8d41f357e4 2026-11-17 — fix(agent-memory-factory-fixes): TASK-5739 (FEAT-907) — honor configuration contracts; models.py +31, factory.py +17, mixin.py +1
- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  commit: 0a990710a0, d0d7b08917, 5a9c24b3d6 2026-11-16 — feat(user-memory-recall-e2e): TASK-5724, 5727, 5728 (FEAT-904)
- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  commit: c495d0e141, fdb2b0442b 2026-11-16 — fix(agent-memory-mixin): TASK-5709 — isolate background extraction clients; close owned SDK pools after extraction
- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  commit: 2fddeed8c1 2026-12-01 — feat(agent-brain): TASK-5824 (FEAT-889) — executed tool attempts become tool episodes on the unified path (R8)
- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  commit: d15a3e65de 2026-12-01 (+59), a8ba53ad90 2026-12-01 (+35) — FEAT-889 forget cascade and forget-queue handover
- path: `packages/ai-parrot/src/parrot/memory/unified/`
  commit: d6cbad199f, 40eadcf3c8 2026-12-01 — feat(tool-episode-user-text): HOTFIX-80222ad2ca22-1/-2
- path: `packages/ai-parrot/src/parrot/memory/unified/`
  commit: 8c1f494bfd 2026-12-01 — feat(episodic-cache-fixes): TASK-5835 (FEAT-930); 8467e1c0af 2026-12-01 — episodic memory fixes
- path: `packages/ai-parrot/src/parrot/memory/dynamics/`
  commit: 0dce0481c2 2026-11-14 — feat(agent-memory-mixin): TASK-5655 (FEAT-892) — first commit
- path: `packages/ai-parrot/src/parrot/memory/dynamics/`
  commit: 20260b0c0d 2026-11-15 — TASK-5659 — Verified grade selection and experiential ranking; ce7693c6bb 2026-11-16 — TASK-5701 — Newest-first tie-break in experiential ranking
- path: `packages/ai-parrot/src/parrot/memory/dynamics/`
  commit: fc42d53bd7 2026-12-01 — feat(bots-base-fixes): TASK-5805 (FEAT-921) — feedback import uses UTC and public accessors

## Notes

- The index for `memory-dynamics` is FEAT-571 (2026-09-17), but `memory/dynamics/` in its current path was first committed under FEAT-892; the FEAT-571 spec may describe an earlier location or design.
- "experiential ranking" in commit subjects suggests FSRS ranks episodes, not user knowledge — to be confirmed in code.
- [cross-lane: type=read, intent=confirm in dynamics/ranking.py that only episodic records enter FSRS ranking]
