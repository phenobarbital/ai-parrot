# TASK-5979: Open the phase-1 gate: ENABLED_FEATURES = {cross-filter}, regenerate artifact, re-vendor (M8)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5974, TASK-5975, TASK-5976, TASK-5977, TASK-5978
**Assigned-to**: unassigned

---

## Context

R3-4 / R7 / Module 8: merging Modules 1–7 must never offer the agent a capability the renderer does not have, so the gate ships closed and this separate task opens it. Report-builder's mirror reads the gate from the re-vendored artifact.

---

## Scope

**Ladder**: R6 · reuses `ENABLED_FEATURES` (TASK-5962), `revendor.py` (TASK-5975) · est. ~10 LOC

- Confirm the precondition (svelte FEAT-1075 M1–M8 and M10 merged) and record the svelte dev SHA in the Completion Note; if not met, stop and mark the task blocked.
- Set `ENABLED_FEATURES = frozenset({"cross-filter"})` in `_interactions.py`.
- Flip `test_gate_starts_closed` (TASK-5962) to assert the open state in the same commit; run the phase-1 tests without the `phase1` fixture.
- Regenerate `parrot_catalog.json` and `version.lock` (`export --write`); bump `PARROT_CATALOG_VERSION` only if the lock rule demands it; re-render the fixtures (`revendor.py --render-fixtures`).
- Run `measure_first_shot.py` against a real client and record the numbers; if attempt-1 validity of interaction surfaces is < 70 % revise the guide before merging.
- Run `revendor.py --target svelte` and `--target report-builder --subdir reportbuilder/schemas/a2ui_catalog/` into scratch checkouts to prove they work (committing in those repos is their own PR).

**NOT in scope**:
- Committing in navigator-svelte / report-builder
- Opening any feature other than `cross-filter`

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constant |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | flip the gate test |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated, gate open |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json` | MODIFY | per-phase `degrades` for the open gate |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | state that the gate is now open (it said 'starts closed') |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py (TASK-5962)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py: `ENABLED_FEATURES: frozenset[str] = frozenset()` (anchor occurrences: 1)
# regenerate: python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json
```

### Does NOT Exist
- ~~opening the gate in any earlier task~~ — forbidden: only this task flips it
- ~~a gate flag in the artifact document~~ — the schema allows no extra key; the gate is the artifact's exported contents

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json", "action": "MODIFY"},
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": [

  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
0. After the flip also run the drift suites (`test_export_artifact.py`, `test_guide.py`, `conformance/test_agent_output_golden.py`) by hand: they are other tasks' files, so they are not listed as this task's Validation Commands.
1. Check the external precondition first — because opening early teaches the agent dead widgets.
2. Flip the constant and the closed-gate test together.
3. Regenerate artifact, lock and fixtures.
4. Measure first-shot rate; record numbers.
5. Prove both `--target`s on scratch trees.

### File packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py (MODIFY)
# occurrences: 1 (grep -c 'ENABLED_FEATURES: frozenset\[str\] = frozenset()' packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py): -> `frozenset({"cross-filter"})`.
### File packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py (MODIFY)
# FILL IN: `test_gate_starts_closed` -> `test_phase1_gate_open` asserting {"cross-filter"} — bounded by AC15.
### Generated files
# regenerate artifact + lock + fixtures with the commands in Scope; commit with the code.

**FILL IN checklist**
- [ ] precondition SHA recorded
- [ ] first-shot numbers recorded
- [ ] regenerated files committed

---

## Acceptance Criteria

- [ ] Svelte FEAT-1075 M1–M8 (and M10) merged: SHA recorded.
- [ ] `ENABLED_FEATURES == {'cross-filter'}`; the artifact exports exactly `setFilter` and `clear` and `interactions`/`aggregate`; drift tests green.
- [ ] Attempt-1 validity of interaction surfaces ≥ 70 % or the guide revised.
- [ ] `revendor.py --target svelte|report-builder` succeed on scratch trees; E1 is byte-identical as `interactions-agent-authored.json`.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`

---

## Test Specification

```python
def test_phase1_gate_open():
    assert ix.ENABLED_FEATURES == frozenset({"cross-filter"}) and ix.shipped_reactions() == {"setFilter", "clear"}
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5979 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: 
**Date**: 
**Notes**: 

**Deviations from spec**: none
