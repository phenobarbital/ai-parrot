# TASK-6759: Register the dedicated PATCH view

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6758
**Assigned-to**: unassigned

## Context

Register the dedicated view beside the existing AgentTalk routes.

## Scope

**Ladder**: M1: HTTP and source admission · R7 · `SlugCatalog.get`, verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`. Does NOT Exist: destination-bound attach action (query: `rg -n 'source:catalog:attach' packages policies`). · AC1–4 · Strict request models, view, scoped policy rules and shared authorization check · ~185

TASK-6758 provides the authenticated AgentCatalogHandler class registered in BotManager.setup.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | # After the existing AgentTalk import |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

The relative import of AgentCatalogHandler is supplied by TASK-6758, adjacent to the existing AgentTalk import.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/manager/manager.py:46` — `from ..handlers.agent import AgentTalk`
- `packages/ai-parrot-server/src/parrot/manager/manager.py:2906` — `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)`

### Does NOT Exist

the new data-catalog/query-slugs route is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Import AgentCatalogHandler from parrot.handlers.agent_catalog within the server module. Register /api/v1/agents/{agent_id}/data-catalog/query-slugs on the aiohttp router at setup. Preserve existing route precedence and method dispatch.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)

Anchor (1 occurrence): `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)`.

```text
# After the existing AgentTalk import
from ..handlers.agent_catalog import AgentCatalogHandler

# Inside BotManager.setup beside the chat route
router.add_view("/api/v1/agents/{agent_id}/data-catalog/query-slugs", AgentCatalogHandler)
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] An authenticated PATCH reaches AgentCatalogHandler at the specified versioned route.
- [ ] The chat PATCH and catalog CRUD routes still resolve to their existing handlers.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_manager_registers_datacatalog_routes`

## Test Specification

Register the dedicated view beside the existing AgentTalk routes. Verify the behavior at the entry points and boundaries named above.

## Completion Note

Record the changed files, validation outcome and any deviations when completing this task.
