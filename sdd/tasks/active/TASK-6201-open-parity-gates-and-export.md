# TASK-6201: Open `map-parity`, `report-parity`, `dashboard-parity` together — catalog 1.9.0, one export (M6) — BLOCKED-EXTERNAL

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: pending (blocked-external — see External Dependencies)
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6190, TASK-6191, TASK-6192, TASK-6193, TASK-6194, TASK-6195, TASK-6196, TASK-6197, TASK-6198, TASK-6199, TASK-6200
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 and D19: **one** task opens the three gates, bumps `PARROT_CATALOG_VERSION` once (1.8.0 → 1.9.0, or the
next free minor on `origin/dev` when the block lifts) and exports once. Until now every FEAT-985 task kept the artifact
byte-identical; this task is the only one that changes `parrot_catalog.json` / `version.lock`. It also writes the
exported model docstrings (`StructuredChartConfig`, `StructuredMapConfig`, `MapLayer` and the new nested models are
exported verbatim as `description` / `$defs.<Model>.description`, FEAT-982 D7) — earlier tasks left them untouched on
purpose. Precedent: FEAT-982 TASK-6175 (`sdd/tasks/completed/TASK-6175-open-map-regions-gate-and-export.md`).

Re-vendoring is **not** here: svelte TASK-6195 (FEAT-1098 SV11) and RB TASK-247 (FEAT-44 M1) vendor 1.9.0 from ai-parrot
`origin/dev` after this task merges.

---

## Scope

- `_interactions.py`: add `MAP_PARITY`, `REPORT_PARITY`, `DASHBOARD_PARITY` names to `ENABLED_FEATURES` (`:42-56`)
  and extend the comment above it (`:36-41`) with the 1.9.0 line.
- `base.py`: `PARROT_CATALOG_VERSION` `"1.8.0"` → `"1.9.0"` (or the next free minor).
- `models/outputs.py`: docstring `Attributes:` entries for every field added by TASK-6190/6195/6197 on `MapLayer`,
  `StructuredMapConfig` and `StructuredChartConfig` (wording = the field descriptions, condensed); the region fields
  FEAT-982 never documented (`regions`, `region_field`, `value_field`, `color_scale` — see FEAT-982 TASK-6175 scope)
  only if still missing (re-grep).
- Regenerate artifact + lock with the export CLI; pass `scripts/a2ui/check_catalog_version.py`.
- Tests: flip each "closed by default / artifact identical with the gates closed" assertion of this feature's tests to
  the open state (keep the closed-path tests by pinning `GATES_1_8_0`, which already exclude the parity gates), update
  `test_export_artifact.py` (version literal, the artifact carries the new props), and add
  `test_single_release_opens_three_gates`.
- Wiki: flip "closed" → "open (1.9.0)" in the FEAT-985 section written by TASK-6200.

**NOT in scope**: re-vendor PRs (svelte TASK-6195, RB TASK-247); any prop/prose change (if the opened artifact needs
one, stop and reopen the owning task); raising `GUIDE_MAX_CHARS` (forbidden).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | open the three gates |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | 1.9.0 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | exported docstring Attributes |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | 1.9.0 + new props + single-release test |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` | MODIFY | closed-by-default → open |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` | MODIFY | closed-by-default → open |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py` | MODIFY | closed-by-default → open |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | gate status |

---

## External Dependencies

- external: navigator-svelte FEAT-1099 svelte TASK-6196..6203 (all merged to svelte `dev`, and FEAT-1099 §5 acceptance
  passed on the pre-release P3 fixture) — the renderer must draw every opened prop before the catalog offers it (D19).
- external: navigator-svelte FEAT-1098 svelte TASK-6187..6193 (SV4-SV10 merged to svelte `dev`) — KPI sparkline, chart
  look, pivot v2 + export, compare table, us-insets map, overlay subtitle/size, Narrative renderer (D19).
- Downstream (informational, they wait on this task): svelte TASK-6195 (FEAT-1098 SV11 re-vendor 1.9.0) and
  RB TASK-247 (FEAT-44 M1 vendor 1.9.0).

Do not start while the index entry carries `blocked_reason`; the operator removes it when both preconditions hold.

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); *(TASK-NNNN)* marks anchors created by earlier FEAT-985 tasks — re-grep.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import export  # export.render_artifact() -> (artifact, lock), export.py:378
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION  # base.py:56
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # ix.ENABLED_FEATURES :42
```

### Existing Signatures to Use
```python
# _interactions.py:42-56
ENABLED_FEATURES: frozenset[str] = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}   # one name per line in the file
)
# MAP_PARITY / REPORT_PARITY (TASK-6192), DASHBOARD_PARITY (TASK-6195) — string constants
# base.py:56 — occurrences: 1 (verified: grep -cF 'PARROT_CATALOG_VERSION: Final[str] = "1.8.0"' base.py)
# export.py:386 main(): `--write PATH` writes artifact + sibling version.lock; `--check PATH` returns 1 on drift
# scripts/a2ui/check_catalog_version.py main(): --base-commit SHA (required), --repo; no bypass flag
# models/outputs.py: class StructuredChartConfig :372, class MapLayer :775, class StructuredMapConfig :903
# test_export_artifact.py:49 `== "parrot-catalog@1.8.0"` (1 occurrence)
# test_filterbar_gate.test_offered_off_is_byte_identical pins BASELINE["enabled_features"]: stays green unchanged
```

### Does NOT Exist
- ~~a bypass flag on `check_catalog_version.py`~~; ~~raising `GUIDE_MAX_CHARS`~~.
- ~~a re-vendor step in ai-parrot~~ — consumers re-vendor (svelte TASK-6195, RB TASK-247).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py", "action": "MODIFY"},
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#render_artifact",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredMapConfig",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
  ]
}
```

---

## Implementation Notes

- **Exclusive (`parallel: false`)**: it regenerates the shared generated artifact; nothing else may run.
- Docstrings first, then export: the docstrings are part of the artifact, so a second export would be a second change.
- If `origin/dev` already carries 1.9.0 (another feature shipped), use the next free minor and update the literal in
  `test_export_artifact.py` and the wiki accordingly.
- `build_guide()` with every gate open must stay ≤ `GUIDE_MAX_CHARS`; if it does not, stop and reopen TASK-6199.

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the External Dependencies hold (svelte `origin/dev` log) and that TASK-6190..6200 are `done`.
2. Docstring Attributes in `models/outputs.py`.
3. Open the gates; bump the version.
4. `PYTHONPATH=packages/ai-parrot/src python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json`
5. Flip the tests; add the single-release test; run the Validation Commands.
6. `python scripts/a2ui/check_catalog_version.py --base-commit "$(git rev-parse origin/dev)"`.
7. Wiki status.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        "selection",' _interactions.py) — the last entry of ENABLED_FEATURES (:55)
# AFTER it insert
        "map-parity",
        "report-parity",
        "dashboard-parity",
# and append to the comment block above ENABLED_FEATURES (:36-41):
# parrot-catalog 1.9.0 opens map-parity, report-parity and dashboard-parity (FEAT-985 TASK-6201) in ONE export,
# after navigator-svelte FEAT-1099 (§5 acceptance) and FEAT-1098 SV4-SV10 merged.
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'PARROT_CATALOG_VERSION: Final[str] = "1.8.0"' base.py)
# REPLACE (verified: base.py:56) WITH
PARROT_CATALOG_VERSION: Final[str] = "1.9.0"
```

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# FILL IN — the Attributes: entries of MapLayer (:775 docstring), StructuredMapConfig (:903), StructuredChartConfig
#   (:372) for: label, category_order, neutral_values, intensity_field, marker_shape, toggle, visible, aggregate,
#   tone, split_fields, split_domain (MapLayer); legend_placement, base_layer_attribution, framing (map);
#   category_order, neutral_values, legend_position, series_domain, tone, legend_values (chart). One line each,
#   no colour values — bounded by test_single_release_opens_three_gates (each name appears in its exported description)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '== "parrot-catalog@1.8.0"' test_export_artifact.py)
# REPLACE "parrot-catalog@1.8.0" WITH "parrot-catalog@1.9.0"
# ADD at the end:
def test_single_release_opens_three_gates():
    """FEAT-985 D19: the three gates open together, in one minor, and the committed artifact carries them."""
    # FILL IN: {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY} <= ix.ENABLED_FEATURES;
    #   PARROT_CATALOG_VERSION == "1.9.0"; export.render_artifact() == committed files;
    #   artifact has "categoryOrder", "aggregate" (MapLayer), "sparkline", "compare", "Narrative", openOverlay "size";
    #   no "categoryColors" anywhere — bounded by this AC
```

### Flipping the feature's own tests (MODIFY)
```python
# FILL IN — in test_coverage_parity_gate.py, test_dashboard_parity_gate.py, test_narrative_component.py:
#   every test that relies on the DEFAULT ENABLED_FEATURES being closed now pins GATES_1_8_0 via monkeypatch
#   (+ clear_model_cache()); every "render_artifact() == committed files with the gates closed" assertion becomes
#   "with ENABLED_FEATURES (all open)"; the closed-path content assertions (props absent, UNKNOWN_PROP,
#   UNKNOWN_COMPONENT) stay, under GATES_1_8_0 — bounded by AC 3 (no test deleted)
```

### FILL IN checklist
- [ ] docstring Attributes
- [ ] export run (one), version check
- [ ] the single-release test; flipped feature tests
- [ ] wiki status line(s)

---

## Acceptance Criteria

- [ ] `ENABLED_FEATURES` gains exactly the three names; `PARROT_CATALOG_VERSION` is the next free minor (1.9.0); the
      artifact and lock are regenerated once; `check_catalog_version.py` passes against `origin/dev`.
- [ ] `export --check` is clean; `build_guide()` ≤ `GUIDE_MAX_CHARS` with every gate open.
- [ ] Every FEAT-985 test passes; the closed-path tests still run (pinned to `GATES_1_8_0`); no test deleted;
      `test_filterbar_gate.py` passes unchanged.
- [ ] Started only after the External Dependencies hold.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`

Also run by hand (not bullets: the first three are files created by TASK-6193/6199/6195, the last is not a test
runner — it is the release gate of AC 1):
`pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py -q`,
`pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py -q`,
`pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py -q`,
`python scripts/a2ui/check_catalog_version.py --base-commit "$(git rev-parse origin/dev)"`.

---

## Test Specification

`test_single_release_opens_three_gates` (new) plus the flipped gate tests described above.

---

## Agent Instructions

1. Do not start while the index entry carries `blocked_reason`.
2. Worktree: `parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`.
3. Re-verify every anchor; implement in the Steps order; run the Validation Commands.
4. Commit only the listed files; `parrot sdd task close TASK-6201 a2ui-coverage-parity-catalog verified`.
5. Tell the operator that svelte TASK-6195 and RB TASK-247 are unblocked.

---

## Completion Note

*(Agent fills this in when done)*
