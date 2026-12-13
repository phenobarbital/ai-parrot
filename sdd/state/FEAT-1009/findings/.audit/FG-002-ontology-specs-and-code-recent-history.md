---
id: FG-002
query_id: Q031
type: git_log
intent: "Recent activity on the ontology agent / knowledge ontology code and FEAT-1007/1008 SDD files."
executed_at: 2026-12-11T01:20:00Z
duration_ms: 400
parent_id: null
depth: 0
---

# FG-002 — FEAT-1007 / FEAT-1008 specs and ontology code, last 30 days (origin/dev)

## Summary

13 commits, all 2026-12-09/10. Eleven are SDD-only: the FEAT-1007 spec was added, amended three
times, **rewritten** ("on guarded tools per turn") and approved on 2026-12-10; the FEAT-1008 spec was
added, amended and approved the same day. Only two commits touch code under
`packages/ai-parrot/src/parrot/knowledge/ontology/`, and both belong to the earlier `ontology-agent`
feature (TASK-6276/6277, 2026-12-09), not to FEAT-1007. The FEAT-1007 design is one day old.

## Citations

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  commit: `222f5c63ca` (2026-12-10) — "sdd: approve FEAT-1007 declarative ontology agent spec"
- path: `sdd/specs/declarative-ontology-agent.spec.md`
  commit: `502d7e6136` (2026-12-10) — "sdd: resolve invoke() and unguarded-grant questions for declarative-ontology-agent (FEAT-1007)"
- path: `sdd/specs/declarative-ontology-agent.spec.md`
  commit: `307d4f6a94` (2026-12-10) — "sdd: rewrite spec for declarative-ontology-agent on guarded tools per turn (FEAT-1007)"
- path: `sdd/specs/declarative-ontology-agent.spec.md`
  commits: `e4e3b7a73b` (resolve Q5 from the FEAT-1008 design), `66ed6aff51` (resolve open questions),
    `8a0635bb47` (add graph seed loader module), `4814d7d7b3` (add spec) — all 2026-12-10
- path: `sdd/specs/ontology-knowledge-planes.spec.md`
  commits: `882ebe6941` (resolve open questions and approve, FEAT-1008), `cd3245831c` (amend — reuse research applied),
    `37656bacdb` (add spec) — all 2026-12-10
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/`
  commit: `84e915c20d` (2026-12-09) — "feat(ontology-agent): TASK-6277 — SQLite ontology graph store backend and lazy factory"
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/`
  commit: `94618b421b` (2026-12-09) — "feat(ontology-agent): TASK-6276 — engine-committed coder deliverable"
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/`
  commit: `16bc3d66f8` (2026-12-10) — "ontology kb"

## Notes

- Task decomposition followed on dev: `71d87c45a4` (reserve 15 task ids, FEAT-1007), `96a593c96d`
  (add 15 tasks for FEAT-1007), `ba72a0567c` / `6b93897743` (11 tasks for FEAT-1008).
- [cross-lane: type=read, intent=check the "unguarded-grant" resolution in the FEAT-1007 spec (502d7e6136) — it decides whether a ToolGrant without guards, e.g. Roost find_agents, is allowed]
