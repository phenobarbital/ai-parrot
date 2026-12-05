---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [observability, lifecycle-events, audit]
e2e:
  policy: none
  reason: Three fields added to one lifecycle event and two exporters that drop them; covered by deterministic unit tests that drive the real ask, ask_stream and conversation paths with stub clients and the real redaction and ledger mapping functions. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/architecture/10-observability.md]
  api_modules: [parrot.core.events.lifecycle.events.invoke]
---

# Feature Specification: AfterInvokeEvent carries the turn's question and response

**Feature ID**: FEAT-971
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: draft
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

A host application audits agent turns by subscribing to the lifecycle events agents already emit.
`AfterInvokeEvent` tells it who ran a turn, on which agent, for how long and with how many tokens.
It does not say what was asked or what was answered:

- `AfterInvokeEvent` has no content field at all.
- `BeforeInvokeEvent.question` is cut to 512 characters where it is emitted.

So a subscriber cannot write a turn log (prompt and reply) from events. A product that wants one
(navigator-report-builder's `assist_turns` and `design_turns`) has to write it from inside its agent
code, which is exactly the coupling the observability events exist to remove.

### Goals

- **G1** — `AfterInvokeEvent` carries the full question of the turn, the text of the response and the
  turn id, on every successful LLM invocation of `ask`, `ask_stream` and `conversation` (an
  invocation that emitted `BeforeInvokeEvent`). Deterministic slash-command replies are not LLM
  invocations and stay event-free (Non-Goals, Q3).
- **G2** — An in-process subscriber can write a complete turn log from `AfterInvokeEvent` alone.
  `AfterInvokeEvent` is emitted only once the turn is final: after the OUTPUT guardrails ran and the
  turn was persisted, so `response` is the text after redaction/blocking, never an earlier copy, and
  a turn whose finalization fails emits `InvokeFailedEvent` only (exactly one terminal event per turn).
- **G3** — Nothing that leaves the process today starts carrying conversation content: the usage
  fan-out to the event bus and the autonomous ledger keep publishing and storing exactly what they
  do now, plus the turn id. In particular the ledger keeps storing `BeforeInvokeEvent.question`
  (512 characters) as it does today (Q7); the new redaction applies to `AfterInvokeEvent` and
  `InvokeFailedEvent` only.
- **G4** — The extraction this feature adds never fails a turn.
- **G5** — `InvokeFailedEvent` carries the full question and the turn id, so a subscriber can log a
  failed, cancelled or caller-closed turn with its prompt. "Failed" means an exception propagated
  out of the method (or the stream was closed early, Q6); a streamed turn whose LLM error is absorbed
  into a fallback message is a completed turn and emits `AfterInvokeEvent` (Q4).

### Non-Goals (explicitly out of scope)

- Structured `data` of the turn on the event. `data` is what the turn produces (rows, a result
  object); it is not a record of the operation, no exporter wants it, and every event field must be
  strict JSON.
- Changing `BeforeInvokeEvent`. Its `question` stays cut to 512 characters; the full question is on
  `AfterInvokeEvent`.
- A `response` on `InvokeFailedEvent`. A failed turn has none.
- An opt-in or opt-out switch per agent. The fields are always present.
- OpenTelemetry attributes for the new fields. The attribute builders pick fields by name and do not
  read these.
- Deferred: tool-call summaries on the event — `AfterToolCallEvent` already reports each call.
- Lifecycle events for deterministic slash-command replies (`/skills` listing:
  `_build_direct_skill_response`, `base.py:1594` in `ask`, `base.py:2461` in `ask_stream`). They make
  no LLM call, cost zero tokens, are not persisted and emit no `BeforeInvokeEvent` today; this
  feature keeps them event-free and pins that with a test (Q3).
- A status / finish-reason field on `AfterInvokeEvent`. A streamed turn absorbed into a fallback
  message (`finish_reason="error"`/`"blocked"`) is reported as `AfterInvokeEvent` with the text the
  caller received; distinguishing it is a later feature (Q4).
- Redacting `BeforeInvokeEvent.question` from the ledger or the fan-out (the fan-out never forwards
  `BeforeInvokeEvent`; the ledger keeps storing it as today) (Q7).
- Replacing `TurnCompletedEvent` (FEAT-886). That event carries the saved turn but is published to
  the turn bus only, never to `EventRegistry`; see §6 Does NOT Exist.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:40ed8e5286f9e2cea1bf5862313a29bc13ee1ed128ea1322ff3ecff6eff4e078 evaluation_digest=sha256:b305522ea54d51d4fbfe729c1e16285178fbd0eb9bd33738ca19cba3b230cf14 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

`AfterInvokeEvent` gains three optional fields, all strings:

| Field | Value |
|---|---|
| `question` | the `question` argument of the invocation, complete (`str(question)`; independent of the message) |
| `response` | the persisted answer text: the method's `_stored_turn_text(...)` result (the plain answer with the OUTPUT guardrail verdict applied) when the method computes one and it is a non-empty string; else `message.response` when it is a non-empty string; else `message.to_text` (Q5) |
| `turn_id` | `str(message.turn_id)` when the message has one |

The three emission sites in `BaseBot` (`conversation`, `ask`, `ask_stream`) fill them through one
module-level helper that never raises: any failure to read the message yields `None` for that field.

**Emission point.** `AfterInvokeEvent` is emitted after the turn is final — after the OUTPUT
guardrail pipeline and after `_persist_finalized_turn` — so `response` is never a pre-redaction copy
and a finalization failure cannot be preceded by a success event:

- `ask` and `ask_stream` already emit after `_run_output_pipeline` (`base.py:2161` → `:2248`;
  `base.py:2909` → `:2927`); only the fields are added.
- `conversation` emits today at `base.py:823`, **before** `get_response` (`base.py:838`), which writes
  the markdown wrapper and runs the OUTPUT guardrails (`abstract.py:5614`, pipeline at
  `abstract.py:3750`), and before `_persist_finalized_turn` (which re-raises to the caller). The
  emission moves to just before `return final` (`base.py:858`); the stored text is hoisted into a
  local so the event and the persisted turn use the same string. `duration_ms` then includes
  finalization, as it already does in `ask`.

`question` and `response` are conversation content. They are named in one constant,
`INVOKE_CONTENT_FIELDS`, and the two places that serialize whole events drop them:

- the usage fan-out (`observability/fanout.py`) adds them to its forward denylist (it forwards only
  `AfterInvokeEvent`, `InvokeFailedEvent`, `AfterClientCallEvent`, `ClientCallFailedEvent`, none of
  which has another field with those names);
- the autonomous ledger (`autonomous/ledger.py`) removes them from `event_data` **only when the event
  is an `AfterInvokeEvent` or an `InvokeFailedEvent`** (`INVOKE_CONTENT_EVENTS`). The recorder
  subscribes to every `LifecycleEvent` (`ledger.py:752`), and `BeforeInvokeEvent.question`
  (`invoke.py:28`) is stored today; it stays stored (G3, Q7).

`turn_id` is an identifier, not content, and is forwarded and stored.

`InvokeFailedEvent` gains `question` and `turn_id` with the same meaning, at its six emission sites
(error and cancellation in `conversation`, `ask` and `ask_stream`) plus one new emission in
`ask_stream` for a stream closed by the caller (`GeneratorExit`, Q6). `turn_id` is the id assigned to
the turn when the failure happened after it was assigned, else `None`. The same redaction applies:
`question` is dropped by both exporters, `turn_id` is kept.

**Terminal-event rule.** Each LLM invocation emits exactly one of `AfterInvokeEvent` /
`InvokeFailedEvent`:

- an exception that propagates out of the method → `InvokeFailedEvent`;
- `asyncio.CancelledError` → `InvokeFailedEvent(error_type="CancelledError")` (existing);
- `ask_stream` closed by the caller (`aclose()` → `GeneratorExit`) after `BeforeInvokeEvent` and
  before `AfterInvokeEvent` → `InvokeFailedEvent(error_type="GeneratorExit",
  error_message="Closed by caller")`, then `GeneratorExit` is re-raised unchanged. Today it emits
  nothing: the inner handler (`base.py:2814`) persists the partial turn and re-raises, and the outer
  handlers (`base.py:2951`, `:2971`) catch only `CancelledError` and `Exception`. A close after
  `AfterInvokeEvent` (at the final `yield ai_message`) emits nothing more;
- an LLM error inside the `ask_stream` client loop is absorbed (`base.py:2821`) into a fallback
  `AIMessage` (`base.py:2850`) and the turn emits `AfterInvokeEvent` (Q4) — unchanged; the same holds
  for a blocked or budget-exhausted stream.

**Early-failure safety in `ask_stream`.** Its `try` starts at `base.py:2443`, but `_trace_ctx_stream`
and `_stream_started_ms` are bound only at `base.py:2497`/`:2499`, and the failure handlers read
both (`base.py:2954`, `:2974`). A failure before line 2497 raises `UnboundLocalError` from the
handler today. M5 binds both (and `_turn_id = None`) before the `try`, the way `ask` already binds
`_trace_ctx`/`_ask_started_ms` before its `try` (`base.py:1562`–`:1565`).

### Component Diagram

```
BaseBot.conversation / ask / ask_stream
        │  output guardrails → _persist_finalized_turn → (turn is final)
        │  _invoke_content(question, message, text) ─→ {question, response, turn_id}
        ▼
AfterInvokeEvent(question, response, turn_id, …)
        ├─ in-process subscribers ───────────── see all three fields
        ├─ fan-out to EventBus (redact_usage_event) ── drops question, response
        └─ LedgerEvent.from_lifecycle ───────── drops question, response (After/InvokeFailed only;
                                                 BeforeInvokeEvent.question still stored)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AfterInvokeEvent` | modified | three optional fields with `None` defaults; positional order unchanged for existing fields |
| `BaseBot.ask` / `ask_stream` | modified | pass the three fields at the existing emission |
| `BaseBot.conversation` | modified | emission moves after `get_response` + `_persist_finalized_turn`; passes the three fields |
| `InvokeFailedEvent` | modified | two optional fields with `None` defaults |
| the six `InvokeFailedEvent` emissions in `BaseBot` | modified | pass `question` and `turn_id` |
| `BaseBot.ask_stream` failure handling | modified | trace context, clock and `_turn_id` bound before the `try`; new `except GeneratorExit` emission |
| `FORWARD_DENYLIST` | modified | gains the content field names |
| `LedgerEvent.from_lifecycle` | modified | strips the content fields from `event_data` of `AfterInvokeEvent` / `InvokeFailedEvent` only |
| `build_after_invoke_attrs` | unchanged | picks fields by name |

### Data Models

```python
@dataclass(frozen=True)
class AfterInvokeEvent(LifecycleEvent):
    # ... existing fields unchanged ...
    question: Optional[str] = None   # full question of the turn
    response: Optional[str] = None   # text of the response
    turn_id: Optional[str] = None    # turn identifier for correlation

@dataclass(frozen=True)
class InvokeFailedEvent(LifecycleEvent):
    # ... existing fields unchanged ...
    question: Optional[str] = None   # full question of the failed turn
    turn_id: Optional[str] = None    # turn identifier, when one was assigned before the failure
```

### New Public Interfaces

```python
# parrot.core.events.lifecycle.events.invoke
INVOKE_CONTENT_FIELDS: frozenset[str] = frozenset({"question", "response"})
INVOKE_CONTENT_EVENTS: tuple[type, ...] = (AfterInvokeEvent, InvokeFailedEvent)  # events whose content fields exporters drop
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Event fields | R6 | `AfterInvokeEvent` — verified: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:34` | G1, AC1 | three dataclass fields, two constants (`INVOKE_CONTENT_FIELDS`, `INVOKE_CONTENT_EVENTS`) | ~10 |
| M2: Emission | R7 | the three emission sites — verified: `packages/ai-parrot/src/parrot/bots/base.py:823`, `packages/ai-parrot/src/parrot/bots/base.py:2248`, `packages/ai-parrot/src/parrot/bots/base.py:2927`; the persisted answer text — verified: `_stored_turn_text` `packages/ai-parrot/src/parrot/bots/abstract.py:3910` (called at `base.py:856`, `base.py:2169`); `AIMessage.to_text` — verified: `packages/ai-parrot/src/parrot/models/responses.py:263`. Nothing extracts turn content for an event: Does NOT Exist `_invoke_content` (query: `grep -n "_invoke_content" packages/ai-parrot/src/parrot/bots/base.py`) | G1, G2, G4, AC2–AC6, AC16–AC17 | 1 module-level function, 3 call sites, the `conversation` emission moved after `get_response`/`_persist_finalized_turn` with its stored text hoisted to a local | ~32 |
| M3: Exporter redaction | R6 | `FORWARD_DENYLIST` — verified: `packages/ai-parrot/src/parrot/observability/fanout.py:28`; `LedgerEvent.from_lifecycle` — verified: `packages/ai-parrot-server/src/parrot/autonomous/ledger.py:139` | G3, AC7–AC9, AC20 | one denylist union, one class-scoped dict filter | ~8 |
| M4: Documentation | R6 | `wiki/architecture/10-observability.md` exists | §10 | one section | ~0 |
| M5: Failed-turn fields | R6 | `InvokeFailedEvent` — verified: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:61`; its six emissions — verified: `packages/ai-parrot/src/parrot/bots/base.py:867`, `packages/ai-parrot/src/parrot/bots/base.py:887`, `packages/ai-parrot/src/parrot/bots/base.py:2269`, `packages/ai-parrot/src/parrot/bots/base.py:2291`, `packages/ai-parrot/src/parrot/bots/base.py:2956`, `packages/ai-parrot/src/parrot/bots/base.py:2976`; `ask_stream` early bindings — verified: `try:` `base.py:2443`, `_trace_ctx_stream` `base.py:2497`, `_stream_started_ms` `base.py:2499`; inner close handler — verified: `base.py:2814` | G5, AC13–AC15, AC18–AC19 | two dataclass fields, two keyword arguments at six sites, one local initialised per method, `ask_stream` trace/clock bound before its `try`, one `except GeneratorExit` emission guarded by an open-invocation flag | ~45 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 1 · deferred 1 · est. new LOC ~95

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Event fields | yes | Field names, types, defaults and the two constants fixed in §2 | — |
| M2: Emission | yes | Helper signature, the value rule per field, the three sites and the `conversation` move fixed | — |
| M3: Exporter redaction | yes | Both edit sites, the exact keys and the event-class scope fixed | — |
| M4: Documentation | yes | Page and required content fixed in §10 | — |
| M5: Failed-turn fields | yes | Fields, the six sites, the unassigned-id rule, the early bindings and the `GeneratorExit` rule fixed | — |

### Module 1: Event fields
- **Path**: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py`
- **Responsibility**: declare the three fields on `AfterInvokeEvent` (after `session_id`, with their
  docstring lines) and the `INVOKE_CONTENT_FIELDS` / `INVOKE_CONTENT_EVENTS` constants (the latter
  after both classes are defined, at the end of the module).
- **Depends on**: nothing in this spec.
- **Interface Skeleton**: see §2 Data Models and New Public Interfaces.

### Module 2: Emission
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: fill the three fields at each `AfterInvokeEvent` emission, and move the
  `conversation` emission after the turn is final.
- **Depends on**: M1.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/bots/base.py  (modifies; new module-level function)
  def _invoke_content(question: Any, message: Any, text: Optional[str] = None) -> dict[str, Optional[str]]:
      """Return the ``question``, ``response`` and ``turn_id`` fields for ``AfterInvokeEvent`` (FEAT-971).

      ``question`` is ``str(question)`` when ``question`` is not None, else None — it never depends
      on ``message``. ``response`` is ``text`` when it is a non-empty string (the persisted answer
      from ``_stored_turn_text``), else ``message.response`` when it is a non-empty string, else
      ``message.to_text``. ``turn_id`` is ``str(message.turn_id)`` when set. Any attribute that is
      missing or raises yields None for that field; ``message=None`` yields ``response=None`` and
      ``turn_id=None`` and keeps ``question``. Never raises.
      """
  ```
  Call sites:
  - `ask` (`base.py:2248`): `**_invoke_content(question, response, _stored_text)` — `_stored_text`
    already exists (`base.py:2169`).
  - `ask_stream` (`base.py:2927`): `**_invoke_content(question, ai_message)`.
  - `conversation`: the whole emission block (`_conv_duration_ms = …` + `await self.events.emit(
    AfterInvokeEvent(…))`, `base.py:820`–`:834`) moves to just before `return final` (`base.py:858`).
    The inline `assistant_text=await self._stored_turn_text(final, _plain_answer),` (`base.py:856`)
    becomes a local `_stored_text` computed before `_persist_finalized_turn` and passed both to it and
    to `**_invoke_content(question, final, _stored_text)`.
  The existing reads of `response.to_text` outside the helper (`base.py:837`, `base.py:1971`) are not
  touched; their failure modes are unchanged (AC6 is scoped to the helper).

### Module 3: Exporter redaction
- **Path**: `packages/ai-parrot/src/parrot/observability/fanout.py`,
  `packages/ai-parrot-server/src/parrot/autonomous/ledger.py`
- **Responsibility**: keep the new conversation content out of the event bus payload and the stored
  ledger event, without changing what is stored for any other event class.
- **Depends on**: M1.
- **Interface Skeleton**: no new symbol.
  - `fanout.py`: `FORWARD_DENYLIST` becomes `frozenset({"error_message"}) | INVOKE_CONTENT_FIELDS`.
    (Safe as a global denylist: `FORWARDED_EVENTS` holds only the two invoke events and the two
    client-call events, and the client-call events have no `question`/`response` field.)
  - `ledger.py`: in `LedgerEvent.from_lifecycle`, after `d = evt.to_dict()`, when
    `isinstance(evt, INVOKE_CONTENT_EVENTS)`, remove every key in `INVOKE_CONTENT_FIELDS` from `d`.
    Any other event — `BeforeInvokeEvent` included — keeps its `event_data` byte-for-byte.

### Module 4: Documentation
- **Path**: `wiki/architecture/10-observability.md`
- **Responsibility**: document the fields and where they do and do not travel (§10).
- **Depends on**: M1–M3, M5.

### Module 5: Failed-turn fields
- **Path**: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py`,
  `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: declare `question` and `turn_id` on `InvokeFailedEvent` (after `session_id`),
  pass them at the six emissions, make every `ask_stream` failure handler safe for an early failure,
  and emit the terminal event when the caller closes the stream.
- **Depends on**: M1 (same file), M2 (same file; run after it).
- **Interface Skeleton**: no new function. Each emission gains `question=str(question)` (or `None`
  when the question is `None`) and `turn_id=<the method's turn id>`. `ask` and `ask_stream` assign
  their turn id inside the guarded block (`turn_id` at `base.py:1593`, `_turn_id` at `base.py:2460`),
  so each method binds that local to `None` before the block; an emission must never raise
  `NameError`/`UnboundLocalError`. `conversation` already assigns it before (`base.py:562`). The id may
  be one the caller supplied through the `turn_id` keyword.
  - **`ask_stream` early bindings.** Before `try:` (`base.py:2443`) bind `_turn_id = None`,
    `_trace_ctx_stream = trace_context or TraceContext.new_root()` and
    `_stream_started_ms = time.perf_counter()`; the two existing assignments at `base.py:2497`/`:2499`
    are removed (the `self._current_trace_context = _trace_ctx_stream` line at `base.py:2498` stays
    where it is). Mirrors `ask` (`base.py:1562`–`:1565`).
  - **`ask_stream` caller close.** A local `_invoke_open = False` is bound before the `try`, set to
    `True` right after the `BeforeInvokeEvent` emission (`await self.events.emit(` at `base.py:2500`) and back to `False`
    immediately before the `AfterInvokeEvent` emission (`base.py:2927`). A new handler
    `except GeneratorExit:` placed between the outer `except asyncio.CancelledError:` (`base.py:2951`)
    and `except Exception as e:` (`base.py:2971`) emits, only when `_invoke_open` is `True`,
    `InvokeFailedEvent(method="ask_stream", error_type="GeneratorExit", error_message="Closed by
    caller", question=…, turn_id=_turn_id, …)` and then re-raises. It must not `yield`. The inner
    handler at `base.py:2814` (partial-turn save) is unchanged and still runs first. A close at the
    direct-skill yields (`base.py:2462`) emits nothing (`_invoke_open` is still `False`; Q3).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_after_invoke_carries_question_and_response_ask` | M2 | `ask("hello …")` → the event has the full question, the response text and a `turn_id` equal to the returned message's |
| `test_after_invoke_carries_question_and_response_stream` | M2 | same through `ask_stream` |
| `test_after_invoke_carries_question_and_response_conversation` | M2 | same through `conversation` |
| `test_after_invoke_question_is_not_truncated` | M2 | a 2 000-character question arrives whole on `AfterInvokeEvent` (and `BeforeInvokeEvent.question` is still 512) |
| `test_invoke_content_never_raises` | M2 | a message whose `response` and `to_text` raise yields `response=None`; `_invoke_content("q", None)` yields `{"question": "q", "response": None, "turn_id": None}`; `_invoke_content(None, None)` yields three `None` values; a non-empty `text` wins over `message.response` |
| `test_after_invoke_response_is_post_guardrail` | M2 | parametrized over `ask`, `ask_stream`, `conversation`, with an OUTPUT guardrail stub that (a) TRANSFORMs a secret into `[REDACTED]` and (b) BLOCKs: the event's `response` contains the redacted text / the blocked notice, never the original secret, and equals the text the turn persisted (`assistant_text` passed to `_persist_finalized_turn`) |
| `test_conversation_finalization_failure_emits_only_failed` | M2 | `conversation` with `get_response` (or `_persist_finalized_turn`) patched to raise: exactly one terminal event, an `InvokeFailedEvent`; no `AfterInvokeEvent` |
| `test_direct_skill_reply_emits_no_invoke_event` | M2 | parametrized over `ask`, `ask_stream`: a `/skills` direct reply (stub `_resolve_skill_turn` with `direct_response`) emits neither `BeforeInvokeEvent`, `AfterInvokeEvent` nor `InvokeFailedEvent` (pins Q3) |
| `test_after_invoke_event_serializes` | M1 | `to_dict()` of an event with the three fields passes the strict JSON validation |
| `test_fanout_drops_invoke_content` | M3 | `redact_usage_event(AfterInvokeEvent(question=…, response=…, turn_id="t"))` has no `question` and no `response`, and has `turn_id == "t"` |
| `test_invoke_failed_carries_question_and_turn_id` | M5 | parametrized over `ask`, `conversation` (client `ask` raises) and `ask_stream` (a step after the client loop raises — e.g. `_run_output_pipeline` patched to raise — because client-loop errors are absorbed): emits `InvokeFailedEvent` with the full question and the turn id passed as `turn_id=`, and no `AfterInvokeEvent` |
| `test_stream_client_error_emits_after_invoke_fallback` | M5 | `ask_stream` whose client raises after one chunk: the stream ends with the fallback `AIMessage` (`finish_reason="error"`), exactly one terminal event is emitted and it is `AfterInvokeEvent` with the partial text as `response` and the turn id (pins Q4) |
| `test_invoke_cancelled_carries_question` | M5 | parametrized over `ask` and `ask_stream` (task cancelled after the first chunk): emits one `InvokeFailedEvent(error_type="CancelledError")` with the question and turn id; `CancelledError` propagates |
| `test_stream_aclose_emits_failed_once` | M5 | `ask_stream` closed with `aclose()` after the first chunk: exactly one `InvokeFailedEvent(error_type="GeneratorExit")` with question and turn id, no `AfterInvokeEvent`, `aclose()` completes normally; `aclose()` after the final `AIMessage` was yielded emits nothing beyond the one `AfterInvokeEvent` (pins Q6) |
| `test_invoke_failed_before_turn_id_is_none` | M5 | parametrized over `ask` and `ask_stream`: a failure raised before the turn id is assigned (`_bind_call_tenant` patched to raise) emits `InvokeFailedEvent` with `turn_id=None`, the original exception type propagates, and no `NameError`/`UnboundLocalError` |
| `test_exporters_drop_failed_question` | M5 | fan-out payload and ledger `event_data` of an `InvokeFailedEvent` have no `question` and keep `turn_id` |
| `test_ledger_event_drops_invoke_content` | M3 | `LedgerEvent.from_lifecycle(AfterInvokeEvent(…)).event_data` has no `question` and no `response`, and has `turn_id` |
| `test_ledger_event_keeps_before_invoke_question` | M3 | `LedgerEvent.from_lifecycle(BeforeInvokeEvent(question="q")).event_data["question"] == "q"` (G3 compatibility, Q7) |

### Integration Tests

None.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_invoke_event_attribution.py
- packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py
- packages/ai-parrot/tests/unit/events/lifecycle/test_concrete_events.py
- packages/ai-parrot/tests/unit/observability/test_event_fanout.py
- packages/ai-parrot-server/tests/test_ledger_models.py
markers: none

### Test Data / Fixtures

- M2 and M5 bot-path tests live in a new `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py`
  and use the `make_bot` fixture (`tests/unit/bots/conftest.py:318`) and the `_ASK_KWARGS` pattern of
  `test_invoke_event_attribution.py`. The guardrail stubs follow `tests/unit/test_guardrails_pipeline.py`.
  Terminal-event assertions subscribe to both `AfterInvokeEvent` and `InvokeFailedEvent` and count them,
  so a duplicate terminal event fails the test.
- M3 tests extend `test_event_fanout.py` (next to `test_redaction_drops_error_message`) and
  `test_ledger_models.py` (next to the `from_lifecycle` tests).

---

## 5. Acceptance Criteria

- [ ] **AC1** — `AfterInvokeEvent` has `question`, `response` and `turn_id`, each `Optional[str]`
      defaulting to `None`; an event built without them is unchanged.
- [ ] **AC2** — A successful LLM `ask` emits an `AfterInvokeEvent` whose `question` equals the question
      passed and whose `response` equals the persisted answer text (§2 value rule).
- [ ] **AC3** — The same holds for `ask_stream` and `conversation`.
- [ ] **AC4** — `turn_id` on the event equals the `turn_id` of the message the caller receives.
- [ ] **AC5** — A question longer than 512 characters is complete on `AfterInvokeEvent`.
- [ ] **AC6** — `_invoke_content` never raises: a message whose `response`/`to_text` raise yields
      `response=None`, and a `None` message keeps `question`. (Pre-existing `to_text` reads outside the
      helper are out of scope.)
- [ ] **AC7** — The event bus payload of `AfterInvokeEvent` contains neither `question` nor `response`.
- [ ] **AC8** — A stored ledger event of class `AfterInvokeEvent` or `InvokeFailedEvent` contains neither
      `question` nor `response` in `event_data`; every other event class (`BeforeInvokeEvent` included)
      is stored exactly as before.
- [ ] **AC9** — Both exporters carry `turn_id`.
- [ ] **AC10** — The tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] **AC11** — `wiki/architecture/10-observability.md` documents the fields (`parrot sdd techwiki check`).
- [ ] **AC13** — A failed `ask`, `ask_stream` or `conversation` emits an `InvokeFailedEvent` whose
      `question` is the complete question and whose `turn_id` is the turn's id.
- [ ] **AC14** — A cancelled invocation (`ask`, `ask_stream`) does the same; a failure before the id is
      assigned yields `turn_id=None` and the original exception still propagates (`ask` and `ask_stream`).
- [ ] **AC15** — Neither exporter carries the `question` of an `InvokeFailedEvent`; both carry its `turn_id`.
- [ ] **AC16** — `AfterInvokeEvent.response` is the text after the OUTPUT guardrails: with a TRANSFORM
      guardrail it is the redacted text, with a BLOCK guardrail the blocked notice; never the original.
      `conversation` emits it after `get_response` and `_persist_finalized_turn`.
- [ ] **AC17** — Every LLM invocation emits exactly one terminal event (`AfterInvokeEvent` xor
      `InvokeFailedEvent`); a `conversation` whose finalization raises emits only `InvokeFailedEvent`.
      A deterministic slash-command reply emits no invoke event.
- [ ] **AC18** — `ask_stream` closed by the caller (`aclose()`) after `BeforeInvokeEvent` and before
      `AfterInvokeEvent` emits one `InvokeFailedEvent(error_type="GeneratorExit")` with `question` and
      `turn_id`, and `GeneratorExit` still propagates; a client error absorbed into the fallback message
      emits `AfterInvokeEvent` (not `InvokeFailedEvent`).
- [ ] **AC19** — An `ask_stream` failure before `BeforeInvokeEvent` emits `InvokeFailedEvent` and
      re-raises the original exception, never `UnboundLocalError`.
- [ ] **AC20** — `LedgerEvent.from_lifecycle(BeforeInvokeEvent(question=…))` still stores `question`.
- [ ] **AC12** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Re-verified in rev 0.3 against `789b14d6a9` (`origin/dev`, 2026-12-04), which already contains
> FEAT-968/969 and FEAT-970 (PR #2276, merge `86af236cd2`). FEAT-970's `ask_stream` data-fill block
> (`base.py:2898`–`:2904`, just before `_run_output_pipeline(ai_message, method="ask_stream")` at
> `base.py:2909`) shifted every `ask_stream` anchor below it by +8 relative to rev 0.2: `AfterInvokeEvent`
> 2919 → 2927, `InvokeFailedEvent` 2948 → 2956 and 2968 → 2976. `conversation` and `ask` anchors are
> unchanged. `/sdd-task` MUST still re-run every anchor (base.py is a hot file).

### Verified Imports

```python
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent   # verified: packages/ai-parrot/tests/unit/bots/test_invoke_event_attribution.py:7
from navigator_eventbus.lifecycle.base import LifecycleEvent   # verified: packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:10
from parrot.observability.fanout import redact_usage_event      # verified: packages/ai-parrot/src/parrot/observability/fanout.py:41
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py
@dataclass(frozen=True)
class BeforeInvokeEvent(LifecycleEvent):                    # line 14  (question: str = "", emitted as question[:512])
@dataclass(frozen=True)
class AfterInvokeEvent(LifecycleEvent):                     # line 34
    agent_name: str = ""
    method: str = ""
    duration_ms: float = 0.0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None                      # line 54
    tenant: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None  # FEAT-710: per-session correlation   # line 57
@dataclass(frozen=True)
class InvokeFailedEvent(LifecycleEvent):                    # line 61
    error_type: str = ""
    error_message: str = ""
    tenant: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None                         # line 84  (last field)

# navigator_eventbus.lifecycle.base (installed dependency)
class LifecycleEvent(ABC):
    # "All fields must be JSON-serializable"; to_dict() enforces it with a strict json.dumps pass.
    def to_dict(self) -> dict[str, Any]:

# packages/ai-parrot/src/parrot/bots/base.py — the three emission sites
#   conversation:  AfterInvokeEvent(  … method="conversation", duration_ms=_conv_duration_ms, …    # line 823
#   ask:           AfterInvokeEvent(  … method="ask", duration_ms=_ask_duration_ms, …              # line 2248
#   ask_stream:    AfterInvokeEvent(  … method="ask_stream", duration_ms=_stream_duration_ms, …    # line 2927
#   (each duration_ms=… line also appears in the two InvokeFailedEvent emissions that follow it)
#
# packages/ai-parrot/src/parrot/bots/base.py — finalization and failure handling (rev 0.3 anchors)
#   conversation: _plain_answer = response.to_text                                      # line 837
#                 final = await self.get_response(response, return_sources, return_context)  # line 838
#                 assistant_text=await self._stored_turn_text(final, _plain_answer),   # line 856
#                 return final                                                          # line 858
#   ask:          _trace_ctx = …; _ask_started_ms = …; try:                             # lines 1562, 1563, 1565
#                 turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())            # line 1593 (inside try)
#                 if _direct_skill_reply is not None: return self._build_direct_skill_response(…)  # line 1594
#                 _plain_answer = response.to_text if … else None                       # line 1971
#                 response = await self._run_output_pipeline(response, method="ask")    # line 2161
#                 _stored_text = await self._stored_turn_text(response, _plain_answer)  # line 2169
#   ask_stream:   try:                                                                  # line 2443
#                 _turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())           # line 2460
#                 if _direct_skill_reply is not None: yield …; yield …; return           # lines 2461-2470
#                 _trace_ctx_stream = trace_context or TraceContext.new_root()          # line 2497 (inside try)
#                 _stream_started_ms = time.perf_counter()                              # line 2499 (inside try)
#                 except (asyncio.CancelledError, GeneratorExit):  # partial save, re-raise   # line 2814
#                 except Exception as exc: stream_error = exc      # client error absorbed   # line 2821
#                 ai_message = AIMessage(… finish_reason="blocked"|"error"|"completed" …)   # line 2850 (fallback)
#                 ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")  # line 2909
#                 except asyncio.CancelledError:   (outer; reads _stream_started_ms at 2954)     # line 2951
#                 except Exception as e:           (outer; reads _stream_started_ms at 2974)     # line 2971
#                 (no outer handler for GeneratorExit)
#
# packages/ai-parrot/src/parrot/bots/abstract.py
#   async def _persist_finalized_turn(self, …)            # line 3167 — re-raises persistence failures to the caller
#   async def _run_output_pipeline(self, response: AIMessage, method: str) -> AIMessage:   # line 3750
#       # TRANSFORM rewrites output; BLOCK replaces it with _OUTPUT_BLOCKED_TEXT, metadata["error"]="security_block"
#   async def _stored_turn_text(self, response: AIMessage, plain: Optional[str], method: str = "persist") -> Optional[str]:  # line 3910
#   async def get_response(self, response, return_sources=True, return_context=False, return_tools=False) -> AIMessage:  # line 5614
#       # writes as_markdown(...) into response.response, then runs _run_output_pipeline(method="get_response")
#
# packages/ai-parrot/src/parrot/core/events/lifecycle/events/memory.py
@dataclass(frozen=True)
class TurnCompletedEvent(LifecycleEvent):                    # line 47 — carries turn + presentation (content);
    turn: Dict[str, Any]                                     # line 67   published to the turn bus only, never EventRegistry
    presentation: Dict[str, Any]                             # line 68

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage(BaseModel):                                  # line 94
    response: Optional[str]                                  # line 100
    @property
    def to_text(self) -> str:                                # line 263

# packages/ai-parrot/src/parrot/observability/fanout.py
FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})   # line 28
def redact_usage_event(event: Any) -> Optional[dict[str, Any]]:   # line 41

# packages/ai-parrot-server/src/parrot/autonomous/ledger.py
class LedgerEvent(BaseModel):
    @classmethod
    def from_lifecycle(cls, evt: LifecycleEvent) -> "LedgerEvent":
        d = evt.to_dict()                                    # line 139
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_invoke_content` | the three `AfterInvokeEvent(...)` constructions | keyword expansion | `bots/base.py:823` (moved to before `:858`), `:2248`, `:2927` |
| `INVOKE_CONTENT_FIELDS` | `FORWARD_DENYLIST` | set union | `observability/fanout.py:28` |
| `INVOKE_CONTENT_FIELDS` + `INVOKE_CONTENT_EVENTS` | `LedgerEvent.from_lifecycle` | class-scoped key removal | `autonomous/ledger.py:139` (ledger already imports from `parrot.core.events.lifecycle`, `ledger.py:40`) |

### Does NOT Exist (Anti-Hallucination)

- ~~`AfterInvokeEvent.question` / `.response` / `.turn_id` / `.data`~~ — none exists today; this
  feature adds the first three and never adds `data`.
- ~~`_invoke_content`~~, ~~`INVOKE_CONTENT_FIELDS`~~, ~~`INVOKE_CONTENT_EVENTS`~~, ~~`_invoke_open`~~ —
  added by this feature.
- ~~a content field on any other invoke event~~ — among `BeforeInvokeEvent`, `AfterInvokeEvent`,
  `InvokeFailedEvent` only `BeforeInvokeEvent.question` (truncated to 512 at emission,
  `base.py:573`, `:1664`, `:2505`) carries content. Outside the invoke events,
  `TurnCompletedEvent` (`memory.py:47`) carries the saved turn (`turn`, `presentation`). It is **not**
  a substitute for this feature: it is published to the turn bus only and never passed to
  `EventRegistry.emit()` (its docstring forbids it, so it never reaches in-process lifecycle
  subscribers or the observability fan-out); it exists only when a `turn_publisher` is attached and
  user/session ids exist (`abstract.py:3104`); it is emitted for saved turns, not for failed,
  cancelled or closed invocations; and it carries no `duration_ms`. The audit
  subscriber (navigator-report-builder FEAT-36 M8) needs one event per invocation, success or failure,
  on the lifecycle registry, correlated with the usage events by `trace_context` and `turn_id`.
- ~~an outer `except GeneratorExit` in `ask_stream`~~ — only the inner one at `base.py:2814`.
- ~~lifecycle events for direct slash-command replies~~ — `ask`/`ask_stream` return before
  `BeforeInvokeEvent` (`base.py:1594`, `:2461`); kept that way (Q3).
- ~~a per-agent switch for event content~~ — not built (Non-Goals).
- ~~a wiki page that documents `AfterInvokeEvent`~~ — `grep -rln "AfterInvokeEvent" wiki` is empty.

### Edit Sites (Blueprint Anchors)

Verified against: `789b14d6a9` (`origin/dev`, FEAT-970 merged). Counts are `grep -cF` of the anchor
text (substring matches included).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None  # FEAT-710: per-session correlation` | `invoke.py:57` | 1 |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None` (the one inside `InvokeFailedEvent`) | `invoke.py:84` | 3 (lines 30, 57, 84 — edit the third) |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `class InvokeFailedEvent(LifecycleEvent):` (append `INVOKE_CONTENT_EVENTS` after this class body, end of module) | `invoke.py:61` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                    # FEAT-176: emit AfterInvokeEvent on success.` … `                    )` — the `conversation` emission block, preceded by `AfterInvokeEvent(` at `base.py:823` | `base.py:820`–`:834` | `method="conversation",` 5 (1 with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        assistant_text=await self._stored_turn_text(final, _plain_answer),` | `base.py:856` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert before) | `                    return final` | `base.py:858` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        method="ask",` preceded by `                    AfterInvokeEvent(` | `base.py:2248` | `method="ask",` 6 (1 with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                            method="ask_stream",` preceded by `                        AfterInvokeEvent(` | `base.py:2927` (was 2919 before FEAT-970) | `method="ask_stream",` 6 (1 with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                InvokeFailedEvent(` (16 spaces; the 20-space form of rev 0.2 does not exist) | `base.py:867`, `:887`, `:2269`, `:2291`, `:2956`, `:2976` | 6 (all are edited) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert before) | `        try:` preceded by `        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early` (second occurrence, `ask_stream`) | `base.py:2443` | context line 4 (`base.py:596`, `:964`, `:1564`, `:2442`) — edit the fourth |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (remove) | `            _trace_ctx_stream = trace_context or TraceContext.new_root()` | `base.py:2497` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (remove) | `            _stream_started_ms = time.perf_counter()` | `base.py:2499` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after the emit call) | `                BeforeInvokeEvent(` inside `ask_stream` (set `_invoke_open = True` after the `await self.events.emit(…)` that starts at `base.py:2500`) | `base.py:2501` | 2 (16-space form: `:1660` in `ask`, `:2501` in `ask_stream` — edit the second; `:569` is 12-space) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert between) | `        except asyncio.CancelledError:` (the `ask_stream` one) and `        except Exception as e:` | `base.py:2951`, `:2971` | 4 (`:862`, `:1147`, `:2264`, `:2951` — edit after the fourth) |
| `packages/ai-parrot/src/parrot/observability/fanout.py` | MODIFY | `FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})` | `fanout.py:28` | 1 |
| `packages/ai-parrot-server/src/parrot/autonomous/ledger.py` | MODIFY | `        d = evt.to_dict()` | `ledger.py:139` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | CREATE | — (absent: `ls` fails) | — | — |
| `packages/ai-parrot/tests/unit/observability/test_event_fanout.py` | MODIFY | `def test_redaction_drops_error_message() -> None:` | `test_event_fanout.py:73` | 1 |
| `packages/ai-parrot-server/tests/test_ledger_models.py` | MODIFY | `class TestLedgerEvent:` (add tests after `test_from_lifecycle_event_data_contains_event_class_key`, line 81) | `test_ledger_models.py:14` | 1 |
| `wiki/architecture/10-observability.md` | MODIFY | `## 10.4 Lifecycle & graceful flush` (add a `## 10.5` section after it; file is 164 lines) | `10-observability.md:130` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Lifecycle events are frozen dataclasses with JSON-serializable fields; new fields go last with
  `None` defaults.
- Exporters that serialize a whole event name what they drop in a constant (`FORWARD_DENYLIST`).
- Module-level pure helpers in `bots/base.py`; no new bot method.

### Known Risks / Gotchas

- **Other whole-event consumers.** Any host subscriber that stores `event.to_dict()` will start
  storing questions and responses. Inside this repository the two such consumers are covered by M3;
  hosts are told in the docs page.
- **`forward_to_bus` subscriptions.** A host that subscribes `AfterInvokeEvent` with
  `forward_to_bus=True` and its own serializer forwards the new fields unless that serializer drops
  them. The built-in fan-out does drop them.
- **Response size.** A long answer is held once more in memory for the life of the event. No cap.
- **`response` is the text only.** A structured or HTML-wrapped output yields whatever
  `message.response` holds after formatting.
- **Streamed turns that are blocked, budget-exhausted or whose client fails mid-stream** are absorbed
  into a fallback `AIMessage` (`base.py:2821`, `:2850`) and emit `AfterInvokeEvent` carrying the text
  the caller received (after the OUTPUT pipeline); only an exception that propagates out of
  `ask_stream`, a cancellation, or a caller close emits `InvokeFailedEvent` (§2 Terminal-event rule, Q4).
- **`conversation` duration.** Moving its emission after `get_response`/`_persist_finalized_turn`
  makes `duration_ms` include finalization, as `ask` already does. Usage dashboards that compare the
  two methods become consistent; no consumer depends on the old gap.
- **`GeneratorExit` handler.** It must only `await` (emit) and re-raise — never `yield` — or Python
  raises `RuntimeError: async generator ignored GeneratorExit`. The inner handler at `base.py:2814`
  already awaits under `GeneratorExit`, so awaiting there is an established pattern.
- **Guardrail BLOCK in `ask_stream`.** The chunks already yielded were filtered by the streaming
  guardrails; the event's `response` is the post-pipeline `ai_message` text (the blocked notice when
  the final OUTPUT pipeline blocks), which can differ from the concatenated chunks the client saw.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: afterinvoke-event-response
entries:
  - id: invoke-content-stays-in-process
    statement: The question and response carried by AfterInvokeEvent are visible to in-process subscribers only; the usage fan-out and the autonomous ledger never publish or store them.
    relation: requires
    about: [bots, server]
    targets: ["file:packages/ai-parrot/src/parrot/observability/fanout.py", "file:packages/ai-parrot-server/src/parrot/autonomous/ledger.py"]
    contradicts: []
    supersedes: []
    rationale: The bus payload is usage accounting consumed outside the process; adding conversation content there would publish it to consumers that never asked for it.
    rejected_alternatives: ["forward the content on the bus", "a per-agent opt-in switch", "carry the structured data of the turn on the event"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec.
- **Module dependency graph**: M2 → M1; M3 → M1; M5 → M1, M2; M4 → M1–M3, M5. M2 and M3 can run
  concurrently after M1.
- **Shared files**: `bots/base.py` and `invoke.py` by M1/M2 and M5; M5 runs after M2.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none pending. FEAT-968/969 and FEAT-970 (PR #2276) are already in
  `origin/dev` (`789b14d6a9`) and the §6 anchors include their shifts; branch from the current
  `origin/dev` and re-run the anchors in `/sdd-task`.

---

## Consequences

<!-- decision-audit: input_digest=sha256:40ed8e5286f9e2cea1bf5862313a29bc13ee1ed128ea1322ff3ecff6eff4e078 evaluation_digest=sha256:b305522ea54d51d4fbfe729c1e16285178fbd0eb9bd33738ca19cba3b230cf14 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: audit, lifecycle-events, observability
- Targets resolved: 2/2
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
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "audit",
      "lifecycle-events",
      "observability"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:b305522ea54d51d4fbfe729c1e16285178fbd0eb9bd33738ca19cba3b230cf14",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:40ed8e5286f9e2cea1bf5862313a29bc13ee1ed128ea1322ff3ecff6eff4e078",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:9fa77779231428cb291852aa2d709992ed2d38938d815aaca1d777092aff8033",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** — Question and response stay out of the event bus and out of the autonomous ledger.
  **Resolved 2026-12-04 (Jesus Lara): yes, excluded from both.**
- [x] **Q2** — `InvokeFailedEvent` carries the question and the turn id.
  **Resolved 2026-12-04 (Jesus Lara): yes — added as G5 / M5.**
- [ ] **Q3** — Deterministic slash-command replies (`/skills` listing, `_build_direct_skill_response`,
  `base.py:1594`/`:2461`) emit no lifecycle event today. Should they emit `BeforeInvokeEvent` +
  `AfterInvokeEvent`? Recommended: no, keep them event-free (Non-Goal, pinned by
  `test_direct_skill_reply_emits_no_invoke_event`) because they make no LLM call, cost zero tokens and
  are not persisted to history, so counting them would inflate the FEAT-36 M8 quotas and add turns to
  the audit log that the conversation history does not have. — *Owner: Juan / Jesus Lara*
- [ ] **Q4** — When `ask_stream` absorbs an LLM/client error (or a stream block / budget exhaustion)
  into a fallback `AIMessage` (`finish_reason="error"|"blocked"`), should the turn emit
  `InvokeFailedEvent` or `AfterInvokeEvent`? Recommended: keep `AfterInvokeEvent` (current behaviour)
  because the caller did receive a final envelope with the partial text, the tokens of the partial
  answer were spent and must reach the quota subscriber, and switching would need a second
  terminal-event path plus a `response` on `InvokeFailedEvent` (a Non-Goal). A status field to tell
  them apart is deferred. — *Owner: Juan / Jesus Lara*
- [ ] **Q5** — Which text is `AfterInvokeEvent.response`: the persisted plain answer with the OUTPUT
  verdict applied (`_stored_turn_text`), or the presentation wrapper in `message.response`
  (`get_response`'s "Question/Answer/Sources" markdown in `conversation`, a formatter's wrapped string
  in `ask`)? Recommended: the persisted plain answer, falling back to `message.response` /
  `to_text`, because the wrapper echoes the question inside the answer and the audit log should
  equal what the conversation history stores; both are post-guardrail. — *Owner: Juan / Jesus Lara*
- [ ] **Q6** — Today `ask_stream` closed by the caller (`aclose()` → `GeneratorExit`) emits no terminal
  event. Should it emit `InvokeFailedEvent(error_type="GeneratorExit", error_message="Closed by
  caller")`? Recommended: yes, only between `BeforeInvokeEvent` and `AfterInvokeEvent`, because
  otherwise a client disconnect leaves an invocation with a `BeforeInvokeEvent` and no terminal event
  — the audit and the quota subscriber would never close that turn, while the partial turn is
  already persisted with an error state (`base.py:2814`). — *Owner: Juan / Jesus Lara*
- [ ] **Q7** — Should `BeforeInvokeEvent.question` (512 characters) also be removed from the
  autonomous ledger's `event_data`? Recommended: no, not in this feature, because G3 promises the
  ledger stores exactly what it does today and removing it is a compatibility change for ledger
  readers; if wanted, it is a separate change with its own G3 wording. — *Owner: Juan / Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: Codex (gpt) review 2026-12-04 · Status: done (independent spec review of rev 0.2, verdict
> "NO APROBABLE", 8 findings: 1 blocker, 5 major, 2 minor; each re-verified against `789b14d6a9`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | `conversation` emits `AfterInvokeEvent` before `get_response`/OUTPUT guardrails/persist; emit after finalization from `final`, test TRANSFORM/BLOCK and a finalization failure (blocker) | CONFIRM | Emission at `base.py:823`, `get_response` at `:838` runs `as_markdown` + `_run_output_pipeline` (`abstract.py:5614`, `:3750`); `_persist_finalized_turn` re-raises, so today a finalization failure yields After + Failed | G2; §2 Emission point; M2 call sites; tests `test_after_invoke_response_is_post_guardrail`, `test_conversation_finalization_failure_emits_only_failed`; AC16, AC17; Edit Sites; Q5 (which text) |
| 2 | Direct skill replies in `ask`/`ask_stream` reach no emission; cover them (major) | CONFIRM (gap) → ESCALATE (behaviour) | True: `base.py:1594` returns and `:2461` yields+returns before `BeforeInvokeEvent`. But they are zero-token, unpersisted slash commands with no `BeforeInvokeEvent`; adding events is a product choice, so the spec narrows G1 and pins "no event" instead | G1; Non-Goals; Does NOT Exist; test `test_direct_skill_reply_emits_no_invoke_event`; AC17; Q3 |
| 3 | Initialising `_turn_id` is not enough: `_trace_ctx_stream`/`_stream_started_ms` are bound inside the `try` and read by the handlers (major) | CONFIRM | `try` at `base.py:2443`, bindings at `:2497`/`:2499`, reads at `:2954`/`:2974` → `UnboundLocalError` on early failure | §2 Early-failure safety; M5 skeleton; `test_invoke_failed_before_turn_id_is_none` parametrized `ask`+`ask_stream`; AC19; Edit Sites |
| 4 | `ask_stream` LLM error test expects `InvokeFailedEvent`, but client errors are absorbed into a fallback and emit `AfterInvokeEvent` (major) | CONFIRM | `base.py:2821` captures to `stream_error`, fallback at `:2850`, `AfterInvokeEvent` at `:2927` | G5 definition of "failed"; §2 Terminal-event rule; tests `test_invoke_failed_carries_question_and_turn_id` (stream variant fails after the loop), `test_stream_client_error_emits_after_invoke_fallback`; AC18; §7; Q4 |
| 5 | `GeneratorExit` (`aclose()`) bypasses both outer handlers; no terminal event (major) | CONFIRM | Inner `except (CancelledError, GeneratorExit)` at `base.py:2814` re-raises; outer handlers `:2951`/`:2971` catch only `CancelledError`/`Exception` | §2 Terminal-event rule; M5 `_invoke_open` + `except GeneratorExit`; `test_stream_aclose_emits_failed_once`, `test_invoke_cancelled_carries_question` (+`ask_stream`); AC18; §7; Q6 |
| 6 | Global ledger filter would also strip `BeforeInvokeEvent.question`, contradicting G3 (major) | CONFIRM | Recorder subscribes to every `LifecycleEvent` (`ledger.py:752`); `from_lifecycle` serializes any event (`:139`); `BeforeInvokeEvent.question` at `invoke.py:28`. The fan-out half is safe (`FORWARDED_EVENTS` has no Before event) | G3; §2; `INVOKE_CONTENT_EVENTS`; M3 skeleton; AC8, AC20; `test_ledger_event_keeps_before_invoke_question`; Q7 |
| 7 | Helper contract vs test contradict (`None` message ⇒ three `None`s vs independent `question`); AC6 overreaches given existing `to_text` reads (minor) | CONFIRM | Rev 0.2 §3 docstring vs §4 row; `response.to_text` read outside the helper at `base.py:837`, `:1971` | M2 skeleton (`_invoke_content(q, None)` keeps `question`; new `text` arg); `test_invoke_content_never_raises`; AC6 rescoped |
| 8 | "No other lifecycle event carries content" is false: `TurnCompletedEvent` carries `turn`/`presentation` (minor) | CONFIRM | `memory.py:47`–`:68`; published to the turn bus only | Does NOT Exist (rewritten, with why `TurnCompletedEvent` does not serve the FEAT-36 M8 audit); Non-Goals; Existing Signatures |

Summary: **7** confirmed · **0** rejected · **1** escalated (finding 2: gap confirmed, behaviour sent to Q3).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/architecture/10-observability.md` — update: `AfterInvokeEvent` carries `question`,
    `response` and `turn_id`; they reach in-process subscribers; the usage fan-out and the autonomous
    ledger drop `question` and `response` (the ledger only for `AfterInvokeEvent`/`InvokeFailedEvent`;
    `BeforeInvokeEvent.question` is stored as before); `response` is the post-guardrail persisted
    answer; the terminal-event rule (exactly one of After/Failed per LLM invocation, absorbed stream
    errors are `AfterInvokeEvent`, caller close is `InvokeFailedEvent(error_type="GeneratorExit")`,
    slash-command replies emit nothing); why `TurnCompletedEvent` is not the audit event; a host that
    serializes whole events must drop the fields or accept storing them; a short example of a
    subscriber that writes a turn log.
- **API modules**:
  - `parrot.core.events.lifecycle.events.invoke`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Q1 confirmed; `InvokeFailedEvent` gains `question` and `turn_id` (M5) |
| 0.3 | 2026-12-04 | Juan (Claude) | Codex review findings addressed: `conversation` emits after guardrails + persist (post-redaction `response`, one terminal event); direct skill replies scoped out (Q3); `ask_stream` early bindings hoisted before `try`; absorbed stream errors stay `AfterInvokeEvent` (Q4); `GeneratorExit` emits `InvokeFailedEvent` (Q6); ledger redaction scoped to After/InvokeFailed (`INVOKE_CONTENT_EVENTS`, Q7); helper contract/AC6 fixed; `TurnCompletedEvent` documented; anchors re-verified on `789b14d6a9` (FEAT-970 shift +8); est. LOC ~61 → ~95 |
