---
type: feature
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
**Author**: Claude (unattended run, approved by Juan on 2026-12-03; every open decision is taken as the recommended option, recorded as a decision with its reason, and listed in §8 for Juan to overrule)
**Status**: draft (v0.5 — final consolidation after independent review round 3, 2026-12-03)
**Target version**: next ai-parrot release after approval (no number is promised here)
**Counterparts**: navigator-svelte FEAT-1074 `a2ui-visual-system-a` v0.5 (dependency **B3** is this spec) and FEAT-1075 `a2ui-interaction-foundation-cross-filter` v0.5; navigator-svelte `a2ui-interaction-model` brainstorm, Option B, decisions of 2026-12-03; navigator-report-builder FEAT-034 (B1/B2/B4, separate specs, same sequence).

---

## 1. Motivation & Business Requirements

### Problem Statement

The 88 `html-content` dashboards that Carlos (reporting) built are being rebuilt as native A2UI surfaces. **The author of the new surfaces is an LLM agent**, the same way Carlos's Claude wrote the originals. The hard rule that drives this spec: *a component prop or reaction that the agent's A2UI schema/catalog does not describe does not exist in practice.*

Two renderer-side specs in navigator-svelte add vocabulary the agent cannot see today:

- **System A** (FEAT-1074): `sub`, `tone`, `thresholds`, `tag` on `KPICard`; `style:"ledger"` on `DataTable`; `variant:"hero"`, `eyebrow`, `asOf` on `InfoCard`; a `callout` role on `Text`; `centerText`, `endLabels`, `rank`, `thresholds`, `variant:"half"|"split"` on `Chart`. This spec adds one prop of its own to the same set, `KPICard.aggregate` (D22).
- **Interactions** (brainstorm Option B): click events on Chart, DataTable, KPICard and Map, and a closed set of reaction functions (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`) carried by an `interactions` prop.

Verified in this repo (details in §2 "Findings"):

1. The Parrot catalog schemas live in `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/*.py`. Neither the System A props nor `interactions` exist there.
2. The agent learns the catalog **only** from the `INSTRUCTIONS` prose of each component, folded by `catalog_instructions()` into the producer's system prompt. The structured-output model it is held to (`CreateSurface`) has `extra="allow"` components, so the schema constrains nothing about props. A prop that is not in the prose is not authored.
3. `validate_envelope` never checks a component's props against its schema. An agent-emitted `{"component":"KPICard","tonee":"good"}` or a reaction `{"call":"setFiltr"}` validates today. There is nothing to make a surface with an unknown prop or reaction **fail**.
4. The renderer already reads props the catalog does not describe (`DataTable.variant|groupBy|measures|pivot|formats`, `Chart.variant|limit`, `KPICard.target`; `A2uiDataTable.svelte:84-122`, `Chart.svelte:170-172`, `A2uiKpiCard.svelte:64-69` on navigator-svelte `origin/dev` @ `9cbe85d07`). The grouped table Carlos uses is therefore not authorable today either.
5. navigator-svelte's `a2ui/schema/` vendors only the six **official Basic Catalog** spec files (`SOURCE.md`: "Copied from `…/catalog/basic/spec/`") plus golden lowered trees. **No Parrot-catalog schema is vendored at all**, so the renderer side has nothing to conformance-test its new props against.
6. **Static lanes would break on a reaction.** `baking.py:_bake_component` (:194) dumps the whole component and `_resolve_value` resolves every `{"path"}`/`{"call"}`; `/$event/…` is unresolvable and raises `BakeError`. Only three renderers bake the **raw** envelope: ECharts (`echarts.py:141`), folium (`folium_map.py:297`) and PDF (`pdf.py:166`); they crash on an interactive surface. The other lanes (Adaptive Cards `adaptive_cards.py:265`, interactive HTML `interactive_html.py:939`, SSR HTML) bake the **lowered** envelope, where `lower()` already discards props it does not read. Dropping `interactions` in `_bake_component` (M7) fixes the three raw lanes and is defence in depth for the rest; a test covers both families. "Static lanes ignore it" was wrong for the raw ones: they crash.

### Goals

- G1. Describe every System A prop and the whole interaction vocabulary in the Parrot catalog — schema **and** agent-facing instructions in the same change, kept in step by tests.
- G2. All additions optional and backward compatible: a surface that omits them validates and lowers exactly as before.
- G3. Define `interactions` per emitting component (Chart, DataTable, KPICard in phase 1; Map later): event names, payloads, and the reaction functions with argument schemas, as standard A2UI `functionCall`s registered in the catalog; **offer only the phase the renderer ships** (D16).
- G4. Give the agent guidance — when to use each variant and reaction, and five canonical examples taken from real Carlos patterns (three offered in phase 1: E1 cross-filter, E3 nested grouped table, E5 KPI that recomputes; two kept as phase-gated fixtures: E2 modal chain, E4 drill; plus the E3b 3-level variant) — in one place that also serves as the golden conformance fixtures (the prompt example **is** the test).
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

- **D1 — Wire shape.** Every new prop is an optional top-level property of its component, like `periods`/`series` on `KPICard` (FEAT-667). Not `metadata.extensions` — except the two Text hints (D9). `interactions` is a component prop declared in the catalog schema, **not** a `metadata.extensions` key (Juan, 2026-12-03).
- **D2 — Reactions are standard A2UI `functionCall`s.** `interactions.<event>` holds an `Action` whose `functionCall.call` names a reaction function registered in the catalog (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`). `event` stays reserved for the server lane: an `Action.event` inside `interactions` is rejected for LLM origin (`INTERACTION_EVENT_RESERVED`). Binding of the clicked datum uses ordinary bindings into the reserved scope `/$event/…` (verified: `DataBinding(path="/$event/row/state")` validates).
- **D3 — One shape, no sugar.** The brainstorm floated `interactions.pointClick: {crossFilter: "state"}` as shorthand. Not adopted: the agent copies canonical examples, and two shapes double the conformance surface and the prose. The canonical cross-filter example is short enough.
- **D4 — Reactions registered with `register_function`.** `FunctionDefinition(catalog_id=DEFAULT_CATALOG_ID, allowed_callers="rendererOnly", requires_user_activation=True, return_type="void")` with an `args_schema` each. They appear in `export_catalog_definition()["functions"]` automatically (`export.py` loops `list_functions()`). They do **not** go through `FunctionEvaluator`: they are side-effecting and executed by the renderer only on a user event.
- **D5 — A batch is allowed, a program is not.** `interactions.<event>` is one `Action` or an array of 1–3 `Action`s applied synchronously in order (e.g. `select` then `openOverlay`). No conditionals, no loops, no nesting.
- **D6 — `excludeSelf` defaults to true** (decided 2026-12-03). It is an argument of `setFilter`, default `true`: the emitting widget keeps all its marks with the selected one highlighted and the rest dimmed; every other widget with the column filters. The default is stated in the argument's schema description so the agent need not repeat it.
- **D7 — Overlay depth cap is 4** (decided 2026-12-03; contract defined, offer dormant until the `overlays` feature, D16/D20). The renderer refuses a 5th level by degrading. This spec adds the **static** counterpart: `validate_envelope` computes the longest `openOverlay` chain through `contentId` subtrees and rejects > 4 (`OVERLAY_DEPTH_EXCEEDED`) and cycles (`OVERLAY_CYCLE`) for every origin. Deeper than 4 means in-page detail; the guide says so.
- **D8 — Closed vocabulary, tiered severity, strictness by call site (revised v0.3).** The vocabulary is closed, but the consequence differs by kind (decision 3 of round 1). *Interactions and reactions* — unknown, invalid, not yet available, wrongly targeted — are **hard** errors that go through the repair loop. *Cosmetic props* — unknown prop, out-of-enum literal, inverted thresholds, unknown `Text` extension — are **stripped with a warning** (`strip_unknown_props`), not raised. Strictness is selected **by call site** (§2 table), never by the `origin` default: deterministic emitters run in report mode, LLM call sites strip, tests raise. Bindings are never value-checked. Reason: after `max_attempts=3` the producer degrades the whole surface to plain text, so a hard error on a cosmetic mistake costs more than the mistake.
- **D9 — `Text` hints stay in `metadata.extensions`.** `Text` is an official Basic primitive with a closed schema (`text`, `variant`, `weight`); a top-level `tone` would not validate against the vendored catalog. The callout is `Text` + `metadata.extensions = {"parrot_role": "callout", "parrot_tone": "good|warn|bad|info|neutral"}` — the same `parrot_role` channel that `lower()` already uses. For LLM origin the validator allows on `Text` exactly `parrot_role="callout"`, `parrot_tone` and the existing, legitimate `parrot_optional`, and rejects any other `parrot_*` key (`UNKNOWN_EXTENSION`, soft). The catalog guide documents the first two, which makes the viz-core rule "do not set `metadata.extensions` render hints" explicitly not apply to them.
- **D10 — `Chart` visual props live in the Pydantic source; `interactions` does not; `drill` is in neither.** `centerText`, `endLabels`, `rank`, `thresholds`, `variant`, `limit` are added to `StructuredChartConfig` (parity by construction, FEAT-473 G2; the DataAgent chart mode then advertises them too). `interactions` is hand-added to the catalog schema only (same mechanism as `DataTable.style`), because reactions are meaningless outside an A2UI surface and must not leak into the library-agnostic structured-output contract. **`drill` is not added to `StructuredChartConfig` in this version** (round 2, N8): it belongs to the `drill` feature, whose spec adds the field and flips the flag together. A `Chart` carrying `drill` while the feature is off has an unknown prop: it is **stripped with a warning** at LLM call sites, logged in report mode, raised in tests, and the chart renders plain (no breadcrumb, no `drillInto`).
- **D11 — One threshold model on the wire.** `ToneThresholds = {goodAt: number, warnAt: number, direction: "higher"|"lower"}` (FEAT-1074 D5), one `$defs` entry shared by `KPICard.thresholds`, `Chart.thresholds` and the `threshold` cell format. Bounds must be ordered for the direction; the validator rejects inverted bounds (`INVALID_PROP_VALUE`) — the same rule the renderer's `parseThresholds` applies. Units are the author's: compared against the raw value as sent.
- **D12 — Version the catalog additively; keep the catalog id.** Id stays `https://parrot.dev/catalogs/v1` (changing it would break resolution for every existing surface). Add `PARROT_CATALOG_VERSION = "1.1.0"` (minor: additive). `catalog_definition.json` forbids extra top-level keys, so the version rides in its `title` as `"parrot-catalog@1.1.0"`; the committed artifact and the vendored copy are compared on it. Producers do **not** stamp surfaces with the version (nothing branches on it; an older renderer ignores unknown props).
- **D13 — Guide examples are the golden fixtures.** The canonical examples are Python dicts (`guide_examples.py`, no package-data risk) read by the prompt builder and the conformance tests; the JSON fixtures vendored to other repos are rendered from them and drift-tested. The example the agent sees cannot drift from what the validator accepts or what the renderer renders.
- **D14 — Inline surfaces are static (revised v0.3).** `interactions` makes no sense in a chat bubble. `component_model()` builds the inline structured-output model from `SCHEMA`, so the inline path takes a new keyword `component_model(component, catalog_id=None, *, exclude=())` (part of the cache key) and the inline emitter passes `exclude=("interactions",)`: the inline author never sees the prop, consistently with D10 (reactions never leak into non-surface outputs). `_FIXED_RULES` also forbids it, and `build_surface(..., allow_interactions=False)` rejects it (`INTERACTION_NOT_ALLOWED_INLINE`).
- **D15 — Overlay content is detached from the page tree.** The components an overlay shows (`openOverlay.contentId` and its subtree) are listed in `components` but are not in any `children`/`child` of the page; they are reachable only through the reaction. The producer's rule "every other component must be reachable from root via child/children" (`producer.py:229-230`) is amended to "… or through an `openOverlay` `contentId`". `validate_envelope` does not check reachability today (only dangling references), so no validator change is needed for this; the overlay chain walk (D7) is what keeps detached subtrees honest. The Basic `Modal{trigger,content}` stays available for a fixed modal with its own trigger; it cannot be opened from another widget's click, so it is not the interaction path.
- **D16 — Phase-gated vocabulary, evaluated lazily (revised v0.4).** The guide, schema, export artifact and validator offer only what the renderer ships (`ENABLED_FEATURES`; phase 1 = `cross-filter`: `setFilter`, `clear`, `Chart.pointClick`/`blankClick`, `DataTable.rowClick`, `KPICard.kpiClick`, `KPICard.aggregate`, `max_group_levels() == 2`). **The gate starts closed** (R3-4): `ENABLED_FEATURES` is initialised to the empty set and a separate, explicit task (Module 8) opens it with `{"cross-filter"}` only after navigator-svelte FEAT-1075 M1–M8 has merged. The constants are **functions and lazily applied** (`shipped_reactions()`, `max_group_levels()`, `offered_schema(component)`, `build_guide()`), never `Final` snapshots and never an import-time mutation of `SCHEMA`: `SCHEMA` keeps the full contract; filtering happens at export, validation and `component_model` time, and `catalog_header_instructions` calls `build_guide()` on every call, so a test that flips `ENABLED_FEATURES` sees schema, guide, validator and artifact change together. `select`, `selectTab`, `openOverlay`, `back`, `drillInto`, `Chart.drill`, `cellClick`, `Map.*`, 3–4-level `groupBy` are defined in the contract, tested with the flag on, and not offered. URL state is not in this version. Reason: an offered capability the renderer ignores teaches the agent to author dead widgets.
- **D17 — Single select.** `setFilter` `mode:"replace"` clears the column when the incoming value set equals the current one, so re-clicking a mark clears it; `toggle` is multi-select. No new reaction, no new mode (Juan, 3 Dec).
- **D18 — Strip gate and strip semantics (round 2, N4).** `strip_unknown_props` acts only on the four components this spec touches — `KPICard`, `InfoCard`, `DataTable`, `Chart` — because their `INSTRUCTIONS` are brought into step with `SCHEMA` here (`test_prose_names_each_prop_per_component`). Every other Parrot component (`Timeline`, `FilterBar`, `Map`, …) keeps today's behaviour; the gate widens to a component only when a test proves every backticked prop in its `INSTRUCTIONS` is in its `SCHEMA` (`test_instructions_props_are_in_schema`, parametrized per component, initially `xfail(strict)` for the others). Semantics, one rule per case, all emitting one warning `{code, component, path, prop, action}`: unknown prop → **dropped**; literal outside an `enum` → the prop is **dropped**; inverted thresholds → `thresholds` **dropped**; string over its D21 cap → **truncated** to the cap; `groupBy` longer than `max_group_levels()` → **truncated** to the first `max_group_levels()` entries; unknown `Text` `parrot_*` extension key → **dropped**. Bindings are never touched. Hard findings are never stripped.
- **D19 — KPIs and cross-filter (rewritten v0.4, D-A, D-B, D-E).** "Linked" means an `A2uiCanvas` linked session only: it is the one surface with a lane. `ReportSurface` (published, shared and exported reports) is baked and has no lane. (1) **Linked sessions.** KPIs and aggregates recompute because navigator-svelte **changes the lane** (FEAT-1075, its own module, a documented "Navigator delta" on the ported `linked/index.ts`): for every originating widget the lane keeps a frame variant filtered with the interaction filters **minus that origin**, honouring `excludeSelf` and `targets`, and each widget reads the variant that applies to it. FilterBar filters keep flowing exactly as today, byte for byte, with a regression test there. This spec only fixes the contract; it implements none of it. (2) **Report pages and static canvases.** A KPI recomputes from rows through `KPICard.aggregate` (D22), client-side, when interaction filters narrow those rows; `value` is the initial and fallback figure. (3) A KPI with a literal `value` and no `aggregate` does **not** narrow on a `ReportSurface`; `setFilter`'s description and the guide say so and promise nothing more.
- **D20 — Overlays are out of the report-builder offer.** `Page.overlays` and detached components belong to the master-detail phase; `openOverlay` is not offered to any consumer in phase 1.
- **D21 — Length caps live here.** Schema `maxLength`: `KPICard.sub` 80, `KPICard.tag` 24, `InfoCard.eyebrow` 48, `InfoCard.asOfLabel` 32, `Chart.centerText.caption` 32, `Chart.centerText.value` 16 (literal). They are enforced as soft findings (`INVALID_PROP_VALUE`, stripped) and the report-builder mirror reads them from the artifact instead of redefining them (RB round-1 answer). The numbers are this spec's choice (Q11).
- **D22 — `KPICard.aggregate`: KPIs computed from rows on report pages (round 2, D-B).** `aggregate = {source, column, fn}` with `source`: the id of a `DataTable`/`Chart` component on the same surface, or a data-model path (starting with `/`) that holds a row array; `column`: a string (a column of that row set); `fn`: `sum\|count\|avg\|min\|max\|countDistinct`. It is **phase-1 vocabulary**, offered with the `cross-filter` flag (the renderer ships it in FEAT-1075 M10), so while the gate is closed it is an unknown prop and is stripped. The renderer (navigator-svelte FEAT-1075) recomputes the figure from the rows of `source` that survive the interaction filters, on a `ReportSurface` and on a **static** canvas; on a linked `A2uiCanvas` it is **ignored**, because the lane's recompute wins there (R3-2); the authored `value` is the initial and fallback figure (no rows, unresolved source, non-numeric column). Report-builder emits it and passes it through (it is authorable on KPI components; materialize keeps the authored `aggregate` for bound KPIs). Validator: both findings are **hard**, unlike cosmetic props, because a wrong aggregate silently shows a wrong number (`AGGREGATE_SOURCE_DANGLING`: a component-id source that is absent from the page or is not a `DataTable`/`Chart`; a path source is checked against `dataModel` when the envelope carries one and reported, not raised, otherwise; `AGGREGATE_INVALID`: not an object, a missing key, `fn` outside the enum, `column` not a string). Example E5.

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
| `catalog/__init__.py:validate_envelope` | extends | keywords `props_mode`, `allow_interactions`, `known_ids`; delegates to `_conformance.validate_components` after the existing gates |
| `catalog/__init__.py:_child_ids` | reuses | wrapped by `component_refs` (adds `Tabs.tabs[].child`, `Modal.content`) |
| `builders.py:build_surface` (:83, origin default :90) | extends | keywords `props_mode` (default report), `allow_interactions`; `origin` default unchanged |
| `baking.py:_bake_component` (:194) | extends | drop `interactions` before resolving (M7); fixes the raw-envelope lanes (`echarts.py:141`, `folium_map.py:297`, `pdf.py:166`), defence in depth for the lowered ones |
| `component_model` (`catalog/_model.py`) | extends | `exclude=()` keyword (inline path hides `interactions`) |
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
| 1 (opened by Module 8, not by the first merge) | `cross-filter` | `setFilter`, `clear`; events `Chart.pointClick`, `Chart.blankClick`, `DataTable.rowClick`, `KPICard.kpiClick`; `KPICard.aggregate` (D22); `max_group_levels() == 2` | navigator-svelte FEAT-1075 (M1–M8 renderer, M10 `aggregate`) |
| later | `selection` | `select` (+ a reader: master/detail) | master-detail spec |
| later | `tabs` | `selectTab` | URL/tabs spec |
| later | `overlays` | `openOverlay`, `back`, `Map.featureClick`, `DataTable.cellClick` | master-detail/overlays spec |
| later | `drill` | `drillInto`, `back`, `Chart.drill` prop | chart-drill spec |
| later | `nested-grouping` | `max_group_levels() == 4` | nested-grouping spec |

A deferred reaction or prop is **defined** (its `FunctionDefinition`, arg schema and fixtures exist and are tested with the flag enabled) but is **not offered**: absent from the exported artifact and the guide, and rejected by the validator with `REACTION_NOT_YET_AVAILABLE` (a hard error that goes through the repair loop and names the available reactions). URL state is **not in this version**. Enabling a phase is a one-line change to `ENABLED_FEATURES` plus the re-vendor; because nothing is snapshotted, a test flips the same variable and sees schema, guide, validator and artifact change together.

**The `interactions` prop.** `object`, `additionalProperties: false`, keys = the events the component can emit *in the enabled phase*; each value is an `Action` or an array of 1–3 `Action`s (D5):

```json
{"interactions": {"pointClick": {"functionCall": {"call": "setFilter",
    "args": {"column": "state", "values": [{"path": "/$event/category"}]}}}}}
```

`functionCall.call` MUST be an enabled reaction. `functionCall.catalogId`, when present, MUST equal `DEFAULT_CATALOG_ID`. `Action.event` is rejected for LLM origin (D2). `interactions` on a component that emits nothing (`InfoCard`, `Text`, `Timeline`, `FilterBar`, `Map` in phase 1, …) is a hard error (`INTERACTION_NOT_ALLOWED_ON_COMPONENT`). Component ids named in args are checked for existence **and type**: `targets` must name `Chart`/`DataTable`/`KPICard`/`Map` components, `widget` a `Chart`, `tabs` a `Tabs`, `contentId` any component (`INTERACTION_TARGET_DANGLING` / `INTERACTION_TARGET_TYPE`). For a partial `UpdateComponents` the validator accepts an optional `known_ids` (the surface's existing ids, supplied by the caller); without it, ids absent from the update are reported, not raised.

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
- `DataTable.rowClick` is emitted by the flat grid and by `variant:"formatted"`; by `variant:"grouped"` it carries **leaf rows only**; `variant:"pivot"` emits nothing (rowClick rejected). Group headers and subtotal rows never emit. **A server-paged or capped table emits nothing** (`truncated: true` or `totalRows` present): filtering a partial row set would mislead, so `rowClick` is rejected with `EVENT_NOT_EMITTED_BY_VARIANT`.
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
| `AGGREGATE_SOURCE_DANGLING` | hard | `KPICard.aggregate.source` names a component id that is absent from the page or is not a `DataTable`/`Chart` (a `/path` source is checked against `dataModel` when present) |
| `AGGREGATE_INVALID` | hard | `aggregate` is not an object, lacks `source`/`column`/`fn`, `fn` outside the enum, or `column` is not a string |

**First-shot rate.** `scripts/a2ui/measure_first_shot.py` (opt-in, manual, never in the Validation Contract) runs the real producer over a fixed prompt list (the three shipped canonical intents (E1, E3, E5) × 5 phrasings) and reports, per run, the share of surfaces valid on attempt 1, attempt ≤ 3, degraded, and stripped-props counts. The numbers are recorded in the task's Completion Note; if attempt-1 validity of interaction surfaces is below 70 %, the guide is revised before the phase is enabled (threshold chosen by this spec; Q10).

The existing `ACTION_NOT_ALLOWED_FOR_LLM` gate (a component's top-level `action`) is untouched: `interactions` is a different property.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: interaction vocabulary, phase functions, reaction functions | R7 | `register_function` — verified: `catalog/__init__.py:268`; `FunctionDefinition` — `base.py:274`; `Action`/`FunctionCall` — `models.py:250,174`; function export wrapper — `export.py:172-190`. Does NOT Exist: any `setFilter`/`openOverlay` definition (`grep -rn "setFilter\|openOverlay" packages/ai-parrot/src` → empty) | G1, G3 | 1 module + shared export helper | ~260 |
| M2: System A props on components | R6 | `KPICARD_SCHEMA`/`INFOCARD_SCHEMA` — `kpicard.py:15`, `infocard.py:18`; `DATATABLE_SCHEMA["properties"]["style"]` — `datatable.py:37`; `StructuredChartConfig` — `models/outputs.py:337`; `derive_schema` | G1, G2 | edits at existing sites + `lower()` additions | ~220 |
| M3: conformance validator + strip + call sites | R7 | `validate_envelope` — `catalog/__init__.py:763`; `_child_ids` — `:491`; code pattern — `base.py:59-100`; `jsonschema` imported (`__init__.py:35`) | G5 | `_conformance.py`, 17 codes, call-site edits | ~340 |
| M4: agent guidance | R7 | `catalog_header_instructions` — `__init__.py:292`; `catalog_instructions` — `:315`; `build_component_prompt`/`_FIXED_RULES` — `inline/prompt.py:43`; `component_model` — `_model.py` | G1, G4 | `guide.py`, `guide_examples.py` (dicts), `INSTRUCTIONS` edits, `component_model(exclude=…)` | ~170 + prose |
| M5: version lock, export artifact, re-vendor script | R6 | `write_catalog_definition` — `export.py:299`; drift-test pattern — `tests/outputs/a2ui/catalog/test_spec_vendored.py` | G6 | version const + lock, CLI, `revendor.py` | ~160 |
| M6: tests, goldens, docs page | R7 | `conformance/test_all_emitters.py`, `test_producer.py`, `test_catalog_parity.py`, `golden/*_lowered.json` | G2, G4–G6 | test files + fixtures + wiki page | ~600 tests |
| M7: static lanes (baking) | R6 | `_bake_component` — `baking.py:194` (dumps whole component then `_resolve_value`, which raises `BakeError` on an unresolvable pointer) | G2 | strip `interactions` before resolving | ~15 |
| M8: open the gate (separate task) | R6 | `ENABLED_FEATURES` (M1); `revendor.py` (M5) | G6 | one constant, regenerated artifact + lock, re-vendor | ~10 |

Totals: 8 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 4 · deferred 8 · est. new LOC ~1,180.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | arg schemas, phase table, matrix in §2 | — |
| M2 | yes | prop tables in §2; `lower()` rule | — |
| M3 | no | codes/severities fixed in §2; the call-site edits and the `Tabs`/`Modal` walk touch shared code | Q5 (report-mode default flip) |
| M4 | no | wording is the product; examples fixed | needs a live-model spot check (`measure_first_shot.py`) |
| M5 | yes | lock file shape, merge markers, `--target` layout table | — |
| M6 | yes | fixture list and expected codes in §4 | — |
| M7 | yes | one-line contract in M7 | — |

### Module 1: Interaction vocabulary, phase functions and reaction functions
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (new); `…/catalog/parrot/__init__.py` (import for registration); `…/catalog/export.py` (shared function-document helper)
- **Responsibility**: own `INTERACTIONS_SCHEMA`, per-component event schemas, the seven `FunctionDefinition`s, `EVENT_REACTIONS`, the phase **functions** (D16: `shipped_reactions()`, `max_group_levels()`, `offered_schema()`; nothing is a `Final` snapshot and nothing mutates a `SCHEMA` at import), `ToneThresholds` `$defs` and the length caps (D21). Registers **all seven** functions (the contract). `export_catalog_definition` includes only enabled ones. The function document uses the same `FunctionCallValidationSchema` wrapper as `export_functions()` (`export.py:172-190`: `{type:object, properties:{call:{const}, args}, required:[call], additionalProperties:false, returnType, allowedCallers, requiresUserActivation}`), extracted into one helper `function_document(name, args_schema, return_type, requires_user_activation)` used by both paths — the current catalog-function loop emits a bare `args_schema` merge and must stop doing so.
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
  def function_document(name: str, args_schema: dict[str, Any], *, return_type: str, requires_user_activation: bool) -> dict[str, Any]: ...
  ```
  Each `FunctionDefinition`: `allowed_callers="rendererOnly"`, `requires_user_activation=True`, `return_type="void"`.

### Module 2: System A props on the components
- **Path**: `…/catalog/parrot/kpicard.py`, `infocard.py`, `datatable.py`, `chart.py`; `packages/ai-parrot/src/parrot/models/outputs.py` (`StructuredChartConfig`)
- **Responsibility**: add the props of §2 to each `SCHEMA` (hand-written directly; `Chart` through the Pydantic model, `interactions` hand-added, D10), with agent-facing descriptions and the D21 length caps; `KPICard.aggregate` (D22) is hand-written in `KPICARD_SCHEMA`. `SCHEMA` holds the **full contract** (`groupBy.maxItems = 4`, `interactions` for every event); the offered view is computed **lazily** by `offered_schema(component, SCHEMA)` at export, validation and `component_model` time (phase-1 events only, `groupBy.maxItems = max_group_levels()`, so `Map` has no `interactions` in phase 1). `Chart.drill` is **not** added to `StructuredChartConfig` (D10); with the feature off it is an unknown prop on a `Chart`. The deferred E4 fixture is validated with the `enable_all_features` fixture, which also adds a test-only `drill` property to the `Chart` schema, because the real field lands with the drill spec. `lower()` rule: static lanes keep content — `KPICard.sub` and `InfoCard.eyebrow`/`asOf` become `Text` children with `parrot_role` `sub`/`eyebrow`/`asof`; `KPICard.tone` rides as `parrot_tone`; `aggregate`, `interactions` and everything else are ignored by `lower()` (the baked `value` is what a static lane shows). `lower()` rule: static lanes keep content — `KPICard.sub` and `InfoCard.eyebrow`/`asOf` become `Text` children with `parrot_role` `sub`/`eyebrow`/`asof`; `KPICard.tone` rides as `parrot_tone`; everything else is ignored by `lower()`.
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
- **Responsibility**: implement §2 validation. Public pure functions, usable without an envelope (report-builder, RB Q8): `validate_components(components, *, known_ids=None, props_mode="report", allow_interactions=True) -> list[issue]` and `strip_unknown_props(components) -> tuple[list[Component | dict], list[warning]]` (accepts `Component`s or component dicts, so the inline emitter can strip at dict level; acts only on `KPICard`, `InfoCard`, `DataTable`, `Chart`, D18). `validate_envelope` gains `props_mode: Literal["report","raise"] = "report"`, `allow_interactions: bool = True`, `known_ids: frozenset[str] | None = None` and delegates. `build_surface` gains `props_mode` (default `"report"`) and `allow_interactions`. `producer.generate_envelope` calls `strip_unknown_props` between `producer.py:250` and `:255` and returns warnings; the inline emitter strips the dict it already holds (`emitter.py:218`) and validates with `allow_interactions=False`. The call-site table of §2 lists every other site; none of them is edited (default report mode). `component_refs(component)` returns `_child_ids(component)` **plus** `Tabs.tabs[].child` and `Modal.content`; the overlay chain walk and any descendant search use it (never `_child_ids` alone). Messages: `UNKNOWN_PROP` ends `Allowed props: <sorted list>` and `Did you mean '<x>'?` when `difflib.get_close_matches` finds one; `UNKNOWN_REACTION`/`REACTION_NOT_YET_AVAILABLE` list the available reactions.
- **Depends on**: Modules 1, 2.
- **Interface Skeleton**:
  ```python
  # catalog/_conformance.py  (new)
  COMMON_PROPS: Final[frozenset[str]]   # fields of models.Component (models.py:400): id, component, catalogId, child, children, weight, accessibility, checks, action, metadata
  def component_refs(component: Component) -> list[str]: ...
  def validate_components(components: Sequence[Component], *, known_ids: frozenset[str] | None = None,
                          props_mode: Literal["report", "raise"] = "report", allow_interactions: bool = True) -> list[dict[str, Any]]: ...
  STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})   # D18 gate
  def strip_unknown_props(components: Sequence[Component | dict[str, Any]]) -> tuple[list[Component | dict[str, Any]], list[dict[str, Any]]]: ...
  def overlay_chain_issues(components: Sequence[Component]) -> list[dict[str, Any]]: ...
  # catalog/__init__.py validate_envelope (:763): + props_mode, allow_interactions, known_ids   (all keyword, defaults preserve today's behavior)
  # builders.py build_surface (:83): + props_mode, allow_interactions  (origin default stays ProducerOrigin.LLM, :90)
  # producer.py ProducerResult: + warnings: list[dict[str, Any]] = []
  ```
  Issue shape is the existing `{"code","message","path"}` plus `"severity": "hard"|"soft"` for the new codes.

### Module 4: Agent guidance
- **Path**: `…/catalog/parrot/guide.py` (new); `…/catalog/parrot/guide_examples.py` (new, examples as Python dicts); `…/catalog/__init__.py:catalog_header_instructions`; `…/catalog/_model.py:component_model`; `producer.py`; `inline/prompt.py`; the `*_INSTRUCTIONS` of the four components
- **Responsibility**: `build_guide()` composes the guide **from the phase functions on every call** (reaction list from `shipped_reactions()`, events, `max_group_levels()`, examples with `requires ⊆ ENABLED_FEATURES`); `catalog_header_instructions` returns `build_guide()` for `DEFAULT_CATALOG_ID` each time it is called — no `PARROT_CATALOG_GUIDE` constant exists (D16). Examples are Python dicts, each a **full `createSurface` document** with a small `dataModel` (no package-data, no wheel risk); `scripts/a2ui/revendor.py` renders them to JSON fixtures and a drift test checks the committed JSON equals the rendered dicts. `component_model(component, catalog_id=None, *, exclude=())` gains `exclude`, part of the cache key; the inline path passes `exclude=("interactions",)` so the inline author never sees it (D14); `_FIXED_RULES` also says "Never emit `interactions`". The producer's reachability rule gains "… or through an `openOverlay` contentId" only when `overlays` is enabled (D15).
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
- **Path**: `…/catalog/base.py` (`PARROT_CATALOG_VERSION`); `…/catalog/export.py`; `…/catalog/parrot/spec/parrot_catalog.json` and `…/catalog/parrot/spec/version.lock` (new, generated); `scripts/a2ui/revendor.py` (new)
- **Responsibility**: `export_catalog_definition` sets `title = f"parrot-catalog@{PARROT_CATALOG_VERSION}"` and exports **only enabled** reactions/props. `version.lock` = `{"version": "1.1.0", "schema_sha256": "<sha256 of the artifact with the title removed>"}`; a test fails when the schema hash changes without a lock (and version) update — the version-bump test. `scripts/a2ui/revendor.py --target {svelte,report-builder} --path <checkout> [--subdir <dir>]` copies the artifact, the fixtures and the refreshed lowered goldens; it **merges** its generated block into an existing `SOURCE.md` between `<!-- BEGIN ai-parrot parrot-catalog -->` / `<!-- END … -->` markers (appending the block when absent), never rewriting the rest. Layout per target is a table in the script (svelte: `src/lib/components/agents/canvas/a2ui/{schema,__fixtures__/agent-output}`; report-builder: the directory FEAT-034 names, passed via `--subdir`). It never runs git in the target. `valid/cross_filter.json` (E1, the shared cross-filter golden) is also written as `interactions-agent-authored.json` for `--target svelte` — **the same document, byte-identical**, so FEAT-1075's golden and this spec's example cannot diverge (`test_revendor_shared_golden`). Fixtures: `expected.json` carries, per file, `{"codes":[…]}` for invalid ones and `{"requires":[feature…], "degrades": {"<phase>": N}}` for valid ones, so a renderer asserts the per-phase degrade count (0 for every fixture whose `requires` ⊆ the renderer's enabled features).
- **Depends on**: Modules 1–4.
- **Interface Skeleton**:
  ```python
  # catalog/base.py: PARROT_CATALOG_VERSION: Final[str] = "1.1.0"
  # catalog/export.py: def main(argv: Sequence[str] | None = None) -> int   # --write PATH [--check]
  ```

### Module 6: Tests, goldens, docs
- **Path**: §4; `packages/ai-parrot/tests/outputs/a2ui/…`; `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/`; `wiki/outputs/a2ui-system-a-and-interactions.md` (new)
- **Responsibility**: the §4 matrix; regenerate `golden/{kpicard,infocard}_lowered.json`; update `test_validation_v1.py:276`; the wiki page documents the vocabulary, phases, the guide, severities and the re-vendor procedure.
- **Depends on**: Modules 1–5, 7.

### Module 7: Static lanes (baking)
- **Path**: `…/baking.py`
- **Responsibility**: `_bake_component` (`baking.py:194`) currently dumps the whole component and resolves every `{"path"}`/`{"call"}`; `/$event/…` and `/$overlay/…` are unresolvable and raise `BakeError`. Remove `interactions` from the dumped dict **before** `_resolve_value`, so no reaction is baked and no scope is resolved. Three lanes bake the **raw** envelope and crash without this: ECharts (`echarts.py:141`), folium (`folium_map.py:297`) and PDF (`pdf.py:166`). The Adaptive Cards (`adaptive_cards.py:265`), interactive HTML (`interactive_html.py:939`) and SSR HTML lanes bake the **lowered** envelope and are protected twice (`lower()` drops what it does not read; this strip). **Interactions are inert and stripped in every static lane**; `KPICard.aggregate` is left in place (it is data, not a reaction) and the static lanes use the baked `value`.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # baking.py (modifies _bake_component, after `dumped = component.model_dump(...)`)
  dumped.pop("interactions", None)   # static lanes are inert; /$event and /$overlay scopes never resolve
  ```

### Module 8: Open the phase-1 gate (separate, explicit task — R3-4)
- **Path**: `…/catalog/parrot/_interactions.py` (`ENABLED_FEATURES`); regenerated `…/catalog/parrot/spec/parrot_catalog.json` and `version.lock`; re-vendored fixtures
- **Responsibility**: set `ENABLED_FEATURES = frozenset({"cross-filter"})`, regenerate the artifact and lock, flip `test_gate_starts_closed` to assert the open state, run `revendor.py --target svelte` and `--target report-builder`. **Precondition**: navigator-svelte FEAT-1075 M1–M8 (and M10 for `aggregate`) has merged to its `dev`. It is its own task so that merging Modules 1–7 never offers the agent a capability the renderer does not have.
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
4. **Canonical examples shipped now**, from Carlos's patterns (full `createSurface` documents with a small `dataModel`, loaded from `guide_examples.py`; the guide prints them compact):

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

**E5 — KPI that recomputes from rows under a cross-filter** (`kpi_aggregate`; D-B; Carlos's KPI strip over a ledger). `value` is the initial/fallback figure, `aggregate` says how to recompute it from the rows of `accounts` when interaction filters narrow them (on a report page or static canvas; a linked canvas ignores `aggregate` and recomputes through its lane):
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
E4 — in-chart drill with breadcrumb (`chart_drill`, `requires: ["drill"]`; category › month › item). `drill` is not in `StructuredChartConfig` in this version (D10): with the feature off a Chart carrying `drill` has an unknown prop, so it is **stripped with a warning** (LLM call sites) or logged (deterministic) and the chart renders plain; the drill spec adds the field and flips the flag together:
```json
[
 {"id":"root","component":"Chart","type":"bar","x":"category","y":["spend"],
  "drill":{"levels":["category","month","item"],"breadcrumb":true},
  "data":{"path":"/spend"}}
]
```
E3b — the same grouped table with `groupBy:["region","state","city"]` (`requires: ["nested-grouping"]`). With `drill` and no `pointClick`, the renderer applies `drillInto(value=/$event/category)` implicitly (Q6).

### Re-vendoring (navigator-svelte and report-builder)

Order: (1) this spec's code merges and the artifact + `version.lock` are regenerated; (2) `python scripts/a2ui/revendor.py --target svelte --path <checkout>` (and `--target report-builder --path <rb> --subdir <FEAT-034 dir>`) writes the artifact, fixtures and goldens and merges the `SOURCE.md` block; (3) the target commits them in its own PR; (4) the renderer's `schema-conformance.test.ts` (extended by a FEAT-1075 task, R3-6) parses the artifact, asserts its `title` equals the version in `SOURCE.md`, renders every valid fixture whose `requires ⊆ enabled` with the `degrades` count from `expected.json`, and asserts the invalid set did not shrink. Drift: ai-parrot's `test_export_artifact.py` (artifact fresh, `version.lock` consistent, JSON fixtures equal the dicts); the target's test checks `SOURCE.md` hashes.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_interactions.py::test_all_seven_registered_only_enabled_exported` | M1 | `list_functions()` has the seven under `DEFAULT_CATALOG_ID`; `export_catalog_definition()["functions"]` is **empty by default (gate closed)**, has exactly `setFilter`, `clear` under the `phase1` fixture; with `ENABLED_FEATURES` rebound to all features it has seven (and back again in the same process: nothing was snapshotted) |
| `test_interactions.py::test_function_document_wrapper_shared` | M1 | reaction entries and `export_functions()` entries are produced by the same `function_document` helper; the exported catalog validates against `catalog_definition.json#/$defs/FunctionDefinition` |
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
| `test_conformance_props.py::test_deterministic_emitters_may_use_parrot_role` | M3 | report mode accepts `parrot_role` values the allow-list refuses for LLM authoring |
| `test_conformance_interactions.py::test_unknown_and_unavailable_reaction` | M3 | `setFiltr` → `UNKNOWN_REACTION`; `openOverlay` → `REACTION_NOT_YET_AVAILABLE` listing `setFilter, clear`; both hard through `validate_envelope` regardless of `origin` |
| `test_conformance_interactions.py::test_event_action_reserved` | M3 | `Action.event` → `INTERACTION_EVENT_RESERVED` (LLM) |
| `test_conformance_interactions.py::test_interactions_on_non_emitter` | M3 | `InfoCard`, `Text`, `Map` (phase 1) with `interactions` → `INTERACTION_NOT_ALLOWED_ON_COMPONENT` |
| `test_conformance_interactions.py::test_chart_types_and_variants` | M3 | `pointClick` accepted on the seven types, also with `stacked`, `splitSeries`, `seriesTypes` and `layout:"half"`; rejected (`EVENT_NOT_EMITTED_BY_VARIANT`) on `gauge`, `funnel`, `treemap`, `radar`, `variant:"half"|"split"|"ranked"`, and on a bound `type`; `rowClick` rejected on `variant:"pivot"` and on a table with `truncated: true` or `totalRows` |
| `test_conformance_interactions.py::test_event_payload_notes` | M1/M3 | the documented `/$event` payload keys per event (`rowKey`, `index` = source index, scatter `category`, `kpiClick.period` null) are the keys the schema description names; `/$event/<key>` bindings outside them are not rejected (bindings are never value-checked) but the guide's examples use only documented keys |
| `test_conformance_aggregate.py::test_aggregate_validation` | M3 | (`phase1` fixture; with the gate closed `aggregate` is an unknown, stripped prop) `{source:"accounts", column:"headcount", fn:"sum"}` passes; source naming a missing id or a `Text` → hard `AGGREGATE_SOURCE_DANGLING`; `fn:"median"`, missing `column`, non-string `column`, non-object → hard `AGGREGATE_INVALID`; a `/path` source passes (checked against `dataModel` when present); all six `fn` values pass |
| `test_conformance_aggregate.py::test_aggregate_static_surfaces` | M2/M7 | a KPI with `aggregate` lowers with its baked `value` only (no `aggregate` in the lowered tree) and bakes without error; `aggregate` survives `bake_envelope` as data |
| `test_conformance_interactions.py::test_target_existence_and_type` | M3 | `targets` naming a `Text`, `widget` naming a `DataTable` → `INTERACTION_TARGET_TYPE`; missing ids → `INTERACTION_TARGET_DANGLING`; partial `UpdateComponents` with and without `known_ids` |
| `test_conformance_interactions.py::test_batch_limit` | M3 | 3 actions pass, 4 rejected |
| `test_conformance_interactions.py::test_overlay_chain_follows_tabs_and_modal` | M3 | flags on: a chain that passes through `Tabs.tabs[].child` and `Modal.content` is walked; depth 5 → `OVERLAY_DEPTH_EXCEEDED`; cycle → `OVERLAY_CYCLE` |
| `test_conformance_callsites.py::test_producer_strips_cosmetic_returns_warnings` | M3 | stub client emits a surface with an unknown cosmetic prop → accepted on attempt 1, `ProducerResult.warnings` non-empty |
| `test_conformance_callsites.py::test_deterministic_callsites_use_report_mode` | M3 | `build_surface` default is `report`; `infographic_recipes/runner.py`, `infographic_toolkit.py` (`:1077`, `:1421`) and `metrics/shapes.py` do not raise on an undescribed prop (parametrized with the real call paths) |
| `test_guide.py::test_guide_budget` | M4 | `len(build_guide()) <= GUIDE_MAX_CHARS`, also with every flag enabled |
| `test_guide.py::test_guide_built_from_phase_functions` | M4 | closed gate: no reaction named; `phase1` fixture: `build_guide()` names `setFilter`/`clear` and no other reaction, no `drill`, `groupBy` limit 2, `aggregate` with E5; rebinding `ENABLED_FEATURES` to all flags: `catalog_header_instructions(DEFAULT_CATALOG_ID)` (called again, no cache) names all seven and limit 4 |
| `test_guide.py::test_prose_names_each_prop_per_component` | M4 | for each component, the set of **backticked tokens** in its `INSTRUCTIONS` (plus the guide section for that component) contains every new offered prop of that component (a token naming the prop elsewhere does not count; legacy props are exempted by an explicit shrinking allow-list) |
| `test_guide.py::test_examples_validate_and_fixtures_match` | M4 | every `EXAMPLES[name]["surface"]` is a full `createSurface` document with a `dataModel`; those with `requires ⊆ ENABLED_FEATURES` (E1, E3, E5 under the `phase1` fixture) validate through `validate_envelope` (`props_mode="raise"`, LLM origin); with all flags on all six (E1–E5, E3b) validate; the committed JSON fixtures equal the dicts |
| `test_guide.py::test_header_wired_and_existing_assertion_updated` | M4 | `catalog_header_instructions(DEFAULT_CATALOG_ID)` is the guide; `BASIC_CATALOG_ID` and viz-core behaviour unchanged (replaces the `is None` assertion at `test_validation_v1.py:276`) |
| `test_guide.py::test_inline_path_hides_interactions` | M4 | `component_model("KPICard", exclude=("interactions",))` has no `interactions` field, the unfiltered model does; `build_component_prompt("KPICard")` forbids it; `build_surface(..., allow_interactions=False)` → `INTERACTION_NOT_ALLOWED_INLINE` |
| `test_export_artifact.py::test_committed_artifact_is_fresh` | M5 | `export --check` equals the committed artifact; validates against `catalog_definition.json`; `title` carries the version |
| `test_export_artifact.py::test_version_bump_tied_to_schema_hash` | M5 | `version.lock.schema_sha256` equals the artifact hash (title excluded) and `version` equals `PARROT_CATALOG_VERSION`; a mutated schema without a lock update fails |
| `test_export_artifact.py::test_revendor_shared_golden` | M5 | `--target svelte` writes `valid/cross_filter.json` and `interactions-agent-authored.json`; the two files are byte-identical and equal the E1 surface |
| `test_export_artifact.py::test_revendor_merges_source_md` | M5 | into a tmp tree with an existing `SOURCE.md`: the original text survives byte-for-byte outside the markers, the block is inserted once and replaced (not duplicated) on re-run; `--target report-builder --subdir` honoured; `expected.json` has `requires`/`degrades` for valid and `codes` for invalid fixtures |
| `test_baking_interactions.py::test_bake_drops_interactions` | M7 | `bake_envelope` on E1 returns components without `interactions` and does not raise on `/$event/category`; without the strip the same call raises `BakeError` (guards the premise) |
| `test_baking_interactions.py::test_raw_and_lowered_lanes` | M7 | E1 through the three raw-envelope renderers (ECharts `echarts.py:141`, folium `folium_map.py:297`, PDF `pdf.py:166`) and the lowered ones (Adaptive Cards, interactive HTML, SSR HTML) completes without `BakeError`; the lanes that take the raw envelope are asserted by calling the renderer, not by reading the source |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py::test_echarts_bakes_e1_surface` | the E1 surface (horizontalBar chart with `interactions` bound to `/$event`) through `EChartsRenderer.render`: produces the option JSON, no `BakeError`; the E5 surface (KPI with `aggregate`) through the same renderer; same envelopes through SSR HTML and Adaptive Cards smoke renders |
| `conformance/test_agent_output_golden.py::test_valid_fixtures` | under the `phase1` fixture every `valid/*.json` with `requires ⊆ ENABLED_FEATURES` (E1, E3, E5, `system_a_page`) validates strictly and passes the vendored `agent_to_renderer.json` after `lower()`/serialize; with flags on, E2/E4/E3b too |
| `conformance/test_agent_output_golden.py::test_invalid_fixtures` | each `invalid/*.json` fails with exactly the code in `expected.json` (`kpi_unknown_prop` is a soft code and asserted via `props_mode="raise"`; `unknown_reaction`, `reaction_not_yet_available`, `setfilter_bad_args`, `event_action`, `interactions_on_infocard`, `pointclick_on_gauge`, `rowclick_on_pivot`, `target_type`, `aggregate_source_dangling`, `aggregate_invalid`, `overlay_depth_5` (flags on), `drill_down`) |
| `conformance/test_all_emitters.py` (extend) | every deterministic emitter and recipe through `validate_envelope(props_mode="raise")`: each `UNKNOWN_PROP` is a gap to close in M2 (the §2 table only); anything beyond is a Completion-Note escalation |
| `test_producer.py::test_repair_loop_teaches_hard_errors` | stub client first returns `drillDown`/`openOverlay`; the second prompt contains `UNKNOWN_REACTION`/`REACTION_NOT_YET_AVAILABLE`, the component id and the available reactions; the second response is accepted in 2 attempts |
| `test_producer.py::test_degrades_to_plain_text_after_budget` | three hard-invalid responses → `degraded=True`, `text` set (documents the cost of hard errors, M4 of the review) |

Opt-in, outside the contract: `scripts/a2ui/measure_first_shot.py` (first-shot rate over the real producer; numbers go in the Completion Note).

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
None — no deterministic E2E gate surface (the frontmatter declares `docs.policy: required` and no `e2e` key).

---

## 5. Acceptance Criteria

- [ ] AC1. Every phase-1 System A prop of §2 is in the component's `SCHEMA` and named, as a backticked token, in that component's `INSTRUCTIONS`/guide section; `Chart` ones via `StructuredChartConfig`; caps per D21.
- [ ] AC2. `interactions` is declared in the schema of `Chart`, `DataTable`, `KPICard` for the phase-1 events only; all seven reactions are **defined and registered**, but `export_catalog_definition()["functions"]`, the guide and the validator offer only `setFilter` and `clear`.
- [ ] AC3. `excludeSelf` defaults to true; `setFilter` `replace` clears on equal values (documented in the schema description); the overlay cap 4 and the dormant chain walk (through `child`/`children`, `Tabs.tabs[].child`, `Modal.content`) pass their flag-on tests.
- [ ] AC4. Hard errors (repair loop) for: unknown/unavailable reaction, bad args, disallowed event/reaction pair, `event` action, non-emitting component, chart type/variant that does not emit, a server-paged table's `rowClick`, wrong/dangling target, a dangling or invalid `KPICard.aggregate`; soft findings (stripped + warning, only on `KPICard`, `InfoCard`, `DataTable`, `Chart`, with the per-case strip action of D18) for unknown cosmetic prop, out-of-enum, inverted thresholds, caps, over-long `groupBy`, unknown `Text` extension.
- [ ] AC5. Strictness is selected by call site as tabled in §2; deterministic emitters stay in report mode; `build_surface` keeps `origin=LLM`.
- [ ] AC6. Baking drops `interactions`: the E1 surface bakes without `BakeError` through the three raw-envelope lanes (ECharts, folium, PDF) and through the lowered lanes (Adaptive Cards, interactive HTML, SSR HTML); `aggregate` survives baking as data.
- [ ] AC7. The reaction export uses the shared `function_document` wrapper and validates against `catalog_definition.json`; generic tool names collide loudly.
- [ ] AC8. The guide is built by `build_guide()` from the phase functions on every call, ≤ `GUIDE_MAX_CHARS`; shipped examples E1, E3, E5 (full `createSurface` documents) validate strictly; deferred fixtures E2, E4, E3b validate with the flags on; `max_group_levels() == 2` and a test flips it consistently in schema, guide, validator and artifact.
- [ ] AC9. A surface that omits every new prop validates and lowers byte-identically to before (only `kpicard`/`infocard` goldens regenerate, only where the new props appear).
- [ ] AC10. `parrot_catalog.json` + `version.lock` committed and fresh; the version-bump test ties `PARROT_CATALOG_VERSION` to the schema hash; `revendor.py --target svelte|report-builder` copies artifact, fixtures and goldens and **merges** `SOURCE.md`.
- [ ] AC11. The inline path hides `interactions` from its schema and rejects it.
- [ ] AC12. `test_validation_v1.py:276`, `test_producer.py` and `test_catalog.py` pass after the header change.
- [ ] AC13. `parrot sdd techwiki check` passes for `wiki/outputs/a2ui-system-a-and-interactions.md`.
- [ ] AC14. `KPICard.aggregate` is in the schema, the guide (example E5), the validator (`AGGREGATE_SOURCE_DANGLING`, `AGGREGATE_INVALID`) and the fixtures; E1 is shared byte-identically with navigator-svelte as `interactions-agent-authored.json`; `Chart.drill` is not in `StructuredChartConfig`.
- [ ] AC15. The gate starts closed: a fresh import offers no reaction, event, `interactions` or `aggregate`; Module 8 opens it with `{"cross-filter"}` only after FEAT-1075 M1–M8 has merged; `UNKNOWN_REACTION` names shipped reactions only.
- [ ] No breaking change to the public API (new keyword arguments default to today's behavior); no public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.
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
| `_conformance.py` | `validate_envelope` | called per component after the existing gates; issues appended to the same list | `__init__.py:763-` |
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
- ~~A `props_mode`/`allow_interactions`/`known_ids` keyword on `validate_envelope` or `build_surface`~~ — new.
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
| `scripts/a2ui/measure_first_shot.py` | CREATE (opt-in, manual) | — | — | — |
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
- **R1 — Strict props will surface real gaps (D8, AC9).** Existing emitters (infographic adapter, linked surfaces, the flex dashboard, report recipes) emit props the schemas never described (the renderer-read set is the visible tip). Mitigation: report-mode for non-LLM origin ships first; the strict sweep in `test_all_emitters.py` produces the gap list; each gap is fixed by describing the prop, never by weakening the validator. If the sweep finds a large unknown set, the task records it in a Completion Note and stops at the §2 table (escalate, do not improvise).
- **R2 — Nested grouping.** `max_group_levels() == 2` today (the renderer slices to 2: `rich-table.ts:113`); one function drives schema, guide, validator and the test that flips it. Raising it to 4 is the `nested-grouping` feature, enabled together with the renderer spec that ships it.
- **R3 — Prompt budget.** The guide is appended to every freeform A2UI producer call. `GUIDE_MAX_CHARS` bounds it; the three shipped examples (E1, E3, E5) are the bulk — trim whitespace, drop `title`s, never drop an example.
- **R4 — Prose/schema drift.** Mitigated by `test_prose_names_each_prop_per_component` (backticked tokens per component), `test_guide_built_from_phase_functions` and the phase functions being the only source of the reaction list.
- **R5 — Models ignore a long guide.** Hard errors cost the surface after `max_attempts=3` (plain-text fallback), hence tiered severity (D8). The first-shot rate is **measured** by `scripts/a2ui/measure_first_shot.py` and recorded in the Completion Note; below 70 % on interaction surfaces the guide is revised before the feature is enabled (Q10).
- **R6 — Golden churn.** Only `kpicard`/`infocard` lowered goldens change, only for inputs that use the new props; the byte-identical test guards the rest (AC9).
- **R7 — Cross-repo order.** The renderer reads every new prop defensively, but agents do not: phase gating (D16) is the mechanism — the artifact offers only what the renderer ships. **The gate starts closed (R3-4)**: `ENABLED_FEATURES` is empty at first merge, so nothing interactive is offered. Rollout keeps the order **renderer first**: FEAT-1074 restyles land before FEAT-1075 M4–M7; FEAT-1075 M1–M3 run in parallel with FEAT-1074; once FEAT-1075 M1–M8 has merged, Module 8 (a separate, explicit task) opens the gate with `{"cross-filter"}`, regenerates the artifact and `version.lock`, and re-vendors (svelte, then report-builder). Report-builder's mirror reads the gate from the vendored artifact (the exported `functions`/`interactions`/`aggregate`; the document schema allows no extra key) and follows the same rule: while the artifact offers nothing, its prompt offers nothing.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none new (`jsonschema`, `pydantic` already declared; `difflib` is stdlib) |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | enum/threshold value checks only for literal values; bindings are never evaluated | a binding that resolves to a bad value is the renderer's `degrade` | a server-side data-aware validator exists |
| M5 | version in `title` (the document schema forbids a version key) | string-parsed | the upstream `catalog_definition.json` adds a version field |
| M3 | overlay chain computed from `contentId` subtrees statically (through `component_refs`: `child`/`children`, `Tabs.tabs[].child`, `Modal.content`) | cannot see overlays opened by a data-driven `contentId` binding (a binding in `contentId` is rejected as `INVALID_REACTION_ARGS`: it must be a literal id) | dynamic overlay content is requested |

### Coordination with in-flight work (searched 2026-12-03)

- **This repo.** `git branch -r` + a diff of every remote branch against `origin/dev` over `catalog/`: **no open branch touches `catalog/`**; no open PR matches `a2ui`. Merged and relevant: FEAT-667 (KPICard `periods`, interactive card), FEAT-755 (inline routing, `INLINE_COMPONENTS`), FEAT-529 (viz-core catalog + `catalog_header_instructions`), FEAT-473 (derived schemas), FEAT-816 `a2ui-kpi-empty-snapshot-fixes` (approved; touches builders/linked, not `kpicard.py`) — rebase risk is limited to `kpicard.py`/`validate_envelope`, both stable. Specs to keep consistent: `a2ui-v1-structured-outputs` (FEAT-473, still `draft`: its "schema parity by construction" rule is the basis of D10), `inline-a2ui-component-routing` (D14), `infographic-a2ui-display-hints` (FEAT-623: its emitters are in the strict sweep). `sdd/proposals/a2ui-rich-visualizations.brainstorm.md` owns viz-core; this spec only adds the `DEFAULT_CATALOG_ID` branch to `catalog_header_instructions` and never edits viz-core text.
- **navigator-svelte** (read from `origin/dev` @ `9cbe85d07`; FEAT-1074 v0.5 and FEAT-1075 v0.5 per rounds 1–3): FEAT-1074 `a2ui-visual-system-a` (this spec = its B3) and FEAT-1075 `a2ui-interaction-foundation-cross-filter` (foundation + cross-filter = phase 1). Contract points owned **there**: the hero has no card frame (per-variant frame in `registry.ts`, FEAT-1074); `a2ui-compile.ts` lockstep (callout `metadata.extensions` copy, fixtures, parity hash) is a FEAT-1074 task shared with report-builder FEAT-034; **the lane change for linked sessions** (per-origin filtered frame variants, a new FEAT-1075 module and a documented Navigator delta on the ported `linked/index.ts`, with the FilterBar byte-for-byte regression test) and the renderer's `KPICard.aggregate` recompute (D19, D22); dimming lives in its own pure module (`chart-selection.ts`); the shared cross-filter golden `src/lib/components/agents/canvas/a2ui/__fixtures__/agent-output/interactions-agent-authored.json` is this spec's E1, a byte-identical vendored copy (R3-5); FEAT-1075 keeps its richer `wc-claims` fixture under another name (`__fixtures__/interactions-wc-claims.json`) and also renders the vendored E1 with zero degrades; the svelte side of the re-vendoring step (parse the artifact, `title == SOURCE.md` version, render the valid fixtures with their `degrades` counts, the invalid set did not shrink — extending `schema-conformance.test.ts`) is a task in FEAT-1075 (R3-6). Phase 1 fixes the wire for specs 0–1 only; the contract for the later features (`select`, `selectTab`, `openOverlay`, `drill`) is defined here, offered later, and `select` has no reader until master/detail ships.
- **navigator-report-builder (FEAT-034).** B1 preset, B2 authoring path, B4 `look` token. Answers recorded here: deterministic emitters use **report mode** and get the pure `validate_components` or the artifact; they may emit `parrot_role`/`parrot_tone`; `KPICard.aggregate` is authorable on KPI components and, for bound KPIs, materialize keeps the authored `aggregate` (D22); no `parrot_interactions` marker exists (D12/Q3); `openOverlay` is not offered (D20); the artifact is vendored with `revendor.py --target report-builder --subdir <dir>`; the length caps live in this spec (D21) and its mirror reads them from the artifact; only phase-1 reactions are offered to its prompt, and the phase-1 renderer ignores events it does not emit.

---

## 8. Open Questions

Recommendations are taken; Juan can overrule any.

- [x] Q1 — Where do `interactions` and reactions live? — *Decided 2026-12-03 (Juan)*: `interactions` a component prop in the catalog; reactions standard `functionCall`s; `event` reserved for the server lane.
- [x] Q1b — `excludeSelf` default and overlay cap. — *Decided 2026-12-03 (Juan)*: `excludeSelf: true`; cap 4.
- [x] D3 — No `crossFilter` shorthand. — *Decided by this spec*: one shape; fewer things to teach and test.
- [x] D8 (v0.3) — Tiered severity; strictness by call site. — *Decided by Juan, round 1 (3 Dec)*: unknown cosmetic prop stripped with a warning; unknown/invalid interaction is a hard error through the repair loop; deterministic emitters use report mode.
- [x] D16 — Phase-gated vocabulary. — *Decided by Juan, round 1*.
- [x] D17 — Single select. — *Decided by Juan, round 1*.
- [x] D19/D20 — KPI recompute on linked surfaces; overlays out of report-builder. — *Decided by Juan, round 1; D19 rewritten in round 2 (D-A, D-B, D-E)*.
- [x] D-A — Linked surfaces change the lane (per-origin filtered frame variants), owned by FEAT-1075. — *Decided by Juan, round 2 (3 Dec)*; this spec only states the contract (D19).
- [x] D-B / D22 — `KPICard.aggregate = {source, column, fn}` computes KPIs from rows on report pages; phase 1; renderer in FEAT-1075; report-builder emits and passes it through. — *Decided by Juan, round 2*. The hard severity of its two codes is this spec's choice (a wrong aggregate shows a wrong number silently).
- [x] D-C — `kpiClick.period` is `null` when the card has no period selector. — *Decided by Juan, round 2*.
- [x] D-D — `clear.scope` is `filters|all` in phase 1; the renderer tolerates `selection`/`drill` as no-ops. — *Decided by Juan, round 2*.
- [x] R3-1..R3-6 — `centerText` donut-only; `aggregate` ignored on linked canvases; `rowClick.index` = index in the widget's unfiltered source rows; the gate starts closed and Module 8 opens it; one shared golden; svelte conformance is a FEAT-1075 task. — *Decided by the main session within Juan's decisions, round 3*.
- [x] D-E — "Linked" means `A2uiCanvas` linked sessions only; `ReportSurface` has no lane. — *Decided by Juan, round 2*.
- [x] D18 — Strip gate: only `KPICard`, `InfoCard`, `DataTable`, `Chart`; per-case strip action. — *Decided by this spec* (round-2 N4: the gate widens when a test proves a component's `INSTRUCTIONS` props are all in its `SCHEMA`).
- [x] Q-RB — report-builder answers (Q1, Q3, Q7, Q8, Q9) and svelte answers (Q8, Q9: `clear` with an unsupported scope is a no-op, `kpiClick.period` documented, missing `targets` degrade at runtime). — *Decided by Juan, round 1*; see §7 Coordination and §2.
- [x] D9 — `Text` hints stay in `metadata.extensions`. — *Decided by this spec*: `Text` is an official primitive with a closed schema.
- [x] D10 — `Chart` visual props in `StructuredChartConfig`; `interactions` catalog-only. — *Decided by this spec*: parity by construction without leaking reactions into non-A2UI outputs.
- [x] D12 — Catalog id unchanged, version `1.1.0` in `title`. — *Decided by this spec*: additive change; the document schema has no version key.
- [x] D13 — Guide examples are the golden fixtures. — *Decided by this spec*.
- [x] Q2 — `groupBy` depth. — *Decided by Juan, round 1*: `max_group_levels() == 2` now (D16), 4 with `nested-grouping`.
- [x] Q3 — Stamp surfaces with a catalog-version or `parrot_interactions` marker? — *Decided by Juan, round 1*: no marker (RB Q9).
- [ ] Q4 — **`select` and the data model.** Deferred with the `selection` feature (D16): it has no reader until master/detail ships, and its binding path (recommended `/$selection/<scope>`) is that spec's decision. — *Owner: master-detail spec*
- [ ] Q5 — **Report-mode default for deterministic call sites.** Recommended: report until the strict sweep is green in CI; flipping any site to `raise` is a follow-up. — *Owner: Juan*
- [ ] Q6 — **Implicit `drillInto` for a chart with `drill` and no `pointClick`.** Defined, not offered until the `drill` feature (D16). Recommended: yes when it ships. — *Owner: Juan*
- [ ] Q7 — **`openOverlay.contentId` must be a literal id** so the depth/cycle check is static; dormant until `overlays` (D16/D20). Recommended: yes. — *Owner: Juan / Carlos*
- [ ] Q8 — **Lowered (static) rendition of `sub`/`eyebrow`/`asOf`.** Recommended: keep the text in HTML/PDF/Teams lanes (role-tagged `Text`) so scheduled email reports do not lose content. — *Owner: Juan*
- [ ] Q10 — **First-shot threshold.** Revise the guide before enabling a phase if attempt-1 validity of interaction surfaces is below 70 % (`measure_first_shot.py`). The number is this spec's choice. — *Owner: Juan*
- [ ] Q11 — **Length caps** (D21: 80/24/48/32/32/16) are this spec's choice; report-builder reads them from the artifact. — *Owner: Juan / Carlos*
- [ ] Q9 — **Renderer-read, undescribed props deferred** (`DataTable.variant:"map"`, `lat`, `lon`, `mode`, `colorBy`, `popup`, `height`, `maxVisibleRows`). Recommended: describe on demand. — *Owner: Juan*

---

## 9. Design Research

Skipped by design: the brief carried its own research (the §2 Findings, each with a path), and rounds 1–2 added only line-level checks of cited code. No `sdd/state/FEAT-950/` research artifact exists.

---

## Design Compliance

Checked against `CLAUDE.md` and `.claude/rules/codebase-conventions.md`.

- [x] Async-first / aiohttp: no I/O is added; every new function is pure. No `requests`/`httpx`/`starlette`/`langchain`/`print` anywhere in the plan.
- [x] Pydantic v2 for the `Chart` additions and `ProducerResult.warnings`; Google docstrings, strict type hints, 120 columns, `logger` not `print` (the strip warning goes through `logging`).
- [x] `AbstractClient` untouched; `clients/base.py` untouched.
- [x] Reuse first: `register_function`, `FunctionDefinition`, `export_functions`' wrapper, `_child_ids`, `derive_schema`, `jsonschema` (already a dependency), `difflib` (stdlib). Nothing new is added to `pyproject.toml`; **no package-data entry** (examples are dicts; the committed artifact is a repo file for tests and vendoring, not a runtime resource).
- [x] Workspace layout: all source under `packages/ai-parrot/src/parrot/outputs/a2ui/…`; the visualizations test under `packages/ai-parrot-visualizations/tests/`; scripts under `scripts/a2ui/`; no `parrot/` at the repo root.
- [x] Minimal diffs: only the files in §6 Edit Sites; no refactor outside scope (the `function_document` extraction is the single shared-helper change, required by AC7).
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
| 0.1 | 2026-12-03 | Claude (for Juan) | First draft from the brief; decisions D1–D14 and Q2–Q9 taken as recommended |
| 0.3 | 2026-12-03 | Claude (for Juan) | Review round 1: binding decisions 1–8 (single select, phase-gated vocabulary, tiered severity by call site, KPI/linked contract, overlays out of report-builder, hero frame, compile lockstep, order); baking blocker (M7); shared export wrapper and collision test; call-site list; package-data avoided (examples as dicts); `test_validation_v1.py:276`; `Tabs`/`Modal` walk; SOURCE.md merge, `--target`, per-phase fixtures, version lock; minors (Text-only extension allow-list, non-emitters, target types, `UpdateComponents`, one tone vocabulary, inline `exclude`, backticked-token prose test); Design Compliance, Decisions, Consequences, Documentation |
| 0.4 | 2026-12-03 | Claude (for Juan) | Review round 2: binding decisions D-A..D-E (lane change owned by FEAT-1075, `KPICard.aggregate` D22 with its guide example E5, validator codes and fixtures, `kpiClick.period` null, `clear.scope` `filters\|all`, "linked" = `A2uiCanvas` only); N2 phase state as functions evaluated lazily, no `Final` snapshots, `build_guide()` per call; N4 strip gated to four components with per-case semantics (D18); N5 complete call-site table and strip locations; N6 baking claim corrected (ECharts, folium, PDF bake raw); N8 collision test over all registered names, `drill` out of `StructuredChartConfig`, payload and click rules, no `rowClick` on server-paged tables, examples as full `createSurface` documents, shared golden `interactions-agent-authored.json`; N9 housekeeping (counterpart versions, one verification SHA, D18 filled, 17 codes, three shipped examples, R6 → AC9, D9 `parrot_optional`, §9) |
| 0.5 | 2026-12-03 | Claude (for Juan) | Review round 3 (final): R3-1 `centerText` donut-only; R3-2 `aggregate` ignored on linked canvases (D19, D22, E5, guide); R3-3 `rowClick.index` wording; R3-4 gate starts closed, `aggregate` gated with `cross-filter`, Module 8 opens it, `phase1` test fixture, `test_gate_starts_closed`, R7; R3-5 shared golden path and `wc-claims` rename; R3-6 svelte conformance task; counterparts FEAT-1074 v0.5 / FEAT-1075 v0.5; one verification SHA; `UNKNOWN_REACTION` lists shipped reactions only; guide notes the `default` preset hides the hero eyebrow |
