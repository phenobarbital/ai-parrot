# TASK-6914: Report variables without an explicit chatbot_id

**Feature**: FEAT-1099 — Scheduler Manager Fixes
**Spec**: `sdd/specs/scheduler-manager-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6912
**Assigned-to**: unassigned
**Discovered-from**: `issue:c16ea76d7037`

---

## Context

Implements spec §3 Module 3. The variable name is built from a random `chatbot_id`, so it never matches.

## Scope

**Ladder**: R6 · reuses `AbstractBot._chatbot_id_explicit` (bots/abstract.py:650) · est. 5 LOC

- In `register_bot_schedules`, use `chatbot_id` only when it was supplied, then `agent_id`, then `name`.
- Correct the two decorator docstrings.
- Tests with a real bot.

**NOT in scope**: changing how `chatbot_id` is generated.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/manager.py` | MODIFY | variable name and docstrings |
| `packages/ai-parrot-server/tests/scheduler/test_resolvers.py` | MODIFY | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.scheduler.manager import AgentSchedulerManager, schedule_daily_report  # verified: packages/ai-parrot-server/tests/scheduler/test_resolvers.py:12
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py:650
self._chatbot_id_explicit: bool = kwargs.get("chatbot_id") is not None
```

### Does NOT Exist
- `bot.chatbot_id is None` after `__init__` — it is always filled
- `_chatbot_id_explicit` on plain objects — default it to True so their `chatbot_id` still counts

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_resolvers.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#AgentSchedulerManager.register_bot_schedules"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Gate `chatbot_id` on the explicit flag — *why*: same rule as `memory_key_id`; explicit ids keep precedence (AC8).

### `packages/ai-parrot-server/src/parrot/scheduler/manager.py` (MODIFY)
```python
# occurrences: 1 — REPLACE `getattr(bot, "chatbot_id", None)` (manager.py:435)
(getattr(bot, "chatbot_id", None) if getattr(bot, "_chatbot_id_explicit", True) else None)
```
**Why**: Defaulting the flag to True leaves objects that are not `AbstractBot` unchanged.

### FILL IN checklist
- [ ] tests — a real bot instance with and without `chatbot_id`; bounded by AC7, AC8

## Acceptance Criteria

Covers: AC7, AC8, AC10

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_resolvers.py -q`

## Completion Note

**Completed by**: /sdd-fix inline session
**Date**: 2026-12-30
**Notes**: chatbot_id names the variable only when supplied. Tests live in test_resolvers.py: test_scheduler_report_decorators.py has six tests that already fail on origin/dev.

**Deviations from spec**: none
