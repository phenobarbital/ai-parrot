# TASK-5990: Authenticated HTTP ingress and HITL resume correlation

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5989, TASK-5988
**Assigned-to**: unassigned

## Context

Implements spec §3 M6 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Integrate the outer AgentTalk scope before agent request lock and restore server-owned context around resume; carry response/delivery hints without trusting body identity.

**Ladder**: M6: ingress | R7 | `bots/base.py:1382`, server `handlers/agent.py:1586`; gap N6 | G1, G5–G6, AC7, AC12, AC16 | Message scope and ingress/resume hooks | 130 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5989: BaseBot binding/scope fallback; shared ingress tests. TASK-5988: final manager receipt/result and tier lifecycle behavior. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | After authenticated session/input/agent resolution, append fresh ingress before _run_agent_request acquires the bot lock |
| `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` | MODIFY | Adapt manager fixture with explicit journal injection and exercise preserved suspend protocol/turn_id |
| `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` | MODIFY | Append after TestBaseBotIngress |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.models import HumanInteraction, HumanResponse
from parrot.human.ingress import HitlMessageContext, hitl_message_scope  # TASK-5984
from parrot.human.journal import HitlAuditUnavailable  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py:86
class PausedEnvelope(BaseModel):
# packages/ai-parrot-server/src/parrot/handlers/agent.py:1586
async def post(self):
# packages/ai-parrot-server/src/parrot/handlers/agent.py:1402
async def _handle_hitl_resume_inner(self, hitl_response: dict, agent: Any, session_id: Optional[str], user_id: Optional[str], request_session: Any) -> web.Response:
# packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py:49
async def manager(fake_redis):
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
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_ingress.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#PausedEnvelope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner",
    "sym:packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py#manager"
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

1. Add outer receipt at the trusted parse boundary — why: BaseBot fallback occurs too late to include lock wait.
2. Restore correlation from persisted interaction before resume — why: a continued workflow can create another HITL request.
3. Guard suspended-state deletion on stored result — why: escalation is not a terminal answer.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

After authenticated session/input/agent resolution, append fresh ingress before _run_agent_request acquires the bot lock. HITL response branch restores the loaded interaction context, emits no new original receipt and forwards optional IDs. Add delivery_id to PausedEnvelope. Check stored terminal result before bot.resume or deleting suspended state; manual escalation, ignored/partial replies must stay suspended. Return 503 on audit failure before response start, otherwise existing stream error trailer and stop.

Anchor: `class AgentTalk(SafeUploadMixin, BaseView):` — occurrences: **1**, verified at `packages/ai-parrot-server/src/parrot/handlers/agent.py:139`. Apply within this existing definition/module; do not replace the entire file.

```python
# Add to existing PausedEnvelope:
delivery_id: str | None = None

# FILL IN: post() owns outer hitl_message_scope around complete request/stream work.
# FILL IN: _handle_hitl_resume_inner constructs HitlMessageContext only from
# the server-loaded HumanInteraction and restores it around bot.resume.
# Body actor/correlation/tier fields never overwrite trusted state.
# Forward only delivery_id/response_id hints to HumanResponse.
# Resume only a stored winning terminal result; no deletion after escalation.
```

**Why this shape**: Integrate the outer AgentTalk scope before agent request lock and restore server-owned context around resume; carry response/delivery hints without trusting body identity.

### `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` (MODIFY)

Adapt manager fixture with explicit journal injection and exercise preserved suspend protocol/turn_id. Add missing/ambiguous IDs, partial response and escalation cases; verify no premature resume/deletion and retryable audit failure.

Anchor: `async def manager(fake_redis):` — occurrences: **1**, verified at `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py:49`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: retain existing regression cases; add original context restoration and next-HITL correlation assertions.
```

**Why this shape**: Integrate the outer AgentTalk scope before agent request lock and restore server-owned context around resume; carry response/delivery hints without trusting body identity.

### `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` (MODIFY)

Append after TestBaseBotIngress. Use trusted authenticated handler fixtures; cover original receipt before queued request lock, resumed second HITL and streaming cancellation.

Dependency-created anchor: `class TestMessageScope:` — expected occurrences: **1** after TASK-5984. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestAgentTalkIngress:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_ingress_before_lock(self) -> None:
        """Verify ingress before lock."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_resume_preserves_original(self) -> None:
        """Verify resume preserves original."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_response_body_cannot_replace_identity(self) -> None:
        """Verify response body cannot replace identity."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_http_and_started_stream_audit_failure(self) -> None:
        """Verify http and started stream audit failure."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Integrate the outer AgentTalk scope before agent request lock and restore server-owned context around resume; carry response/delivery hints without trusting body identity.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/handlers/agent.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC16: original receipt precedes request lock; subsequent HITL requests share it; response submissions/resume do not create another original message.
- [ ] AC2/AC13: body delivery hints are server-validated; trusted actor/source context cannot be overridden.
- [ ] AC7: HTTP audit failure reports 503 or existing started-stream error trailer and no continued tool work.
- [ ] AC12: partial/ignored/escalating response cannot resume/delete suspended state; existing paused payload keys and turn_id semantics survive.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_ingress.py::TestAgentTalkIngress -q`
- `pytest packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5990 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5990
- Feature: hitl-audit
- Implementation SHA: 6b371c8c449830d399e74aadc52e42c87d80ef38
- Closed at (UTC): 2026-12-04T04:18:22+00:00
- Fix commits: 6b371c8c449830d399e74aadc52e42c87d80ef38

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 on gpt-5.6-terra) · Duration: 1983.947s · Tokens: n/a |
| validation | Merge tier on 6b371c8c4 completed GREEN (exit 0), including test_hitl_web_suspend_resume.py, which no longer needs fakeredis. |
