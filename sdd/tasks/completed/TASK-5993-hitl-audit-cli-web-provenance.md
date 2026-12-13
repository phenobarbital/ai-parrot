# TASK-5993: CLI/Web delivery identity and audited Web escalation

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5992, TASK-5988
**Assigned-to**: unassigned

## Context

Implements spec §3 M5 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

**Ladder**: M5: provenance | R7 | `human/channels/base.py:100`, Teams `on_turn:252`; gap N5 | G2–G3, G6, AC2, AC4, AC12–AC13 | Source/delivery correlation and error propagation | 110 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5992: overlapping channel test file. TASK-5988: receive_response escalation and journal failure contract. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/channels/cli.py` | MODIFY | Copy delivery_id from the per-recipient interaction snapshot into response |
| `packages/ai-parrot/src/parrot/human/channels/web.py` | MODIFY | Include delivery_id in existing hitl:question payload and preserve send_interaction bool semantics. |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | Add optional response/delivery fields to HITLResponseBody |
| `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py` | MODIFY | Replace direct-advance expectation with receive_response carrying sentinel/actor/IDs |
| `packages/ai-parrot/tests/human/test_web_hitl_integration.py` | MODIFY | Keep explicit manager journal injection from TASK-5986 |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | MODIFY | Append after TestTelegramProvenance |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.channels.cli import CLIHumanChannel
from parrot.human.channels.web import WebHumanChannel
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.models import HumanResponse
from parrot.human.journal import HitlAuditUnavailable  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/channels/cli.py:44
class CLIHumanChannel(HumanChannel):
# packages/ai-parrot/src/parrot/human/channels/cli.py:99
async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
# packages/ai-parrot/src/parrot/human/channels/web.py:26
class WebHumanChannel(HumanChannel):
# packages/ai-parrot/src/parrot/human/channels/web.py:56
async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
# packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:253
class HITLResponseBody(BaseModel):
# packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:312
async def post(self) -> web.Response:
# packages/ai-parrot/tests/handlers/test_web_hitl_reject.py:66
class TestEscalateRoute():
# packages/ai-parrot/tests/human/test_web_hitl_integration.py:138
async def real_manager(fake_socket_manager, fake_redis):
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
      "path": "packages/ai-parrot/src/parrot/human/channels/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/human/channels/web.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/web_hitl.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/handlers/test_web_hitl_reject.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_web_hitl_integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_channels.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/channels/cli.py#CLIHumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/channels/cli.py#CLIHumanChannel.send_interaction",
    "sym:packages/ai-parrot/src/parrot/human/channels/web.py#WebHumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/channels/web.py#WebHumanChannel.send_interaction",
    "sym:packages/ai-parrot-server/src/parrot/handlers/web_hitl.py#HITLResponseBody",
    "sym:packages/ai-parrot-server/src/parrot/handlers/web_hitl.py#HITLResponseHandler.post",
    "sym:packages/ai-parrot/tests/handlers/test_web_hitl_reject.py#TestEscalateRoute",
    "sym:packages/ai-parrot/tests/human/test_web_hitl_integration.py#real_manager"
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

1. Pass source/delivery hints through existing models — why: preserve CLI/Web API compatibility.
2. Route HTTP escalation through manager ingress — why: actorless advance loses the answer and receipt timestamp.
3. Assert retryable failures and ambiguous legacy attribution — why: HTTP success must imply durable receipt.

### `packages/ai-parrot/src/parrot/human/channels/cli.py` (MODIFY)

Copy delivery_id from the per-recipient interaction snapshot into response. Use aware UTC timestamps; retain correlation through existing daemon/companion model serialization and inline callback behavior.

Anchor: `class CLIHumanChannel(HumanChannel):` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/channels/cli.py:44`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: construct HumanResponse with delivery_id from supplied snapshot.
# Preserve CLI response source ID for an observed submission and UTC timestamp.
# Daemon/companion paths retain additive model fields; no shared mutable last-target ID.
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### `packages/ai-parrot/src/parrot/human/channels/web.py` (MODIFY)

Include delivery_id in existing hitl:question payload and preserve send_interaction bool semantics.

Anchor: `class WebHumanChannel(HumanChannel):` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/channels/web.py:26`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: add delivery_id to existing question payload from supplied snapshot.
# No binary attachments or credentials are copied into audit details.
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` (MODIFY)

Add optional response/delivery fields to HITLResponseBody. Preserve authenticated-session identity and respondent checks. Escalate creates FREE_TEXT HumanResponse with sentinel and passes receive_response; never call advance_chain directly for HTTP submission. Audit unavailability returns 503; successful response acknowledges recording, not final decision.

Anchor: `class HITLResponseHandler(BaseView):` — occurrences: **1**, verified at `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:299`. Apply within this existing definition/module; do not replace the entire file.

```python
# Add to HITLResponseBody:
delivery_id: str | None = None
response_id: str | None = None

# Existing HITLResponseHandler.post(self) -> web.Response stays unchanged.
# FILL IN: forward allowlisted IDs, server-derived respondent and original value.
# Escalate uses FREE_TEXT/ESCALATE_OPTION_KEY through receive_response.
# Delivery/tier lookup remains server validated; no body-supplied actor/correlation.
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py` (MODIFY)

Replace direct-advance expectation with receive_response carrying sentinel/actor/IDs. Keep rejection False separate. Add unauthorized respondent and 503 retry cases.

Anchor: `class TestEscalateRoute:` — occurrences: **1**, verified at `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py:66`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: retain TestEscalateRoute, assert authenticated response ingestion and no direct advance bypass.
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### `packages/ai-parrot/tests/human/test_web_hitl_integration.py` (MODIFY)

Keep explicit manager journal injection from TASK-5986. Assert question payload delivery_id, matching response mapping, stale response ignored and unaudited response fails visibly.

Anchor: `async def real_manager(fake_socket_manager, fake_redis):` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_web_hitl_integration.py:138`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: extend existing Web channel/handler integration cases without relaxing identity checks.
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` (MODIFY)

Append after TestTelegramProvenance. Cover inline CLI and Web duplicate/late inputs; no real platform network calls.

Dependency-created anchor: `class TestTeamsProvenance:` — expected occurrences: **1** after TASK-5991. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestCliWebProvenance:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_cli_snapshot_and_utc(self) -> None:
        """Verify cli snapshot and utc."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_web_payload_and_authenticated_escalation(self) -> None:
        """Verify web payload and authenticated escalation."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_web_503_and_ambiguous_delivery(self) -> None:
        """Verify web 503 and ambiguous delivery."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Propagate delivery/source identity through CLI and Web, and route Web escalation through authenticated response ingestion instead of actorless direct advance.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/channels/cli.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/src/parrot/human/channels/web.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_web_hitl_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC2/AC4: Web Escalate preserves actor/value through response.received and response.escalated; False remains rejection.
- [ ] AC5/AC12: CLI snapshot and Web question carry per-recipient ID, UTC timestamp and existing protocol shape.
- [ ] AC7/AC13: failure is retryable 503 with no terminal effect; untrusted actor/tier hints cannot override server context and ambiguous legacy deliveries are ignored.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_channels.py::TestCliWebProvenance -q`
- `pytest packages/ai-parrot/tests/handlers/test_web_hitl_reject.py -q`
- `pytest packages/ai-parrot/tests/human/test_web_hitl_integration.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5993 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5993
- Feature: hitl-audit
- Implementation SHA: 6571758b099347ec2b85b7edcac9c0625505a5c0
- Closed at (UTC): 2026-12-04T04:46:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 581.58s · Tokens: n/a |
| validation | Merge tier GREEN (exit 0). |
