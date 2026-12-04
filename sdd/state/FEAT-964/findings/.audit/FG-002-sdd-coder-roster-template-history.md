---
id: FG-002
query_id: Q020
type: git_log
intent: "History of the roster template: how earlier seats were added and which tests moved with them."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-002 — Roster template history: seats are usually added as a template-only edit

## Summary

7 commits since the template was created on 2026-09-13 (TASK-3211). Seat changes are small and
mostly touch ONLY the template: `68fd3c0887` (luna → sol, + opus) changed no other file;
`97f41f0923` (second strong MCP seat) added the seat in both `roster` and
`complexity.strong_models` plus one regression test in `test_roster.py`. No commit in this history
co-changed `examples/sdd-coder-mcp.yaml` or any doc with the template.

## Citations

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`
  lines: 34-41
  symbol: `roster`
  excerpt: |
    commit 68fd3c0887 2026-10-17 feat(sdd-coder): replace luna with sol + add opus to strong seat roster
    -        - {label: gpt-5.6-luna, kind: mcp,   backend: codex,         model: gpt-5.6-luna}
    -        - {label: sonnet,      kind: native, model: sonnet}
    +        - {label: gpt-5.6-sol,  kind: mcp,   backend: codex,         model: gpt-5.6-sol}
    +        - {label: opus,         kind: native, model: opus}
    +        - {label: sonnet,       kind: native, model: sonnet}

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`
  lines: 49-54
  symbol: `complexity.strong_models`
  excerpt: |
    commit 68fd3c0887
    -          - {canonical_model: gpt-5.6-luna, backend: codex, model: gpt-5.6-luna}
    +          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
    +          - {canonical_model: opus-4, backend: native, model: opus}

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py`
  lines: null
  symbol: `test_shipped_template_has_two_retry_capable_strong_seats`
  excerpt: |
    commit 97f41f0923 2026-09-22 feat(fixgroup-47eb801095a6): TASK-3583 — ship a second strong MCP
    seat in the sdd-coder template — template +6, test_roster.py +24

Per-commit entries:

| SHA | Date | Message | Files |
|---|---|---|---|
| 723eb758bd | 2026-12-02 | google deprecation models | template +1/-1 among 35 files (gemini seat model ID bump; also `flows/dev_loop/catalog.py`, `flows/dev_loop/models/google_compat.py`, `observability/cost/pricing/google.json`) |
| 4920dd9ef8 | 2026-10-28 | fix(sdd-coder): apply RosterSeat.effort to native seats | template +4/-2 |
| 21b5d3e26d | 2026-10-27 | feat(sdd-coder): HOTFIX-sdd-coder-seat-effort-2 — resolve and apply per-seat effort | template +10 |
| 68fd3c0887 | 2026-10-17 | feat(sdd-coder): replace luna with sol + add opus to strong seat roster | template only |
| 97f41f0923 | 2026-09-22 | TASK-3583 — ship a second strong MCP seat | template + test_roster.py |
| 3b28f396ed | 2026-09-17 | fix(sdd-coder): ship FEAT-561 strong-model allowlist in the packaged roster template | template +19/-1 |
| 32fc04920f | 2026-09-13 | TASK-3211 — Packaged toolkit templates + .parrot/mcp-toolkits.yaml seeder | template created (+16) |

## Notes

- A seat becomes eligible for complex/unknown tasks only by ALSO being listed under
  `complexity.strong_models` (both precedents edit both blocks). Whether Ergo ships as a plain
  seat or a strong seat is a design decision the history does not make for us.
- The template is seeded into a per-machine `.parrot/mcp-toolkits.yaml` (TASK-3211 title); an
  already-seeded machine would not pick up a template change by itself.
  [cross-lane: type=grep, intent=find the seeder for .parrot/mcp-toolkits.yaml and whether it re-syncs an existing file when the packaged template changes]
- Two commits (4920dd9ef8, 21b5d3e26d) added the per-seat `effort` comment block, which states
  the nova backend ignores `effort` with a WARNING — consistent with Ergo's "fixed reasoning
  effort" on its model card.
