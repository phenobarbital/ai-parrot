# TASK-6013: Wire database LLM opt-in and effective chat permission

**Feature**: FEAT-958 — Database bot LLM opt-in and chat capabilities
**Spec**: `sdd/specs/bots-abstract-fixes-3.spec.md`
**Discovered-from**: `issue:383c11dc6159`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none

## Context
Complete FEAT-956's opt-in for database bots and admin chat surfaces. The stored setting and caller permission must remain distinct.

## Scope
Implement the spec's single vertical configuration path and regression coverage. No DocumentDB changes, no provider SDK changes, no new dependencies.

## Files to Create / Modify
| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/bots.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/src/parrot/bots/chatbot.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/src/parrot/server/ui/models.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/agents/fields.ts` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.svelte` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.svelte` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.svelte` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/tests/migrations/test_bots_baseline.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/tests/migrations/test_bots_db.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.test.ts` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.test.ts` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.sql` | CREATE | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.check.sql` | CREATE | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/tests/test_bot_custom_llm.py` | CREATE | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.test.ts` | CREATE | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/schemas/BotAgentItem.json` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/schemas/BotsListResponse.json` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/schemas/BotWritePayload.json` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/types/generated/BotAgentItem.d.ts` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/types/generated/BotsListResponse.d.ts` | MODIFY | LLM opt-in configuration, capability or validation |
| `packages/ai-parrot-server/ui/src/lib/types/generated/BotWritePayload.d.ts` | MODIFY | LLM opt-in configuration, capability or validation |

| `packages/ai-parrot-server/ui/src/lib/types/bot-chat.ts` | MODIFY | Carry selected model to ChatHandler |

| `packages/ai-parrot-server/ui/src/lib/api/agents.ts` | MODIFY | Complete permission lookup or model transport regression |
| `packages/ai-parrot-server/ui/src/lib/api/botChat.ts` | MODIFY | Complete permission lookup or model transport regression |
| `packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.test.ts` | MODIFY | Complete permission lookup or model transport regression |

| `packages/ai-parrot-server/ui/src/lib/api/agents.test.ts` | MODIFY | Verify origin and query flag contracts |

## Codebase Contract
### Verified Imports
```python
from parrot.models.bots import BotModel
from parrot.manager.manager import BotManager
from parrot.handlers.client_input import llm_override_allowed
```
### Existing Signatures
`BotModel.to_bot_config(self)`, `BotManager._build_database_bot(self, bot_model, app)`, `Chatbot.from_database(self, bot=None)`, `ChatbotHandler._get_one(self, name: str)` and `llm_override_allowed(request, bot)` are verified in the spec edit sites.
### Does NOT Exist
No handlers/models.py file or can_override_llm field currently exists. Do not use the historical ledger path as a new module.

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
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/chatbot.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/bots.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/server/ui/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/agents/fields.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/migrations/test_bots_baseline.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/migrations/test_bots_db.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.test.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.test.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.check.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_bot_custom_llm.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.test.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/schemas/BotAgentItem.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/schemas/BotsListResponse.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/schemas/BotWritePayload.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/types/generated/BotAgentItem.d.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/types/generated/BotsListResponse.d.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/types/generated/BotWritePayload.d.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/types/bot-chat.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/api/agents.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/api/botChat.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.test.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/api/agents.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/bots.py#BotModel",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ChatbotHandler"
  ]
}
```

## Implementation Blueprint
### Steps (in order)
1. Persist and forward the opt-in — otherwise settings disappear after restart.
2. Compute caller permission separately — superuser privileges must not become a persisted global grant.
3. Wire form and chat consumers — use non-streaming for model overrides to match server support.
4. Regenerate descriptors and verify both denied and allowed paths.

### `packages/ai-parrot/src/parrot/models/bots.py` (MODIFY)
```text
Anchor:     # LLM configuration
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```text
Anchor:     default_model: str = None
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot/src/parrot/bots/chatbot.py` (MODIFY)
```text
Anchor:         self._llm = self._from_db(bot, "llm", default="google")
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
```text
Anchor:             model_config=bot_model.model_config,
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/src/parrot/handlers/bots.py` (MODIFY)
```text
Anchor:     async def _get_one(self, name: str):
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/src/parrot/server/ui/models.py` (MODIFY)
```text
Anchor: class BotAgentItem(BaseModel):
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/lib/agents/fields.ts` (MODIFY)
```text
Anchor:     llm: "google",
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.svelte` (MODIFY)
```text
Anchor:   import { Slider } from "$lib/ui/internal/shadcn/ui/slider/index.js";
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.svelte` (MODIFY)
```text
Anchor:         <AgentChat agentId={name} {chatbotId} variant="default" />
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.svelte` (MODIFY)
```text
Anchor:     allow_custom_llm = false,
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte` (MODIFY)
```text
Anchor:     isLastAssistantMessage = false,
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot/tests/migrations/test_bots_baseline.py` (MODIFY)
```text
Anchor:         ("005_language_schema.sql", 5),
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot/tests/migrations/test_bots_db.py` (MODIFY)
```text
Anchor:         "005_language_schema.sql",
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py` (MODIFY)
```text
Anchor: CREATE_PAYLOAD = {
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.test.ts` (MODIFY)
```text
Anchor: import ChatBubble from "./ChatBubble.svelte";
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.test.ts` (MODIFY)
```text
Anchor: import AgentChat from "./AgentChat.svelte";
Occurrences: 1
Implement the scoped behavior from spec sections 2–3 at this existing site.
```
Why: preserve existing control flow while completing the opt-in path.

### `packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.sql` (CREATE)
```text
Add non-null boolean default false without changing old migration checksums.
```
Why: verify and migrate the new persistent opt-in.

### `packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.check.sql` (CREATE)
```text
Check configured schema/table column type, nullability and default.
```
Why: verify and migrate the new persistent opt-in.

### `packages/ai-parrot-server/tests/test_bot_custom_llm.py` (CREATE)
```text
Exercise model serialization, manager loading, strict defaults, and request-specific capability.
```
Why: verify and migrate the new persistent opt-in.

### `packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.test.ts` (CREATE)
```text
Exercise opt-in switch and form create/update payload round trips.
```
Why: verify and migrate the new persistent opt-in.

### `packages/ai-parrot-server/ui/schemas/BotAgentItem.json` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### `packages/ai-parrot-server/ui/schemas/BotsListResponse.json` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### `packages/ai-parrot-server/ui/schemas/BotWritePayload.json` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### `packages/ai-parrot-server/ui/src/lib/types/generated/BotAgentItem.d.ts` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### `packages/ai-parrot-server/ui/src/lib/types/generated/BotsListResponse.d.ts` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### `packages/ai-parrot-server/ui/src/lib/types/generated/BotWritePayload.d.ts` (MODIFY, generated)
Regenerate from the changed Python descriptors using the existing exporter and pnpm generate; do not hand-edit.

### FILL IN checklist
- [ ] Strict false/true forwarding and legacy row behavior.
- [ ] Registry lookup failure and stale UI lookup handling.
- [ ] Model retry visibility and non-streaming behavior.

## Acceptance Criteria
- [ ] Spec AC1–AC4 hold.
- [ ] Regression coverage exercises actual policy and HTTP/loader paths.
- [ ] Existing migration checksums are unchanged.

## Validation Commands
- `pytest packages/ai-parrot-server/tests/test_bot_custom_llm.py -q`
- `pytest packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py -q`
- `pytest packages/ai-parrot/tests/migrations/test_bots_baseline.py -q`
- `pytest packages/ai-parrot/tests/migrations/test_bots_db.py -q`
- `pnpm test src/pages/agents/form/TabsAI.test.ts`
- `pnpm test src/lib/components/agents/ChatBubble.test.ts`
- `pnpm test src/lib/components/agents/AgentChat.test.ts`
- `pnpm test src/pages/agents/AgentChatPage.test.ts`
- `pnpm test src/lib/stores/agent-form.test.ts`

- `pnpm test src/lib/api/agents.test.ts`

## Test Specification
Exercise false/true/false persistence, explicit versus absent configuration, user/superuser matrix, registry instance policy, failure defaults, component toggle/payload and retry visibility. Tests use existing in-memory HTTP fixtures; no provider credentials required.

## Agent Instructions
Implement only scoped files in the feature worktree. Run relevant validation and record semantic review before finalizing TASK-6013 through parrot sdd task finalize.

### Review scope correction
`BotChatRequest` is defined in `packages/ai-parrot-server/ui/src/lib/types/bot-chat.ts`; add `llm?: string` after the unique `query: string;` anchor and forward it in botPayload. Explicit LLM selections bypass avatar text transport because that API cannot carry a model.

Review correction: getAgent(name) accepts an optional Axios client, defaulting to apiClient. botChat activates the existing ChatHandler query-flag contract when request.llm is set. AgentChatPage.load uses a request generation to drop obsolete success/error/finally updates; add deferred-response coverage.

### API regression blueprint
Extend the existing agents.test.ts HTTP spy fixture: verify getAgent uses an explicit client and chatWithBot adds ?llm=1 only for explicit overrides.

## Completion Note

- Task: TASK-6013
- Feature: bots-abstract-fixes-3
- Implementation SHA: 8d3648aa9d4c1a4d7290ded7eff825dec6780327
- Closed at (UTC): 2026-12-04T01:29:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| compaction | unsupported_host |
| issue | issue:383c11dc6159 |
| lint | passed |
| live_database | not exercised: disposable DSN unavailable |
| tests | 185 passed, 9 skipped; 0 failed |
| ui_build | passed |
