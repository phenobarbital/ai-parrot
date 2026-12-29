# TASK-6161: `PhotoGallery` catalog component — schema, INSTRUCTIONS, lowering, registration, strip gate

**Feature**: FEAT-981 — A2UI catalog `PhotoGallery` component (grid, lazy loading, zoomable lightbox)
**Spec**: `sdd/specs/a2ui-photo-gallery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2.1 (contract), §2.2 (lowering), §2.3 (INSTRUCTIONS), modules M1 + the registration/conformance half of M2 + M4 tests.
Adds a new parrot-namespace component bound to dataset rows so an agent can emit a photo gallery the way it emits a
`DataTable` (G1, G2, G3 declared as props, G4 Basic-Catalog lowering). Decisions D1-D8: new component (never props on basic
`Image`), row binding, explicit `urlField`, lazy modes are renderer hints, markdown sanitised by the renderer, absolute urls only
in v1 (documented, not validated), no feature gate, generic detail pane.

This task works on the **working catalog source only**. It does NOT bump `PARROT_CATALOG_VERSION`, regenerate
`parrot_catalog.json` or `version.lock` (that is TASK-6164, blocked-external). Consequence: after this task
`test_export_artifact.py::test_committed_artifact_is_fresh` goes RED on the feature branch — expected (spec D10), TASK-6164
fixes it. Do not touch `test_export_artifact.py`.

---

## Scope

- Create `CAT/parrot/photogallery.py` with `PHOTOGALLERY_SCHEMA`, `PHOTOGALLERY_INSTRUCTIONS` and
  `@register_component("PhotoGallery") class PhotoGalleryComponent` (`SCHEMA`, `INSTRUCTIONS`, `lower`).
- Register it by importing the module in `CAT/parrot/__init__.py` (alphabetical: after `mermaiddiagram`, before `report`).
- Add `"PhotoGallery"` to `STRIP_COMPONENTS` in `CAT/_conformance.py` so unknown props are stripped/reported (AC2), and update
  the pin in `test_conformance_props.py::test_strip_gate_leaves_other_components`.
- Extend `T/test_catalog_model.py` (`test_generated_and_cached` parametrize + one `_fidelity_cases` entry).
- Write `T/catalog/test_photogallery.py` (spec §7).

**NOT in scope**: guide line / guide example (TASK-6162), wiki (TASK-6163), version bump / export / lock (TASK-6164), any
change to basic `Image`, `INLINE_COMPONENTS`, `_interactions.ENABLED_FEATURES` or any gate table, url resolution/proxy.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/photogallery.py` | CREATE | Component: schema, INSTRUCTIONS, `lower` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | Import `photogallery` (registration side effect) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `STRIP_COMPONENTS` gains `"PhotoGallery"` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py` | CREATE | Schema, lowering, conformance tests |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | MODIFY | Update the `STRIP_COMPONENTS` pin |
| `packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py` | MODIFY | Parametrize + fidelity case |

`CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`; `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `origin/dev` `0d736659c6` (catalog files identical to `7dad7a63d1`).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_component            # verified: CAT/parrot/timeline.py:12
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree      # verified: CAT/parrot/timeline.py:13
from parrot.outputs.a2ui.models import Component                       # verified: CAT/parrot/timeline.py:14
# tests
from parrot.outputs.a2ui.catalog import get_component                  # verified: T/test_catalog_model.py:12
from parrot.outputs.a2ui.catalog._conformance import STRIP_COMPONENTS, strip_unknown_props, validate_components  # verified: T/catalog/test_conformance_props.py:16-22
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: T/catalog/test_conformance_props.py:23
```

### Existing Signatures to Use
```python
# CAT/parrot/timeline.py:43-50 — the pattern to copy
@register_component("Timeline")
class TimelineComponent:
    SCHEMA = TIMELINE_SCHEMA
    INSTRUCTIONS = TIMELINE_INSTRUCTIONS
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree: ...
    # props are read with: props = component.model_extra or {}
    # role tags: BasicNode(component="Text", text=..., metadata={"extensions": {"parrot_role": "title"}})

# CAT/parrot/_derive.py:37-38 — wording of the binding descriptor (copy it; do NOT call derive_schema:
# there is no StructuredXConfig model for a gallery)
"data": "Data-model binding ({'path': '/pointer'}) to the row set."

# CAT/_conformance.py:96
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"})

# T/catalog/test_conformance_props.py:61
    assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"}
# T/catalog/test_conformance_props.py:301-305 — test_instructions_props_are_in_schema: EVERY backticked identifier in a
# non-_NOT_IN_STEP component's INSTRUCTIONS must be a schema property/name. PhotoGallery is not in _NOT_IN_STEP.
# T/catalog/test_conformance_props.py:309-311 — test_gated_components_are_in_step: STRIP_COMPONENTS <= registered parrot names.

# The lowering receives the RAW envelope dataModel: CAT/../adapters/structured.py:152
#   tree = entry.component_cls().lower(comp, envelope.data_model)
```

### Does NOT Exist
- ~~`CAT/parrot/photogallery.py`, `Gallery`, `Lightbox` components~~ — none exist yet.
- ~~`zoom` / `lightbox` / `lazy` / `data` props on basic `Image`~~ (`CAT/basic/media.py:101`) — and none may be added (D1).
- ~~a shared JSON-pointer resolver for `lower()`~~ — lowerings do not resolve bindings today (DataTable uses a `ChildTemplate`,
  Map passes the binding through). Write a private `_rows_at(data_model, binding)` in `photogallery.py` (RFC 6901, `~1`/`~0`).
  Do NOT import `jsonpointer` (core dependency hygiene, `a2ui/baking.py:12-18`).
- ~~`derive_schema` for this component~~ — no config model exists; the schema is hand-written.
- ~~`PhotoGallery` in `INLINE_COMPONENTS`~~ (`a2ui/inline/prompt.py:29`) — stays `{"KPICard","InfoCard","Timeline","Graph"}`.
- ~~a `photoClick` event / any `interactions` on PhotoGallery~~ — display-only, no gate (D7).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/photogallery.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/timeline.py#TimelineComponent",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#STRIP_COMPONENTS"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `lower` ≤ 60 lines, CC ≤ 10 (ARCHITECTURE R4): split into `_rows_at`, `_photo_node` helpers.
- Rows whose `urlField` value is not a non-empty `str` are skipped, never emitted as `Image(url="")` (AC3).
- Input order is preserved; `groupField` adds a `Text` header (`parrot_role: "group"`) each time the value changes (never
  re-sorted — Timeline rule).
- `pageSize` truncation counts rendered photos (after skipping), default 24.
- `concurrency` is accepted with `lazy: "viewport"` but meaningless there — the schema cannot express "ignored", so document it
  in the description; no conditional schema.
- Parallel features tonight (FEAT-980/982/983/984) also edit `CAT/parrot/__init__.py`, `_conformance.py` and
  `test_conformance_props.py`: keep each change minimal and localized (one import line, one set member, one pin line). Merge
  conflicts are resolved by the maintainers tomorrow.

### References in Codebase
- `CAT/parrot/timeline.py` — module/registration pattern.
- `CAT/parrot/map.py:88-128` — reading props, title node, `Card`/`Column` output.

---

## Implementation Blueprint

### Steps (in order)
1. Create `photogallery.py` from the block below — *why*: the contract in spec §2.1 is fixed; only the lowering body is yours.
2. Add the import in `CAT/parrot/__init__.py` — *why*: registration is an import side effect.
3. Add `"PhotoGallery"` to `STRIP_COMPONENTS` and update the pin test — *why*: AC2 (unknown props stripped / reported); the
   default strip gate only covers listed components.
4. Write `test_photogallery.py`, extend `test_catalog_model.py` — *why*: AC1-AC4 + G6 fidelity.
5. Run the validation commands; do the mutation check (remove the url-skip branch → AC3 test RED; restore by re-editing, never
   `git checkout`).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/photogallery.py` (CREATE)
```python
"""A2UI ``PhotoGallery`` catalog component (FEAT-981).

A captioned photo grid bound to dataset rows (``data``), with lazy-loading hints and a lightbox
contract rendered by navigator-svelte (FEAT-1092). Display-only, ungated (spec D7). The Basic
Catalog lowering is a ``Column`` of ``Image`` + caption groups, in input order (Timeline rule).
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.models import Component

_DEFAULT_PAGE_SIZE = 24

PHOTOGALLERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "data": {"description": "Data-model binding ({'path': '/pointer'}) to the row set."},
        "urlField": {"type": "string", "description": "Column holding the absolute http(s) image url (v1)."},
        "captionField": {"type": "string"},
        "subtitleField": {"type": "string"},
        "groupField": {"type": "string", "description": "Section headers, input order kept."},
        "detailFields": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["field"],
                "additionalProperties": False,
                "properties": {"field": {"type": "string"}, "label": {"type": "string"}, "format": {"type": "string"}},
            },
        },
        "analysisField": {"type": "string", "description": "Markdown shown in the lightbox pane (sanitised by the renderer)."},
        "pageSize": {"type": "integer", "minimum": 1, "default": _DEFAULT_PAGE_SIZE},
        "lazy": {"type": "string", "enum": ["viewport", "sequential"], "default": "viewport"},
        "concurrency": {"type": "integer", "minimum": 1, "maximum": 6, "default": 2,
                        "description": "Images in flight with lazy 'sequential'; ignored for 'viewport'."},
        "thumbAspect": {"type": "string", "enum": ["1:1", "4:3", "3:4", "16:9"], "default": "4:3"},
        "lightbox": {"type": "boolean", "default": True},
        "zoom": {"type": "boolean", "default": True},
    },
    "required": ["data", "urlField"],
}

# FILL IN: final wording — bounded by spec §2.3; every backticked identifier MUST be a schema name
# (test_instructions_props_are_in_schema); state "absolute http(s) urls" (D6).
PHOTOGALLERY_INSTRUCTIONS = (
    "Use PhotoGallery to show photos from a dataset: bind `data` to the rows and name the url column "
    "(absolute http(s) urls) in `urlField`. ..."
)


def _rows_at(data_model: dict[str, Any], binding: Any) -> list[dict[str, Any]] | None:
    """Resolve ``{"path": "/a/b"}`` (RFC 6901) against the raw data model; ``None`` when unresolvable."""
    # FILL IN: walk the pointer (unescape ~1 then ~0); accept a list, or a dict carrying a "rows" list
    # (same two shapes svelte reads); anything else -> None. Bounded by AC3 / spec §2.2.
    raise NotImplementedError


@register_component("PhotoGallery")
class PhotoGalleryComponent:
    """The ``PhotoGallery`` catalog component (display-only, ungated)."""

    SCHEMA = PHOTOGALLERY_SCHEMA
    INSTRUCTIONS = PHOTOGALLERY_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower to ``Column`` → title ``Text`` → per photo ``Column(Image, caption Text)``, input order."""
        props = component.model_extra or {}
        children: list[BasicNode] = []
        title = props.get("title")
        if title is not None:
            children.append(BasicNode(component="Text", text=title, metadata={"extensions": {"parrot_role": "title"}}))
        rows = _rows_at(data_model, props.get("data"))
        # FILL IN: rows is None -> append Text(parrot_role "empty"); else iterate in order, skip rows whose
        # props["urlField"] value is not a non-empty str, emit group headers on groupField change, stop at pageSize.
        # Each photo: Column([Image(url=..., description=caption, fit="cover", variant="mediumFeature"), caption Text])
        # tagged parrot_role "photo". Bounded by AC3, spec §2.2.
        return BasicNode(
            id=component.id,
            component="Column",
            children=children,
            metadata={"extensions": {"parrot_variant": "photo-gallery"}},
        )
```
**Why this shape**: the schema is the spec §2.1 contract verbatim (required `data` + `urlField`, enums, 1..6 bound); it is
hand-written because no config model exists. `lower` mirrors Timeline/Map so `to_components` flattens it unchanged.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    mermaiddiagram,  # noqa: F401' CAT/parrot/__init__.py)
# AFTER — insert below `    mermaiddiagram,  # noqa: F401` (verified: CAT/parrot/__init__.py:22)
    photogallery,  # noqa: F401
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'STRIP_COMPONENTS: Final\[frozenset\[str\]\] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"})' CAT/_conformance.py)
# REPLACE line CAT/_conformance.py:96 with
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset(
    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"}
)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"}' ...)
# REPLACE line 61 with
    assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"}
```

### `packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '@pytest.mark.parametrize("name", \["KPICard", "InfoCard", "Timeline"\])' T/test_catalog_model.py)
# REPLACE line 111 with
    @pytest.mark.parametrize("name", ["KPICard", "InfoCard", "Timeline", "PhotoGallery"])
# occurrences: 1 — AFTER the `("Timeline", {"title": "T", ...}),` fidelity case (T/test_catalog_model.py:130) add
        ("PhotoGallery", {"data": {"path": "/photos"}, "urlField": "photo_url", "lazy": "sequential", "concurrency": 2}),
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py` (CREATE)
```python
"""FEAT-981: PhotoGallery schema, lowering and conformance."""

from __future__ import annotations

import jsonschema
import pytest

from parrot.outputs.a2ui.catalog import get_component
from parrot.outputs.a2ui.catalog._conformance import validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

SCHEMA = get_component("PhotoGallery").definition.schema_


def _lower(props: dict, data_model: dict):
    comp = Component.model_validate({"id": "g", "component": "PhotoGallery", **props})
    return get_component("PhotoGallery").component_cls().lower(comp, data_model)  # FILL IN: verify accessor name


def test_required_fields():  # AC1
    assert set(SCHEMA["required"]) == {"data", "urlField"}


# FILL IN (bounded by spec §7 / AC1-AC4): lowering order; rows without url skipped (mutation target);
# unresolvable binding -> title + parrot_role "empty"; pageSize truncation; groupField headers in input order;
# lazy enum rejects "eager"; concurrency 0 and 7 rejected by jsonschema; unknown prop -> UNKNOWN_PROP soft finding (AC2);
# requires_actions is False.
```

### FILL IN checklist
- [ ] `PHOTOGALLERY_INSTRUCTIONS` final text — spec §2.3 + D6; backticked tokens ⊆ schema names.
- [ ] `_rows_at` — RFC 6901 walk; list or `{"rows": [...]}`; else `None`.
- [ ] `lower` body — skip / group / truncate / empty; ≤ 60 lines with helpers.
- [ ] `_lower` test helper — confirm how a registered entry exposes its class (`get_component(...)` entry attribute; see
      `adapters/structured.py:152` `entry.component_cls()`).
- [ ] Test bodies listed above + mutation check.

---

## Acceptance Criteria

- [ ] AC1: `PhotoGallery` registered; schema per spec §2.1; `data` + `urlField` required.
- [ ] AC2: unknown props on `PhotoGallery` produce `UNKNOWN_PROP` (soft) and are stripped.
- [ ] AC3: `lower` emits title + one Image/caption group per row up to `pageSize`, input order, url-less rows skipped.
- [ ] AC4: `lazy` ∈ {viewport, sequential}; `concurrency` ∈ [1, 6].
- [ ] `INLINE_COMPONENTS` unchanged; `PARROT_CATALOG_VERSION`, artifact and lock untouched.
- [ ] `ruff check` clean on the changed files; mutation check recorded in the Completion Note.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

(`test_export_artifact.py::test_committed_artifact_is_fresh` is expected RED until TASK-6164 — do not "fix" it here.)

---

## Test Specification

See the `test_photogallery.py` block above; spec §7.

---

## Agent Instructions

Standard SDD flow (template): feature worktree via `parrot sdd worktree ensure --slug a2ui-photo-gallery --feature-id FEAT-981`,
verify the contract, implement from the blueprint, run the validation commands, commit only the listed files, close with
`parrot sdd task close TASK-6161 a2ui-photo-gallery verified`.

---

## Completion Note

Implemented per blueprint (sequential fallback; no coder server). Files exactly as listed.
Validation: test_photogallery (8), test_catalog_model, test_conformance_props all green (70 passed, 3 xfailed).
Mutation check: replacing the url-skip condition with `if False:` -> 3 tests RED; restored -> green.
Expected red (not fixed, per D10): test_export_artifact.py::test_committed_artifact_is_fresh until TASK-6164.
No golden/snapshot baseline changed. Empty-state text is "No photos" (parrot_role "empty"); a missing `urlField` also lowers to empty.
Pre-existing ruff findings in _conformance.py:1069 / guide_examples.py:339 are untouched.
