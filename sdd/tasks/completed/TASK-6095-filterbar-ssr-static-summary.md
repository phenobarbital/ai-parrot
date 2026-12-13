# TASK-6095: SSR/PDF — FilterBar v2 static summary per control (M6, SSR)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6089
**Assigned-to**: unassigned

---

## Context

The SSR renderer (and the PDF renderer, which inherits its dispatch) turns every FilterBar into one static line,
`Filters: Label = value; …`, and records one bar degradation. With v2 descriptors that line can lie: it would
show a configured `default` as if it were applied, and list a search as `= all` although a search has no "all".
This task makes the summary follow spec §2's SSR column per control, using the lowering metadata from TASK-6089.
The bar record stays exactly as today (one per bar). Spec §3 Module 6, AC15 (SSR half).

---

## Scope

**Ladder**: M6 — R7 · reuses `_render_filterbar_summary` (`ssr_html.py:637`), `degradation_record` (`ssr_html.py:664`) · est. ~60 LOC (shared with TASK-6094)

- In `_render_filterbar_summary`, per child, by `parrot_filter_control` / `parrot_filter_descriptor`:

| Child | Summary part |
|---|---|
| legacy (no control, no descriptor) | as today (`Label = <selected labels>` or `Label = all`) |
| `chips`/`select`/`checkboxes`, literal `options`, `multiple: true`, no `default`, no `param`, `sort` absent/`none`, `counts` not true | `Label = all` |
| any other literal set-control combination | states the filter was **not applied** (e.g. `Label = not applied`); never shows a configured `default` as active |
| `toggle` | `Label = all` when its option is not selected; the option label when the lowered `value` selects it (`default: true`) |
| any control with `optionsFrom` | `Label = all` |
| `dateRange` | `Label = all` |
| `search` | omitted |

- Keep the single bar `degradation_record` and the `<p class="a2ui-text a2ui-filter-summary">` wrapper.
- Append `test_v2_controls_static_summary` to `test_filterbar_degradation.py` (real lowering through `SSRHTMLRenderer().render`).

**NOT in scope**: interactive HTML (TASK-6094); `dateFormat` in cells (spec Non-Goals).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py` | MODIFY | per-control summary parts |
| `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_degradation.py` | MODIFY | `test_v2_controls_static_summary` |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `V=` `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers`.

### Verified Imports
```python
from parrot.outputs.a2ui.renderers.degrade import degradation_record, degrade   # verified: V/ssr_html.py:61
# tests (verified: tests/outputs/a2ui_renderers/test_filterbar_degradation.py:10-13)
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.models import Component, CreateSurface
from parrot.outputs.a2ui_renderers import pdf as pdf_mod
from parrot.outputs.a2ui_renderers.ssr_html import SSRHTMLRenderer
```

### Existing Signatures to Use
```python
# V/ssr_html.py
def _render_Row(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:    # :631 — dispatches filter-bar Rows
def _render_filterbar_summary(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:   # :637
        for child in children:                     # per-child loop :648-662 builds `parts`
            parts.append(f"{_esc(label)} = {_esc(display)}")                                     # :662
        degradations.append(degradation_record(node, f"{_SURFACE_NAME} renders FilterBar as a static summary (no client-side filtering)"))  # :663-667
        summary = "Filters: " + "; ".join(parts)                                                 # :668
# node_extensions — already used in this method (:652)
# tests: test_filterbar_degradation.py `_filterbar_envelope()` :18; degraded records via art.metadata["degraded"] (:50)
# Lowering metadata from TASK-6089: child ext "parrot_filter_control", "parrot_filter_descriptor"
```

### Does NOT Exist
- ~~Per-filter degradation records in SSR~~ — SSR keeps one bar record; do not add per-filter records.
- ~~A gate check in the renderer~~ — renderers do not validate; no gate fixture is needed (none exists in this package's tests).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_degradation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py#SSRHTMLRenderer._render_filterbar_summary",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/renderers/degrade.py#degradation_record"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Legacy output must not change by a byte (existing `test_filterbar_degradation.py` cases stay green).
- Escape every label/value with `_esc` as today.
- Never present a configured `default` as applied: v2 set defaults live only in the descriptor (TASK-6089 lowers them to `value: []`).

---

## Implementation Blueprint

### Steps (in order)
1. Add a private classifier and branch inside the per-child loop — *why*: the summary part depends only on the child's metadata.
2. Write the test; run the Validation Commands.

### `a2ui_renderers/ssr_html.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _render_filterbar_summary(self, node: BasicNode, degradations: list\[dict\[str, Any\]\]) -> str:' V/ssr_html.py) — :637
# inside the per-child loop, after `label = ...` (:652) and before the existing value/options logic:
            ext = node_extensions(child)
            control = ext.get("parrot_filter_control")
            descriptor = ext.get("parrot_filter_descriptor") if isinstance(ext.get("parrot_filter_descriptor"), dict) else None
            if control == "search":
                continue  # a search has no "all" value (spec §2)
            if control is not None or descriptor is not None:
                # FILL IN: optionsFrom / dateRange → display "all"; toggle → selected option label or "all";
                #   simple literal set control (multiple True, no default/param, sort None/"none", counts not True) → "all";
                #   any other literal set control → "not applied". Then parts.append(...) and continue.
                ...
            # (legacy branch: today's code, unchanged)
```
**Why**: spec §2 SSR column; the legacy branch stays the fall-through so legacy bytes cannot move.

### FILL IN checklist
- [ ] v2 branch per the table; bounded by AC15 and "does not present configured defaults as active".
- [ ] test body.

---

## Acceptance Criteria

- [ ] AC15 (SSR): the summary follows spec §2's SSR column through real lowering; legacy output unchanged; one bar record per bar; PDF inherits it.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_degradation.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_degradation.py
async def test_v2_controls_static_summary():
    # FILL IN: one bar with a legacy filter, a simple literal select (multiple True) → "= all", a select with
    # default ["X"] → "not applied" (and "X" not shown as applied), toggle off → "= all", toggle default True →
    # option label, optionsFrom → "= all", dateRange → "= all", search → absent from the summary;
    # exactly one degradation record with component "Row".
    ...
```
(Use the module's existing async test style — check whether it relies on a module-level `pytestmark` or a class.)

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec (§2 *HTML renderers*); check TASK-6089 is `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-visualizations/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6095 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: SSR/PDF summary follows spec §2 SSR column per control via lowering metadata; legacy bytes unchanged; one bar record. 17 passed; ruff B905 pre-existing.

**Deviations from spec**: none
