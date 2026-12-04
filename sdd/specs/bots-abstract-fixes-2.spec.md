---
type: feature
base_branch: dev
feature_id: FEAT-957
projects: [ai-parrot]
tags: [bots, memory, guardrails, ledger-fix]
discovered_from: issue:d92d8b354d1e
docs:
  policy: required
  pages:
    - wiki/memory/durable-conversation-memory.md
  api_modules:
    - parrot.memory.hydration
---

# Feature Specification: AbstractBot fixes — terminal invalid-index hydration and a visible wrapper BLOCK

**Feature ID**: FEAT-957
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Two ledger issues about `AbstractBot` (`packages/ai-parrot/src/parrot/bots/abstract.py`), both claimed by the
`/sdd-fix` run for `fixgroup:4eb583966dbc`.

**`issue:d92d8b354d1e`** (tech debt, minor, from `spec:FEAT-886`). The issue lists five points. Three are
already fixed on `dev` and are not part of this spec:

- `AgentTalk` maps `SessionDeletedError` to HTTP 410 and `HydrationUnavailableError` to 503
  (`handlers/agent.py:2071–2075`).
- `DELETE /api/v1/threads/{id}` without `agent_id` returns 400 instead of writing a tombstone that fences
  nothing (`handlers/threads.py:392–395`).
- The cold fallback of `load_conversation` reads through `query_turn_window` (`storage/chat.py:517`).

One point is still open and is the subject of this spec. `ChatStorageHydrationSource._require_ready`
(`storage/hydration.py:84`) raises `IndexNotReadyError` for every state other than `ready`, so an `invalid`
index (a legacy turn with a missing or unparseable timestamp, which the backfill never repairs) is reported as
`HydrationNotReadyError`, the retryable "backfill not finished" outcome. `AbstractBot._hydrate_history`
(`abstract.py:3139`) then marks the history `pending`, and `_load_or_hydrate_history` (`abstract.py:3114`)
treats a `pending` history as a miss. Every round of that session therefore calls `load_turns` again (two
cold-store reads: `get_index_state` and `is_deleted`) and logs the same WARNING, for as long as the session
lives. The retry can never succeed.

The remaining point (the deletion guard is read on every round, also on a history hit) is the fail-closed
trade-off FEAT-886 accepted in its Known Risks. It is not changed here.

**`issue:eabc58316d0a`** (bug, low, from `spec:FEAT-893`). When an OUTPUT guardrail passes or transforms
`response.output`, `_propagate_output_verdict` (`abstract.py:3536`) runs the pipeline again on a distinct
presentation wrapper in `response.response`. If that second run BLOCKs, the wrapper is replaced by the
answer that passed (`abstract.py:3563–3564`). That fallback is deliberate and pinned by
`test_a_blocked_wrapper_falls_back_to_the_passing_output`: no unscanned text leaks and the response is not
blocked. But nothing records that a BLOCK happened: no log line, no metadata. The FLAG reports of the wrapper
run are discarded as well, so a flagging guardrail that fires only on the wrapper (the echoed question, the
source titles) is invisible to the caller.

### Goals
- G1. An `invalid` chronological index is a distinct, terminal hydration outcome: `HydrationInvalidError`, a
  subclass of `HydrationNotReadyError`. A deleted session still wins over it.
- G2. On that outcome `AbstractBot` logs one WARNING and later rounds of the session are history hits: no
  `load_turns` call and no WARNING. A new history carries `metadata["hydration"] = {"state": "invalid"}`; an
  existing `pending` history stops being pending. The round itself proceeds with the turns the hot tier has,
  as a `pending` round does today.
- G3. A wrapper the OUTPUT guardrails BLOCK still falls back to the passing answer and the response is still
  not blocked (`metadata["error"]` is not set). The event becomes observable:
  `metadata["output_wrapper_blocked"] = True`, `metadata["block_reason"]` when the guardrail gave one, and one
  WARNING log line.
- G4. The FLAG reports of the wrapper run reach `metadata["guardrails"]`, whether that run passed, transformed
  or blocked.
- G5. `wiki/memory/durable-conversation-memory.md` describes the fourth hydration outcome.

### Non-Goals (explicitly out of scope)
- Caching or skipping the per-round deletion guard. FEAT-886 accepted one guard read per round as the price of
  failing closed on a deleted session.
- Mapping `SessionDeletedError` / `HydrationUnavailableError` in `ChatHandler`, the stream handlers and the
  OpenAI-compatible handler. Those files are being changed by FEAT-952, FEAT-953 and FEAT-956; the gap is filed
  as a separate ledger issue by the `/sdd-fix` run.
- Repairing an invalid index, or re-reading its state on a timer. Once the data is repaired and the backfill
  marks the session `ready`, hydration resumes when the hot-tier history expires (`CHAT_HOT_TTL_HOURS`).
- Turning a wrapper BLOCK into a blocked response. The fallback to the passing answer is FEAT-894's decision.
- `issue:f6f1ae2ad07d` (fixed by PR #2252) and `issue:383c11dc6159` (depends on FEAT-956, not on `dev`), the
  other two members of the fix group.
- Deferred: exporting `HydrationInvalidError` from `parrot.memory` — nothing imports it from there; add it when
  a caller outside `parrot.bots` / `parrot.storage` needs it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5b6b09d675be8c466366327e6d3e5013d7e1b872be707d7c515177593096779f evaluation_digest=sha256:52ec711597214f4c32c64bcf79194c03aac2a87d025ef92ee539ea9fb67d1085 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Invalid index.** `parrot/memory/hydration.py` gains `HydrationInvalidError(HydrationNotReadyError)`. Being a
subclass, every existing `except HydrationNotReadyError` keeps catching it, so a `HydrationSource` or a caller
that does not know the new class behaves as today.

`ChatStorageHydrationSource._require_ready` keeps its order: `ready` returns; otherwise a deleted session
raises `ConversationDeletedError`; then an `invalid` state raises `HydrationInvalidError` directly and any
other state raises `IndexNotReadyError` as today. `load_turns` catches only storage errors and
`ValueError`/`TypeError`/`KeyError`, so the hydration error leaves it untouched.

`AbstractBot._hydrate_history` handles `HydrationInvalidError` in a clause placed before the existing
`(HydrationNotReadyError, HydrationUnavailableError)` clause:

- one call, `install_history(..., [], metadata={"hydration": {"state": "invalid"}})`, then return the stored
  history. With no existing history it installs (NX, like the pending path) a history marked `invalid`. With
  an existing `pending` history (the source was unavailable on an earlier round) the install is the atomic
  pending merge with nothing to prepend: it clears the pending marker and keeps every turn, including one
  another worker added meanwhile. `update_history` is not used: it rewrites the whole record from a snapshot
  and could drop such a turn (review finding, rev 0.2);
- log one WARNING naming the user and session.

`_hydration_pending` is unchanged: it is true only for `state == "pending"`, so an `invalid` history is a hit
on the next round. `ConversationMemory.install_history` already treats only `pending` as absent.

**Wrapper BLOCK.** In `_propagate_output_verdict`, the branch that scans a distinct wrapper:

- merges `wrapped.flag_reports` into `response.metadata["guardrails"]` when there are any;
- on `wrapped.blocked`, keeps `response.response = response.output`, sets
  `response.metadata["output_wrapper_blocked"] = True`, sets `response.metadata["block_reason"]` when
  `wrapped.reason` is set, and logs a WARNING with the reason (never the content).

`_run_output_pipeline` merges the reports of the `output` run after `_propagate_output_verdict` returns
(`abstract.py:3498–3499`), so for a guardrail that reported on both texts the report about `output` wins.

### Component Diagram
```
_load_or_hydrate_history
   ├─ guard (is_deleted)                      unchanged, every round
   ├─ hit (history not pending)  → return     an "invalid" history is a hit
   └─ miss / pending → _hydrate_history
         └─ source.load_turns
               ├─ turns                        → install, recheck guard         unchanged
               ├─ HydrationInvalidError        → mark "invalid", warn once      new
               └─ NotReady / Unavailable       → "pending", retried             unchanged

_run_output_pipeline → _propagate_output_verdict
   └─ distinct wrapper → pipeline.run(wrapper)
         ├─ flag_reports → metadata["guardrails"]                               new
         └─ blocked      → response = output, output_wrapper_blocked, WARNING   new marker
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.memory.hydration` | extends | one new exception class |
| `ChatStorageHydrationSource._require_ready` | modifies | raises the new class for `invalid` |
| `AbstractBot._hydrate_history` | modifies | new `except` clause |
| `AbstractBot._propagate_output_verdict` | modifies | flag merge + block marker |
| `ConversationMemory.install_history` | uses, unchanged | NX install / atomic pending merge |
| `AbstractBot._run_output_pipeline`, `PandasAgent._guard_answer` | consumers, unchanged | |

### Data Models
None.

### New Public Interfaces
```python
class HydrationInvalidError(HydrationNotReadyError): ...
```
Response metadata gains the optional key `output_wrapper_blocked: bool`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: invalid-index outcome | R7 | `HydrationNotReadyError` — verified: `packages/ai-parrot/src/parrot/memory/hydration.py:23`; `_require_ready` — verified: `packages/ai-parrot/src/parrot/storage/hydration.py:84`. Nothing distinguishes `invalid`: Does NOT Exist `HydrationInvalidError` (query: `git grep -n "HydrationInvalidError\|IndexInvalidError" -- packages`) | G1 | 1 exception class, 1 branch | ~10 |
| M2: terminal handling in the bot | R6 | `install_history` — verified: `packages/ai-parrot/src/parrot/memory/abstract.py:572` | G2 | one `except` clause | ~10 |
| M3: visible wrapper BLOCK | R6 | `PipelineOutcome.flag_reports` / `.reason` — verified: `packages/ai-parrot/src/parrot/bots/guardrails/pipeline.py:62` | G3, G4 | a few lines in one branch | ~10 |
| M4: wiki page | R6 | `wiki/memory/durable-conversation-memory.md:121` | G5 | one table row, one sentence | 0 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 1 · deferred 1 · est. new LOC 35

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | class name, base class, raise site and order fixed below | |
| M2 | yes | clause order, metadata value, log level fixed below | |
| M3 | yes | metadata keys, merge order, log level fixed below | |
| M4 | yes | row text fixed in §10 | |

### Module 1: Invalid-index outcome
- **Path**: `packages/ai-parrot/src/parrot/memory/hydration.py`, `packages/ai-parrot/src/parrot/storage/hydration.py`
- **Responsibility**: name the terminal outcome and raise it from the ChatStorage source.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/hydration.py  (modifies; add after HydrationNotReadyError, :23)
  class HydrationInvalidError(HydrationNotReadyError):  # HydrationNotReadyError verified: memory/hydration.py:23
      """The chronological index is invalid (a turn has a missing or unparseable timestamp).

      Terminal until the stored data is repaired: retrying the read cannot succeed.
      """

  # packages/ai-parrot/src/parrot/storage/hydration.py  (modifies _require_ready, :84)
  async def _require_ready(self, agent_name: str, user_id: str, session_id: str) -> None:
      """Raise unless the session's chronological index is ``ready``.

      Order: ``ready`` returns; a deleted session raises ``ConversationDeletedError``; an ``invalid`` index
      raises ``HydrationInvalidError``; any other state raises ``IndexNotReadyError``.
      """
  ```
  The `load_turns` docstring `Raises:` block gains `HydrationInvalidError: the chronological index is invalid.`

### Module 2: Terminal handling in the bot
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: stop retrying a hydration that cannot succeed.
- **Depends on**: Module 1 (imports `HydrationInvalidError`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/abstract.py  (modifies _hydrate_history, :3139; import block :54)
  async def _hydrate_history(self, memory, source, user_id, session_id, existing) -> ConversationHistory:
      """Load the newest window, install it atomically, recheck the guard, return the history.

      ``HydrationInvalidError`` is terminal: one WARNING is logged and later rounds are history hits. A new
      history is installed (NX) with ``metadata['hydration'] = {'state': 'invalid'}``; an existing pending
      history has its pending marker cleared by the same atomic install. Not-ready / unavailable stay
      ``pending`` and are retried.
      """
  ```
  The `except HydrationInvalidError` clause comes before `except (HydrationNotReadyError,
  HydrationUnavailableError)`. The signature does not change.

### Module 3: Visible wrapper BLOCK
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: record the wrapper run's BLOCK and FLAG reports.
- **Depends on**: nothing. Shares `abstract.py` with Module 2.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/abstract.py  (modifies _propagate_output_verdict, :3536)
  async def _propagate_output_verdict(
      self, response: AIMessage, original: str, pipeline: Any, ctx: GuardrailContext,
      blocked_text: Optional[str] = None,
  ) -> None:
      """Make the OUTPUT verdict reach ``response.response`` too (FEAT-886, FEAT-894).

      A wrapped string goes through the same pipeline: its FLAG reports are merged into
      ``metadata['guardrails']``. If that run BLOCKs, the wrapper is replaced by the answer that passed and
      the response is not blocked; ``metadata['output_wrapper_blocked'] = True`` (and ``block_reason`` when
      given) and a WARNING record it.
      """
  ```
  The docstring sentence "its report is discarded, only the rewritten text is used" is replaced accordingly.
  The `_run_output_pipeline` docstring is not changed.

### Module 4: Wiki page
- **Path**: `wiki/memory/durable-conversation-memory.md`
- **Responsibility**: document the fourth hydration outcome (§10).
- **Depends on**: Module 1 (names the class).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_invalid_index_raises_hydration_invalid_error` | M1 | `load_turns` on a backend whose `get_index_state` is `invalid` raises `HydrationInvalidError` (also an instance of `HydrationNotReadyError`) |
| `test_deleted_session_wins_over_invalid_index` | M1 | `invalid` + tombstoned raises `SessionDeletedError` |
| `test_invalid_index_is_marked_once_and_not_retried` | M2 | first round: state `invalid`, one `load_turns` call; second round: same history, still one call |
| `test_invalid_index_stops_the_retry_of_an_existing_pending_history` | M2 | a `pending` history stops being pending and keeps its live turns; a third round does not call `load_turns` |
| `test_a_blocked_wrapper_falls_back_to_the_passing_output` (extended) | M3 | still no `metadata["error"]`; `output_wrapper_blocked is True`, `block_reason == "div"` |
| `test_wrapper_flag_reports_reach_metadata` | M3 | a guardrail that FLAGs only on the wrapper text: its report is in `metadata["guardrails"]` |

Files: `packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py` (M1),
`packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py` (M2),
`packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py` (M3).

### Integration Tests
None new. `packages/ai-parrot/tests/integration/test_durable_conversation_memory.py` must stay green.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py
- packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
- packages/ai-parrot/tests/unit/memory/test_hydration_core.py
- packages/ai-parrot/tests/docs/test_durable_memory_docs.py
- packages/ai-parrot/tests/integration/test_durable_conversation_memory.py
markers: none

### Test Data / Fixtures
The existing helpers are enough: `ScriptedSource` (`load_exc`, `turns`, `guard_exc`) and `_bot` in
`test_load_or_hydrate_history.py`; `_bot`, `_passing_message` and the inline `Guardrail` subclass pattern in
`test_finalize_persist_turn.py`.

---

## 5. Acceptance Criteria

- [ ] AC1. `HydrationInvalidError` exists in `parrot.memory.hydration` and is a subclass of `HydrationNotReadyError`.
- [ ] AC2. `ChatStorageHydrationSource.load_turns` raises `HydrationInvalidError` for an `invalid` index and
      `SessionDeletedError` when that session is also tombstoned; a `pending` index still raises
      `HydrationNotReadyError` that is not a `HydrationInvalidError`.
- [ ] AC3. After one round on an invalid index the history's `metadata["hydration"]["state"]` is `"invalid"`,
      and a second round does not call `load_turns`.
- [ ] AC4. An existing `pending` history stops being pending and keeps its turns; it is settled by
      `install_history`, never by a whole-record `update_history`.
- [ ] AC5. The deletion guard still runs on every round, including rounds on an `invalid` history.
- [ ] AC6. A blocked wrapper: `response.response == response.output`, `"error" not in metadata`,
      `metadata["output_wrapper_blocked"] is True`, `metadata["block_reason"]` equals the guardrail's reason.
- [ ] AC7. FLAG reports of the wrapper run are in `metadata["guardrails"]`.
- [ ] AC8. The Validation Contract files pass.
- [ ] AC9. `wiki/memory/durable-conversation-memory.md` lists `HydrationInvalidError` (`parrot sdd techwiki check`).
- [ ] AC10. No breaking change to a public API; no public symbol, file or dependency beyond §3 and §6.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.memory.hydration import HydrationNotReadyError  # verified: packages/ai-parrot/src/parrot/memory/hydration.py:23
from parrot.storage.errors import ConversationDeletedError, IndexNotReadyError, StorageError  # verified: packages/ai-parrot/src/parrot/storage/hydration.py:21
# abstract.py imports the hydration names in one block:
from ..memory.hydration import (HydrationError, HydrationNotReadyError, ...)  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:54-62
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/memory/hydration.py
class HydrationError(Exception):                        # line 15
class HydrationUnavailableError(HydrationError):        # line 19
class HydrationNotReadyError(HydrationError):           # line 23
class SessionDeletedError(HydrationError):              # line 27

# packages/ai-parrot/src/parrot/storage/hydration.py
class ChatStorageHydrationSource(HydrationSource):      # line 25
    async def _require_ready(self, agent_name: str, user_id: str, session_id: str) -> None:  # line 84
        # state = await self._backend.get_index_state(user_id, agent_name, session_id)
        # ready -> return; is_deleted -> ConversationDeletedError; else IndexNotReadyError   # line 91
    def _translate(self, exc: Exception, agent_name: str, session_id: str) -> Exception:      # line 93

# packages/ai-parrot/src/parrot/memory/abstract.py
class ConversationHistory:                              # line 280
    metadata: Dict[str, Any]                            # line 289
class ConversationMemory(ABC):                          # line 379
    async def update_history(self, history: ConversationHistory) -> None:   # line 480
    async def install_history(self, user_id, session_id, turns, chatbot_id=None, *, metadata=None) -> bool:  # line 572
        # a history with metadata['hydration']['state'] == 'pending' counts as absent; any other is kept

# packages/ai-parrot/src/parrot/bots/abstract.py
_OUTPUT_BLOCKED_TEXT = "..."                            # line 235
class AbstractBot:
    @staticmethod
    def _hydration_pending(history) -> bool:            # line 3082  (true only for state == "pending")
    async def _load_or_hydrate_history(self, memory, user_id, session_id) -> ConversationHistory:  # line 3114
    async def _hydrate_history(self, memory, source, user_id, session_id, existing) -> ConversationHistory:  # line 3139
    async def _propagate_output_verdict(self, response, original, pipeline, ctx, blocked_text=None) -> None:  # line 3536

# packages/ai-parrot/src/parrot/bots/guardrails/pipeline.py
class PipelineOutcome(BaseModel):                       # line 62
    content: Optional[str]; blocked: bool; reason: Optional[str]; flag_reports: dict  # keyed by guardrail name
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `HydrationInvalidError` | `_require_ready` | `raise` | `storage/hydration.py:84` |
| `except HydrationInvalidError` | `memory.install_history` | method call | `memory/abstract.py:572` |
| wrapper flag merge | `response.metadata.setdefault("guardrails", {}).update(...)` | same idiom as | `bots/abstract.py:3498-3499` |

### Does NOT Exist (Anti-Hallucination)
- ~~`HydrationInvalidError`~~, ~~`IndexInvalidError`~~ — not in the repository before this feature
  (`git grep -n "HydrationInvalidError\|IndexInvalidError" -- packages` is empty). Only the first is added.
- ~~`parrot.memory.HydrationInvalidError`~~ — not exported from `parrot.memory` (Deferred, §1).
- ~~`ConversationMemory.update_metadata()`~~ / ~~`set_metadata()`~~ — not real methods. Do not use
  `update_history` here either (whole-record write); `install_history` is the only write.
- ~~`metadata["error"] = "security_block"` on a wrapper BLOCK~~ — must not be set (FEAT-894, pinned by test).
- ~~`AbstractBot._deletion_guard_cache`~~ or any guard TTL — not part of this feature.

### Edit Sites (Blueprint Anchors)

Verified against: `20d7697743`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/hydration.py` | MODIFY | `class HydrationNotReadyError(HydrationError):` | `hydration.py:23` | 1 |
| `packages/ai-parrot/src/parrot/storage/hydration.py` | MODIFY | `raise IndexNotReadyError(f"index for session {session_id} is {state!r}")` | `hydration.py:91` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `except (HydrationNotReadyError, HydrationUnavailableError) as exc:` | `abstract.py:3151` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `wrapped = await pipeline.run(alias, ctx)` | `abstract.py:3562` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    HydrationNotReadyError,` | `abstract.py:56` | 1 |
| `wiki/memory/durable-conversation-memory.md` | MODIFY | `\| \`HydrationNotReadyError\` \| the chronological index is not backfilled \| a \`pending\` history; retried and merged on a later round \|` | `durable-conversation-memory.md:121` | 1 |
| `packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py` | MODIFY | (append tests) | — | — |
| `packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py` | MODIFY | `async def test_pending_marker_never_overwrites_a_history_installed_meanwhile():` | `test_load_or_hydrate_history.py:164` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py` | MODIFY | `async def test_a_blocked_wrapper_falls_back_to_the_passing_output():` | `test_finalize_persist_turn.py:347` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The invalid path mirrors the pending path of `_hydrate_history` (NX install, then read back).
- Log through `self.logger`; a WARNING never carries response content, only the guardrail's reason label.
- Do not touch `parrot/clients/base.py`, the handlers, or `parrot/memory/__init__.py`.

### Known Risks / Gotchas
- **Custom `HydrationSource`.** A source that never raises the new class behaves as today.
- **Repaired data.** A session marked `invalid` in the hot tier stays so until that history expires or is
  deleted; hydration is not retried earlier. This is the stated behaviour (§1 Non-Goals).
- **Settled pending history carries no marker.** A history that was `pending` and is settled by the invalid
  outcome has no `hydration` key afterwards (the pending merge clears it); only a freshly installed one says
  `invalid`. Both are history hits. The WARNING is the record of why.
- **`block_reason` without `error`.** Callers that test `metadata["error"] == "security_block"`
  (`bots/data.py:1887`) are unaffected. A caller that keyed on `block_reason` alone would now see it on a
  delivered answer; none exists in the repository (`git grep -n "block_reason" -- packages` shows writers only).
- **Report precedence.** For a guardrail that reports on both texts, the `output` report overwrites the wrapper
  report, because `_run_output_pipeline` merges after the propagation.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:5b6b09d675be8c466366327e6d3e5013d7e1b872be707d7c515177593096779f evaluation_digest=sha256:52ec711597214f4c32c64bcf79194c03aac2a87d025ef92ee539ea9fb67d1085 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/bots-abstract-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: guardrails, ledger-fix
- Targets resolved: 0/0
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "guardrails",
      "ledger-fix"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/bots-abstract-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:52ec711597214f4c32c64bcf79194c03aac2a87d025ef92ee539ea9fb67d1085",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:5b6b09d675be8c466366327e6d3e5013d7e1b872be707d7c515177593096779f",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document — ledger-fix spec authored by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## Worktree Strategy

- **Isolation**: one feature worktree, `feat-FEAT-957-bots-abstract-fixes-2`.
- **Module dependency graph**: M2 → M1 (M2 imports `HydrationInvalidError`). M4 → M1 (names the class). M3 has
  no dependency.
- **Shared files**: `packages/ai-parrot/src/parrot/bots/abstract.py` is modified by M2 and M3; their tasks are
  serialized.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none. FEAT-956 (open PR #2250) also edits `abstract.py`
  (`allow_custom_llm`), in a different region.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/durable-conversation-memory.md` — update: add the row
    `HydrationInvalidError` | the chronological index is invalid (a turn with a missing or unparseable
    timestamp) | an `invalid` history; the round proceeds, hydration is not retried until that history expires;
    and change "The three errors derive" to four, noting that it subclasses `HydrationNotReadyError`.
- **API modules**:
  - `parrot.memory.hydration`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara (via /sdd-fix) | Initial spec from `issue:d92d8b354d1e` and `issue:eabc58316d0a` |
| 0.2 | 2026-12-04 | Jesus Lara (via /sdd-fix) | M2: settle an existing pending history through `install_history` instead of `update_history` (code-review finding: a whole-record write could drop a turn added concurrently). AC4 reworded. |
