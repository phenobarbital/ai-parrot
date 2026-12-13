# TASK-5989: BaseBot trusted ingress scope across coroutine and streaming APIs

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5984
**Assigned-to**: unassigned

## Context

Implements spec §3 M6 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Add journal binding and ingress fallback to BaseBot.ask/ask_stream/invoke/conversation, preserving exact public signatures and all existing finally/stream behavior.

**Ladder**: M6: ingress | R7 | `bots/base.py:1382`, server `handlers/agent.py:1586`; gap N6 | G1, G5–G6, AC7, AC12, AC16 | Message scope and ingress/resume hooks | 130 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5984: hitl_message_scope and current_hitl_message; overlapping ingress test file. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Bind only a journal service attribute; never store user correlation on the shared bot |
| `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` | MODIFY | Append after dependency-created TestMessageScope |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.bots.base import BaseBot
from parrot.human.journal import HitlEventJournal  # TASK-5982
from parrot.human.ingress import hitl_message_scope, current_hitl_message  # TASK-5984
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/bots/base.py:168
class BaseBot(AbstractBot):
# packages/ai-parrot/src/parrot/bots/base.py:1382
async def ask(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, search_type: str='similarity', search_kwargs: dict=None, metric_type: Optional[str]=None, use_vector_context: bool=True, use_conversation_history: bool=True, return_sources: bool=True, memory: Optional[Callable]=None, ensemble_config: dict=None, ctx: Optional[RequestContext]=None, permission_context: Optional[Any]=None, a2ui_surface_state: Optional[Any]=None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]]=None, system_prompt: Optional[str]=None, output_mode: OutputMode=OutputMode.DEFAULT, format_kwargs: dict=None, use_tools: bool=True, trace_context=None, tenant: Optional[str]=None, **kwargs) -> AIMessage:
# packages/ai-parrot/src/parrot/bots/base.py:2252
async def ask_stream(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, search_type: str='similarity', search_kwargs: dict=None, metric_type: Optional[str]=None, use_vector_context: bool=True, use_conversation_history: bool=True, return_sources: bool=True, memory: Optional[Callable]=None, ensemble_config: dict=None, ctx: Optional[RequestContext]=None, permission_context: Optional[Any]=None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]]=None, output_mode: OutputMode=OutputMode.DEFAULT, system_prompt: Optional[str]=None, use_tools: bool=True, trace_context=None, tenant: Optional[str]=None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:
# packages/ai-parrot/src/parrot/bots/base.py:865
async def invoke(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, use_conversation_history: bool=True, memory: Optional[Callable]=None, ctx: Optional[RequestContext]=None, response_model: Optional[Type[BaseModel]]=None, **kwargs) -> AIMessage:
# packages/ai-parrot/src/parrot/bots/base.py:368
async def conversation(self, question: str, session_id: Optional[str]=None, user_id: Optional[str]=None, search_type: str='similarity', search_kwargs: dict=None, metric_type: Optional[str]=None, use_vector_context: bool=True, use_conversation_history: bool=True, return_sources: bool=True, return_context: bool=False, memory: Optional[Callable]=None, ensemble_config: dict=None, mode: str='adaptive', ctx: Optional[RequestContext]=None, output_mode: OutputMode=OutputMode.DEFAULT, format_kwargs: dict=None, system_prompt: Optional[str]=None, use_tools: Optional[bool]=None, trace_context=None, **kwargs) -> AIMessage:
```

### Does NOT Exist

- No existing `HitlLifecycleEvent`, durable HITL journal, PostgreSQL HITL projection or original-message scope exists on the authoring base; only prior tasks supply those new symbols.
- `RedisStreamsBackend.stop_consumer` does not exist in installed 0.4.1; use its verified `close()` lifecycle. `BusCore` publish/dispatch success is not a durable HITL commit/SQL ACK.
- No automatic journal retention, audit dashboard, implicit timeout scheduler or actor trusted from LLM/card/body data is part of this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_ingress.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.invoke",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.conversation"
  ]
}
```

## Implementation Notes

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. No network LLM/provider calls are required.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Bind the journal service and cover ordinary coroutine boundaries — why: original receipt must precede routing rather than history save.
2. Wrap the entire async generator separately — why: returning a generator is not the lifetime of its work.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

Bind only a journal service attribute; never store user correlation on the shared bot. Enter scope before routing, skill execution, guardrails, model calls and tools. Reuse an outer HTTP/nested context. Keep async-generator scope open for its complete iteration and close on aclose/cancellation. Unbound bots retain current behavior; custom overrides need documented adapter wrapping.

Anchor: `class BaseBot(AbstractBot):` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/bots/base.py:168`. Apply within this existing definition/module; do not replace the entire file.

```python
def bind_hitl_journal(self, journal: HitlEventJournal) -> None:
    """Bind the shared journal service without storing request-scoped identity."""
    # FILL IN: retain service only; do not create or enter message context here.
    raise NotImplementedError

# FILL IN: preserve exact ask/ask_stream/invoke/conversation signatures below.
# Wrap their existing bodies in the scope when bound, before the first route/skill.
# Use current trusted user/session inputs; anonymous fallback is unknown.
# Audit failure propagates; broad error handling must not continue tools.
# Whole await/generator lifetime owns token reset, including early exits.
```

**Why this shape**: Add journal binding and ingress fallback to BaseBot.ask/ask_stream/invoke/conversation, preserving exact public signatures and all existing finally/stream behavior.

### `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` (MODIFY)

Append after dependency-created TestMessageScope. Stub model/route/skill work to assert receipt precedes each; use no external model calls. Test full question longer than 512 characters.

Dependency-created anchor: `class TestMessageScope:` — expected occurrences: **1** after TASK-5984. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestBaseBotIngress:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_four_entry_boundaries(self) -> None:
        """Verify all four entry boundaries."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_nested_non_hitl_and_fresh_turn(self) -> None:
        """Verify nested non hitl and fresh turn."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_concurrent_users(self) -> None:
        """Verify concurrent users."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_generator_close_and_failure(self) -> None:
        """Verify generator close and failure."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Add journal binding and ingress fallback to BaseBot.ask/ask_stream/invoke/conversation, preserving exact public signatures and all existing finally/stream behavior.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/base.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC16: all four bound entry points emit before routing/skills/guardrails; nested calls produce one receipt and a later independent turn gets new IDs.
- [ ] AC12/AC16: open/closed/cancelled streaming iterations and ordinary exceptions leave no stale context.
- [ ] AC7: append failure prevents downstream work; full question and attachment references are retained without credentials.
- [ ] AC13/AC15: trusted actor semantics and exact existing call signatures remain; unbound agents are unchanged.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_ingress.py::TestBaseBotIngress -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5989 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note

**Completed by**: sdd-worker (seat gpt-5.6-sol, codex, 1 attempt, 540.37s, tokens n/a)
**Date**: 2026-12-04
**Notes**: Merged as `e4452eb94a` (+ lint `ddc8bf4061`) after the engine's task-tier gate. Reviewed with no
corrections (`coder-review:200f1d15ab8873a6b0fe7cc1`). The merge tier is NOT green at closure: it timed out (run `63ee1898:5987-5989:merge-1`) because the legacy
tier tests owned by TASK-5988 fail or hang after TASK-5987 made escalation commit through the journal, and
`test_hitl_web_suspend_resume.py` cannot import `fakeredis` (issue:8f7e3a3249d0). TASK-5988's merge-tier run is
the verification that is still owed.
**Deviations from spec**: none.
