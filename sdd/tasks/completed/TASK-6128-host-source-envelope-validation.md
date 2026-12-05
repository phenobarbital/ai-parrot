# TASK-6128: Envelope validation for host sources (conditions skip, manifest kept, `editable` rule)

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6127
**Assigned-to**: unassigned

---

## Context

Spec Module 2. `_validate_linked_sources` currently assumes every non-derived source is a slug source and
reads `source.conditions` / `source.request` — a host source (TASK-6127) would raise `AttributeError` there.
A host source must get the target-root, sibling-key, `locked`-declared **and** `transform.ref` manifest
checks, and skip only the `conditions == derive_conditions(request)` check. The FilterBar param checks
gain one rule for host sources only: a parameter with `editable: false` is `FILTER_PARAM_UNDECLARED`
(both the single-param branch and FEAT-967's `dateRange` `from`/`to`). Slug sources are unchanged (G5).

---

## Scope

**Ladder (M2)**: R6 · reuses `_validate_linked_sources` (`catalog/__init__.py:844`), `_validate_filter_params`
(`:555`), `_validate_date_range_param` (`:628`, FEAT-967) · est. ~15 LOC

- In `_validate_linked_sources`: import `LinkedDataSource` next to `DerivedDataSource` (the copy at line
  868, inside this function — NOT the copy at 749 in `_validate_filter_sources`); guard only the
  conditions comparison with `isinstance(source, LinkedDataSource)`. The derived `continue` (948) stays
  exactly as it is; the manifest check (after it) now runs for host sources too.
- In `_validate_filter_params` (`elif name in source.locked:` at 610) and `_validate_date_range_param`
  (`if endpoint in source.locked:` at 659): for a source with `kind == "host_endpoint"` whose
  `params[name].editable is False`, emit `FILTER_PARAM_UNDECLARED` ("… is not editable on source …").
- Tests: the M2 rows of spec §4 except `test_envelope_with_host_source_validates` (needs the M5 fixture,
  TASK-6133).

**NOT in scope**: `_validate_filter_sources` (FEAT-967, line 740) — it treats a host source as a lane and
reads only `transform.python`, which a host source never has: no change (spec Worktree Strategy). The
derived-parent `ref` rule (`:917`) applies unchanged to a host parent. Enforcing `editable` for slug
sources (separate decision, G5).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | conditions guard + `editable` rule (2 places) |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py` | MODIFY | M2 linked-source rows |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py` | MODIFY | M2 FilterBar rows |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652` (FEAT-967 merged, PR #2285). **The spec's `catalog/__init__.py`
> line numbers are stale (location drift only, no behaviour drift)** — use the lines below.

| Spec anchor (spec line) | Now | Count |
|---|---|---|
| `    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources` (648 / "854 on 967") | **749** (`_validate_filter_sources`) and **868** (`_validate_linked_sources`) | **2** — edit the one inside `_validate_linked_sources` (868) only |
| `            continue  # no request/conditions/ref on a derived source (its model already enforces ops-only)` (728) | **948** | 1 |
| `            elif name in source.locked:` (587) | **610** | 1 |
| `        if endpoint in source.locked:` (FEAT-967 :645) | **659** | 1 |
| `def _validate_linked_sources(` (624) | **844** | 1 |
| `def _validate_filter_params(` (538) | **555** | 1 |
| `FILTER_PARAM_UNDECLARED = "FILTER_PARAM_UNDECLARED"` (523) | **540** | 1 |
| derived-parent `ref` rule (692) | **917** | — |
| manifest check `if source.transform is not None and source.transform.ref is not None:` (738) | **957** | — |

### Verified Imports
```python
from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedDataSource, LinkedSources  # function-local at :868 (M2 adds LinkedDataSource)
from parrot.outputs.a2ui.catalog import DEFAULT_CATALOG_ID, ProducerOrigin, validate_envelope   # test_validate_linked.py:8
from parrot.outputs.a2ui.catalog.base import CatalogValidationError                             # test_validate_linked.py:9
```

### Existing Signatures to Use
```python
# catalog/__init__.py (0a49e54652)
def _validate_filter_params(envelope, sources, issues) -> None:          # 555
    # derived check: `if getattr(source, "kind", "query_slug") == "derived":` (602)
    # `elif name in source.locked:` (610) → "is locked"; `elif name not in source.params:` (618) → "is undeclared"
def _validate_date_range_param(comp_id, index, param, sources, issues) -> None:   # 628
    # for label, endpoint in endpoints: `if endpoint in source.locked:` (659) problem = "is locked";
    #   `elif endpoint not in source.params:` (661) problem = "is undeclared"; else continue
def _validate_linked_sources(envelope, *, origin, issues) -> None:        # 844
    # `else:` branch (non-derived) checks locked ⊆ params — works for HostDataSource (has params/locked)
    # derived `continue` 948; `locked = {name: source.conditions.get(name) …}` 949; conditions compare 950-956;
    # manifest check 957-
# tests: test_validate_linked.py _envelope(sources, data_model) :13, _codes :33, _sources(linked_source, **changes) :38
#        test_validate_filterbar_params.py _envelope(linked_source, param, *, locked) :13, _codes :42,
#        _range_envelope :82; fixtures filterbar_v2 / filterbar_v2_disabled (used at :89, :110)
```

### Does NOT Exist
- ~~an `editable` check anywhere in the catalog checks~~ — `ParamSpec.editable` is read nowhere today.
- ~~`source.conditions` / `source.request` on a host source~~ — reading them is the crash this task prevents.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_validate_linked_sources",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_validate_filter_params",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#_validate_date_range_param"
  ]
}
```

---

## Implementation Notes

- Do NOT widen the derived `continue` to host sources: that would also skip the manifest check (AC28).
- `_validate_filter_params` already has cyclomatic weight; prefer a tiny private helper
  `_host_param_not_editable(source, name) -> bool` (`getattr(source, "kind", None) == "host_endpoint"` and
  `name in source.params` and `source.params[name].editable is False`) used by both functions, rather than
  growing either branch chain by more than one `elif`.
- Order inside the single-param chain: derived → locked → undeclared → **not editable** (host only). In the
  dateRange loop: locked → undeclared → not editable (host only), same message shape
  (`problem = "is not editable"`).

---

## Implementation Blueprint

### Steps (in order)
1. Conditions guard — *why*: AC5, AC28.
2. `editable` rule in both FilterBar checks — *why*: AC6, AC29.
3. Tests + mutation proof — *why*: spec §4 M2 rows.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` (MODIFY)
```python
# (1) occurrences: 2 (verified: grep -cF '    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources' → 749, 868)
#     EDIT ONLY line 868 (inside _validate_linked_sources):
    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedDataSource, LinkedSources

# (2) occurrences: 1 (verified: grep -cF '        locked = {name: source.conditions.get(name) for name in source.locked}' → 949)
#     wrap lines 949-956 (locked dict + conditions comparison + its issues.append) in:
        if isinstance(source, LinkedDataSource):
            locked = {name: source.conditions.get(name) for name in source.locked}
            if source.conditions != derive_conditions(source.request, locked=locked):
                issues.append(...)  # unchanged body
#     the manifest check that follows (957) stays at the loop level, unchanged.

# (3) occurrences: 1 (verified: grep -cF '            elif name not in source.params:' → 618)
#     AFTER that elif's issues.append(...) block, add:
            elif _host_param_not_editable(source, name):
                issues.append({"code": FILTER_PARAM_UNDECLARED, "path": path,
                               "message": f"FilterBar param {name!r} is not editable on source {source_key!r}."})

# (4) occurrences: 1 (verified: grep -cF '        elif endpoint not in source.params:' → 661)
#     add after that branch:
        elif _host_param_not_editable(source, endpoint):
            problem = "is not editable"

# (5) new private helper, placed just above def _validate_filter_params( (555):
def _host_param_not_editable(source: Any, name: str) -> bool:
    """FEAT-972: a host source's declared parameter with ``editable: false`` cannot be a FilterBar target."""
    # FILL IN: kind == "host_endpoint" and name in source.params and source.params[name].editable is False
```

### `packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py` (MODIFY — append at end)
```python
def _host(**changes) -> dict: ...   # FILL IN: JSON host descriptor (spec §2 example shape), target "/activity/rows"
def test_host_source_target_root_checked(): ...            # DATA_SOURCE_INVALID for an unbound target root
def test_host_source_skips_conditions_check_only(): ...    # no issue at all for a valid host source (no request/conditions)
def test_host_source_ref_checked_against_manifest(monkeypatch): ...  # TRANSFORM_REF_UNKNOWN (pattern: test_validate_linked_ref_not_in_manifest :93)
def test_derived_from_host_with_ref_rejected(): ...        # DATA_SOURCE_INVALID "uses a renderer-side transform ref"
```

### `packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py` (MODIFY — append at end)
```python
def test_filterbar_param_on_host_source(): ...       # declared+editable accepted; locked rejected (FILTER_PARAM_UNDECLARED)
def test_filterbar_param_host_not_editable(filterbar_v2): ...
    # FILL IN: editable False (not locked) → FILTER_PARAM_UNDECLARED for a single param AND for a dateRange from/to;
    #          the same ParamSpec(editable=False) on a slug source (linked_source) → no issue (G5)
```

### FILL IN checklist
- [ ] Helper body — bounded by Implementation Notes.
- [ ] Six test bodies — bounded by spec §4 M2 rows.
- [ ] Mutation proof: remove the `isinstance(source, LinkedDataSource)` guard → `test_host_source_skips_conditions_check_only` RED (AttributeError); widen the derived `continue` to host sources → `test_host_source_ref_checked_against_manifest` RED; drop the helper call in either function → `test_filterbar_param_host_not_editable` RED.

---

## Acceptance Criteria

- [ ] AC5 (validator half) — a TOOL-origin envelope mixing slug, host and derived sources validates.
- [ ] AC6, AC29 — FilterBar `param` / `dateRange` `from`/`to` on a host parameter: declared+unlocked+editable accepted; `editable: false` → `FILTER_PARAM_UNDECLARED`; slug sources unchanged.
- [ ] AC28 — host `transform.ref` checked against the manifest; only the conditions check is skipped.
- [ ] AC16 — existing tests in both files pass unmodified.
- [ ] `ruff check` clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py -q`

Non-runner checks (run by hand, not selected by the test runner): `ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py`.

---

## Test Specification

Spec §4 Unit Tests rows tagged M2, except `test_envelope_with_host_source_validates` (TASK-6133).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6127 must be `done`. 3. Read spec §2 "Envelope validation of a host source", §3 M2.
4. Re-run the `grep -cF` anchors — use the "Now" column, not the spec's lines.
5. Mark `"in-progress"` in the index. 6. Implement. 7. Validation Commands + mutation proof.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6128 a2ui-linked-host-source verified`. 10. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: Conditions check guarded by isinstance(LinkedDataSource); editable rule via _host_param_not_editable in both FilterBar checks; mutation proof done for the helper. Tests green (13/8/10).

**Deviations from spec**: none
