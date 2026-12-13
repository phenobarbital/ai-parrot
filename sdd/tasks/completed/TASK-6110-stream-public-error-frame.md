# TASK-6110: Stream error frame carries a public error (M2)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6107
**Assigned-to**: unassigned

---

## Context

Spec §2 (table of paths, terminal shape), §3 Module 2. Today the `except Exception as e:` branch of
`AgentTalk._handle_stream_response` always sends the fixed `{"error": "Internal streaming error"}`
(SSE frame with `turn_id`, or raw NUL trailer). This task adds the module-level payload builder
`_public_error(exc)` and uses it in that branch, so a `PublicAgentError` (direct or wrapped, minus the
Q5 typed-reply types) reaches the client with `error`, `code`, `details`. It also creates the server
test file that TASK-6111 and TASK-6112 extend.

---

## Scope

**Ladder**: R7 · reuses the stream error branch (`agent.py:3711`), `_sse_frame` (`agent.py:149`), `find_public_error` (TASK-6107) · est. ~32 LOC

- Add `_public_error(exc)` next to `_stream_data_payload`.
- Use it in the stream error branch (both framings); WARNING log without traceback for public errors.
- Create `tests/handlers/test_agenttalk_stream_failures.py` with the M2 tests, the two terminal-shape
  tests and `test_sse_ordinary_model_error_keeps_fallback`.

**NOT in scope**: `_public_error_response` and non-streaming paths (TASK-6111); `client_gone`,
`detach`, suggestions cancel (TASK-6112) — the "When `client_gone` is set the branch writes nothing"
clause of spec M2 is implemented by TASK-6112.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_public_error` + stream error branch |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` | CREATE | M2 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.core.exceptions import HumanInteractionInterrupt   # verified: agent.py:76 — add the next line right below it
from parrot.exceptions import find_public_error                # created by TASK-6107
from datamodel.parsers.json import json_encoder                # verified: agent.py:22 (already imported)
# tests — helpers of the existing SSE test module, imported relatively (pattern: tests/handlers/test_ui_surfaces_source_data.py:14)
from .test_agenttalk_sse_stream import _Bot, _Recorder, _frames, _message, _stream, agent_module
from parrot.exceptions import PublicAgentError                 # created by TASK-6107
from parrot.memory.hydration import SessionDeletedError        # verified: packages/ai-parrot/src/parrot/memory/hydration.py:34
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _sse_frame(event: str, data: Any) -> bytes:                          # line 149
def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:      # line 158 (FEAT-970; new helper goes after it, before `_SSE_PUMP_STOP_TIMEOUT`)
class AgentTalk(SafeUploadMixin, BaseView):                              # line 347
    async def _handle_stream_response(self, bot, query, ...)              # line 3516
        # except Exception as e:                                          # line 3711
        #     self._cancel_suggestions_task(ai_message)
        #     self.logger.error("Error in stream response for agent '%s': %s", agent_name, e, exc_info=True)
        #     try: if sse: await stream_resp.write(_sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id}))   # line 3717
        #          else: error_payload = json_encoder({"error": "Internal streaming error"})                                             # line 3720
        #                await stream_resp.write(f"\n\x00{error_payload}".encode("utf-8"))
        #     except Exception: self.logger.warning("Unable to deliver stream error ...", exc_info=True)

# packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py (helpers to import)
class _Recorder: ...                    # line 31 — fake StreamResponse; .writes, .body, .eof
def _frames(recorder) -> list[tuple[str, dict]]   # line 62 — parses SSE frames
def _message(data=None) -> AIMessage    # line 78
class _Bot: ...                         # line 101 — yields "Hel", "lo\nworld", AIMessage
async def _stream(monkeypatch, bot, *, response_factory=_Recorder, logger=None, **kwargs) -> _Recorder   # line 141
# existing generic-error test that MUST keep passing unchanged: test_sse_error_frame_is_generic (line 375)
```

### Does NOT Exist
- ~~`_public_error`~~ — created here. ~~`_find_public_error`~~ / ~~`_TYPED_REPLY_ERRORS`~~ — never create (precedence lives in `find_public_error`, TASK-6107).
- ~~a `code` or `details` key in any AgentTalk error frame today~~ — only `error` (+ `turn_id` in SSE).
- ~~a `done` frame in raw framing~~ — raw success ends with the NUL envelope then EOF; `done` is SSE-only (`agent.py:3705`).
- ~~a module-level `logger` in agent.py~~ — use `logging.getLogger(__name__)` as `_sse_tool_events` does (line 212).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_sse_frame",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_stream_data_payload",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Import `find_public_error` below `agent.py:76` — *why*: the one chain walk with Q5 precedence.
2. Add `_public_error` after `_stream_data_payload` — *why*: one payload builder shared with TASK-6111.
3. Branch on `_public_error(e)` in the stream error handler — *why*: AC3, AC4, AC6, AC7.
4. Create the test file — *why*: spec §4 M2 rows.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — helper)
```python
# occurrences: 1 (verified: grep -c 'def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# AFTER — insert below the whole `_stream_data_payload` function (starts at agent.py:158, ends before `_SSE_PUMP_STOP_TIMEOUT = 5.0`)
def _public_error(exc: BaseException) -> Optional[dict[str, Any]]:
    """Return ``{"error", "code", "details"}`` for the ``PublicAgentError`` that
    ``parrot.exceptions.find_public_error`` finds in ``exc`` (precedence included); None when there
    is none. ``details`` that ``json_encoder`` cannot serialize become ``{}`` and a warning is logged.
    Never raises."""
    found = find_public_error(exc)
    if found is None:
        return None
    details: Any = found.details
    # FILL IN: trial-encode `details` with json_encoder inside try/except Exception; on failure set details = {}
    #          and logging.getLogger(__name__).warning(...) naming the code (never the details) — bounded by AC7
    return {"error": found.message, "code": found.code, "details": details}
```
**Why**: mirrors `_stream_data_payload`'s trial-encode; the key `error` keeps its name and type (string) — spec §7 Patterns.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — stream error branch)
```python
# occurrences: 1 (verified: grep -c '_sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})' agent.py) — line 3717
# occurrences: 1 (verified: grep -c 'error_payload = json_encoder({"error": "Internal streaming error"})' agent.py) — line 3720
# REPLACE the body of `        except Exception as e:` (agent.py:3711) with:
        except Exception as e:
            self._cancel_suggestions_task(ai_message)
            public = _public_error(e)
            if public is not None:
                self.logger.warning(
                    "Public error in stream for agent '%s': %s (%s)", agent_name, public["code"], type(e).__name__
                )
            else:
                self.logger.error("Error in stream response for agent '%s': %s", agent_name, e, exc_info=True)
            try:
                if sse:
                    frame = {**public, "turn_id": stream_turn_id} if public is not None else {
                        "error": "Internal streaming error", "turn_id": stream_turn_id
                    }
                    await stream_resp.write(_sse_frame("error", frame))
                else:
                    error_payload = json_encoder(public if public is not None else {"error": "Internal streaming error"})
                    await stream_resp.write(f"\n\x00{error_payload}".encode("utf-8"))
            except Exception:
                self.logger.warning("Unable to deliver stream error for agent '%s'", agent_name, exc_info=True)
```
**Why**: the non-public bytes stay identical to today (AC6: `test_sse_error_frame_is_generic` and
`test_original_error_logged_before_failed_delivery` must pass unmodified). FILL IN only if ruff
reformats the frame expression — keep the dict keys and order (`error`, `code`, `details`, `turn_id`).

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` (CREATE)
```python
"""FEAT-973 — AgentTalk stream failure contract (public errors, terminal shapes, disconnects)."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import pytest

from parrot.exceptions import PublicAgentError
from parrot.memory.hydration import SessionDeletedError

from .test_agenttalk_sse_stream import _Bot, _Recorder, _frames, _message, _stream, agent_module

_public_error = agent_module._public_error


class _RaisingBot:
    """Streaming fake: one chunk, then raises ``self.error``."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str]:
        yield "partial"
        raise self.error


def _wrapped(outer: BaseException, inner: BaseException) -> BaseException:
    """Return ``outer`` with ``inner`` as its ``__cause__`` (as `raise outer from inner`)."""
    try:
        raise outer from inner
    except BaseException as exc:  # noqa: BLE001
        return exc


def _public(status: int = 409) -> PublicAgentError:
    return PublicAgentError("Document changed", code="doc_conflict", details={"rev": 3}, status=status)


def test_public_error_unserializable_details():
    err = PublicAgentError("m", code="c", details={"obj": object()})
    assert _public_error(err)["details"] == {}


def test_public_error_skips_typed_reply_errors():
    # FILL IN: SessionDeletedError(...) wrapping _public() → _public_error(...) is None (read SessionDeletedError.__init__) — Q5
    ...


async def test_sse_public_error_frame(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(_public()), sse=True, client_message_id="t1")
    frames = _frames(recorder)
    assert frames[-1] == ("error", {"error": "Document changed", "code": "doc_conflict", "details": {"rev": 3}, "turn_id": "t1"})
    assert "done" not in [event for event, _ in frames]


async def test_raw_public_error_trailer(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(_public()))
    tail = recorder.body.rsplit(b"\n\x00", maxsplit=1)[1]
    assert json.loads(tail) == {"error": "Document changed", "code": "doc_conflict", "details": {"rev": 3}}


async def test_sse_unexpected_error_unchanged(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(ValueError("secret")), sse=True, client_message_id="t1")
    assert _frames(recorder)[-1] == ("error", {"error": "Internal streaming error", "turn_id": "t1"})
    assert b"secret" not in recorder.body


async def test_sse_typed_reply_error_wrapping_public_unchanged(monkeypatch):
    # FILL IN: _RaisingBot(_wrapped(SessionDeletedError(...), _public())) → generic frame; b"Document changed" not in body — AC5/Q5
    ...


async def test_raw_success_terminal_shape(monkeypatch):
    recorder = await _stream(monkeypatch, _Bot(_message()))
    # FILL IN: body ends with b"\n\x00" + JSON envelope (output == "world"), no b"event:" and no "done"; recorder.eof is True — AC20
    ...


async def test_sse_success_terminal_shape(monkeypatch):
    recorder = await _stream(monkeypatch, _Bot(_message()), sse=True)
    events = [event for event, _ in _frames(recorder)]
    assert events.count("done") == 1 and "error" not in events and events[-1] == "done"


async def test_sse_ordinary_model_error_keeps_fallback(monkeypatch):
    # FILL IN: a bot whose ask_stream yields "par", "tial" and then the fallback AIMessage that BaseBot builds for an
    #          ordinary model error (_message() with finish_reason="error", stop_reason="error") → frames end with
    #          "message" then "done"; no "error" frame — spec AC6 note / AC19
    ...
```
**Why**: helpers come from the existing SSE test module so request/handler setup is identical (spec §4 Test Data).
TASK-6111 and TASK-6112 append their tests to this file.

### FILL IN checklist
- [ ] `_public_error` trial-encode + warning — AC7
- [ ] the four test bodies marked FILL IN

---

## Acceptance Criteria

- [ ] AC3, AC4 — public error → SSE `error` frame with message/code/details/turn_id (no `done`); raw NUL trailer with message/code/details.
- [ ] AC5 (stream half) — wrapped public error delivered; typed-reply wrapper keeps the generic frame.
- [ ] AC6 — non-public exceptions: byte-identical frame/trailer of today; their text never reaches the client.
- [ ] AC7 — unserializable details → `{}`; one `error` frame.
- [ ] AC14 — `test_agenttalk_sse_stream.py` passes unmodified.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

---

## Test Specification

See the CREATE block (spec §4 rows for M2 plus `test_raw_success_terminal_shape`, `test_sse_success_terminal_shape`,
`test_sse_ordinary_model_error_keeps_fallback`).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6107 must be `done`.
2. Verify the anchors (grep -c = 1); line numbers may have shifted slightly.
3. Implement; run the Validation Commands; commit only the listed files.
4. Close with `parrot sdd task close TASK-6110 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: _public_error + stream error branch; 10 new tests, 73 SSE tests pass unmodified.

**Deviations from spec**: none
