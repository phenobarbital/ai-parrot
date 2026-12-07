---
id: F013
query_id: Q060
type: git_log
intent: "Recent activity in the user memory plane (active work / churn risk)."
executed_at: 2026-12-03T01:54:33Z
duration_ms: 400
parent_id: null
depth: 0
lane_ids: [FG-001]
---

# F013 — memory/user is three weeks old and was last changed two days ago

## Summary

18 non-merge commits in 120 days, all between 2026-11-13 and 2026-12-01. The plane was created by FEAT-892 (agent-memory-mixin; `store.py` landed as one 564-line commit), hardened by FEAT-904 (user-memory-recall-e2e) and extended on 2026-12-01 by FEAT-889 (agent-brain), which added the forget → brain cascade and a forget queue. The derivative-forget path the source wants to extend is therefore brand new code (2 days old).

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: e087e3975a 2026-11-13 — feat(agent-memory-mixin): TASK-5666 (FEAT-892) — first commit of memory/user/
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: 0d7841f044 2026-11-15 — feat(agent-memory-mixin): TASK-5667 (FEAT-892) — store.py +564
- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  commit: 7ff476bcdc 2026-11-16 — fix(user-memory): cap extractor provenance at inferred, check evidence in-txn, direct claim query — extraction.py +43, store.py +26
- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  commit: ce17744896 2026-11-16 — fix(agent-memory-mixin): break parrot.clients import cycle in memory/user/extraction.py (issue:8a5983e509cf)
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: 326b005424, c48178416f 2026-11-16 — feat(user-memory-recall-e2e): TASK-5725, TASK-5729 (FEAT-904)
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: 08effee9b5 2026-11-16 — fix(user-memory): restore the claim-key filter in _knowledge_for_claim (issue:cb559d45d438)
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: 3997bbe36f 2026-12-01 — fix(user-memory): an unknown profile kind no longer fails profile() and recall()
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: d15a3e65de 2026-12-01 — feat(agent-brain): TASK-5825 (FEAT-889) — the user-memory forget reaches the brain pages its episodes derived (R7); touches user/store.py +48, unified/manager.py +59, episodic/store.py +40, agent_memory/toolkit.py +32, dream/eligibility.py +6
- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  commit: 06e66f86cc, a8ba53ad90, 3f659b21bc 2026-12-01 — fix(agent-brain): TASK-5826/5827 (FEAT-889) — forget-queue entries carry the queuing principal; queued forgets handed over without forgetting again; proof-based migration

## Notes

- Commit 3997bbe36f ("unknown profile kind no longer fails profile() and recall()") matters for adding a new kind such as `intention` or `past_intention`.
- [cross-lane: type=read, intent=read the forget queue and "proof-based migration" code in user/store.py (3f659b21bc) — it is the migration mechanism new tables would follow]
