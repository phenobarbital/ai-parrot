# TASK-6010: AbstractBot — mark an invalid index once and stop retrying the hydration

**Feature**: FEAT-957 — AbstractBot fixes: terminal invalid-index hydration and a visible wrapper BLOCK
**Spec**: `sdd/specs/bots-abstract-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6009
**Assigned-to**: unassigned
**Discovered-from**: `issue:d92d8b354d1e`

---

## Context

Spec §3 Module 2. `AbstractBot._hydrate_history` turns `HydrationNotReadyError` into a `pending` history, and
a `pending` history is a miss on the next round. For an invalid index that means two cold-store reads and one
WARNING per round, forever. With `HydrationInvalidError` (TASK-6009) the bot marks the history `invalid`
once; later rounds are history hits.

---

## Scope

**Ladder**: R6 · reuses `install_history` (`packages/ai-parrot/src/parrot/memory/abstract.py:572`), `update_history` (`packages/ai-parrot/src/parrot/memory/abstract.py:480`) · est. 15 LOC

- Import `HydrationInvalidError` in `parrot/bots/abstract.py`.
- Add an `except HydrationInvalidError` clause to `_hydrate_history`, before the existing
  `(HydrationNotReadyError, HydrationUnavailableError)` clause. Update the method docstring.
- Add two tests to `test_load_or_hydrate_history.py`.

**NOT in scope**: `_hydration_pending`, `_load_or_hydrate_history`, `_assert_session_active` (unchanged — the
deletion guard still runs every round); `_propagate_output_verdict` (TASK-6011); any handler.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | import + `except` clause + docstring |
| `packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py` | MODIFY | two tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/src/parrot/bots/abstract.py:54-62 — one import block; add the new name to it
from ..memory.hydration import (
    HydrationError,
    HydrationNotReadyError,
    HydrationSource,
    HydrationUnavailableError,
    LocalSequenceAllocator,
    SequenceAllocator,
    SessionDeletedError,
)
from parrot.memory.hydration import HydrationInvalidError  # created by TASK-6009
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    @staticmethod
    def _hydration_pending(history) -> bool:    # line 3082 — true only for metadata['hydration']['state'] == 'pending'
    async def _hydrate_history(self, memory, source, user_id, session_id, existing) -> ConversationHistory:  # line 3139
        key = self.memory_key_id
        try:
            turns = await source.load_turns(self.name, user_id, session_id, self._hydration_window())
        except (HydrationNotReadyError, HydrationUnavailableError) as exc:     # line 3151
            self.logger.warning("hydration pending for %s/%s: %s", user_id, session_id, exc)
            if existing is not None:
                return existing
            await memory.install_history(
                user_id, session_id, [], chatbot_id=key, metadata={"hydration": {"state": "pending"}}
            )
            return await memory.get_history(user_id, session_id, chatbot_id=key) or await memory.create_history(
                user_id, session_id, chatbot_id=key
            )

# packages/ai-parrot/src/parrot/memory/abstract.py
class ConversationHistory:
    metadata: Dict[str, Any]                                              # line 289
class ConversationMemory(ABC):
    async def update_history(self, history: ConversationHistory) -> None:  # line 480
    async def install_history(self, user_id, session_id, turns, chatbot_id=None, *, metadata=None) -> bool:  # line 572
        # NX; only a history whose hydration state is 'pending' counts as absent

# packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py
class ScriptedSource(HydrationSource):   # line 55 — load_exc, turns, calls [("load_turns", name, max_turns), ("is_deleted", name)]
def _turn(tid: str, sec: int) -> ConversationTurn:   # line 79
async def _bot(source=None, **kw) -> BaseBot:        # line 84 — memory key "uuid-1", bot.conversation_memory is InMemoryConversation
```

### Does NOT Exist
- ~~`ConversationMemory.update_metadata()`~~ / ~~`set_metadata()`~~ — use `update_history(history)`.
- ~~`AbstractBot._hydration_invalid()`~~ — no new helper; the clause is inline.
- ~~a guard cache / TTL on `_assert_session_active`~~ — not part of this feature.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._hydrate_history",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._hydration_pending",
    "sym:packages/ai-parrot/src/parrot/memory/abstract.py#ConversationMemory.install_history",
    "sym:packages/ai-parrot/src/parrot/memory/abstract.py#ConversationMemory.update_history"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Clause order matters: `HydrationInvalidError` is a subclass of `HydrationNotReadyError`, so its clause must
  come first.
- The install is NX, like the pending path: never overwrite a history another worker installed meanwhile.
- One WARNING per marking; it names user and session, never content.

---

## Implementation Blueprint

### Steps (in order)
1. Add `HydrationInvalidError,` to the import block at `abstract.py:54` (alphabetical, before
   `HydrationNotReadyError,`) — *why*: the clause needs the name.
2. Insert the new clause — *why*: stops the per-round retry.
3. Extend the `_hydrate_history` docstring with the sentence from the spec skeleton.
4. Add the tests; run the validation command.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'except (HydrationNotReadyError, HydrationUnavailableError) as exc:' packages/ai-parrot/src/parrot/bots/abstract.py)
# BEFORE — insert above `except (HydrationNotReadyError, HydrationUnavailableError) as exc:` (verified: abstract.py:3151)
        except HydrationInvalidError as exc:
            # Terminal: the stored data must be repaired first, so do not retry on every round (issue:d92d8b354d1e).
            self.logger.warning("hydration disabled for %s/%s: %s", user_id, session_id, exc)
            invalid = {"hydration": {"state": "invalid"}}
            if existing is not None:
                existing.metadata.update(invalid)
                await memory.update_history(existing)
                return existing
            await memory.install_history(user_id, session_id, [], chatbot_id=key, metadata=invalid)
            return await memory.get_history(user_id, session_id, chatbot_id=key) or await memory.create_history(
                user_id, session_id, chatbot_id=key
            )
```
**Why**: `_hydration_pending` is true only for `pending`, so a history marked `invalid` is returned as a hit
by `_load_or_hydrate_history` on the next round and `load_turns` is not called again. `existing` is only ever
passed in when it is `pending`, so flipping it stops the retry for a session that was first unavailable.

### `packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py` (MODIFY)
```python
# add HydrationInvalidError to the parrot.memory.hydration import block (line 13)
# insert after test_pending_marker_never_overwrites_a_history_installed_meanwhile (anchor line 164, occurrences: 1)
async def test_invalid_index_is_marked_once_and_not_retried():
    source = ScriptedSource(load_exc=HydrationInvalidError("bad timestamp"))
    bot = await _bot(source)
    first = await bot._load_or_hydrate_history(bot.conversation_memory, "u", "s")
    assert first.metadata["hydration"]["state"] == "invalid"
    second = await bot._load_or_hydrate_history(bot.conversation_memory, "u", "s")
    assert second.metadata["hydration"]["state"] == "invalid"
    assert [c[0] for c in source.calls].count("load_turns") == 1
    assert [c[0] for c in source.calls].count("is_deleted") == 2  # the guard still runs every round


async def test_invalid_index_flips_an_existing_pending_history():
    # FILL IN: round 1 with HydrationUnavailableError -> pending; add a live turn with
    # conversation_memory.add_turn("u", "s", _turn("live", 50), chatbot_id="uuid-1"); round 2 with
    # HydrationInvalidError -> state "invalid", the live turn kept; round 3 -> load_turns count still 2
    # — bounded by AC4
```

### FILL IN checklist
- [ ] `test_invalid_index_flips_an_existing_pending_history` — body; bounded by AC4

---

## Acceptance Criteria

- [ ] After one round on an invalid index the history state is `"invalid"`; a second round does not call `load_turns` (AC3)
- [ ] An existing `pending` history is flipped to `invalid` and keeps its turns (AC4)
- [ ] The deletion guard runs on every round (AC5)
- [ ] `ruff check` clean on both files
- [ ] The validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_load_or_hydrate_history.py -q`

---

## Test Specification

See the blueprint block for the test file.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6009 must be `done`.
2. Verify the Codebase Contract (line numbers may have moved).
3. Implement, run the validation command with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the two files listed above.

---

## Completion Note

Done in `50878fd0cf`. `_hydrate_history` handles `HydrationInvalidError` before the not-ready clause: NX install with state `invalid`, or flip + `update_history` on an existing pending history; one WARNING. Tests: `test_load_or_hydrate_history.py` (13 passed), two new. The deletion guard still runs every round (asserted). Deviation from the blueprint (spec rev 0.2, commit that follows `bfc6e0545f`): the code review found that `update_history` rewrites the whole record and could drop a turn another worker added; both cases now go through one `install_history` call, so a settled pending history has its marker cleared instead of reading `invalid`.

Validation contract run in the worktree (2026-12-04): 88 passed, 12 skipped.
