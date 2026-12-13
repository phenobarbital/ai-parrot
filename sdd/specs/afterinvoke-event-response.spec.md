---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [observability, lifecycle-events, audit]
e2e:
  policy: none
  reason: Three fields added to one lifecycle event and three exporters (usage fan-out, autonomous ledger, the exported webhook subscriber) that drop them; covered by deterministic unit tests that drive the real ask, ask_stream and conversation paths with stub clients and the real redaction and ledger mapping functions. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/architecture/10-observability.md]
  api_modules: [parrot.core.events.lifecycle.events.invoke, parrot.core.events.lifecycle.subscribers.webhook]
---

# Feature Specification: AfterInvokeEvent carries the turn's question and response

**Feature ID**: FEAT-971
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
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
  `AfterInvokeEvent` is emitted only once the turn is final — after the guardrails ran, the turn was
  persisted, and every step whose failure propagates to the caller has completed (`conversation`'s
  LLM close, the `async with llm` / budget-scope exits of `ask` and `ask_stream`, `ask_stream`'s
  inline suggestions) — and its `response` is the same text the turn persisted (an empty persisted
  string included): in `ask`/`conversation` the answer after the OUTPUT guardrails; in `ask_stream`
  the streamed text, which passed the OUTPUT_STREAM guardrails and is what FEAT-886 stores (Q8). When
  the client returned only structured output (no text answer before any formatting), `response` is
  `None` even if a presentation wrapper or the stored history holds a stringified form of it. Each
  LLM invocation emits exactly one terminal event, enforced by a per-method terminal flag, and every
  terminal event is dispatched to all subscribers even if the calling task is cancelled meanwhile;
  `turn_id` on the event is the bot's turn id, the one persisted, whatever id the client produced.
- **G3** — Nothing that leaves the process through an exporter ai-parrot ships starts carrying
  conversation content: the usage fan-out to the event bus, the autonomous ledger and the
  `WebhookSubscriber` that `parrot.core.events.lifecycle` exports (HTTP POST of every event) keep
  publishing and storing exactly what they do now, plus the turn id (the webhook body carries
  `question`/`response` as `null`). In particular the ledger keeps storing `BeforeInvokeEvent.question`
  (512 characters) as it does today (Q7); the new redaction applies to `AfterInvokeEvent` and
  `InvokeFailedEvent` only.
- **G4** — The extraction this feature adds never fails a turn and never copies structured output:
  a message with non-string `output` and no text answer yields `response=None`.
- **G5** — `InvokeFailedEvent` carries the full question and the turn id, so a subscriber can log a
  failed, cancelled or caller-closed turn with its prompt. "Failed" means an exception propagated
  out of the method before the success commit point (or the stream was closed early, Q6); a streamed
  turn whose LLM error is absorbed into a fallback message is a completed turn and emits
  `AfterInvokeEvent` (Q4). The success commit point is the start of the `AfterInvokeEvent` dispatch,
  which runs last; a cancellation that arrives during or after it propagates to the caller unchanged
  and is not reported again (the success event has already reached, or is still being delivered to,
  every subscriber).

### Non-Goals (explicitly out of scope)

- Structured `data` of the turn on the event. `data` is what the turn produces (rows, a result
  object); it is not a record of the operation, no exporter wants it, and every event field must be
  strict JSON.
- Changing `BeforeInvokeEvent`'s fields. Its `question` stays cut to 512 characters; the full
  question is on `AfterInvokeEvent`. (Its emission point in `ask_stream` does move after the INPUT
  guardrail, to match `ask` — Q9.)
- Lifecycle events for an INPUT-guardrail-blocked request (`ask` `base.py:1637`, `ask_stream`
  `base.py:2524`). The LLM is never called; `ask` already returns before `BeforeInvokeEvent`, and
  `ask_stream` is aligned to do the same (Q9).
- Changing what `ask_stream` persists. FEAT-886 made the streamed text authoritative for history
  (`base.py:2739`–`:2741`); this feature reads it, it does not re-run OUTPUT before the save (Q8).
- Fixing the clients that ignore a forwarded `turn_id` (`OpenAIBaseClient.ask_stream` mints its own,
  `openai_base.py:1298`). The bot stamps its own id on the final message instead (M2).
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

<!-- decision-audit: input_digest=sha256:431a290deecdf62be0939727b44e144991e99bda0068468288e5a03ec6ff8692 evaluation_digest=sha256:93fd1cb8e641c973f1f2ee9c8990119cafe3ccd2de2e90ba6242fdf367f14f1b rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

`AfterInvokeEvent` gains three optional fields, all strings:

| Field | Value |
|---|---|
| `question` | the `question` argument of the invocation, complete (`str(question)`; independent of the message) |
| `response` | the persisted answer text (Q5, Q8), decided in this order: (1) `None` when the client's message had **no text answer when it was received** — `has_text=False`, captured by each method before any formatter, `get_response` wrapper or envelope finalizer runs (see Text-answer capture); (2) `None` when the final message carries structured output (`output` not a `str`) and no non-empty `message.response`; (3) the method's persisted text whenever it is a `str`, **including `""`** — `_stored_turn_text(...)` in `ask`/`conversation` (plain answer with the OUTPUT verdict applied; a TRANSFORM may legitimately yield `""`, `abstract.py:3946`, and persistence keeps it because it tests `assistant_text is not None`, `memory/abstract.py:236`), `full_response` in `ask_stream` when non-empty (an empty stream persists nothing, `base.py:2716`–`:2720`); (4) else `message.response` when a non-empty string; (5) else `message.output` when a non-empty string; (6) else `None`. `message.to_text` is **never** used: it stringifies dicts and DataFrames (`responses.py:263`–`:280`) that the OUTPUT pipeline skips (`abstract.py:3783`). |
| `turn_id` | `str(message.turn_id)`; every method stamps its own turn id on the final message before the event (`conversation` `base.py:774`, `ask` `base.py:1996`, `ask_stream` new — see Turn id) |

The three emission sites in `BaseBot` (`conversation`, `ask`, `ask_stream`) fill them through one
module-level helper that never raises: any failure to read the message yields `None` for that field.

**Text-answer capture.** Structured-only output must not reach the event through a stringified
form produced *after* the client returned: `conversation` reads `response.to_text` unconditionally
(`base.py:837`) and `get_response` interpolates `response.output` into the markdown wrapper it writes
to `response.response` (`abstract.py:5543`, called from `abstract.py:5634`); `ask`'s formatters can
write a string rendering into `output`/`response` (`base.py:2149`–`:2151`). Each method therefore
records `_has_text_answer = isinstance(<msg>.output, str) or (isinstance(<msg>.response, str) and
bool(<msg>.response))` on the message **as the client returned it**:

- `conversation`: right after `response = await self.execute_llm_call(client, "ask", **llm_kwargs)`
  (`base.py:754`);
- `ask`: next to `_plain_answer = …` (`base.py:1972`), which already tests the same condition before
  any formatter runs;
- `ask_stream`: just before `if ai_message is None:` (`base.py:2850`), as
  `ai_message is None or <condition on ai_message>` (the fallback is built from the streamed `str`).

The flag is passed to the helper as `has_text=`. With `has_text=False` the event's `response` is
`None` — deliberately **not** equal to what `conversation` may persist for such a turn (today's
`to_text` stringification, unchanged by this feature): AC16's "equals the persisted text" holds for
text answers only.

**Emission point.** `AfterInvokeEvent` is emitted after the turn is final — after the OUTPUT
guardrail pipeline, after `_persist_finalized_turn`, and outside every context manager whose exit can
fail — so `response` is never a pre-redaction copy and no failure the caller sees can be preceded by
a success event:

- `ask` emits today at `base.py:2248` inside `async with llm as client:` (`base.py:1867`), whose
  `__aexit__` awaits `self.session.close()` (`clients/base.py:1334`–`:1337`). The emission block
  (`base.py:2244`–`:2261`) and `return response` (`base.py:2262`) move **after** that `async with`
  block (12-space indentation, immediately before `except asyncio.CancelledError:` at `base.py:2264`).
  The budget scope of `ask` (`base.py:1899`) already closes before the emission.
- `conversation` emits today at `base.py:823`, **before** `get_response` (`base.py:838`), which writes
  the markdown wrapper and runs the OUTPUT guardrails (`abstract.py:5614`, pipeline at
  `abstract.py:3750`), before `_persist_finalized_turn` (which re-raises to the caller), and before
  the `finally: await self._llm.close()` (`base.py:859`–`:860`), whose failure reaches the outer
  `except Exception` (`base.py:882`). The emission moves **after** that inner `try/finally`: the
  `return final` at `base.py:858` is removed and, after `base.py:860`, the method emits
  `AfterInvokeEvent` and returns `final`. The stored text is hoisted into a local so the event and the
  persisted turn use the same string. `duration_ms` then includes finalization, as in `ask`.
- `ask_stream` emits today at `base.py:2927`, before the inline `await _attach` of
  `_attach_suggestions` (`base.py:2941`–`:2948`), which can be cancelled (its `try` at `abstract.py:5483` catches
  `Exception` at `:5506`, not `CancelledError`), and inside both `async with llm as client:`
  (`base.py:2651`) and `async with self._bind_question_scope(...) as _budget_scope:` (`base.py:2665`),
  whose root-scope exit awaits `ledger.close()` and `registry.mark_closed()`
  (`clients/budget_scope.py:90`–`:106`). The emission block **and** the final `yield ai_message`
  (`base.py:2949`) move after the outer `async with llm` block (12-space indentation, immediately
  before `except asyncio.CancelledError:` at `base.py:2951`); suggestions stay inside. With
  `defer_suggestions` the task is only created, so nothing awaited remains between the event and the
  yield.

**Turn id.** `ask_stream` forwards `_turn_id` to the client (`base.py:2697`), but
`OpenAIBaseClient.ask_stream` ignores it and mints its own UUID (`openai_base.py:1298`, put on its
final message at `:1576`), while the stream is persisted under `_turn_id` (`base.py:2726`).
`ask_stream` therefore sets `ai_message.turn_id = _turn_id` once the final message is settled
(before `if _budget_scope is not None and not ai_message.metadata.get("token_budget"):`,
`base.py:2887`), as `ask` (`base.py:1996`) and `conversation` (`base.py:774`) already do. The final
stream envelope then carries the bot's turn id (the behaviour the comment at `base.py:2691` intended).

`question` and `response` are conversation content. They are named in one constant,
`INVOKE_CONTENT_FIELDS`, and the three exporters ai-parrot ships that serialize whole events drop
them:

- the usage fan-out (`observability/fanout.py`) adds them to its forward denylist (it forwards only
  `AfterInvokeEvent`, `InvokeFailedEvent`, `AfterClientCallEvent`, `ClientCallFailedEvent`, none of
  which has another field with those names);
- the autonomous ledger (`autonomous/ledger.py`) removes them from `event_data` **only when the event
  is an `AfterInvokeEvent` or an `InvokeFailedEvent`** (`INVOKE_CONTENT_EVENTS`). The recorder
  subscribes to every `LifecycleEvent` (`ledger.py:752`), and `BeforeInvokeEvent.question`
  (`invoke.py:28`) is stored today; it stays stored (G3, Q7);
- the webhook exporter. `parrot.core.events.lifecycle` exports `WebhookSubscriber`
  (`lifecycle/__init__.py:56`, `__all__` at `:105`; also `lifecycle/subscribers/__init__.py:21`),
  today a straight re-export of `navigator_eventbus`'s class, which subscribes to every
  `LifecycleEvent` by default (`webhook.py:70`) and POSTs `json.dumps(event.to_dict())`
  (`webhook.py:124`). Both re-exports switch to an ai-parrot subclass of the same name
  (`parrot/core/events/lifecycle/subscribers/webhook.py`, M6) whose `_on_event` replaces an
  `INVOKE_CONTENT_EVENTS` instance by `dataclasses.replace(event, question=None[, response=None])`
  (only the content fields the class declares) and delegates to the parent. The body keeps its
  shape, signature and retry behaviour; the content fields are `null`. `LoggingSubscriber` logs a
  one-line summary without `to_dict()` and is unaffected. A host that imports the class from
  `navigator_eventbus` directly, or subscribes its own serializer, is outside G3 and is told so in
  the docs (§7, §10).

`turn_id` is an identifier, not content, and is forwarded and stored.

`InvokeFailedEvent` gains `question` and `turn_id` with the same meaning, at its six emission sites
(error and cancellation in `conversation`, `ask` and `ask_stream`) plus one new emission in
`ask_stream` for a stream closed by the caller (`GeneratorExit`, Q6). `turn_id` is the id assigned to
the turn when the failure happened after it was assigned, else `None`. The same redaction applies:
`question` is dropped by all three exporters, `turn_id` is kept.

**Terminal-event rule.** Each LLM invocation emits exactly one of `AfterInvokeEvent` /
`InvokeFailedEvent`, and every subscriber receives it. Each of the three methods binds
`_invoke_terminal = False` before its `try`, sets it to `True` immediately before the
`AfterInvokeEvent` dispatch (the **success commit point**), and every failure handler
(`CancelledError`, `GeneratorExit`, `Exception`) emits `InvokeFailedEvent` only while
`_invoke_terminal` is `False`; the exception always propagates unchanged.

Terminal events are dispatched through a module-level `_emit_terminal(events, event)` helper, not a
bare `await self.events.emit(...)`. `EventRegistry.emit` awaits subscribers one by one and catches
only `Exception` (`navigator_eventbus/lifecycle/registry.py:347`–`:350`), so a `CancelledError`
raised into the caller mid-dispatch would leave later subscribers without the event — and the
terminal flag would then suppress `InvokeFailedEvent` too. `_emit_terminal` runs `events.emit(event)`
as a task held in a module-level set until it finishes (done-callback discards it) and awaits it
through `asyncio.shield`: a cancellation of the caller propagates immediately, the dispatch still
reaches every subscriber exactly once. All seven `InvokeFailedEvent` emissions use it as well, so a
second cancellation inside a failure handler cannot truncate that dispatch either.

Combined with the late emission points above, a failure after success (a raised `finally`, a
context-manager exit, a cancelled suggestion step, a close at the final yield) cannot add a second
terminal event, and since the commit point is the last awaited step before `return`/`yield`, only a
cancellation that lands during the shielded dispatch itself reaches the caller after success:

- an exception that propagates out of the method → `InvokeFailedEvent`;
- `asyncio.CancelledError` → `InvokeFailedEvent(error_type="CancelledError")` (existing);
- an INPUT-guardrail block → no invoke event at all (no `BeforeInvokeEvent`; `ask` already, and
  `ask_stream` once its `BeforeInvokeEvent` moves after the INPUT block at `base.py:2524`–`:2529`,
  Q9);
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
| `parrot.core.events.lifecycle.WebhookSubscriber` | modified (re-export → subclass) | posts the content fields of `AfterInvokeEvent` / `InvokeFailedEvent` as `null` |
| terminal `events.emit` calls in `BaseBot` | modified | routed through `_emit_terminal` (cancellation-safe, retained task) |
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
| M2: Emission | R7 | the three emission sites — verified: `packages/ai-parrot/src/parrot/bots/base.py:823`, `packages/ai-parrot/src/parrot/bots/base.py:2248`, `packages/ai-parrot/src/parrot/bots/base.py:2927`; the persisted answer text — verified: `_stored_turn_text` `packages/ai-parrot/src/parrot/bots/abstract.py:3910` (called at `base.py:856`, `base.py:2169`); `AIMessage.output`/`.response` — verified: `packages/ai-parrot/src/parrot/models/responses.py:94`–`:100` (`to_text` at `:263` deliberately not used). Nothing extracts turn content for an event: Does NOT Exist `_invoke_content` (query: `grep -n "_invoke_content" packages/ai-parrot/src/parrot/bots/base.py`) | G1, G2, G4, AC2–AC6, AC16–AC17, AC21–AC22, AC25, AC28 | 1 module-level function (text-answer flag + structured-output gate, `""` accepted, no `to_text`), 3 call sites, a `_has_text_answer` capture per method, the `conversation` emission moved after the inner `try/finally` (`_llm.close()`) with its stored text hoisted to a local, the `ask` emission + `return` moved outside `async with llm`, the `ask_stream` emission + final `yield` moved outside `async with llm`/budget scope (after inline suggestions), `ai_message.turn_id = _turn_id` stamp | ~50 |
| M3: Exporter redaction | R6 | `FORWARD_DENYLIST` — verified: `packages/ai-parrot/src/parrot/observability/fanout.py:28`; `LedgerEvent.from_lifecycle` — verified: `packages/ai-parrot-server/src/parrot/autonomous/ledger.py:139` | G3, AC7–AC9, AC20 | one denylist union, one class-scoped dict filter | ~8 |
| M4: Documentation | R6 | `wiki/architecture/10-observability.md` exists | §10 | one section | ~0 |
| M5: Failed-turn fields | R6 | `InvokeFailedEvent` — verified: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:61`; its six emissions — verified: `packages/ai-parrot/src/parrot/bots/base.py:867`, `packages/ai-parrot/src/parrot/bots/base.py:887`, `packages/ai-parrot/src/parrot/bots/base.py:2269`, `packages/ai-parrot/src/parrot/bots/base.py:2291`, `packages/ai-parrot/src/parrot/bots/base.py:2956`, `packages/ai-parrot/src/parrot/bots/base.py:2976`; `ask_stream` early bindings — verified: `try:` `base.py:2443`, `_trace_ctx_stream` `base.py:2497`, `_stream_started_ms` `base.py:2499`; inner close handler — verified: `base.py:2814` | G5, AC13–AC15, AC18–AC19, AC23–AC24, AC26 | two dataclass fields, two keyword arguments at six sites, one local initialised per method, `ask_stream` trace/clock bound before its `try`, one `except GeneratorExit` emission guarded by an open-invocation flag, a `_invoke_terminal` flag in all three methods guarding every failure emission, `ask_stream`'s `BeforeInvokeEvent` block moved after the INPUT guardrail, a module-level `_emit_terminal` helper (retained task + `asyncio.shield`) used by all ten terminal emissions. Reuses `asyncio.shield`/`asyncio.ensure_future` (stdlib); `EventRegistry.emit` — verified: `navigator_eventbus/lifecycle/registry.py:318`; nothing in ai-parrot shields a lifecycle dispatch (`grep -rn "shield(self.events.emit\|_emit_terminal" packages/ai-parrot/src` empty) | ~75 |
| M6: Webhook redaction | R7 | `WebhookSubscriber` (navigator-eventbus 0.4.1) — verified: `navigator_eventbus/lifecycle/subscribers/webhook.py:38`, `_on_event` at `:116`, body at `:124`; re-exported by `packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py:56` and `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py:21`. No ai-parrot-side redacting webhook exists: Does NOT Exist `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` (`ls packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/` → `__init__.py`, `opentelemetry.py`) | G3, AC27 | one subclass with one overridden method; two import lines switched | ~25 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 2 · deferred 1 · est. new LOC ~168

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
| M5: Failed-turn fields | yes | Fields, the six sites, the unassigned-id rule, the early bindings, the `GeneratorExit` rule, the terminal flag and `_emit_terminal` fixed | — |
| M6: Webhook redaction | yes | Class name, base class, the one overridden method and the two re-export sites fixed | — |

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
  def _invoke_content(
      question: Any, message: Any, text: Optional[str] = None, *, has_text: bool = True
  ) -> dict[str, Optional[str]]:
      """Return the ``question``, ``response`` and ``turn_id`` fields for ``AfterInvokeEvent`` (FEAT-971).

      ``question`` is ``str(question)`` when ``question`` is not None, else None — it never depends
      on ``message``. ``response`` is None when ``has_text`` is False (the client returned no text
      answer before formatting), or when ``message.output`` is not a ``str`` and ``message.response``
      is not a non-empty ``str`` (structured output — never stringified). Otherwise it is ``text``
      whenever ``text`` is a ``str`` — the persisted answer, authoritative even when ``""`` — else
      ``message.response`` when a non-empty string, else ``message.output`` when a non-empty string,
      else None. ``message.to_text`` is never read. ``turn_id`` is ``str(message.turn_id)`` when set.
      Any attribute that is missing or raises yields None for that field; ``message=None`` yields
      ``response=text`` (when ``has_text`` and ``text`` is a ``str``, else None) and ``turn_id=None``
      and keeps ``question``. Never raises.
      """
  ```
  Each method captures `_has_text_answer` as §2 Text-answer capture prescribes (`conversation`
  after `base.py:754`, `ask` beside `base.py:1972`, `ask_stream` before `base.py:2850`) and passes it
  as `has_text=_has_text_answer`. Call sites:
  - `ask`: the emission block (`base.py:2244`–`:2261`) and `return response` (`base.py:2262`) move
    after the `async with llm as client:` block opened at `base.py:1867` (12-space indent, before
    `except asyncio.CancelledError:` at `base.py:2264`) and pass
    `**_invoke_content(question, response, _stored_text, has_text=_has_text_answer)` —
    `_stored_text` already exists (`base.py:2169`).
  - `ask_stream`: the emission block (`base.py:2924`–`:2938`) and the final `yield ai_message`
    (`base.py:2949`) move after the `async with llm as client:` block opened at `base.py:2651` (which
    also encloses the budget scope at `base.py:2665`), at 12-space indent before
    `except asyncio.CancelledError:` (`base.py:2951`); the `_attach_suggestions` block
    (`base.py:2941`–`:2948`) stays inside. It passes
    `**_invoke_content(question, ai_message, full_response or None, has_text=_has_text_answer)` —
    the text `_save_stream_turn` persists (`assistant_response=full_response`, `base.py:2729`; an
    empty stream persists nothing). Before `if _budget_scope is not None and not ai_message.metadata.get(
    "token_budget"):` (`base.py:2887`) add `ai_message.turn_id = _turn_id`.
  - `conversation`: the whole emission block (`_conv_duration_ms = …` + `await self.events.emit(
    AfterInvokeEvent(…))`, `base.py:820`–`:834`) moves after the inner `try/finally` whose `finally`
    closes the LLM (`base.py:859`–`:860`); `return final` (`base.py:858`) moves with it, after the
    emission, at the `try`-body indentation of `base.py:737`. The inline
    `assistant_text=await self._stored_turn_text(final, _plain_answer),` (`base.py:856`) becomes a
    local `_stored_text` computed before `_persist_finalized_turn` and passed both to it and to
    `**_invoke_content(question, final, _stored_text, has_text=_has_text_answer)`.
  The existing reads of `response.to_text` outside the helper (`base.py:837`, `base.py:1972`) are not
  touched; their failure modes and what they persist are unchanged (AC6 is scoped to the helper; a
  structured-only turn's stored text may still be a stringified dict — the event does not carry it).
  All three `AfterInvokeEvent` emissions go through `_emit_terminal` (M5).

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
- **Depends on**: M1–M3, M5, M6.

### Module 6: Webhook redaction
- **Path**: `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` (new),
  `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py`,
  `packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py`
- **Responsibility**: make the `WebhookSubscriber` that ai-parrot exports POST `AfterInvokeEvent` /
  `InvokeFailedEvent` without their content fields; every other event, and every other behaviour
  (signature header, retry, session handling, constructor), is the parent's.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py  (new)
  from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber as _EventbusWebhookSubscriber

  class WebhookSubscriber(_EventbusWebhookSubscriber):
      """``navigator_eventbus`` webhook that never POSTs invoke conversation content (FEAT-971)."""

      async def _on_event(self, event: LifecycleEvent) -> None:
          """POST ``event``; an ``INVOKE_CONTENT_EVENTS`` instance is first copied with its
          ``INVOKE_CONTENT_FIELDS`` it declares set to None (``dataclasses.replace``), then delegated
          to the parent."""
  ```
  `subscribers/__init__.py:21` and `lifecycle/__init__.py:56` import `WebhookSubscriber` from this
  module instead of `navigator_eventbus`; `__all__` is unchanged. `dataclasses.replace` copies
  `event_id`, `timestamp`, `trace_context` (all `init=True` on `LifecycleEvent`), so the payload's
  identity fields are unchanged.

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
  - **Terminal flag (all three methods).** Bind `_invoke_terminal = False` before each method's
    `try` (`conversation` `base.py:597`, `ask` `:1565`, `ask_stream` `:2443`); set it `True`
    immediately before the `AfterInvokeEvent` emit call; wrap each of the six existing
    `InvokeFailedEvent` emissions (and the new `GeneratorExit` one) in `if not _invoke_terminal:`.
    The `raise` (and `ask`'s `self.status`/`_trigger_event` lines) stay unconditional.
  - **Terminal dispatch helper.** New in `base.py`, module level:
    ```python
    _TERMINAL_DISPATCHES: set["asyncio.Task[None]"] = set()

    async def _emit_terminal(events: Any, event: Any) -> None:
        """Dispatch a terminal invoke event to every subscriber even if the caller is cancelled (FEAT-971).

        Runs ``events.emit(event)`` as a task kept in ``_TERMINAL_DISPATCHES`` until done and awaits
        it through ``asyncio.shield``: a cancellation of the caller propagates at once, the dispatch
        completes. Never raises anything but the caller's own cancellation.
        """
    ```
    The three `AfterInvokeEvent` emissions, the six existing `InvokeFailedEvent` emissions and the new
    `GeneratorExit` one call `await _emit_terminal(self.events, <Event>(…))` instead of
    `await self.events.emit(<Event>(…))`. `BeforeInvokeEvent` and every other event keep
    `self.events.emit`.
  - **`ask_stream` `BeforeInvokeEvent` after INPUT.** The block `# FEAT-176: resolve trace context
    and emit BeforeInvokeEvent.` … `)` (`base.py:2496`–`:2511`, minus the two bindings hoisted before
    the `try`) moves after `prompt_for_llm = _input_outcome.content` (`base.py:2529`), the order `ask`
    uses (INPUT at `base.py:1629`–`:1654`, then `BeforeInvokeEvent` at `:1658`–`:1670`). An INPUT-blocked stream then yields its notice and returns with no
    invoke event (Q9).
  - **`ask_stream` caller close.** A local `_invoke_open = False` is bound before the `try` and set to
    `True` right after the (moved) `BeforeInvokeEvent` emission. A new handler
    `except GeneratorExit:` placed between the outer `except asyncio.CancelledError:` (`base.py:2951`)
    and `except Exception as e:` (`base.py:2971`) emits, only when `_invoke_open and not _invoke_terminal`,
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
| `test_invoke_content_never_raises` | M2 | a message whose `response` and `output` attribute reads raise yields `response=None`; `_invoke_content("q", None)` yields `{"question": "q", "response": None, "turn_id": None}`; `_invoke_content(None, None)` yields three `None` values; a non-empty `text` wins over `message.response` |
| `test_after_invoke_response_is_post_guardrail` | M2 | parametrized over `ask` and `conversation`, with an OUTPUT guardrail stub that (a) TRANSFORMs a secret into `[REDACTED]` and (b) BLOCKs: the event's `response` contains the redacted text / the blocked notice, never the original secret, and equals the `assistant_text` passed to `_persist_finalized_turn` |
| `test_stream_event_response_equals_persisted_turn` | M2 | `ask_stream` with history enabled and a final-stage OUTPUT TRANSFORM stub: capture the `ConversationTurn` passed to `_persist_turn_unit`; `event.response == turn.assistant_response == "".join(text chunks)`; the final envelope may carry the transformed text (pins Q8) |
| `test_structured_output_never_on_event` | M2 | helper: `AIMessage(output={"secret": "s3cr3t"}, response=None)` and a DataFrame `output` yield `response=None`, and `has_text=False` yields `response=None` even with a non-empty `text`; end-to-end, parametrized over `ask` (default and a formatter `output_mode`) and `conversation` (whose `get_response` interpolates `output` into its markdown wrapper), with an OUTPUT guardrail that **PASSes**: the client returns that message and `"s3cr3t"` appears in no field of `AfterInvokeEvent.to_dict()` |
| `test_persisted_empty_text_is_authoritative` | M2 | `ask` and `conversation` with an OUTPUT TRANSFORM stub that returns `""`: `assistant_text` passed to `_persist_finalized_turn` is `""` and `AfterInvokeEvent.response == ""` (no fallback to the wrapper or `None`); helper: `_invoke_content("q", msg, "")["response"] == ""` |
| `test_context_exit_failure_emits_only_failed` | M2 | parametrized: `ask` whose client `__aexit__` raises; `ask_stream` whose client `__aexit__` raises; `ask_stream` whose root budget scope's `ledger.close()` raises; plus a cancellation injected during each exit: exactly one terminal event, `InvokeFailedEvent`, no `AfterInvokeEvent`; the exception propagates |
| `test_terminal_dispatch_survives_cancellation` | M5 | two subscribers on `AfterInvokeEvent` and `InvokeFailedEvent`: a blocking one (awaits an `asyncio.Event`) and a recording one; cancel the `ask` task while the dispatch is blocked, release the blocker, drain `_TERMINAL_DISPATCHES`: the recording subscriber received exactly one terminal event (`AfterInvokeEvent`), no `InvokeFailedEvent` was emitted, and the caller saw `CancelledError`. Same for an `InvokeFailedEvent` dispatch interrupted by a second cancellation |
| `test_exported_webhook_redacts_invoke_content` | M6 | in `test_webhook_subscriber.py`, with the stub server: `parrot.core.events.lifecycle.WebhookSubscriber` POSTs `AfterInvokeEvent(question="q", response="r", turn_id="t")` and `InvokeFailedEvent(question="q", turn_id="t")` with `question`/`response` `null`, `turn_id == "t"`, same `event_id`, and a valid `X-Parrot-Signature` over the redacted body; a `BeforeInvokeEvent(question="q")` body still carries `"q"`; `parrot.core.events.lifecycle.WebhookSubscriber is parrot.core.events.lifecycle.subscribers.WebhookSubscriber` |
| `test_stream_turn_id_is_bot_turn_id` | M2 | `ask_stream(turn_id="T-1")` with a stub client whose final `AIMessage` carries a different UUID: the yielded final message, the persisted `ConversationTurn.turn_id` and `AfterInvokeEvent.turn_id` all equal `"T-1"` |
| `test_conversation_llm_close_failure_emits_only_failed` | M5 | `conversation` whose `_llm.close()` raises: exactly one terminal event, `InvokeFailedEvent`; the exception propagates |
| `test_stream_cancel_during_suggestions_emits_only_failed` | M5 | `ask_stream` with inline suggestions whose engine awaits until the consuming task is cancelled: exactly one terminal event, `InvokeFailedEvent(error_type="CancelledError")`, no `AfterInvokeEvent` |
| `test_stream_input_block_emits_no_invoke_event` | M5 | `ask_stream` with an INPUT guardrail that BLOCKs: (a) consumed to exhaustion and (b) `aclose()`d while suspended at the notice — neither emits `BeforeInvokeEvent`, `AfterInvokeEvent` nor `InvokeFailedEvent` (pins Q9) |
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
- packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py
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
- [ ] **AC6** — `_invoke_content` never raises: a message whose `response`/`output` reads raise yields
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
- [ ] **AC16** — `AfterInvokeEvent.response` equals the text the turn persisted. In `ask` and
      `conversation` that is the text after the OUTPUT guardrails (TRANSFORM → redacted, BLOCK → the
      blocked notice; never the original); `conversation` emits after `get_response`,
      `_persist_finalized_turn` and `_llm.close()`. In `ask_stream` it is the streamed text stored by
      `_save_stream_turn` (Q8).
- [ ] **AC17** — Every LLM invocation emits exactly one terminal event (`AfterInvokeEvent` xor
      `InvokeFailedEvent`); a `conversation` whose finalization or LLM close raises, and an
      `ask_stream` cancelled during inline suggestions, emit only `InvokeFailedEvent`. A deterministic
      slash-command reply and an INPUT-blocked request emit no invoke event.
- [ ] **AC18** — `ask_stream` closed by the caller (`aclose()`) after `BeforeInvokeEvent` and before
      `AfterInvokeEvent` emits one `InvokeFailedEvent(error_type="GeneratorExit")` with `question` and
      `turn_id`, and `GeneratorExit` still propagates; a client error absorbed into the fallback message
      emits `AfterInvokeEvent` (not `InvokeFailedEvent`).
- [ ] **AC19** — An `ask_stream` failure before `BeforeInvokeEvent` emits `InvokeFailedEvent` and
      re-raises the original exception, never `UnboundLocalError`.
- [ ] **AC20** — `LedgerEvent.from_lifecycle(BeforeInvokeEvent(question=…))` still stores `question`.
- [ ] **AC21** — A message with structured `output` and no text `response` yields
      `AfterInvokeEvent.response=None`; no stringified dict/DataFrame reaches the event.
- [ ] **AC22** — In `ask_stream`, the final message, the persisted turn and `AfterInvokeEvent` all carry
      the bot's `_turn_id` (the caller's `turn_id=` when given), even when the client minted another.
- [ ] **AC23** — `ask_stream` emits `BeforeInvokeEvent` only after the INPUT guardrail passed; an
      INPUT-blocked stream emits no invoke event whether it is exhausted or closed at the notice.
- [ ] **AC24** — No `InvokeFailedEvent` is emitted after `AfterInvokeEvent` for the same invocation
      (`_invoke_terminal` guards all failure emissions in `conversation`, `ask`, `ask_stream`).
- [ ] **AC25** — A turn whose client returned only structured output yields `AfterInvokeEvent.response
      = None` in every method and output mode, even with an OUTPUT guardrail that passes; this is the
      one deliberate exception to AC16.
- [ ] **AC26** — A cancellation of the caller during a terminal-event dispatch does not truncate it:
      every subscriber receives exactly one terminal event, and the cancellation still propagates.
- [ ] **AC27** — The `WebhookSubscriber` exported by `parrot.core.events.lifecycle` (and
      `.subscribers`) POSTs `AfterInvokeEvent`/`InvokeFailedEvent` with `question`/`response` `null`
      and `turn_id` intact; other events' bodies are unchanged.
- [ ] **AC28** — A persisted answer of `""` (TRANSFORM to empty) is the event's `response` (`""`),
      not a fallback; `ask` and `ask_stream` emit `AfterInvokeEvent` only after their
      `async with llm` (and budget-scope) exits completed, and a failure or cancellation in those exits
      emits only `InvokeFailedEvent`.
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
from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber   # verified: packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py:56 (navigator-eventbus 0.4.1)
from parrot.core.events.lifecycle import WebhookSubscriber      # verified: __all__ packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py:105 (rebound to the M6 subclass)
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
#                 finally: await self._llm.close()                                       # lines 859-860 (failure → except Exception at 882)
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
#                 if _input_outcome.blocked: yield <notice>; return  (AFTER BeforeInvokeEvent)  # lines 2524-2528
#                 llm_kwargs["turn_id"] = _turn_id   # forwarded, but OpenAIBaseClient ignores it  # line 2697
#                 async def _save_stream_turn(…): ConversationTurn(turn_id=_turn_id, assistant_response=full_response)  # lines 2713, 2726, 2729
#                   # comment 2739-2741: what is stored is what was STREAMED (FEAT-886)
#                 await _save_stream_turn(…)       # line 2842 — BEFORE the final OUTPUT pipeline
#                 if _budget_scope is not None and not ai_message.metadata.get("token_budget"):  # line 2887
#                 ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")  # line 2909
#                 _attach = self._attach_suggestions(…); … ai_message = await _attach   # lines 2941-2948
#                 yield ai_message                                                       # line 2949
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
#   async def _attach_suggestions(self, question, response, *, output_mode, user_id=None, session_id=None) -> AIMessage:  # line 5473
#       # try at 5483 / except Exception at 5506 — a CancelledError propagates
#
# packages/ai-parrot/src/parrot/clients/openai_base.py
#   async def ask_stream(self, prompt, …, **kwargs) -> AsyncIterator[str | AIMessage]:   # line 1256
#       turn_id = str(uuid.uuid4())          # line 1298 — a forwarded turn_id kwarg is ignored
#       … AIMessage(…, turn_id=turn_id, …)   # line 1576
#
# packages/ai-parrot/src/parrot/models/responses.py
#   AIMessage.to_text: response → str output → dict["content"] → DataFrame.to_string() → str(output)   # lines 263-280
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
| `INVOKE_CONTENT_FIELDS` + `INVOKE_CONTENT_EVENTS` | ai-parrot `WebhookSubscriber._on_event` | `dataclasses.replace` before delegating | `navigator_eventbus/lifecycle/subscribers/webhook.py:116` |
| `_emit_terminal` | `EventRegistry.emit` | retained task + `asyncio.shield` | `navigator_eventbus/lifecycle/registry.py:318` |
| `INVOKE_CONTENT_FIELDS` + `INVOKE_CONTENT_EVENTS` | `LedgerEvent.from_lifecycle` | class-scoped key removal | `autonomous/ledger.py:139` (ledger already imports from `parrot.core.events.lifecycle`, `ledger.py:40`) |

### Does NOT Exist (Anti-Hallucination)

- ~~`AfterInvokeEvent.question` / `.response` / `.turn_id` / `.data`~~ — none exists today; this
  feature adds the first three and never adds `data`.
- ~~`_invoke_content`~~, ~~`INVOKE_CONTENT_FIELDS`~~, ~~`INVOKE_CONTENT_EVENTS`~~, ~~`_invoke_open`~~,
  ~~`_invoke_terminal`~~, ~~`_has_text_answer`~~, ~~`_emit_terminal`~~, ~~`_TERMINAL_DISPATCHES`~~,
  ~~`packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py`~~ — added by this
  feature.
- ~~a redacting or event-filtering hook in `navigator_eventbus`'s `WebhookSubscriber`~~ — its
  `_on_event` always POSTs `json.dumps(event.to_dict())` (`webhook.py:116`–`:129`); its constructor
  takes only `url`, `secret`, `event_classes`, `max_attempts`, `timeout_seconds`, `forward_to_bus`
  (`webhook.py:52`–`:61`).
- ~~cancellation-safe dispatch in `EventRegistry.emit`~~ — it awaits each subscriber in turn and
  catches only `Exception` (`registry.py:347`–`:350`).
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

Verified against: `789b14d6a9` (`origin/dev`, FEAT-970 merged); rev 0.4 re-checked on `dcc7ce65e0` and rev 0.5 on `f74aa44732` (no code change in `bots/`, `clients/`, `core/events/`, `observability/`, `models/`, `memory/`, `autonomous/` since `789b14d6a9`; navigator-eventbus 0.4.1). Counts are `grep -cF` of the anchor
text (substring matches included).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None  # FEAT-710: per-session correlation` | `invoke.py:57` | 1 |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None` (the one inside `InvokeFailedEvent`) | `invoke.py:84` | 3 (lines 30, 57, 84 — edit the third) |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `class InvokeFailedEvent(LifecycleEvent):` (append `INVOKE_CONTENT_EVENTS` after this class body, end of module) | `invoke.py:61` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                    # FEAT-176: emit AfterInvokeEvent on success.` … `                    )` — the `conversation` emission block, preceded by `AfterInvokeEvent(` at `base.py:823` | `base.py:820`–`:834` | `method="conversation",` 5 (1 with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        assistant_text=await self._stored_turn_text(final, _plain_answer),` | `base.py:856` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                    return final` — removed here; re-added (12-space indent) after the `AfterInvokeEvent` emission that follows the inner `finally` | `base.py:858` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                await self._llm.close()` (end of `conversation`'s inner `try/finally`; the moved emission block + `return final` go after it) | `base.py:860` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                # FEAT-176: emit AfterInvokeEvent on success.` … `                )` — the `ask` emission block (preceded by `AfterInvokeEvent(` at `base.py:2248`), plus `                return response` (`base.py:2262`); both move after the `async with llm as client:` block opened at `base.py:1867`, before `except asyncio.CancelledError:` (`base.py:2264`) | `base.py:2244`–`:2262` | `# FEAT-176: emit AfterInvokeEvent on success.` 3 (the second, 16-space); `                return response` 2 (`:1111`, `:2262` — the second) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                    response = await self.execute_llm_call(client, "ask", **llm_kwargs)` — `conversation`'s `_has_text_answer` capture | `base.py:754` | 2 (`:754`, `:1937`; the 16-space `:1092` is another method) — the first (`:1937` is in `ask` and not edited) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                _plain_answer = response.to_text if isinstance(response.output, str) or response.response else None` — `ask`'s `_has_text_answer` | `base.py:1972` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert before) | `                    if ai_message is None:` — `ask_stream`'s `_has_text_answer` | `base.py:2850` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `_skill_direct_response: ContextVar[Optional[str]] = ContextVar("_skill_direct_response", default=None)` — module-level `_TERMINAL_DISPATCHES`, `_emit_terminal`, `_invoke_content` | `base.py:169` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `await self.events.emit(` → `await _emit_terminal(self.events, ` at the ten terminal sites only (3 `AfterInvokeEvent`, 6 `InvokeFailedEvent`, 1 new) | `base.py:822`, `:866`, `:886`, `:2247`, `:2268`, `:2290`, `:2926`, `:2955`, `:2975` | 12 (`:568`, `:1659`, `:2500` are `BeforeInvokeEvent` — not edited) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                    # FEAT-176: emit AfterInvokeEvent on success.` … `                    )` — the `ask_stream` emission block, preceded by `AfterInvokeEvent(` at `base.py:2927` (was 2919 before FEAT-970); moves to just before `yield ai_message` | `base.py:2924`–`:2938` | `# FEAT-176: emit AfterInvokeEvent on success.` 3 (`:820`, `:2244`, `:2924`) — the third |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `                    yield ai_message` — re-added at 12-space indent after the moved `AfterInvokeEvent` block, after the `async with llm as client:` block opened at `base.py:2651` (which encloses the budget scope at `:2665`), before `except asyncio.CancelledError:` (`base.py:2951`) | `base.py:2949` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert before: `ai_message.turn_id = _turn_id`) | `                    if _budget_scope is not None and not ai_message.metadata.get("token_budget"):` | `base.py:2887` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                InvokeFailedEvent(` (16 spaces; the 20-space form of rev 0.2 does not exist) | `base.py:867`, `:887`, `:2269`, `:2291`, `:2956`, `:2976` | 6 (all are edited) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert before) | `        try:` preceded by `        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early` — bind `_invoke_terminal` in `conversation`, `ask` and `ask_stream`; `ask_stream` also binds `_turn_id`, `_trace_ctx_stream`, `_stream_started_ms`, `_invoke_open` | `base.py:597`, `:1565`, `:2443` | context line 4 (`base.py:596`, `:964`, `:1564`, `:2442`) — edit the 1st, 3rd and 4th (`:964` is another method) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (remove) | `            _trace_ctx_stream = trace_context or TraceContext.new_root()` | `base.py:2497` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (remove) | `            _stream_started_ms = time.perf_counter()` | `base.py:2499` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (move) | `            # FEAT-176: resolve trace context and emit BeforeInvokeEvent.` … `            )` — the `ask_stream` `BeforeInvokeEvent` block (minus the two hoisted bindings); `_invoke_open = True` goes right after its emit call | `base.py:2496`–`:2511` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `            prompt_for_llm = _input_outcome.content` (the `ask_stream` one; the moved `BeforeInvokeEvent` block goes after it) | `base.py:2529` | 3 (`:1033`, `:1654`, `:2529`) — the third |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert between) | `        except asyncio.CancelledError:` (the `ask_stream` one) and `        except Exception as e:` | `base.py:2951`, `:2971` | 4 (`:862`, `:1147`, `:2264`, `:2951` — edit after the fourth) |
| `packages/ai-parrot/src/parrot/observability/fanout.py` | MODIFY | `FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})` | `fanout.py:28` | 1 |
| `packages/ai-parrot-server/src/parrot/autonomous/ledger.py` | MODIFY | `        d = evt.to_dict()` | `ledger.py:139` | 1 |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` | CREATE | — (absent: directory holds `__init__.py`, `opentelemetry.py`) | — | — |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py` | MODIFY | `from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber` | `subscribers/__init__.py:21` | 1 |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py` | MODIFY | `from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber` | `lifecycle/__init__.py:56` | 1 |
| `packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py` | MODIFY | `class TestWebhookSubscriber:` (add the M6 test; this file imports the `navigator_eventbus` class at `:19` for its existing tests — leave those) | `test_webhook_subscriber.py:82` | 1 |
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
  storing questions and responses. Inside this repository the three such exporters are covered (M3:
  fan-out, ledger; M6: the exported `WebhookSubscriber`); hosts are told in the docs page.
- **Webhook imported from `navigator_eventbus` directly.** The redaction lives in the ai-parrot
  subclass. A host that imports `navigator_eventbus.lifecycle.subscribers.webhook.WebhookSubscriber`
  itself bypasses it and will POST the new fields; §10 tells hosts to import the ai-parrot one. A
  redaction hook in navigator-eventbus would remove the need for the subclass; that is a change to
  another repository, not a dependency of this feature.
- **Commit point under cancellation.** A cancellation that lands while the shielded
  `AfterInvokeEvent` dispatch runs reaches the caller as `CancelledError` while subscribers record a
  success. That is the only consistent outcome once the event has started to reach subscribers (a
  second, failed, terminal would break AC17); the turn is already persisted at that point.
- **`_TERMINAL_DISPATCHES` at shutdown.** Retained dispatch tasks finish on the running loop; a
  process that stops the loop mid-dispatch loses them like any other pending task.
- **`forward_to_bus` subscriptions.** A host that subscribes `AfterInvokeEvent` with
  `forward_to_bus=True` and its own serializer forwards the new fields unless that serializer drops
  them. The built-in fan-out does drop them.
- **Response size.** A long answer is held once more in memory for the life of the event. No cap.
- **`response` is the text only.** A structured-only answer yields `None` (decided on the message as
  the client returned it, AC25); a text answer wrapped by a formatter yields the persisted plain
  answer, falling back to `message.response`/`message.output` strings.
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
- **Final OUTPUT verdict in `ask_stream`.** The chunks already yielded were filtered by the
  OUTPUT_STREAM guardrails and are what history stores (FEAT-886, `base.py:2739`–`:2741`). The event
  carries that streamed text, not the post-pipeline envelope, so a final-stage TRANSFORM/BLOCK changes
  the envelope but not the event (Q8). The text is the same one already in conversation history and
  in the caller's hands; it never leaves the process (M3).
- **Structured output.** `response` is `None` for a structured answer with no text beside it; the
  data never travels on the event (Non-Goals). `to_text` is not used because it stringifies data the
  OUTPUT pipeline never scanned.
- **Stream final envelope `turn_id`.** Stamping `_turn_id` on the final `AIMessage` changes the id a
  stream consumer sees for OpenAI-family clients from the client's random UUID to the bot's (the
  caller's, when given) — the id the turn is persisted under. Consumers that correlated by the old
  random id had nothing to correlate it with.
- **`ask_stream` `BeforeInvokeEvent` ordering.** After the move, a failure inside the INPUT pipeline
  emits `InvokeFailedEvent` without a preceding `BeforeInvokeEvent`, exactly as `ask` already does.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: afterinvoke-event-response
entries:
  - id: invoke-content-stays-in-process
    statement: The question and response carried by AfterInvokeEvent (and the question on InvokeFailedEvent) are visible to in-process subscribers only; no exporter ai-parrot ships — the usage fan-out, the autonomous ledger and the exported WebhookSubscriber — publishes, posts or stores them.
    relation: requires
    about: [bots, server]
    targets: ["file:packages/ai-parrot/src/parrot/observability/fanout.py", "file:packages/ai-parrot-server/src/parrot/autonomous/ledger.py", "file:packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py"]
    contradicts: []
    supersedes: []
    rationale: The bus payload is usage accounting consumed outside the process; adding conversation content there would publish it to consumers that never asked for it.
    rejected_alternatives: ["forward the content on the bus", "a per-agent opt-in switch", "carry the structured data of the turn on the event"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec.
- **Module dependency graph**: M2 → M1; M3 → M1; M6 → M1; M5 → M1, M2; M4 → M1–M3, M5, M6. M2, M3 and M6 can run
  concurrently after M1.
- **Shared files**: `bots/base.py` and `invoke.py` by M1/M2 and M5; M5 runs after M2.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none pending. FEAT-968/969 and FEAT-970 (PR #2276) are already in
  `origin/dev` (`789b14d6a9`) and the §6 anchors include their shifts; branch from the current
  `origin/dev` and re-run the anchors in `/sdd-task`.

---

## Consequences

<!-- decision-audit: input_digest=sha256:431a290deecdf62be0939727b44e144991e99bda0068468288e5a03ec6ff8692 evaluation_digest=sha256:93fd1cb8e641c973f1f2ee9c8990119cafe3ccd2de2e90ba6242fdf367f14f1b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: audit, lifecycle-events, observability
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
      "audit",
      "lifecycle-events",
      "observability"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:93fd1cb8e641c973f1f2ee9c8990119cafe3ccd2de2e90ba6242fdf367f14f1b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:431a290deecdf62be0939727b44e144991e99bda0068468288e5a03ec6ff8692",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:1f0d41278f38e9604432e7272c9b3648e56005881374cf6103282621c4157c58",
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
- [x] **Q3** — Deterministic slash-command replies (`/skills` listing, `_build_direct_skill_response`,
  `base.py:1594`/`:2461`) emit no lifecycle event today. Should they emit `BeforeInvokeEvent` +
  `AfterInvokeEvent`? Recommended: no, keep them event-free (Non-Goal, pinned by
  `test_direct_skill_reply_emits_no_invoke_event`) because they make no LLM call, cost zero tokens and
  are not persisted to history, so counting them would inflate the FEAT-36 M8 quotas and add turns to
  the audit log that the conversation history does not have. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q4** — When `ask_stream` absorbs an LLM/client error (or a stream block / budget exhaustion)
  into a fallback `AIMessage` (`finish_reason="error"|"blocked"`), should the turn emit
  `InvokeFailedEvent` or `AfterInvokeEvent`? Recommended: keep `AfterInvokeEvent` (current behaviour)
  because the caller did receive a final envelope with the partial text, the tokens of the partial
  answer were spent and must reach the quota subscriber, and switching would need a second
  terminal-event path plus a `response` on `InvokeFailedEvent` (a Non-Goal). A status field to tell
  them apart is deferred. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q5** — Which text is `AfterInvokeEvent.response`: the persisted plain answer with the OUTPUT
  verdict applied (`_stored_turn_text`), or the presentation wrapper in `message.response`
  (`get_response`'s "Question/Answer/Sources" markdown in `conversation`, a formatter's wrapped string
  in `ask`)? Recommended: the persisted plain answer, falling back to `message.response` /
  `message.output` (string only; `None` for structured output), because the wrapper echoes the
  question inside the answer and the audit log should equal what the conversation history stores;
  both are post-guardrail. *(rev 0.4: fallback no longer ends in `to_text` — Codex round 2, R2-2;
  the recommendation itself is unchanged.)* — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q6** — Today `ask_stream` closed by the caller (`aclose()` → `GeneratorExit`) emits no terminal
  event. Should it emit `InvokeFailedEvent(error_type="GeneratorExit", error_message="Closed by
  caller")`? Recommended: yes, only between `BeforeInvokeEvent` and `AfterInvokeEvent`, because
  otherwise a client disconnect leaves an invocation with a `BeforeInvokeEvent` and no terminal event
  — the audit and the quota subscriber would never close that turn, while the partial turn is
  already persisted with an error state (`base.py:2814`). — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q8** — In `ask_stream`, what is `AfterInvokeEvent.response`: the streamed text that
  `_save_stream_turn` persists (`full_response`, already filtered by the OUTPUT_STREAM guardrails), the
  post-final-OUTPUT envelope text, or should persistence change to save the post-OUTPUT text (Codex
  round 2)? Recommended: the persisted streamed text, because FEAT-886 deliberately made the streamed
  text authoritative for history (`base.py:2739`–`:2741`), the caller already holds those chunks, the
  audit must equal history (the Q5 principle), and changing what streams persist is a separate
  history-contract change outside this feature. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q9** — An INPUT-guardrail-blocked `ask_stream` emits `BeforeInvokeEvent` and then returns with
  no terminal event (`base.py:2500` then `:2524`). Move its `BeforeInvokeEvent` after the INPUT block
  (no invoke event for a blocked request, like `ask`), or keep it and add a terminal event for the
  block? Recommended: move it, because `ask` already returns before `BeforeInvokeEvent` on a block
  (`base.py:1637` vs `:1658`), no LLM is called and no tokens are spent, and the outcome then no
  longer depends on whether the consumer exhausts or closes the notice. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**
- [x] **Q7** — Should `BeforeInvokeEvent.question` (512 characters) also be removed from the
  autonomous ledger's `event_data`? Recommended: no, not in this feature, because G3 promises the
  ledger stores exactly what it does today and removing it is a compatibility change for ledger
  readers; if wanted, it is a separate change with its own G3 wording. — *Owner: Juan / Jesus Lara*
  **Resolved 2026-12-04 (Juan): recommendation accepted.**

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

Summary (round 1): **7** confirmed · **0** rejected · **1** escalated (finding 2: gap confirmed, behaviour sent to Q3).

> Model: Codex review round 2, 2026-12-04 · Status: done (review of rev 0.3 on `dcc7ce65e0`, verdict
> "NO APROBABLE", 5 findings: 1 blocker, 4 major; each re-verified against the code)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R2-1 | Stream persists `full_response` before the final OUTPUT (`base.py:2842` < `:2909`), so the event (post-pipeline) ≠ history, and the test observes `_persist_finalized_turn`, which the stream never calls; fix: run OUTPUT before the save and share one text (blocker) | CONFIRM (gap) → ESCALATE (fix) | Gap true: `_save_stream_turn` (`base.py:2713`) stores `full_response` via `_persist_turn_unit`, and `base.py:2739`–`:2741` says the streamed text stays authoritative by design (FEAT-886). The proposed fix changes the history contract, so the spec instead makes the stream event carry the persisted streamed text and asks the owner (Q8) | G2; Non-Goals; §2 value table; M2 `ask_stream` call (`text=full_response`); test `test_stream_event_response_equals_persisted_turn` (captures the real `ConversationTurn`); stream removed from `test_after_invoke_response_is_post_guardrail`; AC16; §7; Q8 |
| R2-2 | `to_text` fallback stringifies structured `output` that OUTPUT skips (`abstract.py:3783`, `responses.py:263`) (major) | CONFIRM | `to_text` returns `str(dict)` / `DataFrame.to_string()`; the pipeline returns early for structured output without text; contradicts the "no structured data" non-goal | G4; §2 value table; M2 docstring (structured gate, `to_text` never read); `test_structured_output_never_on_event`; AC21; §7 |
| R2-3 | Success can still be followed by failure: `conversation`'s `finally: await self._llm.close()` (`base.py:859`–`:860`) and `ask_stream`'s awaited suggestions (`base.py:2941`–`:2948`; `_attach_suggestions` catches `Exception` only, `abstract.py:5506`) (major) | CONFIRM | Both run after the planned/current emission and their failure reaches the outer handlers, which emit `InvokeFailedEvent` | §2 Emission point + Terminal-event rule (`_invoke_terminal`); M2 moves (`conversation` after the inner `finally`, `ask_stream` before `yield ai_message`); M5 terminal flag; tests `test_conversation_llm_close_failure_emits_only_failed`, `test_stream_cancel_during_suggestions_emits_only_failed`; AC17, AC24; Edit Sites |
| R2-4 | INPUT-blocked stream: `BeforeInvokeEvent` (`base.py:2500`) then notice + `return` (`:2524`–`:2528`) with no terminal; outcome depends on exhaust vs close (major) | CONFIRM | Verified; `ask` runs INPUT before `BeforeInvokeEvent` (`base.py:1629`–`:1670`). Moving the stream's emission is a behaviour change, applied as recommended and asked (Q9) | Non-Goals; §2 Terminal-event rule; M5 move; `test_stream_input_block_emits_no_invoke_event`; AC23; §7; Edit Sites; Q9 |
| R2-5 | Stream event `turn_id` may differ from the persisted turn: `OpenAIBaseClient.ask_stream` mints its own UUID (`openai_base.py:1298`, `:1576`) despite the forwarded `_turn_id` (`base.py:2697`); persistence uses `_turn_id` (`base.py:2726`) (major) | CONFIRM | Verified: the client takes `**kwargs` and ignores `turn_id`; `ask_stream`, unlike `ask` (`base.py:1996`) and `conversation` (`:774`), never stamps the final message | G2; Non-Goals (client fix out of scope); §2 Turn id; M2 stamp `ai_message.turn_id = _turn_id`; `test_stream_turn_id_is_bot_turn_id`; AC22; §7; Edit Sites |

Summary (round 2): **4** confirmed · **0** rejected · **1** escalated (R2-1: gap confirmed, fix choice sent to Q8).
> Model: Codex review round 3, 2026-12-04 · Status: done (review of rev 0.4 on `bda653d500`, verdict
> "NO APROBABLE", 5 findings: 1 blocker, 3 major, 1 minor; each re-verified on `f74aa44732`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R3-1 | Structured-only output still leaks in `conversation`: `_plain_answer = response.to_text` (`base.py:837`) stringifies it and `get_response` interpolates `output` into `response.response` (`abstract.py:5543`, `:5634`), so the helper sees text; capture the text-answer fact before formatting (blocker) | CONFIRM | Verified; `ask` has the same hole through formatter modes (`base.py:2149`–`:2151` rewrite `output`/`response`). `_stored_turn_text` scans `str(dict)` but a PASS keeps it | §2 value table + Text-answer capture; M2 `has_text=`, three capture sites; `test_structured_output_never_on_event` (PASS guardrail, `conversation` + `ask` modes); AC25 (explicit exception to AC16); Edit Sites |
| R3-2 | Success still emitted inside contexts whose exit can fail: `ask` inside `async with llm` (`base.py:1867`; `__aexit__` awaits `session.close()`, `clients/base.py:1334`), `ask_stream` inside `async with llm` + budget scope (`base.py:2651`, `:2665`; root exit awaits `ledger.close()`/`mark_closed`, `budget_scope.py:90`) (major) | CONFIRM | Verified; `conversation` was already moved past its `finally` in rev 0.4 | G2; §2 Emission point; M2 moves (`ask` emission + `return`, `ask_stream` emission + final `yield` after the outer `async with`); `test_context_exit_failure_emits_only_failed`; AC28; Edit Sites |
| R3-3 | Terminal flag + sequential `EventRegistry.emit` (catches `Exception` only, `registry.py:347`–`:350`): a cancellation mid-dispatch leaves later subscribers without any terminal event (major) | CONFIRM | Verified in navigator-eventbus 0.4.1 (installed copy identical to source) | G5 (success commit point); §2 Terminal-event rule; M5 `_emit_terminal` (retained task + `asyncio.shield`) for all ten terminal emissions; `test_terminal_dispatch_survives_cancellation`; AC26; §7 |
| R3-4 | The exported `WebhookSubscriber` POSTs `event.to_dict()` of every event by default (`webhook.py:70`, `:124`; re-exported at `lifecycle/__init__.py:56`) — content would leave the process (major, data exposure) | CONFIRM — closed | Verified. Closed in this feature, not deferred: ai-parrot's exported `WebhookSubscriber` becomes a subclass that nulls the content fields of After/Failed before the parent posts | G3; §2 exporters; new M6; Decisions entry (statement + target); `test_exported_webhook_redacts_invoke_content`; AC27; Validation Contract; §7 (direct `navigator_eventbus` import is a host choice, documented); §10 |
| R3-5 | An empty persisted text (`""` after TRANSFORM, `abstract.py:3946`; kept because persistence tests `is not None`, `memory/abstract.py:236`) loses priority and the event falls back (minor) | CONFIRM | Verified | §2 value table; M2 docstring (`text` authoritative whenever it is a `str`); `test_persisted_empty_text_is_authoritative`; AC28 |

Summary (round 3): **5** confirmed · **0** rejected · **0** escalated.
Summary (all rounds): **16** confirmed · **0** rejected · **2** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/architecture/10-observability.md` — update: `AfterInvokeEvent` carries `question`,
    `response` and `turn_id`; they reach in-process subscribers; the usage fan-out and the autonomous
    ledger drop `question` and `response` (the ledger only for `AfterInvokeEvent`/`InvokeFailedEvent`;
    `BeforeInvokeEvent.question` is stored as before); `response` is the persisted answer
    (post-OUTPUT in `ask`/`conversation`, the streamed text in `ask_stream`) and `None` for
    structured output; `turn_id` is always the bot's persisted turn id; the terminal-event rule (exactly one of After/Failed per LLM invocation, absorbed stream
    errors are `AfterInvokeEvent`, caller close is `InvokeFailedEvent(error_type="GeneratorExit")`,
    slash-command replies emit nothing, terminal events reach every subscriber even under
    cancellation); why `TurnCompletedEvent` is not the audit event; the exported
    `parrot.core.events.lifecycle.WebhookSubscriber` posts the invoke content fields as `null` — import
    it from there, not from `navigator_eventbus`, whose class posts them; a host that serializes whole
    events must drop the fields or accept storing them; a short example of a subscriber that writes a
    turn log.
- **API modules**:
  - `parrot.core.events.lifecycle.events.invoke`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Q1 confirmed; `InvokeFailedEvent` gains `question` and `turn_id` (M5) |
| 0.3 | 2026-12-04 | Juan (Claude) | Codex review findings addressed: `conversation` emits after guardrails + persist (post-redaction `response`, one terminal event); direct skill replies scoped out (Q3); `ask_stream` early bindings hoisted before `try`; absorbed stream errors stay `AfterInvokeEvent` (Q4); `GeneratorExit` emits `InvokeFailedEvent` (Q6); ledger redaction scoped to After/InvokeFailed (`INVOKE_CONTENT_EVENTS`, Q7); helper contract/AC6 fixed; `TurnCompletedEvent` documented; anchors re-verified on `789b14d6a9` (FEAT-970 shift +8); est. LOC ~61 → ~95 |
| 0.4 | 2026-12-04 | Juan (Claude) | Codex review round 2 addressed: stream event carries the persisted streamed text (Q8); `response` never stringifies structured output (no `to_text`); `conversation` emits after `_llm.close()`, `ask_stream` after inline suggestions, `_invoke_terminal` flag guards every failure emission; `ask_stream` `BeforeInvokeEvent` moved after the INPUT guardrail (Q9); `ask_stream` stamps `_turn_id` on the final message; 7 new tests, AC21–AC24; anchors re-checked on `dcc7ce65e0`; est. LOC ~95 → ~118 |
| 0.5 | 2026-12-04 | Juan (Claude) | Codex round 3 addressed; Q3–Q9 resolved (recommendations accepted); approved |
