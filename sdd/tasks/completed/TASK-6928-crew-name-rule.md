# TASK-6928: Refuse ':' in new crew names

**Feature**: FEAT-1100 — Crew Redis Persistence Fixes
**Spec**: `sdd/specs/crew-redis-persistence-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:1e6123f22ebd`

---

## Context

Implements spec §3 Module 2. A name with `:` can build another key of the crew namespace.

## Scope

**Ladder**: R7 · reuses `CrewHandler.put` (handler.py:273) · est. 20 LOC

- Add `_crew_name_error()` and call it in `put` (create, and rename before `remove_crew`) and `upload`.
- Tests.

**NOT in scope**: a validator on `CrewDefinition`, `add_crew` or `save_crew`: stored crews with `:` must load and update.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` | MODIFY | name rule |
| `packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py` | MODIFY | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.handlers.crew.handler import CrewHandler  # verified: packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/handler.py
async def upload(self)  # line 193
async def put(self)  # line 273
```

### Does NOT Exist
- a crew name validator anywhere
- a real handler in the tests: it is a `MagicMock`, so the rule must be a module function

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/handler.py#CrewHandler.put",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/handler.py#CrewHandler.upload"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add the function — *why*: three call sites share the message.
2. In an update, check before `remove_crew` — *why*: Redis mode removes the crew first.

### `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` (MODIFY)
```python
# occurrences: 1 — BEFORE the class decorator `@is_authenticated()` (handler.py:28)
def _crew_name_error(name: str, current_name: str | None = None) -> str | None:
    """Return the 400 message for a new name containing ':', or None when it is accepted or unchanged."""
    # FILL IN — bounded by AC7, AC8

# occurrences: 1 — put(): before `# if crew_id is provided, then is an update` (create only)
# occurrences: 1 — put(): after `_, existing_def = existing_crew`
```
**Why**: the handler is the only caller of `add_crew`.

### `packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py` (MODIFY)
```python
# occurrences: 1 — append after `assert manager.persist_crew_update.await_count == 2`
# FILL IN: tests of spec §4 — bounded by AC7, AC8
```
**Why**: the file owns the handler double.

### FILL IN checklist
- [ ] `_crew_name_error` — bounded by AC7, AC8
- [ ] tests — bounded by AC7, AC8

## Acceptance Criteria

Covers: AC7, AC8, AC10

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py -q`

## Completion Note

Implemented as specified. The rule is a module function in the handler; add_crew and save_crew are unchanged because a Redis-mode update removes and re-adds the crew.

Verification: Validation Commands pass; `ruff check` and the shared lint pass are clean.
