# TASK-6346: Identity over the wire — PermissionContext round trip in the JSON codec

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §1 Problem Statement: outside the process the codec serializes the identity as a lossy `str()`,
so a same-host or network peer cannot know who asks. Spec §3 **Module 2** makes the JSON codec
carry the caller's `PermissionContext` as a tagged dict and rebuild it on decode, so the serving
guard (TASK-6348) and the woken agent see user, tenant and roles (G4, G5, AC 8).

> **Spec drift (verified 2026-12-11):** the spec names the class `JsonCodec`; the class in
> `parrot/roost/codec.py` is **`JsonEnvelopeCodec`** (codec.py:38). Use the real name.

---

## Scope

**Ladder**: R7 · reuses `permission_userinfo` (auth/permission.py:219), `JsonEnvelopeCodec._encode_permission_context` (roost/codec.py:120) · est. ~40 LOC

- In `JsonEnvelopeCodec._encode_permission_context`, encode a `PermissionContext` as
  `{"__pctx__": 1, "user_id", "tenant_id", "roles" (sorted list), "groups", "programs", "channel"}`.
- Add `JsonEnvelopeCodec._decode_permission_context(value)` (staticmethod) and apply it in `decode()`
  to `message_data["permission_context"]`.
- Write `tests/roost/test_codec_identity.py`.

**NOT in scope**: signing or verifying the identity (spec Non-Goal: REMOTE across trust domains);
`request_id`, `trace_context`, `extra`, `channel_user_id` are not carried; carriers are not touched.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/roost/codec.py` | MODIFY | encode branch + `_decode_permission_context` + decode wiring |
| `packages/ai-parrot/tests/roost/test_codec_identity.py` | CREATE | round-trip and malformed-identity tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11).

### Verified Imports
```python
from parrot.roost.codec import JsonEnvelopeCodec                 # roost/codec.py:38
from parrot.roost.messages import AgentAddress, LocalEnvelope, RoostMessage  # roost/messages.py:29,42,58
from parrot.roost.performatives import InteractionProtocol, Performative     # roost/performatives.py
from parrot.auth.permission import PermissionContext, UserSession, permission_userinfo  # auth/permission.py:88,22,219
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/roost/codec.py
logger = logging.getLogger(__name__)                             # line 16
class JsonEnvelopeCodec:                                         # line 38
    def encode(self, msg: RoostMessage) -> bytes: ...            # line 43; calls self._encode_permission_context(msg.permission_context)
    def decode(self, data: bytes) -> RoostMessage: ...           # line 73
        # failure = FailureInfo.model_validate(failure_data) if failure_data is not None else None   (line 94)
        # return RoostMessage(**message_data, sender=..., receivers=..., content=..., envelope=..., failure=...)  (`**message_data,` line 96)
    @staticmethod
    def _encode_permission_context(permission_context: Any) -> Any: ...  # line 120
        # None -> None; to_dict() -> to_dict(); else WARNING + str(...)

# packages/ai-parrot/src/parrot/auth/permission.py
@dataclass(frozen=True)
class UserSession:                                               # line 22
    user_id: str; tenant_id: str; roles: frozenset[str]; metadata: dict[str, Any] = {}
@dataclass
class PermissionContext:                                         # line 88
    session: UserSession; request_id: Optional[str] = None; channel: Optional[str] = None
    trace_context: Optional[TraceContext] = None; extra: dict = {}; channel_user_id: Optional[str] = None
def permission_userinfo(context: PermissionContext) -> dict[str, Any]: ...   # line 219
    # -> {"username", "user_id", "tenant_id", "groups": list, "roles": list, "programs": list}
    # groups/programs come from session.metadata["groups"/"programs"]
```

### Does NOT Exist
- ~~`parrot.roost.codec.JsonCodec`~~ — the class is `JsonEnvelopeCodec` (spec text uses the old name).
- ~~`PermissionContext.to_dict`~~ / ~~`PermissionContext.from_dict`~~ — do not exist; do not add them.
- ~~`JsonEnvelopeCodec._decode_permission_context`~~ — created by this task.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/roost/codec.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/roost/test_codec_identity.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/roost/codec.py#JsonEnvelopeCodec",
    "sym:packages/ai-parrot/src/parrot/roost/codec.py#JsonEnvelopeCodec.decode",
    "sym:packages/ai-parrot/src/parrot/roost/codec.py#JsonEnvelopeCodec._encode_permission_context",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#permission_userinfo",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Import `PermissionContext`, `UserSession` and `permission_userinfo` **lazily inside** the two
  helpers — *because* the codec is imported by every carrier and must stay import-light.
- Tagged dict marker is exactly `"__pctx__": 1`. `roles` is a **sorted** list (deterministic bytes).
- Decode: a tagged dict whose `user_id` or `tenant_id` is missing or not a `str` decodes to `None`
  so the serving guard fails closed (AC 6). Groups/programs go to `UserSession.metadata`
  (`{"groups": [...], "programs": [...]}`), which is where `permission_userinfo` reads them back.
- Any other value (untagged dict from a `to_dict()` object, a lossy string, `None`) is returned
  unchanged — the existing `test_codec_bus.py` must keep passing (AC 13).
- Never log identity contents; a malformed tagged dict logs one WARNING without values.

### References in Codebase
- `packages/ai-parrot/tests/roost/test_codec_bus.py:47-66` — `_msg(envelope, ...)` message builder to copy.

---

## Implementation Blueprint

### Steps (in order)
1. Add the `PermissionContext` branch at the top of `_encode_permission_context` (after the `None`
   check) — *why*: a real context must never reach the lossy `str()` fallback.
2. Add `_decode_permission_context` right below `_encode_permission_context` — *why*: keep the pair together.
3. In `decode()`, pop `permission_context` from `message_data` and pass the decoded value — *why*:
   `**message_data` currently forwards the raw dict to `RoostMessage`.
4. Write the tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/roost/codec.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _encode_permission_context(permission_context: Any) -> Any:' — line 120)
# INSIDE `_encode_permission_context`, AFTER its `if permission_context is None: return None` lines:
        from parrot.auth.permission import PermissionContext, permission_userinfo  # noqa: PLC0415

        if isinstance(permission_context, PermissionContext):
            userinfo = permission_userinfo(permission_context)
            # FILL IN: return {"__pctx__": 1, "user_id": ..., "tenant_id": ..., "roles": sorted(...),
            #   "groups": userinfo["groups"], "programs": userinfo["programs"],
            #   "channel": permission_context.channel} — bounded by AC 8

# AFTER the end of `_encode_permission_context` (before `    @classmethod` above `def _decode_content`, line 133):
    @staticmethod
    def _decode_permission_context(value: Any) -> Any:
        """Rebuild a ``PermissionContext`` from the tagged dict ``_encode_permission_context`` writes.

        Args:
            value: The decoded ``permission_context`` field.

        Returns:
            A ``PermissionContext`` for a well-formed tagged dict; ``None`` for a tagged dict whose
            ``user_id`` or ``tenant_id`` is missing or not a string; any other value unchanged.
        """
        if not isinstance(value, dict) or value.get("__pctx__") != 1:
            return value
        from parrot.auth.permission import PermissionContext, UserSession  # noqa: PLC0415

        # FILL IN: validate user_id/tenant_id are str (else WARNING without values, return None);
        #   build UserSession(user_id, tenant_id, roles=frozenset(roles or []),
        #   metadata={"groups": list(...), "programs": list(...)}) and
        #   PermissionContext(session=..., channel=value.get("channel")) — bounded by AC 8 / AC 6
        raise NotImplementedError
```
```python
# occurrences: 1 (verified: grep -c 'failure = FailureInfo.model_validate(failure_data) if failure_data is not None else None' — line 94)
# AFTER — insert below that line:
        permission_context = self._decode_permission_context(message_data.pop("permission_context", None))

# occurrences: 1 (verified: grep -c '**message_data,' — line 96)
# AFTER — insert below `            **message_data,` inside `return RoostMessage(`:
            permission_context=permission_context,
```
**Why**: the encode branch replaces only the lossy fallback for real contexts; decode pops the key
so `RoostMessage` never receives it twice.

### `packages/ai-parrot/tests/roost/test_codec_identity.py` (CREATE)
```python
"""PermissionContext survives the Roost JSON codec (FEAT-1009 M2)."""
from __future__ import annotations

import json

from parrot.auth.permission import PermissionContext, UserSession
from parrot.roost.codec import JsonEnvelopeCodec
from parrot.roost.messages import AgentAddress, LocalEnvelope, RoostMessage
from parrot.roost.performatives import InteractionProtocol, Performative


def _msg(pctx: object) -> RoostMessage:
    return RoostMessage(
        performative=Performative.QUERY,
        protocol=InteractionProtocol.QUERY,
        conversation_id="conversation-1",
        envelope=LocalEnvelope(correlation_id="conversation-1", caller="agent-a"),
        sender=AgentAddress(name="agent-a"),
        receivers=[AgentAddress(name="agent-b")],
        content="who earns the most?",
        permission_context=pctx,
    )


def test_codec_roundtrips_permission_context() -> None:
    session = UserSession(
        user_id="u-1", tenant_id="t-1", roles=frozenset({"hr_admin", "a"}),
        metadata={"groups": ["hr"], "programs": ["p1"]},
    )
    codec = JsonEnvelopeCodec()
    decoded = codec.decode(codec.encode(_msg(PermissionContext(session=session, channel="api"))))
    # FILL IN: isinstance PermissionContext; user_id, tenant_id, roles, metadata groups/programs, channel equal
    raise NotImplementedError


def test_codec_malformed_identity_decodes_to_none() -> None:
    codec = JsonEnvelopeCodec()
    payload = json.loads(codec.encode(_msg(None)))
    payload["message"]["permission_context"] = {"__pctx__": 1, "tenant_id": "t-1", "roles": []}
    # FILL IN: codec.decode(json.dumps(payload).encode()) has permission_context None
    raise NotImplementedError
```
**Why**: the two spec §4 M2 rows. `LocalEnvelope` requires only `correlation_id` and `caller` (verified:
`roost/messages.py:29-39`).

### FILL IN checklist
- [ ] `codec.py::_encode_permission_context` — tagged dict; bounded by AC 8 (sorted roles)
- [ ] `codec.py::_decode_permission_context` — validation + rebuild; bounded by AC 6 / AC 8
- [ ] `test_codec_identity.py` — assertions; bounded by spec §4 M2 rows

---

## Acceptance Criteria

- [ ] AC 8 — user id, tenant id, roles, groups, programs and channel survive encode → decode.
- [ ] A tagged dict without a string `user_id`/`tenant_id` decodes to `None`.
- [ ] AC 13 — `test_codec_bus.py` (the `to_dict()` path) passes unchanged.
- [ ] `ruff check packages/ai-parrot/src/parrot/roost/codec.py` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_codec_identity.py -q`
- `pytest packages/ai-parrot/tests/roost/test_codec_bus.py -q`

---

## Test Specification

`test_codec_roundtrips_permission_context`, `test_codec_malformed_identity_decodes_to_none` (blocks above).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug roost-governed-peer-consultation --feature-id FEAT-1009`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/roost-governed-peer-consultation.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/roost-governed-peer-consultation.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6346 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6346
- Feature: roost-governed-peer-consultation
- Implementation SHA: c3b38a755f91e5f982019d457d2038d7672251f8
- Closed at (UTC): 2026-12-11T16:13:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 212.0s · Tokens: n/a |
