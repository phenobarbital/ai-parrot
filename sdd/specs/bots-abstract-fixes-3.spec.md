---
type: feature
base_branch: dev
status: approved
feature_id: FEAT-958
e2e:
  policy: none
  reason: Configuration and capability wiring covered by isolated HTTP and component regressions; no external deployment is part of this fix.
docs:
  policy: none
---
# FEAT-958 — Database bot LLM opt-in and chat capabilities

**Status**: approved (authorized ledger fix)
**Source**: issue:383c11dc6159

## 1. Problem and scope
FEAT-956 enforces the model override policy, but database bot construction and the admin UI cannot configure or discover it. The grouped issue:f6f1ae2ad07d is already fixed by merged PR #2252 and is excluded from implementation.

## 2. Design
Persist `allow_custom_llm` as a boolean defaulting to false in the canonical core BotModel (the ledger's old handlers/models.py path is stale). Forward it through to_bot_config, BotManager database loading and Chatbot.from_database. Declare AbstractBot's class default explicitly; keep exact-True constructor semantics.
Add bots migration 006 with a postcondition; never alter existing migration checksums.
GET /bots/{name} returns `can_override_llm`, computed using the existing llm_override_allowed(request, bot) policy, separately from the persisted setting. Registry capabilities use the live bot; missing/loading failures fail closed. HTTP resolver exceptions retain existing policy semantics.
The AI settings tab edits the persisted field. AgentChat receives or fetches the effective capability, defaults closed, and supplies it to both ChatInput and ChatBubble. Only the model retry subsection is hidden when denied; ordinary retry and details remain. Model overrides use the non-streaming route because the stream route is superuser-only. Cancel stale capability responses when agent changes. Do not copy effective permissions into form write payloads.

## 3. Module breakdown and interfaces
One coordinated end-to-end task spans model, loader, migration, HTTP descriptor and Svelte consumers. No new dependencies or provider calls.
- `BotModel.allow_custom_llm: bool = Field(default=False, required=False)` and `to_bot_config()` entry.
- `AbstractBot.allow_custom_llm: bool = False`; strict constructor behavior remains.
- `_get_one` adds `can_override_llm: bool` after existing access checks.
- `BotWritePayload.allow_custom_llm: bool | None`; `BotAgentItem.can_override_llm: bool = False`.
- `AgentChat` optional allow_custom_llm prop uses a server lookup when omitted; `ChatBubble` deny-by-default prop gates model actions.

## 4. Tests
Model defaults and false/true conversion, cold DB manager construction, request-specific normal/superuser permissions, registry lookup failure, CRUD false/true/false round trip, denied/allowed model submenu, switch and payload behavior. Run existing policy and affected migration/component tests. Live migration cases require the configured disposable DSN and must be reported skipped if unavailable.

### Validation Contract
runners:
- kind: pytest
  tests:
  - packages/ai-parrot-server/tests/test_bot_custom_llm.py
  - packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py
  - packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py
  - packages/ai-parrot/tests/migrations/test_bots_baseline.py
  - packages/ai-parrot/tests/migrations/test_bots_db.py
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/pages/agents/form/TabsAI.test.ts
  - src/lib/components/agents/ChatBubble.test.ts
  - src/lib/components/agents/AgentChat.test.ts
  - src/pages/agents/AgentChatPage.test.ts
  - src/lib/stores/agent-form.test.ts
  - src/lib/api/agents.test.ts

## 5. Acceptance criteria
1. New and existing DB bots deny custom models by default; opt-in survives CRUD and cold load.
2. Capability matches FEAT-956 policy without changing persisted flags or write authorization.
3. UI never offers model changes when denied; allowed model retries reach the applicable HTTP route.
4. Generated types stay in sync; relevant tests and changed-file lint pass.

## 6. Codebase contract
Verified imports: `parrot.models.bots.BotModel`, `parrot.manager.manager.BotManager`, `parrot.handlers.client_input.llm_override_allowed`, Svelte runes, existing Switch UI primitive. `BotModel.to_bot_config`, `BotManager._build_database_bot`, `Chatbot.from_database`, and `ChatbotHandler._get_one` exist. There is no handlers/models.py file, no separate Studio UI module in this checkout, and no existing can_override_llm response field.

### Edit sites
- `packages/ai-parrot/src/parrot/models/bots.py:242` — `# LLM configuration` (1 occurrence(s)).
- `packages/ai-parrot/src/parrot/bots/abstract.py:301` — `default_model: str = None` (1 occurrence(s)).
- `packages/ai-parrot/src/parrot/bots/chatbot.py:351` — `self._llm = self._from_db(bot, "llm", default="google")` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/manager/manager.py:609` — `model_config=bot_model.model_config,` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/handlers/bots.py:611` — `async def _get_one(self, name: str):` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/server/ui/models.py:21` — `class BotAgentItem(BaseModel):` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/lib/agents/fields.ts:66` — `llm: "google",` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/pages/agents/form/TabsAI.svelte:14` — `import { Slider } from "$lib/ui/internal/shadcn/ui/slider/index.js";` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/pages/agents/AgentChatPage.svelte:111` — `<AgentChat agentId={name} {chatbotId} variant="default" />` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.svelte:83` — `allow_custom_llm = false,` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte:157` — `isLastAssistantMessage = false,` (1 occurrence(s)).
- `packages/ai-parrot/tests/migrations/test_bots_baseline.py:69` — `("005_language_schema.sql", 5),` (1 occurrence(s)).
- `packages/ai-parrot/tests/migrations/test_bots_db.py:58` — `"005_language_schema.sql",` (1 occurrence(s)).
- `packages/ai-parrot-server/tests/test_admin_ui_agent_crud.py:143` — `CREATE_PAYLOAD = {` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.test.ts:36` — `import ChatBubble from "./ChatBubble.svelte";` (1 occurrence(s)).
- `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.test.ts:85` — `import AgentChat from "./AgentChat.svelte";` (1 occurrence(s)).

## 7. Dependencies
Existing installed Python and UI dependencies only. FEAT-956 is merged into dev.

## 8. Worktree strategy
Implement and validate in feat-FEAT-958-bots-abstract-fixes-3, based on origin/dev. The governing sdd-fix workflow keeps all work isolated and does not switch the main branch.

Review refinement: bot-mode payloads also forward optional `llm` through the existing BotChatRequest interface. Explicit model selections bypass the avatar text endpoint, which has no model parameter.
