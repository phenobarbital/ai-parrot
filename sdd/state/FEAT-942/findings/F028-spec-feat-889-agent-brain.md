---
id: F028
query_id: Q010
type: read
intent: "Follow-up from FW-009/FW-004: the spec that now owns memory/dream/* (FEAT-889) — scope, non-goals and pending phase 2."
executed_at: 2026-12-03T02:24:00Z
duration_ms: 0
parent_id: FW-009
depth: 1
lane_ids: [FW-013]
---

# F028 — FEAT-889 spec (approved): sole owner of `memory/dream/*`; per-user brains are a non-goal; phase 2 (M8 page state/lineage, M9 dynamics in the cycle) is still pending in the same files

## Summary

`sdd/specs/agent-brain.spec.md` (FEAT-889, approved, 1066 lines; read 15-90 + outline). It re-scoped the FEAT-390 brain to `(tenant, agent)`, added eligibility (Module 2), runner privacy (Module 3), lease/scheduler (Module 4), `BrainService` facade (Module 5) and the PBAC admin toolkit (Module 6). The stated reason M4 moved here: "so that the `memory/dream/` package has a single owner". Non-goals: "User memory (`enable_user_memory`, `UserKnowledge`)", "Per-user brains. The scope is `(tenant, agent)`; knowledge about one person is user memory", multi-host brain storage. Phase 2 — Module 8 (page state, versions, lineage) and Module 9 (dynamics in the cycle, re-distillation) — is gated on FEAT-571 gates and edits `runner.py`/`brain.py`/`models.py`. The facade rule: the integration layer "does not construct stores, runners or schedulers"; it calls only `start`, `stop`, `search`, `forget_derived`.

## Citations

- path: `sdd/specs/agent-brain.spec.md`
  lines: 55-58
  symbol: `single-owner`
  excerpt: |
    M4 is undecomposed and edits the same files as the six fixes above. The owner decided to move M4 into this spec so that the
    `memory/dream/` package has a single owner.

- path: `sdd/specs/agent-brain.spec.md`
  lines: 62-69
  symbol: `goals`
  excerpt: |
    - A brain that any agent can turn on and that is safe to leave on: scoped by the tenant of the
      request, fed only by episodes that carry evidence, free of personal data, with one scheduler per agent across worker processes.
    - One facade (`BrainService`) is the only thing the integration layer needs to know. The mixin does not construct stores, runners or schedulers.

- path: `sdd/specs/agent-brain.spec.md`
  lines: 76-82
  symbol: `non-goals`
  excerpt: |
    - User memory (`enable_user_memory`, `UserKnowledge`), and FEAT-571 M1, M2, M3, M5 and M6.
    - Brain storage shared between hosts or containers. ... the scheduler lease in this spec is single-host by construction.
    - Per-user brains. The scope is `(tenant, agent)`; knowledge about one person is user memory.
    - Promotion to a wiki shared between agents, in Phase 1.

- path: `sdd/specs/agent-brain.spec.md`
  lines: 519-528
  symbol: `phase-2-modules`
  excerpt: |
    ### Module 8 (Phase 2): Page state, versions and lineage — from FEAT-571 M4 / G4
    ### Module 9 (Phase 2): Dynamics in the cycle — from FEAT-571 M4 / G1

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 126
  symbol: `brain-integration-boundary`
  excerpt: |
    The integration calls only `start`, `stop`, `search` and `forget_derived`; it never builds a store, runner or scheduler directly.

## Notes

- Architectural consequence for FEAT-942: the source bundles two different gates under one name.
  (a) Brain gate — episodes → wiki pages, lives in `memory/dream/`, owner FEAT-889, collides with pending phase-2 Modules 8/9 on `runner.py`. Should be delivered as a change coordinated with (or sequenced after) FEAT-889 phase 2, behind `BrainService`.
  (b) User-schema induction — active `UserKnowledge` atoms → `UserSchema`, keyed `(tenant, agent, user)`, must run with brain AND episodic disabled. It cannot live under `memory/dream/` (non-goal "User memory", "Per-user brains") nor depend on `<brain_root>/dream.lock`.
  A shared, pure `ConsolidationGate` core (triage/dedup/cluster/admission/budget + `GateReceipt`) in a neutral module with two adapters satisfies both; "`DreamScheduler` → `ConsolidationGate` → … `SchemaInductionRunner` → `IntentionExpiryRunner`" as one nightly chain (source, Internal Behavior) does not.
- The source's build order "Primero `ConsolidationGate`" hits the most contended files first; the intention store (pure `memory/user`, no dream dependency) is the least contended.
- Whether FEAT-889 phase 2 is in flight is a git-lane question. [cross-lane: type=git_log, intent=state of FEAT-889 phase 2 (Modules 8/9) — open tasks in sdd/tasks/index/agent-brain.json or unmerged feat-FEAT-889 branches touching memory/dream/]
