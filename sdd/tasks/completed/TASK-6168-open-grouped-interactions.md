# TASK-6168: Open the `grouped-interactions` gate (M4b)

**Feature**: FEAT-984 — A2UI catalog — micro-chart variants, YoY pivot and the FEAT-977 gate openings
**Spec**: `sdd/specs/a2ui-catalog-micro-charts.spec.md`
**Status**: blocked-external
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6167
**Assigned-to**: unassigned

> **BLOCKED (external)** — catalog version sequencing, decided by the maintainers after the parallel build. Opening a gate changes
> the OFFERED schema, so the committed artifact must be re-exported under a new catalog version (TASK-6170); the maintainers
> decides tomorrow which gates open in which version. Additionally waits for navigator-svelte FEAT-1094 to merge.

---

## Context

Spec D4 / M4b. The `indicator` format and grouped `rowClick` shipped closed in catalog 1.5.0 (FEAT-977 D8). navigator-svelte FEAT-1094 draws ▲/▼ on leaf rows and emits grouped `rowClick` with the group keys.

---

## Scope

- Add `"grouped-interactions"` to `ENABLED_FEATURES` (`_interactions.py:39`) — extend the frozenset, never replace it.
- Update the comment block above it (`_interactions.py:36-38`) with the navigator-svelte PR that unblocked it
  (spec AC4; the PR number is known only when FEAT-1094 merges).
- Flip the production-state assertion in `test_grouped_interactions.py` (`test_gate_constant_and_production_state` asserts the gate is
  closed today) to assert it is open.
- Confirm pivot and server-paged tables still reject `rowClick` (spec AC3) — `_conformance.py:606-608` keeps
  `pivot` out; no code change expected.
- Re-measure the guide with the gate open in production: `len(build_guide()) <= GUIDE_MAX_CHARS` (never raise it).

**NOT in scope**: the version bump, `export --write` and the artifact presence assertions in `test_export_artifact.py`
(all TASK-6170). Until TASK-6170 runs, `test_committed_artifact_is_fresh` is expected to be red — run this task and
TASK-6170 back to back in the sequence the maintainers decides.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | add `"grouped-interactions"` to `ENABLED_FEATURES` + comment |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py` | MODIFY | production state flips to open |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `origin/dev` `92f9717643` (2026-12-06).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix   # test_grouped_interactions.py:12
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide   # test_guide.py:12
```

### Existing Signatures to Use
```python
# .../catalog/parrot/_interactions.py:36-39
# Phase gate (R3-4). FEAT-977 TASK-6150 opened "nested-grouping"; FEAT-967 TASK-6098 opened "filterbar-v2";
# FEAT-950 TASK-5979 ADDS "cross-filter" (never replaces the set). "overlays" opened after navigator-svelte FEAT-1083 (#2484)
# shipped the overlay chain (openOverlay/back, DataTable cellClick, Map featureClick/blankClick).
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})
GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"   # line 63

# packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py
def test_gate_constant_and_production_state():          # line 38
    assert ix.GROUPED_INTERACTIONS == "grouped-interactions" and "grouped-interactions" not in ix.ENABLED_FEATURES
```
Other tests in `test_grouped_interactions.py` set `ENABLED_FEATURES` explicitly with `monkeypatch` and keep passing unchanged.

### Does NOT Exist
- ~~a per-gate config file or env flag~~ — the gate is only the `ENABLED_FEATURES` frozenset.
- ~~`enable_feature()` / `open_gate()` helpers~~ — edit the literal set.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Parallel feature work may have changed the `ENABLED_FEATURES` literal by the time this is unblocked; re-read it and
  add to whatever set is there.
- Spec §7: if the parallel `a2ui-catalog-drill-navigation` feature defines its own grouped click, both must keep
  FEAT-977 D8's `/$event/row` contract (group columns down to the clicked level). Check before opening.

---

## Implementation Blueprint

### Steps (in order)
1. Confirm FEAT-1094 merged and note its PR number — *why*: AC4 names it in the comment.
2. Add the gate to the set and extend the comment — *why*: D4.
3. Flip the production-state assertion; run the Validation Commands — *why*: the test pins today's closed state.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'ENABLED_FEATURES: frozenset' _interactions.py)
# REPLACE line 39 (keep every gate already in the set at unblock time)
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "grouped-interactions"})
# FILL IN: append to the comment above: '"grouped-interactions" opened after navigator-svelte FEAT-1094 (#<PR>) shipped the indicator format and grouped rowClick.'
#          — bounded by spec AC4
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_gate_constant_and_production_state' test_grouped_interactions.py)
# REPLACE the body of test_gate_constant_and_production_state (line 38)
    assert ix.GROUPED_INTERACTIONS == "grouped-interactions" and "grouped-interactions" in ix.ENABLED_FEATURES
```

### FILL IN checklist
- [ ] comment names the navigator-svelte PR — bounded by AC4

---

## Acceptance Criteria

- [ ] `"grouped-interactions"` is in `ENABLED_FEATURES`; the comment names the navigator-svelte PR (spec AC4).
- [ ] `test_grouped_interactions.py` passes; guide ≤ `GUIDE_MAX_CHARS` (spec AC5).
- [ ] The artifact and version are NOT touched here (TASK-6170).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py -q`

---

## Test Specification

Only the production-state flip above; the open/closed behaviour tests already exist and set the gate explicitly.

---

## Agent Instructions

Do not start while the index status is `blocked-external`. When the maintainers unblocks it: work in the feature worktree,
implement from the blueprint, run the Validation Commands, commit only the listed files, then
`parrot sdd task close TASK-6168 a2ui-catalog-micro-charts verified`.

---

## Completion Note

**Completed by**: Claude (a2ui-catalog 1.8.0 release)
**Date**: 2026-12-06
**Notes**: Opened the `grouped-interactions` gate in `ENABLED_FEATURES` as part of the single parrot-catalog 1.8.0 release (one export, all gates open). Waiver: the first-shot measurement prerequisite (attempt-1 rate >= 70 %) is WAIVED by the maintainers, 2026-12-06 (it was designed for a Gemini Flash agent that is no longer the target).

**Deviations from spec**: none
