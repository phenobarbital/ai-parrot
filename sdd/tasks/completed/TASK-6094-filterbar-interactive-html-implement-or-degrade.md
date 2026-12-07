# TASK-6094: Interactive HTML — implement or degrade each FilterBar v2 control; scoped bars never filter globally (M6, interactive)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6089, TASK-6093
**Assigned-to**: unassigned

---

## Context

`interactive_html.py` renders every FilterBar as a document-wide searchable multiselect (`msf`) wired by the
`data-filterbar` hook. That is right for legacy bars and wrong for most v2 descriptors: a scoped bar (`targets`)
would filter every table on the page, a single-select or defaulted filter would silently become a multiselect,
and a derived option list (`optionsFrom`) has no options to show. This task makes the interactive renderer read
the lowering metadata TASK-6089 preserves and, per spec §2 *HTML renderers*, either implement a control or
degrade it explicitly — one degradation record per degraded filter, or one for the whole bar when the bar's own
semantics are unsupported (Decisions `filterbar-html-preserve-or-degrade`). Legacy bars render byte-identically.
Spec §3 Module 6, AC15.

---

## Scope

**Ladder**: M6 — R7 · reuses `_render_filterbar_interactive` (`interactive_html.py:1190`), `degradation_record` (`interactive_html.py:98` import) · est. ~60 LOC (shared with TASK-6095)

- Pass `degradations` from `_render_prim_Row` (`:1186`) into `_render_filterbar_interactive(self, node, degradations)`.
- **Bar precedence first**: if `parrot_filterbar_props` has `targets` (even `[]`), `cascade: true`, `collapsible: true` or `summary: false`, append **one** bar degradation record and return markup with **no** `data-filterbar` hook and no `msf` controls.
- Otherwise, per child: implement (today's `msf` markup) or degrade (no markup for that filter, one record) by the table below.
- Append the three tests to `test_filterbar_interactive.py`, built through real lowering (`InteractiveHTMLRenderer().render(CreateSurface(...))`), not handcrafted `BasicNode`s.

| Child (from `parrot_filter_control` / `parrot_filter_descriptor`) | Interactive |
|---|---|
| no control, no descriptor (legacy) | implemented — today's `msf` |
| `chips`/`select`/`checkboxes`, literal `options`, `multiple: true`, no `default`, no `param`, `sort` absent or `none`, `counts` not true | implemented — `msf`, initially unconstrained |
| any other literal set-control combination (`multiple` false/omitted, `default`, `sort`, `counts`, `param`) | degraded — record names the unsupported semantics |
| `toggle` | implemented — `msf` with its single option (checked only when lowered `value` selects it) |
| any control (or no control) whose descriptor has `optionsFrom` | degraded — "FilterBar option lists derived from data need the A2UI renderer" |
| `dateRange` | degraded |
| `search` | degraded |

**NOT in scope**: SSR/PDF (TASK-6095); `dateFormat` in HTML cells (spec Non-Goals); any change to `_BEHAVIOR_JS`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py` | MODIFY | bar precedence + per-control implement/degrade |
| `packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_interactive.py` | MODIFY | lowering-to-renderer and scope-degradation tests |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `V=` `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers`.

### Verified Imports
```python
from parrot.outputs.a2ui.renderers.degrade import degradation_record, degrade   # verified: V/interactive_html.py:98
# node_extensions is imported in V/interactive_html.py (verified: :109; used at :1185, :1211)
# tests (verified: tests/outputs/a2ui_renderers/test_filterbar_interactive.py:18-20)
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.models import Component, CreateSurface
from parrot.outputs.a2ui_renderers.interactive_html import InteractiveHTMLRenderer
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES       # "filterbar_derived" created by TASK-6093
```

### Existing Signatures to Use
```python
# V/interactive_html.py
_SURFACE_NAME = "interactive-html"                                                       # :129
def _render_prim_Row(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:  # :1184
        return self._render_filterbar_interactive(node)                                  # :1186
def _render_filterbar_interactive(self, node: BasicNode) -> str:                         # :1190 — bar_id :1204; per-child loop :1207-1235; return (...) :1236-1243
async def render(self, envelope: CreateSurface, *, bake: bool = True) -> RenderedArtifact:   # :920 — lowers + bakes; no validation/strip (gate state is irrelevant here)
# packages/ai-parrot/src/parrot/outputs/a2ui/renderers/degrade.py
def degradation_record(node: BasicNode, reason: str) -> dict[str, Any]:                  # :46 → {"id","component","reason"}
# RenderedArtifact.metadata["degraded"] collects the records (see test_filterbar_degradation.py:50)
# Lowering metadata from TASK-6089: child ext "parrot_filter_control", "parrot_filter_descriptor"; Row ext "parrot_filterbar_props"
```

### Does NOT Exist
- ~~A `degradations` parameter on `_render_filterbar_interactive`~~ — added here.
- ~~Per-table scoping in `_BEHAVIOR_JS`~~ — the runtime filters document-wide; that is why scoped bars degrade.
- ~~A `conftest.py` in `packages/ai-parrot-visualizations/tests/`~~ — the gate fixtures are not available here; they are not needed (the renderer does not validate).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_interactive.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py#InteractiveHTMLRenderer._render_filterbar_interactive",
    "sym:packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py#InteractiveHTMLRenderer._render_prim_Row",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/renderers/degrade.py#degradation_record"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Decide from the preserved descriptor only; **never** infer "derived" from an empty `options` list (spec §2).
- A legacy bar's markup must not change by a byte (existing `TestFilterBarMarkup` tests stay green).
- When no child is implemented, emit no `data-filterbar` hook (nothing to wire) — the records explain why.
- A degraded bar or filter must not appear as an active control; the degraded markup may be a short static note (`<p class="filter-summary">…</p>`), never an `msf`.

---

## Implementation Blueprint

### Steps (in order)
1. Change the call site and the signature — *why*: degradations are collected per render.
2. Add the bar-precedence early return — *why*: scoped bars must never fall back to document-wide filtering.
3. Classify each child; build `msf` only for implemented ones — *why*: one record per degraded filter, exact counts are tested.
4. Write the tests; run the Validation Commands.

### `a2ui_renderers/interactive_html.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'return self._render_filterbar_interactive(node)' V/interactive_html.py) — :1186
            return self._render_filterbar_interactive(node, degradations)
```
```python
# occurrences: 1 (verified: grep -c 'def _render_filterbar_interactive(self, node: BasicNode) -> str:' V/interactive_html.py) — :1190
    def _render_filterbar_interactive(self, node: BasicNode, degradations: list[dict[str, Any]]) -> str:
        """(keep the existing docstring) + FEAT-967: unsupported bar semantics degrade the whole bar before any
        child is rendered; each v2 child is implemented or degraded with exactly one record."""
        bar_props = node_extensions(node).get("parrot_filterbar_props")
        if isinstance(bar_props, dict) and (
            "targets" in bar_props
            or bar_props.get("cascade") is True
            or bar_props.get("collapsible") is True
            or bar_props.get("summary") is False
        ):
            degradations.append(
                degradation_record(node, f"{_SURFACE_NAME} cannot scope, cascade, collapse or hide the summary of a FilterBar")
            )
            # FILL IN: return a static note (no data-filterbar, no msf, no data-filter-column)
        # (keep bar_id / children as today)
        for child in children:
            if not isinstance(child, BasicNode):
                continue
            reason = _unsupported_filter_reason(child)
            if reason is not None:
                degradations.append(degradation_record(child, f"{_SURFACE_NAME}: {reason}"))
                continue
            # (today's msf markup for this child, unchanged)
        # FILL IN: if no control was implemented, return "" (or the static note) without the data-filterbar hook;
        #   else return today's wrapper unchanged.
```
```python
# module-level helper (place it above the class, near the other private helpers)
def _unsupported_filter_reason(child: BasicNode) -> str | None:
    """Why the interactive renderer cannot implement this lowered filter, or ``None`` when it can (spec §2 table)."""
    ext = node_extensions(child)
    control = ext.get("parrot_filter_control")
    descriptor = ext.get("parrot_filter_descriptor")
    if control is None and not isinstance(descriptor, dict):
        return None  # legacy
    descriptor = descriptor if isinstance(descriptor, dict) else {}
    if "optionsFrom" in descriptor:
        return "FilterBar option lists derived from data need the A2UI renderer"
    # FILL IN: dateRange / search → reason; toggle → None; chips/select/checkboxes → None only when
    #   multiple is True and default/param absent and sort in (None, "none") and counts is not True, else a reason
    #   naming the first unsupported semantic; no control but descriptor has "default" → reason (explicit default).
    return None
```
**Why**: the table in spec §2 is the contract; the precedence rule comes first because a scoped bar with a
supported child would otherwise emit an active, document-wide control.

### FILL IN checklist
- [ ] Static note for a degraded bar; bounded by "no active controls or `data-filterbar` hook".
- [ ] `_unsupported_filter_reason` branches; bounded by the spec §2 table.
- [ ] No-implemented-control case; bounded by AC15.
- [ ] Tests below.

---

## Acceptance Criteria

- [ ] AC15 (interactive): follows the §2 table and the bar-precedence rule through actual lowering; scoped bars never emit global filter hooks; unsupported single-selection/default/sorting semantics degrade explicitly; legacy output unchanged.
- [ ] Exact degradation counts: one per degraded filter; one per degraded bar (and none for its children).
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_interactive.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_filterbar_interactive.py
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES


class TestFilterBarV2:
    async def test_v2_controls_implement_or_degrade(self):
        # FILL IN: one bar per §2 row (no bar props) — implemented rows emit data-filter-column for that column;
        # degraded rows emit none; len(art.metadata["degraded"] FilterBar-related records) == degraded count
        ...

    async def test_lowered_descriptors_implement_or_degrade(self):
        # FILL IN: literal options [] (legacy → implemented) vs optionsFrom {} and {"source": "visits"} (degraded);
        # toggle default True/False (checked attr); select with default / multiple False / sort "alpha" (degraded);
        # the shared golden (EXAMPLES["filterbar_derived"]) → exactly one bar record (cascade), no data-filterbar
        ...

    async def test_scoped_bar_never_filters_globally(self):
        # FILL IN: bar targets ["tbl_a"] next to tbl_a and tbl_b sharing column "division" → one bar record, no
        # data-filterbar / msf, both tables' rows unchanged; also targets [], cascade True, collapsible True, summary False
        ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec (§2 *HTML renderers*); check TASK-6089 and TASK-6093 are `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-visualizations/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6094 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Bar precedence + per-control implement/degrade in interactive_html via real lowering; legacy output unchanged. 108 passed in the visualizations FilterBar/interactive suites; 3 TestMapDispatch failures are environmental (folium not installed) and unrelated; ruff B023 findings pre-existing.

**Deviations from spec**: none
