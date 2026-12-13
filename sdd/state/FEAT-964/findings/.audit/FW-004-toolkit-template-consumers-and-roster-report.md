---
id: FW-004
query_id: Q004
type: wiki_related
intent: "Who references the sdd-coder toolkit template (installer, roster report, tests)."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-004 — Template has no typed edges; consumers are the installer report and pinned tests

## Summary

`wikitoolkit related` on the template returns only its parent directory (`contains`) — the graph
holds no `references` edges for the yaml. Consumers surfaced by the queries instead: the
installer's `_roster_report` loads the `sdd-coder` section through `load_toolkits_config`, probes
it statically and warns when fewer than two strong MCP seats are available; `test_roster.py`
pins the shipped template (two retry-capable strong seats); `examples/sdd-coder-mcp.yaml` is a
second copy of the config.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1925-1970
  symbol: `_roster_report`
  wiki: `sym:packages/ai-parrot/src/parrot/sdd/installer.py#_roster_report` (score 1.00)
  excerpt: |
    section = load_toolkits_config(root).toolkits.get("sdd-coder")
    roster = RosterConfig(seats=kwargs["roster"])
    results = asyncio.run(RosterProbe(smoke=None).probe(roster))
    strong = {(m.backend, m.model) for m in roster.complexity.strong_models}
    if len(strong_mcp) < 2:
        lines.append("warning: fewer than two strong MCP seats are available ...

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`
  lines: 24-54
  symbol: `roster`
  wiki: `file:packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` (score 0.71)
  excerpt: |
    roster:
      - {label: qwen, kind: mcp, backend: nova, model: qwen.qwen3-coder-480b-a35b-instruct}
    complexity:
      strong_models:
        - {canonical_model: gpt-5.6-terra, backend: codex, model: gpt-5.6-terra}

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py`
  lines: n/a
  symbol: `test_shipped_template_has_two_retry_capable_strong_seats`
  wiki: `sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py#test_shipped_template_has_two_retry_capable_strong_seats` (score 0.72)
  excerpt: |
    FEAT-588 AC-8: the default roster must not be the zero-retry roster.

- path: `examples/sdd-coder-mcp.yaml`
  lines: n/a
  symbol: `sdd-coder`
  wiki: `file:examples/sdd-coder-mcp.yaml` (score 0.71-0.92)
  excerpt: |
    # FEAT-549 — sdd-coder orchestration kernel as a local MCP toolkit.

## Notes

- Whether Ergo should also be a `complexity.strong_models` entry (eligible for complex/unknown
  tasks) is a policy decision the wiki cannot answer; the benchmark is the natural evidence.
- [cross-lane: type=grep, intent=other tests/docs that assert the template's seat list or count (labels qwen/gemini/codex-spark)]
