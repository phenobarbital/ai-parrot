# TASK-6968: Round-trip generated hashes and pack metadata

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. The loader currently reconstructs known fields, so a save alone would lose ownership on reinstall.

Independent work on packages/ai-parrot/src/parrot/sdd/installer.py using the approved M7 contract.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Extend schema-one receipt defaults and reconstruction.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Extend schema-one receipt defaults and reconstruction |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from typing import Any
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:285` · `_empty_receipt` · `def _empty_receipt() -> dict[str, Any]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:289` · `load_receipt` · `def load_receipt(root: Path) -> dict[str, Any]:`

### Does NOT Exist

- No generated or packs keys are retained today. No new FileState or schema version is needed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/installer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_empty_receipt",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#load_receipt"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

### Steps (in order)

1. Add empty mappings without bumping the schema to keep old receipts readable.
2. Preserve valid stored mappings through the existing sorted serializer. Check absent and malformed input falls back safely, and verify a round trip before wiring generation.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/installer.py:285` · occurrences: 1 (verified with `grep -Fc` for ``def _empty_receipt() -> dict[str, Any]:``).
- `packages/ai-parrot/src/parrot/sdd/installer.py:289` · occurrences: 1 (verified with `grep -Fc` for ``def load_receipt(root: Path) -> dict[str, Any]:``).

```python
# _empty_receipt: include "generated": {}, "packs": {} in the existing return mapping.
# load_receipt: before returning the reconstructed receipt
for key in ("generated", "packs"):
    value = data.get(key)
    receipt[key] = dict(value) if isinstance(value, dict) else {}
# FILL IN: preserve existing optional fields and legacy failure handling.
```

**Why** — The loader currently reconstructs known fields, so a save alone would lose ownership on reinstall.

### FILL IN checklist

- [ ] `installer.py` — Extend schema-one receipt defaults and reconstruction. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC14, AC18, AC40

- [ ] Empty and old schema-one receipts default both new maps to empty. Valid recorded values and prior optional metadata survive load, save and reload.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_reinstall_is_idempotent -q`

## Test Specification

Preserve valid stored mappings through the existing sorted serializer. Check absent and malformed input falls back safely, and verify a round trip before wiring generation.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6968
- Feature: memory-design-standing
- Implementation SHA: 490c4de8bd9c3ed68c07e2412368a59ca3763def
- Closed at (UTC): 2026-12-31T20:05:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: unknown · Tokens: n/a |
