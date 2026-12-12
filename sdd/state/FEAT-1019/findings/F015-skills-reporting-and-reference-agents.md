---
id: F015
query_id: Q013
type: wiki_page
intent: "Skills system for bundled methodology skills; existing report/infographic composition; reference analytical agents (Q011, Q013, Q018)."
executed_at: 2026-12-12T01:20:00Z
duration_ms: 0
parent_id: null
depth: 2
merged_from: [FW-009]
---

# F015 — The methodology layer (composite SKILL.md + `/trigger`), report composition (InfographicToolkit / recipes / authoring mixin) and a reference analytical-agent composition (Porygon, TROC Finance) all exist

## Summary

`wiki/skills/skills.md` documents composite skills (`{dir}/{name}/SKILL.md` + assets), two-tier loading (static `<available_skills>` index, on-demand body), `/trigger` middleware and `SkillRegistryMixin`; frontmatter requires `name`, `description`, `triggers`, and the body is **capped at 1500 tokens by default** (`skill_max_tokens` per agent → `SKILL_MAX_TOKENS` → 1500). `wiki/bots/pandas-agent-capabilities.md` describes the production pattern `class Porygon(SkillRegistryMixin, EpisodicMemoryMixin, PandasAgent)` with DatasetManager, Working Memory, WhatIf, Infographic and Database toolkits. For reporting, the report-builder inventory lists `InfographicToolkit` (FEAT-197), the recipe layer `parrot/outputs/a2ui/recipes/` (FEAT-324), `InfographicAuthoringMixin` + `SectionDescriptor` with ArtifactStore persistence (FEAT-326), a deterministic render endpoint (FEAT-327) and dual HTML + A2UI emission (FEAT-527). FEAT-931 (16/16, 2026-12-02) added the opt-in dataset router and request-only tools to PandasAgent.

## Citations

- path: `wiki/skills/skills.md`
  symbol: `Skill layouts`
  wiki_page_id: file:wiki/skills/skills.md (score 0.60)
  excerpt: |
    | Composite | `{dir}/{name}/SKILL.md` plus adjacent files | `parse_skill_directory` |
    The parser counts the body with `cl100k_base` ... The default is `1500` tokens. Cap precedence is the agent's
    `skill_max_tokens` when set, then deployment `SKILL_MAX_TOKENS`, then the `1500` fallback.


- path: `packages/ai-parrot/src/parrot/skills/mixin.py`
  symbol: `SkillRegistryMixin`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin (score 0.92)
  excerpt: |
    SkillRegistryMixin — Mixin to add skill registry capabilities to AbstractBot.


- path: `wiki/bots/pandas-agent-capabilities.md`
  symbol: `Anatomy of an analytical agent`
  wiki_page_id: file:wiki/bots/pandas-agent-capabilities.md
  excerpt: |
    @register_agent(name="porygon", at_startup=True)
    class Porygon(SkillRegistryMixin, EpisodicMemoryMixin, PandasAgent):
    | Specialized toolkits | WorkingMemoryToolkit, WhatIfToolkit, InfographicToolkit, DatabaseToolkit |


- path: `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py`
  symbol: `InfographicAuthoringMixin.publish_recipe`
  wiki_page_id: sym:…/infographic_authoring.py#InfographicAuthoringMixin.publish_recipe (score 0.47)
  excerpt: |
    Publish a descriptor as a deterministic FEAT-324 recipe (tier 2).


- path: `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py`
  symbol: `InfographicAuthoringMixin.generate_infographic`
  excerpt: |
    Build a one-shot (tier-1) infographic from the section descriptor.


- path: `wiki/outputs/report-builder/inventory/P4-parrot-prior-art.md`
  symbol: `Takeaway`
  wiki_page_id: file:wiki/outputs/report-builder/inventory/P4-parrot-prior-art.md (score 1.00)
  excerpt: |
    ai-parrot already has most of the engine a report builder needs. It has the A2UI v1.0 wire with three catalogs,
    deterministic recipes (dataset → registered transformer → layout), a persisted, shareable and refreshable
    surface store (`navigator.ui_surfaces`), linked (live-data) surf...


- path: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
  symbol: `FEAT-931`
  wiki_page_id: file:sdd/specs/pandas-agent-latency-and-dataset-router.spec.md
  excerpt: |
    Feature Specification: PandasAgent Latency Reduction & Optional DatasetManager Router
    api_modules: parrot.bots.data, parrot.clients.google.client, parrot.tools.dataset_manager.tool, parrot.tools.manager


- path: `sdd/tasks/index/pandas-agent-latency-and-dataset-router.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-931","completed_at":"2026-12-02T00:47:10+00:00","n":16,"status":{"done":16}}

## Notes

<!-- from FW-009 -->
- **Reuse (zero new framework code)**: the report's "methodology layer as SKILL.md skills" = six composite skill directories shipped with the agent (`summarize-dataset`, `explain-metric-change`, `compare-groups`, `forecast-series`, `detect-anomalies`, `ab-test-readout`). **Constraint**: the default body cap is 1500 tokens, not the report's "<5k tokens / 500 lines" — skills must be terse with procedures in assets (`read_skill_asset`), or the agent sets `skill_max_tokens`.
- **Reuse**: `DataAnalystAgent` = `SkillRegistryMixin` (+ optionally `InfographicAuthoringMixin`) over `PandasAgent`, the Porygon pattern. No new agent base class is evidenced as necessary.
- **Reuse**: `compose_report(output="a2ui"|"infographic")` of the report = `InfographicToolkit` / `InfographicAuthoringMixin`. What is **new** is only the typed `Finding` (claim ↔ cited values) and the numeric Verifier.
- FEAT-931's router decides per turn whether data tools are injected; any new analysis toolkit must be part of the routed "data tools" bundle or the router will drop it on non-data turns (**integration risk**).
- [cross-lane: type=grep, intent=where Porygon/TROC agents live (agents/porygon.py is outside packages/?) and whether a skills dir convention `AGENTS_DIR/{agent_id}/skills/` is the only way to bundle skills with a packaged agent class]
