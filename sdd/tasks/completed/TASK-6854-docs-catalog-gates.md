# TASK-6854: Documentation — thermometer-targets and category-tiles in the A2UI wiki

**Feature**: FEAT-1091 — A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary
**Spec**: `sdd/specs/a2ui-catalog-epson-executive-summary.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6850, TASK-6851, TASK-6852
**Assigned-to**: unassigned

---

## Context

Spec §10.

---

## Scope

**Ladder**: R6 · reuses wiki/outputs/a2ui-system-a-and-interactions.md · est. 40 lines

- A section per gate: props, tiles click exception, release 1.9.0.

**NOT in scope**: code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | two sections |

---

## Codebase Contract (Anti-Hallucination)

Verified on `integ/epson-a2ui-parrot` @ `ff7068e4e7`.

### Verified Imports
```python
# none
```

### Existing Signatures to Use
```python
# see TASK-6850..6570
```

### Does NOT Exist
- none

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/outputs/a2ui-system-a-and-interactions.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Gate mechanics exactly as FEAT-984 (`micro-charts`) and FEAT-985 (`dashboard-parity`).
- Never edit `spec/parrot_catalog.json` by hand; only `export.py --write` (TASK-6853).
- No colour values in the new props (DECISION-COLORES); icon names only.
- Run only this task's own test files (no full suite).

---

## Implementation Blueprint

### Steps (in order)
1. Write the sections.
2. Docs check.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
Append two subsections under the gates/props part of the page.

### FILL IN checklist
- [ ] no hex in examples

---

## Acceptance Criteria

- [ ] Both gates documented.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-catalog-epson-executive-summary.spec.md --root .`

---

## Test Specification

```python
# no tests
```

---

## Agent Instructions

1. Work in the feature worktree, never on `integ/epson-a2ui-parrot`.
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-epson-executive-summary.json`.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6854 a2ui-catalog-epson-executive-summary verified` and fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder unreachable at launch)
**Date**: 2026-12-28
**Notes**: Two subsections (thermometer-targets, category-tiles incl. the tiles pointClick exception and release 1.9.0 note) added before "Usage Examples" in the A2UI wiki page. No hex values. `parrot sdd techwiki check` → "Docs: required — ok".

**Deviations from spec**: none
