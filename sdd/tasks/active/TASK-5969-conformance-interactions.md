# TASK-5969: Conformance validator, part 2: interactions, reactions, aggregate and overlay chain (M3)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-5968
**Assigned-to**: unassigned

---

## Context

Spec §2 'The interactions prop', 'Events', 'Reaction functions', D5, D7, D22: every finding here is a **hard** error that goes through the producer's repair loop.

---

## Scope

**Ladder**: R7 · reuses `component_refs` (TASK-5968), `Action`/`FunctionCall` (`models.py:250,174`) · est. ~170 LOC (other half of M3)

- In `validate_components`: `UNKNOWN_REACTION` (message lists only shipped reactions and the nearest shipped match, never an unshipped name), `REACTION_NOT_YET_AVAILABLE`, `INVALID_REACTION_ARGS` (jsonschema against `reaction_args_schema`, literal-only `contentId`), `REACTION_NOT_ALLOWED_ON_EVENT`, `EVENT_NOT_EMITTED_BY_VARIANT` (chart type/variant, literal `type` required, grouped leaf-only, pivot emits nothing, `truncated`/`totalRows` tables emit no `rowClick`), `INTERACTION_NOT_ALLOWED_ON_COMPONENT`, `INTERACTION_EVENT_RESERVED` (`Action.event`), `INTERACTION_TARGET_DANGLING`/`_TYPE` (+ optional `known_ids`), batch ≤3, `functionCall.catalogId == DEFAULT_CATALOG_ID`.
- `KPICard.aggregate`: `AGGREGATE_INVALID` (not object, missing key, bad `fn`, non-string `column`) and `AGGREGATE_SOURCE_DANGLING` (component id absent or not DataTable/Chart; `/path` source checked against `dataModel` when present, otherwise reported not raised).
- `overlay_chain_issues(components)`: longest `openOverlay.contentId` chain through `component_refs` (`OVERLAY_DEPTH_EXCEEDED` > 4, `OVERLAY_CYCLE`); dormant until `overlays` is enabled but tested with the flag on.
- Tests: `test_conformance_interactions.py`, `test_conformance_aggregate.py` (all with the `phase1` fixture; deferred ones with `enable_all_features`).

**NOT in scope**:
- Props/strip (TASK-5968)
- Call-site wiring (TASK-5970)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | interactions, aggregate, overlay-chain checks |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py` | CREATE | interaction tests |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_aggregate.py` | CREATE | aggregate tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot._interactions import shipped_reactions, DEFINED_REACTIONS, EVENT_REACTIONS, POINT_CLICK_CHART_TYPES, reaction_args_schema, MAX_OVERLAY_DEPTH, MAX_ACTIONS_PER_EVENT  # TASK-5962
from parrot.outputs.a2ui.catalog._conformance import component_refs, validate_components  # TASK-5968
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID  # base.py:53
import jsonschema  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:35
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/models.py:174 class FunctionCall(BaseModel): extra="forbid"; call: str; args: dict[str, Any]; catalog_id (alias catalogId)
# packages/ai-parrot/src/parrot/outputs/a2ui/models.py:250 class Action(BaseModel): exactly one of event / function_call (alias functionCall)
# an `interactions` value lives in Component.model_extra (extra="allow"): Component.model_validate({... "interactions": {...}}) keeps it (verified by execution)
```

### Does NOT Exist
- ~~a registered `interactions` validator today~~ — `validate_envelope` checks no props
- ~~`ACTION_NOT_ALLOWED_FOR_LLM` firing on `interactions`~~ — it fires on a component's top-level `action` only; do not touch it
- ~~evaluating bindings in `contentId`/`values`~~ — bindings are never value-checked; a binding in `contentId` is rejected as INVALID_REACTION_ARGS

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_aggregate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/models.py#Action",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/models.py#FunctionCall"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add a private `_check_interactions(component, ids)` per component — because it needs the id->component map for target-type checks.
2. Add `_check_aggregate`.
3. Add `overlay_chain_issues` using `component_refs`.
4. Append all to `validate_components`.
5. Tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
def _check_interactions(component: Component, by_id: dict[str, Component], known_ids) -> list[dict[str, Any]]:
    # FILL IN: events allowed for component.component (EVENT_REACTIONS, offered events only) -> REACTION_NOT_ALLOWED_ON_EVENT;
    #   Action.event -> INTERACTION_EVENT_RESERVED; call not in DEFINED -> UNKNOWN_REACTION (list shipped only);
    #   defined but not in shipped_reactions() -> REACTION_NOT_YET_AVAILABLE; jsonschema args -> INVALID_REACTION_ARGS;
    #   targets/widget/tabs/contentId existence and type -> INTERACTION_TARGET_DANGLING/_TYPE — bounded by spec target-type table.
def _check_aggregate(component: Component, by_id, data_model) -> list[dict[str, Any]]: ...   # FILL IN per D22
def overlay_chain_issues(components: Sequence[Component]) -> list[dict[str, Any]]: ...        # FILL IN: DFS via component_refs and openOverlay.contentId, cap MAX_OVERLAY_DEPTH
```
# FILL IN: per-event notes (EVENT_NOT_EMITTED_BY_VARIANT): POINT_CLICK_CHART_TYPES, literal type, variant half/split/ranked emit nothing, `layout:"half"` is NOT a variant; grouped rowClick ok (leaf rows), pivot rejected, `truncated`/`totalRows` rejected — bounded by spec Interaction vocabulary notes.
**Why**: hard errors teach the model through `_repair_prompt`; messages must name available (shipped) reactions only.

**FILL IN checklist**
- [ ] the three private checkers
- [ ] message texts naming shipped reactions
- [ ] tests

---

## Acceptance Criteria

- [ ] `setFiltr` -> `UNKNOWN_REACTION` listing `setFilter, clear` only; `openOverlay` -> `REACTION_NOT_YET_AVAILABLE`; both hard regardless of `origin`.
- [ ] `interactions` on InfoCard/Text/Map -> `INTERACTION_NOT_ALLOWED_ON_COMPONENT`; `Action.event` -> `INTERACTION_EVENT_RESERVED`.
- [ ] `pointClick` accepted on the seven chart types (also stacked/splitSeries/seriesTypes/`layout:half`), rejected on gauge/funnel/treemap/radar/variant half|split|ranked and on a bound `type`; `rowClick` rejected on pivot and on truncated tables.
- [ ] Aggregate: valid passes; dangling/Text source -> `AGGREGATE_SOURCE_DANGLING`; bad `fn`/column -> `AGGREGATE_INVALID`.
- [ ] Overlay depth 5 -> `OVERLAY_DEPTH_EXCEEDED`, cycle -> `OVERLAY_CYCLE`, chain walked through `Tabs`/`Modal` (flags on).

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_aggregate.py -q`

---

## Test Specification

```python
def test_unknown_and_unavailable_reaction(phase1):
    issues = validate_components([_chart_with_call("setFiltr")], props_mode="raise")
    assert issues[0]["code"] == "UNKNOWN_REACTION" and "openOverlay" not in issues[0]["message"]
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5969 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: 
**Date**: 
**Notes**: 

**Deviations from spec**: none
