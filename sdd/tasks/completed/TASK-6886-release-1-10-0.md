# TASK-6886: Release catalog 1.10.0: open the five gates and regenerate the artifact

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6885
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 6. **Do not run this task until navigator-svelte renders Section, head icon/meta, ledger shareOf/totalLabel and split clicks** (spec §7 release coupling). the maintainers publish the ai-parrot release.

---

## Scope

**Ladder**: R6 · reuses ENABLED_FEATURES (_interactions.py:45), PARROT_CATALOG_VERSION (base.py:56), export.py --write/--check · est. ~10 LOC

- Add the five gates to `ENABLED_FEATURES` with a FEAT-1095 comment line.
- Bump `PARROT_CATALOG_VERSION` to `1.10.0`.
- Run `python -m parrot.outputs.a2ui.catalog.export --write <spec>` then `--check`.
- Update `test_export_artifact.py` (title/version/gate set).

**NOT in scope**: Publishing the package (the maintainers).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | ENABLED_FEATURES |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | version |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | 1.10.0 expectations |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:37
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:45  ENABLED_FEATURES: frozenset[str] = frozenset(  (16 gates, 1.9.0)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:56                   PARROT_CATALOG_VERSION: Final[str] = "1.9.0"
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py:49   == "parrot-catalog@1.9.0" ; :420  assert PARROT_CATALOG_VERSION == "1.9.0"
```

### Does NOT Exist
- ~~editing parrot_catalog.json by hand~~ — always `export.py --write`.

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
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Follow the FEAT-1091 gate pattern (constants in `_interactions.py`, strips in `offered_schema`, soft drops in `_conformance.py`).
- Soft findings only in conformance — never raise for a misplaced prop.
- No colour values anywhere (AC14). English in code and docstrings.

### References in Codebase
- `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` — gated component pattern
- `packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py` — gate fixtures pattern

---

## Implementation Blueprint

### Steps (in order)
1. Confirm that navigator-svelte renders all five pieces — *why*: release coupling.
2. Open the gates and bump the version.
3. Regenerate and check the artifact.
4. Update test expectations and run the Validation Contract.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'ENABLED_FEATURES: frozenset[str] = frozenset(' _interactions.py)
# In the set literal after "category-tiles", add:
        "section-cards",
        "head-icon",
        "head-meta",
        "ledger-share-total",
        "split-click",
# and one comment line above the set: "# parrot-catalog 1.10.0 opens the five FEAT-1095 gates after navigator-svelte renders them."
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# REPLACE `PARROT_CATALOG_VERSION: Final[str] = "1.9.0"` (verified: base.py:56, occurrences 1) with:
PARROT_CATALOG_VERSION: Final[str] = "1.10.0"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` (MODIFY)
Regenerated: `python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` — FILL IN: confirm the exact CLI flags with `--help` first.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` (MODIFY)
Regenerated by the same export command.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (MODIFY)
FILL IN: update the 1.9.0 expectations (lines 49 and 420) and add the five FEAT-1095 gates to the released set.

### FILL IN checklist
- [ ] export CLI flags
- [ ] test expectations

---

## Acceptance Criteria

Covers: AC12, AC13, AC16

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files
- [ ] AC16: `git diff origin/dev --stat` for the feature shows no file beyond the spec §6 Edit Sites

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py -q`

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-section-cards --feature-id FEAT-1095`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/a2ui-catalog-section-cards.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in the index → `"in-progress"` and commit only that file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6886 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude Code (host session)
**Date**: 2026-12-30
**Notes**: The renderer shipped first (navigator-svelte FEAT-1176). Five gates added to `ENABLED_FEATURES`, version 1.10.0, artifact regenerated with `export --write` and `--check` clean. The a2ui suite fails the same 69 tests as `dev` (no new failures). ruff is clean.

**Deviations from spec**: four gate tests that compare the offered schema with the committed artifact (`test_coverage_parity_gate.py`, `test_dashboard_parity_gate.py`, `test_narrative_component.py`, `test_interactions.py`) now use the 1.10.0 release set, as 1.9.0 did for its own release. The wiki's FEAT-1095 section says the gates are open.
