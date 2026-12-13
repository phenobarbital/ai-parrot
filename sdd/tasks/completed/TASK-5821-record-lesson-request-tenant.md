# TASK-5821: record_lesson writes under the request's memory scope, never another tenant's

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: critical
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5813, TASK-5816
**Assigned-to**: unassigned
**Discovered-from**: `issue:eb779cdc4439`

## Context

Ledger follow-up `issue:eb779cdc4439` (critical vulnerability, found by the FEAT-889 feature review and
reproduced by the reviewer). `AgentMemoryMixin._register_memory_tools` builds the agent-facing
`EpisodicMemoryToolkit` with `manager.namespace`, which carries the agent's **static** tenant
(`mixin.py:201`, namespace built at `mixin.py:55`). `cite_memory`, `search_episodic_memory` and
`get_warnings` already gate on the bound request scope (`current_memory_scope()` checked by
`_request_allowed` / `_namespace_allows`). `record_lesson` doesn't. It writes under `self._namespace`
whatever request is running. A lesson from a tenant-B request on that agent is therefore recorded under the
static tenant. The FEAT-889 dream cycle consolidates it into that tenant's brain and injects it into that
tenant's requests, and tenant B never sees it.

That breaks FEAT-889 incoming requirement **R4** ("the tenant passed to `search()` and recorded on episodes
is the server-resolved request tenant"). The spec gave R4 to the unification spec (FEAT-892), which is
already merged, so the fix is folded into FEAT-889 before `/sdd-done`. `wiki/memory/agent-brain.md`
documents the bug as a "Known limitation", and that text changes with the fix.

## Scope

- Add `EpisodicMemoryToolkit._lesson_namespace()`:
  - no bound scope → the configured namespace, unchanged (same rule as `_search` / `_warnings_namespace`);
  - bound scope outside the configured namespace (`_request_allowed` is False) → `None`;
  - otherwise → `MemoryNamespace` with tenant, agent, room, crew and model from the scope, and user and session
    from the configured namespace. That keeps explicit lessons agent-level, the visibility `recall_scopes`
    documents for them.
- `record_lesson` refuses when `_lesson_namespace()` is `None`: one WARNING log, and a non-leaking error string
  that doesn't name the configured tenant. Nothing is written. Otherwise it records under the returned namespace.
- Replace the "Known limitation: lesson tenant" section of `wiki/memory/agent-brain.md` with the new behaviour.
- Tests: a two-tenant test through the mixin and the real `BrainService`, plus a toolkit test for the derived
  dimensions, both in `test_service.py` (already in the Validation Contract).

**NOT in scope**: per-tenant toolkits for multi-tenant agents (a foreign tenant is refused, not served), making
explicit lessons user-scoped, the other FEAT-889 ledger follow-ups, and editing the spec.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/tools.py` | MODIFY | `_lesson_namespace()`; `record_lesson` writes under it or refuses |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Two-tenant mixin test + derived-dimension test |
| `wiki/memory/agent-brain.md` | MODIFY | Replace the known-limitation section |

## Codebase Contract (Anti-Hallucination)

Verified against `73f0252fc2` on `feat-FEAT-889-agent-brain`, 2026-12-01. `tools.py` is identical on `origin/dev`.

### Verified Imports

```python
from parrot.memory.agent_memory.runtime import bind_memory_scope, current_memory_scope, reset_memory_scope
from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.episodic.models import MemoryNamespace
from parrot.memory.episodic.tools import EpisodicMemoryToolkit
```

### Existing Signatures to Use

- `EpisodicMemoryToolkit.record_lesson(self, situation, lesson, category="decision", importance=5) -> str` — `tools.py:91`.
- `EpisodicMemoryToolkit._request_allowed(self, scope: object) -> bool` and
  `_namespace_allows(self, runtime_namespace: MemoryNamespace) -> bool` — `tools.py:232`, `tools.py:250`.
- `MemoryRequestScope` fields `tenant_id`, `agent_id`, `user_id`, `session_id`, `room_id`, `crew_id`, `model_id` —
  `agent_memory/models.py:67`.
- `AbstractBot._memory_request_scope(...)` takes the tenant from `current_tenant` or the static `tenant_id` —
  `bots/base.py:170`.
- `BrainService.run_now(tenant_id)` / `BrainService.search(query, tenant_id)` — `memory/dream/service.py`.

### Does NOT Exist

- A per-tenant `EpisodicMemoryToolkit` registered by the mixin. There is one toolkit, bound to the static tenant.
- Any tenant argument on `record_lesson`. The tenant must come from the bound scope, never from the LLM.

## Acceptance Criteria

- [x] **AC-1**: Through the mixin, a `record_lesson` call in a request of a tenant other than the agent's static
  tenant returns an error, writes no episode, and its lesson never appears in either tenant's brain.
- [x] **AC-2**: A request of the static tenant records the lesson under that tenant as an agent-level episode
  (`user_id` and `session_id` unset), and `run_now` consolidates it into that tenant's brain only.
- [x] **AC-3**: Inside a request the lesson carries the request's room (and crew/model); outside a request the
  configured namespace is used unchanged.
- [x] **AC-4**: The refusal message doesn't name the configured tenant.
- [x] **AC-5**: `wiki/memory/agent-brain.md` no longer documents the limitation and describes the behaviour.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

`test_record_lesson_follows_the_request_tenant_through_the_mixin` (AC-1, AC-2, AC-4) and
`test_record_lesson_takes_its_narrowing_dimensions_from_the_request` (AC-3). Mutation check: against the
pre-fix `tools.py`, both must fail.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:eb779cdc4439` in a baseline tree at `73f0252fc2`, then
fast-forwarded onto the live feature branch. Close with
`scripts/sdd/close_task.sh TASK-5821 agent-brain verified`.

## Completion Note

- Task: TASK-5821
- Feature: agent-brain
- Implementation SHA: 7f316f5378
- Closed at (UTC): 2026-12-01T11:51:25+00:00
- Fix commits: none
- Resolves: `issue:eb779cdc4439` (claimed by `/sdd-fix`)

Implemented as specified. `EpisodicMemoryToolkit._lesson_namespace()` picks the write namespace.
With no bound scope it is the configured namespace. A scope outside the configured namespace gives
`None`, so `record_lesson` logs a WARNING, returns "Error recording lesson: this request is outside the
agent's memory scope." and writes nothing. Otherwise the namespace comes from the request (tenant, agent,
room, crew, model) with user and session from the configured namespace, so explicit lessons stay
agent-level. `wiki/memory/agent-brain.md` replaces the "Known limitation: lesson tenant" section with the
new behaviour. For a multi-tenant agent, explicit lessons are recorded for its static tenant only.

Validation:
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`: 12 passed.
- FEAT-889 Validation Contract (all 13 targets): 113 passed.
- `test_manager_real_store.py`, `test_episodic_memory.py`, `agent_memory/test_facade.py` together with
  `test_service.py`: 98 passed.
- Mutation check: against the pre-fix `tools.py`, both new tests fail. The tenant-B lesson was recorded
  ("Lesson recorded ..."), and the roomed lesson was stored with `room_id=None`.
- `ruff check` and `black --check -l 120` are clean on the changed Python files; `parrot sdd task graph`
  and `parrot sdd techwiki check` pass.

Not reviewed by an independent reviewer. Not exercised against a live multi-tenant HTTP deployment.
