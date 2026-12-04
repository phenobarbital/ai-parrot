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

**The phase gate starts closed.** `ENABLED_FEATURES` is `frozenset()` on import: a fresh process offers no
reaction function, no event, no `interactions` property and no `KPICard.aggregate`. TASK-5979 opens it with
`{"cross-filter"}` only after navigator-svelte FEAT-1075 M1-M8 and M10 have merged and a human has supplied
first-shot evidence; it is deliberately not part of this delivery.

## Public API

- [`parrot.outputs.a2ui.catalog.parrot._interactions`](ref:parrot.outputs.a2ui.catalog.parrot._interactions) — the
  vocabulary, the gate and the seven reaction `FunctionDefinition`s.
- [`parrot.outputs.a2ui.catalog._conformance`](ref:parrot.outputs.a2ui.catalog._conformance) — `validate_components`,
  `strip_unknown_props`, `overlay_chain_issues`.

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
| `nested-grouping` | - | raises `DataTable.groupBy` from 2 to 4 levels |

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

## Related

- [A2UI v1](a2ui-v1.md) — the wire protocol and the catalog this feature extends.
- [A2UI linked surfaces](a2ui-linked-surfaces.md) — the linked-canvas data model the aggregate exception refers to.
- [Inline A2UI component routing](inline-a2ui-component-routing.md) — the inline authoring lane that hides interactions.
