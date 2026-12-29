---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, interactions, drill, tabs, selection, phase-gate, legacy-dashboards]
---

# Feature Specification: A2UI catalog — drill, tabs and selection phases

**Feature ID**: FEAT-983 (reserved at `dev` `75f988b0be`, label `a2ui-catalog-drill-navigation`)
**Date**: 2026-12-06
**Author**: Claude (for the maintainers)
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: catalog = next minor at implementation time (today `PARROT_CATALOG_VERSION = "1.7.0"`,
`catalog/base.py:56`). The version is not fixed here: every task that changes the committed artifact is
version-sequenced by the maintainers after the 2026-12-06 parallel build (`blocked-external` in the index).
**Pairs with**: navigator-svelte FEAT-1090 `a2ui-drill-navigation` (approved, same date). That is the renderer half,
and it **ships first** (FEAT-950 D16).

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-950 (`sdd/specs/a2ui-catalog-system-a-interactions.spec.md`) defined seven reactions behind a lazy phase
gate. Four features are open today (`_interactions.py:39`):
`{"cross-filter", "filterbar-v2", "nested-grouping", "overlays"}`. Three remain closed: `selection` (`select`),
`tabs` (`selectTab`) and `drill` (`drillInto`, `back {widget}`, `Chart.drill`). Their phase table
(`:239-245`) hands them to "master-detail spec", "URL/tabs spec" and "chart-drill spec", and none of those
specs exists.

The 2026-12-06 re-audit of the legacy dashboards
(`fieldsync/artifacts/legacy-dashboards-audit/data/_a2ui_reaudit_2026-12-06.json`) blames exactly these closed
features for four items:

| Item | Dashboards | Status |
|---|---|---|
| `master-detail-view` | 13 | partial |
| `chart-click-drill` | 8 | partial |
| `breadcrumb-drill` | 6 | missing |
| `drill-back` | 2 | partial |

HR Metrics (chart re-render, sub-tabs) and Directory (store selection inside the visitor overlay) depend on them.

There are also two latent gaps in today's catalog:

1. **`back {widget}` is offered while `drill` is closed.** `back` ships with `overlays` (`_interactions.py:32`),
   and its schema always carries `widget` (`:277`). The validator only checks that `widget` names a Chart
   (`_conformance.py:563`). An agent can therefore author `back {widget}` today, and the renderer degrades it
   (`a2ui-reactions.ts:251` in navigator-svelte). That is the "dead widget" D16 forbids.
2. **`select` has no reader.** Its description says so: "has no reader until master/detail ships"
   (`_interactions.py:222`). The `select {scope, key}` schema carries no payload, so an in-page detail could
   only show the key.

### Goals

- **G1.** Add the `Chart.drill` prop with its full schema, offered only when `drill` is open.
- **G2.** Settle the argument schemas of the three reactions for the renderer FEAT-1090 implements:
  - `select` gains an optional `context` (frozen, read at `/$selection/<scope>/<key>`);
  - `clear.scope` gains `selection` and `drill` when those features are open;
  - `back.widget` is offered only with `drill`.
- **G3.** Add guide text, a `tabs` example and a `selection` example. The `drill` example E4 already exists at
  `guide_examples.py:317-327`. Add validator rules (`x == drill.levels[0]`, unique levels, 2–4 levels) and
  goldens shared with navigator-svelte.
- **G4.** Open the gates **one feature per task**, each after its renderer half has merged in navigator-svelte
  and its first-shot evidence reaches ≥ 70 % on attempt 1 (FEAT-950 `:333`). Order: `drill`, `tabs`,
  `selection`.
- **G5.** Close gap 1 now, in the first task, independently of any gate: strip or refuse `back.widget` while
  `drill` is closed.

### Non-Goals (explicitly out of scope)

- URL state and tab deep links. They belong to the group-1 spec; "URL state is not in this version" (D16).
- A `DetailPane`/`Detail` component. That is FEAT-950 `:63` deferred, and navigator-svelte FEAT-1090 Q3.
- Server-side drill re-query, and any new event. Every emitter already exists (`EVENT_REACTIONS`, `:130-145`).
- Report-builder authoring (see §9 follow-up note).
- Fixing the catalog version number.

---

## Governing Decisions

decision audit not configured in this repository

---

## 2. Architectural Design

### Overview

Everything goes through the existing FEAT-950 machinery:

- `FEATURE_REACTIONS` and `ENABLED_FEATURES`, read lazily (`_interactions.py:28-39`);
- `offered_schema()`, which strips gated props (pattern at `:371-372` for `KPICard.aggregate`);
- `_check_props` (unknown props → soft `UNKNOWN_PROP`, `_conformance.py:387`) and `_check_targets` (`:614`);
- `build_guide()` gated sections (`guide.py:120`);
- `guide_examples` with `requires` sets.

No new mechanism is introduced.

### Decisions (approved, the maintainers 2026-12-06; §8 records each answer)

- **D1 `Chart.drill` is hand-added to the catalog schema, not to `StructuredChartConfig`.**
  - FEAT-950 D10 (`:121`) says the drill spec "adds the field". The same decision also says DataAgent
    advertises `StructuredChartConfig` directly (`bots/data.py:2403`) and "must never advertise `interactions`
    or `drill`".
  - Both rules hold only if `drill` is added the way `interactions` is (`parrot/chart.py:33-35`):
    `CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA`.
  - Decided (Q1). Drill lives **only** in the catalog schema. FEAT-950 D10's wording ("whose spec adds the
    field") was amended on 2026-12-06 (FEAT-950 rev 0.9) to say the drill spec hand-adds it to `CHART_SCHEMA`,
    never to `StructuredChartConfig`.
- **D2 The `drill` schema** extends FEAT-950 `:220` with one key:

  ```json
  {"type": "object", "additionalProperties": false,
   "properties": {
     "levels": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 2, "maxItems": 4, "uniqueItems": true},
     "breadcrumb": {"type": "boolean", "default": true},
     "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"], "default": "sum"}},
   "required": ["levels"]}
  ```

  `aggregate` reuses `_AGGREGATE_FNS` (`_conformance.py:567`). It tells the renderer how to reduce `y` when it
  regroups rows client-side (FEAT-1090 D1). Decided (Q2): the key ships with default `sum`; E4 shows it only if
  the first-shot run shows agents need it.
- **D3 Validator (hard findings, drill open).**
  - `x` must equal `levels[0]`: a **hard** `DRILL_INVALID` (Q6, decided), never a renderer degrade.
  - `drill` requires a `POINT_CLICK_CHART_TYPES` type and no `variant` (`_variant_problem`, `_conformance.py`).
  - `drillInto` is allowed only on `Chart.pointClick` (already in `EVENT_REACTIONS`, `:132`). Its `widget`
    (default: the emitter) must name a Chart **that declares `drill`**.
  - `back.widget` likewise.
  - New code: `DRILL_INVALID`.
- **D4 `back.widget` gating (gap 1, gate-independent).** While `drill` is closed:
  - `offered_schema`/`interactions_schema` remove `widget` from the `back` args;
  - the validator drops it as a soft `UNKNOWN_PROP` at LLM call sites (the chart then pops overlays only).
  - Report-builder already refuses it with a 422 (FEAT-39 D4/AC3.5).
  - Ships now (Q5, decided). The validator half and the phase-aware args helper change nothing in the committed
    artifact, so they ship tonight. Removing `widget` from the **exported** `back` args (and from the always-on
    `back` guide line) changes the artifact, so that half is the first version-sequenced export.
- **D5 `select` gains `context`.**
  - `select {scope, key, context?}`, where `context` has the same shape as `openOverlay.context`
    (`{"type":"object","additionalProperties": DYNAMIC_STRING}`).
  - It is resolved once at reaction time and read as `/$selection/<scope>/key` or
    `/$selection/<scope>/<contextKey>`.
  - Re-selecting the same key clears the scope (mirrors `setFilter` replace).
  - The description loses "has no reader…".
  - Decided (Q3): `context` now; a `DetailPane` spec opens only if E-select first-shot falls below 70 %.
  - The renderer's Esc undoes one layer, innermost first: selection, then one drill level, then one overlay
    (FEAT-1090 D6). The guide may say "Esc clears the selection" in the selection section; no schema impact.
- **D6 `clear.scope` enum by phase.** The base is `filters|all` (`:215`). Add `selection` when `selection` is
  open and `drill` when `drill` is open, through `offered_schema` (lazy). `all` then clears filters, selection
  and drill.
- **D7 `selectTab`.** Its schema is unchanged (`{tabs, index ≥ 0}`, `:261-270`). New validator rules:
  - `tabs` names a `Tabs` (already, `_conformance.py:564`);
  - a literal `index` must be `< len(tabs)`. New code: `TAB_INDEX_OUT_OF_RANGE`, hard.
- **D8 Guide.**
  - Gated sections for drill, tabs and selection (`guide.py:120` already lists them).
  - One-liners for `drillInto` and `back` (`:41`, `:43`), updated for `aggregate` and the "row-level data"
    requirement: a drillable chart must bind ungrouped rows that carry every level column.
  - New examples:
    - E-tabs "kpi → detail tab" (Pokemon Incident shape, `requires {"tabs"}`);
    - E-select "row → in-page detail via /$selection/" (Directory/Speed to Hire shape, `requires {"selection"}`).
- **D9 Gate tasks.** Order `drill` → `tabs` → `selection` (Q4, decided). One task per feature, each a separate commit that only edits `ENABLED_FEATURES` and its
  comment (`:36-39`). The task's Completion Note records the first-shot report. The renderer PR must have
  merged before.
- **D10 Goldens are shared.** Every new example is exported byte-identical to navigator-svelte
  `__fixtures__/agent-output/` (the FEAT-950 E1 cross-repo parity practice).

### Integration Points

| File | Change |
|---|---|
| `outputs/a2ui/catalog/parrot/_interactions.py` | Edits `select` and `clear` args, gates `back.widget`, adds `DRILL_SCHEMA`, extends `offered_schema` for `Chart.drill`, `clear.scope` and `back.widget` |
| `outputs/a2ui/catalog/parrot/chart.py` | Hand-adds `drill` to `CHART_SCHEMA` (next to `interactions`) |
| `outputs/a2ui/catalog/_conformance.py` | Adds the `DRILL_INVALID` and `TAB_INDEX_OUT_OF_RANGE` checks; the `back.widget` strip; the drill-target check in `_check_targets` |
| `outputs/a2ui/catalog/parrot/guide.py` / `guide_examples.py` | Updates the text and adds 2 examples |
| `outputs/a2ui/catalog/export.py` | No code change; the artifact changes when gates open and the lock is re-generated |
| `tests/outputs/a2ui/catalog/*` | Gate tests (pattern: `test_filterbar_gate.py`), conformance tests, goldens |

### Data Models

`DRILL_SCHEMA` (D2) is a JSON-schema dict, since it is catalog-only. There is no Pydantic change, because
`StructuredChartConfig` is untouched (D1).

### New Public Interfaces

- `DRILL_SCHEMA: Final[dict]` in `_interactions.py`.
- Finding codes `DRILL_INVALID` and `TAB_INDEX_OUT_OF_RANGE` in `catalog/_conformance.py` (hard).

---

## 3. Module Breakdown

### Module 1: `back.widget` gating (gap fix, ships alone, no gate change)
- `offered_reaction_args(name)` (new, `_interactions.py`): the args schema of a reaction limited to the enabled
  phase: `back` loses `widget` while `drill` is closed; `clear.scope` gains `selection`/`drill` with their
  features (D6). `reaction_args_schema` (full contract) is unchanged.
- Validator: `back {widget}` with `drill` closed → soft `UNKNOWN_PROP`, key dropped.
- **Export half (version-sequenced):** `export.py` emits `offered_reaction_args(name)` instead of the static
  `args_schema`, the always-on `back` guide line drops `{widget?}` while `drill` is closed, and the committed
  artifact + `version.lock` are regenerated at the next catalog version.
- Tests: `drill` closed → `widget` is absent from the exported artifact and dropped by validation; `drill` open
  (flag flipped in the test) → it is kept.

### Module 2: `Chart.drill` schema + validator
- `DRILL_SCHEMA`, the hand-add in `chart.py`, and the `offered_schema` pop when `drill` is closed. A `drill` key
  on a closed gate stays a soft `UNKNOWN_PROP`, stripped as D10 already describes.
- `DRILL_INVALID` checks, and `drillInto`/`back.widget` must target a Chart with `drill`.
- Tests: DataAgent's schema never shows `drill`, even with every feature on (D10 invariant).

### Module 3: Reaction arg updates
- `select.context`, re-selecting clears (description only; the renderer implements it), and the `clear.scope`
  values per phase.
- `TAB_INDEX_OUT_OF_RANGE`.

### Module 4: Guide + examples + goldens
- D8 text, examples E-tabs and E-select, and E4 `chart_drill` updated with `aggregate`, if Q2 says so.
- Export the goldens for navigator-svelte vendoring.

### Module 5: Gate task — open `drill`
- Precondition: navigator-svelte FEAT-1090 M1, M2 and M5 merged.
- `ENABLED_FEATURES |= {"drill"}`. First-shot report (E4 + the legacy-report author drill intents × 5 phrasings) ≥ 70 %.

### Module 6: Gate task — open `tabs`
- Precondition: FEAT-1090 M3 and M5 merged. Same evidence rule.

### Module 7: Gate task — open `selection`
- Precondition: FEAT-1090 M4 and M5 merged. Same evidence rule.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Asserts |
|---|---|---|
| `test_conformance_interactions.py › back_widget_stripped_when_drill_closed` | M1 | soft finding, key dropped, chart otherwise valid |
| `› back_widget_kept_when_drill_open` | M1 | flag flipped in test → no finding |
| `test_conformance_drill.py › drill_x_must_equal_level0` | M2 | hard `DRILL_INVALID` |
| `› drill_levels_bounds_unique` | M2 | 1 / 5 / duplicate → hard |
| `› drill_on_unclickable_type_or_variant` | M2 | `gauge`, `variant:"ranked"` → hard |
| `› drillInto_target_without_drill` | M2 | hard (target type rule extended) |
| `› drill_stripped_when_gate_closed` | M2 | soft `UNKNOWN_PROP`, chart renders plain |
| `test_dataagent_chart_schema.py › never_advertises_drill_or_interactions` | M2 | all features on → `StructuredChartConfig` schema has neither |
| `test_conformance_interactions.py › select_context_shape` | M3 | object of dynamic strings ok; list / number → hard |
| `› clear_scope_enum_by_phase` | M3 | `selection`/`drill` offered only with their feature |
| `› selectTab_index_out_of_range` | M3 | literal `index >= len(tabs)` → hard |
| `test_guide.py › gated_sections_drill_tabs_selection` | M4 | sections appear only with their flag |
| `test_agent_output_golden.py › e4_drill_e_tabs_e_select` | M4 | goldens validate with zero findings with flags on |

### Integration Tests

The export artifact with each flag flipped in isolation shows schema, guide, validator and artifact changing
together (D16 property test, existing pattern).

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_drill.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py
markers: none

### Test Data / Fixtures

The three goldens (E4, E-tabs, E-select), exported for navigator-svelte.

---

## 5. Acceptance Criteria

- **AC1.** With `drill` closed, the artifact and the validator never offer or keep `back.widget` (gap 1 closed,
  M1).
- **AC2.** `Chart.drill` is offered only with `drill` open. It is validated per D3 and is never in
  `StructuredChartConfig` or DataAgent's schema.
- **AC3.** `select.context`, the `clear.scope` phase values and `TAB_INDEX_OUT_OF_RANGE` behave per D5–D7.
- **AC4.** The guide and examples are gated per feature. The goldens validate with zero findings and are vendored
  byte-identical by navigator-svelte FEAT-1090.
- **AC5.** Each gate opens in its own task after its renderer half has merged, with a first-shot report
  (attempt 1 ≥ 70 %) in the Completion Note.
- **AC6.** The existing FEAT-950 suites stay green.

> **Waiver (2026-12-06, the maintainers):** the first-shot measurement prerequisite of AC5 (attempt-1 >= 70 %, TASK-6181/6182/6183) is waived. It was designed for a Gemini Flash agent that is no longer the target. `drill`, `tabs` and `selection` open together with the other pending gates in parrot-catalog 1.8.0.

---

## 6. Codebase Contract

> Verified on the `ai-parrot` `dev` clone at `acf94f8402`, under the prefix
> `packages/ai-parrot/src/parrot/`, on 2026-12-06.

### Verified Imports

```python
from parrot.models.outputs import StructuredChartConfig                       # parrot/chart.py:20
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema          # parrot/chart.py:23
from parrot.outputs.a2ui.catalog.parrot._interactions import interactions_schema  # parrot/chart.py:24
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition, PARROT_CATALOG_VERSION  # base.py:56
```

### Existing Class Signatures

```python
# outputs/a2ui/catalog/parrot/_interactions.py
DEFINED_REACTIONS: Final[tuple[str, ...]]                        # :18-26
FEATURE_REACTIONS: Final[dict[str, frozenset[str]]]               # :28-34 ("drill": {"drillInto","back"} :33)
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})  # :39
def shipped_reactions() -> frozenset[str]                         # :45
POINT_CLICK_CHART_TYPES: Final[frozenset[str]]                    # :123
EVENT_REACTIONS: Final[dict[str, dict[str, frozenset[str]]]]      # :130
_ARGS: Final[dict[str, dict[str, Any]]]                           # clear :207-218, select :219-228, drillInto :254-260, selectTab :261-270, back :271-278
def reaction_args_schema(name: str) -> dict[str, Any]             # :294
def interactions_schema(component: str, *, enabled_only: bool = True) -> dict[str, Any] | None  # :322
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]  # :362

# outputs/a2ui/catalog/_conformance.py
STRIP_COMPONENTS: Final[frozenset[str]]                           # :96 (Chart included)
def _check_props(comp, name, resolved, findings) -> None          # :387
_TARGET_TYPES: Final[dict[tuple[str, str], frozenset[str] | None]] # :560-566
_AGGREGATE_FNS: Final[tuple[str, ...]]                            # :567
def _check_targets(...)                                           # :614

# outputs/a2ui/catalog/parrot/chart.py
CHART_SCHEMA: dict[str, Any] = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type", "x", "y"))  # :27
CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)  # :35

# models/outputs.py
class StructuredChartConfig(BaseModel)                            # :372 (no drill field)
```

### Integration Points

- `guide.py:41` / `:43`: the `drillInto` / `back` one-liners. `guide.py:120`: the gated-section loop over
  overlays, drill, tabs and selection.
- `guide_examples.py:317-327`: E4 `chart_drill`, `requires {"drill"}`, with
  `"drill": {"levels": ["category","month","item"], "breadcrumb": True}`.
- `bots/data.py:2403`: `_forced_output_type = StructuredChartConfig` (DataAgent). It must not gain `drill`.

### Does NOT Exist (Anti-Hallucination)

- There is no `drill` field in `StructuredChartConfig`. FEAT-950 D10 deferred it, and the grep over
  `models/outputs.py` finds nothing.
- There is no `DRILL_SCHEMA`, no `DRILL_INVALID` and no `TAB_INDEX_OUT_OF_RANGE`.
- No guide example has `requires {"tabs"}` or `{"selection"}`. The `requires` values present are
  `cross-filter`, `overlays`, `drill`, `nested-grouping`, `filterbar-v2`, `ratio-subtotals` and empty.
- `_conformance.py` holds no drill-specific check. The only drill mentions are the target-type rows at
  `:562-563`.
- `select` has no `context` argument, and `clear.scope` has no `selection`/`drill` values in the schema.
- There is no "master-detail spec", "URL/tabs spec" or "chart-drill spec" in `sdd/specs/`; the FEAT-950 phase
  table names them as future work.

### Edit Sites (Blueprint Anchors)

| File | Op | Anchor (exact) | Line | `grep -c` |
|---|---|---|---|---|
| `…/parrot/_interactions.py` | MODIFY (gate tasks only) | `ENABLED_FEATURES: frozenset[str] = frozenset({` | 39 | 1 |
| `…/parrot/_interactions.py` | MODIFY | `"scope": {"enum": ["filters", "all"], "default": "all", "description": "filters (one column) or all."},` | 215 | 1 |
| `…/parrot/_interactions.py` | MODIFY | `"description": "Records the selected entity for a named scope; has no reader until master/detail ships.",` | 222 | 1 |
| `…/parrot/_interactions.py` | MODIFY | `"description": "Pushes \`value\` on the drill path of a chart declared with \`drill\`.",` | 257 | 1 |
| `…/parrot/_interactions.py` | MODIFY | `def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:` | 362 | 1 |
| `…/parrot/_interactions.py` | MODIFY | `if component == "KPICard" and "cross-filter" not in ENABLED_FEATURES:` | 371 | 1 |
| `…/parrot/chart.py` | MODIFY | `CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)` | 35 | 1 |
| `…/catalog/_conformance.py` | MODIFY | `("back", "widget"): frozenset({"Chart"}),` | 563 | 1 |
| `…/catalog/_conformance.py` | MODIFY | `def _check_props(comp: dict[str, Any], name: str, resolved: str, findings: list[_Finding]) -> None:` | 387 | 1 |
| `…/catalog/_conformance.py` | MODIFY | `def _check_targets(` | 614 | 1 |
| `…/parrot/guide.py` | MODIFY | ``"drillInto": "`drillInto` {value, widget?}: one level down a chart with `drill`.",`` | 41 | 1 |
| `…/parrot/guide_examples.py` | MODIFY | `"drill": {"levels": ["category", "month", "item"], "breadcrumb": True},` | 327 | 1 |
| `models/outputs.py` | **DO NOT MODIFY** | `class StructuredChartConfig(BaseModel):` | 372 | 1 |

(`…` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.)

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Lazy gate: never snapshot `ENABLED_FEATURES` and never mutate `SCHEMA` at import (D16).
- New gated props are popped in `offered_schema`, like `KPICard.aggregate` (`:371-372`) and the FilterBar v2
  props (`:381-391`).
- Gate tests flip the flag in isolation (`test_filterbar_gate.py` pattern).
- `ruff check` the touched files.

### Known Risks / Gotchas
- **D10 tension (see Q1).** A literal reading of "the drill spec adds the field [to StructuredChartConfig]" would
  leak `drill` into DataAgent and break the D10 "never advertise" rule.
- **Pre-aggregated rows.** Agents often bind rows already grouped by `x`, which leaves deeper levels empty. The
  guide must say that drill needs row-level data. A validator cannot see row granularity, so first-shot
  measurement has to cover it.
- **Opening a gate re-vendors the artifact in navigator-svelte.** The readiness test there
  (`phase-gate-readiness.test.ts`) must be updated in the same window.
- **Group-1 (URL/tabs).** This spec opens `tabs` without URL state. If group-1 lands URL state later, it is
  additive and not a schema change.

### External Dependencies
None.

## Decisions
D1–D10 in §2 (approved 2026-12-06).

## Decision Waivers
None.

## Consequences
- The FEAT-950 phase table's "later" rows for `selection`, `tabs` and `drill` point to this spec.
- After the three gates open, every FEAT-950 reaction is shipped.

---

## 8. Open Questions

All answered by the maintainers on 2026-12-06; each answer is folded into §2.

- [x] **Q1 — Where `Chart.drill` lives.** Hand-added to `CHART_SCHEMA` like `interactions` (D1), never to
  `StructuredChartConfig`. FEAT-950 D10's wording was amended in the approval commit (FEAT-950 rev 0.9). —
  *Accepted by the maintainers, 2026-12-06*
- [x] **Q2 — `drill.aggregate`.** Added, default `sum`. E4 shows `aggregate` only if the first-shot run shows
  agents need it. — *Accepted by the maintainers, 2026-12-06*
- [x] **Q3 — `select.context` vs a `DetailPane` component.** `context` now; a `DetailPane` spec only if
  E-select first-shot falls below 70 %. — *Accepted by the maintainers, 2026-12-06*
- [x] **Q4 — Gate order.** `drill` → `tabs` → `selection`. — *Accepted by the maintainers, 2026-12-06*
- [x] **Q5 — Should M1 (`back.widget` strip) ship now, alone?** Yes. The validator half ships tonight; the export
  half changes the committed artifact and is the first version-sequenced export (D4). —
  *Accepted by the maintainers, 2026-12-06*
- [x] **Q6 — Hard or soft finding for `x != levels[0]`.** Hard (`DRILL_INVALID`). —
  *Accepted by the maintainers, 2026-12-06*

## 9. Design Research Cross-Check

- **Reused:**
  - the FEAT-950 gate, args, `offered_schema` and target-type table;
  - the E4 example as is;
  - `_AGGREGATE_FNS` for `drill.aggregate`;
  - the `openOverlay.context` shape for `select.context`;
  - the gate-test pattern from FEAT-967 (`test_filterbar_gate.py`).
- **Report-builder follow-up (not in this spec).** navigator-report-builder FEAT-39 (`a2ui-overlay-authoring`,
  approved 2026-12-05, TASK-202..210 not yet implemented) refuses `back {widget}` with a 422 naming `drill`
  (D4, AC3.5), which is consistent with M1. Once `drill`, `tabs` and `selection` open, report-builder needs a
  short follow-up spec **after FEAT-39 merges**:
  - accept `drillInto` and `back {widget}`;
  - let `set_component_props` set `Chart.drill`;
  - add closed-key validators for `selectTab` and `select`, reading key sets from the artifact as FEAT-39 D4
    does for `openOverlay`.

## 10. Documentation

Update the A2UI catalog interaction docs with the drill, tabs and selection sections when each gate opens.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-06 | Claude | Draft from the 2026-12-06 re-audit, group 3 (drill navigation) |
| 1.0 | 2026-12-06 | Claude | Approved by the maintainers. Q1–Q6 accepted; FEAT-950 D10 wording amended (rev 0.9); M1 split into a validator half (now) and an export half (version-sequenced); `offered_reaction_args` named; catalog version today is 1.7.0; Validation Contract as a file list |
