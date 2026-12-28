# TASK-6674: Propagate the authorized host identity at session entry

**Feature**: FEAT-1058 — AgentTalk outcomes, session identity and journal ingress
**Spec**: `sdd/specs/handlers-agent-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6673
**Assigned-to**: unassigned
**Discovered-from**: `issue:f8c5674673dc`

## Context

- _session_identity not applied to HITL resume / stream.py / testing_handler session() calls

## Scope

Propagate the authorized host identity at session entry. TASK-6673 also modifies handlers/agent.py. Serialize these overlapping writers. Restrict the work to the acceptance cases here. Preserve authorization, request ownership,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | AgentTalk._handle_hitl_resume_inner, AgentTalk._session_identity |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | StreamHandler._bot_session |
| `packages/ai-parrot-server/src/parrot/handlers/testing_handler.py` | MODIFY | BotConfigTestHandler.post |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` | MODIFY | test_default_hook_passes_none, test_body_identity_ignored |
| `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` | MODIFY | _FakeAgentTalk, test_alive_records_then_resumes |
| `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` | MODIFY | Added at review: the `view` fixture `_FakeView` also calls the resume path and needs the default hook |

## Codebase Contract

### Verified Imports

Use the existing session protocol and the host hook type from AgentTalk. Use web.Request in StreamHandler. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

No trusted identity can be inferred from caller payloads.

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
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/testing_handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._session_identity",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session",
    "sym:packages/ai-parrot-server/src/parrot/handlers/testing_handler.py#BotConfigTestHandler.post",
    "sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_default_hook_passes_none",
    "sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_body_identity_ignored",
    "sym:packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py#_FakeAgentTalk",
    "sym:packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py#test_alive_records_then_resumes"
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
# AgentTalk._handle_hitl_resume_inner L2067, 1 occurrence(s)
async def _handle_hitl_resume_inner(
# AgentTalk._session_identity L716, 1 occurrence(s)
async def _session_identity(self) -> Optional["PermissionContext"]:
```

Resolve the trusted hook before consuming one-shot state. Forward authorized_identity in both resume branches. Preserve suspended session ownership checks and the default None path.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```python
# StreamHandler._bot_session L349, 1 occurrence(s)
async def _bot_session(self, request: web.Request, context: _StreamRequest) -> AsyncIterator[None]:
```

Add an async _session_identity(self, request: web.Request) host override returning None by default. Pass its result to session before preparing bytes. Keep denial mapping.

### `packages/ai-parrot-server/src/parrot/handlers/testing_handler.py` (MODIFY)

```python
# BotConfigTestHandler.post L128, 1 occurrence(s)
async def post(self) -> web.Response:
```

Mirror the asynchronous no-argument AgentTalk hook returning None by default. Pass only that trusted value to session.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` (MODIFY)

```python
# test_default_hook_passes_none L90, 1 occurrence(s)
async def test_default_hook_passes_none(monkeypatch, stream):
# test_body_identity_ignored L109, 1 occurrence(s)
async def test_body_identity_ignored(monkeypatch, stream):
```

Exercise default and overridden stream and test-handler hooks with a recording session. Check client-supplied identity is ignored and denial precedes output.

### `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` (MODIFY)

```python
# _FakeAgentTalk L53, 1 occurrence(s)
class _FakeAgentTalk:
# test_alive_records_then_resumes L224, 1 occurrence(s)
async def test_alive_records_then_resumes(view, fake_agent, fake_manager, fake_request_session):
```

Provide the default hook on the fake. Test both resume branches with a trusted override and verify failed hook lookup leaves suspended state intact.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Only server-provided overrides reach authorized_identity. Default remains None.
- [ ] Identity cannot be supplied by request data. Denials prevent dispatch and preserve ownership checks.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6674
- Feature: handlers-agent-tech-debt
- Implementation SHA: 1da5e76229a17149d11fa7a436de419c47576f99
- Closed at (UTC): 2026-12-19T23:03:54+00:00
- Fix commits: 2b4d649b8e3f92bd683aec6341a07c7a4f05a092

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 3 (2 failed task validation, salvaged) · Duration: 668s · Tokens: n/a. Review added tests/test_hitl_web_suspend_resume.py (_FakeView hook), missed by the task file list; all 43 tests of the three affected files pass. |
