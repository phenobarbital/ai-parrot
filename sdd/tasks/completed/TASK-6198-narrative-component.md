# TASK-6198: `Narrative` component + component-level `dashboard-parity` gate (offered schema, guide, validation, export) (M10)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6197
**Assigned-to**: unassigned

---

## Context

Spec D16, D18, §3 Module 10 and the closed-artifact rule. `Narrative` is a new display-only component (static sections,
or an agent-generated analysis that runs **only** when the viewer presses Generate — renderer behaviour, svelte
FEAT-1098 C7/SV10). The catalog names no agent, URL or credential.

There is **no component-level gate today**: `export.export_catalog_definition` iterates every registered component
(`export.py:306-316`), `catalog_instructions` prints every component's instructions line (`catalog/__init__.py:375`, and
that text is embedded in the artifact's `instructions`), and `_component_exists` accepts every registered name
(`catalog/__init__.py:437`). Per spec M10, **this task adds the gate** — never the gate task — so while
`dashboard-parity` is closed `Narrative` is absent from the export, from the guide/instructions, and an envelope that uses
it fails with `UNKNOWN_COMPONENT`, exactly as if it were not registered. The closed artifact stays byte-identical.

---

## Scope

**Ladder**: R7 · reuses the `@register_component` pattern (`catalog/parrot/photogallery.py:127`) and the package import list (`catalog/parrot/__init__.py:13`) · est. 150 LOC

- `_interactions.py`: `GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}` and
  `component_offered(name: str) -> bool` (the component-level gate spec M10 asks for).
- `export.py`: skip a component that is not offered (parrot catalog only).
- `catalog/__init__.py`: `catalog_instructions` skips the instructions line of a not-offered parrot component;
  `_component_exists` returns False for it.
- New `catalog/parrot/narrative.py`: `NARRATIVE_SCHEMA` (D16 caps), `NARRATIVE_INSTRUCTIONS`, `NarrativeComponent.lower()`
  (static degradation), `_check_narrative(comp, findings)` (cap drops); register it in `catalog/parrot/__init__.py`.
- `_conformance.py`: add `"Narrative"` to `STRIP_COMPONENTS` (unknown top-level props dropped) and dispatch to
  `_check_narrative` from `_check_props`.
- Create `test_narrative_component.py`.

**NOT in scope**: the request protocol, Markdown sanitising, Excel/Markdown export, the Generate button (renderer, svelte
FEAT-1098 SV10); a Narrative example in `guide_examples.py`; opening the gate (TASK-6201).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` | CREATE | component, schema, caps check |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | import `narrative` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `GATED_COMPONENTS`, `component_offered` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` | MODIFY | skip not-offered components |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | instructions + existence gate |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `STRIP_COMPONENTS`, dispatch |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py` | CREATE | gate + schema + caps tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); *(TASK-NNNN)* marks anchors created by earlier FEAT-985 tasks — re-grep.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_component  # verified: photogallery.py:12
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree  # verified: photogallery.py:13
from parrot.outputs.a2ui.models import Component  # verified: photogallery.py:14
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_COMPONENT  # verified: base.py:78 (UNKNOWN_COMPONENT)
from parrot.outputs.a2ui.catalog import export, get_component, catalog_instructions, validate_envelope  # verified: catalog/__init__.py, test_map_regions_prose.py:7
from parrot.outputs.a2ui.models import CreateSurface  # verified: test_map_regions_prose.py:14
```

### Existing Signatures to Use
```python
# catalog/__init__.py
def register_component(name: str, *, requires_actions=False, catalog_id=DEFAULT_CATALOG_ID, is_primitive=False,
                       allowed_parents=None, allowed_children=None, tool_only=False) -> Callable[[type], type]:  # :120
def catalog_instructions(catalog_ids: Sequence[str] | None = None) -> str:     # :348
    #   `    lines = [f"{d.name}: {instructions_text(d)}" for d in defs if d.instructions]`  :375 (1 occurrence)
def _component_exists(name: str, resolved_catalog_id: str) -> bool:          # :412
    #   `        return (DEFAULT_CATALOG_ID, name) in _CATALOG`  :437 (1 occurrence)
    # NOTE: local imports only (`catalog.basic` / `parrot._interactions`) — a top-level import deadlocks (see :424-430)
def instructions_text(definition) -> str:                                    # :339 (local import of render_instructions — the pattern)

# export.py
def export_catalog_definition(*, catalog_id=DEFAULT_CATALOG_ID, include_basic=True, executor=None) -> dict:  # :254
    #   local import block of _interactions at :284-289; component loop :306-316
    #   `        if definition.catalog_id != catalog_id or definition.is_primitive:`  :307 (1 occurrence)

# catalog/parrot/__init__.py — import list :13-27; `    mermaiddiagram,  # noqa: F401` :22 (1 occurrence)
# _conformance.py
STRIP_COMPONENTS: `    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"}`   :100 (1 occurrence)
# _check_props dispatch (TASK-6194/6195): `    elif name == "KPICard":` / `        _check_dashboard_props(comp, name, findings)`
def _finding(code, message, comp, prop, action, path=None)                  # :206
# _interactions.py: DASHBOARD_PARITY, _gate_open (TASK-6192/6195); `_DASHBOARD_LAYER_PROPS` line (TASK-6197)
```

### Does NOT Exist
- ~~`Narrative` / `NarrativeComponent` / `narrative.py`~~ — 0 hits in the parrot or viz-core catalogs.
- ~~`GATED_COMPONENTS`, `component_offered`, any component-level gate~~ — added here.
- ~~an `agent.name`, `agent.url`, `endpoint`, `credentials` field~~ — never: the renderer takes the agent from the host's
  allow-listed `explain` capability (D16); `test_narrative_schema_caps` asserts their absence.
- ~~section `tone` values `neutral` / `risk`~~ — replaced by `primary|positive|negative` (rev 0.4).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#register_component",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#catalog_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_component_exists",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_catalog_definition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding"
  ]
}
```

---

## Implementation Notes

### D16 caps → conformance (gate open; one `INVALID_PROP_VALUE` each)
Component props are not jsonschema-validated (the catalog schemas are deliberately loose, `_model.py` header), so the
caps are enforced by `_check_narrative`: `sections` > 24 → truncated to 24 (`action: "truncated"`); a section with a
`heading` > 120, `paragraphs`/`bullets` > 20 items or any string > 2,000 → that section dropped; `tone` outside
`primary|positive|negative` → `tone` dropped; `agent.sections` not 1-12 or an entry with `label` > 80 /
`instruction` > 4,000 → `agent` dropped (G5: malformed entry drops the whole prop); `agent.instructions` > 4,000,
`concurrency` not 1-4, `retry` not 0-2, `retryDelayMs` not 0-10,000, `context` > 24,000, `contextIntro` > 500,
`contextFrom` > 16 ids, `restrictions` > 4 or an entry > 300, `exportFileName` > 120, `generateLabel` > 40, `periodLabel` >
80 → that `agent` key dropped. Unknown top-level keys → `UNKNOWN_PROP` via `STRIP_COMPONENTS` (additionalProperties of
the schema is `false`).

### Lowering (static surfaces)
`Column` → optional title/subtitle/eyebrow/meta `Text`s → per section a heading `Text` + paragraph/bullet `Text`s →
disclaimer `Text`; with `agent` and no `sections`, one `Text` "Analysis generated on demand." (role `placeholder`).
Plain text only — no HTML, no Markdown rendering (D16).

---

## Implementation Blueprint

### Steps (in order)
1. `_interactions.py`: `GATED_COMPONENTS` + `component_offered` — *why*: one owner of the component gate.
2. `export.py`, `catalog/__init__.py`: honour it (local imports) — *why*: hidden from export, guide and validation.
3. `narrative.py` + package import — *why*: D16. Run `test_filterbar_gate.py`/`test_export_artifact.py` now: the
   artifact must not move (if it does, a gate point is missing).
4. `_conformance.py`: `STRIP_COMPONENTS` + dispatch — *why*: G5 cap drops.
5. Tests; mutation-check (remove the export skip → the closed-artifact test goes red).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# (TASK-6197) re-verify: grep -cF '_DASHBOARD_LAYER_PROPS: Final[tuple[str, ...]] = ("tone", "splitFields", "splitDomain")' _interactions.py == 1
# AFTER it
#: FEAT-985 D16/M10: components hidden as a whole (export, guide, validation) while their gate is closed.
GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}


def component_offered(name: str) -> bool:
    """True unless ``name`` is a gated parrot component whose gate is closed (read at call time, D16)."""
    feature = GATED_COMPONENTS.get(name)
    return feature is None or _gate_open(feature)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        if definition.catalog_id != catalog_id or definition.is_primitive:' export.py)
# REPLACE the condition line (verified: export.py:307) WITH
        if definition.catalog_id != catalog_id or definition.is_primitive:
            continue
        if catalog_id == DEFAULT_CATALOG_ID and not component_offered(definition.name):
            continue  # FEAT-985 M10: a gated component is absent while its gate is closed
# (the original `            continue` under the condition stays — do not duplicate it; FILL IN: keep exactly one)
# and add `component_offered,` to the local import block at export.py:284-289
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    lines = [f"{d.name}: {instructions_text(d)}" for d in defs if d.instructions]' __init__.py)
# BEFORE — insert above it (verified: __init__.py:375)
    from parrot.outputs.a2ui.catalog.parrot._interactions import component_offered  # local: import cycle

    defs = [d for d in defs if d.catalog_id != DEFAULT_CATALOG_ID or component_offered(d.name)]
```
```python
# occurrences: 1 (verified: grep -cF '        return (DEFAULT_CATALOG_ID, name) in _CATALOG' __init__.py)
# REPLACE (verified: __init__.py:437) WITH
        from parrot.outputs.a2ui.catalog.parrot._interactions import component_offered  # local: import cycle

        return (DEFAULT_CATALOG_ID, name) in _CATALOG and component_offered(name)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    mermaiddiagram,  # noqa: F401' parrot/__init__.py)
# AFTER — insert below `    mermaiddiagram,  # noqa: F401` (verified: parrot/__init__.py:22)
    narrative,  # noqa: F401
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` (CREATE) — schema
```python
"""A2UI ``Narrative`` catalog component (FEAT-985 D16; gated by ``dashboard-parity``).

Static report text (sections with an accent tone) or an agent-generated analysis that the renderer runs only when the
viewer presses Generate. Display-only: no events. The catalog names no agent, URL or credential — the renderer takes the
agent from the host's allow-listed ``explain`` capability.
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.models import Component

_STR = {"type": "string", "maxLength": 2000}
_TONES = ["primary", "positive", "negative"]

NARRATIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "eyebrow": {"type": "string"},
        "meta": {"type": "string"},
        "sections": {
            "type": "array",
            "maxItems": 24,
            "items": {
                "type": "object",
                "required": ["heading"],
                "additionalProperties": False,
                "properties": {
                    "heading": {"type": "string", "maxLength": 120},
                    "tone": {"enum": _TONES, "default": "primary", "description": "Accent bar colour role."},
                    "paragraphs": {"type": "array", "maxItems": 20, "items": _STR},
                    "bullets": {"type": "array", "maxItems": 20, "items": _STR},
                },
            },
        },
        "disclaimer": {"type": "string"},
        "agent": {
            "type": "object",
            "required": ["sections"],
            "additionalProperties": False,
            "properties": {
                # FILL IN: instructions (≤ 4,000), sections [{label ≤ 80, instruction ≤ 4,000}] 1-12, concurrency 1-4
                #   (default 3), retry 0-2 (1), retryDelayMs 0-10,000 (2,500), context ≤ 24,000, contextIntro ≤ 500,
                #   contextFrom [component id] ≤ 16, restrictions [str ≤ 300] ≤ 4, exportRecordsFrom (component id),
                #   exportFileName ≤ 120, generateLabel ≤ 40, periodLabel ≤ 80 — exactly spec D16, no other key
            },
            "description": "Generated analysis: runs only when the viewer presses Generate.",
        },
    },
}
```

### `narrative.py` (CREATE, continued) — instructions, caps check, component
```python
NARRATIVE_INSTRUCTIONS = (
    # FILL IN: ≤ ~600 chars: static `sections` [{heading, tone primary|positive|negative, paragraphs, bullets}] as plain
    #   text (no HTML/Markdown); or `agent` {sections [{label, instruction}], context/contextFrom, ...} generated only
    #   when the viewer presses Generate (never on open or filter change); no agent name/URL — bounded by D16
)


def _check_narrative(comp: dict[str, Any], findings: list[Any]) -> None:
    """D16 caps (gate open): truncate/drop per the Implementation Notes table, one finding each."""
    from parrot.outputs.a2ui.catalog import _conformance as _c  # local: _conformance imports the catalog package

    # FILL IN: the caps table via _c._finding(INVALID_PROP_VALUE, message, comp, path, "dropped"|"truncated")
    #   — skip bindings (_c._is_binding) — bounded by test_narrative_schema_caps


@register_component("Narrative")
class NarrativeComponent:
    """The ``Narrative`` catalog component (display-only; gated by ``dashboard-parity``)."""

    SCHEMA = NARRATIVE_SCHEMA
    INSTRUCTIONS = NARRATIVE_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower to a ``Column`` of plain ``Text`` nodes (see Implementation Notes, Lowering)."""
        props = component.model_extra or {}
        # FILL IN: the Lowering order; parrot_role per node (title/subtitle/eyebrow/meta/heading/paragraph/bullet/
        #   disclaimer/placeholder); return BasicNode(id=component.id, component="Column", children=...,
        #   metadata={"extensions": {"parrot_variant": "narrative"}})
        ...
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"}' _conformance.py)
# REPLACE (verified: _conformance.py:100) WITH
    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery", "Narrative"}
```
```python
# (TASK-6195) re-verify: grep -cF '    elif name == "KPICard":' _conformance.py == 1
# AFTER the KPICard branch body (`        _check_dashboard_props(comp, name, findings)`), add
    elif name == "Narrative":
        from parrot.outputs.a2ui.catalog.parrot.narrative import _check_narrative  # local: import cycle

        _check_narrative(comp, findings)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py` (CREATE)
```python
"""FEAT-985 D16 — Narrative: hidden while dashboard-parity is closed; schema caps when open."""

from __future__ import annotations

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import catalog_instructions, export, get_component
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ALL_OPEN = GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY}

# FILL IN — tests:
#   test_registered_but_hidden_while_closed: get_component("Narrative") works; with GATES_1_8_0 (and with map+report
#     open) "Narrative" not in export.export_catalog_definition()["components"], no "Narrative: " line in
#     catalog_instructions(), an envelope using it -> UNKNOWN_COMPONENT; export.render_artifact() == committed files
#   test_offered_when_open (ALL_OPEN): in the export, instructions line present, envelope validates
#   test_narrative_schema_caps (ALL_OPEN): 13 agent sections, 25 sections, oversize strings -> dropped/truncated, one
#     finding each; no agent name/url/endpoint key in NARRATIVE_SCHEMA["properties"]["agent"]["properties"]
#   test_lowering_is_plain_text: sections -> Text nodes in order; agent-only -> placeholder Text
```

### FILL IN checklist
- [ ] export skip (exactly one `continue` per condition)
- [ ] `agent` properties (exactly D16)
- [ ] `NARRATIVE_INSTRUCTIONS`, `_check_narrative`, `lower`
- [ ] the four tests

---

## Acceptance Criteria

- [ ] Closed: `Narrative` absent from the export, the instructions and the offered catalog; envelopes using it get
      `UNKNOWN_COMPONENT`; the artifact and lock are byte-identical.
- [ ] Open: schema exactly D16 (no agent name/URL/credential), cap drops one finding each, plain-text lowering.
- [ ] `test_filterbar_gate.py`, `test_export_artifact.py`, `test_guide.py`, `tests/outputs/a2ui/test_catalog.py` pass
      unchanged; `ruff check` clean on every touched source file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog.py -q`

---

## Test Specification

See the test file: hidden-while-closed (export, instructions, validation, artifact), offered-when-open, caps, lowering.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6197 is `done`; re-grep every anchor.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6198 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint; component-level gate (GATED_COMPONENTS/component_offered) hides Narrative from export, instructions and validation while closed; artifact byte-identical; mutation-checked export skip. Also fixed a zip(strict=True) ruff finding in _conformance_map.py (TASK-6197 code), unlisted file touched for lint only.
