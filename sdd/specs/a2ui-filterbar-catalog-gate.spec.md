---
type: feature
base_branch: dev
projects: [outputs, a2ui, agents]
tags: [a2ui, filterbar, catalog, conformance, phase-gate, report-builder]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.filterbar, parrot.outputs.a2ui.catalog._conformance]
---

# Feature Specification: A2UI FilterBar catalog gate (`filterbar-v2`)

**Feature ID**: FEAT-967
**Date**: 2026-12-04
**Author**: Claude (unattended spec run for Juan; scope and decisions from the operator brief and navigator-svelte FEAT-1078 rev 0.7)
**Status**: draft
**Target version**: the next minor catalog version above the one on `dev` when the gate task (M8) runs (`PARROT_CATALOG_VERSION` is `1.1.0` today)

**Input.** No brainstorm in this repository. The authoritative inputs are:

- navigator-svelte `sdd/specs/a2ui-filterbar-completeness.spec.md` (**FEAT-1078 rev 0.7, approved**, read at `05f43437f`): §7 *Cross-repo dependencies*, row "ai-parrot — A2UI FilterBar catalog gate (`filterbar-v2`)" is this spec's scope, line for line. Its §2 (descriptor contract, validator codes, `FormatRecipe`, `/dataMeta`), §8 (Q-1, R3) and `## Decisions` constrain it.
- navigator-svelte `sdd/proposals/a2ui-filterbar-completeness.brainstorm.md` rev 0.4, § *Catalog gate (ai-parrot, new work)* (:572-584).
- ai-parrot FEAT-950 `sdd/specs/a2ui-catalog-system-a-interactions.spec.md` (D8, D12, D16, D18, D25, Module 8).

**Anchors.** Every `path:NN` below is verified on ai-parrot **`origin/dev` @ `8ed92123a6`**, which contains FEAT-950 (PR #2266, merge `5dbbe549ec`) and PR #2269. All `catalog/` paths are under `packages/ai-parrot/src/parrot/outputs/a2ui/`.

This is the **ai-parrot half** of the FilterBar work. The renderer half is navigator-svelte FEAT-1078. The report-builder half (`set_filter_bar`) is a later spec in that repository.

---

## 1. Motivation & Business Requirements

### Problem Statement

navigator-svelte FEAT-1078 gives the A2UI `FilterBar` a new descriptor: typed controls (`chips | select | checkboxes | toggle | dateRange | search`), options derived from a named source (`optionsFrom`), date bounds from a source (`boundsFrom`), defaults, cascading facets, bar scoping (`targets`) and a date display/search recipe on table columns (`DataTable.columns[].dateFormat`). These props are **ai-parrot catalog vocabulary**: the renderer only renders them, and the agents (and report-builder) only author what the catalog offers.

Today the catalog cannot offer them, and nothing stops a half-offer:

- `FILTERBAR_SCHEMA` (`catalog/parrot/filterbar.py:29`) declares only `title` and `filters[]` items `{column, label, options, multiple, param}`. Items require `options` (`filterbar.py:66`) and have no `additionalProperties: false` (only `param` does), so `control` slips through while `optionsFrom` without `options` fails `required`.
- FEAT-950's phase gate (`ENABLED_FEATURES`, `catalog/parrot/_interactions.py:37`, closed) narrows reactions, `interactions`, `KPICard.aggregate` and `groupBy` depth only (`offered_schema`, `_interactions.py:310`). It knows nothing about FilterBar.
- The cosmetic strip (D18) covers `KPICard`, `InfoCard`, `DataTable`, `Chart` only (`STRIP_COMPONENTS`, `catalog/_conformance.py:90`), so unknown FilterBar props pass silently.
- The validator has none of the renderer's FilterBar codes (FEAT-1078 §2), so a bad descriptor reaches the renderer and degrades to a disabled field instead of going back through the agent's repair loop.

If ai-parrot offered the new props before the renderer ships them, agents would author dead filters. FEAT-950 D16 already gives the rule: the guide, schema, export artifact and validator offer only what the renderer ships, and a separate task opens the gate.

### Goals

- **G1 — A closed `filterbar-v2` gate.** A new feature name `filterbar-v2` in FEAT-950's `ENABLED_FEATURES`. While it is off, the offered FilterBar and DataTable schemas, the instructions, the guide and the exported artifact are **byte-identical to today**.
- **G2 — The descriptor contract.** With the flag on, `offered_schema("FilterBar")` is FEAT-1078's descriptor contract: the new bar props, the per-control item shapes with conditional `required`, `additionalProperties: false` on `filters[]` items, and the `FormatRecipe` union `{date} | {display{type, format, ratioInUnitRange}}`.
- **G3 — `DataTable.columns[].dateFormat`** (FEAT-1078 R3): the date display/search recipe, behind the same gate, validated as a recipe pattern.
- **G4 — Strip with a warning while off.** FilterBar joins the D18 strip set: unknown FilterBar props (top-level and inside `filters[]` items) and a column `dateFormat` are dropped with one warning each while the flag is off (D8: raised in tests).
- **G5 — Validator codes.** With the flag on, the validator rejects the FEAT-1078 §2 cases it can prove from the envelope: `FILTER_CONTROL_UNKNOWN`, `FILTER_KEY_DUPLICATE`, `FILTERBAR_DATE_RANGE_DUPLICATE`, `FILTER_TARGET_UNKNOWN`, `FILTER_SOURCE_AMBIGUOUS`, `FILTER_COLUMN_ABSENT`, `FILTER_DATE_RANGE_SOURCE`, plus an ai-parrot-only `FILTER_SHAPE_INVALID` for per-control shape errors.
- **G6 — Guide and golden.** `FILTERBAR_INSTRUCTIONS` and `build_guide()` describe the new controls only when the flag is on. A golden example `filterbar_derived` carries FEAT-1078's golden FilterBar verbatim.
- **G7 — HTML renderers.** `ssr_html.py` and `interactive_html.py` implement or degrade every control, named per control (§2 table).
- **G8 — Re-vendoring with an equality check.** `revendor.py --target svelte` writes the golden FilterBar as svelte's `a2ui/__fixtures__/filterbar-derived.json` and refuses to overwrite a different file. `--target report-builder` vendors the artifact and fixtures as today.
- **G9 — The gate opens last.** A separate gate task adds `filterbar-v2` to `ENABLED_FEATURES`, bumps the catalog version and lock (D25), regenerates the artifact and re-vendors, after FEAT-1078's renderer has merged; the commit links the renderer commit and tests.

### Non-Goals (explicitly out of scope)

- The **renderer** (navigator-svelte FEAT-1078) and **report-builder `set_filter_bar`** authoring (a report-builder spec; it consumes the vendored contract after the gate, and owns the FEAT-034 D6 flag-mirror item and `/dataMeta/<id>` emission).
- **Server-side distinct values** and options resolved at emit time: rejected in the brainstorm (Options B, C). The lowering never fills `options` from data.
- **Changing FEAT-950's `cross-filter` gate** (its Module 8). `filterbar-v2` is independent of it; either may open first.
- **Validating `optionsFrom` over a paged key or a widget-owned source.** The envelope does not say a key is paged; the renderer degrades these (FEAT-1078 source capability matrix).
- **Unknown keys inside `DataTable.columns[]` other than `dateFormat`.** Columns keep today's behaviour (no column-level strip), because existing emitters may carry extra column keys.
- **`dateFormat` in the HTML renderers.** `ssr_html.py`/`interactive_html.py` keep today's cell text; the recipe is a Svelte display/search contract.
- Deferred: emitting `createSurface.metadata.extensions.parrot_time_zone` — FEAT-1078 §7 lists it as optional and no Goal here needs it; build it when an emitter in this repository knows the surface time zone.
- Deferred: a `degrades` entry per gate phase in the vendored `expected.json` (`revendor.py` records phase 1 only, `revendor.py:45`) — add it when the svelte conformance test asserts degrade counts for `filterbar-v2` fixtures.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d0d3dac38b8b471d002380979d83e142af7438f9aec2088e562598cbc0037d1e evaluation_digest=sha256:453ea4d17581df8166931cdc9dfeb4b2a5b27d4ef0e40c3e10458805fb4a6c23 rules_version=1 status=invalid -->

No eligible decisions govern subsystems: outputs

## 2. Architectural Design

### Overview

The work is built on FEAT-950's lazy phase gate. It follows D16 exactly: **`SCHEMA` keeps the full contract; narrowing happens in `offered_schema` at validation, export and `component_model` time**, read from `ENABLED_FEATURES` on every call, never snapshotted.

1. **Contract (M1).**
   - `FILTERBAR_SCHEMA` becomes the full v2 contract.
   - The legacy item schema is kept verbatim as `FILTERBAR_LEGACY_ITEM_SCHEMA`.
   - `offered_schema("FilterBar")` returns today's schema while `filterbar-v2` is off: it drops the v2 top-level props and swaps in the legacy item schema. `filterbar.py` is imported lazily inside the function, the same way `_model.py` reads the gate at call time.
   - `offered_schema("DataTable")` drops `$defs.TableColumn.properties.dateFormat` while the flag is off.
   - `FILTERBAR_INSTRUCTIONS` gains gated prose segments (`⟦filterbar-v2|…⟧`, resolved by `render_instructions`, `_interactions.py:335`), so the off-state text is unchanged.
   - The recipe schemas (`DATE_RECIPE_PATTERN`, `FORMAT_RECIPE_SCHEMA`) live in `_interactions.py` beside `TONE_THRESHOLDS_SCHEMA` (`:56`), the existing home of schema pieces shared by several components.
2. **DataTable (M2).** `dateFormat` is added to the `TableColumn` definition of `DATATABLE_SCHEMA` (the derived `$defs`, exported at `parrot_catalog.json:493`), plus a gated sentence in `DATATABLE_INSTRUCTIONS`.
3. **Conformance (M3).**
   - FilterBar joins `STRIP_COMPONENTS`.
   - `_check_props` gains an item-level pass over `filters[]` (unknown item keys → `UNKNOWN_PROP`, dropped) and a column pass for `dateFormat`: dropped while off; when on, a value that is not a recipe pattern → `INVALID_PROP_VALUE`, dropped.
   - New hard checks run when the flag is on, and only on **opted-in bars** (FEAT-1078's definition). Legacy bars keep today's behaviour exactly.
4. **Source checks (M4).** `validate_envelope` gains `_validate_filter_sources`, next to `_validate_filter_params` (`catalog/__init__.py:538`). It checks what the envelope proves about `optionsFrom`/`boundsFrom`: the data model's inline rows and the `parrot_data_sources` descriptors.
5. **Guide and golden (M5).** A FilterBar line in `build_guide()`'s variants, offered only with the flag on. The golden `filterbar_derived` lives in `guide_examples.EXAMPLES` (`requires: {"filterbar-v2"}`). Tests use a flag-enabled fixture (`filterbar_v2`, F1).
6. **HTML renderers (M6).** These consume the lowered tree (unchanged `ChoicePicker` shape plus a `parrot_filter_control` extension) and implement or degrade each control.
7. **Re-vendor (M7).** `revendor.py --target svelte` also writes the golden FilterBar to svelte's `__fixtures__/filterbar-derived.json`, after an equality check against the file already there.
8. **Gate (M8).** One explicit task opens `filterbar-v2`, bumps the version, regenerates the artifact and lock, flips the gate test and re-vendors. Before that task, M1–M7 merge with the gate closed and **the committed artifact does not change** (AC2), so no version bump is needed until M8.

#### Prerequisites and start rule

| # | Prerequisite | Status |
|---|---|---|
| **P2** | FEAT-950 merged (ai-parrot PR #2266) — `ENABLED_FEATURES`, `offered_schema`, `build_guide`, `strip_unknown_props`, `revendor.py`, `check_catalog_version.py` | **met**: merged into `dev` at `5dbbe549ec` (with PR #2269 merged before it) |
| **R** | navigator-svelte FEAT-1078 renderer merged to its `dev` (M1–M13 and their tests) | pending — gates **M8 only** |

M1–M7 start now. **M8 starts only after FEAT-1078's renderer has merged.** `/sdd-task` writes this as the operator launch rule in the index header and as M8's first Agent Instruction: *"The operator launches this task only after navigator-svelte FEAT-1078 has merged to its dev; the commit message names that merge SHA and the renderer test files."* A gated task whose precondition does not hold stays `pending`; it is never closed `done-with-issues`.

### Descriptor contract (offered with `filterbar-v2` on)

This is carried from FEAT-1078 §2 *Descriptor contract*. The renderer is authoritative on behaviour; this schema is authoritative on what agents may write.

**Bar props**: `title?`, `filters[]` (required), `cascade?: boolean`, `collapsible?: boolean`, `targets?: string[]` (component ids), `summary?: boolean`.

**`filters[]` item**: one flat `properties` set (so `model_from_schema`, `_model.py:113`, still builds a usable structured-output model), `additionalProperties: false`, `required: ["label"]`, and an `allOf` of `if/then` rules per `control`:

| `control` | Required (then) | Allowed | Forbidden |
|---|---|---|---|
| absent (**legacy**) | `column`, `options` | `multiple`, `param {source, name}` | every v2-only key |
| `chips` / `select` / `checkboxes` | `column`; exactly one of `options` / `optionsFrom` | `multiple`, `sort`, `default: string[]`, `counts`, `param {source, name}` | `value`, `boundsFrom`, `id`, `columns`, `formats`, `placeholder`, `targets` |
| `toggle` | `column`, `value` | `default: boolean` | `options`, `optionsFrom`, `multiple` |
| `dateRange` | `column` | `boundsFrom`, `default: {from?, to?}` (ISO dates), `param: {source, from, to}` | `options`, `optionsFrom` |
| `search` | `id`, `columns` (min 1) | `targets`, `placeholder`, `formats: {column: FormatRecipe}` | `column`, `options`, `optionsFrom` |

- `control` enum: `chips | select | checkboxes | toggle | dateRange | search`.
- `optionsFrom`, `boundsFrom`: `{source?: string, column?: string}`, `additionalProperties: false`. `{}` means inference.
- `sort` enum: `auto | alpha | numeric | chronological | count | none`.
- `default` for set controls: an array whose items are strings; `"first"`/`"last"` resolve against sorted options in the renderer.
- `FormatRecipe` = `oneOf [{date: DATE_RECIPE_PATTERN}, {display: {type?, format?, ratioInUnitRange?: boolean}}]`, each branch `additionalProperties: false`.
- `DATE_RECIPE_PATTERN` = `^(YYYY|YY|MMM|MM|M|DD|D)([^A-Za-z0-9]{1,3}(YYYY|YY|MMM|MM|M|DD|D))*$`. The tokens are exactly FEAT-1078's (`YYYY, YY, M, MM, D, DD, MMM`; Data Models). The same pattern constrains `DataTable.columns[].dateFormat`.

**Opted-in bar** (FEAT-1078 §2, verbatim rule): any filter has a `control` or uses `optionsFrom`/`boundsFrom`/`default`, or the bar sets `cascade`/`collapsible`/`targets`. `summary` alone is not a trigger.

### Validator codes

Every hard code applies only when `filterbar-v2` is on **and** the bar is opted in. Soft codes follow D8: logged in report mode, raised in raise mode (tests), and stripped at LLM call sites.

| Code | Severity | Where | Raised when |
|---|---|---|---|
| `UNKNOWN_PROP` (existing) | soft | M3 | a FilterBar top-level prop or a `filters[i]` key not in the **offered** schema (flag off: every v2 key); dropped, path `<id>/filters.<i>.<key>` |
| `UNKNOWN_PROP` (existing) | soft | M3 | `DataTable.columns[i].dateFormat` while the flag is off; dropped |
| `INVALID_PROP_VALUE` (existing) | soft | M3 | `columns[i].dateFormat` that does not match `DATE_RECIPE_PATTERN` (flag on); dropped |
| `FILTER_CONTROL_UNKNOWN` | hard | M3 | `filters[i].control` is a string outside the enum |
| `FILTER_SHAPE_INVALID` | hard | M3 | a `filters[i]` with a known (or absent) `control` fails that control's item schema (missing required key, forbidden key, both `options` and `optionsFrom`, bad recipe, bad `default`). Keys the soft pass drops are removed **before** this check, so an unknown key is never hard. ai-parrot-only: the renderer degrades the same cases to a disabled field |
| `FILTER_KEY_DUPLICATE` | hard | M3 | two filters of one bar share a key: set/range/toggle filters (legacy included) by `column`, searches by `id` |
| `FILTERBAR_DATE_RANGE_DUPLICATE` | hard | M3 | more than one `dateRange` in a bar |
| `FILTER_TARGET_UNKNOWN` | hard, cross-component | M3 | a bar `targets` or search `targets` id that does not exist (only when the state is complete, as `INTERACTION_TARGET_DANGLING`) or is not a `Chart`/`DataTable`/`KPICard`/`Map` |
| `FILTER_SOURCE_AMBIGUOUS` | hard | M4 | inference (`optionsFrom: {}` / `{column}` only, or a `dateRange` without `boundsFrom.source`) and the envelope shows **two or more** candidate row sets carrying the column; **zero** only when the surface has no `parrot_data_sources` and every data-model row list is visible |
| `FILTER_COLUMN_ABSENT` | hard | M4 | the named (or inferred) source resolves to an inline data-model row list that is non-empty and whose rows carry no key `column` (`optionsFrom.column` when given) |
| `FILTER_DATE_RANGE_SOURCE` | hard | M4 | a `dateRange`'s source resolves to a `parrot_data_sources` entry of `kind: "derived"` or with `transform.python` (FEAT-1078 matrix: "not offered") |

**Source resolution** (M4; matches FEAT-1078 §2 "`source` is a data-model key (a baked `/data/<id>` path or a lane key)"):

1. a key of `metadata.extensions.parrot_data_sources` → a lane source;
2. otherwise a data-model JSON pointer (a leading `/` is optional: `visits` ≡ `/visits`), read with `_pointer_get` (`_conformance.py:635`).

A source that resolves to nothing is **not** an error here: baked rows may be written after validation, and the renderer degrades. **Candidate row sets for inference**: top-level data-model lists of dicts, except lists bound only by `Chart.data.path` (FEAT-1078: "never union chart aggregates with detail; inference ignores chart row sets"). Lane sources are counted as candidates, but their columns cannot be read.

### HTML renderers (implement or degrade, per control)

The lowering keeps today's shape: one `ChoicePicker` per filter inside the `parrot_variant: "filter-bar"` `Row`. A v2 filter adds `parrot_filter_control: <control>` to its extensions. Legacy filters lower **byte-identically** (golden `tests/outputs/a2ui/golden/filterbar_lowered.json`). A `toggle` lowers to one option `{label, value}` that is **not** pre-selected unless `default: true`. This replaces today's single-option pre-select rule (`filterbar.py:112`) for toggles only.

| Control | `interactive_html.py` | `ssr_html.py` (and PDF, which inherits it) |
|---|---|---|
| legacy, `chips`, `select`, `checkboxes` with literal `options` | **implemented**: today's searchable multiselect (`msf`) | static summary, as today |
| `toggle` | **implemented**: an `msf` control with its single option | static summary (`Label = all` when off) |
| any control with `optionsFrom` | **degraded**: not rendered as a control; one degradation record "FilterBar option lists derived from data need the A2UI renderer" | static summary (`Label = all`) |
| `dateRange` | **degraded**: one degradation record; not rendered | static summary (`Label = all`) |
| `search` | **degraded**: one degradation record; not rendered | static summary omits it (a search has no "all" value) |

`_render_filterbar_interactive` gains the `degradations` list that `_render_Row` already holds (`interactive_html.py:1186`).

### Component Diagram

```
FILTERBAR_SCHEMA (full v2) ─┐                         ┌─ export_catalog_definition (export.py:310) ─→ parrot_catalog.json + version.lock (M8)
DATATABLE_SCHEMA + dateFormat┼─→ offered_schema(...) ──┼─ component_model (_model.py:185)
ENABLED_FEATURES ∋ filterbar-v2? (read at call time)   └─ _check_props (_conformance.py:240) ─→ strip / soft findings
                                                                    │
validate_envelope ─→ validate_components ─→ _check_filterbar (hard, flag on, opted-in bars)
                 └─→ _validate_filter_sources (hard, flag on)        render_instructions ─→ FILTERBAR/DATATABLE prose
build_guide ─→ FilterBar variant line + EXAMPLES["filterbar_derived"] ─→ revendor.py ─→ svelte / report-builder
FilterBarComponent.lower ─→ ChoicePicker + parrot_filter_control ─→ interactive_html / ssr_html
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ENABLED_FEATURES` / `offered_schema` (`_interactions.py:37`, `:310`) | extends | `FILTERBAR_V2 = "filterbar-v2"`; FilterBar and DataTable narrowing branches |
| `render_instructions` (`_interactions.py:335`) | uses | `⟦filterbar-v2\|…⟧` segments in FilterBar and DataTable instructions |
| `FILTERBAR_SCHEMA` / `FilterBarComponent.lower` (`filterbar.py:29`, `:134`) | modifies | full v2 contract; legacy item schema kept; `parrot_filter_control` extension |
| `DATATABLE_SCHEMA` (`datatable.py:28`) | modifies | `dateFormat` on `$defs.TableColumn` |
| `STRIP_COMPONENTS` / `_check_props` / `validate_components` (`_conformance.py:90`, `:236`, `:810`) | modifies | FilterBar in the strip set; item and column passes; `_check_filterbar` hard checks |
| `validate_envelope` (`catalog/__init__.py:779`) | modifies | calls `_validate_filter_sources` |
| `build_guide` / `_variants` (`guide.py:153`, `:72`) | modifies | FilterBar line when the flag is on |
| `EXAMPLES` (`guide_examples.py:89`) | modifies | `filterbar_derived` |
| `revendor.py` (`scripts/a2ui/revendor.py:135`) | modifies | svelte golden + equality check |
| `ssr_html.py:637`, `interactive_html.py:1190` | modifies | per-control implement/degrade |
| `check_catalog_version.py` (D25) | uses (M8) | the version guard passes after the bump |

### Data Models

```python
# catalog/parrot/_interactions.py (additions; pure data, no import of filterbar.py at module level)
FILTERBAR_V2: Final[str] = "filterbar-v2"
DATE_RECIPE_PATTERN: Final[str] = r"^(YYYY|YY|MMM|MM|M|DD|D)([^A-Za-z0-9]{1,3}(YYYY|YY|MMM|MM|M|DD|D))*$"
DATE_RECIPE_SCHEMA: Final[dict[str, Any]]    # {"type": "string", "pattern": DATE_RECIPE_PATTERN, "description": ...}
FORMAT_RECIPE_SCHEMA: Final[dict[str, Any]]  # oneOf [{date: DATE_RECIPE_SCHEMA}, {display: {type?, format?, ratioInUnitRange?}}]

# catalog/parrot/filterbar.py
FILTERBAR_LEGACY_ITEM_SCHEMA: dict[str, Any]   # today's filters[] item, verbatim (filterbar.py:36-67)
FILTERBAR_V2_BAR_PROPS: Final[tuple[str, ...]] = ("cascade", "collapsible", "targets", "summary")
FILTER_CONTROLS: Final[tuple[str, ...]] = ("chips", "select", "checkboxes", "toggle", "dateRange", "search")
FILTERBAR_SCHEMA: dict[str, Any]               # full v2 contract (title, filters[], + FILTERBAR_V2_BAR_PROPS)

# catalog/base.py (codes; severity in brackets, as the FEAT-950 block :106-142)
FILTER_CONTROL_UNKNOWN = "FILTER_CONTROL_UNKNOWN"                  # [hard]
FILTER_SHAPE_INVALID = "FILTER_SHAPE_INVALID"                      # [hard]
FILTER_KEY_DUPLICATE = "FILTER_KEY_DUPLICATE"                      # [hard]
FILTERBAR_DATE_RANGE_DUPLICATE = "FILTERBAR_DATE_RANGE_DUPLICATE"  # [hard]
FILTER_TARGET_UNKNOWN = "FILTER_TARGET_UNKNOWN"                    # [hard, cross-component]
FILTER_SOURCE_AMBIGUOUS = "FILTER_SOURCE_AMBIGUOUS"                # [hard]
FILTER_COLUMN_ABSENT = "FILTER_COLUMN_ABSENT"                      # [hard]
FILTER_DATE_RANGE_SOURCE = "FILTER_DATE_RANGE_SOURCE"              # [hard]
```

### New Public Interfaces

The flag name `filterbar-v2`, the offered FilterBar/DataTable schema variants, the eight codes above, `EXAMPLES["filterbar_derived"]`, and `revendor.py`'s svelte golden file. No new Python entry point.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: FilterBar v2 contract + gate narrowing | R7 | `offered_schema` — verified `_interactions.py:310`; `render_instructions` — `_interactions.py:335`; shared-schema home `TONE_THRESHOLDS_SCHEMA` — `_interactions.py:56`; lowering `_lower_filter` — `filterbar.py:83`. Nothing offers a FilterBar variant: Does NOT Exist `filterbar-v2`, `optionsFrom` in `catalog/` (query: `grep -rn "filterbar-v2\|optionsFrom" packages/ai-parrot/src/parrot/outputs/a2ui/`) | G1, G2, AC1, AC2, AC3, AC4 | schema dicts, 2 narrowing branches, gated prose, lowering extension | ~170 |
| M2: `DataTable.columns[].dateFormat` | R6 | `DATATABLE_SCHEMA` `$defs.TableColumn` — `datatable.py:28` / `parrot_catalog.json:493`; `DATE_RECIPE_SCHEMA` (M1) | G3, AC5 | one schema key + one gated sentence | ~10 |
| M3: Conformance — strip set, item/column passes, hard FilterBar checks, codes | R7 | `_check_props` — `_conformance.py:236`; `_finding` — `:195`; `_check_targets` pattern — `:438`; `Draft202012Validator` use — `:553`; `_CROSS_COMPONENT_CODES` — `:398`; codes block — `base.py:106-142`. Nothing checks FilterBar items: Does NOT Exist `_check_filterbar` (query: `grep -rn "filters\[\|FILTER_CONTROL" packages/ai-parrot/src/parrot/outputs/a2ui/catalog/`) | G4, G5, AC6–AC10 | 2 passes, 1 checker, 8 constants | ~190 |
| M4: Source checks | R7 | `_validate_filter_params` — `catalog/__init__.py:538`; `_pointer_get` — `_conformance.py:635`; `LinkedSources` — `linked/models.py`; `_DATA_SOURCES_KEY` — `__init__.py:519` | G5, AC11 | 1 function | ~110 |
| M5: Guide, golden example, flag fixture, docs | R2 | `_variants` — `guide.py:72`; `EXAMPLES` — `guide_examples.py:89`; `phase1` fixture pattern — `tests/outputs/a2ui/conftest.py:27`; `enable_all_features` — `:40` | G6, AC12, AC13, AC14 | one guide line, one example, one fixture | ~70 |
| M6: HTML renderers | R7 | `_render_filterbar_summary` — `ssr_html.py:637`; `_render_filterbar_interactive` — `interactive_html.py:1190`; `degradation_record` (used at `ssr_html.py:664`) | G7, AC15 | per-control branches | ~60 |
| M7: Re-vendor svelte golden + equality check | R6 | `revendor` — `revendor.py:135`; shared-golden pattern — `:42`, `:161-163` | G8, AC16 | one constant, one check, one write | ~30 |
| M8: Open the gate | R6 | `ENABLED_FEATURES` — `_interactions.py:37`; `PARROT_CATALOG_VERSION` — `base.py:56`; `export.py --write`; `revendor.py` | G9, AC17 | one constant, one version, regenerated artifact + lock | ~5 |

Totals: 8 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 3 · new 4 · deferred 3 · est. new LOC ~645

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 descriptor table, Data Models; legacy item verbatim; off ⇒ byte-identical offered schema | — |
| M2 | yes | one `$defs` key, one gated sentence | — |
| M3 | yes | §2 codes table; opted-in rule; soft-before-hard ordering | — |
| M4 | yes | §2 source resolution and candidate rule | — |
| M5 | yes | golden literal in §4 Test Data; budget ≤ 9,000 | — |
| M6 | yes | §2 renderer table | — |
| M7 | yes | file path, equality rule, no write on mismatch | — |
| M8 | no | — | an operator precondition (FEAT-1078 merged) and the version choice at gate time |

### Module 1: FilterBar v2 contract + gate narrowing
- **Path**: `catalog/parrot/_interactions.py`, `catalog/parrot/filterbar.py`
- **Responsibility**: the flag constant and recipe schemas; the full v2 `FILTERBAR_SCHEMA` with the legacy item kept; `offered_schema` narrowing for FilterBar and DataTable; gated `FILTERBAR_INSTRUCTIONS`; the `parrot_filter_control` lowering extension and the toggle pre-select rule.
- **Depends on**: FEAT-950 (on `dev`)
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py (modifies; offered_schema verified: _interactions.py:310)
  FILTERBAR_V2: Final[str] = "filterbar-v2"
  DATE_RECIPE_PATTERN: Final[str] = ...
  DATE_RECIPE_SCHEMA: Final[dict[str, Any]] = ...
  FORMAT_RECIPE_SCHEMA: Final[dict[str, Any]] = ...

  def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:
      """(existing) + FilterBar: while FILTERBAR_V2 is not in ENABLED_FEATURES, drop FILTERBAR_V2_BAR_PROPS and
      replace properties.filters.items with a deep copy of FILTERBAR_LEGACY_ITEM_SCHEMA (lazy import of
      filterbar.py inside the function). DataTable: while off, drop $defs.TableColumn.properties.dateFormat.
      Never mutates `schema`."""

  # catalog/parrot/filterbar.py (modifies filterbar.py:29, :73, :83, :134)
  FILTERBAR_LEGACY_ITEM_SCHEMA: dict[str, Any]
  FILTERBAR_V2_BAR_PROPS: Final[tuple[str, ...]]
  FILTER_CONTROLS: Final[tuple[str, ...]]
  FILTERBAR_SCHEMA: dict[str, Any]        # full contract (§2)
  FILTERBAR_INSTRUCTIONS: str             # today's text + ⟦filterbar-v2|…⟧ segments; off-state renders today's text

  def _lower_filter(*, column: str, label: str, options: list[dict[str, Any]], multiple: bool, node_id: str,
                    param: dict[str, Any] | None = None, control: str | None = None,
                    default: Any = None) -> BasicNode:
      """(existing) + when `control` is given, extensions carry parrot_filter_control; a toggle is never
      pre-selected unless default is True. With control None the node is byte-identical to today."""
  ```

### Module 2: `DataTable.columns[].dateFormat`
- **Path**: `catalog/parrot/datatable.py`
- **Responsibility**: add `dateFormat: DATE_RECIPE_SCHEMA` to `DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]`, plus a gated `⟦filterbar-v2| …`dateFormat`…⟧` sentence in `DATATABLE_INSTRUCTIONS`. `StructuredTableConfig`/`TableColumn` (`models/outputs.py:612`) are **not** changed.
- **Depends on**: M1 (`DATE_RECIPE_SCHEMA`)
- **Interface Skeleton**:
  ```python
  # catalog/parrot/datatable.py (modifies; import line verified: datatable.py:25)
  from parrot.outputs.a2ui.catalog.parrot._interactions import DATE_RECIPE_SCHEMA, TONE_THRESHOLDS_SCHEMA, interactions_schema
  DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA  # gated by offered_schema
  ```

### Module 3: Conformance
- **Path**: `catalog/_conformance.py`, `catalog/base.py`
- **Responsibility**:
  - FilterBar joins `STRIP_COMPONENTS`.
  - `_check_props` runs `_check_filter_items` for FilterBar and `_check_column_date_format` for DataTable.
  - `validate_components` runs `_check_filterbar` (hard) for incoming FilterBars when the flag is on, beside the `KPICard` aggregate call (`_conformance.py:891`).
  - `FILTER_TARGET_UNKNOWN` joins `_CROSS_COMPONENT_CODES`.
  - The eight codes go in `base.py` after `AGGREGATE_INVALID` (`:140`).
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  # catalog/_conformance.py (modifies :90, :236-315, :398, :891)
  STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"})

  def _check_filter_items(comp: dict[str, Any], schema: Mapping[str, Any], findings: list[_Finding]) -> None:
      """Drop filters[i] keys not in the offered item properties (UNKNOWN_PROP, action 'dropped', path
      '<id>/filters.<i>.<key>'). Bindings and non-dict items are left alone; the input copy only is mutated."""

  def _check_column_date_format(comp: dict[str, Any], findings: list[_Finding]) -> None:
      """Flag off: drop columns[i].dateFormat (UNKNOWN_PROP). Flag on: drop a value that does not match
      DATE_RECIPE_PATTERN (INVALID_PROP_VALUE). No other column key is touched."""

  def _is_opted_in(bar: Mapping[str, Any]) -> bool:
      """FEAT-1078 §2 opted-in rule; `summary` is not a trigger."""

  def _check_filterbar(comp: dict[str, Any], by_id: Mapping[str, dict[str, Any]], *, complete: bool) -> list[dict[str, Any]]:
      """Hard findings for one opted-in FilterBar (flag on): FILTER_CONTROL_UNKNOWN, FILTER_SHAPE_INVALID
      (Draft202012Validator over the offered item schema after removing keys the soft pass drops),
      FILTER_KEY_DUPLICATE, FILTERBAR_DATE_RANGE_DUPLICATE, FILTER_TARGET_UNKNOWN (dangling only when
      `complete`). Trust boundary: agent output — every value is type-checked before use; never raises."""
  ```

### Module 4: Source checks
- **Path**: `catalog/__init__.py`
- **Responsibility**: `_validate_filter_sources(envelope, issues)` is called from `validate_envelope` for a `CreateSurface`, right before `_validate_mermaid_sources` (`__init__.py:1055`), when `filterbar-v2` is on. It parses `parrot_data_sources` leniently: a parse failure is skipped, because `DATA_SOURCE_INVALID` is already reported.
- **Depends on**: M3 (codes, `_is_opted_in`)
- **Interface Skeleton**:
  ```python
  # catalog/__init__.py (modifies; neighbour verified: __init__.py:538)
  def _validate_filter_sources(envelope: CreateSurface, issues: list[dict[str, Any]]) -> None:
      """Append FILTER_SOURCE_AMBIGUOUS / FILTER_COLUMN_ABSENT / FILTER_DATE_RANGE_SOURCE for opted-in
      FilterBars, raising only what the envelope proves (§2 source resolution and candidate rule). An
      unresolvable source is not an error. Never raises; malformed shapes are FILTER_SHAPE_INVALID's job."""
  ```

### Module 5: Guide, golden example, flag fixture, docs
- **Path**: `catalog/parrot/guide.py`, `catalog/parrot/guide_examples.py`, `tests/outputs/a2ui/conftest.py`, `wiki/outputs/a2ui-system-a-and-interactions.md`
- **Responsibility**:
  - `_variants` appends a FilterBar line when `"filterbar-v2" in enabled`: the controls; `optionsFrom` names a row-complete source (never a chart's rows); the one-`dateRange` rule; search `formats` / column `dateFormat`; "parameters stay for re-query".
  - `EXAMPLES["filterbar_derived"]` with `requires: frozenset({"filterbar-v2"})`: a full `createSurface` whose FilterBar is FEAT-1078's golden verbatim, a `DataTable` `terms_table` whose `termination_date` column has `dateFormat: "M/D/YYYY"`, and a `visits` row list carrying every filtered column.
  - The `filterbar_v2` fixture rebinds `ENABLED_FEATURES` to `ENABLED_FEATURES | {"filterbar-v2"}` (F1).
  - `enable_all_features` adds `"filterbar-v2"`.
  - The wiki page gets a "FilterBar v2 (`filterbar-v2`)" section.
- **Depends on**: M1, M2 (the example validates under the flag)
- **Interface Skeleton**:
  ```python
  # tests/outputs/a2ui/conftest.py (new fixture beside phase1, conftest.py:27)
  @pytest.fixture
  def filterbar_v2(monkeypatch):
      """Open the filterbar-v2 gate for one test, on top of whatever is enabled (F1); clears the model cache."""
  ```

### Module 6: HTML renderers
- **Path**: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/{interactive_html.py,ssr_html.py}`
- **Responsibility**: the §2 renderer table. Legacy filters render byte-identically.
- **Depends on**: M1 (`parrot_filter_control`)
- **Interface Skeleton**:
  ```python
  # interactive_html.py (modifies :1186, :1190)
  def _render_filterbar_interactive(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:
      """(existing) + per-control implement/degrade by parrot_filter_control; one degradation record per
      degraded filter."""
  ```

### Module 7: Re-vendor svelte golden + equality check
- **Path**: `scripts/a2ui/revendor.py`
- **Responsibility**:
  - For `--target svelte`, after the existing shared golden, write `src/lib/components/agents/canvas/a2ui/__fixtures__/filterbar-derived.json` = the FilterBar component of `EXAMPLES["filterbar_derived"]` (`json.dumps(..., indent=2, sort_keys=True) + "\n"`).
  - **Equality check, before any file is written**: if that file exists and its parsed JSON is not equal to the golden component, exit 1 naming both paths and write nothing.
  - `--target report-builder` is unchanged (the fixture travels in `valid/filterbar_derived.json`).
- **Depends on**: M5
- **Interface Skeleton**:
  ```python
  # scripts/a2ui/revendor.py (modifies :42, :135)
  SVELTE_FILTERBAR_GOLDEN: Final = ("filterbar_derived", "src/lib/components/agents/canvas/a2ui/__fixtures__/filterbar-derived.json")
  def filterbar_golden() -> dict[str, Any]:
      """The FilterBar component of EXAMPLES['filterbar_derived'] (the svelte golden)."""
  ```

### Module 8: Open the gate (separate, explicit task)
- **Path**: `_interactions.py:37`, `base.py:56`, `catalog/parrot/spec/{parrot_catalog.json,version.lock}`, `tests/outputs/a2ui/catalog/test_filterbar_gate.py`
- **Responsibility**:
  - Add `"filterbar-v2"` to `ENABLED_FEATURES`, keeping whatever FEAT-950 Module 8 has enabled.
  - Bump `PARROT_CATALOG_VERSION` to the next minor above the version on `dev` at that moment.
  - `python -m parrot.outputs.a2ui.catalog.export --write …/spec/parrot_catalog.json`.
  - Flip `test_filterbar_gate_starts_closed` to assert the open state.
  - Run `revendor.py --target svelte` and `--target report-builder`; the targets commit in their own PRs.
- **Precondition**: navigator-svelte FEAT-1078 merged; the commit message names that merge SHA and the renderer test files (`filter-state.test.ts`, `FilterBar` and `filterbar-fixtures` tests, `schema-conformance.test.ts`).
- **Depends on**: M1–M7, FEAT-1078

---

## 4. Test Specification

All tests run with the gate closed unless they request `filterbar_v2` (F1) or `enable_all_features`.

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_filterbar_gate.py::test_filterbar_gate_starts_closed` | M1/M8 | `"filterbar-v2" not in ENABLED_FEATURES`; `offered_schema("FilterBar", FILTERBAR_SCHEMA)` equals today's schema (legacy item, no v2 bar props); the DataTable offered `TableColumn` has no `dateFormat`; M8 flips it |
| `test_filterbar_gate.py::test_offered_off_is_byte_identical` | M1/M2 | with the flag off, `render_artifact()` equals the committed `parrot_catalog.json` + `version.lock` (no regeneration before M8) |
| `test_filterbar_gate.py::test_offered_on_contract` | M1 | under `filterbar_v2`: v2 bar props present; items have `additionalProperties: false`, `required: ["label"]`, the `control` enum, and one `if/then` per control; `FILTERBAR_SCHEMA` itself is never mutated |
| `test_filterbar_gate.py::test_item_shapes_per_control` | M1 | `Draft202012Validator` on the offered item: every row of the §2 descriptor table valid/invalid (exactly one of `options`/`optionsFrom`; `toggle` needs `value`; `search` needs `id`+`columns`; legacy needs `options`) |
| `test_filterbar_gate.py::test_format_recipe_union` | M1 | `{date: "M/D/YYYY"}`, `{date: "MMM D, YYYY"}`, `{display: {type: "number", format: "percent", ratioInUnitRange: true}}` valid; `{date: "Q/YYYY"}`, `{date: ""}`, both keys, unknown key invalid |
| `test_filterbar_gate.py::test_instructions_follow_gate` | M1/M2 | `instructions_text` for FilterBar/DataTable equals today's text off, and names `control`, `optionsFrom`, `dateFormat` on |
| `test_filterbar_gate.py::test_lowering_legacy_unchanged_and_control_extension` | M1 | the golden `filterbar_lowered.json` still matches; a `select` carries `parrot_filter_control`; a toggle is unselected unless `default: true` |
| `test_filterbar_gate.py::test_component_model_builds_under_flag` | M1 | `component_model("FilterBar")` builds in both states (the flat item properties survive `model_from_schema`) |
| `test_conformance_filterbar.py::test_strip_v2_props_while_off` | M3 | `cascade` and `filters[0].control`/`optionsFrom` are dropped with one warning each `{code, component, path, prop, action}`; raise mode makes them hard; the input is untouched |
| `test_conformance_filterbar.py::test_strip_unknown_item_key_while_on` | M3 | under `filterbar_v2`, `filters[0].bogus` is dropped (soft), never `FILTER_SHAPE_INVALID` |
| `test_conformance_filterbar.py::test_date_format_gate` | M3 | `columns[i].dateFormat` dropped off; kept when valid on; `INVALID_PROP_VALUE` + dropped when invalid on; other column keys untouched |
| `test_conformance_filterbar.py::test_hard_codes` | M3 | one case each: `FILTER_CONTROL_UNKNOWN`, `FILTER_SHAPE_INVALID`, `FILTER_KEY_DUPLICATE` (toggle + select on `status`; two searches with one `id`), `FILTERBAR_DATE_RANGE_DUPLICATE`, `FILTER_TARGET_UNKNOWN` (dangling, wrong type; a partial update without a snapshot does not raise dangling) |
| `test_conformance_filterbar.py::test_legacy_bar_untouched` | M3 | a legacy bar (two filters on one column, no v2 key) raises nothing new with the flag on or off; `summary: false` alone keeps a bar legacy |
| `test_conformance_filterbar.py::test_hard_codes_off` | M3 | with the flag off no `FILTER_*` hard code is ever raised |
| `test_conformance_filterbar.py::test_source_checks` | M4 | `FILTER_COLUMN_ABSENT` on inline rows; `FILTER_SOURCE_AMBIGUOUS` with two detail row lists, and not when the second list is bound only by a `Chart`; `FILTER_DATE_RANGE_SOURCE` on a `derived` and a `transform.python` source; an unresolvable source raises nothing |
| `test_guide.py::test_filterbar_line_follows_gate` | M5 | no FilterBar v2 line with the flag off; present under `filterbar_v2` |
| `test_guide.py::test_guide_budget_with_filterbar` | M5 | `len(build_guide()) <= GUIDE_MAX_CHARS` under `enable_all_features` (which now includes `filterbar-v2`) and under `filterbar_v2` alone |
| `test_guide.py::test_filterbar_golden_matches_feat_1078` | M5 | the FilterBar of `EXAMPLES["filterbar_derived"]` equals the FEAT-1078 §2 golden literal (§4 Test Data) |
| `test_export_artifact.py::test_revendor_filterbar_golden` | M7 | into a tmp svelte tree: the file is written and parses equal to the golden; an existing equal file is accepted; a different existing file → exit 1 and **no** file in the tree changed |
| `test_filterbar_interactive.py::test_v2_controls_implement_or_degrade` | M6 | §2 renderer table, interactive column; degradation count per degraded filter |
| `test_filterbar_degradation.py::test_v2_controls_static_summary` | M6 | §2 renderer table, SSR column |

### Integration Tests

| Test | Description |
|---|---|
| `test_guide.py::test_all_examples_validate_with_every_flag` (existing, now includes `filterbar_derived`) | the golden validates end to end through `validate_envelope` with every flag on |
| `test_guide.py::test_deferred_examples_fail_while_gate_closed` (existing) | `filterbar_derived` raises in raise mode with the flag off (stripped props) |
| `test_conformance_callsites.py` (existing) | LLM call sites strip FilterBar v2 props with the flag off |

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
  - packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py
  - packages/ai-parrot/tests/outputs/a2ui/test_components_filterbar.py
  - packages/ai-parrot/tests/outputs/a2ui/test_filterbar_parrot_param.py
  - packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py
  - packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py
  - packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_interactive.py
  - packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_degradation.py
  markers: none

### Test Data / Fixtures

FEAT-1078 §2 golden FilterBar (carried verbatim; `filterbar_derived`'s FilterBar must equal it):

```json
{"id": "fb", "component": "FilterBar", "cascade": true, "filters": [
  {"control": "select", "column": "region", "label": "Region", "optionsFrom": {"source": "visits"}},
  {"control": "select", "column": "fiscal_month", "label": "Fiscal month", "optionsFrom": {"source": "visits"},
   "sort": "chronological", "default": ["last"], "multiple": false},
  {"control": "checkboxes", "column": "gtw", "label": "GTW", "options": [{"label": "Yes", "value": "Yes"}, {"label": "No", "value": "No"}]},
  {"control": "toggle", "column": "status", "label": "Active only", "value": "Active"},
  {"control": "dateRange", "column": "termination_date", "label": "Termination date", "boundsFrom": {"source": "visits"}},
  {"control": "search", "id": "terms", "columns": ["employee", "market", "reason", "termination_date"], "label": "Search",
   "targets": ["terms_table"], "formats": {"termination_date": {"date": "M/D/YYYY"}}}
]}
```

```python
@pytest.fixture
def filterbar_v2(monkeypatch): ...   # F1: ENABLED_FEATURES | {"filterbar-v2"}; clear_model_cache before and after
```

---

## 5. Acceptance Criteria

- [ ] AC1. `"filterbar-v2"` is a recognised feature name; until M8 it is **not** in `ENABLED_FEATURES` (`test_filterbar_gate_starts_closed`).
- [ ] AC2. With the flag off, the offered FilterBar and DataTable schemas, their instructions, `build_guide()` and `render_artifact()` are byte-identical to `origin/dev` @ `8ed92123a6`: `export --check` passes on the committed artifact without regeneration, and `check_catalog_version.py` needs no bump before M8.
- [ ] AC3. With the flag on, `offered_schema("FilterBar")` is the §2 descriptor contract: conditional `required` per control, `additionalProperties: false` on `filters[]` items, the `FormatRecipe` union. `FILTERBAR_SCHEMA` is never mutated (D16).
- [ ] AC4. Legacy filters lower byte-identically (golden `filterbar_lowered.json`); v2 filters carry `parrot_filter_control`; a toggle is not pre-selected unless `default: true`.
- [ ] AC5. `DataTable.columns[].dateFormat` is offered only with the flag on and is validated against `DATE_RECIPE_PATTERN` (FEAT-1078 tokens).
- [ ] AC6. FilterBar is in `STRIP_COMPONENTS`; with the flag off every v2 prop (top-level and inside `filters[]`) and a column `dateFormat` is dropped with one warning each; raise mode raises them (D8).
- [ ] AC7. `test_instructions_props_are_in_schema[FilterBar]` and `[DataTable]` pass; `test_strip_gate_leaves_other_components` and the `STRIP_COMPONENTS` assertion are updated to the new set, never deleted.
- [ ] AC8. With the flag on, each hard code of §2 is raised for its case and only on opted-in bars; legacy bars raise nothing new in either state.
- [ ] AC9. Unknown item keys are soft (dropped) and never `FILTER_SHAPE_INVALID`.
- [ ] AC10. `FILTER_TARGET_UNKNOWN` follows the `INTERACTION_TARGET_DANGLING` rules for partial updates (`_CROSS_COMPONENT_CODES`).
- [ ] AC11. Source checks raise only what the envelope proves; an unresolvable source and lane-only candidates never raise `FILTER_COLUMN_ABSENT`.
- [ ] AC12. `build_guide()` offers the FilterBar v2 line and the `filterbar_derived` example only with the flag on, within `GUIDE_MAX_CHARS` in every phase.
- [ ] AC13. The FilterBar of `filterbar_derived` equals the FEAT-1078 §2 golden literal; the example validates with every flag on.
- [ ] AC14. Tests that need the new vocabulary use the `filterbar_v2` fixture (F1); `enable_all_features` includes `filterbar-v2`.
- [ ] AC15. `interactive_html.py` and `ssr_html.py` follow the §2 renderer table; legacy FilterBar output is unchanged (existing tests green).
- [ ] AC16. `revendor.py --target svelte` writes `a2ui/__fixtures__/filterbar-derived.json` equal to svelte's golden, and refuses (exit 1, nothing written) when an existing file differs; `--target report-builder` vendors `valid/filterbar_derived.json` with the artifact.
- [ ] AC17. M8 runs only after FEAT-1078 has merged. It opens `filterbar-v2`, bumps `PARROT_CATALOG_VERSION` (the D25 guard passes), regenerates artifact + lock, flips the gate test and re-vendors to svelte and report-builder. Its commit names the renderer merge SHA and tests.
- [ ] AC18. No public symbol, file or dependency beyond §3 skeletons, §6 Edit Sites and §7 External Dependencies; `ruff check` clean on touched files; the Validation Contract passes.
- [ ] AC19. `wiki/outputs/a2ui-system-a-and-interactions.md` documents `filterbar-v2` (`parrot sdd techwiki check`).

---

## 6. Codebase Contract

All anchors: `origin/dev` @ `8ed92123a6` (contains FEAT-950 merge `5dbbe549ec`). Short paths are under `packages/ai-parrot/src/parrot/outputs/a2ui/`.

### Verified Imports

```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix          # verified: catalog/_conformance.py:47
from parrot.outputs.a2ui.catalog.parrot._interactions import TONE_THRESHOLDS_SCHEMA, interactions_schema  # datatable.py:25
from parrot.outputs.a2ui.catalog import register_component                  # filterbar.py:25
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree           # filterbar.py:26
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES      # guide.py:16, revendor.py:29
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION         # revendor.py:28
```

### Existing Class Signatures

```python
# catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset()                                      # :37 (gate closed)
TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {...}                                # :56
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]: ...   # :310 (deepcopy; KPICard/interactions/groupBy)
def render_instructions(text: str) -> str: ...                                       # :335 (⟦feature|text⟧, ⟦!feature|text⟧)

# catalog/parrot/filterbar.py
FILTERBAR_SCHEMA: dict[str, Any] = {...}       # :29; items required ["column","label","options"] :66
FILTERBAR_INSTRUCTIONS = (...)                 # :73
def _lower_filter(*, column, label, options, multiple, node_id, param=None) -> BasicNode: ...  # :83; pre-select :112; extensions :113
class FilterBarComponent: SCHEMA, INSTRUCTIONS; def lower(self, component, data_model) -> BasicTree  # :127-155

# catalog/parrot/datatable.py
DATATABLE_SCHEMA = derive_schema(StructuredTableConfig, ...)   # :28; $defs.TableColumn exported at parrot_catalog.json:493
DATATABLE_INSTRUCTIONS = (...)                                 # :125; last segment :136

# catalog/_conformance.py
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})  # :90
def _finding(code, message, comp, prop, action, path=None) -> _Finding                              # :195
def _check_props(comp, name, resolved, findings) -> None                                           # :236 (top-level only; ends :315)
def _analyze(component, *, origin, surface_catalog_id, check_origin_rules=True)                    # :354; strip gate :376
_TARGET_TYPES = {...}                                                                               # :386
_CROSS_COMPONENT_CODES = frozenset({...})                                                           # :398
def _check_targets(call, args, by_id, *, complete, owner) -> list[dict]                            # :438
def _pointer_get(data, pointer) -> tuple[bool, Any]                                                 # :635
def validate_components(components, *, origin, surface_catalog_id, is_update=False,
                        existing_components=None, props_mode="report", allow_interactions=True,
                        data_model=None) -> list[dict]                                              # :810; KPICard hook :891
def strip_unknown_props(components, *, origin, surface_catalog_id) -> tuple[list, list[dict]]      # :901

# catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.1.0"   # :56
UNKNOWN_PROP = "UNKNOWN_PROP"                  # :108 ; AGGREGATE_INVALID :140 ; VALIDATION_CONTEXT_INCOMPLETE :142

# catalog/__init__.py
_DATA_SOURCES_KEY = "parrot_data_sources"      # :519
def _validate_filter_params(envelope, sources, issues) -> None   # :538
def validate_envelope(envelope, *, origin=..., surface_catalog_id=None, props_mode="report",
                      allow_interactions=True, existing_components=None) -> None   # :779; _validate_mermaid_sources call :1055

# catalog/parrot/guide.py
GUIDE_MAX_CHARS: Final[int] = 9_000            # :20
def _variants(enabled: frozenset[str], levels: int) -> str   # :72; last line :92
_FULL_DOCUMENT_FEATURES = frozenset({"cross-filter"})        # :124
def build_guide(enabled: frozenset[str] | None = None) -> str   # :153

# catalog/parrot/guide_examples.py
EXAMPLES: Final[dict[str, dict[str, Any]]] = {...}   # :89; last entry "nested_grouped_table_3" :257

# catalog/export.py
schema = offered_schema(definition.name, schema)   # :310 ; render_artifact / main(--write/--check)
# catalog/_model.py
schema = _interactions.offered_schema(component, registered.definition.schema_)   # :185; model_from_schema :113 ignores allOf/if

# scripts/a2ui/revendor.py
SHARED_GOLDEN = ("cross_filter", "interactions-agent-authored.json")   # :42 ; PHASE1_FEATURES :45
def revendor(target: str, root: Path, subdir: str | None = None) -> None   # :135 ; shared golden write :161-163

# packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/
ssr_html.py:637          def _render_filterbar_summary(self, node, degradations) -> str
interactive_html.py:1186 return self._render_filterbar_interactive(node)
interactive_html.py:1190 def _render_filterbar_interactive(self, node: BasicNode) -> str

# tests/outputs/a2ui/conftest.py: phase1 :27, enable_all_features :40
# tests/outputs/a2ui/catalog/test_conformance_props.py: FilterBar left alone :56; STRIP_COMPONENTS equality :62
# tests/outputs/a2ui/catalog/test_interactions.py: test_gate_starts_closed :23
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| FilterBar/DataTable narrowing | `offered_schema` | new branches before `return out` | `_interactions.py:310-333` |
| `_check_filter_items`, `_check_column_date_format` | `_check_props` | call before `_check_caps` | `_conformance.py:315` |
| `_check_filterbar` | `validate_components` | call beside the KPICard aggregate hook | `_conformance.py:891` |
| `_validate_filter_sources` | `validate_envelope` | call before `_validate_mermaid_sources` | `__init__.py:1055` |
| FilterBar guide line | `_variants` | appended line | `guide.py:92` |
| svelte golden | `revendor` | after the shared golden write | `revendor.py:161-163` |

### Does NOT Exist (Anti-Hallucination)

- ~~`filterbar-v2`, `FILTERBAR_V2`, `optionsFrom`, `boundsFrom`, `dateFormat`~~ anywhere under `outputs/a2ui/` (query: `grep -rn "filterbar-v2\|optionsFrom\|boundsFrom\|dateFormat" packages/ai-parrot/src/parrot/outputs/a2ui/` → empty).
- ~~`_check_filterbar`, `_check_filter_items`, `_validate_filter_sources`~~; ~~any `FILTER_*` code other than `FILTER_PARAM_UNKNOWN_SOURCE`/`FILTER_PARAM_UNDECLARED`~~ (`__init__.py:521-523`).
- ~~Item-level or column-level prop checks in `_check_props`~~: it walks top-level keys only (`_conformance.py:244`).
- ~~Runtime jsonschema validation of component props~~: `validate_envelope` validates the wire envelope (`validate_message`) and conformance findings only; component `SCHEMA`s are enforced through `offered_schema` + conformance, export and `component_model`.
- ~~`if`/`then`/`allOf` support in `model_from_schema`~~ (`_model.py:113`): it maps `properties`, `type`, `enum`, `items` only.
- ~~A paged flag on `LinkedDataSource`~~ (`linked/models.py:207`): paging is renderer-side.
- ~~`parrot_time_zone` emission~~ in this repository.
- ~~A `filterbar-derived.json` / `filterbar_derived.json`~~ in this repository's fixtures; ~~`SVELTE_FILTERBAR_GOLDEN`~~ in `revendor.py`.

### Edit Sites (Blueprint Anchors)

Verified against: `8ed92123a6`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `catalog/parrot/_interactions.py` | MODIFY | `TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {` | `:56` | 1 |
| `catalog/parrot/_interactions.py` | MODIFY | `if component == "DataTable" and isinstance(props.get("groupBy"), dict):` | `:327` | 1 |
| `catalog/parrot/_interactions.py` (M8) | MODIFY | `ENABLED_FEATURES: frozenset[str] = frozenset()` | `:37` | 1 |
| `catalog/parrot/filterbar.py` | MODIFY | `FILTERBAR_SCHEMA: dict[str, Any] = {` | `:29` | 1 |
| `catalog/parrot/filterbar.py` | MODIFY | `FILTERBAR_INSTRUCTIONS = (` | `:73` | 1 |
| `catalog/parrot/filterbar.py` | MODIFY | `value = [choice_options[0]["value"]] if len(choice_options) == 1 else []` | `:112` | 1 |
| `catalog/parrot/filterbar.py` | MODIFY | `param=f.get("param"),` | `:145` | 1 |
| `catalog/parrot/datatable.py` | MODIFY | `DATATABLE_SCHEMA["properties"]["style"] = {` | `:38` | 1 |
| `catalog/parrot/datatable.py` | MODIFY | `"(`truncated` or `totalRows` present).⟧ Display-only."` | `:136` | 1 |
| `catalog/_conformance.py` | MODIFY | `STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})` | `:90` | 1 |
| `catalog/_conformance.py` | MODIFY | `    _check_caps(name, comp, findings)` | `:315` | 1 |
| `catalog/_conformance.py` | MODIFY | `_CROSS_COMPONENT_CODES: Final[frozenset[str]] = frozenset(` | `:398` | 1 |
| `catalog/_conformance.py` | MODIFY | `if data.get("component") == "KPICard" and "cross-filter" in _ix.ENABLED_FEATURES:` | `:891` | 1 |
| `catalog/base.py` | MODIFY | `AGGREGATE_INVALID = "AGGREGATE_INVALID"` | `:140` | 1 |
| `catalog/base.py` (M8) | MODIFY | `PARROT_CATALOG_VERSION: Final[str] = "1.1.0"` | `:56` | 1 |
| `catalog/__init__.py` | MODIFY | `    _validate_mermaid_sources(envelope, issues)` | `:1055` | 1 |
| `catalog/parrot/guide.py` | MODIFY | `"- Tones: good/warn/bad/neutral; hl on a KPI only; info on a callout only.",` | `:92` | 1 |
| `catalog/parrot/guide_examples.py` | MODIFY | `    "nested_grouped_table_3": {` | `:257` | 1 |
| `catalog/parrot/spec/parrot_catalog.json`, `version.lock` (M8) | MODIFY (regenerated) | — | — | — |
| `scripts/a2ui/revendor.py` | MODIFY | `SHARED_GOLDEN = ("cross_filter", "interactions-agent-authored.json")` | `:42` | 1 |
| `scripts/a2ui/revendor.py` | MODIFY | `        shared.write_bytes((fixtures_dir / "valid" / f"{SHARED_GOLDEN[0]}.json").read_bytes())` | `:163` | 1 |
| `…/a2ui_renderers/interactive_html.py` | MODIFY | `def _render_filterbar_interactive(self, node: BasicNode) -> str:` | `:1190` | 1 |
| `…/a2ui_renderers/interactive_html.py` | MODIFY | `return self._render_filterbar_interactive(node)` | `:1186` | 1 |
| `…/a2ui_renderers/ssr_html.py` | MODIFY | `def _render_filterbar_summary(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:` | `:637` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `def enable_all_features(monkeypatch):` | `:40` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | MODIFY | `assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart"}` | `:62` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/filterbar_derived.json` | CREATE (rendered by `revendor.py --render-fixtures`) | — | — | — |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | append a section | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- **D16, lazily**: the gate is read inside `offered_schema`, `_check_props`, `validate_components`, `_validate_filter_sources` and `build_guide` on every call; nothing is snapshotted; `SCHEMA`s keep the full contract and are never mutated (deep copies only).
- **D18 strip semantics**: one warning `{code, component, path, prop, action}` per dropped key; bindings never touched; hard findings never stripped.
- **Soft before hard**: the hard FilterBar shape check validates each item with the soft-dropped keys removed.
- **Lazy cross-module import** in `offered_schema` (as `_model.py:174` does) so `_interactions.py` stays import-cycle free.
- `jsonschema.Draft202012Validator` as `_conformance.py:553`; `logger`, never `print` (except the existing `revendor.py` stderr message pattern).

### Known Risks / Gotchas

- **FilterBar joining the strip set changes today's behaviour** for any emitter that puts an unknown key on a FilterBar. Today it passes silently (`test_conformance_props.py:56`). Existing in-repo emitters use legacy props only (e.g. `linked/contract/fixtures/envelopes/linked_epson_dashboard.json:71,118`). The conformance call-site tests must stay green.
- **Off-state byte identity (AC2)** is the property that lets M1–M7 merge without a version bump. Any drift in `offered_schema("FilterBar")`, the instructions or `build_guide()` while off shows up as `export --check` failing.
- **Guide budget**: the FilterBar line plus `filterbar_derived` (dataModel omitted, since `requires ⊄ _FULL_DOCUMENT_FEATURES`) must fit 9,000 characters with every flag on.
- **`model_from_schema` ignores `if/then`**: the structured-output model is looser than the schema; the hard `FILTER_SHAPE_INVALID` check is what enforces shapes.
- **Source-name resolution must match svelte M6 (`filter-sources.ts`)** — see §8 Q2. The validator raises only provable cases, so a mismatch can only miss errors, never reject a valid surface built on a lane key.
- **Version (D25)**: FEAT-950's own Module 8 also regenerates the artifact. Whichever gate opens second must bump above the first; M8 reads the version on `dev` when it runs.
- **Re-vendoring writes into other checkouts**; `revendor.py` never runs git there; the equality check runs before any write.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `jsonschema` | already a dependency (`_conformance.py:20`) | per-control item validation |

No new dependency.

---

## Decisions

```yaml
schema_version: 1
document_id: a2ui-filterbar-catalog-gate
entries:
  - id: filterbar-v2-gate
    statement: The FilterBar v2 descriptor and DataTable.columns[].dateFormat are offered only while filterbar-v2 is in ENABLED_FEATURES; with it off the offered schemas, instructions, guide and artifact are byte-identical to before this feature.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py]
    contradicts: []
    supersedes: []
    rationale: FEAT-950 D16 — offering a vocabulary the renderer does not ship teaches agents to author dead widgets; byte identity lets the work merge before the renderer without a version bump.
    rejected_alternatives: [a separate FilterBar component name, opening the vocabulary with the cross-filter gate]
  - id: filterbar-in-strip-set
    statement: FilterBar joins the D18 strip set; unknown FilterBar props, including keys inside filters[] items, are dropped with a warning (raised in tests).
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py]
    contradicts: []
    supersedes: []
    rationale: brainstorm Q-1 and FEAT-950 D8/D18 — the FilterBar instructions are in step with its schema, so the gate widens to it deliberately.
    rejected_alternatives: [reject unknown FilterBar props as hard errors]
  - id: filterbar-hard-codes-opted-in-only
    statement: The FilterBar hard validator codes apply only with filterbar-v2 on and only to opted-in bars; legacy bars keep their current validation.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py]
    contradicts: []
    supersedes: []
    rationale: existing surfaces and emitters must not start failing; the renderer applies the same opted-in rule.
    rejected_alternatives: [apply the new codes to every FilterBar]
  - id: filterbar-golden-shared
    statement: The FilterBar of the filterbar_derived example equals navigator-svelte FEAT-1078's golden, and revendor.py refuses to overwrite a different svelte golden.
    relation: requires
    about: [outputs]
    targets: [file:scripts/a2ui/revendor.py, file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py]
    contradicts: []
    supersedes: []
    rationale: one golden for both repositories, as FEAT-950's shared cross-filter golden.
    rejected_alternatives: [hand-maintained copies in each repository]
```

## Decision Waivers

## Worktree Strategy

- **Isolation**: one feature worktree `feat-FEAT-967-a2ui-filterbar-catalog-gate`; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph** (evidence):
  - M2 → M1 (`DATE_RECIPE_SCHEMA`).
  - M3 → M1, M2 (`FILTERBAR_V2`, offered item schema, `DATE_RECIPE_PATTERN`).
  - M4 → M3 (codes in `base.py`, `_is_opted_in`).
  - M5 → M1, M2 (the example validates under the flag).
  - M6 → M1 (`parrot_filter_control`).
  - M7 → M5 (`EXAMPLES["filterbar_derived"]`).
  - M8 → M1–M7 plus navigator-svelte FEAT-1078.
  - Expected concurrency: M2 ∥ M6 after M1; M4 ∥ M5 after M3/M2.
- **Shared files** (serialize): `_interactions.py` (M1, M8); `base.py` (M3, M8); `filterbar.py` (M1 only); `test_guide.py` (M5); `test_export_artifact.py` (M7).
- **Exclusive resources** (`parallel: false`): M8 — regenerated `parrot_catalog.json` + `version.lock` and the re-vendor into other checkouts.
- **Cross-feature dependencies**: FEAT-950 + PR #2269 — **merged** (P2 met). navigator-svelte FEAT-1078 merged before M8. Report-builder `set_filter_bar` consumes the vendored contract after M8.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d0d3dac38b8b471d002380979d83e142af7438f9aec2088e562598cbc0037d1e evaluation_digest=sha256:453ea4d17581df8166931cdc9dfeb4b2a5b27d4ef0e40c3e10458805fb4a6c23 rules_version=1 status=invalid -->

Audit status: `invalid` (exit 2)

Findings:
- none

Diagnostics:
- `SPEC_INVALID_ID`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md; message: unknown subsystem 'outputs' in about; did you mean: bots
- `SPEC_INVALID_ID`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md; message: unknown subsystem 'outputs' in about; did you mean: bots
- `SPEC_INVALID_ID`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md; message: unknown subsystem 'outputs' in about; did you mean: bots
- `SPEC_INVALID_ID`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md; message: unknown subsystem 'outputs' in about; did you mean: bots

Coverage:
- Subsystems: not recorded
- Unmapped tags: a2ui, catalog, conformance, filterbar, phase-gate, report-builder
- Targets resolved: 6/6
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 6,
    "targets_total": 6,
    "unmapped_tags": [
      "a2ui",
      "catalog",
      "conformance",
      "filterbar",
      "phase-gate",
      "report-builder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_INVALID_ID",
      "decision_id": "adr:spec:a2ui-filterbar-catalog-gate#filterbar-golden-shared",
      "message": "unknown subsystem 'outputs' in about; did you mean: bots",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md"
    },
    {
      "code": "SPEC_INVALID_ID",
      "decision_id": "adr:spec:a2ui-filterbar-catalog-gate#filterbar-hard-codes-opted-in-only",
      "message": "unknown subsystem 'outputs' in about; did you mean: bots",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md"
    },
    {
      "code": "SPEC_INVALID_ID",
      "decision_id": "adr:spec:a2ui-filterbar-catalog-gate#filterbar-in-strip-set",
      "message": "unknown subsystem 'outputs' in about; did you mean: bots",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md"
    },
    {
      "code": "SPEC_INVALID_ID",
      "decision_id": "adr:spec:a2ui-filterbar-catalog-gate#filterbar-v2-gate",
      "message": "unknown subsystem 'outputs' in about; did you mean: bots",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/.sdd-clones/ap-filterbar-spec/sdd/specs/a2ui-filterbar-catalog-gate.spec.md"
    }
  ],
  "evaluation_digest": "sha256:453ea4d17581df8166931cdc9dfeb4b2a5b27d4ef0e40c3e10458805fb4a6c23",
  "exit_code": 2,
  "findings": [],
  "input_digest": "sha256:d0d3dac38b8b471d002380979d83e142af7438f9aec2088e562598cbc0037d1e",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:e488c08a05f966a5d3e509a9ff0abea88a76a668c8247bdbd192f0d697745331",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "invalid"
}
```

## 8. Open Questions

- [ ] **Q1 — Severity of the FilterBar shape/semantic codes.** Recommendation (applied in this spec): **hard**, through the repair loop, only for opted-in bars with the flag on, while unknown keys stay soft (D8). Alternative: soft, letting the renderer degrade to a disabled field. Hard costs a retry, and after 3 attempts the producer degrades the whole surface to text (FEAT-950 D8 rationale); soft ships a disabled filter silently. — *Owner: Juan*
- [ ] **Q2 — Source-name resolution parity with svelte M6.** This spec resolves `optionsFrom.source` as a `parrot_data_sources` key first, then a data-model pointer (leading `/` optional). Recommendation: confirm against FEAT-1078 M6 `filter-sources.ts` when that task lands, and align the M4 docstring there if they differ (validator-only impact, §7). — *Owner: Juan / navigator-svelte*

Resolved (carried from FEAT-1078 / its brainstorm / the operator brief — not reopened):

- [x] **Q-1 Phase gate** — *Resolved in brainstorm*: FEAT-950 D16/D25, a new `filterbar-v2` flag and gate built on FEAT-950 after it merges (P2, now met); unknown FilterBar props stripped with a warning (D8) while the flag is off. → §2 Overview, M1, M3, AC1–AC6.
- [x] **R3 Recipe source** — *Resolved in FEAT-1078*: `DataTable.columns[].dateFormat` is the date display/search recipe, behind the same gate, validated as a recipe pattern; recipe union `{date}|{display{type, format, ratioInUnitRange}}`; with no recipe the renderer searches the displayed text. → §2 Descriptor contract, M2, AC5.
- [x] **The gate opens last** — *Operator brief*: in this spec's gate task, linking the svelte renderer commit and tests. → M8, AC17.
- [x] **Re-vendor + equality** — *Operator brief*: re-vendor to svelte and report-builder; the vendored golden must equal svelte's. → M7, AC16.
- [x] **F1** — *Operator brief*: tests use a flag-enabled fixture. → M5, AC14.
- [x] **Q-6 (part)** — *Resolved in brainstorm*: `a2ui-compile.ts`'s allowlist is not widened; native FilterBar descriptors stay top-level props and lowering keeps the `ChoicePicker` shape. → §2 HTML renderers, AC4.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no exploration document in this repository; the source brainstorm in navigator-svelte has status `exploration`, not `accepted`, and went through three review rounds before FEAT-1078).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-system-a-and-interactions.md` — update: a "FilterBar v2 (`filterbar-v2`)" section (gate, descriptor, codes, `dateFormat`, HTML renderer behaviour, re-vendoring).
- **API modules**: `parrot.outputs.a2ui.catalog.parrot.filterbar`, `parrot.outputs.a2ui.catalog._conformance`.

---

## Design Compliance

Design checked against `CLAUDE.md` and `.claude/rules/codebase-conventions.md`. The checkboxes describe the proposed design; implementation criteria in §5 remain unchecked.

- [x] Async-first / aiohttp: no I/O on runtime paths (schema dicts, pure checks); `revendor.py` is an offline script. No `requests`/`httpx`/`starlette`/`langchain`; `logger`, not `print`, in production code.
- [x] Pydantic v2 untouched; `StructuredTableConfig`/`TableColumn` not changed. Google docstrings, strict type hints, 120 columns.
- [x] `AbstractClient` and `clients/base.py` untouched.
- [x] Reuse first: FEAT-950's gate (`ENABLED_FEATURES`, `offered_schema`, `render_instructions`, `build_guide`, strip, export, `revendor.py`, `check_catalog_version.py`), `jsonschema` (already a dependency), `_pointer_get`, `LinkedSources`. No new dependency, no package-data.
- [x] Workspace layout: source under `packages/ai-parrot/src/parrot/` and `packages/ai-parrot-visualizations/src/parrot/`; tests beside their distributions; scripts under `scripts/a2ui/`.
- [x] Minimal diffs: only the §6 Edit Sites; legacy FilterBar behaviour preserved (lowering golden, legacy bars, off-state artifact).
- [x] Validation at trust boundaries kept: agent-authored FilterBar descriptors are validated (soft strip + hard codes); the hard checks never raise on malformed input.
- [x] Tests: `pytest` with `PYTHONPATH=packages/<dist>/src` in the worktree; the Validation Contract lists the operands; no full-suite run by hand.
- [x] Secrets: none.
- [x] Docs: §10, `parrot sdd techwiki check`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Claude (unattended, for Juan) | Initial draft from navigator-svelte FEAT-1078 rev 0.7 §7 (ai-parrot row), its brainstorm § Catalog gate, and FEAT-950. FEAT-967 pre-reserved. Anchors first read on the FEAT-950 head `d788f4269c`; after the operator reported the merge (`5dbbe549ec`), re-verified on `origin/dev` `8ed92123a6` (all lines unchanged); P2 marked met |
