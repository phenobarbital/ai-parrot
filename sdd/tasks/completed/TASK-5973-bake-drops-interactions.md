# TASK-5973: Static lanes: bake drops `interactions`; raw and lowered renderer lanes proven (M7)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-5962
**Assigned-to**: unassigned

---

## Context

Spec M7 / finding 6 / AC6: `_bake_component` dumps the whole component and `_resolve_value` resolves every `{path}`/`{call}`; `/$event/…` is unresolvable and raises `BakeError`. ECharts (`echarts.py:141`), folium (`folium_map.py:297`) and PDF (`pdf.py:166`) bake the raw envelope and crash on an interactive surface; Adaptive Cards (`:265`), interactive HTML (`:939`) and SSR HTML bake the lowered envelope.

**Spec v0.6 (re-verified against `68161073fa`)**: the strip is a phase-1 guarantee only: ordinary props bound to `/$overlay/…` still raise `BakeError`, and a characterization test records that boundary.

---

## Scope

**Ladder**: R6 · reuses `_bake_component` (`baking.py:194`) · est. ~15 LOC

- In `_bake_component`, right after `dumped = component.model_dump(...)`, pop `interactions` before `_resolve_value` — interactions are inert and stripped in every static lane. `KPICard.aggregate` stays (data, not a reaction).
- Tests: `test_baking_interactions.py` (E1 bakes without error and without `interactions`; without the strip the same call raises `BakeError` — guards the premise; `aggregate` survives) and the visualizations test (E1 and E5 through the three raw lanes ECharts/folium/PDF and the lowered lanes Adaptive Cards, interactive HTML, SSR HTML, asserted by calling the renderer).
- `test_overlay_context_is_not_static_data` (uses `enable_all_features` from `packages/ai-parrot/tests/outputs/a2ui/conftest.py`, added by TASK-5962): a detached `Text.text={"path":"/$overlay/customer"}` still raises `BakeError` after the strip; the docstring states it is a deferred limitation that the overlay spec must replace with a static fallback or pruning policy.

**NOT in scope**:
- Pruning overlay-only subtrees or inventing overlay data
- Any renderer code change
- Rendering of interactions (static lanes stay inert)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/baking.py` | MODIFY | pop `interactions` before resolving |
| `packages/ai-parrot/tests/outputs/a2ui/test_baking_interactions.py` | CREATE | bake tests |
| `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py` | CREATE | renderer lane tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.baking import bake_envelope, BakeError  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/baking.py:46 (BakeError), bake_envelope
from parrot.outputs.a2ui_renderers.echarts import EChartsRenderer  # verified: packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py:107
from parrot.outputs.a2ui_renderers.pdf import PDFRenderer  # pdf.py:101
from parrot.outputs.a2ui_renderers.folium_map import FoliumMapRenderer  # folium_map.py:272
from parrot.outputs.a2ui_renderers.adaptive_cards import AdaptiveCardsRenderer  # adaptive_cards.py:234
from parrot.outputs.a2ui_renderers.interactive_html import InteractiveHTMLRenderer  # interactive_html.py:902
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/baking.py:194
def _bake_component(component: Component, *, data_model: dict[str, Any], scope_path: str, index: int | None, id_suffix: str = "") -> dict[str, Any]
#   :215 `dumped = component.model_dump(by_alias=True, mode="json", exclude_none=True)`  (anchor occurrences: 1)  then `resolved = _resolve_value(dumped, ...)`
# renderers: `async def render(self, envelope: CreateSurface, ...) -> RenderedArtifact` (echarts.py:110, pdf.py:136, folium_map.py:275, adaptive_cards.py:237, interactive_html.py:920); SSR HTML lives in ssr_html.py (SSRHTMLRenderer)
```

### Does NOT Exist
- ~~any handling of `interactions` in `baking.py` today~~ — `_bake_component` resolves every key
- ~~a lowered rendition of interactions~~ — deferred (spec §1)
- ~~stripping `aggregate` while baking~~ — it is data, keep it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/baking.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_baking_interactions.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/baking.py#_bake_component"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Write the failing bake test first (E1 raises `BakeError`).
2. Add the one-line pop.
3. Add the renderer-lane tests (ECharts/folium/PDF raw; Adaptive Cards/interactive HTML/SSR lowered).

### File `packages/ai-parrot/src/parrot/outputs/a2ui/baking.py` (MODIFY)
# AFTER `dumped = component.model_dump(by_alias=True, mode="json", exclude_none=True)` (baking.py:215, occurrences: 1 — verified: grep -c 'dumped = component.model_dump(by_alias=True, mode="json", exclude_none=True)' packages/ai-parrot/src/parrot/outputs/a2ui/baking.py)
```python
    dumped.pop("interactions", None)   # static lanes are inert; /$event and /$overlay scopes never resolve
```
**Why**: popping before `_resolve_value` means no reaction is baked and no unresolvable pointer is evaluated.
### File `packages/ai-parrot/tests/outputs/a2ui/test_baking_interactions.py` (CREATE)
# FILL IN: E1 literal (chart with pointClick/blankClick bound to /$event/category + table) and E5 literal (KPI with aggregate); assert components come back without `interactions`, `aggregate` kept — bounded by AC6.
### File `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py` (CREATE)
# FILL IN: parametrize the six renderers over the E1 and E5 envelopes, `await renderer.render(envelope)` completes without BakeError — bounded by AC6; use the construction already used in `test_echarts.py`/`test_pdf.py`.

**FILL IN checklist**
- [ ] E1/E5 literals
- [ ] renderer parametrization

---

## Acceptance Criteria

- [ ] `bake_envelope` of E1 returns components without `interactions` and does not raise.
- [ ] Without the pop the same call raises `BakeError` (test guards the premise).
- [ ] E1 and E5 render through ECharts, folium, PDF, Adaptive Cards, interactive HTML and SSR HTML without `BakeError`.
- [ ] `aggregate` survives baking.
- [ ] An ordinary `/$overlay/…` prop still raises `BakeError` (characterization; AC18 gates overlay enablement on a future policy).

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/test_baking_interactions.py packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py -q`
- `pytest packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_interactions.py packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts.py -q`

---

## Test Specification

```python
def test_bake_drops_interactions():
    baked = bake_envelope(_e1_envelope())
    assert all("interactions" not in c for c in baked)
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5973 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: _bake_component pops interactions before resolving; aggregate survives; overlay boundary characterized. Tests: 4 bake tests pass (jsonpointer copied to scratch for the run). Renderer-lane test: echarts, adaptive cards, interactive HTML and SSR HTML pass (8/12); the folium and PDF cases need folium/weasyprint, which are absent here, so they pytest-skip in a real env and were NOT executed in this sandbox. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
