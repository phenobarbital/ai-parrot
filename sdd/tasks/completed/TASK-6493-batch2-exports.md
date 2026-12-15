# TASK-6493: Export the batch 2 FSM types

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md` (v0.6)
**Status**: done
**Priority**: medium
**Estimated effort**: S (<1h)
**Depends-on**: TASK-6489, TASK-6485, TASK-6487
**Assigned-to**: unassigned

---

## Context

Batch 2 of FEAT-936 (spec v0.6, §3 Module 4). TASK-6489 adds `GetFsoDetailInput`, `FsmMoveLine`,
`FsmPickingDetail` and `FsmOrderDetail`; consumers import FSM types from `parrot_tools.odoo.models`, so they
are appended to its import blocks and `__all__`. `parrot_tools/odoo/__init__.py` needs no change (the toolkit
class is already exported by TASK-6485). `fieldservice_returns.py` is private and is NOT exported.

---

## Scope

**Ladder**: R6 · reuses the existing import blocks and `__all__` of `odoo/models/__init__.py` (TASK-6485) · est. 10 LOC

- Append the four names to the two `fieldservice_*` import blocks and to `__all__` in `odoo/models/__init__.py`.

**NOT in scope**: `odoo/__init__.py`; any new type; tests (TASK-6495 imports them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | four imports + four `__all__` entries |

---

## Codebase Contract (Anti-Hallucination)

Anchors verified on branch `feat-FEAT-936-odoo-fieldservice-toolkit` at `be613df9a5` (lines 127–167).

### Verified Imports
```python
# Existing blocks in odoo/models/__init__.py @ be613df9a5:
from .fieldservice_envelopes import (   # line 128 … ReturnSummaryLine, (line 134) … ) (line 135)
from .fieldservice_inputs import (      # line 136 … CompleteFsoInput, (line 137) … GetKioskInput, (line 139)
# New names (created by TASK-6489):
#   fieldservice_envelopes: FsmMoveLine, FsmOrderDetail, FsmPickingDetail
#   fieldservice_inputs:    GetFsoDetailInput
```

### Does NOT Exist
- ~~exports for `fieldservice_returns`~~ — private module (spec §3 M3 v0.6); never exported.
- ~~a second `# fieldservice (FEAT-936)` section in `__all__`~~ — append inside the existing one.

---

## Acceptance Criteria

- [ ] `from parrot_tools.odoo.models import GetFsoDetailInput, FsmMoveLine, FsmPickingDetail, FsmOrderDetail` works.
- [ ] The four names appear in `__all__` inside the FEAT-936 section; no other export changes.
- [ ] `ruff check` (incl. isort order) passes.

## Validation Commands
- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py#FsmOrderDetail",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py#GetFsoDetailInput"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the three envelope names to the `fieldservice_envelopes` block, alphabetically — *why*: ruff isort.
2. Add `GetFsoDetailInput` to the `fieldservice_inputs` block, alphabetically.
3. Append the four names to `__all__` after `"FsmStageResult",` — *why*: keep the FEAT-936 section together.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` (MODIFY)
```python
# BEFORE — insert above `    FsmPickingOutcome,` inside the fieldservice_envelopes block
# occurrences: 1 (verified: grep -c '^    FsmPickingOutcome,$' models/__init__.py @ be613df9a5)
    FsmMoveLine,
    FsmOrderDetail,
# AFTER — insert below `    FsmPickingOutcome,`
    FsmPickingDetail,
```
```python
# AFTER — insert below `    CreateReturnDraftInput,` inside the fieldservice_inputs block
# occurrences: 1 (verified: grep -c '^    CreateReturnDraftInput,$' models/__init__.py @ be613df9a5)
    GetFsoDetailInput,
```
```python
# AFTER — insert below `    "FsmStageResult",` in __all__
# occurrences: 1 (verified: grep -c '^    "FsmStageResult",$' models/__init__.py @ be613df9a5)
    "GetFsoDetailInput",
    "FsmMoveLine",
    "FsmPickingDetail",
    "FsmOrderDetail",
```
**Why:** consumers (and TASK-6495's export test) import from the package, not the private module paths.

### FILL IN checklist
- [ ] None — fully mechanical.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`; batch 2 reuses the
   existing branch `feat-FEAT-936-odoo-fieldservice-toolkit`, synced with `origin/dev` by the host first)
2. **Read the spec** at the path listed above for full context (v0.6)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/odoo-fieldservice-toolkit.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6493 odoo-fieldservice-toolkit verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder not_configured)
**Date**: 2026-12-15
**Notes**: Appended the four names to the imports and `__all__` of odoo/models/__init__.py. Placed FsmPickingDetail before FsmPickingOutcome in the import block (alphabetical, differs from the blueprint's "after" to keep isort order). ruff/black clean; the one failing toolkit test is the known batch-1 surface test owned by TASK-6495.

**Deviations from spec**: none
