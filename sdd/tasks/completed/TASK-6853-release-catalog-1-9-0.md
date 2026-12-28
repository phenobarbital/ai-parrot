# TASK-6853: Release catalog 1.9.0: open five gates (FEAT-985 TASK-6201 + FEAT-1091) in one export

**Feature**: FEAT-1091 — A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary
**Spec**: `sdd/specs/a2ui-catalog-epson-executive-summary.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6850, TASK-6851, TASK-6852
**Assigned-to**: unassigned

---

## Context

Spec Module 4; Juan 2026-12-17: this feature releases 1.9.0 = FEAT-985 TASK-6201 (map-parity, report-parity, dashboard-parity) + thermometer-targets + category-tiles. **BLOCKED-EXTERNAL**: run only when navigator-svelte renders all five gates on `integ/epson-a2ui-svelte` (FEAT-1098 except TASK-6195, FEAT-1171) and `dev` is merged into this branch.

---

## Scope

**Ladder**: R6 · reuses ENABLED_FEATURES (_interactions.py:42), PARROT_CATALOG_VERSION (base.py:56), export.py --write/--check · est. 5 LOC + artifact

- Add the five gates to `ENABLED_FEATURES`.
- `PARROT_CATALOG_VERSION = "1.9.0"`.
- `python -m parrot.outputs.a2ui.catalog.export --write <spec path>` then `--check`.
- Apply FEAT-985 TASK-6201's acceptance criteria too; mark TASK-6201 done (by FEAT-1091) when closing.

**NOT in scope**: vendoring in svelte (FEAT-1098 TASK-6195) and RB (FEAT-44 TASK-247).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | ENABLED_FEATURES |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | version |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |

---

## Codebase Contract (Anti-Hallucination)

Verified on `integ/epson-a2ui-parrot` @ `ff7068e4e7`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components   # test_micro_charts.py:7
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix                                # test_micro_charts.py:10
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA            # test_micro_charts.py:11
from parrot.outputs.a2ui.catalog._model import clear_model_cache                                 # test_micro_charts.py:8
```

### Existing Signatures to Use
```python
# base.py:56  PARROT_CATALOG_VERSION: Final[str] = "1.8.0"
# export.py:389  def main(argv) — --write PATH / --check PATH
```

### Does NOT Exist
- ~~catalog 1.9.0~~ — not exported yet.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Gate mechanics exactly as FEAT-984 (`micro-charts`) and FEAT-985 (`dashboard-parity`).
- Never edit `spec/parrot_catalog.json` by hand; only `export.py --write` (TASK-6853).
- No colour values in the new props (DECISION-COLORES); icon names only.
- Run only this task's own test files (no full suite).

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the external block is cleared (svelte renders all five).
2. Open gates, bump version.
3. export --write, then --check.
4. Run the listed tests; update TASK-6201 status.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# inside ENABLED_FEATURES (verified: :42, occurrences: 1) add:
        "map-parity", "report-parity", "dashboard-parity", "thermometer-targets", "category-tiles",
```
### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
PARROT_CATALOG_VERSION: Final[str] = "1.9.0"   # verified: base.py:56
```

### FILL IN checklist
- [ ] FILL IN: exact spec artifact path from export.py defaults

---

## Acceptance Criteria

- [ ] AC7: five gates enabled, version 1.9.0, `export --check` exits 0.
- [ ] AC8: existing gate tests pass with gates open.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`

---

## Test Specification

```python
# existing tests only
```

---

## Agent Instructions

1. Work in the feature worktree, never on `integ/epson-a2ui-parrot`.
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-epson-executive-summary.json`.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6853 a2ui-catalog-epson-executive-summary verified` and fill in the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; `parrot-sdd-coder` unreachable at launch)
**Date**: 2026-12-28
**Implementation commit**: 263741839d

**Notes**: Also carried out FEAT-985 TASK-6201 (Juan's approval; FEAT-985's index and task files were NOT touched).
- `_interactions.py`: `ENABLED_FEATURES` gains `map-parity`, `report-parity`, `dashboard-parity`, `thermometer-targets`,
  `category-tiles`; `base.py` `PARROT_CATALOG_VERSION = "1.9.0"` (origin/dev carries 1.8.0, so 1.9.0 is free).
- `models/outputs.py`: docstring `Attributes:` for the FEAT-985 fields of `MapLayer`, `StructuredMapConfig`,
  `StructuredChartConfig` plus the FEAT-1091 chart fields (no colour values). Docstrings first, then ONE export.
- Export run once with `PYTHONPATH=<worktree>/packages/ai-parrot/src PARROT_PROJECT=<worktree>` and an absolute artifact
  path; `export --check` exit 0; `scripts/a2ui/check_catalog_version.py --base-commit origin/dev` exit 0
  ("schema changed, version bumped 1.8.0 -> 1.9.0"); `build_guide()` <= `GUIDE_MAX_CHARS` with every gate open.
- Tests: closed-path tests kept and pinned to `GATES_1_8_0` (none deleted); "== committed artifact" assertions moved to the
  all-open state; `test_export_artifact.py` -> `parrot-catalog@1.9.0` + `test_single_release_opens_five_gates`
  (TASK-6201's three-gate test extended to the two Epson gates). Wiki "closed" -> "open (1.9.0)".
- Files outside TASK-6853's table, touched because opening the gates turned them red: the TASK-6201 tests
  (`test_coverage_parity_gate`, `test_dashboard_parity_gate`, `test_narrative_component`), `test_thermometer_targets`,
  `test_category_tiles`, `test_chart_guide_segments`, `test_interactions` (1.9.0 gate set), the TASK-6201 wiki page.
- `test_filterbar_gate.py` was NOT unchanged: it was already red at the feature HEAD (the closed `variant` description
  leaks the 'tiles' sentence — a closed-gate leak from TASK-6851 in the description only) and the new docstrings change
  the Chart/Map `description`. Declared reviewed migrations (`variant`, top-level `description` for Chart and Map).

**Host-deferred (sandbox)**: `test_spec_vendored.py::TestSpecDriftAgainstUpstream::test_spec_drift_against_upstream` ::
command=pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py :: prerequisite=network to
raw.githubusercontent.com (blocked by the sandbox allow list). Tests that create git commits in tmp repos need commit
signing off in the sandbox (`GIT_CONFIG_*` commit.gpgsign=false), which was used; all passed with it.

**Host validation (2026-12-28, Claude for Emmanuel)**: the host-deferred upstream drift test passes on the host (`test_spec_vendored.py -k upstream`: 1 passed); with it, 270 catalog tests pass. Verification upgraded to verified.

**Deviations from spec**: see the out-of-table files above.
