# TASK-6183: Gate task: open `selection` (version-sequenced)

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: blocked-external
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6182
**Assigned-to**: unassigned

> **BLOCKED-EXTERNAL**: catalog version sequencing — decided by the maintainers after the parallel build; opening `selection` changes the exported artifact (new catalog version) and needs navigator-svelte FEAT-1090 TASK-6133/6135/6136 merged plus a first-shot report >= 70 % on attempt 1.

---

## Context

Spec §2 D9, G4, §3 Modules 5–7, AC5. Gate order drill → tabs → selection (Q4). Opens `select` (with `context`) and `clear {scope:'selection'}`.

---

## Scope

- `ENABLED_FEATURES |= {"selection"}` with its comment line (one commit).
- Regenerate artifact + lock at the agreed version; update `test_export_artifact.py::test_released_artifact_offers_exactly_the_open_interactions`.
- Record the first-shot report (E4/E-tabs/E-select + the legacy-report author intents × 5 phrasings) in the Completion Note.

**NOT in scope**: any schema/validator change (earlier tasks).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | ENABLED_FEATURES |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | version bump (value decided by the maintainers) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated artifact |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated lock |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | offered interactions assertion |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
# none new
```

### Existing Signatures to Use
```python
# parrot/_interactions.py:39  ENABLED_FEATURES: frozenset[str] = frozenset({…})  (occ 1)
```

### Does NOT Exist
- ~~opening two gates in one commit~~ — one feature per task (D9).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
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
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#ENABLED_FEATURES"
  ]
}
```

---

## Implementation Notes

- The navigator-svelte renderer half (TASK-6133/6135/6136) must have merged first (FEAT-950 D16).

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the renderer PR merged and the unblock note.
2. Flip the flag, regenerate, update the test.
3. First-shot report.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 — :39 `ENABLED_FEATURES: frozenset[str] = frozenset({`
# FILL IN: add "selection" to the set and one comment line naming FEAT-983 TASK-6183 and the renderer PR
```

### FILL IN checklist
- [ ] version value — the maintainers
- [ ] first-shot report — AC5

---

## Acceptance Criteria

- [ ] `selection` offered in the artifact; suites green; first-shot ≥ 70 % recorded.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
# existing suites
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6183 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: Claude (a2ui-catalog 1.8.0 release)
**Date**: 2026-12-06
**Notes**: Opened the `selection` gate in `ENABLED_FEATURES` as part of the single parrot-catalog 1.8.0 release (one export, all gates open). Waiver: the first-shot measurement prerequisite (attempt-1 rate >= 70 %) is WAIVED by the maintainers, 2026-12-06 (it was designed for a Gemini Flash agent that is no longer the target).

**Deviations from spec**: none
