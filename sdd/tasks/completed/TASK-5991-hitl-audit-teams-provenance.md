# TASK-5991: Teams delivery provenance and durable response acknowledgment

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5988
**Assigned-to**: unassigned

## Context

Implements spec §3 M5 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Carry delivery IDs through all Teams submit actions and preserve validated platform actor/activity identity on every response. Delay positive acknowledgment until the manager durably records the submission.

**Ladder**: M5: provenance | R7 | `human/channels/base.py:100`, Teams `on_turn:252`; gap N5 | G2–G3, G6, AC2, AC4, AC12–AC13 | Source/delivery correlation and error propagation | 110 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5988: manager receipt/ignored/action semantics and per-recipient dispatch mapping. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | Use validated TurnContext activity sender and activity ID, never actor fields in card data |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | Include interaction.delivery_id in every submission action, including form and Escalate |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.models import HumanInteraction, HumanResponse
from parrot.human.channels.teams import TeamsHumanChannel
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
from parrot.human.journal import HitlAuditUnavailable  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:252
async def on_turn(self, turn_context: TurnContext) -> None:
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:430
async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:81
class TeamsCardRenderer():
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:99
def render(self, interaction: HumanInteraction, render_reject_button: Optional[bool]=None) -> Dict[str, Any]:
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
      "path": "packages/ai-parrot-integrations/src/parrot/human/channels/teams.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_channels.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.on_turn",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.send_interaction",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer.render"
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

1. Propagate snapshot delivery through rendering and response parsing — why: interaction ID alone cannot distinguish tiers/recipients.
2. Move acknowledgment after durable handler completion — why: early success can lose an unaudited answer.

### `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` (MODIFY)

Use validated TurnContext activity sender and activity ID, never actor fields in card data. Pass delivery_id as correlation hint, exclude it from form values and audit metadata. Known tombstoned/late responses still enter receive_response after identity validation. Do not mark card answered, set success tombstone or send positive acknowledgment before awaited manager success; audit failure remains retryable with same response ID.

Anchor: `class TeamsHumanChannel(HumanChannel):` — occurrences: **1**, verified at `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:72`. Apply within this existing definition/module; do not replace the entire file.

```python
# Existing on_turn(self, turn_context: TurnContext) -> None remains unchanged.
# FILL IN: parse allowlisted delivery_id, stable activity id, authoritative sender.
# FILL IN: preserve source interaction/tier evidence for late valid submissions.
# await the response handler before card/token/success-side effects.
# A successful reply means recorded receipt, not aggregate approval.
```

**Why this shape**: Carry delivery IDs through all Teams submit actions and preserve validated platform actor/activity identity on every response. Delay positive acknowledgment until the manager durably records the submission.

### `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` (MODIFY)

Include interaction.delivery_id in every submission action, including form and Escalate. Preserve existing card schema and render_reject_button behavior; do not make a delivery ID an authorization credential.

Anchor: `class TeamsCardRenderer:` — occurrences: **1**, verified at `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:81`. Apply within this existing definition/module; do not replace the entire file.

```python
# Preserve render(self, interaction, render_reject_button=None) -> Dict[str, Any].
# FILL IN: all Action.Submit payload variants echo the per-recipient snapshot ID.
# Approval False and Escalate sentinel remain distinct; no actor/correlation spoofing.
```

**Why this shape**: Carry delivery IDs through all Teams submit actions and preserve validated platform actor/activity identity on every response. Delay positive acknowledgment until the manager durably records the submission.

### `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestTeamsProvenance:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_card_submit_ids(self) -> None:
        """Verify all card submit ids."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_authenticated_activity_identity(self) -> None:
        """Verify authenticated activity identity."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_late_receipt_and_tombstone(self) -> None:
        """Verify late receipt and tombstone."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_audit_failure_does_not_ack(self) -> None:
        """Verify audit failure does not ack."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Carry delivery IDs through all Teams submit actions and preserve validated platform actor/activity identity on every response. Delay positive acknowledgment until the manager durably records the submission.

### FILL IN checklist

- [ ] `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC2/AC13: every card action carries the originating delivery ID; response actor comes from validated platform context and activity ID deduplicates retries.
- [ ] AC7: failed durable receipt cannot mark answered/tombstone/send success; same submission can retry.
- [ ] AC12: form values exclude transport metadata; known late/tombstoned submissions retain receipt/ignored evidence without resuming.
- [ ] AC11/AC15: send_interaction still returns bool; existing rendering/channel regression suites pass.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_channels.py::TestTeamsProvenance -q`
- `pytest packages/ai-parrot-integrations/tests/test_hitl_cards.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_teams_channel.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5991 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note

**Completed by**: sdd-worker (seat gpt-5.6-sol, codex, 2 attempts, 524.731s, tokens n/a)
**Date**: 2026-12-04
**Notes**: Merged as `bc4d717cb9`, `0164bf68d2` (+ lint). Reviewed with no corrections
(`coder-review:3294bf2e8e952ebe218448a6`). Merge tier `63ee1898:5990-5991-5994:merge-2` on `6b371c8c44` completed GREEN (exit 0), including
`test_hitl_web_suspend_resume.py`, which no longer needs `fakeredis`.
Closed with `close_task.sh`: `task finalize` rejects review evidence recorded after a sibling task's fix commit.
**Deviations from spec**: none.
