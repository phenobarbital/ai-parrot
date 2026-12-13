# TASK-6111: Non-streaming public-error responses (M3)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6110
**Assigned-to**: unassigned

---

## Context

Spec §2 (table rows non-streaming / agent method / HITL resume), §3 Module 3, Q4, Q5, Q6, Q7 (all
accepted). A `PublicAgentError` on the three non-streaming paths must answer with its own status and
`{"message", "code", "details"}`. It must be built with `self.json_response(...)`: navigator-api
4.0.1 `BaseHandler.error` raises and maps every status outside 400/401/403/404/406/412/428 to 400
(`navigator/views/base.py:201-245`), so `self.error` can never return 409/422/503.

---

## Scope

**Ladder**: R6 · reuses the `except` chain of `_post_with_agent` (`agent.py:2698-2829`), the catch-alls of `_execute_agent_method` (`agent.py:1132`) and `_handle_hitl_resume_inner` (`agent.py:2144`), navigator `BaseHandler.json_response` (`navigator/views/base.py:144`), `find_public_error` (TASK-6107), `_public_error` (TASK-6110) · est. ~30 LOC

- Add `AgentTalk._public_error_response(exc)`.
- `_post_with_agent`: new LAST `except Exception as exc:` before `finally` (re-raise when None).
- `_execute_agent_method` and `_handle_hitl_resume_inner`: first statement of the existing catch-all.
- No code for `background=true` methods (Q7) — only a test that the acknowledgement is unchanged.
- Append the M3 tests (incl. REST voice pass-through) to the server test file.

**NOT in scope**: sanitizing the existing `str(exc)` 500 bodies (Q4); fixing the pre-existing
410/503→400 of `self.error` (ledger issue:6e91df1ee8a3); `A2UIHandler`, `InfographicTalk`,
`AgentTranscribeOnly` (they override `post`); `agent_voice.py` (not an edit site).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_public_error_response` + 3 branches |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` | MODIFY | M3 tests (file created by TASK-6110) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# agent.py already has (verified): web (aiohttp), SessionDeletedError/HydrationUnavailableError (line 39),
#   CredentialRequired (58), AuthorizationRequired (59), HitlAuditUnavailable (66), HumanInteractionInterrupt (76)
from parrot.exceptions import find_public_error        # added by TASK-6110 below agent.py:76
# _public_error is module-level in agent.py (TASK-6110)
# tests
from .test_agenttalk_sse_stream import _post_handler, agent_module, AgentTalk     # helpers: test_agenttalk_sse_stream.py:185, :26
from ..test_agenttalk_resume_unit import _FakeAgentTalk, _make_suspended, _mock_interaction   # tests/test_agenttalk_resume_unit.py:53, :22, :34
from parrot.exceptions import PublicAgentError
from parrot.memory.hydration import SessionDeletedError
```

### Existing Signatures to Use
```python
# navigator-api 4.0.1 — navigator/views/base.py (installed; AgentTalk inherits it via BaseView)
def json_response(self, response=None, reason=None, headers=None, status=200, state=None, cls=None):  # line 144
    # → JSONResponse(response, status=status, ...) → web.json_response(dumps=json_encoder): ANY status kept
def error(self, response=None, exception=None, status=400, ...):   # line 201 — RAISES; 409/410/422/503 → HTTPBadRequest (400). NEVER use here.

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):                                    # line 347
    async def _execute_agent_method(self, bot, method_name, data, attachments, use_background) -> web.Response:  # line 1065
        # if use_background: self._background_ready.set_result(self.json_response({"message": "Request is being processed in the background."}))  # line 1118
        # response = await method(**final_kwargs)
        # except Exception as exc:  # pylint: disable=broad-except            # line 1132  ← first statement goes here
        #     self.logger.error(f"Error calling method {method_name}: {exc}", exc_info=True)
        #     return self.json_response({"error": f"Error calling method {method_name}: {exc}"}, status=500)   # line 1138
    async def _handle_hitl_resume_inner(...)                                   # line 1910
        # except HumanInteractionInterrupt: raise                              # line 2134
        # except HitlAuditUnavailable: ... return web.json_response({...}, status=503)   # line 2138
        # except Exception as exc:                                             # line 2144  ← first statement goes here
        #     self.logger.exception("AgentTalk resume: agent.resume failed ...")
        #     return web.json_response({"status": "error", "message": f"resume failed: {exc}"}, status=500)   # line 2151
    async def _post_with_agent(...)                                            # line 2416
        # try:                                                                 # line 2571 (covers hitl resume, method, attachments, stream, followup, ask)
        # except SessionDeletedError:                                          # line 2698
        # except HydrationUnavailableError as exc:                             # line 2700
        # except (AuthorizationRequired, CredentialRequired) as exc:           # line 2703
        # except HumanInteractionInterrupt as exc:                             # line 2720 ... return web.json_response(paused.model_dump(), status=200)
        # finally:                                                             # line 2829
        #     # Restore agent's original tool_manager                          # line 2830
    def _finish_background_request(self, task):                                # line 2320 — later response with status >= 400 only logged (2338-2339)

# tests/handlers/test_agenttalk_sse_stream.py
def _post_handler(monkeypatch, payload, accept="") -> tuple[handler, bot]      # line 185 — NOTE: it sets
#   handler.error = lambda message, status: ... (line 213). Remove it in M3 tests (`del handler.error`) so AC8
#   is checked against navigator's REAL response building; never patch json_response either.
# tests/test_agenttalk_resume_unit.py — _FakeAgentTalk (line 53) exposes _handle_hitl_resume(_inner) only;
#   bind `_public_error_response = AgentTalk._public_error_response`, `json_response = AgentTalk.json_response`
#   and a `logger` on a subclass for the HITL tests. Fixture pattern: test_alive_records_then_resumes (line 224).
# tests/handlers/test_agent_uploads.py — background pattern: _scoped_handler (line 288),
#   test_background_method_owns_scope_until_execution_finishes (line 443).
# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py — AgentVoiceTalk._augment_with_audio (line 581):
#   returns `response` unchanged when content_type != application/json or status != 200 (line 596)
```

### Does NOT Exist
- ~~`_public_error_response`~~ — created here.
- ~~a generic `except Exception` in `_post_with_agent`'s chain~~ — added here, LAST, and it re-raises non-public errors with a bare `raise`.
- ~~a channel delivering a `background=true` method's later error~~ — only the acknowledgement reaches the client (Q7).
- ~~a `post` method containing this try/except~~ — it is `_post_with_agent` (`post` → `_run_agent_request` → `_run_locked` → `_post_with_agent`, line 2392).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._execute_agent_method",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._finish_background_request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._augment_with_audio"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `_public_error_response` to `AgentTalk` (next to `_execute_agent_method`) — *why*: one builder for three paths.
2. Insert the first statement in the two catch-alls — *why*: they return before `_post_with_agent` sees the error.
3. Add the last `except` in `_post_with_agent` — *why*: `bot.ask` / `bot.followup` / attachments.
4. Append the tests — *why*: AC5, AC8, AC18.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — new method)
```python
# occurrences: 1 (verified: grep -c '    async def _execute_agent_method(' agent.py) — line 1065
# BEFORE — insert above `    async def _execute_agent_method(`
    def _public_error_response(self, exc: BaseException) -> Optional[web.Response]:
        """Return ``self.json_response({"message", "code", "details"}, status=<found>.status)`` for the
        public error ``_public_error`` finds in ``exc`` (same precedence and ``details`` fallback), and
        log one WARNING without a traceback; None when there is none. Never raises. Never uses
        ``self.error`` (navigator maps 409/422/503 to a raised 400)."""
        payload = _public_error(exc)
        if payload is None:
            return None
        found = find_public_error(exc)
        self.logger.warning("AgentTalk: public error %s (%s)", payload["code"], type(exc).__name__)
        return self.json_response(
            {"message": payload["error"], "code": payload["code"], "details": payload["details"]},
            status=found.status,
        )
```
**Why**: `found` is never None when `payload` is not None (same walk). FILL IN: wrap the body in
`try/except Exception` returning None, so "never raises" holds even if `json_response` fails.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — agent-method catch-all)
```python
# occurrences: 1 (verified: grep -c '        except Exception as exc:  # pylint: disable=broad-except' agent.py) — line 1132
# INSIDE — first statement of that branch:
            public = self._public_error_response(exc)
            if public is not None:
                return public
```

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — HITL resume catch-all)
```python
# FILL IN: disambiguate — `        except Exception as exc:` occurs many times in agent.py. Anchor on the unique
#   line `{"status": "error", "message": f"resume failed: {exc}"},` (grep -c → 1, line 2151); its branch header is
#   the `        except Exception as exc:` at line 2144, right after the `except HitlAuditUnavailable:` branch.
# INSIDE — first statement of that branch (before self.logger.exception):
            public = self._public_error_response(exc)
            if public is not None:
                return public
```
**Why**: `HumanInteractionInterrupt` (re-raise) and `HitlAuditUnavailable` (503) branches above it stay untouched (AC18).

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — `_post_with_agent`)
```python
# occurrences: 1 (verified: grep -c "            # Restore agent's original tool_manager" agent.py) — line 2830 (first line inside `finally:` at 2829)
# BEFORE — insert immediately above that `        finally:` (i.e. after the whole `except HumanInteractionInterrupt as exc:` branch)
        except Exception as exc:
            public = self._public_error_response(exc)
            if public is None:
                raise
            return public
```
**Why**: placed last so `SessionDeletedError`, `HydrationUnavailableError`, auth and HITL-suspend
branches keep precedence (Q5); bare `raise` keeps unexpected exceptions exactly as today — no log, no wrap.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` (MODIFY — append)
```python
# add imports at the top:
#   from .test_agenttalk_sse_stream import _post_handler
#   from ..test_agenttalk_resume_unit import _FakeAgentTalk, _make_suspended, _mock_interaction


def _nonstream_handler(monkeypatch, error: BaseException):
    handler, bot = _post_handler(monkeypatch, {"query": "hello"})
    del handler.error                     # use navigator's real BaseHandler — AC8
    bot.ask.side_effect = error
    return handler, bot


async def test_nonstream_public_error(monkeypatch):
    handler, _ = _nonstream_handler(monkeypatch, _public(409))
    response = await handler.post()
    assert response.status == 409
    assert json.loads(response.body) == {"message": "Document changed", "code": "doc_conflict", "details": {"rev": 3}}


@pytest.mark.parametrize("status", [422, 503])
async def test_nonstream_public_error_statuses(monkeypatch, status):
    handler, _ = _nonstream_handler(monkeypatch, _public(status))
    assert (await handler.post()).status == status


async def test_nonstream_public_error_wrapped(monkeypatch):
    handler, _ = _nonstream_handler(monkeypatch, _wrapped(RuntimeError("x"), _public(409)))
    assert (await handler.post()).status == 409


async def test_nonstream_unexpected_error_propagates(monkeypatch):
    err = ValueError("secret")
    handler, _ = _nonstream_handler(monkeypatch, err)
    # FILL IN: pytest.raises(ValueError) and `excinfo.value is err` — whatever post() does with an unexpected
    #          exception today (check _run_agent_request) must be unchanged — AC8
    ...


async def test_nonstream_typed_reply_error_wins(monkeypatch):
    # FILL IN: bot.ask raises SessionDeletedError wrapping _public(); outcome == today's SessionDeletedError branch
    #          (navigator raises HTTPBadRequest with the "deleted" message); b"Document changed" absent — Q5
    ...


async def test_method_public_error(monkeypatch):
    # FILL IN: drive _execute_agent_method with a bot whose method raises _public(409), use_background=False → 409 + body — AC18
    ...


async def test_method_private_error_unchanged(monkeypatch):
    # FILL IN: method raises ValueError("x") → 500 {"error": "Error calling method <name>: x"} — AC18/Q4
    ...


async def test_method_background_public_error_keeps_ack(monkeypatch):
    # FILL IN: follow tests/handlers/test_agent_uploads.py::test_background_method_owns_scope_until_execution_finishes —
    #          background=True, the method raises _public(409) → client response 200 with
    #          {"message": "Request is being processed in the background."}; the 409 is only logged — Q7
    ...


async def test_hitl_resume_public_error():
    # FILL IN: subclass _FakeAgentTalk binding _public_error_response / json_response / logger; reuse the
    #          test_alive_records_then_resumes setup with the session's resume=AsyncMock(side_effect=_public(409)) → 409 + body — AC18
    ...


async def test_hitl_resume_typed_branches_unchanged():
    # FILL IN: resume raising HitlAuditUnavailable → 503 as today; raising HumanInteractionInterrupt → re-raised — AC18
    ...


async def test_hitl_resume_private_error_unchanged():
    # FILL IN: resume raising ValueError("x") → 500 {"status": "error", "message": "resume failed: x"} — Q4
    ...


async def test_voice_rest_public_error_passthrough():
    agent_voice = pytest.importorskip("parrot.handlers.agent_voice")
    # FILL IN: build the 409 response with AgentTalk._public_error_response on a minimal handler; assert
    #          AgentVoiceTalk._augment_with_audio(<handler>, response) returns the SAME object — Q6
    ...
```
**Why**: real navigator response objects (no patch of `error`/`json_response`) are what make AC8 meaningful.

### FILL IN checklist
- [ ] `_public_error_response` never-raises guard
- [ ] HITL anchor disambiguation (use the `resume failed` line)
- [ ] the test bodies marked FILL IN

---

## Acceptance Criteria

- [ ] AC5 (non-stream half) — wrapped public errors delivered; typed-reply wrappers keep their reply.
- [ ] AC8 — exact status (409, 422, 503) and body on a real navigator-built response; other exceptions propagate unchanged.
- [ ] AC18 — foreground method / HITL resume public errors answer with status + body; other catch-all errors keep today's 500; HITL earlier branches unchanged; background keeps the ack; REST voice passes the response through.
- [ ] `test_agenttalk_sse_stream.py` and `test_agenttalk_resume_unit.py` pass unmodified.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

Also run the HITL resume regression suite (outside the spec's Validation Contract; it must pass unmodified): packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py

---

## Test Specification

See the appended block (spec §4 M3 rows).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6110 must be `done`.
2. Verify the anchors before editing; line numbers shift after TASK-6110's insertions.
3. Implement; run the Validation Commands; commit only the listed files.
4. Close with `parrot sdd task close TASK-6111 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: _public_error_response + 3 guarded branches; 23 tests in stream_failures file; sse_stream and resume_unit suites pass unmodified.

**Deviations from spec**: none
