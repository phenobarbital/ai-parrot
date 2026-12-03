# TASK-5970: Wire validation into validate_envelope, build_surface, producer and inline emitter (M3 call sites)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-5969
**Assigned-to**: unassigned

---

## Context

Spec §2 call-site table (D8): strictness is chosen by call site, not by `origin`. LLM freeform strips then validates; LLM inline strips (dict level) and forbids interactions; deterministic emitters stay in report mode by default; tests use raise.

---

## Scope

**Ladder**: R7 · reuses `validate_envelope` (`catalog/__init__.py:763`), `build_surface` (`builders.py:83`) · est. call-site edits of M3

- `validate_envelope` gains keyword-only `props_mode: Literal['report','raise']='report'`, `allow_interactions: bool=True`, `known_ids: frozenset[str]|None=None` and delegates to `validate_components` after the existing gates; hard issues join the aggregate `CatalogValidationError`; soft issues are logged in report mode and raised in raise mode. Defaults preserve today's behaviour.
- `build_surface` gains `props_mode` (default `'report'`) and `allow_interactions`; `origin` default stays `ProducerOrigin.LLM` (`builders.py:90`).
- `producer.py`: add `warnings: list[dict[str, Any]] = []` to `ProducerResult`; call `strip_unknown_props` on the extracted envelope's components **between the extraction (`:250`) and the `validate_envelope` call (`:255`)**; collect warnings; add the `openOverlay` reachability clause to the system prompt only when `overlays` is enabled (D15).
- `inline/emitter.py`: strip the props dict at **dict level** just before `build_surface` (`emitter.py:218` passes a dict) and call `build_surface(..., allow_interactions=False)` -> `INTERACTION_NOT_ALLOWED_INLINE`.
- Tests: `test_conformance_callsites.py` (producer strips + warns, deterministic call sites stay in report mode, parametrized over the real paths) and `test_producer.py` additions (repair loop teaches hard errors, degrade after budget).

**NOT in scope**:
- The guide text (TASK-5971)
- `component_model(exclude=)` and `_FIXED_RULES` (TASK-5972)
- Any edit to `adapters/structured.py`, `linked/service.py`, `builders.py` wrappers `:152-508`/`:754`, formdesigner emitters — they inherit report mode

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `validate_envelope` keywords and delegation |
| `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` | MODIFY | `build_surface` keywords |
| `packages/ai-parrot/src/parrot/outputs/a2ui/producer.py` | MODIFY | `ProducerResult.warnings`, strip, overlay clause |
| `packages/ai-parrot/src/parrot/outputs/a2ui/inline/emitter.py` | MODIFY | dict-level strip + `allow_interactions=False` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py` | CREATE | call-site tests |
| `packages/ai-parrot/tests/outputs/a2ui/test_producer.py` | MODIFY | repair-loop and degrade tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import validate_components, strip_unknown_props  # TASK-5968/5969
from parrot.outputs.a2ui.catalog.base import CatalogValidationError, ProducerOrigin  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:322
from parrot.outputs.a2ui.builders import build_surface  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/builders.py:83
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:763
def validate_envelope(envelope: CreateSurface | UpdateComponents, *, origin: ProducerOrigin = ProducerOrigin.TOOL, surface_catalog_id: str | None = None) -> None   # anchor `def validate_envelope(` occurrences: 1
# packages/ai-parrot/src/parrot/outputs/a2ui/builders.py:83  def build_surface(component, properties, *, surface_id, component_id=..., data_model=None, origin: ProducerOrigin = ProducerOrigin.LLM, metadata=None, surface_metadata=None) -> CreateSurface   (anchor `    origin: ProducerOrigin = ProducerOrigin.LLM,` :90 occurrences: 1)
# packages/ai-parrot/src/parrot/outputs/a2ui/producer.py:56  class ProducerResult(BaseModel): envelope, text, degraded, failure_reason, attempts   (anchor occurrences: 1)
# packages/ai-parrot/src/parrot/outputs/a2ui/producer.py:223-231 system prompt string; :250 `envelope, parse_error = _extract_envelope(...)`; :255 `validate_envelope(envelope, origin=ProducerOrigin.LLM, surface_catalog_id=catalog)`
# packages/ai-parrot/src/parrot/outputs/a2ui/inline/emitter.py:218 `surface = build_surface(component, config, surface_id=sid, origin=ProducerOrigin.LLM, ...)` (anchor `origin=ProducerOrigin.LLM,` :222 occurrences: 1)
```

### Does NOT Exist
- ~~`props_mode` / `allow_interactions` / `known_ids` on `validate_envelope` or `build_surface` today~~ — new keywords, all keyword-only, defaults preserve behaviour
- ~~`ProducerResult.warnings`~~ — new field
- ~~a change of `build_surface`'s `origin` default~~ — stays LLM; it gates actions/inline rows, unrelated to props

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/builders.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/producer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/inline/emitter.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_producer.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_envelope",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/builders.py#build_surface",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/producer.py#ProducerResult",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/producer.py#generate_envelope"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. `validate_envelope`: append the delegation after the last existing gate — because hard codes must join the same issue list.
2. `build_surface`: thread the two keywords to `validate_envelope`.
3. Producer: add the field, then the strip call at the stated location.
4. Emitter: strip the dict, pass `allow_interactions=False`.
5. Run the whole existing producer/builders suites unchanged before adding tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` (MODIFY)
# occurrences: 1 (verified: grep -c 'def validate_envelope(' packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py)
```python
def validate_envelope(envelope, *, origin=ProducerOrigin.TOOL, surface_catalog_id=None,
                      props_mode: Literal["report", "raise"] = "report", allow_interactions: bool = True,
                      known_ids: frozenset[str] | None = None) -> None:
```
# FILL IN: after the existing gates, `issues.extend(validate_components(envelope.components, known_ids=known_ids, props_mode=props_mode, allow_interactions=allow_interactions))`; raise on hard issues (and on soft ones only when props_mode == "raise") — bounded by D8 and the call-site table. Update the docstring.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` (MODIFY)
# occurrences: 1 (grep -c '    origin: ProducerOrigin = ProducerOrigin.LLM,')  — add `props_mode: Literal["report","raise"] = "report", allow_interactions: bool = True,` after it and forward both to `validate_envelope`. **Why**: deterministic wrappers keep report mode by default.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/producer.py` (MODIFY)
```python
    warnings: list[dict[str, Any]] = []     # in ProducerResult, below `attempts: int = 0`
```
# FILL IN: between `envelope, parse_error = _extract_envelope(...)` (:250) and `validate_envelope(...)` (:255): strip the components, append warnings to a local list, pass it into every ProducerResult — bounded by D18; add the overlay reachability clause to the system string only when "overlays" in ENABLED_FEATURES — bounded by D15.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/inline/emitter.py` (MODIFY)
# FILL IN: before the `build_surface(component, config, ...)` call (:218) strip the config dict (wrap as one component dict, strip, unwrap) and add `allow_interactions=False` to the call — bounded by D14.

**FILL IN checklist**
- [ ] delegation + docstring
- [ ] strip location and warnings plumbing
- [ ] emitter dict strip
- [ ] tests

---

## Acceptance Criteria

- [ ] All existing producer/builders/validation tests pass unchanged.
- [ ] A stub client emitting an unknown cosmetic prop is accepted on attempt 1 with non-empty `ProducerResult.warnings`.
- [ ] A hard-invalid response (`drillDown`) is repaired on attempt 2 (prompt contains `UNKNOWN_REACTION` and the shipped reactions); three hard-invalid responses -> `degraded=True` with `text`.
- [ ] `build_surface(..., allow_interactions=False)` with `interactions` -> `INTERACTION_NOT_ALLOWED_INLINE`.
- [ ] `infographic_recipes/runner.py`, `infographic_toolkit.py`, `metrics/shapes.py` do not raise on an undescribed prop (report mode).

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_producer.py packages/ai-parrot/tests/outputs/a2ui/test_catalog.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py -q`

---

## Test Specification

```python
@pytest.mark.asyncio
async def test_producer_strips_cosmetic_returns_warnings():
    result = await generate_envelope(FakeClient([_surface_with_unknown_prop()]), "kpi")
    assert not result.degraded and result.attempts == 1 and result.warnings
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5970 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: 
**Date**: 
**Notes**: 

**Deviations from spec**: none
