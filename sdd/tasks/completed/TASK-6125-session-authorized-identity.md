# TASK-6125: `AbstractBot.session(authorized_identity=...)` + `identity_eval_context`

**Feature**: FEAT-975 — `persist_turn` flag and host-authorized session identity
**Spec**: `sdd/specs/agent-persist-turn-flag.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6123
**Assigned-to**: unassigned

---

## Context

Spec Part B, Module 5 (Worktree Strategy T3). ReportBuilder authorizes each request itself, then
`AbstractBot.session()` re-evaluates `agent:chat` against the **HTTP session only** — so an editor RB
authorized can get 401 (and vice versa). This task adds a keyword-only
`authorized_identity: Optional[PermissionContext] = None` to `session()`: when given and a PDP
evaluator is installed, the check evaluates that identity (groups, roles), for the identity's
tenant pair, right after invalidating that user's cached decisions; evaluator errors and malformed
identities fail **closed** on that branch only; `None` is byte-for-byte today's path. The identity
logic lives in two helpers of `parrot.auth.permission` (`permission_userinfo` extracted from
`to_eval_context`, new `identity_eval_context`), and `UserSession.__post_init__` refuses a
`str`/`bytes` `roles` value (spec §2 Part B, §2 Data Models).

The dependency on TASK-6123 is only a file overlap (`abstract.py`: TASK-6123 edits the
`ask`/`ask_stream` declarations at ~6083/6137, this task edits `session()` at 5665–5790 and the
import at 106). Edit by anchor.

---

## Scope

**Ladder (M5)**: R6 · reuses `PermissionContext`/`UserSession` (`auth/permission.py:20`, `:80`), `to_eval_context` (`:212`, userinfo dict `:233`–`:240`), the `AbstractBot.session` PBAC block (`abstract.py:5718`–`:5776`) · est. ~59 LOC

- `permission.py`: `UserSession.__post_init__` raises `TypeError` for `str`/`bytes` roles (docstring
  line); extract the userinfo dict literal into `permission_userinfo(context)` (output identical,
  `session = context.session` stays in `to_eval_context`); append `identity_eval_context(context,
  request) -> tuple[EvalContext, int, int]` per the M5 skeleton.
- `abstract.py`: module-level import; keyword-only parameter + docstring; `isinstance` check as the
  first statement; explicit branch (helper → `invalidate_cache(username)` → tenant-scoped
  `check_access`) with the existing HTTP-session block as the textually unchanged `else:` arm;
  fail-closed `if authorized_identity is not None:` at the top of the broad `except`.
- Create `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` with every M5
  row of spec §4 "Part B — session identity tests" (core table).
- Prove mutations Y1–Y7c, Y10–Y13, Y16–Y19 (AC13 for this task's rows; Y1's
  `test_agenttalk_identity_reaches_real_pdp[hook]` is TASK-6126's — prove Y1 here with the core rows).

**NOT in scope**: the AgentTalk `_session_identity` hook, the dispatcher guard and the PBAC wiki
section (TASK-6126); `to_eval_context`'s output (must stay identical); the navigator-auth PDP,
policies, evaluator selection; the default (`None`) branch's cache/tenant limitations (§7 follow-ups);
view-level PBAC helpers (`_build_eval_context`); storing the identity on `RequestContext`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/permission.py` | MODIFY | `UserSession` str/bytes guard; `permission_userinfo` extracted; new `identity_eval_context` |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | import; `session()` keyword-only param, type check, explicit branch, fail-closed branch |
| `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` | CREATE | spec §4 Part B core rows (real PDP via `setup_pbac`) |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `3a6110b9f8`: every §6 anchor of this task has the spec's count and line — no drift.
> navigator-auth 0.29.3 in `~/.parrot/venv` (the interpreter ai-parrot runs with).

### Verified Imports
```python
# abstract.py — new module-level import (permission.py imports nothing from parrot → no cycle)
from ..auth.permission import PermissionContext, identity_eval_context
# abstract.py already has (try-block, :158-:169): _ResourceType, _EvalContext, _AUTH_SESSION_OBJECT, _PBAC_AVAILABLE
# permission.py: lazily, inside functions (as to_eval_context does, :228):
from navigator_auth.abac.context import EvalContext as _EvalContext
# permission.py imports today (:12-:17): dataclass, field; Any, Optional, TYPE_CHECKING;
#   under TYPE_CHECKING: EvalContext, TraceContext — add `from aiohttp import web` under TYPE_CHECKING only
# tests
from parrot.auth.permission import PermissionContext, UserSession, to_eval_context  # tests/conftest.py:959, :983
from parrot.auth.permission import permission_userinfo, identity_eval_context       # created by this task
from parrot.auth.pbac import setup_pbac                       # auth/pbac.py:69
from navigator_auth.abac import pdp as pdp_module             # server tests/integration/test_stream_ws_subprotocol_abac.py:20
from navigator_auth.abac.policies import PolicyEffect         # abac/policies/__init__.py:6
from navigator_auth.abac.policies.resource_policy import ResourcePolicy   # resource_policy.py:7
from navigator_auth.conf import AUTH_SESSION_OBJECT           # test_stream_ws_subprotocol_abac.py:22
from navigator_session.conf import SESSION_OBJECT             # test_stream_ws_subprotocol_abac.py:21
import navigator_session                                      # get_session patched at module level (session() imports it at call time, abstract.py:5731)
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from parrot.bots.abstract import AbstractBot
from parrot.utils.helpers import current_context              # helpers.py:62
from .test_turn_publish_after_save import _bot                # :75
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/permission.py (3a6110b9f8)
@dataclass(frozen=True)
class UserSession:            # :20-21; user_id: str; tenant_id: str; roles: frozenset[str]; metadata: dict
    def __post_init__(self) -> None:   # :51; `if not isinstance(self.roles, frozenset):` :53
@dataclass
class PermissionContext:      # :80; session: UserSession; request_id; channel; trace_context; extra; channel_user_id
def to_eval_context(context: "PermissionContext") -> "EvalContext":   # :212
    # :228 lazy EvalContext import; :230 `session = context.session`; :231 `metadata = session.metadata or {}`;
    # :233-:240 userinfo dict literal; :248-:254 __new__ store hack (`ctx.store["user"] = session.user_id` :251)
# packages/ai-parrot/src/parrot/bots/abstract.py (3a6110b9f8)
    @asynccontextmanager                                        # :5664
    async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None,
                      session_id=None, **ctx_kwargs) -> AsyncIterator["AbstractBot"]   # :5665; `**ctx_kwargs,` :5674
    # docstring `session_id:` :5697; `if ctx is None:` :5707 (2nd occurrence in file);
    # PBAC: `if _PBAC_AVAILABLE:` :5718; `if evaluator is not None:` / `try:`; `# Build EvalContext from session` :5725;
    # `eval_ctx = _EvalContext(` :5741; `result = evaluator.check_access(` :5748-:5753;
    # `if not result.allowed:` ... `raise web.HTTPUnauthorized(` :5763; `except web.HTTPUnauthorized: raise`;
    # `except Exception as exc:  # pylint: disable=broad-except` :5769; `# Fail-open on unexpected evaluator errors` :5770
# navigator-auth 0.29.3
class EvalContext:  # abac/context.py:168 __init__(request, user, userinfo, session, *args, org_id=None, client_id=None, **kwargs); _resolve_tenant :30 (keeps 0)
class PolicyEvaluator:  # abac/policies/evaluator.py:254; load_policies :276; invalidate_cache(user_id=None) :448; check_access(..., org_id=1, client_id=1) :462
# navigator_auth.abac.context module globals: _ABAC_TENANT_TRUST_HEADERS / _ABAC_TENANT_HEADER_ORG / _ABAC_TENANT_HEADER_CLIENT (:9-:11)
def setup_pbac(app, policy_dir="policies", cache_ttl=30, default_effect=None)   # parrot/auth/pbac.py:69 → app["abac"] (PDP with ._evaluator)
```

### Does NOT Exist
- ~~`authorized_identity` / `permission_userinfo` / `identity_eval_context` anywhere in `packages/*/src`~~ — 0 hits (3a6110b9f8).
- ~~`EvalContext.from_userinfo()`~~ — not in navigator-auth 0.29.3; not to be added.
- ~~A per-call cache-bypass argument on `check_access`~~ — none; use `invalidate_cache(username)` right before it.
- ~~An argument or hook feeding `session()`'s `EvalContext` today~~ — built only from the HTTP session.
- ~~A new identity model~~ — reuse `PermissionContext` (Q7); `EmployeeProfile` rejected.
- ~~`org or 1`~~ — forbidden fallback (0 is a valid tenant id; Y17).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/permission.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession.__post_init__",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session",
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac"
  ]
}
```
`session()` grows by ~15 lines and two branches; the identity logic is in `identity_eval_context`
(~37 lines, three validation steps) so neither exceeds the R4 complexity budget.

---

## Implementation Notes

### Key Constraints
- `None` branch: textually unchanged lines (no tenant args, no invalidation, still fail-open) — AC17.
- `invalidate_cache` and `check_access` are both synchronous and adjacent — no `await` between them.
- Validation runs on the **raw** values before `permission_userinfo` normalises them into lists:
  container check (list/tuple/set/frozenset; a `str`/`dict` is refused), element check (`str` only —
  groups, programs **and** `session.roles`), tenant pair (both or neither, `int`, `bool` rejected).
- Fallbacks test `is None`: `1 if org is None else org` (Y17).
- Test harness (spec §4 Part B): real `setup_pbac(app, policy_dir=str(tmp_path))` with a YAML that
  allows `agent:chat` on `agent:<bot.name>` to group `rb_editors`; `monkeypatch.setattr(pdp_module,
  "AuditLog", MagicMock)` only; the request is `make_mocked_request(..., app=app)` with
  `request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: {...}}` (ARCHITECTURE Rule 6 / spec — never a Mock
  with hand-set attributes); identities are real `PermissionContext(session=UserSession(...))`.
- Restore the navigator-auth tenant globals after the header-trust test (monkeypatch does it).

---

## Implementation Blueprint

### Steps (in order)
1. `permission.py` — `UserSession` guard, `permission_userinfo`, `identity_eval_context` — *why*: helpers first, `session()` consumes them.
2. `abstract.py` — import, parameter, docstring, type check, branches — *why*: AC15–AC19.
3. Tests (start with `test_baseline_http_session_decides` — must pass before any change), then mutation proof — *why*: AC13, Rule 6.

### `packages/ai-parrot/src/parrot/auth/permission.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        if not isinstance(self.roles, frozenset):' permission.py → 53)
# BEFORE it (inside __post_init__; add "Raises TypeError if roles is a str/bytes." to its docstring):
        if isinstance(self.roles, (str, bytes)):
            raise TypeError("UserSession.roles must be a collection of role names, not a string (FEAT-975)")

# occurrences: 1 (verified: grep -cF '    userinfo: dict[str, Any] = {' permission.py → 233)
# REPLACE the literal 233-240 with:   userinfo = permission_userinfo(context)
# KEEP `    session = context.session` (230; ctx.store["user"] at 251 reads it). DROP `    metadata = session.metadata or {}`
#   (231) — verified: the literal 233-240 is its only reader in to_eval_context; leaving it is ruff F841.

# NEW, defined above to_eval_context (module level):
def permission_userinfo(context: "PermissionContext") -> dict[str, Any]:
    """The userinfo mapping the PDP evaluates for ``context`` (the dict literal of to_eval_context)."""
    session = context.session
    metadata = session.metadata or {}
    return {
        "username": session.user_id,
        "user_id": session.user_id,
        "tenant_id": session.tenant_id,
        "groups": list(metadata.get("groups", [])),
        "roles": list(session.roles),
        "programs": list(metadata.get("programs", [])),
    }

# occurrences: 1 (verified: grep -cF 'def to_eval_context(context: "PermissionContext") -> "EvalContext":' permission.py → 212)
# APPEND at end of file (after to_eval_context):
def identity_eval_context(
    context: "PermissionContext", request: "Optional[web.Request]"
) -> "tuple[EvalContext, int, int]":
    """EvalContext and tenant pair for a host-authorized identity (FEAT-975).

    Raises TypeError when metadata["groups"] / ["programs"] (if present) is not a
    list/tuple/set/frozenset, when they or context.session.roles hold a non-str element, or when
    exactly one of metadata["org_id"] / ["client_id"] is given, or either is not an int (bool rejected).
    """
    session = context.session
    metadata = session.metadata or {}
    # FILL IN: 1. container check for "groups"/"programs" when present; 2. element check (str only) for
    #          groups, programs AND session.roles; 3. tenant pair: both-or-neither, type(x) is int — bounded by
    #          Y7a/Y7b/Y7c/Y19 and test_identity_eval_context_rejects[...]
    org, client = metadata.get("org_id"), metadata.get("client_id")
    if request is None:
        ctx = to_eval_context(context)
        return ctx, 1 if org is None else org, 1 if client is None else client
    from navigator_auth.abac.context import EvalContext as _EvalContext  # noqa: PLC0415
    ui = permission_userinfo(context)
    ctx = _EvalContext(request=request, user=ui, userinfo=ui, session=None, org_id=org, client_id=client)
    return ctx, ctx.org_id, ctx.client_id
```
**Why this shape**: spec M5 skeleton; the request-less branch reuses `to_eval_context` (Y6) and the
request branch lets navigator-auth's `_resolve_tenant` rank the explicit pair first (Y13).

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from ..models.status import AgentStatus' abstract.py → 106)
# AFTER it:
from ..auth.permission import PermissionContext, identity_eval_context

# occurrences: 1 (verified: grep -cF '    ) -> AsyncIterator["AbstractBot"]:' abstract.py → 5675)
# `        **ctx_kwargs,` occurs 2× (5674 signature, 5714 RequestContext call) — edit the SIGNATURE only:
#   insert BEFORE 5674:
        authorized_identity: Optional[PermissionContext] = None,

# occurrences: 1 (verified: grep -cF '            session_id: Session identifier stored on the RequestContext.' abstract.py → 5697)
# AFTER it: the `authorized_identity:` docstring entry — text fixed by the spec M5 skeleton (6 lines).

# occurrences: 2 (verified: grep -cF '        if ctx is None:' abstract.py → 3942 unrelated, 5707 session) — the SECOND
# BEFORE 5707:
        if authorized_identity is not None and not isinstance(authorized_identity, PermissionContext):
            raise TypeError("authorized_identity must be a PermissionContext (FEAT-975)")

# occurrences: 1 each (verified: '# Build EvalContext from session' 5725; 'eval_ctx = _EvalContext(' 5741;
#   'result = evaluator.check_access(' 5748) — WRAP 5725-5753 as the else-arm:
                    if authorized_identity is not None:
                        eval_ctx, org_id, client_id = identity_eval_context(authorized_identity, request)
                        userinfo = eval_ctx.userinfo
                        evaluator.invalidate_cache(userinfo["username"])  # roles are not in the cache key
                        result = evaluator.check_access(
                            eval_ctx, _ResourceType.AGENT, self.name, "agent:chat",
                            org_id=org_id, client_id=client_id,
                        )
                    else:
                        # Build EvalContext from session
                        ...   # existing 5726-5753 unchanged, +4 indent
                    if not result.allowed:   # unchanged from here

# occurrences: 1 (verified: grep -cF '                    # Fail-open on unexpected evaluator errors' → 5770;
#   preceded by '                except Exception as exc:  # pylint: disable=broad-except' 5769)
# AFTER 5769, BEFORE the comment:
                    if authorized_identity is not None:
                        self.logger.warning(
                            "PBAC: evaluator error for agent=%s with an authorized identity, denying: %s",
                            self.name, exc,
                        )
                        raise web.HTTPUnauthorized(reason=f"Access denied to agent '{self.name}'") from exc
```
**Why**: spec M5 skeleton verbatim; `userinfo` stays bound for the existing deny log line.

### `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` (CREATE)
```python
"""FEAT-975 Part B — session() evaluates a host-authorized identity against a real PDP."""
from __future__ import annotations
# imports: exactly the Verified Imports "tests" block above (+ pytest, inspect, MagicMock).

# Fixtures: pdp_app(tmp_path, monkeypatch) → web.Application with setup_pbac + YAML (rb_editors allowed);
#           request_with_groups(app, groups) → make_mocked_request(...) with request[SESSION_OBJECT];
#           identity(groups=..., roles=frozenset(), **metadata) → PermissionContext(UserSession(...)).
# Tests (spec §4 Part B core table, names verbatim, parametrised as listed):
# test_baseline_http_session_decides[allowed/denied]
# test_identity_allows_when_session_would_deny / test_identity_denies_when_session_would_allow
# test_identity_without_request_is_evaluated[allowed/denied]
# test_identity_session_not_read / test_no_pdp_stays_fail_open_with_identity
# test_evaluator_error_fails_closed_only_with_identity
# test_identity_type_checked[dict/str/UserSession/SimpleNamespace]
# test_identity_eval_context_rejects[container-str/container-dict/element-int/element-none/roles-element-int/tenant-half/tenant-str/tenant-bool]
# test_user_session_rejects_str_roles[str/bytes] / test_user_session_roles_unchanged[frozenset/list/set/empty]
# test_str_roles_never_reach_the_pdp / test_malformed_groups_fail_closed_adversarial
# test_explicit_identity_role_revocation_not_cached
# test_explicit_identity_tenant_isolation[2-2/3-3/no-pair-default]
# test_explicit_identity_tenant_zero[identity-pair-request/identity-pair-no-request/request-resolved]
# test_identity_not_in_request_context / test_identity_is_keyword_only / test_to_eval_context_output_unchanged
# FILL IN: bodies — each bounded by its §4 row and AC15–AC19; tenant deny policies via
#          app["abac"]._evaluator.load_policies([ResourcePolicy(..., org_id=2, client_id=2)]).
```

### FILL IN checklist
- [ ] `identity_eval_context` validation steps 1–3 — bounded by Y7a–c, Y19.
- [ ] Fixtures and every test body — bounded by spec §4 Part B core rows.
- [ ] Mutation proof Y1–Y7c, Y10–Y13, Y16–Y19 (record in the Completion Note).

---

## Acceptance Criteria

- [ ] AC15 — keyword-only `authorized_identity` documented; never in `RequestContext.kwargs`.
- [ ] AC16 — identity decides with a real PDP (both directions, `request=None`, role revocation not cached, tenant 2/2 denied, 3/3 allowed, no pair → request resolution).
- [ ] AC17 — `None` behaves as today; `to_eval_context` full output unchanged.
- [ ] AC18 — no PDP → open; evaluator error → 401 with identity; `UserSession(roles="reader")` → `TypeError`; helper `TypeError` proven directly; `(0, 0)` kept.
- [ ] AC19 — non-`PermissionContext` → `TypeError` before any PDP lookup / session read.
- [ ] AC13 (this task's rows) — Y1–Y7c, Y10–Y13, Y16–Y19 each RED alone; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py -q`
- `pytest packages/ai-parrot/tests/auth/test_pbac_resolver.py -q`
- `pytest packages/ai-parrot/tests/auth/test_dataset_guard.py -q`

---

## Test Specification

See the blueprint block for `test_session_authorized_identity.py`, spec §4 "Part B — session
identity tests" (core table) and the Mutation table rows Y1–Y19.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-persist-turn-flag --feature-id FEAT-975`).
2. Read the spec (§2 Part B in full, M5, §4 Part B). 3. TASK-6123 must be `done` (shared file `abstract.py`).
4. Re-run the `grep -cF` anchors (TASK-6123 shifted nothing above 6065, but verify). 5. Mark `"in-progress"`.
6. Implement from the blueprint. 7. Run the Validation Commands and the mutation proof.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6125 agent-persist-turn-flag verified`.
10. Fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-05
**Notes**: UserSession refuses str/bytes roles; permission_userinfo extracted; identity_eval_context (container/element/tenant-pair validation, is-None fallbacks); AbstractBot.session(authorized_identity=...) with explicit branch, scoped invalidate_cache, tenant-scoped check_access, fail-closed arm; None branch textually unchanged (re-indented under else). 51 tests against a real setup_pbac PDP. Mutation proof Y1-Y7c, Y10-Y13, Y16-Y19 all RED on every Required test (Y1's AgentTalk join test belongs to TASK-6126). Y16 also expected to trip tests/auth/test_pbac_resolver.py (not run mutated). test_str_roles_never_reach_the_pdp uses a permissive wildcard-group policy for the frozenset({1}) half so Y19 is observable (with only a role-r policy the malformed role is denied regardless).

**Deviations from spec**: deny policies in the tenant tests carry priority=10 (ResourcePolicy default 0 loses to the YAML allow at priority 1).
