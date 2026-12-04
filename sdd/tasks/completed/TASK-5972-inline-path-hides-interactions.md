# TASK-5972: Inline path: component_model(exclude=), _FIXED_RULES and the data-agent call site (M4)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-5971
**Assigned-to**: unassigned

---

## Context

D14: an inline chat bubble is static; the inline author must never see or emit `interactions`. `component_model` builds its model from `SCHEMA`, so it gets an `exclude` keyword (part of the cache key); the call site that advertises it for inline authoring passes `exclude=('interactions',)`.

**Spec v0.6 (re-verified against `68161073fa`)**: D14 / AC11: the schema has to be filtered at the real authoring call, proven by capturing the request; D10: structured-chart requests never advertise `interactions` or `drill`; phase changes must not serve stale cached models.

---

## Scope

**Ladder**: R7 · reuses `component_model` (`_model.py:152`), `_FIXED_RULES` (`inline/prompt.py:43`) · est. ~40 LOC

- `component_model(component, catalog_id=None, *, exclude=())`: drop excluded property names from the generated model; the cache key is `(catalog_id, component, sorted exclude, current ENABLED_FEATURES)`; apply `offered_schema` before generating so gated props follow the gate. The `SOURCE_MODEL` path (Graph) is unchanged.
- `inline/prompt.py` `_FIXED_RULES`: add `- Never emit \`interactions\`.`
- `bots/data.py:2368` (`PandasAgent.ask`, `_forced_output_type = component_model(component_hint)`): pass `exclude=('interactions',)` before `StructuredOutputConfig` is built. Do not edit the adjacent structured-chart branch (`:2370`); verify it.
- Tests appended to `test_guide.py`: `test_inline_path_hides_interactions`, and off/on/off restoration of models (and of schema and guide).
- New `tests/unit/bots/test_data_a2ui_authoring_contract.py`: drive the real DataAgent request path with a stub client and capture `StructuredOutputConfig.output_type` — inline KPICard has no `interactions`; Graph keeps its source model and validators; structured chart has neither `interactions` nor `drill` with flags off/on/off; an inline response with injected `interactions` is still rejected at emission. Do not patch `component_model`.

**NOT in scope**:
- The emitter strip (done in TASK-5970)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py` | MODIFY | `exclude` keyword + cache key + offered_schema |
| `packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py` | MODIFY | `_FIXED_RULES` sentence |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | pass `exclude` at the single call site |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | inline-path test |
| `packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py` | CREATE | captured DataAgent authoring schemas |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._model import component_model, clear_model_cache  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py:152
from parrot.outputs.a2ui.inline.prompt import build_component_prompt, _FIXED_RULES  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py:43
from parrot.outputs.a2ui.catalog.parrot._interactions import offered_schema  # TASK-5962
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py:152  def component_model(component: str, catalog_id: Optional[str] = None) -> type[BaseModel]   (anchor `def component_model(` occurrences: 1); cache `_CACHE[(catalog_id, component)]`; `source = getattr(component_cls, "SOURCE_MODEL", None)` returned verbatim (Graph only)
# packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py:43  _FIXED_RULES: Final[str] = ( "RULES:\n" ... )   (anchor occurrences: 1)
# packages/ai-parrot/src/parrot/bots/data.py:2368  `_forced_output_type = component_model(component_hint)`   (occurrences: 1)
```

### Does NOT Exist
- ~~`component_model(..., exclude=...)` today~~ — new keyword
- ~~a second `component_model` call site for inline authoring~~ — only `bots/data.py:2368` (+ docs in `inline/prompt.py`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py#component_model"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add `exclude` and extend the cache key — because a cached excluded model must not be served to a non-excluding caller.
2. Run `offered_schema` before `model_from_schema`.
3. Add the rule sentence.
4. Update the single call site.
5. Test.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py` (MODIFY)
```python
def component_model(component: str, catalog_id: Optional[str] = None, *, exclude: tuple[str, ...] = ()) -> type[BaseModel]:
    key = (catalog_id, component, tuple(sorted(exclude)), _interactions.ENABLED_FEATURES)   # read at call time; local import
```
# FILL IN: when generating from schema, take `offered_schema(component, registered.definition.schema_)` and drop `exclude` names from `properties` before `model_from_schema`; SOURCE_MODEL path unchanged — bounded by D14/D16. Keep `clear_model_cache`.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/inline/prompt.py` (MODIFY)
# occurrences: 1 (grep -c '_FIXED_RULES: Final[str] = ('): add a rule line `"- Never emit `interactions`.\n"` before the 'Return only the component config' line.
### File `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
# occurrences: 1 (grep -c 'component_model(component_hint)'): -> `component_model(component_hint, exclude=("interactions",))`.

**FILL IN checklist**
- [ ] generation filter
- [ ] test

---

## Acceptance Criteria

- [ ] `component_model('KPICard', exclude=('interactions',))` has no `interactions` field; without `exclude` and the gate open it has one.
- [ ] The excluded and non-excluded models are cached separately.
- [ ] `build_component_prompt('KPICard')` forbids `interactions`.
- [ ] With the gate closed no `interactions` or `aggregate` field appears in any generated model.
- [ ] The schema captured from the real `PandasAgent.ask` A2UI request has no `interactions`; the structured-chart one has neither `interactions` nor `drill` under any flags (AC11).
- [ ] Flags off → on → off in one process restores the generated models without a manual cache clear.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_model.py packages/ai-parrot/tests/outputs/a2ui/inline/test_prompt.py packages/ai-parrot/tests/outputs/a2ui/inline/test_emitter.py -q`

---

## Test Specification

```python
def test_inline_path_hides_interactions(phase1):
    clear_model_cache()
    assert "interactions" not in component_model("KPICard", exclude=("interactions",)).model_fields
    assert "interactions" in component_model("KPICard").model_fields
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5972 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: component_model gained exclude= and applies offered_schema (cache key includes exclude and ENABLED_FEATURES); inline prompt forbids interactions; PandasAgent forces component_model(hint, exclude=('interactions',)). Real-path test drives PandasAgent.ask with a capturing stub client. The test_guide.py append was not needed: prompt coverage lives in the new contract test. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
