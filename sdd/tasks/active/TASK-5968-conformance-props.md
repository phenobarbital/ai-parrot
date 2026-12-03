# TASK-5968: Conformance validator, part 1: props, soft findings, strip and error codes (M3)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-5962, TASK-5964, TASK-5965, TASK-5966, TASK-5967
**Assigned-to**: unassigned

---

## Context

Spec §2 'Validation' (soft codes), D8, D9, D18, D21. Pure functions usable without an envelope (report-builder consumes them).

---

## Scope

**Ladder**: R7 · reuses code pattern `base.py:59-100`, `_child_ids` (`catalog/__init__.py:491`), `jsonschema` · est. ~170 LOC (half of M3's ~340)

- Add error-code constants to `catalog/base.py`: `UNKNOWN_PROP`, `INVALID_PROP_VALUE`, `UNKNOWN_EXTENSION` (soft) plus the hard ones TASK-5969 uses (`UNKNOWN_REACTION`, `REACTION_NOT_YET_AVAILABLE`, `INVALID_REACTION_ARGS`, `REACTION_NOT_ALLOWED_ON_EVENT`, `EVENT_NOT_EMITTED_BY_VARIANT`, `INTERACTION_NOT_ALLOWED_ON_COMPONENT`, `INTERACTION_EVENT_RESERVED`, `INTERACTION_TARGET_DANGLING`, `INTERACTION_TARGET_TYPE`, `OVERLAY_DEPTH_EXCEEDED`, `OVERLAY_CYCLE`, `INTERACTION_NOT_ALLOWED_INLINE`, `AGGREGATE_SOURCE_DANGLING`, `AGGREGATE_INVALID`) — 17 codes total, defined once here.
- Create `_conformance.py` with `COMMON_PROPS`, `STRIP_COMPONENTS={KPICard, InfoCard, DataTable, Chart}`, `component_refs` (adds `Tabs.tabs[].child`, `Modal.content` to `_child_ids`), and the props half of `validate_components(components, *, known_ids=None, props_mode='report', allow_interactions=True)`: `UNKNOWN_PROP` (message ends `Allowed props: <sorted>` and `Did you mean '<x>'?` via `difflib`), `INVALID_PROP_VALUE` (enum literals, inverted thresholds, `groupBy` > `max_group_levels()`, caps), `UNKNOWN_EXTENSION` (Text only: allow `parrot_role='callout'`, `parrot_tone`, `parrot_optional`). Props are checked against `offered_schema` (gate-aware), bindings never value-checked.
- `strip_unknown_props(components)` accepts `Component`s or dicts, acts only on `STRIP_COMPONENTS`, applies the D18 per-case actions (unknown dropped; out-of-enum dropped; inverted thresholds dropped; over-cap string truncated; over-long `groupBy` truncated; unknown Text `parrot_*` dropped) and returns warnings `{code, component, path, prop, action}`.
- `test_instructions_props_are_in_schema[<component>]`: passes for the four, `xfail(strict)` for the other Parrot components.
- Tests in `test_conformance_props.py` (strip gate, semantics, dicts, report/raise modes, enum/threshold/caps soft, Text allow-list, deterministic emitters may use `parrot_role`, `drill` stripped when off).

**NOT in scope**:
- Interactions, reactions, aggregate and overlay-chain checks (TASK-5969)
- Wiring into `validate_envelope`/producer/emitter (TASK-5970)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | CREATE | props validator, strip, `component_refs` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | 17 error-code constants |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | CREATE | M3 props tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/models.py:400
from parrot.outputs.a2ui.catalog import get_component, _child_ids  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:491 (_child_ids)
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema, max_group_levels, LENGTH_CAPS  # TASK-5962
import difflib
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/models.py:400  class Component(BaseModel): extra="allow"; id, component, catalog_id(alias catalogId), child, children, weight, accessibility, checks, action, metadata
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:491  def _child_ids(component) -> list[str]   (child + children only; does NOT cover Tabs.tabs[].child or Modal.content)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:78  ACTION_NOT_ALLOWED_FOR_LLM = "ACTION_NOT_ALLOWED_FOR_LLM"   (anchor occurrences: 1) — add the new constants below the code block that ends at this style
# issue shape today: {"code","message","path"}; new codes add "severity": "hard"|"soft"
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
from typing import Any, Final, Literal, Sequence
from parrot.outputs.a2ui.models import Component
logger = logging.getLogger(__name__)
COMMON_PROPS: Final[frozenset[str]] = frozenset({"id","component","catalogId","child","children","weight","accessibility","checks","action","metadata"})
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard","InfoCard","DataTable","Chart"})   # D18 gate
def component_refs(component: Component) -> list[str]:
    """child/children plus Tabs.tabs[].child and Modal.content."""
    # FILL IN: _child_ids(component) + Tabs/Modal refs — bounded by spec §3 M3.
def validate_components(components, *, known_ids=None, props_mode: Literal["report","raise"]="report", allow_interactions=True) -> list[dict[str, Any]]:
    # FILL IN: props half only here (UNKNOWN_PROP, INVALID_PROP_VALUE, UNKNOWN_EXTENSION); soft issues carry severity "soft";
    #   report mode logs them and returns them flagged, raise mode lets the caller raise — bounded by D8, AC4. Interactions: TASK-5969 appends.
def strip_unknown_props(components: Sequence[Component | dict[str, Any]]):
    # FILL IN: per-case D18 actions; one warning per change {code, component, path, prop, action}; STRIP_COMPONENTS only; bindings untouched.
```
**Why**: soft findings must never reach the repair loop (after 3 attempts the producer degrades the whole surface).
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
# AFTER the existing error-code block (anchor `ACTION_NOT_ALLOWED_FOR_LLM = "ACTION_NOT_ALLOWED_FOR_LLM"` base.py:78, occurrences: 1): # FILL IN: 17 `NAME = "NAME"` constants with one-line `#:` comments, soft ones marked soft — bounded by spec code table.

**FILL IN checklist**
- [ ] `component_refs`
- [ ] props validator
- [ ] strip actions
- [ ] 17 constants
- [ ] tests incl. xfail(strict) gate test

---

## Acceptance Criteria

- [ ] `strip_unknown_props` removes `tonee` on a KPICard with a warning naming component, prop and allowed list; leaves unknown props on Timeline/FilterBar/Map untouched.
- [ ] Each D18 case yields its documented action (dropped/truncated), and `groupBy` of 3 is truncated to 2 (left at 3 with `nested-grouping` on).
- [ ] `props_mode='raise'` raises `UNKNOWN_PROP` with `Allowed props` and `Did you mean 'tone'?`; report mode logs and passes.
- [ ] `Text` extension allow-list accepts `parrot_role=callout`, `parrot_tone`, `parrot_optional`; `parrot_foo` -> `UNKNOWN_EXTENSION`; other components' `parrot_variant`/`parrot_grid` are never checked.
- [ ] A Chart carrying `drill` is stripped with a warning when the feature is off.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py -q`

---

## Test Specification

```python
def test_strip_semantics():
    comps = [Component.model_validate({"id":"root","component":"KPICard","label":"a","value":1,"tonee":"good","sub":"x"*81})]
    out, warns = strip_unknown_props(comps)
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

*(Agent fills this in when done)*

**Completed by**: 
**Date**: 
**Notes**: 

**Deviations from spec**: none
