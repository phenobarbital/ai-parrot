# TASK-6485: Export OdooFieldServiceToolkit and the FSM types

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6481, TASK-6482
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. Appends the toolkit to `parrot_tools.odoo` and the 17 FSM types to
`parrot_tools.odoo.models`, keeping every existing generic and Helpdesk export. Only the class and the
model modules need to exist (TASK-6481/6482), so this runs in parallel with the summary and write tasks.

---

## Scope

**Ladder**: R6 · reuses the existing import blocks and `__all__` lists (spec §6 Edit Sites: `odoo/__init__.py:29`, `:31`; `odoo/models/__init__.py:93`, `:128`) · est. 35 LOC

- Import `OdooFieldServiceToolkit` after `from .helpdesk import OdooHelpdeskToolkit`; add it to `__all__`.
- Import the 17 FSM types after the `helpdesk_inputs` import block in `models/__init__.py`; add them to `__all__`.

**NOT in scope**: any behavior change; removing or reordering existing exports.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py` | MODIFY | Export the toolkit |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | Export the 17 FSM types |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .fieldservice import OdooFieldServiceToolkit  # created by TASK-6482
from .fieldservice_entities import FsmLocation, FsmOrder  # created by TASK-6481 (relative inside models/)
from .fieldservice_inputs import (CompleteFsoInput, CreateReturnDraftInput, GetKioskInput, GetLoadingSummaryInput,
    GetReturnSummaryInput, GetTodayFsosInput, ReturnLine, ValidateLoadingPickInput, ValidateReturnsInput)  # TASK-6481
from .fieldservice_envelopes import (FsmPickingOutcome, FsmReturnDraftResult, FsmStageResult, FsmValidationResult,
    LoadingSummaryLine, ReturnSummaryLine)  # TASK-6481
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py
from .helpdesk import OdooHelpdeskToolkit  # line 29 — occurrences: 1
__all__ = [                                 # line 31 — occurrences: 1 (first entry "OdooToolkit")

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py
from .helpdesk_inputs import (  # line 93 — occurrences: 1; block closes with ")" at line 126
__all__ = [                     # line 128 — occurrences: 1 (first entries "# entities", "Many2one")
```

### Does NOT Exist
- ~~a `parrot.tools.odoo` concrete import path~~ — never import concrete tools from there (spec §6).
- ~~an `__all__` builder helper~~ — edit the literal lists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Append only. A changed or reordered existing line is a regression (AC14).
- The hashes below were taken at `/sdd-task` time (`e2d29eba6b`). If they differ when you start, re-read the
  anchors (their counts must still be 1) and apply the same edit.

---

## Implementation Blueprint

### Steps (in order)
1. Edit `odoo/__init__.py` at both anchors — *why*: AC1 import path.
2. Edit `models/__init__.py` after the `helpdesk_inputs` block and at `__all__` — *why*: AC3.
3. Run the import check in the Acceptance Criteria; `ruff check` both files.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .helpdesk import OdooHelpdeskToolkit' packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py)
# AFTER — insert below `from .helpdesk import OdooHelpdeskToolkit` (verified: odoo/__init__.py:29)
from .fieldservice import OdooFieldServiceToolkit
```
```python
# occurrences: 1 (verified: grep -c '__all__ = \[' packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py)
# AFTER — insert below the existing line `    "OdooHelpdeskToolkit",` inside __all__ (verified: odoo/__init__.py:33)
    "OdooFieldServiceToolkit",
```
**Why**: the same pattern as the Helpdesk sibling.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .helpdesk_inputs import (' packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py)
# AFTER — insert below the ")" that closes the helpdesk_inputs block (verified: models/__init__.py:126)
from .fieldservice_entities import FsmLocation, FsmOrder
from .fieldservice_envelopes import (
    FsmPickingOutcome,
    FsmReturnDraftResult,
    FsmStageResult,
    FsmValidationResult,
    LoadingSummaryLine,
    ReturnSummaryLine,
)
from .fieldservice_inputs import (
    CompleteFsoInput,
    CreateReturnDraftInput,
    GetKioskInput,
    GetLoadingSummaryInput,
    GetReturnSummaryInput,
    GetTodayFsosInput,
    ReturnLine,
    ValidateLoadingPickInput,
    ValidateReturnsInput,
)
```
```python
# occurrences: 1 (verified: grep -c '__all__ = \[' packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py)
# AFTER — insert directly below `__all__ = [` (verified: models/__init__.py:128)
    # fieldservice (FEAT-936)
    "FsmOrder",
    "FsmLocation",
    "ReturnLine",
    "GetTodayFsosInput",
    "GetLoadingSummaryInput",
    "GetKioskInput",
    "CreateReturnDraftInput",
    "ValidateLoadingPickInput",
    "ValidateReturnsInput",
    "GetReturnSummaryInput",
    "CompleteFsoInput",
    "LoadingSummaryLine",
    "ReturnSummaryLine",
    "FsmReturnDraftResult",
    "FsmPickingOutcome",
    "FsmValidationResult",
    "FsmStageResult",
```
**Why**: 17 names, exactly the M4 skeleton list.

### FILL IN checklist
- [ ] none — mechanical edit; confirm the anchors still have count 1

---

## Acceptance Criteria

- [ ] `from parrot_tools.odoo import OdooFieldServiceToolkit, OdooHelpdeskToolkit, OdooToolkit` works.
- [ ] `from parrot_tools.odoo.models import FsmOrder, FsmStageResult, ValidateReturnsInput, StockPicking` works.
- [ ] Every name that was in either `__all__` before is still there.
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_odoo_helpdesk_models.py -q`
- `pytest packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py -q`

---

## Test Specification

`test_fieldservice_surface_and_exports` (TASK-6487) asserts the new names are importable.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; never change a fixed signature or path
7. **Verify** the acceptance criteria — run the Validation Commands
8. **Commit the code** — only the files this task lists
9. **Close** with `parrot sdd task close TASK-6485 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: Anchors re-verified (count 1 each) and edits appended only: one import + one `__all__` entry in
`odoo/__init__.py`; three import blocks + 17 `__all__` names in `models/__init__.py` (the `__all__` block starts with
a `# fieldservice (FEAT-936)` group, as in the blueprint). Every name in both `__all__` lists resolves; no duplicates.
Validation: helpdesk models + toolkit suites 47 passed; ruff clean.

**Deviations from spec**: none
