# TASK-6025: WebSocket reauth session restore and streaming review leftovers

**Feature**: FEAT-960 — AgentTalk WebSocket reauth and streaming review leftovers
**Spec**: `sdd/specs/handlers-agent-fixes-4.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:895772a07d6a`, `issue:6c5f199ad5c0`, `issue:62a7d6a42df3`, `issue:8b93c523449d`

---

## Context

This task fixes the four ledger issues `/sdd-fix fixgroup:be2ccf6075d2` kept. Its eight FEAT-949 issues went back to
the live FEAT-949 worker.

- `issue:895772a07d6a` (major): the FEAT-953 merge left `test_ws_preauth_does_not_need_session_storage` red on `dev`.
  It asserts the pre-merge `request["authenticated"]`, which contradicts dev's TASK-6014 preauth (forward a bearer
  clone, never mark the request authenticated).
- `issue:6c5f199ad5c0` (minor): a rejected WebSocket principal switch leaves the other user's navigator-session
  cached on the request.
- `issue:62a7d6a42df3` (minor): the stale preauth docstring, and the repeated abort and reap pair in
  `_sse_tool_events`.
- `issue:8b93c523449d` (low): `Accept: text/event-stream;q=0` selects SSE, the 400 echoes an unbounded value, and
  `_SUPERUSER_ASK_KEYS` is a stale name. Its wiki Order item is already fixed on `dev` (`486b5bcbd7`).

Implements spec §2 and §3 Modules 1 and 2.

---

## Scope

- `stream.py`: snapshot and restore the four navigator-session request keys around the candidate-principal
  resolution in `_retain_rate_limit_token`. Correct the preauth docstring. Rename `_SUPERUSER_ASK_KEYS` to
  `_LLM_OVERRIDE_ASK_KEYS`.
- `agent.py`: add a nested `_abort_and_reap()` helper in `_sse_tool_events` and use it at the four sites. Make
  `_resolve_stream_format` parse `Accept` media ranges with `q`, and give the `ValueError` a fixed message.
- Tests: rewrite the stale preauth test and add the reauth-session regression test (`test_stream_rate_limit.py`).
  Add the Accept `q` cases and the bounded-error assertion (`test_agenttalk_sse_stream.py`).
- Wiki: add the `q=0` exception to the Accept sentence of `wiki/server/agenttalk-streaming.md`.

**NOT in scope**:
- `agent_rate_limit.py`, which FEAT-959 owns.
- Any FEAT-949 dataset-context code in `agent.py`.
- Other handshake, admission or error-frame behaviour.
- Wildcard Accept ranges.
- Swapping in `client_input.LLM_OVERRIDE_KEYS`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Session-key snapshot/restore, docstring, constant rename |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_abort_and_reap` helper, Accept `q` parsing, fixed error text |
| `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py` | MODIFY | Rewrite stale preauth test, add reauth-session regression test |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Accept `q` cases, bounded error |
| `wiki/server/agenttalk-streaming.md` | MODIFY | Accept sentence: `q=0` exception |

---

## Codebase Contract (Anti-Hallucination)

Verified at `0b37e2a9e4` (`origin/dev`).

### Verified Imports
```python
from navigator_session import get_session  # verified: handlers/stream.py:9
from navigator_session.conf import SESSION_OBJECT  # verified: handlers/stream.py:10
# navigator-session 1.1.1 conf.py also defines SESSION_REQUEST_KEY (:30), SESSION_KEY (:43), SESSION_ID (:44)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/stream.py
_SUPERUSER_ASK_KEYS = ("llm", "model")  # line 84; used at line 278
async def _retain_rate_limit_token(self, request: web.Request, decoded: tuple[str | None, Dict[str, Any]]) -> bool  # line 727
#   line 756: candidate_principal = await resolve_agent_talk_principal(request)
@staticmethod
def _restore_rate_limit_identity(request, previous_token, previous_principal, missing) -> None  # line 766
async def _ws_subprotocol_preauth_middleware(self, request: web.Request, handler)  # line 841; docstring 867-868

# packages/ai-parrot-server/src/parrot/handlers/agent.py
async def _sse_tool_events(stream_resp, turn_id, *, transport=None)  # line 152 (asynccontextmanager)
#   nested def abort() -> None at line 239; abort + gather pairs at 256-257, 260-261, 279-280, 290-291
def _resolve_stream_format(self, stream_format: Any) -> str  # line 727; substring test at 741, ValueError at 748

# packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py
def _ws_request(app)  # line 77
def _token_auth(tokens)  # line 82
async def test_ws_preauth_does_not_need_session_storage(monkeypatch)  # line 372; stale assert at 385

# packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
def _selector(accept)  # line 412
```

### Does NOT Exist
- ~~`_abort_and_reap`~~, ~~`_LLM_OVERRIDE_ASK_KEYS`~~: created by this task.
- ~~A test asserting navigator-session keys after a rejected reauth~~: created by this task.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    },
    {
      "path": "wiki/server/agenttalk-streaming.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._retain_rate_limit_token",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._restore_rate_limit_identity",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._resolve_stream_format"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Restore the session keys on both rejection paths and before any other resolver exception propagates. A key that
  was absent is removed, not set to `None`. Accepted renewals keep the candidate's state.
- Leave the order of `abort()`, `gather`, logging and `raise` at each of the four `_sse_tool_events` sites unchanged.
- Accept: only an exact `text/event-stream` media type (case-insensitive, parameters stripped) with `q > 0`
  selects SSE. A missing `q` counts as 1. An unparsable or NaN `q` ignores the range.
- The `ValueError` text is exactly `Invalid stream_format: expected 'chunked' or 'sse'`.
- Keep the `agent.py` diff inside `_sse_tool_events` and `_resolve_stream_format`: the live FEAT-949 worktree edits
  other parts of `agent.py`.

---

## Implementation Blueprint

### Steps (in order)
1. `stream.py`: extend the `navigator_session.conf` import. Snapshot the four keys before line 756 and pass the
   snapshot to `_restore_rate_limit_identity`, which restores it. Wrap the resolution so any exception restores
   the keys first. Fix the docstring sentence. Rename the constant at lines 84 and 278.
2. `agent.py`: add the nested `async def _abort_and_reap() -> None` next to `abort()` and replace the four pairs.
   Rewrite the `stream_format is None` branch of `_resolve_stream_format` and the `ValueError` text.
3. Tests: rewrite `test_ws_preauth_does_not_need_session_storage` (spec §2 "Stale test") and add
   `test_ws_rejected_reauth_restores_session_keys`. Extend the `test_resolve_stream_format` parametrization and
   `test_resolve_stream_format_rejects_unknown`.
4. Wiki: edit line 36 of `wiki/server/agenttalk-streaming.md`.
5. Mutation-check: revert the `stream.py` restore and the Accept parsing one at a time, and confirm the new tests fail.

---

## Acceptance Criteria

- [ ] A rejected principal switch leaves the four session keys exactly as before, and the next same-principal
      renewal succeeds.
- [ ] `test_stream_rate_limit.py` passes, including the rewritten preauth test.
- [ ] `Accept: text/event-stream;q=0` selects chunked. An invalid `stream_format` raises the fixed message, without
      the value.
- [ ] One `_abort_and_reap` helper, and no repeated `abort()` + `gather(pump, …)` pair.
- [ ] `_SUPERUSER_ASK_KEYS` is gone, and the preauth docstring states the 401 for an offered but missing or invalid
      `jwt` token.
- [ ] `parrot sdd techwiki check` passes for `wiki/server/agenttalk-streaming.md`.
- [ ] `ruff check` and `black --check` (line length 120) report nothing new on the touched Python files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Agent Instructions

Work in `.parrot/worktrees/feat-FEAT-960-handlers-agent-fixes-4`. Run tests with
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`. Stage only the five files above.

---

## Completion Note

*(Agent fills this in when done)*
