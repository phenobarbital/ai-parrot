# TASK-5827: Queued forgets are handed over without the user forgetting again (R7)

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5826
**Assigned-to**: unassigned
**Discovered-from**: `issue:2504ff930098`

## Context

Deferred finding 3 of the codex review round 2 on TASK-5825 (`ed9c8e4a8d`), filed as `issue:2504ff930098`
(bug, major).

`forget_user_knowledge` commits the forget first. It then reads the forget's queue entries and marks the
requester's episodes `forgotten`. A failure in that second step is logged and swallowed, and the successful
receipt is returned. The entries stay in `user_derivative_forgets`, but nothing processes them unless the
caller replays the same forget command. The brain's drain only sees episodes already marked `forgotten`, so
it cannot recover the hand-off, and the derived pages stay readable.

TASK-5826 keys entries by principal, and a forget hands over every entry its principal has queued. So the
same user's next forget, under any event id, already finishes an earlier failed hand-off. This task removes
the need for that next forget.

## Scope

- `UserMemoryStore.derivative_forget_principals()`: the distinct principals with entries queued.
- `UnifiedMemoryManager.process_pending_forgets() -> int` (never raises): hands over each principal's
  entries on its own, so one principal whose episodes keep failing never holds up another.
- `UnifiedMemoryManager.configure()` runs it after configuring the subsystems. The agent mixin configures
  its manager on every start, so a restart finishes what a failed hand-off left.
- `forget_user_knowledge` hands over the principal's entries after every forget the store answered,
  whatever its status, and not only after an `applied` or `duplicate` forget.
- `wiki/memory/agent-brain.md`: how a failed hand-off is recovered.

**NOT in scope**: a drain-side consumer in `BrainService`, which does not own the user-memory store; a
periodic sweep while the process runs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/store.py` | MODIFY | `derivative_forget_principals` |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | `process_pending_forgets`, `configure`, sweep on every forget |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Recovery by the next forget and by `configure` |
| `wiki/memory/agent-brain.md` | MODIFY | Recovery of a failed hand-off |

## Codebase Contract (Anti-Hallucination)

Verified against TASK-5826 on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.user.store import ForgetPrincipal, UserMemoryStore
from parrot.memory.unified.manager import UnifiedMemoryManager
```

### Existing Signatures to Use

- `UserMemoryStore.derivative_forgets(principal, *, limit=500)`, `complete_derivative_forgets(principal,
  episode_ids)` (TASK-5826).
- `UnifiedMemoryManager._forget_source_episodes(principal) -> int` (TASK-5826), `configure(**kwargs)`,
  `_subsystems()` — `memory/unified/manager.py`.
- `AgentMemoryMixin.configure(app)` calls `manager.configure()` — `memory/agent_memory/mixin.py:68`.
  `create_memory_manager` does not call it.

### Does NOT Exist

- Any reader of `user_derivative_forgets` other than a forget of the same principal, before this task.

## Acceptance Criteria

- [x] **AC-1**: After a forget whose hand-off failed, the same user's next forget of another fact, under
  another event id, marks both facts' episodes `forgotten` and empties the queue.
- [x] **AC-2**: `process_pending_forgets()` finishes one principal's entries while another principal's
  episode reads keep failing, and returns the number of episodes marked.
- [x] **AC-3**: A manager opened on the same database after a restart finishes the remaining entries in
  `configure()`.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

`test_a_failed_hand_off_is_finished_by_the_users_next_forget` (AC-1) and
`test_configure_hands_over_what_a_failed_hand_off_left_queued` (AC-2, AC-3) in
`tests/memory/dream/test_service.py`.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:88963719257b` (group `fixgroup:0cef79991bfe`) in a baseline tree at
the feature HEAD, after TASK-5826. Close with `scripts/sdd/close_task.sh TASK-5827 agent-brain verified`.

## Completion Note

- Task: TASK-5827
- Feature: agent-brain
- Implementation SHA: a8ba53ad90
- Closed at (UTC): 2026-12-01T14:37:21+00:00
- Resolves: `issue:2504ff930098` (claimed by `/sdd-fix`, actor `agent:sdd-fix:b416f3a2`)

Implemented as specified. Behaviour to know:
- Recovery points are the principal's next forget (any status, under any event id), every
  `UnifiedMemoryManager.configure()`, and a direct `process_pending_forgets()` call. The agent mixin calls
  `configure()` on start. `create_memory_manager` (the memory toolkit's path) does not, so there only the next
  forget recovers. Nothing sweeps periodically while the process runs. A drain-side consumer would need
  `BrainService` to own the user-memory store, which is out of scope.
- `_forget_source_episodes` reads at most 500 entries per pass and loops until the principal's queue is
  empty. It stops if a pass removes nothing, so it cannot spin on entries another sweep is clearing.

Validation (baseline tree at `a8ba53ad90`, `PYTHONPATH=<tree>/packages/ai-parrot/src`):
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/user/test_forget.py -q`:
  33 passed.
- Mutation check: removing the sweep from `configure()` fails
  `test_configure_hands_over_what_a_failed_hand_off_left_queued`.
- `packages/ai-parrot/tests/memory/` plus `test_brain_admin_mount.py`: 587 passed, 7 skipped, 1 failed. The
  same pre-existing `test_cross_session_recall` failure as TASK-5826.
- `ruff check` and `black --check -l 120` on the changed files: clean.

Review fixes (codex, on `06e66f86cc..c267f06787`), `3f659b21bc`:
- Finding 4 (CONFIRM): `AgentMemoryToolkit._open()` builds its manager with `create_memory_manager` and never
  runs `configure()`, so a toolkit reopen did not recover. `_open()` now calls `process_pending_forgets()`
  (`packages/ai-parrot/src/parrot/memory/agent_memory/toolkit.py`, a file outside this task's original list).
  The recovery points are now the principal's next forget, every `configure()`, every toolkit open, and a
  direct call. There is still no periodic sweep while a process runs.
- Test: `test_the_memory_toolkit_hands_over_queued_forgets_when_it_opens`. Removing the call fails it.
