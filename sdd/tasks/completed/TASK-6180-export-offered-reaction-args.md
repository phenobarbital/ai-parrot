# TASK-6180: M1 export half: export phase-aware reaction args, drop back.widget from the artifact (version-sequenced)

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: blocked-external
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6176, TASK-6179
**Assigned-to**: unassigned

> **BLOCKED-EXTERNAL**: catalog version sequencing — decided by the maintainers after the parallel build; this task changes the committed artifact (back loses `widget`, the always-on back guide line changes) and needs a catalog version bump + re-export.

---

## Context

Spec §2 D4, §3 Module 1 export half, Q5. `export.py` emits `offered_reaction_args(name)` instead of the static `args_schema`; the always-on `back` guide line drops `{widget?}` while `drill` is closed; artifact and `version.lock` regenerated at the version the maintainers picks.

---

## Scope

- `export.py:324` → `offered_reaction_args(fn_definition.name)` for Parrot reactions.
- `guide.py:43`: phase-dependent `back` text (`{widget?}` only with drill).
- Bump `PARROT_CATALOG_VERSION`, regenerate `parrot/spec/parrot_catalog.json` + `version.lock`, update `test_export_artifact.py`.

**NOT in scope**: opening any gate.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` | MODIFY | emit offered_reaction_args |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | phase-dependent back line |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | version bump (value decided by the maintainers) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated artifact |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated lock |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | version + back args assertions |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot._interactions import DEFINED_REACTIONS, offered_schema, shipped_reactions   # export.py:284-288 (add offered_reaction_args)
```

### Existing Signatures to Use
```python
# export.py
            fn_definition.args_schema,   # :324 (occ 1)
# base.py:56  PARROT_CATALOG_VERSION: Final[str] = "1.7.0"
# test_export_artifact.py:49  assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.7.0"
```

### Does NOT Exist
- ~~hand-editing parrot_catalog.json~~ — regenerate with `python -m parrot.outputs.a2ui.catalog.export`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_catalog_definition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_reaction_args"
  ]
}
```

---

## Implementation Notes

- Version value and batching with other features' exports are the maintainers' decision; do not start before the unblock note.

---

## Implementation Blueprint

### Steps (in order)
1. Wait for the unblock note.
2. Switch the export and the back line.
3. Bump, regenerate, update the lock test.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` (MODIFY)
```python
# occurrences: 1 — :324 `            fn_definition.args_schema,`  REPLACE with:
            offered_reaction_args(fn_definition.name) if fn_definition.name in DEFINED_REACTIONS else fn_definition.args_schema,
```

### FILL IN checklist
- [ ] version value — the maintainers
- [ ] back line text — D4

---

## Acceptance Criteria

- [ ] The artifact's `back` args have no `widget`; `test_export_artifact.py` green at the new version.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
# test_export_artifact.py: assert 'widget' not in document['functions']['back'] args schema (FILL IN)
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6180 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: Claude (a2ui-catalog 1.8.0 release)
**Date**: 2026-12-06
**Notes**: export.py now emits `offered_reaction_args` for reaction functions (clear.scope gains selection/drill; back.widget present with drill open); artifact regenerated in the 1.8.0 export. Guide `back` line unchanged (drill is open, so `{widget?}` is correct). Waiver: the first-shot measurement prerequisite (attempt-1 rate >= 70 %) is WAIVED by the maintainers, 2026-12-06 (it was designed for a Gemini Flash agent that is no longer the target).

**Deviations from spec**: none
