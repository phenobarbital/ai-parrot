# TASK-6672: Preserve HTTP errors and paused turn status

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:971bb491423c`
**Discovered-from**: `issue:6e91df1ee8a3`

## Context

- AgentTalk paused HITL turn is summarized as success, never paused
- AgentTalk 410/503 branches answer 400: navigator BaseHandler.error maps only 400/401/403/404/406/412/428

## Scope

Preserve HTTP errors and paused turn status. First writer of handlers/agent.py and the status regression cases. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | AgentTalk._post_with_agent, AgentTalk._run_agent_request |
| `packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py` | MODIFY | test_agenttalk_maps_session_deleted_and_hydration_failures |
| `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` | MODIFY | test_e2e_suspend_returns_paused |

## Codebase Contract

### Verified Imports

Use current_turn_recorder from parrot.observability.turn and existing web.json_response. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

No special HTTP status distinguishes a paused envelope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request",
    "sym:packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py#test_agenttalk_maps_session_deleted_and_hydration_failures",
    "sym:packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py#test_e2e_suspend_returns_paused"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# AgentTalk._post_with_agent L2641, 1 occurrence(s)
async def _post_with_agent(
# AgentTalk._run_agent_request L2509, 1 occurrence(s)
async def _run_agent_request(
```

Use self.json_response with unchanged message and status 410 or 503 in the two history exceptions. Build the paused response before finishing the active recorder as paused. Keep the outer finish idempotent and avoid classifying arbitrary 200 bodies.

### `packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py` (MODIFY)

```python
# test_agenttalk_maps_session_deleted_and_hydration_failures L53, 1 occurrence(s)
def test_agenttalk_maps_session_deleted_and_hydration_failures():
```

Exercise real response statuses for SessionDeletedError and HydrationUnavailableError. Do not stub self.error to return its argument.

### `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` (MODIFY)

```python
# test_e2e_suspend_returns_paused L316, 1 occurrence(s)
async def test_e2e_suspend_returns_paused(manager, sus_store, fake_redis):
```

Capture the actual pause path under an active recorder and check paused status and the HTTP 200 envelope. Keep the disabled path working.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Deleted returns 410 and unavailable returns 503 with existing public messages.
- [ ] One paused summary and unchanged successful HTTP pause envelope. Other 200s still succeed.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py -q`
- `pytest packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6672
- Feature: handlers-agent-tech-debt
- Implementation SHA: df7f4e6a7bc83c5f7674309d6ea7b4172c176de6
- Closed at (UTC): 2026-12-19T22:37:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 214s · Tokens: 3063852 in / 11211 out |
