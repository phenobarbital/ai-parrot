---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [agenttalk, streaming, sse, errors]
e2e:
  policy: none
  reason: One exception class and its chain-walk helper, one re-raise in BaseBot.ask_stream, the AgentTalk error branches (stream, non-streaming, agent method, HITL resume), one write guard and a detach switch on the tool-event writer; covered by deterministic tests with a real BaseBot, a stubbed bot and a response whose writes fail. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/server/agenttalk-streaming.md]
  api_modules: [parrot.exceptions]
---

# Feature Specification: AgentTalk stream failure contract — typed errors and turns that outlive the client

**Feature ID**: FEAT-973
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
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
abandoned where it was: the agent does not finish, never produces its final `AIMessage` and does not
run its end-of-turn work (`_complete_agent_memory`, anything the agent commits when the turn ends).
What is saved today is only the text streamed so far, as an error turn: when the abandoned
`ask_stream` generator is finalized, `GeneratorExit` reaches `base.py:2814`, which saves the partial
turn with the error `"stream cancelled by the caller"`. A product whose turn is one unit of work that
must commit once (a design turn in navigator-report-builder) loses that work.

**A public error raised inside the model stream is swallowed.** `BaseBot.ask_stream` captures any
exception from `execute_llm_stream` (`base.py:2821`), keeps it as `stream_error` and yields a fallback
`AIMessage` with `finish_reason="error"`; the client gets `message` + `done` with no code at all.

### Goals

- **G1** — An agent can raise an error that is meant for the client, with a code, a message and
  optional details, and AgentTalk delivers exactly those to the client.
- **G2** — This works in both stream framings, in the non-streaming response, in the agent-method
  call (`method_name`) and in the HITL resume response, including when the public error is raised
  inside the model stream (`BaseBot.ask_stream` re-raises it instead of synthesizing a fallback
  message). The REST voice endpoint `AgentVoiceTalk`, which delegates to `AgentTalk.post`, gets the
  same contract (Q6); `AgentTranscribeOnly` does not (it overrides `post`, `agent_voice.py:703`). A
  public error is also never absorbed by the bot's model fallback (Q8). The agent-method part covers foreground calls only
  (`background=false`, Q7).
- **G3** — Any other exception is reported exactly as today, on every path.
- **G4** — An agent can opt in to finishing its turn when the client disconnects mid-stream.
- **G5** — An agent that does not opt in behaves exactly as today.

### Non-Goals (explicitly out of scope)

- Changing what unexpected exceptions send. On the stream paths their text and traceback stay in the
  log only; the agent-method and HITL resume paths keep sending `str(exc)` as they do today
  (`agent.py:1138`, `agent.py:2151`) — a pre-existing disclosure that this feature does not fix (Q4).
- Fixing `self.error(..., status=410|503)` in `_post_with_agent`: navigator's `BaseHandler.error`
  turns every status other than 400/401/403/404/406/412/428 into a raised `HTTPBadRequest` (400), so
  those two branches already answer 400 today. Pre-existing; not changed here — tracked as ledger
  issue:6e91df1ee8a3.
- `A2UIHandler` and `InfographicTalk`. They subclass `AgentTalk` but implement their own `post`
  and do not go through any path this feature touches: `A2UIHandler` reuses only agent/session
  resolution and calls `agent.ask` itself (`a2ui.py:86`, `:153`, `:210`); `InfographicTalk.post`
  (`infographic.py:102`) catches generation errors itself (`self.error(f"Generation failed: {exc}",
  status=500)`, `infographic.py:231-233`). They keep today's behaviour; deferred until one of them
  needs public errors.
- `AgentTranscribeOnly`. It subclasses `AgentVoiceTalk` but overrides `post` to run STT only and
  return `{"text": ...}` (`agent_voice.py:703`, `:731`); it never calls `AgentTalk.post`.
- Delivering a public error from an agent method run with `background=true`. The client receives
  the acknowledgement before the method runs (`agent.py:1117-1120`); a later error response is only
  logged by `_finish_background_request` (`agent.py:2338-2339`). There is no channel to deliver it (Q7).
- Errors raised inside a tool. The tool layer handles them and normally returns them to the model;
  whether a tool can abort a turn is not changed here.
- Resuming a stream after a reconnect, or letting a client fetch the result of a turn it left.
- Finishing a turn when the web server itself cancels the handler. aiohttp does not cancel handlers on
  disconnect unless the application turns `handler_cancellation` on; with it on, the turn is cancelled
  as today.
- A time limit on a turn that continues without a client. The agent's own limits apply.
- Deferred: a public error on the WebSocket handlers and the realtime voice handlers (which do not
  inherit from `AgentTalk`) — build when one of them needs it. The REST voice endpoint is NOT
  excluded: `AgentVoiceTalk(AgentTalk)` (`agent_voice.py:222`) delegates to `super().post()` and
  returns non-200 responses unchanged (`agent_voice.py:596`), so it inherits the contract.
- Deferred: a registry of error codes — build when two products need to share codes.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f3526cd81162f847b4320a42b3390e316e2d8c07cd09a4518d45748ee243a0f5 evaluation_digest=sha256:bd6b99d9ab089cc31fb30a59f6154b61dad0941f49db8bb35549e591519d02d2 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

**A public error.** `parrot.exceptions.PublicAgentError` is an exception whose content is safe to show:

| Attribute | Meaning |
|---|---|
| `message` | text for the client |
| `code` | machine-readable code, `^[a-z][a-z0-9_]{0,63}$` |
| `details` | JSON object with extra public fields, default `{}` |
| `status` | HTTP status for the non-streaming response, default `422`, must be 400–599 |

`parrot.exceptions.find_public_error(exc)` looks for one in an exception and in its `__cause__` /
`__context__` chain (at most 8 links, cycle-safe), so a wrapped public error is still found. It lives
in core because both `BaseBot.ask_stream` (core) and AgentTalk (server) use it; it is the one chain
walk.

**Precedence (Q5).** The exception types AgentTalk already answers with a dedicated reply —
`SessionDeletedError`, `HydrationUnavailableError`, `AuthorizationRequired`, `CredentialRequired`,
`HumanInteractionInterrupt` — keep that reply even when they wrap a `PublicAgentError`. The rule
lives in the one chain walk, in core: `find_public_error(exc)` returns None when `exc` itself is an
instance of `typed_reply_errors()`. So every consumer applies it identically: on the non-streaming
path the typed branches run first anyway; on the stream path the error branch sends today's generic
frame; inside `BaseBot.ask_stream` (M6) such an exception is not re-raised and keeps today's fallback
`AIMessage` (`message` + `done`); and the model fallback (M7) treats it as an ordinary error.

**Model fallback (Q8).** With a resilience policy, `execute_llm_call` / `execute_llm_stream` switch
to the secondary model on any exception except `CancelledError` and `BudgetError`
(`should_switch_on`, `abstract.py:1651`; call sites `:1497`, `:1587`), and contrastive mode returns
the surviving branch's answer (`model_switching.py:218`). A public error would be absorbed there and
never reach the client. M7 makes `should_switch_on` return False when `find_public_error(error)` is
not None, and makes contrastive mode re-raise a branch's public error the way it already re-raises a
branch's `BudgetError`.

| Path | Unexpected exception | `PublicAgentError` |
|---|---|---|
| SSE `error` frame | `{"error": "Internal streaming error", "turn_id": …}` (unchanged) | `{"error": <message>, "code": <code>, "details": {…}, "turn_id": …}` |
| raw framing trailer | `\n\x00{"error": "Internal streaming error"}` (unchanged) | `\n\x00{"error": <message>, "code": <code>, "details": {…}}` |
| non-streaming (`bot.ask` / `bot.followup`) | propagates as today | JSON `{"message": <message>, "code": <code>, "details": {…}}` with `status` |
| agent method (`method_name`) | HTTP 500 `{"error": "Error calling method …: <exc>"}` (unchanged) | same JSON and `status` as non-streaming |
| HITL resume | HTTP 500 `{"status": "error", "message": "resume failed: <exc>"}` (unchanged) | same JSON and `status` as non-streaming |

The JSON responses are built with `self.json_response(payload, status=found.status)` (navigator
`BaseHandler.json_response` → `JSONResponse` → `web.json_response(dumps=json_encoder)`), which keeps
any status. `self.error(...)` is NOT used: it raises, and maps every status outside
400/401/403/404/406/412/428 — including the default 422, 409 and 503 — to `HTTPBadRequest` (400).

`details` that cannot be serialized to JSON are replaced by `{}` and the fact is logged.
Terminal shape on a connection that is still usable: in SSE, exactly one of `done` or `error`
(unchanged); in raw framing, a successful turn ends with the NUL-separated envelope (plus any
optional trailers) and EOF — raw has no `done` (`agent.py:3678`, `done` only under `if sse` at
`:3705`) — and a failed turn ends with the NUL `error` trailer and EOF. A stream whose client left
(opt-in below) gets none of these from the handler.

**Inside the model stream.** `BaseBot.ask_stream` keeps its fallback for ordinary exceptions from
`execute_llm_stream` (capture as `stream_error`, fallback `AIMessage`, unchanged). When
`find_public_error(exc)` finds a public error there, it first saves the partial turn exactly as the
fallback path would (`_save_stream_turn(str(exc))`, same condition), then re-raises; the outer
`except Exception` emits `InvokeFailedEvent` and re-raises as today, so the handler receives it (Q3).

**A turn that outlives the client.** `AbstractBot` gains a class attribute
`finish_turn_on_disconnect: bool = False`. When it is true and a write to the response fails with a
connection error while the agent's stream is being read, the handler:

1. stops writing for the rest of the request: no chunk, `message`, `auth_required`, `suggestions`,
   `done` or `error` frame, no `drain`, and the handler does not call `write_eof` (aiohttp's
   `finish_response` still attempts it and swallows the `ConnectionError` — `web_protocol.py:841-845`);
2. detaches the SSE tool-event writer (`_sse_tool_events`): from then on its pump writes nothing (no
   `tool_event`, no keep-alive) and new lifecycle events are dropped instead of queued, while the
   subscriptions stay alive until the context exits;
3. stops feeding the avatar speaker (it is closed by the existing `finally`, not detached);
   when the final `AIMessage` carries a deferred suggestions task (`suggestions_trailer=true`,
   created by `ask_stream` at `base.py:2944`), cancels it with `_cancel_suggestions_task` and awaits
   it without raising, instead of `_write_suggestions_trailer` — nobody is left to receive the chips;
4. keeps reading `ask_stream` until it ends, so the agent finishes and records the turn;
5. logs one line at INFO with the agent name and turn id.

A failure of the agent after the client left is logged as today and nothing is written.

### Component Diagram

```
execute_llm_stream ── raises PublicAgentError ─► BaseBot.ask_stream inner capture
                                                   ├─ find_public_error → save partial turn, re-raise
                                                   └─ other → fallback AIMessage (unchanged)
bot.ask_stream ── raises (Public)Error ──┐
                                         ▼
AgentTalk._handle_stream_response ── special type? ── yes ─► "Internal streaming error"
                                   └─ _public_error(exc) ── found ─► error frame with code/details
                                                         └─ none ──► "Internal streaming error"
bot.ask / followup / agent method / HITL resume ── find_public_error ── found ─► _public_error_response
                                                                     └─ none ──► as today

client disconnects ─► chunk write raises ConnectionError ─► bot.finish_turn_on_disconnect?
                        ├─ no  ─► as today (stream loop ends, turn abandoned)
                        └─ yes ─► client_gone: detach tool-event writer, no more writes,
                                  keep reading ask_stream to the end
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.exceptions` (`.py` and `.pyi`) | extended | one class, one function |
| `BaseBot.ask_stream` | modified | the inner `except Exception` capture (`base.py:2821`) saves the partial turn and re-raises a public error; ordinary errors keep the fallback. Its outer `except Exception` already re-raises after `InvokeFailedEvent` |
| `AgentTalk._handle_stream_response` | modified | error branch, the chunk write, the frames after the loop, `write_eof` |
| `AgentTalk._post_with_agent` (non-streaming ask/followup) | modified | one final `except Exception` branch after the existing ones (before `finally`); re-raises when no public error is found |
| `AgentTalk._execute_agent_method` | modified | its catch-all (`agent.py:1132`) answers a public error with `_public_error_response`; otherwise unchanged |
| `AgentTalk._handle_hitl_resume_inner` | modified | its catch-all (`agent.py:2144`) answers a public error with `_public_error_response`; otherwise unchanged |
| `AbstractBot` | modified | one class attribute |
| `_sse_tool_events` | modified | keyword-only `detach: asyncio.Event | None = None`; when set, the pump writes nothing and `_publish` drops events |
| `AgentVoiceTalk` (REST voice) | inherited, unchanged | `super().post()`; `_augment_with_audio` returns non-200 responses unchanged (`agent_voice.py:596`) |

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

def find_public_error(exc: BaseException) -> Optional[PublicAgentError]: ...

# parrot.bots.abstract.AbstractBot
finish_turn_on_disconnect: bool = False
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Public error class | R7 | `ParrotError` — verified: `packages/ai-parrot/src/parrot/exceptions.py:12`; stub — verified: `packages/ai-parrot/src/parrot/exceptions.pyi:5`. No exception carries a client-safe code and nothing walks a cause chain for one: Does NOT Exist `PublicAgentError`, `find_public_error` (query: `grep -rn "PublicAgentError\|find_public_error" packages/*/src` → 0 hits) | G1, AC1, AC2, AC5, AC23 | 1 class, 2 functions (chain walk + cached typed-reply tuple), 3 stub entries | ~55 |
| M2: Stream error frame | R7 | the stream error branch — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3711`; `_sse_frame` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:149`; `find_public_error` of M1. Nothing maps an exception to a public payload: Does NOT Exist `_public_error` (query: `grep -n "_public_error" packages/ai-parrot-server/src/parrot/handlers/agent.py` → 0 hits) | G1–G3, AC3–AC7 | 1 helper, 1 branch | ~32 |
| M3: Non-streaming responses | R6 | the `except` chain after `bot.ask` in `_post_with_agent` — verified: `agent.py:2698`–`2829`; the catch-alls of `_execute_agent_method` — verified: `agent.py:1132` — and of `_handle_hitl_resume_inner` — verified: `agent.py:2144`; navigator `BaseHandler.json_response` (any status) — verified: `navigator/views/base.py:144` (navigator-api 4.0.1, `uv.lock:9872`); `find_public_error` (M1) and `_public_error` (M2) | G2, G3, AC5, AC8, AC18 | 1 method, 3 guarded branches | ~30 |
| M4: Finish turn on disconnect | R7 | the chunk writes — verified: `agent.py:3605`, `agent.py:3607`; `_sse_tool_events` pump write — verified: `agent.py:252`; `AbstractBot` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:281`. No opt-in exists: Does NOT Exist `finish_turn_on_disconnect`, `client_gone`, a `detach` parameter on `_sse_tool_events` (query: `grep -rn "finish_turn_on_disconnect\|client_gone" packages/*/src` → 0 hits; `grep -n "detach" agent.py` → only `_detach_avatar_finish`) | G4, G5, AC9–AC13, AC20 | 1 attribute, 1 guarded write, 1 flag that gates later frames, 1 keyword parameter + 2 guards in the tool-event writer, 1 suggestions-task cancel + reap | ~65 |
| M5: Documentation | R6 | `wiki/server/agenttalk-streaming.md` exists | §10 | two sections | ~0 |
| M6: Public error out of the model stream | R6 | the inner capture of `BaseBot.ask_stream` — verified: `packages/ai-parrot/src/parrot/bots/base.py:2821`–`2828`; `_save_stream_turn` — verified: `base.py:2713`; the outer `except Exception` that emits `InvokeFailedEvent` and re-raises — verified: `base.py:2971`; `find_public_error` (M1) | G2, AC19 | 1 guarded re-raise | ~8 |

| M7: Public errors bypass model fallback | R6 | `should_switch_on` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1651` (body `:1653`), called at `:1497`, `:1587`; contrastive `BudgetError` re-raise loop — verified: `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py:198`; `find_public_error` (M1) | G1, G2, AC22 | 1 guard, 1 loop | ~8 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 3 · deferred 2 · est. new LOC ~198

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Public error class | yes | Attributes, defaults, validation and the chain walk (8 links, cycle-safe) fixed in §2 and the skeleton | — |
| M2: Stream error frame | no | — | What reaches the client from an exception is a disclosure boundary; the precedence tuple and the fallback need judgment |
| M3: Non-streaming responses | yes | Payload, status, `self.json_response` (never `self.error`), branch positions and the re-raise / unchanged fallbacks fixed in §2 and Module 3 | — |
| M4: Finish turn on disconnect | no | — | Concurrency in a shared handler and its independent tool-event writer task: which exceptions mean "client gone", every later write that must be skipped, and the detach of the pump |
| M5: Documentation | yes | Page and required content fixed in §10 | — |
| M7: Public errors bypass model fallback | yes | Guard and re-raise position fixed in Module 7 | — |
| M6: Public error out of the model stream | no | — | Core streaming semantics with turn persistence: the partial save must happen exactly once and ordinary errors must keep the fallback |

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

  # packages/ai-parrot/src/parrot/exceptions.py  (modifies; new module-level function after the class)
  @functools.cache
  def typed_reply_errors() -> tuple[type[BaseException], ...]:
      """Exception types AgentTalk answers with a dedicated reply (Q5): ``SessionDeletedError``,
      ``HydrationUnavailableError`` (``parrot.memory.hydration``), ``AuthorizationRequired``
      (``parrot.auth.exceptions``), ``CredentialRequired`` (``parrot.auth.credentials``),
      ``HumanInteractionInterrupt`` (``parrot.core.exceptions``). Imports are function-scoped:
      ``parrot.core.exceptions`` imports this module, so a module-level import would cycle."""

  def find_public_error(exc: BaseException) -> Optional[PublicAgentError]:
      """Return the first ``PublicAgentError`` in ``exc`` or its ``__cause__``/``__context__`` chain
      (``exc`` itself counts; at most 8 links; cycle-safe); None when there is none or when ``exc`` is
      an instance of ``typed_reply_errors()``. Never raises."""
  ```
  `ParrotError.__init__` assigns `self.args = kwargs`; the subclass must leave `str(exc)` equal to the message.
  All three names get an entry in `exceptions.pyi`.

### Module 2: Stream error frame
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: send the public payload when the caught exception is, or was caused by, a `PublicAgentError`.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies; new module-level names next to _sse_frame)
  def _public_error(exc: BaseException) -> Optional[dict[str, Any]]:
      """Return ``{"error", "code", "details"}`` for the ``PublicAgentError`` that
      ``parrot.exceptions.find_public_error`` finds in ``exc`` (precedence included); None when there
      is none. ``details`` that ``json_encoder`` cannot serialize become
      ``{}`` and a warning is logged. Never raises."""
  ```
  `find_public_error` (M1) is the one chain walk; `_public_error` is the one payload builder; every
  AgentTalk path goes through them.
  In the `except Exception as e:` branch of `_handle_stream_response`: when `_public_error(e)` returns a
  payload, the SSE frame is that payload plus `turn_id`, and the raw trailer is that payload; the log
  line is WARNING without a traceback. Otherwise the branch is unchanged. When `client_gone` is set
  (M4) the branch writes nothing.

### Module 3: Non-streaming responses
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: answer a public error with its JSON and status on the three non-streaming
  paths; everything else unchanged.
- **Interface Skeleton**:
  ```python
  # AgentTalk  (modifies; new method)
  def _public_error_response(self, exc: BaseException) -> Optional[web.Response]:
      """Return ``self.json_response({"message", "code", "details"}, status=<found>.status)`` for the
      public error ``_public_error`` finds in ``exc`` (same precedence and ``details`` fallback), and
      log one WARNING without a traceback; None when there is none. Never raises. Never uses
      ``self.error`` (navigator maps 409/422/503 to a raised 400)."""
  ```
  - `_post_with_agent`: one `except Exception as exc:` placed **last** in the `except` chain of the
    `try` that wraps `bot.ask` / `bot.followup` (after the `HumanInteractionInterrupt` branch,
    before `finally`), so every existing branch keeps its precedence. When
    `self._public_error_response(exc)` is None it re-raises with a bare `raise` (an unexpected
    exception propagates exactly as today); otherwise it returns that response. This `try` also
    covers the attachment path; its public errors get the same response.
  - `_execute_agent_method` and `_handle_hitl_resume_inner`: at the top of the existing
    `except Exception as exc:` catch-all, return `self._public_error_response(exc)` when it is not
    None; the rest of the branch (log + 500 with `str(exc)`) is unchanged (Q4). Their public errors
    never reach `_post_with_agent`, because these catch-alls return first.
  - `background=true` agent methods: unchanged. The acknowledgement is already sent
    (`_background_ready.set_result`, `agent.py:1118`) before the method runs; the public-error
    response returned afterwards is only logged as `"Background agent request returned HTTP <status>"`
    by `_finish_background_request` (Q7). No new code for this mode.
- **Depends on**: M1, M2.

### Module 4: Finish turn on disconnect
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: the opt-in attribute and the handler behaviour of §2.
- **Depends on**: nothing in this spec (same function as M2; run after it).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies; new keyword-only parameter)
  @contextlib.asynccontextmanager
  async def _sse_tool_events(
      stream_resp: web.StreamResponse, turn_id: str, *, transport: asyncio.Transport | None = None,
      detach: asyncio.Event | None = None,
  ) -> AsyncIterator[Callable[[], Awaitable[None]]]:
      """… (existing docstring) … When ``detach`` is set, the writer task writes nothing more (no
      ``tool_event``, no keep-alive) and ends at its next wake-up, ``_publish`` drops events instead of
      queueing them, and ``flush`` writes nothing; the subscriptions stay until the context exits."""
  ```
  - `AbstractBot`: `finish_turn_on_disconnect: bool = False`, with a docstring line.
  - `_handle_stream_response`: a local flag `client_gone` and, in SSE mode, one `asyncio.Event`
    passed as `detach=`. A write of a chunk (and its `drain`) that raises `ConnectionError` (which
    includes `ConnectionResetError` and aiohttp's `ClientConnectionResetError`) sets both when
    `getattr(bot, "finish_turn_on_disconnect", False)` is true, logs the INFO line, and the loop
    continues; otherwise the exception propagates as today. While the flag is set: no write, no
    drain, no avatar feed, every frame after the loop (`message`, `auth_required`, `suggestions`,
    `done`, `error`) is skipped, and `write_eof` in `finally` is not called (aiohttp's
    `finish_response` attempts it and swallows `ConnectionError`). The avatar speaker is closed by
    the existing `finally` instead of `_detach_avatar_finish`. In place of
    `_write_suggestions_trailer`, a pending `ai_message._suggestions_task` is cancelled via the
    existing `_cancel_suggestions_task(ai_message)` (`agent.py:3437`) and reaped with
    `await asyncio.gather(task, return_exceptions=True)`, so no chip LLM call outlives the handler.
  - A failed write of the tool-event pump itself still only ends the pump (unchanged); it does not
    set `client_gone`.

### Module 5: Documentation
- **Path**: `wiki/server/agenttalk-streaming.md`
- **Responsibility**: §10.
- **Depends on**: M1–M4, M6.

### Module 6: Public error out of the model stream
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: in `BaseBot.ask_stream`, at the top of the inner `except Exception as exc:`
  that today captures `stream_error` (`base.py:2821`): when `find_public_error(exc)` is not None,
  call `await _save_stream_turn(str(exc))` under the same condition the fallback path uses
  (`(use_conversation_history and memory or self._publishes_turns(user_id, session_id)) and
  full_response`; `_save_stream_turn` already guards single-write), then `raise`. No fallback
  `AIMessage`, no `_complete_agent_memory`. Ordinary exceptions keep the capture and fallback
  unchanged. The outer `except Exception` (`base.py:2971`) emits `InvokeFailedEvent` and re-raises as
  today (Q3). A `typed_reply_errors()` instance that wraps a public error is NOT re-raised here
  (`find_public_error` returns None for it) and keeps today's fallback (Q5).
- **Interface Skeleton**: no new function.
- **Depends on**: M1.

### Module 7: Public errors bypass model fallback
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`,
  `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py`
- **Responsibility**: a public error raised by the primary model call is never turned into a
  secondary model's answer (Q8).
  - `AbstractBot.should_switch_on` (`abstract.py:1651`): also return False when
    `find_public_error(error)` is not None. Both call sites (`:1497` non-streaming, `:1587`
    streaming, before the first chunk) then re-raise it unchanged.
  - `ModelSwitchingMixin._contrastive_call` (`model_switching.py:171`): after the existing
    `BudgetError` loop (`:198`), re-raise the first branch result for which `find_public_error`
    is not None (primary checked first), instead of returning the survivor or merging.
- **Interface Skeleton**: no new function; `should_switch_on` keeps its signature.
- **Depends on**: M1.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_public_agent_error_attributes` | M1 | message, code, details (copied), default status 422; `str(exc)` is the message |
| `test_public_agent_error_rejects_bad_code_and_status` | M1 | `Bad Code`, an empty code, status 200 and 600 raise `ValueError` |
| `test_find_public_error_wrapped_and_cycle` | M1 | a `RuntimeError` raised `from` a `PublicAgentError` returns it; a public error in `__context__` is found; a cycle in the chain ends; a chain longer than 8 links stops |
| `test_find_public_error_none_for_other` | M1 | `ValueError("secret")` → None |
| `test_public_error_unserializable_details` | M2 | details holding an object become `{}` |
| `test_public_error_skips_typed_reply_errors` | M2 | a `SessionDeletedError` raised `from` a `PublicAgentError` → `_public_error` returns None |
| `test_sse_public_error_frame` | M2 | a bot whose stream raises `PublicAgentError` after one chunk → last frame is `error` with message, code, details and turn id; no `done` |
| `test_raw_public_error_trailer` | M2 | raw framing ends with the NUL trailer carrying message, code, details |
| `test_sse_unexpected_error_unchanged` | M2 | `ValueError("secret")` → the exact frame of today; `secret` is nowhere in the body |
| `test_sse_typed_reply_error_wrapping_public_unchanged` | M2 | the stream raises a `SessionDeletedError` `from` a `PublicAgentError` → today's generic `error` frame; the public message is nowhere in the body |
| `test_nonstream_public_error` | M3 | `bot.ask` raising `PublicAgentError(status=409)` → a real `web.Response` with status 409 and body message, code, details. Built through the real navigator `BaseHandler.json_response` — neither `self.error` nor `self.json_response` is patched |
| `test_nonstream_public_error_statuses` | M3 | the same for the default 422 and for 503 (both statuses navigator's `self.error` would turn into 400) |
| `test_nonstream_public_error_wrapped` | M3 | `bot.ask` raising a `RuntimeError` `from` a `PublicAgentError(status=409)` → the same 409 response |
| `test_nonstream_unexpected_error_propagates` | M3 | `bot.ask` raising `ValueError("secret")` → the same exception leaves `_post_with_agent`; no response body is built from it |
| `test_nonstream_typed_reply_error_wins` | M3 | `bot.ask` raising `SessionDeletedError` `from` a `PublicAgentError` → the outcome of today's `SessionDeletedError` branch, unchanged (navigator raises `HTTPBadRequest` with the "deleted" message); the public message is nowhere in it |
| `test_method_public_error` | M3 | an agent method raising `PublicAgentError(status=409)` → 409 with message, code, details |
| `test_method_private_error_unchanged` | M3 | an agent method raising `ValueError("x")` → today's 500 body `{"error": "Error calling method …: x"}` |
| `test_hitl_resume_public_error` | M3 | `agent.resume` raising `PublicAgentError(status=409)` → 409 with message, code, details |
| `test_hitl_resume_typed_branches_unchanged` | M3 | `agent.resume` raising `HitlAuditUnavailable` → today's 503; raising `HumanInteractionInterrupt` → re-raised to `_post_with_agent`'s suspend branch, as today |
| `test_hitl_resume_private_error_unchanged` | M3 | `agent.resume` raising `ValueError("x")` → today's 500 `{"status": "error", "message": "resume failed: x"}` |
| `test_method_background_public_error_keeps_ack` | M3 | `background=true`, the method raises `PublicAgentError(status=409)` → the client response is today's acknowledgement (200, "Request is being processed in the background."); the 409 is only logged |
| `test_voice_rest_public_error_passthrough` | M3 | `AgentVoiceTalk._augment_with_audio` returns the 409 response built by `_public_error_response` unchanged (inherited contract) |
| `test_ask_stream_public_error_propagates` | M6 | a real `BaseBot` subclass whose `execute_llm_stream` yields one chunk then raises `PublicAgentError` → `ask_stream` yields the chunk, then raises that error (no fallback `AIMessage`); `InvokeFailedEvent` is emitted |
| `test_ask_stream_public_error_saves_partial_turn` | M6 | same, with conversation history on → the partial turn is saved exactly once with the error text |
| `test_ask_stream_typed_error_wrapping_public_keeps_fallback` | M6 | real `BaseBot`, `execute_llm_stream` raises each `typed_reply_errors()` type (parametrized) `from` a `PublicAgentError` → no re-raise; fallback `AIMessage` with `finish_reason="error"`, as today |
| `test_typed_reply_errors_contents` | M1 | the tuple is exactly the five types, and `find_public_error` returns None for each of them wrapping a public error |
| `test_should_switch_on_public_error` | M7 | `should_switch_on(PublicAgentError(...))` and a `RuntimeError` raised `from` one → False; `RuntimeError` → True (unchanged) |
| `test_fallback_does_not_absorb_public_error` | M7 | bot with a resilience policy and a secondary client; the primary `ask` / `ask_stream` (before the first chunk) raises `PublicAgentError` → it propagates, the secondary is never called |
| `test_contrastive_reraises_public_error` | M7 | contrastive mode, primary raises `PublicAgentError`, secondary succeeds → the public error is raised, no survivor answer |
| `test_ask_stream_ordinary_error_fallback_unchanged` | M6 | `execute_llm_stream` raising `RuntimeError` → fallback `AIMessage` with `finish_reason="error"`, as today |
| `test_disconnect_default_abandons_turn` | M4 | writes fail after the first chunk, bot not opted in → the bot's stream is not read to the end (today's behaviour) |
| `test_disconnect_opt_in_finishes_turn` | M4 | same with `finish_turn_on_disconnect = True` → the stream is read to the end and the bot's completion marker is set |
| `test_disconnect_opt_in_writes_nothing_more` | M4 | after the failed write the handler attempts no further `write`, `drain` or `write_eof` (no `message`, `done`, `error`) |
| `test_disconnect_opt_in_tool_events_detached` | M4 | SSE, `KEEPALIVE_SECONDS` patched small, the bot publishes tool lifecycle events after the disconnect → no `tool_event` frame and no keep-alive is written after the failed chunk write, and the tool-event queue does not grow; the stream is still read to the end |
| `test_disconnect_opt_in_agent_failure_is_logged` | M4 | the bot raises after the client left → logged, no write, handler returns |
| `test_disconnect_opt_in_cancels_deferred_suggestions` | M4 | `suggestions_trailer=true`, the final `AIMessage` carries a pending `_suggestions_task`, writes fail after the first chunk → the task is cancelled and awaited before the handler returns; no `suggestions` write |
| `test_raw_success_terminal_shape` | M2 | raw framing, successful turn → body ends with `\n\x00` + envelope (no `done`), then EOF; unchanged from today |
| `test_sse_success_terminal_shape` | M2 | SSE, successful turn → exactly one `done`, no `error` |
| `test_sse_ordinary_model_error_keeps_fallback` | M6 | handler test: `ask_stream` (real fallback path) yields chunks then the fallback `AIMessage` with `finish_reason="error"` → the client gets `message` + `done`, as today, no `error` frame |
| `test_disconnect_non_connection_error_propagates` | M4 | a write raising `RuntimeError` is not treated as a disconnect even when opted in |

### Integration Tests

None.

### Validation Contract

tests:
- packages/ai-parrot/tests/test_exceptions.py
- packages/ai-parrot/tests/bots/test_ask_stream_public_error.py
- packages/ai-parrot/tests/bots/test_resilience_policy.py
- packages/ai-parrot/tests/bots/test_resilience_stream.py
- packages/ai-parrot/tests/bots/test_model_switching_mixin.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py
markers: none

### Test Data / Fixtures

- M1 tests extend `packages/ai-parrot/tests/test_exceptions.py`.
- M7 tests extend `test_resilience_policy.py` (non-streaming fallback), `test_resilience_stream.py`
  (streaming fallback) and `test_model_switching_mixin.py` (contrastive), using their existing fakes.
- M6 tests live in a new `packages/ai-parrot/tests/bots/test_ask_stream_public_error.py` and drive
  `BaseBot.ask_stream` itself on a real `BaseBot` subclass (override `execute_llm_stream`; a stub
  generator in place of `ask_stream` does not count).
- M2–M4 tests (and the voice pass-through) live in a new
  `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` and reuse the stub-bot
  and request fixtures of `test_agenttalk_sse_stream.py`. Requests are built with
  `make_mocked_request`; the non-streaming tests let navigator build the real response.
- The disconnect tests use a response double whose `write` raises `ConnectionResetError` from the
  second chunk write on, and a stub bot whose stream sets a flag after its last item. The
  tool-event test also counts writes made by the `_sse_tool_events` pump task (the double records
  every `write`, whichever task makes it), so the concurrency of the independent writer is covered.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `PublicAgentError` exists in `parrot.exceptions` with `message`, `code`, `details` and `status`.
- [ ] **AC2** — A code that is not a lowercase identifier, or a status outside 400–599, is rejected at construction.
- [ ] **AC3** — An SSE stream whose agent raises a `PublicAgentError` ends with an `error` frame that
      carries its message, code, details and the turn id.
- [ ] **AC4** — The raw framing ends with the NUL trailer carrying message, code and details.
- [ ] **AC5** — A `PublicAgentError` wrapped by another exception is still delivered, in both stream
      framings, in the non-streaming response, the agent-method response and the HITL resume
      response — unless the wrapping exception is one of `typed_reply_errors()`, whose existing reply
      is kept on both the stream and the non-streaming path (Q5).
- [ ] **AC6** — Any non-public exception that reaches the error branch of `_handle_stream_response`
      produces byte-for-byte the frame (SSE) or trailer (raw) of today, and its text never reaches
      the client. (An ordinary exception that `BaseBot.ask_stream` turns into its fallback
      `AIMessage` never reaches that branch; it keeps ending as `message` + `done` — AC19.)
- [ ] **AC7** — Details that cannot be serialized are sent as `{}`; the stream still ends with one `error` frame.
- [ ] **AC8** — The non-streaming response to a `PublicAgentError` has exactly its status (any of
      400–599, including 409, 422 and 503) and a body with message, code and details, verified on a
      real navigator-built `web.Response`; any other exception on that path propagates as today.
- [ ] **AC9** — `AbstractBot.finish_turn_on_disconnect` exists and is `False` by default.
- [ ] **AC10** — With the default, a client disconnect has the effect it has today.
- [ ] **AC11** — With the attribute true, after a client disconnect the agent's stream is consumed to
      its end.
- [ ] **AC12** — After the disconnect neither the handler nor the tool-event writer task attempts any
      further `write` or `drain` (no chunk, `tool_event`, keep-alive, `message`, `auth_required`,
      `suggestions`, `done` or `error`), the handler does not call `write_eof` (aiohttp's own
      `finish_response` may still attempt it), lifecycle events are no longer queued, and the avatar
      speaker receives nothing more (deferred suggestions: AC21).
- [ ] **AC13** — Only connection errors on a chunk write count as a disconnect.
- [ ] **AC14** — The existing stream tests pass unmodified.
- [ ] **AC15** — The tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] **AC16** — `wiki/server/agenttalk-streaming.md` documents both behaviours (`parrot sdd techwiki check`).
- [ ] **AC17** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC18** — A foreground agent method (`background=false`) or a HITL resume that raises a
      `PublicAgentError` answers with its status and message/code/details; any other exception that
      reaches their catch-all gets today's 500 body unchanged (Q4), and the HITL resume's earlier
      branches keep today's behaviour (`HumanInteractionInterrupt` re-raised, `HitlAuditUnavailable`
      → 503, `agent.py:2134-2143`). A `background=true` method keeps today's acknowledgement
      and the error is only logged (Q7). The REST voice endpoint (`AgentVoiceTalk`) passes a
      public-error response through unchanged (Q6). `AgentTranscribeOnly`, `A2UIHandler` and
      `InfographicTalk` are unchanged.
- [ ] **AC19** — A `PublicAgentError` raised inside `execute_llm_stream` leaves `BaseBot.ask_stream`
      as that exception (after the partial turn is saved once and `InvokeFailedEvent` is emitted), so
      the client receives the public `error` frame, not `message` + `done`; any other exception there
      keeps today's fallback `AIMessage` (Q3).
- [ ] **AC20** — On a usable connection an SSE stream ends with exactly one of `done` or `error`; a
      raw stream ends with the NUL envelope (success) or the NUL `error` trailer (failure), then EOF.
      A stream whose client left under the opt-in gets no terminal frame or trailer from the handler.
- [ ] **AC22** — With a resilience policy, a public error from the primary model (non-streaming, or
      streaming before the first chunk) propagates without calling the secondary, and contrastive
      mode raises a branch's public error instead of returning the other branch's answer; a
      `typed_reply_errors()` instance that wraps one, and any other exception, keep today's switching
      (Q8).
- [ ] **AC23** — Inside `BaseBot.ask_stream`, a `typed_reply_errors()` instance that wraps a public
      error keeps today's fallback `AIMessage` (Q5).
- [ ] **AC21** — When the client left under the opt-in, a deferred suggestions task of the final
      `AIMessage` is cancelled and awaited before the handler returns, and nothing is written for it.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `789b14d6a9` (`dev` = `origin/dev`, 2026-12-04). FEAT-970 (PR #2276, branch
> `feat-FEAT-970-agenttalk-stream-data`, tip `fd9be02f81`) is **already merged** into this `dev`
> (merge `86af236cd2`), so every anchor below is the post-FEAT-970 state (`_stream_data_payload`,
> envelope keys `data` / `data_omitted` present). `handlers/agent.py` is also touched by FEAT-969;
> `/sdd-task` MUST re-run every anchor.

### Verified Imports

```python
from parrot.exceptions import ParrotError                                   # verified: packages/ai-parrot/src/parrot/exceptions.py:12
from .connection_events import KEEPALIVE_SECONDS                            # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:84
from datamodel.parsers.json import json_encoder                             # verified: agent.py:22
from navigator.views import BaseView                                        # verified: agent.py:37
from ..memory.hydration import HydrationUnavailableError, SessionDeletedError  # verified: agent.py:39
from parrot.auth.credentials import AuthRequiredPayload, CredentialRequired    # verified: agent.py:58
from ..auth.exceptions import AuthorizationRequired                         # verified: agent.py:59
from parrot.core.exceptions import HumanInteractionInterrupt                # verified: agent.py:76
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

# packages/ai-parrot/src/parrot/exceptions.pyi — stub; lists ParrotError (line 5) and ConfigError,
#   SpeechGenerationError, DriverError, ToolError (lines 15-18); NOT every class of the .py

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):   # line 281

# packages/ai-parrot/src/parrot/bots/abstract.py — resilience (FEAT-968)
#   execute_llm_call: except Exception as primary_err: if secondary is None or not self.should_switch_on(primary_err): raise   # line 1497
#   execute_llm_stream: same check before the first chunk                                                                     # line 1587
#   def should_switch_on(self, error: Exception) -> bool:                                       # line 1651
#       return not isinstance(error, (asyncio.CancelledError, BudgetError))                    # line 1653
# packages/ai-parrot/src/parrot/bots/mixins/model_switching.py
#   async def _contrastive_call(self, client, method, **llm_kwargs)    # line 171 (ask only); gather(return_exceptions=True)
#   for _label, _res in ...: if isinstance(_res, BudgetError): raise _res   # lines 191-198
#   primary_failed = isinstance(primary_res, BaseException)            # line 200; survivor returned at line 218
# Typed-reply types are all in core: SessionDeletedError / HydrationUnavailableError (parrot/memory/hydration.py:34/:19),
#   AuthorizationRequired (parrot/auth/exceptions.py:15), CredentialRequired (parrot/auth/credentials.py:129),
#   HumanInteractionInterrupt (parrot/core/exceptions.py:12; that module imports parrot.exceptions at line 9)

# packages/ai-parrot/src/parrot/bots/base.py — BaseBot.ask_stream                        # line 2354
#   async def _save_stream_turn(error_text, commit=None)  # line 2713; saves at most once (_stream_saved)
#   except (asyncio.CancelledError, GeneratorExit):      # line 2814; saves the partial turn
#       "stream cancelled by the caller" (shielded), re-raises — runs when an abandoned generator is finalized
#   except Exception as exc:                             # line 2821; INNER capture of execute_llm_stream:
#       stream_error = exc                                # line 2824; NOT re-raised → fallback AIMessage
#       (finish_reason="error") is built and yielded       # lines 2849-2884, yield at ~2949
#   except Exception as e:                               # line 2971; OUTER: emits InvokeFailedEvent, raise

# navigator-api 4.0.1 (uv.lock:9872) — navigator/views/base.py
class BaseHandler(ABC):                                        # line 42
    def json_response(self, response=None, reason=None, headers=None, status=200, state=None, cls=None):  # line 144
        # return JSONResponse(response, status=status, ...)  → web.json_response(dumps=json_encoder); any status
    def error(self, response=None, exception=None, status=400, ...):                                     # line 201
        # RAISES: 400 HTTPBadRequest, 401, 403, 404, 406, 412, 428 mapped; ANY other status (409, 410,
        # 422, 503, …) → HTTPBadRequest (400)                                                            # lines 227-245
class BaseView(aiohttp_cors.CorsViewMixin, BaseHandler, web.View):   # line 619

# aiohttp 3.14.5 — web_protocol.py RequestHandler.finish_response    # line 764
#   await prepare_meth(request); await resp.write_eof()             # lines 841-842
#   except ConnectionError: log_access; return resp, True           # line 843
# aiohttp http_writer.py: write on a closing transport raises ClientConnectionResetError (a ConnectionResetError)  # lines 102-103

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _sse_frame(event: str, data: Any) -> bytes:                # line 149
def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:   # line 158 (FEAT-970)
@contextlib.asynccontextmanager
async def _sse_tool_events(stream_resp, turn_id, *, transport=None)    # line 186
#   _publish(event) → queue.put_nowait(...)                    # line 219  (unbounded queue)
#   _pump(): keep-alive every KEEPALIVE_SECONDS; await stream_resp.write(frame)   # line 252;
#       a failed write logs and returns — the pump ends, the subscriptions stay until context exit
#   yields `flush`; the handler awaits it before the `message` frame
class AgentTalk(SafeUploadMixin, BaseView):                    # line 347
    async def _execute_agent_method(self, bot, method_name, data, attachments, use_background) -> web.Response:  # line 1065
        # except Exception as exc:  # pylint: disable=broad-except      # line 1132
        #     return self.json_response({"error": f"Error calling method {method_name}: {exc}"}, status=500)   # line 1138
    async def _handle_hitl_resume_inner(...)                   # line 1910
        # except HumanInteractionInterrupt: raise; except HitlAuditUnavailable: 503
        # except Exception as exc:                             # line 2144
        #     return web.json_response({"status": "error", "message": f"resume failed: {exc}"}, status=500)  # line 2151
    async def post(self):                                      # line 2168 (→ _run_agent_request → _run_locked → _post_with_agent, line 2392)
    async def _post_with_agent(...)                            # line 2416
        # try:                                                 # line 2571 — covers HITL resume, agent method,
        #     attachments, stream, bot.followup, bot.ask (line 2682)
        # except SessionDeletedError:                          # line 2698  self.error(..., status=410) → raised 400
        # except HydrationUnavailableError as exc:             # line 2700  self.error(..., status=503) → raised 400
        # except (AuthorizationRequired, CredentialRequired) as exc:   # line 2703
        # except HumanInteractionInterrupt as exc:             # line 2720
        # finally:                                             # line 2829
        #     # Restore agent's original tool_manager          # line 2830
    async def _handle_stream_response(self, bot, query, …)     # line 3516
        # async with (_sse_tool_events(stream_resp, stream_turn_id, transport=…) if sse else nullcontext()) as flush_tool_events:   # line 3582
        #   async for chunk in bot.ask_stream(…):
        #     await stream_resp.write(_sse_frame("chunk", {"text": chunk}))      # line 3605
        #     await stream_resp.write(chunk.encode("utf-8"))   # line 3607 (raw framing)
        #     await stream_resp.drain()
        #     if avatar_speaker is not None: avatar_speaker.feed(chunk)          # line 3609
        #   await flush_tool_events()
        # envelope … (FEAT-970 data / data_omitted) … message frame / raw trailer
        # await self._write_auth_required_trailer(stream_resp, ai_message, sse=sse)   # line 3681
        # self._detach_avatar_finish(...)                      # line 3701
        # await stream_resp.write(_sse_frame("done", {}))      # line 3705
        # except asyncio.CancelledError:                       # line 3708  ("Stream cancelled by client")
        # except Exception as e:                               # line 3711
        #     _sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})   # line 3717
        #     error_payload = json_encoder({"error": "Internal streaming error"})                     # line 3720 (raw)
        # finally: avatar_speaker.aclose(); try: await stream_resp.write_eof()                       # line 3728

# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
class AgentVoiceTalk(AgentTalk):                               # line 222
    async def post(self) -> web.Response:                      # line 536 — response = await super().post()  (line 575)
    async def _augment_with_audio(self, response):             # line 581
        # if response.content_type != "application/json" or response.status != 200: return response   # line 596
class AgentTranscribeOnly(AgentVoiceTalk):                     # line 664 — overrides post (line 703): STT only,
#   returns web.Response({"text": ...}) (line 731); never calls AgentTalk.post → NOT covered
# A2UIHandler (a2ui.py:83) and InfographicTalk (infographic.py:77) subclass AgentTalk but override post
#   (a2ui.py:153 — own dispatch, agent.ask at :210; infographic.py:102 — own catch-all at :231-233);
#   they do NOT inherit any touched path.
# Background methods: post → `if method_name and data.get("background", False):` (agent.py:2273) creates
#   self._background_ready; _execute_agent_method sets it to the ack (agent.py:1118) BEFORE running the
#   method; _finish_background_request (agent.py:2320) only logs a later response with status >= 400 (:2338-2339).
# Deferred suggestions: ask_stream creates ai_message._suggestions_task (base.py:2944);
#   AgentTalk._cancel_suggestions_task(ai_message) (staticmethod, agent.py:3437) cancels it;
#   _write_suggestions_trailer (agent.py:3489) awaits it with a timeout; called at agent.py:3683;
#   today only the CancelledError / Exception branches cancel it (agent.py:3710, :3712).
```

aiohttp `3.14.5` is installed; nothing under `packages/*/src` sets `handler_cancellation`, so handlers
are not cancelled when the client disconnects and the failure surfaces at the next write.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `find_public_error` | `BaseBot.ask_stream` inner capture | guarded re-raise | `bots/base.py:2821` |
| `_public_error` | stream error branch | call before building the frame | `handlers/agent.py:3711` |
| `_public_error_response` | `_post_with_agent` `except` chain | new last branch, before `finally` | `handlers/agent.py:2698` (chain start), `:2829` (`finally`) |
| `_public_error_response` | `_execute_agent_method` catch-all | first statement of the branch | `handlers/agent.py:1132` |
| `_public_error_response` | `_handle_hitl_resume_inner` catch-all | first statement of the branch | `handlers/agent.py:2144` |
| `client_gone` flag + `detach` event | chunk writes, tool-event writer, frames after the loop, `write_eof` | guarded writes | `handlers/agent.py:3582`, `:3605`, `:3607`, `:3728`; `_sse_tool_events` `:219`, `:252` |

### Does NOT Exist (Anti-Hallucination)

- ~~`PublicAgentError`~~, ~~`find_public_error`~~, ~~`_public_error`~~, ~~`_public_error_response`~~,
  ~~`typed_reply_errors`~~, ~~`finish_turn_on_disconnect`~~, ~~`client_gone`~~ — added by this
  feature (`grep -rn "PublicAgentError\|find_public_error\|_public_error\|finish_turn_on_disconnect\|client_gone" packages/*/src` → 0 hits).
- ~~a `detach` parameter on `_sse_tool_events`~~ — added by M4; today the only `detach` in
  `agent.py` is `_detach_avatar_finish` (line 3358).
- ~~`_find_public_error` in `handlers/agent.py`~~ — rev 0.2 name; the chain walk is
  `parrot.exceptions.find_public_error` (core) so `base.py` can use it.
- ~~a `code` or `details` key in any AgentTalk error frame~~ — the only keys today are `error` and `turn_id`.
- ~~a generic `except Exception` around `bot.ask` in `_post_with_agent`~~ — only specific exception
  branches exist; an unexpected exception propagates to the framework. M3 adds one as the last
  branch; it re-raises everything that carries no `PublicAgentError`.
- ~~`self.error(..., status=409|422|503)` returning those statuses~~ — navigator maps them to a raised 400.
- ~~detection of a client disconnect in `_handle_stream_response`~~ — there is none; a failed write
  falls into the generic error branch.
- ~~`request.transport.is_closing()` checks in the stream loop~~ — not used there.
- ~~a public-error path in `A2UIHandler` / `InfographicTalk`~~ — they override `post`; not touched.
- ~~a channel that delivers a `background=true` method's later result or error to the client~~ — the
  acknowledgement is the only response.
- ~~a `done` frame in raw framing~~ — `done` is SSE-only.
- ~~a way to stop the tool-event pump without stopping the stream~~ — `flush`/`stop` end it only
  through the queue sentinel; `abort` is a local closure, not exposed.

### Edit Sites (Blueprint Anchors)

Verified against: `789b14d6a9` (`dev`, includes FEAT-970). Counts are `grep -cF` of the anchor in the file.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/exceptions.py` | MODIFY | `class InvokeError(ParrotError):` | `exceptions.py:61` | 1 |
| `packages/ai-parrot/src/parrot/exceptions.pyi` | MODIFY | `class ToolError(ParrotError): ...` | `exceptions.pyi:18` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):` | `abstract.py:281` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        stream_error = exc` (inside the inner `except Exception as exc:` at line 2821) | `base.py:2824` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `        return not isinstance(error, (asyncio.CancelledError, BudgetError))` (body of `should_switch_on`, line 1651) | `abstract.py:1653` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` | MODIFY | `        primary_failed = isinstance(primary_res, BaseException)` (insert the public-error re-raise just before it, after the `BudgetError` loop) | `model_switching.py:200` | 1 |
| `packages/ai-parrot/tests/bots/test_resilience_policy.py` | MODIFY | (append) | — | — |
| `packages/ai-parrot/tests/bots/test_resilience_stream.py` | MODIFY | (append) | — | — |
| `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` | MODIFY | (append) | — | — |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:` (new helpers go after it) | `agent.py:158` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _sse_tool_events(` | `agent.py:186` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                await stream_resp.write(frame)` (pump write) | `agent.py:252` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `{"error": f"Error calling method {method_name}: {exc}"},` | `agent.py:1138` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `{"status": "error", "message": f"resume failed: {exc}"},` | `agent.py:2151` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `            # Restore agent's original tool_manager` (first line inside the `finally:` of `_post_with_agent`; the new `except Exception` goes immediately before that `finally:`) | `agent.py:2830` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_sse_tool_events(stream_resp, stream_turn_id, transport=getattr(self.request, "transport", None))` | `agent.py:3582` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                            await stream_resp.write(_sse_frame("chunk", {"text": chunk}))` | `agent.py:3605` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                            await stream_resp.write(chunk.encode("utf-8"))` | `agent.py:3607` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                    await self._write_suggestions_trailer(stream_resp, bot, ai_message, sse=sse)` | `agent.py:3683` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                await stream_resp.write(_sse_frame("done", {}))` | `agent.py:3705` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                        _sse_frame("error", {"error": "Internal streaming error", "turn_id": stream_turn_id})` | `agent.py:3717` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                    error_payload = json_encoder({"error": "Internal streaming error"})` | `agent.py:3720` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `                await stream_resp.write_eof()` | `agent.py:3728` | 1 |
| `packages/ai-parrot/tests/test_exceptions.py` | MODIFY | `def test_parrot_error_stacktrace():` (append after the existing tests) | `test_exceptions.py:65` | 1 |
| `packages/ai-parrot/tests/bots/test_ask_stream_public_error.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` | CREATE | — | — | — |
| `wiki/server/agenttalk-streaming.md` | MODIFY | `| \`error\` | \`{"error": "Internal streaming error", "turn_id": "..."}\` | last frame of a failed stream; no \`done\` follows |` | `agenttalk-streaming.md:139` | 1 |

`agent_voice.py` is NOT an edit site: the REST voice endpoint inherits the contract unchanged.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Exceptions are pure-Python classes in `parrot/exceptions.py` with a matching entry in the `.pyi` stub.
- Module-level pure helpers next to `_sse_frame` / `_stream_data_payload`; the stream handler stays one function.
- Non-streaming JSON with a chosen status goes through `self.json_response(..., status=...)`, as
  `_execute_agent_method` already does; never `self.error`.
- Optional envelope keys are added, never renamed: `error` keeps its name and type (string).
- A failure while reporting a failure is logged and swallowed, as the branch already does.

### Known Risks / Gotchas

- **Disclosure.** `PublicAgentError` is the one path this feature adds by which exception content
  reaches a client. The class docstring and the docs say so; the new code never copies anything from
  a non-public exception. Two pre-existing catch-alls still send `str(exc)` of any exception with a
  500 — the agent-method call (`agent.py:1138`) and the HITL resume (`agent.py:2151`); this feature
  leaves them as they are (Q4) and the disclosure guarantee is scoped to the stream paths.
- **Wrapped errors.** Walking `__context__` means a public error raised while handling another
  exception is delivered. That is intended: the agent raised it on purpose. Every path walks the same
  chain, so they answer the same failure the same way — except that the `typed_reply_errors()` keep
  their dedicated reply even when they wrap a public error (Q5).
- **The last `except` in `_post_with_agent`.** Its `try` (line 2571) also covers the attachment path,
  so a `PublicAgentError` raised there gets the same JSON response. The HITL resume and agent-method
  paths return from their own catch-alls before reaching it, which is why M3 edits those too.
  Everything else must leave through a bare `raise`; the branch must not log, wrap or convert it.
- **`self.error` is not a status-preserving response builder.** navigator 4.0.1's `BaseHandler.error`
  raises, and maps every status outside 400/401/403/404/406/412/428 to 400. M3 must use
  `self.json_response`. The existing `SessionDeletedError` (410) and `HydrationUnavailableError`
  (503) branches already answer 400 because of this; out of scope here — ledger issue:6e91df1ee8a3.
- **`ask_stream`'s inner capture.** Without M6 a public error from `execute_llm_stream` (for example
  from an agent that overrides it) never reaches the handler: it becomes a fallback `message` +
  `done`. M6 must save the partial turn before re-raising, or the partial-save behaviour of the
  error path is lost for public errors.
- **A turn nobody is watching.** With the opt-in, a turn keeps consuming model tokens and tool calls
  after the client left. That is the point; an agent that opts in should have its own turn deadline.
- **Detection is at the next write.** A disconnect is only noticed when a chunk is written. A turn
  that produces no chunk for a long time notices late; the tool-event writer's keep-alive fails
  quietly and does not signal the loop.
- **Two writers.** In SSE mode `_sse_tool_events` runs its own writer task. Without the `detach`
  event it would keep trying keep-alives and `tool_event` frames after the handler saw the
  disconnect, and once it ended on its own failure the subscriptions would keep filling its
  unbounded queue for the rest of a long turn. `detach` covers both; the test must exercise the pump
  task, not only the handler's writes.
- **A third task: deferred suggestions.** With `suggestions_trailer=true` the final `AIMessage`
  carries a running chip LLM call. Skipping `_write_suggestions_trailer` without cancelling it would
  leave it running after the handler returns; M4 cancels and reaps it.
- **`handler_cancellation`.** A host that enables it gets today's behaviour (the handler is
  cancelled); the opt-in has no effect there.
- **Clients that read `error` as a fixed string.** The value is now the agent's message for public
  errors. Clients that only display it keep working.
- **Shared file.** FEAT-970 is merged (anchors in §6 are post-970); FEAT-969 edits the same handler;
  rebase before M2.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agenttalk-stream-failure-contract
entries:
  - id: only-public-errors-reach-the-client
    statement: AgentTalk sends a client the content of an exception it did not already send only when it is a PublicAgentError, in the stream error frame and in the non-streaming, agent-method and HITL resume responses; on the stream paths every other exception keeps the fixed generic message, and the pre-existing str(exc) of the agent-method and HITL resume catch-alls is left unchanged.
    relation: requires
    about: [server, bots]
    targets: ["file:packages/ai-parrot/src/parrot/exceptions.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot/src/parrot/bots/base.py"]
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
- **Module dependency graph**: M2 → M1; M3 → M1, M2; M4 after M2 (same function); M6 → M1;
  M7 → M1; M5 → M1–M4, M6, M7.
- **Shared files**: `handlers/agent.py` by M2, M3 and M4, in that order.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-970 (PR #2276) is already merged into `dev` (`86af236cd2`);
  §6 anchors are its post-merge state. FEAT-969 also modifies `handlers/agent.py`; rebase on the
  current `dev` before M2.

---

## Consequences

<!-- decision-audit: input_digest=sha256:f3526cd81162f847b4320a42b3390e316e2d8c07cd09a4518d45748ee243a0f5 evaluation_digest=sha256:bd6b99d9ab089cc31fb30a59f6154b61dad0941f49db8bb35549e591519d02d2 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agenttalk, errors, sse, streaming
- Targets resolved: 4/4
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
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "agenttalk",
      "errors",
      "sse",
      "streaming"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:bd6b99d9ab089cc31fb30a59f6154b61dad0941f49db8bb35549e591519d02d2",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f3526cd81162f847b4320a42b3390e316e2d8c07cd09a4518d45748ee243a0f5",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:9200be4d92174d3ac5d737fb58f564bf6dad90cd3b8f843460cc3c0b2e8017aa",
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
- [x] **Q3** *(new, rev 0.3)* — When a `PublicAgentError` is raised inside `execute_llm_stream`,
  should `BaseBot.ask_stream` re-raise it (after saving the partial turn once) instead of
  synthesizing its fallback `AIMessage`? Recommended: yes, re-raise after the partial save, only for
  public errors, because otherwise a public error from the model stream reaches the client as
  `message` + `done` with no code (Codex finding 2), while ordinary errors keep today's fallback and
  the partial turn is still persisted. Applied in M6, AC19. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q4** *(new, rev 0.3)* — The agent-method and HITL resume catch-alls send `str(exc)` of any
  exception with a 500 today. Should this feature sanitize that text, or only add public-error
  handling there and scope the "no exception text reaches the client" guarantee to the stream paths?
  Recommended: only add public-error handling and scope the guarantee, because sanitizing changes
  responses existing clients may rely on and is a separate disclosure fix that deserves its own
  ledger issue; the public-error part is what FEAT-36 needs. Applied in Non-Goals, M3, AC18, the
  `only-public-errors-reach-the-client` decision. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q5** *(new, rev 0.3)* — Precedence when an exception AgentTalk already answers by type
  (`SessionDeletedError`, `HydrationUnavailableError`, `AuthorizationRequired`, `CredentialRequired`,
  `HumanInteractionInterrupt`) wraps a `PublicAgentError`. Recommended: the typed reply wins on both
  the stream and the non-streaming path (`typed_reply_errors()`), because those replies are protocol
  envelopes clients act on (auth pill, paused HITL, deleted conversation) and a wrapped cause must not
  hijack them; on the non-streaming path this is also what branch order gives for free. Applied in
  §2 Precedence, M2, AC5, two tests. Note: this refines the resolved Q1 ("wrapped errors are
  delivered on every path") for these five types. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
  Round 3 refinement (intent unchanged — special replies win): the five types now live in core as
  `parrot.exceptions.typed_reply_errors()` and `find_public_error` returns None for them, so the
  same precedence also holds inside `BaseBot.ask_stream` (M6: no re-raise, fallback kept, AC23) and
  in the model fallback (M7).
- [x] **Q6** *(new, rev 0.3)* — Does the REST voice endpoint (`AgentVoiceTalk`; rev 0.3 also named
  `AgentTranscribeOnly`, corrected in round 3) inherit the contract? Recommended: yes, explicitly, because it already does
  by inheritance (`super().post()`, non-200 responses returned unchanged by `_augment_with_audio`)
  and opting it out would need new code; WebSocket and realtime voice handlers stay deferred.
  Applied in G2, Non-Goals, AC18, `test_voice_rest_public_error_passthrough`. Round 2: the rev 0.3
  claim that `A2UIHandler` and `InfographicTalk` also inherit was wrong (they override `post`); they
  are now out of scope, Q6 itself is unchanged. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
  Round 3 refinement (intent unchanged — REST voice inherits, others deferred): only
  `AgentVoiceTalk` inherits; `AgentTranscribeOnly` overrides `post` (`agent_voice.py:703`, returns
  `{"text": ...}` at `:731`) and is out of scope like `A2UIHandler` and `InfographicTalk`.
- [x] **Q7** *(new, rev 0.4)* — A `background=true` agent method that raises a `PublicAgentError`:
  limit the contract to foreground methods (the client keeps today's acknowledgement; the error is
  only logged), or design a delivery channel (polling, notification)? Recommended: limit it, because
  the acknowledgement is sent before the method runs and no channel exists; a delivery mechanism is
  a separate feature and FEAT-36 does not use background methods. Applied in G2, Non-Goals, M3,
  AC18, `test_method_background_public_error_keeps_ack`. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q8** *(new, rev 0.5)* — With a resilience policy, should a `PublicAgentError` from the
  primary model stop the cross-provider fallback (`should_switch_on` → False) and should contrastive
  mode re-raise a branch's public error instead of returning the other branch's answer? Recommended:
  yes to both, because a public error is a failure the agent decided to report to the client (a
  conflict, a quota, a timeout of its own); answering it with another model's text hides it and
  breaks G1, and contrastive mode already treats `BudgetError` the same way. Typed-reply wrappers and
  every other exception keep today's switching. Applied in G2, §2 Model fallback, M7, AC22, three
  tests. — *Owner: Juan / Jesus Lara* **Resolved 2026-12-04 (Juan): recommendation accepted.**

---

## 9. Design Research Cross-Check

> Model: Codex review 2026-12-04 (static review of rev 0.2 on `dev` `789b14d6a9`, verdict NO APROBABLE) · Status: done — every finding verified against the code before disposition

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | M3 `self.error(..., status=409)` cannot return 409/422/503 (blocker) | CONFIRM | navigator-api 4.0.1 `BaseHandler.error` (`navigator/views/base.py:201`) raises and maps only 400/401/403/404/406/412/428; every other status → `HTTPBadRequest` (400). The default 422 would also become 400 | §2 table note, M3 (`_public_error_response` via `self.json_response`), §4 `test_nonstream_public_error*` with real response, AC8, §6 signatures + Does NOT Exist, §7 |
| 2 | `BaseBot.ask_stream` swallows exceptions from `execute_llm_stream`; "nothing is saved on abandon" is false (blocker) | CONFIRM | inner capture `base.py:2821` sets `stream_error` and yields a fallback `AIMessage`; `base.py:2814` saves the partial turn on `GeneratorExit` | Problem Statement, §2 "Inside the model stream", new M6 + ladder row, M1 `find_public_error` moved to core, §4 three real-`BaseBot` tests, AC19, §6, Q3 |
| 3 | `client_gone` does not control the independent SSE tool-event writer (major) | CONFIRM | `_pump` writes from its own task (`agent.py:252`) and keeps keep-alives; after it ends on a failed write the subscriptions still `put_nowait` into an unbounded queue (`agent.py:219`) until context exit | §2 step 2, M4 `detach` parameter + skeleton, §4 `test_disconnect_opt_in_tool_events_detached`, AC12, §6, §7 "Two writers" |
| 4 | Agent-method and HITL catch-alls return 500 with `str(exc)`; the edited `try` is in `_post_with_agent`, not `post` (major) | CONFIRM | `agent.py:1132-1140` and `agent.py:2144-2153` catch everything and return first; the `try`/`except` chain is in `_post_with_agent` (`agent.py:2416`, `try` at 2571) | Non-Goals, §2 table, M3 (three sites), §4 four tests, AC18, §6 Edit Sites, §7, decision statement, Q4 |
| 5 | Exception precedence contradicts universal delivery of wrapped public errors (major) | CONFIRM | `SessionDeletedError`…`HumanInteractionInterrupt` branches (`agent.py:2698-2720`) run before a last branch; the stream path has no such branches, so behaviour diverged | §2 Precedence, M2 `typed_reply_errors()`, §4 two conflict tests (both modes), AC5, Q5 |
| 6 | Voice handlers are excluded but `AgentVoiceTalk` inherits the changes (minor) | CONFIRM | `AgentVoiceTalk(AgentTalk)` (`agent_voice.py:222`) calls `super().post()` (line 575); `_augment_with_audio` returns non-200 unchanged (line 596) | G2, Non-Goals, §2 Integration Points, §4 voice test, AC18, §10, Q6 |
| 7 | "exactly one of done/error" and "no more writes" contradict M4 and the kept `write_eof` (minor) | CONFIRM | `write_eof` is attempted in `finally` (`agent.py:3728`); M4 suppresses both terminal frames. aiohttp `finish_response` already calls `write_eof` and swallows `ConnectionError` (`web_protocol.py:841-845`), so the handler can skip it | §2 terminal-frame sentence + step 1, M4, AC12, AC20 |

**Codex review round 2, 2026-12-04** (rev 0.3 on `dev` `dcc7ce65e0`, verdict NO APROBABLE, 0 blocker · 3 major · 2 minor)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R2-1 | `A2UIHandler` / `InfographicTalk` do not inherit the touched paths (major) | CONFIRM | `A2UIHandler` docstring "post/get are entirely A2UI's own" and own `agent.ask` (`a2ui.py:86`, `:153`, `:210`); `InfographicTalk.post` (`infographic.py:102`) has its own catch-all (`:231-233`) | G2, Non-Goals, AC18, §6 signatures + Does NOT Exist, Q6 note |
| R2-2 | `background=true` methods: ack is sent before the method runs, so AC18 cannot hold (major) | CONFIRM | `agent.py:2273` creates the future; `_execute_agent_method` sets the ack at `:1118` before `await method(...)`; `_finish_background_request` only logs a later `status >= 400` (`:2338-2339`) | G2, Non-Goals, M3, §4 `test_method_background_public_error_keeps_ack`, AC18, §6, Q7 |
| R2-3 | Deferred suggestions task left running after a disconnect (major) | CONFIRM | `ask_stream` creates `_suggestions_task` (`base.py:2944`); only the `CancelledError` / `Exception` branches cancel it (`agent.py:3710`, `:3712`); M4 skipped `_write_suggestions_trailer` (`:3683`), the only other reaper | §2 step 3, M4, ladder (+~5 LOC), §4 `test_disconnect_opt_in_cancels_deferred_suggestions`, AC12, AC21, §6, §7 |
| R2-4 | AC20 terminal criterion impossible in raw framing (minor) | CONFIRM | raw success writes the NUL envelope (`agent.py:3678`) and EOF; `done` only under `if sse` (`:3705`) | §2 terminal shape, AC20, §4 raw/SSE terminal-shape tests, §6 Does NOT Exist |
| R2-5 | AC6 contradicts M6/AC19 for ordinary model-stream errors (minor) | CONFIRM | ordinary errors from `execute_llm_stream` are turned into the fallback `AIMessage` (`base.py:2821`, `:2850`) and never reach the handler's error branch | AC6 reworded, §4 `test_sse_ordinary_model_error_keeps_fallback` |

**Codex review round 3, 2026-12-04** (rev 0.4 on `dev` `bda653d500`, verdict NO APROBABLE, 0 blocker · 2 major · 2 minor)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R3-1 | M6 re-raises a typed-reply exception that wraps a public error, changing `message`+`done` into a generic `error` against Q5 (major) | CONFIRM | the inner capture (`base.py:2821`) would see the public error through the chain and re-raise; the handler then excludes the typed type and sends the generic frame | precedence moved into core (`typed_reply_errors()`, `find_public_error` returns None for them): §2 Precedence, M1, M2, M6, AC23, parametrized real-`BaseBot` test, Q5 refinement |
| R3-2 | Model fallback can absorb a public error (`should_switch_on`, contrastive survivor) (major) | CONFIRM | `should_switch_on` accepts everything but `CancelledError`/`BudgetError` (`abstract.py:1651-1653`), used at `:1497` and `:1587`; contrastive returns the survivor (`model_switching.py:218`) | new M7 + ladder row, §2 Model fallback, G2, AC22, three tests, §6, new Q8 |
| R3-3 | `AgentTranscribeOnly` does not inherit the dispatch (minor) | CONFIRM | overrides `post` (`agent_voice.py:703`), STT only, returns `{"text": ...}` (`:731`) | G2, Non-Goals, §2 Integration Points, AC18, §6, Q6 refinement |
| R3-4 | AC18's "any other exception → 500" contradicts the HITL `HumanInteractionInterrupt` / `HitlAuditUnavailable` branches (minor) | CONFIRM | both are handled before the catch-all (`agent.py:2134-2143`) | AC18 reworded, `test_hitl_resume_typed_branches_unchanged` |

Summary: round 1 **7** confirmed · **0** rejected · **0** escalated (owner decisions Q3–Q6); round 2 **5** confirmed · **0** rejected · **0** escalated (Q7); round 3 **4** confirmed · **0** rejected · **0** escalated (new owner decision Q8). Total **16** confirmed · **0** rejected · **0** escalated. Q3–Q8 resolved 2026-12-04 (Juan).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/agenttalk-streaming.md` — update: the `error` frame and the raw trailer for a public
    error (keys, an example), the non-streaming response, how an agent raises `PublicAgentError` and
    what must never go in it; a section on client disconnects (default behaviour, the
    `finish_turn_on_disconnect` opt-in, what is and is not written (including tool events and
    keep-alives), the `handler_cancellation` limit, and that the server sets no time limit on such a
    turn, so the agent needs its own deadline); the agent-method and HITL resume responses to a
    public error; the precedence of the typed replies; that a public error raised inside the model
    stream ends the stream as `error`; that the REST voice endpoint inherits all of it while the
    WebSocket / realtime voice handlers, `A2UIHandler` and `InfographicTalk` do not; that
    `background=true` methods keep their acknowledgement; the raw vs SSE terminal shapes; and that
    deferred suggestions are cancelled when the client left.
- **API modules**:
  - `parrot.exceptions`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-970 Q2 and the FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Open questions resolved: Q1 — the non-streaming path walks the exception chain too (`_find_public_error`, final `except Exception` in `post`); Q2 — no server-side time limit for a turn without a client |
| 0.3 | 2026-12-04 | Juan (Claude) | Codex review findings addressed (7/7 confirmed): status-preserving `self.json_response` instead of `self.error`; new M6 — `ask_stream` re-raises public errors after the partial save, chain walk moved to core `parrot.exceptions.find_public_error`; `_sse_tool_events` `detach`; public errors on agent-method and HITL resume paths, edit site is `_post_with_agent`; typed-reply precedence; REST voice inherits; terminal-frame / `write_eof` wording. Anchors re-verified on `dev` `789b14d6a9` (FEAT-970 merged). New open questions Q3–Q6 |
| 0.4 | 2026-12-04 | Juan (Claude) | Codex review round 2 addressed (5/5 confirmed): A2UIHandler / InfographicTalk removed from the inheritance claim (out of scope); `background=true` methods keep their acknowledgement (new Q7); deferred suggestions task cancelled and reaped after a disconnect (AC21); raw vs SSE terminal shapes (AC20); AC6 scoped to the handler's error branch; ledger issue:6e91df1ee8a3 referenced for the pre-existing 410/503→400 |
| 0.5 | 2026-12-04 | Juan (Claude) | Codex round 3 addressed (4/4 confirmed): typed-reply precedence moved into core `typed_reply_errors()` so M6 keeps the fallback for wrapped typed errors; new M7 — public errors bypass the model fallback and contrastive mode (new open Q8); `AgentTranscribeOnly` out of scope; AC18 keeps the HITL typed branches. Q3–Q7 resolved (recommendations accepted). Status stays draft pending Q8 |
| 0.6 | 2026-12-04 | Juan | Q8 resolved (recommendation accepted); approved |
