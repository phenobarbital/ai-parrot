# TASK-6150: Open the `nested-grouping` gate (M1)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6149
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Context

Spec D2 and M1. the legacy-report author groups 3–4 levels (troc-0 Division › Program). navigator-svelte FEAT-1081 (PR #2479) renders up
to 4 levels in `groupRows`. **Readiness gate (operator)**: launch this task only after PR #2479 is merged into
navigator-svelte `dev`; the launch brief gives the merge commit, which goes into the Completion Note (FEAT-950 TASK-5994
pattern). If the brief does not carry it, STOP and report — do not open the gate.

## Scope

- Add `"nested-grouping"` to `ENABLED_FEATURES` (add-only; keep `cross-filter`, `filterbar-v2`).
- Flip the tests that pin the closed state: `T/catalog/test_interactions.py:94` (`maxItems == 2` under a monkeypatched
  empty gate stays; add an assertion that the real gate now offers 4), `T/catalog/test_conformance_props.py:104-109`
  (3 levels kept with the real gate; 5 truncated to 4; the 2-level truncation now needs a monkeypatched closed gate).
- `test_guide.py`: `nested_grouped_table_3` is now printed in the default guide; assert it, and assert
  `len(build_guide()) <= GUIDE_MAX_CHARS` still holds (it is ~7.7k today).
- `export --write` (the offered schema is not in the artifact, but run `--check`; write only if it drifts).

**NOT in scope**: `ratio-subtotals`, `grouped-interactions` (stay closed); renderer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | open the gate |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | open-state assertions |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | MODIFY | truncation under the open gate |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | 3-level example in default guide |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix   # verified: tests use `ix` (T/catalog/test_interactions.py)
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide   # verified: CAT/parrot/guide.py
```

### Existing Signatures to Use
```python
# CAT/parrot/_interactions.py:36-37
# # Phase gate (R3-4). FEAT-967 TASK-6098 opened "filterbar-v2"; FEAT-950 TASK-5979 ADDS "cross-filter" (never replaces the set).
# ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2"})      (occurrences: 1)
# CAT/parrot/_interactions.py:51-53 def max_group_levels() -> int: 4 if "nested-grouping" in ENABLED_FEATURES else 2
# T/catalog/test_interactions.py:94  assert ix.offered_schema("DataTable", src)["properties"]["groupBy"]["maxItems"] == 2 (after monkeypatch to frozenset())
# T/catalog/test_conformance_props.py:104-109 test_groupby_truncated_to_levels(monkeypatch)
# T/catalog/test_guide.py:32-37 closed-gate guide test (monkeypatched; must stay green)
```

### Does NOT Exist
- ~~a `max_group_levels` setting~~ — the cap is 4 by construction (`datatable.py:64`).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#max_group_levels"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Confirm the launch brief names the #2479 merge commit — *why*: D1, renderer first.
2. Open the gate — *why*: one add-only line, like FEAT-967 TASK-6098.
3. Flip the tests; keep every closed-state test via monkeypatch; mutation: remove the flag → the open tests go red.

### `CAT/parrot/_interactions.py` (MODIFY)
```python
# REPLACE lines 36-37 (occurrences: 1):
# Phase gate (R3-4). FEAT-977 TASK-6150 opened "nested-grouping"; FEAT-967 TASK-6098 opened "filterbar-v2";
# FEAT-950 TASK-5979 ADDS "cross-filter" (never replaces the set).
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping"})
```

### FILL IN checklist
- [ ] Test edits listed in Scope; each mutation-checked.

## Acceptance Criteria
- [ ] Real gate offers `groupBy.maxItems == 4`; 3 levels validate; 5 truncate to 4; closed-state tests still pass.
- [ ] Guide within budget in every phase; Completion Note records the #2479 merge commit.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py -q`

## Agent Instructions
Close with `parrot sdd task close TASK-6150 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Readiness gate: navigator-svelte PR #2479 (FEAT-1081) merged into svelte dev, merge commit ec82a7801 (from the operator's part-2 brief). ENABLED_FEATURES is now {cross-filter, filterbar-v2, nested-grouping} (add-only); ratio-subtotals and grouped-interactions remain closed. Unlike the task text expected, export --check DID drift (the exported DataTable groupBy maxItems follows the gate), so the artifact/lock were regenerated with export --write. Flipped pins: test_interactions (gate equality in two tests; real gate offers maxItems 4, via monkeypatch.undo), test_conformance_props (3 levels kept, 5 truncated to 4, closed gate truncates to 2), test_guide (default guide prints nested_grouped_table_3, within budget). Whole a2ui catalog dir + parity: 471 passed, 3 xfailed (includes test_filterbar_gate). Mutation (remove nested-grouping): 7 tests red; restored.
