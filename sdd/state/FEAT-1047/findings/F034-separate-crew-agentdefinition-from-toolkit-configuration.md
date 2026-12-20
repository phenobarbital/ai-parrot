---
id: F034
query_id: Q034
type: read
intent: "Separate crew AgentDefinition from toolkit configuration"
executed_at: 2026-12-18T23:31:14Z
duration_ms: 0
parent_id: F031
depth: 2
---

# F034 — Separate crew AgentDefinition from toolkit configuration

## Summary

Crew agents accept generic config and tool names while forbidding extra top-level fields. Avoid assuming a new crew field.

## Citations

- path: `packages/ai-parrot/src/parrot/models/crew_definition.py`
  lines: 38-71
  symbol: `AgentDefinition`
  excerpt: |
    class AgentDefinition(BaseModel):

## Notes

Repository snapshot during research.
