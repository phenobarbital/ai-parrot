# TASK-6929: Documentation — crew storage and crew API pages

**Feature**: FEAT-1100 — Crew Redis Persistence Fixes
**Spec**: `sdd/specs/crew-redis-persistence-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6927, TASK-6928
**Assigned-to**: unassigned
**Discovered-from**: `issue:1e6123f22ebd`

---

## Context

Implements spec §10.

## Scope

**Ladder**: documentation only · est. 0 LOC

- Crew storage page: a legacy key is used only for the default tenant's own crew; what the operator sees otherwise.
- Crew API page: 400 for `:` in a new name.

**NOT in scope**: other pages.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/orchestration/crew-definition-storage.md` | MODIFY | legacy key rule |
| `wiki/bots/crew_handler.md` | MODIFY | name rule |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none
```

### Existing Signatures to Use
```python
# none
```

### Does NOT Exist
- a new wiki page for this feature

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/orchestration/crew-definition-storage.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/bots/crew_handler.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)
1. Edit both pages — *why*: they describe behaviour this feature changes.

### `wiki/bots/orchestration/crew-definition-storage.md` (MODIFY)
```markdown
<!-- occurrences: 1 — BEFORE `- Migration retains unreadable, conflicting,` (line 94) -->
```
**Why**: that list holds the operational rules.

### `wiki/bots/crew_handler.md` (MODIFY)
```markdown
<!-- occurrences: 1 — extend `Invalid request format or missing required fields` (line 96) -->
```
**Why**: it lists the 400 causes of PUT.

### FILL IN checklist
- [ ] wording — bounded by AC9

## Acceptance Criteria

Covers: AC9

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_crew_definition_docs.py -q`

## Completion Note

Both pages updated; `parrot sdd techwiki check` reports ok.

Verification: Validation Commands pass; `ruff check` and the shared lint pass are clean.
