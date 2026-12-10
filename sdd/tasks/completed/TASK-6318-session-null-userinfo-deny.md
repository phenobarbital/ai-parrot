# TASK-6318: `session()` — a policy deny must survive a null session userinfo

**Feature**: FEAT-1005 — Fresh and assurance-aware PDP decisions in AbstractBot.session()
**Spec**: `sdd/specs/bots-abstract-fixes-4.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6312
**Assigned-to**: unassigned
**Discovered-from**: `issue:623000fa9d5f`
**Claim actor**: `agent:sdd-fix:4de16478`

---

## Context

Review follow-up of FEAT-1005 (`issue:623000fa9d5f`, vulnerability, minor). In
`AbstractBot.session()`, the `if not result.allowed:` block reads
`userinfo.get("username", "unknown")` before it raises `web.HTTPUnauthorized`. On the
HTTP-session branch `userinfo` is `session.get(AUTH_SESSION_OBJECT, {})`, so a session that holds
`None` under the auth key makes `userinfo` `None`. The log line then raises `AttributeError`,
the broad `except Exception` handles it, and the HTTP branch fails open: a request the PDP
denied proceeds.

The bug predates FEAT-1005. TASK-6312 guarded the same expression only in its new
assurance-denial block (`(userinfo or {}).get(...)`).

---

## Scope

**Ladder**: R6 · reuses the guard TASK-6312 wrote in the assurance-denial block of
`AbstractBot.session` · est. ~1 LOC + 1 test

- Guard the username lookup of the `if not result.allowed:` block with `(userinfo or {})`.
- Add one regression test to `tests/unit/bots/test_session_pdp_hardening.py`.

**NOT in scope**: the HTTP branch's fail-open mode on a real evaluator error; `session()`'s
signature; the helpers in `parrot/auth/session_pdp.py`; the wiki page; the spec.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | One expression in the policy-deny block of `session()` |
| `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` | MODIFY | One regression test |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the feature branch at `11cefe3a1f`.

### Verified Imports
```python
# tests/unit/bots/test_session_pdp_hardening.py — all already imported in that file
import logging
import pytest
from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
from .test_session_authorized_identity import _app, _enter
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py — AbstractBot.session(), shared deny block
#                     if not result.allowed:
#                         username = userinfo.get("username", "unknown")        <- line 5895, occurrences: 1
#                         self.logger.info("PBAC: access denied for user=%s agent=%s reason=%s", ...)
#                         raise web.HTTPUnauthorized(...)

# packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py
ALLOW_ROLE_ADMIN: str                                   # default effect deny; allows role agent_admin only
def _session_request(app: web.Application, **userinfo: Any)          # line 90
async def test_http_assurance_denial_survives_null_userinfo(...)     # line 121 — the pattern to mirror
```

### Does NOT Exist
- ~~a new `except` clause~~. The fix is the guarded expression only.
- ~~a change to the fail mode~~ of the HTTP branch. A real evaluator error still fails open there.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `abstract.py` is security-sensitive. Touch only the one expression.
- The denial reason and the log format stay as they are.
- Run tests with `PYTHONPATH` set to every `packages/*/src` of the worktree. Never `uv sync`.

---

## Implementation Blueprint

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                        username = userinfo.get("username", "unknown")' abstract.py)
# REPLACE that line with:
                        username = (userinfo or {}).get("username", "unknown")  # must not raise: that fails open
```
**Why**: an exception between the deny decision and the `raise` is handled by the broad
`except Exception`, which fails open on the HTTP branch.

### `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` (MODIFY)
```python
# AFTER — insert below test_http_assurance_denial_survives_null_userinfo
async def test_http_policy_denial_survives_null_userinfo(bot, tmp_path, monkeypatch, caplog):
    """A plain policy deny on a session whose auth object is ``None`` stays a 401 (issue:623000fa9d5f)."""
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    request = _session_request(app)
    request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: None}
    with caplog.at_level(logging.INFO), pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app)
    assert "PBAC: access denied for user=unknown agent=alpha" in caplog.text
    assert "failing open" not in caplog.text
```

### FILL IN checklist
- [ ] none — both blocks are complete.

---

## Acceptance Criteria

- [ ] A session whose auth object is `None` and whose PDP decision is a deny gets a 401, and the
      denial is logged with `user=unknown`.
- [ ] The new test fails without the source change and passes with it.
- [ ] Every test of the feature's test contract still passes.
- [ ] `ruff check` passes on both files; `black --check -l 120` passes on the test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py -q`

---

## Test Specification

See the Implementation Blueprint: `test_http_policy_denial_survives_null_userinfo` in
`packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py`.

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch`.
2. Verify the Codebase Contract, apply the two blocks, run the Validation Commands.
3. Commit only the two listed files, close the task with `scripts/sdd/close_task.sh`, fill in the
   Completion Note and commit the SDD state.

---

## Completion Note


- Task: TASK-6318
- Feature: bots-abstract-fixes-4
- Implementation SHA: 2af5ab4b61
- Closed at (UTC): 2026-12-10T00:42:19+00:00
- Resolves: `issue:623000fa9d5f`

| Metric | Value |
|---|---|
| validation_refs | 3 |
| fix_commits | 0 |
| seat_summary | Built inline by a host `/sdd-fix` session (`agent:sdd-fix:4de16478`) in a baseline tree at `11cefe3a1f`, rebased onto `ffef6dbbbc`; the feature worker was idle. |
| verification | The new test failed before the source change (the denied request entered the block) and passes after it. The feature test contract (5 files) passes: 123 tests. `ruff check` clean on both files, `black --check -l 120` clean on the test file. |

The policy-deny block of `AbstractBot.session()` now reads the username through
`(userinfo or {})`, as the assurance-denial block already did. The HTTP branch's fail-open mode on
a real evaluator error is unchanged.
