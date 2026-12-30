---
title: "A2UI catalog — System A variants and the interaction vocabulary (FEAT 950)"
summary: "Agent-authorable System A props, seven phase-gated interaction reactions, the conformance validator, the guide, the version-locked catalog artifact and the closed-gate rollout."
---

# A2UI catalog — System A variants and the interaction vocabulary (FEAT 950)

## Purpose

FEAT-950 makes the Parrot A2UI catalog (`https://parrot.dev/catalogs/v1`) describe, to an agent, what the
navigator-svelte renderer can do: the System A variants of `KPICard`, `InfoCard`, `DataTable`, `Chart` and `Map`,
and a closed vocabulary of **interactions** (cross-filter, selection, overlays, drill, tabs). The agent learns it
from a generated guide and a version-locked artifact; a conformance validator keeps what it writes inside that
vocabulary.

**The phase gate is open for `cross-filter`.** `ENABLED_FEATURES` is `frozenset({"cross-filter", "filterbar-v2", "nested-grouping"})`
(catalog version `1.5.0`; `1.3.0` when this paragraph was written): a fresh process offers `setFilter` and `clear`, the phase-1 events, the `interactions`
property and `KPICard.aggregate`. TASK-5979 opened it after navigator-svelte FEAT-1075 (PR #2477, merge `48028ce6`)
shipped the renderer interaction tests; the AC18 first-shot measurement was missed and waived by the maintainers on 5 Dec 2026
(`sdd/state/FEAT-950/ac18-waiver.md`). Tests that pin the closed state set `ENABLED_FEATURES = frozenset()` explicitly.

## Public API

- [`parrot.outputs.a2ui.catalog.parrot._interactions`](ref:parrot.outputs.a2ui.catalog.parrot._interactions) — the
  vocabulary, the gate and the seven reaction `FunctionDefinition`s.
- [`parrot.outputs.a2ui.catalog._conformance`](ref:parrot.outputs.a2ui.catalog._conformance) — `validate_components`,
  `strip_unknown_props`, `overlay_chain_issues`.
- [`parrot.models.outputs.MapLayerAggregate`](ref:parrot.models.outputs) — the `MapLayer.aggregate` model
  (FEAT-985), with `MapAggregateHue`, `MapAggregateMeasure` and `MapSplitField`.
- [`parrot.outputs.a2ui.catalog.parrot._interactions.component_offered`](ref:parrot.outputs.a2ui.catalog.parrot._interactions)
  — the component-level gate (`GATED_COMPONENTS`).
- [`parrot.outputs.a2ui.catalog.parrot.narrative.NarrativeComponent`](ref:parrot.outputs.a2ui.catalog.parrot.narrative)
  — the `Narrative` component (FEAT-985, `dashboard-parity`).

### Vocabulary and phases

Seven reactions are defined and registered at import: `setFilter`, `select`, `openOverlay`, `drillInto`,
`selectTab`, `back`, `clear`. **Defined is not offered**: only the reactions of enabled features are exported, named
in `UNKNOWN_REACTION` messages, or accepted by the validator.

| Feature (flag) | Reactions it ships | Events it ships |
|---|---|---|
| `cross-filter` | `setFilter`, `clear` | Chart `pointClick`/`blankClick`, DataTable `rowClick`, KPICard `kpiClick` |
| `selection` | `select` | (no reader until master/detail ships) |
| `tabs` | `selectTab` | - |
| `overlays` | `openOverlay`, `back` | DataTable `cellClick`, Map `featureClick`/`blankClick` |
| `drill` | `drillInto`, `back` | - (needs the chart `drill` property, absent from `StructuredChartConfig`) |
| `nested-grouping` (**open**, FEAT-977) | - | raises `DataTable.groupBy` from 2 to 4 levels |
| `ratio-subtotals` (closed, FEAT-977) | - | the `ratio` measure aggregate; no events |
| `grouped-interactions` (closed, FEAT-977) | - | the `indicator` format and `rowClick` on `variant: grouped` |

`shipped_reactions()`, `max_group_levels()` and `offered_schema()` read `ENABLED_FEATURES` **at call time**: there
are no snapshots, no cached guide, and the structured-output model cache is keyed by the gate. Tests rebind the
gate with the `phase1` / `enable_all_features` fixtures in `tests/outputs/a2ui/conftest.py`.

### `KPICard.aggregate` and the linked-canvas exception

`aggregate = {source, column, fn}` lets a KPI recompute from rows. `source` is a component id (a `DataTable` or
`Chart`) or a data-model path. On an `A2uiCanvas` linked session every widget recomputes under a filter; on a
`ReportSurface` a KPI recomputes **only if it declares `aggregate`**, and a KPI with a literal `value` and no
`aggregate` does not narrow. It is data, not a reaction, so it survives baking. Errors: `AGGREGATE_INVALID`,
`AGGREGATE_SOURCE_DANGLING`.

## Configuration & Parameters

### Severities and the call-site table

Findings are **soft** (cosmetic: unknown prop, out-of-enum literal, inverted thresholds, over-long string,
unknown `Text` extension) or **hard** (interactions, reactions, aggregate, overlay chains). A
`VALIDATION_CONTEXT_INCOMPLETE` finding is a *diagnostic*: the check could not run, which is never reported as
conformance.

| Call site | Cosmetic findings | Hard findings |
|---|---|---|
| `producer.generate_envelope` (LLM) | stripped before validation, returned in `ProducerResult.warnings` (D18) | raise, repair loop, then degrade to text |
| `validate_envelope(...)` default | logged (`props_mode="report"`) | raise |
| `validate_envelope(..., props_mode="raise")` | raise (conformance sweeps, fixtures) | raise |
| inline emitter | stripped at dict level | `allow_interactions=False`: `INTERACTION_NOT_ALLOWED_INLINE` |
| `build_surface` | `props_mode` (default `report`) | `allow_interactions` (default `True`) |

Strip semantics (D18): `strip_unknown_props` drops unknown props, out-of-enum literals, inverted thresholds and
unknown `Text` extensions, truncates over-long strings and `groupBy`, and **never** touches `interactions`,
structural fields or bindings; it never mutates its input.

### Validation context and partial updates

Origin and catalog context are explicit (D23/D24). For an `UpdateComponents` patch, pass the surface's complete
id → component map as `existing_components`: the patch is validated on a **merged view** (target types, cycles
across updates), and origin rules (LLM restrictions) apply to the **incoming components only**, so trusted TOOL
content already on the surface survives an LLM patch. Without it the validator logs
`VALIDATION_CONTEXT_INCOMPLETE` and checks only what it can prove locally. `existing_components` on a
`CreateSurface` is a `ValueError`; creates keep strict root and reference checks.

### The guide and the inline path

`catalog_header_instructions(DEFAULT_CATALOG_ID)` returns `build_guide()` (budget `GUIDE_MAX_CHARS = 9_000`, built
from the enabled phase, examples from `guide_examples.EXAMPLES`). The **inline** path (`PandasAgent` with an
`a2ui_component` hint) never lets the agent author interactions: its prompt says "Never emit `interactions`" and the
forced structured-output model is `component_model(hint, exclude=("interactions",))`.

### Baking and the static lanes

`_bake_component` pops `interactions` before resolving bindings, so ECharts, folium, PDF (raw lanes) and Adaptive
Cards, interactive HTML, SSR HTML (lowered lanes) bake an interactive surface without a `BakeError`.
**Limitation:** an ordinary prop bound to `/$overlay/...` still raises `BakeError` (characterized by
`test_overlay_context_is_not_static_data`); the overlay spec must supply a static fallback or pruning policy before
the `overlays` flag is enabled.

### The catalog artifact, the version lock and the baseline guard

`catalog/parrot/spec/parrot_catalog.json` is generated from the **current gate state** by
`python -m parrot.outputs.a2ui.catalog.export --write <path>` (which also writes the sibling `version.lock`
`{version, schema_sha256}`); `--check` fails on drift. The catalog id never changes: the version rides in the
document `title` (`parrot-catalog@<PARROT_CATALOG_VERSION>`), and the hash covers the document **without** its
title.

`scripts/a2ui/check_catalog_version.py --base-commit <full SHA>` (D25, CI step "Check A2UI catalog version bump" in
`lint-and-registry`) compares the pair with the pair at a trusted baseline commit using read-only git: a changed
hash needs a strictly greater `major.minor.patch`, an equal hash never decreases it, and it fails closed on a
missing object, half a pair, an unavailable or all-zero SHA or a malformed version. It bootstraps only when the
baseline has neither file and the pair is consistent at `1.1.0`. There is no bypass flag.

### Re-vendoring

```bash
python scripts/a2ui/revendor.py --target svelte --path <navigator-svelte checkout> [--render-fixtures]
python scripts/a2ui/revendor.py --target report-builder --path <report-builder> --subdir <FEAT-034 dir>
```

It copies the artifact, the lock, the valid fixtures (rendered from `EXAMPLES`; hand-written ones and the invalid
set are copied from `tests/outputs/a2ui/fixtures/agent_output/`), `expected.json` and the lowered goldens, then
merges a generated block into `SOURCE.md` between `<!-- BEGIN ai-parrot parrot-catalog -->` and
`<!-- END ai-parrot parrot-catalog -->` (replaced on a re-run, everything else untouched). `--target svelte`
also writes `interactions-agent-authored.json`, byte-identical to `valid/cross_filter.json`. The script never runs
git in the target; the target repository commits the result in its own PR. A candidate vendored into a development
checkout is renderer evidence, **not** production enablement.

### FilterBar v2 (`filterbar-v2`)

FEAT-967 puts the full FilterBar v2 descriptor and the column date recipe behind a second lazy gate,
`FILTERBAR_V2 = "filterbar-v2"` in `_interactions.py`. It is **closed** (`ENABLED_FEATURES` does not contain it)
until the explicit gate task, which also needs navigator-svelte FEAT-1078 merged and the source-resolution parity
cases P1–P12 passing against that renderer. While it is closed, everything offered — schemas, instructions, guide,
exported artifact and lock — is byte-identical to the catalog before this feature
(`tests/outputs/a2ui/fixtures/filterbar_gate_legacy.json` is the immutable baseline; it is never rewritten).

**Gate and narrowing.** `FILTERBAR_SCHEMA` carries the full contract; `offered_schema("FilterBar", …)` drops
`FILTERBAR_V2_BAR_PROPS` (`cascade`, `collapsible`, `targets`, `summary`) and swaps the item schema back to
`FILTERBAR_LEGACY_ITEM_SCHEMA` while the gate is closed, and `offered_schema("DataTable", …)` drops
`$defs.TableColumn.properties.dateFormat`. The gate is read at call time. Prose uses numbered gate names:
`⟦filterbar-v2|…⟧` and `⟦!filterbar-v2|…⟧` segments are resolved by `render_instructions`.

**Descriptor.** One flat `filters[]` item (`additionalProperties: false`, `required: ["label"]`) with an
`allOf` of per-`control` rules. `control` is one of `FILTER_CONTROLS`: `chips`, `select`, `checkboxes`, `toggle`,
`dateRange`, `search`. A set control takes `column` and exactly one of `options` or `optionsFrom`; a toggle takes
`column` and `value`; a `dateRange` takes `column` and optionally `boundsFrom`/`param {source, from, to}`; a
search takes `id` and `columns` plus optional `targets`, `placeholder` and `formats`. `optionsFrom`/`boundsFrom`
are `{source?, column?}` (`{}` means "infer"). A `FormatRecipe` is `{date}` (`DATE_RECIPE_PATTERN`: tokens `YYYY`,
`YY`, `M`, `MM`, `D`, `DD`, `MMM`) or `{display}`; the same pattern constrains `DataTable.columns[].dateFormat`.

**Opted-in bars.** A bar is opted in when any filter has `control`, `optionsFrom`, `boundsFrom` or `default`, or the
bar sets `cascade`/`collapsible`/`targets`. `summary` alone is not a trigger. Every hard code below applies only with
the gate open **and** to an opted-in bar; wholly legacy bars keep their legacy behaviour.

**Conformance.** FilterBar joined `STRIP_COMPONENTS`: unknown top-level props and unknown `filters[i]` keys are
dropped with `UNKNOWN_PROP` (every v2 key is unknown while the gate is closed), and `columns[i].dateFormat` is
dropped while closed or, once open, when it does not match the recipe (`INVALID_PROP_VALUE`). Soft keys are removed
before any hard shape check. The hard codes live in `catalog/base.py`:

| Code | Raised in | When |
|---|---|---|
| `FILTER_CONTROL_UNKNOWN` | `_check_filterbar` | `control` is a string outside the enum |
| `FILTER_SHAPE_INVALID` | `_check_filterbar` | an item fails its control's schema |
| `FILTER_KEY_DUPLICATE` | `_check_filterbar` | two filters share a `column` (searches: an `id`) |
| `FILTERBAR_DATE_RANGE_DUPLICATE` | `_check_filterbar` | more than one `dateRange` in a bar |
| `FILTER_TARGET_UNKNOWN` | `_check_filterbar` (cross-component) | a `targets` id is absent (complete state only) or not a Chart/DataTable/KPICard/Map |
| `FILTER_SOURCE_AMBIGUOUS` | `_validate_filter_sources` | inference proves two or more eligible row sets carry the column |
| `FILTER_COLUMN_ABSENT` | `_validate_filter_sources` | the named inline source has rows, none with the column |
| `FILTER_DATE_RANGE_SOURCE` | `_validate_filter_sources` | a `dateRange` source is a derived or `transform.python` lane |

**Sources.** A written `source` is normalised to a bare key the way navigator-svelte does (`/data/<id>` → `<id>`,
`/<key>/rows` → `<key>`, a bare key stays, any other path is unresolvable), then resolved in the order lane →
`dataModel.data.<k>` → `dataModel.<k>.rows`. An unresolvable source, empty rows, unknown lane columns and chart-only
row sets never produce a hard finding. With the gate open `_validate_filter_params` also validates a
`dateRange`'s `param {source, from, to}` against the declared, unlocked parameters (existing `FILTER_PARAM_*`
codes, at most one issue per filter, `from` before `to`). See `sdd/state/FEAT-967/source-parity.md`.

**Lowering and renderers.** `FilterBarComponent.lower` keeps the legacy `ChoicePicker` shape and adds internal
metadata: `parrot_filter_control` and `parrot_filter_descriptor` on a v2 child and `parrot_filterbar_props` on the
`filter-bar` Row of an opted-in bar. Presence of `optionsFrom` in the descriptor — not an empty `options` list —
means derived options. `interactive_html.py` implements simple literal set controls and toggles and degrades the
rest (one record per degraded filter); a bar with `targets`, `cascade`, `collapsible` or `summary: false` is
degraded whole, so a scoped bar never filters document-wide. `ssr_html.py` (and PDF) keep one static summary line
and say `not applied` for set controls with unsupported semantics rather than showing a configured default.

**Shared golden.** `EXAMPLES["filterbar_derived"]` carries navigator-svelte FEAT-1078's golden FilterBar verbatim.
`revendor.py --target svelte` writes it to `__fixtures__/filterbar-derived.json` and refuses (exit 1, nothing
written) when a different file is already there.

## Catalog 1.5.0 (FEAT-977, the legacy-report author fidelity)

One release (`parrot-catalog@1.5.0`) adds the vocabulary the legacy reports need. Everything is optional and ungated
except where a gate is named: an older renderer ignores the new props and draws the plain version. Snippets are
copied from `guide_examples.EXAMPLES`.

### Nested grouping (open)

`nested-grouping` is now in `ENABLED_FEATURES` after navigator-svelte FEAT-1081 (PR #2479, merge `ec82a7801`)
renders up to four levels. `max_group_levels()` returns 4, `groupBy` accepts four columns (a fifth is truncated with
`INVALID_PROP_VALUE`), and `EXAMPLES["nested_grouped_table_3"]` is printed in the default guide.

```json
{"variant": "grouped", "groupBy": ["region", "state"], "measures": [{"field": "revenue", "aggregate": "sum"}]}
```

### Ratio measures (`ratio-subtotals`, closed)

A grouped measure may be `{field, aggregate: "ratio", numerator, denominator}`: rows show their own `field`;
subtotals and the total are Σnumerator / Σdenominator (a margin of 100/1000 and 80/200 is 15 % for the group, not
the 25 % mean). `_check_measures` drops a ratio measure (soft `INVALID_PROP_VALUE`, `measures.<i>`) when the gate is
closed, the variant is not `grouped`, an operand names neither a column nor another measure's `field`, or
`numerator`/`denominator` sit on a non-ratio measure. While closed, `offered_schema` hides `ratio`, `numerator`
and `denominator`, so the artifact does not carry them.

```json
{"field": "margin", "aggregate": "ratio", "numerator": "ebitda", "denominator": "revenue", "label": "Margin %"}
```

### Compact numbers (`notation`, `signDisplay`, Chart `valueFormat`)

`KPICard` and `Chart` take `notation` (`full` default | `compact`) and `signDisplay` (`auto` default | `always`);
`Chart` also takes `valueFormat` (`number` | `currency` | `percent`, percent values are ratios). The compact rule is
fixed and not configurable: |v| >= 1,000,000 prints two decimals and `M` (`$5.46M`), |v| >= 1,000 prints one decimal
and `K` (`$193.9K`), below that whole numbers; percent is never compacted. `signDisplay: "always"` prints `+` on
positives (`+$110.6K`). Accounting parentheses are the System A look, not catalog vocabulary. The Chart fields live on
`StructuredChartConfig` (`value_format`, `notation`, `sign_display`) and are derived into `CHART_SCHEMA`.

```json
{"id": "variance", "component": "KPICard", "label": "Variance", "value": 110619, "format": "currency",
 "notation": "compact", "signDisplay": "always"}
```

### Chart styling (`pointLabels`, `seriesStyles`, `colorBy`)

`pointLabels` is `true` (a label on every point) or `"last"`; `seriesStyles` maps a y column to `{line: solid | dashed
| dotted}` (`ChartSeriesStyle`, unknown keys rejected); `colorBy` is `series` (default) or `category`.

```json
{"id": "trend", "component": "Chart", "type": "line", "x": "month", "y": ["actual", "budget"],
 "pointLabels": true, "seriesStyles": {"budget": {"line": "dashed"}}}
```

### Section banner

`InfoCard` `variant: "banner"` is a full-width section title strip, any number per page (unlike `hero`, once and
first); `asOf`/`asOfLabel` apply. An older renderer shows the default card.

```json
{"id": "banner", "component": "InfoCard", "variant": "banner", "title": "Actuals as of October 2026"}
```

### Hero title style (`titleStyle`)

(catalog 1.7.0) `InfoCard.titleStyle` picks the hero title face: `plain` (the page's sans heading, upright,
no underline) or `editorial` (serif, italic, bold, underlined). Omitted means `plain` under System A, so producers set it only for an editorial source.
Of the legacy 89 dashboards, 14 use the editorial face and 75 the plain one. It only applies to `variant: "hero"`; an
invalid value is dropped with `INVALID_PROP_VALUE`. The renderer is navigator-svelte FEAT-1086.

```json
{"id": "hero", "component": "InfoCard", "variant": "hero", "title": "Labor Billing", "titleStyle": "editorial"}
```

### Hero logo (`logo`)

`InfoCard.logo` is `"tenant"` or `"none"` (omitted = none) and applies to `variant: "hero"` only. `"tenant"` shows the
program's logo — the same image as the app header (`clients/<slug>/branding/sidebar.png` on the CDN, then the legacy
host) — at the left of the title, with a thin separator. The agent never supplies a URL; an invalid value (a URL
included) is dropped with `INVALID_PROP_VALUE`. The renderer is navigator-svelte FEAT-1089 M4; a share link hides the
logo until report-builder carries the program in the share payload.

```json
{"id": "hero", "component": "InfoCard", "variant": "hero", "title": "Directory", "logo": "tenant"}
```

### Client-side paging and row count (`pageSize`, `showCount`)

`DataTable.pageSize` is an integer from 10 to 1000 with no default: the table shows the first N rows with **Show more**
(adds `pageSize` rows) and **Show all**, and the page resets when the filtered rows change. `showCount` (boolean,
default `false`) always shows `Showing N of M` (N on screen, M after filters) and is implied by `pageSize`. Both are
presentation-only and ignored on a server-capped table (`truncated`/`totalRows` set). The renderer is navigator-svelte
FEAT-1089 M7.

```json
{"id": "hires", "component": "DataTable", "columns": [{"name": "name"}], "data": {"path": "/hires"}, "pageSize": 300}
```

### Map bubbles (`sizeField`, `colorField`)

A `MapLayer` may set `sizeField` (a numeric column; radius ~ sqrt(value)) and `colorField` (a categorical column;
one palette colour per value, legend drawn by the renderer). A name that is not one of the layer's `columns`, or a
non-numeric `sizeField`, is dropped with `INVALID_PROP_VALUE` (`layers.<i>.sizeField`). `Map` is not in
`STRIP_COMPONENTS`, so `_check_map_layers` is called from `_analyze` directly. The static summary appends
`size=<field>` / `colour=<field>`.

```json
{"layer": "states", "dataShape": "rows", "labelField": "state", "sizeField": "headcount", "colorField": "region"}
```

### Map regions (`map-regions`, closed)

A `MapLayer` may name renderer-provided geometry with `regions` ('us-states' | 'ca-provinces'). Its rows carry only a
region code in `regionField`; colour comes from `valueField` (numeric, `colorScale` 'blues' | 'heat', renderer default
'blues') or from `colorField` (categorical). The model fields are `MapLayer.regions`, `region_field` (`regionField`),
`value_field` (`valueField`) and `color_scale` (`colorScale`). `regions` set means the layer's rows are regions:
`regionField` is required and `dataShape` must be 'rows'. Python does not validate the codes (USPS 2-letter code or
state name; for Canada the 2-letter postal abbreviation or province name): they live in data rows, and the renderer
counts unmatched rows. No geometry is sent from Python.

The gate is `_interactions.MAP_REGIONS` ("map-regions"), closed until navigator-svelte FEAT-1091 renders the props;
`_interactions.MAP_REGION_PROPS` lists the four camelCase props it hides. While closed, `offered_schema("Map")` strips
them from `$defs.MapLayer`, so the exported artifact is unchanged, the instruction sentence is hidden, and conformance
drops each one with `UNKNOWN_PROP` (`layers.<i>.<key>`, action `dropped`).

With the gate open, `_check_map_regions` applies these rules, one `INVALID_PROP_VALUE` finding per drop
(`layers.<i>.<key>`):

| Situation | Dropped |
|---|---|
| `regions` without a valid `regionField` (not a column), or `dataShape` other than 'rows' | all four region props (one finding, on `regions`) |
| `regionField` without `regions` | `regionField` |
| `valueField` not a numeric (`integer`/`number`) column | `valueField` |
| `colorScale` outside 'blues'/'heat' (non-binding) | `colorScale` |
| `valueField` and `colorField` both set | `colorField` (`valueField` wins) |
| `sizeField` on a region layer | `sizeField` (regions are not markers) |

Binding values are never judged. The Map checks (`_map_field_problem`, `_check_map_layers`, `_check_map_regions`) live
in `catalog/_conformance_map.py`; `_conformance.py` re-exports `_check_map_layers`. The static summary appends
`regions=<kind>` / `value=<field>`. The fixture-only example is `map_regions_choropleth` (`requires: map-regions`).

```json
{"layer": "states", "dataShape": "rows", "regions": "us-states", "regionField": "state",
 "valueField": "claims", "colorScale": "heat"}
```

### Photo gallery (`PhotoGallery`)

`PhotoGallery` (`parrot.outputs.a2ui.catalog.parrot.photogallery`) shows a captioned photo grid bound to dataset rows, the way
`DataTable` is bound: `data` is a `{"path": "/pointer"}` binding to the rows and `urlField` names the url column. It serves
dashboards that list photos from a query (compliance gallery, marketing 360, field execution report). It is a new
parrot component, never props on the basic `Image` (that mirrors the vendored official catalog). It is display-only and
ungated (no feature gate, no event); it is in `STRIP_COMPONENTS`, so unknown props are stripped and reported as `UNKNOWN_PROP`.

| Prop | Meaning |
|---|---|
| `data` (required) | Binding to the row set |
| `urlField` (required) | Column holding the image url |
| `title` | Heading text |
| `captionField`, `subtitleField`, `groupField` | Labels; `groupField` adds section headers, input order kept |
| `detailFields`, `analysisField` | `[{field, label?, format?}]` and a markdown column for the lightbox pane (sanitised by the renderer) |
| `pageSize` | Photos shown (default 24) |
| `lazy`, `concurrency` | `viewport` (default) or `sequential`; `concurrency` 1-6 (default 2) applies to `sequential` only |
| `thumbAspect` | `1:1`, `4:3`, `3:4`, `16:9` |
| `lightbox`, `zoom` | Booleans, default true |

`urlField` values are absolute `http(s)` urls in v1; the catalog does not validate the url shape and the renderer refuses
anything else (a proxy for private storage is a follow-up). `lazy` and `concurrency` are renderer hints; the lightbox and zoom
are rendered by navigator-svelte (its existing `Lightbox` with `zoomable`).

The Basic Catalog lowering is a `Column` (`parrot_variant: "photo-gallery"`): an optional title `Text`, then for the first
`pageSize` rows a `Column` of `Image` (`fit: "cover"`, `variant: "mediumFeature"`) plus a caption `Text`, tagged
`parrot_role: "photo"`, in input order. Rows whose url is empty or not a string are skipped (not counted toward `pageSize`),
and a binding that does not resolve lowers to the title plus a `parrot_role: "empty"` `Text`. The guide carries one
`PhotoGallery` variant line; the `photo_gallery` example is fixture-only.

```json
{"id":"g","component":"PhotoGallery","data":{"path":"/photos"},"urlField":"photo_url","captionField":"store","lazy":"sequential"}
```

### Indicator format and grouped `rowClick` (`grouped-interactions`, closed)

`formats[column] = {kind: "indicator", up?, down?}` draws ▲ on a positive leaf value and ▼ on a negative one (tones
`good|warn|bad|neutral`, defaults up=good, down=bad; blank on group and total rows). With the gate open a
`variant: "grouped"` table may also declare `interactions.rowClick`; pivot and server-paged tables still emit
nothing. Event contract: on a group row `/$event/row` holds only the group columns down to the clicked level, on a
leaf row the whole row, so `/$event/row/region` works on both. While closed the validator behaves exactly as before:
the indicator entry is dropped (`INVALID_PROP_VALUE`) and a grouped `rowClick` is `EVENT_NOT_EMITTED_BY_VARIANT`.
Instruction prose uses conjunctions such as `⟦cross-filter+!grouped-interactions|…⟧` (`render_instructions` accepts
`+`-joined terms).

```json
{"formats": {"variance": {"kind": "indicator", "up": "good", "down": "bad"}},
 "interactions": {"rowClick": {"functionCall": {"call": "setFilter",
   "args": {"column": "region", "values": [{"path": "/$event/row/region"}]}}}}}
```

## Catalog 1.9.0 (FEAT-985: coverage, report and dashboard parity — open)

FEAT-985 adds the props a coverage map, a report table/donut and a dashboard need, behind **three gates**:
`map-parity`, `report-parity` and `dashboard-parity`, **open since parrot-catalog 1.9.0** (one `ENABLED_FEATURES`
change plus one regeneration, D19, carried out by FEAT-1091 TASK-6853 together with `thermometer-targets` and
`category-tiles`). While a gate is closed (the 1.8.0 state the closed-path tests pin) the exported artifact, its lock
and every instruction text are byte-identical to 1.8.0: `offered_schema` strips each prop (and the `$defs` / enum
values they add), conformance drops each one as `UNKNOWN_PROP`, and the `⟦gate|…⟧` guide segments are hidden. **No prop takes a colour value**: colours
are tenant theme roles (primary / neutral / categorical / intensity / positive / negative). `categoryColors` is
**refused** by design: it is in no schema and conformance drops it as `UNKNOWN_PROP` in every phase.

The gates nest through `_interactions._GATE_REQUIRES`, read at call time by `_gate_open(feature)`: `map-parity` needs
`map-regions`; `dashboard-parity` needs `map-parity` and `report-parity`. `render_instructions` resolves each term with
`_gate_open`, so a `⟦map-parity|…⟧` segment hides exactly like the props.

### Map parity (`map-parity`, open (1.9.0); requires `map-regions`)

`MapLayer` gains `label`, `category_order` (`categoryOrder`, ≤ 64 strings), `neutral_values` (`neutralValues`, ≤ 8),
`intensity_field` (`intensityField`, a numeric 0..1 column lightening/darkening each region's hue), `marker_shape`
(`markerShape`, 'dot' | 'flag'), `toggle` (layer-control checkbox), `visible` (initial visibility of a toggle layer) and
`aggregate` (`MapLayerAggregate`). `StructuredMapConfig` gains `legend_placement` (`legendPlacement`, 'overlay' | 'side'),
`base_layer_attribution` (`baseLayerAttribution`, plain text ≤ 200 chars) and `framing` ('geo' | 'us-ca-insets'). The
gate constants are `MAP_PARITY`, `MAP_PARITY_LAYER_PROPS` and `MAP_PARITY_MAP_PROPS`; while closed the strip also removes
the `$defs` `MapAggregateHue`, `MapAggregateMeasure` and `MapLayerAggregate`.

`aggregate` re-derives a region layer from rows: `{hue: {field, weight?}, measures: {name: {aggregate: sum | ratio |
countDistinct, field | numerator/denominator}}}`. With a valid `aggregate`, `colorField`, `intensityField`, `valueField`,
`labelField` and every `{name}` of `tooltipTemplate` resolve against `{regionField, regionName, hue.field} ∪ measures`
instead of the row columns (`regionField` and the aggregate's own fields still name row columns). A malformed entry
drops the whole prop (G5); a measure named like `regionField`'s value, `regionName` or `hue.field` is a *collision* and
drops only that measure.

The D6 filter rule **replaces** "page and overlay filters do not narrow the map" once the gate opens: a page `FilterBar`
narrows a Map only when it lists the Map in `targets`, and then each layer whose rows carry the filter's column (others
untouched); overlay filters follow the same rule. While the gate is closed the old sentence stays (`⟦overlays+!map-parity|…⟧`).

### Report parity (`report-parity`, open (1.9.0))

`StructuredChartConfig` gains `category_order` / `neutral_values` (same caps), `legend_position` (`legendPosition`,
'bottom' | 'right'), `series_domain` (`seriesDomain`, the category column the `y` series come from) and widens
`point_labels` to `true | 'last' | 'value-pct'` (while closed the enum is restored to the 1.8.0 `const` form).
`DataTable` gains measure `decimals` (integer 0-4), `groupSort` ({by: a measure `field` or 'label', dir}), `totalRow` and
`totalLabel` (≤ 40 chars). `totalRow` is the grand-total row switch and is unrelated to `totalRows`, the server row
count. The gate constant is `REPORT_PARITY`; the helpers `_check_report_table` and `_check_chart_parity` live in
`_conformance.py`.

### Dashboard parity (`dashboard-parity`, open (1.9.0); requires both)

- `KPICard.sparkline` ('bars' | 'line'; needs `series`) — the gate's schema marker.
- `StructuredChartConfig.tone` (`primary | neutral | positive | negative`, single-series non-category charts only) and
  `legend_values` (`legendValues`: 'value' | 'pct' | 'value-pct', pie/donut only).
- `DataTable` pivot v2: `pivot.measures` (1-6 `{field, label, format?, decimals?}`, exclusive with `pivot.measure`; with
  it `pivot.required` is `["column"]`, `sort`/`mutedRows` are dropped and the pivot emits no `rowClick`), `pivot.delta`
  (`{label ≤ 40, higherIsBetter?}`), top-level `totalColumn`, `totalRow` / `totalLabel` also on pivots, `variant:
  "compare"` with `compare` (`{key, column, measures (1-6), defaultA?, defaultB?, sort?: absDelta | key}`). A pivot with
  `rows` and a single `measure` emits `rowClick`. Closed, the schema is exactly 1.8.0's (`pivot.required` is
  `["rows", "column", "measure"]`, no `compare` variant).
- Map: `MapLayer.tone` ('primary' | 'positive' | 'negative'), `split_fields` (`splitFields`, 2-4 `MapSplitField`
  `{field, label ≤ 40}` numeric bands per region) with `split_domain` (`splitDomain`), `framing` 'us-insets' (US states
  only, no `baseLayer`), and `labelField` on region layers in an insets framing. `splitFields` is exclusive with
  `colorField`, `valueField`, `intensityField` and `tone`; it needs an insets framing and a `splitDomain`.
- `openOverlay` takes `subtitle` and `size` ('narrow' | 'wide'). While closed they are stripped from the exported args
  and a producer that still sends them gets a **soft** `UNKNOWN_PROP` drop (never a hard `INVALID_REACTION_ARGS`).
- The component-level gate: `_interactions.GATED_COMPONENTS` maps `Narrative` to `DASHBOARD_PARITY` and
  `component_offered(name)` is read by `export`, `catalog_instructions` and `_component_exists`. While closed, `Narrative`
  is absent from the export and the guide and an envelope using it fails with `UNKNOWN_COMPONENT`.
- `Narrative` (`parrot.outputs.a2ui.catalog.parrot.narrative`): display-only; static `sections`
  (`{heading ≤ 120, tone, paragraphs, bullets}`, plain text) or an `agent` ({sections 1-12 `{label, instruction}`,
  instructions, concurrency, retry, retryDelayMs, context, contextFrom, restrictions, exportFileName, generateLabel,
  periodLabel}) that the renderer runs **only** when the viewer presses Generate. The catalog names no agent, URL or
  credential. Static surfaces lower to a `Column` of plain `Text` nodes.

### Validation of the parity props

Closed, each prop below is one `UNKNOWN_PROP` finding (nested paths such as `measures.0.decimals`); open, each drop is
one `INVALID_PROP_VALUE` finding with `action: "dropped"` (bindings are never judged).

| Prop | Dropped (open gate) when |
|---|---|
| `categoryOrder` / `neutralValues` | not a list of unique non-empty strings, over 64 / 8, or no `colorField` / `splitFields` (Chart: no category-coloured marks or series) |
| `intensityField` | no `regions`, no `colorField` / `tone`, `valueField` set, or not numeric among the exposed names |
| `markerShape` | on a region layer or outside 'dot' / 'flag' |
| `visible` / `toggle` / `label` | `visible` without `toggle: true`; wrong type |
| `aggregate` | no `regions`, malformed, or a field naming no row column (whole prop); a colliding measure (that measure only) |
| `colorField` / `valueField` / `labelField` / `tooltipTemplate` with `aggregate` | name outside the aggregated names |
| `legendPlacement` / `baseLayerAttribution` / `framing` | out of enum; attribution without `baseLayer`, > 200 chars or containing `<` / `>`; an insets framing with a `baseLayer` or a layer without `regions` ('us-insets': not `us-states`) |
| `tone` / `splitFields` / `splitDomain` / region `labelField` (Map) | see the rules above; `splitFields` + `splitDomain` drop together with one finding |
| Chart `seriesDomain`, `tone`, `legendValues` | fewer than 2 `y` series; multi-series or category-coloured chart; not pie/donut |
| DataTable `decimals`, `groupSort`, `totalRow`, `totalLabel` | out of range / unknown `by` / wrong type; `groupSort` off `variant: grouped`; totals off grouped (pivot needs `dashboard-parity`) |
| pivot `measures`, `delta`, `totalColumn`, `compare`, `variant: compare` | see the pivot v2 rules; `variant` 'compare' without `compare` drops `variant`; a pivot with neither `measure` nor `measures` is reported with `action: "kept"` |
| `openOverlay` `subtitle` / `size` | closed only: soft `UNKNOWN_PROP`; open: `size` outside 'narrow' / 'wide' is a hard `INVALID_REACTION_ARGS` |
| `Narrative` | closed: `UNKNOWN_COMPONENT`; open: sections over 24 truncated, a section over its caps dropped, `tone` outside the roles dropped, `agent` dropped on a malformed `sections` entry (other `agent` keys dropped one by one) |

The checks live in `catalog/_conformance_map.py` (`_check_parity_layer`, `_check_layer_aggregate`, `_check_dashboard_layer`,
`_check_parity_map`) and `catalog/_conformance.py` (`_check_report_table`, `_check_chart_parity`, `_check_pivot_v2`,
`_check_dashboard_props`, `_strip_overlay_extras`); the Narrative caps are `narrative._check_narrative`.

### Fixture-only examples

An `EXAMPLES` entry may carry `"guide": False`: it is still validated by every example test and written to `valid/`
by `revendor.py` (with its `requires`), but `_examples_section` never prints it. The full guide is within 58
characters of `GUIDE_MAX_CHARS` (10,500), so the six 1.5.0 examples (`ratio_subtotals`, `compact_notation`,
`chart_styling`, `section_banner`, `map_bubbles`, `grouped_indicator_click`) stay out of the agent's prompt. `map_regions_choropleth` (FEAT-982,
`requires: map-regions`) is fixture-only too.
The ungated `photo_gallery` example is fixture-only too.
`ratio-subtotals` and `grouped-interactions` are opened later by a one-line `ENABLED_FEATURES` change once
navigator-svelte computes Σn/Σd and emits group-row clicks.

### Thermometer targets (`thermometer-targets`, open (1.9.0); requires `micro-charts`)

FEAT-1091. Three Chart props that only mean something with `variant: "thermometer"`: `targetField` (the column holding
each category's target, same unit as `y`; a ratio when `valueFormat` is `percent`), `categoryHeader` (draw the `x`
labels as a descriptive bar above the tubes) and `targetStrip` (a Target / Delta strip under the tubes; needs
`targetField`). The gate is `THERMOMETER_TARGETS` in `_interactions.py`, with `THERMOMETER_TARGET_PROPS`; it requires
`micro-charts` through `_GATE_REQUIRES`, because the thermometer variant itself is behind that gate.

- **Closed:** `offered_schema` pops the three props, so conformance drops them as `UNKNOWN_PROP`.
- **Open:** `_check_thermometer_targets` soft-drops (`INVALID_PROP_VALUE`) the props off `variant: "thermometer"`, and
  `targetStrip` without `targetField`. Findings are soft; nothing fails hard.

### Category tiles (`category-tiles`, open (1.9.0))

FEAT-1091. `variant: "tiles"` draws one tile per `x` with the sum of `y` and an icon. Props: `iconMap` (`x` value ->
icon name `<prefix>:<name>`, e.g. `lucide:briefcase`, at most 64 entries), `defaultIcon` (same pattern, for values
missing from `iconMap`) and `totalTile` (`true`, or a string for the label of a highlighted total tile). Icon names
only: the props never carry a colour value. The gate is `CATEGORY_TILES`, with `CATEGORY_TILE_PROPS` and
`CATEGORY_TILE_VARIANTS`.

- **Closed:** `offered_schema` drops the `tiles` enum value and the three props.
- **Open:** `_check_category_tiles` soft-drops the props off `variant: "tiles"` and any icon name that is not
  `<prefix>:<name>` (or an `iconMap` over 64 entries). `StructuredChartConfig` validates the same patterns.
- **Click exception:** every other `variant` emits no point clicks (`_variant_problem` refuses `pointClick` on it),
  but `tiles` is the one variant that does emit `pointClick` (for example `openOverlay` with the people list), while
  `category-tiles` is open.

Both gates were opened together with the three FEAT-985 gates by the catalog 1.9.0 regeneration (FEAT-1091 TASK-6853),
after navigator-svelte FEAT-1171 rendered them; the closed path is still tested by pinning the 1.8.0 gate set.

## Section cards, head icon and note, ledger share total, split click (FEAT-1095, catalog 1.10.0)

FEAT-1095 adds five independent gates in `_interactions.py`. `parrot-catalog` **1.10.0** opens all five in one
`ENABLED_FEATURES` bump and `export --write` regeneration, now that `navigator-svelte` renders every piece; the
closed-state notes below describe a gate turned off, as the gate tests do. Presentation
props are hand-added to the component schemas (`_head.py`, `section.py`, `datatable.py`) rather than the
`Structured*Config` models, stripped by `offered_schema` while closed, and checked with soft findings only in
`_conformance.py`. None of the additions accept a colour value.

### Section cards (`section-cards`)

`Section` (`parrot.outputs.a2ui.catalog.parrot.section.SectionComponent`, gate `SECTION_CARDS = "section-cards"` in
`GATED_COMPONENTS`, registered in `STRIP_COMPONENTS`) is a display-only card container placed on the grid like any
widget; it declares no events. Props: `title` (required, `maxLength: 80`), optional `icon` and `meta` (via
`head_props_schema()`), and `children` (required, 1–8 component id strings; `allowed_children = ["Chart", "DataTable",
"KPICard", "Row"]`, so nested `Section`s fail with `UNALLOWED_CHILD` and missing ids fail with `DANGLING_CHILD`). List
each child in at most one `Section`.

- **Closed / open:** while closed, `component_offered("Section")` is `False`, omitting `Section` from the exported
  artifact, the guide and LLM validation (`UNKNOWN_COMPONENT`). When open, `SectionComponent.lower()` emits
  `Card(id=section.id, metadata.extensions={parrot_variant: "section", parrot_icon?: icon}) > Column > [Text(title,
  parrot_role="title"), *child_ids]`; `BasicNode.children` accepts plain id strings that `to_components()` passes
  through verbatim without walking or copying them (`meta` is not lowered).
- **Renderer:** draws one card with a shared section head and lays out the referenced widgets inside (a `Row` of
  `KPICard`s stacks one per line on phones and forms a horizontal KPI row from `sm` up), while inner charts and tables
  keep their own data, interactions, menus and subtitles.

```json
{"id": "coverage", "component": "Section", "title": "Coverage", "icon": "tabler:map-pin",
 "meta": {"template": "{value} stores", "aggregate": {"source": "retailers", "column": "stores", "fn": "sum"}},
 "children": ["coverage_bars", "retailers"]}
```

### Head icon chip (`head-icon`)

Gate `HEAD_ICON = "head-icon"` across `HEAD_PROP_COMPONENTS = ("Chart", "DataTable", "InfoCard", "Section")`. Prop
(`HEAD_ICON_SCHEMA` in `parrot.outputs.a2ui.catalog.parrot._head`): `icon`, an iconify name matching
`^[a-z0-9-]+:[a-z0-9-]+$` (`<prefix>:<name>`, never a colour; `KPICard.icon` keeps its existing free-form schema).

- **Closed / open:** `offered_schema` pops `icon` while closed; `_check_head_props` soft-drops (`INVALID_PROP_VALUE`)
  `icon` when closed or when its value does not match `_ICON_NAME_RE`.
- **Renderer:** renders a themed icon chip beside the card or section title using the surface's theme roles.

```json
{"id": "survey_chart", "component": "Chart", "type": "bar", "x": "rating", "y": ["responses"],
 "title": "Attendee Survey", "icon": "tabler:star"}
```

### Head data-driven note (`head-meta`)

Gate `HEAD_META = "head-meta"` across `HEAD_PROP_COMPONENTS` (`Chart`, `DataTable`, `InfoCard`, `Section`). Prop
(`HEAD_META_SCHEMA` in `parrot.outputs.a2ui.catalog.parrot._head`): `meta = {template, aggregate?}`. `template`
(required, non-empty string, `maxLength: 40`) may use `HEAD_PLACEHOLDERS` — `{value}`, `{rows}` and `{shown}`.
`aggregate = {source?, column, fn}` reuses `KPICard.aggregate`'s `fn` enum (`sum`, `count`, `avg`, `min`, `max`,
`countDistinct`); `source` names a surface component id or a `/path` pointer (defaults to the component's own rows, and
is required on `Section` because a section has no rows).

- **Closed / open:** `offered_schema` pops `meta` while closed; `_check_head_props` soft-drops `meta`
  (`INVALID_PROP_VALUE`) when closed, when `template` is empty or over 40 characters, uses an unknown placeholder, uses
  `{value}` without `aggregate`, has an empty `aggregate.source`, or sits on a `Section` without `aggregate.source`.
- **Renderer:** evaluates the note from the filtered rows so it updates with cross-filters and `FilterBar` selections:
  `{value}` formats `en-US` with thousands separators and at most 2 decimals, `{rows}` is the post-filter integer row
  count, and `{shown}` is the on-screen row count of a paged table (else `{rows}`). If the aggregate is null (missing
  or non-numeric column, or `sum`/`avg` over zero rows), the renderer omits the whole note instead of printing `NaN`.

```json
{"id": "retailers", "component": "DataTable", "title": "Direct Coverage by Retailer", "pageSize": 10,
 "columns": [{"name": "retailer"}, {"name": "completed", "type": "integer"}], "data": {"path": "/retailers"},
 "meta": {"template": "Top {shown} of {value}", "aggregate": {"column": "completed", "fn": "sum"}}}
```

### Ledger total label and share-of-total column (`ledger-share-total`)

Gate `LEDGER_SHARE_TOTAL = "ledger-share-total"`. Widens `DataTable.totalLabel` (string, `maxLength: 40`) to
`style: "ledger"` tables (a ledger keeps its default `totalRow: true`), and adds `TableColumn.shareOf`
(`$defs.TableColumn.properties.shareOf`, string naming another numeric column of the table).

- **Closed / open:** while closed, `offered_schema("DataTable")` strips `TableColumn.shareOf`, `_check_share_of` drops
  incoming `shareOf` (`UNKNOWN_PROP`), and `_check_report_table` rejects `totalLabel` on ungrouped ledgers
  (`INVALID_PROP_VALUE`). When open, `_check_share_of` soft-drops `shareOf` (`INVALID_PROP_VALUE`) if the table is
  neither `style: "ledger"` nor `variant: "grouped"`, or if `shareOf` names itself, a missing column, or a column whose
  `type` is not `integer`/`number`.
- **Renderer:** labels the ledger total row with `totalLabel`, ignores any raw data values in a `shareOf` column,
  computes each cell as `row[base] / Σ base` across the rows **after filters** as a percentage, and prints `100%` in
  the total cell even when rounded cells add to 99% or 101% (other percent columns remain unsummed).

```json
{"id": "retailer_ledger", "component": "DataTable", "style": "ledger", "totalLabel": "Total",
 "data": {"path": "/retailers"},
 "columns": [
   {"name": "retailer", "type": "string", "title": "Retailer"},
   {"name": "completed", "type": "integer", "title": "Total"},
   {"name": "pct", "type": "number", "title": "% to Total", "shareOf": "completed"}
 ]}
```

### Split-bar segment click (`split-click`)

Gate `SPLIT_CLICK = "split-click"`. Allows `interactions.pointClick` on `Chart` `variant: "split"` (for clickable chart
types in `POINT_CLICK_CHART_TYPES`), mirroring the `category-tiles` click exception in `_variant_problem`. `blankClick`
and `drill` remain refused on `variant: "split"`.

- **Closed / open:** while closed, `pointClick` on `variant: "split"` fails conformance with
  `EVENT_NOT_EMITTED_BY_VARIANT`; when open, `pointClick` is accepted while `blankClick` (`EVENT_NOT_EMITTED_BY_VARIANT`)
  and `drill` (`DRILL_INVALID`) stay rejected.
- **Renderer:** emits one `pointClick` per clicked non-zero segment (and per legend item), setting `/$event/category`
  to the segment label (the row's `x` value, or the series name when one row is split across `y` series) and
  `/$event/value` to the segment value.

```json
{"id": "events_split", "component": "Chart", "type": "horizontalBar", "variant": "split",
 "x": "status", "y": ["events"],
 "interactions": {"pointClick": {"functionCall": {"call": "openOverlay",
   "args": {"contentId": "events_by_retailer", "title": "Events by Retailer",
            "filters": [{"column": "status", "values": [{"path": "/$event/category"}]}]}}}}}
```

## Usage Examples

```python
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog.base import ProducerOrigin

# Strict check (cosmetic findings raise too), as the conformance sweeps do:
validate_envelope(envelope, origin=ProducerOrigin.LLM, props_mode="raise")

# A patch validated against the surface it targets:
validate_envelope(update, origin=ProducerOrigin.LLM, existing_components=surface_components)
```

Opt-in first-shot measurement (never in CI): `PARROT_MEASURE_LLM=<provider:model> python
scripts/a2ui/measure_first_shot.py --features cross-filter`; `--dry-run` exercises the script offline.

## Gotchas

- **Enablement evidence (AC18).** Before a phase is offered in a production artifact the completion note must link
  the matching renderer commit, the enabled flags, passing interaction-state tests (chart/table/KPI events,
  click-again clear vs toggle, blank-click clear, `excludeSelf`, targets, linked KPI recomputation, FilterBar
  preservation) **and** a first-shot measurement of at least 70 % attempt-1 validity on interaction surfaces. A
  zero-degrade render is not enough; missing evidence blocks rollout even when this repository's tests are green.
- Changing the schema without bumping `PARROT_CATALOG_VERSION` and regenerating the pair fails the baseline guard
  and the freshness test; opening the gate (TASK-5979) regenerates the artifact open.
- A `setFilter` `targets` id that does not exist is a runtime no-op, but a `targets` id of the wrong type is
  `INTERACTION_TARGET_TYPE`.
- `Chart` `drill` is not an agent-authorable property; the deferred drill fixtures use a test-only property added
  by `enable_all_features`.
- **The FEAT-985 gates nest.** Opening `dashboard-parity` alone offers nothing: `_gate_open` also needs `map-parity`
  and `report-parity` (and `map-parity` needs `map-regions`).
- **DataAgent sees the new Chart fields regardless of gates.** `bots/data.py` builds `StructuredChartConfig` directly, so
  its model gets `categoryOrder`, `tone`, ... even while closed; the catalog strip and conformance are what hide them.
- The FEAT-985 release opened all three gates together with the 1.9.0 regeneration (D19); `Narrative` is offered and
  validated since 1.9.0 (a catalog pinned to the 1.8.0 gate set again hides it).

## Related

- [A2UI v1](a2ui-v1.md) — the wire protocol and the catalog this feature extends.
- [A2UI linked surfaces](a2ui-linked-surfaces.md) — the linked-canvas data model the aggregate exception refers to.
- Spec `sdd/specs/a2ui-coverage-parity-catalog.spec.md` (FEAT-985) — the coverage / report / dashboard parity contract.
- [Inline A2UI component routing](inline-a2ui-component-routing.md) — the inline authoring lane that hides interactions.
- Spec `sdd/specs/a2ui-filterbar-catalog-gate.spec.md` (FEAT-967) and `sdd/state/FEAT-967/source-parity.md` — the FilterBar v2 contract and source-resolution parity cases.
