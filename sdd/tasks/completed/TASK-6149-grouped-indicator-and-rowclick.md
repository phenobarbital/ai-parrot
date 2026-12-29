# TASK-6149: ▲▼ `indicator` format and grouped `rowClick` behind `grouped-interactions` (M7)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6148
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Context

Spec D8 and M7 (the maintainers put them in this release, 2026-12-05). troc-0's "EBITDA Indicator" column shows ▲/▼ on leaf rows
(group and total rows blank). flex-0's Region/Type ledger should filter the page on a row click, which the validator
rejects today for `grouped` (`_conformance.py:505`). Both go behind a **closed** gate `grouped-interactions`; opening it
is a follow-up once navigator-svelte draws the glyph and emits group-row clicks.

**Event contract (spec D8)**: on a group row `/$event/row` holds only the group columns down to the clicked level; on a
leaf row the whole row. So `{"path": "/$event/row/region"}` works on both.

## Scope

- `_interactions.py`: `GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"` next to `RATIO_SUBTOTALS`.
  `ENABLED_FEATURES` unchanged. In `offered_schema`, when closed and DataTable: drop the `indicator` branch from
  `formats.additionalProperties.oneOf`.
- `datatable.py`: a fifth `formats` branch `{kind: const "indicator", up?: enum tone, down?: enum tone}` with tones
  `["good","warn","bad","neutral"]` (defaults up=good, down=bad, stated in the description). INSTRUCTIONS: a gated
  segment `⟦grouped-interactions| … ⟧` naming `indicator` and grouped `rowClick` with the event contract. Also fix the
  cross-filter segment's "grouped and pivot emit nothing" so it stays true only while the gate is closed (split it into
  `⟦!grouped-interactions|…⟧` / `⟦grouped-interactions|…⟧` variants).
- `_conformance.py`:
  - `_variant_problem`: `grouped` no longer a problem for `rowClick` when the gate is open (pivot and server-paged still
    are);
  - in the `formats` branch of `_check_props` (`CAT/_conformance.py:369-382`): while the gate is closed drop a
    `kind: "indicator"` entry with soft `INVALID_PROP_VALUE`.
- `T/conftest.py`: `enable_all_features` adds `"grouped-interactions"`.
- Fixture-only example `grouped_indicator_click` (`requires: {"cross-filter","grouped-interactions"}`,
  `"guide": False`): a grouped ledger with an indicator column and `interactions.rowClick` = setFilter on `region`, plus
  a Chart it filters.
- `export --write`; tests in a new `T/catalog/test_grouped_interactions.py`.

**NOT in scope**: opening the gate; pivot rowClick; renderer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constant, offered_schema narrowing |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | indicator branch, gated instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | variant problem, indicator drop |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `enable_all_features` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix          # verified: CAT/_conformance.py:53
from parrot.outputs.a2ui.catalog.base import EVENT_NOT_EMITTED_BY_VARIANT, INVALID_PROP_VALUE   # verified: CAT/base.py:122, :110
```

### Existing Signatures to Use
```python
# CAT/_conformance.py:492 def _variant_problem(comp: dict[str, Any], event: str) -> str | None
#   :503-506   elif name == "DataTable" and event == "rowClick":
#                  variant = comp.get("variant")
#                  if variant in ("grouped", "pivot"):          (occurrences: 1)
#                      return f"a {variant!r} table emits no rowClick in this version"
# CAT/_conformance.py:369-382 formats loop in _check_props (threshold pattern)
# CAT/parrot/datatable.py:119-124 last formats branch ("heat"); line 123 `"properties": {"kind": {"const": "heat"}},` (occurrences: 1)
# CAT/parrot/datatable.py:141-143 ⟦cross-filter| … grouped and pivot emit nothing … ⟧
# CAT/parrot/_interactions.py RATIO_SUBTOTALS (created by TASK-6144, after FILTERBAR_V2 at :57) ; offered_schema (:351)
# CAT/parrot/_interactions.py:392-402 render_instructions supports ⟦!feature|…⟧
# T/conftest.py:76 enable_all_features set (TASK-6144 added "ratio-subtotals")
```

### Does NOT Exist
- ~~`GROUPED_INTERACTIONS`~~, ~~`indicator` format kind~~ — created here.
- ~~a `groupClick` event~~ — the event stays `rowClick` (spec D8).
- ~~`$event/level`~~, ~~`$event/groupKeys`~~ — the contract is `/$event/row/<column>` only.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_variant_problem",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Gate constant + closed narrowing in `offered_schema` — *why*: the agent is not offered what no renderer draws.
2. Indicator branch in the full contract — *why*: SCHEMA is the full contract (D16).
3. Validator: `_variant_problem` and the indicator drop — *why*: closed gate must behave exactly as today.
4. Instructions (both gated variants), conftest, fixture, `export --write`, tests.

### `CAT/_conformance.py` (MODIFY)
```python
# REPLACE lines 505-506 (occurrences: 1 of `        if variant in ("grouped", "pivot"):`):
        grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES
        if variant in ("grouped", "pivot") and not grouped_ok:
            return f"a {variant!r} table emits no rowClick in this version"
```

### `CAT/parrot/datatable.py` (MODIFY)
```python
# AFTER the "heat" branch closing `},` (line 124):
                    {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {
                            "kind": {"const": "indicator"},
                            "up": {"enum": ["good", "warn", "bad", "neutral"]},
                            "down": {"enum": ["good", "warn", "bad", "neutral"]},
                        },
                        "description": "▲ for a positive value, ▼ for a negative one; tone up=good, down=bad by default; leaf rows only.",
                    },
```

### FILL IN checklist
- [ ] `offered_schema` closed narrowing: remove the branch whose `kind.const == "indicator"`; never mutate `schema`.
- [ ] Closed gate: grouped rowClick still `EVENT_NOT_EMITTED_BY_VARIANT`; indicator dropped. Open: both accepted;
      pivot and `truncated`/`totalRows` still rejected. One test each; mutation-check.
- [ ] Instructions: under the closed gate the text is byte-identical to today's (assert with `render_instructions`).
- [ ] Fixture validates with every flag, fails with the gate closed.

## Acceptance Criteria
- [ ] With `grouped-interactions` closed, validator output and offered schema are identical to before this task.
- [ ] Open: grouped `rowClick` and `formats.indicator` accepted; `export --check` clean.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6149 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Gate grouped-interactions stays CLOSED (ENABLED_FEATURES unchanged; ratio-subtotals also still closed). Anchors matched (_variant_problem now at _conformance.py:589-591, formats loop ~451). Closed-gate behaviour verified byte-identical to the pre-task baseline for DataTable instructions and offered_schema (default / empty / cross-filter-only feature sets). The exported artifact/lock did not change for the gate (it renders the closed-gate offered schema); the only artifact change in this commit comes from re-wording the KPICard and Map instruction sentences (see below).

Deviations / additions beyond the task's file list, all needed to keep the suite green:
1. _interactions.py: render_instructions now accepts '+'-joined terms (e.g. '⟦cross-filter+!grouped-interactions|…⟧'); single-term segments behave as before. Needed because the cross-filter sentence must change only when BOTH cross-filter is open and grouped-interactions is open; the single-feature syntax cannot express that. Pinned by test_render_instructions_conjunction.
2. tests/.../test_filterbar_gate.py: REVIEWED_MIGRATIONS extended (KPICard notation/signDisplay, Chart value/notation/styling props + ChartSeriesStyle def, InfoCard variant, Map MapLayer def) and now takes a tuple of instruction insertions per component. That pinned gate test was broken by TASK-6145..6148 (I only noticed running the whole a2ui catalog dir here). To keep each instruction change a pure insertion, the KPICard ('Number display: …') and Map ('Bubbles: …') sentences from TASK-6145/6148 were re-worded in kpicard.py/map.py and the artifact re-exported.
Tests: whole tests/outputs/a2ui/catalog dir + test_catalog_parity.py: 470 passed, 3 xfailed. Mutations (grouped_ok forced False, closed-gate offered_schema narrowing off, indicator drop off) each turned test_grouped_interactions red; restored.
