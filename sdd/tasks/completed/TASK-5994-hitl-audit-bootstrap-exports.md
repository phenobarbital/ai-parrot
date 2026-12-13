# TASK-5994: Explicit agent journal binding and lazy public exports

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5988, TASK-5989, TASK-5985
**Assigned-to**: unassigned

## Context

Implements spec §3 M7 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Extend setup_hitl_policy with explicit agents, bind the exact shared journal, propagate binding errors, and publish the nine declared lazy exports without import-time I/O.

**Ladder**: M7: binding/docs | R7 | `human/bootstrap.py:19`, `human/__init__.py:24`; gap N7 | G4–G6, AC10–AC12, AC14–AC15 | Bind agents, exports and docs | 40 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5988: HumanInteractionManager.get_event_journal and lifecycle contract. TASK-5989: BaseBot.bind_hitl_journal. TASK-5985: PostgresHitlAuditSubscriber public export. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/bootstrap.py` | MODIFY | Preserve existing manager=False return and best-effort Teams setup behavior, but propagate explicitly requested journal-binding errors |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | Extend mapping, __all__ and TYPE_CHECKING imports consistently |
| `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` | MODIFY | Extend current explicit-manager tests: exact shared journal, agents=() backward compatibility, repeated setup, missing manager, binding error propagation and isolated lazy-import test with connection factories failing if called. |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from typing import Any, Optional, Sequence
from parrot.human.models import EscalationPolicy
from parrot.human.bootstrap import setup_hitl_policy
from parrot.bots.base import BaseBot
from parrot.human.approval import HumanApprovalTool
from parrot.human.actions.notify import NotifyConfig
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/bootstrap.py:19
async def setup_hitl_policy(policy: EscalationPolicy, *, app: Any=None, manager: Any=None, notify: Optional['NotifyConfig']=None, tools: Sequence['HumanApprovalTool']=()) -> bool:
# packages/ai-parrot/tests/human/test_hitl_bootstrap.py:38
def reset_default_manager() -> Iterator[None]:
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
      "path": "packages/ai-parrot/src/parrot/human/bootstrap.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/human/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_bootstrap.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/bootstrap.py#setup_hitl_policy",
    "sym:packages/ai-parrot/tests/human/test_hitl_bootstrap.py#reset_default_manager"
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

1. Add optional agents binding outside the Teams best-effort catch — why: requested audit setup cannot fail silently.
2. Update lazy exports and import tests — why: optional platform/SQL dependencies must remain lazy.

### `packages/ai-parrot/src/parrot/human/bootstrap.py` (MODIFY)

Preserve existing manager=False return and best-effort Teams setup behavior, but propagate explicitly requested journal-binding errors. Bind supplied agents only; never start an audit consumer per policy. Repeated setup must not create new services.

Anchor: `async def setup_hitl_policy(` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/bootstrap.py:19`. Apply within this existing definition/module; do not replace the entire file.

```python
async def setup_hitl_policy(
    policy: EscalationPolicy, *, app: Any = None, manager: Any = None,
    notify: Optional[NotifyConfig] = None, tools: Sequence[HumanApprovalTool] = (),
    agents: Sequence[BaseBot] = (),
) -> bool:
    """Keep existing setup; bind supplied agents to the manager-owned journal."""
    # FILL IN: preserve existing body; add awaited journal lookup and agent binding.
    # Use TYPE_CHECKING/deferred annotations for heavy optional types.
    raise NotImplementedError
```

**Why this shape**: Extend setup_hitl_policy with explicit agents, bind the exact shared journal, propagate binding errors, and publish the nine declared lazy exports without import-time I/O.

### `packages/ai-parrot/src/parrot/human/__init__.py` (MODIFY)

Extend mapping, __all__ and TYPE_CHECKING imports consistently. All nine names map to the declared new/existing modules; do not eagerly import channels, drivers or open clients.

Anchor: `_LAZY_EXPORTS: dict[str, str] = {` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/__init__.py:24`. Apply within this existing definition/module; do not replace the entire file.

```python
# Add to _LAZY_EXPORTS:
"HitlLifecycleEvent": ".events",
"HitlEventName": ".events",
"HitlEventJournal": ".journal",
"HitlAuditUnavailable": ".journal",
"HitlTransitionConflict": ".journal",
"PostgresHitlAuditSubscriber": ".audit",
"HitlMessageContext": ".ingress",
"hitl_message_scope": ".ingress",
"current_hitl_message": ".ingress",
# FILL IN: matching TYPE_CHECKING and __all__ entries; retain PEP 562 behavior.
```

**Why this shape**: Extend setup_hitl_policy with explicit agents, bind the exact shared journal, propagate binding errors, and publish the nine declared lazy exports without import-time I/O.

### `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` (MODIFY)

Extend current explicit-manager tests: exact shared journal, agents=() backward compatibility, repeated setup, missing manager, binding error propagation and isolated lazy-import test with connection factories failing if called.

Anchor: `def reset_default_manager() -> Iterator[None]:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_hitl_bootstrap.py:38`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: add test_bootstrap_audit_binding, test_audit_binding_failure and test_audit_lazy_exports; keep reset_default_manager isolation.
```

**Why this shape**: Extend setup_hitl_policy with explicit agents, bind the exact shared journal, propagate binding errors, and publish the nine declared lazy exports without import-time I/O.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/bootstrap.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/src/parrot/human/__init__.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC16: explicitly supplied agents receive exact manager journal; no installation-wide capture or per-user shared state.
- [ ] AC7/AC11: binding failure propagates; missing manager returns False; unrelated Teams best-effort behavior remains.
- [ ] AC10/AC15: all nine declared exports resolve lazily; importing models opens no SQL/Redis connection or channel/task; no new dependencies.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_bootstrap.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5994 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note

**Completed by**: sdd-worker (seat gpt-5.6-luna, codex, 1 attempt, 254.476s, tokens n/a)
**Date**: 2026-12-04
**Notes**: Merged as `3d4759a175` (+ lint `ed25677b64`). Reviewed with no corrections
(`coder-review:bd3c1aad98eddf24f65cfaf6`). Merge tier `63ee1898:5990-5991-5994:merge-2` on `6b371c8c44` completed GREEN (exit 0), including
`test_hitl_web_suspend_resume.py`, which no longer needs `fakeredis`.
Closed with `close_task.sh`: `task finalize` rejects review evidence recorded after a sibling task's fix commit.
**Deviations from spec**: none.
