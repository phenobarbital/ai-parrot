# TASK-5962: Interaction vocabulary, phase functions and the seven reaction functions (M1)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §2 'Interaction vocabulary' and Module 1 (D2, D4, D5, D6, D7, D11, D16, D17, D21). It is the single owner of the phase gate (starts closed, R3-4), the event/reaction matrix and the seven reaction `FunctionDefinition`s. Everything later reads the gate through functions, never through snapshots.

**Spec v0.6 (re-verified against `68161073fa`)**: phase changes in tests must not leave stale generated models behind (spec Module 2).

---

## Scope

**Ladder**: R7 · reuses `register_function` (`catalog/__init__.py:268`), `FunctionDefinition` (`base.py:274`) · est. ~260 LOC

- Create `_interactions.py` with: `DEFINED_REACTIONS`, `FEATURE_REACTIONS`, `ENABLED_FEATURES = frozenset()` (gate **closed**), `shipped_reactions()`, `max_group_levels()`, `MAX_OVERLAY_DEPTH=4`, `MAX_ACTIONS_PER_EVENT=3`, `POINT_CLICK_CHART_TYPES`, `EVENT_REACTIONS`, `TONE_THRESHOLDS_SCHEMA` (D11), the D21 length-cap constants, `interactions_schema(component, *, enabled_only=True)`, `offered_schema(component, schema)`, `reaction_args_schema(name)`.
- Register **all seven** reactions with `register_function(FunctionDefinition(catalog_id=DEFAULT_CATALOG_ID, allowed_callers="rendererOnly", requires_user_activation=True, return_type="void", args_schema=...))` at import. Argument schemas and sentences are the spec's reaction table (`setFilter` replace=single-select, `excludeSelf` default true, `clear.scope` enum `filters|all`, `openOverlay.contentId` literal only, ...).
- `offered_schema` returns a deep copy: removes deferred props (`KPICard.aggregate` unless `cross-filter`), replaces `interactions` with `interactions_schema(component)` (phase events only; absent when `None`), sets `DataTable.groupBy.maxItems = max_group_levels()`; never mutates its input.
- Import the module from `catalog/parrot/__init__.py` so registration happens with the other components.
- Tests in `test_interactions.py`: registration, args schema per reaction, single-select wording, event/reaction matrix, tone-thresholds single definition, phase functions flip, gate starts closed.

**NOT in scope**:
- Exporting functions into the catalog document and `function_document` (TASK-5963).
- Adding props to component `SCHEMA`s (TASK-5964..5967).
- Validation of envelopes (TASK-5968, 5969).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | CREATE | Vocabulary, phase functions, reaction registration, `interactions_schema`, `offered_schema` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | Import `_interactions` so the seven functions register |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | CREATE | M1 unit tests (see Test Specification) |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | add the shared `phase1` and `enable_all_features` fixtures |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_function, register_component, list_functions  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:268 (register_function), list_functions
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53,274
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:268
def register_function(definition: FunctionDefinition) -> None: ...
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py (list_functions) -> list[FunctionDefinition]  (name-sorted)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:274
class FunctionDefinition(BaseModel):
    name: str; catalog_id: str; args_schema: dict; return_type: str = "any"
    allowed_callers: Literal["rendererOnly","agentOnly","rendererOrAgent"] = "rendererOnly"
    requires_user_activation: bool = False
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py:24 (anchor)  `    timeline,  # noqa: F401`   (occurrences: 1)
```

### Does NOT Exist
- ~~`setFilter` / `select` / `openOverlay` / `drillInto` / `selectTab` / `back` / `clear` definitions~~ — none registered today (`grep -rn "setFilter\|openOverlay" packages/ai-parrot/src` is empty)
- ~~`ENABLED_FEATURES` / `shipped_reactions` / `max_group_levels` anywhere~~ — new; must be functions or plain variables read at call time, never `Final` snapshots, never an import-time mutation of a `SCHEMA` (D16)
- ~~a reaction going through `FunctionEvaluator`~~ — reactions are renderer-executed, side-effecting; do not add them to the evaluator (D4)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#register_function",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#FunctionDefinition"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Write the constants and the three phase functions first — because every later module imports them and tests rebind `ENABLED_FEATURES` with `monkeypatch.setattr(_interactions, "ENABLED_FEATURES", ...)`; functions must read the module global at call time.
2. Write the schema constants (`TONE_THRESHOLDS_SCHEMA`, per-reaction arg schemas) — the argument descriptions ARE agent-facing text: write them as instructions.
3. Register the seven `FunctionDefinition`s in a loop at import time.
4. Write `interactions_schema` (full vs enabled-only) and `offered_schema`.
5. Add the import line to `catalog/parrot/__init__.py`, then the tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (CREATE)
```python
"""Interaction vocabulary for the Parrot A2UI catalog (FEAT-950, Module 1)."""
from __future__ import annotations
import copy
from typing import Any, Final
from parrot.outputs.a2ui.catalog import register_function
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition

DEFINED_REACTIONS: Final[tuple[str, ...]] = ("setFilter","select","openOverlay","drillInto","selectTab","back","clear")
FEATURE_REACTIONS: Final[dict[str, frozenset[str]]] = {
    "cross-filter": frozenset({"setFilter","clear"}), "selection": frozenset({"select"}), "tabs": frozenset({"selectTab"}),
    "overlays": frozenset({"openOverlay","back"}), "drill": frozenset({"drillInto","back"}),
}
ENABLED_FEATURES: frozenset[str] = frozenset()   # gate starts CLOSED (R3-4); Module 8 (TASK-5979) opens it

def shipped_reactions() -> frozenset[str]:
    """Reactions of the enabled features, read from ``ENABLED_FEATURES`` at call time."""
    # FILL IN: union of FEATURE_REACTIONS[f] for f in the module-level ENABLED_FEATURES — bounded by D16 (no caching).
def max_group_levels() -> int:
    """4 when ``nested-grouping`` is enabled, else 2."""
    # FILL IN: one-line conditional on ENABLED_FEATURES — bounded by D16.
```
**Why**: constants-as-functions let one test flip the gate and see schema, guide, validator and artifact change together.

### Block 2 — same file: schemas
```python
TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {"type":"object","additionalProperties":False,
  "properties":{"goodAt":{"type":"number"},"warnAt":{"type":"number"},"direction":{"enum":["higher","lower"]}},
  "required":["goodAt","warnAt","direction"]}
LENGTH_CAPS: Final[dict[str, int]] = {"KPICard.sub":80,"KPICard.tag":24,"InfoCard.eyebrow":48,"InfoCard.asOfLabel":32,
  "Chart.centerText.caption":32,"Chart.centerText.value":16}   # D21
POINT_CLICK_CHART_TYPES: Final[frozenset[str]] = frozenset({"bar","horizontalBar","line","area","pie","donut","scatter"})
# FILL IN: EVENT_REACTIONS {component: {event: frozenset(reactions)}} and EVENT_FEATURE {(component,event): feature} from the spec's events table —
#   phase-1 events Chart.pointClick/blankClick, DataTable.rowClick, KPICard.kpiClick are "cross-filter"; cellClick, Map.* are "overlays".
# FILL IN: _ARGS {reaction: json-schema} from the spec reaction table (setFilter: column, values(>=1), mode enum default replace,
#   excludeSelf default true, targets; clear: scope enum ["filters","all"] default "all", column; openOverlay.contentId literal string, ...)
#   — bounded by D4/D6/D17; descriptions state replace-clears-on-equal and toggle-is-multi-select.
```
### Block 3 — same file: registration and helpers
```python
for _name in DEFINED_REACTIONS:
    register_function(FunctionDefinition(name=_name, catalog_id=DEFAULT_CATALOG_ID, args_schema=_ARGS[_name],
        return_type="void", allowed_callers="rendererOnly", requires_user_activation=True))

def reaction_args_schema(name: str) -> dict[str, Any]: ...
def interactions_schema(component: str, *, enabled_only: bool = True) -> dict[str, Any] | None:
    """Schema of ``interactions`` (events of ``component``); enabled-only drops events whose feature is closed; None if no event remains."""
    # FILL IN: object, additionalProperties False, each event -> Action or array(1..MAX_ACTIONS_PER_EVENT) of Actions — bounded by D5.
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(schema)
    # FILL IN: drop KPICard.aggregate unless "cross-filter"; swap/remove `interactions` via interactions_schema(component);
    #   DataTable groupBy.maxItems = max_group_levels() — bounded by D16, D22; never mutate `schema`.
    return out
```
### File `packages/ai-parrot/tests/outputs/a2ui/conftest.py` (MODIFY)
# AFTER the existing `v1_schemas` fixture (conftest.py, anchor `def v1_schemas() -> dict:` occurrences: 1) append:
```python
@pytest.fixture
def phase1(monkeypatch):
    """Open the phase-1 gate for one test (the real gate stays closed until TASK-5979)."""
    from parrot.outputs.a2ui.catalog.parrot import _interactions
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
@pytest.fixture
def enable_all_features(monkeypatch):
    # FILL IN: clear_model_cache() before and after (generated models depend on the phase); rebind ENABLED_FEATURES to every key of FEATURE_REACTIONS plus "nested-grouping" and add a test-only `drill`
    #   property to CHART_SCHEMA["properties"] via monkeypatch.setitem — bounded by spec Test Data/Fixtures.
    ...
```
**Why**: shared by every task's tests, hence this task is exclusive.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` (MODIFY)
`# occurrences: 1 (verified: grep -c '    timeline,  # noqa: F401' packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py)` — add `_interactions,  # noqa: F401` into the import tuple, below `timeline`. **Why**: registration at package import.

**FILL IN checklist**
- [ ] `shipped_reactions`, `max_group_levels` bodies
- [ ] `EVENT_REACTIONS`, `EVENT_FEATURE`
- [ ] the seven `_ARGS` schemas
- [ ] `interactions_schema`, `offered_schema`, `reaction_args_schema`

---

## Acceptance Criteria

- [ ] `list_functions()` contains the seven reactions under `DEFAULT_CATALOG_ID`; each is `rendererOnly`, `requires_user_activation=True`, `void`.
- [ ] `ENABLED_FEATURES == frozenset()` on a fresh import; `shipped_reactions() == frozenset()`; `offered_schema` of every component has no `interactions` and no `aggregate`.
- [ ] Under `ENABLED_FEATURES={"cross-filter"}`: `shipped_reactions() == {"setFilter","clear"}`, `max_group_levels()==2`; with `nested-grouping` added it is 4.
- [ ] `excludeSelf` defaults true; `clear.scope` enum is exactly `filters|all`; `openOverlay.contentId` rejects a binding; `setFilter` description states replace-clears-on-equal and toggle-is-multi-select.
- [ ] `TONE_THRESHOLDS_SCHEMA` is the single definition (asserted equal to `ToneThresholds.model_json_schema()` once TASK-5967 adds the model — this task asserts its own shape).
- [ ] `phase1` and `enable_all_features` call `clear_model_cache()` on setup and teardown, so off/on/off in one process restores schemas and models.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
import pytest
from parrot.outputs.a2ui.catalog import list_functions
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

# `phase1` / `enable_all_features` live in tests/outputs/a2ui/conftest.py (this task adds them):
#   phase1: monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
#   enable_all_features: every feature in FEATURE_REACTIONS + "nested-grouping", plus a test-only Chart `drill` property (monkeypatch.setitem)

def test_all_seven_registered():
    names = {d.name for d in list_functions() if d.catalog_id == DEFAULT_CATALOG_ID}
    assert set(ix.DEFINED_REACTIONS) <= names

def test_gate_starts_closed():
    assert ix.ENABLED_FEATURES == frozenset() and ix.shipped_reactions() == frozenset()

def test_phase_functions_flip(phase1, monkeypatch):
    assert ix.shipped_reactions() == {"setFilter", "clear"} and ix.max_group_levels() == 2
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter", "nested-grouping"}))
    assert ix.max_group_levels() == 4
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5962 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: 13 tests pass via a minimal pytest stand-in (real pytest/ruff not installable offline: PyPI blocked). Lint not run.

**Deviations from spec**: none
