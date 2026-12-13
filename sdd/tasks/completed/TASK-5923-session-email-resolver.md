# TASK-5923: Session email resolver (`resolve_session_email`)

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (goal G4, AC15, resolved Q14). The requester's confirmation goes to the email of their
authenticated session, resolved server-side — never an LLM-supplied argument. AgentTalk already binds the
request for the turn (`agent.session(request=...)`, `handlers/agent.py:1997`); `HumanApprovalTool` (TASK-5929)
reads `current_context().request` and calls this resolver. AgentTalk stores the email in the navigator session
(`self._session['email'] = userinfo.get('email')`, `handlers/agents/abstract.py:506`).

---

## Scope

**Ladder**: R7 · reuses `resolve_session_user` (verified: `session_identity.py:56`) and `_conf` (verified: `session_identity.py:38`) · est. 30 LOC

- Add `resolve_session_email(request, session=None) -> str | None` after `resolve_user_id`, and add it to `__all__`.
- Mention it in the module docstring's "Public API" list.
- Create `tests/auth/test_session_email.py`.

**NOT in scope**: any change to AgentTalk or to `resolve_user_id`; using the email anywhere (TASK-5929).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_identity.py` | MODIFY | `resolve_session_email` + `__all__` |
| `packages/ai-parrot/tests/auth/test_session_email.py` | CREATE | lookup-order tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.auth.session_identity import resolve_session_user, resolve_user_id   # verified: session_identity.py:56,90
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/session_identity.py
logger = logging.getLogger("parrot.auth.session_identity")    # line 28
__all__ = ["resolve_session_user", "resolve_user_id"]         # line 30
def _conf(name: str, fallback: str) -> str:                   # line 38 — reads navigator_auth.conf, fallback when absent
def resolve_session_user(request: Any) -> Any | None:         # line 56 — request.user, then request["user"]
def _first_attr(obj: Any, names: tuple[str, ...]) -> Any | None:   # line 79 — attr or dict key, first non-empty
def resolve_user_id(request: Any, session: Any = None) -> str | None:   # line 90 — the fail-open pattern to mirror
```

### Does NOT Exist
- ~~`parrot.auth.session_identity.resolve_session_email`~~ — created here
- ~~`request["email"]` / a flat `request.email`~~ — not set by any auth path; do not read them
- ~~a `PermissionContext` carrying the email in the AgentTalk ask path~~ — spec §6 Does NOT Exist

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/session_identity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/auth/test_session_email.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_session_user",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#_conf",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#_first_attr"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `resolve_session_email` below `resolve_user_id` — *why*: spec §3 Module 5 places it there.
2. Add it to `__all__` and the docstring's Public API list — *why*: it is a public symbol of the skeleton.
3. Write the tests — *why*: spec §4 `test_resolve_session_email_order`, AC15.

### `packages/ai-parrot/src/parrot/auth/session_identity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^__all__ = \["resolve_session_user", "resolve_user_id"\]$' session_identity.py) — line 30
# REPLACE with:
__all__ = ["resolve_session_user", "resolve_user_id", "resolve_session_email"]

# occurrences: 1 (verified: grep -c '^def resolve_user_id(request: Any, session: Any = None) -> str | None:$' session_identity.py) — line 90
# AFTER the end of resolve_user_id (end of file), append:
def resolve_session_email(request: Any, session: Any = None) -> str | None:
    """Return the authenticated user's email, or ``None``.

    Order: ``email`` attribute of ``resolve_session_user(request)``; then, when ``session`` is
    ``None``, ``getattr(request, "session", None)``; then ``session["email"]``; then
    ``session[AUTH_SESSION_OBJECT]["email"]`` (key from ``_conf("AUTH_SESSION_OBJECT", "session")``).
    A value without ``"@"`` is treated as absent. Never raises (fail-open, debug log).

    Args:
        request: The incoming aiohttp request (may be ``None``).
        session: An already-resolved session, when the caller has one.

    Returns:
        The email address, or ``None`` when none can be resolved.
    """
    def _valid(value: Any) -> str | None:
        return value if isinstance(value, str) and "@" in value else None

    try:
        user = resolve_session_user(request) if request is not None else None
        email = _valid(_first_attr(user, ("email",))) if user is not None else None
        if email:
            return email
        if session is None:
            session = getattr(request, "session", None)
        if session is None:
            return None
        # FILL IN: flat session.get("email"), then the nested AUTH_SESSION_OBJECT dict's "email",
        #   each through _valid — bounded by the documented order above
    except (AttributeError, TypeError, KeyError) as exc:
        logger.debug("session email lookup failed (fail-open): %s", exc)
    return None
```
**Why this shape**: the lookup order and the "@"-check are fixed by spec §3 Module 5; `_first_attr` handles both an
`AuthUser` object and a dict-shaped user, exactly as `resolve_user_id` does.

### `packages/ai-parrot/tests/auth/test_session_email.py` (CREATE)
```python
"""FEAT-940 Module 5: resolve_session_email lookup order."""
from __future__ import annotations

from types import SimpleNamespace

from parrot.auth.session_identity import _conf, resolve_session_email


def test_resolve_session_email_order() -> None:
    """Identity attr, then flat session key, then nested session object; invalid/missing ⇒ None."""
    nested_key = _conf("AUTH_SESSION_OBJECT", "session")
    # FILL IN: (1) request with user=SimpleNamespace(email="a@x.com") ⇒ "a@x.com" even when the session has another;
    #   (2) user without email + session={"email": "b@x.com"} ⇒ "b@x.com";
    #   (3) session={nested_key: {"email": "c@x.com"}} ⇒ "c@x.com";
    #   (4) request.session attribute used when session=None;
    #   (5) "not-an-email", empty session, request=None ⇒ None; a session object whose .get raises ⇒ None
```

### FILL IN checklist
- [ ] session lookups in `resolve_session_email` — bounded by spec §3 Module 5 order
- [ ] test body — five cases above; bounded by AC15

---

## Acceptance Criteria

- [ ] `from parrot.auth.session_identity import resolve_session_email` works
- [ ] Lookup order and "@" rule as documented; never raises
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_session_email.py -q`

---

## Test Specification

See the CREATE block above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 5, §8 Q14) and check `Depends-on` in the per-spec index.
3. Verify the Codebase Contract before writing code; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5923 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task with no corrections.
Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 170s · Tokens: n/a
Review: coder-review:a48b09f928e55dc29b3e4c07

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 128 passed,
0 failed, 1 skipped; the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
