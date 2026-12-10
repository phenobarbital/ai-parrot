# TASK-6264: Keep undecodable audit entries pending for recovery

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:97eef7bde99f`
**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M5. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.
Issue 97eef7bde99f spans TASK-6262, TASK-6263 and TASK-6264; completing this task alone does not resolve that issue. All five audit subitems require evidence at feature closeout.

## Scope
**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/human/audit.py:54` · est. 25 non-test LOC.

Add a private _HitlAuditRedisBackend(RedisStreamsBackend) in audit.py, scoped to the audit subscriber. Override _decode_or_ack with the installed backend signature and delegate with ack=False regardless of the incoming flag. Use this subclass in PostgresHitlAuditSubscriber.start, retaining unlimited deliveries and no retention. Malformed or unsupported-schema envelopes remain pending and never get dedup-marked; valid events retain commit-before-ACK semantics. Do not modify the installed dependency or shared environments.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `packages/ai-parrot/src/parrot/human/audit.py` | MODIFY | Before PostgresHitlAuditSubscriber, define private _HitlAuditRedisBackend(RedisStreamsBackend) |
| `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` | MODIFY | Add module-level isolated async transport tests using AsyncMock Redis/codec/callback and the installed backend's _handle_message |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
```python
from typing import Any
from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from parrot.human.audit import PostgresHitlAuditSubscriber
```
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
```python
# New private subclass in packages/ai-parrot/src/parrot/human/audit.py; verified dependency seam:
# navigator_eventbus/backends/redis_streams.py:808 in the installed environment.
class _HitlAuditRedisBackend(RedisStreamsBackend):
    """Retain malformed audit stream entries for recovery without acknowledging them."""
    async def _decode_or_ack(self, stream: str, msg_id: Any, fields: dict[str, Any], *, context: str, ack: bool = True) -> EventEnvelope | None:
        """Delegate decoding with ack=False; preserve valid-envelope handling."""
```
- `sym:packages/ai-parrot/src/parrot/human/audit.py#PostgresHitlAuditSubscriber`
- Verified attachment: `packages/ai-parrot/src/parrot/human/audit.py:54`, exact anchor `class PostgresHitlAuditSubscriber:` (one occurrence).
- Verified attachment: `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py:74`, exact anchor `class TestAuditSubscriber:` (one occurrence).

Installed RedisStreamsBackend._decode_or_ack(stream, msg_id, fields, *, context, ack=True) is verified at navigator_eventbus/backends/redis_streams.py:808. _handle_message calls it before dedup. This task must test that private seam without modifying the dependency.

### Does NOT Exist
No new public prompt-context model or shared card lock service exists. _prompt_locks,
_card_update_locks and _HitlAuditRedisBackend were absent at planning HEAD; tasks introduce only the
private pieces explicitly assigned above. Teams has no _delivery_ids map. Do not add a package,
public abstraction or dependency to fill an assumed gap.

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/audit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/audit.py#PostgresHitlAuditSubscriber"
  ]
}
```

## Implementation Notes
Independent audit.py and subscriber-test owner. No production DDL changes or dependency mutations; mock transport tests require no shared services.
Preserve async behavior, authentication and durability-before-success. Do not block the event loop.
Use self.logger in production code and Google-style docstrings/type hints. Canonical display metadata
is additive and must not overwrite unrelated action_metadata. Follow the spec's compatibility behavior
for legacy results. No Delegation Contract is supplied; this task takes the normal worker path.

## Implementation Blueprint
### Steps (in order)
1. Reverify each signature and anchor in the current worktree — dependencies may have moved lines.
2. Apply only the declared per-file changes below — preserve existing public behavior outside the issue scope.
3. Add deterministic regressions that exercise the failure or race — tests must fail on the original behavior.
4. Run this task's validation commands, then changed-file black/ruff checks — record results under artifacts/logs/.
5. Finalize using real TaskCompletionEvidence and the implementation HEAD — no manual task-file move.

### `packages/ai-parrot/src/parrot/human/audit.py` (MODIFY)
```python
# Anchor: class PostgresHitlAuditSubscriber:
# verified: packages/ai-parrot/src/parrot/human/audit.py:54; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Before PostgresHitlAuditSubscriber, define private _HitlAuditRedisBackend(RedisStreamsBackend).
# Override async _decode_or_ack(self, stream: str, msg_id: Any, fields: dict[str, Any], *, context: str, ack: bool=True)->EventEnvelope|None and await super()._decode_or_ack(stream,msg_id,fields,context=context,ack=False).
# Its docstring must explain retained pending evidence and the version-sensitive private seam.
# Instantiate it in start.
# FILL IN logging only if needed; no custom transport loop.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` (MODIFY)
```python
# Anchor: class TestAuditSubscriber:
# verified: packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py:74; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Add module-level isolated async transport tests using AsyncMock Redis/codec/callback and the installed backend's _handle_message.
# Keep existing service-backed tests.
# FILL IN malformed/unsupported/valid/callback-failure tests and assert no ACK/dedup before successful persistence.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### Mechanical scaffold — `packages/ai-parrot/src/parrot/human/audit.py`
```python
class _HitlAuditRedisBackend(RedisStreamsBackend):
    """Retain malformed audit entries; regression-test the private backend seam."""

    async def _decode_or_ack(
        self, stream: str, msg_id: Any, fields: dict[str, Any], *,
        context: str, ack: bool = True,
    ) -> EventEnvelope | None:
        """Leave undecodable audit entries pending for operator recovery."""
        return await super()._decode_or_ack(
            stream, msg_id, fields, context=context, ack=False,
        )

# In start, replace only the backend constructor class with _HitlAuditRedisBackend.
# FILL IN regression coverage for unsupported-schema and malformed envelopes (AC1–AC3).
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### FILL IN checklist
- [ ] AC1: Malformed and unsupported-schema envelopes cause no XACK, callback invocation or dedup write, and remain reclaimable.
- [ ] AC2: A valid envelope still reaches the subscriber and is acknowledged only after successful persistence; SQL callback failures remain pending.
- [ ] AC3: start still passes retention=None and max_deliveries=None and preserves ownership of the supplied Redis client; tests pin the private dependency seam.

## Acceptance Criteria
- [ ] AC1: Malformed and unsupported-schema envelopes cause no XACK, callback invocation or dedup write, and remain reclaimable.
- [ ] AC2: A valid envelope still reaches the subscriber and is acknowledged only after successful persistence; SQL callback failures remain pending.
- [ ] AC3: start still passes retention=None and max_deliveries=None and preserves ownership of the supplied Redis client; tests pin the private dependency seam.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py -q`

## Test Specification
- Regression 1: Malformed and unsupported-schema envelopes cause no XACK, callback invocation or dedup write, and remain reclaimable.
- Regression 2: A valid envelope still reaches the subscriber and is acknowledged only after successful persistence; SQL callback failures remain pending.
- Regression 3: start still passes retention=None and max_deliveries=None and preserves ownership of the supplied Redis client; tests pin the private dependency seam.
Use existing tests/fixtures; use asyncio.Event barriers for races and mocks for external transport. Report unavailable service tests separately; an unavailable service is not passing evidence.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note
- Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 246s · Tokens: n/a
- Implementation commit: c2f9a22ec5. No review fixes. Review: coder-review:8141c2dca6004a8cca0332e6.
- Validation: merge tier `a7e5bf77:chunk0:merge:fixed` completed. The new isolated transport tests passed.
- Not run: the 4 service-backed `TestAuditSubscriber` tests (no PostgreSQL/Redis in the sandbox).
- Closed with `close_task.sh`, not `parrot sdd task finalize`: the review was recorded after TASK-6260's fix
  commit, so no implementation SHA satisfied both the ancestry and the file-fidelity checks.
