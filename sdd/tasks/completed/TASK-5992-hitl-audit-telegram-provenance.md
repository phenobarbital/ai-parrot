# TASK-5992: Telegram source identity and retry-safe token handling

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5991
**Assigned-to**: unassigned

## Context

Implements spec §3 M5 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Attach delivery snapshots to existing Telegram token/message metadata and preserve callback/message identity through reply handling without consuming tokens before durable receipt.

**Ladder**: M5: provenance | R7 | `human/channels/base.py:100`, Teams `on_turn:252`; gap N5 | G2–G3, G6, AC2, AC4, AC12–AC13 | Source/delivery correlation and error propagation | 110 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5991: overlapping test_hitl_audit_channels.py and established manager provenance contract. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | Preserve authenticated Telegram actor and existing anti-replay authorization |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | MODIFY | Append after dependency-created TestTeamsProvenance |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.channels.telegram import TelegramHumanChannel
from parrot.human.models import HumanInteraction, HumanResponse
from parrot.human.journal import HitlAuditUnavailable  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:57
class TelegramHumanChannel(HumanChannel):
# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:210
async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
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
      "path": "packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_channels.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel.send_interaction"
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

1. Extend existing server token/message maps — why: trusted provenance already has a suitable storage location.
2. Audit acknowledgment ordering across all response kinds — why: button-only coverage misses text/forms/polls.

### `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` (MODIFY)

Preserve authenticated Telegram actor and existing anti-replay authorization. Extend server-side token/message metadata, not trusted fields supplied by users. Handle callback, free-text, poll/form and multi-choice completion. Delay consumption/tombstones/positive response until handler succeeds; retain provenance for known late inputs. IDs are per submission/recipient/attempt; no guessed current tier.

Anchor: `class TelegramHumanChannel(HumanChannel):` — occurrences: **1**, verified at `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:57`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep current send/callback method signatures.
# Store interaction.delivery_id with token/message metadata before delivery.
# Populate HumanResponse.delivery_id and response_id from authenticated update.
# Await receive_response before success and token consumption.
# Audit failure preserves stable source ID and retryable token state.
# Known late submissions enter receipt/ignored after existing identity checks.
```

**Why this shape**: Attach delivery snapshots to existing Telegram token/message metadata and preserve callback/message identity through reply handling without consuming tokens before durable receipt.

### `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` (MODIFY)

Append after dependency-created TestTeamsProvenance. Mock platform transport only; assert trusted ID forwarding and acknowledgment ordering against manager failures.

Dependency-created anchor: `class TestTeamsProvenance:` — expected occurrences: **1** after TASK-5991. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestTelegramProvenance:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_callback_and_message_ids(self) -> None:
        """Verify callback and message ids."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_form_poll_and_multi_choice_ids(self) -> None:
        """Verify form poll and multi choice ids."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_retry_does_not_consume_token(self) -> None:
        """Verify retry does not consume token."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_late_and_stale_delivery(self) -> None:
        """Verify late and stale delivery."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Attach delivery snapshots to existing Telegram token/message metadata and preserve callback/message identity through reply handling without consuming tokens before durable receipt.

### FILL IN checklist

- [ ] `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC2/AC13: callback/message submissions preserve authoritative Telegram user and stable response/delivery identity across native interaction types.
- [ ] AC7: journal failure leaves token usable and no positive acknowledgment/tombstone; successful receipt is not labeled aggregate approval.
- [ ] AC12: stale/late/ambiguous delivery follows receipt/ignored rather than assignment to current tier; existing authentication remains enforced.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_channels.py::TestTelegramProvenance -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5992 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5992
- Feature: hitl-audit
- Implementation SHA: 7e9ca788eda937e30f3dbcc1dcf7bc217a9c78af
- Closed at (UTC): 2026-12-04T04:33:29+00:00
- Fix commits: 7e9ca788eda937e30f3dbcc1dcf7bc217a9c78af

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 665.758s · Tokens: n/a |
| validation | Merge tier on 7e9ca788e GREEN (exit 0); 32 Telegram and channel tests also pass locally. |
