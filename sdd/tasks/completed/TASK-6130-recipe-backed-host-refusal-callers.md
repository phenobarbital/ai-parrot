# TASK-6130: Every persistence path passes `recipe_backed=` + fence test + pin/source-data integration rows

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6129
**Assigned-to**: unassigned

---

## Context

Spec Module 3, caller half. TASK-6129 adds `validate_for_persistence(..., recipe_backed: bool = False)`.
Three production paths persist a surface that may carry a `recipe_name` (pin handler, authoring mixin,
publish tool); each must pass `recipe_backed=<recipe_name is not None>`, because the recipe refresh lane
(`handlers/ui_surfaces.py:663` → `:702`) replaces the envelope with the runner's output and never reaches
the linked service (§8 Q4). A fence test parses `packages/*/src` with `ast` and fails on any
`validate_for_persistence(` call without `recipe_backed=`, so a fourth path cannot reopen the hole. This
task also adds the spec's three HTTP integration rows (pin, recipe pin, source data) against a **real**
`LinkedSurfaceService`.

---

## Scope

**Ladder (M3)**: R7 · reuses the three existing calls (`handlers/ui_surfaces.py:590`,
`bots/mixins/infographic_authoring.py:544`, `parrot_tools/ui_surfaces.py:247`) and the existing
`CatalogValidationError` → 422 mapping (`handlers/ui_surfaces.py:599-601`) · est. ~10 LOC (of M3's ~80)

- Pin handler: `recipe_backed=req.recipe_name is not None`.
- `InfographicAuthoringMixin` publish path and `PublishSurfaceTool` fallback: `recipe_backed=recipe_name is not None`.
- Fence test `test_every_persistence_call_passes_recipe_backed` in `test_service.py`.
- Mixin / tool rows (`test_mixin_recipe_backed_host_source_not_stored`, `test_tool_recipe_backed_host_source_not_stored`).
- Integration rows `test_pin_surface_with_host_source`, `test_pin_recipe_backed_host_source_rejected`
  (in `test_ui_surfaces_linked_handler.py`) and `test_source_data_static_key_404` (in `test_ui_surfaces_source_data.py`).

**NOT in scope**: the service logic (TASK-6129); any change to the 422 mapping or to the recipe refresh lane.
The integration tests build an **inline** host envelope (the M5 fixture file arrives in TASK-6133).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py` | MODIFY | one keyword argument at :590 |
| `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py` | MODIFY | one keyword argument at :544 |
| `packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py` | MODIFY | one keyword argument at :247 |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py` | MODIFY | AST fence test |
| `packages/ai-parrot/tests/bots/test_publish_surface_mixin_linked.py` | MODIFY | mixin row |
| `packages/ai-parrot-tools/tests/test_publish_surface_tool_linked.py` | MODIFY | tool row |
| `packages/ai-parrot-server/tests/handlers/test_ui_surfaces_linked_handler.py` | MODIFY | two pin integration rows |
| `packages/ai-parrot-server/tests/handlers/test_ui_surfaces_source_data.py` | MODIFY | source-data integration row |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`: the three call anchors count 1 each at the spec's lines; the only
> `validate_for_persistence(` calls in `packages/*/src` are these three. No drift.

### Verified Imports
```python
from parrot.handlers.ui_surfaces import UISurfacesHandler                          # test_ui_surfaces_linked_handler.py
from parrot.outputs.a2ui.linked.service import LinkedSurfaceService, RefreshOutcome, SnapshotError   # same file
from .test_ui_surfaces_linked_handler import _app, _decode, _handler, _linked_service, _make_record, _post, _store   # test_ui_surfaces_source_data.py:13
```

### Existing Signatures to Use
```python
# handlers/ui_surfaces.py — pin: `req` is the parsed body model; record uses recipe_name=req.recipe_name (618)
#   await service.validate_for_persistence(envelope, owner_pctx=owner_pctx)          # 590
#   except CatalogValidationError as exc: → 422 {"message": "Invalid linked envelope", "errors": exc.issues}   # 599-601
# bots/mixins/infographic_authoring.py — InfographicAuthoringMixin.publish_surface(..., recipe_name: str | None = None, ...) (def 442, param 448)
#   await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)    # 544; record recipe_name=recipe_name 557
# parrot_tools/ui_surfaces.py — PublishSurfaceTool._publish_directly(..., recipe_name: str | None, ...) (def 190, param 196)
#   await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)    # 247; record recipe_name=recipe_name 260
# handler test harness: _handler(app, **kwargs) :37, _post :50, _decode :58, _linked_envelope(snapshot_at) :62,
#   _make_record(**overrides) :106, _store(record) :127, _app(store, service=None, runner=None) :145 (app["linked_surface_service"])
# source-data harness: _request(record, service, *, user_id, query, body, scope) :39 (match_info key="activity" — pass a
#   host key by building the handler directly with _handler(..., match_info={"surface_id": ..., "key": <host key>}))
# mixin harness: agent fixture :32, fake_surface_store :38, fake_linked_service :45 (bound by autouse :53)
# tool harness: _fake_linked_service :55, _fake_store :62
```

### Does NOT Exist
- ~~a fourth production `validate_for_persistence(` call~~ — `grep -rn "validate_for_persistence(" packages/*/src | grep -v "def "` → 3 hits.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_publish_surface_mixin_linked.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/test_publish_surface_tool_linked.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_ui_surfaces_linked_handler.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_ui_surfaces_source_data.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py#UISurfacesHandler",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py#InfographicAuthoringMixin.publish_surface",
    "sym:packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py#PublishSurfaceTool._publish_directly"
  ]
}
```

---

## Implementation Notes

- Mixin / tool rows: the existing fakes are `MagicMock`s; for the "raises and stores nothing" assertion make
  the fake's `validate_for_persistence` delegate to a real `LinkedSurfaceService` **or** assert the call
  received `recipe_backed=True` AND use a real service in one of the two — at least one path must prove the
  real refusal end to end (ARCHITECTURE Rule 6 spirit: assert the join, not two halves). Preferred: a real
  `LinkedSurfaceService(guard=<recording guard>)` bound in place of the fake for these two tests.
- Integration rows use a real `LinkedSurfaceService` with a recording guard in `app["linked_surface_service"]`
  and an inline envelope: one slug source + one host source (+ derived view), snapshots present in
  `dataModel` / `snapshot_at` for the "stored" case. `ensure_snapshot` must execute the slug source only —
  monkeypatch `parrot.outputs.a2ui.linked.executor.execute_sources` as `test_service.py` does.
- Fence test: walk every `*.py` under `packages/*/src` (resolve from the repo root via `Path(__file__).parents[...]`),
  `ast.parse`, collect `ast.Call` whose func attr/name is `validate_for_persistence`, assert each has a
  `recipe_backed` keyword; also assert the count is ≥ 3 so a broken walk cannot pass vacuously.

---

## Implementation Blueprint

### Steps (in order)
1. Three call sites — *why*: AC27.
2. Fence test, mutation-checked — *why*: AC27 fence.
3. Mixin / tool rows — *why*: AC27 "stores nothing" on non-HTTP paths.
4. Integration rows — *why*: AC7, AC26, AC27 over HTTP.

### `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '                await service.validate_for_persistence(envelope, owner_pctx=owner_pctx)' → 590)
                await service.validate_for_persistence(
                    envelope, owner_pctx=owner_pctx, recipe_backed=req.recipe_name is not None
                )
```

### `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '            await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)' → 544)
            await service.validate_for_persistence(
                envelope_model, owner_pctx=owner_pctx, recipe_backed=recipe_name is not None
            )
```

### `packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '            await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)' → 247)
            await service.validate_for_persistence(
                envelope_model, owner_pctx=owner_pctx, recipe_backed=recipe_name is not None
            )
```

### Tests (append at end of each file)
```python
# test_service.py
def test_every_persistence_call_passes_recipe_backed() -> None: ...   # FILL IN: AST walk (Implementation Notes)

# test_publish_surface_mixin_linked.py
async def test_mixin_recipe_backed_host_source_not_stored(agent, fake_surface_store): ...
    # FILL IN: publish with recipe_name="r" + an envelope with a host source → CatalogValidationError (HOST_SOURCE_RECIPE_BACKED);
    #          fake_surface_store save never awaited

# test_publish_surface_tool_linked.py
async def test_tool_recipe_backed_host_source_not_stored(): ...        # same assertion through PublishSurfaceTool's fallback

# test_ui_surfaces_linked_handler.py
async def test_pin_surface_with_host_source(monkeypatch): ...
    # FILL IN: real service; snapshots present → 201 stored, guard.calls only for the slug;
    #          host snapshot removed → 422, errors[0]["code"] == "HOST_SOURCE_SNAPSHOT_REQUIRED", store.save not awaited
async def test_pin_recipe_backed_host_source_rejected(monkeypatch): ...
    # FILL IN: same POST + "recipe_name": "r" → 422 HOST_SOURCE_RECIPE_BACKED; nothing stored; guard.calls == []

# test_ui_surfaces_source_data.py
@pytest.mark.parametrize("key", ["<host key>", "<slug joining host>"])
async def test_source_data_static_key_404(key, monkeypatch): ...
    # FILL IN: record whose envelope carries the host envelope (recipe_name None); real service;
    #          POST /api/v1/ui/surfaces/surface-1/sources/<key>/data → 404; guard.calls == []
```

### FILL IN checklist
- [ ] Seven test bodies — bounded by spec §4 M3 rows and the three Integration Tests rows.
- [ ] Mutation proof: delete `recipe_backed=` from ONE of the three callers → the fence test RED (spec requirement);
      in the handler, pass `recipe_backed=False` → `test_pin_recipe_backed_host_source_rejected` RED.

---

## Acceptance Criteria

- [ ] AC27 — host source + `recipe_name` refused with `HOST_SOURCE_RECIPE_BACKED` on all three paths (HTTP 422, mixin, tool), nothing stored; the fence test fails on any production call without `recipe_backed=`.
- [ ] AC7 (HTTP) — pin with snapshots stored; without the host snapshot → 422 `HOST_SOURCE_SNAPSHOT_REQUIRED`.
- [ ] AC26 (HTTP) — source-data for a host key and a slug joining it → 404 with no authorization call.
- [ ] AC16 — existing tests in the five test files pass unmodified.
- [ ] `ruff check` clean on the three source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py -q`
- `pytest packages/ai-parrot/tests/bots/test_publish_surface_mixin_linked.py -q`
- `pytest packages/ai-parrot-tools/tests/test_publish_surface_tool_linked.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_ui_surfaces_linked_handler.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_ui_surfaces_source_data.py -q`

Non-runner checks (run by hand, not selected by the test runner): `ruff check packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py`.

---

## Test Specification

Spec §4 Unit rows `test_every_persistence_call_passes_recipe_backed`, `test_mixin_recipe_backed_host_source_not_stored`,
`test_tool_recipe_backed_host_source_not_stored`; Integration Tests rows (all three).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6129 must be `done`. 3. Read spec §3 M3 "Every production caller passes the flag", §8 Q4.
4. Re-run the `grep -cF` anchors. 5. Mark `"in-progress"`. 6. Implement.
7. Validation Commands + mutation proof. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6130 a2ui-linked-host-source verified`. 10. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: Three callers pass recipe_backed=; AST fence test; mixin/tool rows use a real LinkedSurfaceService; pin/recipe-pin/source-data rows over the real service. Mutation proofs done (handler False -> recipe pin row RED; fence RED). Pre-existing: test_save_guard_missing_403 fails in this env (Chart not registered under the default catalog when the file runs alone; fails identically with the pre-TASK-6129 service.py).

**Deviations from spec**: none
