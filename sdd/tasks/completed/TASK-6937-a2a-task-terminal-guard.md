# TASK-6937: Make terminal task states absorbing in the core Task model

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (Terminal transitions), model half. `Task.working`, `Task.complete` and `Task.fail` assign
`self.status` unconditionally, so a late result overwrites an acknowledged cancellation. This task makes the
first terminal outcome final inside the model. TASK-6943 then routes every server write through it.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `Task.complete` (`packages/ai-parrot/src/parrot/a2a/models.py:494`) · est. 110 LOC (module total, shared with TASK-6943)

- Add `Task._transition_terminal(status, artifact=None) -> bool`.
- Guard `working`, `complete` and `fail` so a terminal task is left unchanged. Keep their fluent return value.
- Terminal states: `COMPLETED`, `FAILED`, `CANCELED`, `REJECTED`. `INPUT_REQUIRED` and `AUTH_REQUIRED` are not terminal.
- Unit tests crossing each terminal state with each writer.

**NOT in scope**: server handlers, cancellation, worker handles, streams (TASK-6943); wire serialization.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot/src/parrot/a2a/models.py` | MODIFY | `_transition_terminal` and guarded writers |
| `packages/ai-parrot/tests/test_a2a_v1_models.py` | MODIFY | Absorbing-state tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.a2a.models import Task, TaskState, TaskStatus, Artifact, Message  # models.py:472, :34, :313, :362, :238
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/a2a/models.py:472  (a @dataclass)
class Task:
    id: str
    context_id: str
    status: TaskStatus
    artifacts: List[Artifact] = field(default_factory=list)
    history: List[Message] = field(default_factory=list)
    metadata: Optional[Dict[str, Any]] = None

    @classmethod
    def create(cls, context_id: Optional[str] = None) -> "Task": ...        # :483
    def working(self, message: Optional[str] = None) -> "Task": ...         # :490
    def complete(self, response: Any) -> "Task": ...                        # :494
    def fail(self, error: str) -> "Task": ...                               # :499

# TaskStatus(state=TaskState.X, message=Optional[Message])                  # :313
# Artifact.from_response(response, name="response") -> Artifact             # :436
# Message.agent(text) -> Message
# TaskState members (:34): UNSPECIFIED, SUBMITTED, WORKING, COMPLETED, FAILED, CANCELED,
#                          INPUT_REQUIRED, REJECTED, AUTH_REQUIRED
```

### Does NOT Exist

- `Task._transition_terminal` — this task adds it.
- `Task.cancel()`, `Task.is_terminal`, `TaskState.is_terminal()`, a module constant `TERMINAL_STATES` — none
  exists. Do not add a public one; keep the set private (`_TERMINAL_STATES`).
- `TaskState.CANCELLED` (double L) — the member is `CANCELED`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/a2a/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_a2a_v1_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/a2a/models.py#Task",
    "sym:packages/ai-parrot/src/parrot/a2a/models.py#TaskState"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- No `await` anywhere in these methods: status and artifact are committed together (spec §2 Data Models).
- `Task` is a dataclass: add no new dataclass field. A private module-level frozenset holds the terminal set.
- Existing behaviour on a live task is unchanged, including the artifact appended by `complete`.

---

## Implementation Blueprint

### Steps (in order)

1. Add `_TERMINAL_STATES` right above `class Task:` — because both the model and its tests need one definition.
2. Add `_transition_terminal` and rewrite the three writers to use the guard.
3. Add the tests.

### `packages/ai-parrot/src/parrot/a2a/models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class Task:' packages/ai-parrot/src/parrot/a2a/models.py) — models.py:472
# Insert ABOVE the `@dataclass` decorator that precedes `class Task:`:
_TERMINAL_STATES = frozenset({TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELED, TaskState.REJECTED})
```

```python
# occurrences: 1 each (verified by grep -n on the three def lines: models.py:490, :494, :499)
# REPLACE the bodies of working / complete / fail and add _transition_terminal directly above `def working`:
    def _transition_terminal(self, status: TaskStatus, artifact: Optional[Artifact] = None) -> bool:
        """Commit one terminal outcome and its artifact atomically.

        Returns:
            True when this call set the terminal state, False when the task was already terminal.
        """
        if self.status.state in _TERMINAL_STATES:
            return False
        if artifact is not None:
            self.artifacts.append(artifact)
        self.status = status
        return True

    def working(self, message: Optional[str] = None) -> "Task":
        """Mark the task as working. A terminal task is left unchanged."""
        if self.status.state not in _TERMINAL_STATES:
            self.status = TaskStatus(state=TaskState.WORKING, message=Message.agent(message) if message else None)
        return self

    def complete(self, response: Any) -> "Task":
        """Record the result only when completion wins. A terminal task is left unchanged."""
        if self.status.state not in _TERMINAL_STATES:
            self._transition_terminal(TaskStatus(state=TaskState.COMPLETED), Artifact.from_response(response))
        return self

    def fail(self, error: str) -> "Task":
        """Record a failure only on a live task."""
        self._transition_terminal(TaskStatus(state=TaskState.FAILED, message=Message.agent(error)))
        return self
```

**Why this shape**: `complete` checks the state before calling `Artifact.from_response` so a late response is
never converted or stored. `_transition_terminal` is the single write point TASK-6943 will call for
cancellation. Signatures and return values are fixed by the spec's Interface Skeleton.

### `packages/ai-parrot/tests/test_a2a_v1_models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class TestTaskStateV1:' packages/ai-parrot/tests/test_a2a_v1_models.py) — :12
# Append at the end of the file. Add to the imports if missing: pytest, Task, TaskState, TaskStatus.
_TERMINAL = [TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELED, TaskState.REJECTED]


class TestTerminalStateIsAbsorbing:
    """TASK-6937 — the first terminal outcome is final."""

    @pytest.mark.parametrize("state", _TERMINAL)
    @pytest.mark.parametrize("writer", ["working", "complete", "fail"])
    def test_terminal_state_is_absorbing(self, state, writer) -> None:
        task = Task.create()
        assert task._transition_terminal(TaskStatus(state=state)) is True
        before = (task.status, list(task.artifacts), list(task.history))
        # FILL IN: call the writer by name with a suitable argument, then assert status object identity,
        # artifacts and history equal `before` — bounded by AC12.
        ...

    def test_second_terminal_transition_returns_false(self) -> None:
        # FILL IN: cancel first, then _transition_terminal(COMPLETED, artifact) returns False and appends nothing.
        ...

    @pytest.mark.parametrize("state", [TaskState.INPUT_REQUIRED, TaskState.AUTH_REQUIRED])
    def test_resumable_states_are_not_terminal(self, state) -> None:
        # FILL IN: a task in `state` still accepts complete() and ends COMPLETED with one artifact.
        ...
```

### FILL IN checklist

- [ ] Three test bodies above.

---

## Acceptance Criteria

Covers: AC12

- [ ] After any terminal state, `working`, `complete` and `fail` change neither status, artifacts nor history.
- [ ] `_transition_terminal` returns `True` once and `False` afterwards.
- [ ] `INPUT_REQUIRED` and `AUTH_REQUIRED` remain resumable.
- [ ] Existing tests in the file still pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_a2a_v1_models.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src`.

---

## Test Specification

See `TestTerminalStateIsAbsorbing` in the blueprint.

---

## Agent Instructions

1. Read this file and spec §3 Module 5.
2. Verify the Codebase Contract against the source before editing.
3. Implement exactly the two files above.
4. Run the Validation Commands.
5. Commit only these files: `feat(transport-lifecycle): TASK-6937 — absorbing terminal task states`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Terminal states are absorbing through _transition_terminal and guarded writers; 53 tests pass.
Reuse Assessment | terminal guard | existing class | in-place change
Decision | R6 | the existing model | edit in place
Close | omitted: none | unverified: none | residual: none

**Deviations from spec**: none
