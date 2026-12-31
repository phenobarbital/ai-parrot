# TASK-6936: Carry the verified JWT subject and issuer on CallerIdentity

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1 (Verified ingress), first half. `JWTAuthenticator.validate_token` builds a `CallerIdentity`
whose only stable key is `agent_name`, taken from the `agent_name` claim before `sub`. Two callers with
different verified subjects and the same display name therefore become the same identity. Later tasks
(TASK-6941, TASK-6942) key task ownership and conversation scope on the verified subject and issuer, so the
identity model must carry them.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `get_request_identity` (`packages/ai-parrot-server/src/parrot/a2a/security.py:2008`) · est. 85 LOC (module total, shared with TASK-6939)

- Add two optional fields to `CallerIdentity`: `principal_subject` and `principal_issuer`.
- Make `JWTAuthenticator.validate_token` fill them from the verified `sub` and `iss` claims and return `None`
  for an unusable subject (not a string, empty, or whitespace only).
- Keep `agent_name` exactly as it is computed today (display name; `agent_name` claim, else `sub`).
- Add unit tests for the above.

**NOT in scope**: the route guard and request-local caller (TASK-6939); owner keys (TASK-6941); any other
authenticator (API key, mTLS, HMAC, Basic) — they already identify one configured principal; changing
`A2ASecurityMiddleware`.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/a2a/security.py` | MODIFY | Two identity fields; fill them in `validate_token` |
| `packages/ai-parrot-server/tests/unit/test_a2a_identity.py` | MODIFY | Tests for subject/issuer propagation |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.a2a.security import CallerIdentity, JWTAuthenticator, AuthScheme  # security.py:120, :972, :108
```

`security.py` already imports `Field`, `BaseModel`, `Optional`, `datetime`, `timezone`. Add no import there.

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/a2a/security.py:120
class CallerIdentity(BaseModel):
    agent_name: str = Field(..., description="Unique name/identifier of the agent")
    agent_url: Optional[str]
    permissions: List[str]
    metadata: Dict[str, Any]
    auth_scheme: Optional[AuthScheme]
    certificate_fingerprint: Optional[str]
    issued_at: Optional[datetime]
    expires_at: Optional[datetime]
    scopes: List[str]
    roles: List[str]

# packages/ai-parrot-server/src/parrot/a2a/security.py:1128 (inside class JWTAuthenticator, :972)
async def validate_token(self, token: str) -> Optional[CallerIdentity]:
    # decodes with options {"require": ["exp", "iat", "sub"]}, issuer=self._issuer
    # returns CallerIdentity(agent_name=payload.get("agent_name") or payload["sub"], ...)
    # returns None on self._jwt.ExpiredSignatureError / self._jwt.InvalidTokenError
```

`JWTAuthenticator(secret_key=<str>)` is how the integration manager builds it
(`packages/ai-parrot-integrations/src/parrot/integrations/manager.py`, inside `_wire_a2a_security`). Read
`JWTAuthenticator.__init__` and its token-creating method before writing the tests; use that method to mint
test tokens instead of calling a JWT library directly.

### Does NOT Exist

- `CallerIdentity.principal_subject` / `CallerIdentity.principal_issuer` — this task adds them.
- `CallerIdentity.subject`, `CallerIdentity.issuer`, `CallerIdentity.owner_key` — never existed; do not add.
- `JWTAuthenticator.validate_subject` — no such helper; the check goes inline in `validate_token`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/a2a/security.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_identity.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#CallerIdentity",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#JWTAuthenticator"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Fields are optional with default `None`, so every existing `CallerIdentity(...)` call keeps working.
- The values come only from the decoded, signature-verified payload. Never from headers or message metadata.
- Log a rejected subject with `self.logger.warning` and no token content.

---

## Implementation Blueprint

### Steps (in order)

1. Add the two fields at the end of `CallerIdentity`'s field list — because appending keeps positional and
   keyword construction of existing callers unchanged.
2. In `validate_token`, validate `payload["sub"]` before building the identity and return `None` when it is
   unusable — because an empty subject would give every such caller the same owner key later.
3. Pass `principal_subject` and `principal_issuer` to the `CallerIdentity(...)` call.
4. Add the tests.

### `packages/ai-parrot-server/src/parrot/a2a/security.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class CallerIdentity(BaseModel):' packages/ai-parrot-server/src/parrot/a2a/security.py)
# In class CallerIdentity (security.py:120) — insert AFTER the existing `roles` field, before the first method:
    principal_subject: Optional[str] = Field(
        None, description="Verified credential subject (JWT `sub`). Set only by an authenticator."
    )
    principal_issuer: Optional[str] = Field(
        None, description="Verified credential issuer (JWT `iss`). Set only by an authenticator."
    )
```

**Why**: spec §3 Module 1 Interface Skeleton fixes these two names and their `None` default.

```python
# occurrences: 1 (verified: grep -c '                agent_name=payload.get("agent_name") or payload\["sub"\],' packages/ai-parrot-server/src/parrot/a2a/security.py)
# In JWTAuthenticator.validate_token (security.py:1128) — insert BEFORE `return CallerIdentity(`:
            subject = payload["sub"]
            if not isinstance(subject, str) or not subject.strip():
                self.logger.warning("JWT token rejected: unusable subject")
                return None
            issuer = payload.get("iss")

# and add these two keyword arguments to the existing CallerIdentity(...) call, after `auth_scheme=AuthScheme.BEARER,`:
                principal_subject=subject,
                principal_issuer=issuer if isinstance(issuer, str) else None,
```

**Why**: the display name stays a display name; the subject is the stable key (spec §2 Data Models: "Preserve
distinct JWT subjects even when their agent display names coincide").

### `packages/ai-parrot-server/tests/unit/test_a2a_identity.py` (MODIFY)

```python
# Append at the end of the file. Reuse the file's existing imports; add:
from parrot.a2a.security import CallerIdentity, JWTAuthenticator


class TestVerifiedSubject:
    """TASK-6936 — verified subject and issuer are preserved on the identity."""

    async def test_same_agent_name_distinct_subjects(self) -> None:
        # FILL IN: mint two tokens with JWTAuthenticator's own token-creating method, same agent_name,
        # different sub — bounded by AC1 ("identical agent names with distinct verified subjects").
        # Assert identity_a.principal_subject != identity_b.principal_subject and agent_name is equal.
        ...

    async def test_issuer_is_preserved(self) -> None:
        # FILL IN: assert identity.principal_issuer equals the authenticator's configured issuer.
        ...

    async def test_blank_subject_is_rejected(self) -> None:
        # FILL IN: a signed token with sub="  " must make validate_token return None — bounded by step 2.
        ...

    def test_fields_default_to_none(self) -> None:
        identity = CallerIdentity(agent_name="svc")
        assert identity.principal_subject is None
        assert identity.principal_issuer is None
```

**Why**: the file is the unit home for A2A identity and is in the spec's Validation Contract.

### FILL IN checklist

- [ ] Three test bodies above (replace every `...`).
- [ ] Token minting through `JWTAuthenticator`'s own method (read it first).

---

## Acceptance Criteria

Covers: AC1

- [ ] `CallerIdentity` has `principal_subject` and `principal_issuer`, both `None` by default.
- [ ] Two tokens with the same `agent_name` claim and different `sub` give identities with different `principal_subject`.
- [ ] A token whose `sub` is blank is rejected (`None`).
- [ ] Existing tests in the file still pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_a2a_identity.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

---

## Test Specification

See the blueprint's `TestVerifiedSubject`. No network, no real credentials: generate the secret at runtime
(`secrets.token_urlsafe(32)`).

---

## Agent Instructions

1. Read this file and spec §3 Module 1.
2. Verify the Codebase Contract against the source before editing; if a signature moved, fix the contract here first.
3. Implement exactly the two files above. No other file, no refactor.
4. Run the Validation Commands.
5. Commit only these files: `feat(transport-lifecycle): TASK-6936 — verified subject and issuer on CallerIdentity`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback, parrot-sdd-coder not configured)
**Date**: 2026-12-31
**Notes**: Added `principal_subject` / `principal_issuer`; blank or non-string `sub` is rejected. 16 tests in
test_a2a_identity.py pass.
Reuse Assessment | verified subject | CallerIdentity, validate_token | additive optional fields
Decision | R6 | existing model and validator | edit in place
Close | omitted: none | unverified: none | residual: non-JWT providers set no subject (by scope)

**Deviations from spec**: none. Contract correction: `create_token` always sets `sub = agent_name`, so it cannot mint
"same name, different subject"; those tests sign with PyJWT directly.
