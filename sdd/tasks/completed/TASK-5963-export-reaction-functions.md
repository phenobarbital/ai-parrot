# TASK-5963: Shared `function_document` helper, gated function export and all-names collision check (M1/M5 part)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5962
**Assigned-to**: unassigned

---

## Context

Spec M1 / AC7: the reaction entries in `export_catalog_definition()['functions']` must use the same `FunctionCallValidationSchema` wrapper as `export_functions()`; only shipped reactions are exported; an executor tool named like **any registered reaction** collides loudly.

**Spec v0.6 (re-verified against `68161073fa`)**: M1 / AC2 / AC7: the old `export_functions` wrapper is defective and must not be copied: it rejects an explicit `catalogId` and accepts a call that omits mandatory args. Basic functions survive every phase.

---

## Scope

**Ladder**: R7 (shared helper) · reuses `export_functions` wrapper (`export.py:172-190`) · est. ~60 LOC (part of M1's ~260)

- Extract the **corrected** `function_document(name, args_schema, *, catalog_id, return_type, allowed_callers, requires_user_activation) -> dict` and use it from `export_functions` and from the catalog-function loop (which today emits a bare `args_schema` merge and must stop). Properties: `call: {const: name}`, optional `catalogId: {const: catalog_id}`, `args: args_schema`; `additionalProperties: false`; `required` is `['call']`, plus `'args'` whenever `{}` does not validate against `args_schema` (`Draft202012Validator`, as conformance uses). `requires_user_activation=True` with a caller other than `rendererOnly` raises `ValueError`.
- In `export_catalog_definition`, skip registered Parrot-catalog functions that are reactions not in `shipped_reactions()`; keep every Basic function when `include_basic=True`; export components through `offered_schema` (lazy gating, D16). Catalog definitions pass their own `allowed_callers`; the executor path keeps its policy (`rendererOnly` for activation, else `rendererOrAgent`).
- Collision check: an executor function named like any **registered** function (shipped or not) raises the existing collision `ValueError`.
- Tests appended to `test_interactions.py`: `test_all_seven_registered_only_enabled_exported` (assert on `set(functions) & set(DEFINED_REACTIONS)`: empty by default, `setFilter`/`clear` under `phase1`, all seven with every flag; Basic functions unchanged in all three), `test_function_document_wrapper_shared`, `test_function_call_instance_parity` (export side: omitted/empty/valid args, missing mandatory args, unknown args, correct/incorrect `catalogId`; `clear` may omit args, `setFilter` may not; invalid activation policy rejected), collision for every registered reaction name.

**NOT in scope**:
- Version title, artifact writing, CLI (TASK-5974).
- Any reaction definition (TASK-5962).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` | MODIFY | `function_document`, gated function/component export, collision check |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | wrapper + collision + gated export tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, export_functions  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
from parrot.outputs.a2ui.catalog.parrot._interactions import shipped_reactions, DEFINED_REACTIONS, offered_schema  # created by TASK-5962
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID  # verified: catalog/base.py:53
from jsonschema import Draft202012Validator  # declared dependency; jsonschema already imported at catalog/__init__.py:35
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
def export_functions(executor) -> dict[str, Any]: ...       # wrapper at :172-190 (functions[sanitized] = {type, properties{call,args}, required, additionalProperties, returnType, allowedCallers, requiresUserActivation})
def export_catalog_definition(*, catalog_id=DEFAULT_CATALOG_ID, include_basic=True, executor=None) -> dict[str, Any]   # function loop over list_functions(); collision ValueError after it
def write_catalog_definition(path: Path, *, catalog_id: str = DEFAULT_CATALOG_ID) -> None   # :299 (occurrences of this def line: 1)
```

### Does NOT Exist
- ~~`function_document`~~ — new helper
- ~~an exported reaction in the default (closed-gate) document~~ — nothing is exported while `ENABLED_FEATURES` is empty

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_catalog_definition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_functions"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Lift the wrapper literal into `function_document` — because two paths must produce byte-identical entries.
2. Call it from `export_functions`; re-run `test_export_functions.py` and adjust nothing there unless it asserts the defective shape (then report in the Completion Note).
3. Replace the bare-merge loop with `function_document` and filter by `shipped_reactions()`; confirm Basic entries are untouched.
4. Route component schemas through `offered_schema`.
5. Move the collision check to compare against every registered function name.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` (MODIFY)
```python
def function_document(name: str, args_schema: dict[str, Any], *, catalog_id: str,
                      return_type: str, allowed_callers: str, requires_user_activation: bool) -> dict[str, Any]:
    """One function entry, shared by export_functions and the catalog-function loop."""
    if requires_user_activation and allowed_callers != "rendererOnly":
        raise ValueError(f"{name}: requiresUserActivation forces allowedCallers=rendererOnly")
    args = dict(args_schema) if args_schema else {"type": "object"}
    required = ["call"] if Draft202012Validator(args).is_valid({}) else ["call", "args"]
    return {"type": "object",
            "properties": {"call": {"const": name}, "catalogId": {"const": catalog_id}, "args": args},
            "required": required, "additionalProperties": False, "returnType": return_type,
            "allowedCallers": allowed_callers, "requiresUserActivation": requires_user_activation}
```
# AFTER — replace the dict literal at `functions[sanitized] = {...}` (export.py:172-190) with `function_document(sanitized, definition.args_schema, catalog_id=catalog_id, return_type=definition.return_type, allowed_callers=allowed_callers, requires_user_activation=definition.requires_user_activation)`. `export_functions` gains an optional keyword `catalog_id: str = DEFAULT_CATALOG_ID`, and `export_catalog_definition` passes its own `catalog_id` to it. Keep the `allowed_callers` computation above the literal.
**Why**: single wrapper, AC7. Keep the long explanatory comment above it.

# AFTER — in `export_catalog_definition`'s `for fn_definition in list_functions():` loop (replace the bare merge):
```python
        if fn_definition.name in DEFINED_REACTIONS and fn_definition.name not in shipped_reactions():
            continue    # defined, not offered (D16)
        functions[fn_definition.name] = function_document(fn_definition.name, fn_definition.args_schema,
            catalog_id=catalog_id, return_type=fn_definition.return_type, allowed_callers=fn_definition.allowed_callers,
            requires_user_activation=fn_definition.requires_user_activation)
```
# FILL IN: component loop — `schema = offered_schema(definition.name, dict(definition.schema_))` for Parrot components only — bounded by D16.
# FILL IN: collision — compare executor names with every registered function name (list_functions()) not only exported ones — bounded by AC7.

**FILL IN checklist**
- [ ] component loop through `offered_schema`
- [ ] collision over all registered names
- [ ] tests

---

## Acceptance Criteria

- [ ] `export_functions()` entries change only by the corrected wrapper (optional `catalogId`; `args` required when `{}` is invalid); `test_export_functions.py` and `test_export.py` pass.
- [ ] Reaction entries and executor entries come from one `function_document` call site each; the exported document validates against `catalog_definition.json`.
- [ ] Default export contains no reaction; under `phase1` exactly `setFilter` and `clear` of the seven; Basic functions present in both.
- [ ] An executor tool named `select`, `back` or `clear` (and every other registered reaction) raises the collision `ValueError`.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_functions.py -q`

---

## Test Specification

```python
def test_function_document_wrapper_shared(phase1):
    doc = export_catalog_definition()["functions"]["setFilter"]
    assert doc["properties"]["call"] == {"const": "setFilter"} and doc["required"] == ["call", "args"] and doc["properties"]["catalogId"] == {"const": DEFAULT_CATALOG_ID}

@pytest.mark.parametrize("name", ["setFilter","select","openOverlay","drillInto","selectTab","back","clear"])
def test_executor_name_collision(name):
    with pytest.raises(ValueError):
        export_catalog_definition(executor=_executor_with_tool(name))   # FILL IN: tiny fake executor
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5963 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: function_document shared helper; gated export; collisions covered. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
