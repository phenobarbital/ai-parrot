---
id: F025
query_id: Q011
type: read
intent: "Design intent of FSRS dynamics and its stated scope (is user memory excluded?)."
executed_at: 2026-12-03T02:18:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-010]
---

# F025 — FEAT-571 spec (approved): FSRS covers `episode` and `brain` refs only; "a fourth memory subsystem" and "a per-principal bitemporal profile plane" are its non-goals

## Summary

`sdd/specs/memory-dynamics.spec.md` (FEAT-571, approved, 492 lines; read 22-156). `MemoryRef.kind` is `episode` or `brain` — user knowledge has no FSRS ref kind, so the source's rule "FSRS no se aplica a esquemas ni intenciones" holds by construction as long as the new records never become a `MemoryRef`; the deliverable is a guard test, not a code change in `dynamics/`. Ownership: M1/M2/M3/M5/M6 moved to FEAT-892, M4 (brain page state, versions, lineage, promotion, re-distillation) stays with FEAT-889 phase 2 and is still gated. Non-goals that bear on FEAT-942: "a fourth memory subsystem" and "a per-principal bitemporal profile plane". Useful precedents: review admission is evidence-gated in code ("No signal means no review"), receipts are `applied/duplicate/pending/ignored`, lineage traversal is bounded (32) with cycle rejection, and "inherited … priors only; summed source review counts are not evidence".

## Citations

- path: `sdd/specs/memory-dynamics.spec.md`
  lines: 22-29
  symbol: `ownership-amendment`
  excerpt: |
    Pending M1, M2, M3, M5 and M6 ownership transfers to FEAT-892 — Agent Memory ...
    M4 remains exclusively with FEAT-889 — Agent Brain phase 2. G1–G4 and M0 task history, reported evidence
    and gate verdicts remain unchanged; every unaccepted gate and release condition in this specification remains blocked.

- path: `sdd/specs/memory-dynamics.spec.md`
  lines: 48-50
  symbol: `non-goals`
  excerpt: |
    Provider-client changes; conversation-history ownership/compaction changes; a fourth memory subsystem;
    skill usefulness scoring; a per-principal bitemporal profile plane; autonomous rehearsal probes.

- path: `sdd/specs/memory-dynamics.spec.md`
  lines: 97
  symbol: `MemoryRef`
  excerpt: |
    | `MemoryRef` | namespace, kind (`episode` or `brain`), stable ID, content version. A bare page ID is insufficient across brain stores. |

- path: `sdd/specs/memory-dynamics.spec.md`
  lines: 152-154
  symbol: `lineage`
  excerpt: |
    Store provenance from episodes to page versions and supersession lineage; bound traversal, reject cycles,
    and avoid double review application through episode/page aliases.
    Inherited maximum stability/mean difficulty are candidate priors only; summed source review counts are not evidence that the new page was reviewed.
    ... Re-distillation ... must discover eligible old episodes despite the existing created-at collection watermark.

- path: `sdd/specs/memory-dynamics.spec.md`
  lines: 43
  symbol: `review-admission`
  excerpt: |
    - A review requires delivered memory, attribution and a verified outcome. No signal means no review. Access only updates access bookkeeping.

## Notes

- Two approved specs (FEAT-571 line 50, FEAT-892 line 54) name a bitemporal profile plane as a NON-GOAL. The source's `UserSchema` proposes `valid_from/valid_to/created_at/retracted_at` "Bi-temporal (Graphiti)" and a new schema/intention plane. This is not a blocker — non-goals scope those features, not future ones — but FEAT-942 must state explicitly that it amends/extends that boundary, and justify the temporal columns (or drop to the existing `valid_from`/`expires_at` + revision chain, which FEAT-892 line 187 says implies "no full bitemporal plane").
- "A fourth memory subsystem" is the same kind of boundary: the source's Option A puts schemas/intentions inside `memory/user` (same store, same scope), which is the reading that stays within it.
- FEAT-571 line 154 conflicts with the source's stage-1 watermark triage for the BRAIN side: phase-2 re-distillation must find old episodes behind the watermark, so the gate cannot be the only collector.
- FEAT-571 candidate ranking multiplies relevance × retrievability; "User candidates do not carry an FSRS grade" (FW-011) — schemas and intentions must be packed like user candidates.
