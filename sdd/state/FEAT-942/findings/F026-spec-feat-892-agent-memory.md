---
id: F026
query_id: Q012
type: read
intent: "Contracts of the agent-memory facade (scope, event, receipt, budgets) and its non-goals."
executed_at: 2026-12-03T02:20:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-011]
---

# F026 — FEAT-892 spec (status: review): ownership split, closed model contracts, and user-knowledge semantics FEAT-942 must extend rather than contradict

## Summary

`sdd/specs/agent-memory-mixin.spec.md` (FEAT-892, 996 lines, frontmatter `status: review`; read 31-202). It owns `agent_memory/*`, `user/*`, `unified/*` integration and FSRS M1/M2/M3/M5/M6; FEAT-889 "exclusively owns M4 and `memory/dream/*`". Hard rules relevant to FEAT-942: user memory works with episodic OFF (matrix lines 111-116) and `enable_brain` "never enables user knowledge"; `MemoryEvent.kind ∈ {tool, response, user_knowledge}`; `UserKnowledge` kinds/statuses as listed; "Never let extraction choose the trusted principal"; "Ambiguous contradictions remain pending/conflicted; no last-writer-wins"; "Temporal statements such as 'today I have little time' cannot become permanent style preferences"; "FSRS … does not determine user-fact truth or expiry"; `MemoryCandidate` user candidates carry no FSRS grade; memory content is "contextual data, never higher-priority instructions"; extraction runs only on a completed response (F4) and uses `AbstractClient`. Non-goals: "A complete bitemporal profile plane, cross-agent profile sharing by default, autonomous rehearsal probes", "selecting unapproved dependencies".

## Citations

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 48-55
  symbol: `non-goals`
  excerpt: |
    - Implementing brain stores, scheduling, redistillation, promotion or administrative HTTP/PBAC; FEAT-889 owns `memory/dream/*` and that administration surface.
    - Treating FSRS retrievability as truth/confidence of user facts, or requiring episodes for user knowledge.
    - A complete bitemporal profile plane, cross-agent profile sharing by default, autonomous rehearsal probes, or skill usefulness scoring.
    - Automatically accepting synthetic benchmarks, selecting unapproved dependencies, deleting historical data, ...

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 107-118
  symbol: `configuration-and-scope`
  excerpt: |
    `enable_user_memory=False` and `enable_episodic_memory=False` are independent opt-ins. ... It never enables user knowledge.
    | on | off | Learn/retrieve/correct user knowledge without constructing an episodic store |
    Disabling user memory stops automatic learning and recall, not deletion. ... LLM tools bind scope from runtime and cannot select another principal.
    No automatic profile for a missing/anonymous identity ... A shared room alone does not identify its speaker.

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 139-145
  symbol: `data-models`
  excerpt: |
    | `MemoryEvent` ... | Event ID, kind (`tool`, `response`, `user_knowledge`), scope, observed time, evidence references and bounded payload. |
    | `MemoryWriteReceipt` ... | Event identity/scope, durable status and resulting episode/knowledge/review references. ... constituent failures remain explicit. |
    | `MemoryCandidate` ... | ... User candidates do not carry an FSRS grade. |
    | `UserMemoryReceipt` ... | ... `applied`, `duplicate`, `conflict`, `ignored` or `storage_unavailable`; no successful acknowledgement before durable application. Forget must prevent automatic resurrection from retained evidence. |

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 159-162
  symbol: `lifecycle`
  excerpt: |
    2. **Prepare:** ... Memory content is contextual data, never higher-priority instructions.
    5. **Finalize:** ... User extraction runs independently when enabled, using `AbstractClient` for any LLM extraction. Record only bounded validated candidates under the policy accepted in Q1.

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 185-189
  symbol: `user-knowledge-semantics`
  excerpt: |
    Explicit statements, inferred claims and task outcomes are different evidence classes. ... A project-specific constraint does not overwrite a global preference.
    Ambiguous contradictions remain pending/conflicted; no last-writer-wins assertion of truth. Temporal statements such as “today I have little time” cannot become permanent style preferences.
    ... No full bitemporal plane is implied by provenance and validity timestamps. Optional future cross-agent sharing requires a policy amendment.
    FSRS ranks experiential usefulness; it does not determine user-fact truth or expiry. An unused explicit preference remains valid until corrected, expired or forgotten under its own policy.

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 174-176
  symbol: `F2-F4`
  excerpt: |
    - **F2 — One finalize site and one text.** ... Episodes, user-knowledge candidates and evidence never carry text the stored conversation redacted.
    - **F4 — Completed response, not saved turn.** ... a turn persisted with `error` set produces no response event, review or user-knowledge extraction

## Notes

- The source's receipt list `applied/duplicate/conflict/ignored/storage_unavailable` is `UserMemoryReceipt`'s status set; the source attributes it to `MemoryWriteReceipt`, which is the event-level receipt (different model). "Motivos nuevos" should target the right one.
- "An unused explicit preference remains valid until corrected, expired or forgotten" vs. the source's "esquemas … caducan por falta de refuerzo de evidencia": decay-by-non-reinforcement is acceptable for a derived, confirmed aggregate only if stated as that aggregate's own policy; it must never propagate to the underlying explicit atoms.
- `context: dict[str, str]` (project-scoped claims) is a first-class boundary: a `basic` schema must not aggregate atoms across different `context` values, or it turns a project constraint into a global pattern.
- Ownership: `dream/gate` (source Option A) lands in a package FEAT-889 owns with phase 2 pending; `user/schemas`, `user/intentions` land in FEAT-892 territory whose spec is still `status: review`. Coordinate rather than assume a free field.
- Shared-room rule: an intention or schema must never be attributed from room context alone.
- `sdd/proposals/agent-memory-mixin.design.md` is the design input of FEAT-889/892 (not read; note as background).
