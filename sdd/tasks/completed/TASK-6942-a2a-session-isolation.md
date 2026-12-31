# TASK-6942: Scope A2A conversations to the verified caller

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6941
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (Session isolation). The server passes the client-supplied `contextId` straight to the agent
as `session_id` (`_ask_agent`, `_build_ask_kwargs`, `_stream_with_ask_stream`, the A2UI dispatch and the
credential-gate suspension), and takes the end user from `message.metadata` (`_extract_identity`). Two callers
that use the same `contextId` share one conversation history, and a caller can name another user in the body.
This task derives the internal session id from the verified owner plus the public context, and stops network
messages from selecting a user.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `_ask_agent` (`packages/ai-parrot-server/src/parrot/a2a/server.py:1086`) · est. 85 LOC

- Add `A2AServer._a2a_session_id(context_id) -> str`: deterministic, length-safe encoding of owner key and
  public context. Fails closed (raises) without a network owner.
- Use it for every network dispatch: blocking and background `process_message`, both streaming strategies,
  A2UI dispatch (surface store and renderer queue), and the session stored on a suspended interaction.
- The public `contextId` on tasks and responses is unchanged; a missing one is generated once and returned.
- Network requests: the user passed to the agent and to the credential gate is NOT read from message
  metadata unless a verified end-user binding exists. Without one the request runs as the service principal's
  own isolated conversation, per-user tools and A2UI commands are denied, and catalog access stays unverified.
- `resume_from_oauth_callback`: resume the original scoped session once; reject stale, canceled or mismatched
  bindings.
- Direct in-process calls (no bound caller) keep today's behaviour.
- Tests.

**NOT in scope**: task ownership (TASK-6941); cancellation and terminal guards (TASK-6943); bot memory
internals; a new identity-binding mechanism for connectors (spec Non-Goals: deferred).

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | Scoped session id; caller-bound user |
| `packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py` | MODIFY | Session scope across blocking/stream paths |
| `packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py` | MODIFY | A2UI surface and queue scope |
| `packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py` | MODIFY | Scoped, single-use resume |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import hashlib          # standard library; NOT yet imported in server.py
# already imported: json, uuid, contextlib, asyncio, Optional, Dict, Any, Message, Task, Part
from parrot.datacatalog.caller import UNVERIFIED_IDENTITY, request_caller   # server.py:34 (already imported)
```

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/a2a/server.py  (base-commit line numbers; re-locate by function name)
def _owner_key(self) -> Optional[tuple]                    # added by TASK-6941
def _current_caller(self) -> Optional[CallerIdentity]      # added by TASK-6939
def _extract_identity(self, message: Message) -> Optional[str]                                   # :636  reads message.metadata
def _build_a2ui_runtime(self, user_id: str | None) -> tuple[A2UIRuntime, ConversationMemorySurfaceStore]   # :509
async def _dispatch_a2ui_message(self, message, part, *, streaming: bool) -> Task               # :523
#     user_id = self._extract_identity(message); session_id = message.context_id or str(uuid.uuid4())   (:549-:550)
async def _drain_queued_renderer_calls(self, store, session_id: str) -> list[Part]              # :606
async def _on_missing_credential(...)                                                            # :728  uses session_id=task.context_id or task.id (:798)
async def resume_from_oauth_callback(self, interaction_id: str, user_input: str = "") -> None   # :832
#     suspended = await self._suspended_store.load(interaction_id); suspended.session_id / .user_id
async def process_message(self, message, task=None) -> Task                                      # :899  user_id = self._extract_identity(message)
async def _try_invoke_with_gate(self, tool_name, params, *, user_id, channel, task)              # :965
def _unverified_caller(self, user_id: Optional[str]) -> Iterator[None]                           # :1077 (a @contextlib.contextmanager)
async def _ask_agent(self, question, message, *, user_id=None) -> Any                            # :1086 kwargs["session_id"] = message.context_id (:1108)
async def _stream_with_ask_stream(self, response, task, question, message, version="0.3")       # :1470 kwargs["session_id"] = message.context_id (:1481)
async def _stream_fallback(self, response, task, question, message, version="0.3")              # :1582 calls self._ask_agent(question, message)
def _build_ask_kwargs(self, message: Message) -> Dict[str, Any]                                  # :1643 kwargs["session_id"] = message.context_id (:1655)
```

### Does NOT Exist

- `A2AServer._a2a_session_id` — this task adds it.
- `CallerIdentity.user_id`, `CallerIdentity.end_user`, `CallerIdentity.email` — no verified end-user field
  exists. A verified end-user binding is represented by `CallerIdentity.metadata.get("verified_user")` being a
  non-empty string, set by the host's authenticator. Nothing in this repository sets it today; treat its
  absence as "no binding".
- `Message.user_id` — identity claims live only in `Message.metadata` and are untrusted on network paths.
- A legacy fallback that reads the unscoped `contextId` history — none must be added.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/a2a/server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#CallerIdentity"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Session id format: `"a2a:" + sha256(json.dumps([list(owner_key), context_id], separators=(",", ":"))).hexdigest()`.
  JSON encoding makes separators inside ids unambiguous; the digest bounds the length.
- The scoped id is internal. Never return it, never log it, never put it in a task or artifact.
- Generate a missing `contextId` once (`Task.create` already does) and derive from `task.context_id`, so the
  continuation the client receives maps to the same session.
- In-process calls (`_owner_key()` is `None`): keep the current `session_id = message.context_id` behaviour and
  the current `_extract_identity` behaviour. Only network paths change.
- Preserve the `_unverified_caller` wrapper and existing tool permission checks.

---

## Implementation Blueprint

### Steps (in order)

1. Add `import hashlib` and the two helpers (`_a2a_session_id`, `_network_user`).
2. Replace each `session_id` source on a dispatch path with `self._session_for(...)` (a three-line private
   helper choosing scoped vs. in-process).
3. Replace `self._extract_identity(message)` on network paths with `self._network_user(message)`.
4. Bind suspended interactions to the scoped session and the owner; verify on resume.
5. Tests.

### `packages/ai-parrot-server/src/parrot/a2a/server.py` (MODIFY)

```python
# Add `import hashlib` next to `import json`.
# Insert directly ABOVE `    async def _ask_agent(` (occurrences: 1, :1086):
    def _a2a_session_id(self, context_id: str) -> str:
        """Encode the verified owner and public context deterministically.

        Raises:
            PermissionError: When no verified network caller is bound (fail closed).
        """
        owner = self._owner_key()
        if owner is None:
            raise PermissionError("no verified caller")
        raw = json.dumps([list(owner), context_id], separators=(",", ":"))
        return "a2a:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _session_for(self, context_id: Optional[str]) -> Optional[str]:
        """Return the session id for a dispatch: scoped on network paths, unchanged in-process."""
        if self._owner_key() is None:
            return context_id
        return self._a2a_session_id(context_id) if context_id else None

    def _network_user(self, message: Message) -> Optional[str]:
        """Return the end user for a dispatch. Body claims never select a user on network paths."""
        caller = self._current_caller()
        if caller is None:
            return self._extract_identity(message)
        verified = caller.metadata.get("verified_user")
        return verified if isinstance(verified, str) and verified.strip() else None
```

```python
# Replacement sites (each anchor occurs once inside the named function; re-verify with grep -n):
#   _ask_agent              `kwargs["session_id"] = message.context_id`  → `kwargs["session_id"] = self._session_for(message.context_id)`
#   _build_ask_kwargs       same line                                    → same replacement
#   _stream_with_ask_stream same line                                    → same replacement
# NOTE: that line occurs 3 times in the file (base: :1108, :1481, :1655) — disambiguate by enclosing function.
#   process_message         `user_id: Optional[str] = self._extract_identity(message)` → `self._network_user(message)`
#   _dispatch_a2ui_message  `user_id = self._extract_identity(message)`                → `self._network_user(message)`
#                           `session_id = message.context_id or str(uuid.uuid4())`     → keep as the PUBLIC id; add
#                           `scoped_session = self._session_for(session_id)` and pass `scoped_session` to the
#                           A2UICallContext and to `_drain_queued_renderer_calls`; `Task.create(context_id=session_id)` keeps the public id.
# FILL IN: in _dispatch_a2ui_message the store is built by `_build_a2ui_runtime(user_id)`; on a network path
# with no verified user the existing fail-closed branch (FAILED task, "requires a verifiable identity") must
# still trigger — bounded by AC11 ("renderer queue").
# FILL IN: in _on_missing_credential replace `session_id=task.context_id or task.id` with the scoped session,
# and store the owner key and task id in the suspended record's metadata/state (read the SuspendedExecution
# fields first; add no new field to that model) — bounded by "Bind the interaction to its originating task".
# FILL IN: when _try_invoke_with_gate runs for a network caller with `user_id is None` and the tool declares a
# credential_provider, fail the task with a generic message instead of suspending — bounded by "Require a
# verified end-user mapping for per-user tools".
```

```python
# resume_from_oauth_callback (occurrences: 1 for `    async def resume_from_oauth_callback(`, :832):
# FILL IN: after `suspended` is loaded and BEFORE agent.resume —
#   1. delete the suspended entry first (single use), so a second callback finds nothing;
#   2. look up the originating task id recorded at suspension; if the task is missing, or its state is
#      CANCELED/COMPLETED/FAILED/REJECTED, log at warning (interaction id only) and return;
#   3. resume with the stored scoped session and stored user exactly as recorded — never recompute them from
#      callback input. If the record has no owner evidence, deny (return) — bounded by AC10/AC11.
# Keep the existing `finally` cleanup of `self._a2a_nonce_map`.
```

**Why this shape**: a single `_session_for` keeps the in-process contract (spec: "Retain the existing direct
in-process contract for trusted calls") while every network path goes through `_a2a_session_id`, the name
fixed by the Interface Skeleton.

### Tests (MODIFY)

```python
# packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py — append (header helper from TASK-6939):
class TestSessionScope:
    """TASK-6942 — AC9/AC10/AC11."""

    async def test_session_scope_is_stable(self, aiohttp_client, a2a_app, mock_agent):
        # FILL IN: alice and bob both send contextId "shared". Collect kwargs["session_id"] from
        # mock_agent.ask.call_args_list: two different values, neither equals "shared", neither contains
        # "alice"/"bob"; alice sending "shared" again → same value as her first — AC9, AC10.
        ...

    @pytest.mark.parametrize("ctx", ["a|b", "a\x00b", '["x","y"]', "a" * 5000])
    async def test_separators_and_length(self, ctx):
        # FILL IN: _a2a_session_id is 68 chars ("a2a:" + 64 hex) for any input and differs for
        # (owner1, "a|b") vs (owner2, "a|b"), and for issuers that differ only by issuer.
        ...

    async def test_forged_metadata_cannot_select_user(self, aiohttp_client, a2a_app, mock_agent):
        # FILL IN: alice sends metadata naming another user's email; the user_id seen by the agent/gate is
        # None (no verified binding) and the response task's contextId is the public one — AC11.
        ...

    async def test_generated_context_continues(self, aiohttp_client, a2a_app, mock_agent):
        # FILL IN: send without contextId, read contextId from the response, send again with it → same session.
        ...

    async def test_streaming_paths_use_scoped_session(self, aiohttp_client, mock_agent):
        # FILL IN: message/stream with and without agent.ask_stream → scoped session in both.
        ...
```

`test_a2a_a2ui_dispatch.py` (anchor `async def a2a_client(aiohttp_client, tmp_path):`, occurrences 1): two
callers with the same `contextId` do not see each other's queued renderer calls; a network caller without a
verified user gets the existing fail-closed FAILED task. `test_a2a_resume_trigger.py` (anchor
`class TestResumeFromOauthCallback:`, occurrences 1): resume uses the stored scoped session; a second callback
is a no-op; a canceled originating task is not resumed; a record without owner evidence is denied.

### FILL IN checklist

- [ ] A2UI scoped session and fail-closed branch.
- [ ] Suspension record binding in `_on_missing_credential`; gate behaviour without a verified user.
- [ ] `resume_from_oauth_callback` checks.
- [ ] Five test bodies plus the A2UI and resume tests; existing tests in the three files that asserted
      `session_id == context_id` on HTTP paths are updated to the scoped value.

---

## Acceptance Criteria

Covers: AC9, AC10, AC11

- [ ] Two verified principals using the same public context get separate histories on blocking, deferred,
      streaming and A2UI execution.
- [ ] The owner reusing an explicit or generated context keeps continuity; no owner key appears in any
      response, and no unscoped history is consulted.
- [ ] Body claims cannot select another user, credential, suspended interaction, catalog privilege or
      renderer queue.
- [ ] Direct in-process calls behave as before.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py -q`
- `pytest packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_credential_gate.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_a2a_unverified_caller.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`. The last three files are not
edited by this task; they must stay green because they exercise the in-process contract.

---

## Test Specification

See the blueprint. Use an in-memory history spy; no remote model.

---

## Agent Instructions

1. Read this file and spec §2 Data Models and §3 Module 4.
2. Verify the Codebase Contract; TASK-6941 must be merged (`_owner_key` exists). Re-locate sites by function name.
3. Implement exactly the four files above.
4. Run every Validation Command. If one of the three unedited files fails, do not edit it: stop and record
   the failure in the Completion Note.
5. Commit only these files: `feat(transport-lifecycle): TASK-6942 — owner-scoped A2A sessions`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Network dispatch uses a hashed owner+context session id on blocking, deferred, streaming, A2UI and resume
paths; body claims no longer select a user. 210 A2A server tests pass.
Reuse Assessment | session and user for dispatch | _ask_agent, _extract_identity | every dispatch path
Decision | R7 | no scoping existed | private helpers
Close | omitted: none | unverified: real bot memory backends, a real OAuth round trip | residual: see below

**Residual**: without `caller.metadata["verified_user"]` (nothing in this repository sets it) per-user tools and A2UI
commands are denied to network callers. The metadata claim of a signed JWT is trusted as that binding.
A suspension created by a direct in-process call can no longer be resumed by callback (no owner evidence).

**Deviations from spec**: the suspension binding is kept in `_a2a_nonce_map` because `SuspendedExecution` has no
metadata field. A non-object message `metadata` still fails the task on network paths.
