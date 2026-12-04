---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [agenttalk, streaming, sse, errors]
e2e:
  policy: none
  reason: One exception class, two except branches and one write guard in the AgentTalk handler; covered by deterministic handler tests with a stubbed bot and a response whose writes fail. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/server/agenttalk-streaming.md]
  api_modules: [parrot.exceptions]
---

# Feature Specification: AgentTalk stream failure contract — typed errors and turns that outlive the client

**Feature ID**: FEAT-973
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: draft
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

Two things go wrong for a product that runs its turns through AgentTalk streaming.

**A failure tells the client nothing.** Once the stream is open, any exception ends it with the fixed
frame `{"error": "Internal streaming error"}`. That is right for an unexpected exception, whose text
must not leak. It is wrong for a failure the agent itself decided to report: a turn that timed out, a
document that changed under the turn, a quota that ran out. The client cannot tell them apart, so it
cannot show the right message or offer the right next step.

**A client that leaves kills the turn.** When the browser tab closes, the next write to the response
raises. The handler treats that as a stream error and stops reading the agent's stream. The turn is
abandoned where it was: the agent does not finish, does not save its result and does not record the
turn in memory. A product whose turn is one unit of work that must commit once (a design turn in
navigator-report-builder) loses that work.

### Goals

- **G1** — An agent can raise an error that is meant for the client, with a code, a message and
  optional details, and AgentTalk delivers exactly those to the client.
- **G2** — This works in both stream framings and in the non-streaming response.
- **G3** — Any other exception is reported exactly as today.
- **G4** — An agent can opt in to finishing its turn when the client disconnects mid-stream.
- **G5** — An agent that does not opt in behaves exactly as today.

### Non-Goals (explicitly out of scope)

- Changing what unexpected exceptions send. Their text and traceback stay in the log only.
- Errors raised inside a tool. The tool layer handles them and normally returns them to the model;
  whether a tool can abort a turn is not changed here.
- Resuming a stream after a reconnect, or letting a client fetch the result of a turn it left.
- Finishing a turn when the web server itself cancels the handler. aiohttp does not cancel handlers on
  disconnect unless the application turns `handler_cancellation` on; with it on, the turn is cancelled
  as today.
- A time limit on a turn that continues without a client. The agent's own limits apply.
- Deferred: a public error on the WebSocket and voice handlers — build when one of them needs it.
- Deferred: a registry of error codes — build when two products need to share codes.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c3691f26033990ef7e5e89a076ba195946c795409dd1d2bc24a8c402761b9680 evaluation_digest=sha256:98dd1a986c973819eddfc76722818d704a7500060fb89c7c8107a064a4bd8fe6 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**A public error.** `parrot.exceptions.PublicAgentError` is an exception whose content is safe to show:

| Attribute | Meaning |
|---|---|
| `message` | text for the client |
| `code` | machine-readable code, `^[a-z][a-z0-9_]{0,63}$` |
| `details` | JSON object with extra public fields, default `{}` |
| `status` | HTTP status for the non-streaming response, default `422`, must be 400–599 |

AgentTalk looks for one in the exception it caught and in that exception's `__cause__` /
`__context__` chain (at most 8 links), so a wrapped public error is still found. The same search runs
on all three paths below.

| Path | Unexpected exception | `PublicAgentError` |
|---|---|---|
| SSE `error` frame | `{"error": "Internal streaming error", "turn_id": …}` (unchanged) | `{"error": <message>, "code": <code>, "details": {…}, "turn_id": …}` |
| raw framing trailer | `\n\x00{"error": "Internal streaming error"}` (unchanged) | `\n\x00{"error": <message>, "code": <code>, "details": {…}}` |
| non-streaming | propagates as today | JSON `{"message": <message>, "code": <code>, "details": {…}}` with `status` |

`details` that cannot be serialized to JSON are replaced by `{}` and the fact is logged. A stream
still ends with exactly one of `done` or `error`.

**A turn that outlives the client.** `AbstractBot` gains a class attribute
`finish_turn_on_disconnect: bool = False`. When it is true and a write to the response fails with a
connection error while the agent's stream is being read, the handler:

1. stops writing for the rest of the request (no chunk, `message`, `suggestions`, `done` or `error` frame);
2. stops feeding the avatar speaker;
3. keeps reading `ask_stream` until it ends, so the agent finishes and records the turn;
4. logs one line at INFO with the agent name and turn id.

A failure of the agent after the client left is logged as today and nothing is written.

### Component Diagram

```
bot.ask_stream ── raises PublicAgentError(code, message, details) ──┐
                                                                    ▼
AgentTalk._handle_stream_response  ── _public_error(exc) ── found ─► error frame with code/details
                                                         └─ none ──► "Internal streaming error"

client disconnects ─► write raises ─► bot.finish_turn_on_disconnect?
                                        ├─ no  ─► as today (stream loop ends, turn abandoned)
                                        └─ yes ─► stop writing, keep reading ask_stream to the end
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.exceptions` (`.py` and `.pyi`) | extended | one class |
| `AgentTalk._handle_stream_response` | modified | error branch and the chunk write |
| `AgentTalk.post` (non-streaming ask) | modified | one final `except Exception` branch after the existing ones; re-raises when no public error is found |
| `AbstractBot` | modified | one class attribute |
| `_sse_tool_events` | unchanged | its writer already ends quietly when a write fails |
| `BaseBot.ask_stream` | unchanged | it re-raises the original exception after emitting `InvokeFailedEvent` |

### Data Models

No Pydantic model. The error frame payload is the dict of the table above.

### New Public Interfaces

```python
# parrot.exceptions
class PublicAgentError(ParrotError):
    code: str
    details: dict[str, Any]
    status: int
    def __init__(self, message: str, *, code: str, details: Optional[Mapping[str, Any]] = None, status: int = 422) -> None: ...

# parrot.bots.abstract.AbstractBot
finish_turn_on_disconnect: bool = False
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Public error class | R7 | `ParrotError` — verified: `packages/ai-parrot/src/parrot/exceptions.py:12`; stub — verified: `packages/ai-parrot/src/parrot/exceptions.pyi:5`. No exception carries a client-safe code: Does NOT Exist `PublicAgentError` (query: `grep -rn "PublicAgentError\|class .*Error.*code" packages/ai-parrot/src/parrot/exceptions.py`) | G1, AC1, AC2 | 1 class, 1 stub entry | ~30 |
| M2: Stream error frame | R7 | the stream error branch — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3615`; `_sse_frame` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:147`. Nothing maps an exception to a public payload: Does NOT Exist `_public_error` (query: `grep -n "_public_error" packages/ai-parrot-server/src/parrot/handlers/agent.py`) | G1–G3, AC3–AC7 | 2 helpers, 1 branch | ~40 |
| M3: Non-streaming response | R6 | the `except` chain after `bot.ask` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:2614`; `_find_public_error` and `_public_error` of M2 | G2, AC5, AC8 | 1 `except` branch | ~12 |
| M4: Finish turn on disconnect | R7 | the chunk write — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3521`; `AbstractBot` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:281`. No opt-in exists: Does NOT Exist `finish_turn_on_disconnect` (query: `grep -rn "finish_turn_on_disconnect" packages/*/src`) | G4, G5, AC9–AC13 | 1 attribute, 1 guarded write, 1 flag that gates later frames | ~40 |
| M5: Documentation | R6 | `wiki/server/agenttalk-streaming.md` exists | §10 | two sections | ~0 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 3 · deferred 2 · est. new LOC ~122

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Public error class | yes | Attributes, defaults and validation fixed in §2 and the skeleton | — |
| M2: Stream error frame | no | — | What reaches the client from an exception is a disclosure boundary; the chain walk and the fallback need judgment |
| M3: Non-streaming response | yes | Payload, status, branch position and the re-raise fixed in §2 and Module 3; the chain walk is M2's helper | — |
| M4: Finish turn on disconnect | no | — | Concurrency in a shared handler: which exceptions mean "client gone", and every later write that must be skipped |
| M5: Documentation | yes | Page and required content fixed in §10 | — |

### Module 1: Public error class
- **Path**: `packages/ai-parrot/src/parrot/exceptions.py`, `packages/ai-parrot/src/parrot/exceptions.pyi`
- **Responsibility**: declare `PublicAgentError`.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/exceptions.py  (modifies; new class)
  class PublicAgentError(ParrotError):
      """An error an agent reports to its client on purpose (FEAT-973).

      Everything on it is shown to the caller: never put internal text, paths or secrets in it.

      Args:
          message: Text for the client.
          code: Machine-readable code, ``^[a-z][a-z0-9_]{0,63}$``.
          details: Extra public fields (JSON object). Copied into a plain dict.
          status: HTTP status of the non-streaming response (400–599).

      Raises:
          ValueError: ``code`` does not match the pattern, or ``status`` is out of range.
      """
      def __init__(
          self, message: str, *, code: str, details: Optional[Mapping[str, Any]] = None, status: int = 422
      ) -> None: ...
  ```
  `ParrotError.__init__` assigns `self.args = kwargs`; the subclass must leave `str(exc)` equal to the message.

### Module 2: Stream error frame
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: send the public payload when the caught exception is, or was caused by, a `PublicAgentError`.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies; new module-level functions next to _sse_frame)
  def _find_public_error(exc: BaseException) -> Optional[PublicAgentError]:
      """Return the first ``PublicAgentError`` in ``exc`` or its cause/context chain (at most 8 links,
      cycle-safe); None when there is none. Never raises."""

  def _public_error(exc: BaseException) -> Optional[dict[str, Any]]:
      """Return ``{"error", "code", "details"}`` for the ``PublicAgentError`` that ``_find_public_error``
      finds in ``exc``; None when there is none. ``details`` that ``json_encoder`` cannot serialize
      become ``{}`` and a warning is logged. Never raises."""
  ```
  `_find_public_error` is the one chain walk; the stream branch and the non-streaming branch (M3) both
  go through it.
  In the `except Exception as e:` branch of `_handle_stream_response`: when `_public_error(e)` returns a
  payload, the SSE frame is that payload plus `turn_id`, and the raw trailer is that payload; the log
  line is WARNING without a traceback. Otherwise the branch is unchanged.

### Module 3: Non-streaming response
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: in `post`, one `except Exception as exc:` placed **last** in the `except` chain
  after `bot.ask` (after the `HumanInteractionInterrupt` branch, before `finally`), so every existing
  branch keeps its precedence. It calls `_find_public_error(exc)`: when that returns `None` it
  re-raises with a bare `raise` (an unexpected exception propagates exactly as today); otherwise it
  logs one WARNING without a traceback and returns `self.error(response={"message": <payload["error"]>,
  "code": <payload["code"]>, "details": <payload["details"]>}, status=<found>.status)`, where the
  payload comes from `_public_error`. A wrapped `PublicAgentError` is therefore delivered here as it
  is in the stream (Q1).
- **Depends on**: M1, M2 (the two helpers).

### Module 4: Finish turn on disconnect
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: the opt-in attribute and the handler behaviour of §2.
- **Depends on**: nothing in this spec (same function as M2; run after it).
- **Interface Skeleton**: no new function.
  - `AbstractBot`: `finish_turn_on_disconnect: bool = False`, with a docstring line.
  - `_handle_stream_response`: a local flag `client_gone`. A write of a chunk (and its `drain`) that
    raises `ConnectionError` (which includes `ConnectionResetError` and aiohttp's
    `ClientConnectionResetError`) sets it when `getattr(bot, "finish_turn_on_disconnect", False)` is
    true and the loop continues; otherwise the exception propagates as today. While the flag is set:
    no write, no drain, no avatar feed, and every frame after the loop is skipped. The final
    `write_eof` stays inside its existing `try`.

### Module 5: Documentation
- **Path**: `wiki/server/agenttalk-streaming.md`
- **Responsibility**: §10.
- **Depends on**: M1–M4.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_public_agent_error_attributes` | M1 | message, code, details (copied), default status 422; `str(exc)` is the message |
| `test_public_agent_error_rejects_bad_code_and_status` | M1 | `Bad Code`, an empty code, status 200 and 600 raise `ValueError` |
| `test_public_error_finds_wrapped` | M2 | a `RuntimeError` raised `from` a `PublicAgentError` yields the payload; a cycle in the chain ends |
| `test_public_error_none_for_other` | M2 | `ValueError("secret")` yields `None` |
| `test_public_error_unserializable_details` | M2 | details holding an object become `{}` |
| `test_sse_public_error_frame` | M2 | a bot whose stream raises `PublicAgentError` after one chunk → last frame is `error` with message, code, details and turn id; no `done` |
| `test_raw_public_error_trailer` | M2 | raw framing ends with the NUL trailer carrying message, code, details |
| `test_sse_unexpected_error_unchanged` | M2 | `ValueError("secret")` → the exact frame of today; `secret` is nowhere in the body |
| `test_nonstream_public_error` | M3 | `bot.ask` raising `PublicAgentError(status=409)` → 409 with message, code, details |
| `test_nonstream_public_error_wrapped` | M3 | `bot.ask` raising a `RuntimeError` `from` a `PublicAgentError(status=409)` → the same 409 response |
| `test_nonstream_unexpected_error_propagates` | M3 | `bot.ask` raising `ValueError("secret")` → the same exception leaves `post`; no response body is built from it |
| `test_disconnect_default_abandons_turn` | M4 | writes fail after the first chunk, bot not opted in → the bot's stream is not read to the end (today's behaviour) |
| `test_disconnect_opt_in_finishes_turn` | M4 | same with `finish_turn_on_disconnect = True` → the stream is read to the end and the bot's completion marker is set |
| `test_disconnect_opt_in_writes_nothing_more` | M4 | after the failed write no further `write` is attempted (no `message`, `done`, `error`) |
| `test_disconnect_opt_in_agent_failure_is_logged` | M4 | the bot raises after the client left → logged, no write, handler returns |
| `test_disconnect_non_connection_error_propagates` | M4 | a write raising `RuntimeError` is not treated as a disconnect even when opted in |

### Integration Tests

None.

### Validation Contract

tests:
- packages/ai-parrot/tests/test_exceptions.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py
markers: none

### Test Data / Fixtures

- M1 tests extend `packages/ai-parrot/tests/test_exceptions.py`.
- M2–M4 tests live in a new `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py`
  and reuse the stub-bot and request fixtures of `test_agenttalk_sse_stream.py`.
- The disconnect tests use a response double whose `write` raises `ConnectionResetError` from the
  second call on, and a stub bot whose stream sets a flag after its last item.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `PublicAgentError` exists in `parrot.exceptions` with `message`, `code`, `details` and `status`.
- [ ] **AC2** — A code that is not a lowercase identifier, or a status outside 400–599, is rejected at construction.
- [ ] **AC3** — An SSE stream whose agent raises a `PublicAgentError` ends with an `error` frame that
      carries its message, code, details and the turn id.
- [ ] **AC4** — The raw framing ends with the NUL trailer carrying message, code and details.
- [ ] **AC5** — A `PublicAgentError` wrapped by another exception is still delivered, in both stream
      framings and in the non-streaming response.
- [ ] **AC6** — Any other exception produces byte-for-byte the frame of today, and its text never
      reaches the client.
- [ ] **AC7** — Details that cannot be serialized are sent as `{}`; the stream still ends with one `error` frame.
- [ ] **AC8** — The non-streaming response to a `PublicAgentError` has its status and a body with
      message, code and details; any other exception on that path propagates as today.
- [ ] **AC9** — `AbstractBot.finish_turn_on_disconnect` exists and is `False` by default.
- [ ] **AC10** — With the default, a client disconnect has the effect it has today.
- [ ] **AC11** — With the attribute true, after a client disconnect the agent's stream is consumed to
      its end.
- [ ] **AC12** — After the disconnect nothing more is written to the response and the avatar speaker
      receives nothing more.
- [ ] **AC13** — Only connection errors on a write count as a disconnect.
- [ ] **AC14** — The existing stream tests pass unmodified.
- [ ] **AC15** — The tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] **AC16** — `wiki/server/agenttalk-streaming.md` documents both behaviours (`parrot sdd techwiki check`).
- [ ] **AC17** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `bb3f8b84e4` (`dev`, 2026-12-04). `handlers/agent.py` is also modified by FEAT-969
> and FEAT-970; `/sdd-task` MUST re-run every anchor.

### Verified Imports

```python
from parrot.exceptions import ParrotError          # verified: packages/ai-parrot/src/parrot/exceptions.py:12
from .connection_events import KEEPALIVE_SECONDS   # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:84
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/exceptions.py
class ParrotError(Exception):                                  # line 12
    def __init__(self, message: Any, *args, **kwargs) -> None:
        # self.message = str(getattr(message, 'message', message)); self.stacktrace = kwargs.get('stacktrace')
        # self.args = kwargs
    # __str__ = __repr__ = the message
class ToolError(ParrotError):                                  # line 57
class InvokeError(ParrotError):                                # line 61   (keyword-only `original`)

# packages/ai-parrot/src/parrot/exceptions.pyi — type stub listing every public exception class     # line 5

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):   # line 281

# packages/ai-parrot/src/parrot/bots/base.py — ask_stream
#   except Exception as e:  … emits InvokeFailedEvent …  raise          # the original exception is re-raised

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _sse_frame(event: str, data: Any) -> bytes:                # line 147
async def _sse_tool_events(stream_resp, turn_id, *, transport=None)   # line 160
#   its writer logs a failed write and ends; "it never raises into the stream loop"
class AgentTalk:
    async def post(self):                                      # line 2142
        # response: AIMessage = await bot.ask(                 # line 2598
        # except SessionDeletedError:                          # line 2614
        #     return self.error(response={"message": "This conversation was deleted"}, status=410)
    async def _handle_stream_response(self, bot, query, …)     # line 3432
        # async for chunk in bot.ask_stream(                   # line 3502
        #     await stream_resp.write(_sse_frame("chunk", {"text": chunk}))      # line 3521
        #     await stream_resp.write(chunk.encode("utf-8"))   # raw framing
        #     await stream_resp.drain()
        #     if avatar_speaker is not None: avatar_speaker.feed(chunk)
        # except asyncio.CancelledError:                       # line 3612  ("Stream cancelled by client")
        # except Exception as e:                               # line 3615
        #     _sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})   # line 3621
        #     error_payload = json_encoder({"error": "Internal streaming error"})                     # raw framing
        # finally: … await stream_resp.write_eof()
```

aiohttp `3.14.5` is installed; nothing under `packages/*/src` sets `handler_cancellation`, so handlers
are not cancelled when the client disconnects and the failure surfaces at the next write.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_public_error` | stream error branch | call before building the frame | `handlers/agent.py:3615` |
| `_find_public_error` | non-streaming `except` chain | new last branch, before `finally` | `handlers/agent.py:2614` (chain start) |
| `client_gone` flag | chunk write and the frames after the loop | guarded writes | `handlers/agent.py:3521` |

### Does NOT Exist (Anti-Hallucination)

- ~~`PublicAgentError`~~, ~~`_find_public_error`~~, ~~`_public_error`~~, ~~`finish_turn_on_disconnect`~~ — added by this feature.
- ~~a `code` or `details` key in any AgentTalk error frame~~ — the only keys today are `error` and `turn_id`.
- ~~a generic `except Exception` around `bot.ask` in `post`~~ — only specific exception branches exist;
  an unexpected exception propagates to the framework. M3 adds one as the last branch; it re-raises
  everything that carries no `PublicAgentError`.
- ~~detection of a client disconnect in `_handle_stream_response`~~ — there is none; a failed write
  falls into the generic error branch.
- ~~`request.transport.is_closing()` checks in the stream loop~~ — not used there.

### Edit Sites (Blueprint Anchors)

Verified against: `bb3f8b84e4`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/exceptions.py` | MODIFY | `class InvokeError(ParrotError):` | `exceptions.py:61` | 1 |
| `packages/ai-parrot/src/parrot/exceptions.pyi` | MODIFY | `class ToolError(ParrotError): ...` | (unverified — check before use) | — |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):` | `abstract.py:281` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `def _sse_frame(event: str, data: Any) -> bytes:` | `agent.py:147` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                        _sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})` | `agent.py:3621` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                            await stream_resp.write(_sse_frame("chunk", {"text": chunk}))` | `agent.py:3521` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `            # Restore agent's original tool_manager` (first line inside the `finally:` of `post`; the new `except Exception` goes immediately before that `finally:`) | `agent.py:2806` at `8d229e5bca` | 1 |
| `packages/ai-parrot/tests/test_exceptions.py` | MODIFY | (unverified — check before use) | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` | CREATE | — | — | — |
| `wiki/server/agenttalk-streaming.md` | MODIFY | `| \`error\` | \`{"error": "Internal streaming error", "turn_id": "..."}\` | last frame of a failed stream; no \`done\` follows |` | `agenttalk-streaming.md:135` | (unverified — check before use) |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Exceptions are pure-Python classes in `parrot/exceptions.py` with a matching entry in the `.pyi` stub.
- Module-level pure helpers next to `_sse_frame`; the stream handler stays one function.
- Optional envelope keys are added, never renamed: `error` keeps its name and type (string).
- A failure while reporting a failure is logged and swallowed, as the branch already does.

### Known Risks / Gotchas

- **Disclosure.** `PublicAgentError` is the one path by which exception content reaches a client. The
  class docstring and the docs say so; the handler never copies anything from a non-public exception.
- **Wrapped errors.** Walking `__context__` means a public error raised while handling another
  exception is delivered. That is intended: the agent raised it on purpose. The non-streaming path
  walks the same chain, so both paths answer the same failure the same way.
- **The last `except` in `post`.** Its `try` also covers the HITL resume, agent-method and attachment
  paths, so a `PublicAgentError` raised there gets the same JSON response. Everything else must leave
  through a bare `raise`; the branch must not log, wrap or convert it.
- **A turn nobody is watching.** With the opt-in, a turn keeps consuming model tokens and tool calls
  after the client left. That is the point; an agent that opts in should have its own turn deadline.
- **Detection is at the next write.** A disconnect is only noticed when a chunk is written. A turn
  that produces no chunk for a long time notices late; the tool-event writer's keep-alive fails
  quietly and does not signal the loop.
- **`handler_cancellation`.** A host that enables it gets today's behaviour (the handler is
  cancelled); the opt-in has no effect there.
- **Clients that read `error` as a fixed string.** The value is now the agent's message for public
  errors. Clients that only display it keep working.
- **Shared file.** FEAT-969 and FEAT-970 edit the same handler; rebase before M2.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agenttalk-stream-failure-contract
entries:
  - id: only-public-errors-reach-the-client
    statement: AgentTalk sends a client the content of an exception only when it is a PublicAgentError, in the stream error frame and in the non-streaming response; every other exception keeps the fixed generic message.
    relation: requires
    about: [server, bots]
    targets: ["file:packages/ai-parrot/src/parrot/exceptions.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py"]
    contradicts: []
    supersedes: []
    rationale: A product needs to tell a timeout from a conflict from a quota, and exception text in general must not leak; an explicit class makes disclosure a decision of the code that raises.
    rejected_alternatives: ["report agent failures inside the data of a successful message", "send the text of every exception", "map exception class names to codes in the handler"]
  - id: turn-may-outlive-client-by-opt-in
    statement: An agent that sets finish_turn_on_disconnect has its streamed turn consumed to the end after the client disconnects, with nothing more written to the response; the default abandons the turn as before.
    relation: requires
    about: [server, bots]
    targets: ["file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot/src/parrot/bots/abstract.py"]
    contradicts: []
    supersedes: []
    rationale: A turn that commits one unit of work must not lose it because a browser tab closed; most chat agents should stop spending when nobody is listening, so it is opt-in.
    rejected_alternatives: ["always finish the turn", "run every turn in a detached background task", "a per-request flag set by the client"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec.
- **Module dependency graph**: M2 → M1; M3 → M1, M2; M4 after M2 (same function); M5 → M1–M4.
- **Shared files**: `handlers/agent.py` by M2, M3 and M4, in that order.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none must merge first. FEAT-969 and FEAT-970 modify
  `handlers/agent.py`; rebase on the current `dev` before M2.

---

## Consequences

<!-- decision-audit: input_digest=sha256:c3691f26033990ef7e5e89a076ba195946c795409dd1d2bc24a8c402761b9680 evaluation_digest=sha256:98dd1a986c973819eddfc76722818d704a7500060fb89c7c8107a064a4bd8fe6 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agenttalk, errors, sse, streaming
- Targets resolved: 3/3
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "agenttalk",
      "errors",
      "sse",
      "streaming"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:98dd1a986c973819eddfc76722818d704a7500060fb89c7c8107a064a4bd8fe6",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c3691f26033990ef7e5e89a076ba195946c795409dd1d2bc24a8c402761b9680",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:5f5490c0a30b7a61f6abf65e335cc0b001bddb22e56cd44d111afa602ae015c0",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** — Should the non-streaming path also find a wrapped `PublicAgentError` (chain walk), as
  the stream does? — *Owner: Jesus Lara*
  **Resolved 2026-12-04: yes.** The non-streaming path uses the same chain walk
  (`_find_public_error`), through one final `except Exception` in `post` that re-raises when it finds
  none. Landed in §2 Overview, Module 2, Module 3, §4 (two tests), AC5, AC8 and §6.
- [x] **Q2** — Should a turn that continues without a client have a server-side time limit?
  — *Owner: Jesus Lara*
  **Resolved 2026-12-04: no.** The agent's own limits apply; no attribute or timer is added. A turn
  that produces no chunk is not cut on disconnect today either, so the opt-in opens no new unbounded
  case. The documentation states that an agent that opts in needs its own turn deadline (§10).

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document and no intake run; the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/agenttalk-streaming.md` — update: the `error` frame and the raw trailer for a public
    error (keys, an example), the non-streaming response, how an agent raises `PublicAgentError` and
    what must never go in it; a section on client disconnects (default behaviour, the
    `finish_turn_on_disconnect` opt-in, what is and is not written, the `handler_cancellation` limit,
    and that the server sets no time limit on such a turn, so the agent needs its own deadline).
- **API modules**:
  - `parrot.exceptions`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-970 Q2 and the FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Open questions resolved: Q1 — the non-streaming path walks the exception chain too (`_find_public_error`, final `except Exception` in `post`); Q2 — no server-side time limit for a turn without a client |
