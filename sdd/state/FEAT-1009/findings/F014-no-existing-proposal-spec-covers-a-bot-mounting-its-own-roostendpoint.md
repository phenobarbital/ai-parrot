---
id: F014
query_id: Q008
type: wiki_query
intent: "Find any existing proposal/spec on governed delegation or Roost-in-bots to avoid duplicating work."
executed_at: 2026-12-11T01:30:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-006]
---

# F014 — No existing proposal/spec covers a bot mounting its own RoostEndpoint or governed delegation

## Summary

Three wiki queries ("bot mounts RoostEndpoint delegation governed", "roost endpoint bot wiring AbstractBot",
"roost subprotocol local inter-agent spec"), filtered to the ai-parrot namespace, returned no proposal, brainstorm
or spec about a bot/agent owning a `RoostEndpoint` or about ontology-governed delegation. The closest hits are the
registry advert (`BotMetadata`, which carries the `roost` advertisement), the completed Matrix-crew task
`TASK-5247` ("Roost wake adapter and opt-in endpoint factory seam"), the FEAT-747 task index
(`sdd/tasks/index/local-inter-agent.json`) and the example agent's `CompanyOntologyAgent._discover_strategies`.
The directory listing of `sdd/proposals` + `sdd/specs` filtered by `roost|squawk|delegat` shows only
`expert-model-override-and-roost-trace` (FEAT-790, trace ids), `expert-stages-and-delegation`,
`tool-call-delegate` (FEAT-590, whose `delegate` vocabulary FEAT-747 explicitly keeps separate) and
`delegated-auth-connections` — none is this feature.

## Citations

- path: `packages/ai-parrot/src/parrot/registry/registry.py`
  lines: null
  symbol: `BotMetadata`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/registry/registry.py#BotMetadata` (score=1.00, "Metadata about a discovered Bot or Agent.")

- path: `packages/ai-parrot/src/parrot/registry/registry.py`
  lines: null
  symbol: `AgentRegistry.find_capability`
  wiki_page_id: `sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.find_capability` (score=0.03, "Perform deterministic capability lookup with optional caller grant filtering.")

- path: `sdd/tasks/completed/TASK-5247-matrix-crew-roost-wake-adapter.md`
  lines: null
  symbol: TASK-5247
  wiki_page_id: `file:sdd/tasks/completed/TASK-5247-matrix-crew-roost-wake-adapter.md` (score=0.71, "Matrix crew — Roost wake adapter and opt-in endpoint factory seam")

- path: `sdd/tasks/index/local-inter-agent.json`
  lines: null
  symbol: FEAT-747 per-spec index
  wiki_page_id: `file:sdd/tasks/index/local-inter-agent.json` (score=1.00)

- path: `agents/ontology_agent.py`
  lines: null
  symbol: `CompanyOntologyAgent._discover_strategies`
  wiki_page_id: `sym:agents/ontology_agent.py#CompanyOntologyAgent._discover_strategies` (score=1.00, "Expose only the governed graph branch, regardless of attached bot services.")

- path: `packages/ai-parrot/tests/registry/test_remote_kind.py`
  lines: null
  symbol: `test_remote_entry_advertises_its_roost_capabilities`
  wiki_page_id: `sym:packages/ai-parrot/tests/registry/test_remote_kind.py#test_remote_entry_advertises_its_roost_capabilities` (score=0.08, "register_remote mirrors the roost block into the capability index, replacing stale entries.")

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 56
  symbol: FEAT-747 Non-Goal (delegate vocabulary)
  excerpt: |
    - The FEAT-590 tool-call-delegate nodes and their `delegate` vocabulary — Roost's cfp origin tool is
      named `call_for_proposals`, never `delegate`.

## Notes

- Absence finding: no same-topic document to extend or collide with; FEAT-1009 is a new document.
- Naming caution from FEAT-747 line 56: "delegate" is FEAT-590 vocabulary; a YAML section or group literally
  named `delegates:` / `delegation` (as the source suggests) overlaps that term.
- `CompanyOntologyAgent._discover_strategies` "expose[s] only the governed graph branch, regardless of attached
  bot services" — the example agent deliberately hides non-governed capabilities, so Roost tools must enter
  through the governed bundle, not as global agent tools.
- [cross-lane: type=grep, intent=any `roost` attribute/hook on AbstractBot/BotManager (`_roost`, `roost_endpoint`, `roost=`) — plan Q024]
