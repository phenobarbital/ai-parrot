# TASK-5832: Serialize HTTP agent tool scope through complete execution

**Feature**: FEAT-928 — Handler upload and tool isolation
**Spec**: `sdd/specs/handlers-agent-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5831
**Assigned-to**: unassigned
**Discovered-from**: `issue:85f77f0bcac6`

## Context

Put every AgentTalk continuation after agent resolution under a shared per-agent asyncio.Lock. Include default-tool calls, streaming and HITL. Schedule the complete locked continuation for background methods rather than an unprotected bound method. Restore exact agent and client tool state on success, exceptions and cancellation, including setup failures and Pandas tool replacements.

## Scope

Put every AgentTalk continuation after agent resolution under a shared per-agent asyncio.Lock. Include default-tool calls, streaming and HITL. Schedule the complete locked continuation for background methods rather than an unprotected bound method. Restore exact agent and client tool state on success, exceptions and cancellation, including setup failures and Pandas tool replacements.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Scoped implementation and regressions |
| `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py` | MODIFY | Scoped implementation and regressions |

## Codebase Contract (Anti-Hallucination)

Verified base: ea4fecb2f423dafd38449d0f9cee55ff133fd3cb. See spec §6 for exact signatures and line locations.
Existing imports: `from navigator.views import BaseView, BaseHandler`, `from aiohttp import web`, `import asyncio`, `import contextlib`, `from typing import Any`.
Navigator handle_upload(request=None, form_key=None, ext='.csv', preserve_filenames=True) returns (files, fields).
AgentTalk.post calls self.handle_upload(); _execute_agent_method schedules background methods; AbstractBot.session yields self; sync_tools writes _llm.tool_manager and enable_tools.
Does NOT exist: a general working clone_for_user implementation or existing SafeUploadMixin at this base.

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
      "path": "packages/ai-parrot-server/tests/handlers/test_agent_uploads.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk"
  ]
}
```

## Implementation Blueprint

At the unique anchor 'agent: AbstractBot = agent_or_response', retain resolution in post and call a new typed private continuation with parsed locals. Move the remainder through final _format_response before patch unchanged into that continuation. A private async context manager initializes/acquires the per-agent lock without an intervening await, snapshots original agent/client settings after acquisition, and restores them in finally before releasing. Snapshot/restore the original python_pandas entry only if a temporary session replacement was installed; do not roll back maintenance tool registrations. Move background scheduling to the post wrapper so the task acquires the same lock and enters the normal session; pass background=False to the continuation. Retrieve/log background errors. Preserve method validation where possible. Add Event-controlled concurrency tests to test_agent_uploads.py that execute post with distinct handler instances and a shared bot, plus setup exceptions, cancellation, stream and background cases. Do not copy the shared bot or provider client.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Use the class/method anchors in spec §6, each verified once. Preserve all unrelated handler behavior and imports.

### `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py` (MODIFY)

Define SafeUploadMixin.handle_upload with the Navigator signature, typed request and return values; always pass preserve_filenames=False.

### FILL IN checklist

- Implement the bounded behavior above and cover each edge case with executable tests.
- Recheck anchors in the implementation checkout before editing.

## Acceptance Criteria

- Scope and spec acceptance criteria for this module hold.
- Focused validation passes and changed code introduces no lint findings.
- Security regressions reproduce the original failure and pass after implementation.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agent_uploads.py -q`

## Test Specification

Event-controlled different-user and default-tool requests serialize on the same agent; separate agents progress independently; failures/cancellation restore exact manager and client bindings; streaming and background execution hold the lock.

## Agent Instructions

Implement in the FEAT-928 worktree. Run the validation commands with worktree PYTHONPATH. Commit only scoped files, record real completion evidence, and finalize using parrot sdd task finalize.

