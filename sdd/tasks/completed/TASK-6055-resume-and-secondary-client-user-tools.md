# TASK-6055: HITL resume and the model-switching secondary client run with the user's ToolManager

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5951 (FEAT-949's last task: same files)
**Assigned-to**: unassigned
**Discovered-from**: `issue:914860494830`

---

## Context

Found by code reading in the review of `451a1f7598` (FEAT-949 kept a request's tool manager off the shared
agent and client). Two paths still ran with the agent's shared tools instead of the user's session
ToolManager (configured via PATCH, filtered by PBAC):

1. `AgentTalk._post_with_agent` returned through `_handle_hitl_resume` before the user's ToolManager was
   swapped in, so `bot.resume()` continued the suspended tool loop with the shared manager.
2. `ModelSwitchingMixin` keeps a secondary client that `sync_tools()` never re-points, and
   `_run_agent_request` bound only `agent._llm` context-locally. A fallback or contrastive call inside a user
   request reached the secondary with the shared tool set.

---

## Scope

- `ToolInterface.tool_clients()` lists the clients that run the bot's tools (default: `_llm`);
  `sync_tools()` with no argument re-points every one of them. `ModelSwitchingMixin.tool_clients()` adds the
  secondary client.
- `parrot.tools.context_bound.tool_manager_targets(bot)` returns the `local_attributes` targets for the bot
  and all its tool clients. `AgentTalk._run_agent_request` and the Telegram singleton path use it, so the
  secondary is bound per request too (with `sync_tools()` now writing the secondary, the Telegram path would
  otherwise leak the user's tools onto the shared secondary).
- The HITL resume branch runs inside the turn's `try` block, after the user's ToolManager is swapped in.

**NOT in scope**: the dataset catalog binding of the resume (unchanged, `evict_tables=False`); the second
`ask_human` during a resume (TASK-6056); streaming paths.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `tool_clients()`; `sync_tools()` re-points every tool client |
| `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` | MODIFY | `tool_clients()` adds the secondary |
| `packages/ai-parrot/src/parrot/tools/context_bound.py` | MODIFY | `TOOL_SETTINGS`, `tool_manager_targets()` |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | bind all tool clients; resume branch inside the turn's try |
| `packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py` | MODIFY | singleton path binds all tool clients |
| `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py` | MODIFY | secondary, resume and `sync_tools` tests |
| `packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py` | MODIFY | secondary test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.context_bound import local_attributes          # context_bound.py (FEAT-949)
from parrot.bots.mixins import ModelSwitchingMixin                # bots/mixins/__init__.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/interfaces/tools.py
def sync_tools(self, llm: AbstractClient = None) -> None
# packages/ai-parrot/src/parrot/bots/mixins/model_switching.py
_secondary_client: Optional[AbstractClient]      # built by post_configure() via configure_llm()
# packages/ai-parrot-server/src/parrot/handlers/agent.py
async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response
async def _handle_hitl_resume(self, hitl_response, agent, session_id, user_id, request_session) -> web.Response
```

### Does NOT Exist
- ~~`AbstractBot.secondary_client`~~ — the secondary is the mixin's private `_secondary_client`.

---

## Acceptance Criteria

- [ ] Inside a user request, the secondary client's `tool_manager` is the user's; callers outside the request
      (and the shared instance afterwards) see the agent's own.
- [ ] A HITL resume runs `bot.resume()` with the user's ToolManager on the agent and its client, and the
      shared agent is unchanged afterwards.
- [ ] `sync_tools()` re-points the secondary along with the primary.
- [ ] The Telegram singleton path keeps the user's tools off the shared secondary.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`
- `pytest packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`

---

## Completion Note

- Task: TASK-6055
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: 9627c6ebcf5688edb7d6d232f095a133be011040
- Closed at (UTC): 2026-12-04T14:46:55+00:00
- Resolves: `issue:914860494830` (filed and implemented by `/sdd-fix`, implemented in a baseline tree at the
  PR #2272 tip `6097b47291` while that PR was open)

The resume branch now runs inside the turn's `try` block, after the user's ToolManager is swapped in.
`ToolInterface.tool_clients()` and `sync_tools()` cover every client that runs the bot's tools, and
`ModelSwitchingMixin` adds its secondary. `tool_manager_targets()` (context_bound) binds all of them per
request in `AgentTalk._run_agent_request` and the Telegram singleton path. The Telegram change is required:
with `sync_tools()` re-pointing the secondary, the old binding (agent and `_llm` only) would have written the
user's tools onto the shared secondary. `tool_manager_targets()` falls back to `_llm` for a bot without
`tool_clients`, because a Telegram test stand-in (`test_tenant_binding.py`) has none.

Validation: the three Validation Commands pass (70 tests). Mutation check: with the five source files reverted to
`6097b47291`, all four new TASK-6055 tests fail; with only the Telegram wrapper reverted, its secondary test fails.
Regression set (feature test contract, AgentTalk resume/rate-limit/SSE/upload tests, model switching, configure
and dataset-router bot tests, HITL ingress, all Telegram tests): 451 passed, 3 failed. The 3 failures are pre-existing:
they fail identically on `6097b47291` and on `origin/dev`, so they're filed as `issue:d669ff240e64`.

Deviation: two validation test files (`test_agent_tool_manager_scope.py`, `test_singleton_tool_manager_scope.py`)
are not in the feature's cached `test_contract`. `check_task_graph` warns `test-contract-task-tests-uncovered`.
Editing spec §4 of a feature with an open PR was out of scope.
