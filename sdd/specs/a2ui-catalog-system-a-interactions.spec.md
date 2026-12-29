---
type: feature
jira: NAV-10753
base_branch: dev
projects: [outputs, a2ui, agents]
tags: [a2ui, catalog, agent-guidance, system-a, interactions, report-builder, conformance]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot._interactions, parrot.outputs.a2ui.catalog._conformance]
---

# Feature Specification: A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent

**Feature ID**: FEAT-950
**Date**: 2026-12-03
**Author**: Claude (unattended run, approved by the maintainers on 2026-12-03; every open decision is taken as the recommended option, recorded as a decision with its reason, and listed in §8 for the maintainers to overrule)
**Status**: draft (v0.7 — round 5/6 task-decision reconciliation on top of v0.6; round 3 consolidation merged with the context, partial-update and version-guard decisions D23–D25, 2026-12-03; implementation remains pending)
**Target version**: next ai-parrot release after approval (no number is promised here)
**Counterparts**: navigator-svelte FEAT-1074 `a2ui-visual-system-a` v0.5 (dependency **B3** is this spec) and FEAT-1075 `a2ui-interaction-foundation-cross-filter` v0.5; navigator-svelte `a2ui-interaction-model` brainstorm, Option B, decisions of 2026-12-03; navigator-report-builder FEAT-034 (B1/B2/B4, separate specs, same sequence).

---

## 1. Motivation & Business Requirements

### Problem Statement

The 88 `html-content` dashboards that the legacy-report author (reporting) built are being rebuilt as native A2UI surfaces. **The author of the new surfaces is an LLM agent**, the same way the legacy Claude wrote the originals. The hard rule that drives this spec: *a component prop or reaction that the agent's A2UI schema/catalog does not describe does not exist in practice.*

Two renderer-side specs in navigator-svelte add vocabulary the agent cannot see today:

- **System A** (FEAT-1074): `sub`, `tone`, `thresholds`, `tag` on `KPICard`; `style:"ledger"` on `DataTable`; `variant:"hero"`, `eyebrow`, `asOf` on `InfoCard`; a `callout` role on `Text`; `centerText`, `endLabels`, `rank`, `thresholds`, `variant:"half"|"split"` on `Chart`. This spec adds one prop of its own to the same set, `KPICard.aggregate` (D22).
- **Interactions** (brainstorm Option B): click events on Chart, DataTable, KPICard and Map, and a closed set of reaction functions (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`) carried by an `interactions` prop.

Verified in this repo (details in §2 "Findings"):

1. The Parrot catalog schemas live in `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/*.py`. Neither the System A props nor `interactions` exist there.
2. The agent learns the catalog **only** from the `INSTRUCTIONS` prose of each component, folded by `catalog_instructions()` into the producer's system prompt. The structured-output model it is held to (`CreateSurface`) has `extra="allow"` components, so the schema constrains nothing about props. A prop that is not in the prose is not authored.
3. `validate_envelope` never checks a component's props against its schema. An agent-emitted `{"component":"KPICard","tonee":"good"}` or a reaction `{"call":"setFiltr"}` validates today. There is nothing to make a surface with an unknown prop or reaction **fail**.
4. The renderer already reads props the catalog does not describe (`DataTable.variant|groupBy|measures|pivot|formats`, `Chart.variant|limit`, `KPICard.target`; `A2uiDataTable.svelte:84-122`, `Chart.svelte:170-172`, `A2uiKpiCard.svelte:64-69` on navigator-svelte `origin/dev` @ `9cbe85d07`). The grouped table the legacy-report author uses is therefore not authorable today either.
5. navigator-svelte's `a2ui/schema/` vendors only the six **official Basic Catalog** spec files (`SOURCE.md`: "Copied from `…/catalog/basic/spec/`") plus golden lowered trees. **No Parrot-catalog schema is vendored at all**, so the renderer side has nothing to conformance-test its new props against.
6. **Static lanes would break on a reaction.** `baking.py:_bake_component` (:194) dumps the whole component and `_resolve_value` resolves every `{"path"}`/`{"call"}`; `/$event/…` is unresolvable and raises `BakeError`. Only three renderers bake the **raw** envelope: ECharts (`echarts.py:141`), folium (`folium_map.py:297`) and PDF (`pdf.py:166`); they crash on an interactive surface. The other lanes (Adaptive Cards `adaptive_cards.py:265`, interactive HTML `interactive_html.py:939`, SSR HTML) bake the **lowered** envelope, where `lower()` already discards props it does not read. Dropping `interactions` in `_bake_component` (M7) fixes the three raw lanes and is defence in depth for the rest; a test covers both families. "Static lanes ignore it" was wrong for the raw ones: they crash.

### Goals

- G1. Describe every System A prop and the whole interaction vocabulary in the Parrot catalog — schema **and** agent-facing instructions in the same change, kept in step by tests.
- G2. All additions optional and backward compatible: a surface that omits them validates and lowers exactly as before.
- G3. Define `interactions` per emitting component (Chart, DataTable, KPICard in phase 1; Map later): event names, payloads, and the reaction functions with argument schemas, as standard A2UI `functionCall`s registered in the catalog; **offer only the phase the renderer ships** (D16).
- G4. Give the agent guidance — when to use each variant and reaction, and five canonical examples taken from real the legacy-report author patterns (three offered in phase 1: E1 cross-filter, E3 nested grouped table, E5 KPI that recomputes; two kept as phase-gated fixtures: E2 modal chain, E4 drill; plus the E3b 3-level variant) — in one place that also serves as the golden conformance fixtures (the prompt example **is** the test).
- G5. A validation step with tiered severity (D8): an agent-emitted surface with an unknown or unavailable reaction, bad reaction arguments, a wrongly targeted or non-emitting interaction, or a dangling/invalid `KPICard.aggregate` fails `validate_envelope` through the repair loop; an unknown cosmetic prop is stripped with a warning (on the four components this spec touches, D18). Strictness is chosen by call site.
- G6. Version the catalog, export it as a committed artifact, and re-vendor it (plus goldens) into navigator-svelte **and report-builder** (`--target`) with a drift test on each side and a version-bump test tied to the schema hash.

### Non-Goals (explicitly out of scope)

- Renderer behavior in navigator-svelte: components, stores, CSS, events. That is FEAT-1074 and the interaction-foundation/cross-filter/overlay/drill specs there. This spec only fixes the *contract* they implement.
- Report Builder changes (`navigator-report-builder`: B1 preset, B2 authoring path, B4 `look` token). Listed under §7 as dependencies; nothing is implemented in that repo here.
- A Studio "Interactions" editor (decided on 2026-12-03 as a later, separate spec).
- The `event` action lane. `event` stays reserved for the server lane; this spec forbids it in LLM-authored `interactions` and does not implement it.
- URL state and anything not in the enabled phase (D16): not in this version.
- Overlays in report-builder (`Page.overlays`, detached components): out; specced with the master-detail phase (D20).
- New component names. As in FEAT-1074 D8, every addition extends `KPICard`, `DataTable`, `Chart`, `InfoCard`, `Map` or the Basic `Text`.
- Deferred: `DataTable.variant:"map"` (`lat`/`lon`/`mode`/`colorBy`/`popup`) and grid sizing props (`height`, `maxVisibleRows`) — the renderer reads them but the supported authoring route for geography is the `Map` component; describe them when someone needs them.
- Deferred: master/detail (`Detail`/`DetailPane` region) and URL state. `select` is specified because it shares the store, but no canonical example or guide section covers a detail pane until the renderer ships one.
- Deferred: a lowered rendition of interactions. Static lanes **strip** `interactions` while baking (M7) and render the plain widget.
- Deferred: server-side evaluation of reactions (re-query, `lane.setParam`). Cross-filter on server-paged grids stays out (renderer open question).

---

## Governing Decisions

<!-- GENERATED by `parrot sdd spec consequences <spec> --render` — do not edit by hand.
     Lists every accepted decision governing this spec's subsystems and targets (FEAT-784).
     Unconfigured repositories render one line: "decision audit not configured in this repository". -->

decision audit not configured in this repository

---

## 2. Architectural Design

### Findings (the research the brief asked for, with paths)

**(a) Where ai-parrot defines the A2UI catalog and component schemas**

| What | Where |
|---|---|
| Registry, `@register_component`, `register_function`, `validate_envelope`, `catalog_instructions`, `catalog_header_instructions` | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` (`register_function` :268, `catalog_header_instructions` :292, `catalog_instructions` :315, `validate_envelope` :763) |
| Error codes, `ComponentDefinition`, `FunctionDefinition`, `DEFAULT_CATALOG_ID = "https://parrot.dev/catalogs/v1"` | `…/catalog/base.py` (`DEFAULT_CATALOG_ID` :53, `ACTION_NOT_ALLOWED_FOR_LLM` :78, `FunctionDefinition` :274) |
| Parrot components, one module each, `*_SCHEMA` + `*_INSTRUCTIONS` | `…/catalog/parrot/{kpicard,infocard,datatable,chart,map,filterbar,timeline,…}.py` |
| `Chart` / `DataTable` / `Map` schemas **derived** from Pydantic (`derive_schema`, FEAT-473 G2) | `…/catalog/parrot/_derive.py`; sources `StructuredChartConfig` (`packages/ai-parrot/src/parrot/models/outputs.py:337`), `StructuredTableConfig` (:594), `StructuredMapConfig` (:798). `DataTable.style` is the one hand-added property (`datatable.py:37`) |
| `KPICard`, `InfoCard` schemas, hand-written | `kpicard.py:15`, `infocard.py:18` |
| Basic Catalog (18 primitives incl. `Text`, `Tabs`, `Modal`) — official, vendored JSON | `…/catalog/basic/spec/catalog.json` (`Text` has only `text`, `variant`, `weight`; `Tabs.tabs[{title,child}]`; `Modal{trigger,content}`) |
| Functions: Basic's 14 live in the vendored JSON; Parrot-catalog functions go through `register_function`. **No reaction function exists** | `…/catalog/basic/functions.py` (`FunctionEvaluator`), `base.py:274` |
| Export of the catalog as a document (`components`, `functions`, `instructions`) | `…/catalog/export.py` (`export_catalog_definition`, `write_catalog_definition` :299). The document schema is `catalog_definition.json` with `additionalProperties: false` and top-level keys `$schema, $id, protocolVersion, $defs, title, description, catalogId, instructions, components, functions` |
| Models: `Component` is `extra="allow"` with top-level catalog props; `Action` = exactly one of `event` / `functionCall`; `FunctionCall{call,args,catalogId}` | `packages/ai-parrot/src/parrot/outputs/a2ui/models.py` (`FunctionCall` :174, `Action` :250, `Component` :400) |
| Lowering to Basic primitives for static lanes (HTML/PDF/Teams); new props that only matter to the live renderer are ignored by `lower()` (FEAT-667 precedent) | each component's `lower()` |

**(b) How an agent learns the catalog — all of these must change together**

1. **System prompt for freeform surfaces.** `producer.generate_envelope` builds the system prompt from `catalog_instructions(...)` (`producer.py:223`): per component a line `"<Name>: <INSTRUCTIONS>"`, plus a per-catalog **header** block from `catalog_header_instructions` (today only viz-core has one). The model is held to `StructuredOutputConfig(output_type=CreateSurface)`; `Component` accepts any extra key, so **the prose is the only thing that teaches props**.
2. **Inline single-component authoring** (chat bubbles; `INLINE_COMPONENTS = {KPICard, InfoCard, Timeline, Graph}`). `inline/prompt.py:build_component_prompt` carries the component's `INSTRUCTIONS` plus `_FIXED_RULES` (:43); the schema reaches the model as a generated Pydantic model (`catalog/_model.py:component_model`, built from `SCHEMA`). Here the schema **is** advertised. Imported by `bots/data.py:43`.
3. **Structured chart/table modes** of the DataAgent: `Chart`/`DataTable` props come from `StructuredChartConfig`/`StructuredTableConfig`; adding a field to the Pydantic model changes what the structured-output modes advertise **and** the derived catalog schema.
4. **Exported catalog document**: `export_catalog_definition()` (`instructions` + per-component schema) — the palette the Report Builder authoring path and any external A2UI tool read.
5. **Repair loop.** On `CatalogValidationError` the producer re-prompts with the validation message (`producer.py:_repair_prompt`, `_extract_envelope`). A validation message is therefore also teaching text.

Consequence: a prop is "described" only when it is (i) in `SCHEMA` (or the Pydantic source), (ii) named in `INSTRUCTIONS`/the catalog guide, (iii) allowed by the validator. The design below makes one module own all three and adds tests that fail when they drift.

### Design decisions

Each is also recorded in §8 with its reason.

- **D1 — Wire shape.** Every new prop is an optional top-level property of its component, like `periods`/`series` on `KPICard` (FEAT-667). Not `metadata.extensions` — except the two Text hints (D9). `interactions` is a component prop declared in the catalog schema, **not** a `metadata.extensions` key (the maintainers, 2026-12-03).
- **D2 — Reactions are standard A2UI `functionCall`s.** `interactions.<event>` holds an `Action` whose `functionCall.call` names a reaction function registered in the catalog (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`). `event` stays reserved for the server lane: an `Action.event` inside `interactions` is rejected for LLM origin (`INTERACTION_EVENT_RESERVED`). Binding of the clicked datum uses ordinary bindings into the reserved scope `/$event/…` (verified: `DataBinding(path="/$event/row/state")` validates).
- **D3 — One shape, no sugar.** The brainstorm floated `interactions.pointClick: {crossFilter: "state"}` as shorthand. Not adopted: the agent copies canonical examples, and two shapes double the conformance surface and the prose. The canonical cross-filter example is short enough.
- **D4 — Reactions registered with `register_function`.** `FunctionDefinition(catalog_id=DEFAULT_CATALOG_ID, allowed_callers="rendererOnly", requires_user_activation=True, return_type="void")` with an `args_schema` each. They appear in `export_catalog_definition()["functions"]` automatically (`export.py` loops `list_functions()`). They do **not** go through `FunctionEvaluator`: they are side-effecting and executed by the renderer only on a user event.
- **D5 — A batch is allowed, a program is not.** `interactions.<event>` is one `Action` or an array of 1–3 `Action`s applied synchronously in order (e.g. `select` then `openOverlay`). No conditionals, no loops, no nesting.
- **D6 — `excludeSelf` defaults to true** (decided 2026-12-03). It is an argument of `setFilter`, default `true`: the emitting widget keeps all its marks with the selected one highlighted and the rest dimmed; every other widget with the column filters. The default is stated in the argument's schema description so the agent need not repeat it.
- **D7 — Overlay depth cap is 4** (decided 2026-12-03; contract defined, offer dormant until the `overlays` feature, D16/D20). The renderer refuses a 5th level by degrading. This spec adds the **static** counterpart: `validate_envelope` computes the longest `openOverlay` chain through `contentId` subtrees and rejects > 4 (`OVERLAY_DEPTH_EXCEEDED`) and cycles (`OVERLAY_CYCLE`) for every origin. Deeper than 4 means in-page detail; the guide says so.
- **D8 — Closed vocabulary, tiered severity, strictness by call site (revised v0.3).** The vocabulary is closed, but the consequence differs by kind (decision 3 of round 1). *Interactions and reactions* — unknown, invalid, not yet available, wrongly targeted — are **hard** errors that go through the repair loop. *Cosmetic props* — unknown prop, out-of-enum literal, inverted thresholds, unknown `Text` extension — are **stripped with a warning** (`strip_unknown_props`), not raised. Strictness is selected **by call site** (§2 table), never by the `origin` default: deterministic emitters run in report mode, LLM call sites strip, tests raise. Bindings are never value-checked. Reason: after `max_attempts=3` the producer degrades the whole surface to plain text, so a hard error on a cosmetic mistake costs more than the mistake.
- **D9 — `Text` hints stay in `metadata.extensions`.** `Text` is an official Basic primitive with a closed schema (`text`, `variant`, `weight`); a top-level `tone` would not validate against the vendored catalog. The callout is `Text` + `metadata.extensions = {"parrot_role": "callout", "parrot_tone": "good|warn|bad|info|neutral"}` — the same `parrot_role` channel that `lower()` already uses. For LLM origin the validator allows on `Text` exactly `parrot_role="callout"`, `parrot_tone` and the existing, legitimate `parrot_optional`, and rejects any other `parrot_*` key (`UNKNOWN_EXTENSION`, soft). The catalog guide documents the first two, which makes the viz-core rule "do not set `metadata.extensions` render hints" explicitly not apply to them. TOOL-origin Text roles remain valid; `props_mode` determines whether cosmetic findings are reported or raised, independently of origin.
- **D10 — `Chart` visual props live in the Pydantic source; `interactions` does not; `drill` is in neither.** `centerText`, `endLabels`, `rank`, `thresholds`, `variant`, `limit` are added to `StructuredChartConfig` (parity by construction, FEAT-473 G2; the DataAgent chart mode then advertises them too). `interactions` is hand-added to the catalog schema only (same mechanism as `DataTable.style`), because reactions are meaningless outside an A2UI surface and must not leak into the library-agnostic structured-output contract. **`drill` is not added to `StructuredChartConfig` in this version** (round 2, N8): it belongs to the `drill` feature, whose spec (FEAT-983 `a2ui-catalog-drill-navigation`) hand-adds `drill` to the catalog `CHART_SCHEMA` only — the same mechanism as `interactions`, never to `StructuredChartConfig` — and flips the flag in its own gate task. A `Chart` carrying `drill` while the feature is off has an unknown prop: it is **stripped with a warning** at LLM call sites, logged in report mode, raised in tests, and the chart renders plain (no breadcrumb, no `drillInto`). DataAgent advertises `StructuredChartConfig` directly (`bots/data.py:2370`); that schema must never advertise `interactions` or `drill`, including in all-feature tests.
- **D11 — One threshold model on the wire.** `ToneThresholds = {goodAt: number, warnAt: number, direction: "higher"|"lower"}` (FEAT-1074 D5), one `$defs` entry shared by `KPICard.thresholds`, `Chart.thresholds` and the `threshold` cell format. Bounds must be ordered for the direction; the validator rejects inverted bounds (`INVALID_PROP_VALUE`) — the same rule the renderer's `parseThresholds` applies. Units are the author's: compared against the raw value as sent.
- **D12 — Version the catalog additively; keep the catalog id.** Id stays `https://parrot.dev/catalogs/v1` (changing it would break resolution for every existing surface). Add `PARROT_CATALOG_VERSION = "1.1.0"` (minor: additive). `catalog_definition.json` forbids extra top-level keys, so the version rides in its `title` as `"parrot-catalog@1.1.0"`; the committed artifact and the vendored copy are compared on it. Producers do **not** stamp surfaces with the version (nothing branches on it; an older renderer ignores unknown props).
- **D13 — Guide examples are the golden fixtures.** The canonical examples are Python dicts (`guide_examples.py`, no package-data risk) read by the prompt builder and the conformance tests; the JSON fixtures vendored to other repos are rendered from them and drift-tested. The example the agent sees cannot drift from what the validator accepts or what the renderer renders.
- **D14 — Inline surfaces are static (revised v0.4).** `component_model(component, catalog_id=None, *, exclude=())` gains an exclusion tuple as part of its cache key. The **production authoring call in `bots/data.py:2368`**, before `client.ask`, passes `exclude=("interactions",)`; `inline/emitter.py` runs after authoring and cannot hide the schema itself. `_FIXED_RULES` also forbids interactions, and the emitter calls `build_surface(..., allow_interactions=False)` to reject any that still arrive (`INTERACTION_NOT_ALLOWED_INLINE`). A route-level test captures the actual `StructuredOutputConfig.output_type` passed to the client; helper-only tests are insufficient.
- **D15 — Overlay content is detached from the page tree.** The components an overlay shows (`openOverlay.contentId` and its subtree) are listed in `components` but are not in any `children`/`child` of the page; they are reachable only through the reaction. The producer's rule "every other component must be reachable from root via child/children" (`producer.py:229-230`) is amended to "… or through an `openOverlay` `contentId`". `validate_envelope` does not check reachability today (only dangling references), so no validator change is needed for this; the overlay chain walk (D7) is what keeps detached subtrees honest. The Basic `Modal{trigger,content}` stays available for a fixed modal with its own trigger; it cannot be opened from another widget's click, so it is not the interaction path.
- **D16 — Phase-gated vocabulary, evaluated lazily (revised v0.4).** The guide, schema, export artifact and validator offer only what the renderer ships (`ENABLED_FEATURES`; phase 1 = `cross-filter`: `setFilter`, `clear`, `Chart.pointClick`/`blankClick`, `DataTable.rowClick`, `KPICard.kpiClick`, `KPICard.aggregate`, `max_group_levels() == 2`). **The gate starts closed** (R3-4): `ENABLED_FEATURES` is initialised to the empty set and a separate, explicit task (Module 8) opens it with `{"cross-filter"}` only after navigator-svelte FEAT-1075 M1–M8 has merged. The constants are **functions and lazily applied** (`shipped_reactions()`, `max_group_levels()`, `offered_schema(component)`, `build_guide()`), never `Final` snapshots and never an import-time mutation of `SCHEMA`: `SCHEMA` keeps the full contract; filtering happens at export, validation and `component_model` time, and `catalog_header_instructions` calls `build_guide()` on every call, so a test that flips `ENABLED_FEATURES` sees schema, guide, validator and artifact change together. `select`, `selectTab`, `openOverlay`, `back`, `drillInto`, `Chart.drill`, `cellClick`, `Map.*`, 3–4-level `groupBy` are defined in the contract, tested with the flag on, and not offered. URL state is not in this version. Reason: an offered capability the renderer ignores teaches the agent to author dead widgets.
- **D17 — Single select.** `setFilter` `mode:"replace"` clears the column when the incoming value set equals the current one, so re-clicking a mark clears it; `toggle` is multi-select. No new reaction, no new mode (the maintainers, 3 Dec).
- **D18 — Strip gate and strip semantics (round 2, N4).** `strip_unknown_props` acts only on the four components this spec touches — `KPICard`, `InfoCard`, `DataTable`, `Chart` — because their `INSTRUCTIONS` are brought into step with `SCHEMA` here (`test_prose_names_each_prop_per_component`). Every other Parrot component (`Timeline`, `FilterBar`, `Map`, …) keeps today's behaviour; the gate widens to a component only when a test proves every backticked prop in its `INSTRUCTIONS` is in its `SCHEMA` (`test_instructions_props_are_in_schema`, parametrized per component, initially `xfail(strict)` for the others). Semantics, one rule per case, all emitting one warning `{code, component, path, prop, action}`: unknown prop → **dropped**; literal outside an `enum` → the prop is **dropped**; inverted thresholds → `thresholds` **dropped**; string over its D21 cap → **truncated** to the cap; `groupBy` longer than `max_group_levels()` → **truncated** to the first `max_group_levels()` entries; unknown `Text` `parrot_*` extension key → **dropped**. Bindings are never touched. Hard findings are never stripped.
- **D19 — KPIs and cross-filter (rewritten v0.4, D-A, D-B, D-E).** "Linked" means an `A2uiCanvas` linked session only: it is the one surface with a lane. `ReportSurface` (published, shared and exported reports) is baked and has no lane. (1) **Linked sessions.** KPIs and aggregates recompute because navigator-svelte **changes the lane** (FEAT-1075, its own module, a documented "Navigator delta" on the ported `linked/index.ts`): for every originating widget the lane keeps a frame variant filtered with the interaction filters **minus that origin**, honouring `excludeSelf` and `targets`, and each widget reads the variant that applies to it. FilterBar filters keep flowing exactly as today, byte for byte, with a regression test there. This spec only fixes the contract; it implements none of it. (2) **Report pages and static canvases.** A KPI recomputes from rows through `KPICard.aggregate` (D22), client-side, when interaction filters narrow those rows; `value` is the initial and fallback figure. (3) A KPI with a literal `value` and no `aggregate` does **not** narrow on a `ReportSurface`; `setFilter`'s description and the guide say so and promise nothing more.
- **D20 — Overlays are out of the report-builder offer.** `Page.overlays` and detached components belong to the master-detail phase; `openOverlay` is not offered to any consumer in phase 1.
- **D21 — Length caps live here.** Schema `maxLength`: `KPICard.sub` 80, `KPICard.tag` 24, `InfoCard.eyebrow` 48, `InfoCard.asOfLabel` 32, `Chart.centerText.caption` 32, `Chart.centerText.value` 16 (literal). They are enforced as soft findings (`INVALID_PROP_VALUE`, stripped) and the report-builder mirror reads them from the artifact instead of redefining them (RB round-1 answer). The numbers are this spec's choice (Q11).
- **D22 — `KPICard.aggregate`: KPIs computed from rows on report pages (round 2, D-B).** `aggregate = {source, column, fn}` with `source`: the id of a `DataTable`/`Chart` component on the same surface, or a data-model path (starting with `/`) that holds a row array; `column`: a string (a column of that row set); `fn`: `sum\|count\|avg\|min\|max\|countDistinct`. It is **phase-1 vocabulary**, offered with the `cross-filter` flag (the renderer ships it in FEAT-1075 M10), so while the gate is closed it is an unknown prop and is stripped. The renderer (navigator-svelte FEAT-1075) recomputes the figure from the rows of `source` that survive the interaction filters, on a `ReportSurface` and on a **static** canvas; on a linked `A2uiCanvas` it is **ignored**, because the lane's recompute wins there (R3-2); the authored `value` is the initial and fallback figure (no rows, unresolved source, non-numeric column). Report-builder emits it and passes it through (it is authorable on KPI components; materialize keeps the authored `aggregate` for bound KPIs). Validator: both findings are **hard**, unlike cosmetic props, because a wrong aggregate silently shows a wrong number (`AGGREGATE_SOURCE_DANGLING`: a component-id source that is absent from the page or is not a `DataTable`/`Chart`; a path source is checked against `dataModel` when the envelope carries one and reported, not raised, otherwise; `AGGREGATE_INVALID`: not an object, a missing key, `fn` outside the enum, `column` not a string). Example E5.
- **D23 — Validation receives explicit context.** The pure helpers receive `origin` and `surface_catalog_id` as required keyword arguments; resolve each component using its own `catalogId` first, then the surface default, through the existing catalog resolver. Never infer origin from `props_mode`, and never select a schema by an ambiguous bare component name. Strip and validate use the same context; unresolved catalogs retain their structural error rather than triggering destructive stripping.
- **D24 — Partial updates validate merged component state and preserve authoring provenance.** `existing_components: Mapping[str, Component] | None` replaces the proposed id-only set. With a trusted snapshot, merge updates by id without mutating either input, then validate whole-state structure, schemas, references, target types and overlay cycles/depth. Retain the incoming patch ids separately: producer-origin restrictions apply only to incoming components, never retroactively to unchanged TOOL-authored state. Without a snapshot, perform local checks only and report incomplete context as `VALIDATION_CONTEXT_INCOMPLETE`; do not certify whole-surface conformance or raise merely because root/a referenced unchanged component is absent from the patch. Full-surface consumers must supply the snapshot.
- **D25 — Version increments require an immutable comparison.** Current artifact/lock equality proves freshness only. A separate CI check compares against the lock and artifact at the trusted PR-base or push-before commit. A changed artifact hash requires a strictly greater semantic version even if the current lock was regenerated. Missing/unresolvable history is an error; initial bootstrap is allowed only when neither artifact nor lock exists in the resolved baseline commit.

### Component Diagram

```
 navigator-svelte (renderer)                         ai-parrot (this spec)
 ───────────────────────────                         ─────────────────────────────────────────────
 schema/parrot_catalog.json  ◀── re-vendor ──────── catalog/parrot/spec/parrot_catalog.json  (generated, committed, drift-tested)
 __fixtures__/agent-output/*.json ◀── re-vendor ─── tests/outputs/a2ui/fixtures/agent_output/*.json  (valid + invalid; rendered from guide_examples.py)
 report-builder (same artifact, --target)
 schema-conformance.test.ts (reads both)                         ▲
                                                                  │ export_catalog_definition()
                      ┌───────────────────────────────────────────┴─────────────────────────────┐
                      │ catalog/parrot/<component>.py   SCHEMA + INSTRUCTIONS (System A props)   │
                      │ catalog/parrot/_interactions.py INTERACTIONS_SCHEMA, 7 reaction functions│
                      │ catalog/parrot/guide.py         CATALOG GUIDE (header) + examples (dicts)┼──▶ catalog_header_instructions()
                      │ catalog/_conformance.py         validate_components / strip_unknown_props│        │
                      └───────────────────────────────────────────┬─────────────────────────────┘        ▼
                                                                   │ strip_unknown_props → validate_envelope   producer.generate_envelope
                                                                   ▼                                  (system prompt + repair loop)
                                                       CatalogValidationError{hard codes}  ──▶ retry prompt names the available reactions
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `catalog/__init__.py:validate_envelope` | extends | keywords `props_mode`, `allow_interactions`, `existing_components`; merges update state before structural gates and delegates with explicit origin/catalog context (D23–D24) |
| `catalog/__init__.py:_child_ids` | reuses | wrapped by `component_refs` (adds `Tabs.tabs[].child`, `Modal.content`) |
| `builders.py:build_surface` (:83, origin default :90) | extends | keywords `props_mode` (default report), `allow_interactions`; `origin` default unchanged |
| `baking.py:_bake_component` (:194) | extends | drop `interactions` before resolving (M7); fixes the raw-envelope lanes (`echarts.py:141`, `folium_map.py:297`, `pdf.py:166`), defence in depth for the lowered ones |
| `component_model` (`catalog/_model.py`) | extends | `exclude=()` keyword (inline paths hide `interactions`); cache isolation between filtered/unfiltered models and between phases |
| `bots/data.py:2368,2370` | extends / verifies | inline authoring passes `exclude=("interactions",)`; structured-chart schema contains neither `interactions` nor `drill` |
| `catalog/__init__.py:catalog_header_instructions` | extends | return `build_guide()` (called on every call, D16) for `DEFAULT_CATALOG_ID` (today only viz-core) |
| `catalog/base.py` | extends | new error-code constants, `PARROT_CATALOG_VERSION` |
| `catalog/parrot/{kpicard,infocard,datatable,map}.py` | extends | new props (incl. `KPICard.aggregate`) in `SCHEMA`, `INSTRUCTIONS`, selective `lower()` |
| `catalog/parrot/chart.py` + `models/outputs.py:StructuredChartConfig` | extends | visual props via Pydantic (no `drill`, D10); `interactions` hand-added |
| `catalog/export.py` | extends | version in `title`; enabled-only export through `offered_schema` (lazy, D16); shared `function_document` helper (also used by `export_functions`, :172-190); CLI to write the artifact |
| `producer.py:generate_envelope` / `_repair_prompt` | extends | `strip_unknown_props` between the response extraction (`:250`) and `validate_envelope` (`:255`); `ProducerResult.warnings`; the repair prompt already embeds the hard-error text |
| `inline/prompt.py` + `inline/emitter.py` | extends | `_FIXED_RULES` forbids `interactions`; `emitter.py:218` hands `validate_envelope`/`build_surface` a **dict**, so the inline strip runs at **dict level** (`strip_unknown_props` accepts component dicts as well as `Component`s) just before that call, and it validates with `allow_interactions=False` (D14) |
| `producer.py` system prompt | extends | one clause, only when `overlays` is enabled: overlay content is reachable through `openOverlay` (D15) |
| `tests/outputs/a2ui/conformance/` | extends | agent-output golden suite |
| deterministic emitters (read, **not edited**: default report mode) | unchanged | `adapters/structured.py:202,257,322`, `builders.py` wrappers `:152-508` and `:754`, `linked/service.py:136`, parrot-formdesigner `extractors/a2ui.py:189` and `renderers/a2ui.py:489`, plus the §2 call-site table |
| navigator-svelte `a2ui/schema/`; navigator-report-builder | consumers | re-vendored artifact + fixtures + goldens (M5, `--target`) |

### Data Models

**ToneThresholds** (shared `$defs`, D11):

```json
{"type":"object","additionalProperties":false,
 "properties":{"goodAt":{"type":"number"},"warnAt":{"type":"number"},"direction":{"enum":["higher","lower"]}},
 "required":["goodAt","warnAt","direction"]}
```

**System A props** — all optional; descriptions (abbreviated here) are the agent-facing text and are final in the task:

| Component | Prop | Schema | Notes for the agent |
|---|---|---|---|
| `KPICard` | `sub` | string, ≤ 80 | secondary line under the label ("14 still open") |
| | `tone` | enum `good\|warn\|bad\|hl\|neutral` (`hl` = highlight in the accent colour, no good/bad meaning) | explicit tile tone; **wins over** `thresholds`. Colours the tile and value; `higherIsBetter` still colours the delta only |
| | `thresholds` | `ToneThresholds` | tone derived from the numeric `value`; `value` must be a number or a binding to one |
| | `tag` | string, ≤ 24 | small pill after the label (`Proposed`, `Proxy`, `Needs data`) |
| | `target` | number | renderer-read today, undescribed: progress toward a target |
| | `aggregate` | `{source: string, column: string, fn: sum\|count\|avg\|min\|max\|countDistinct}` | D22. Recompute the figure from the rows of `source` (a `DataTable`/`Chart` id on this surface, or a `/path` to a row array) when interaction filters narrow them; `value` is the initial and fallback figure. Use it for any KPI that must follow a cross-filter on a report page or static canvas; a linked `A2uiCanvas` ignores it (the lane recomputes) |
| | `interactions` | `{kpiClick}` | see Interaction vocabulary (phase 1) |
| `InfoCard` | `variant` | enum `default\|hero` | `hero` = page header block, rendered **without a card frame** (per-variant frame in the renderer's `registry.ts`, FEAT-1074) |
| | `eyebrow` | string, ≤ 48 | small uppercase line above the title (hero) |
| | `asOf` | string, ISO-8601, or binding | "data as of" stamp; unparseable renders nothing |
| | `asOfLabel` | string, ≤ 32 | default "Data as of" |
| `DataTable` | `style` | enum + `ledger` | navy-header ledger table |
| | `title` | string | renderer/`lower()` already read it; was undescribed |
| | `variant` | enum `grouped\|pivot\|formatted` | report variants; `map` deferred (§1) |
| | `groupBy` | array of column names, `maxItems: max_group_levels()` (2 today; 4 with the `nested-grouping` feature) | grouped variant; levels outermost first. The renderer draws 2 levels today (`rich-table.ts` `groupRows` slices to 2); 3–4 land with navigator-svelte `a2ui-nested-grouping` — see Risk R2 |
| | `measures` | array of `{field, aggregate: sum\|count\|avg\|min\|max, label?}` | one per subtotal column |
| | `pivot` | `{rows, column, measure, aggregate?}` | pivot variant |
| | `formats` | map column name → cell format: `{kind:"badge", tones?}` · `{kind:"bar", max?}` · `{kind:"threshold", thresholds: ToneThresholds}` (the legacy `good/warn/higherIsBetter` shape still renders but is not offered) · `{kind:"heat"}` | per-column cell rendering |
| | `interactions` | `{rowClick}` (phase 1; `cellClick` later) | |
| `Chart` | `centerText` | `{value?: "total"\|string (≤ 16), caption?: string (≤ 32)}` | **donut only**: the half gauge ignores it (R3-1). Schema description: "Centre label of a `donut` chart only; ignored by every other type and variant." |
| | `endLabels` | boolean \| `value` \| `value-pct` | horizontalBar value labels at bar ends |
| | `rank` | boolean | first bar in the accent colour |
| | `thresholds` | `ToneThresholds` | colours bars / gauge bands by tone |
| | `variant` | enum `half\|split\|ranked` | `half`: gauge only; `split`: segmented bar; `ranked`: top-N list (renderer-read today) |
| | `limit` | integer ≥ 1 | top-N for `ranked` |
| | `drill` | `{levels: [col…] (2–4), breadcrumb?: boolean (default true)}` | **defined, not offered, not in `StructuredChartConfig`** until the `drill` feature (D10, D16); with the feature off it is an unknown prop and is stripped |
| | `interactions` | `{pointClick, blankClick}` (phase 1; chart types per the vocabulary notes) | |
| `Map` | `interactions` | `{featureClick, blankClick}` | **defined, not offered** in phase 1 |
| `Text` (Basic) | `metadata.extensions.parrot_role = "callout"`, `parrot_tone` ∈ `good\|warn\|bad\|info\|neutral` (default `neutral`) | | D9; one tone vocabulary, see Interaction vocabulary |

**Renderer-read-but-undescribed audit (the gap table).** The task's first step re-runs `grep -n "node\.\|resolveProp" a2ui/parrot/*.svelte` on navigator-svelte and every prop found there that is neither in the table above nor in the explicit "Deferred" list is reported (not silently added): `variant:"map"`, `lat`, `lon`, `mode`, `colorBy`, `popup`, `height`, `maxVisibleRows` are the known deferred set.

### Interaction vocabulary

**Phase gating (D16).** The contract below defines all seven reactions and every event. What the agent is **offered** — schema, guide, export artifact and validator — is the subset the renderer ships, selected by the phase **functions** in `_interactions.py` (no other place decides, and none of them is a snapshot: each reads `ENABLED_FEATURES` when called, D16):

```python
ENABLED_FEATURES: frozenset[str] = frozenset()   # the gate starts CLOSED (R3-4); Module 8 sets {"cross-filter"}; a plain module variable tests may rebind
FEATURE_REACTIONS = {"cross-filter": {"setFilter", "clear"}, "selection": {"select"}, "tabs": {"selectTab"},
                     "overlays": {"openOverlay", "back"}, "drill": {"drillInto", "back"}}
def shipped_reactions() -> frozenset[str]: ...   # union of FEATURE_REACTIONS for the features in ENABLED_FEATURES, read at call time
def max_group_levels() -> int: ...               # 4 if "nested-grouping" in ENABLED_FEATURES else 2
```

| Phase | Feature flag | Adds | Renderer spec that ships it |
|---|---|---|---|
| 1 (opened by Module 8, not by the first merge) | `cross-filter` | `setFilter`, `clear`; events `Chart.pointClick`, `Chart.blankClick`, `DataTable.rowClick`, `KPICard.kpiClick`; `KPICard.aggregate` (D22); `max_group_levels() == 2` | navigator-svelte FEAT-1075 (M1–M8 renderer + M10 `aggregate`, all merged) |
| later | `selection` | `select` (+ a reader: master/detail) | navigator-svelte FEAT-1090 (spec FEAT-983) |
| later | `tabs` | `selectTab` | navigator-svelte FEAT-1090 (spec FEAT-983) |
| later | `overlays` | `openOverlay`, `back`, `Map.featureClick`, `DataTable.cellClick` | master-detail/overlays spec |
| later | `drill` | `drillInto`, `back`, `Chart.drill` prop | navigator-svelte FEAT-1090 (spec FEAT-983) |
| later | `nested-grouping` | `max_group_levels() == 4` | nested-grouping spec |

A deferred reaction or prop is **defined** (its `FunctionDefinition`, arg schema and fixtures exist and are tested with the flag enabled) but is **not offered**: absent from the exported artifact and the guide's positive inventory, and rejected by the validator with `REACTION_NOT_YET_AVAILABLE` (a hard error that goes through the repair loop and names the available reactions). URL state is **not in this version**. Enabling a phase is a one-line change to `ENABLED_FEATURES` plus the re-vendor; because nothing is snapshotted, a test flips the same variable and sees schema, guide, validator and artifact change together. A phase change passes the renderer, measurement and version gates before production re-vendoring. A labelled negative diagnostic may name an unavailable reaction without offering it.

**The `interactions` prop.** `object`, `additionalProperties: false`, keys = the events the component can emit *in the enabled phase*; each value is an `Action` or an array of 1–3 `Action`s (D5):

```json
{"interactions": {"pointClick": {"functionCall": {"call": "setFilter",
    "args": {"column": "state", "values": [{"path": "/$event/category"}]}}}}}
```

`functionCall.call` MUST be an enabled reaction. `functionCall.catalogId`, when present, MUST equal `DEFAULT_CATALOG_ID`. `Action.event` is rejected for LLM origin (D2). `interactions` on a component that emits nothing (`InfoCard`, `Text`, `Timeline`, `FilterBar`, `Map` in phase 1, …) is a hard error (`INTERACTION_NOT_ALLOWED_ON_COMPONENT`). Component ids named in args are checked for existence **and type**: `targets` must name `Chart`/`DataTable`/`KPICard`/`Map` components, `widget` a `Chart`, `tabs` a `Tabs`, `contentId` any component (`INTERACTION_TARGET_DANGLING` / `INTERACTION_TARGET_TYPE`). For a partial `UpdateComponents`, callers supply `existing_components` (the surface's complete id-to-component snapshot) and its `surface_catalog_id`. Validation overlays the patch on that snapshot before checking structure, target existence/type and overlay chains. Duplicate ids within the patch are still errors; replacing an existing id is normal. With no snapshot, missing root and references outside the patch are unresolved, not proof of invalidity: emit `VALIDATION_CONTEXT_INCOMPLETE` diagnostics, validate locally decidable constraints, and do not claim a full conformance pass (D24).

**Events, per emitting component** (phase-1 rows marked ●; the rest are defined, not offered). The payload is the template scope `/$event/…`, resolved when the user acts, never when the surface loads:

| Component | Event | `/$event` payload | Reactions (defined) | Phase |
|---|---|---|---|---|
| `Chart` | `pointClick` | `{category, series, value, dataIndex}` (+ `row` when the mark is one source row); `category` is the x value as a string (for `scatter`, `String(x)`) | `setFilter`, `clear` ●; `select`, `openOverlay`, `drillInto`, `selectTab` later | ● |
| | `blankClick` (chart background) | `{}` | `clear` ●; `back` later | ● |
| `DataTable` | `rowClick` | `{row, rowKey, index}`: `index` is the row's index in the widget's **source rows**, i.e. its unfiltered `data` (never the sorted, filtered or visible position; R3-3); `rowKey` is `String(row.id)` when the row has an `id`, else `String(index)` | `setFilter`, `clear` ●; `select`, `openOverlay`, `selectTab` later | ● |
| | `cellClick` | `{row, column, value}` | as `rowClick` | later |
| `KPICard` | `kpiClick` | `{metric, value, period}` — `metric` is the card's `label`; `period` is the selected period preset key (`report`, `1w`, …) or **`null`** when the card has no period selector (never an empty string or a default key; FEAT-950 wins over any renderer default) | `setFilter`, `clear` ●; others later | ● |
| `Map` | `featureClick`, `blankClick` | `{properties, id}` / `{}` | as above | later |

Per-event notes the validator enforces (`EVENT_NOT_EMITTED_BY_VARIANT`):
- `Chart.pointClick` / `blankClick` only for `type` ∈ `bar`, `horizontalBar`, `line`, `area`, `pie`, `donut`, `scatter` (`POINT_CLICK_CHART_TYPES`) and `variant` unset. Not emitted by `gauge`, `funnel`, `waterfall`, `heatmap`, `treemap`, `radar`, `map`, nor by `variant` `half`/`split`/`ranked`. A chart whose `type` is a binding is rejected: the type must be literal for an interactive chart.
- Chart combinations (N8): `stacked` — `pointClick` fires for the clicked segment (`series` is that segment's `y` name, `category` its x); `splitSeries` — each small chart emits its own `pointClick`/`blankClick` with its own `series`; `seriesTypes` (mixed bar/line/area) — every mark emits, same payload shape; `layout:"half"` is a **width hint only** and changes nothing (do not confuse it with `variant:"half"`, the half gauge, which emits nothing). `pie`/`donut`: `category` is the slice name, `series` is `y[0]`.
- `DataTable.rowClick` is emitted by the flat grid and by `variant:"formatted"`; `variant:"grouped"` and `variant:"pivot"` emit **nothing** in phase 1 (rowClick rejected with `EVENT_NOT_EMITTED_BY_VARIANT`; leaf-row filtering of a grouped table moves to the nested-grouping follow-up, T5-1). Group headers and subtotal rows never emit. **A server-paged or capped table emits nothing** (`truncated: true` or `totalRows` present): filtering a partial row set would mislead, so `rowClick` is rejected with `EVENT_NOT_EMITTED_BY_VARIANT`.
- `DataTable.cellClick`, `Map.*` are not offered in phase 1.

`drillInto` would be valid only on `Chart.pointClick`; the `Chart.drill` prop is defined and not offered until the `drill` feature lands.

**Reaction functions and their arguments** (`args_schema` of each `FunctionDefinition`; every `DynamicString` slot accepts a literal or a binding such as `{"path":"/$event/row/state"}`):

| Function | Arguments | Behavior (the sentence in the schema description) | Phase |
|---|---|---|---|
| `setFilter` | `column: string` (required) · `values: array<DynamicString>` (required, ≥ 1) · `mode: "replace"\|"toggle"` (default `replace`) · `excludeSelf: boolean` (default **`true`**) · `targets: array<componentId>` (optional; default every widget that has `column`) | Filters other widgets to rows where `column` ∈ `values`. **`replace` is single-select: it clears the column's filter when `values` equal the current ones**, so re-clicking the same mark clears it. `toggle` is multi-select: it adds or removes each value. With `excludeSelf` the emitter keeps all its marks, the selected one highlighted and the rest dimmed. On an `A2uiCanvas` linked session every widget — KPIs included — recomputes (the lane keeps a per-origin filtered frame variant, D19); on a `ReportSurface` a KPI recomputes only if it declares `aggregate` (D22), and a KPI with a literal `value` and no `aggregate` does **not** narrow. A `targets` id that does not exist is a no-op with a degrade record at runtime | ● |
| `clear` | `scope: "filters"\|"all"` (default `all`) · `column: string` (only with `filters`) | Clears interaction filters (all, or one column). Filters set through the FilterBar are never cleared by `clear`. The enum offers only `filters` and `all` in phase 1; a renderer tolerates `selection`/`drill` defensively as no-ops, but they are not in the schema and the validator rejects them (`INVALID_REACTION_ARGS`) | ● |
| `select` | `scope: string` · `key: DynamicString` | Records the selected entity for a named scope; has no reader until master/detail ships | later |
| `openOverlay` | `contentId: componentId` (literal) · `presentation: "modal"\|"drawer"` (default `modal`) · `title: DynamicString` · `filters: array<{column, values}>` · `context: object<string, DynamicString>` | Opens the subtree rooted at `contentId` in an overlay stacked on the current one; **maximum 4 levels**. `filters` apply only inside this overlay; `context` is readable inside at `/$overlay/<key>`. The overlay header provides Back, ×, Esc and backdrop close | later |
| `drillInto` | `value: DynamicString` · `widget: componentId` (default: emitter) | Pushes `value` on the drill path of a chart declared with `drill` | later |
| `selectTab` | `tabs: componentId` (a `Tabs`) · `index: integer ≥ 0` | Activates a tab | later |
| `back` | `widget: componentId` (optional) | With `widget`: one level up its drill path. Without: closes the top overlay, else no-op | later |

**Overlays are out of the report-builder offer (D20).** `Page.overlays` and detached components are specced with the master-detail phase; no consumer is offered `openOverlay` in phase 1, so the detached-content rule (D15) and the overlay-depth walk are specified but dormant.

**Tone vocabulary the agent sees (one table).** Tones: `good`, `warn`, `bad`, `neutral` everywhere a tone exists. `hl` exists on `KPICard.tone` only and means *highlight in the accent colour, no good/bad meaning*. `info` exists on the `Text` callout only (context, not a judgement). Anything else is `INVALID_PROP_VALUE`.

**Loop and safety rules the validator enforces statically:** a reaction chain cannot re-open a content id already on the chain (`OVERLAY_CYCLE`); chain length ≤ 4 (`OVERLAY_DEPTH_EXCEEDED`); at most 3 actions per event (schema). Runtime guards (equal-value writes are no-ops, no emission from effects) belong to the renderer specs.

### Validation: severity by call site, new error codes

**Two severities (D8, D18).** *Hard* errors raise `CatalogValidationError` and go through the producer's repair loop: everything about `interactions`/reactions, plus the existing structural gates. *Soft* findings concern cosmetic props: an unknown prop, an out-of-enum literal, inverted thresholds, an unknown `parrot_*` extension on `Text`. Soft findings are **stripped with a warning** (semantics in D18; gated to `KPICard`, `InfoCard`, `DataTable`, `Chart`), not raised.

Strictness is chosen **by call site**, not by the `origin` default:

| Call site | Props (soft) | Interactions and aggregate (hard) | Notes |
|---|---|---|---|
| `producer.generate_envelope` (`producer.py:190-220`) — LLM freeform | `strip_unknown_props` **between `producer.py:250` and `:255`** (after the envelope is extracted, before `validate_envelope`); warnings in `ProducerResult.warnings` | raised, repair loop | after `max_attempts=3` the producer degrades to **plain text** (`ProducerResult.degraded`), so a hard error that the model cannot fix costs the whole surface — the reason cosmetic findings are soft |
| `inline/emitter.py:218` — LLM inline | `strip_unknown_props` at **dict level** just before the call (`emitter.py:218` passes a dict, not `Component`s) | `interactions` forbidden (`allow_interactions=False`) | D14 |
| `adapters/structured.py:202,257,322` — structured chart/table/map | `props_mode="report"` (log only) | raised if present | deterministic; `build_surface(…, origin=TOOL)` |
| `builders.py` wrappers `:152-508` and `:754` | `report` | raised | every deterministic wrapper goes through `build_surface`, whose default `props_mode` is `"report"` |
| `linked/service.py:136` — linked surfaces | `report` | raised | `validate_envelope(envelope, origin=TOOL)` keeps its default |
| `infographic_recipes/runner.py:628,638`, `infographic_toolkit.py:1068,1077,1421`, `metrics/shapes.py:155,192` | `report` | raised | deterministic; `build_surface` keeps its `origin=LLM` default (`builders.py:90`: it gates actions/inline rows, unrelated); the new keyword `props_mode` (default `"report"`) carries the props decision |
| parrot-formdesigner `extractors/a2ui.py:189`, `renderers/a2ui.py:489` | `report` | raised | deterministic emitters in a satellite package; no edit, they inherit the default |
| navigator-report-builder (separate repo) | `report` | raised | consumes the pure validator `validate_components(...)` or the artifact; may emit `parrot_role`/`parrot_tone` (the `Text` allow-list binds LLM authoring only) |
| tests / `parrot_catalog` fixtures | `props_mode="raise"` | raised | strict sweep |

| Code | Severity | Raised when |
|---|---|---|
| `UNKNOWN_PROP` | soft | top-level prop of a Parrot-catalog component not in `SCHEMA` ∪ common props ∪ `{interactions}`; message lists the allowed props |
| `INVALID_PROP_VALUE` | soft | literal outside an `enum`, inverted thresholds, `groupBy` longer than `max_group_levels()`, length cap exceeded; bindings never value-checked (the strip action per case is D18) |
| `UNKNOWN_EXTENSION` | soft | `Text` only: a `parrot_*` key outside `{parrot_role="callout", parrot_tone, parrot_optional}`. Other components' `parrot_optional`, `parrot_variant`, `parrot_grid` are legitimate and never checked |
| `UNKNOWN_REACTION` | hard | `functionCall.call` not among the defined seven; the message lists **only the shipped reactions** and the nearest shipped match, and never names an unshipped one |
| `REACTION_NOT_YET_AVAILABLE` | hard | a defined reaction whose feature is not enabled; the message echoes the author's own name and lists only the shipped reactions |
| `INVALID_REACTION_ARGS` | hard | args fail the reaction's `args_schema` (a binding in `contentId` included) |
| `REACTION_NOT_ALLOWED_ON_EVENT` | hard | per the matrix, or an event name the component does not emit |
| `EVENT_NOT_EMITTED_BY_VARIANT` | hard | the per-event notes above (chart type/variant, pivot) |
| `INTERACTION_NOT_ALLOWED_ON_COMPONENT` | hard | `interactions` on a non-emitting component |
| `INTERACTION_EVENT_RESERVED` | hard | `Action.event` inside `interactions` (LLM) |
| `INTERACTION_TARGET_DANGLING` / `INTERACTION_TARGET_TYPE` | hard | id missing / wrong component type |
| `OVERLAY_DEPTH_EXCEEDED` / `OVERLAY_CYCLE` | hard | static chain > 4 / cycle (dormant until `overlays`) |
| `INTERACTION_NOT_ALLOWED_INLINE` | hard | `interactions` on an inline-authored component |
| `VALIDATION_CONTEXT_INCOMPLETE` | diagnostic | partial update without existing component state; whole-surface structure, external target types and cross-update overlay chains remain unverified; logged regardless of `props_mode`, never upgraded as a cosmetic error |
| `AGGREGATE_SOURCE_DANGLING` | hard | `KPICard.aggregate.source` names a component id that is absent from the page or is not a `DataTable`/`Chart` (a `/path` source is checked against `dataModel` when present) |
| `AGGREGATE_INVALID` | hard | `aggregate` is not an object, lacks `source`/`column`/`fn`, `fn` outside the enum, or `column` is not a string |

**First-shot rate.** `scripts/a2ui/measure_first_shot.py` is manual and outside deterministic CI, but its result is **required enablement evidence**, not an optional completion claim. Run the fixed canonical intents (phase 1: E1, E3, E5) × 5 phrasings filtered to the candidate phase; never penalize phase 1 for requests requiring unavailable overlays/drill. Report model/provider, candidate commit, enabled flags, prompt-set hash, counts and rates for attempt 1, attempt ≤ 3, degradation and stripped props. The interaction-intent denominator is explicit; zero interaction prompts is invalid evidence. Record the report in the Completion Note. Missing evidence or attempt-1 validity below 70 % blocks production enablement and re-vendoring of that phase; revise the guide and repeat. Candidate-phase tests/measurement may enable flags in isolation before production rollout. The 70 % threshold is chosen by this spec (Q10).

The existing `ACTION_NOT_ALLOWED_FOR_LLM` gate (a component's top-level `action`) is untouched: `interactions` is a different property.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: interaction vocabulary, phase functions, reaction functions | R7 | `register_function` — verified: `catalog/__init__.py:268`; `FunctionDefinition` — `base.py:274`; `Action`/`FunctionCall` — `models.py:250,174`; function export wrapper — `export.py:172-190`. Does NOT Exist: any `setFilter`/`openOverlay` definition (`grep -rn "setFilter\|openOverlay" packages/ai-parrot/src` → empty) | G1, G3 | 1 module + shared export helper | ~260 |
| M2: System A props on components | R6 | `KPICARD_SCHEMA`/`INFOCARD_SCHEMA` — `kpicard.py:15`, `infocard.py:18`; `DATATABLE_SCHEMA["properties"]["style"]` — `datatable.py:37`; `StructuredChartConfig` — `models/outputs.py:337`; `derive_schema` | G1, G2 | edits at existing sites + `lower()` additions | ~220 |
| M3: conformance validator + strip + call sites | R7 | `validate_envelope` — `catalog/__init__.py:763`; `_child_ids` — `:491`; code pattern — `base.py:59-100`; `jsonschema` imported (`__init__.py:35`) | G5 | `_conformance.py`, 18 codes, contextual/partial-update checks, call-site edits | ~340 |
| M4: agent guidance | R7 | `catalog_header_instructions` — `__init__.py:292`; `catalog_instructions` — `:315`; `build_component_prompt`/`_FIXED_RULES` — `inline/prompt.py:43`; `component_model`; actual authoring call — `bots/data.py:2368` — `_model.py` | G1, G4 | `guide.py`, `guide_examples.py` (dicts), `INSTRUCTIONS` edits, `component_model(exclude=…)` | ~180 + prose |
| M5: version lock, baseline CI guard, export artifact, re-vendor script | R6 | `write_catalog_definition` — `export.py:299`; drift-test pattern — `tests/outputs/a2ui/catalog/test_spec_vendored.py` | G6 | version const + lock, CLI, `check_catalog_version.py`, CI step, `revendor.py` (incl. shared golden) | ~240 |
| M6: tests, goldens, docs page | R7 | `conformance/test_all_emitters.py`, `test_producer.py`, `test_catalog_parity.py`, `golden/*_lowered.json` | G2, G4–G6 | test files + fixtures + wiki page | ~600 tests |
| M7: static lanes (baking) | R6 | `_bake_component` — `baking.py:194` (dumps whole component then `_resolve_value`, which raises `BakeError` on an unresolvable pointer) | G2 | strip `interactions` before resolving | ~15 |
| M8: open the gate (separate task) | R6 | `ENABLED_FEATURES` (M1); `revendor.py` (M5) | G6 | one constant, regenerated artifact + lock, re-vendor | ~10 |

Totals: 8 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 4 · deferred 8 · est. new LOC ~1,180 (estimated before D23–D25; merged-state validation and the version guard will increase it).

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | arg schemas, phase table, matrix in §2 | — |
| M2 | yes | prop tables in §2; `lower()` rule | — |
| M3 | no | codes/severities fixed in §2; the call-site edits and the `Tabs`/`Modal` walk touch shared code | Q5 (report-mode default flip) |
| M4 | no | wording is the product; examples fixed | needs a live-model spot check (`measure_first_shot.py`) |
| M5 | yes | lock file shape, merge markers, `--target` layout table | — |
| M6 | yes | fixture list and expected codes in §4 | — |
| M7 | yes | phase-1 reaction stripping plus explicit overlay-context characterization | — |

### Module 1: Interaction vocabulary, phase functions and reaction functions
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (new); `…/catalog/parrot/__init__.py` (import for registration); `…/catalog/export.py` (shared function-document helper)
- **Responsibility**: own `INTERACTIONS_SCHEMA`, per-component event schemas, the seven `FunctionDefinition`s, `EVENT_REACTIONS`, the phase **functions** (D16: `shipped_reactions()`, `max_group_levels()`, `offered_schema()`; nothing is a `Final` snapshot and nothing mutates a `SCHEMA` at import), `ToneThresholds` `$defs` and the length caps (D21). Registers **all seven** functions (the contract). `export_catalog_definition` includes only enabled **Parrot reactions**, preserving the Basic functions when `include_basic=True`. Extract a corrected `FunctionCallValidationSchema` wrapper into `function_document(...)`, shared with `export_functions()`; do not copy the existing wrapper defects. Properties are `call:{const:name}`, `catalogId:{const:catalog_id}` (optional), and `args:args_schema`, with `additionalProperties:false`. Require `call`; also require `args` whenever `{}` does not validate against `args_schema` (using the same JSON Schema dialect/registry as conformance). Omitted args are interpreted as `{}` by the validator, so optional-argument functions such as `clear` stay valid. Preserve caller policy explicitly: catalog definitions pass their `allowed_callers`, while the executor path retains its existing rendererOnly-for-activation / rendererOrAgent-otherwise policy. Reject inconsistent activation/caller combinations. All seven reactions require user activation and rendererOnly. Validate both the catalog meta-schema and actual call instances; wrong catalog ids, missing mandatory args, unknown args and valid explicit catalog ids must agree with conformance.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py  (new)
  from typing import Any, Final
  from parrot.outputs.a2ui.catalog import register_function            # verified: catalog/__init__.py:268
  from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition  # base.py:53,274

  DEFINED_REACTIONS: Final[tuple[str, ...]] = ("setFilter","select","openOverlay","drillInto","selectTab","back","clear")
  ENABLED_FEATURES: frozenset[str] = frozenset()   # starts CLOSED (R3-4); Module 8 opens it; plain module variable, rebound by tests; read at call time
  FEATURE_REACTIONS: Final[dict[str, frozenset[str]]]
  def shipped_reactions() -> frozenset[str]: ...      # derived from ENABLED_FEATURES on every call
  def max_group_levels() -> int: ...                  # 2; 4 when "nested-grouping" is enabled
  MAX_OVERLAY_DEPTH: Final[int] = 4
  MAX_ACTIONS_PER_EVENT: Final[int] = 3
  POINT_CLICK_CHART_TYPES: Final[frozenset[str]]
  EVENT_REACTIONS: Final[dict[str, dict[str, frozenset[str]]]]   # the §2 matrix (defined, not gated)
  def interactions_schema(component: str) -> dict[str, Any] | None:
      """Schema of ``interactions`` for ``component`` limited to enabled events; None when it emits nothing yet."""
  def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:
      """Deep copy of ``schema`` with deferred props removed and ``groupBy.maxItems`` = ``max_group_levels()``; never mutates ``schema``."""
  def reaction_args_schema(name: str) -> dict[str, Any]: ...
  # catalog/export.py (modifies)
  def function_document(name: str, args_schema: dict[str, Any], *, catalog_id: str,
                        return_type: str, allowed_callers: str, requires_user_activation: bool) -> dict[str, Any]: ...
  ```
  Each `FunctionDefinition`: `allowed_callers="rendererOnly"`, `requires_user_activation=True`, `return_type="void"`.

### Module 2: System A props on the components
- **Path**: `…/catalog/parrot/kpicard.py`, `infocard.py`, `datatable.py`, `chart.py`; `packages/ai-parrot/src/parrot/models/outputs.py` (`StructuredChartConfig`)
- **Responsibility**: add the props of §2 to each `SCHEMA` (hand-written directly; `Chart` through the Pydantic model, `interactions` hand-added, D10), with agent-facing descriptions and the D21 length caps; `KPICard.aggregate` (D22) is hand-written in `KPICARD_SCHEMA`. `SCHEMA` holds the **full contract** (`groupBy.maxItems = 4`, `interactions` for every event); the offered view is computed **lazily** by `offered_schema(component, SCHEMA)` at export, validation and `component_model` time (phase-1 events only, `groupBy.maxItems = max_group_levels()`, so `Map` has no `interactions` in phase 1). `Chart.drill` is **not** added to `StructuredChartConfig` (D10); with the feature off it is an unknown prop on a `Chart`. The deferred E4 fixture is validated with the `enable_all_features` fixture, which also adds a test-only `drill` property to the `Chart` schema, because the real field lands with the drill spec. Phase changes in tests must also invalidate phase-derived generated-model caches; off/on/off tests prove restoration, not merely additive enablement. `lower()` rule: static lanes keep content — `KPICard.sub` and `InfoCard.eyebrow`/`asOf` become `Text` children with `parrot_role` `sub`/`eyebrow`/`asof`; `KPICard.tone` rides as `parrot_tone`; `aggregate`, `interactions` and everything else are ignored by `lower()` (the baked `value` is what a static lane shows).
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # kpicard.py (modifies KPICARD_SCHEMA :15) · infocard.py (INFOCARD_SCHEMA :18) · datatable.py (style enum :37 + new props)
  # models/outputs.py StructuredChartConfig (:337) — new Optional fields with explicit camelCase aliases:
  #   center_text ("centerText"), end_labels ("endLabels"), rank, thresholds, variant, limit (ge=1)   — no `drill` (D10)
  # ToneThresholds, ChartCenterText: small Pydantic models in models/outputs.py
  ```
  `TONE_THRESHOLDS_SCHEMA` (M1) is asserted equal to `ToneThresholds.model_json_schema()` (modulo titles). The legacy cell format `{kind:"threshold", good, warn, higherIsBetter}` still renders in the renderer but is **not** in the schema or the guide: only `{kind:"threshold", thresholds:{goodAt, warnAt, direction}}` is offered.

### Module 3: Conformance validator, strip and call sites
- **Path**: `…/catalog/_conformance.py` (new); `…/catalog/__init__.py`; `…/catalog/base.py`; `…/producer.py`; `…/inline/emitter.py`; `…/builders.py`
- **Responsibility**: implement §2 validation with explicit context (D23–D24). Public pure functions, usable without an envelope (report-builder, RB Q8): `validate_components` and `strip_unknown_props` (signatures below). Both require `origin` and `surface_catalog_id`; `validate_components` returns issues and never logs, mutates inputs or reads ambient producer/surface state. `strip_unknown_props` accepts `Component`s or component dicts, so the inline emitter can strip at dict level, and acts only on `KPICard`, `InfoCard`, `DataTable`, `Chart` (D18).
- **Merged state and origin**: `validate_envelope` retains its existing origin/catalog parameters and gains `props_mode`, `allow_interactions`, `existing_components`. For `UpdateComponents`, prepare a merged structural view plus the original patch id set. Root, child references, schemas, target types and overlay chains use the merged view; duplicate-id detection examines the incoming patch before merging. Existing action/tool-only/inline-data origin gates and new event/Text-extension origin gates apply only to components supplied in that patch. Unchanged trusted TOOL-authored content is not reclassified as LLM-authored. Without a snapshot, skip checks whose answer depends on absent state, emit a diagnostic via the envelope boundary, and still reject locally provable errors. Creates treat every component as incoming and require root/full reference validity. `existing_components` is update-only and rejected on create to avoid silently hiding malformed creates. A `KPICard.aggregate` component-id source (D22) is checked against the merged view, and skipped with the incomplete-context diagnostic when there is no snapshot.
- **Call-site behavior**: `build_surface` gains `props_mode` (default `"report"`) and `allow_interactions=True`. `producer.generate_envelope` calls `strip_unknown_props` between `producer.py:250` and `:255` and returns warnings; the inline emitter strips the dict it already holds (`emitter.py:218`) and validates with `allow_interactions=False`. The call-site table of §2 lists every other site; none of them is edited (default report mode). Strip uses the exact origin/catalog context later passed to validation and preserves the original input; resolve per-component catalog overrides first and never guess for unresolved or ambiguous names. Never remove `interactions` or structural fields as a cosmetic repair; `Chart.drill` with the feature off is an unknown prop and is stripped (D10). Report mode affects cosmetics only: origin-specific event/extension rules still use the explicit origin. `Action.event` is forbidden for LLM, while valid TOOL-origin event actions are preserved as server-lane payloads (not interpreted as reactions, not executed here). The pure helper exposes every issue; the envelope boundary logs report-mode soft findings and incomplete-context diagnostics, and raises hard findings (plus cosmetic findings in raise mode).
- **Traversal and messages**: `component_refs(component)` returns `_child_ids(component)` **plus** `Tabs.tabs[].child` and `Modal.content`; the overlay chain walk and any descendant search use it (never `_child_ids` alone). Overlay chains run on the merged surface so an update cannot hide a cycle through unchanged components; context-free patch checks cannot certify global acyclicity. Messages: `UNKNOWN_PROP` ends `Allowed props: <sorted list>` and `Did you mean '<x>'?` when `difflib.get_close_matches` finds one; `UNKNOWN_REACTION`/`REACTION_NOT_YET_AVAILABLE` list the available reactions.
- **Depends on**: Modules 1, 2.
- **Interface Skeleton**:
  ```python
  # catalog/_conformance.py  (new)
  COMMON_PROPS: Final[frozenset[str]]   # fields of models.Component (models.py:400): id, component, catalogId, child, children, weight, accessibility, checks, action, metadata
  def component_refs(component: Component) -> list[str]: ...
  def validate_components(components: Sequence[Component], *, origin: ProducerOrigin,
                          surface_catalog_id: str | None, is_update: bool = False,
                          existing_components: Mapping[str, Component] | None = None,
                          props_mode: Literal["report", "raise"] = "report",
                          allow_interactions: bool = True) -> list[dict[str, Any]]: ...
  STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})   # D18 gate
  def strip_unknown_props(components: Sequence[Component | dict[str, Any]], *, origin: ProducerOrigin,
                          surface_catalog_id: str | None) -> tuple[list[Component | dict[str, Any]], list[dict[str, Any]]]: ...
  def overlay_chain_issues(components: Sequence[Component]) -> list[dict[str, Any]]: ...
  # catalog/__init__.py validate_envelope (:763): + props_mode, allow_interactions, existing_components (keyword additions; corrected partial-update behavior per D24)
  # builders.py build_surface (:83): + props_mode, allow_interactions  (origin default stays ProducerOrigin.LLM, :90)
  # producer.py ProducerResult: + warnings: list[dict[str, Any]] = []
  ```
  Issue shape is the existing `{"code","message","path"}` plus `"severity": "hard"|"soft"|"diagnostic"` for new codes. `props_mode="raise"` upgrades cosmetic soft findings only; incomplete-context diagnostics remain explicit evidence that full validation was not performed. The pure helper requires `is_update=True` when supplied a snapshot. The envelope boundary passes the **original patch and snapshot** to this helper, not a premerged list falsely labelled as new authoring; both paths may reuse a private view-building helper to derive merged components and incoming ids. Strip operates only on incoming components, never the trusted snapshot.

### Module 4: Agent guidance
- **Path**: `…/catalog/parrot/guide.py` (new); `…/catalog/parrot/guide_examples.py` (new, examples as Python dicts); `…/catalog/__init__.py:catalog_header_instructions`; `…/catalog/_model.py:component_model`; `producer.py`; `inline/prompt.py`; `packages/ai-parrot/src/parrot/bots/data.py`; the `*_INSTRUCTIONS` of the four components
- **Responsibility**: `build_guide()` composes the guide **from the phase functions on every call** (reaction list from `shipped_reactions()`, events, `max_group_levels()`, examples with `requires ⊆ ENABLED_FEATURES`); `catalog_header_instructions` returns `build_guide()` for `DEFAULT_CATALOG_ID` each time it is called — no `PARROT_CATALOG_GUIDE` constant exists (D16). Examples are Python dicts, each a **full `createSurface` document** with a small `dataModel` (no package-data, no wheel risk); `scripts/a2ui/revendor.py` renders them to JSON fixtures and a drift test checks the committed JSON equals the rendered dicts. `component_model(component, catalog_id=None, *, exclude=())` gains `exclude`, part of the cache key; the inline path, including the actual `bots/data.py:2368` call (before constructing `StructuredOutputConfig`), passes `exclude=("interactions",)` so the inline author never sees it (D14); `_FIXED_RULES` also says "Never emit `interactions`". The producer's reachability rule gains "… or through an `openOverlay` contentId" only when `overlays` is enabled (D15).
- **Depends on**: Modules 1, 2.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/guide_examples.py  (new)
  EXAMPLES: Final[dict[str, dict[str, Any]]]   # name -> {"requires": frozenset[str], "surface": dict}  (surface = full createSurface document + small dataModel)
  # catalog/parrot/guide.py  (new)
  GUIDE_MAX_CHARS: Final[int] = 9_000
  def build_guide(enabled: frozenset[str] | None = None) -> str: ...   # enabled=None → the current ENABLED_FEATURES
  # catalog/__init__.py (modifies catalog_header_instructions :292): DEFAULT_CATALOG_ID -> build_guide() (local import, cycle note :308)
  ```

### Module 5: Version lock, export artifact, re-vendoring
- **Path**: `…/catalog/base.py` (`PARROT_CATALOG_VERSION`); `…/catalog/export.py`; `…/catalog/parrot/spec/parrot_catalog.json` and `…/catalog/parrot/spec/version.lock` (new, generated); `scripts/a2ui/revendor.py`, `scripts/a2ui/check_catalog_version.py` (new); `.github/workflows/ci.yml` (baseline check in the always-run lint/registry job)
- **Responsibility**: `export_catalog_definition` sets `title = f"parrot-catalog@{PARROT_CATALOG_VERSION}"` and exports **only enabled Parrot** reactions/props, preserving Basic functions and unrelated catalogs. `version.lock` = `{"version": "1.1.0", "schema_sha256": "<sha256 of canonical artifact bytes with title removed>"}`. Canonical bytes are UTF-8 `json.dumps(payload_without_title, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`; instructions and enabled-feature schema changes count. Local tests verify current freshness. The independent `check_catalog_version.py --base-commit <full SHA>` reads the baseline artifact and lock using read-only git commands, verifies their mutual hash/version consistency, then requires a strictly greater numeric `major.minor.patch` version for any changed hash. Equal-hash versions may remain equal or increase, never decrease. Updating both current artifact and lock hash without increasing version fails. CI supplies the PR base SHA or push-before SHA through environment variables, validates the SHA, and runs the guard after workspace installation in the always-run job. Missing objects, a missing member of an artifact/lock pair, an unavailable/zero baseline SHA or malformed versions fail closed. Bootstrap is accepted only when the resolved baseline commit contains neither file and the current pair is consistent at initial version `1.1.0`; there is no bypass flag. Runtime export remains independent of git. `scripts/a2ui/revendor.py --target {svelte,report-builder} --path <checkout> [--subdir <dir>]` copies the artifact, the fixtures and the refreshed lowered goldens; it **merges** its generated block into an existing `SOURCE.md` between `<!-- BEGIN ai-parrot parrot-catalog -->` / `<!-- END … -->` markers (appending the block when absent), never rewriting the rest. Layout per target is a table in the script (svelte: `src/lib/components/agents/canvas/a2ui/{schema,__fixtures__/agent-output}`; report-builder: the directory FEAT-034 names, passed via `--subdir`). It never runs git in the target. `valid/cross_filter.json` (E1, the shared cross-filter golden) is also written as `interactions-agent-authored.json` for `--target svelte` — **the same document, byte-identical**, so FEAT-1075's golden and this spec's example cannot diverge (`test_revendor_shared_golden`). Fixtures: `expected.json` carries, per file, `{"codes":[…]}` for invalid ones and `{"requires":[feature…], "degrades": {"<phase>": N}}` for valid ones, so a renderer asserts the per-phase degrade count (0 for every fixture whose `requires` ⊆ the renderer's enabled features).
- **Depends on**: Modules 1–4.
- **Interface Skeleton**:
  ```python
  # catalog/base.py: PARROT_CATALOG_VERSION: Final[str] = "1.1.0"
  # catalog/export.py: def main(argv: Sequence[str] | None = None) -> int   # --write PATH [--check]
  # scripts/a2ui/check_catalog_version.py: def main(argv: Sequence[str] | None = None) -> int
  # --base-commit <full SHA>; read-only git access, no fetch/network or target writes
  ```

### Module 6: Tests, goldens, docs
- **Path**: §4; `packages/ai-parrot/tests/outputs/a2ui/…`; `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/`; `wiki/outputs/a2ui-system-a-and-interactions.md` (new)
- **Responsibility**: the §4 matrix; regenerate `golden/{kpicard,infocard}_lowered.json`; update `test_validation_v1.py:276`; the wiki page documents the vocabulary, phases, the guide, severities and the re-vendor procedure.
- **Depends on**: Modules 1–5, 7.

### Module 7: Static lanes (baking)
- **Path**: `…/baking.py`
- **Responsibility**: `_bake_component` (`baking.py:194`) currently dumps the whole component and resolves every `{"path"}`/`{"call"}`; `/$event/…` and `/$overlay/…` are unresolvable and raise `BakeError`. Remove `interactions` from the dumped dict **before** `_resolve_value`, so no reaction is baked and no scope is resolved. Three lanes bake the **raw** envelope and crash without this: ECharts (`echarts.py:141`), folium (`folium_map.py:297`) and PDF (`pdf.py:166`). The Adaptive Cards (`adaptive_cards.py:265`), interactive HTML (`interactive_html.py:939`) and SSR HTML lanes bake the **lowered** envelope and are protected twice (`lower()` drops what it does not read; this strip). **Interactions are inert and stripped in every static lane** — a **phase-1** compatibility guarantee, not a guarantee that arbitrary event/overlay bindings elsewhere in a component resolve; `KPICard.aggregate` is left in place (it is data, not a reaction) and the static lanes use the baked `value`. A detached overlay component may have ordinary props such as `Text.text={"path":"/$overlay/customer"}`; baking still visits that component and correctly raises `BakeError` without overlay context. A characterization test records this boundary. Before overlays can be enabled in production, the overlay-owning spec must define and test pruning of overlay-only subtrees or an explicit static fallback across the same renderer lanes; this spec does not silently drop ordinary text or fabricate overlay data.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # baking.py (modifies _bake_component, after `dumped = component.model_dump(...)`)
  dumped.pop("interactions", None)   # only bindings inside interactions are skipped
  ```

### Module 8: Open the phase-1 gate (separate, explicit task — R3-4)
- **Path**: `…/catalog/parrot/_interactions.py` (`ENABLED_FEATURES`); regenerated `…/catalog/parrot/spec/parrot_catalog.json` and `version.lock`; re-vendored fixtures
- **Responsibility**: set `ENABLED_FEATURES = frozenset({"cross-filter"})`, regenerate the artifact and lock, flip `test_gate_starts_closed` to assert the open state, run `revendor.py --target svelte` and `--target report-builder`. **Precondition**: navigator-svelte FEAT-1075 M1–M8 plus M10 merged (M10 is required for `aggregate`) has merged to its `dev`. It is its own task so that merging Modules 1–7 never offers the agent a capability the renderer does not have.
- **Depends on**: Modules 1–7 and the external precondition.
- **Interface Skeleton**: `ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter"})`

### Agent guidance (the content of `build_guide()`)

The guide is a header block returned for the Parrot catalog, **built from the phase functions** so it never offers a deferred reaction, event, prop or group depth. Structure:

1. **Rule zero.** Use only the props and reactions listed here. Unknown interaction vocabulary makes the surface invalid and you will be asked to redo it; unknown cosmetic props are silently dropped, so do not rely on them.
2. **When to use each variant.**
   - `KPICard`: one headline number. `aggregate` when it must follow a cross-filter on a report page or static canvas (source = the table or chart id it sums over; `value` stays as the initial figure; a linked canvas ignores it); `sub` for the count behind it (≤ 80 chars); `thresholds` when cut-offs are known (`direction:"higher"` for rates, `"lower"` for cost/defects), `tone` only for a fixed editorial colour; `tag` for provisional metrics. Never `tone` and `thresholds` for the same meaning.
   - `DataTable style:"ledger"`: any numeric ledger/financial table; `variant:"grouped"` with `groupBy` (≤ `max_group_levels()`, outermost first) and `measures`; `pivot` for dates across; `formats` for badges, inline bars, threshold colours.
   - `InfoCard variant:"hero"`: exactly one per page, first, with `eyebrow`, `title`, one-line `subtitle`, `asOf` bound to the data's refresh time. It renders **without a card frame**. Note: the `default` report preset has `header: "plain"`, so a hero `eyebrow` is hidden there; do not rely on it carrying meaning.
   - `Text` callout (`metadata.extensions`): a boxed narrative; `parrot_tone` carries the meaning (`warn` = needs attention, `info` = context).
   - `Chart`: `donut` + `centerText` (donut only; the half gauge ignores it) for a total over ≤ 5 parts; `horizontalBar` + `endLabels` (+ `rank`) for ranked categories; `gauge variant:"half"` + `thresholds`; `variant:"split"` for proportional status counts; `ranked` for a top-N list.
   - Tones: `good`/`warn`/`bad`/`neutral`; `hl` on a KPI only; `info` on a callout only.
3. **When to use each reaction** (phase 1): the same dimension should narrow other widgets → `setFilter` (single-select by default: clicking the same mark again clears; `mode:"toggle"` for multi-select; `excludeSelf` defaults true). A "show all" background click → `clear`. A KPI recomputes under a filter only through `aggregate` on a report page or static canvas (linked canvases recompute on their own and ignore `aggregate`); a KPI with a literal `value` and no `aggregate` does not narrow. Bind the clicked datum with `/$event/…`; never hard-code it. Only the events listed per component exist; charts that cannot be clicked (gauge, split, ranked, funnel, treemap, …) take no `interactions`. Never use `event` actions. Anything about overlays, drill, tabs or selection is not available yet: place detail in the page instead.
4. **Canonical examples shipped now**, from the legacy patterns (full `createSurface` documents with a small `dataModel`, loaded from `guide_examples.py`; the guide prints them compact):

**E1 — cross-filter chart → table** (`cross_filter`; 29 dashboards use cross-filter, about 19 rows in 14 are click-driven; the rest are FilterBar). This exact document is the shared golden: `revendor.py --target svelte` writes it as `valid/cross_filter.json` **and** as `interactions-agent-authored.json` (FEAT-1075's name), byte-identical:
```json
{"version":"v1.0","createSurface":{"surfaceId":"main","catalogId":"https://parrot.dev/catalogs/v1",
 "components":[
  {"id":"root","component":"Column","children":["by_state","accounts"]},
  {"id":"by_state","component":"Chart","type":"horizontalBar","x":"state","y":["headcount"],
   "endLabels":"value","rank":true,"data":{"path":"/headcount"},
   "interactions":{"pointClick":{"functionCall":{"call":"setFilter",
      "args":{"column":"state","values":[{"path":"/$event/category"}]}}},
    "blankClick":{"functionCall":{"call":"clear","args":{"scope":"filters"}}}}},
  {"id":"accounts","component":"DataTable","style":"ledger","title":"Accounts",
   "columns":[{"name":"account","type":"string","title":"Account"},{"name":"state","type":"string","title":"State"},
              {"name":"headcount","type":"integer","title":"Headcount"}],
   "data":{"path":"/accounts"}}],
 "dataModel":{"headcount":[{"state":"TX","headcount":120},{"state":"CA","headcount":95},{"state":"NY","headcount":60}],
  "accounts":[{"account":"Acme","state":"TX","headcount":70},{"account":"Birch","state":"TX","headcount":50},
              {"account":"Cobalt","state":"CA","headcount":95},{"account":"Dune","state":"NY","headcount":60}]}}}
```

**E3 — nested grouped table, 2 levels** (`nested_grouped_table`; region › state; the 3–4-level variant is a deferred fixture):
```json
{"version":"v1.0","createSurface":{"surfaceId":"main","catalogId":"https://parrot.dev/catalogs/v1",
 "components":[
  {"id":"root","component":"DataTable","variant":"grouped","style":"ledger","title":"Revenue by territory",
   "columns":[{"name":"region","type":"string","title":"Region"},{"name":"state","type":"string","title":"State"},
              {"name":"revenue","type":"number","title":"Revenue","format":"currency"},
              {"name":"attainment","type":"number","title":"Attainment","format":"percent"}],
   "groupBy":["region","state"],
   "measures":[{"field":"revenue","aggregate":"sum","label":"Revenue"},{"field":"attainment","aggregate":"avg","label":"Attainment"}],
   "formats":{"attainment":{"kind":"threshold","thresholds":{"goodAt":0.9,"warnAt":0.75,"direction":"higher"}}},
   "data":{"path":"/territory"}}],
 "dataModel":{"territory":[{"region":"South","state":"TX","revenue":1200,"attainment":0.92},
  {"region":"South","state":"FL","revenue":800,"attainment":0.71},{"region":"West","state":"CA","revenue":1500,"attainment":0.88}]}}}
```

**E5 — KPI that recomputes from rows under a cross-filter** (`kpi_aggregate`; D-B; the legacy KPI strip over a ledger). `value` is the initial/fallback figure, `aggregate` says how to recompute it from the rows of `accounts` when interaction filters narrow them (on a report page or static canvas; a linked canvas ignores `aggregate` and recomputes through its lane):
```json
{"version":"v1.0","createSurface":{"surfaceId":"main","catalogId":"https://parrot.dev/catalogs/v1",
 "components":[
  {"id":"root","component":"Column","children":["total","by_state","accounts"]},
  {"id":"total","component":"KPICard","label":"Headcount","value":225,"format":"number",
   "aggregate":{"source":"accounts","column":"headcount","fn":"sum"},
   "interactions":{"kpiClick":{"functionCall":{"call":"clear","args":{"scope":"filters"}}}}},
  {"id":"by_state","component":"Chart","type":"bar","x":"state","y":["headcount"],"data":{"path":"/headcount"},
   "interactions":{"pointClick":{"functionCall":{"call":"setFilter",
      "args":{"column":"state","values":[{"path":"/$event/category"}]}}}}},
  {"id":"accounts","component":"DataTable","style":"ledger","title":"Accounts",
   "columns":[{"name":"account","type":"string","title":"Account"},{"name":"state","type":"string","title":"State"},
              {"name":"headcount","type":"integer","title":"Headcount"}],
   "data":{"path":"/accounts"}}],
 "dataModel":{"headcount":[{"state":"TX","headcount":120},{"state":"CA","headcount":95},{"state":"NY","headcount":60}],
  "accounts":[{"account":"Acme","state":"TX","headcount":70},{"account":"Birch","state":"TX","headcount":50},
              {"account":"Cobalt","state":"CA","headcount":95},{"account":"Dune","state":"NY","headcount":60}]}}}
```

The guide length is capped (`GUIDE_MAX_CHARS`, tested). A separately labelled **Unavailable-capability diagnostic** section, excluded from the positive capability/example inventory, shows a surface using `openOverlay` and the error the agent receives (`REACTION_NOT_YET_AVAILABLE: available reactions: setFilter, clear`).

The guide length is capped (`GUIDE_MAX_CHARS`, tested). Three examples ship (E1, E3, E5); a negative example shows a surface using `openOverlay` and the error the agent receives (`REACTION_NOT_YET_AVAILABLE: available reactions: setFilter, clear`).

**Deferred fixtures (defined, tested with the flag on, never shown to the agent)** — also full `createSurface` documents with a small `dataModel` in `guide_examples.py`; the two below are the components arrays only, for brevity.

E2 — modal chain with Back, 3 levels (`modal_chain`, `requires: ["overlays"]`; Mileage manager → visitors → trips). `ov_visitors`, `ov_trips` are detached (D15):
```json
[
 {"id":"root","component":"Column","children":["managers"]},
 {"id":"managers","component":"DataTable","style":"ledger","title":"Managers",
  "columns":[{"name":"manager","type":"string","title":"Manager"},{"name":"miles","type":"number","title":"Miles"}],
  "data":{"path":"/managers"},
  "interactions":{"rowClick":{"functionCall":{"call":"openOverlay","args":{"contentId":"ov_visitors",
     "title":{"path":"/$event/row/manager"},
     "filters":[{"column":"manager","values":[{"path":"/$event/row/manager"}]}]}}}}},
 {"id":"ov_visitors","component":"DataTable","style":"ledger","title":"Visitors",
  "columns":[{"name":"visitor","type":"string","title":"Visitor"},{"name":"manager","type":"string","title":"Manager"},
             {"name":"miles","type":"number","title":"Miles"}],
  "data":{"path":"/visitors"},
  "interactions":{"rowClick":{"functionCall":{"call":"openOverlay","args":{"contentId":"ov_trips",
     "title":{"path":"/$event/row/visitor"},
     "filters":[{"column":"visitor","values":[{"path":"/$event/row/visitor"}]}]}}}}},
 {"id":"ov_trips","component":"DataTable","style":"ledger","title":"Trips",
  "columns":[{"name":"date","type":"date","title":"Date"},{"name":"visitor","type":"string","title":"Visitor"},
             {"name":"miles","type":"number","title":"Miles"}],
  "data":{"path":"/trips"}}
]
```
E4 — in-chart drill with breadcrumb (`chart_drill`, `requires: ["drill"]`; category › month › item). `drill` is not in `StructuredChartConfig` in this version (D10): with the feature off a Chart carrying `drill` has an unknown prop, so it is **stripped with a warning** (LLM call sites) or logged (deterministic) and the chart renders plain; the drill spec (FEAT-983) hand-adds the prop to the catalog `CHART_SCHEMA` (never to `StructuredChartConfig`) and flips the flag in its own gate task:
```json
[
 {"id":"root","component":"Chart","type":"bar","x":"category","y":["spend"],
  "drill":{"levels":["category","month","item"],"breadcrumb":true},
  "data":{"path":"/spend"}}
]
```
E3b — the same grouped table with `groupBy:["region","state","city"]` (`requires: ["nested-grouping"]`). With `drill` and no `pointClick`, the renderer applies `drillInto(value=/$event/category)` implicitly (Q6).

### Re-vendoring (navigator-svelte and report-builder)

Candidate artifacts/fixtures may be copied into a development checkout to obtain renderer evidence; this is not production enablement. Order: (1) this spec's code merges and the artifact + `version.lock` are regenerated and pass current freshness plus the trusted-baseline version guard (D25); (2) `python scripts/a2ui/revendor.py --target svelte --path <checkout>` (and `--target report-builder --path <rb> --subdir <FEAT-034 dir>`) writes the artifact, fixtures and goldens and merges the `SOURCE.md` block; (3) the target commits them in its own PR; (4) the renderer's `schema-conformance.test.ts` (extended by a FEAT-1075 task, R3-6) parses the artifact, asserts its `title` equals the version in `SOURCE.md`, renders every valid fixture whose `requires ⊆ enabled` with the `degrades` count from `expected.json`, and asserts the invalid set did not shrink. Drift: ai-parrot's `test_export_artifact.py` (artifact fresh, `version.lock` consistent, JSON fixtures equal the dicts); the target's test checks `SOURCE.md` hashes. Interactive state-transition tests remain separately required; render/degrade assertions alone do not prove cross-filter behavior.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_interactions.py::test_all_seven_registered_only_enabled_exported` | M1 | `list_functions()` has the seven under `DEFAULT_CATALOG_ID`; `set(export_catalog_definition()["functions"]) & set(DEFINED_REACTIONS)` is **empty by default (gate closed)**, is exactly `setFilter`, `clear` under the `phase1` fixture; with `ENABLED_FEATURES` rebound to all features it is all seven (and back again in the same process: nothing was snapshotted); Basic functions remain unchanged in every phase |
| `test_interactions.py::test_function_document_wrapper_shared` | M1 | reaction entries and `export_functions()` entries are produced by the same `function_document` helper; the exported catalog validates against `catalog_definition.json#/$defs/FunctionDefinition` |
| `test_interactions.py::test_function_call_instance_parity` | M1/M3 | for each enabled reaction, exported wrapper and conformance agree on omitted/empty/valid args, missing mandatory args, unknown args, explicit correct/incorrect catalog ids; `clear` may omit args, `setFilter` may not; preserve caller metadata and reject invalid activation policy |
| `test_interactions.py::test_executor_name_collision` | M1 | an executor exposing tools named like **any registered reaction** (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`) → `export_catalog_definition(executor=…)` raises the collision `ValueError` for each enabled one, and the same call with the feature on raises for the rest; the check covers all registered names, not only the exported ones |
| `test_interactions.py::test_args_schema_per_reaction` | M1 | valid/invalid args per reaction; `excludeSelf` default `true`; `clear.scope` enum is exactly `filters\|all` (`selection`/`drill` rejected); `openOverlay.contentId` rejects a binding |
| `test_interactions.py::test_single_select_documented` | M1/M4 | `setFilter` description states replace-clears-on-equal and toggle-is-multi-select |
| `test_interactions.py::test_gate_starts_closed` | M1/M8 | a fresh import has `ENABLED_FEATURES == frozenset()`, `shipped_reactions() == frozenset()`, no `interactions` and no `aggregate` in any offered schema or the artifact, no interaction section in `build_guide()`; Module 8's task flips this test to assert `{"cross-filter"}` in the same commit that opens the gate |
| `test_interactions.py::test_phase_functions_flip` | M1 | under the `phase1` fixture `shipped_reactions() == {"setFilter","clear"}` and `max_group_levels() == 2`; rebinding `ENABLED_FEATURES` to include `nested-grouping` gives 4 in `offered_schema("DataTable", …)`, `build_guide()`, the validator and the exported artifact **in the same process**; restoring it restores all four; `DataTable.SCHEMA` itself is never mutated |
| `test_interactions.py::test_event_reaction_matrix` | M1 | phase-1 events only; `blankClick` only `clear`; `cellClick`/`Map.*` absent from `interactions_schema` |
| `test_interactions.py::test_tone_thresholds_single_definition` | M1/M2 | `TONE_THRESHOLDS_SCHEMA == ToneThresholds.model_json_schema()` modulo titles |
| `test_system_a_props.py::test_schema_has_new_props` | M2 | every §2 prop (incl. `KPICard.aggregate` with the six `fn` values) in `SCHEMA` with its length cap; `ledger` in `style`; `Chart` props from `StructuredChartConfig` aliases; **`drill` absent from `StructuredChartConfig` and from the offered schema**; `offered_schema` hides non-phase-1 events |
| `test_system_a_props.py::test_chart_with_drill_is_stripped_when_off` | M2/M3 | a `Chart` with `drill`: LLM call site → stripped with a warning, `validate_envelope(props_mode="raise")` → `UNKNOWN_PROP`, report mode → logged; it renders plain |
| `test_system_a_props.py::test_legacy_threshold_format_not_offered` | M2 | `formats` schema accepts only the `thresholds` shape |
| `test_system_a_props.py::test_backward_compatible` | M2 | goldens for surfaces without new props are byte-identical |
| `test_system_a_props.py::test_lower_keeps_static_content` | M2 | `sub`, `eyebrow`, `asOf` → role-tagged `Text`; thresholds/interactions ignored |
| `test_conformance_props.py::test_strip_gate_four_components` | M3 | `tonee` on a `Timeline`/`FilterBar`/`Map` is left alone; on `KPICard`/`InfoCard`/`DataTable`/`Chart` it is dropped; `test_instructions_props_are_in_schema[<component>]` (every backticked prop in a Parrot component's `INSTRUCTIONS` is in its `SCHEMA`) passes for the four and is `xfail(strict)` for the others, so widening the gate is a deliberate change |
| `test_conformance_props.py::test_strip_semantics` | M3 | one case each: unknown prop dropped; out-of-enum `style` dropped; inverted `thresholds` dropped; `sub` of 81 chars truncated to 80; `groupBy` of 3 truncated to 2 (and left at 3 with `nested-grouping` on); unknown `Text` `parrot_*` key dropped; bindings untouched; each emits one `{code, component, path, prop, action}` warning |
| `test_conformance_props.py::test_strip_accepts_dicts` | M3 | `strip_unknown_props` on component dicts (the inline path) equals the `Component` result |
| `test_conformance_props.py::test_unknown_prop_is_stripped_with_warning` | M3 | `strip_unknown_props` removes `tonee`, returns a warning naming component, prop and allowed list; validation of the result passes |
| `test_conformance_props.py::test_report_and_raise_modes` | M3 | same input: `report` logs and passes, `raise` raises `UNKNOWN_PROP` (message has `Allowed props` and `Did you mean 'tone'?`) |
| `test_conformance_props.py::test_enum_thresholds_caps_soft` | M3 | `style:"ledgerr"`, inverted thresholds, `sub` of 81 chars → soft `INVALID_PROP_VALUE`; a binding in the same slot passes |
| `test_conformance_props.py::test_text_extension_allowlist_is_text_only` | M3 | `Text`: `parrot_role:"callout"`, tone, `parrot_optional` pass; `parrot_foo` → `UNKNOWN_EXTENSION`; `parrot_variant`/`parrot_grid` on other components untouched |
| `test_conformance_props.py::test_deterministic_emitters_may_use_parrot_role` | M3 | TOOL origin preserves deterministic Text roles in report and raise modes; LLM strip removes unsupported roles; LLM report logs the same cosmetic finding without raising, proving origin and mode are independent |
| `test_conformance_interactions.py::test_unknown_and_unavailable_reaction` | M3 | `setFiltr` → `UNKNOWN_REACTION`; `openOverlay` → `REACTION_NOT_YET_AVAILABLE` listing `setFilter, clear`; both hard through `validate_envelope` regardless of `origin` |
| `test_conformance_callsites.py::test_strip_preserves_surface_props` | M3 | cosmetic stripping never removes `interactions` or structural fields: an unavailable reaction survives the strip and hard-fails through the producer repair loop (`Chart.drill` with the feature off is an ordinary unknown prop and is stripped, D10) |
| `test_conformance_interactions.py::test_event_action_reserved` | M3 | `Action.event` → `INTERACTION_EVENT_RESERVED` (LLM) |
| `test_conformance_interactions.py::test_interactions_on_non_emitter` | M3 | `InfoCard`, `Text`, `Map` (phase 1) with `interactions` → `INTERACTION_NOT_ALLOWED_ON_COMPONENT` |
| `test_conformance_interactions.py::test_chart_types_and_variants` | M3 | `pointClick` accepted on the seven types, also with `stacked`, `splitSeries`, `seriesTypes` and `layout:"half"`; rejected (`EVENT_NOT_EMITTED_BY_VARIANT`) on `gauge`, `funnel`, `treemap`, `radar`, `variant:"half"|"split"|"ranked"`, and on a bound `type`; `rowClick` rejected on `variant:"pivot"`, on `variant:"grouped"` and on a table with `truncated: true` or `totalRows` |
| `test_conformance_interactions.py::test_event_payload_notes` | M1/M3 | the documented `/$event` payload keys per event (`rowKey`, `index` = source index, scatter `category`, `kpiClick.period` null) are the keys the schema description names; `/$event/<key>` bindings outside them are not rejected (bindings are never value-checked) but the guide's examples use only documented keys |
| `test_conformance_aggregate.py::test_aggregate_validation` | M3 | (`phase1` fixture; with the gate closed `aggregate` is an unknown, stripped prop) `{source:"accounts", column:"headcount", fn:"sum"}` passes; source naming a missing id or a `Text` → hard `AGGREGATE_SOURCE_DANGLING`; `fn:"median"`, missing `column`, non-string `column`, non-object → hard `AGGREGATE_INVALID`; a `/path` source passes (checked against `dataModel` when present); all six `fn` values pass |
| `test_conformance_aggregate.py::test_aggregate_static_surfaces` | M2/M7 | a KPI with `aggregate` lowers with its baked `value` only (no `aggregate` in the lowered tree) and bakes without error; `aggregate` survives `bake_envelope` as data |
| `test_conformance_interactions.py::test_target_existence_and_type` | M3 | `targets` naming a `Text`, `widget` naming a `DataTable` → `INTERACTION_TARGET_TYPE`; missing ids → `INTERACTION_TARGET_DANGLING`; partial `UpdateComponents` through the public envelope API with and without `existing_components`, per D24 |
| `test_conformance_interactions.py::test_partial_update_merged_state` | M3 | patch only one Chart: existing root/children and unchanged Chart targets pass; an unchanged Text target fails type validation; truly missing target fails; duplicate patch ids fail while replacement succeeds; create without root still fails; absent snapshot logs incomplete context without inventing target validity |
| `test_conformance_interactions.py::test_partial_update_overlay_cycle` | M3 | overlays enabled: a patch introduces a cycle or depth 5 through unchanged components; the merged-state validator rejects it; partial context reports the inability to certify the chain |
| `test_conformance_interactions.py::test_partial_update_preserves_origin_boundary` | M3 | an LLM Chart-only patch over trusted state containing unchanged TOOL-authored action/Form/HtmlDocument, inline rows, server event and Text role remains valid; supplying those same restricted components in the LLM patch fails the applicable origin gates; global reference/type/cycle checks still include unchanged components |
| `test_conformance_props.py::test_context_resolution_and_origin` | M3 | strip and validate resolve inherited surface catalog and explicit component overrides identically; register the same name in two catalogs with different props; each retains its own valid props; unresolved catalog is not stripped using another schema; TOOL/LLM crossed with report/raise proves origin gates remain independent |
| `test_conformance_interactions.py::test_event_origin_context` | M3 | identical well-formed server `Action.event`: LLM hard-rejects, TOOL preserves it without reaction dispatch; malformed action still fails; report mode never bypasses the LLM event gate |
| `test_conformance_interactions.py::test_batch_limit` | M3 | 3 actions pass, 4 rejected |
| `test_conformance_interactions.py::test_overlay_chain_follows_tabs_and_modal` | M3 | flags on: a chain that passes through `Tabs.tabs[].child` and `Modal.content` is walked; depth 5 → `OVERLAY_DEPTH_EXCEEDED`; cycle → `OVERLAY_CYCLE` |
| `test_conformance_callsites.py::test_producer_strips_cosmetic_returns_warnings` | M3 | stub client emits a surface with an unknown cosmetic prop → accepted on attempt 1, `ProducerResult.warnings` non-empty |
| `test_conformance_callsites.py::test_deterministic_callsites_use_report_mode` | M3 | `build_surface` default is `report`; `infographic_recipes/runner.py`, `infographic_toolkit.py` (`:1077`, `:1421`) and `metrics/shapes.py` do not raise on an undescribed prop (parametrized with the real call paths) |
| `test_guide.py::test_guide_budget` | M4 | `len(build_guide()) <= GUIDE_MAX_CHARS`, also with every flag enabled |
| `test_guide.py::test_guide_built_from_phase_functions` | M4 | closed gate: no reaction named; `phase1` fixture: `build_guide()` names `setFilter`/`clear` and no other reaction, no `drill`, `groupBy` limit 2, `aggregate` with E5; rebinding `ENABLED_FEATURES` to all flags: `catalog_header_instructions(DEFAULT_CATALOG_ID)` (called again, no cache) names all seven and limit 4; rebinding back restores schema, guide and model caches; the labelled unavailable-capability diagnostic may name `openOverlay` only with its rejection |
| `test_guide.py::test_prose_names_each_prop_per_component` | M4 | for each component, the set of **backticked tokens** in its `INSTRUCTIONS` (plus the guide section for that component) contains every new offered prop of that component (a token naming the prop elsewhere does not count; legacy props are exempted by an explicit shrinking allow-list) |
| `test_guide.py::test_examples_validate_and_fixtures_match` | M4 | every `EXAMPLES[name]["surface"]` is a full `createSurface` document with a `dataModel`; those with `requires ⊆ ENABLED_FEATURES` (E1, E3, E5 under the `phase1` fixture) validate through `validate_envelope` (`props_mode="raise"`, LLM origin); with all flags on, E1–E5, E3b and the additional `system_a_page` fixture validate (no hard-coded count); the committed JSON fixtures equal the dicts |
| `test_guide.py::test_header_wired_and_existing_assertion_updated` | M4 | `catalog_header_instructions(DEFAULT_CATALOG_ID)` is the guide; `BASIC_CATALOG_ID` and viz-core behaviour unchanged (replaces the `is None` assertion at `test_validation_v1.py:276`) |
| `test_guide.py::test_inline_path_hides_interactions` | M4 | `component_model("KPICard", exclude=("interactions",))` has no `interactions` field, the unfiltered model does; `build_component_prompt("KPICard")` forbids it; `build_surface(..., allow_interactions=False)` → `INTERACTION_NOT_ALLOWED_INLINE`; route-level authoring assertions are separately required below |
| `test_export_artifact.py::test_committed_artifact_is_fresh` | M5 | `export --check` equals the committed artifact; validates against `catalog_definition.json`; `title` carries the version |
| `test_export_artifact.py::test_version_bump_tied_to_schema_hash` | M5 | current artifact/lock/constants agree; temp git history exercises the guard with a trusted baseline: changed schema plus regenerated lock at unchanged version fails, increased version passes; stale lock, malformed version, missing baseline, half-present baseline pair and version decrease fail; verified first-pair bootstrap succeeds |
| `test_export_artifact.py::test_revendor_shared_golden` | M5 | `--target svelte` writes `valid/cross_filter.json` and `interactions-agent-authored.json`; the two files are byte-identical and equal the E1 surface |
| `test_export_artifact.py::test_revendor_merges_source_md` | M5 | into a tmp tree with an existing `SOURCE.md`: the original text survives byte-for-byte outside the markers, the block is inserted once and replaced (not duplicated) on re-run; `--target report-builder --subdir` honoured; `expected.json` has `requires`/`degrades` for valid and `codes` for invalid fixtures |
| `test_baking_interactions.py::test_bake_drops_interactions` | M7 | `bake_envelope` on E1 returns components without `interactions` and does not raise on `/$event/category`; without the strip the same call raises `BakeError` (guards the premise) |
| `test_baking_interactions.py::test_overlay_context_is_not_static_data` | M7 | with overlay vocabulary enabled for the test, detached `Text.text={"path":"/$overlay/customer"}` still raises `BakeError` after reaction stripping; document this as a deferred limitation, not static-overlay support; overlay rollout requires replacement with the future policy's positive renderer tests |
| `test_baking_interactions.py::test_raw_and_lowered_lanes` | M7 | E1 through the three raw-envelope renderers (ECharts `echarts.py:141`, folium `folium_map.py:297`, PDF `pdf.py:166`) and the lowered ones (Adaptive Cards, interactive HTML, SSR HTML) completes without `BakeError`; the lanes that take the raw envelope are asserted by calling the renderer, not by reading the source |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py::test_echarts_bakes_e1_surface` | the E1 surface (horizontalBar chart with `interactions` bound to `/$event`) through `EChartsRenderer.render`: produces the option JSON, no `BakeError`; the E5 surface (KPI with `aggregate`) through the same renderer; same envelopes through SSR HTML and Adaptive Cards smoke renders |
| `conformance/test_agent_output_golden.py::test_valid_fixtures` | under the `phase1` fixture every `valid/*.json` with `requires ⊆ ENABLED_FEATURES` (E1, E3, E5, `system_a_page`) validates strictly and passes the vendored `agent_to_renderer.json` after `lower()`/serialize; with flags on, E2/E4/E3b too |
| `conformance/test_agent_output_golden.py::test_invalid_fixtures` | each `invalid/*.json` fails with exactly the code in `expected.json` (`kpi_unknown_prop` is a soft code and asserted via `props_mode="raise"`; `unknown_reaction`, `reaction_not_yet_available`, `setfilter_bad_args`, `event_action`, `interactions_on_infocard`, `pointclick_on_gauge`, `rowclick_on_pivot`, `rowclick_on_grouped`, `target_type`, `aggregate_source_dangling`, `aggregate_invalid`, `overlay_depth_5` (flags on), `drill_down`) |
| `conformance/test_all_emitters.py` (extend) | every deterministic emitter and recipe through `validate_envelope(props_mode="raise")`: each `UNKNOWN_PROP` is a gap to close in M2 (the §2 table only); anything beyond is a Completion-Note escalation |
| `test_producer.py::test_repair_loop_teaches_hard_errors` | stub client first returns `drillDown`/`openOverlay`; the second prompt contains `UNKNOWN_REACTION`/`REACTION_NOT_YET_AVAILABLE`, the component id and the available reactions; the second response is accepted in 2 attempts |
| `test_producer.py::test_degrades_to_plain_text_after_budget` | three hard-invalid responses → `degraded=True`, `text` set (documents the cost of hard errors, M4 of the review) |
| `packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py` | drive the actual DataAgent request-building path with a stub client; capture `StructuredOutputConfig.output_type`: inline KPICard has no interactions, Graph retains its source model/validators, structured-chart has neither interactions nor drill with flags off/on/off; inject interactions in an inline response to verify emission still rejects them. Do not patch `component_model` to manufacture the expected model |
| `catalog/test_export_artifact.py::test_version_guard_cli_history` | exercise `scripts/a2ui/check_catalog_version.py` against temporary committed baseline/current artifacts; baseline comes from git, not the current workspace lock; assert the unchanged-version/regenerated-lock bypass fails and missing history cannot silently bootstrap |

Manual rollout gate, outside deterministic test operands: `scripts/a2ui/measure_first_shot.py` and renderer-side evidence described below. Neither is optional when enabling a phase in production.

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_aggregate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_functions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py
- packages/ai-parrot/tests/outputs/a2ui/test_baking_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_all_emitters.py
- packages/ai-parrot/tests/outputs/a2ui/test_producer.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
- packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py
- packages/ai-parrot/tests/outputs/a2ui/inline/test_prompt.py
- packages/ai-parrot/tests/outputs/a2ui/inline/test_emitter.py
- packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py
- packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py
- packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts.py
markers: none

### Test Data / Fixtures
```python
# packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/
#   valid/{cross_filter,nested_grouped_table,kpi_aggregate,system_a_page}.json  (+ deferred: modal_chain, chart_drill, nested_grouped_table_3 — requires flags)
#   invalid/{...as listed above...}.json
#   expected.json   # valid: {"requires": [...], "degrades": {"phase1": 0}} · invalid: {"codes": [...]}
@pytest.fixture
def phase1(monkeypatch): ...   # rebinds ENABLED_FEATURES to {"cross-filter"}; every phase-1 test uses it until Module 8 opens the real gate
@pytest.fixture
def enable_all_features(monkeypatch): ...   # rebinds ENABLED_FEATURES to every feature and adds the test-only Chart `drill` property, for deferred-contract tests; monkeypatch restores both
```

### E2E Scenarios
None — no deterministic E2E gate surface (the frontmatter declares `docs.policy: required` and no `e2e` key). This excludes a local E2E CLI requirement only; it does not waive the cross-repo rollout evidence below.

### Cross-repo functionality and enablement evidence

Catalog conformance proves authorability and wire validity, not interactive behavior. Before a phase is offered in a production artifact, the Completion Note must link the exact matching renderer commit, enabled flags and passing interaction-test results (owned by navigator-svelte FEAT-1075 or the later phase owner). Phase 1 must exercise chart/table/KPI events, click-again clear versus toggle, blank-click clear, `excludeSelf`, explicit/default targets, linked KPI recomputation, preservation of FilterBar filters, and unsupported-event degradation. A zero-degrade initial render is insufficient: tests must trigger the event and assert the resulting data/selection state.

Also record the first-shot measurement defined in §2. Missing renderer evidence or measurement is **not verified** and blocks production enablement, even if this repository's deterministic tests pass. Report-builder consumes only an artifact whose phase has passed these gates. Later overlay enablement additionally requires a specified static fallback/pruning policy and tests for ordinary `/$overlay/…` props, per M7. This review has not executed renderer or live-provider tests.

---

## 5. Acceptance Criteria

- [ ] AC1. Every phase-1 System A prop of §2 is in the component's offered `SCHEMA` and named, as a backticked token, in that component's `INSTRUCTIONS`/guide section, checked per phase: display tokens with the gate closed, interaction tokens (`interactions`, event names, `aggregate`) only when their feature is enabled (AC15 wins; the interaction prose is gated lazily); `Chart` ones via `StructuredChartConfig`; caps per D21.
- [ ] AC2. `interactions` is declared in the schema of `Chart`, `DataTable`, `KPICard` for the phase-1 events only; all seven reactions are **defined and registered**, but `export_catalog_definition()["functions"]` preserves Basic functions and offers only `setFilter` and `clear` from the seven-reaction set; the positive guide and validator use that same subset.
- [ ] AC3. `excludeSelf` defaults to true; `setFilter` `replace` clears on equal values (documented in the schema description); the overlay cap 4 and the dormant chain walk (through `child`/`children`, `Tabs.tabs[].child`, `Modal.content`) pass their flag-on tests.
- [ ] AC4. Hard errors (repair loop) for: unknown/unavailable reaction, bad args, disallowed event/reaction pair, `event` action, non-emitting component, chart type/variant that does not emit, a server-paged table's `rowClick`, wrong/dangling target, a dangling or invalid `KPICard.aggregate`; soft findings (stripped + warning, only on `KPICard`, `InfoCard`, `DataTable`, `Chart`, with the per-case strip action of D18) for unknown cosmetic prop, out-of-enum, inverted thresholds, caps, over-long `groupBy`, unknown `Text` extension. Origin-dependent restrictions apply to newly authored components only (D24).
- [ ] AC5. Strictness is selected by call site as tabled in §2; deterministic emitters stay in report mode; `build_surface` keeps `origin=LLM`.
- [ ] AC6. Baking drops `interactions`: the E1 surface bakes without `BakeError` through the three raw-envelope lanes (ECharts, folium, PDF) and through the lowered lanes (Adaptive Cards, interactive HTML, SSR HTML); `aggregate` survives baking as data.
- [ ] AC7. The reaction export uses the shared `function_document` wrapper and validates against `catalog_definition.json`; call-instance acceptance agrees with conformance for mandatory/optional args and explicit/incorrect catalog ids; generic tool names collide loudly.
- [ ] AC8. The guide is built by `build_guide()` from the phase functions on every call, ≤ `GUIDE_MAX_CHARS`; shipped examples E1, E3, E5 (full `createSurface` documents) validate strictly; deferred fixtures E2, E4, E3b validate with the flags on; `max_group_levels() == 2` and a test flips it consistently in schema, guide, validator and artifact.
- [ ] AC9. A surface that omits every new prop validates and lowers byte-identically to before (only `kpicard`/`infocard` goldens regenerate, only where the new props appear).
- [ ] AC10. `parrot_catalog.json` + `version.lock` committed and fresh; the baseline CI guard rejects changed schema plus regenerated lock at an unchanged version; `revendor.py --target svelte|report-builder` copies artifact, fixtures and goldens and **merges** `SOURCE.md`.
- [ ] AC11. The actual DataAgent inline request hides `interactions` in the schema passed to the client and the emitter rejects injected interactions; structured-chart requests never advertise `interactions` or `drill`, regardless of A2UI phase flags.
- [ ] AC12. `test_validation_v1.py:276`, `test_producer.py` and `test_catalog.py` pass after the header change.
- [ ] AC13. `parrot sdd techwiki check` passes for `wiki/outputs/a2ui-system-a-and-interactions.md`.
- [ ] AC14. `KPICard.aggregate` is in the schema, the guide (example E5), the validator (`AGGREGATE_SOURCE_DANGLING`, `AGGREGATE_INVALID`) and the fixtures; E1 is shared byte-identically with navigator-svelte as `interactions-agent-authored.json`; `Chart.drill` is not in `StructuredChartConfig`.
- [ ] AC15. The gate starts closed: a fresh import offers no reaction, event, `interactions` or `aggregate`; Module 8 opens it with `{"cross-filter"}` only after FEAT-1075 M1–M8 and M10 have merged; `UNKNOWN_REACTION` names shipped reactions only.
- [ ] AC16. Partial-update tests exercise the public validator with merged existing state, unchanged target types and cross-update cycles; unchanged trusted TOOL content survives an LLM patch, while equivalent restricted content in the patch is rejected. Missing context produces diagnostics without claiming complete conformance. Creates retain strict root/reference checks.
- [ ] AC17. Strip and validate agree on inherited/overridden catalog resolution and explicit origin; same-named components in distinct catalogs and TOOL/LLM event/extension cases pass their regression tests.
- [ ] AC18. Before production enablement, first-shot evidence meets the 70 % interaction threshold and matching renderer commit/test evidence demonstrates actual cross-filter effects, KPI recomputation and FilterBar preservation; missing evidence blocks rollout. Overlay enablement additionally requires the future static-context policy/test gate from M7.
- [ ] No breaking change to existing public call signatures (keyword additions are optional; partial-update validation receives the explicit behavioral correction in D24); no public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.
- [ ] `ruff check` clean on touched files; the Validation Contract tests pass.

---

## 6. Codebase Contract

> Verified against `origin/dev` @ `c97aeb286d` (this repo, the one verification SHA for every anchor in this spec) and navigator-svelte `origin/dev` @ `9cbe85d07`. Implementation agents MUST re-verify anchors before use.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_component, register_function, validate_envelope, catalog_instructions, catalog_header_instructions, list_functions  # verified: catalog/__init__.py:268,292,315,763
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition, ComponentDefinition, CatalogValidationError, ProducerOrigin  # verified: catalog/base.py:53,274
from parrot.outputs.a2ui.models import Component, Action, FunctionCall, CreateSurface, DataBinding  # verified: models.py:400,250,174
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema  # verified: catalog/parrot/_derive.py
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, write_catalog_definition  # verified: export.py:299
from parrot.outputs.a2ui.catalog.basic import load_spec, schema_registry  # verified: tests/outputs/a2ui/test_catalog_parity.py:16
from parrot.models.outputs import StructuredChartConfig, StructuredTableConfig, StructuredMapConfig  # verified: models/outputs.py:337,594,798
```

### Existing Class Signatures
```python
# models.py
class FunctionCall(BaseModel):                # :174  extra="forbid"
    call: str; args: dict[str, Any]; catalog_id: str | None   # alias catalogId
class Action(BaseModel):                       # :250  exactly one of event / functionCall
    event: EventAction | None; function_call: FunctionCall | None   # alias functionCall
class Component(BaseModel):                    # :400  extra="allow"; catalog props top-level
    id: str; component: str; catalog_id: str | None; child; children; weight; accessibility; checks; action; metadata

# catalog/base.py
class FunctionDefinition(BaseModel):           # :274
    name: str; catalog_id: str; args_schema: dict; return_type: str = "any"
    allowed_callers: Literal["rendererOnly","agentOnly","rendererOrAgent"] = "rendererOnly"
    requires_user_activation: bool = False

# catalog/__init__.py
def validate_envelope(envelope, *, origin: ProducerOrigin = ProducerOrigin.TOOL, surface_catalog_id: str | None = None) -> None:  # :763
    # checks: catalogId resolution, UNKNOWN_COMPONENT, MISSING_ROOT, DUPLICATE_ID, DANGLING_CHILD, allowed parents/children,
    # LLM gates (ACTION_NOT_ALLOWED_FOR_LLM :885, tool_only, inline data). It does NOT validate props against SCHEMA.
def catalog_header_instructions(catalog_id: str) -> str | None:   # :292  only viz-core returns text today

# producer.py
async def generate_envelope(client, prompt, *, catalog=None, max_attempts=3, model="", system_prompt=None) -> ProducerResult  # system prompt built at :223

# inline/prompt.py
INLINE_COMPONENTS = frozenset({"KPICard","InfoCard","Timeline","Graph"}); _FIXED_RULES (:43); build_component_prompt(component) -> str
```
Behavior verified by execution: `Component.model_validate({... "interactions": {...}})` keeps `interactions` in `model_extra`; `DataBinding(path="/$event/row/state")` validates.

navigator-svelte reads (renderer contract this spec describes): `a2ui/parrot/A2uiDataTable.svelte:84-122` (`variant`, `groupBy`, `measures`, `pivot`, `formats` as `Record<string, CellFormat>`), `a2ui/parrot/Chart.svelte:170-172` (`variant:"ranked"`, `limit`), `a2ui/parrot/A2uiKpiCard.svelte:64-69` (`target`), `a2ui/rich-table.ts:18` (`REPORT_VARIANTS`), `:39-43` (`CellFormat`), `:112-113` (`groupBy.slice(0, 2)`), `a2ui/schema/SOURCE.md` (Basic spec only).

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_interactions.py` reactions | the catalog function registry and `export_catalog_definition` | `register_function(FunctionDefinition(...))`; export loops `list_functions()` filtered by `catalog_id` | `__init__.py:268`; `export.py` (loop over `list_functions()`) |
| `build_guide()` | producer system prompt | `catalog_header_instructions(DEFAULT_CATALOG_ID)` ← `catalog_instructions` ← `producer.py:223` | `__init__.py:292,341`; `producer.py:223` |
| `_conformance.py` | `validate_envelope` | uses the same resolved catalog/origin context; update snapshots are merged before structural checks; issues appended to the same list | `__init__.py:763-` |
| `UNKNOWN_PROP` message | the repair loop | `_repair_prompt` embeds the `CatalogValidationError` text | `producer.py:_repair_prompt` |

### Does NOT Exist (Anti-Hallucination)
- ~~`setFilter` / `select` / `openOverlay` / `drillInto` / `selectTab` / `back` / `clear` function definitions~~ — none registered today.
- ~~Any validation of component props against `SCHEMA` in `validate_envelope`~~ — only inline-data (`INLINE_DATA_NOT_ALLOWED_FOR_LLM`) and structure checks use `model_extra`.
- ~~A committed Parrot-catalog JSON artifact~~ — only `export_catalog_definition()` in memory (the committed `artifacts/a2ui/viz-core.catalog.json` is viz-core's authored draft, gitignored).
- ~~`catalogVersion` top-level key~~ — `catalog_definition.json` has `additionalProperties: false` and no version field (D12).
- ~~`KPICard.sub|tone|thresholds|tag|target|aggregate`, `InfoCard.variant|eyebrow|asOf|asOfLabel`, `DataTable.variant|groupBy|measures|pivot|formats|title`, `Chart.centerText|endLabels|rank|thresholds|variant|limit|drill`, `*.interactions`~~ in this repo's schemas. After this spec, `drill` is still absent from `StructuredChartConfig` (D10).
- ~~A top-level `tone` on `Text`~~ — `Text` is an official Basic primitive (`catalog/basic/spec/catalog.json`: `text`, `variant`, `weight`).
- ~~`parrot.outputs.a2ui.catalog.parrot.guide`, `guide_examples`, `_interactions`, `catalog._conformance`~~ — new in this spec.
- ~~Any handling of `interactions` in `baking.py`~~ — `_bake_component` dumps and resolves every key (`baking.py:215`).
- ~~The new `props_mode`/`allow_interactions` keywords, or `existing_components` on `validate_envelope`~~ — new.
- ~~`component_model(..., exclude=…)`~~ — new keyword.
- ~~`shipped_reactions()`, `max_group_levels()`, `offered_schema()`, `build_guide()`, `STRIP_COMPONENTS`~~ — new; no `Final` snapshot of the phase state exists (D16).
- ~~`PARROT_CATALOG_GUIDE`~~ — deliberately not created; `build_guide()` is called per use.

### Edit Sites (Blueprint Anchors)

Verified against: `c97aeb286d` (re-verified for the v0.5 pass; `test_producer.py:200` and `test_catalog.py` assert on `catalog_instructions()` content and must be checked by the task).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | CREATE (examples as dicts; no package-data) | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | CREATE (generated) | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | CREATE (generated) | — | — | — |
| `scripts/a2ui/revendor.py` | CREATE (`--target svelte\|report-builder`) | — | — | — |
| `scripts/a2ui/check_catalog_version.py` | CREATE (trusted baseline guard, D25) | — | — | — |
| `.github/workflows/ci.yml` | MODIFY (always-run catalog version guard after workspace sync) | `lint-and-registry:` | current baseline | 1 |
| `scripts/a2ui/measure_first_shot.py` | CREATE (manual, required before enablement) | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/**` and the new test files of §4 | CREATE | — | — | — |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | CREATE | — | — | — |
| `…/catalog/__init__.py` | MODIFY | `def validate_envelope(` | `__init__.py:763` | 1 |
| `…/catalog/__init__.py` | MODIFY | `def catalog_header_instructions(catalog_id: str) -> str \| None:` | `:292` | 1 |
| `…/catalog/base.py` | MODIFY | `DEFAULT_CATALOG_ID = "https://parrot.dev/catalogs/v1"` | `:53` | 1 |
| `…/catalog/base.py` | MODIFY | `ACTION_NOT_ALLOWED_FOR_LLM = "ACTION_NOT_ALLOWED_FOR_LLM"` | `:78` | 1 |
| `…/catalog/parrot/__init__.py` | MODIFY | `    timeline,  # noqa: F401` | `:24` | 1 |
| `…/catalog/parrot/kpicard.py` | MODIFY | `KPICARD_SCHEMA: dict[str, Any] = {` | `:15` | 1 |
| `…/catalog/parrot/kpicard.py` | MODIFY | `KPICARD_INSTRUCTIONS = (` | `:99` | 1 |
| `…/catalog/parrot/infocard.py` | MODIFY | `INFOCARD_SCHEMA: dict[str, Any] = {` | `:18` | 1 |
| `…/catalog/parrot/datatable.py` | MODIFY | `DATATABLE_SCHEMA["properties"]["style"] = {` | `:37` | 1 |
| `…/catalog/parrot/datatable.py` | MODIFY | `DATATABLE_INSTRUCTIONS = (` | `:43` | 1 |
| `…/catalog/parrot/chart.py` | MODIFY | `CHART_INSTRUCTIONS = (` | `:32` | 1 |
| `…/catalog/parrot/map.py` | MODIFY | `MAP_INSTRUCTIONS = (` | `:32` | 1 |
| `…/catalog/export.py` | MODIFY (also: shared `function_document` at the `export_functions` wrapper `:172-190`; enabled-only export loop) | `def write_catalog_definition(path: Path, *, catalog_id: str = DEFAULT_CATALOG_ID) -> None:` | `:299` | 1 |
| `…/producer.py` | MODIFY | `"every other component must be reachable from it via child/children."` (clause only when `overlays` enabled) | `:230` | 1 |
| `…/producer.py` | MODIFY | strip + warnings in `generate_envelope`, **between the envelope extraction `:250` and the `validate_envelope` call `:255`** | `:250-255` | 1 |
| `…/producer.py` | MODIFY | `class ProducerResult(BaseModel):` | `:56` | 1 |
| `…/baking.py` | MODIFY | `dumped = component.model_dump(by_alias=True, mode="json", exclude_none=True)` | `:215` | 1 |
| `…/builders.py` | MODIFY | `    origin: ProducerOrigin = ProducerOrigin.LLM,` | `:90` | 1 |
| `…/inline/emitter.py` | MODIFY (dict-level strip before the validating call) | `origin=ProducerOrigin.LLM,` | `:222` (call at `:218`) | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY inline model call only; verify adjacent structured-chart branch | `_forced_output_type = component_model(component_hint)` | `:2368` at review baseline | 1 |
| `packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py` | CREATE (capture real DataAgent authoring schemas) | — | — | — |
| `…/catalog/_model.py` | MODIFY | `def component_model(` | `:152` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py` | MODIFY | `assert catalog_header_instructions(DEFAULT_CATALOG_ID) is None` | `:276` | 1 |
| `…/inline/prompt.py` | MODIFY | `_FIXED_RULES: Final[str] = (` | `:43` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `class StructuredChartConfig(BaseModel):` | `:337` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/golden/kpicard_lowered.json`, `infocard_lowered.json` | MODIFY (regenerate) | — | — | — |

`…` = `packages/ai-parrot/src/parrot/outputs/a2ui`.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Registration and schema style of the neighbouring `catalog/parrot/*.py` modules; `@register_component` untouched.
- Description strings are agent-facing text: write them as instructions ("Use … when …"), not as type comments. They are also what the inline path advertises via `component_model` (`_model.py` carries `description` verbatim).
- Pydantic v2 for the `Chart` additions; `derive_schema` unchanged (camelCase aliases explicit on every new field — `total_rows` shows what happens otherwise, see `_derive.py` docstring).
- `lower()` stays pure and deterministic (golden-file tested).
- Follow `.claude/rules/codebase-conventions.md`: no `print`, `self.logger`/module `logger`, Google docstrings, 120 columns, no new dependency.

### Known Risks / Gotchas
- **R1 — Strict props will surface real gaps (D8, AC9).** Existing emitters (infographic adapter, linked surfaces, the flex dashboard, report recipes) emit props the schemas never described (the renderer-read set is the visible tip). Mitigation: report-mode for deterministic call sites ships first, independently of their origin default; the strict sweep in `test_all_emitters.py` produces the gap list; each gap is fixed by describing the prop, never by weakening the validator. If the sweep finds a large unknown set, the task records it in a Completion Note and stops at the §2 table (escalate, do not improvise).
- **R2 — Nested grouping.** `max_group_levels() == 2` today (the renderer slices to 2: `rich-table.ts:113`); one function drives schema, guide, validator and the test that flips it. Raising it to 4 is the `nested-grouping` feature, enabled together with the renderer spec that ships it.
- **R3 — Prompt budget.** The guide is appended to every freeform A2UI producer call. `GUIDE_MAX_CHARS` bounds it; the three shipped examples (E1, E3, E5) are the bulk — trim whitespace, drop `title`s, never drop an enabled canonical example or include a deferred positive example.
- **R4 — Prose/schema drift.** Mitigated by `test_prose_names_each_prop_per_component` (backticked tokens per component), `test_guide_built_from_phase_functions` and the phase functions being the only source of the reaction list.
- **R5 — Models ignore a long guide.** Hard errors cost the surface after `max_attempts=3` (plain-text fallback), hence tiered severity (D8). The first-shot rate is **measured** by `scripts/a2ui/measure_first_shot.py` and recorded in the Completion Note; below 70 % on interaction surfaces the guide is revised before the feature is enabled (Q10).
- **R6 — Golden churn.** Only `kpicard`/`infocard` lowered goldens change, only for inputs that use the new props; the byte-identical test guards the rest (AC9).
- **R7 — Cross-repo order.** The renderer reads every new prop defensively, but agents do not: phase gating (D16) is the mechanism — the artifact offers only what the renderer ships. **The gate starts closed (R3-4)**: `ENABLED_FEATURES` is empty at first merge, so nothing interactive is offered. Rollout keeps the order **renderer first**: FEAT-1074 restyles land before FEAT-1075 M4–M7; FEAT-1075 M1–M3 run in parallel with FEAT-1074; once FEAT-1075 M1–M8 has merged, Module 8 (a separate, explicit task) opens the gate with `{"cross-filter"}`, regenerates the artifact and `version.lock`, and re-vendors (svelte, then report-builder). Report-builder's mirror reads the gate from the vendored artifact (the exported `functions`/`interactions`/`aggregate`; the document schema allows no extra key) and follows the same rule: while the artifact offers nothing, its prompt offers nothing. Opening the gate (Module 8) also requires the §4 renderer and first-shot evidence (AC18); candidate flags enabled in tests are not production enablement.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none new (`jsonschema`, `pydantic` already declared; `difflib` is stdlib) |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | enum/threshold value checks only for literal values; bindings are never evaluated | a binding that resolves to a bad value is the renderer's `degrade` | a server-side data-aware validator exists |
| M5 | version in `title` (the document schema forbids a version key) | parsed and checked against both current lock and trusted baseline | the upstream `catalog_definition.json` adds a version field |
| M3 | overlay chain computed from `contentId` subtrees statically (through `component_refs`: `child`/`children`, `Tabs.tabs[].child`, `Modal.content`) | cannot see overlays opened by a data-driven `contentId` binding (a binding in `contentId` is rejected as `INVALID_REACTION_ARGS`: it must be a literal id) | dynamic overlay content is requested |

### Coordination with in-flight work (searched 2026-12-03)

- **This repo.** `git branch -r` + a diff of every remote branch against `origin/dev` over `catalog/`: **no open branch touches `catalog/`**; no open PR matches `a2ui`. Merged and relevant: FEAT-667 (KPICard `periods`, interactive card), FEAT-755 (inline routing, `INLINE_COMPONENTS`), FEAT-529 (viz-core catalog + `catalog_header_instructions`), FEAT-473 (derived schemas), FEAT-816 `a2ui-kpi-empty-snapshot-fixes` (approved; touches builders/linked, not `kpicard.py`) — rebase risk is limited to `kpicard.py`/`validate_envelope`, both stable. Specs to keep consistent: `a2ui-v1-structured-outputs` (FEAT-473, still `draft`: its "schema parity by construction" rule is the basis of D10), `inline-a2ui-component-routing` (D14), `infographic-a2ui-display-hints` (FEAT-623: its emitters are in the strict sweep). `sdd/proposals/a2ui-rich-visualizations.brainstorm.md` owns viz-core; this spec only adds the `DEFAULT_CATALOG_ID` branch to `catalog_header_instructions` and never edits viz-core text.
- **navigator-svelte** (read from `origin/dev` @ `9cbe85d07`; FEAT-1074 v0.5 and FEAT-1075 v0.5 per rounds 1–3): FEAT-1074 `a2ui-visual-system-a` (this spec = its B3) and FEAT-1075 `a2ui-interaction-foundation-cross-filter` (foundation + cross-filter = phase 1). Contract points owned **there**: the hero has no card frame (per-variant frame in `registry.ts`, FEAT-1074); `a2ui-compile.ts` lockstep (callout `metadata.extensions` copy, fixtures, parity hash) is a FEAT-1074 task shared with report-builder FEAT-034; **the lane change for linked sessions** (per-origin filtered frame variants, a new FEAT-1075 module and a documented Navigator delta on the ported `linked/index.ts`, with the FilterBar byte-for-byte regression test) and the renderer's `KPICard.aggregate` recompute (D19, D22); dimming lives in its own pure module (`chart-selection.ts`); the shared cross-filter golden `src/lib/components/agents/canvas/a2ui/__fixtures__/agent-output/interactions-agent-authored.json` is this spec's E1, a byte-identical vendored copy (R3-5); FEAT-1075 keeps its richer `wc-claims` fixture under another name (`__fixtures__/interactions-wc-claims.json`) and also renders the vendored E1 with zero degrades; the svelte side of the re-vendoring step (parse the artifact, `title == SOURCE.md` version, render the valid fixtures with their `degrades` counts, the invalid set did not shrink — extending `schema-conformance.test.ts`) is a task in FEAT-1075 (R3-6). Phase 1 fixes the wire for specs 0–1 only; the contract for the later features (`select`, `selectTab`, `openOverlay`, `drill`) is defined here, offered later, and `select` has no reader until master/detail ships.
- **navigator-report-builder (FEAT-034).** B1 preset, B2 authoring path, B4 `look` token. Answers recorded here: deterministic emitters use **report mode** and get the pure `validate_components` or the artifact; they may emit `parrot_role`/`parrot_tone`; `KPICard.aggregate` is authorable on KPI components and, for bound KPIs, materialize keeps the authored `aggregate` (D22); no `parrot_interactions` marker exists (D12/Q3); `openOverlay` is not offered (D20); the artifact is vendored with `revendor.py --target report-builder --subdir <dir>`; the length caps live in this spec (D21) and its mirror reads them from the artifact; only phase-1 reactions are offered to its prompt, and the phase-1 renderer ignores events it does not emit.

---

## 8. Open Questions

Recommendations are taken; the maintainers can overrule any.

- [x] Q1 — Where do `interactions` and reactions live? — *Decided 2026-12-03 (the maintainers)*: `interactions` a component prop in the catalog; reactions standard `functionCall`s; `event` reserved for the server lane.
- [x] Q1b — `excludeSelf` default and overlay cap. — *Decided 2026-12-03 (the maintainers)*: `excludeSelf: true`; cap 4.
- [x] D3 — No `crossFilter` shorthand. — *Decided by this spec*: one shape; fewer things to teach and test.
- [x] D8 (v0.3) — Tiered severity; strictness by call site. — *Decided by the maintainers, round 1 (3 Dec)*: unknown cosmetic prop stripped with a warning; unknown/invalid interaction is a hard error through the repair loop; deterministic emitters use report mode.
- [x] D16 — Phase-gated vocabulary. — *Decided by the maintainers, round 1*.
- [x] D17 — Single select. — *Decided by the maintainers, round 1*.
- [x] D19/D20 — KPI recompute on linked surfaces; overlays out of report-builder. — *Decided by the maintainers, round 1; D19 rewritten in round 2 (D-A, D-B, D-E)*.
- [x] D-A — Linked surfaces change the lane (per-origin filtered frame variants), owned by FEAT-1075. — *Decided by the maintainers, round 2 (3 Dec)*; this spec only states the contract (D19).
- [x] D-B / D22 — `KPICard.aggregate = {source, column, fn}` computes KPIs from rows on report pages; phase 1; renderer in FEAT-1075; report-builder emits and passes it through. — *Decided by the maintainers, round 2*. The hard severity of its two codes is this spec's choice (a wrong aggregate shows a wrong number silently).
- [x] D-C — `kpiClick.period` is `null` when the card has no period selector. — *Decided by the maintainers, round 2*.
- [x] D-D — `clear.scope` is `filters|all` in phase 1; the renderer tolerates `selection`/`drill` as no-ops. — *Decided by the maintainers, round 2*.
- [x] R3-1..R3-6 — `centerText` donut-only; `aggregate` ignored on linked canvases; `rowClick.index` = index in the widget's unfiltered source rows; the gate starts closed and Module 8 opens it; one shared golden; svelte conformance is a FEAT-1075 task. — *Decided by the main session within the maintainers' decisions, round 3*.
- [x] D-E — "Linked" means `A2uiCanvas` linked sessions only; `ReportSurface` has no lane. — *Decided by the maintainers, round 2*.
- [x] D18 — Strip gate: only `KPICard`, `InfoCard`, `DataTable`, `Chart`; per-case strip action. — *Decided by this spec* (round-2 N4: the gate widens when a test proves a component's `INSTRUCTIONS` props are all in its `SCHEMA`).
- [x] Q-RB — report-builder answers (Q1, Q3, Q7, Q8, Q9) and svelte answers (Q8, Q9: `clear` with an unsupported scope is a no-op, `kpiClick.period` documented, missing `targets` degrade at runtime). — *Decided by the maintainers, round 1*; see §7 Coordination and §2.
- [x] D9 — `Text` hints stay in `metadata.extensions`. — *Decided by this spec*: `Text` is an official primitive with a closed schema.
- [x] D10 — `Chart` visual props in `StructuredChartConfig`; `interactions` catalog-only, `drill` not offered in this version. — *Decided by this spec*: parity by construction without leaking reactions into non-A2UI outputs.
- [x] D12 — Catalog id unchanged, version `1.1.0` in `title`. — *Decided by this spec*: additive change; the document schema has no version key.
- [x] D13 — Guide examples are the golden fixtures. — *Decided by this spec*.
- [x] Q2 — `groupBy` depth. — *Decided by the maintainers, round 1*: `max_group_levels() == 2` now (D16), 4 with `nested-grouping`.
- [x] D14 (v0.4) — Inline schema exclusion belongs at the actual DataAgent request-building call; emission enforces the prohibition independently. — *Review round 2 revision*.
- [x] D23/D24 — Explicit origin/catalog context and merged component state for complete partial-update validation; absent state is diagnosed. — *Review round 2 revision*.
- [x] D25 — Version increments are checked against trusted committed history, not only the regenerated current lock. — *Review round 2 revision*.
- [x] Q3 — Stamp surfaces with a catalog-version or `parrot_interactions` marker? — *Decided by the maintainers, round 1*: no marker (RB Q9).
- [ ] Q4 — **`select` and the data model.** Deferred with the `selection` feature (D16): it has no reader until master/detail ships, and its binding path (recommended `/$selection/<scope>`) is that spec's decision. — *Owner: master-detail spec*
- [ ] Q5 — **Report-mode default for deterministic call sites.** Recommended: report until the strict sweep is green in CI; flipping any site to `raise` is a follow-up. — *Owner: the maintainers*
- [ ] Q6 — **Implicit `drillInto` for a chart with `drill` and no `pointClick`.** Defined, not offered until the `drill` feature (D16). Recommended: yes when it ships. — *Owner: the maintainers*
- [ ] Q7 — **`openOverlay.contentId` must be a literal id** so the depth/cycle check is static; dormant until `overlays` (D16/D20). Recommended: yes. — *Owner: the maintainers / the legacy-report author*
- [ ] Q8 — **Lowered (static) rendition of `sub`/`eyebrow`/`asOf`.** Recommended: keep the text in HTML/PDF/Teams lanes (role-tagged `Text`) so scheduled email reports do not lose content. — *Owner: the maintainers*
- [ ] Q10 — **First-shot threshold.** Revise the guide before enabling a phase if attempt-1 validity of interaction surfaces is below 70 % (`measure_first_shot.py`). The number is this spec's choice. — *Owner: the maintainers*
- [ ] Q11 — **Length caps** (D21: 80/24/48/32/32/16) are this spec's choice; report-builder reads them from the artifact. — *Owner: the maintainers / the legacy-report author*
- [ ] Q9 — **Renderer-read, undescribed props deferred** (`DataTable.variant:"map"`, `lat`, `lon`, `mode`, `colorBy`, `popup`, `height`, `maxVisibleRows`). Recommended: describe on demand. — *Owner: the maintainers*

---

## 9. Design Research

Skipped by design: the brief carried its own research (the §2 Findings, each with a path), and rounds 1–2 added only line-level checks of cited code. No `sdd/state/FEAT-950/` research artifact exists.

### 9.1 Review evidence and required regression proof (v0.4)

**Scope and provenance.** The review ran against ai-parrot commit `bcab40b1301e8f9cbcce9bec0f7bdcfdc7b8e733` on 2026-12-03. No completed FEAT-950 tasks or implementation were present. The v0.4 revision addresses the six design findings below and the additional coverage/wording findings. Acceptance criteria remain unchecked: revised requirements and isolated schema probes do **not** establish that the future implementation works.

Local evidence: [baseline pytest log](../../artifacts/logs/feat950_review_baseline.log), [original contract probes](../../artifacts/logs/feat950_review_contract_probes.log), and [v0.4 contract examples](../../artifacts/logs/feat950_spec_revision_probes.log). These logs live under ignored `artifacts/logs/`; the durable observations and reproducible probe are embedded here so a fresh checkout does not depend on those local files.

#### Findings, observations and revision traceability

| Ledger finding | Observed evidence at the review baseline | v0.4 resolution | Required implementation proof |
|---|---|---|---|
| `issue:648be24269c7` — inline schema caller omitted | `bots/data.py:2368` calls `component_model(component_hint)` before building the request; `inline/emitter.py` has no such call | D14, M4 and Edit Sites include the real authoring call | capture the actual client request schema and test injected-interaction rejection; AC11 |
| `issue:0e8b4711c309` — deferred drill exposed | `bots/data.py:2370` advertises `StructuredChartConfig` directly, bypassing catalog/model filters | D10/M2: `drill` is never declared on the shared structured-chart model (nor offered by the catalog in this version) | DataAgent structured-chart route under flags off/on/off; AC1–2, AC11 |
| `issue:a01be61ca12c` — insufficient partial-update state | a one-Chart `UpdateComponents` with a known surface catalog fails the existing gate with `['MISSING_ROOT']`; an id set cannot encode target type | D24/M3 require a complete component snapshot for full validation and explicitly diagnose absent context | merged-state public-validator tests, unchanged wrong-type target and cross-update cycle; AC16 |
| `issue:01329a0a6042` — exported wrapper mismatch | the v0.3 wrapper accepts `{"call":"setFilter"}` without args; valid args plus explicit correct catalogId fail with `Additional properties are not allowed ('catalogId' was unexpected)` | M1 declares optional catalogId and requires args when an empty object is invalid | wire-instance parity for all seven reactions, not just meta-schema validity; AC7 |
| `issue:e4caaf634164` — conformance context missing | existing `resolve_catalog` uses component override then surface fallback; bare-name lookup is ambiguous across catalogs; new origin-specific rules had no origin argument | D23/M3 require origin/catalog context for both strip and validation | mixed-catalog/inherited-id tests and TOOL/LLM × report/raise cases; AC17 |
| `issue:d3655156b256` — version bump unenforced | changing schema and recomputing the current lock hash at version `1.1.0` passes all v0.3 current-state assertions | D25/M5 add a trusted committed baseline comparison, CLI and always-run CI step | temp-git baseline test rejects regenerated lock at unchanged version; AC10 |

Additional findings resolved in the spec:

- **Basic-function preservation:** the baseline default export contains 14 Basic functions (`and`, `email`, `formatCurrency`, `formatDate`, `formatNumber`, `formatString`, `length`, `not`, `numeric`, `openUrl`, `or`, `pluralize`, `regex`, `required`). Reaction-count assertions now intersect with `DEFINED_REACTIONS`; Basic functions must survive.
- **Negative guide example:** unavailable names are allowed in a labelled rejection diagnostic, but excluded from the positive capability/example inventory and its phase assertions.
- **Overlay static limitation:** `bake_envelope` iterates all components, including detached ones (`baking.py:381–384`). M7 now promises phase-1 compatibility only, characterizes ordinary overlay bindings as unresolved, and requires a later static policy before overlay enablement.
- **Functional evidence:** §4 distinguishes catalog/static tests from actual renderer state transitions and makes renderer and first-shot reports production-enable gates.
- **Revision consistency review:** an independent read-only re-review found that merged-state validation must retain incoming ids to avoid reclassifying unchanged TOOL-authored content as LLM input. D24/M3 and AC16 now separate whole-state checks from authoring-origin gates, with a mixed-origin snapshot regression. A follow-up read-only pass verified that correction and reported no remaining actionable contradiction. This is a specification correction, not an executed feature test.

#### Baseline tests already executed

Result: **101 passed, 1 skipped**, with 4 deprecation warnings. This establishes existing behavior only; none of the new feature tests existed at the time. Reproduction from the repository root:

```bash
source .venv/bin/activate
PYTHONPATH=packages/ai-parrot/src pytest \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py \
  packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_functions.py \
  packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py \
  packages/ai-parrot/tests/outputs/a2ui/test_producer.py \
  packages/ai-parrot/tests/outputs/a2ui/inline/test_prompt.py \
  packages/ai-parrot/tests/outputs/a2ui/inline/test_emitter.py \
  -q --timeout=45 > artifacts/logs/feat950_review_baseline.log 2>&1
```

#### Reproducible contract examples for the revision

Save the following block as `artifacts/feat950_spec_contract_probe.py` and run it inside the activated venv, redirecting output to `artifacts/logs/feat950_spec_revision_probes.log`. It uses the already-installed `jsonschema` plus stdlib only. It demonstrates the old failure cases and the revised wrapper/version predicates **in isolation**; it does not import or claim to implement FEAT-950's future validator, git-history guard or DataAgent changes.

```python
import hashlib
import json
import logging
from typing import Any

from jsonschema import Draft202012Validator

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("feat950_spec_probe")
catalog_id = "https://parrot.dev/catalogs/v1"
args_schema = {
    "type": "object",
    "properties": {
        "column": {"type": "string"},
        "values": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    },
    "required": ["column", "values"],
    "additionalProperties": False,
}
old_wrapper = {
    "type": "object",
    "properties": {"call": {"const": "setFilter"}, "args": args_schema},
    "required": ["call"],
    "additionalProperties": False,
}
explicit_call = {
    "call": "setFilter",
    "catalogId": catalog_id,
    "args": {"column": "state", "values": ["CA"]},
}
old_validator = Draft202012Validator(old_wrapper)
assert old_validator.is_valid({"call": "setFilter"})
assert not old_validator.is_valid(explicit_call)
logger.info("OLD wrapper: missing args accepted; explicit catalogId rejected")

new_wrapper = json.loads(json.dumps(old_wrapper))
new_wrapper["properties"]["catalogId"] = {"const": catalog_id}
if not Draft202012Validator(args_schema).is_valid({}):
    new_wrapper["required"].append("args")
new_validator = Draft202012Validator(new_wrapper)
assert not new_validator.is_valid({"call": "setFilter"})
assert new_validator.is_valid(explicit_call)
assert new_validator.is_valid({key: value for key, value in explicit_call.items() if key != "catalogId"})
assert not new_validator.is_valid({**explicit_call, "catalogId": "wrong-catalog"})
assert not new_validator.is_valid({**explicit_call, "args": {"column": "state"}})
logger.info("REVISED wrapper: mandatory args enforced; optional correct catalogId accepted")

clear_args = {"type": "object", "properties": {"scope": {"enum": ["filters", "all"]}}}
assert Draft202012Validator(clear_args).is_valid({})
logger.info("REVISED optional-args rule: clear does not require args")


def digest(document: dict[str, Any]) -> str:
    """Hash the versioned payload using M5's canonical encoding."""
    payload = {key: value for key, value in document.items() if key != "title"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


before = {"title": "parrot-catalog@1.1.0", "components": {"Chart": {"properties": {}}}}
after = {
    "title": "parrot-catalog@1.1.0",
    "components": {"Chart": {"properties": {"rank": {"type": "boolean"}}}},
}
old_lock = {"version": "1.1.0", "schema_sha256": digest(before)}
new_lock = {"version": "1.1.0", "schema_sha256": digest(after)}
assert new_lock["schema_sha256"] == digest(after) and new_lock["version"] == "1.1.0"
assert old_lock["schema_sha256"] != new_lock["schema_sha256"]
logger.info("OLD freshness check: regenerated hash at unchanged version passes")


def version_increases(previous: str, current: str) -> bool:
    """Compare valid numeric triples for this isolated example only."""
    return tuple(map(int, current.split("."))) > tuple(map(int, previous.split(".")))


assert not version_increases(old_lock["version"], new_lock["version"])
assert version_increases(old_lock["version"], "1.1.1")
logger.info("REVISED baseline predicate: same-version schema change rejected; greater version allowed")
logger.info("PASS: isolated v0.4 contract examples; implementation verification still pending")
```

Observed output when executing this exact block during the revision:

```text
OLD wrapper: missing args accepted; explicit catalogId rejected
REVISED wrapper: mandatory args enforced; optional correct catalogId accepted
REVISED optional-args rule: clear does not require args
OLD freshness check: regenerated hash at unchanged version passes
REVISED baseline predicate: same-version schema change rejected; greater version allowed
PASS: isolated v0.4 contract examples; implementation verification still pending
```

**Verification boundary:** v0.4 resolves the documented design defects. The original probes are negative evidence explaining the revisions; the isolated examples confirm the revised predicates, not production behavior. Final implementation review must run §4, inspect actual authoring requests and the CI baseline guard, and attach renderer/live-model rollout evidence. No coverage percentage or end-to-end functionality claim is made from the baseline test count.

---

## Design Compliance

Design checked against `CLAUDE.md` and `.claude/rules/codebase-conventions.md`. The checkboxes below describe the proposed design's compliance; executed evidence is confined to §9, and implementation acceptance criteria in §5 remain unchecked.

- [x] Async-first / aiohttp: runtime conformance helpers add no I/O; offline vendoring/version-check/measurement scripts perform their documented filesystem, git or client operations. No blocking I/O is added to async runtime paths. No `requests`/`httpx`/`starlette`/`langchain`/`print` in production code or scripts.
- [x] Pydantic v2 for the `Chart` additions and `ProducerResult.warnings`; Google docstrings, strict type hints, 120 columns, `logger` not `print` (the strip warning goes through `logging`).
- [x] `AbstractClient` untouched; `clients/base.py` untouched.
- [x] Reuse first: `register_function`, `FunctionDefinition`, `export_functions`' wrapper, `_child_ids`, `derive_schema`, `jsonschema` (already a dependency), `difflib` (stdlib). Nothing new is added to `pyproject.toml`; **no package-data entry** (examples are dicts; the committed artifact is a repo file for tests and vendoring, not a runtime resource).
- [x] Workspace layout: runtime source under `packages/ai-parrot/src/parrot/` (`outputs/a2ui/`, `models/outputs.py`, and the scoped `bots/data.py` call); tests beside their distributions; scripts under `scripts/a2ui/`; CI wiring in `.github/workflows/ci.yml`; no `parrot/` at the repo root.
- [x] Minimal diffs: only the files in §6 Edit Sites; no refactor outside scope. Round-2 scope explicitly adds the DataAgent call, its route tests and the CI version guard.
- [x] Tests: `pytest` + `pytest-asyncio`, run with `PYTHONPATH=packages/<dist>/src` inside a worktree; never a full-suite run by hand; the Validation Contract lists the operands.
- [x] Secrets: none.
- [x] Docs: `wiki/outputs/a2ui-system-a-and-interactions.md` (§10), `parrot sdd techwiki check`.

## Decisions

```yaml
schema_version: 1
document_id: a2ui-catalog-system-a-interactions
entries:
  - id: phase-gated-agent-vocabulary
    statement: The A2UI catalog artifact, guide and validator offer an agent only the reactions, events, props and group depths whose feature is enabled in ENABLED_FEATURES.
    relation: constrains
    about: [outputs]
    targets: [dir:packages/ai-parrot/src/parrot/outputs/a2ui/catalog]
    contradicts: []
    supersedes: []
    rationale: An offered capability the renderer ignores teaches the agent to author dead widgets.
    rejected_alternatives: [offer the full vocabulary now and let the renderer degrade]
  - id: reactions-are-functioncalls-event-reserved
    statement: Interactions are standard A2UI functionCalls naming registered reaction functions; the event action stays reserved for the server lane and is rejected inside LLM-authored interactions.
    relation: forbids
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py]
    contradicts: []
    supersedes: []
    rationale: The agent authors these documents, so reactions must be ordinary catalog vocabulary.
    rejected_alternatives: [a crossFilter shorthand, interactions under metadata.extensions]
  - id: severity-by-call-site
    statement: Strictness of A2UI prop validation is selected by call site, not by the origin default; cosmetic findings are stripped with a warning and interaction findings are hard errors.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/producer.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/builders.py]
    contradicts: []
    supersedes: []
    rationale: After max_attempts the producer degrades the whole surface to plain text.
    rejected_alternatives: [raise on every unknown prop for LLM origin]
  - id: contextual-validation-of-partial-updates
    statement: Conformance uses explicit origin and catalog context; partial updates validate merged state but apply origin gates only to incoming components, while missing state is diagnosed as incomplete validation.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py]
    contradicts: []
    supersedes: []
    rationale: Id-only state cannot prove target types or cross-update overlay safety, and catalog names alone cannot select schemas.
    rejected_alternatives: [infer origin from props mode, validate partial updates as complete creates, use an id set as a component snapshot]
  - id: surface-only-authoring-properties
    statement: DataAgent inline schemas exclude interactions at the request-building call; interactions is catalog-only, drill is not offered in this version, and neither is a field of StructuredChartConfig.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/bots/data.py, file:packages/ai-parrot/src/parrot/models/outputs.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py]
    contradicts: []
    supersedes: []
    rationale: Filtering catalog export alone does not filter schemas advertised directly by DataAgent.
    rejected_alternatives: [rely on the post-generation emitter to hide schema fields]
  - id: catalog-version-baseline-comparison
    statement: A catalog payload hash change requires a greater semantic version than the trusted committed baseline even when the current lock hash is regenerated.
    relation: constrains
    about: [outputs]
    targets: [file:scripts/a2ui/check_catalog_version.py, file:.github/workflows/ci.yml]
    contradicts: []
    supersedes: []
    rationale: Current artifact-lock equality proves freshness but cannot prove a version increment.
    rejected_alternatives: [compare only current artifact and current lock]
  - id: kpi-aggregate-from-rows
    statement: A KPICard on a baked report page recomputes from rows through KPICard.aggregate = {source, column, fn}; a dangling or invalid aggregate is a hard validation error.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py]
    contradicts: []
    supersedes: []
    rationale: Report pages have no lane, so a KPI needs a declared way to follow a cross-filter; a wrong aggregate silently shows a wrong number.
    rejected_alternatives: [a lane on ReportSurface, KPIs that never narrow on report pages]
```

## Decision Waivers

<!-- none -->

## Consequences

<!-- GENERATED by `parrot sdd spec consequences <spec> --render` — do not edit by hand. -->

decision audit not configured in this repository

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-system-a-and-interactions.md` — create: the vocabulary and phases, the guide, severities by call site, the re-vendor procedure (`--target svelte|report-builder`), the version-bump rule
- **API modules** (informational):
  - `parrot.outputs.a2ui.catalog.parrot._interactions`
  - `parrot.outputs.a2ui.catalog._conformance`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (for the maintainers) | First draft from the brief; decisions D1–D14 and Q2–Q9 taken as recommended |
| 0.3 | 2026-12-03 | Claude (for the maintainers) | Review round 1: binding decisions 1–8 (single select, phase-gated vocabulary, tiered severity by call site, KPI/linked contract, overlays out of report-builder, hero frame, compile lockstep, order); baking blocker (M7); shared export wrapper and collision test; call-site list; package-data avoided (examples as dicts); `test_validation_v1.py:276`; `Tabs`/`Modal` walk; SOURCE.md merge, `--target`, per-phase fixtures, version lock; minors (Text-only extension allow-list, non-emitters, target types, `UpdateComponents`, one tone vocabulary, inline `exclude`, backticked-token prose test); Design Compliance, Decisions, Consequences, Documentation |
| 0.4 | 2026-12-03 | Claude (for the maintainers) | Review round 2: binding decisions D-A..D-E (lane change owned by FEAT-1075, `KPICard.aggregate` D22 with its guide example E5, validator codes and fixtures, `kpiClick.period` null, `clear.scope` `filters\|all`, "linked" = `A2uiCanvas` only); N2 phase state as functions evaluated lazily, no `Final` snapshots, `build_guide()` per call; N4 strip gated to four components with per-case semantics (D18); N5 complete call-site table and strip locations; N6 baking claim corrected (ECharts, folium, PDF bake raw); N8 collision test over all registered names, `drill` out of `StructuredChartConfig`, payload and click rules, no `rowClick` on server-paged tables, examples as full `createSurface` documents, shared golden `interactions-agent-authored.json`; N9 housekeeping (counterpart versions, one verification SHA, D18 filled, 17 codes, three shipped examples, R6 → AC9, D9 `parrot_optional`, §9) |
| 0.5 | 2026-12-03 | Claude (for the maintainers) | Review round 3 (final): R3-1 `centerText` donut-only; R3-2 `aggregate` ignored on linked canvases (D19, D22, E5, guide); R3-3 `rowClick.index` wording; R3-4 gate starts closed, `aggregate` gated with `cross-filter`, Module 8 opens it, `phase1` test fixture, `test_gate_starts_closed`, R7; R3-5 shared golden path and `wc-claims` rename; R3-6 svelte conformance task; counterparts FEAT-1074 v0.5 / FEAT-1075 v0.5; one verification SHA; `UNKNOWN_REACTION` lists shipped reactions only; guide notes the `default` preset hides the hero eyebrow |
| 0.4 | 2026-12-03 | Codex (requested by the maintainers) | Review round 2: real DataAgent inline caller and route tests; catalog-only drill; merged-state partial updates; explicit origin/catalog context; corrected call wrapper and instance parity; trusted-baseline version guard and CI scope; Basic-function/negative-guide assertions; phase-1 static guarantee and future overlay gate; required renderer/first-shot enablement evidence; six-finding traceability, observed probes and reproducible contract examples (§9). Specification revision only; implementation ACs remain unchecked |
| 0.6 | 2026-12-03 | Claude (merge, requested by the maintainers) | Merges the local v0.4 review revision into v0.5. Adds D23–D25 (explicit validation context, merged-state partial updates, trusted-baseline version guard), AC16–AC18 and §9.1. Where the two disagreed, v0.5 and D10/D16 prevail (`Chart.drill` stripped when off, gate closed until Module 8, lazy phase functions), except that `known_ids` is replaced by `existing_components` + explicit `origin`/`surface_catalog_id` (D23–D24). **The FEAT-950 tasks were decomposed from v0.5 and must be re-checked against D23–D25** |
| 0.7 | 2026-12-03 | Claude (for the maintainers; rounds 5–6 task decisions) | Keeps v0.6 text and D23–D25/AC16–AC18 intact. T5-1: `variant:"grouped"` emits nothing in phase 1 and rejects `rowClick` (new invalid fixture `rowclick_on_grouped`; guide wording; leaf-row filtering deferred to nested grouping). T5-4: Module 8 gate wording is FEAT-1075 M1–M8 plus M10 merged. R6-1: the committed artifact carries no phase tags (phase information lives in `expected.json` `requires`; the gate is readable from exported names). `jira: NAV-10753` added. Task set reconciled with D23–D25 (new tasks for the version-guard CLI + CI and for merged-state validation). |
| 0.9 | 2026-12-06 | Claude (for the maintainers; FEAT-983 Q1) | D10 and E4 wording: the drill spec hand-adds `drill` to the catalog `CHART_SCHEMA` only (like `interactions`), never to `StructuredChartConfig`; the phase table's selection/tabs/drill rows point to FEAT-983 / FEAT-1090. |
| 0.8 | 2026-12-03 | Claude (for the maintainers; decision on issue:2b1be3682bc0) | AC1 checked per phase: component `INSTRUCTIONS` gate their interaction/`aggregate` prose by feature at call time (AC15 wins), so the closed-gate artifact names none of that vocabulary. |
