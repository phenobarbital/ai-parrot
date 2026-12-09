# TASK-6306: Documentation — wiki/outputs/a2ui-authoring-skill.md

**Feature**: FEAT-1002 — Catalog-driven A2UI authoring skill
**Spec**: `sdd/specs/a2ui-authoring-skill.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6303, TASK-6304, TASK-6305
**Assigned-to**: unassigned

---

## Context

Implements spec §10 Documentation (and the documentation deliverable of §3 Module 3) for
FEAT-1002 (`docs.policy: required`, `pages: [wiki/outputs/a2ui-authoring-skill.md]`,
`api_modules: [parrot_tools.a2ui_authoring]`). Provides operator and developer guidance using
`sdd/templates/techwiki-page.md` after all packaged assets, toolkit APIs, and `BasicAgent`
activation hooks are complete.

---

## Scope

**Ladder**: R7 · reuses `sdd/templates/techwiki-page.md` (spec §3 M3 documentation deliverable and §10). · est. ~70 documentation lines

- Create `wiki/outputs/a2ui-authoring-skill.md` following `sdd/templates/techwiki-page.md` frontmatter and required sections (`Purpose`, `Public API`, `Configuration & Parameters`, `Usage Examples`, `Gotchas`, `Related`).
- Document constructor and subclass `a2ui_authoring=True` activation on `BasicAgent` / `Agent` / `PandasAgent`, optional `ai-parrot-tools` and `ai-parrot-visualizations` dependencies, the on-demand skill/recipe workflow, the four recipe/example pairs (`widget`, `dashboard`, `infographic`, `adaptive-cards`), live catalog inspection (`a2ui_describe_catalog`), strict LLM-vs-TOOL and inline validation boundaries (`a2ui_validate_surface`), renderer capability declarations and limitations, error codes (`A2UI_CATALOG_UNKNOWN`, `A2UI_RENDERER_UNAVAILABLE`, `A2UI_WIRE_INVALID`, `A2UI_EXPECTED_CREATE`), and validation commands.
- Link the documented API module with `ref:parrot_tools.a2ui_authoring` and verify `parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .` passes.

**NOT in scope**: Implementing or modifying Python source or packaged skill assets (completed in TASK-6303, TASK-6304, TASK-6305), editing `wiki/_index.yaml`, adding generated API reference files, or copying live catalog schemas into the wiki page.

**Parallelism**: `parallel: true`. Documents the four bundled recipes/examples from TASK-6303, `A2UIAuthoringToolkit` and its four `a2ui_*` tools from TASK-6304, and `BasicAgent.a2ui_authoring` activation/lifecycle behavior from TASK-6305.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-authoring-skill.md` | CREATE | Operator and developer guide for the catalog-driven A2UI authoring skill and toolkit |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `c7381f0626` on 2026-12-09. Prospective imports created by prerequisite tasks must be re-verified against the delivered implementation before finalizing examples.

### Verified Imports
```python
# Documentation examples only — verify delivered signatures after TASK-6304 and TASK-6305 land.
from parrot.bots.agent import Agent, BasicAgent  # verified: packages/ai-parrot/src/parrot/bots/agent.py:41,1585
from parrot.bots.data import PandasAgent  # verified: packages/ai-parrot/src/parrot/bots/data.py:491
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53,171
# Created by TASK-6304:
from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit
```

### Existing Signatures to Use
```markdown
# sdd/templates/techwiki-page.md:1-40
Required frontmatter: title, summary
Required sections: Purpose, Public API (using `ref:<defining_module>`), Configuration & Parameters, Usage Examples, Gotchas, Related
```

### Does NOT Exist
- ~~`wiki/outputs/a2ui-authoring-skill.md`~~ — absent before this task.
- ~~UI toggle, declarative YAML agent-definition field, runtime hot-toggling, or catalog caching~~ — explicitly deferred in spec §1 Non-Goals; do not document them as implemented.
- ~~`enable_a2ui` flag or `AdaptiveCard` A2UI component~~ — do not exist; document `a2ui_authoring` and Adaptive Cards as a renderer target.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/outputs/a2ui-authoring-skill.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#Agent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#DEFAULT_CATALOG_ID",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#ProducerOrigin"
  ]
}
```

---

## Implementation Notes

- Read the completed `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` (TASK-6304), `packages/ai-parrot/src/parrot/bots/agent.py` (TASK-6305), and `SKILL.md` (TASK-6303) before writing examples so every symbol, parameter, and error code matches delivered code verbatim.
- Follow `sdd/templates/techwiki-page.md`: use `ref:parrot_tools.a2ui_authoring` in `## Public API` (keep class/function names in link labels only), relative links for sibling wiki pages (e.g. `a2ui-v1.md`, `a2ui-system-a-and-interactions.md`, `inline-a2ui-component-routing.md`, `infographic-recipes.md`), and never copy static schema dumps or hard-coded catalog version numbers.
- Store check logs under `artifacts/logs/FEAT-1002/`.
- No Delegation Contract is signed: final prose and code examples must reflect the delivered implementation from TASK-6303–TASK-6305.

### References in Codebase
- `sdd/templates/techwiki-page.md` — canonical page structure
- `wiki/outputs/a2ui-v1.md` — existing A2UI v1.0 documentation style and cross-link target
- `wiki/outputs/a2ui-system-a-and-interactions.md` — live phase gates and interaction model reference

---

## Implementation Blueprint

### Steps (in order)
1. Inspect the delivered assets (TASK-6303), `A2UIAuthoringToolkit` (TASK-6304), and `BasicAgent.a2ui_authoring` wiring (TASK-6305) — *why*: ensure every documented symbol, default, and error code is accurate.
2. Create `wiki/outputs/a2ui-authoring-skill.md` from `sdd/templates/techwiki-page.md` covering all §10 requirements — *why*: satisfy `docs.policy: required` and provide actionable operator documentation.
3. Run `parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .` — *why*: verify frontmatter, `ref:parrot_tools.a2ui_authoring`, and API module docstring rules pass.

### `wiki/outputs/a2ui-authoring-skill.md` (CREATE)
```markdown
---
title: Catalog-driven A2UI Authoring Skill
summary: Opt-in runtime skill and read-only catalog toolkit for authoring and validating Parrot A2UI surfaces.
---

# Catalog-driven A2UI Authoring Skill

## Purpose

<!-- FILL IN: explain opt-in runtime authoring capability, why live catalog inspection replaces static schema copies,
  and how it coexists with existing OutputMode.A2UI and SkillRegistryMixin — bounded by spec §1, §2, §10. -->

## Public API

- [`A2UIAuthoringToolkit`](ref:parrot_tools.a2ui_authoring) — Read-only package skill and live A2UI catalog/validation toolkit exposing `a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, and `a2ui_validate_surface`.
- [`BasicAgent`](ref:parrot.bots.agent) — Opt-in `a2ui_authoring: bool = False` flag inherited by `Agent` and `PandasAgent`.

## Configuration & Parameters

<!-- FILL IN: constructor/class `a2ui_authoring` semantics (strict bool, override rules, disabled zero-cost behavior),
  optional dependencies (`ai-parrot-tools`, `ai-parrot-visualizations`), `skill_max_tokens` forwarding, and deferred items —
  bounded by spec §2, §10. -->

## Usage Examples

<!-- FILL IN: copy-pasteable constructor (`Agent(..., a2ui_authoring=True)`), subclass (`class MyAgent(Agent): a2ui_authoring = True`),
  and `PandasAgent` examples, plus the on-demand agent tool workflow across the four recipes (`widget`, `dashboard`,
  `infographic`, `adaptive-cards`), live catalog guide/schema inspection, validation, and CLI test commands — bounded by spec §10. -->

## Gotchas

<!-- FILL IN: LLM-vs-TOOL origin boundary (`HtmlDocument`, linked descriptors, privileged actions), inline mode interaction
  restrictions, renderer capability declarations vs universal parity (`A2UI_RENDERER_UNAVAILABLE`), error codes
  (`A2UI_CATALOG_UNKNOWN`, `A2UI_WIRE_INVALID`, `A2UI_EXPECTED_CREATE`), tool-name collision failures, and
  no runtime hot-toggling — bounded by spec §2, §7, §10. -->

## Related

- [A2UI v1.0](a2ui-v1.md) — Core A2UI v1.0 wire protocol and catalog architecture.
- [A2UI System A & Interactions](a2ui-system-a-and-interactions.md) — Live phase gates and interaction vocabulary.
- [Inline A2UI Component Routing](inline-a2ui-component-routing.md) — Inline output restrictions and emitter-owned metadata.
- [Infographic Recipes](infographic-recipes.md) — Related narrative visualization guidance.
```
**Why this shape**: Matches `sdd/templates/techwiki-page.md` verbatim, binds `ref:parrot_tools.a2ui_authoring` for `techwiki check`, and covers every item mandated by spec §10.

### FILL IN checklist
- [ ] `wiki/outputs/a2ui-authoring-skill.md` — replace all five `<!-- FILL IN: ... -->` sections with complete, accurate documentation verified against delivered code; bounded by spec §10 & AC11.

---

## Acceptance Criteria

- [ ] `wiki/outputs/a2ui-authoring-skill.md` exists with valid `title`/`summary` frontmatter and all `sdd/templates/techwiki-page.md` sections populated with zero placeholders (AC11).
- [ ] Covers constructor/class examples, optional dependencies, on-demand workflow, four recipes, live catalog inspection, LLM-vs-TOOL and inline restrictions, renderer limitations, error handling, and validation commands (§10).
- [ ] Includes `ref:parrot_tools.a2ui_authoring` and relative sibling wiki links without duplicating catalog schema tables or documenting deferred features as implemented (§10, AC8).
- [ ] `parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .` exits 0 (AC11).

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .`

---

## Test Specification

Run `parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .` and verify every example import path, parameter name, error code, and relative wiki link matches the delivered implementation from TASK-6303–TASK-6305.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug a2ui-authoring-skill --feature-id FEAT-1002`)
2. **Read the spec** at `sdd/specs/a2ui-authoring-skill.spec.md` for full context
3. **Check dependencies** — confirm `TASK-6303`, `TASK-6304`, and `TASK-6305` are `"done"` in `sdd/tasks/index/a2ui-authoring-skill.json`
4. **Verify delivered APIs** — inspect the completed toolkit, assets, and `BasicAgent` changes before writing examples
5. **Update status** in `sdd/tasks/index/a2ui-authoring-skill.json` → `"in-progress"` and commit only the index
6. **Implement** — write `wiki/outputs/a2ui-authoring-skill.md` from the Implementation Blueprint, removing all `<!-- FILL IN: -->` markers
7. **Verify** — run the Validation Commands (`parrot sdd techwiki check ...`)
8. **Commit the code** — stage only `wiki/outputs/a2ui-authoring-skill.md`
9. **Close the task** with `parrot sdd task close TASK-6306 a2ui-authoring-skill verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6306
- Feature: a2ui-authoring-skill
- Implementation SHA: e1db13d93e1f0d8d4c1502729059d0b6944f6199
- Closed at (UTC): 2026-12-09T19:56:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 243s · Tokens: n/a |
