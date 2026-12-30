---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, map, choropleth, phase-gate, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.models.outputs, parrot.outputs.a2ui.catalog.parrot.map, parrot.outputs.a2ui.catalog._conformance, parrot.outputs.a2ui.catalog.parrot._interactions]
---

# Feature Specification: A2UI catalog — Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)

**Feature ID**: FEAT-982 (label `a2ui-map-regions-catalog`)
**Date**: 2026-12-06 (rev 0.2)
**Author**: Claude (for the maintainers; draft from the 2026-12-06 A2UI re-audit, "group 2, maps")
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: the next `parrot-catalog` minor at implementation time (it is `1.7.0` on `origin/dev` `0d736659c6`
at approval). It is not pinned here.
**Counterpart**: navigator-svelte FEAT-1091 (`sdd/specs/a2ui-map-encodings-regions.spec.md`). It renders these props
and also wires the already-shipped `sizeField`, `colorField` and `query`. The order (rev 0.2, see D7):
1. this feature adds the props behind a **closed** gate; with the gate closed the exported artifact is byte-identical,
   so no catalog version is cut for this step;
2. svelte ships the renderer (FEAT-1091), implemented against props set directly in its tests;
3. one gate task here opens `map-regions`, and that opening is what changes the artifact: it bumps the minor, exports,
   and re-vendors. It is `blocked-external` (catalog version sequencing, decided by the maintainers after the parallel build).

That is the FEAT-950/FEAT-1083 "gate opens after svelte" pattern (`_interactions.py:36-38`).
**Input**: fieldsync `artifacts/legacy-dashboards-audit/data/_a2ui_reaudit_2026-12-06.json`, rows `us-choropleth`
(9 dashboards) and `canada-map` (3).

---

## 1. Motivation

Of the five map rows in the re-audit, three need no catalog work. They are already declared and only the renderer drops
them (svelte FEAT-1091):
- `legend-toggle` and `us-bubble-map`: `MapLayer.size_field`/`color_field` (`models/outputs.py:837-844`, FEAT-977
  TASK-6148), validated by `_check_map_layers` (`_conformance.py:359`);
- `radius-proximity`: `MapQuery` point/radius/unit (`outputs.py:870-884`), described at `map.py:40`.

The other two cannot be expressed at all today:
- **`us-choropleth`.** Nine dashboards fill US states by a value. the legacy-report author uses `heatColor` in
  `hr__workers-compensation-claims-reports__2661a486.html:1051` and a navy alpha in `hr__hr-metrics__941bbf1b.html:6527`.
  Coverage maps fill states by a category (`REGION_COLORS` in `epson__epson-dashboard-coverage__14a0a633.html`).
- **`canada-map`.** Three dashboards fill Canadian provinces (`CANADA_PROVINCE_PATHS`, 14a0a633:1030).

`MapLayer` (`outputs.py:775-844`) has no way to say "these rows are regions, joined by this column, coloured by that
value". A layer's features must carry their own geometry (`dataShape: "geojson"`) or lat/lng columns (`"rows"`).
Shipping state polygons inside every A2UI payload is not viable: about 115 KB for US states, before any data. So the
catalog names a **renderer-provided geometry**, and the rows carry only a region code.

## 2. Goals / Non-Goals

### Goals
- **G1.** `MapLayer` gains four optional fields:
  - `regions`: `Literal["us-states", "ca-provinces"]`;
  - `region_field` (alias `regionField`): the column holding the region code or name;
  - `value_field` (alias `valueField`): a numeric column for a sequential fill;
  - `color_scale` (alias `colorScale`): `Literal["blues", "heat"]`, default unset, which the renderer reads as `blues`.

  Categorical fill reuses the existing `colorField`.
- **G2.** Conformance drops what cannot be drawn and emits an `INVALID_PROP_VALUE` finding. The pattern is FEAT-977 D7.
- **G3.** A new phase gate, `map-regions`, starts **closed**. While closed:
  - `offered_schema("Map")` strips the four props from `$defs.MapLayer`;
  - conformance drops them as `UNKNOWN_PROP`;
  - the instruction sentence is hidden.

  This mirrors `filterbar-v2`'s `dateFormat` (`_interactions.py:392-395`, `_conformance.py:269-292`).
- **G4.** A gated example, "US state choropleth", with `requires: frozenset({"map-regions"})` and `"guide": False`
  (fixture-only, the FEAT-977 `map_bubbles` precedent). The printed guide and `GUIDE_MAX_CHARS` are untouched. Whether to
  print it is decided at gate opening, and only by trimming wording: `GUIDE_MAX_CHARS` is never raised.

### Non-Goals
- Shipping geometry from Python. The renderer owns the geometry (svelte FEAT-1091 D4).
- More region kinds (counties, ZIP, DMA, Mexican states). Each is a later enum value plus a renderer asset.
- Custom colour stops, or diverging and quantile scales. There are two presets only, which is what the legacy-report author uses.
- A legend prop. `colorField` already promises "the renderer adds a legend" (`outputs.py:843`).
- Any change to `sizeField`, `colorField` or `MapQuery`.

## 3. Decisions

- **D1 — Field semantics.**
  - `regions` set means: this layer's rows are regions; `regionField` is required; `dataShape` must be `"rows"`.
  - `valueField` set means: a sequential fill using `colorScale`.
  - `valueField` unset and `colorField` set means: a categorical fill.
  - Both set means `valueField` wins, and `colorField` is dropped with a finding (no ambiguous double encoding).
  - `sizeField` on a region layer is dropped with a finding, because regions are not markers.
- **D2 — Accepted codes are documented, not validated.** The description says "USPS 2-letter code or state name; for
  Canada, the 2-letter postal abbreviation or province name". Python does not check the values: they live in data
  rows, which conformance does not read. The renderer counts unmatched rows (svelte FEAT-1091 D8).
- **D3 — Conformance (gate open).** `_map_field_problem`, extended:
  - `regionField` must name a column;
  - `valueField` must name a numeric (`integer`/`number`) column;
  - `regions` without a valid `regionField` drops all four region props;
  - `regions` with `dataShape != "rows"` drops them too;
  - `colorScale` outside the enum is dropped (the schema already rejects it; this covers a binding value).

  Every drop emits one finding, `action: "dropped"`.
- **D4 — Conformance (gate closed).** The four props are dropped as `UNKNOWN_PROP`, exactly like `dateFormat`
  (`_conformance.py:281-290`).
- **D5 — Extraction before growth.** `_conformance.py` is 1,217 lines (grandfathered, over budget). The Map checks
  `_map_field_problem` and `_check_map_layers` (`:348-384`) move to a new `catalog/_conformance_map.py`.
  `_conformance.py` keeps a module-level `from ._conformance_map import _check_map_layers` (the existing test imports it
  from `_conformance`, `test_map_bubbles.py:10`). The call site at `:551` is unchanged. Net growth of `_conformance.py`
  is negative.
- **D6 — Instructions.** One gated segment is appended after the `colorField` sentence in `map.py:38`:
  `⟦map-regions|Region fill: set \`regions\` ('us-states'/'ca-provinces') with \`dataShape\` 'rows' and \`regionField\`
  (state/province code or name column); colour by \`valueField\` (numeric, \`colorScale\` 'blues'/'heat') or by
  \`colorField\` (category). Do not send geometry. ⟧`.
  It is resolved by `render_instructions` (`_interactions.py:416`). `_layer_summary_text` (`map.py:50`) adds
  `regions=<kind>` and `value=<field>`, so the static-surface degradation still describes the layer.
- **D7 — Version and artifact (rev 0.2: moved into the gate-open task).**
  - `export.py:310` builds the artifact from `offered_schema`, so while `map-regions` is closed the four props are
    stripped and the artifact does not change. Two consequences:
    - the model, gate, conformance and prose tasks need no version bump and must keep the artifact byte-identical
      (`test_release_artifact_matches_enabled_features` stays green without regenerating the spec files);
    - the `MapLayer` **docstring** is exported verbatim as `$defs.MapLayer.description`, so the docstring's Attributes
      entries for the four fields are written in the gate-open task, not in M1 (field descriptions are stripped with the
      props; the docstring is not).
  - In the gate-open task: bump `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) to the next minor, regenerate
    `spec/parrot_catalog.json` and `spec/version.lock`, pass `scripts/a2ui/check_catalog_version.py`, and re-vendor to
    navigator-svelte and report-builder with `scripts/a2ui/revendor.py`.
- **D8 — Gate open task.** A task in this feature adds `"map-regions"` to `ENABLED_FEATURES` (`_interactions.py:39`),
  flips the gate tests, and carries D7's version, artifact and re-vendor work. It is `blocked-external` ("catalog version
  sequencing — decided by the maintainers after the parallel build") and runs only after svelte FEAT-1091 has merged to
  navigator-svelte `dev`.

## 4. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 model fields | yes | four fields, aliases, Literal enums (G1) | — |
| M2 conformance extraction + checks | yes | D3-D5 | — |
| M3 gate + offered_schema | yes | `MAP_REGIONS` constant; strip pattern of `dateFormat` | — |
| M4 instructions + summary + example | yes | D6 text; `requires` | — |
| M5+M6 gate open + version + artifact + revendor | yes, after svelte | D7, D8 | blocked-external: catalog version sequencing, and navigator-svelte FEAT-1091 merging |

### M1 — `MapLayer` fields
- **Path**: `packages/ai-parrot/src/parrot/models/outputs.py` (modifies `class MapLayer`, `:775`, after `color_field`
  `:840-844`).
  ```python
  regions: Optional[Literal["us-states", "ca-provinces"]] = Field(default=None, description="Renderer-provided region geometry; rows join by regionField.")
  region_field: Optional[str] = Field(default=None, alias="regionField", description="Column with the region code or name (USPS code / state name; CA postal abbreviation / province name).")
  value_field: Optional[str] = Field(default=None, alias="valueField", description="Numeric column filling each region on a sequential scale.")
  color_scale: Optional[Literal["blues", "heat"]] = Field(default=None, alias="colorScale", description="Sequential palette for valueField; renderer default 'blues'.")
  ```
  The `MapLayer` docstring's Attributes entries for the four fields are added in the gate-open task (D7: the
  docstring is exported in the artifact).

### M2 — `catalog/_conformance_map.py`
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` (new); modifies
  `_conformance.py:348-384`.
  ```python
  def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:
      """Why a layer's sizeField/colorField/regionField/valueField cannot be drawn, or None."""
  def _check_map_regions(comp: dict[str, Any], index: int, layer: dict[str, Any], findings: list) -> None:
      """D3/D4: gate-aware region-prop checks for one layer."""
  def _check_map_layers(comp: dict[str, Any], findings: list) -> None:
      """FEAT-977 D7 checks plus _check_map_regions per layer."""
  ```

### M3 — Gate
- **Path**: `catalog/parrot/_interactions.py`.
  - `MAP_REGIONS: Final[str] = "map-regions"` goes next to `FILTERBAR_V2` (`:59`).
  - `offered_schema` (`:360`) adds: when `component == "Map"` and the gate is closed, pop `regions`, `regionField`,
    `valueField` and `colorScale` from `out["$defs"]["MapLayer"]["properties"]`.

### M4 — Instructions, summary, example
- **Paths**:
  - `catalog/parrot/map.py`: `MAP_INSTRUCTIONS` (`:32-47`) and `_layer_summary_text` (`:50-71`);
  - `catalog/parrot/guide_examples.py`: a new entry with `requires: frozenset({"map-regions"})`. It is one Map layer
    with `regions: "us-states"`, `regionField: "state"`, `valueField: "claims"` and `colorScale: "heat"`, and rows
    `{state, claims}`.

### M5 — Version, artifact, re-vendor
- **Paths**:
  - `catalog/base.py:56`;
  - `catalog/parrot/spec/parrot_catalog.json`;
  - `catalog/parrot/spec/version.lock`;
  - the re-vendor PRs to navigator-svelte (`src/lib/components/agents/canvas/a2ui/schema/parrot_catalog.json`) and to
    report-builder.

### M6 — Open the gate (later)
- **Path**: `_interactions.py:39` (`ENABLED_FEATURES`), the gate tests, the catalog minor, artifact and re-vendor.

## 5. Test Specification

| Test | Module | Asserts |
|---|---|---|
| `tests/outputs/a2ui/catalog/test_map_regions.py` (new) | M1-M4 | aliases and defaults; the enum rejects `"mx-states"` and `"viridis"`; gate closed → `offered_schema("Map")` has no region props, conformance drops all four as `UNKNOWN_PROP`, the instructions contain no "Region fill"; gate open (monkeypatched `ENABLED_FEATURES`) → valid props kept; dangling `regionField`, non-numeric `valueField`, `dataShape: "geojson"`, and `regions` without `regionField` each produce exactly the D3 findings; `valueField`+`colorField` → `colorField` dropped; `sizeField` on a region layer is dropped; `_layer_summary_text` shows `regions=us-states`; the guide example validates with zero findings when the gate is open and is omitted when closed |
| `test_map_bubbles.py` (existing) | M2 | unchanged and green after the extraction (imports from `_conformance` still resolve) |
| `test_filterbar_gate.py` (existing, `"Map"` entry `:65-68`) | M3 | extended with the region props in the gate matrix |
| `test_export_artifact.py` (existing) | M5 | the artifact contains `"regionField"`; the lock sha matches |

**Mutation checks.** Each new assertion is mutation-checked: revert its guard line and see it go red. For example,
remove the `offered_schema` pop, or remove the `dataShape` check.

### Validation Contract

> rev 0.2: rewritten into the flat `tests:` form `parrot sdd tests contract` parses. Test files are one per task
> (model+gate, conformance, prose) instead of a single `test_map_regions.py`, so parallel tasks do not share a file.

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py
markers: none

### Additional checks (not part of the cached contract)

`python scripts/a2ui/check_catalog_version.py` (gate-open task) and `ruff check` on `_conformance_map.py`,
`_conformance.py`, `parrot/map.py`, `parrot/_interactions.py`.

## 6. Acceptance Criteria
- [ ] AC1 — `MapLayer` accepts the four fields by alias and by name. Values outside the enums are rejected.
- [ ] AC2 — With the gate closed, no region prop appears in the offered schema or the rendered instructions. An LLM
  envelope carrying them loses them with an `UNKNOWN_PROP` finding.
- [ ] AC3 — With the gate open, the D3 rules hold, each with exactly one finding.
- [ ] AC4 — `_conformance.py` is shorter than before. `_check_map_layers` is still importable from it. The FEAT-977
  tests pass unchanged.
- [ ] AC5 — In the gate-open task, the catalog minor is bumped. The artifact and the lock are regenerated, and `check_catalog_version.py`
  passes.
- [ ] AC6 — `map-regions` stays out of `ENABLED_FEATURES` until M6. M6 is not started before navigator-svelte FEAT-1091
  merges.

## 7. Codebase Contract (verified on `origin/dev` `acf94f8402`, clone `.sdd-clones/ap-maps-spec`)

### Edit Sites
| File | Anchor | `grep -c` |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | `class MapLayer` (:775) | 1 |
| same | `color_field` (:840) | 1 |
| same | `class MapQuery` (:870), `class StructuredMapConfig` (:887) | 1 each |
| `…/catalog/parrot/map.py` | `MAP_INSTRUCTIONS` (:32, :86) | 2 |
| same | `sizeField` (:38, :68) | 2 |
| same | `⟦overlays` (:45) | 1 |
| `…/catalog/parrot/_interactions.py` | `ENABLED_FEATURES: frozenset` (:39) | 1 |
| same | `FILTERBAR_V2: Final` (:59) | 1 |
| same | `def offered_schema` (:360) | 1 |
| same | `def render_instructions` (:416) | 1 |
| `…/catalog/_conformance.py` | `def _map_field_problem` (:348) | 1 |
| same | `def _check_map_layers` (:359) | 1 |
| same | `_check_map_layers(` (:359 def, :551 call) | 2 |
| `…/catalog/base.py` | `PARROT_CATALOG_VERSION: Final` (:56, value `"1.6.0"` today) | 1 |

### Existing (reuse; verified)
- `derive_schema(StructuredMapConfig, binding_fields=("data","datasets"), required=("layers",))` (`map.py:26-30`).
  New `MapLayer` fields reach the schema automatically through `$defs.MapLayer`.
- `_check_column_date_format` (`_conformance.py:269`). This is the gate-closed and gate-open drop pattern.
- `offered_schema` popping `$defs.TableColumn.dateFormat` (`_interactions.py:392-395`). This is the `$defs` strip
  pattern.
- `render_instructions` with `⟦feature|…⟧` / `⟦!feature|…⟧` / `+` terms (`_interactions.py:415-437`).
- `guide_examples.py` entries with a `requires` frozenset (e.g. `:245` `{"overlays"}`).
- `scripts/a2ui/check_catalog_version.py`, `scripts/a2ui/revendor.py`, and `spec/version.lock` (`version` +
  `schema_sha256`).

### Does NOT exist (verified 2026-12-06)
- `regions`, `region_field`/`regionField`, `value_field`/`valueField`, `color_scale`/`colorScale` on any model
  (`grep -c regions outputs.py` = 0; `value_field` = 0).
- The string `"map-regions"` or a `MAP_REGIONS` constant anywhere under `packages/ai-parrot/src` (0 hits).
- `catalog/_conformance_map.py` and `tests/outputs/a2ui/catalog/test_map_regions.py`.
- Any geometry asset (US states or CA provinces) in ai-parrot. None is wanted (non-goal).
- Map in `STRIP_COMPONENTS`. Unknown Map props are therefore not stripped generically (`_conformance.py:549-551`
  comment), which is why D4 drops the gated props explicitly.

## 8. Open Questions (for the maintainers; each has a recommendation)

- [x] **Q1 — Should region kinds be an enum or a free string?**
  - **Recommendation: an enum** (`"us-states"`, `"ca-provinces"`). The LLM cannot invent a geometry the renderer lacks,
    and a new kind is an explicit catalog minor plus a renderer asset.
  - **Accepted by the maintainers, 2026-12-06** — the recommendation is the decision.
- [x] **Q2 — Should colour presets be an enum (`blues`, `heat`) or explicit stops?**
  - **Recommendation: an enum.** Stops invite arbitrary palettes that break System A's look, and the legacy-report author uses exactly
    these two.
  - **Accepted by the maintainers, 2026-12-06** — the recommendation is the decision.
- [x] **Q3 — When both `valueField` and `colorField` are set, should `colorField` be dropped, or kept for the
  tooltip/legend?**
  - **Recommendation: drop it with a finding (D1).** One encoding per layer. A second layer can carry the other
    encoding.
  - **Accepted by the maintainers, 2026-12-06** — the recommendation is the decision.
- [x] **Q4 — One feature or two for the gate opening?**
  - **Recommendation: an M6 task inside this feature, marked blocked** on navigator-svelte FEAT-1091. That matches how
    `overlays` opened (`_interactions.py:36-38`).
  - **Accepted by the maintainers, 2026-12-06** — the recommendation is the decision.

## Design Compliance (ARCHITECTURE.md, applied to ai-parrot's catalog)
- [x] **R1 Library-first.** Reuses `derive_schema`, the existing gate machinery (`ENABLED_FEATURES`, `offered_schema`,
  `render_instructions`), the FEAT-977 `_check_map_layers`/`_map_field_problem` pattern, and the export/version/revendor
  scripts. No new dependency.
- [x] **R1 Repo reuse.** Searched with grep for `regions`/`value_field`/`map-regions`/choropleth: none in ai-parrot.
  The only prior "choropleth" is navigator-svelte FEAT-492, a graduated-colour point map; its helpers are reused on the
  svelte side.
- [x] **R2 Endpoints.** N/A (catalog vocabulary only).
- [x] **R2 Plain-handler migration.** N/A.
- [x] **R3 app.py.** N/A.
- [x] **R4 Complexity.** `_conformance.py` (1,217 lines, grandfathered) shrinks through the D5 extraction. New functions
  stay ≤ 60 lines and CC ≤ 10. `_interactions.py` (437) stays under 500. `outputs.py` (989, grandfathered) grows by 4
  fields only. Verified with `ruff check` and `wc -l` at implementation.
- [x] **R5 Layering.**
  - Model: `outputs.py`.
  - Vocabulary and gate: `_interactions.py`.
  - Validation: `_conformance_map.py`.
  - Prompt text: `map.py`.
- [x] **R6 Test doubles.** No request or session doubles. The gate is monkeypatched on the real module global, as the
  existing gate tests do. Assertions are mutation-checked (§5).

## Revision History
| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-06 | Claude | Draft from the 2026-12-06 A2UI re-audit, group 2 (maps) |
| 0.2 | 2026-12-06 | Claude | Approved by the maintainers. Q1-Q4 accepted as recommended: closed region enum, closed scale enum, `colorField` dropped when `valueField` is set, gate opening as a task in this feature (blocked-external). Task-time corrections: with the gate closed the artifact is byte-identical (`export.py:310` uses `offered_schema`), so the version bump, export and re-vendor move into the gate-open task (D7, D8); the `MapLayer` docstring is exported, so its Attributes entries move there too; the example is fixture-only (`guide: False`), so `GUIDE_MAX_CHARS` is untouched (G4). Catalog is `1.7.0` at approval. |
