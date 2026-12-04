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
  turn id, on every successful `ask`, `ask_stream` and `conversation` invocation.
- **G2** — An in-process subscriber can write a complete turn log from `AfterInvokeEvent` alone.
- **G3** — Nothing that leaves the process today starts carrying conversation content: the usage
  fan-out to the event bus and the autonomous ledger keep publishing and storing exactly what they
  do now, plus the turn id.
- **G4** — Building the fields never fails a turn.
- **G5** — `InvokeFailedEvent` carries the full question and the turn id, so a subscriber can log a
  failed or cancelled turn with its prompt.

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

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:e2f2d4a9c2afac93f28b0c2117f25a49261147818a102fd5e4a521f4a619ce77 evaluation_digest=sha256:64eb5f747b336ad0c7d338b94e5fbc5de2dc0ec164cb6cf3e2912cfae0048a03 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`AfterInvokeEvent` gains three optional fields, all strings:

| Field | Value |
|---|---|
| `question` | the `question` argument of the invocation, complete |
| `response` | the response text: `message.response` when it is a non-empty string, else `message.to_text` |
| `turn_id` | `str(message.turn_id)` when the message has one |

The three emission sites in `BaseBot` (`conversation`, `ask`, `ask_stream`) fill them through one
module-level helper that never raises: any failure to read the message yields `None` for that field.

`question` and `response` are conversation content. They are named in one constant,
`INVOKE_CONTENT_FIELDS`, and the two places that serialize whole events drop them:

- the usage fan-out (`observability/fanout.py`) adds them to its forward denylist;
- the autonomous ledger (`autonomous/ledger.py`) removes them from `event_data` before it is stored.

`turn_id` is an identifier, not content, and is forwarded and stored.

`InvokeFailedEvent` gains `question` and `turn_id` with the same meaning, at its six emission sites
(error and cancellation in `conversation`, `ask` and `ask_stream`). `turn_id` is the id assigned to
the turn when the failure happened after it was assigned, else `None`. The same redaction applies:
`question` is dropped by both exporters, `turn_id` is kept.

### Component Diagram

```
BaseBot.conversation / ask / ask_stream
        │  _invoke_content(question, message) ─→ {question, response, turn_id}
        ▼
AfterInvokeEvent(question, response, turn_id, …)
        ├─ in-process subscribers ───────────── see all three fields
        ├─ fan-out to EventBus (redact_usage_event) ── drops question, response
        └─ LedgerEvent.from_lifecycle ───────── drops question, response
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AfterInvokeEvent` | modified | three optional fields with `None` defaults; positional order unchanged for existing fields |
| `BaseBot.conversation` / `ask` / `ask_stream` | modified | pass the three fields at the existing emission |
| `InvokeFailedEvent` | modified | two optional fields with `None` defaults |
| the six `InvokeFailedEvent` emissions in `BaseBot` | modified | pass `question` and `turn_id` |
| `FORWARD_DENYLIST` | modified | gains the content field names |
| `LedgerEvent.from_lifecycle` | modified | strips the content fields from `event_data` |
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
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Event fields | R6 | `AfterInvokeEvent` — verified: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:34` | G1, AC1 | three dataclass fields, one constant | ~8 |
| M2: Emission | R7 | the three emission sites — verified: `packages/ai-parrot/src/parrot/bots/base.py:823`, `packages/ai-parrot/src/parrot/bots/base.py:2248`, `packages/ai-parrot/src/parrot/bots/base.py:2919`; `AIMessage.to_text` — verified: `packages/ai-parrot/src/parrot/models/responses.py:263`. Nothing extracts turn content for an event: Does NOT Exist `_invoke_content` (query: `grep -n "_invoke_content" packages/ai-parrot/src/parrot/bots/base.py`) | G1, G2, G4, AC2–AC6 | 1 module-level function, 3 call sites | ~25 |
| M3: Exporter redaction | R6 | `FORWARD_DENYLIST` — verified: `packages/ai-parrot/src/parrot/observability/fanout.py:28`; `LedgerEvent.from_lifecycle` — verified: `packages/ai-parrot-server/src/parrot/autonomous/ledger.py:139` | G3, AC7–AC9 | one denylist union, one dict filter | ~6 |
| M4: Documentation | R6 | `wiki/architecture/10-observability.md` exists | §10 | one section | ~0 |
| M5: Failed-turn fields | R6 | `InvokeFailedEvent` — verified: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:61`; its six emissions — verified: `packages/ai-parrot/src/parrot/bots/base.py:867`, `packages/ai-parrot/src/parrot/bots/base.py:887`, `packages/ai-parrot/src/parrot/bots/base.py:2269`, `packages/ai-parrot/src/parrot/bots/base.py:2291`, `packages/ai-parrot/src/parrot/bots/base.py:2948`, `packages/ai-parrot/src/parrot/bots/base.py:2968` | G5, AC13–AC15 | two dataclass fields, two keyword arguments at six sites, one local initialised per method | ~22 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 1 · deferred 1 · est. new LOC ~61

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Event fields | yes | Field names, types, defaults and the constant fixed in §2 | — |
| M2: Emission | yes | Helper signature, the value rule per field and the three sites fixed | — |
| M3: Exporter redaction | yes | Both edit sites and the exact keys fixed | — |
| M4: Documentation | yes | Page and required content fixed in §10 | — |
| M5: Failed-turn fields | yes | Fields, the six sites and the unassigned-id rule fixed | — |

### Module 1: Event fields
- **Path**: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py`
- **Responsibility**: declare the three fields on `AfterInvokeEvent` (after `session_id`, with their
  docstring lines) and the `INVOKE_CONTENT_FIELDS` constant.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**: see §2 Data Models and New Public Interfaces.

### Module 2: Emission
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: fill the three fields at each `AfterInvokeEvent` emission.
- **Depends on**: M1.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/bots/base.py  (modifies; new module-level function)
  def _invoke_content(question: Any, message: Any) -> dict[str, Optional[str]]:
      """Return the ``question``, ``response`` and ``turn_id`` fields for ``AfterInvokeEvent`` (FEAT-971).

      ``question`` is ``str(question)`` or None. ``response`` is ``message.response`` when it is a
      non-empty string, else ``message.to_text``. ``turn_id`` is ``str(message.turn_id)`` when set.
      Any attribute that is missing or raises yields None for that field. Never raises.
      """
  ```
  Each of the three `AfterInvokeEvent(...)` constructions gains `**_invoke_content(question, <message>)`,
  where `<message>` is `response` in `conversation` and `ask`, and `ai_message` in `ask_stream`.

### Module 3: Exporter redaction
- **Path**: `packages/ai-parrot/src/parrot/observability/fanout.py`,
  `packages/ai-parrot-server/src/parrot/autonomous/ledger.py`
- **Responsibility**: keep conversation content out of the event bus payload and the stored ledger event.
- **Depends on**: M1.
- **Interface Skeleton**: no new symbol.
  - `fanout.py`: `FORWARD_DENYLIST` becomes `frozenset({"error_message"}) | INVOKE_CONTENT_FIELDS`.
  - `ledger.py`: in `LedgerEvent.from_lifecycle`, after `d = evt.to_dict()`, remove every key in
    `INVOKE_CONTENT_FIELDS` from `d`.

### Module 4: Documentation
- **Path**: `wiki/architecture/10-observability.md`
- **Responsibility**: document the fields and where they do and do not travel (§10).
- **Depends on**: M1–M3, M5.

### Module 5: Failed-turn fields
- **Path**: `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py`,
  `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: declare `question` and `turn_id` on `InvokeFailedEvent` (after `session_id`) and
  pass them at the six emissions.
- **Depends on**: M1 (same file), M2 (same file; run after it).
- **Interface Skeleton**: no new function. Each emission gains `question=str(question)` (or `None`
  when the question is `None`) and `turn_id=<the method's turn id>`. `ask` and `ask_stream` assign
  their turn id inside the guarded block (`turn_id` at `base.py:1593`, `_turn_id` at `base.py:2460`),
  so each method binds that local to `None` before the block; an emission must never raise
  `NameError`. `conversation` already assigns it before (`base.py:562`). The id may be one the
  caller supplied through the `turn_id` keyword.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_after_invoke_carries_question_and_response_ask` | M2 | `ask("hello …")` → the event has the full question, the response text and a `turn_id` equal to the returned message's |
| `test_after_invoke_carries_question_and_response_stream` | M2 | same through `ask_stream` |
| `test_after_invoke_carries_question_and_response_conversation` | M2 | same through `conversation` |
| `test_after_invoke_question_is_not_truncated` | M2 | a 2 000-character question arrives whole on `AfterInvokeEvent` (and `BeforeInvokeEvent.question` is still 512) |
| `test_invoke_content_never_raises` | M2 | a message whose `response` and `to_text` raise yields `response=None`; a `None` message yields three `None` values |
| `test_after_invoke_event_serializes` | M1 | `to_dict()` of an event with the three fields passes the strict JSON validation |
| `test_fanout_drops_invoke_content` | M3 | `redact_usage_event(AfterInvokeEvent(question=…, response=…, turn_id="t"))` has no `question` and no `response`, and has `turn_id == "t"` |
| `test_invoke_failed_carries_question_and_turn_id` | M5 | parametrized over `ask`, `ask_stream`, `conversation`: an LLM error emits `InvokeFailedEvent` with the full question and the turn id passed as `turn_id=` |
| `test_invoke_cancelled_carries_question` | M5 | a cancelled `ask` emits `InvokeFailedEvent` with the question |
| `test_invoke_failed_before_turn_id_is_none` | M5 | a failure raised before the turn id is assigned emits the event with `turn_id=None` and no `NameError` |
| `test_exporters_drop_failed_question` | M5 | fan-out payload and ledger `event_data` of an `InvokeFailedEvent` have no `question` and keep `turn_id` |
| `test_ledger_event_drops_invoke_content` | M3 | `LedgerEvent.from_lifecycle(AfterInvokeEvent(…)).event_data` has no `question` and no `response`, and has `turn_id` |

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

- M2 tests live in a new `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` and use the
  `make_bot` fixture and the `_ASK_KWARGS` pattern of `test_invoke_event_attribution.py`.
- M3 tests extend `test_event_fanout.py` (next to `test_redaction_drops_error_message`) and
  `test_ledger_models.py` (next to the `from_lifecycle` tests).

---

## 5. Acceptance Criteria

- [ ] **AC1** — `AfterInvokeEvent` has `question`, `response` and `turn_id`, each `Optional[str]`
      defaulting to `None`; an event built without them is unchanged.
- [ ] **AC2** — A successful `ask` emits an `AfterInvokeEvent` whose `question` equals the question
      passed and whose `response` equals the response text.
- [ ] **AC3** — The same holds for `ask_stream` and `conversation`.
- [ ] **AC4** — `turn_id` on the event equals the `turn_id` of the message the caller receives.
- [ ] **AC5** — A question longer than 512 characters is complete on `AfterInvokeEvent`.
- [ ] **AC6** — A message that cannot give its text does not fail the turn; the field is `None`.
- [ ] **AC7** — The event bus payload of `AfterInvokeEvent` contains neither `question` nor `response`.
- [ ] **AC8** — A stored ledger event contains neither `question` nor `response` in `event_data`.
- [ ] **AC9** — Both exporters carry `turn_id`.
- [ ] **AC10** — The tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] **AC11** — `wiki/architecture/10-observability.md` documents the fields (`parrot sdd techwiki check`).
- [ ] **AC13** — A failed `ask`, `ask_stream` or `conversation` emits an `InvokeFailedEvent` whose
      `question` is the complete question and whose `turn_id` is the turn's id.
- [ ] **AC14** — A cancelled invocation does the same; a failure before the id is assigned yields
      `turn_id=None` and the original exception still propagates.
- [ ] **AC15** — Neither exporter carries the `question` of an `InvokeFailedEvent`; both carry its `turn_id`.
- [ ] **AC12** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `0ce525994c` (`dev`, 2026-12-04). `bots/base.py` is also modified by FEAT-968 and
> FEAT-970; `/sdd-task` MUST re-run every anchor. The M5 anchors were verified against `d0e2193f47`.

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
#   ask_stream:    AfterInvokeEvent(  … method="ask_stream", duration_ms=_stream_duration_ms, …    # line 2919
#   (each duration_ms=… line also appears in the two InvokeFailedEvent emissions that follow it)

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
| `_invoke_content` | the three `AfterInvokeEvent(...)` constructions | keyword expansion | `bots/base.py:823`, `:2248`, `:2919` |
| `INVOKE_CONTENT_FIELDS` | `FORWARD_DENYLIST` | set union | `observability/fanout.py:28` |
| `INVOKE_CONTENT_FIELDS` | `LedgerEvent.from_lifecycle` | key removal | `autonomous/ledger.py:139` |

### Does NOT Exist (Anti-Hallucination)

- ~~`AfterInvokeEvent.question` / `.response` / `.turn_id` / `.data`~~ — none exists today; this
  feature adds the first three and never adds `data`.
- ~~`_invoke_content`~~, ~~`INVOKE_CONTENT_FIELDS`~~ — added by this feature.
- ~~a content field on any other lifecycle event~~ — only `BeforeInvokeEvent.question` (truncated).
- ~~a per-agent switch for event content~~ — not built (Non-Goals).
- ~~a wiki page that documents `AfterInvokeEvent`~~ — `grep -rln "AfterInvokeEvent" wiki` is empty.

### Edit Sites (Blueprint Anchors)

Verified against: `0ce525994c`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None  # FEAT-710: per-session correlation` | `invoke.py:57` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                            method="conversation",` preceded by `                        AfterInvokeEvent(` | `base.py:823` | 1 (with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        method="ask",` preceded by `                    AfterInvokeEvent(` | `base.py:2248` | 1 (with context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                            method="ask_stream",` preceded by `                        AfterInvokeEvent(` | `base.py:2919` | 1 (with context) |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `    session_id: Optional[str] = None` (the one inside `InvokeFailedEvent`) | `invoke.py:84` | 2 (with context: the second) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                InvokeFailedEvent(` / `                    InvokeFailedEvent(` | `base.py:867`, `:887`, `:2269`, `:2291`, `:2948`, `:2968` | 6 (all are edited) |
| `packages/ai-parrot/src/parrot/observability/fanout.py` | MODIFY | `FORWARD_DENYLIST: frozenset[str] = frozenset({"error_message"})` | `fanout.py:28` | 1 |
| `packages/ai-parrot-server/src/parrot/autonomous/ledger.py` | MODIFY | `        d = evt.to_dict()` | `ledger.py:139` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/unit/observability/test_event_fanout.py` | MODIFY | `def test_redaction_drops_error_message() -> None:` | `test_event_fanout.py:73` | 1 |
| `packages/ai-parrot-server/tests/test_ledger_models.py` | MODIFY | (unverified — check before use) | — | — |
| `wiki/architecture/10-observability.md` | MODIFY | (unverified — check before use) | — | — |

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
- **Streamed turns that are blocked or fail** emit `InvokeFailedEvent` or carry the fallback
  message; the event reports the text the caller received.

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
- **Cross-feature dependencies**: none must merge first. FEAT-968 and FEAT-970 also modify
  `bots/base.py` (different lines); rebase M2 on the current `dev` before starting it.

---

## Consequences

<!-- decision-audit: input_digest=sha256:e2f2d4a9c2afac93f28b0c2117f25a49261147818a102fd5e4a521f4a619ce77 evaluation_digest=sha256:64eb5f747b336ad0c7d338b94e5fbc5de2dc0ec164cb6cf3e2912cfae0048a03 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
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
  "evaluation_digest": "sha256:64eb5f747b336ad0c7d338b94e5fbc5de2dc0ec164cb6cf3e2912cfae0048a03",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:e2f2d4a9c2afac93f28b0c2117f25a49261147818a102fd5e4a521f4a619ce77",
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
    "structural_revision": "sha256:9fa77779231428cb291852aa2d709992ed2d38938d815aaca1d777092aff8033",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** — Question and response stay out of the event bus and out of the autonomous ledger.
  **Resolved 2026-12-04 (Jesus Lara): yes, excluded from both.**
- [x] **Q2** — `InvokeFailedEvent` carries the question and the turn id.
  **Resolved 2026-12-04 (Jesus Lara): yes — added as G5 / M5.**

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
  - `wiki/architecture/10-observability.md` — update: `AfterInvokeEvent` carries `question`,
    `response` and `turn_id`; they reach in-process subscribers; the usage fan-out and the autonomous
    ledger drop `question` and `response`; a host that serializes whole events must do the same or
    accept storing them; a short example of a subscriber that writes a turn log.
- **API modules**:
  - `parrot.core.events.lifecycle.events.invoke`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Q1 confirmed; `InvokeFailedEvent` gains `question` and `turn_id` (M5) |
