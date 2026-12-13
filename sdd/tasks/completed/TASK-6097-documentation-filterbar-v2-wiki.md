# TASK-6097: Documentation — `wiki/outputs/a2ui-system-a-and-interactions.md` FilterBar v2 section

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6088, TASK-6089, TASK-6090, TASK-6091, TASK-6092, TASK-6093, TASK-6094, TASK-6095, TASK-6096
**Assigned-to**: unassigned

---

## Context

The spec's docs policy is `required` (§10): the FEAT-950 wiki page gets a "FilterBar v2 (`filterbar-v2`)"
section describing what this feature built. It runs last among the implementation tasks because it documents
symbols they create. Spec §10, AC19.

---

## Scope

**Ladder**: M5 (docs part) — R2 · reuses the existing page `wiki/outputs/a2ui-system-a-and-interactions.md` and `sdd/templates/techwiki-page.md` conventions · est. ~60 lines of prose

- Add one section "FilterBar v2 (`filterbar-v2`)" to `wiki/outputs/a2ui-system-a-and-interactions.md` covering: the gate (closed until TASK-6098; how `offered_schema` narrows FilterBar and `DataTable.columns[].dateFormat`; numbered prose gates); the descriptor (controls, `optionsFrom`/`boundsFrom`, source normalisation `/data/<id>` · `/<key>/rows` · bare key, `FormatRecipe`, `DATE_RECIPE_PATTERN`); the opted-in rule; the soft strip and the eight hard codes (table: code, severity, when); date-range params; the lowering metadata (`parrot_filter_control`, `parrot_filter_descriptor`, `parrot_filterbar_props`); HTML implement/degrade and bar precedence; the shared golden and `revendor.py`'s equality check; the M8 launch rule (FEAT-1078 merged + parity P1–P12).
- Add a `Related` link to the spec and `sdd/state/FEAT-967/source-parity.md`.
- Every symbol, path and code named must exist in the merged code — verify with `grep` before writing it.

**NOT in scope**: a new page; the svelte side; editing other sections beyond a one-line pointer in *Purpose* if needed.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | "FilterBar v2 (`filterbar-v2`)" section + Related links |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`.

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
wiki/outputs/a2ui-system-a-and-interactions.md — frontmatter title/summary :1-4; sections: Purpose :8, Public API :21,
  Configuration & Parameters :55, Re-vendoring :114, Usage Examples :129, Gotchas :145, Related :159
sdd/templates/techwiki-page.md — page conventions
Symbols documented (created by TASK-6088..6096): FILTERBAR_V2, DATE_RECIPE_PATTERN, FORMAT_RECIPE_SCHEMA,
  FILTERBAR_LEGACY_ITEM_SCHEMA, FILTER_CONTROLS, FILTERBAR_V2_BAR_PROPS, _check_filterbar, _is_opted_in,
  _validate_filter_sources, the eight FILTER* codes in catalog/base.py, EXAMPLES["filterbar_derived"],
  SVELTE_FILTERBAR_GOLDEN / filterbar_golden in scripts/a2ui/revendor.py
```

### Does NOT Exist
- ~~A separate FilterBar wiki page~~ — the spec names this page only.
- ~~`parrot_time_zone`~~ emission — deferred; do not document it as available.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. `grep` every symbol in the list above in the merged worktree — *why*: the page must not name anything that does not exist.
2. Insert the section after *Re-vendoring* (`:114`) and before *Usage Examples* (`:129`) — *why*: it extends the same subsystem story.
3. Add the Related links; run the validation command.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^## Usage Examples' wiki/outputs/a2ui-system-a-and-interactions.md) — :129 -->
<!-- BEFORE — insert above `## Usage Examples` -->
### FilterBar v2 (`filterbar-v2`)

<!-- FILL IN: the topics listed in Scope, short paragraphs + one codes table; state that the gate is closed until
     the gate task and that M8 needs navigator-svelte FEAT-1078 merged with parity P1–P12 evidence. -->
```

### FILL IN checklist
- [ ] Section body; bounded by AC19 and "only existing symbols".

---

## Acceptance Criteria

- [ ] AC19: the page documents `filterbar-v2`; `parrot sdd techwiki check --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --root .` passes.
- [ ] Every symbol and path named exists in the merged code.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_techwiki_check.py -q`

(Also run `parrot sdd techwiki check --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --root .` and paste its result in the Completion Note.)

---

## Test Specification

No new tests: the techwiki check is the gate.

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec (§10); check TASK-6088 to TASK-6096 are `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify every symbol before naming it; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Write the section from the blueprint.
6. Run the Validation Commands and the techwiki check; commit only the page.
7. Close with `parrot sdd task close TASK-6097 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Added 'FilterBar v2 (filterbar-v2)' section + Related links to the wiki page. 'parrot sdd techwiki check --spec ... --root .' => 'Docs: required — ok'; test_techwiki_check 14 passed.

**Deviations from spec**: none
