# TASK-6915: Documentation — scheduler tenant and report variables

**Feature**: FEAT-1099 — Scheduler Manager Fixes
**Spec**: `sdd/specs/scheduler-manager-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6912, TASK-6913, TASK-6914
**Assigned-to**: unassigned

---

## Context

Implements spec §10.

## Scope

- `multi-worker.md`: say what the `tenant` column does.
- `multi-repo-git-agent.md`: report variables no longer need a fixed `chatbot_id`.

**NOT in scope**: code and tests.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/flows/scheduler/multi-worker.md` | MODIFY | tenant column |
| `wiki/integrations/multi-repo-git-agent.md` | MODIFY | report variables |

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
- a scheduler page dedicated to tenants

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/flows/scheduler/multi-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/integrations/multi-repo-git-agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)
1. Edit the two passages — *why*: both describe the old behaviour.

### `wiki/flows/scheduler/multi-worker.md` (MODIFY)
```python
# occurrences: 1 — REPLACE `-- reserved; enforcement is §8 Q1` (multi-worker.md:194)
-- crew lookups use it; NULL means the default tenant
```
**Why**: Must match the DDL comment in scheduler/models.py.

### `wiki/integrations/multi-repo-git-agent.md` (MODIFY)
```python
# occurrences: 1 — REPLACE the bullet `- **Report times need a fixed `chatbot_id`.** The variable names are built from` (multi-repo-git-agent.md:364)
# FILL IN: name built from chatbot_id when given, else agent_id — bounded by AC9
```
**Why**: The limitation is gone.

### FILL IN checklist
- [ ] `multi-repo-git-agent.md` bullet; bounded by AC9

## Acceptance Criteria

Covers: AC9

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_resolvers.py -q`

## Completion Note

**Completed by**: /sdd-fix inline session
**Date**: 2026-12-30
**Notes**: Both pages updated; the fixed chatbot_id workaround was removed from the multi-repo example. techwiki check: ok.

**Deviations from spec**: none
