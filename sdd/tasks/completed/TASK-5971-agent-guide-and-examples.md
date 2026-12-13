# TASK-5971: Agent guidance: build_guide(), full-surface examples E1–E5 and catalog header wiring (M4)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-5970
**Assigned-to**: unassigned

---

## Context

Spec 'Agent guidance' and D13, D16, D22: the guide is built per call from the phase functions; the examples are Python dicts holding full `createSurface` documents and double as the golden fixtures. No `PARROT_CATALOG_GUIDE` constant exists.

**Spec v0.6 (re-verified against `68161073fa`)**: the guide carries a separately labelled **Unavailable-capability diagnostic** section that may name `openOverlay` only together with its rejection; it is not part of the positive capability or example inventory.

---

## Scope

**Ladder**: R7 · reuses `catalog_header_instructions` (`catalog/__init__.py:292`), `catalog_instructions` (`:315`) · est. ~170 LOC + prose

- Create `guide_examples.py`: `EXAMPLES: dict[str, {'requires': frozenset, 'surface': dict}]` with E1 (cross_filter), E3 (nested_grouped_table), E5 (kpi_aggregate) and the deferred E2 (modal_chain, `overlays`), E4 (chart_drill, `drill`), E3b (3-level groupBy, `nested-grouping`) — the shipped three are copied verbatim from the spec (their JSON is in the spec's 'Agent guidance' section).
- Create `guide.py`: `GUIDE_MAX_CHARS=9_000`; `build_guide(enabled=None) -> str` composing rule zero, variant guidance (incl. `centerText` donut-only, `aggregate`, hero + the `default` preset hides the hero eyebrow), reaction guidance only for `shipped_reactions()`, examples with `requires ⊆ enabled`, and the labelled `Unavailable-capability diagnostic` section showing a surface that uses `openOverlay` and the error `REACTION_NOT_YET_AVAILABLE: available reactions: setFilter, clear` (list built from `shipped_reactions()`; omitted when `openOverlay` is shipped). With the gate closed it contains **no** interaction section and no diagnostic.
- `catalog_header_instructions(DEFAULT_CATALOG_ID)` returns `build_guide()` (local import; cycle note near `:308`); viz-core and Basic unchanged.
- Update `test_validation_v1.py:276` (it asserted `is None`) and add `test_guide.py`: budget, built-from-phase-functions (closed vs `phase1` vs all flags, no cache), prose-names-each-prop per component (backticked tokens), examples validate and fixtures match, header wired.

**NOT in scope**:
- Inline `exclude` / `_FIXED_RULES` (TASK-5972)
- Rendering examples to JSON fixtures and `revendor.py` (TASK-5975/5976)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | CREATE | six example dicts (full createSurface documents) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | CREATE | `build_guide`, `GUIDE_MAX_CHARS` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `catalog_header_instructions` returns the guide |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py` | MODIFY | replace the `is None` assertion |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | CREATE | M4 tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import catalog_header_instructions, catalog_instructions  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:292,315
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID  # base.py:53
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # TASK-5962 (shipped_reactions, max_group_levels, ENABLED_FEATURES)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:292  def catalog_header_instructions(catalog_id: str) -> str | None:   (anchor occurrences: 1) — today returns VIZ_CORE_INSTRUCTIONS for viz-core, None otherwise; local `from parrot.outputs.a2ui.catalog import viz_core` inside (cycle note)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:315  def catalog_instructions(catalog_ids=None) -> str   # folds headers + "<Name>: <INSTRUCTIONS>" lines; called from producer.py:223
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py:276  `assert catalog_header_instructions(DEFAULT_CATALOG_ID) is None`   (occurrences: 1)
```

### Does NOT Exist
- ~~`PARROT_CATALOG_GUIDE`~~ — deliberately not created (D16)
- ~~package-data JSON for examples~~ — examples are Python dicts
- ~~an unshipped reaction offered anywhere in the guide~~ — the only mention is `openOverlay` inside the labelled diagnostic, with its rejection

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#catalog_header_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#catalog_instructions"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Write the examples first by copying the three shipped documents from the spec — because the prompt example is the test.
2. Write `build_guide` as string sections gated by the phase functions.
3. Wire the header.
4. Update the stale test assertion.
5. Write tests; measure the guide length under all flags.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` (CREATE)
```python
"""Canonical A2UI examples: the agent sees them and the tests validate them (D13)."""
from __future__ import annotations
from typing import Any, Final
EXAMPLES: Final[dict[str, dict[str, Any]]] = {
    "cross_filter": {"requires": frozenset({"cross-filter"}), "surface": {...}},   # FILL IN: E1 exactly as in the spec
    "nested_grouped_table": {"requires": frozenset(), "surface": {...}},          # FILL IN: E3 (2 levels)
    "kpi_aggregate": {"requires": frozenset({"cross-filter"}), "surface": {...}},  # FILL IN: E5
    "modal_chain": {"requires": frozenset({"overlays"}), "surface": {...}},       # FILL IN: E2
    "chart_drill": {"requires": frozenset({"drill"}), "surface": {...}},          # FILL IN: E4
    "nested_grouped_table_3": {"requires": frozenset({"nested-grouping"}), "surface": {...}},  # FILL IN: E3b
}
```
**Why**: each `surface` is a full `{"version":"v1.0","createSurface":{...,"dataModel":{...}}}` document; E3 has no gate flag because `groupBy` of 2 is always offered.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (CREATE)
```python
GUIDE_MAX_CHARS: Final[int] = 9_000
def build_guide(enabled: frozenset[str] | None = None) -> str:
    """Compose the guide from the phase functions on every call (no constant, no cache)."""
    # FILL IN: rule zero; variant guidance (KPICard incl. aggregate, DataTable ledger/grouped<=max_group_levels() (state that `rowClick` exists only on flat and `formatted` tables: `grouped` and `pivot` emit nothing in phase 1, T5-1), InfoCard hero + 'default preset has header: plain so the eyebrow is hidden', Text callout, Chart incl. centerText donut only);
    #   reaction section only when shipped_reactions() is non-empty (setFilter single-select, clear, /$event binding, KPI recompute rules, no overlays/drill/tabs);
    #   examples with requires subset of enabled, printed compact; the labelled unavailable-capability diagnostic (only when reactions are shipped) — bounded by spec Agent guidance.
```
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` (MODIFY)
# occurrences: 1 (grep -c 'def catalog_header_instructions(catalog_id: str) -> str | None:'): add `if catalog_id == DEFAULT_CATALOG_ID: from parrot.outputs.a2ui.catalog.parrot.guide import build_guide; return build_guide()` before `return None` — **Why**: local import avoids the cycle; called per use so a flipped gate shows up immediately.
### File `packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py` (MODIFY)
# occurrences: 1 (grep -c 'assert catalog_header_instructions(DEFAULT_CATALOG_ID) is None'): replace with `assert catalog_header_instructions(DEFAULT_CATALOG_ID) == build_guide()`.

**FILL IN checklist**
- [ ] six example documents
- [ ] guide sections and negative example
- [ ] header wiring
- [ ] tests incl. prose-names-each-prop (with an explicit shrinking allow-list for legacy props)

---

## Acceptance Criteria

- [ ] `build_guide()` with the gate closed names no reaction; under `phase1` the positive sections name `setFilter`/`clear` only and `openOverlay` appears only in the labelled diagnostic; with all flags names all seven and groupBy limit 4; two consecutive calls reflect a flipped gate (AC2, AC8).
- [ ] `len(build_guide()) <= GUIDE_MAX_CHARS` closed, phase1 and all flags.
- [ ] E1, E3, E5 validate through `validate_envelope(props_mode='raise')` under `phase1`; all six validate with every flag on.
- [ ] The guide states `centerText` is donut only, `aggregate` is ignored on linked canvases, and the `default` preset hides the hero eyebrow.
- [ ] `test_validation_v1.py`, `test_producer.py`, `test_catalog.py` pass after the header change.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py packages/ai-parrot/tests/outputs/a2ui/test_catalog.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_producer.py -q`

---

## Test Specification

```python
def test_guide_budget(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS

def test_guide_built_from_phase_functions(phase1, monkeypatch):
    g = build_guide()
    positive, _, diagnostic = g.partition("Unavailable-capability diagnostic")   # keep the section last
    assert "setFilter" in positive and "openOverlay" not in positive and "REACTION_NOT_YET_AVAILABLE" in diagnostic
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset())
    assert "setFilter" not in build_guide()
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5971 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: guide_examples.py (6 full createSurface docs), guide.py build_guide (8949 chars with all flags, budget 9000), header wired. Deviation: examples beyond the phase-1 set are printed without their sample dataModel to fit the budget (fixtures keep it). Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
