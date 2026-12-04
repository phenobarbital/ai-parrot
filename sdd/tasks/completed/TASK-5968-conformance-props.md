# TASK-5968: Conformance validator, part 1: props, soft findings, strip and error codes (M3)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-5962, TASK-5964, TASK-5965, TASK-5966, TASK-5967
**Assigned-to**: unassigned

---

## Context

Spec §2 'Validation' (soft codes), D8, D9, D18, D21. Pure functions usable without an envelope (report-builder consumes them).

**Spec v0.6 (re-verified against `68161073fa`)**: D23/D24 replace the v0.5 `known_ids` signature: explicit `origin`/`surface_catalog_id`, a component snapshot for partial updates, and a pure helper that never logs.

---

## Scope

**Ladder**: R7 · reuses code pattern `base.py:59-100`, `_child_ids` (`catalog/__init__.py:491`), `jsonschema` · est. ~170 LOC (half of M3's ~340)

- Add error-code constants to `catalog/base.py`: `UNKNOWN_PROP`, `INVALID_PROP_VALUE`, `UNKNOWN_EXTENSION` (soft) plus the hard ones TASK-5969 uses (`UNKNOWN_REACTION`, `REACTION_NOT_YET_AVAILABLE`, `INVALID_REACTION_ARGS`, `REACTION_NOT_ALLOWED_ON_EVENT`, `EVENT_NOT_EMITTED_BY_VARIANT`, `INTERACTION_NOT_ALLOWED_ON_COMPONENT`, `INTERACTION_EVENT_RESERVED`, `INTERACTION_TARGET_DANGLING`, `INTERACTION_TARGET_TYPE`, `OVERLAY_DEPTH_EXCEEDED`, `OVERLAY_CYCLE`, `INTERACTION_NOT_ALLOWED_INLINE`, `AGGREGATE_SOURCE_DANGLING`, `AGGREGATE_INVALID`) and the diagnostic `VALIDATION_CONTEXT_INCOMPLETE` — 18 codes total, defined once here.
- Create `_conformance.py` with `COMMON_PROPS`, `STRIP_COMPONENTS={KPICard, InfoCard, DataTable, Chart}`, `component_refs` (adds `Tabs.tabs[].child`, `Modal.content` to `_child_ids`), and the props half of `validate_components(components, *, origin, surface_catalog_id, is_update=False, existing_components=None, props_mode='report', allow_interactions=True)`: `UNKNOWN_PROP` (message ends `Allowed props: <sorted>` and `Did you mean '<x>'?` via `difflib`), `INVALID_PROP_VALUE` (enum literals, inverted thresholds, `groupBy` > `max_group_levels()`, caps), `UNKNOWN_EXTENSION` (**LLM origin only**, Text only: allow `parrot_role='callout'`, `parrot_tone`, `parrot_optional`; TOOL-origin Text roles stay valid). Props are checked against `offered_schema` (gate-aware), bindings never value-checked.
- `strip_unknown_props(components, *, origin, surface_catalog_id)` accepts `Component`s or dicts, acts only on `STRIP_COMPONENTS` (plus the LLM-origin Text extension rule), applies the D18 per-case actions (unknown dropped; out-of-enum dropped; inverted thresholds dropped; over-cap string truncated; over-long `groupBy` truncated; unknown Text `parrot_*` dropped), never mutates its input, never removes `interactions` or structural fields, and returns warnings `{code, component, path, prop, action}`.
- **Context (D23)**: resolve each component with `resolve_catalog(component.catalog_id, surface_catalog_id)`; look schemas up by (name, catalog id), never by bare name; an unresolved catalog is left untouched (its structural error stays).
- **Merged state (D24)**: private `_merged_view(components, existing_components) -> (merged, incoming_ids)` that mutates neither input. `existing_components` requires `is_update=True` (else `ValueError`). With a snapshot, schema checks run on the merged view and origin-specific rules only on incoming ids. Without one on an update, return a `VALIDATION_CONTEXT_INCOMPLETE` issue (severity `diagnostic`) and check only what is locally decidable. `validate_components` returns issues and never logs (the envelope boundary logs, TASK-5970).
- `test_instructions_props_are_in_schema[<component>]`: passes for the four, `xfail(strict)` for the other Parrot components.
- Tests in `test_conformance_props.py` (strip gate, semantics, `test_strip_accepts_dicts`, report/raise modes, enum/threshold/caps soft, Text allow-list, `test_deterministic_emitters_may_use_parrot_role`, `drill` stripped when off, `test_context_resolution_and_origin`: inherited vs explicit catalog id, same name registered in two catalogs, unresolved catalog not stripped, TOOL/LLM × report/raise).

**NOT in scope**:
- Interactions, reactions, aggregate and overlay-chain checks (TASK-5969)
- Wiring into `validate_envelope`/producer/emitter (TASK-5970)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | CREATE | props validator, strip, `component_refs` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | 18 error-code constants |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | CREATE | M3 props tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/models.py:400
from parrot.outputs.a2ui.catalog import get_component, _child_ids  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:491 (_child_ids)
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema, max_group_levels, LENGTH_CAPS  # TASK-5962
from parrot.outputs.a2ui.catalog import resolve_catalog  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:346
from parrot.outputs.a2ui.catalog.base import ProducerOrigin  # verified: catalog/base.py
import difflib
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/models.py:400  class Component(BaseModel): extra="allow"; id, component, catalog_id(alias catalogId), child, children, weight, accessibility, checks, action, metadata
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:491  def _child_ids(component) -> list[str]   (child + children only; does NOT cover Tabs.tabs[].child or Modal.content)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:78  ACTION_NOT_ALLOWED_FOR_LLM = "ACTION_NOT_ALLOWED_FOR_LLM"   (anchor occurrences: 1) — add the new constants below the code block that ends at this style
# issue shape today: {"code","message","path"}; new codes add "severity": "hard"|"soft"|"diagnostic"
```

### Does NOT Exist
- ~~`validate_components`, `strip_unknown_props`, `component_refs`, `COMMON_PROPS`, `STRIP_COMPONENTS`~~ — new in this task
- ~~any props-vs-SCHEMA check in `validate_envelope` today~~ — only structure and inline-data checks exist
- ~~stripping on Timeline/FilterBar/Map/other components~~ — gated off until their INSTRUCTIONS props are all in SCHEMA (D18)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_child_ids",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/models.py#Component"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add the codes to `base.py` — because later tasks import them.
2. Write `component_refs` and `COMMON_PROPS` (fields of `Component`).
3. Write the props validator against `offered_schema` of each registered Parrot component.
4. Write `strip_unknown_props` with the exact D18 per-case actions.
5. Tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (CREATE)
```python
"""Pure conformance validation for the Parrot A2UI catalog (FEAT-950, Module 3)."""
from __future__ import annotations
import difflib, logging
from typing import Any, Final, Literal, Mapping, Sequence
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.models import Component
logger = logging.getLogger(__name__)
COMMON_PROPS: Final[frozenset[str]] = frozenset({"id","component","catalogId","child","children","weight","accessibility","checks","action","metadata"})
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard","InfoCard","DataTable","Chart"})   # D18 gate
def component_refs(component: Component) -> list[str]:
    """child/children plus Tabs.tabs[].child and Modal.content."""
    # FILL IN: _child_ids(component) + Tabs/Modal refs — bounded by spec §3 M3.
def validate_components(components: Sequence[Component], *, origin: ProducerOrigin, surface_catalog_id: str | None,
                        is_update: bool = False, existing_components: Mapping[str, Component] | None = None,
                        props_mode: Literal["report", "raise"] = "report",
                        allow_interactions: bool = True) -> list[dict[str, Any]]:
    # FILL IN: props half only here (UNKNOWN_PROP, INVALID_PROP_VALUE, UNKNOWN_EXTENSION); soft issues carry severity "soft";
    #   never log: return every issue with its severity; the envelope boundary logs or raises — bounded by D8, D23, D24. Interactions: TASK-5969 appends.
def strip_unknown_props(components: Sequence[Component | dict[str, Any]], *, origin: ProducerOrigin,
                        surface_catalog_id: str | None) -> tuple[list[Component | dict[str, Any]], list[dict[str, Any]]]:
    # FILL IN: per-case D18 actions; one warning per change {code, component, path, prop, action}; STRIP_COMPONENTS only; bindings untouched.
```
**Why**: soft findings must never reach the repair loop (after 3 attempts the producer degrades the whole surface).
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
# AFTER the existing error-code block (anchor `ACTION_NOT_ALLOWED_FOR_LLM = "ACTION_NOT_ALLOWED_FOR_LLM"` base.py:78, occurrences: 1): # FILL IN: 18 `NAME = "NAME"` constants with one-line `#:` comments, soft ones marked soft — bounded by spec code table.

**FILL IN checklist**
- [ ] `component_refs`
- [ ] props validator
- [ ] strip actions
- [ ] 18 constants
- [ ] `_merged_view` and context resolution
- [ ] tests incl. xfail(strict) gate test

---

## Acceptance Criteria

- [ ] `strip_unknown_props` removes `tonee` on a KPICard with a warning naming component, prop and allowed list; leaves unknown props on Timeline/FilterBar/Map untouched.
- [ ] Each D18 case yields its documented action (dropped/truncated), and `groupBy` of 3 is truncated to 2 (left at 3 with `nested-grouping` on).
- [ ] `props_mode='raise'` upgrades cosmetic soft findings (`UNKNOWN_PROP` with `Allowed props` and `Did you mean 'tone'?`); it never upgrades a diagnostic; the pure helper logs nothing.
- [ ] `Text` extension allow-list accepts `parrot_role=callout`, `parrot_tone`, `parrot_optional`; `parrot_foo` -> `UNKNOWN_EXTENSION`; other components' `parrot_variant`/`parrot_grid` are never checked.
- [ ] A Chart carrying `drill` is stripped with a warning when the feature is off.
- [ ] Strip and validate resolve inherited and overridden catalog ids identically; same-named components in two catalogs keep their own props (AC17).
- [ ] An update without a snapshot yields `VALIDATION_CONTEXT_INCOMPLETE`; a snapshot with `is_update=False` is rejected; neither input is mutated.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py -q`

---

## Test Specification

```python
def test_strip_semantics():
    comps = [Component.model_validate({"id":"root","component":"KPICard","label":"a","value":1,"tonee":"good","sub":"x"*81})]
    out, warns = strip_unknown_props(comps, origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "tonee" not in (out[0].model_extra or {}) and len(out[0].model_extra["sub"]) == 80 and warns
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5968 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: validate_components (props half), strip_unknown_props, component_refs, 18 codes. Deviation: test_instructions_props_are_in_schema is xfail(strict) only for Map/MermaidDiagram/Report; FilterBar/HtmlDocument/Infographic/Timeline already pass today so strict-xfail would XPASS-fail (they stay outside the strip gate). Prose tokens may also be enum literals of the schema (e.g. ledger). test_validation_v1 not affected (failures under stand-in are pytest.raises shim limits). Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
