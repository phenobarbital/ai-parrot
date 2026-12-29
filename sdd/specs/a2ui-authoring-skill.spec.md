---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [a2ui, skills, authoring, agents, catalogs]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-authoring-skill.md]
  api_modules: [parrot_tools.a2ui_authoring]
---

# Feature Specification: Catalog-driven A2UI authoring skill

**Feature ID**: FEAT-1002
**Date**: 2026-12-09
**Author**: the maintainers / Codex
**Status**: approved
**Target version**: Next development release after the current 2.3.0 baseline; no version bump in this feature.

## 1. Motivation & Business Requirements

### Problem Statement

Agents authoring Parrot A2UI surfaces need composition guidance for widgets, dashboards,
infographics and Adaptive Cards delivery. Knowledge of upstream A2UI alone does not teach
Parrot's extensions, current component catalog, renderer limitations or producer-origin
constraints. Copying that vocabulary into a skill would create a second, stale contract.

The user requests a packaged runtime skill enabled by an agent authoring flag. The skill
must consult the implemented catalog and load reference material on demand. This is a
runtime-agent capability, not a Codex repository skill.

### Goals

- G1: Opt in with `Agent(..., a2ui_authoring=True)` or the equivalent BasicAgent subclass
  attribute; the default is false and existing output-mode selection remains unchanged.
- G2: Ship one composite skill with four focused composition recipes and small valid
  examples, accessible without a repository checkout or a Python execution tool.
- G3: Expose current catalog guidance, phase-filtered schemas and renderer capability
  declarations through read-only agent tools, computed when requested.
- G4: Validate model-authored creates with the real wire and catalog validators, always
  as LLM-origin, and return actionable errors for repair.
- G5: Coexist with existing skills and tenant views, keep the prompt small, and verify
  packaged assets and contract drift in deterministic tests.

### Non-Goals (explicitly out of scope)

- No changes to the A2UI wire, catalog vocabulary, phase gates, renderer implementations,
  producer retry policy or output routing. The capability does not force every reply to A2UI.
- No new general `enable_a2ui` flag: A2UI already exists as an output mode and builder path.
- No publication, scheduling, persistence, delivery, arbitrary code execution or network
  catalog downloads in this toolkit. Existing authorized tools remain responsible for these.
- No MRO change to Agent, no global activation of SkillRegistryMixin and no tenant skill overrides.
- No modifications to `clients/base.py`, new dependency or automatic package installation.
- Deferred: UI toggle and a new declarative agent-definition field — require a separate
  request for persisted admin configuration; this feature provides constructor/class configuration.
- Deferred: runtime flag toggling after configure — construct/reconfigure through existing
  lifecycle mechanisms; no new hot-enable/hot-disable lifecycle.
- Deferred: catalog caching, a general dynamic-skill-provider framework and new visual editors —
  the existing catalog functions and skill reader suffice for this bounded capability.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4911a3f49d1b684cd402c8dd77971f4c1ffd0273dbeb31ab4af2921021db8a87 evaluation_digest=sha256:a7336bf894b9ef596ef14605112d822c4075ea60f57e6a1a815666ba64a2d68b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`BasicAgent` owns an opt-in `a2ui_authoring: bool = False` setting, inherited by Agent and
PandasAgent. Constructor kwargs override the class attribute, including explicit false;
non-boolean values raise `ValueError` rather than treating the string `"false"` as true.
The flag is consumed locally and never forwarded to an LLM provider. It adds authoring
support to the existing generation capability; it is neither an output mode nor authorization
to execute tools, publish surfaces, fetch linked sources or bypass renderer restrictions.

When enabled, configure installs one `A2UIAuthoringToolkit`, implemented in the existing
`ai-parrot-tools` satellite. This follows the repository rule that concrete toolkits live
under `parrot_tools`. The core imports it lazily only on the enabled path. A missing satellite
raises an actionable configuration error; it does not install dependencies or silently omit
the capability. Disabled agents have no new imports, file reads, tools or prompt text.

The toolkit subclasses `SkillFileToolkit` and owns a private, read-only `SkillFileRegistry`
containing only the package's `parrot-a2ui-authoring` skill. It reuses the established parser,
asset manifest and sandboxed asset reader. Its `tool_prefix = "a2ui"` produces exactly:

- `a2ui_load_skill(name)` — inherited skill loading; the sole name is `parrot-a2ui-authoring`.
- `a2ui_read_skill_asset(skill_name, asset)` — inherited sandboxed asset reading.
- `a2ui_describe_catalog(catalog_id, detail, renderer)` — live catalog and optional renderer data.
- `a2ui_validate_surface(envelope, inline)` — strict LLM-origin create validation.

Exclude `save_learned_skill` and `list_skill_commands` before tool generation. The dedicated
registry does not replace the agent's existing registry, expose tenant files or modify skill
views. Existing unprefixed skill tools continue to work. A conflicting prefixed tool name is
an error, never an overwrite. This uses the existing toolkit prefix mechanism, not a second
skill discovery framework or a new inheritance mixin on every agent.

Configure adds a short, literal `a2ui_authoring` prompt layer (maximum 1,000 characters)
telling the agent when to load this skill and to consult/validate against the current catalog.
The complete skill, reference files and schemas are loaded only through tool calls. For an
explicit legacy system prompt without PromptBuilder, append the same bootstrap once to the
instance template, preserving the caller's text. No markdown body is injected eagerly.

### Catalog access contract

1. Import the shipped Basic, Parrot and viz-core registration modules in the enabled toolkit.
   Accept only the catalog IDs provided by these local registrations. Never retrieve a URI
   supplied by a model. Unknown IDs produce `A2UI_CATALOG_UNKNOWN`.
2. `detail="guide"` is the default: return the live header via
   `catalog_header_instructions`, names offered by the current export, origin restrictions
   from `ComponentDefinition`, protocol/catalog identification and the current document hash.
   The Parrot header already calls `build_guide()` and contains canonical phase-aware examples.
   Do not include all component schemas in this default response.
3. `detail="schema"` additionally returns the exact current catalog document from
   `export_catalog_definition(catalog_id=...)`; for the Basic catalog use `basic.load_spec("catalog")`.
   The Parrot export already uses `catalog_instructions` and phase-filtered schemas/functions.
   Preserve canonical `$ref` values; the skill explains requesting the locally vendored Basic
   catalog instead of downloading or inventing referenced definitions. Do not copy schemas
   into Markdown, introduce a parallel vocabulary or cache these responses.
4. Return `catalog_id`, `protocol_version`, `catalog_version` (nullable when not declared),
   `schema_sha256`, `instructions`, `components`, and optional `catalog_document`/`renderer`.
   Use `schema_sha256(document)` and the existing catalog version constant; never hard-code
   a version into the skill. Unknown catalog versions remain unknown.
5. An optional renderer is restricted to `interactive-html`, `ssr_html`, `pdf`, or
   `adaptive_cards`. Resolve its class with `get_a2ui_renderer` and return its declared
   `capabilities.model_dump(mode="json")`. Do not instantiate or render it. Import failure
   returns `A2UI_RENDERER_UNAVAILABLE`. Declarations are not a guarantee of feature parity:
   an empty component-support declaration is not interpreted as universal support. No Python
   renderer capability response claims to describe a separately deployed browser client.
6. Every successful call recomputes from current registrations and gates; modifying a gate
   between calls changes both guidance and schema without restarting the toolkit. Unknown
   details and renderer values are rejected by the generated Pydantic tool argument schema.

### Validation and trust boundary

`a2ui_validate_surface` accepts one full current-wire create envelope, not a bare component,
legacy dialect, message sequence or partial update. Parse with `A2UIAgentMessage.model_validate`,
require `create_surface`, run `validate_message`, then
`validate_envelope(create_surface, origin=ProducerOrigin.LLM, props_mode="raise",
allow_interactions=not inline)`. The tool never exposes an `origin` parameter. Wrapping
model-authored JSON in a tool call does not turn it into TOOL-origin content.

Success is `ToolResult(status="done", result={"valid": true, "envelope": <serialize(message)>})`.
Invalid content is `ToolResult(success=False, status="error", result=None, error=<short summary>,
metadata={"issues": [{"code": ..., "path": ..., "message": ...}]})`:

- Preserve catalog issue codes/paths/messages; use `A2UI_WIRE_INVALID` for model/wire errors
  and `A2UI_EXPECTED_CREATE` for other well-formed message types.
- Return validation details, not tracebacks or copies of the entire data model. For Pydantic
  errors omit input values; present JSON-pointer-like locations where available.
- No coercive repair, stripped cosmetic props, execution, persistence or delivery. The agent
  corrects the draft and calls again; maximum two repair attempts is skill guidance, after
  which it explains the unresolved issue or uses the existing plain-text fallback.
- Inline mode additionally forbids interactions. This check is advisory for authoring;
  actual producer/output-path validators remain authoritative and are never bypassed.
- `HtmlDocument`, linked descriptors and privileged actions retain existing LLM-origin
  restrictions. The skill routes such needs to already-authorized deterministic builders;
  it does not claim that setting a flag or using this validator grants those capabilities.

### Skill content contract

The composite directory contains `SKILL.md`, four adjacent recipe Markdown files and four
adjacent JSON create-envelope examples. Flat assets are intentional: the existing asset
manifest lists direct child files, not nested reference directories.

`SKILL.md` has `name: parrot-a2ui-authoring`, a focused description, `triggers: []`,
`category: tool_usage`, and fits within both 2,000 tokens and the effective skill token limit.
It teaches: clarify objective/destination/data, choose a presentation, read the current guide,
read only the relevant recipe, request schemas when needed, compose from computed data,
validate, repair and hand the surface to the existing output path. Live contracts prevail
over examples. It must not tell a runtime agent to run shell commands, browse repository
source or execute Python to discover its catalog.

| Asset pair | Required guidance and example |
|---|---|
| `widget.md`, `widget.json` | One question/metric; units, period, honest empty-data handling and accessible labels; small display-only KPI. |
| `dashboard.md`, `dashboard.json` | Overview-to-detail composition, compatible datasets, filter/interaction choices only when offered; minimal multi-component display surface. |
| `infographic.md`, `infographic.json` | Narrative order, hierarchy, sources and readable comparisons; minimal narrative surface using registered components. |
| `adaptive-cards.md`, `adaptive-cards.json` | A2UI as source and Adaptive Cards as renderer destination; compact content, renderer capability inspection and visible degradation. Example remains A2UI, not Adaptive Card JSON. |

Recipes distinguish surface presentation metadata from render targets, and explain which
metadata is emitter-owned (including inline presentation) rather than asking the model to
fabricate provenance. Examples contain synthetic, deterministic data and no linked sources,
HTML, executable code, credentials or disabled features. They are illustrative compositions,
not copies of the complete catalog. They validate with current gates and with optional
interaction gates closed. CI checks the exact packaged JSON consumed by the agent.

### Component Diagram

```text
BasicAgent(a2ui_authoring=True)
  -> short prompt bootstrap + A2UIAuthoringToolkit
       -> SkillFileToolkit -> private registry -> packaged skill / recipe assets
       -> live catalog exports + build_guide + renderer capability declarations
       -> current wire validator -> LLM-origin catalog validator
  -> existing output-mode / producer / renderer path
```

### Integration Points

| Existing component | Integration | Notes |
|---|---|---|
| BasicAgent constructor/configure | opt-in setting and setup | Covers Agent and PandasAgent without changing their MRO. |
| SkillFileToolkit / SkillFileRegistry | subclass / composition | Reuse loader and asset sandbox; private read-only package registry. |
| AbstractToolkit lifecycle/prefix | reuse | `_ensure_open`, `auto_open`, prefixed names and collision checks. |
| Catalog export/header/validators | function calls | Live vocabulary, no duplicated schemas or LLM/TOOL privilege change. |
| PromptBuilder / legacy template | tiny bootstrap | Full skill/schema stays on demand; preserve existing prompt. |

### Data Models and New Public Interfaces

Reuse `SkillDefinition`, `ToolResult`, `A2UIAgentMessage` and `RendererCapabilities`.
No persisted model, migration or new public response model. Tool argument models are
generated from typed toolkit methods by AbstractToolkit; the exact public signatures are
in M2. The sole new agent setting is `a2ui_authoring: bool = False`.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Packaged skill and recipe assets | R7 | Composite parser and flat asset reader: `packages/ai-parrot/src/parrot/skills/parsers.py:176`, `packages/ai-parrot/src/parrot/skills/tools.py:477`. No bundled authoring skill exists (§6 N1). | G2, G5; AC3, AC8 | Nine assets and package-data entry; no schema copy | ~180 asset/config lines |
| M2: Read-only authoring toolkit | R7 | SkillFileToolkit `packages/ai-parrot/src/parrot/skills/tools.py:381`; catalog export `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254`; validators `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:497,1024`. No agent-callable catalog/validator adapter exists (§6 N2). | G3, G4; AC4–AC7, AC9 | One concrete toolkit, two new tool methods, lifecycle setup | ~200 Python lines |
| M3: Agent activation and documentation | R7 | BasicAgent configure `packages/ai-parrot/src/parrot/bots/agent.py:188`; toolkit registration `packages/ai-parrot/src/parrot/tools/manager.py:1294`; PromptBuilder.add `packages/ai-parrot/src/parrot/bots/prompts/builder.py:200`. Flag/setup absent (§6 N3). | G1, G5; AC1–AC3, AC9–AC11 | Flag, private setup helper, short bootstrap and wiki page | ~70 Python + ~70 documentation lines |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 3 · est. new LOC 520 (270 Python, 250 assets/config/docs; tests excluded).

R7 describes the remaining feature-specific work, not replacement of the reused machinery.
R1 retains every agreed capability. R2 supplies parsing/loading, catalog/renderer access,
validation and lifecycle; R3 supplies paths and async filesystem reads; R4/R5 require no new
framework or library. R6 cannot cover the remaining authored assets and integration branches
with one existing-site change. No alternative skill engine, schema builder or renderer is added.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not |
|---|---|---|---|
| M1 | yes | Fixed asset names, token budget, content requirements and validation origin above | — |
| M2 | yes | Fixed subclass, tool names, signatures, error/result contracts and underlying validators | — |
| M3 | yes | Fixed flag semantics, lifecycle guards, private helper and two prompt paths | — |

### Module 1: Packaged composite skill

- **Paths**: the nine assets and package-data entry in §6; `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py`.
- **Responsibility**: author the recipe guidance and minimal examples, package them and verify
  parsing, manifest visibility and current-contract conformance.
- **Depends on**: existing skill parser and A2UI validators. No import from M2 is needed in asset tests.
- **Interface Skeleton**: declarative interface, no new Python public symbols:

  ```yaml
  name: parrot-a2ui-authoring
  description: Author Parrot A2UI widgets, dashboards and infographics, including Adaptive Cards delivery, using the live catalog.
  triggers: []
  category: tool_usage
  ```

  Package data: `"parrot_tools.a2ui_authoring" = ["skills/*/*.md", "skills/*/*.json"]`.
  Each JSON asset is one current-wire `createSurface` envelope with a small `dataModel`.

### Module 2: Catalog-backed authoring toolkit

- **Paths**: `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py`,
  `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py`.
- **Responsibility**: expose the skill and current contract safely to a runtime agent.
- **Depends on**: M1 (package assets read at setup), existing core catalog/skills/toolkit code.
- **Interface Skeleton** (signatures/docstrings only):

  ```python
  # New module; SkillFileToolkit verified: packages/ai-parrot/src/parrot/skills/tools.py:381
  class A2UIAuthoringToolkit(SkillFileToolkit):
      """Read-only package skill and live A2UI contract; no publishing or execution."""

      tool_prefix: str = "a2ui"
      auto_open: bool = True

      def __init__(self, *, skill_max_tokens: int | None = None) -> None:
          """Own one package registry; no disk reads, tenant state or learned-skill writes."""

      async def _open(self) -> None:
          """Parse the bundled skill off-loop, add it once; fail for missing/invalid/oversize assets."""

      async def describe_catalog(
          self,
          catalog_id: str = DEFAULT_CATALOG_ID,
          detail: Literal["guide", "schema"] = "guide",
          renderer: Literal["interactive-html", "ssr_html", "pdf", "adaptive_cards"] | None = None,
      ) -> ToolResult:
          """Return current locally registered guidance/schema and optional declared renderer capabilities.

          Unknown catalog or unavailable renderer returns an error ToolResult; no external URI fetches.
          """

      async def validate_surface(self, envelope: dict[str, Any], inline: bool = False) -> ToolResult:
          """Validate one create through wire and LLM-origin catalog checks; return normalized success or issues.

          Never accept an origin override, execute actions, fetch linked data, persist or render the input.
          """
  ```

Inherited `load_skill(self, name: str) -> ToolResult` and
`read_skill_asset(self, skill_name: str, asset: str) -> ToolResult` retain their signatures.
`_open` uses `asyncio.to_thread(parse_skill_directory, ...)` for package file I/O, then
`SkillFileRegistry.add`; it does not scan or create a learned directory. Pass `learned_dir=None`
to SkillFileToolkit and set the final exclusions before `get_tools()`. The registry and
toolkit are per instance; the bundled content is immutable and shared on disk.

### Module 3: Agent flag, lifecycle and operator documentation

- **Paths**: `packages/ai-parrot/src/parrot/bots/agent.py`,
  `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py`,
  `wiki/outputs/a2ui-authoring-skill.md`.
- **Responsibility**: install the toolkit and bootstrap for opted-in agents, with no change
  to output selection, tenant skills or unrelated instances.
- **Depends on**: M2 (`A2UIAuthoringToolkit` import and `_ensure_open`).
- **Interface Skeleton**:

  ```python
  # Modifies BasicAgent, verified: packages/ai-parrot/src/parrot/bots/agent.py:41
  a2ui_authoring: bool = False
  # Existing __init__(..., **kwargs) at :87 consumes/validates the keyword;
  # explicit false wins over a subclass's true default.

  async def _configure_a2ui_authoring(self) -> None:
      """Install the instance's read-only authoring toolkit and one short bootstrap when opted in.

      Missing dependency/assets, invalid flag or occupied names fail clearly; no auto-install,
      shared skill mutation or duplicate registration. Disabled instances return without imports.
      """

  # Existing signature, verified: packages/ai-parrot/src/parrot/bots/agent.py:188
  async def configure(self, app=None) -> None:
      """Respect configure_is_noop and initialize authoring before base prompt/tool configuration."""
  ```

Before `super().configure(app)`, use the existing `configure_is_noop(app)` guard and call the
helper only for a real configuration. The helper is independently idempotent and keeps its
toolkit reference on this instance. Resolve dependencies and open the skill before registering
tools or adding prompt text. Preflight all four names with `tool_manager.get_tool` so a
collision cannot partially install this toolkit. Register through `register_toolkit`, not
individual public methods or mutation of another toolkit's cache.

Use a named, literal REQUEST-phase PromptLayer when a builder exists (constant bootstrap,
cacheable); otherwise append the same constant once to `system_prompt_template`. Setup
precedes base configuration so both normal and streaming requests see the tools and prompt.
Preserve the existing post-super `configure_skipped` guard and existing configure work.
CLI-then-server reconfiguration reuses the installed instance. Runtime toggling is outside
scope; callers set the flag before initial configuration. Pass the agent's existing
`skill_max_tokens`, when present, to the toolkit. Missing/malformed/oversize assets fail setup
rather than claiming the capability is available.

## 4. Test Specification

### Unit Tests

| Test behavior | Module | Required assertion |
|---|---|---|
| Asset contract | M1 | Parser accepts required frontmatter; body <=2,000 tokens and default limit; manifest contains all eight recipe/example assets. |
| Example drift | M1 | Each packaged JSON passes `validate_message` and strict `ProducerOrigin.LLM` validation under current and closed optional gates. |
| Packaging | M1 | Package-data patterns cover all nine assets; build a wheel and verify entries/readability without repository-relative paths. |
| Exact tool surface | M2 | Exactly four prefixed tools, no learned-skill writes/listing or origin parameter; normal skill tools remain independent. |
| On-demand reads | M2 | Load/read through generated tools returns packaged body/assets; traversal and SKILL.md-as-asset are rejected by the reused reader. |
| Dynamic catalog | M2 | Same toolkit sees gate changes in guide and exported schema/hash; default guide result omits the full schema. |
| Renderer/ID errors | M2 | Unknown catalog and unknown renderer argument rejected; known missing renderer reports unavailable; no arbitrary imports/URI requests. |
| Strict producer boundary | M2 | Unknown component, dangling reference, action, linked descriptor, HTML component, invalid cosmetic prop and inline interaction fail with actual validator issues. |
| Wire and output type | M2 | Reject legacy, bare create and update; accept a valid current create; result never persists or mutates caller-owned JSON. |
| Flag precedence | M3 | Default false; class true; explicit false override; non-bool rejected; no flag leakage into provider kwargs. |
| Disabled isolation | M3 | Default agents do not import new toolkit/read assets/add tools or prompt text. |
| Setup errors/idempotence | M3 | Missing satellite/assets and name collisions fail; repeat configure and CLI-to-server transition do not duplicate tools or bootstrap. |

### Integration Tests

| Test | Description |
|---|---|
| Opted-in Agent/PandasAgent | Fake provider; real ToolManager; bootstrap reaches normal and streaming system prompts; generated tool calls load skill, inspect catalog and validate one example. No live LLM. |
| Existing skills and tenants | A host with SkillRegistryMixin keeps its existing tools, registry and tenant views; authoring package remains isolated and available with the same four names. |
| Legacy prompt | Explicit system prompt text survives; exactly one bootstrap is present after configuration. |
| Adaptive Cards example | When the existing visualization satellite is installed, render the packaged A2UI example with its registered Adaptive Cards renderer and inspect the artifact; no live Teams delivery. |

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py
- packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py
- packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/test_producer.py
- packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py
markers: none

### Validation Notes

The first three files are created by this feature; remaining operands are existing regression
coverage. All run without a real LLM, external APIs, databases or an application server. Use
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src`
inside the implementation worktree. Store logs in `artifacts/logs/FEAT-1002/`. Format changed
Python with black (120 columns), lint with ruff, and run `git diff --check`.

### Test Data / Fixtures

Use the four packaged example files directly, a deterministic fake client, real toolkit
argument schemas, per-test gate monkeypatching with restoration, and a temporary copy of a
malformed/oversize/missing bundle. Do not create a second copy of the JSON examples in tests.
The wheel smoke check uses existing build tooling with no dependency downloads; inspect the
wheel's ZIP entries and parse the bundled skill/examples from an isolated extraction.

## 5. Acceptance Criteria

- [ ] AC1: Constructor/class `a2ui_authoring` semantics work for Agent and PandasAgent; false leaves behavior and imports unchanged.
- [ ] AC2: Enabled agents receive one short bootstrap and exactly four namespaced tools; output mode/provider kwargs are unchanged.
- [ ] AC3: The runtime can load the packaged skill and any of the four recipe/example pairs without a checkout, shell or Python execution tool.
- [ ] AC4: Catalog guidance and schemas come from live local functions; a gate change between calls is reflected without toolkit recreation.
- [ ] AC5: Default catalog discovery omits full schemas; schema requests return the current export; unknown IDs never cause network fetches.
- [ ] AC6: Validation applies wire and strict LLM-origin rules, returns actionable errors and cannot elevate to TOOL origin or modify/publish the input.
- [ ] AC7: Adaptive Cards is documented as a renderer target; supported and unavailable renderer responses are explicit and do not claim universal parity.
- [ ] AC8: All nine assets ship in the wheel; four examples validate against the current contracts; recipe and SKILL bodies duplicate no component/property schema tables.
- [ ] AC9: Existing skills/tenant views and tool names remain intact; no partial name-collision installation or duplicate bootstrap on repeated configure.
- [ ] AC10: Missing optional tools satellite or invalid bundle raises an actionable setup error; disabled agents need neither; normal and streaming prompt paths are covered.
- [ ] AC11: Tests, formatting/lint, package smoke check and documentation pass; no new dependencies or files/public symbols outside the scoped contracts.

## 6. Codebase Contract

Verified against implementation base `d771d2c27eabef47ebf3ae0cc04c0b00c9ad6a11` on 2026-12-09.
The subsequent FEAT reservation commit changes only the SDD ledger. Re-verify anchors before tasks.

### Verified Imports and Existing Signatures

| Import / API | Verified evidence | Contract |
|---|---|---|
| `from parrot.skills.tools import SkillFileToolkit` | `packages/ai-parrot/src/parrot/skills/tools.py:381,412,477,509` | Constructor accepts registry, learned_dir, max_asset_bytes and keyword view/on_saved providers; load/read return ToolResult. |
| `from parrot.skills.file_registry import SkillFileRegistry` | `packages/ai-parrot/src/parrot/skills/file_registry.py:16,28,179` | Private instance with package skills_dir, optional max_tokens; `add(skill)` registers parsed skill. |
| `from parrot.skills.parsers import parse_skill_directory` | `packages/ai-parrot/src/parrot/skills/parsers.py:176` | `(skill_dir: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition`; required triggers field; composite assets_dir populated. |
| `from parrot.tools.abstract import ToolResult` | `packages/ai-parrot/src/parrot/tools/abstract.py:392` | Existing status/result/error/metadata envelope. |
| `from parrot.outputs.a2ui.catalog import catalog_header_instructions, catalog_instructions, list_components, get_component, validate_message, validate_envelope` | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:215,259,310,348,497,1024` | Guide/header dynamic; catalog validates structures and origin independently from official wire validation. |
| `from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, PARROT_CATALOG_VERSION, ProducerOrigin, CatalogValidationError` | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53,56,171,389` | Source of identifiers/version/origin; exception carries catalog issues. |
| `from parrot.outputs.a2ui.catalog.export import export_catalog_definition, schema_sha256` | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254,374` | Keyword catalog_id/include_basic/executor; document and canonical hash computed per call. |
| `from parrot.outputs.a2ui.catalog import basic, parrot, viz_core` | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/basic/__init__.py:90,205`; `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py:13`; `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/__init__.py:28,70` | Registration modules; Basic load_spec serves vendored schemas; viz-core ID is distinct. |
| `from parrot.outputs.a2ui.models import A2UIAgentMessage` | `packages/ai-parrot/src/parrot/outputs/a2ui/models.py:695` | Current wire envelope model; access parsed `.create_surface`. |
| `from parrot.outputs.a2ui.serialization import serialize` | `packages/ai-parrot/src/parrot/outputs/a2ui/serialization.py:104` | Sole wire version writer; return normalized successful creates through it. |
| `from parrot.outputs.a2ui.renderers import get_a2ui_renderer` | `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:144` | Lazy renderer class lookup; ImportError on absent implementation; inspect class capabilities. |
| `from parrot.bots.prompts import PromptLayer, RenderPhase` | `packages/ai-parrot/src/parrot/bots/prompts/__init__.py:15`; `packages/ai-parrot/src/parrot/bots/prompts/layers.py:38,55` | Literal named REQUEST layer supported; PromptBuilder.add replaces by name. |

These are source-verified imports; implementation tests verify runtime importability in the
installed workspace. The feature adds only `from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit`
as a new import, lazily in the opted-in BasicAgent helper.

### Integration Points

| New behavior | Existing call | Verified at |
|---|---|---|
| Flag and setup | BasicAgent constructor and configure | `packages/ai-parrot/src/parrot/bots/agent.py:87,188` |
| Subclass coverage | Agent(BasicAgent), PandasAgent(IntentRouterMixin, BasicAgent) | `packages/ai-parrot/src/parrot/bots/agent.py:1585`; `packages/ai-parrot/src/parrot/bots/data.py:491` |
| Lifecycle guard | `configure_is_noop(self, app=None) -> bool` | `packages/ai-parrot/src/parrot/bots/abstract.py:2483` |
| Toolkit setup | `_ensure_open`, lazy `get_tools`, tool_prefix | `packages/ai-parrot/src/parrot/tools/toolkit.py:285,464,544,579,597` |
| Collision preflight/registration | `get_tool`, `register_toolkit` | `packages/ai-parrot/src/parrot/tools/manager.py:1496,1294` |
| Prompt bootstrap | `PromptBuilder.add(self, layer)` | `packages/ai-parrot/src/parrot/bots/prompts/builder.py:200` |
| Legacy prompt | `system_prompt_template` instance property | `packages/ai-parrot/src/parrot/bots/abstract.py:1403,1408` |
| Existing output capability | `OutputMode.A2UI` | `packages/ai-parrot/src/parrot/models/outputs.py:55` |
| Package data | setuptools package-data table | `packages/ai-parrot-tools/pyproject.toml:144` |

### Does NOT Exist (Anti-Hallucination)

- N1: No packaged `parrot-a2ui-authoring` skill. Search:
  `rg -n 'parrot-a2ui-authoring' packages/ai-parrot/src packages/ai-parrot-tools/src` — empty.
- N2: No `A2UIAuthoringToolkit` or `a2ui_describe_catalog` agent tool. Search:
  `rg -n 'A2UIAuthoringToolkit|a2ui_describe_catalog' packages/ai-parrot/src packages/ai-parrot-tools/src` — empty.
  `parrot_tools.ui_surfaces` provides publishing, not catalog/skill introspection.
- N3: No `a2ui_authoring`, `enable_a2ui` or `a2ui_enabled` setting in the inspected core agent,
  model and skill paths. Searches in those paths were empty. Do not gate on an invented setting.
- Agent does not inherit SkillRegistryMixin. Do not assume `Agent._skill_file_registry` exists.
- `parrot.outputs.a2ui.toolkit` does not exist. Concrete toolkits belong in `parrot_tools`.
- `export_catalog_definition` lives in `catalog.export`, not the catalog package's public imports.
- No generic `Dashboard` or `AdaptiveCard` component is introduced here. Presentations compose
  registered components; Adaptive Cards is a render target. Ask the live catalog for current names.

### Edit Sites (Blueprint Anchors)

Counts verified with literal `grep -Fc` on this base; all MODIFY anchors occur once.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/bots/agent.py` | MODIFY | `class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):` | `agent.py:41` | 1 |
| `packages/ai-parrot/src/parrot/bots/agent.py` | MODIFY | `        for memory_option in (` | `agent.py:110` | 1 |
| `packages/ai-parrot/src/parrot/bots/agent.py` | MODIFY | `    async def configure(self, app=None) -> None:` | `agent.py:188` | 1 |
| `packages/ai-parrot-tools/pyproject.toml` | MODIFY | `[tool.setuptools.package-data]` | `pyproject.toml:144` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/SKILL.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/widget.json` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/dashboard.json` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/infographic.json` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring/adaptive-cards.json` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_a2ui_authoring_assets.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` | CREATE | — | — | — |
| `wiki/outputs/a2ui-authoring-skill.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Follow the existing two-tier skill pattern and concrete-toolkit satellite layout. No new
  generic skill provider or hard-coded component catalog in the skill.
- Async file reads; strict type hints/docstrings; logging instead of print; black and ruff.
- Runtime packet validation is mandatory even though examples pass CI. Preserve trust
  boundaries, error details, accessible labels and origin restrictions.
- Use standard ToolManager/lifecycle paths; do not mutate global registries, phase gates,
  shared class lists, an existing skill toolkit or tenant contexts.
- Treat local schemas and catalog versions as authoritative. Do not update the vendored A2UI
  revision opportunistically or substitute syntax from a newer upstream website.

### Known Risks / Gotchas

- Full catalog exports can be large: default discovery returns guide/overview; full schemas
  require an explicit request. The static bootstrap remains <=1,000 characters.
- A skill file alone cannot call Python catalog helpers: the toolkit is the runtime access
  path, so every recipe references its actual namespaced tools rather than source file paths.
- Optional visualization dependencies may be absent. Report unavailability and retain the
  valid A2UI source; do not promise Adaptive Cards rendering merely because the catalog exists.
- SkillFileToolkit exposes inherited async methods automatically. Exclusions must be set
  before generating tools, and tests assert the exact four-name set.
- Base configure has an idempotence contract and error bookkeeping. Initialize this optional
  capability before base configuration, validate prerequisites before mutation, and retain
  the existing no-op semantics; no retry loop or lifecycle refactor belongs in this feature.
- Catalog origin checks and inline restrictions differ. Full surfaces may contain currently
  allowed interactions; inline output remains restricted by its existing final output path.
- Package-only installations must work. Paths resolve from the installed module, not CWD,
  `.agents/skills`, `AGENTS_DIR` or the authoring repository.

### External Dependencies

No new dependency or version requirement. Reuse core Pydantic/jsonschema/skill parser,
existing `ai-parrot-tools` and optional installed `ai-parrot-visualizations`. This feature
does not add the tools satellite as a mandatory dependency of core (avoids a dependency cycle).
The tools package already depends on `ai-parrot>=2.3.0` (`packages/ai-parrot-tools/pyproject.toml:32`).

### Lean Review

L1–L10 reviewed against this draft: one ladder row per module; reused anchors recorded;
empty searches recorded for remaining work; all created paths owned by R7 modules; no new
dependencies; interfaces trace to goals/criteria; deferred scope explicit; trust-boundary
validation retained; tests exercise new adapter/activation behavior; all agreed use cases
covered. Approval remains a human review step, not an outcome of the mechanical gate.

## Decisions

```yaml
schema_version: 1
document_id: a2ui-authoring-skill
entries:
  - id: live-catalog-contract
    statement: A2UI authoring guidance and schemas must be read from the current registered catalog rather than duplicated in skill assets.
    relation: requires
    about: [outputs, skills]
    targets:
      - file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
    rationale: The existing export and guide already track enabled capabilities and are the contract source for authoring.
    rejected_alternatives: [A manually maintained schema and component vocabulary inside SKILL.md]
  - id: explicit-authoring-opt-in
    statement: BasicAgent must install A2UI authoring support only under an explicit authoring flag while preserving existing output selection and skill registries.
    relation: constrains
    about: [bots, skills, tools]
    targets:
      - file:packages/ai-parrot/src/parrot/bots/agent.py
    rationale: An optional package toolkit and small bootstrap provide the capability without changing every agent's skill lifecycle.
    rejected_alternatives: [Adding SkillRegistryMixin to every Agent unconditionally]
  - id: retain-llm-origin
    statement: Model-authored surfaces submitted to an authoring validation tool must retain LLM origin and pass the existing wire and catalog validators.
    relation: requires
    about: [outputs, tools]
    targets:
      - file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py
    rationale: A tool call transporting model output does not authorize actions or linked sources reserved for deterministic producers.
    rejected_alternatives: [Using the validator's default TOOL origin for model-authored JSON]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; task-scoped worktrees may be used by
  the implementation engine. No implementation changes in the main checkout.
- **Dependency graph**: M2 -> M1 (loads its assets); M3 -> M2 (constructs toolkit). Asset
  conformance tests do not depend on M2, and no additional ordering edge is implied.
- **Shared files**: none across module ownership; M1 owns the tools package-data entry,
  M2 owns its toolkit implementation, M3 owns BasicAgent and the wiki page.
- **Exclusive resources**: none; no lockfile, extension rebuild, DB migration or external service.
- **Cross-feature dependencies**: none beyond the verified dev baseline's catalog and skill machinery.

## Consequences

<!-- decision-audit: input_digest=sha256:4911a3f49d1b684cd402c8dd77971f4c1ffd0273dbeb31ab4af2921021db8a87 evaluation_digest=sha256:a7336bf894b9ef596ef14605112d822c4075ea60f57e6a1a815666ba64a2d68b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, authoring, catalogs
- Targets resolved: 3/3
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "agents",
      "authoring",
      "catalogs"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:a7336bf894b9ef596ef14605112d822c4075ea60f57e6a1a815666ba64a2d68b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:4911a3f49d1b684cd402c8dd77971f4c1ffd0273dbeb31ab4af2921021db8a87",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:6c5edd4fa7a4ad012b16d355aa81ab0e9171b7dc922e43195cbb239d20753d93",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Source of truth — *Resolved by user*: the skill must point to the catalog to avoid stale definitions.
- [x] Activation — *Resolved by user*: mount the skill through an authoring flag for an A2UI-capable agent.
- [x] Lane — *Accepted in conversation*: a small SDD lane, starting directly with a spec.
- [x] Default — *Accepted proposed scope*: explicit opt-in, disabled by default; preserve output selection.
- [x] Existing flag — *Resolved by source inspection*: no general A2UI enablement flag; add `a2ui_authoring` to BasicAgent.
- [x] Artifact stage — this change delivers the draft spec; implementation follows review and `$sdd-task`.
- [x] Working-copy exception — user authorized leaving the initially untracked `examples/ontology_agent/` untouched while proceeding.

No unresolved design blocker. Review may amend the proposed constructor spelling or tool surface
before marking this spec approved; those are proposals in this draft, not existing APIs.

## 9. Design Research Cross-Check

**Status**: skipped — this spec is based directly on the conversation; no accepted brainstorm,
proposal or completed intake artifact exists, so the optional independent-research precondition
in the SDD procedure is unmet. No independent review is claimed. Expert consultation is also
skipped because there is no source document to submit.

## 10. Documentation

- **Policy**: required.
- **Page**: `wiki/outputs/a2ui-authoring-skill.md` — create: constructor/class examples,
  dependencies, on-demand workflow, four recipes, live catalog inspection, LLM-vs-TOOL and
  inline restrictions, renderer limitations, error handling and validation commands.
- **API module**: `parrot_tools.a2ui_authoring` — public toolkit method docstrings must
  describe their input/output and failure contracts for agent-facing tool descriptions.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | the maintainers / Codex | Initial draft from the agreed runtime-skill and catalog-driven authoring scope. |
