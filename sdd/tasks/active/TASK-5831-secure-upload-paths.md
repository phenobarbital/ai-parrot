# TASK-5831: Force unique upload paths in affected handlers

**Feature**: FEAT-928 — Handler upload and tool isolation
**Spec**: `sdd/specs/handlers-agent-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0eb1aa852d81`

## Context

Implement SafeUploadMixin and insert it before Navigator's handler base in AgentTalk, ChatHandler, BotManagement, CommCenterHandler and VectorStoreHandler. AgentVoiceTalk inherits the policy. Force preserve_filenames=False even if callers pass True. Keep the existing file metadata and multipart field/filter/default-extension contract.

## Scope

Implement SafeUploadMixin and insert it before Navigator's handler base in AgentTalk, ChatHandler, BotManagement, CommCenterHandler and VectorStoreHandler. AgentVoiceTalk inherits the policy. Force preserve_filenames=False even if callers pass True. Keep the existing file metadata and multipart field/filter/default-extension contract.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/uploads.py` | CREATE | Scoped implementation and regressions |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Scoped implementation and regressions |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | Scoped implementation and regressions |
| `packages/ai-parrot-server/src/parrot/handlers/comm_center.py` | MODIFY | Scoped implementation and regressions |
| `packages/ai-parrot-server/src/parrot/handlers/stores/handler.py` | MODIFY | Scoped implementation and regressions |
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
      "path": "packages/ai-parrot-server/src/parrot/handlers/uploads.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/chat.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/comm_center.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stores/handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agent_uploads.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#BotManagement",
    "sym:packages/ai-parrot-server/src/parrot/handlers/comm_center.py#CommCenterHandler",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stores/handler.py#VectorStoreHandler"
  ]
}
```

## Implementation Blueprint

Create uploads.py with a typed async handle_upload override accepting request, form_key, ext and preserve_filenames. Delegate to super().handle_upload with all arguments forwarded except preserve_filenames=False; return its pair unchanged. Imports: typing.Any and aiohttp.web. Add relative imports and replace each verified class anchor with SafeUploadMixin first in its bases. Extend TestUploadPersistence's module with actual Navigator writes in tmp_path, synthetic multipart parts/readers and parametrized concrete handler classes. Test absolute and traversal names against an outside sentinel, repeated names and concurrent uploads, metadata, form_key and ext. Do not patch the writer itself.

### `packages/ai-parrot-server/src/parrot/handlers/uploads.py` (CREATE)

Define SafeUploadMixin.handle_upload with the Navigator signature, typed request and return values; always pass preserve_filenames=False.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Use the class/method anchors in spec §6, each verified once. Preserve all unrelated handler behavior and imports.

### `packages/ai-parrot-server/src/parrot/handlers/chat.py` (MODIFY)

Use the class/method anchors in spec §6, each verified once. Preserve all unrelated handler behavior and imports.

### `packages/ai-parrot-server/src/parrot/handlers/comm_center.py` (MODIFY)

Use the class/method anchors in spec §6, each verified once. Preserve all unrelated handler behavior and imports.

### `packages/ai-parrot-server/src/parrot/handlers/stores/handler.py` (MODIFY)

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

Traversal/absolute filenames do not overwrite a sentinel; repeated filenames allocate distinct paths; concrete handlers and voice honor safe allocation; form fields, filters and original filenames remain usable.

## Agent Instructions

Implement in the FEAT-928 worktree. Run the validation commands with worktree PYTHONPATH. Commit only scoped files, record real completion evidence, and finalize using parrot sdd task finalize.

