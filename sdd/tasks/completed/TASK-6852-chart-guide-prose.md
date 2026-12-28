# TASK-6852: Guide prose for thermometer-targets and category-tiles

**Feature**: FEAT-1091 — A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary
**Spec**: `sdd/specs/a2ui-catalog-epson-executive-summary.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6850, TASK-6851
**Assigned-to**: unassigned

---

## Context

Spec Module 3.

---

## Scope

**Ladder**: R6 · reuses the `⟦gate|…⟧` segments (chart.py:62, :73) · est. 15 LOC

- Two segments in `CHART_INSTRUCTIONS` (`chart.py`): `⟦thermometer-targets|…⟧` and `⟦category-tiles|…⟧`, same style as `⟦micro-charts|…⟧`.

**NOT in scope**: code paths.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | two segments |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py` | CREATE | segments shown only when open |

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
# chart.py:62  "⟦micro-charts|More variants (no clicks): …"
# chart.py:73  "⟦dashboard-parity|`tone` …"
```

### Does NOT Exist
- ~~`⟦thermometer-targets|`~~, ~~`⟦category-tiles|`~~ — not in chart.py.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py",
      "action": "CREATE"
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
1. Add segments.
2. Test with build_guide open/closed.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
# AFTER the `"⟦dashboard-parity|` segment (verified: chart.py:73, occurrences: 1)
    "⟦thermometer-targets| With variant 'thermometer': `targetField` (target column, same unit as y), `categoryHeader` "
    "(category bar above the tubes), `targetStrip` (Target / Delta strip; needs targetField).⟧"
    "⟦category-tiles| `variant: 'tiles'`: one tile per x with the sum of y, `iconMap` {value: 'prefix:name'}, "
    "`defaultIcon`, `totalTile` (true or a label); tiles emit `pointClick` (e.g. openOverlay with the people list).⟧"
```

### FILL IN checklist
- [ ] respect GUIDE_MAX_CHARS

---

## Acceptance Criteria

- [ ] Segments appear only when their gate is open; `test_guide.py` still passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
def test_segments_hidden_while_closed(): ...
def test_segments_shown_when_open(monkeypatch): ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `integ/epson-a2ui-parrot`.
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-epson-executive-summary.json`.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6852 a2ui-catalog-epson-executive-summary verified` and fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder unreachable at launch)
**Date**: 2026-12-28
**Notes**: Added the `⟦thermometer-targets|…⟧` and `⟦category-tiles|…⟧` segments after `⟦dashboard-parity|…⟧` in CHART_INSTRUCTIONS. Tests: test_chart_guide_segments.py (shown only when open; thermometer segment also needs micro-charts; guide fits GUIDE_MAX_CHARS with both gates open) + test_guide.py. Sandbox-deferred: `test_guide.py::test_candidate_commit_uses_the_repo_root_and_flags_a_dirty_tree` fails inside the sandbox because the temp repo inherits the host's commit.gpgsign; it passes (52 passed) with signing disabled via GIT_CONFIG_*, unrelated to this change. The cross-filter segment still says pointClick needs "no variant"; it was left untouched (out of this task's blueprint) while the new tiles segment states tiles emit pointClick.

**Deviations from spec**: none
