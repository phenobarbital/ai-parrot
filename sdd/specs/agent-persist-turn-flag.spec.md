---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [memory, conversation-history, turn-bus, bots]
e2e:
  policy: none
  reason: One keyword on two bot entry points plus one body key dropped by two HTTP handlers; covered by deterministic unit tests that drive the real ask and ask_stream with a real InMemoryConversation, a recording TurnPublisher and a stub AbstractClient at the network boundary. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/memory/durable-conversation-memory.md]
  api_modules: [parrot.bots.base, parrot.bots.abstract]
---

# Feature Specification: `persist_turn=False` — run a bot turn without saving or publishing it

**Feature ID**: FEAT-975
**Date**: 2026-12-04
**Author**: Juan (Claude)
**Status**: draft
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

navigator-report-builder FEAT-36 runs a **repair pass** inside one user turn: its agent subclass
calls `super().ask_stream(repair_prompt, use_conversation_history=False, turn_id=<same turn id>)`
to fix an answer the first pass got wrong. The repair prompt is an internal instruction, not
something the user typed. Today ai-parrot stores and publishes it anyway:

- `use_conversation_history` only controls what is **read** for the LLM. Durable publication does
  not depend on it — `AbstractBot._publishes_turns` says so in its docstring
  (`abstract.py:3104`–`:3110`), and `_save_or_snapshot_turn` publishes on its non-history branch
  (`abstract.py:3161`–`:3165`, lock + `_snapshot_turn` + `_publish_turn_completed`).
- `ask_stream` persists through `_save_stream_turn` (`base.py:2713`–`:2750`), whose guard is
  `use_conversation_history and memory or self._publishes_turns(user_id, session_id)`
  (`base.py:2716`–`:2718`). With a `turn_publisher` attached and ids present, the repair turn is
  published as a `TurnCompletedEvent`, lands in the durable store and shows up in the user's
  chat thread as if the user had typed the repair prompt.
- Passing no ids does not avoid it: `ask_stream` defaults `session_id` to a random UUID and
  `user_id` to `"anonymous"` (`base.py:2457`–`:2458`) before the guard runs, so the turn is still
  published — to an orphan thread.
- Reusing the outer turn id makes it worse: a second turn with the same `turn_id` reaches the
  outbox, and the agent-memory response event id is a pure function of
  `(agent_id, user_id, session_id, turn_id)` (`memory/agent_memory/models.py:169`–`:175`), so the
  repair pass claims the event id the real turn should own.

There is no way to suppress persistence for one call today.

### Goals

- **G1** — `BaseBot.ask` and `BaseBot.ask_stream` accept a keyword-only `persist_turn: bool = True`.
  With `persist_turn=False` the bot **does not append the current turn to conversation memory,
  does not publish it to the turn bus** (no `TurnCompletedEvent`, no outbox append) **and does
  not apply its compaction commit**, on every
  path the turn can end through: normal success; `ask_stream`'s absorbed client-error partial;
  caller cancel / `aclose()` partial; `BudgetExhausted` partial (both methods); the compaction
  commit; and — once FEAT-973 is merged — `ask_stream`'s public-error partial. This holds
  regardless of `use_conversation_history`, of an attached `turn_publisher`, and of the ids.
  The guarantee is about the **current turn's write**, not "no memory I/O at all": the read side
  it keeps can still write working memory exactly as today (§2 "Preserved read-side writes").
- **G2** — Nothing else about the turn changes: the LLM receives exactly the same input
  (history hydration, rendered history, system prompt, tools); INPUT/OUTPUT/OUTPUT_STREAM
  guardrails run; tools run (and their own side effects happen); `BeforeInvokeEvent`,
  `AfterInvokeEvent` and `InvokeFailedEvent` fire as today; usage and cost are reported by the
  lifecycle events as today; the caller receives the same chunks and the same final `AIMessage`.
- **G3** — The turn's agent-memory response event is not recorded either (`_complete_agent_memory`
  is skipped), so an internal pass cannot claim the turn's response event id or leave an episode
  whose evidence points at a turn that was never stored (Q1).
- **G4** — Default `persist_turn=True` keeps today's behaviour byte for byte; the existing
  persistence suites pass unchanged.
- **G5** — The flag is programmatic only. AgentTalk and ChatHandler forward the raw request body
  to the bot as `**data`, so both drop a client-supplied `persist_turn` before calling the bot;
  a client cannot hide its own turns from history or the durable store.

### Non-Goals (explicitly out of scope)

- `conversation()` and `invoke()` — `conversation()` is deprecated (`base.py:406`–`:411`) and its
  emission/persistence block is being rewritten by FEAT-971; `invoke()` has no caller that needs
  it. Passing `persist_turn` to either lands in `**kwargs` and is ignored (Q2).
- Subclasses that override `ask`/`ask_stream`:
  - `PandasAgent`/`DataBot` has its own persistence (`bots/data.py:1987`, `_persist_finalized_turn`
    from `_finalize_answered_turn`); `VoiceBot` saves directly (`bots/voice.py:709`, `:749`). Both
    receive `persist_turn` in `**kwargs` and keep persisting.
  - `DatabaseAgent.ask` (`bots/database/agent.py:588`) has two routes that must be described
    separately. **SQL route**: ends by returning the response without saving any turn
    (`database/agent.py:870`–`:875`) — nothing to gate, the flag is moot there. **Graph route**
    (`_ask_graph`): filters its kwargs to `_GRAPH_ASK_OPTIONS` (`database/agent.py:76`, filter at
    `:917`–`:920`, which logs and drops unknown options) and then calls `super().ask(...)`
    (`:937`) — so today `persist_turn` would be **dropped with a warning** and the parent would
    persist with the default. Supporting it there means adding `persist_turn` to
    `_GRAPH_ASK_OPTIONS`, not "one gate" (Q2).
  - `followup()` (`bots/agent.py:1519`) delegates to `self.ask(..., **kwargs)` and honours the
    flag without changes.
- The `_fire_memory_hook` / `_fire_post_ask` fire-and-forget hooks in `ask`
  (`base.py:2203`–`:2238`). They are extension hooks, not turn persistence; in this repository
  `_post_response_memory_hook` has no definition and `_on_post_ask` is the base no-op
  (`base.py:1277`). `ask_stream` never calls them (Q3).
- The HITL ingress receipt (`hitl_message_scope`, `base.py:1509`, `:2414`). It is the HITL audit
  record and is only written when no outer HITL scope is active, i.e. never for a pass nested
  inside an outer turn.
- The task-memory journal of tool invocations (`_enter_task_turn`, `abstract.py:2955`) and any
  write a tool performs. Tools run as today (G2).
- A field on `AfterInvokeEvent` marking a non-persisted invocation (Q4).
- A `ContextVar`-based suppression. Rejected: it would propagate into nested agent calls that a
  tool makes during the turn (agent-as-tool, A2A) and silently suppress their turns too. The
  flag is a per-call parameter.
- Changing `_publishes_turns`, the persistence funnel in `abstract.py`, or what a persisted turn
  contains.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d1fb241d310316006e2d8dfb7835462c674ba97ed8ff9eeafa4664748e39fdd3 evaluation_digest=sha256:38784f397ad7e2654308901b24bd4dadfe8904f9240ce9490e594945d3bae908 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

All bot-side persistence of `ask`/`ask_stream` funnels through one chain in `AbstractBot`:
`_persist_finalized_turn` (`abstract.py:3167`) / `_persist_turn_unit` (`:3221`) →
`_save_or_snapshot_turn` (`:3136`) → either `save_conversation_turn` (`:3257`: session save lock,
sequence stamp, outbox append via `_publish_turn_completed`, `add_turn` with the compaction
commit, `MessageAddedEvent`, `Stage2CompactionNeededEvent`) or, with history off, the lock +
`_snapshot_turn` + `_publish_turn_completed` (`:3161`–`:3165`). The gate sits **above** the funnel,
at the two entry points, so none of those steps run for the current turn: no lock, no sequence
allocation, no outbox append, no `add_turn` of the current turn, no compaction commit, no
`MessageAddedEvent`/`Stage2…` event.

#### Preserved read-side writes (unchanged, outside the gate)

The read path that feeds the LLM is kept identical (G2), and it has its own working-memory
side effects, exactly as with `persist_turn=True`:

- `_load_or_hydrate_history` may **create an empty history** for a new session
  (`abstract.py:3441`–`:3443`, `get_history(...) or create_history(...)`);
- hydration may **install historical turns** from the hydration source into working memory
  (`abstract.py:3492`, `memory.install_history(...)`);
- budgeted rendering may **write omissions** to the omission store (`abstract.py:2592`–`:2594`,
  `memory.omission_store.put_many(...)`).

These materialize existing state; none of them adds the current turn. They only run when
`use_conversation_history=True` (the repair pass uses `False`, so it reaches none of them).

The gate is a parameter, not a change to the funnel, because the funnel is shared with
`invoke`, `conversation` and `PandasAgent`, and because a per-call parameter cannot leak into
nested agent calls (Non-Goals).

#### Persistence path inventory (origin/dev `6ccb279e5e`)

| # | Method | Path | Where it persists today | How `persist_turn=False` gates it |
|---|---|---|---|---|
| A1 | `ask` | normal success | `await self._persist_finalized_turn(` `base.py:2170` | wrapped in `if persist_turn:` |
| A2 | `ask` | `BudgetExhausted` partial (root scope) | `response = self._budget_partial_message(…)` `base.py:1938`–`:1946`, then the same A1 call | A1 gate |
| A3 | `ask` | compaction commit | `_commit = self.build_compaction_commit(…)` `base.py:2163`–`:2167` (pure, `abstract.py:2628`), consumed only by A1 | A1 gate (commit built, never written) |
| A4 | `ask` | agent-memory response event | `await self._complete_agent_memory(` `base.py:2183` | same `if persist_turn:` block (G3) |
| A5 | `ask` | direct `/skills` reply | returns at `base.py:1594`–`:1601`, before any save | none needed |
| A6 | `ask` | INPUT-guardrail block | returns at `base.py:1637`–`:1645`, before any save | none needed |
| A7 | `ask` | `_fire_memory_hook`, `_fire_post_ask` | `base.py:2203`–`:2238` | unchanged (Q3) |
| S1 | `ask_stream` | normal success | `await _save_stream_turn(str(stream_error) if stream_error else None, commit)` `base.py:2842` | guard inside `_save_stream_turn` (`base.py:2716`) |
| S2 | `ask_stream` | absorbed client error → fallback, partial saved with `error` | `except Exception as exc:` `base.py:2821`–`:2830`, then S1 call | same guard |
| S3 | `ask_stream` | caller cancel / `aclose()` partial | `await asyncio.shield(_save_stream_turn("stream cancelled by the caller"))` `base.py:2819` | same guard |
| S4 | `ask_stream` | `BudgetExhausted` partial | `base.py:2794`–`:2807` sets `full_response`, then S1 call | same guard |
| S5 | `ask_stream` | compaction commit | built `base.py:2836`–`:2841`, passed to `_save_stream_turn` | same guard |
| S6 | `ask_stream` | FEAT-973 public-error partial | FEAT-973 adds `await _save_stream_turn(str(exc))` in the inner `except Exception` | same guard — covered with no extra edit |
| S7 | `ask_stream` | agent-memory response event | `if full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:` `base.py:2843` | `persist_turn and` prefixed to that condition (G3) |
| S8 | `ask_stream` | direct `/skills` reply / INPUT block | yield + return at `base.py:2461`–`:2470` / `:2524`–`:2528`, before any save | none needed |

Gating **inside** `_save_stream_turn` (its first condition) rather than at each call site is
deliberate: S1–S6 all call that one closure, so the guard covers the three existing calls and
the one FEAT-973 adds, with a single one-line edit that neither open PR touches.

#### Interactions

| With | Behaviour under `persist_turn=False` |
|---|---|
| `use_conversation_history` | Independent. Reading is unchanged: `_guard_session` (`base.py:1704`, `:2550`) and `_load_or_hydrate_history` + `render_context_history` (`base.py:1706`–`:1713`, `:2551`–`:2559`) run exactly as with `True`, so the LLM input is identical. Both combinations are valid: `(history=True, persist=False)` = "see the thread, add nothing"; `(history=False, persist=False)` = the repair pass. |
| `turn_id` | Unchanged: the caller's `turn_id=` (or a fresh UUID) is still the turn's id for events, the client and the final envelope. Nothing is written under it, so a repair pass that reuses the outer turn's id leaves the stored turn untouched. |
| Session save lock (`_TURN_SAVE_LOCKS`, FEAT-895) | Taken only inside the funnel (`abstract.py:3161`, `:3317`); not taken. A nested pass cannot contend with the outer turn's save. |
| Memory compaction | Rendering for the LLM still happens; the commit is built and discarded, so `metadata["compaction"]` (boundary, calibration EWMA, `stage2_needed`) is not updated and no `Stage2CompactionNeededEvent` fires. The next persisted turn computes its own. |
| `TurnCompletedEvent` / turn bus / outbox | Nothing published. `MessageAddedEvent` does not fire (nothing was added). |
| Lifecycle invoke events | `BeforeInvokeEvent`, `AfterInvokeEvent`, `InvokeFailedEvent` fire exactly as today. After FEAT-971, `AfterInvokeEvent.response` is the text that **would** have been persisted (`_stored_text` in `ask`, `full_response` in `ask_stream`) — both are computed outside the gate (Q4). |
| Observability / autonomous ledger | Subscribes to lifecycle events; unchanged. |
| Usage / cost | Token usage on `AfterInvokeEvent` and the client-call events is unchanged. The usage block inside the turn's `TurnPresentation` is not published (no turn) — see §7 Risks. |
| Agent long-term memory | Read side (`_prepare_agent_memory`) unchanged; completion skipped (G3). Buffered tool attempts are then never flushed and the unfinished exposure is discarded by the existing `reset_tool_event_capture` in each method's `finally` (`memory/agent_memory/attribution.py:58`–`:69`). |
| HITL re-entry | `ask` and `ask_stream` re-call `BaseBot.ask` / `BaseBot.ask_stream` with explicit keywords when a journal is bound (`base.py:1516`–`:1540`, `:2390`–`:2412`); both forward `persist_turn=persist_turn`. |

#### HTTP exposure (G5)

Recommendation: **not exposed**; the two handlers that forward the raw body drop it.

- AgentTalk `_post_with_agent` forwards `**data` to `bot.ask` (`handlers/agent.py:2695`) and to
  `_handle_stream_response` (`:2660`), which forwards `**kwargs` to `bot.ask_stream` (`:3599`).
- ChatHandler forwards `**data` to `bot.ask_stream` (`handlers/chat.py:550`) and `bot.ask`
  (`:582`), and to any bot method via `{**method_params, **data}` (`:505`).

Once `persist_turn` is a real parameter, a body `{"query": "…", "persist_turn": false}` would make
an off-the-record turn: no history, nothing in the durable store. Both handlers already drop a
client-supplied `tenant` for the same reason (`agent.py:2434`, `chat.py:456`); `persist_turn` is
dropped right next to it, with the same warning text but triggered by **key presence**
(`"persist_turn" in data`), so `null` also warns. Other server entry points build their
kwargs server-side and are unaffected: the A2A server (`a2a/server.py:1623` `_build_ask_kwargs`),
`services/agent_service.py:395`–`:407` (task metadata `max_iterations` only).

### Component Diagram

```
caller ──ask/ask_stream(persist_turn=False)──▶ BaseBot
   read side (unchanged): _guard_session · _load_or_hydrate_history · render_context_history ─▶ LLM
   guardrails · tools · Before/After/InvokeFailed events (unchanged)
   write side:
     ask:        if persist_turn: _persist_finalized_turn ─╳─▶ funnel  ;  _complete_agent_memory ─╳
     ask_stream: _save_stream_turn: `if not persist_turn …: return` ─╳─▶ funnel ; S7 ─╳
                 funnel = _persist_turn_unit ▸ _save_or_snapshot_turn ▸ save_conversation_turn
                          (lock · sequence · outbox/TurnCompletedEvent · add_turn · compaction ·
                           MessageAddedEvent · Stage2CompactionNeededEvent)
HTTP body {"persist_turn": …} ──▶ AgentTalk / ChatHandler: popped + warning, never reaches the bot
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BaseBot.ask` | modified | keyword-only parameter; `if persist_turn:` around A1+A4; HITL re-entry forwards it |
| `BaseBot.ask_stream` | modified | keyword-only parameter; first condition of `_save_stream_turn`; S7 condition; HITL re-entry forwards it |
| `AbstractBot.ask` / `ask_stream` declarations | modified | same keyword-only parameter and docstring (contract only) |
| `AgentTalk._post_with_agent` | modified | pops `persist_turn` from the body |
| `ChatHandler.post` | modified | pops `persist_turn` from the body |
| persistence funnel (`abstract.py:3136`–`:3400`) | unchanged | |

### Data Models

None.

### New Public Interfaces

```python
# parrot.bots.base.BaseBot (and the AbstractBot declarations)
async def ask(self, question: str, ..., tenant: Optional[str] = None, *,
              persist_turn: bool = True, **kwargs) -> AIMessage: ...
async def ask_stream(self, question: str, ..., tenant: Optional[str] = None, *,
                     persist_turn: bool = True, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...
```

Keyword-only (after a bare `*`), so no existing positional call changes meaning, and never left
in `**kwargs` (which `ask_stream` forwards to `create_system_prompt`, `base.py:2625`–`:2632`).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Bot gate | R6 | the single persistence call of `ask` — verified `base.py:2170`; the single stream save closure — verified `_save_stream_turn` `base.py:2713`, guard `:2716`; agent-memory completions `base.py:2183`, `:2843`; HITL re-entries `base.py:1516`, `:2390` | G1–G4, AC1–AC9, AC12 | 2 keyword-only parameters + docstrings, one `if persist_turn:` block (re-indents 2 calls), one guard term, one condition term, 2 forwarded keywords | ~15 |
| M2: Abstract declarations | R6 | `AbstractBot.ask` `abstract.py:6060`, `ask_stream` `abstract.py:6115` | AC1 | 2 keyword-only parameters + docstring lines | ~8 |
| M3: Handler body strip | R6 | the existing tenant drop — verified `handlers/agent.py:2434`, `handlers/chat.py:456` | G5, AC10–AC11 | 2 `pop` + warning blocks | ~8 |
| M4: Documentation | R6 | `wiki/memory/durable-conversation-memory.md` exists (211 lines) | §10 | one section | ~0 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 0 · deferred 0 · est. new LOC ~31

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signature, gate sites and conditions fixed in §2 inventory and §6 Edit Sites | — |
| M2 | yes | same signature and docstring text as M1 | — |
| M3 | yes | pop + warning text fixed in M3 skeleton | — |
| M4 | yes | section content fixed in §10 | — |

### Module 1: Bot gate
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: accept `persist_turn`; skip every write of §2 A1/A4 and S1–S7 when it is `False`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/bots/base.py:1449 (ask) and :2354 (ask_stream)
  async def ask(self, question: str, ..., tenant: Optional[str] = None, *, persist_turn: bool = True,
                **kwargs) -> AIMessage:
      """...
      persist_turn: When False the turn is neither saved to conversation memory nor published to the
          turn bus, and its agent-memory response event is not recorded — whatever
          ``use_conversation_history`` says. Everything else (LLM input, guardrails, tools, lifecycle
          events, usage) is unchanged. For internal passes such as a repair prompt; never set it from
          a client request.
      """
  # ask, after `_stored_text = await self._stored_turn_text(response, _plain_answer)` (base.py:2169):
  #     if persist_turn:
  #         await self._persist_finalized_turn(...)      # unchanged arguments
  #         await self._complete_agent_memory(...)       # unchanged arguments
  # ask_stream, _save_stream_turn first condition (base.py:2716):
  #     if _stream_saved or not persist_turn or not (...unchanged...):
  #         return
  # ask_stream agent-memory condition (base.py:2843):
  #     if persist_turn and full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:
  # HITL re-entries (base.py:1538, :2410): add `persist_turn=persist_turn,` after `tenant=tenant,`
  ```
  `_stored_text` stays computed outside the gate (FEAT-971 reads it for `AfterInvokeEvent`).

### Module 2: Abstract declarations
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: declare the same keyword-only parameter on the abstract `ask` / `ask_stream`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/bots/abstract.py:6078 and :6132
  trace_context: Optional[TraceContext] = None,
  *,
  persist_turn: bool = True,
  **kwargs,
  # ask docstring: `persist_turn:` line before `**kwargs: Additional arguments for LLM` (:6107)
  # ask_stream docstring: one sentence after `model information, etc.).` (:6140)
  ```

### Module 3: Handler body strip
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`, `packages/ai-parrot-server/src/parrot/handlers/chat.py`
- **Responsibility**: a client cannot set `persist_turn`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # agent.py, after the tenant drop (:2434-:2435)
  if "persist_turn" in data:
      data.pop("persist_turn")
      self.logger.warning("Ignoring client-supplied 'persist_turn' for agent %s (FEAT-975)", agent_name)
  # chat.py, after the tenant drop (:456-:459)
  if 'persist_turn' in data:
      data.pop('persist_turn')
      self.logger.warning(
          "Ignoring client-supplied 'persist_turn' for chatbot %s (FEAT-975)", getattr(chatbot, 'name', chatbot)
      )
  ```
  The test is **key presence**, not value: a body carrying `"persist_turn": null` (or `false`,
  `true`, `0`) is dropped **and** logged. This deliberately differs from the neighbouring
  `tenant` drop, which tests `pop(...) is not None` and so stays silent for `null`.

### Module 4: Documentation
- **Path**: `wiki/memory/durable-conversation-memory.md`
- **Responsibility**: document the flag (§10).

---

## 4. Test Specification

### Unit Tests

All bot rows live in **one new file**, `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py`,
built on the real `BaseBot`, a real `InMemoryConversation` and the `RecordingPublisher` /
`Client` / `_bot` helpers of `test_turn_publish_after_save.py` (import them as
`test_finalize_persist_turn.py:25` does). Every behaviour-preservation row compares a
`persist_turn=False` run against an **equivalent `persist_turn=True` run** (same bot setup, same
client, fresh memory/publisher) rather than against absolute values, so "unchanged" means
"equal to today", including fields that are `None` today. "Nothing persisted" always means all three:
`bot.turn_publisher.events == []`; `await bot.conversation_memory.get_history("u", "s",
chatbot_id=bot.memory_key_id)` is `None` or has no turns (or, when a history was seeded, its
`turns` and `metadata` are unchanged); and no `MessageAddedEvent` was emitted.

| Test | Module | Description |
|---|---|---|
| `test_ask_persist_false_persists_nothing[history=True/False]` | M1 | `ask(…, persist_turn=False)` with a publisher attached: nothing persisted; the returned `AIMessage` equals the one a `persist_turn=True` call returns (same `output`, `usage`) — A1 |
| `test_ask_stream_persist_false_persists_nothing[history=True/False]` | M1 | same through `ask_stream`: the chunk sequence and final envelope match a `True` call; nothing persisted — S1 |
| `test_ask_stream_absorbed_error_partial_not_persisted` | M1 | `Client(mode="explode")`: the stream ends with the fallback (`finish_reason="error"`); nothing persisted — S2 (mirror of `test_stream_disconnect_stores_partial_turn`, `test_turn_publish_after_save.py:162`) |
| `test_ask_stream_caller_cancel_not_persisted[cancel/aclose]` | M1 | `Client(mode="hang")`: (a) consuming task cancelled after the first chunk → `CancelledError` propagates; (b) `aclose()` after the first chunk; nothing persisted in either — S3 (mirror of `test_stream_caller_cancel_saves_partial_turn`, `:171`) |
| `test_budget_partial_not_persisted[ask/ask_stream]` | M1 | a client whose `ask`/`ask_stream` raises `BudgetExhausted("x", report={"partial_text": "half"})` (after one chunk for the stream): the partial message is returned/yielded (`metadata["budget_exhausted"] is True`) and nothing persisted — A2, S4 |
| `test_compaction_not_committed[ask/ask_stream]` | M1 | bot with `context_budget=ContextBudget(window=50_000)` (as `test_ask_stream_compaction_commit.py:58`–`:66`) and one seeded persisted turn: a `persist_turn=False` round leaves `history.metadata` and `history.turns` unchanged and emits no `Stage2CompactionNeededEvent` — A3, S5 |
| `test_public_error_partial_not_persisted` | M1 | **only if FEAT-973 is in the base** (else omitted, see Worktree Strategy): a client that yields one chunk then raises `PublicAgentError("x", code="bad_input")`: the error propagates, nothing persisted — S6 |
| `test_agent_memory_not_completed[ask/ask_stream]` | M1 | bot instance with a recording async `complete_memory` attribute (the seam `_complete_agent_memory_unit` reads, `base.py:278`–`:305`): `persist_turn=False` → never called; default → called once with `kind == "response"` — A4, S7, G3 |
| `test_llm_input_identical[ask/ask_stream]` | M1 | a client subclass recording `ask`/`ask_stream` kwargs; with a seeded history and `use_conversation_history=True`, the `prompt`, `history` and `system_prompt` received for `persist_turn=False` equal those for `True`; `"persist_turn"` is in no client kwargs — G2, AC6 |
| `test_flag_never_reaches_create_system_prompt[ask/ask_stream]` | M1 | wrap the bot's `create_system_prompt` (instance attribute delegating to the real bound method and recording its kwargs): for `persist_turn=False` and `True`, `"persist_turn"` is not among the recorded kwargs, and the two recorded kwarg sets are equal — AC6 |
| `test_lifecycle_events_still_fire[ask/ask_stream]` | M1 | subscriber on `LifecycleEvent`, run once with `persist_turn=True` and once with `False` (fresh bot each): the sequence of event **types** for `Before/AfterInvokeEvent` is the same, and `AfterInvokeEvent.input_tokens`/`output_tokens` are **equal between the two runs** — today that is `3`/`5` for `ask` and `None`/`None` for `ask_stream` (its `AfterInvokeEvent` carries no token fields, `base.py:2927`; this feature does not add them). `MessageAddedEvent` appears in the `True` run only — G2, AC7 |
| `test_guardrails_still_run[ask/ask_stream]` | M1 | active guardrails on all three stages: INPUT (a transforming guardrail on `_guardrail_pipelines[GuardrailStage.INPUT]` whose rewrite is observable in the client's `prompt`), OUTPUT (`SecretsGuardrail`, as `test_finalize_persist_turn.py:28`–`:33`), OUTPUT_STREAM (a chunk-transforming guardrail, pattern `tests/unit/test_guardrails_pipeline.py`): with `persist_turn=False` the client prompt, the returned/streamed text and the guardrail metadata equal the `True` run; nothing persisted — G2 |
| `test_tool_still_runs` | M1 | a tool registered on the bot's `ToolManager` (`tools/manager.py:956` `register_tool(name=…, function=…)`) whose function appends to a list; a stub client whose `ask` calls it through `self._execute_tool(name, params)` (`clients/base.py:1719`) before answering: with `persist_turn=False` the list grows exactly as in the `True` run; nothing persisted — G2. (`/sdd-task` verifies the client shares the bot's ToolManager after `configure()`; if not, register on `bot._llm.tool_manager`.) |
| `test_failure_still_emits_invoke_failed[ask/ask_stream]` | M1 | a failure that propagates to the caller (`ask`: client `ask` raises `RuntimeError`; `ask_stream`: a step after the client loop raises, e.g. `_run_output_pipeline` patched to raise, since client-loop errors are absorbed): with `persist_turn=False` the same exception propagates and exactly one `InvokeFailedEvent` is emitted, as in the `True` run; nothing persisted — G2 |
| `test_nested_agent_call_keeps_its_persistence` | M1 | outer bot A and inner bot B, each with its own `InMemoryConversation` and `RecordingPublisher`; A's tool (as in `test_tool_still_runs`) awaits `B.ask("inner", user_id="u", session_id="s-b")` with no flag. `A.ask(..., persist_turn=False)`: A persists nothing; B has exactly one stored turn and one publisher event — the flag is per call, not per task (no ContextVar) |
| `test_no_publisher_still_suppresses_local_write[ask/ask_stream]` | M1 | `turn_publisher = None`, `use_conversation_history=True`: `persist_turn=False` leaves the history without the current turn (the `True` run stores one) — the gate does not depend on the publisher |
| `test_repair_pass_same_turn_id_leaves_turn_intact` | M1 | the FEAT-36 scenario: `ask_stream("question", turn_id="T")` (persisted) then `ask_stream("repair", use_conversation_history=False, turn_id="T", persist_turn=False)`: exactly one publisher event and one stored turn, both `turn_id == "T"` with `user_message == "question"` |
| `test_no_ids_still_publishes_nothing` | M1 | `ask_stream("repair", persist_turn=False)` with no `user_id`/`session_id` and a publisher attached: no event (today it publishes to an `"anonymous"` / random-session thread) |
| `test_hitl_reentry_forwards_flag[ask/ask_stream]` | M1 | a journal that records appends (pattern `RecordingJournal`, `tests/human/test_hitl_audit_ingress.py:24`–`:47`) bound with `bot.bind_hitl_journal`: `persist_turn=False` still persists nothing (the re-entry forwards the flag) |
| `test_default_is_true[ask/ask_stream]` | M1 | omitting the flag and passing `persist_turn=True` both produce exactly one publisher event and one stored turn with the same `user_message`/`assistant_response` — G4 |
| `test_flag_is_keyword_only` | M1, M2 | `inspect.signature(BaseBot.ask).parameters["persist_turn"].kind is KEYWORD_ONLY` and default `True`; same for `ask_stream` and the two `AbstractBot` declarations |

Server rows live in **one new file**, `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py`,
reusing the existing harnesses by import:

| Test | Module | Description |
|---|---|---|
| `test_chat_handler_drops_client_persist_turn[sync/stream/custom × false/null]` | M3 | `_chat_handler` (`test_request_tenant_binding.py:87`, a `make_mocked_request` request) with body `{"query": "hello", "persist_turn": <False|None>}`: `"persist_turn"` is absent from `bot.ask_calls[-1]` / `bot.stream_calls[-1]` / `bot.custom_calls[-1]`; the warning is logged for **both** values (key presence) |
| `test_agenttalk_drops_client_persist_turn[false/null]` | M3 | `_post_talk` + `_pandas_agent` (`test_dataset_context_profiles.py:179`, `:209`), `talk._post_with_agent(agent, data={"query": "q", "persist_turn": <False|None>}, …)` as `test_post_explicit_context_wins` (`:402`) does: `"persist_turn"` not in `agent.ask.await_args.kwargs`; warning logged for both values |
| `test_agenttalk_stream_drops_client_persist_turn` | M3 | streaming variant: body `{"query": "q", "stream": True, "persist_turn": False}`; the kwargs the bot's `ask_stream` receives (captured by a recording bot) lack `"persist_turn"`. **Gating**: if FEAT-973 is merged in the base, reuse its stream harness (`tests/handlers/test_agenttalk_stream_failures.py`, recording bots `_Bot`/`_CountingBot`, `:332`); otherwise build the same shape from `test_agenttalk_tenant_metadata.py:35`–`:80` (`_StreamResponse` + a `_Bot` recording `ask_stream(**kwargs)`), driving `_post_with_agent` so the body passes through the strip before `_handle_stream_response` |

#### Mutation table

Each mutation below MUST be detected (go RED) by **every test assigned to it**. Rows not assigned
to any mutation (the behaviour-preservation rows, `test_default_is_true`) are regression guards:
they must pass on the unmutated code and are not required to fail under these mutations.

| # | Mutation (applied alone) | Assigned tests that must go RED |
|---|---|---|
| X1 | remove `not persist_turn or` from `_save_stream_turn`'s first condition | `test_ask_stream_persist_false_persists_nothing[*]`, `test_ask_stream_absorbed_error_partial_not_persisted`, `test_ask_stream_caller_cancel_not_persisted[*]`, `test_budget_partial_not_persisted[ask_stream]`, `test_compaction_not_committed[ask_stream]`, `test_repair_pass_same_turn_id_leaves_turn_intact`, `test_no_ids_still_publishes_nothing`, `test_no_publisher_still_suppresses_local_write[ask_stream]`, `test_public_error_partial_not_persisted` (when present) |
| X2 | remove the `if persist_turn:` in `ask` (dedent both calls) | `test_ask_persist_false_persists_nothing[*]`, `test_budget_partial_not_persisted[ask]`, `test_compaction_not_committed[ask]`, `test_agent_memory_not_completed[ask]`, `test_no_publisher_still_suppresses_local_write[ask]` |
| X3 | remove `persist_turn and` from the S7 condition | `test_agent_memory_not_completed[ask_stream]` |
| X4 | drop `persist_turn=persist_turn,` from the `ask` HITL re-entry / from the `ask_stream` one | `test_hitl_reentry_forwards_flag[ask]` / `[ask_stream]` |
| X5 | make the parameter positional-or-keyword (remove the bare `*`) or default it to `False`, on any of the four declarations | `test_flag_is_keyword_only` (default `False` also turns `test_default_is_true[*]` RED) |
| X6 | leave the flag in `**kwargs` instead of a named parameter (read it with `kwargs.get("persist_turn", True)` without popping) | `test_flag_never_reaches_create_system_prompt[ask_stream]`, `test_flag_is_keyword_only` |
| X7 | remove the ChatHandler strip / the AgentTalk strip | `test_chat_handler_drops_client_persist_turn[*]` / `test_agenttalk_drops_client_persist_turn[*]` and `test_agenttalk_stream_drops_client_persist_turn` |
| X8 | revert the strip to `if data.pop(..., None) is not None:` | the `null` cases of the two `drops_client_persist_turn` rows (warning not logged) |

Restore by re-applying the edit, never with `git checkout` of a file holding uncommitted work.

### Integration Tests

None.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py
- packages/ai-parrot/tests/unit/bots/test_turn_publish_after_save.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
- packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py
- packages/ai-parrot/tests/human/test_hitl_audit_ingress.py
- packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py
- packages/ai-parrot-server/tests/handlers/test_request_tenant_binding.py
- packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py
markers: none

### Test Data / Fixtures

- Bot rows: `_bot(lambda mem: RecordingPublisher(mem, "uuid-1"), mode=…)` from
  `test_turn_publish_after_save.py:75`; `Client` modes `ok` / `explode` / `hang` (`:21`–`:52`).
  Budget, public-error and kwargs-recording clients are small `Client` subclasses defined in the
  new file. Seeded history: one `persist_turn=True` round before the round under test.
- No `MagicMock`/`SimpleNamespace` stands in for the bot, the memory or the publisher: the
  publisher is a real object implementing `publish(event)`, the memory is the real
  `InMemoryConversation`, and the only double is the LLM client at the network boundary.
- Server rows import the existing harnesses; they assert on the kwargs the handler hands the bot.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `BaseBot.ask`, `BaseBot.ask_stream`, `AbstractBot.ask` and `AbstractBot.ask_stream`
      declare a keyword-only `persist_turn: bool = True`, documented in their docstrings.
- [ ] **AC2** — `ask(…, persist_turn=False)` does not append the current turn to conversation
      memory, does not publish it (`TurnCompletedEvent` / outbox) and does not apply its compaction
      commit, with `use_conversation_history` `True` or `False` and with or without a
      `turn_publisher`. Read-side writes of history hydration/rendering (§2 "Preserved read-side
      writes") are unchanged and not covered by this criterion.
- [ ] **AC3** — The same holds for `ask_stream` on normal completion, absorbed client error, caller
      cancel, `aclose()`, and `BudgetExhausted`; and for `ask`'s `BudgetExhausted` partial.
- [ ] **AC4** — No compaction state is committed and no `MessageAddedEvent` /
      `Stage2CompactionNeededEvent` is emitted for a `persist_turn=False` round.
- [ ] **AC5** — The agent-memory response event is not recorded for a `persist_turn=False` round.
- [ ] **AC6** — The LLM receives the same prompt, history and system prompt for `persist_turn=False`
      as for `True`; `persist_turn` never reaches the client or `create_system_prompt` (observed on
      both).
- [ ] **AC7** — Lifecycle events, guardrails, tools and failure reporting behave as in an equivalent
      `persist_turn=True` run: the same `BeforeInvokeEvent`/`AfterInvokeEvent` with the same token
      fields (today `3/5` for `ask`, `None/None` for `ask_stream` — no token change for streaming);
      INPUT/OUTPUT/OUTPUT_STREAM guardrails apply the same transforms; a tool runs with the same
      effect; a propagated failure raises the same exception and emits one `InvokeFailedEvent`; the
      caller receives the same chunks and final message.
- [ ] **AC8** — A `persist_turn=False` pass that reuses a persisted turn's `turn_id` leaves that turn
      and the publisher's event list unchanged; with no ids it publishes nothing; a nested agent
      call made by a tool during the pass keeps its own persistence.
- [ ] **AC9** — With a HITL journal bound, `persist_turn=False` is honoured (re-entry forwards it).
- [ ] **AC10** — AgentTalk (sync and stream) and ChatHandler (sync, stream and custom-method paths)
      never pass a client-supplied `persist_turn` to the bot, and log a warning whenever the key is
      present in the body — including `"persist_turn": null`.
- [ ] **AC11** — Omitting the flag behaves exactly as today: the Validation Contract's pre-existing
      files pass unchanged.
- [ ] **AC12** — If FEAT-973 is in the base: an `ask_stream` public-error partial with
      `persist_turn=False` persists nothing.
- [ ] **AC13** — Each mutation X1–X8 of the §4 Mutation table, applied alone, is detected (RED) by
      every test assigned to it, and all tests pass once it is reverted; `ruff check` is clean on
      the touched files; `wiki/memory/durable-conversation-memory.md` documents the flag
      (`parrot sdd techwiki check`).
- [ ] **AC14** — No public symbol, file or dependency beyond §3 and §6 Edit Sites.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `origin/dev` `6ccb279e5e` (2026-12-04; the main checkout is on the same commit).
> `bots/base.py` is a hot file with two open PRs on it (FEAT-971, FEAT-973 — see §7 and Worktree
> Strategy). Line numbers WILL shift; anchors are verbatim strings. `/sdd-task` MUST re-run every
> `grep -cF` against the base it branches from.

### Verified Imports

```python
from parrot.bots.base import BaseBot                              # verified: tests/unit/bots/test_turn_publish_after_save.py:13
from parrot.memory import InMemoryConversation                    # verified: test_turn_publish_after_save.py:15
from parrot.models import AIMessage                               # verified: test_turn_publish_after_save.py:17
from parrot.models.responses import CompletionUsage               # verified: test_turn_publish_after_save.py:18
from parrot.memory.compaction.models import ContextBudget         # verified: tests/unit/bots/test_ask_stream_compaction_commit.py:10
from parrot.core.exceptions import BudgetExhausted                # verified: src/parrot/bots/base.py:24 (relative form)
from parrot.core.events.lifecycle.events import (                 # verified: src/parrot/core/events/lifecycle/events/__init__.py:59-79 (__all__)
    BeforeInvokeEvent, AfterInvokeEvent, MessageAddedEvent, Stage2CompactionNeededEvent,
)
from parrot.core.events.lifecycle.events.memory import TurnCompletedEvent   # verified: src/parrot/bots/abstract.py:66
from navigator_eventbus.lifecycle.base import LifecycleEvent      # verified: src/parrot/core/events/lifecycle/events/invoke.py:10
from parrot.human.journal import HitlEventJournal                 # verified: tests/human/test_hitl_audit_ingress.py:19
from parrot.human.events import HitlLifecycleEvent                # verified: tests/human/test_hitl_audit_ingress.py:17
from .test_turn_publish_after_save import Client, RecordingPublisher, _bot   # precedent: tests/unit/bots/test_finalize_persist_turn.py:25
# server tests (tests/handlers is a package: __init__.py present)
from .test_request_tenant_binding import _chat_handler, _unwrap   # defined: test_request_tenant_binding.py:80, :87
from .test_dataset_context_profiles import _pandas_agent, _post_talk   # defined: test_dataset_context_profiles.py:179, :209
from parrot.handlers.chat import ChatHandler                       # verified: test_request_tenant_binding.py:14
# only if FEAT-973 is in the base:
from parrot.exceptions import PublicAgentError                    # added by FEAT-973 (src/parrot/exceptions.py)
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):
    async def ask(self, question: str, session_id=None, user_id=None, search_type="similarity",
                  search_kwargs=None, metric_type=None, use_vector_context=True,
                  use_conversation_history=True, return_sources=True, memory=None, ensemble_config=None,
                  ctx=None, permission_context=None, a2ui_surface_state=None, structured_output=None,
                  system_prompt=None, output_mode=OutputMode.DEFAULT, format_kwargs=None, use_tools=True,
                  trace_context=None, tenant: Optional[str] = None, **kwargs) -> AIMessage   # line 1449; tenant 1471
    async def ask_stream(self, question: str, ..., use_tools: bool = True, trace_context=None,
                         tenant: Optional[str] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]  # line 2354; tenant 2374
    async def _complete_agent_memory(self, *, scope, question: str, response_text: Optional[str]) -> None  # line 246
    async def _on_post_ask(self, question, response, user_id=None, session_id=None, **kwargs) -> None       # line 1277 (no-op)
    # inside ask_stream:
    async def _save_stream_turn(error_text: Optional[str], commit: Any = None) -> None   # closure, line 2713

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(...):
    def _publishes_turns(self, user_id, session_id) -> bool                         # line 3104
    async def _save_or_snapshot_turn(self, user_id, session_id, turn, *, use_history: bool,
                                     compaction=None, presentation=None, publish: bool = True)  # line 3136
    async def _persist_finalized_turn(self, response, *, question, user_id, session_id, turn_id,
                                      use_history: bool, context_used=None, compaction=None,
                                      output_mode=None, started=None, assistant_text=None)   # line 3167
    async def _persist_turn_unit(self, user_id, session_id, turn, *, use_history: bool,
                                 compaction=None, presentation=None)                # line 3221
    async def save_conversation_turn(self, user_id, session_id, turn, *, compaction=None,
                                     presentation=None, publish: bool = True)       # line 3257
    async def _publish_turn_completed(self, user_id, session_id, snapshot, presentation) -> None  # line 3609
    def build_compaction_commit(self, result, prompt_estimate) -> Optional[CompactionCommit]   # line 2628 (pure)
    async def ask(..., trace_context: Optional[TraceContext] = None, **kwargs) -> AIMessage        # line 6060 (abstract)
    async def ask_stream(..., trace_context: Optional[TraceContext] = None, **kwargs)             # line 6115 (abstract)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `persist_turn` gate (ask) | `_persist_finalized_turn`, `_complete_agent_memory` | skipped call | `base.py:2170`, `:2183` |
| `persist_turn` gate (ask_stream) | `_save_stream_turn` | early return | `base.py:2716` |
| `persist_turn` gate (ask_stream) | `_complete_agent_memory` | condition | `base.py:2843` |
| HITL re-entry | `BaseBot.ask` / `BaseBot.ask_stream` | keyword forward | `base.py:1538`, `:2410` |
| Handler strip | request body `data` | `dict.pop` | `agent.py:2434`, `chat.py:456` |

### Does NOT Exist (Anti-Hallucination)

- ~~A `persist_turn` **parameter or keyword argument** anywhere in `packages/*/src`~~ — verified by
  AST, not by text search: walking every `FunctionDef`/`AsyncFunctionDef` (positional,
  positional-only and keyword-only args) and every call `keyword` named `persist_turn` over
  `packages/*/src/**/*.py` on `c605620595` returns **0** hits. A plain
  `git grep "persist_turn"` is NOT valid evidence: it matches the existing private helper
  `AbstractBot._persist_turn_unit` (`abstract.py:3212`, `:3221`, `:3620`; called at
  `base.py:2742`), which is unrelated and unchanged by this feature.
- ~~A suppression `ContextVar` for turn persistence~~ — none; and none is to be added (Non-Goals).
- ~~`BaseBot._post_response_memory_hook`~~ — only probed with `hasattr` (`base.py:2204`); no
  definition in `packages/*/src`.
- ~~An override of `_on_post_ask` in `packages/*/src`~~ — only the base no-op (`base.py:1277`);
  `AgentMemoryMixin` defines `prepare_memory`/`complete_memory`, not `_on_post_ask`.
- ~~`persist_turn` on `conversation()` / `invoke()`~~ — out of scope (Q2).
- ~~`PublicAgentError` on `origin/dev`~~ — added by FEAT-973 (open PR), not yet in the base.

### Edit Sites (Blueprint Anchors)

Verified against: `6ccb279e5e`. Counts are `grep -cF` of the anchor text (substring matches
included).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `        tenant: Optional[str] = None,` — add `        *,` and `        persist_turn: bool = True,` | `base.py:1471` (ask), `:2374` (ask_stream) | 2 — edit both |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `            tenant: Per-tenant skill scope (FEAT-707); consumed here, never forwarded.` + next line `                Ignored by bots without SkillRegistryMixin.` — `persist_turn:` docstring entry (ask) | `base.py:1491`–`:1492` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                forwarded. Ignored by bots without SkillRegistryMixin.` — `persist_turn:` docstring entry (ask_stream) | `base.py:2384` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                    tenant=tenant,` — add `                    persist_turn=persist_turn,` (HITL re-entries) | `base.py:1538` (ask), `:2410` (ask_stream) | 2 — edit both |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (wrap) | `                await self._persist_finalized_turn(` … through the closing `)` of `                await self._complete_agent_memory(` — indent both under `                if persist_turn:` | `base.py:2170`–`:2187` | `await self._persist_finalized_turn(` 3 (`:845` conversation, `:1127` invoke, `:2170` ask — the third); `await self._complete_agent_memory(` 3 (`:1140`, `:2183`, `:2844` — the second) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        if _stream_saved or not (` → `                        if _stream_saved or not persist_turn or not (` | `base.py:2716` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                    if full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:` → prefix `persist_turn and ` | `base.py:2843` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `        trace_context: Optional[TraceContext] = None,` — add `        *,` and `        persist_turn: bool = True,` | `abstract.py:6078` (ask), `:6132` (ask_stream) | 3 (`:5373` conversation — not edited) — edit the 2nd and 3rd |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert before) | `            **kwargs: Additional arguments for LLM` — `persist_turn:` docstring entry (ask) | `abstract.py:6107` | 3 (`:5391`, `:5818` — not edited) — the third |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `        model information, etc.).` — one `persist_turn` sentence (ask_stream) | `abstract.py:6140` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY (insert after) | `        if data.pop("tenant", None) is not None:` + next line (the FEAT-707 warning) | `agent.py:2434`–`:2435` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY (insert after) | `        if data.pop('tenant', None) is not None:` + its 3-line warning | `chat.py:456`–`:459` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py` | CREATE | — (absent) | — | — |
| `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py` | CREATE | — (absent) | — | — |
| `wiki/memory/durable-conversation-memory.md` | MODIFY (insert before) | `## Typed storage errors` — new section `## Suppressing a turn (persist_turn=False)` | `durable-conversation-memory.md:84` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keyword-only parameter with a `True` default; never read it from `kwargs`.
- Gate at the entry point, above the shared persistence funnel; do not touch the funnel.
- Client-supplied control keys are dropped in the handler next to the existing `tenant` drop,
  warning on key presence (not on a non-`None` value).

### Known Risks / Gotchas

- **Subclasses that override `ask`/`ask_stream`** (§1 Non-Goals): `PandasAgent` and `VoiceBot`
  receive `persist_turn` in `**kwargs` and keep persisting. `DatabaseAgent` differs per route:
  its SQL route persists no turn at all (flag moot); its graph route drops unknown options with a
  warning (`_GRAPH_ASK_OPTIONS`, `database/agent.py:76`, `:917`–`:920`) before `super().ask`
  (`:937`), so the flag is dropped and the parent persists with the default. The docstring says
  the flag is honoured by `BaseBot.ask`/`ask_stream`; Q2 records the follow-up.
- **`conversation()` / `invoke()` silently ignore it** (it lands in `**kwargs` →
  `create_system_prompt(**kwargs)`). Acceptable while no caller needs it (Q2).
- **Cost accounting from the turn bus.** Usage that downstream reports read from
  `TurnCompletedEvent.presentation` does not include a suppressed pass. Usage on
  `AfterInvokeEvent` / the client-call events (and FEAT-36 M8 quotas fed from them) still counts
  it.
- **Audit from `AfterInvokeEvent` (FEAT-971).** A subscriber that writes a turn log from
  `AfterInvokeEvent` will log the repair invocation (its question is the repair prompt). That is
  an accurate record of an LLM invocation; telling it apart from a user turn is Q4.
- **Nested call inside an outer turn.** The repair pass runs while the outer `ask_stream` is still
  open; it takes no save lock, allocates no sequence number and appends nothing, so it cannot
  reorder or block the outer turn's save.
- **Read-side writes are kept.** With `use_conversation_history=True`, hydration may create an
  empty history or install historical turns, and budgeted rendering may write omissions
  (`abstract.py:3441`, `:3492`, `:2593`). These are unchanged and outside the gate; the guarantee
  is only that the current turn is not appended/published and its compaction commit is not
  applied.
- **Indentation edit in `ask`.** Wrapping A1+A4 re-indents ~18 lines. It touches no line FEAT-971
  or FEAT-973 edits (§ Worktree Strategy), but `/sdd-task` must re-check the hunk boundaries on
  the base it branches from.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agent-persist-turn-flag
entries:
  - id: persist-turn-is-programmatic-only
    statement: persist_turn is a keyword-only parameter of BaseBot.ask and BaseBot.ask_stream for in-process callers; HTTP handlers that forward the request body to a bot drop a client-supplied persist_turn before the call.
    relation: requires
    about: [bots, server, memory]
    targets: ["file:packages/ai-parrot/src/parrot/bots/base.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot-server/src/parrot/handlers/chat.py"]
    contradicts: []
    supersedes: []
    rationale: A client that could set it would make off-the-record turns invisible to history and to the durable store.
    rejected_alternatives: ["expose persist_turn on AgentTalk", "a ContextVar that suppresses persistence for the task", "gate inside the shared persistence funnel"]
```

## Worktree Strategy

- **Isolation**: one feature worktree; **two tasks**, sequential:
  - T1 — M1 + M2 + `test_persist_turn_flag.py`.
  - T2 — M3 + `test_persist_turn_body_stripped.py` + M4 (docs).
- **Cross-feature dependencies / merge-order assumption**: FEAT-971
  (`origin/feat-FEAT-971-afterinvoke-event-response`) and FEAT-973
  (`origin/feat-FEAT-973-agenttalk-stream-failure-contract`) are open PRs that edit `bots/base.py`
  (and FEAT-973 also `handlers/agent.py`). **Assumption: both merge to `dev` before FEAT-975 is
  branched**; branch from the `origin/dev` that contains them, re-run every §6 anchor, and keep
  the S6 test row. If FEAT-973 is not yet merged at `/sdd-task` time, drop the S6 row and AC12
  (the gate inside `_save_stream_turn` still covers its call once it lands).
- **Textual conflict analysis** (diffs read against `6ccb279e5e`):
  - FEAT-971 `base.py` hunks start at origin lines 169, 593, 752, 817, 842, 853 (conversation),
    1561, 1970, 2241, 2287 (ask), 2439, 2493, 2528, 2847, 2884, 2921, 2946 (ask_stream). None
    overlaps FEAT-975's sites (1471, 1491, 1538, 2169–2187, 2374, 2384, 2410, 2716, 2843). The
    closest pair is the S7 edit at 2843 vs FEAT-971's insertion after 2849 (hunk context from
    2847); unchanged lines 2844–2846 separate them, so a 3-way merge applies both. FEAT-971 does
    not edit `_save_stream_turn` or the `ask` persistence block (it moves the `AfterInvokeEvent`
    emission *below* them and reads `_stored_text`, which FEAT-975 leaves outside the gate).
  - FEAT-973 `base.py` hunks: the import block (line 22) and the inner `except Exception` of the
    stream loop (2819–2827, adds a `_save_stream_turn(str(exc))` call). Neither is a FEAT-975 site;
    the new call is gated by FEAT-975's closure guard. `abstract.py` hunks (24, 291, 1649) are far
    from 6060–6140. `handlers/agent.py` hunks (74, 179–278, 1062–1130, 2142, 2826, 3577–3710) do not
    reach 2434. `chat.py` is not touched by either PR.
  - Conflict risk: **low** in either merge order; semantic coupling only via S6 (covered) and
    `_stored_text` (kept outside the gate).
- **Exclusive resources**: none.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d1fb241d310316006e2d8dfb7835462c674ba97ed8ff9eeafa4664748e39fdd3 evaluation_digest=sha256:38784f397ad7e2654308901b24bd4dadfe8904f9240ce9490e594945d3bae908 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: conversation-history, turn-bus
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
      "conversation-history",
      "turn-bus"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:38784f397ad7e2654308901b24bd4dadfe8904f9240ce9490e594945d3bae908",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d1fb241d310316006e2d8dfb7835462c674ba97ed8ff9eeafa4664748e39fdd3",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:33f73f520395483fdd17039094a11b31bcea71e4beed6b778f0e73d3b5f1087c",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

All five resolved by the product owner on 2026-12-04; each recommendation was accepted.

- [x] **Q1** — Should `persist_turn=False` also skip the agent long-term-memory response event
  (`_complete_agent_memory`, `base.py:2183`, `:2844`)? The requirement names conversation memory
  and the turn bus only. Recommended: yes (G3), because the event id is a pure function of
  `(agent, user, session, turn_id)` (`models.py:169`) — a repair pass reusing the turn id would
  claim the real turn's response event — and its evidence ref points at a ChatStorage turn that
  will not exist. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): yes — the agent-memory response event is skipped.**
- [x] **Q2** — Add the flag to `conversation()` and `invoke()` (and to `PandasAgent.ask`,
  `DatabaseAgent`, `VoiceBot`) now? Recommended: no. `conversation()` is deprecated and its
  persistence block is being rewritten by FEAT-971 (conflict); no caller needs `invoke()`;
  `PandasAgent` and `VoiceBot` own separate persistence paths; `DatabaseAgent`'s SQL route
  persists nothing and its graph route would need `persist_turn` added to `_GRAPH_ASK_OPTIONS`
  (`database/agent.py:76`) — a follow-up when a caller appears. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no — no other entry points in this feature.**
- [x] **Q3** — Should `persist_turn=False` also skip `ask`'s fire-and-forget hooks
  (`_post_response_memory_hook`, `_on_post_ask`, `base.py:2203`–`:2238`)? Recommended: no. They are
  host extension points, not turn persistence; nothing in this repository persists through them;
  `ask_stream` (the FEAT-36 path) never calls them. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no — the hooks are not skipped.**
- [x] **Q4** — Should `AfterInvokeEvent` say the invocation was not persisted (e.g. a
  `persisted: bool` field), so a FEAT-971 turn-log subscriber can skip internal passes?
  Recommended: not in this feature. The event is an accurate record of a cost-bearing LLM
  invocation and FEAT-36 M8 quotas must count it; `invoke.py` is mid-change in FEAT-971.
  — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no `AfterInvokeEvent` marker in this feature.**
- [x] **Q5** — Should a client-supplied `persist_turn` be rejected (HTTP 400) instead of dropped
  with a warning? Recommended: drop + warn, matching the existing `tenant` handling in the same
  handlers, so an old or curious client never gets a hard failure. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): strip with a warning (on key presence), no 400.**

---

## 9. Design Research Cross-Check

> Model: independent static review of rev 0.1, 2026-12-04 (`c605620595`; FEAT-971 `27d7d91be3`,
> FEAT-973 `39c7db082a` read) · Status: done (verdict "NO APROBABLE", 8 findings: 3 major,
> 5 minor; all 14 edit anchors and counts confirmed correct) · Transcript:
> `/tmp/claude-1000/s/080054849622/scratchpad/specreview-feat975.txt` (session scratch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Lifecycle test demanded `3/5` tokens for both methods, but `ask_stream`'s `AfterInvokeEvent` carries no token fields (`base.py:2927`; FEAT-971 keeps that) (testing, major) | CONFIRM | Adding stream tokens would widen scope and contradict G2 | §4 preamble (compare against an equivalent `persist_turn=True` run); `test_lifecycle_events_still_fire` (`3/5` ask, `None/None` stream); AC7 |
| 2 | AC13 "every row goes RED" impossible: signature/default/equivalence rows are not hit by the persistence mutations (testing, major) | CONFIRM | Regression guards cannot fail under unrelated mutations | §4 Mutation table X1–X8 with assigned tests; X5/X6 cover signature, default and kwargs leakage; AC13 rewritten |
| 3 | Preserved behaviour unproven: no active guardrails, no real tool, no propagated failure, `create_system_prompt` kwargs unobserved; also nested-agent and no-publisher cases (testing, major) | CONFIRM | G2/AC6 claims had no test | §4 rows `test_guardrails_still_run`, `test_tool_still_runs`, `test_failure_still_emits_invoke_failed`, `test_flag_never_reaches_create_system_prompt`, `test_nested_agent_call_keeps_its_persistence`, `test_no_publisher_still_suppresses_local_write`; AC6–AC8; X6 |
| 4 | AgentTalk streaming path untested (AC10 includes it) (testing, minor) | CONFIRM | The common pop protects it but nothing proved it | §4 `test_agenttalk_stream_drops_client_persist_turn` (FEAT-973 harness when merged, else `test_agenttalk_tenant_metadata.py` shape); AC10 |
| 5 | "No working-memory write" too broad: hydration creates/installs history and rendering writes omissions (`abstract.py:3441`, `:3492`, `:2593`) (architecture, minor) | CONFIRM | Those read-side writes stay outside the gate by design (G2) | G1 wording; §2 "Preserved read-side writes"; Overview; AC2; §7 Risks |
| 6 | Does-NOT-Exist evidence wrong: `git grep persist_turn` matches `_persist_turn_unit` (correctness of evidence, minor) | CONFIRM | Conclusion right, evidence not | §6 Does NOT Exist: AST check (0 hits) and why text search is invalid |
| 7 | `DatabaseAgent` mischaracterised: SQL route persists nothing, graph route filters to `_GRAPH_ASK_OPTIONS` then `super().ask` (`database/agent.py:875`, `:917`, `:937`) (scope, minor) | CONFIRM | Verified in source | §1 Non-Goals; §7 Risks; Q2 |
| 8 | `pop(...) is not None` drops `null` silently, but AC10 requires the warning (correctness, minor) | CONFIRM | Key presence is the intended trigger | M3 skeleton (`"persist_turn" in data`); §2 HTTP; §7 Patterns; server rows `[false/null]`; X8; AC10 |

Summary: **8** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/durable-conversation-memory.md` — update: new section "Suppressing a turn
    (`persist_turn=False`)": what it skips (appending the current turn to working memory, outbox /
    `TurnCompletedEvent`, its compaction commit, `MessageAddedEvent`/`Stage2…`, agent-memory
    response event) and what it does not (history read with its hydration/render side effects,
    guardrails, tools, invoke lifecycle events, usage); independent of
    `use_conversation_history`; honoured by `BaseBot.ask`/`ask_stream` only (not `conversation`,
    `invoke`, or subclasses with their own persistence); never settable from AgentTalk/ChatHandler
    bodies; a short repair-pass example calling `super().ask_stream(..., use_conversation_history=False,
    turn_id=turn_id, persist_turn=False)`.
- **API modules**:
  - `parrot.bots.base`
  - `parrot.bots.abstract`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Juan (Claude) | Initial draft from the product-owner request (navigator-report-builder FEAT-36 repair pass) |
| 0.2 | 2026-12-04 | Juan (Claude) | Q1–Q5 resolved by the product owner (recommendations accepted); independent review applied (8/8 CONFIRM): guarantee narrowed to the current turn's append/publish/compaction commit with preserved read-side writes documented; lifecycle test compares against an equivalent `True` run (no stream token change); new tests for guardrails, tools, propagated failure, `create_system_prompt` kwargs, nested agent, no publisher, AgentTalk streaming, `null` body value; mutation table X1–X8 and AC13 rewritten; AST-based Does-NOT-Exist evidence; DatabaseAgent routes described separately; handler strip warns on key presence |
