---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, section-cards, epson, executive-summary]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.section, parrot.outputs.a2ui.catalog.parrot._head, parrot.outputs.a2ui.catalog.parrot._interactions]
---

# Feature Specification: A2UI catalog — section cards, head icon and note, ledger share total, split click

**Feature ID**: FEAT-1095 (label `a2ui-catalog-section-cards`)
**Date**: 2026-12-29
**Author**: Emmanuel Arroyo (with Claude)
**Status**: approved (Emmanuel, 2026-12-29)
**Target version**: `parrot-catalog` **1.10.0** (opened by M6 once navigator-svelte renders every piece)
**Source brainstorm**: navigator-svelte `sdd/proposals/epson-definitiva-gaps.brainstorm.md` (branch
`fix/epson-thermometer-tiles`, commit `5b7eed70c`), **Option B**, accepted by Emmanuel on 2026-12-29. This spec is the
**ai-parrot part** of that initiative; the navigator-svelte renderer and the navigator-report-builder model/port have
their own specs.

---

## 1. Motivation & Business Requirements

### Problem Statement

The Epson Executive Summary is ported to a native A2UI / Report Builder report with the System A v2 look ("Definitiva ·
Epson", approved 2026-12-16). After the 2026-12-29 visual pass, the differences left against the mock need the catalog:

1. **A section is one card.** The mock groups several pieces under one head: Coverage (Direct/Indirect bars + Direct
   coverage by retailer), Field execution (3 KPIs + cylinders), Attendee survey (3 KPIs), Training events (Events bar
   + KPIs). The catalog has no grid-placed container with a head; the port fakes section titles with banner InfoCards
   above loose cards.
2. **Icon chip next to every card title** (pin, chart, star, calendar, people, check). Chart, DataTable and InfoCard
   have no icon prop (only KPICard has one).
3. **A data-driven note next to the title**: "1,048 stores", "17 people", "Top 10 of 108". A static string goes stale;
   it must come from the rows and follow the surface filters.
4. **Ledger total row "Total" and "100%"**: `totalLabel` is accepted only on grouped (and pivot) tables, and nothing
   marks a share-of-total column, so the ledger reads "Grand Total … —".
5. **The Events split bar opens "Events by Retailer"**: conformance says a `split` chart emits no clicks, so the port
   keeps a duplicate "Completed events" KPI only to keep that interaction.

The catalog is the contract between the design agent, Report Builder (authoring + lint) and navigator-svelte
(rendering); none of these can be authored or rendered until they are declared here.

### Goals
- G1. A parrot `Section` component: a card with a head (title, optional icon and note) that holds several existing
  pieces by reference (`children` ids), placed on the grid like any widget.
- G2. `icon` (head icon chip) on `Chart`, `DataTable`, `InfoCard` and `Section`.
- G3. `meta` (head note) on the same four components: a short template filled by the renderer from an aggregate of the
  component's rows (or of another component's rows, the `KPICard.aggregate` contract) and from row counts, so it
  follows cross-filters.
- G4. `totalLabel` accepted on `style: "ledger"` tables, and a `TableColumn.shareOf` reference whose total cell reads
  100%.
- G5. `pointClick` on `Chart` `variant: "split"`, one event per segment.
- G6. Each addition ships behind its own closed gate (the catalog's pattern) and all open in one export that bumps the
  catalog to 1.10.0 and regenerates `spec/parrot_catalog.json` + `version.lock`.

### Non-Goals (explicitly out of scope)
- The navigator-svelte renderer (section card, head chip/note, split buttons, ledger total, equal-height bands, v2
  styling) — its own spec.
- Report Builder (grid-placed `Section` in the definition model, emission, lint) and the Epson port — their own spec.
- Equal card heights per row: a renderer layout concern, no catalog prop.
- Rejected in brainstorm: composing sections from basic `Card`/`Column`/`Row`/`Text` (Option A) and layout-only
  grouping by a `section` key (Option C) — see the brainstorm.
- Deferred: `section-in-overlay` — sections inside detached overlays; nothing in the mock needs it.
- Deferred: `meta-i18n-templates` — translated note templates; port text is English like its titles.
- Deferred: `section-map-children` — `Map` (or other widgets) inside a section; the mock only needs charts, tables,
  KPIs and KPI rows.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fec5bc7bef7100ded585720ad24d74f7c24467dc57b0f7379adce2dc9a9d2951 evaluation_digest=sha256:c2d60cc98912df816f2488646f03af1a1b9749dfcde3eebd21e6e962b89a9c0a rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools

## 2. Architectural Design

### Overview

All five additions follow the mechanics FEAT-984/985/1091 established:

1. Presentation-only props are hand-added to the component schema (as `style` and `pageSize` are in
   `datatable.py:45,52`), not to the `Structured*Config` models (frontend-agnostic contracts).
2. Each addition has a gate constant in `_interactions.py`; while closed, `offered_schema()` strips its props, enum
   values or `interactions` events, and `GATED_COMPONENTS` hides `Section` as a whole (export, guide, validation).
3. Guide prose gets `⟦<gate>|…⟧` segments, shown only while the gate is open.
4. `_conformance.py` soft-drops a gated prop used while its gate is closed and validates shapes when open.
5. Release (M6): add the five gates to `ENABLED_FEATURES`, bump `PARROT_CATALOG_VERSION` to `1.10.0`, run
   `python -m parrot.outputs.a2ui.catalog.export --write <spec path>` and `--check`.

**`Section`** (gate `section-cards`): display-only parrot component.
- `title` (required, ≤ 80), `icon`, `meta` (the head props below) and `children` (1–8 component ids, wire adjacency
  list). `allowed_children = ["Chart", "DataTable", "KPICard", "Row"]` — a `Row` of KPIs renders as a KPI row; a
  `Section` inside a `Section` is refused by the existing `UNALLOWED_CHILD` check.
- No events. Children keep their own props, data, interactions and menus.
- The catalog models only wire-level `children` ids and the 1–8 cap; Report Builder owns its panel limits
  (`MAX_PANEL_WIDGETS`, dataset reuse) and emits a valid flat graph. No panel descriptor enters the catalog.
- `lower()` returns `Card(id=section.id, metadata.extensions.parrot_icon=<icon>) > Column > [Text(title,
  parrot_role=title), <child ids…>]`; the note is not lowered (a basic renderer cannot compute it). To reference
  existing components, `BasicNode.children` accepts plain id strings, which `to_components()` passes through
  unchanged. This works because every allowed child is itself a top-level component lowered on its own with its root
  id kept (`Chart`/`DataTable`/`KPICard` lower to `id=component.id`; `Row` is a primitive).
- `Section` joins `STRIP_COMPONENTS` so closed or unknown props are repaired like the other parrot components.

**Head props** (gates `head-icon` and `head-meta`, on `Chart`, `DataTable`, `InfoCard`, `Section`):
- `icon`: `"<prefix>:<name>"` (same pattern as `iconMap` values, `_ICON_NAME_RE`). No colour.
- `meta`: `{template, aggregate?}`. `template` ≤ 40 chars with placeholders `{value}` (the aggregate, formatted as a
  number), `{rows}` (row count after filters) and `{shown}` (rows on screen for a paged table, else `{rows}`).
  `aggregate` = `{source?, column, fn}` with the `KPICard.aggregate` vocabulary (`kpicard.py:147`); `source` defaults
  to the component's own rows; on a `Section` it is required (a section has no rows). `source` must name a component
  on the surface or a `/path` data-model pointer (same rule as `KPICard.aggregate`). `{value}` without `aggregate`, or
  any other placeholder, drops `meta` with a finding.
- Rendering contract (for the renderer spec, declared here so it is one contract): `{value}` is formatted en-US with
  thousands separators and at most 2 decimals; `{rows}`/`{shown}` are integers. When the aggregate is null (missing or
  non-numeric column, sum/avg of no rows) the renderer omits the whole note — never "NaN" or "0 stores".
- Head icons require the `<prefix>:<name>` pattern (as tile icons do); `KPICard.icon` keeps its current free form and
  is not touched by this spec.
- Examples: `"{value} stores"` + `{column: "stores", fn: "sum"}`; `"Top {shown} of {value}"` +
  `{column: "completed", fn: "sum"}`.

**Ledger share total** (gate `ledger-share-total`):
- `totalLabel` is accepted on `style: "ledger"` (still on grouped, pivot behind `dashboard-parity`). A ledger always
  draws its total row (`totalRow` keeps its default `true`); grouped/pivot behaviour is unchanged.
- `TableColumn.shareOf: "<column>"` (Emmanuel, 2026-12-29, design research S7): the column is the share of the
  named base column. The renderer computes each cell as `row[base] / Σ base` over the rows **after filters** and shows
  it as a percent; the total cell reads 100%. So the shares always add to the whole, also after a cross-filter. The
  column's own values in the data (if any) are ignored; the base must be another numeric column of the table. Other
  percent columns are still never summed. Meaningful only with a total row; on a style other than `ledger` (and a
  variant other than `grouped`) it is dropped with a finding.

**Split click** (gate `split-click`): `Chart` `variant: "split"` emits `pointClick` (never `blankClick`, never drill).
Payload: `category` = the segment label (the row's `x` value, or the series name when one row is split by series),
`value` = the segment value — the tiles pattern (`_conformance.py:945-952`). The Chart guide sentence "split emits no
clicks" changes with the gate, and `interactions_schema("Chart")` offers `pointClick` for it.

### Component Diagram
```
_head.py (HEAD_ICON_SCHEMA, HEAD_META_SCHEMA) ──► chart.py / datatable.py / infocard.py / section.py schemas
section.py (Section, lower) ──► base.to_components (id passthrough)
_interactions.py (5 gates, GATED_COMPONENTS, offered_schema strips)
        │
        ▼
_conformance.py (soft drops, shape checks, split pointClick, ledger totalLabel)
        │
        ▼ M6
export.py ──► spec/parrot_catalog.json + version.lock (1.10.0) ──► vendored by navigator-svelte / RB
```

### Integration Points
| Existing Component | Integration Type | Notes |
|---|---|---|
| `catalog/parrot/_interactions.py` | extends | 5 gate constants, `GATED_COMPONENTS["Section"]`, `offered_schema` strips, `ENABLED_FEATURES` at release |
| `catalog/_conformance.py` | extends | head-prop checks, ledger `totalLabel`, `shareOf` placement, split `pointClick` |
| `catalog/parrot/chart.py`, `datatable.py`, `infocard.py` | extends | hand-added `icon`/`meta` (+ `shareOf` on TableColumn), guide segments |
| `catalog/base.py` | modifies | `BasicNode.children` accepts id strings; `to_components` passes them through; version at release |
| `catalog/parrot/__init__.py` | modifies | import `section` so it registers |
| navigator-svelte / navigator-report-builder | depend on | vendor the 1.10.0 artifact (their specs) |

### Data Models
```python
# Hand-added JSON Schema (not Pydantic models), shared by four components — catalog/parrot/_head.py
HEAD_ICON_SCHEMA = {"type": "string", "pattern": "^[a-z0-9-]+:[a-z0-9-]+$", "description": "..."}
HEAD_META_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["template"],
    "properties": {
        "template": {"type": "string", "maxLength": 40},
        "aggregate": {  # same vocabulary as KPICard.aggregate; source optional
            "type": "object", "additionalProperties": False, "required": ["column", "fn"],
            "properties": {"source": {"type": "string"}, "column": {"type": "string"},
                           "fn": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"]}},
        },
    },
}
# DataTable $defs.TableColumn.properties.shareOf = {"type": "string", "description": "base column name"}
```

### New Public Interfaces
Gate names `"section-cards"`, `"head-icon"`, `"head-meta"`, `"ledger-share-total"`, `"split-click"`; the `Section`
component; `HEAD_ICON_SCHEMA` / `HEAD_META_SCHEMA` (see §3).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: head props | R7 | `KPICard.aggregate` fn vocabulary — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py:147`; icon pattern `_ICON_NAME_RE` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:535`. Nothing shared declares head props: Does NOT Exist `HEAD_META_SCHEMA` (query: `grep -rn "HEAD_META\|\"meta\"" packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/`) | G2, G3, AC1–AC4 | `_head.py` (2 schemas, 1 check fn), 2 gates, schema wiring in 3 files | ~110 |
| M2: Section component | R7 | `register_component(allowed_children=…)` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:120`; child checks `_child_ids` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:529`; `GATED_COMPONENTS` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:145`. Does NOT Exist parrot `Section` (query: `grep -rn "register_component(\"Section\"" packages/ai-parrot/src/`) | G1, AC5–AC8 | `section.py` (schema, instructions, `lower`), id passthrough in `to_components` | ~120 |
| M3: ledger share total | R7 | `totalLabel` rule — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:413`; hand-added TableColumn props — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:43`. Does NOT Exist `TableColumn.shareOf` (query: `grep -rn shareOf packages/ai-parrot/src/`) | G4, AC9–AC10 | allowed-variant branch + one TableColumn prop + gate. | ~35 |
| M4: split click | R7 | tiles exception — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:952`. Does NOT Exist split `pointClick` (query: `grep -n split_click packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py`) | G5, AC11 | one more allowed variant + gate. | ~15 |
| M5: guide prose | R6 | `⟦gate|…⟧` segments — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:77` | G1–G5 | 6 segments | ~30 |
| M6: release 1.10.0 | R6 | `ENABLED_FEATURES` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:45`; `PARROT_CATALOG_VERSION` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:56` | G6, AC12–AC13 | 5 gate names, version, regenerated artifact | ~10 |
| M7: docs | R6 | `wiki/outputs/a2ui-system-a-and-interactions.md` | docs policy | one section per gate | ~60 (prose) |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 4 · deferred 3 · est. new LOC ~380

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Schemas in §2 Data Models; gates `head-icon`/`head-meta`; check rules in §2 | — |
| M2 | yes | Schema/`allowed_children`/`lower` shape in §2; `GATED_COMPONENTS` pattern (`Narrative`) | — |
| M3 | yes | Add `"ledger"` style to the allowed set when the gate is open; TableColumn prop as `dateFormat` | — |
| M4 | yes | Mirror `tiles_click` for `"split"` | — |
| M5 | yes | Segment style of `chart.py:77` | — |
| M6 | no | — | Opens only when navigator-svelte renders all five pieces (release coupling, §7) |
| M7 | yes | One subsection per gate | — |

### Module 1: Head props (`icon`, `meta`)
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_head.py` (new), `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py`,
  `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` (new).
- **Responsibility**: declare the two head props once and attach them to Chart, DataTable, InfoCard (and Section, M2);
  strip them while their gates are closed; validate icon names and `meta` placeholders when open.
- **Depends on**: existing modules only.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_head.py  (new)
  HEAD_ICON_SCHEMA: Final[dict[str, Any]]
  """Head icon chip: '<prefix>:<name>' (iconify name), never a colour."""
  HEAD_META_SCHEMA: Final[dict[str, Any]]
  """Head note: {template (<= 40, placeholders {value} {rows} {shown}), aggregate? {source?, column, fn}}."""
  HEAD_PLACEHOLDERS: Final[frozenset[str]] = frozenset({"value", "rows", "shown"})

  def head_props_schema() -> dict[str, Any]:
      """{'icon': HEAD_ICON_SCHEMA, 'meta': HEAD_META_SCHEMA} — deep copies, for hand-adding to a component schema."""

  # catalog/parrot/_interactions.py  (after CATEGORY_TILE_VARIANTS, verified: _interactions.py:106)
  HEAD_ICON: Final[str] = "head-icon"
  HEAD_META: Final[str] = "head-meta"
  #: components that carry the head props.
  HEAD_PROP_COMPONENTS: Final[tuple[str, ...]] = ("Chart", "DataTable", "InfoCard", "Section")

  # catalog/_conformance.py  (next to _check_category_tiles, verified: _conformance.py:548)
  def _check_head_props(comp: dict[str, Any], findings: list[_Finding]) -> None:
      """Gates closed: drop icon/meta with a finding. Open: drop an icon not matching _ICON_NAME_RE; drop meta whose
      template uses a placeholder outside HEAD_PLACEHOLDERS, uses {value} without aggregate, or (Section) has no
      aggregate.source. Never raises: soft findings only, like _check_category_tiles."""
  ```

### Module 2: `Section` component
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` (new), `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py`, `packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py` (new).
- **Responsibility**: a display-only card holding 1–8 children by id under a head; lowers to a basic `Card` that
  references the children; hidden as a whole while `section-cards` is closed.
- **Depends on**: M1 (`head_props_schema`).
- **Interface Skeleton**:
  ```python
  # catalog/parrot/section.py  (new)
  SECTION_SCHEMA: dict[str, Any]
  """title (required, <= 80), icon, meta (head_props_schema), children (1..8 ids). additionalProperties: False."""
  SECTION_INSTRUCTIONS: str

  @register_component("Section", allowed_children=["Chart", "DataTable", "KPICard", "Row"])  # verified: __init__.py:120
  class SectionComponent:
      """A card that groups several pieces under one head (FEAT-1095, gate section-cards). Display-only: no events."""
      SCHEMA = SECTION_SCHEMA
      INSTRUCTIONS = SECTION_INSTRUCTIONS

      def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
          """Card(id=component.id) > Column > [Text(title, parrot_role=title), *child ids]; meta is not lowered."""

  # catalog/_interactions.py  (modifies the line verified at _interactions.py:145)
  SECTION_CARDS: Final[str] = "section-cards"
  GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY, "Section": SECTION_CARDS}

  # catalog/base.py  (modifies base.py:221 and base.py:279)
  children: list[BasicNode | str] | ChildTemplate | None = None
  # to_components: a str child is an existing component id, passed through as-is (never walked, never emitted)
  ```

### Module 3: Ledger share total
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`,
  `packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py` (new).
- **Responsibility**: accept `totalLabel` on `style: "ledger"` while `ledger-share-total` is open; add
  `TableColumn.shareOf` (a column name), stripped while closed; dropped with a finding when it names itself, a
  missing or non-numeric column, or sits on a table whose style is not `ledger` and whose variant is not `grouped`.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py
  LEDGER_SHARE_TOTAL: Final[str] = "ledger-share-total"
  # catalog/parrot/datatable.py  (after the dateFormat line, verified: datatable.py:43)
  DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["shareOf"] = {"type": "string", "description": "..."}
  # catalog/_conformance.py  (modifies the totalLabel branch at _conformance.py:413)
  ```

### Module 4: Split click
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`, `packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py` (new).
- **Responsibility**: while `split-click` is open, `pointClick` is accepted on `variant: "split"` (category = segment
  label); `blankClick` and drill stay refused.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py
  SPLIT_CLICK: Final[str] = "split-click"
  # catalog/_conformance.py  (modifies tiles_click at _conformance.py:945-952: a split_click twin)
  ```

### Module 5: Guide prose
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py`.
- **Responsibility**: one `⟦gate|…⟧` segment per addition in the guide style: when to use a Section and what it may
  hold, `icon`, `meta` with the two examples of §2, ledger `totalLabel` + `shareOf`, split `pointClick`.

### Module 6: Release 1.10.0
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`, `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` (regenerated by `export.py`).
- **Responsibility**: when navigator-svelte renders the five pieces, add the gates to `ENABLED_FEATURES`, bump to
  `1.10.0`, regenerate the artifact and lock once (`export --write`, then `--check`).

### Module 7: Docs
- **Path**: `wiki/outputs/a2ui-system-a-and-interactions.md`.
- **Responsibility**: a section per gate (props, examples, what the renderer does, the release they open in).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_head_props_gated` | M1 | `icon`/`meta` absent from Chart/DataTable/InfoCard offered schemas while closed, present when open |
| `test_head_icon_pattern` | M1 | an icon not matching `<prefix>:<name>` is dropped with a finding |
| `test_head_meta_placeholders` | M1 | unknown placeholder, `{value}` without `aggregate`, template > 40 → `meta` dropped with a finding; valid examples kept |
| `test_head_meta_source` | M1 | `aggregate.source` naming no surface component and not a `/path` → `meta` dropped |
| `test_section_gated_component` | M2 | `Section` absent from the export/guide while closed; validates when open |
| `test_section_children_rules` | M2 | 0 or > 8 children refused; a nested `Section` refused (`UNALLOWED_CHILD`); dangling id refused |
| `test_section_meta_needs_source` | M2 | `meta.{value}` on a Section without `aggregate.source` dropped |
| `test_section_lower_references_children` | M2 | lowered tree is `Card > Column > [Text, child ids]`; `to_components` emits no copy of a referenced child; every allowed child type lowers keeping its id |
| `test_section_strip_components` | M2 | a closed or unknown Section prop is repaired (Section in `STRIP_COMPONENTS`) |
| `test_to_components_passes_id_strings` | M2 | a str in `children` is kept verbatim and never walked |
| `test_ledger_total_label` | M3 | `totalLabel` accepted on `style: ledger` when open, refused when closed |
| `test_share_of_reference` | M3 | `shareOf` stripped while closed; dropped with a finding when it names itself, a missing or non-numeric column, or sits off ledger/grouped; kept when valid |
| `test_split_point_click` | M4 | `pointClick` accepted on `variant: split` when open; `blankClick` still refused; refused when closed |

### Integration Tests
| Test | Description |
|---|---|
| `tests/outputs/a2ui/catalog/test_category_tiles.py` (existing) | tiles click exception unchanged |
| `tests/outputs/a2ui/catalog/test_spec_vendored.py` (existing) | artifact and lock in sync |
| `tests/outputs/a2ui/test_catalog_parity.py` (existing) | catalog/model parity unchanged |
| `tests/outputs/a2ui/catalog/test_guide.py` (existing) | guide renders with the new segments (M5) |
| `tests/outputs/a2ui/catalog/test_chart_guide_segments.py` (existing, extended) | each new segment appears only with its gate open (M5) |
| `tests/outputs/a2ui/catalog/test_export_artifact.py` (existing, updated at M6) | exact artifact/lock/version/gate set for 1.10.0 |
| `tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` (existing) | released gates unaffected |
| `tests/outputs/a2ui/test_catalog.py` (existing, extended) | surface-level graph: root → Section → Row/Chart/DataTable/KPICard; dangling and nested refused |

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py
markers: none

### Test Data / Fixtures
Synthetic nodes only: a Section with a Chart, a DataTable and a Row of three KPICards; a ledger with `completed` and a
`pct` share column; a split chart with Completed / Upcoming segments.

---

## 5. Acceptance Criteria

- [ ] **AC1** `Chart`, `DataTable`, `InfoCard` and `Section` accept `icon` and `meta` with the shapes of §2 Data Models.
- [ ] **AC2** While `head-icon` / `head-meta` are closed, the offered schemas and the exported artifact contain neither
      prop, and conformance drops them with a finding.
- [ ] **AC3** Conformance drops an icon that is not `<prefix>:<name>`, and a `meta` with an unknown placeholder, with
      `{value}` but no `aggregate`, or with a template over 40 characters.
- [ ] **AC4** The `meta` aggregate vocabulary (`fn`) equals `KPICard.aggregate`'s.
- [ ] **AC5** `Section` validates with a title and 1–8 children of type Chart, DataTable, KPICard or Row; a nested
      Section, an empty or > 8 list, or a dangling id is refused.
- [ ] **AC6** While `section-cards` is closed, `Section` is absent from the export, the guide and LLM validation.
- [ ] **AC7** `Section.lower()` yields `Card > Column > [Text title, child ids]`, and `to_components` emits each child
      once (under its own id), never a copy.
- [ ] **AC8** `Section` declares no events.
- [ ] **AC9** With `ledger-share-total` open, `totalLabel` is accepted on `style: "ledger"`; closed, it is refused as
      today.
- [ ] **AC10** `TableColumn.shareOf` names another numeric column of the table; it is stripped while its gate is closed
      and dropped with a finding when invalid or off ledger/grouped tables. The guide states that the renderer computes
      the shares from the base column after filters and the total reads 100%.
- [ ] **AC11** With `split-click` open, `pointClick` is accepted on `variant: "split"`; `blankClick` stays refused;
      closed, `pointClick` is refused as today.
- [ ] **AC12** At release, the five gates are in `ENABLED_FEATURES`, `PARROT_CATALOG_VERSION == "1.10.0"`, and
      `export --check` passes on the committed artifact and lock.
- [ ] **AC13** Existing catalog tests (`test_category_tiles.py`, `test_spec_vendored.py`, `test_catalog_parity.py`,
      `test_guide.py`) pass unchanged.
- [ ] **AC14** No colour value is introduced by any new prop (icon names and text only).
- [ ] **AC15** `wiki/outputs/a2ui-system-a-and-interactions.md` documents the five gates (`parrot sdd techwiki check`).
- [ ] **AC16** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

Verified on `dev` @ `f4b38cd928` (2026-12-29). Paths relative to `packages/ai-parrot/src/parrot/` unless noted.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_component                   # narrative.py:12
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, BasicNode, BasicTree  # narrative.py:13
from parrot.outputs.a2ui.models import Component                             # narrative.py:14
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION          # export.py:37
```

### Existing Class Signatures
```python
# outputs/a2ui/catalog/__init__.py
def register_component(name: str, *, requires_actions: bool = False, catalog_id: str = DEFAULT_CATALOG_ID,
                       is_primitive: bool = False, allowed_parents: list[str] | None = None,
                       allowed_children: list[str] | None = None, tool_only: bool = False) -> Callable[[type], type]:  # :120
def _child_ids(component: Component) -> list[str]:  # :529 — child/children ids, checked for DANGLING_CHILD / UNALLOWED_CHILD (:1262-1290)

# outputs/a2ui/catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.9.0"  # :56
class BasicNode(BaseModel):  # :183
    children: list[BasicNode] | ChildTemplate | None = None  # :221
def to_components(tree: BasicNode, *, id_prefix: str = "blk") -> list[Component]:  # :246
    #   :279  children_value = [_walk(child) for child in node.children]

# outputs/a2ui/catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset(...)  # :45 (1.9.0 set, 16 gates)
CATEGORY_TILES: Final[str] = "category-tiles"  # :102
CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)  # :106
GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}  # :145
def component_offered(name: str) -> bool:  # :148
_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]]  # :155
def _gate_open(feature: str) -> bool:  # :162
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:  # :536 (tiles strip :560)

# outputs/a2ui/catalog/_conformance.py
#   :413  for key in ("groupSort", "totalRow", "totalLabel"):  — "needs variant 'grouped'"
_ICON_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9-]+:[a-z0-9-]+$")  # :535
def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:  # :548
#   :945-952  tiles_click / "a chart with variant … emits no clicks"

# outputs/a2ui/catalog/parrot/chart.py
CHART_SCHEMA: dict[str, Any] = derive_schema(...)  # :27 ; guide segment "⟦category-tiles|" :77
# outputs/a2ui/catalog/parrot/datatable.py
DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA  # :43
DATATABLE_SCHEMA["properties"]["style"] = {...}  # :45 ; ["pageSize"] :52 ; "totalLabel" :220
# outputs/a2ui/catalog/parrot/infocard.py
INFOCARD_SCHEMA: dict[str, Any] = {...}  # :19
# outputs/a2ui/catalog/parrot/kpicard.py
#   :147  "aggregate": {source, column, fn: sum|count|avg|min|max|countDistinct}
# outputs/a2ui/catalog/parrot/narrative.py
class NarrativeComponent:  # :220 — SCHEMA / INSTRUCTIONS / lower(component, data_model) -> BasicTree
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `SectionComponent` | catalog registry | `@register_component("Section", allowed_children=[...])` | `__init__.py:120` |
| `SectionComponent` | gate | `GATED_COMPONENTS["Section"] = SECTION_CARDS` | `_interactions.py:145` |
| `SectionComponent.lower` | flattening | `to_components` id passthrough | `base.py:279` |
| `_check_head_props` | conformance pass | called where `_check_category_tiles` is | `_conformance.py:548` |
| `head_props_schema()` | Chart/DataTable/InfoCard schemas | hand-added props | `chart.py:27`, `datatable.py:45`, `infocard.py:19` |

### Does NOT Exist (Anti-Hallucination)
- ~~parrot `Section` component~~ — catalog 1.9.0 lists AudioPlayer…Video, no Section (query: `grep -rn "register_component(\"Section\"" packages/ai-parrot/src/`).
- ~~`icon` on Chart / DataTable / InfoCard~~ — only KPICard has `icon` (query: `grep -n "\"icon\"" catalog/parrot/{chart,datatable,infocard}.py`).
- ~~`HEAD_META_SCHEMA` / a head `meta` prop~~ — none (query: `grep -rn "HEAD_META\|\"meta\"" catalog/parrot/`; Narrative's `meta` is a plain string, unrelated).
- ~~`TableColumn.shareOf`~~ — not in the model nor the hand-added TableColumn props.
- ~~`pointClick` on `variant: "split"`~~ — refused at `_conformance.py:952`.
- ~~`totalLabel` on ledger tables~~ — refused at `_conformance.py:413` ("needs variant 'grouped'").
- ~~id strings in `BasicNode.children`~~ — today only `BasicNode` objects or a `ChildTemplate`.
- ~~catalog 1.10.0~~ — `PARROT_CATALOG_VERSION` is `"1.9.0"`.

### Edit Sites (Blueprint Anchors)

Verified against: `f4b38cd928`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_head.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)` | `_interactions.py:106` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}` | `_interactions.py:145` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `    if component == "Chart" and not _gate_open(CATEGORY_TILES):` | `_interactions.py:560` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY (M6) | `ENABLED_FEATURES: frozenset[str] = frozenset(` | `_interactions.py:45` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `STRIP_COMPONENTS: Final[frozenset[str]] = frozenset(` | `_conformance.py:103` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `    for key in ("groupSort", "totalRow", "totalLabel"):` | `_conformance.py:413` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:` | `_conformance.py:548` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `        if comp.get("variant") is not None and not tiles_click:` | `_conformance.py:952` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `    children: list[BasicNode] \| ChildTemplate \| None = None` | `base.py:221` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `            children_value = [_walk(child) for child in node.children]` | `base.py:279` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY (M6) | `PARROT_CATALOG_VERSION: Final[str] = "1.9.0"` | `base.py:56` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | `    narrative,  # noqa: F401` | `parrot/__init__.py:23` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | `CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA` | `chart.py:37` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY (M5) | `    "⟦category-tiles| `variant: 'tiles'`: one tile per x …` (guide) | `chart.py:77` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | `DATATABLE_SCHEMA["properties"]["pageSize"] = {` | `datatable.py:52` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY | `INFOCARD_SCHEMA: dict[str, Any] = {` | `infocard.py:19` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY (M6) | regenerated by `export.py --write` | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY (M6) | regenerated by `export.py --write` | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY (M6) | (unverified — check before use) expected version / gate set | — | — |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | `## Usage Examples` | `a2ui-system-a-and-interactions.md:534` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Gate mechanics exactly as FEAT-1091 (`thermometer-targets`, `category-tiles`): constants in `_interactions.py`,
  strips in `offered_schema`, soft drops in `_conformance.py`, guide segments `⟦gate|…⟧`.
- Presentation props are hand-added to schemas (`datatable.py:45,52`), not to `Structured*Config` models.
- `GATED_COMPONENTS` for a whole component (pattern: `Narrative`).
- Never edit `spec/parrot_catalog.json` by hand: `export.py --write`, then `--check`.
- English in code, docstrings and the guide.

### Known Risks / Gotchas
- **Release coupling**: opening a gate before navigator-svelte renders it offers props the renderer ignores. M6 runs
  only when the svelte pieces exist.
- **Lowering by reference**: `to_components` must not walk or re-emit a referenced child; each top-level component
  is lowered once by the adapter (`adapters/structured.py:150`). A section and its children are all top-level.
- **One parent per child**: a child listed by two sections would render twice. The existing child checks do not
  refuse it; Report Builder's panel checks do (its spec). Note it in the guide.
- **Edge cases (from the brainstorm)**: a `meta` aggregate column missing or non-numeric → the renderer omits the
  note; zero split segments are not clickable (legend items are, renderer spec); a share-of-total total reads 100%
  even when rounded cells add to 99 or 101.
- **`origin/dev` moves fast**: re-verify the Edit Sites anchors at task time.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none new |

---

## Decisions

```yaml
schema_version: 1
document_id: a2ui-catalog-section-cards
entries:
  - id: section-by-reference
    statement: A parrot Section holds existing components by id (wire children) and lowers to a basic Card that references them; it never inlines or copies its children.
    relation: constrains
    about: [outputs]
    targets: [file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py]
    contradicts: []
    supersedes: []
    rationale: "Children keep their own data, interactions and menus; Report Builder reuses its panel model."
    rejected_alternatives: ["basic Card/Column composition per port (Option A)", "layout-only section key (Option C)"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:fec5bc7bef7100ded585720ad24d74f7c24467dc57b0f7379adce2dc9a9d2951 evaluation_digest=sha256:c2d60cc98912df816f2488646f03af1a1b9749dfcde3eebd21e6e962b89a9c0a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: catalog, epson, executive-summary, section-cards
- Targets resolved: 1/1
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
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "catalog",
      "epson",
      "executive-summary",
      "section-cards"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:c2d60cc98912df816f2488646f03af1a1b9749dfcde3eebd21e6e962b89a9c0a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fec5bc7bef7100ded585720ad24d74f7c24467dc57b0f7379adce2dc9a9d2951",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:556f685fcc0bc294c78e74d31d3fa8ab812cc48aa02d06e7bf8b10818f356438",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Feature or hotfix, and base branch — *Resolved in brainstorm*: feature, base `dev` in each repo.
- [x] How the title note is defined — *Resolved in brainstorm*: a template filled from the data (aggregate of a column or row counts), not a static string. (→ §2 `meta`, AC3–AC4)
- [x] Split-bar click — *Resolved in brainstorm*: each segment emits its own `pointClick`; the duplicate Completed KPI goes. (→ M4, AC11)
- [x] KPIs of a section on the phone — *Resolved in brainstorm*: stacked one per line; a row from `sm` up. (renderer spec; catalog allows a `Row` child)
- [x] Ledger "100%" — *Resolved in brainstorm*: the author marks a share-of-total column; other % columns are still never summed. (→ M3 `shareOf`, AC10)
- [x] Equal heights — *Resolved in brainstorm*: stretch the card to the tallest of its row; content stays at the top. (renderer spec; no catalog prop)
- [x] Widget menus inside a section — *Resolved in brainstorm*: each inner chart/table keeps a small ⋮. (children keep their own props; AC8)
- [x] Inner subtitles — *Resolved in brainstorm*: charts/tables keep their title as a small subtitle (with their note); KPIs show only their label. (renderer spec; children keep `title`/`meta`)
- [x] Looks — *Resolved in brainstorm*: sections work in every look; v2 styles them like the mock. (no look-specific prop in the catalog)
- [ ] Equal heights in the v1 look too, or v2 only? — *Owner: Emmanuel* (renderer spec)
- [ ] Juan accepts the `Section` / `icon` / `meta` / `shareOf` / split-click catalog contract — *Owner: Juan*
- [ ] Release timing of ai-parrot with catalog 1.10.0 — *Owner: Juan / Jesús*
- [ ] Merge order: svelte `fix/epson-thermometer-tiles` and RB #168 before this initiative's renderer/port work — *Owner: Juan*
- [x] Q-S7. Share-of-total under filters — *Owner: Emmanuel (2026-12-29)*: `shareOf: "<column>"`; the renderer
  computes each share from the base column after filters, so it always adds to 100%. (→ §2 Ledger share total, M3, AC10)

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted brainstorm** (never over this spec).
> Model: `gpt-5.6-luna` · Status: completed · Transcript: `sdd/state/FEAT-1095/design_research/`

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Section as a flat adjacency-list container (architecture) | CONFIRM | `lower()` has no sibling map; id passthrough in `to_components` + every allowed child lowering with its own id resolves it, tested | §2 Section, M2, §4 |
| S2 | Keep RB panel semantics out of the catalog (architecture) | CONFIRM | only wire `children` and the 1–8 cap here; RB owns panel limits | §2 Section |
| S3 | `meta` = aggregate + template with formatting and null rules (api) | CONFIRM | value format, null → note omitted, `source` validation added | §2 Head props, AC3, §4 |
| S4 | Centralize head props, keep icon validation (api) | CONFIRM | one `_head.py`; head icons need `<prefix>:<name>`; KPICard.icon untouched; icon carried on Card metadata in lowering | §2, M1, M2 |
| S5 | Gate Section and add it to conformance stripping (risk) | CONFIRM | `GATED_COMPONENTS` + `STRIP_COMPONENTS` (`_conformance.py:103`) | §2, §6, §4 |
| S6 | Extend `totalLabel` for ledger, define `totalRow` (api) | CONFIRM | ledger keeps `totalRow` default true; grouped/pivot unchanged | §2 Ledger |
| S7 | Share-of-total units and filter behaviour (api) | CONFIRM (after ESCALATE) | Emmanuel chose `shareOf: "<column>"`: shares computed from a base column after filters | §2 Ledger share total, M3, §8 Q-S7 |
| S8 | Split pointClick payload + validator + guide (api) | CONFIRM | payload, `_variant_problem`, guide sentence and interactions schema change together | §2 Split click, M4 |
| S9 | Closed/open artifact pattern for 1.10.0 (risk) | CONFIRM | separate gates; `test_export_artifact.py` updated at M6 | §4, §6 |
| S10 | Surface-level conformance tests (testing) | CONFIRM | root → Section → children graph tests in `test_catalog.py` + new files | §4 |
| S11 | Reuse Infographic/Report descriptors (alternative) | REJECT | they inline descriptors and lose independent flat ids/interactions the RB surface needs | — |

Summary: **10** confirmed (S7 after escalation to Emmanuel) · **1** rejected · **0** open.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-system-a-and-interactions.md` — update: a FEAT-1095 section per gate (`section-cards`,
    `head-icon`, `head-meta`, `ledger-share-total`, `split-click`), props, examples, release 1.10.0.
- **API modules**:
  - `parrot.outputs.a2ui.catalog.parrot.section`
  - `parrot.outputs.a2ui.catalog.parrot._head`
  - `parrot.outputs.a2ui.catalog.parrot._interactions`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | Emmanuel Arroyo (with Claude) | Initial draft from the accepted brainstorm (Option B) |
