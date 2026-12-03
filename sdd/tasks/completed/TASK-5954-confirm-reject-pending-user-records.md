# TASK-5954: Confirm and reject pending user records

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5952
**Assigned-to**: unassigned

---

## Context

Module 2 of the spec (§3 "Module 2: Confirm / reject", Phase 1). Records extracted as `inferred` are
stored `pending`, and today no operation moves them out of that state (F003). This task adds the only
transition out of `pending`: `confirm` (→ `active`) and `reject` (erased, and never re-proposed).
The agent-facing tools of TASK-5958 call it. It implements governing decision
`inferred-user-records-need-confirmation`.

---

## Scope

**Ladder**: R7 · reuses `_event_replay` `store.py:1061`, `_record_event` `:1081`, `_supersede` `:1217`, `_evidence_available` `:975`, suppression SQL in `forget` `:632` · est. ~70 LOC

- Add `"confirm"` and `"reject"` to `UserKnowledgeCommand.operation`. Both need `knowledge_id` and
  `expected_revision` and take no candidate.
- Add `UserMemoryStore.resolve_pending(command, *, scope)`, with the same transaction shape as `correct`.
- Write `tests/memory/user/test_confirm.py`.

**NOT in scope**: the agent tools (TASK-5958), schema confirmation (Phase 3), and any change to
`upsert`, `correct` or `forget` behaviour.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/models.py` | MODIFY | Two Literal values and a validator branch |
| `packages/ai-parrot/src/parrot/memory/user/store.py` | MODIFY | `resolve_pending` |
| `packages/ai-parrot/tests/memory/user/test_confirm.py` | CREATE | AC2–AC4 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.user.models import UserKnowledge, UserKnowledgeCandidate, UserKnowledgeCommand, UserMemoryReceipt  # memory/user/models.py:71,131,186,220
from parrot.memory.user.store import UserMemoryStore                # memory/user/store.py:118
from parrot.memory.agent_memory.models import MemoryRequestScope    # memory/agent_memory/models.py:89
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/user/models.py
class UserKnowledgeCommand(BaseModel):                       # line 186 (frozen, extra="forbid")
    operation: Literal["upsert", "correct", "forget"] = "upsert"    # line 195
    def _validate_operation(self) -> UserKnowledgeCommand:   # line 204; non-upsert ops already require
                                                             #   knowledge_id + expected_revision (209-211)
            if self.operation == "forget" and self.candidate is not None:   # line 215
                raise ValueError("forget takes no candidate")                # line 216
class UserKnowledge(BaseModel):                              # line 71 — status Literal includes "pending"; confirmed_at; supersedes_id

# packages/ai-parrot/src/parrot/memory/user/store.py
class UserMemoryStore:
    async def correct(self, command, *, scope) -> UserMemoryReceipt          # line 509 — transaction shape to copy (527-578)
    async def forget(self, command, *, scope) -> UserMemoryReceipt           # line 580 — suppression INSERT 632-639, event+row DELETE 640-652
    def _require_identity(scope) -> tuple[str, str, str]                     # line 878 (static)
    def _command_payload(command) -> str                                     # line 909 (static)
    def _context_key(context) -> str                                         # line 914 (static)
    def _knowledge_claim_key(cls, knowledge: UserKnowledge) -> str           # line 951 (classmethod)
    def _evidence_hash(reference: str) -> str                                # line 961 (static)
    async def _evidence_available(self, command, scope) -> bool              # line 975
    async def _event_replay(self, database, identity, event_id, command_payload) -> UserMemoryReceipt | None  # line 1061
    async def _record_event(self, database, identity, command, command_payload, receipt) -> None              # line 1081
    async def _knowledge_by_id(self, database, identity, knowledge_id) -> UserKnowledge | None                # line 1128
    async def _supersede(self, database, current, now) -> None                                                # line 1217
    async def _rollback(self, database) -> None                                                               # line 1230
    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]                               # line 674 (anchor)
```

### Does NOT Exist
- ~~`UserMemoryStore.confirm` / `.reject` / `.resolve_pending`~~: `grep -rn "async def confirm" memory/` → 0.
- ~~reusing `_matching_active` for the confirm supersede~~: it returns `None` unless the *candidate* is `explicit` (`store.py:1103-1126`), and a pending record is `inferred`. Write the lookup inline.
- ~~a derivative forget on reject~~: reject queues no `user_derivative_forgets` row (spec §2 Overview).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/user/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/user/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/user/test_confirm.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/user/models.py#UserKnowledgeCommand",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore.correct",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore.forget",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._event_replay",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._record_event",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._knowledge_by_id",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._supersede",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._evidence_available",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._knowledge_claim_key",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._evidence_hash"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Confirm is **in place**: same `knowledge_id`, same `revision`, provenance unchanged; `status` becomes `active`, and `confirmed_at` and `updated_at` become now. Rewrite both the `status`/`updated_at` columns and the `payload` JSON (`model_copy(update=...)` then `model_dump_json()`).
- Supersede-on-confirm: when the pending record has a non-null `normalized_key` and an `active` record with the same `kind`, `normalized_key` and `context_key` exists, call `_supersede` on it first and store its id in the confirmed record's `supersedes_id`.
- Reject mirrors `forget`'s suppression write (claim key and blocked evidence hashes), then deletes the record's events and the row. It queues **no** derivative forget. As a result, `upsert` of the same inferred claim with the same evidence returns `ignored` (AC3).
- `_record_event` is still called last, so a replayed `event_id` returns `duplicate` (AC4).
- The `forget` error message must stay byte-identical: `"forget takes no candidate"`.

---

## Implementation Blueprint

### Steps (in order)
1. Widen the `operation` Literal and the candidate check in the validator. *Why*: a confirm or reject that carries a candidate must fail at construction.
2. Add `resolve_pending` above `derivative_forget_principals`. *Why*: it keeps the mutation methods together. TASK-5952 placed `transaction()` at the same anchor, so the new method lands right after it.
3. Write the tests. *Why*: AC2–AC4.

### `packages/ai-parrot/src/parrot/memory/user/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    operation: Literal\["upsert", "correct", "forget"\] = "upsert"' memory/user/models.py)
# REPLACE line 195
    operation: Literal["upsert", "correct", "forget", "confirm", "reject"] = "upsert"

# occurrences: 1 (verified: grep -c '            if self.operation == "forget" and self.candidate is not None:' memory/user/models.py)
# REPLACE lines 215-216
            if self.operation in ("forget", "confirm", "reject") and self.candidate is not None:
                raise ValueError(f"{self.operation} takes no candidate")
```
**Why**: confirm and reject already inherit the `knowledge_id` + `expected_revision` requirement from
the `else` branch (lines 209-211). Only the candidate ban is new.

### `packages/ai-parrot/src/parrot/memory/user/store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def derivative_forget_principals(self)' memory/user/store.py)
# BEFORE — insert above `    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]:`
#          (verified: memory/user/store.py:674 before TASK-5952; re-locate with grep -n after it)
    async def resolve_pending(
        self,
        command: UserKnowledgeCommand,
        *,
        scope: MemoryRequestScope,
    ) -> UserMemoryReceipt:
        """Confirm or reject one ``pending`` record, idempotently by ``event_id``.

        Same transaction shape as ``correct``: ``BEGIN IMMEDIATE``, ``_event_replay``,
        ``_record_event``. Unknown target or unavailable evidence -> ``ignored``. Target not
        ``pending`` or revision mismatch -> ``conflict``.

        confirm: status -> ``active`` and ``confirmed_at`` = now, in place (same knowledge_id,
        same revision, provenance unchanged). An ``active`` record with the same kind,
        non-null normalized_key and context is superseded first and becomes ``supersedes_id``.
        reject: the record and its events are deleted and a suppression marker for its claim
        is written with the record's evidence hashes; no derivative forget is queued.

        Args:
            command: A ``confirm`` or ``reject`` command with target ID and expected revision.
            scope: Trusted principal used before any lookup or mutation.

        Returns:
            A receipt for the committed change, duplicate, conflict, or ignored target.

        Raises:
            ValueError: missing identity, or an operation other than confirm/reject.
        """
        identity = self._require_identity(scope)
        if command.operation not in ("confirm", "reject"):
            raise ValueError("invalid_parameters: resolve_pending requires a confirm or reject command")
        command_payload = self._command_payload(command)
        async with self._lock:
            database = await self._configure_locked()
            await database.execute("BEGIN IMMEDIATE")
            try:
                replay = await self._event_replay(database, identity, command.event_id, command_payload)
                if replay is not None:
                    await database.execute("COMMIT")
                    return replay
                current = await self._knowledge_by_id(database, identity, command.knowledge_id or "")
                if not await self._evidence_available(command, scope) or current is None:
                    receipt = UserMemoryReceipt(status="ignored")
                elif current.status != "pending" or current.revision != command.expected_revision:
                    receipt = UserMemoryReceipt(
                        knowledge_id=current.knowledge_id, revision=current.revision, status="conflict"
                    )
                else:
                    now = datetime.now(timezone.utc)
                    # FILL IN: confirm branch — inline SELECT of the active same-kind/key/context record
                    #   (bind identity), _supersede it, then UPDATE status/updated_at/payload of `current`
                    #   in place — bounded by Key Constraints, AC2
                    # FILL IN: reject branch — suppression INSERT ... ON CONFLICT as forget (lines 632-639)
                    #   with the record's evidence hashes, then DELETE its events and its row; no
                    #   user_derivative_forgets row — bounded by AC3
                    receipt = UserMemoryReceipt(
                        knowledge_id=current.knowledge_id, revision=current.revision, status="applied"
                    )
                await self._record_event(database, identity, command, command_payload, receipt)
                await database.execute("COMMIT")
                return receipt
            except BaseException:
                await self._rollback(database)
                raise
```
**Why this shape**: it is a line-for-line copy of `correct`'s transaction envelope (lines 527-578), so
replay, event recording and rollback behave identically. Only the two branch bodies are new
judgement, which is why the spec marks M2 as not delegation-eligible.

### `packages/ai-parrot/tests/memory/user/test_confirm.py` (CREATE)
```python
"""Confirm / reject of pending user records (FEAT-942 M2)."""

from __future__ import annotations

from pathlib import Path

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore

# FILL IN: _scope(), _inferred(value, key="units") and _resolve(op, event_id, knowledge_id, revision)
#   helpers mirroring tests/memory/user/test_store.py:13-55


async def test_confirm_activates_pending(tmp_path: Path) -> None:
    """pending -> active, confirmed_at set, profile now returns it (AC2)."""
    # FILL IN


async def test_confirm_supersedes_same_key_active(tmp_path: Path) -> None:
    """The previous active record becomes superseded."""
    # FILL IN


async def test_reject_erases_and_blocks_reproposal(tmp_path: Path) -> None:
    """Row and events gone; the same inferred upsert (same evidence) returns ignored (AC3)."""
    # FILL IN


async def test_resolve_conflicts_and_replay(tmp_path: Path) -> None:
    """Stale revision / non-pending -> conflict; same event_id -> duplicate (AC4)."""
    # FILL IN: also assert a confirm command with a candidate raises ValueError at construction
```

### FILL IN checklist
- [ ] `store.py::resolve_pending` confirm branch: supersede lookup with identity bound, in-place update (AC2).
- [ ] `store.py::resolve_pending` reject branch: suppression, deletes, no derivative forget (AC3).
- [ ] `test_confirm.py`: helpers and four test bodies.

---

## Acceptance Criteria

- [ ] AC2: `confirm` turns a `pending` record `active` with `confirmed_at` set; it is then delivered by `profile`.
- [ ] AC3: `reject` erases the record, and the same inferred claim is `ignored` when proposed again.
- [ ] AC4: `confirm`/`reject` on a non-pending record or a stale revision return `conflict`; a replayed `event_id` returns `duplicate`.
- [ ] Existing user-store tests still pass.
- [ ] `ruff check` is clean on the modified files.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/user/test_confirm.py -q`
- `pytest packages/ai-parrot/tests/memory/user/test_store.py -q`
- `pytest packages/ai-parrot/tests/memory/user/test_forget.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `user/test_confirm.py::test_confirm_activates_pending` | AC2 |
| `user/test_confirm.py::test_confirm_supersedes_same_key_active` | supersede on confirm |
| `user/test_confirm.py::test_reject_erases_and_blocks_reproposal` | AC3 |
| `user/test_confirm.py::test_resolve_conflicts_and_replay` | AC4 |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§2 Overview, §3 Module 2).
3. **Check dependencies**: TASK-5952 must be `done`. It edits `store.py` first.
4. **Verify the Codebase Contract**; re-locate the `derivative_forget_principals` anchor after TASK-5952.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5954 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note

- Implementation commit: 93eb109fcc (merge a5632f38e8); no review corrections.
- Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 343.5s · Tokens: n/a
- Validation: merge-tier `06be6d5a:chunk1:merge`, 136 passed, exit 0. Review: coder-review:ade01bd57d8ee1d16ba02426.
- Closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: the review was recorded after the
  TASK-5955 fix commit 4d5ebdf5e1, so its head_sha does not precede this task's own commit.
