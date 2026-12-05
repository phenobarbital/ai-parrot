# TASK-6123: `persist_turn` keyword on ask/ask_stream (bot gate + abstract declarations)

**Feature**: FEAT-975 — `persist_turn` flag and host-authorized session identity
**Spec**: `sdd/specs/agent-persist-turn-flag.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec Part A, Modules 1 and 2 (Worktree Strategy T1). navigator-report-builder FEAT-36 runs an
internal repair pass inside one user turn (`super().ask_stream(repair_prompt,
use_conversation_history=False, turn_id=<same id>)`); today that pass is saved and published as if
the user had typed it (spec §1 Problem Statement — Part A). This task adds a keyword-only
`persist_turn: bool = True` to `BaseBot.ask` / `BaseBot.ask_stream` (and the `AbstractBot`
declarations) and gates every write path of the §2 "Persistence path inventory" (A1–A4, S1–S7, S9)
**above** the shared persistence funnel. The funnel in `abstract.py` (`_persist_finalized_turn`,
`_save_or_snapshot_turn`, `save_conversation_turn`) is NOT touched.

---

## Scope

**Ladder (M1)**: R6 · reuses the single persistence call of `ask` (`base.py:2269`), the single stream save closure `_save_stream_turn` (`base.py:2834`, guard `:2837`), agent-memory completions (`:2282`, `:2972`), HITL re-entries (`:1631`, `:2524`) · est. ~15 LOC
**Ladder (M2)**: R6 · reuses `AbstractBot.ask` (`abstract.py:6065`), `ask_stream` (`abstract.py:6120`) · est. ~8 LOC

- Add `*, persist_turn: bool = True,` (keyword-only) after `tenant: Optional[str] = None,` in
  `BaseBot.ask` and `BaseBot.ask_stream`, with the docstring entry fixed by the M1 skeleton.
- Forward `persist_turn=persist_turn,` in both HITL re-entry calls.
- `ask`: wrap the `_persist_finalized_turn(...)` + `_complete_agent_memory(...)` pair (the ask
  occurrence) in `if persist_turn:`. `_stored_text` stays computed **outside** the gate (FEAT-971
  reads it for `AfterInvokeEvent`).
- `ask_stream`: add `not persist_turn or` as the second term of `_save_stream_turn`'s first
  condition (covers S1–S6 and S9 through the one closure); prefix the agent-memory condition
  (S7) with `persist_turn and `.
- `AbstractBot.ask` / `AbstractBot.ask_stream` (declarations only): same keyword-only parameter
  and a docstring line/sentence.
- Create `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py` with every M1/M2 row of
  spec §4 "Unit Tests" (the bot table, 23 rows incl. parametrisations).
- Prove the X1–X6b rows of the spec §4 Mutation table (AC13 for this task's mutations).

**NOT in scope**: handler body strip and the wiki page (TASK-6124); `session()` / `permission.py`
(TASK-6125 — it edits a different hunk of `abstract.py`); `conversation()` / `invoke()`,
`PandasAgent`, `VoiceBot`, `DatabaseAgent` (`_GRAPH_ASK_OPTIONS`) (spec Q2 — no change); the
`_post_response_memory_hook` / `_on_post_ask` hooks (Q3 — unchanged); any `ContextVar`; any change
to `_publishes_turns` or the funnel; an `AfterInvokeEvent` marker (Q4).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | keyword-only param ×2, docstrings ×2, HITL forwards ×2, `ask` gate, `_save_stream_turn` guard, S7 condition |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | keyword-only param + docstring on the abstract `ask` / `ask_stream` declarations only |
| `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py` | CREATE | spec §4 bot rows (M1, M2) |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `3a6110b9f8` (2026-12-05): every §6 Edit Sites anchor of this task has
> the same occurrence count and line as the spec (base `1cb42cceda`) — no drift.

### Verified Imports
```python
# tests (all verified at 3a6110b9f8)
from parrot.bots.base import BaseBot                              # test_turn_publish_after_save.py:13
from parrot.memory import InMemoryConversation                    # test_turn_publish_after_save.py:15
from parrot.models import AIMessage                               # test_turn_publish_after_save.py:17
from parrot.models.responses import CompletionUsage               # test_turn_publish_after_save.py:18
from parrot.memory.compaction.models import ContextBudget         # test_ask_stream_compaction_commit.py:10
from parrot.core.exceptions import BudgetExhausted                # base.py:24 (relative form)
from parrot.core.events.lifecycle.events import (                 # events/__init__.py __all__
    BeforeInvokeEvent, AfterInvokeEvent, MessageAddedEvent, Stage2CompactionNeededEvent,
)
from parrot.core.events.lifecycle.events.memory import TurnCompletedEvent   # abstract.py:66
from navigator_eventbus.lifecycle.base import LifecycleEvent      # invoke.py:10
from parrot.human.journal import HitlEventJournal                 # tests/human/test_hitl_audit_ingress.py:19
from parrot.human.events import HitlLifecycleEvent                # tests/human/test_hitl_audit_ingress.py:17
from parrot.exceptions import PublicAgentError                    # exceptions.py:68
from .test_turn_publish_after_save import Client, RecordingPublisher, _bot   # Client :21, RecordingPublisher :59, _bot :75; precedent test_finalize_persist_turn.py:25
from .test_invoke_event_content import _record, _terminals, _StubOutputGuardrail   # :137, :149, :195
# fixture `make_bot` — tests/unit/bots/conftest.py:318 (tests/unit/bots/__init__.py exists → relative imports work)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py (3a6110b9f8)
class BaseBot(AbstractBot):
    async def ask(self, question: str, ..., trace_context=None, tenant: Optional[str] = None, **kwargs) -> AIMessage
        # tenant param line 1564; docstring tenant entry 1584-1585; HITL re-entry `tenant=tenant,` 1631
        # `_stored_text = await self._stored_turn_text(response, _plain_answer)` 2268
        # `await self._persist_finalized_turn(` 2269 ... `await self._complete_agent_memory(` 2282-2286
    async def ask_stream(self, question: str, ..., trace_context=None, tenant: Optional[str] = None, **kwargs)
        # tenant param 2488; docstring 2497-2498; HITL re-entry `tenant=tenant,` 2524
        async def _save_stream_turn(error_text: Optional[str], commit: Any = None) -> None  # closure 2834, guard 2837
        # S7 condition 2972; agent-memory call 2973
    async def _complete_agent_memory(self, *, scope, question: str, response_text: Optional[str]) -> None  # 320
# packages/ai-parrot/src/parrot/bots/abstract.py (3a6110b9f8)
class AbstractBot:
    def _publishes_turns(self, user_id, session_id) -> bool          # 3109 (unchanged)
    async def ask(..., trace_context: Optional[TraceContext] = None, **kwargs) -> AIMessage        # 6065; param 6083; docstring `**kwargs:` 6112
    async def ask_stream(..., trace_context: Optional[TraceContext] = None, **kwargs)             # 6120; param 6137; docstring 6145
# packages/ai-parrot/src/parrot/tools/manager.py:956  ToolManager.register_tool(name=..., function=...)
# packages/ai-parrot/src/parrot/clients/base.py:1719  AbstractClient._execute_tool(name, params)
# abstract.py:2143 — the bot copies its tool_manager to self._llm when the client has one (verify in
#   the test; if the client does not share it after configure(), register on bot._llm.tool_manager — spec §4)
```

### Does NOT Exist
- ~~A `persist_turn` parameter/keyword anywhere in `packages/*/src`~~ — verify by AST, not grep:
  `git grep persist_turn` matches the unrelated private helper `AbstractBot._persist_turn_unit`.
- ~~A suppression `ContextVar`~~ — none, and none is to be added.
- ~~`BaseBot._post_response_memory_hook`~~ — only probed with `hasattr` (`base.py:2303`); no definition.
- ~~`persist_turn` on `conversation()` / `invoke()`~~ — out of scope (lands in `**kwargs`).
- ~~`kwargs.get("persist_turn")`~~ — never read the flag from `**kwargs` (X6a/X6b mutation).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._complete_agent_memory",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._persist_finalized_turn"
  ]
}
```
`ask` / `ask_stream` already exceed the R4 budgets (grandfathered); this task adds only the
parameter, docstring lines, one `if`, one guard term, one condition term and two forwards.

---

## Implementation Notes

### Key Constraints
- Keyword-only (after a bare `*`) so no positional call changes meaning and the flag never lands in
  `**kwargs` (which `ask_stream` forwards to `create_system_prompt`, `ask` too).
- Gate **inside** `_save_stream_turn` (its first condition), not at each call site: S1–S6 and S9 all
  call that one closure (three call sites). The outer predicates repeated before the S1 and S6 calls
  stay unchanged.
- Leave `_stored_text` and the compaction commit computation outside the gate (commit built,
  never written — A3/S5).
- "Nothing persisted" in tests = no increment after a post-setup snapshot (spec §4): deep-copied
  `turns`/`metadata`, `len(publisher.events)` when a publisher is attached, no
  `MessageAddedEvent`/`Stage2CompactionNeededEvent` after the snapshot. Behaviour-preservation rows
  compare a `persist_turn=False` run against an equivalent `True` run, never absolute values.
- No `MagicMock`/`SimpleNamespace` for bot, memory or publisher (spec §4 Test Data) — only the LLM
  client is a double.
- Mutation proof: apply each of X1–X6b **alone**, see every "Required RED" test fail, restore by
  re-applying the edit (never `git checkout` of a file with uncommitted work).

### References in Codebase
- `tests/unit/bots/test_turn_publish_after_save.py` — `Client` modes `ok`/`explode`/`hang`
  (`:21`–`:52`), disconnect/cancel tests (`:162`, `:171`) to mirror.
- `tests/unit/bots/test_ask_stream_compaction_commit.py:58`–`:66` — `ContextBudget` bot setup.
- `tests/unit/bots/test_invoke_event_content.py` — event recording helpers.
- `tests/human/test_hitl_audit_ingress.py:24`–`:47` — `RecordingJournal` pattern.

---

## Implementation Blueprint

### Steps (in order)
1. `base.py` signatures + docstrings (both methods) — *why*: AC1; keyword-only keeps positional calls intact.
2. `base.py` HITL re-entries — *why*: AC9; the re-entry re-calls `BaseBot.ask`/`ask_stream` with explicit keywords and would drop the flag.
3. `base.py` `ask` gate, `_save_stream_turn` guard, S7 condition — *why*: AC2–AC5, AC12.
4. `abstract.py` declarations (edit by anchor: TASK-6125 later inserts lines into `session()` above them) — *why*: AC1.
5. Tests, then the X1–X6b mutation proof — *why*: AC13.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -cF '        tenant: Optional[str] = None,' base.py → 1564 ask, 2488 ask_stream) — edit BOTH
# AFTER each:
        *,
        persist_turn: bool = True,

# occurrences: 1 (verified: grep -cF '                Ignored by bots without SkillRegistryMixin.' base.py → 1585, ask docstring)
# AFTER it (ask docstring):
            persist_turn: When False the turn is neither saved to conversation memory nor published
                to the turn bus, and its agent-memory response event is not recorded — whatever
                ``use_conversation_history`` says. Everything else (LLM input, guardrails, tools,
                lifecycle events, usage) is unchanged. For internal passes such as a repair
                prompt; never set it from a client request.

# occurrences: 1 (verified: grep -cF '                forwarded. Ignored by bots without SkillRegistryMixin.' base.py → 2498)
# AFTER it (ask_stream docstring): the same `persist_turn:` entry (same indentation, 12 spaces).

# occurrences: 2 (verified: grep -cF '                    tenant=tenant,' base.py → 1631 ask, 2524 ask_stream) — edit BOTH
# AFTER each:
                    persist_turn=persist_turn,

# ask — occurrences of '                await self._persist_finalized_turn(': 3 (910 conversation,
#   1220 invoke, 2269 ask). Disambiguate: the one directly after
#   `                _stored_text = await self._stored_turn_text(response, _plain_answer)` (1 occurrence, 2268).
# WRAP lines 2269-2286 (both awaits, arguments unchanged) under:
                if persist_turn:
                    await self._persist_finalized_turn(
                        ...                                  # unchanged arguments, +4 indent
                    )
                    await self._complete_agent_memory(
                        scope=_memory_scope,
                        question=question,
                        response_text=_stored_text,
                    )

# occurrences: 1 (verified: grep -cF '                        if _stream_saved or not (' base.py → 2837)
# REPLACE that line with:
                        if _stream_saved or not persist_turn or not (

# occurrences: 1 (verified: grep -cF '                    if full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:' base.py → 2972)
# REPLACE with:
                    if persist_turn and full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:
```
**Why this shape**: spec §2 Persistence path inventory — A1/A4 gated by the one `if`, S1–S6/S9 by
the closure guard, S7 by the condition term; nothing else in the methods changes (G2).

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 3 (verified: grep -cF '        trace_context: Optional[TraceContext] = None,' abstract.py → 5378 conversation [NOT edited], 6083 ask, 6137 ask_stream)
# FILL IN: disambiguate — edit the 2nd (inside `async def ask(`) and 3rd (inside `async def ask_stream(`) only. AFTER each:
        *,
        persist_turn: bool = True,

# occurrences: 3 (verified: grep -cF '            **kwargs: Additional arguments for LLM' abstract.py → 5396, 5823 [NOT edited], 6112 ask)
# BEFORE the 3rd (ask docstring):
            persist_turn: When False the turn is not saved to conversation memory nor published to
                the turn bus (honoured by BaseBot.ask). Never set it from a client request.

# occurrences: 1 (verified: grep -cF '        model information, etc.).' abstract.py → 6145)
# AFTER it (ask_stream docstring):
        ``persist_turn=False`` (keyword-only) neither saves nor publishes the turn (honoured by
        BaseBot.ask_stream); never set it from a client request.
```
**Why**: AC1 requires the abstract declarations to carry the same keyword-only contract (X5a–X5c).

### `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py` (CREATE)
```python
"""FEAT-975 Part A — persist_turn=False persists nothing; everything else is unchanged."""
from __future__ import annotations

import asyncio
import copy
import inspect

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.abstract import AbstractBot
from parrot.core.events.lifecycle.events import (
    AfterInvokeEvent, BeforeInvokeEvent, MessageAddedEvent, Stage2CompactionNeededEvent,
)
from parrot.core.exceptions import BudgetExhausted
from parrot.exceptions import PublicAgentError
from parrot.memory.compaction.models import ContextBudget

from .test_turn_publish_after_save import Client, RecordingPublisher, _bot
from .test_invoke_event_content import _record, _terminals, _StubOutputGuardrail


async def _snapshot(bot, uid, sid, publisher):
    """Post-setup snapshot (spec §4 'Nothing persisted'): independent copies, never live objects."""
    # FILL IN: get_history(uid, sid, chatbot_id=bot.memory_key_id) → (deepcopy(turns), deepcopy(metadata)) or None;
    #          len(publisher.events) when publisher is not None
    raise NotImplementedError


# One test per spec §4 bot row (names verbatim; parametrise exactly as the spec's [..] suffixes):
# test_ask_persist_false_persists_nothing[history=True/False]          A1
# test_ask_stream_persist_false_persists_nothing[history=True/False]   S1
# test_ask_stream_absorbed_error_partial_not_persisted                 S2 (Client mode="explode")
# test_ask_stream_caller_cancel_not_persisted[cancel/aclose]           S3 (Client mode="hang")
# test_budget_partial_not_persisted[ask/ask_stream]                    A2, S4
# test_compaction_not_committed[ask/ask_stream]                        A3, S5 (ContextBudget(window=50_000))
# test_public_error_partial_not_persisted                              S6 (PublicAgentError("x", code="bad_input"))
# test_output_stream_block_after_prefix_not_persisted                  S9
# test_invoke_event_content_unchanged[ask/ask_stream × plain/transformed/blocked]  (make_bot fixture)
# test_agent_memory_not_completed[ask/ask_stream]                      A4, S7 (recording async complete_memory)
# test_llm_input_identical[ask/ask_stream]                             AC6
# test_flag_never_reaches_create_system_prompt[ask/ask_stream]         AC6
# test_lifecycle_events_still_fire[ask/ask_stream]                     AC7 (tokens equal between runs: 3/5 ask, None/None stream)
# test_guardrails_still_run[ask/ask_stream]                            G2 (INPUT/OUTPUT/OUTPUT_STREAM)
# test_tool_still_runs                                                 G2
# test_failure_still_emits_invoke_failed[ask/ask_stream]               G2
# test_nested_agent_call_keeps_its_persistence                         AC8
# test_no_publisher_still_suppresses_local_write[ask/ask_stream]
# test_repair_pass_same_turn_id_leaves_turn_intact                     AC8 (FEAT-36 scenario)
# test_no_ids_still_publishes_nothing                                  AC8
# test_hitl_reentry_forwards_flag[ask/ask_stream]                      AC9 (RecordingJournal pattern)
# test_default_is_true[ask/ask_stream]                                 G4
# test_flag_is_keyword_only                                            AC1 (BaseBot + AbstractBot, KEYWORD_ONLY, default True)
# FILL IN: bodies — each bounded by its spec §4 row; small client/guardrail subclasses live in this file.
```
**Why this shape**: one new file holds every bot row (spec §4); helpers are imported, not copied.

### FILL IN checklist
- [ ] `_snapshot` + the post-call comparison helper — bounded by spec §4 "Nothing persisted".
- [ ] Budget / public-error / stream-blocking / kwargs-recording client and guardrail subclasses.
- [ ] Every test body — bounded by its §4 row and AC1–AC9, AC12.
- [ ] Tool sharing check for `test_tool_still_runs` (abstract.py:2143).
- [ ] Mutation proof X1–X6b (record which test went RED in the Completion Note).

---

## Acceptance Criteria

- [ ] AC1 — four declarations carry keyword-only `persist_turn: bool = True`, documented.
- [ ] AC2–AC5, AC12 — no append / publish / compaction commit / agent-memory event for a
      `persist_turn=False` round on every A/S path of the inventory.
- [ ] AC6–AC9 — LLM input, lifecycle events, guardrails, tools, failures, nested calls, HITL unchanged.
- [ ] AC11 — the pre-existing regression suites below pass unchanged.
- [ ] AC13 (this task's rows) — X1, X2, X3, X4a, X4b, X5a–X5g, X6a, X6b each turn their "Required RED" tests RED when applied alone.
- [ ] `ruff check` clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_turn_publish_after_save.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py -q`
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_ingress.py -q`

---

## Test Specification

See the blueprint block for `test_persist_turn_flag.py` and spec §4 "Unit Tests" (bot table) and
"Mutation table" rows X1–X6b.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-persist-turn-flag --feature-id FEAT-975`).
2. Read the spec (§2 Part A in full, §4 bot table and Mutation table). 3. No dependencies.
4. Re-run the `grep -cF` anchors above; edit by anchor, not by line.
5. Mark `"in-progress"` in `sdd/tasks/index/agent-persist-turn-flag.json`.
6. Implement from the blueprint. 7. Run the Validation Commands and the mutation proof.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6123 agent-persist-turn-flag verified`.
10. Fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-05
**Notes**: persist_turn added keyword-only to BaseBot/AbstractBot ask+ask_stream, HITL forwards, ask gate, _save_stream_turn guard, S7 term. 42 tests in test_persist_turn_flag.py. Mutation proof X1-X6b: every Required RED test went RED applied alone (X5f/X5g/X6a/X6b/X1/X2 also tripped extra regressions as expected). Regression suites green (turn_publish, finalize_persist, compaction_commit, invoke_event_content). test_hitl_audit_ingress.py has 2 pre-existing failures (TestAgentTalkIngress: SimpleNamespace request has no .app in enforce_agent_talk_rate_limit) unrelated to this change.

**Deviations from spec**: none
