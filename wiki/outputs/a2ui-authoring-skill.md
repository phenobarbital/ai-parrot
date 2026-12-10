---
title: Catalog-driven A2UI Authoring Skill
summary: Opt-in runtime skill and read-only catalog toolkit for authoring and validating Parrot A2UI surfaces.
---

# Catalog-driven A2UI Authoring Skill

## Purpose

Enable `a2ui_authoring` when an agent needs to compose a widget, dashboard, infographic, or A2UI surface for
Adaptive Cards delivery. The capability adds four read-only tools and a short prompt bootstrap; it does not change
the agent's output mode, force every response to use A2UI, or grant permission to publish or execute a surface.

The packaged skill explains the authoring workflow on demand. Catalog guidance, schemas, phase gates, and renderer
capabilities are read from the live local registrations, so the agent does not rely on a copied schema or a
hard-coded catalog version. This dedicated package skill coexists with `SkillRegistryMixin` skills and tenant views
without replacing or mutating their registries.

## Public API

- [`A2UIAuthoringToolkit`](ref:parrot_tools.a2ui_authoring) — Read-only package skill and live A2UI
  catalog/validation toolkit exposing `a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, and
  `a2ui_validate_surface`.
- [`BasicAgent`](ref:parrot.bots.agent) — Defines the opt-in `a2ui_authoring: bool = False` setting inherited by
  `Agent` and `PandasAgent`.

## Configuration & Parameters

Install `ai-parrot-tools` wherever an enabled agent runs. A renderer is not needed to author or validate a surface;
install `ai-parrot-visualizations[a2ui]` only when that process must inspect or use the A2UI renderer backends
(`ai-parrot-visualizations[a2ui-pdf]` is required for PDF rendering).

```bash
uv add ai-parrot-tools
uv add 'ai-parrot-visualizations[a2ui]'
```

`a2ui_authoring` must be a real `bool`. A constructor value overrides a subclass default, including an explicit
`False`; strings such as `"false"`, integers, and `None` raise `ValueError`. During `configure()`, an enabled agent
lazily loads one toolkit, registers its four tools, and adds the prompt bootstrap. Disabled agents perform no
`parrot_tools` import, skill read, tool registration, or prompt mutation. If the agent has a `skill_max_tokens`
attribute, its value is forwarded when the packaged skill is parsed.

Tool-name collisions, a missing `ai-parrot-tools` installation, and missing, invalid, or oversized packaged assets
fail configuration without partially registering the toolkit. UI/declarative toggles, runtime hot-toggling, catalog
caching, and automatic dependency installation are not supported.

## Usage Examples

Constructor activation works for `BasicAgent`, `Agent`, and `PandasAgent`; the normal application lifecycle must
still call `configure()`:

```python
from parrot.bots.agent import Agent, BasicAgent
from parrot.bots.data import PandasAgent

basic = BasicAgent(name="surface-author", a2ui_authoring=True)
agent = Agent(name="dashboard-author", a2ui_authoring=True)
analyst = PandasAgent(name="data-author", dataframes={}, a2ui_authoring=True)

await agent.configure()
```

A subclass can make authoring its default. An explicit constructor value can still disable it for one instance:

```python
from parrot.bots.agent import Agent


class AuthoringAgent(Agent):
    a2ui_authoring = True
    skill_max_tokens = 2_000


enabled = AuthoringAgent(name="author")
disabled = AuthoringAgent(name="plain-text-only", a2ui_authoring=False)
```

The agent-facing workflow is deliberately on demand:

1. Call `a2ui_load_skill(name="parrot-a2ui-authoring")`.
2. Call `a2ui_describe_catalog(detail="guide")` for current components, restrictions, and the schema hash.
3. Read one recipe and its matching example with `a2ui_read_skill_asset`:

   | Presentation | Recipe | Example | Use it for |
   |---|---|---|---|
   | Widget | `widget.md` | `widget.json` | One metric or question with an honest unit, period, and empty-data state. |
   | Dashboard | `dashboard.md` | `dashboard.json` | Overview-to-detail composition over compatible datasets. |
   | Infographic | `infographic.md` | `infographic.json` | A short evidence-led narrative with hierarchy and visible attribution. |
   | Adaptive Cards | `adaptive-cards.md` | `adaptive-cards.json` | Compact A2UI source intended for the `adaptive_cards` renderer. |

4. If a field or reference remains unclear, call `a2ui_describe_catalog(detail="schema")`; do not fetch a model-
   supplied catalog URI or treat an example as newer than the live contract.
5. Compose one full current-wire `createSurface` envelope from already computed data, then call
   `a2ui_validate_surface(envelope=surface, inline=True)` for an inline destination or use `inline=False` for a
   full surface. Repair reported issues and validate again, for at most two repair attempts.
6. Pass the validated A2UI envelope to the existing authorized output path. For Adaptive Cards, inspect declared
   support first with `a2ui_describe_catalog(renderer="adaptive_cards")`; the input and validated result remain
   A2UI, not Adaptive Card JSON.

Validate this documentation and its API links from the repository root:

```bash
parrot sdd techwiki check --spec sdd/specs/a2ui-authoring-skill.spec.md --root .
```

## Gotchas

- `a2ui_validate_surface` always validates as `ProducerOrigin.LLM`. It has no `origin` parameter, and wrapping
  model-authored JSON in a tool call never grants TOOL-origin privileges. `HtmlDocument`, linked descriptors, and
  privileged actions must go through an already-authorized deterministic builder.
- Validation accepts exactly one full `createSurface` envelope. Bare components, legacy envelopes, updates,
  deletes, and function-call messages fail. It validates structure only; it does not repair, render, execute,
  persist, publish, or deliver content.
- Set `inline=True` for inline authoring. Inline interactions are forbidden, and the actual producer and output-path
  validators remain authoritative even after this advisory check succeeds.
- Renderer inspection returns declarations only and never instantiates a renderer. The supported names are
  `interactive-html`, `ssr_html`, `pdf`, and `adaptive_cards`. Capabilities do not promise universal parity, an
  empty component-support declaration does not mean all components are supported, and the declaration does not
  describe a separately deployed browser client. Preserve important meaning when a renderer degrades a component.
- `A2UI_CATALOG_UNKNOWN` means the requested catalog is not locally registered; no network fallback occurs.
  `A2UI_RENDERER_UNAVAILABLE` means the selected optional renderer backend cannot be loaded.
  `A2UI_WIRE_INVALID` means the envelope does not satisfy the current A2UI wire contract.
  `A2UI_EXPECTED_CREATE` means a well-formed A2UI message is not a `createSurface` message. Catalog validation can
  also return its own issue codes, paths, and messages for the agent to repair.
- The four `a2ui_*` names must be free before configuration. Any collision aborts the whole installation rather
  than overwriting another tool or leaving a partial tool set.

## Related

- [A2UI v1.0](a2ui-v1.md) — Core A2UI v1.0 wire protocol and catalog architecture.
- [A2UI System A & Interactions](a2ui-system-a-and-interactions.md) — Live phase gates and interaction vocabulary.
- [Inline A2UI Component Routing](inline-a2ui-component-routing.md) — Inline output restrictions and emitter-owned metadata.
- [Infographic Recipes](infographic-recipes.md) — Related narrative visualization guidance.
