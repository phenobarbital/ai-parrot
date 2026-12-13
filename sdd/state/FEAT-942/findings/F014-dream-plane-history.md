---
id: F014
query_id: Q061
type: git_log
intent: "Recent activity in the dream cycle (the gate replaces its clustering)."
executed_at: 2026-12-03T01:54:33Z
duration_ms: 400
parent_id: null
depth: 0
lane_ids: [FG-002]
---

# F014 — memory/dream: built in July (FEAT-390), reworked on 2026-12-01 by FEAT-889

## Summary

22 non-merge commits in 120 days, 21 of them on 2026-12-01 from FEAT-889 (agent-brain, 16 tasks, completed the same day) plus one unrelated model-name change on 2026-12-02. The plane itself dates from FEAT-390 (dream-cycle-brain-consolidation, 2026-07-30). FEAT-889 added `lease.py` (flock-based `SchedulerLease`), touched `eligibility.py`, and made the brain drain forgotten pages per tenant under the lease.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: 3ce2ccc6a5 2026-07-30 — feat(dream-cycle-brain-consolidation): TASK-1983 (FEAT-390) — Dream Models, Config & State Persistence (first commit)
- path: `packages/ai-parrot/src/parrot/memory/dream/lease.py`
  commit: e27f1dd3eb 2026-12-01 — feat(agent-brain): TASK-5810 (FEAT-889) — SchedulerLease with flock-based cross-process exclusivity; lease.py +74 (new file)
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: a28dac107f, 78c318dd1e, 8924ffe7d3, 8b5ef3a3f8, 5c0dad944d, c71ae9aae0 2026-12-01 — feat(agent-brain): TASK-5808, 5809, 5811, 5812, 5813, 5814 (FEAT-889)
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: 73f0252fc2 2026-12-01 — fix(agent-brain): FEAT-889 feature review fixes
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: 0e533b57f7 2026-12-01 — fix(agent-brain): TASK-5822 — mixin brain gets its own client and fails closed
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: 6bdb87be56, 657d7cd302 2026-12-01 — fix(agent-brain): TASK-5823 — brain directory names never collide; legacy raw-name brains are reported
- path: `packages/ai-parrot/src/parrot/memory/dream/eligibility.py`
  commit: d15a3e65de 2026-12-01 — feat(agent-brain): TASK-5825 — user-memory forget reaches derived brain pages; eligibility.py +6
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: ed9c8e4a8d, 63fa2ebbf6 2026-12-01 — fix(agent-brain): TASK-5824/5825 review fixes — brain drains forgotten pages; drain rechecks the lease, drains each tenant on its own
- path: `packages/ai-parrot/src/parrot/memory/dream/`
  commit: 723eb758bd 2026-12-02 — google deprecation models

## Notes

- `eligibility.py`, `scope.py`, `lease.py`, `service.py`, `toolkit.py` are FEAT-889-era; the source brainstorm (committed 2026-12-02) may describe the dream cycle as it was before FEAT-889.
- [cross-lane: type=read, intent=read sdd/specs/agent-brain.spec.md (FEAT-889) — it is the most recent contract for dream/ and is not in the plan]
