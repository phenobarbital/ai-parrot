# TASK-6303: Packaged composite skill, recipes, and wheel smoke tests

**Feature**: FEAT-1002 — Catalog-driven A2UI authoring skill
**Spec**: `sdd/specs/a2ui-authoring-skill.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1 (Packaged composite skill) for FEAT-1002.
Runtime agents authoring Parrot A2UI surfaces need concise composition recipes and valid,
minimal example envelopes packaged directly inside `ai-parrot-tools` so they work without a
repository checkout, shell access, or Python execution tool. Live catalog guidance and schemas
come from runtime tools (TASK-6304), never duplicated into Markdown tables.

---

## Scope

**Ladder**: R7 · reuses Composite parser and flat asset reader: `packages/ai-parrot/src/parrot/skills/parsers.py:176`, `packages/ai-parrot/src/parrot/skills/tools.py:477`. No bundled authoring skill exists (§6 N1). · est. ~180 asset/config lines

- Create the composite skill entry point `SKILL.md` under `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/` with required frontmatter (`name: parrot-a2ui-authoring`, focused description, `triggers: []`, `category: tool_usage`), staying within both 2,000 tokens and `resolve_skill_max_tokens()`.
- Create the four flat recipe Markdown files (`widget.md`, `dashboard.md`, `infographic.md`, `adaptive-cards.md`) and four adjacent synthetic current-wire `createSurface` JSON examples (`widget.json`, `dashboard.json`, `infographic.json`, `adaptive-cards.json`) in the same directory.
- Add the `[tool.setuptools.package-data]` entry `"parrot_tools.a2ui_authoring" = ["skills/*/*.md", "skills/*/*.json"]` to `packages/ai-parrot-tools/pyproject.toml`.
- Create `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` verifying parser acceptance, token budget, flat 8-asset manifest, drift/validation of all four packaged JSON examples under both current and closed optional interaction gates as `ProducerOrigin.LLM`, Adaptive Cards renderer check when `ai-parrot-visualizations` is installed, and a wheel-build smoke check without network downloads.

**NOT in scope**: `A2UIAuthoringToolkit` Python implementation (TASK-6304), `BasicAgent` flag/configure integration (TASK-6305), wiki documentation (TASK-6306), copying component/property schema tables into Markdown, or modifying A2UI catalog/validator code.

**Parallelism**: `parallel: true`. No dependencies: creates the nine bundled skill/recipe/example assets, adds the setuptools package-data entry in `packages/ai-parrot-tools/pyproject.toml`, and creates asset/wheel conformance tests without depending on TASK-6304.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/pyproject.toml` | MODIFY | Add `"parrot_tools.a2ui_authoring"` package-data patterns for `skills/*/*.md` and `skills/*/*.json` |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/SKILL.md` | CREATE | Composite skill entry point teaching on-demand workflow and tool usage |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.md` | CREATE | Focused recipe for single-question / KPI widgets |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.json` | CREATE | Minimal synthetic current-wire `createSurface` display-only KPI example |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.md` | CREATE | Focused recipe for overview-to-detail multi-component dashboards |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.json` | CREATE | Minimal synthetic current-wire `createSurface` multi-component display example |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.md` | CREATE | Focused recipe for narrative hierarchy and source-backed infographics |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.json` | CREATE | Minimal synthetic current-wire `createSurface` narrative example |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.md` | CREATE | Focused recipe for A2UI source targeting the Adaptive Cards renderer |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.json` | CREATE | Minimal synthetic current-wire `createSurface` A2UI example (not Adaptive Card JSON) |
| `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` | CREATE | Unit/packaging tests for frontmatter, token budget, manifest, LLM-origin validation, and wheel contents |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `c7381f0626` on 2026-12-09.

### Verified Imports
```python
from parrot.skills.parsers import parse_skill_directory, resolve_skill_max_tokens  # verified: packages/ai-parrot/src/parrot/skills/parsers.py:176,60
from parrot.skills.models import SkillDefinition  # verified: packages/ai-parrot/src/parrot/skills/models.py:67
from parrot.outputs.a2ui.catalog import basic, parrot, viz_core, validate_message, validate_envelope  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:497,1024
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53,171
from parrot.outputs.a2ui.catalog.parrot import _interactions  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:42
from parrot.outputs.a2ui.models import A2UIAgentMessage  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/models.py:695
from parrot.outputs.a2ui.renderers import get_a2ui_renderer  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:141
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/parsers.py:176
def parse_skill_directory(skill_dir: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition: ...

# packages/ai-parrot/src/parrot/skills/parsers.py:60
def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int: ...

# packages/ai-parrot/src/parrot/outputs/a2ui/models.py:695
class A2UIAgentMessage(BaseModel):
    version: Literal["v1.0"]
    create_surface: CreateSurface | None = Field(default=None, alias="createSurface")

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:497
def validate_message(message: A2UIAgentMessage | A2UIRendererMessage) -> None: ...

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:1024
def validate_envelope(
    envelope: CreateSurface | UpdateComponents,
    *,
    origin: ProducerOrigin = ProducerOrigin.TOOL,
    surface_catalog_id: str | None = None,
    props_mode: Literal["report", "raise"] = "report",
    allow_interactions: bool = True,
    existing_components: Mapping[str, Component] | None = None,
) -> None: ...

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:42
ENABLED_FEATURES: frozenset[str] = frozenset({...})

# packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:141
def get_a2ui_renderer(name: str) -> type[AbstractA2UIRenderer]: ...
```

### Does NOT Exist
- ~~`parrot_tools.a2ui_authoring`~~ — created in TASK-6304; asset tests in this task MUST NOT import `A2UIAuthoringToolkit` (spec §3 M1: "No import from M2 is needed in asset tests").
- ~~`parrot.outputs.a2ui.catalog.parrot.PARROT_CATALOG_ID`~~ — does not exist; use `DEFAULT_CATALOG_ID` from `parrot.outputs.a2ui.catalog.base`.
- ~~Nested subdirectories under `skills/parrot-a2ui-authoring/` (e.g. `references/`, `examples/`)~~ — `SkillFileToolkit.load_skill` lists direct child files only (`p.is_file() and p.name != "SKILL.md"` at `packages/ai-parrot/src/parrot/skills/tools.py:493`); keep all nine assets flat.
- ~~Generic `Dashboard` or `AdaptiveCard` A2UI component~~ — presentations compose registered components; Adaptive Cards is a render target (`adaptive-cards.json` is an A2UI `createSurface` envelope, never Adaptive Card JSON).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_directory",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#resolve_skill_max_tokens",
    "sym:packages/ai-parrot/src/parrot/skills/models.py#SkillDefinition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_message",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_envelope",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#ProducerOrigin",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/models.py#A2UIAgentMessage",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py#get_a2ui_renderer"
  ]
}
```

---

## Implementation Notes

- Use the shared virtualenv from the main checkout; inside the feature worktree set
  `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src`.
- Store test logs under `artifacts/logs/FEAT-1002/`. Format Python with `black` (120 columns) and lint with `ruff check`.
- Setuptools `[tool.setuptools.packages.find]` uses `namespaces=True` by default, so building a wheel for `packages/ai-parrot-tools` includes `parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/*` even before TASK-6304 creates `__init__.py`. Use `python -m build --wheel --no-isolation` (or `pip wheel --no-build-isolation --no-deps`) in the wheel smoke test so zero network downloads occur.
- Never duplicate component/property JSON schema tables or hard-coded catalog version numbers inside `SKILL.md` or recipe files; reference the four namespaced runtime tools (`a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, `a2ui_validate_surface`).
- Never instruct a runtime agent to run shell commands, inspect repository source files, or execute Python to discover its catalog.
- No Delegation Contract is signed: authoring the recipe prose, synthetic valid A2UI envelopes, and wheel/renderer test assertions requires implementation verification against live catalog validators.

### References in Codebase
- `packages/ai-parrot/src/parrot/skills/parsers.py` — composite skill frontmatter and token-limit rules
- `packages/ai-parrot/src/parrot/skills/tools.py:477-535` — flat asset manifest enumeration
- `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` — live catalog guidance and canonical v1.0 example structure

---

## Implementation Blueprint

### Steps (in order)
1. Update `packages/ai-parrot-tools/pyproject.toml` package-data table — *why*: ensure wheel builds include all nine `.md`/`.json` skill assets under `parrot_tools.a2ui_authoring`.
2. Author `SKILL.md` and the four recipe `.md` files — *why*: establish the on-demand two-tier skill workflow and presentation guidance without duplicating live catalog schemas.
3. Author the four minimal current-wire `createSurface` `.json` examples — *why*: provide deterministic, synthetic, LLM-origin-valid illustrations that pass both current and closed interaction gates.
4. Create `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` — *why*: enforce frontmatter, token budget, flat manifest, drift validation, Adaptive Cards rendering (when installed), and offline wheel packaging in CI.

### `packages/ai-parrot-tools/pyproject.toml` (MODIFY)
```toml
# occurrences: 1 (verified: grep -Fc '[tool.setuptools.package-data]' packages/ai-parrot-tools/pyproject.toml)
# AFTER — insert inside `[tool.setuptools.package-data]` block below `"parrot_tools.hooba.rules" = ["*.yaml"]` (verified: packages/ai-parrot-tools/pyproject.toml:144,154)
"parrot_tools.a2ui_authoring" = ["skills/*/*.md", "skills/*/*.json"]
```
**Why**: Declares the exact package-data globs required by spec §3 M1 so `parrot_tools.a2ui_authoring` ships all nine assets inside wheels without repository-relative paths.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/SKILL.md` (CREATE)
```markdown
---
name: parrot-a2ui-authoring
description: Author Parrot A2UI widgets, dashboards and infographics, including Adaptive Cards delivery, using the live catalog.
triggers: []
category: tool_usage
---

# Parrot A2UI Authoring

<!-- FILL IN: concise runtime workflow (<=2,000 tokens and <= default skill token limit):
  1. Clarify objective, destination (inline vs full surface / renderer target) and computed data.
  2. Choose a presentation (widget, dashboard, infographic, adaptive-cards).
  3. Call `a2ui_describe_catalog(detail="guide")` for live catalog guidance and `a2ui_read_skill_asset` for ONLY the relevant recipe/example pair.
  4. Request `a2ui_describe_catalog(detail="schema")` (and locally vendored Basic catalog when resolving `$ref`) only when needed; live contracts prevail over examples.
  5. Compose from computed data; validate with `a2ui_validate_surface(envelope, inline=...)`; repair at most twice, else explain unresolved issues or fall back to plain text.
  6. Hand the validated surface to the existing output path; route HtmlDocument, linked descriptors, or privileged actions to already-authorized deterministic builders.
  7. Never hard-code catalog versions, copy schema tables, or suggest shell/source/Python inspection.
  Bounded by spec §2 Skill content contract, AC3, AC5, AC6, AC7, AC8. -->
```
**Why this shape**: Keeps the YAML frontmatter identical to spec §3 M1's interface skeleton and keeps the skill body compact and tool-driven so it stays well under the 2,000-token ceiling.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.md` (CREATE)
```markdown
# Widget Composition Recipe

<!-- FILL IN: single question/metric guidance: units, time period, honest empty-data handling,
  accessible labels, emitter-owned metadata (including inline presentation) vs author-supplied fields,
  and how to consult `a2ui_describe_catalog` + `widget.json` without duplicating schema tables.
  Bounded by spec §2 Skill content contract & AC8. -->
```
**Why this shape**: Flat child asset read on demand via `a2ui_read_skill_asset("parrot-a2ui-authoring", "widget.md")`; isolates widget rules from the main skill body.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.json` (CREATE)
```json
{
  "version": "v1.0",
  "createSurface": {
    "surfaceId": "example-kpi-widget",
    "catalogId": "https://parrot.dev/catalogs/v1",
    "components": [],
    "dataModel": {}
  }
}
```
<!-- FILL IN: populate `components` (root + small display-only KPI using registered Parrot/Basic components with accessible labels, units, period) and synthetic `dataModel`; must pass `validate_message` and `validate_envelope(..., origin=ProducerOrigin.LLM, props_mode="raise", allow_interactions=False)` under current and closed optional gates. Bounded by spec §2 Skill content contract & AC8. -->
**Why this shape**: Uses the canonical current-wire `createSurface` envelope without actions, linked descriptors, HTML, or inline chart row arrays.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.md` (CREATE)
```markdown
# Dashboard Composition Recipe

<!-- FILL IN: overview-to-detail layout, compatible datasets bound via dataModel paths,
  filter/interaction choices ONLY when currently offered by `a2ui_describe_catalog`,
  distinction between presentation metadata and render targets, emitter-owned metadata,
  and reference to `dashboard.json`. No schema tables. Bounded by spec §2 & AC8. -->
```
**Why this shape**: Separates multi-component dashboard composition rules into an on-demand asset while deferring live interaction availability to `a2ui_describe_catalog`.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.json` (CREATE)
```json
{
  "version": "v1.0",
  "createSurface": {
    "surfaceId": "example-overview-dashboard",
    "catalogId": "https://parrot.dev/catalogs/v1",
    "components": [],
    "dataModel": {}
  }
}
```
<!-- FILL IN: minimal multi-component display surface (no actions/interactions so it passes with optional gates closed and inline=True, data bound via dataModel paths, synthetic deterministic values). Bounded by spec §2 & AC8. -->
**Why this shape**: Demonstrates overview-to-detail layout with registered components while staying valid under closed optional gates and strict LLM origin.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.md` (CREATE)
```markdown
# Infographic Composition Recipe

<!-- FILL IN: narrative order, visual hierarchy, explicit sources/attribution, readable comparisons,
  emitter-owned metadata vs authored content, and reference to `infographic.json`.
  No schema tables or shell/source instructions. Bounded by spec §2 & AC8. -->
```
**Why this shape**: Guides narrative composition using live registered components without duplicating component property tables.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.json` (CREATE)
```json
{
  "version": "v1.0",
  "createSurface": {
    "surfaceId": "example-narrative-infographic",
    "catalogId": "https://parrot.dev/catalogs/v1",
    "components": [],
    "dataModel": {}
  }
}
```
<!-- FILL IN: minimal narrative surface using registered components and synthetic dataModel; must pass `validate_message` and strict LLM-origin `validate_envelope` under current and closed optional gates. Bounded by spec §2 & AC8. -->
**Why this shape**: Gives a concrete narrative composition example verified directly by CI against the live catalog.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.md` (CREATE)
```markdown
# Adaptive Cards Delivery Recipe

<!-- FILL IN: clarify A2UI is the authored source and Adaptive Cards is a renderer destination;
  keep content compact, inspect `a2ui_describe_catalog(renderer="adaptive_cards")` for declared
  capabilities (never assume universal parity or empty-list support), handle visible degradation
  and unavailable renderer errors gracefully, and reference `adaptive-cards.json` (which stays A2UI).
  Bounded by spec §2, AC7 & AC8. -->
```
**Why this shape**: Prevents agents from emitting raw Adaptive Card JSON instead of A2UI source and teaches explicit capability inspection.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.json` (CREATE)
```json
{
  "version": "v1.0",
  "createSurface": {
    "surfaceId": "example-adaptive-cards-summary",
    "catalogId": "https://parrot.dev/catalogs/v1",
    "components": [],
    "dataModel": {}
  }
}
```
<!-- FILL IN: compact valid A2UI `createSurface` envelope (NOT Adaptive Card JSON) using registered components suitable for Adaptive Cards rendering, passing wire + strict LLM-origin catalog validation under current and closed gates. Bounded by spec §2, AC7 & AC8. -->
**Why this shape**: Validates as current-wire A2UI and exercises the optional Adaptive Cards renderer in tests when `ai-parrot-visualizations` is installed.

### `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` (CREATE)
```python
"""Conformance and packaging tests for the bundled parrot-a2ui-authoring skill."""
from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from parrot.outputs.a2ui.catalog import basic, parrot, validate_envelope, validate_message, viz_core  # noqa: F401
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions
from parrot.outputs.a2ui.models import A2UIAgentMessage
from parrot.outputs.a2ui.renderers import get_a2ui_renderer
from parrot.skills.parsers import parse_skill_directory, resolve_skill_max_tokens

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = PACKAGE_ROOT / "src" / "parrot_tools" / "a2ui_authoring" / "skills" / "parrot-a2ui-authoring"
EXPECTED_ASSETS = (
    "adaptive-cards.json",
    "adaptive-cards.md",
    "dashboard.json",
    "dashboard.md",
    "infographic.json",
    "infographic.md",
    "widget.json",
    "widget.md",
)
EXAMPLE_FILES = ("widget.json", "dashboard.json", "infographic.json", "adaptive-cards.json")


def test_skill_frontmatter_token_budget_and_manifest() -> None:
    """Bundled SKILL.md parses cleanly, respects token limits, and exposes all 8 flat assets."""
    # FILL IN: call parse_skill_directory(SKILL_DIR), assert name/triggers/category/token_count <= min(2000, resolve_skill_max_tokens()),
    # assets_dir == SKILL_DIR, direct child files match EXPECTED_ASSETS, and prose avoids shell/python/source discovery and schema tables — bounded by AC3, AC8.
    raise NotImplementedError


@pytest.mark.parametrize("filename", EXAMPLE_FILES)
def test_example_validates_current_and_closed_gates(filename: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each packaged JSON passes wire and strict LLM-origin checks under current and closed optional gates."""
    # FILL IN: load SKILL_DIR / filename, parse A2UIAgentMessage.model_validate, verify create_surface,
    # run validate_message and validate_envelope(origin=ProducerOrigin.LLM, props_mode="raise", allow_interactions=False)
    # under current gates and with monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset()) — bounded by AC6, AC8.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_adaptive_cards_example_renders_when_visualizations_installed() -> None:
    """Render adaptive-cards.json through the registered adaptive_cards renderer when available."""
    # FILL IN: resolve get_a2ui_renderer("adaptive_cards") (pytest.skip if ImportError),
    # render the parsed adaptive-cards.json create_surface and assert non-empty Adaptive Card output — bounded by §4 Integration Tests & AC7.
    raise NotImplementedError


def test_wheel_packages_all_nine_assets(tmp_path: Path) -> None:
    """Offline wheel build ships all nine assets and parses them from an isolated extraction."""
    # FILL IN: build wheel from PACKAGE_ROOT into tmp_path with no network access, inspect ZipFile entries for
    # SKILL.md + all EXPECTED_ASSETS under parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/,
    # extract to an isolated directory, and run parse_skill_directory on the extracted path — bounded by AC3, AC8, AC11.
    raise NotImplementedError
```
**Why this shape**: Tests the exact packaged assets directly without duplicating JSON examples or importing M2, and guards both runtime drift and wheel distribution.

### FILL IN checklist
- [ ] `SKILL.md` — write complete runtime authoring workflow within <=2,000 tokens; bounded by spec §2 Skill content contract, AC3, AC5–AC8.
- [ ] `widget.md`, `dashboard.md`, `infographic.md`, `adaptive-cards.md` — write focused recipe guidance without schema tables or shell/source instructions; bounded by spec §2 & AC7–AC8.
- [ ] `widget.json`, `dashboard.json`, `infographic.json`, `adaptive-cards.json` — write synthetic valid v1.0 `createSurface` envelopes passing strict `ProducerOrigin.LLM` validation under current and closed gates; bounded by spec §2 & AC6–AC8.
- [ ] `test_a2ui_authoring_assets.py` — complete the four test bodies (asset contract, gate drift, optional Adaptive Cards render, offline wheel packaging); bounded by spec §4 & AC3, AC7, AC8, AC11.

---

## Acceptance Criteria

- [ ] `SKILL.md` parses via `parse_skill_directory` with `name == "parrot-a2ui-authoring"`, `triggers == []`, `category == "tool_usage"`, and `token_count <= min(2000, resolve_skill_max_tokens())` (AC3, AC8).
- [ ] All eight flat recipe/example assets exist directly inside `skills/parrot-a2ui-authoring/` with no nested subdirectories and no duplicated component/property schema tables (AC3, AC8).
- [ ] All four packaged `.json` examples pass `A2UIAgentMessage.model_validate`, `validate_message`, and `validate_envelope(..., origin=ProducerOrigin.LLM, props_mode="raise", allow_interactions=False)` under both current and closed `ENABLED_FEATURES` gates (AC6, AC8).
- [ ] `adaptive-cards.json` is valid A2UI source (not Adaptive Card JSON) and renders with the registered `adaptive_cards` renderer when `ai-parrot-visualizations` is installed (AC7).
- [ ] `packages/ai-parrot-tools/pyproject.toml` declares `"parrot_tools.a2ui_authoring" = ["skills/*/*.md", "skills/*/*.json"]` and an offline wheel build packages and extracts all nine assets cleanly (AC3, AC8, AC11).
- [ ] All tests pass, `ruff check` and `black --check` pass, and no unfinished placeholders remain (AC11).

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py -q`

---

## Test Specification

See the scaffold in `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` above. Run with:
```bash
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src \
  pytest packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py -v
```
Verify no live LLM, network download, or second copy of example JSON is used.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug a2ui-authoring-skill --feature-id FEAT-1002`)
2. **Read the spec** at `sdd/specs/a2ui-authoring-skill.spec.md` for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — confirm imports, signatures, and anchors before editing
5. **Update status** in `sdd/tasks/index/a2ui-authoring-skill.json` → `"in-progress"` and commit only the index
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` / `<!-- FILL IN: -->` marker, and leave zero placeholders
7. **Verify** — run the Validation Commands plus `black --check` and `ruff check`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6303 a2ui-authoring-skill verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6303
- Feature: a2ui-authoring-skill
- Implementation SHA: aa85b097db574c6372b6073f2fbaa43ddf1b935d
- Closed at (UTC): 2026-12-09T19:20:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (kimi-k3 attempt 1 empty_delivery) · Duration: 1001s · Tokens: n/a |
