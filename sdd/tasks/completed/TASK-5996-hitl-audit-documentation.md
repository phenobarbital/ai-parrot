# TASK-5996: Documentation — wiki/integrations/hitl-audit.md

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5981, TASK-5982, TASK-5983, TASK-5984, TASK-5985, TASK-5986, TASK-5987, TASK-5989, TASK-5994, TASK-5995
**Assigned-to**: unassigned

## Context

Implements spec §3 M7 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Create exactly the declared wiki page from sdd/templates/techwiki-page.md. Document actual public contracts and verified operational guarantees, including original message plus HITL request and asynchronous audit subscriber architecture.

**Ladder**: M7: binding/docs | R7 | `human/bootstrap.py:19`, `human/__init__.py:24`; gap N7 | G4–G6, AC10–AC12, AC14–AC15 | Bind agents, exports and docs | 40 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5981: documented lifecycle model and catalogue. TASK-5982: documented journal constructor/append/errors. TASK-5983: documented atomic transition API. TASK-5984: documented context/scope API. TASK-5985: documented subscriber API and SQL lifecycle. TASK-5986: documented manager journal binding/dispatch. TASK-5987: documented actor-aware advance and terminal claims. TASK-5989: documented BaseBot binding. TASK-5994: documented setup helper and lazy exports. TASK-5995: verified recovery/ordering evidence for guarantees. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/hitl-audit.md` | CREATE | Finish every section and remove all planning markers |
| `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` | MODIFY | Add the scoped documentation regression below to the existing M7 test file; retain bootstrap tests |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
import subprocess
from pathlib import Path
from typing import get_args
from parrot.human.events import HitlEventName  # TASK-5981
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:58
class HumanInteractionManager():
# packages/ai-parrot/src/parrot/bots/base.py:168
class BaseBot(AbstractBot):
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
      "path": "wiki/integrations/hitl-audit.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_bootstrap.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot",
    "sym:packages/ai-parrot/src/parrot/human/bootstrap.py#setup_hitl_policy",
    "sym:packages/ai-parrot/tests/human/test_hitl_bootstrap.py#reset_default_manager"
  ]
}
```

## Implementation Notes

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. No network LLM/provider calls are required.

The Validation Commands section uses one scoped test in the already-declared bootstrap test file to execute the required techwiki command. Require a collected test, not a no-tests result. The test additionally checks page/catalogue/API coverage; review checker diagnostics because techwiki check itself is advisory.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Write the authored page using the existing template — why: callers need concrete setup and failure semantics.
2. Verify examples against completed task symbols and recovery evidence — why: guarantees must match observed behavior.
3. Run parrot sdd techwiki check --spec sdd/specs/hitl-audit.spec.md --root . through the scoped bootstrap documentation test — why: the checker is not a registered SDD runner; an existing declared pytest file can execute it and validate page/catalogue presence without changing runner configuration or the approved test operands.

### `wiki/integrations/hitl-audit.md` (CREATE)

Finish every section and remove all planning markers. Include diagrams and exact 25-topic catalogue, snapshot/actor/sequence examples, explicit setup_hitl_policy agents binding, host-owned subscriber lifecycle, independent groups and group-specific dedup. Warn that pre-send is asynchronous evidence, not veto/mutation hook. Explain Redis failure vs PostgreSQL outage, no trimming, replay/reclaim, schema failures, upgrade boundary, full input retention/access handling and no auto-timeout on TTL expiry. Keep usage examples complete and verify them against implemented signatures.

```markdown
---
title: HITL Audit and Lifecycle Events
summary: Durable HITL lifecycle evidence and independent audit subscribers.
---

# HITL Audit and Lifecycle Events

## Purpose

<!-- FILL IN: both ingress boundaries, scope and event-to-subscriber architecture. -->

## Public API

- [HitlLifecycleEvent](ref:parrot.human.events.HitlLifecycleEvent)
- [HitlEventJournal](ref:parrot.human.journal.HitlEventJournal)
- [PostgresHitlAuditSubscriber](ref:parrot.human.audit.PostgresHitlAuditSubscriber)
- [hitl_message_scope](ref:parrot.human.ingress.hitl_message_scope)
- [HumanInteractionManager](ref:parrot.human.manager.HumanInteractionManager)

## Configuration & Parameters

<!-- FILL IN: same Redis/database, PostgreSQL DSN from environment, explicit agent binding. -->

## Usage Examples

<!-- FILL IN: host-owned start/close; direct audit callback and separate business groups. -->

## Event Catalogue and Ordering

<!-- FILL IN: all 25 topics, required evidence, individual vs consensus, causation. -->

## Gotchas

<!-- FILL IN: retry/reclaim, operational TTL vs untrimmed journal, unresolved sends,
legacy enablement boundary, custom overrides, context lifetime, no implicit scheduler. -->

## Related

<!-- FILL IN: verified repository wiki links; do not invent URLs. -->
```

**Why this shape**: Create exactly the declared wiki page from sdd/templates/techwiki-page.md. Document actual public contracts and verified operational guarantees, including original message plus HITL request and asynchronous audit subscriber architecture.

### `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` (MODIFY)

Add the scoped documentation regression below to the existing M7 test file; retain bootstrap tests. It verifies page presence and the implemented topic catalogue and executes the required techwiki checker through the registered pytest runner. No new runner configuration or out-of-spec test file.

Anchor: `def reset_default_manager() -> Iterator[None]:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_hitl_bootstrap.py:38`. Apply within this existing definition/module; do not replace the entire file.

```python
def test_hitl_audit_documentation_contract() -> None:
    """Require the authored page, complete topic catalogue and techwiki check."""
    root = Path(__file__).resolve().parents[4]
    page = root / "wiki/integrations/hitl-audit.md"
    assert page.is_file()
    content = page.read_text(encoding="utf-8")
    assert all(topic in content for topic in get_args(HitlEventName))
    checked = subprocess.run(
        ["parrot", "sdd", "techwiki", "check", "--spec", "sdd/specs/hitl-audit.spec.md", "--root", "."],
        cwd=root, capture_output=True, text=True, timeout=60, check=False,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
    # FILL IN: assert all five declared API module references and required sections.
```

**Why this shape**: Create exactly the declared wiki page from sdd/templates/techwiki-page.md. Document actual public contracts and verified operational guarantees, including original message plus HITL request and asynchronous audit subscriber architecture.

### FILL IN checklist

- [ ] `wiki/integrations/hitl-audit.md` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC14: page covers setup, API references, all events, ordering/correlation, retry/reclaim and storage/retention operations with usable host recipes.
- [ ] AC6/AC10: examples use direct audit start_consumer and separate business group/dedup; ordinary BusCore weaker failure semantics are explicit.
- [ ] AC16: both input boundaries, nested/resume behavior, direct manager source-null behavior and custom override responsibility are explained.
- [ ] AC15: only declared page created and existing bootstrap test file extended; all API references/recipes verified against completed dependencies; required techwiki check executed and reviewed, not treated as semantic proof by exit code alone.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_bootstrap.py::test_hitl_audit_documentation_contract -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

Required direct documentation validation (also executed by the scoped registered pytest test):

```bash
parrot sdd techwiki check --spec sdd/specs/hitl-audit.spec.md --root .
```

Inspect diagnostics, authored page presence and API links. The command is advisory: exit zero alone cannot establish complete documentation.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5996 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5996
- Feature: hitl-audit
- Implementation SHA: 65a9831e57e97ca3603b6072485c5591ba0b227d
- Closed at (UTC): 2026-12-04T05:15:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet (native) · Backend: native · Model: sonnet · Attempts: 1 · Duration: 388.582s · Tokens: n/a |
| validation | Merge tier GREEN (11 passed). Documentation recipes were not run against live Redis or PostgreSQL. |
