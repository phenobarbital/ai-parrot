# TASK-6009: HydrationInvalidError — a terminal outcome for an invalid chronological index

**Feature**: FEAT-957 — AbstractBot fixes: terminal invalid-index hydration and a visible wrapper BLOCK
**Spec**: `sdd/specs/bots-abstract-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:d92d8b354d1e`

---

## Context

Spec §3 Module 1. `ChatStorageHydrationSource._require_ready` reports an `invalid` index (a legacy turn with
a missing or unparseable timestamp, never repaired by the backfill) as `IndexNotReadyError`, which becomes the
retryable `HydrationNotReadyError`. The bot then retries a read that cannot succeed on every round. This task
gives that state its own exception so the bot (TASK-6010) can treat it as terminal.

---

## Scope

**Ladder**: R7 · reuses `HydrationNotReadyError` (`packages/ai-parrot/src/parrot/memory/hydration.py:23`), `_require_ready` (`packages/ai-parrot/src/parrot/storage/hydration.py:84`) · est. 10 LOC

- Add `HydrationInvalidError(HydrationNotReadyError)` to `parrot/memory/hydration.py`.
- Raise it from `ChatStorageHydrationSource._require_ready` when the state is `invalid` and the session is not
  deleted. Update the `_require_ready` and `load_turns` docstrings.
- Add two tests to `test_chat_storage_hydration_source.py`.

**NOT in scope**: `parrot/bots/abstract.py` (TASK-6010); exporting the class from `parrot/memory/__init__.py`
(deferred in the spec); `parrot/storage/errors.py` (no storage-level exception is added); the backends.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/hydration.py` | MODIFY | new exception class |
| `packages/ai-parrot/src/parrot/storage/hydration.py` | MODIFY | raise it for `invalid`; docstrings |
| `packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py` | MODIFY | two tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.hydration import (   # verified: packages/ai-parrot/src/parrot/storage/hydration.py:14-19
    HydrationNotReadyError,
    HydrationSource,
    HydrationUnavailableError,
    SessionDeletedError,
)
from parrot.storage.errors import ConversationDeletedError, IndexNotReadyError, StorageError  # verified: storage/hydration.py:21
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/hydration.py
class HydrationError(Exception):                  # line 15
class HydrationNotReadyError(HydrationError):     # line 23
class SessionDeletedError(HydrationError):        # line 27

# packages/ai-parrot/src/parrot/storage/hydration.py
class ChatStorageHydrationSource(HydrationSource):   # line 25
    async def load_turns(self, agent_name, user_id, session_id, max_turns):  # line 36
        # try: await self._require_ready(...) ... except (ConversationDeletedError, IndexNotReadyError, StorageError)
        # -> a HydrationError raised inside the try is NOT caught by these clauses and propagates as is
    async def _require_ready(self, agent_name: str, user_id: str, session_id: str) -> None:   # line 84
        state = await self._backend.get_index_state(user_id, agent_name, session_id)
        if state == "ready":
            return
        if await self._backend.is_deleted(user_id, agent_name, session_id):
            raise ConversationDeletedError(f"session {session_id} is deleted")
        raise IndexNotReadyError(f"index for session {session_id} is {state!r}")              # line 91

# packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py
# fixture `backend` (ConversationSQLiteBackend, line 25); helpers `_turn` (line 32), `_put` (line 38)
# backend.put_tombstone("u1", "agent-name", "<session>")   # used at line 67
```

### Does NOT Exist
- ~~`parrot.storage.errors.IndexInvalidError`~~ — does not exist and is not added.
- ~~`parrot.memory.HydrationInvalidError`~~ — do not add an export to `parrot/memory/__init__.py`.
- ~~`ConversationSQLiteBackend.set_index_state()`~~ — no public setter; the tests patch `get_index_state`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/hydration.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/storage/hydration.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/hydration.py#HydrationNotReadyError",
    "sym:packages/ai-parrot/src/parrot/storage/hydration.py#ChatStorageHydrationSource._require_ready",
    "sym:packages/ai-parrot/src/parrot/storage/hydration.py#ChatStorageHydrationSource.load_turns"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Deletion wins over `invalid`: keep the `is_deleted` check before the new branch.
- The new class subclasses `HydrationNotReadyError`, so existing `except HydrationNotReadyError` clauses keep
  catching it.
- The error message names the session id only, never stored content.

---

## Implementation Blueprint

### Steps (in order)
1. Add the class to `memory/hydration.py` — *why*: both the source and the bot import it from there.
2. Import it in `storage/hydration.py` and raise it in `_require_ready` — *why*: this is the only place that
   reads the index state before a hydration load.
3. Update the two docstrings — *why*: `load_turns` documents every outcome it raises.
4. Add the tests and run the validation command.

### `packages/ai-parrot/src/parrot/memory/hydration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class HydrationNotReadyError(HydrationError):' packages/ai-parrot/src/parrot/memory/hydration.py)
# AFTER — insert below the HydrationNotReadyError class body (anchor verified: memory/hydration.py:23), before SessionDeletedError
class HydrationInvalidError(HydrationNotReadyError):
    """The chronological index is invalid (a turn has a missing or unparseable timestamp).

    Terminal until the stored data is repaired: retrying the read cannot succeed.
    """
```
**Why**: a subclass keeps every existing handler working and lets the bot add a more specific clause.

### `packages/ai-parrot/src/parrot/storage/hydration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'raise IndexNotReadyError(f"index for session {session_id} is {state!r}")' packages/ai-parrot/src/parrot/storage/hydration.py)
# BEFORE — insert above `raise IndexNotReadyError(f"index for session {session_id} is {state!r}")` (verified: storage/hydration.py:91)
        if state == "invalid":
            raise HydrationInvalidError(f"chronological index is invalid (agent {agent_name}, session {session_id})")
```
Also: add `HydrationInvalidError,` to the `from parrot.memory.hydration import (` block (line 14, alphabetical,
before `HydrationNotReadyError,`); add `HydrationInvalidError: the chronological index is invalid (terminal).`
to the `Raises:` block of `load_turns`; rewrite the `_require_ready` docstring to state the order
(ready → deleted → invalid → not ready).

**Why**: the hydration error is raised directly because `load_turns` only translates storage errors; it
passes through the `try` untouched.

### `packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py` (MODIFY)
```python
# append at the end of the file; add HydrationInvalidError to the parrot.memory.hydration import block (line 9)
async def test_invalid_index_raises_hydration_invalid_error(backend, monkeypatch):
    async def invalid(user_id, agent_id, session_id):
        return "invalid"

    monkeypatch.setattr(backend, "get_index_state", invalid)
    source = ChatStorageHydrationSource(backend)
    with pytest.raises(HydrationInvalidError) as err:
        await source.load_turns("agent-name", "u1", "s1", 5)
    assert isinstance(err.value, HydrationNotReadyError)


async def test_deleted_session_wins_over_invalid_index(backend, monkeypatch):
    # FILL IN: same patch, plus `await backend.put_tombstone("u1", "agent-name", "s1")`;
    # expect SessionDeletedError — bounded by AC2
```
Extend `test_unready_index_raises_not_ready_but_deletion_wins` with one assertion that the `legacy` session's
error is not a `HydrationInvalidError` (use `pytest.raises(...) as err`).

### FILL IN checklist
- [ ] `test_deleted_session_wins_over_invalid_index` — body; bounded by AC2

---

## Acceptance Criteria

- [ ] `HydrationInvalidError` is importable from `parrot.memory.hydration` and subclasses `HydrationNotReadyError` (AC1)
- [ ] `invalid` → `HydrationInvalidError`; `invalid` + tombstone → `SessionDeletedError`; `pending` → `HydrationNotReadyError` that is not the subclass (AC2)
- [ ] `ruff check` clean on the three files
- [ ] The validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/storage/test_chat_storage_hydration_source.py -q`

---

## Test Specification

See the blueprint block for the test file.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug bots-abstract-fixes-2 --feature-id FEAT-957`).
2. Verify the Codebase Contract before writing code.
3. Implement the blueprint, complete the `FILL IN`, run the validation command with
   `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the three files listed above.

---

## Completion Note

Done in `19ef82584e`. `HydrationInvalidError(HydrationNotReadyError)` added; `_require_ready` raises it for an `invalid` index after the deletion check. Tests: `test_chat_storage_hydration_source.py` (10 passed), including the two new ones; the pending case asserts it is not the subclass. No deviation from the blueprint.

Validation contract run in the worktree (2026-12-04): 88 passed, 12 skipped.
