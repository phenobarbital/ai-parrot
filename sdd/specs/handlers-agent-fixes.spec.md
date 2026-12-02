---
type: feature
base_branch: dev
status: approved
projects: [server]
tags: [security, uploads, request-isolation]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: Handler upload and tool isolation

**Feature ID**: FEAT-928
**Date**: 2026-12-01
**Author**: Codex
**Status**: approved

## 1. Motivation & Business Requirements

Fix the two claimed issues in FixPlan group `fixgroup:f183f0b3eeac`:
`issue:0eb1aa852d81` permits client filenames to select temporary upload paths;
`issue:85f77f0bcac6` lets concurrent HTTP requests observe another user's tools.
Authorization is the explicit sdd-fix invocation, including its whole-group selection.

## 2. Architectural Design

Add SafeUploadMixin before Navigator's handler base in every affected concrete handler.
Its signature matches Navigator's handle_upload, but always delegates with
preserve_filenames=False. Original filenames remain metadata; temporary paths are
allocated independently for every file. AgentVoiceTalk inherits the policy from AgentTalk.

Serialize AgentTalk execution using one asyncio.Lock owned by the shared agent.
Acquire before hydration, PBAC filtering, manager selection, and client synchronization.
Hold through streaming, tool execution, and restoration; lock requests without custom
tools as well. Split post after agent resolution into a locked continuation. Background
method execution schedules that entire continuation, with background=False internally,
so its lock and selected tools outlive the immediate HTTP response. Restore exact manager,
enable_tools, and primary-client tool bindings even when setup fails or is cancelled.
Preserve bot identity and persistent maintenance-method updates; do not shallow-copy bots.

## 3. Module Breakdown

### Module 1 — Upload policy

- Create `packages/ai-parrot-server/src/parrot/handlers/uploads.py`.
- Modify agent.py, chat.py, comm_center.py and stores/handler.py to inherit SafeUploadMixin.
- Extend `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py`.
- Interface: `SafeUploadMixin.handle_upload(self, request=None, form_key=None, ext='.csv', preserve_filenames=True)` returns the inherited `(files, fields)` pair.

### Module 2 — Serialized agent continuation

- Modify agent.py; extend test_agent_uploads.py with deterministic request-overlap regressions.
- Private continuation accepts the resolved agent and previously parsed request state.
- Per-agent lock is initialized without an intervening await; separate bots remain concurrent.
- Background exceptions are retrieved and logged so failures do not become orphan task warnings.
- Depends on Module 1 because both modify agent.py and its tests.

## 4. Test Specification

Run the real Navigator multipart writer against temporary directories for traversal,
absolute names, repeated filenames, form fields and explicit preserve_filenames=True.
Exercise concrete handler inheritance, including voice with STT stubbed.
Use asyncio Events to force two requests to overlap and assert agent/client tool bindings
inside each request. Cover a default-tool request, cancellation, setup exceptions,
streaming and background maintenance methods; assert original state after completion.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_agent_uploads.py
- packages/ai-parrot-server/tests/handlers/test_agent_voice.py
- packages/ai-parrot-server/tests/handlers/test_agent_voice_integration.py
- packages/ai-parrot-server/tests/handlers/test_agent_voice_stt_only.py
- packages/ai-parrot-server/tests/handlers/test_comm_center_handler.py
markers: none

## 5. Acceptance Criteria

- Client filenames cannot choose upload destinations, including absolute/traversal names.
- Identical filenames produce different files within and across requests; metadata remains intact.
- All listed handlers use the policy, including VectorStoreHandler's explicit preserve request.
- Concurrent AgentTalk calls cannot observe another request's agent or client tool bindings.
- Default-tool, streaming and background-method calls participate in the same serialization.
- Exceptions and cancellation restore state and release the lock.
- Focused regression tests pass; no new lint findings.

## 6. Codebase Contract

Verified at `ea4fecb2f423dafd38449d0f9cee55ff133fd3cb`.

- `navigator.views.BaseHandler.handle_upload(request=None, form_key=None, ext='.csv', preserve_filenames=True)` in installed navigator/views/base.py:490 returns file_path/file_name/mime_type entries grouped by field. False selects NamedTemporaryFile rather than tempdir/client-filename.
- AgentTalk.post resolves agent at agent.py:1653; hydration starts at 1665; manager swap at 1800; session yields the original bot at AbstractBot.session, abstract.py:5415.
- ToolInterface.sync_tools at interfaces/tools.py:387 assigns `_llm.tool_manager` and `_llm.enable_tools`.
- `_execute_agent_method` at agent.py:857 schedules a detached method when background=True.
- `ToolManager.clone` shares tool instances and drops MCP state; it is not a full agent clone.
- Does NOT exist: a general implemented AbstractBot.clone_for_user; its base raises NotImplementedError. No existing SafeUploadMixin.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-server/src/parrot/handlers/uploads.py | CREATE | — | — |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | class AgentTalk(BaseView): | 1 |
| packages/ai-parrot-server/src/parrot/handlers/chat.py | MODIFY | class ChatHandler(BaseView): / class BotManagement(BaseView): | 1 each |
| packages/ai-parrot-server/src/parrot/handlers/comm_center.py | MODIFY | class CommCenterHandler(BaseHandler): | 1 |
| packages/ai-parrot-server/src/parrot/handlers/stores/handler.py | MODIFY | class VectorStoreHandler(BaseView): | 1 |
| packages/ai-parrot-server/tests/handlers/test_agent_uploads.py | MODIFY | class TestUploadPersistence: | 1 |

## 7. Implementation Notes & Constraints

No new dependency or provider SDK call. Keep source edits within the server distribution.
Do not modify the installed Navigator package. Per-bot HTTP throughput is serialized;
independent bots remain parallel. Other integration wrappers keep their existing policies.
Use the shared venv with worktree PYTHONPATH and save logs under artifacts/logs.

## 8. Open Questions

None. Independent review will validate serialization lifetime and cleanup boundaries.

## 9. Design Research Cross-Check

Read-only Codex reviewer confirmed serialization and rejected shallow-copying the bot/client:
copying loses maintenance-method state and retains shared callbacks/client lifecycle state.

## 10. Documentation

Policy: none. Internal security correction with unchanged upload response schemas.

## Worktree Strategy

Use `.parrot/worktrees/feat-FEAT-928-handlers-agent-fixes`, base origin/dev.
Tasks serialize because they modify the same handler and regression file.
