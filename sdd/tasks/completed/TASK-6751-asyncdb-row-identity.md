# TASK-6751 — Give each asyncdb row its own persisted values

**Feature**: FEAT-1079 — Isolate asyncdb row state and propagate PostgreSQL cancellation in ai-parrot
**Spec**: `sdd/specs/scheduler-models-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Discovered-from**: `issue:f5cf427a3aec`

## Context

The scheduler row constructor already initializes its own dictionary. Other local models inherit asyncdb defaults. PostgreSQL query and execute wrappers can suppress cancellation or statement timeouts in a finally block.

## Scope

Extract the existing ServiceSchedule instance-state initialization into core and apply it before generated field assignment for local asyncdb Model subclasses. Keep the unknown-column filter specific to ServiceSchedule. Preserve constructor argument handling, Meta configuration, hydration and post-init hooks. Verify derived models inherit the fix. Never modify a dependency class or installed files.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/models/bots.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/products/__init__.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/scheduler/models.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/studio_drafts.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/skills_catalog.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/users_bots.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/users_prompts.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/notification_templates.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/notification_batches.py` | MODIFY |
| `packages/ai-parrot/src/parrot/models/asyncdb.py` | CREATE |
| `packages/ai-parrot-server/tests/scheduler/test_models.py` | MODIFY |
| `packages/ai-parrot-server/tests/handlers/test_asyncdb_row_identity.py` | CREATE |

## Codebase Contract

- `sym:packages/ai-parrot/src/parrot/models/bots.py#BotModel`
- `sym:packages/ai-parrot/src/parrot/models/bots.py#ChatbotUsage`
- `sym:packages/ai-parrot/src/parrot/models/bots.py#ChatbotFeedback`
- `sym:packages/ai-parrot/src/parrot/models/bots.py#PromptLibrary`
- `sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductResponse`
- `sym:packages/ai-parrot-server/src/parrot/scheduler/models.py#ServiceSchedule`
- `sym:packages/ai-parrot-server/src/parrot/scheduler/models.py#_init_service_schedule`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/studio_drafts.py#StudioDraft`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/skills_catalog.py#SkillCatalogEntry`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/users_bots.py#UserBotModel`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/users_prompts.py#UserPrompts`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/notification_templates.py#NotificationTemplate`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/notification_batches.py#NotificationBatchRecipient`

Does NOT Exist: a dependency-wide fix owned by this repository.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/models/bots.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/products/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/studio_drafts.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/skills_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/users_bots.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/users_prompts.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/notification_templates.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/notification_batches.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/models/asyncdb.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_asyncdb_row_identity.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/bots.py#BotModel",
    "sym:packages/ai-parrot/src/parrot/models/bots.py#ChatbotUsage",
    "sym:packages/ai-parrot/src/parrot/models/bots.py#ChatbotFeedback",
    "sym:packages/ai-parrot/src/parrot/models/bots.py#PromptLibrary",
    "sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductResponse",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/models.py#ServiceSchedule",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/models.py#_init_service_schedule",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/studio_drafts.py#StudioDraft",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/skills_catalog.py#SkillCatalogEntry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/users_bots.py#UserBotModel",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/users_prompts.py#UserPrompts",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/notification_templates.py#NotificationTemplate",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/notification_batches.py#NotificationBatchRecipient"
  ]
}
```

## Implementation Blueprint

Extract the existing ServiceSchedule instance-state initialization into core and apply it before generated field assignment for local asyncdb Model subclasses. Keep the unknown-column filter specific to ServiceSchedule. Preserve constructor argument handling, Meta configuration, hydration and post-init hooks. Verify derived models inherit the fix. Never modify a dependency class or installed files.

- `packages/ai-parrot/src/parrot/models/bots.py` — `BotModel` (1 matching declarations for `class BotModel(`), `ChatbotUsage` (1 matching declarations for `class ChatbotUsage(`), `ChatbotFeedback` (1 matching declarations for `class ChatbotFeedback(`), `PromptLibrary` (1 matching declarations for `class PromptLibrary(`)
- `packages/ai-parrot-tools/src/parrot_tools/products/__init__.py` — `ProductResponse` (1 matching declarations for `class ProductResponse(`)
- `packages/ai-parrot-server/src/parrot/scheduler/models.py` — `ServiceSchedule` (1 matching declarations for `class ServiceSchedule(`), `_init_service_schedule` (1 matching declarations for `def _init_service_schedule(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/studio_drafts.py` — `StudioDraft` (1 matching declarations for `class StudioDraft(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/skills_catalog.py` — `SkillCatalogEntry` (1 matching declarations for `class SkillCatalogEntry(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/users_bots.py` — `UserBotModel` (1 matching declarations for `class UserBotModel(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/users_prompts.py` — `UserPrompts` (1 matching declarations for `class UserPrompts(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/notification_templates.py` — `NotificationTemplate` (1 matching declarations for `class NotificationTemplate(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/notification_batches.py` — `NotificationBatchRecipient` (1 matching declarations for `class NotificationBatchRecipient(`)
- `packages/ai-parrot/src/parrot/models/asyncdb.py` — Introduce the local pre-initialization helper used by these models.

Extend the following regression modules through the normal entry points.

- `packages/ai-parrot-server/tests/scheduler/test_models.py`
- `packages/ai-parrot-server/tests/handlers/test_asyncdb_row_identity.py`

## Acceptance Criteria

- [ ] Construct two real rows of each affected model with distinct keys, interleave field changes and assert independent original-value maps. Exercise update/delete key selection for two rows with a recording connection, and retain the scheduler unknown-field test. Record any intentionally excluded models with evidence.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_models.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_asyncdb_row_identity.py -q`

## Completion Note

- Task: TASK-6751
- Feature: scheduler-models-fixes
- Implementation SHA: ddb75ac09208eee1d2310169bc93353e15a8c888
- Closed at (UTC): 2026-12-22T16:26:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| excluded_models | None. All 12 asyncdb Model subclasses are covered. The comm_center models subclass datamodel.BaseModel and have no update()/delete(). |
| limits | ProductResponse cannot be constructed (pre-existing, issue:2df917aafdc4), so its test allocates with __new__ and it has no primary key to check. No real database round trip; BigQuery driver path not run. copy.copy of a row shares __values__ (not tested). Engine lint skipped formatting bots.py (formatter expanded beyond authorized lines). |
| reuse | Reuse Assessment: moved the existing ServiceSchedule per-row initialization into core (parrot/models/asyncdb.py). Decision: R2 plus R7 for the small helper module. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 389s · Tokens: 156299 total |
