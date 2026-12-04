# TASK-6056: A second ask_human during a HITL resume suspends the turn again

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6055
**Assigned-to**: unassigned
**Discovered-from**: `issue:6347a0263f69`

---

## Context

`_handle_hitl_resume_inner` re-raises `HumanInteractionInterrupt` (a second `ask_human` while resuming),
expecting the suspend handler to catch it. The resume branch of `AgentTalk._post_with_agent` returned before
the `try` block holding that handler, and nothing else in `agent.py` handles the interrupt, so the request
failed and no `SuspendedExecution` was persisted. Found by code reading during FEAT-949 fixes.

TASK-6055 moved the resume into the turn's `try` block (so it runs with the user's tools). This task pins
the consequence: the interrupt now reaches the suspend handler, which persists the turn with the resume's
dataset context and returns the paused envelope. It depends on TASK-6055 because both edit `agent.py`.

---

## Scope

- Correct the comment on the re-raise in `_handle_hitl_resume_inner` to name the handler that catches it.
- Test: a resume whose `_handle_hitl_resume` raises the interrupt returns HTTP 200 with a paused envelope
  and persists a `SuspendedExecution` carrying the new interaction id, session, user, tool-loop state, the
  resume's dataset context and the bot name.

**NOT in scope**: the suspend handler body (unchanged); the frontend handling of a paused envelope on a resume.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | re-raise comment |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | re-suspend test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.core.exceptions import HumanInteractionInterrupt                       # core/exceptions.py
from parrot.human.suspended_store import SuspendedExecution, SuspendedExecutionStore
```

### Existing Signatures to Use
```python
HumanInteractionInterrupt(prompt: str, interaction_id: Optional[str] = None, policy_id: Optional[str] = None)
# attributes set after construction: tool_call_id, agent_name, messages
SuspendedExecutionStore.save(self, suspended: SuspendedExecution, ttl: int)
# the suspend handler calls hitl_manager._get_redis(), _load_interaction(), delivery_id_for()
```

---

## Acceptance Criteria

- [ ] A second `ask_human` during a resume returns HTTP 200 with `status == "paused"` and the new
      interaction id and question.
- [ ] The persisted `SuspendedExecution` carries the resume's dataset context and the bot name.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`

---

## Completion Note

- Task: TASK-6056
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: f69c0f3a6f07cafda46f0a1bb790c8f904857a48
- Closed at (UTC): 2026-12-04T14:46:56+00:00
- Resolves: `issue:6347a0263f69`

The behaviour change comes from TASK-6055 (`9627c6ebcf`): the resume runs inside the turn's `try`. This
commit pins it with `test_second_question_during_resume_suspends_the_turn_again`: HTTP 200 paused envelope,
and a `SuspendedExecution` carrying `t2`, the session, the user, the tool-loop state, `dataset_context="verizon"`
and the bot name. It also corrects the re-raise comment. The suspend handler body was left in place: moving
it into a helper would conflict with dev's `delivery_id` additions (FEAT-951) in that block. Mutation check:
the test fails on `6097b47291` code (the interrupt escapes `_post_with_agent`).
The re-suspend uses the request's `session_id`/`user_id`, as a first-turn suspend does, rather than
`suspended.session_id`; they're the same for a resume from the same web session.
