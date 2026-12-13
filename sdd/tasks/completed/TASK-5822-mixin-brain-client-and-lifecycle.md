# TASK-5822: The mixin's brain gets its own LLM client, fails closed without one, and is rebuilt after cleanup

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5809, TASK-5811, TASK-5813, TASK-5816, TASK-5821
**Assigned-to**: unassigned
**Discovered-from**: `issue:fa7aed1ab8fa`, `issue:d4a429333878`

## Context

Two ledger follow-ups from the FEAT-889 feature review, both on `AgentMemoryMixin`'s brain wiring:

- `issue:fa7aed1ab8fa` (major vulnerability). `_configure_brain` builds `BrainService` without `llm_client`,
  so every cycle uses the lessons-only heuristic. That copies agent-written lessons verbatim. `redact_text`
  strips secrets only, and a preference recorded as `decision` bypasses `excluded_categories`. No
  personal-data check runs. Owner decision (2026-12-01, `/sdd-fix` session): **give the brain its own
  client, and fail closed without one**. The mixin builds an independent client the same way the
  user-memory extraction client is built. If none can be built, the brain consolidates nothing and the
  mixin logs a warning.
- `issue:d4a429333878` (major bug). `_release_memory_resources` (and `cleanup()`) stop the brain but keep
  `self.brain_service`. The next `configure()` builds a new manager but reuses the old service, still bound
  to the closed `manager.episodic`, so its cycles abort. Fix: discard a service the mixin built itself; an
  injected one is the owner's and is kept.

The parent spec allows the heuristic for a runner without a client (spec §2 "With no LLM client, the
heuristic path uses `lesson_learned` only"). That rule stays the default for injected services. Only the
mixin-built brain turns it off, so the spec is not edited.

## Scope

- `AgentMemoryMixin._independent_client_factory()`: the extraction-client construction rule, extracted
  unchanged from `_bind_extraction_client` (`memory_extraction_client_factory`, else a fresh client from
  `_llm_config` when it carries no live `client_instance`). `_bind_extraction_client` calls it.
- `AgentMemoryMixin._build_brain_client()`: one client from that factory; `None` when there is no factory,
  or when the factory returns `None` or the live response client (`self._llm`).
- `_configure_brain` (mixin-built service only): pass that client as `llm_client`, pass
  `DreamConfig(heuristic_distill=False, distill_model=<client.model when a non-empty str>)`, record
  ownership (`_brain_owned`, `_brain_client`), and log a WARNING when no client exists.
- `DreamConfig.heuristic_distill: bool = True`, and `DreamCycleRunner.run_cycle` returns an empty,
  non-aborted report without collecting anything when there is no client and the flag is False. The
  watermark is unchanged.
- `AgentMemoryMixin._discard_owned_brain()`: once a mixin-built brain is stopped (or never started), drop
  `brain_service` and close its client. It is called from `_release_memory_resources` and `cleanup()`.
- `wiki/memory/agent-brain.md`: describe the mixin's client, the fail-closed rule and the rebuild.
- Tests in `test_service.py` and `test_runner_privacy.py` (both in the Validation Contract). TASK-5821's
  mixin test gets a stub brain client, because the mixin's brain no longer consolidates without one.

**NOT in scope**: changing the heuristic default for injected services, editing the spec, the other
FEAT-889 ledger follow-ups, a per-call client factory inside `BrainService`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py` | MODIFY | Brain client, ownership, discard on release/cleanup |
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | `DreamConfig.heuristic_distill` |
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | Fail-closed early return in `run_cycle` |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Mixin client / fail-closed / rebuild tests; stub client for TASK-5821's test |
| `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` | MODIFY | Runner fail-closed tests |
| `wiki/memory/agent-brain.md` | MODIFY | Mixin brain behaviour |

## Codebase Contract (Anti-Hallucination)

Verified against `f11063819b` on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.agent_memory import AgentMemoryMixin
from parrot.memory.dream import BrainService, DistilledKnowledge, DreamConfig
from parrot.memory.dream.models import DreamConfig
from parrot.memory.dream.service import BrainService
```

### Existing Signatures to Use

- `BrainService.__init__(self, agent_id, episodic_store, brain_root=None, llm_client=None, interval_hours=24.0, config=None)`
  — `memory/dream/service.py:44`.
- `DreamCycleRunner.run_cycle(self, state: DreamState) -> DreamCycleReport` — `memory/dream/runner.py:115`;
  the LLM call is `self._llm_client.ask(prompt=..., model=self._config.distill_model, ...)`.
- `AgentMemoryMixin._bind_extraction_client(self, manager)` — `memory/agent_memory/mixin.py:216`.
- `AgentMemoryMixin._release_memory_resources(self, manager)` and `cleanup(self)` — `mixin.py:330`, `mixin.py:156`.

### Does NOT Exist

- A client factory parameter on `BrainService`: it takes one client instance, so the mixin owns and closes it.
- Any personal-data check on the heuristic path.

## Acceptance Criteria

- [x] **AC-1**: A mixin-built brain with no independent client logs a warning, and a cycle over a lesson-bearing
  episode writes no page and is not aborted.
- [x] **AC-2**: With `memory_extraction_client_factory`, the mixin-built brain uses that client and its model,
  writes a page through the LLM path, and the client is closed on `cleanup()`.
- [x] **AC-3**: A factory that returns the live response client is not used, and that client is not closed.
- [x] **AC-4**: After `cleanup()`, `configure()` builds a new brain bound to the new manager's episodic store; an
  injected `brain_service` survives `cleanup()`.
- [x] **AC-5**: A runner with `heuristic_distill=False` and no client consolidates nothing and keeps the episode
  collectable; with a client it still distills.
- [x] **AC-6**: `wiki/memory/agent-brain.md` describes the new mixin behaviour.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`

## Test Specification

`test_mixin_brain_without_client_fails_closed` (AC-1), `test_mixin_brain_uses_independent_client` (AC-2),
`test_mixin_brain_rejects_the_response_client` (AC-3), `test_mixin_rebuilds_owned_brain_after_cleanup` (AC-4),
`test_disabled_heuristic_consolidates_nothing_without_client` and `test_disabled_heuristic_keeps_the_llm_path`
(AC-5). Mutation check: removing the runner guard, the discard, the client argument or the
`heuristic_distill=False` option each fails at least one of them.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:fa7aed1ab8fa` in a private baseline tree at `73f0252fc2`, rebased
onto TASK-5821 (`f11063819b`), then fast-forwarded onto the live feature branch. Close with
`scripts/sdd/close_task.sh TASK-5822 agent-brain verified`.

## Completion Note

- Task: TASK-5822
- Feature: agent-brain
- Implementation SHA: 0e533b57f7
- Closed at (UTC): 2026-12-01T11:59:05+00:00
- Fix commits: none
- Resolves: `issue:fa7aed1ab8fa`, `issue:d4a429333878` (claimed by `/sdd-fix`)

Implemented as specified. `_independent_client_factory()` is the extraction rule moved out of
`_bind_extraction_client` without behaviour change; `_build_brain_client()` takes one client from it and
refuses `None` or the live response client. The mixin-built brain gets that client, distills with the
client's `model` when it is a non-empty string, and always runs with `heuristic_distill=False`. Without a
client the mixin logs "brain consolidation disabled: …" and every cycle returns an empty, non-aborted report
before collecting, so the watermark stays put and lessons are consolidated once a client exists.
`_discard_owned_brain()` runs after the stop in both `_release_memory_resources` and `cleanup()`: a stopped
(or never-started) mixin-built brain is dropped and its client closed, so the next `configure()` rebuilds it
on the new manager's episodic store. An injected `brain_service` is never dropped or closed.

Interaction with TASK-5821: its `test_record_lesson_follows_the_request_tenant_through_the_mixin` relied on
the heuristic copying the lesson through a client-less mixin brain. It now sets
`memory_extraction_client_factory = _DistillClient` (a stub that distills the prompt's lessons), so its
tenant assertions still hold through the LLM path.

Validation:
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`: 27 passed.
- FEAT-889 Validation Contract (all 13 targets): 119 passed.
- `packages/ai-parrot/tests/memory/agent_memory/`: 90 passed; `memory/episodic/`: 81 passed, 2 skipped.
- `memory/unified/`: 129 passed, 1 failed — `test_cross_session_recall.py::test_user_knowledge_reaches_new_session`
  also fails against the unmodified `f11063819b` code (user-memory extraction prompt), unrelated to this task.
- Mutation check: disabling the runner guard, the discard, the client argument or `heuristic_distill=False`
  each fails at least one new test.
- `ruff check` / `black --check -l 120`: clean on the changed lines (pre-existing B905 and formatting drift in
  `runner.py` / `models.py` left untouched); `check_task_graph`: clean (wave 7, exclusive with TASK-5821).

The default `DreamConfig.distill_model` is a Gemini model, so before this change a non-Gemini client injected
without a matching `distill_model` would fail every distill. The mixin now passes the client's own model.
Not reviewed by an independent reviewer. Not exercised against a live LLM provider.
