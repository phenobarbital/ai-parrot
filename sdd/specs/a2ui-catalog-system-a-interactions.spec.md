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
**Status**: draft
**Target version**: next ai-parrot release after approval (no number is promised here)
**Counterparts**: navigator-svelte FEAT-1074 `a2ui-visual-system-a` v0.2 (dependency **B3** is this spec); navigator-svelte `a2ui-interaction-model` brainstorm, Option B, decisions of 2026-12-03; navigator-report-builder B1/B2/B4 (separate specs, same sequence).

---

## 1. Motivation & Business Requirements

### Problem Statement

The 88 `html-content` dashboards that Carlos (reporting) built are being rebuilt as native A2UI surfaces. **The author of the new surfaces is an LLM agent**, the same way Carlos's Claude wrote the originals. The hard rule that drives this spec: *a component prop or reaction that the agent's A2UI schema/catalog does not describe does not exist in practice.*

Two renderer-side specs in navigator-svelte add vocabulary the agent cannot see today:

- **System A** (FEAT-1074): `sub`, `tone`, `thresholds`, `tag` on `KPICard`; `style:"ledger"` on `DataTable`; `variant:"hero"`, `eyebrow`, `asOf` on `InfoCard`; a `callout` role on `Text`; `centerText`, `endLabels`, `rank`, `thresholds`, `variant:"half"|"split"` on `Chart`.
- **Interactions** (brainstorm Option B): click events on Chart, DataTable, KPICard and Map, and a closed set of reaction functions (`setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `back`, `clear`) carried by an `interactions` prop.

Verified in this repo (details in §2 "Findings"):

1. The Parrot catalog schemas live in `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/*.py`. Neither the System A props nor `interactions` exist there.
2. The agent learns the catalog **only** from the `INSTRUCTIONS` prose of each component, folded by `catalog_instructions()` into the producer's system prompt. The structured-output model it is held to (`CreateSurface`) has `extra="allow"` components, so the schema constrains nothing about props. A prop that is not in the prose is not authored.
3. `validate_envelope` never checks a component's props against its schema. An agent-emitted `{"component":"KPICard","tonee":"good"}` or a reaction `{"call":"setFiltr"}` validates today. There is nothing to make a surface with an unknown prop or reaction **fail**.
4. The renderer already reads props the catalog does not describe (`DataTable.variant|groupBy|measures|pivot|formats`, `Chart.variant|limit`, `KPICard.target`; `A2uiDataTable.svelte:84-122`, `Chart.svelte:170-172`, `A2uiKpiCard.svelte:64-69` on navigator-svelte `origin/dev` @ `9cbe85d07`). The grouped table Carlos uses is therefore not authorable today either.
5. navigator-svelte's `a2ui/schema/` vendors only the six **official Basic Catalog** spec files (`SOURCE.md`: "Copied from `…/catalog/basic/spec/`") plus golden lowered trees. **No Parrot-catalog schema is vendored at all**, so the renderer side has nothing to conformance-test its new props against.

### Goals

- G1. Describe every System A prop and the whole interaction vocabulary in the Parrot catalog — schema **and** agent-facing instructions in the same change, kept in step by tests.
- G2. All additions optional and backward compatible: a surface that omits them validates and lowers exactly as before.
- G3. Define `interactions` per emitting component (Chart, DataTable, KPICard, Map): event names, payloads, and the reaction functions with argument schemas, as standard A2UI `functionCall`s registered in the catalog.
- G4. Give the agent guidance — when to use each variant and reaction, four canonical examples taken from real Carlos patterns — in one place that also serves as the golden conformance fixtures (the prompt example **is** the test).
- G5. A validation step: an agent-emitted surface with an unknown prop, an unknown reaction, bad reaction arguments, a dangling target, or an overlay chain deeper than 4 fails `validate_envelope` (LLM origin) with a code and an actionable message, which the producer's retry loop feeds back to the model.
- G6. Version the catalog, export it as a committed artifact, and re-vendor it (plus goldens) into navigator-svelte with a drift test on each side.

### Non-Goals (explicitly out of scope)

- Renderer behavior in navigator-svelte: components, stores, CSS, events. That is FEAT-1074 and the interaction-foundation/cross-filter/overlay/drill specs there. This spec only fixes the *contract* they implement.
- Report Builder changes (`navigator-report-builder`: B1 preset, B2 authoring path, B4 `look` token). Listed under §7 as dependencies; nothing is implemented in that repo here.
- A Studio "Interactions" editor (decided on 2026-12-03 as a later, separate spec).
- The `event` action lane. `event` stays reserved for the server lane; this spec forbids it in LLM-authored `interactions` and does not implement it.
- New component names. As in FEAT-1074 D8, every addition extends `KPICard`, `DataTable`, `Chart`, `InfoCard`, `Map` or the Basic `Text`.
- Deferred: `DataTable.variant:"map"` (`lat`/`lon`/`mode`/`colorBy`/`popup`) and grid sizing props (`height`, `maxVisibleRows`) — the renderer reads them but the supported authoring route for geography is the `Map` component; describe them when someone needs them.
- Deferred: master/detail (`Detail`/`DetailPane` region) and URL state. `select` is specified because it shares the store, but no canonical example or guide section covers a detail pane until the renderer ships one.
- Deferred: a lowered (static HTML/PDF/Teams) rendition of interactions. Static lanes ignore `interactions`.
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
- **D7 — Overlay depth cap is 4** (decided 2026-12-03). The renderer refuses a 5th level by degrading. This spec adds the **static** counterpart: `validate_envelope` computes the longest `openOverlay` chain through `contentId` subtrees and rejects > 4 (`OVERLAY_DEPTH_EXCEEDED`) and cycles (`OVERLAY_CYCLE`) for every origin. Deeper than 4 means in-page detail; the guide says so.
- **D8 — Closed vocabulary, closed validator.** For LLM origin, any top-level prop on a Parrot-catalog component that is not in its `SCHEMA` (plus the common component props and `interactions`) fails with `UNKNOWN_PROP` listing the allowed ones. Enum props with a literal value outside the enum fail with `INVALID_PROP_VALUE`. Bindings (`{"path":…}`/`{"call":…}`) are never value-checked. For non-LLM origins (deterministic emitters) the same check runs in **report mode** (logged, not raised) and **strict** inside the conformance tests, so existing emitters are audited without a flag day.
- **D9 — `Text` hints stay in `metadata.extensions`.** `Text` is an official Basic primitive with a closed schema (`text`, `variant`, `weight`); a top-level `tone` would not validate against the vendored catalog. The callout is `Text` + `metadata.extensions = {"parrot_role": "callout", "parrot_tone": "good|warn|bad|info|neutral"}` — the same `parrot_role` channel that `lower()` already uses. For LLM origin the validator allows exactly those two keys on `Text` and rejects any other `parrot_*` key (`UNKNOWN_EXTENSION`). The catalog guide documents them, which makes the viz-core rule "do not set `metadata.extensions` render hints" explicitly not apply to these two.
- **D10 — `Chart` visual props live in the Pydantic source; `interactions` does not.** `centerText`, `endLabels`, `rank`, `thresholds`, `variant`, `limit`, `drill` are added to `StructuredChartConfig` (parity by construction, FEAT-473 G2; the DataAgent chart mode then advertises them too). `interactions` is hand-added to the catalog schema only (same mechanism as `DataTable.style`), because reactions are meaningless outside an A2UI surface and must not leak into the library-agnostic structured-output contract.
- **D11 — One threshold model on the wire.** `ToneThresholds = {goodAt: number, warnAt: number, direction: "higher"|"lower"}` (FEAT-1074 D5), one `$defs` entry shared by `KPICard.thresholds`, `Chart.thresholds` and the `threshold` cell format. Bounds must be ordered for the direction; the validator rejects inverted bounds (`INVALID_PROP_VALUE`) — the same rule the renderer's `parseThresholds` applies. Units are the author's: compared against the raw value as sent.
- **D12 — Version the catalog additively; keep the catalog id.** Id stays `https://parrot.dev/catalogs/v1` (changing it would break resolution for every existing surface). Add `PARROT_CATALOG_VERSION = "1.1.0"` (minor: additive). `catalog_definition.json` forbids extra top-level keys, so the version rides in its `title` as `"parrot-catalog@1.1.0"`; the committed artifact and the vendored copy are compared on it. Producers do **not** stamp surfaces with the version (nothing branches on it; an older renderer ignores unknown props).
- **D13 — Guide examples are the golden fixtures.** The four canonical examples are JSON files read both by the prompt builder and by the conformance tests. The example the agent sees cannot drift from what the validator accepts or what the renderer renders.
- **D14 — Inline surfaces are static.** `interactions` makes no sense in a chat bubble (no surface store). `component_model()` builds the inline structured-output model from `SCHEMA`, so `interactions` would be advertised to the inline author unless removed. Decision: `build_component_prompt` forbids it in `_FIXED_RULES`, and the inline emitter validates with `validate_envelope(..., allow_interactions=False)`, which rejects any `interactions` prop (`REACTION_NOT_ALLOWED_ON_EVENT` is not reused: the code is `INTERACTION_NOT_ALLOWED_INLINE`). The schema itself is not forked per lane.
- **D15 — Overlay content is detached from the page tree.** The components an overlay shows (`openOverlay.contentId` and its subtree) are listed in `components` but are not in any `children`/`child` of the page; they are reachable only through the reaction. The producer's rule "every other component must be reachable from root via child/children" (`producer.py:229-230`) is amended to "… or through an `openOverlay` `contentId`". `validate_envelope` does not check reachability today (only dangling references), so no validator change is needed for this; the overlay chain walk (D7) is what keeps detached subtrees honest. The Basic `Modal{trigger,content}` stays available for a fixed modal with its own trigger; it cannot be opened from another widget's click, so it is not the interaction path.

### Component Diagram

```
 navigator-svelte (renderer)                         ai-parrot (this spec)
 ───────────────────────────                         ─────────────────────────────────────────────
 schema/parrot_catalog.json  ◀── re-vendor ──────── catalog/parrot/spec/parrot_catalog.json  (generated, committed, drift-tested)
 __fixtures__/agent-output/*.json ◀── re-vendor ─── tests/outputs/a2ui/fixtures/agent_output/*.json  (valid + invalid)
 schema-conformance.test.ts (reads both)                         ▲
                                                                  │ export_catalog_definition()
                      ┌───────────────────────────────────────────┴─────────────────────────────┐
                      │ catalog/parrot/<component>.py   SCHEMA + INSTRUCTIONS (System A props)   │
                      │ catalog/parrot/_interactions.py INTERACTIONS_SCHEMA, 7 reaction functions│
                      │ catalog/parrot/guide.py         CATALOG GUIDE (header) + 4 examples ─────┼──▶ catalog_header_instructions()
                      │ catalog/_conformance.py         validate_props / validate_interactions   │        │
                      └───────────────────────────────────────────┬─────────────────────────────┘        ▼
                                                                   │ validate_envelope(origin=LLM)   producer.generate_envelope
                                                                   ▼                                  (system prompt + repair loop)
                                                       CatalogValidationError{UNKNOWN_PROP, …}  ──▶ retry prompt names the allowed props
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `catalog/__init__.py:validate_envelope` | extends | call `_conformance` checks after the existing per-component gates; report-mode for non-LLM |
| `catalog/__init__.py:catalog_header_instructions` | extends | return the Parrot guide for `DEFAULT_CATALOG_ID` (today only viz-core) |
| `catalog/base.py` | extends | new error-code constants, `PARROT_CATALOG_VERSION` |
| `catalog/parrot/{kpicard,infocard,datatable,map}.py` | extends | new props in `SCHEMA`, `INSTRUCTIONS`, selective `lower()` |
| `catalog/parrot/chart.py` + `models/outputs.py:StructuredChartConfig` | extends | visual props via Pydantic; `interactions` hand-added |
| `catalog/export.py` | extends | version in `title`; CLI to write the artifact |
| `producer.py:_repair_prompt` | reuses | no code change: validation message carries the allowed-prop list |
| `inline/prompt.py` + `inline/emitter.py` | extends | `_FIXED_RULES` forbids `interactions`; emitter validates with `allow_interactions=False` (D14) |
| `producer.py` system prompt | extends | one clause: overlay content is reachable through `openOverlay` (D15) |
| `tests/outputs/a2ui/conformance/` | extends | agent-output golden suite |
| navigator-svelte `a2ui/schema/` | consumer | re-vendored artifact + goldens (M6) |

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
| `KPICard` | `sub` | string | secondary line under the label ("14 still open") |
| | `tone` | enum `good\|warn\|bad\|hl\|neutral` | explicit tile tone; **wins over** `thresholds`. Colours the tile and value; `higherIsBetter` still colours the delta only |
| | `thresholds` | `ToneThresholds` | tone derived from the numeric `value`; `value` must be a number or a binding to one |
| | `tag` | string | small pill after the label (`Proposed`, `Proxy`, `Needs data`) |
| | `target` | number | renderer-read today, undescribed: progress toward a target |
| | `interactions` | `{kpiClick}` | see Interaction vocabulary |
| `InfoCard` | `variant` | enum `default\|hero` | `hero` = page header block |
| | `eyebrow` | string | small uppercase line above the title (hero) |
| | `asOf` | string, ISO-8601, or binding | "data as of" stamp; unparseable renders nothing |
| | `asOfLabel` | string | default "Data as of" |
| `DataTable` | `style` | enum + `ledger` | navy-header ledger table |
| | `title` | string | renderer/`lower()` already read it; was undescribed |
| | `variant` | enum `grouped\|pivot\|formatted` | report variants; `map` deferred (§1) |
| | `groupBy` | array of column names, `maxItems: 4` | grouped variant; levels outermost first. The renderer draws 2 levels today (`rich-table.ts` `groupRows` slices to 2); 3–4 land with navigator-svelte `a2ui-nested-grouping` — see Risk R2 |
| | `measures` | array of `{field, aggregate: sum\|count\|avg\|min\|max, label?}` | one per subtotal column |
| | `pivot` | `{rows, column, measure, aggregate?}` | pivot variant |
| | `formats` | map column name → cell format: `{kind:"badge", tones?}` · `{kind:"bar", max?}` · `{kind:"threshold", thresholds: ToneThresholds}` · `{kind:"threshold", good, warn, higherIsBetter?}` (legacy) · `{kind:"heat"}` | per-column cell rendering |
| | `interactions` | `{rowClick, cellClick}` | |
| `Chart` | `centerText` | `{value?: "total"\|string, caption?: string}` | donut / half gauge centre |
| | `endLabels` | boolean \| `value` \| `value-pct` | horizontalBar value labels at bar ends |
| | `rank` | boolean | first bar in the accent colour |
| | `thresholds` | `ToneThresholds` | colours bars / gauge bands by tone |
| | `variant` | enum `half\|split\|ranked` | `half`: gauge only; `split`: segmented bar; `ranked`: top-N list (renderer-read today) |
| | `limit` | integer ≥ 1 | top-N for `ranked` |
| | `drill` | `{levels: [col…] (2–4), breadcrumb?: boolean (default true)}` | in-chart drill; see vocabulary |
| | `interactions` | `{pointClick, blankClick}` | |
| `Map` | `interactions` | `{featureClick, blankClick}` | |
| `Text` (Basic) | `metadata.extensions.parrot_role = "callout"`, `parrot_tone` ∈ `good\|warn\|bad\|info\|neutral` (default `neutral`) | | D9 |

**Renderer-read-but-undescribed audit (the gap table).** The task's first step re-runs `grep -n "node\.\|resolveProp" a2ui/parrot/*.svelte` on navigator-svelte and every prop found there that is neither in the table above nor in the explicit "Deferred" list is reported (not silently added): `variant:"map"`, `lat`, `lon`, `mode`, `colorBy`, `popup`, `height`, `maxVisibleRows` are the known deferred set.

### Interaction vocabulary

**The `interactions` prop.** `object`, `additionalProperties: false`, keys = the events the component can emit; each value is an `Action` or an array of 1–3 `Action`s (D5):

```json
{"interactions": {"pointClick": {"functionCall": {"call": "setFilter",
    "args": {"column": "state", "values": [{"path": "/$event/category"}]}}}}}
```

`functionCall.call` MUST be one of the seven names below. `functionCall.catalogId`, when present, MUST equal `DEFAULT_CATALOG_ID`. `Action.event` is rejected for LLM origin (D2). Component ids named in args (`contentId`, `targets`, `widget`, `tabs`) MUST exist in the same surface (`INTERACTION_TARGET_DANGLING`).

**Events, per emitting component.** The payload is exposed to the reaction's args as the template scope `/$event/…` (resolved when the user acts, never when the surface loads):

| Component | Event | `/$event` payload | Allowed reactions |
|---|---|---|---|
| `Chart` | `pointClick` | `{category, series, value, dataIndex}` (+ `row` when the mark is one source row) | `setFilter`, `select`, `openOverlay`, `drillInto`, `selectTab`, `clear` |
| | `blankClick` (background) | `{}` | `clear`, `back` |
| `DataTable` | `rowClick` | `{row, rowKey, index}` | `setFilter`, `select`, `openOverlay`, `selectTab`, `clear` |
| | `cellClick` | `{row, column, value}` | same |
| `KPICard` | `kpiClick` | `{metric, value, period}` (`metric` = the card's `label`) | `setFilter`, `select`, `openOverlay`, `selectTab`, `clear` |
| `Map` | `featureClick` | `{properties, id}` | `setFilter`, `select`, `openOverlay`, `selectTab`, `clear` |
| | `blankClick` | `{}` | `clear`, `back` |

`drillInto` is valid only on `Chart.pointClick` (and implicit — see `drill`). `blankClick` accepts only `clear` and `back`.

**Reaction functions and their arguments** (`args_schema` of each `FunctionDefinition`; every `DynamicString` slot accepts a literal or a binding such as `{"path":"/$event/row/state"}`):

| Function | Arguments | Behavior (the sentence in the schema description) |
|---|---|---|
| `setFilter` | `column: string` (required) · `values: array<DynamicString>` (required, ≥ 1) · `mode: "replace"\|"toggle"` (default `replace`) · `excludeSelf: boolean` (default **`true`**) · `targets: array<componentId>` (optional; default every widget that has `column`) | Filters other widgets to the rows where `column` ∈ `values`. With `excludeSelf` the emitter keeps all its marks, the selected one highlighted and the rest dimmed. `toggle` adds/removes the value from the active set; clicking again clears it |
| `select` | `scope: string` (required) · `key: DynamicString` (required) | Records the selected entity for a named scope (readable by renderers that support a detail region). Selecting the same key again clears it |
| `openOverlay` | `contentId: componentId` (required) · `presentation: "modal"\|"drawer"` (default `modal`) · `title: DynamicString` · `filters: array<{column, values}>` · `context: object<string, DynamicString>` | Opens the subtree rooted at `contentId` in an overlay stacked on the current one; **maximum 4 levels** — a 5th is refused. `filters` apply only to widgets inside this overlay and are dropped when it closes; `context` values are resolved at click time and readable inside the overlay at `/$overlay/<key>`. The overlay header provides **Back** (pops one level), ×, Esc and backdrop close — do not add your own Back button |
| `drillInto` | `value: DynamicString` (required) · `widget: componentId` (default: the emitter) | Pushes `value` on the drill path of a chart declared with `drill`, re-aggregating the same rows one level deeper |
| `selectTab` | `tabs: componentId` (required, a `Tabs`) · `index: integer ≥ 0` (required) | Activates a tab |
| `back` | `widget: componentId` (optional) | With `widget`: one level up its drill path. Without: closes the top overlay, else no-op |
| `clear` | `scope: "filters"\|"selection"\|"drill"\|"all"` (default `all`) · `column: string` (only with `filters`) | Resets interaction state. Filters set through the FilterBar are never cleared by `clear` |

`Chart.drill = {levels: ["category","month","item"]}` makes the chart re-aggregate by the next level per click and draw a breadcrumb (`All › category › month`). If `drill` is declared and `pointClick` is absent, the renderer applies `drillInto` with `value = /$event/category` implicitly (documented in the schema; prevents the commonest authoring omission). An explicit `pointClick` replaces the implicit one.

**Loop and safety rules the agent need not know but the validator enforces statically:** no reaction in an overlay chain may re-open a content id already on the chain (`OVERLAY_CYCLE`); chain length ≤ 4 (`OVERLAY_DEPTH_EXCEEDED`); at most 3 actions per event (schema). Runtime guards (equal-value writes are no-ops, unknown target degrades, no emission from effects) belong to the renderer specs.

### Validation: new error codes

| Code | Raised when | Origins |
|---|---|---|
| `UNKNOWN_PROP` | top-level prop of a Parrot-catalog component not in `SCHEMA` ∪ common props ∪ `{interactions}`; message lists the allowed props | LLM raise · others report/strict |
| `INVALID_PROP_VALUE` | literal value outside an `enum`, inverted thresholds, `groupBy`/`drill.levels` out of bounds | LLM raise · others report/strict |
| `UNKNOWN_EXTENSION` | `parrot_*` key on `metadata.extensions` outside the D9 allow-list | LLM |
| `UNKNOWN_REACTION` | `functionCall.call` not one of the seven (message lists them and suggests the nearest) | all |
| `INVALID_REACTION_ARGS` | args do not validate against the function's `args_schema` | all |
| `REACTION_NOT_ALLOWED_ON_EVENT` | per the matrix above, or an event name the component does not emit | all |
| `INTERACTION_EVENT_RESERVED` | `Action.event` inside `interactions` | LLM |
| `INTERACTION_TARGET_DANGLING` | a component id in args does not exist | all |
| `OVERLAY_DEPTH_EXCEEDED` / `OVERLAY_CYCLE` | static overlay chain > 4 / cycle | all |
| `INTERACTION_NOT_ALLOWED_INLINE` | `interactions` on a component authored inline (D14) | inline emitter (`allow_interactions=False`) |

The existing `ACTION_NOT_ALLOWED_FOR_LLM` gate (a component's top-level `action`) is untouched: `interactions` is a different property and the gate does not fire on it.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: interaction vocabulary + reaction functions | R7 | `register_function` — verified: `catalog/__init__.py:268`; `FunctionDefinition` — `base.py:274`; `Action`/`FunctionCall` — `models.py:250,174`. Does NOT Exist: any `setFilter`/`openOverlay` definition (`grep -rn "setFilter\|openOverlay" packages/ai-parrot/src` → empty) | G1, G3 | 1 module: schemas, 7 definitions, event/reaction matrix | ~230 |
| M2: System A props on components | R6 | `KPICARD_SCHEMA`/`INFOCARD_SCHEMA` — `kpicard.py:15`, `infocard.py:18`; `DATATABLE_SCHEMA["properties"]["style"]` — `datatable.py:37`; `StructuredChartConfig` — `models/outputs.py:337`; `derive_schema` — `_derive.py` | G1, G2 | edits at existing sites + `lower()` additions | ~220 |
| M3: conformance validator | R7 | `validate_envelope` — `catalog/__init__.py:763`; error-code pattern — `base.py:59-100`; `jsonschema` already imported (`__init__.py:35`). Nothing validates props today: `grep -n "model_extra" catalog/__init__.py` shows only inline-data checks | G5 | 1 module (`_conformance.py`), 9 codes | ~260 |
| M4: agent guidance | R7 | `catalog_header_instructions` — `__init__.py:292`; `catalog_instructions` — `:315`; `build_component_prompt`/`_FIXED_RULES` — `inline/prompt.py:43`; viz-core header precedent — `viz_core/__init__.py` | G1, G4 | `guide.py` + 4 example JSON files + edits to `*_INSTRUCTIONS` | ~150 + prose |
| M5: version, export artifact, re-vendor script | R6 | `write_catalog_definition` — `export.py:299`; vendoring drift-test pattern — `tests/outputs/a2ui/catalog/test_spec_vendored.py` | G6 | version const, artifact, CLI, `scripts/a2ui/revendor_svelte.py` | ~120 |
| M6: tests, goldens, docs page | R7 | `tests/outputs/a2ui/conformance/test_all_emitters.py`, `test_producer.py`, `test_catalog_parity.py`, `golden/*_lowered.json` | G2, G4–G6 | test files + fixtures + `wiki/outputs/a2ui-system-a-and-interactions.md` | ~450 tests |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 8 · est. new LOC ~980 non-test.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | arg schemas and event/reaction matrix in §2; `FunctionDefinition` fields in D4 | — |
| M2 | yes | prop tables in §2; `lower()` rule below | — |
| M3 | no | codes, origins and messages are fixed in §2, but the overlay-chain walk and the report-mode/strict plumbing touch the shared `validate_envelope` | Q5 (report-mode default for non-LLM) |
| M4 | no | the guide's wording is the product; the examples are fixed (§Guide), the prose needs review against real model output | prose quality needs a live-model spot check |
| M5 | yes | version string, artifact path, drift-test shape | — |
| M6 | yes | fixture list and expected codes in §4 | — |

### Module 1: Interaction vocabulary and reaction functions
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (new); `…/catalog/parrot/__init__.py` (import it for the registration side effect)
- **Responsibility**: own `INTERACTIONS_SCHEMA` (the `Action`-or-array shape, 1–3), the per-component event schemas, the seven `FunctionDefinition`s with `args_schema`, the `EVENT_REACTIONS` matrix, `REACTION_NAMES`, and `ToneThresholds` (`$defs`). Registers the seven functions at import.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py  (new)
  from typing import Any, Final
  from parrot.outputs.a2ui.catalog import register_function            # verified: catalog/__init__.py:268
  from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition  # base.py:53,274

  REACTION_NAMES: Final[tuple[str, ...]] = (
      "setFilter", "select", "openOverlay", "drillInto", "selectTab", "back", "clear",
  )
  MAX_OVERLAY_DEPTH: Final[int] = 4
  MAX_ACTIONS_PER_EVENT: Final[int] = 3
  TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]]           # D11
  #: component name -> event name -> frozenset of allowed reaction names (the §2 matrix)
  EVENT_REACTIONS: Final[dict[str, dict[str, frozenset[str]]]]
  def interactions_schema(component: str) -> dict[str, Any]:
      """JSON Schema of ``interactions`` for ``component`` (only that component's events)."""
  def reaction_args_schema(name: str) -> dict[str, Any]:
      """args_schema of a reaction; ValueError for an unknown name."""
  ```
  Each `FunctionDefinition` is registered with `allowed_callers="rendererOnly"`, `requires_user_activation=True`, `return_type="void"`.

### Module 2: System A props on the components
- **Path**: `…/catalog/parrot/kpicard.py`, `infocard.py`, `datatable.py`, `map.py`, `chart.py`; `packages/ai-parrot/src/parrot/models/outputs.py` (`StructuredChartConfig`)
- **Responsibility**: add the props of the §2 table to each `SCHEMA` (hand-written ones directly; `Chart` through the Pydantic model, then `interactions` hand-added like `DataTable.style`), with the agent-facing descriptions; attach `interactions_schema(component)` to the four emitters. `lower()` rule: static lanes keep content — `KPICard.sub` and `InfoCard.eyebrow`/`asOf` become `Text` children with `parrot_role` `sub`/`eyebrow`/`asof`; `KPICard.tone` is carried as `parrot_tone` on the card extensions; **everything else (thresholds, interactions, centerText, …) is ignored by `lower()`**, as `periods` is.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # kpicard.py (modifies KPICARD_SCHEMA :15 — add sub/tone/thresholds/tag/target/interactions)
  # infocard.py (modifies INFOCARD_SCHEMA :18 — add variant/eyebrow/asOf/asOfLabel)
  # datatable.py (modifies the style enum :37 — add "ledger"; add title/variant/groupBy/measures/pivot/formats/interactions)
  # models/outputs.py StructuredChartConfig (:337) — new Optional fields, alias camelCase like the existing ones:
  #   center_text: Optional[ChartCenterText]   alias "centerText"
  #   end_labels: Optional[Union[bool, Literal["value", "value-pct"]]]   alias "endLabels"
  #   rank: Optional[bool]; thresholds: Optional[ToneThresholds]; variant: Optional[Literal["half","split","ranked"]]
  #   limit: Optional[int] (ge=1); drill: Optional[ChartDrill]
  ```
  `ToneThresholds`, `ChartCenterText`, `ChartDrill` are small Pydantic models in `models/outputs.py` (the Pydantic source of truth for the derived `$defs`); `TONE_THRESHOLDS_SCHEMA` in M1 is asserted equal to `ToneThresholds.model_json_schema()` by a parity test so there is one definition.

### Module 3: Conformance validator
- **Path**: `…/catalog/_conformance.py` (new); `…/catalog/__init__.py` (hook in `validate_envelope`); `…/catalog/base.py` (codes, `PARROT_CATALOG_VERSION`)
- **Responsibility**: implement the §2 validation table. `validate_props(component, definition) -> list[issue]`, `validate_interactions(component, ids, definition) -> list[issue]`, `overlay_chain_issues(components) -> list[issue]` (walk `child`/`children` from each `openOverlay.contentId`, follow nested `openOverlay`s; depth > 4 or revisit → issue). `validate_envelope` gains keywords `allow_interactions: bool = True` and `props_mode: Literal["raise","report"] | None = None` (None ⇒ `raise` for `ProducerOrigin.LLM`, `report` otherwise); strict mode is `props_mode="raise"` passed by tests. Issue messages for `UNKNOWN_PROP` end with `Allowed props: <sorted list>` and, when a close match exists (`difflib.get_close_matches`), `Did you mean '<x>'?`; `UNKNOWN_REACTION` lists the seven names.
- **Depends on**: Modules 1, 2.
- **Interface Skeleton**:
  ```python
  # catalog/_conformance.py  (new)
  COMMON_PROPS: Final[frozenset[str]] = frozenset({"id", "component", "catalogId", "child", "children",
      "weight", "accessibility", "checks", "action", "metadata"})   # = fields of models.Component (models.py:400)
  def validate_props(comp: Component, definition: ComponentDefinition) -> list[dict[str, Any]]:
      """UNKNOWN_PROP / INVALID_PROP_VALUE for one Parrot-catalog component. Never value-checks bindings."""
  def validate_extensions(comp: Component) -> list[dict[str, Any]]:
      """UNKNOWN_EXTENSION for parrot_* keys outside the D9 allow-list (Text: parrot_role='callout', parrot_tone)."""
  def validate_interactions(comp: Component, component_ids: frozenset[str], *, allow_event: bool) -> list[dict[str, Any]]:
      """UNKNOWN_REACTION, INVALID_REACTION_ARGS, REACTION_NOT_ALLOWED_ON_EVENT, INTERACTION_EVENT_RESERVED,
      INTERACTION_TARGET_DANGLING for comp.model_extra['interactions']."""
  def overlay_chain_issues(components: Sequence[Component]) -> list[dict[str, Any]]:
      """OVERLAY_DEPTH_EXCEEDED / OVERLAY_CYCLE (static, origin-independent)."""
  ```
  Issue dict shape is the existing one: `{"code", "message", "path"}` (`__init__.py` `validate_envelope`).

### Module 4: Agent guidance
- **Path**: `…/catalog/parrot/guide.py` (new); `…/catalog/parrot/guide_examples/{cross_filter,modal_chain,nested_grouped_table,chart_drill}.json` (new); `…/catalog/__init__.py:catalog_header_instructions`; `producer.py` (reachability rule, D15); `inline/prompt.py` (`_FIXED_RULES`, `allow_interactions=False`); the `*_INSTRUCTIONS` of the five components
- **Responsibility**: compose `PARROT_CATALOG_GUIDE` (below) and return it for `DEFAULT_CATALOG_ID`; every new prop and reaction is named in the per-component `INSTRUCTIONS` line **and** summarized in the guide; `_FIXED_RULES` gains "Never emit `interactions`" (D14). The guide embeds the four example files verbatim (compact JSON), so the examples are loaded, not retyped.
- **Depends on**: Modules 1, 2.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/guide.py  (new)
  GUIDE_MAX_CHARS: Final[int] = 11_000      # prompt budget; a test fails when exceeded
  def load_example(name: str) -> list[dict[str, Any]]:
      """The components array of guide_examples/<name>.json (the same file the conformance suite validates)."""
  PARROT_CATALOG_GUIDE: Final[str]
  # catalog/__init__.py (modifies catalog_header_instructions :292):
  #     if catalog_id == DEFAULT_CATALOG_ID: return PARROT_CATALOG_GUIDE   # imported locally (cycle note, :308)
  ```

### Module 5: Version, export artifact, re-vendoring
- **Path**: `…/catalog/export.py`; `…/catalog/parrot/spec/parrot_catalog.json` (new, generated); `scripts/a2ui/revendor_svelte.py` (new)
- **Responsibility**: `export_catalog_definition` sets `title = f"parrot-catalog@{PARROT_CATALOG_VERSION}"`; a `main()` in `export.py` (`python -m parrot.outputs.a2ui.catalog.export --write <path>`) writes the artifact deterministically (`indent=2, sort_keys=True`, existing `write_catalog_definition`). `revendor_svelte.py --svelte <checkout>` copies, into `<svelte>/src/lib/components/agents/canvas/a2ui/`: `schema/parrot_catalog.json`, `__fixtures__/agent-output/**` (valid + invalid fixtures with their expected codes in `expected.json`), refreshed `__fixtures__/golden/*_lowered.json` for the changed components, and rewrites `schema/SOURCE.md` with the ai-parrot commit, the catalog version and a file list with sha256. It never runs git in the svelte checkout.
- **Depends on**: Modules 1–4.
- **Interface Skeleton**:
  ```python
  # catalog/base.py (modifies, near DEFAULT_CATALOG_ID :53)
  PARROT_CATALOG_VERSION: Final[str] = "1.1.0"
  # catalog/export.py (modifies export_catalog_definition return :288 — "title") and adds
  def main(argv: Sequence[str] | None = None) -> int:
      """CLI: --write PATH [--check]; --check exits 1 when the committed artifact differs."""
  ```

### Module 6: Tests, goldens, docs
- **Path**: see §4; `packages/ai-parrot/tests/outputs/a2ui/…`; `wiki/outputs/a2ui-system-a-and-interactions.md` (new)
- **Responsibility**: the §4 matrix; regenerate `tests/outputs/a2ui/golden/{kpicard,infocard}_lowered.json`; the wiki page documents the vocabulary, the guide, the validation codes, and the re-vendor procedure (what the `docs.pages` frontmatter promises).
- **Depends on**: Modules 1–5.

### Agent guidance (the content of `PARROT_CATALOG_GUIDE`)

The guide is a header block returned for the Parrot catalog. Its structure, in order (the wording is finalized in M4 against live-model output):

1. **Rule zero.** Use only the props and reactions listed here. An unknown prop or reaction makes the whole surface invalid and you will be asked to redo it.
2. **When to use each variant.**
   - `KPICard`: one headline number. `sub` for the count behind it; `thresholds` when the cut-offs are known (`direction:"higher"` for rates, `"lower"` for cost/defects), `tone` only when the colour is a fixed editorial choice; `tag` for provisional metrics. Never both `tone` and `thresholds` for the same meaning.
   - `DataTable style:"ledger"`: any numeric ledger/financial table; `variant:"grouped"` with `groupBy` (≤ 4, outermost first) and `measures` for nested subtotals; `pivot` for dates across; `formats` for status badges, inline bars, threshold colours.
   - `InfoCard variant:"hero"`: exactly one per page, first, with `eyebrow`, `title`, one-line `subtitle`, and `asOf` bound to the data's refresh time.
   - `Text` callout (`metadata.extensions`): a boxed narrative; `parrot_tone` carries the meaning (`warn` = needs attention, `info` = context).
   - `Chart`: `donut` + `centerText` for a total over ≤ 5 parts; `horizontalBar` + `endLabels` (+ `rank`) for ranked categories; `gauge variant:"half"` + `thresholds` for one rate against bands; `variant:"split"` for proportional status counts; `ranked` for a top-N list.
3. **When to use each reaction.**
   - Same dimension should narrow other widgets → `setFilter` (`excludeSelf` defaults true; use `mode:"toggle"` for multi-select).
   - A row/KPI/feature needs a detail view → `openOverlay` with `filters`; chain **at most 4** levels (manager → visitors → trips is 3); deeper → put the detail in the page. Do not draw a Back button: the overlay has one.
   - Same chart should go one level deeper → declare `drill`, nothing else.
   - Several views share one page and the user switches them from a click elsewhere → `selectTab`.
   - Always bind the clicked datum with `/$event/…`, never hard-code it. Only `Chart`, `DataTable`, `KPICard`, `Map` emit events. Never use `event` actions.
4. **Four canonical examples**, from Carlos's patterns, loaded from `guide_examples/`:

**E1 — cross-filter chart → table** (`cross_filter.json`; Epson-style "by state" dashboards, 34 dashboards use cross-filter):
```json
[
 {"id":"root","component":"Column","children":["by_state","accounts"]},
 {"id":"by_state","component":"Chart","type":"horizontalBar","x":"state","y":["headcount"],
  "endLabels":"value","rank":true,"data":{"path":"/headcount"},
  "interactions":{"pointClick":{"functionCall":{"call":"setFilter",
     "args":{"column":"state","values":[{"path":"/$event/category"}],"mode":"toggle"}}},
   "blankClick":{"functionCall":{"call":"clear","args":{"scope":"filters"}}}}},
 {"id":"accounts","component":"DataTable","style":"ledger","title":"Accounts",
  "columns":[{"name":"account","type":"string","title":"Account"},{"name":"state","type":"string","title":"State"},
             {"name":"headcount","type":"integer","title":"Headcount"}],
  "data":{"path":"/accounts"}}
]
```

**E2 — modal chain with Back, 3 levels** (`modal_chain.json`; Mileage manager → visitors → trips). `ov_visitors` and `ov_trips` are not in any `children`: they exist only to be opened (D15):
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

**E3 — nested grouped table** (`nested_grouped_table.json`; region › state › city, 33 dashboards use nested accordions):
```json
[
 {"id":"root","component":"DataTable","variant":"grouped","style":"ledger","title":"Revenue by territory",
  "columns":[{"name":"region","type":"string","title":"Region"},{"name":"state","type":"string","title":"State"},
             {"name":"city","type":"string","title":"City"},{"name":"revenue","type":"number","title":"Revenue","format":"currency"},
             {"name":"attainment","type":"number","title":"Attainment","format":"percent"}],
  "groupBy":["region","state","city"],
  "measures":[{"field":"revenue","aggregate":"sum","label":"Revenue"},{"field":"attainment","aggregate":"avg","label":"Attainment"}],
  "formats":{"attainment":{"kind":"threshold","thresholds":{"goodAt":0.9,"warnAt":0.75,"direction":"higher"}}},
  "data":{"path":"/territory"}}
]
```

**E4 — in-chart drill with breadcrumb** (`chart_drill.json`; category › month › item, 23 dashboards):
```json
[
 {"id":"root","component":"Chart","type":"bar","x":"category","y":["spend"],
  "drill":{"levels":["category","month","item"],"breadcrumb":true},
  "data":{"path":"/spend"}}
]
```
E4 has no `interactions`: the implicit `drillInto` on `pointClick` applies (§2). A fifth, negative example in the guide shows the same intent written with an unknown reaction (`"call":"drillDown"`) and the error text the agent will receive.

The guide length is capped (`GUIDE_MAX_CHARS`, tested). Prose is English; example titles may be domain-specific.

### Re-vendoring into navigator-svelte

Order: (1) this spec's code merges and `parrot_catalog.json` is regenerated; (2) `python scripts/a2ui/revendor_svelte.py --svelte <checkout>` writes the vendored files and `SOURCE.md` (ai-parrot SHA, catalog version, sha256 list); (3) navigator-svelte commits them with its own PR; (4) its `schema-conformance.test.ts` is extended (owned by FEAT-1074 M1 and the interaction-foundation spec) to: parse `parrot_catalog.json`; assert `title` equals the version in `SOURCE.md`; render every `agent-output/valid/*.json` through the registry and assert **zero `surface.degrade` records**; assert every `agent-output/invalid/*.json` is listed in `expected.json` (the renderer need not re-validate; it checks the fixture set did not shrink). Drift tests: ai-parrot's `test_export_artifact.py` fails if `parrot_catalog.json` differs from a fresh export; svelte's fails if `SOURCE.md` hashes differ from the files.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_interactions.py::test_seven_reactions_registered` | M1 | `list_functions()` contains exactly the seven under `DEFAULT_CATALOG_ID`, each `rendererOnly`, `requires_user_activation` |
| `test_interactions.py::test_args_schema_per_reaction` | M1 | valid/invalid args per reaction incl. `setFilter.excludeSelf` default documented, `openOverlay.presentation` enum, `selectTab.index ≥ 0` |
| `test_interactions.py::test_event_reaction_matrix` | M1 | `blankClick` only `clear`/`back`; `drillInto` only on `Chart.pointClick`; unknown event name rejected |
| `test_interactions.py::test_tone_thresholds_single_definition` | M1/M2 | `TONE_THRESHOLDS_SCHEMA == ToneThresholds.model_json_schema()` (modulo titles) |
| `test_system_a_props.py::test_schema_has_new_props` | M2 | every §2 prop present in the component's `SCHEMA`; `ledger` in the `style` enum; `Chart` props come from `StructuredChartConfig` aliases |
| `test_system_a_props.py::test_backward_compatible` | M2 | the pre-change goldens (`golden/*_lowered.json`) for surfaces without new props are byte-identical |
| `test_system_a_props.py::test_lower_keeps_static_content` | M2 | `sub`, `eyebrow`, `asOf` become role-tagged `Text`; thresholds/interactions ignored |
| `test_conformance_props.py::test_unknown_prop_llm_raises` | M3 | `{"component":"KPICard","tonee":"good"}` → `UNKNOWN_PROP` with allowed list and `Did you mean 'tone'?` |
| `test_conformance_props.py::test_enum_and_thresholds` | M3 | `style:"ledgerr"`, inverted thresholds → `INVALID_PROP_VALUE`; a binding in the same slot passes |
| `test_conformance_props.py::test_text_extension_allowlist` | M3 | `parrot_role:"callout"` + valid tone passes; `parrot_role:"hero"` or `parrot_foo` → `UNKNOWN_EXTENSION` (LLM) |
| `test_conformance_props.py::test_origin_modes` | M3 | same unknown prop: LLM raises; TOOL logs and passes; `props_mode="raise"` raises for TOOL |
| `test_conformance_interactions.py::test_unknown_reaction` | M3 | `setFiltr` → `UNKNOWN_REACTION` listing the seven |
| `test_conformance_interactions.py::test_event_action_reserved` | M3 | `Action.event` in `interactions` → `INTERACTION_EVENT_RESERVED` (LLM) |
| `test_conformance_interactions.py::test_dangling_targets` | M3 | `contentId`/`targets`/`tabs`/`widget` pointing nowhere → `INTERACTION_TARGET_DANGLING` |
| `test_conformance_interactions.py::test_overlay_depth_and_cycle` | M3 | chain of 4 passes, 5 → `OVERLAY_DEPTH_EXCEEDED`, A→B→A → `OVERLAY_CYCLE` |
| `test_conformance_interactions.py::test_batch_limit` | M3 | 3 actions pass, 4 rejected |
| `test_guide.py::test_guide_budget` | M4 | `len(PARROT_CATALOG_GUIDE) <= GUIDE_MAX_CHARS` |
| `test_guide.py::test_every_new_prop_and_reaction_is_named` | M4 | each §2 new prop appears in its component's `INSTRUCTIONS` or the guide; each of the seven reactions appears in the guide (legacy props are exempted by an explicit, shrinking allow-list in the test) |
| `test_guide.py::test_examples_are_fixtures` | M4 | the guide embeds each `guide_examples/*.json` verbatim; all four validate (strict, LLM origin) |
| `test_guide.py::test_header_wired` | M4 | `catalog_instructions()` and `catalog_instructions(catalog_ids=[DEFAULT_CATALOG_ID])` start with the guide; viz-core scoping unchanged |
| `test_guide.py::test_inline_forbids_interactions` | M4 | `build_component_prompt("KPICard")` contains the `interactions` prohibition; `validate_envelope(allow_interactions=False)` → `INTERACTION_NOT_ALLOWED_INLINE` |
| `test_guide.py::test_producer_prompt_mentions_overlay_reachability` | M4 | the producer system prompt names the `openOverlay` exception (D15) |
| `test_export_artifact.py::test_committed_artifact_is_fresh` | M5 | `export --check` equals the committed `parrot_catalog.json`; validates against `catalog_definition.json`; `title` carries `PARROT_CATALOG_VERSION` |
| `test_export_artifact.py::test_revendor_script_dry_run` | M5 | the script copies into a tmp tree, writes `SOURCE.md` with matching sha256 |

### Integration Tests
| Test | Description |
|---|---|
| `conformance/test_agent_output_golden.py::test_valid_fixtures` | every `fixtures/agent_output/valid/*.json` (the four guide examples + a System A page: hero, KPI row with thresholds, ledger, callout, donut with `centerText`, half gauge, split bar) passes `validate_envelope(origin=LLM, props_mode="raise")` **and** the vendored `agent_to_renderer.json` after `lower()`/serialize, with no issues |
| `conformance/test_agent_output_golden.py::test_invalid_fixtures` | each `fixtures/agent_output/invalid/*.json` fails with exactly the code in `expected.json` (unknown KPI prop, unknown reaction, bad `setFilter` args, 5-deep overlay chain, `event` action, unknown `parrot_*` extension, `drillDown`) |
| `conformance/test_all_emitters.py` (extend) | run every deterministic emitter and recipe (builders, infographic adapter, linked surfaces, flex dashboard) through `validate_envelope(props_mode="raise")`: any `UNKNOWN_PROP` is a **schema gap to close in M2** (this is the audit of D8); the allowed set is the §2 table only |
| `test_producer.py::test_repair_loop_teaches_allowed_props` | stub client first returns a surface with `tonee`; the second prompt contains `UNKNOWN_PROP`, the offending component id and the allowed list; the second (valid) response is accepted in 2 attempts |

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_all_emitters.py
- packages/ai-parrot/tests/outputs/a2ui/test_producer.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py
markers: none

### Test Data / Fixtures
```python
# tests/outputs/a2ui/fixtures/agent_output/
#   valid/{cross_filter,modal_chain,nested_grouped_table,chart_drill,system_a_page}.json   (components arrays; the first four are the guide examples)
#   invalid/{kpi_unknown_prop,unknown_reaction,setfilter_bad_args,overlay_depth_5,event_action,unknown_extension,drill_down}.json
#   expected.json   # {"invalid/overlay_depth_5.json": ["OVERLAY_DEPTH_EXCEEDED"], ...}
@pytest.fixture
def agent_fixture():
    def _load(rel: str) -> list[dict]: ...
    return _load
```

### E2E Scenarios
None — no deterministic E2E gate surface (`docs.policy: required` is the only policy in the frontmatter; no `e2e` key).

---

## 5. Acceptance Criteria

- [ ] AC1. Every System A prop of §2 is in the component's `SCHEMA` and named in its `INSTRUCTIONS` or the guide; `Chart` ones via `StructuredChartConfig`.
- [ ] AC2. `interactions` is declared in the schema of `Chart`, `DataTable`, `KPICard`, `Map` (not in `metadata.extensions`) with the §2 events; the seven reactions are registered functions under `DEFAULT_CATALOG_ID` and appear in `export_catalog_definition()["functions"]`.
- [ ] AC3. `excludeSelf` defaults to true in `setFilter`'s schema; the overlay cap is 4 in `openOverlay`'s description and enforced statically.
- [ ] AC4. `validate_envelope(origin=LLM)` rejects, with the §2 codes: an unknown prop, an out-of-enum literal, inverted thresholds, an unknown `parrot_*` extension, an unknown reaction, bad reaction args, a disallowed event/reaction pair, an `event` action in `interactions`, a dangling target, an overlay chain > 4 and an overlay cycle.
- [ ] AC5. The four canonical examples are the same JSON in the guide and in `fixtures/agent_output/valid/` and validate strictly; the invalid fixtures each fail with the expected code.
- [ ] AC6. A surface that omits every new prop validates and lowers byte-identically to before (existing goldens unchanged except `kpicard`/`infocard`, regenerated only where `lower()` adds role-tagged content for the new props).
- [ ] AC7. The producer's retry prompt after an `UNKNOWN_PROP` lists the allowed props and the offending component (test).
- [ ] AC8. `parrot_catalog.json` is committed, fresh (`export --check`), valid against `catalog_definition.json`, version `1.1.0`; the re-vendor script writes it, the agent-output fixtures and `SOURCE.md` into a navigator-svelte checkout.
- [ ] AC9. Every deterministic emitter passes strict prop validation, or each remaining `UNKNOWN_PROP` is closed by adding the prop to the schema (not by weakening the validator).
- [ ] AC10. `PARROT_CATALOG_GUIDE` ≤ `GUIDE_MAX_CHARS`; the inline prompt forbids `interactions`.
- [ ] AC11. `parrot sdd techwiki check` passes for `wiki/outputs/a2ui-system-a-and-interactions.md`.
- [ ] No breaking change to existing public API; no public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.
- [ ] `ruff check` clean on touched files; the Validation Contract tests pass.

---

## 6. Codebase Contract

> Verified against `origin/dev` @ `cbe3083e21` (this repo) and navigator-svelte `origin/dev` @ `9cbe85d07`. Implementation agents MUST re-verify anchors before use.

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
| `PARROT_CATALOG_GUIDE` | producer system prompt | `catalog_header_instructions(DEFAULT_CATALOG_ID)` ← `catalog_instructions` ← `producer.py:223` | `__init__.py:292,341`; `producer.py:223` |
| `_conformance.py` | `validate_envelope` | called per component after the existing gates; issues appended to the same list | `__init__.py:763-` |
| `UNKNOWN_PROP` message | the repair loop | `_repair_prompt` embeds the `CatalogValidationError` text | `producer.py:_repair_prompt` |

### Does NOT Exist (Anti-Hallucination)
- ~~`setFilter` / `select` / `openOverlay` / `drillInto` / `selectTab` / `back` / `clear` function definitions~~ — none registered today.
- ~~Any validation of component props against `SCHEMA` in `validate_envelope`~~ — only inline-data (`INLINE_DATA_NOT_ALLOWED_FOR_LLM`) and structure checks use `model_extra`.
- ~~A committed Parrot-catalog JSON artifact~~ — only `export_catalog_definition()` in memory (the committed `artifacts/a2ui/viz-core.catalog.json` is viz-core's authored draft, gitignored).
- ~~`catalogVersion` top-level key~~ — `catalog_definition.json` has `additionalProperties: false` and no version field (D12).
- ~~`KPICard.sub|tone|thresholds|tag|target`, `InfoCard.variant|eyebrow|asOf|asOfLabel`, `DataTable.variant|groupBy|measures|pivot|formats|title`, `Chart.centerText|endLabels|rank|thresholds|variant|limit|drill`, `*.interactions`~~ in this repo's schemas.
- ~~A top-level `tone` on `Text`~~ — `Text` is an official Basic primitive (`catalog/basic/spec/catalog.json`: `text`, `variant`, `weight`).
- ~~`parrot.outputs.a2ui.catalog.parrot.guide`, `_interactions`, `catalog._conformance`~~ — new in this spec.

### Edit Sites (Blueprint Anchors)

Verified against: `cbe3083e21`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples/*.json` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | CREATE (generated) | — | — | — |
| `scripts/a2ui/revendor_svelte.py` | CREATE | — | — | — |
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
| `…/catalog/export.py` | MODIFY | `def write_catalog_definition(path: Path, *, catalog_id: str = DEFAULT_CATALOG_ID) -> None:` | `:299` | 1 |
| `…/producer.py` | MODIFY | `"every other component must be reachable from it via child/children."` | `:230` | 1 |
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
- **R2 — Renderer lag on nested grouping.** `groupBy` is declared up to 4 levels (Carlos uses 3–4) but navigator-svelte slices to 2 today (`rich-table.ts:113`). Ship order: renderer's `a2ui-nested-grouping` before any environment gets the new guide; if that slips, set `MAX_GROUP_LEVELS = 2` in `_interactions.py`/`datatable.py` (one constant, schema + guide + validator follow) and re-raise it later. Q2.
- **R3 — Prompt budget.** The guide is appended to every freeform A2UI producer call. `GUIDE_MAX_CHARS` bounds it; the four examples are the bulk — trim whitespace, drop `title`s, never drop an example.
- **R4 — Prose/schema drift.** Mitigated by `test_every_new_prop_and_reaction_is_named` and by deriving the guide's reaction list from `REACTION_NAMES`.
- **R5 — Models ignore a long guide.** The producer retry loop with allowed-prop messages is the safety net (AC7); M4 includes one live-model spot check, run manually and recorded in the Completion Note (no `real_llm` test is added to the contract).
- **R6 — Golden churn.** Only `kpicard`/`infocard` lowered goldens change, only for inputs that use the new props; the byte-identical test guards the rest (AC6).
- **R7 — Cross-repo order is free for the renderer** (it reads every new prop defensively, FEAT-1074 §7), but **not** for agents: do not enable the guide in an environment whose renderer lacks the props, or the agent will author things that render as plain widgets. Rollout order: renderer → ai-parrot → Report Builder palette.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none new (`jsonschema`, `pydantic` already declared; `difflib` is stdlib) |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | enum/threshold value checks only for literal values; bindings are never evaluated | a binding that resolves to a bad value is the renderer's `degrade` | a server-side data-aware validator exists |
| M5 | version in `title` (the document schema forbids a version key) | string-parsed | the upstream `catalog_definition.json` adds a version field |
| M3 | overlay chain computed from `contentId` subtrees statically | cannot see overlays opened by a data-driven `contentId` binding (a binding in `contentId` is rejected as `INVALID_REACTION_ARGS`: it must be a literal id) | dynamic overlay content is requested |

### Coordination with in-flight work (searched 2026-12-03)

- **This repo.** `git branch -r` + a diff of every remote branch against `origin/dev` over `catalog/`: **no open branch touches `catalog/`**; no open PR matches `a2ui`. Merged and relevant: FEAT-667 (KPICard `periods`, interactive card), FEAT-755 (inline routing, `INLINE_COMPONENTS`), FEAT-529 (viz-core catalog + `catalog_header_instructions`), FEAT-473 (derived schemas), FEAT-816 `a2ui-kpi-empty-snapshot-fixes` (approved; touches builders/linked, not `kpicard.py`) — rebase risk is limited to `kpicard.py`/`validate_envelope`, both stable. Specs to keep consistent: `a2ui-v1-structured-outputs` (FEAT-473, still `draft`: its "schema parity by construction" rule is the basis of D10), `inline-a2ui-component-routing` (D14), `infographic-a2ui-display-hints` (FEAT-623: its emitters are in the strict sweep). `sdd/proposals/a2ui-rich-visualizations.brainstorm.md` owns viz-core; this spec only adds the `DEFAULT_CATALOG_ID` branch to `catalog_header_instructions` and never edits viz-core text.
- **navigator-svelte** (read from `origin/dev` @ `9cbe85d07`): FEAT-1074 `a2ui-visual-system-a` v0.2 (this spec = its B3), `a2ui-interaction-model` brainstorm → specs 0–6 (foundation, cross-filter, nested-grouping, master-detail/overlays, chart-drill, URL/tabs, authoring). Mapping: this spec fixes the wire for specs 0, 1, 3, 4, 5 and the `formats`/`groupBy` of 2. Their open questions (row limits, paged grids, URL scope, KPI click vs trend toggle) are untouched here.
- **navigator-report-builder.** B1 (preset), B2 (authoring path accepts the new props — it validates against `export_catalog_definition`, so the re-vendored/exported artifact is its input), B4 (`look` token). Run in parallel by us; this spec's artifact is what B2 consumes.

---

## 8. Open Questions

Recommendations are taken; Juan can overrule any.

- [x] Q1 — Where do `interactions` and reactions live? — *Decided 2026-12-03 (Juan)*: `interactions` a component prop in the catalog; reactions standard `functionCall`s; `event` reserved for the server lane.
- [x] Q1b — `excludeSelf` default and overlay cap. — *Decided 2026-12-03 (Juan)*: `excludeSelf: true`; cap 4.
- [x] D3 — No `crossFilter` shorthand. — *Decided by this spec*: one shape; fewer things to teach and test.
- [x] D8 — Strict props for LLM origin from day one; report-mode then strict-in-tests for deterministic emitters. — *Decided by this spec*: the hard rule requires a failure, and a flag day would break emitters nobody audited.
- [x] D9 — `Text` hints stay in `metadata.extensions`. — *Decided by this spec*: `Text` is an official primitive with a closed schema.
- [x] D10 — `Chart` visual props in `StructuredChartConfig`; `interactions` catalog-only. — *Decided by this spec*: parity by construction without leaking reactions into non-A2UI outputs.
- [x] D12 — Catalog id unchanged, version `1.1.0` in `title`. — *Decided by this spec*: additive change; the document schema has no version key.
- [x] D13 — Guide examples are the golden fixtures. — *Decided by this spec*.
- [ ] Q2 — **Ship `groupBy` at 4 levels or 2?** Recommended: 4 in the schema now, gated by the single `MAX_GROUP_LEVELS` constant; flip to 2 if the renderer's nested-grouping spec is not deployed first (R2). — *Owner: Juan*
- [ ] Q3 — **Stamp surfaces with the catalog version** (`metadata.extensions.parrot_catalog_version`) so a renderer can warn when a surface is newer than itself? Recommended: no (nothing branches on it; older renderers ignore unknown props). — *Owner: Juan*
- [ ] Q4 — **`select` and the data model.** The spec says `select` records a scope/key "readable by renderers that support a detail region" and `openOverlay.context` is readable at `/$overlay/<key>`. The binding path for the selection (e.g. `/$selection/<scope>`) is a renderer decision for the master/detail spec; confirm it so the guide can document it. Recommended: `/$selection/<scope>`. — *Owner: navigator-svelte interaction-foundation spec*
- [ ] Q5 — **Report-mode default for non-LLM origin.** Recommended: log-only until the strict sweep is green in CI, then flip the default to `raise` for TOOL origin in a follow-up. — *Owner: Juan*
- [ ] Q6 — **Implicit `drillInto` for a chart with `drill` and no `pointClick`.** Recommended: yes (documented in the schema); it removes the commonest omission, at the price of one implicit rule. — *Owner: Juan*
- [ ] Q7 — **`openOverlay.contentId` must be a literal id** (no binding) so the depth/cycle check is static. Recommended: yes; per-row content varies through `filters`/`context`, not through the content id. — *Owner: Juan / Carlos (does any dashboard pick the modal content from data?)*
- [ ] Q8 — **Lowered (static) rendition of `sub`/`eyebrow`/`asOf`.** Recommended: keep the text in HTML/PDF/Teams lanes (role-tagged `Text`) so scheduled email reports do not lose content. — *Owner: Juan*
- [ ] Q9 — **Renderer-read, undescribed props deferred** (`DataTable.variant:"map"`, `lat`, `lon`, `mode`, `colorBy`, `popup`, `height`, `maxVisibleRows`). Recommended: describe on demand. — *Owner: Juan*

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (for Juan) | First draft from the brief; decisions D1–D14 and Q2–Q9 taken as recommended |
