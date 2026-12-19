---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
docs:
  policy: none
---

# Feature Specification — AgentTalk outcomes, session identity and journal ingress

**Feature ID**: FEAT-1058
**Status**: approved
**Date**: 2026-12-19
**Author**: agent:sdd-fix:a46b5f4a

## 1. Problem

AgentTalk converts pauses to HTTP success before telemetry finishes. Its error helper can turn unsupported
statuses into 400. Session hooks differ between request paths, journal ingress repeats argument forwarding,
and non-string DataFrame labels can drop an otherwise valid stream payload.

## 2. Scope and worktree

One worktree from origin/dev. Preserve the existing HTTP authentication, authorization and ownership checks.
No account data from callers can select the authorized identity. Preserve FEAT-1056 router persistence and
event checks and FEAT-1057 recorder behavior when reconciling overlapping files before merge.

## 3. Module breakdown and interface skeletons

### Preserve HTTP errors and paused turn status

issue:971bb491423c, issue:6e91df1ee8a3

- `packages/ai-parrot-server/src/parrot/handlers/agent.py` (AgentTalk._post_with_agent, AgentTalk._run_agent_request). Use self.json_response with unchanged message and status 410 or 503 in the two history exceptions. Build the paused response before finishing the active recorder as paused. Keep the outer finish idempotent and avoid classifying arbitrary 200 bodies.
- `packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py` (test_agenttalk_maps_session_deleted_and_hydration_failures). Exercise real response statuses for SessionDeletedError and HydrationUnavailableError. Do not stub self.error to return its argument.
- `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` (test_e2e_suspend_returns_paused). Capture the actual pause path under an active recorder and check paused status and the HTTP 200 envelope. Keep the disabled path working.

### Normalize DataFrame labels without losing values

issue:ee4b6964ed5e

- `packages/ai-parrot-server/src/parrot/handlers/agent.py` (_stream_data_payload). Build a frame view with string column labels before conversion to records. Detect duplicate normalized names before conversion and use the existing omission fallback on collision. Preserve the original frame and trial encoding.
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (test_stream_data_dataframe_becomes_records, test_stream_unserializable_data_is_omitted). Cover integers and mixed labels in both framings. Include colliding 1 and string 1, original-column immutability and an unsupported value.

### Propagate the authorized host identity at session entry

issue:f8c5674673dc

- `packages/ai-parrot-server/src/parrot/handlers/agent.py` (AgentTalk._handle_hitl_resume_inner, AgentTalk._session_identity). Resolve the trusted hook before consuming one-shot state. Forward authorized_identity in both resume branches. Preserve suspended session ownership checks and the default None path.
- `packages/ai-parrot-server/src/parrot/handlers/stream.py` (StreamHandler._bot_session). Add an async _session_identity(self, request: web.Request) host override returning None by default. Pass its result to session before preparing bytes. Keep denial mapping.
- `packages/ai-parrot-server/src/parrot/handlers/testing_handler.py` (BotConfigTestHandler.post). Mirror the asynchronous no-argument AgentTalk hook returning None by default. Pass only that trusted value to session.
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` (test_default_hook_passes_none, test_body_identity_ignored). Exercise default and overridden stream and test-handler hooks with a recording session. Check client-supplied identity is ignored and denial precedes output.
- `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` (_FakeAgentTalk, test_alive_records_then_resumes). Provide the default hook on the fake. Test both resume branches with a trusted override and verify failed hook lookup leaves suspended state intact.

### Expose a read-only journal to AgentTalk

issue:d09868c305b0

- `packages/ai-parrot/src/parrot/bots/base.py` (BaseBot.bind_hitl_journal). Add a read-only hitl_journal property returning Optional[HitlEventJournal] via getattr(self, '_hitl_journal', None). Preserve bind_hitl_journal storage.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py` (AgentTalk.post). Read getattr(agent, 'hitl_journal', None) for ingress. Preserve journal-free bots and resume exclusions.
- `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` (test_hitl_journal_reentry_routes_once). Assert the accessor before and after binding. Exercise normal and nested ingress, cancellation and stream closure with the recording journal.

### Remove redundant BaseBot.ask ingress re-entry

issue:d09868c305b0

- `packages/ai-parrot/src/parrot/bots/base.py` (BaseBot.ask). Keep the public signature and decorators. Extract the existing turn body into a private _ask_in_scope method with matching typed arguments. Pass arguments once through a local callable used in both paths. Replace the recursive BaseBot.ask call with this callable. Preserve hitl_message_scope and awaited cleanup.

### Remove redundant BaseBot.conversation ingress re-entry

issue:d09868c305b0

- `packages/ai-parrot/src/parrot/bots/base.py` (BaseBot.conversation). Keep the public signature and decorators. Extract the existing turn body into a private _conversation_in_scope method with matching typed arguments. Pass arguments once through a local callable used in both paths. Replace the recursive BaseBot.conversation call with this callable. Preserve hitl_message_scope and awaited cleanup.

### Remove redundant BaseBot.ask_stream ingress re-entry

issue:d09868c305b0

- `packages/ai-parrot/src/parrot/bots/base.py` (BaseBot.ask_stream). Keep the public signature and decorators. Extract the existing turn body into a private _ask_stream_in_scope method with matching typed arguments. Pass arguments once through a local callable used in both paths. Replace the recursive BaseBot.ask_stream call with this callable. Preserve _stream_in_hitl_scope and explicit async generator closure.

## 4. Test specification

Use local request doubles and the existing recording journal and clients. Exercise no-journal and nested
ingress paths, cancellation, trusted identity, explicit HTTP status codes and both stream encodings.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_conversation_read_error_mapping.py
- packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py
- packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py
- packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py
markers: none

## 5. Acceptance criteria

- [ ] Deleted returns 410 and unavailable returns 503 with existing public messages.
- [ ] One paused summary and unchanged successful HTTP pause envelope. Other 200s still succeed.
- [ ] Unique labels serialize as strings with original row values in both formats.
- [ ] Collisions and unsupported values omit data explicitly without mutating input.
- [ ] Only server-provided overrides reach authorized_identity. Default remains None.
- [ ] Identity cannot be supplied by request data. Denials prevent dispatch and preserve ownership checks.
- [ ] AgentTalk consumes a public read-only journal. Unbound bots work unchanged.
- [ ] Bound ingress produces one audit scope and retains existing identity.
- [ ] No recursive ingress call or duplicate subclass dispatch. Preserve all keyword arguments and defaults.
- [ ] Open a single scope only when a journal exists and no current message is bound. Restore context on every exit.

## 6. Codebase contract

Use AgentTalk._session_identity as the trusted default contract. Preserve active recorder ownership via
current_turn_recorder from parrot.observability.turn. BaseBot already imports HitlEventJournal,
current_hitl_message, hitl_message_scope and _stream_in_hitl_scope. Retain decorated public signatures,
including the async generator protocol. Keep each high-impact entry point in a separate task.

## 7. External dependencies

No new packages. Use existing aiohttp response helpers and pandas. Never send live requests during tests.
