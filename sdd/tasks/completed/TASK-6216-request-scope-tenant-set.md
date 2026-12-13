# TASK-6216: Add the request tenant set and opt-in read grants

**Feature**: FEAT-989 - RequestScope.tenants — additive tenant set for multi-program callers
**Spec**: `sdd/specs/request-scope-tenants.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: No dependencies; owns only handlers/scope.py and test_request_scope.py. No dependency manifests, shared fixtures, DDL, or compiled resources change.

## Context

Implement spec §3 M1 and §4 tests. Multi-program sessions currently have no single tenant, so the existing
grant rule correctly denies their cross-program reads. Add a separate membership set and opt-in read rule
without changing the write target, partition key, existing grant rule, or any consumer.

**Owner clarification (2026-12-08)**: the user approved the recommended resolution of the empty-string
contradiction in spec AC 2: exclude empty strings from `tenants`, and apply the containment invariant only
to non-empty string tenants. `tenant=""` remains unchanged, with an empty default membership set. This
explicit owner decision supersedes the spec's unqualified `tenant is None or tenant in tenants` wording.
The superuser decision in §8 is also resolved: membership must be checked before privileges.

## Scope

**Ladder**: R7 · reuses `RequestScope` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:40`; `SessionScopeResolver.resolve` already builds `programs_list` — verified: `scope.py:113`; `normalize_visibility` — verified: `scope.py:176`. Nothing carries the caller's tenant set: Does NOT Exist `RequestScope.tenants`, `scope_grants_read` (query: `grep -rn "scope_grants_read\|scope\.tenants\|tenants=" packages/ai-parrot-server/src/parrot/handlers/`) · est. ~35 LOC

- Append `tenants: frozenset[str] = frozenset()` after the last dataclass field and normalize it in
  `__post_init__`; reject string/bytes collections and non-string members, drop empty strings, and include
  a non-empty `tenant` without altering `tenant` itself.
- Pass every non-empty string program as `tenants=` on the resolver's final return. Keep `programs_list`,
  its cardinality check, and both early returns unchanged.
- Add and export `scope_grants_read`, following the spec's membership-first truth table.
- Add the eight declared test functions to the existing test file, including the owner clarification.

**NOT in scope**: consumer opt-ins, UI/Studio/metrics changes, ownership handling, a plural tenant resolver,
FEAT-442 TenantContext, new dependencies or files, edits to `scope_grants` or `resolve_request_tenant`, wiki
content (TASK-6217), or edits to the spec.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Last field, normalization, resolver return, read rule and export |
| `packages/ai-parrot-server/tests/handlers/test_request_scope.py` | MODIFY | Normalization, resolver, read matrix and compatibility coverage |

## Codebase Contract (Anti-Hallucination)

Verified against `346e693942`; all six spec anchors rechecked with `grep -Fc`, each count 1.

### Verified Imports

```python
from collections.abc import Iterable  # scope.py:6; already imported
from dataclasses import dataclass  # scope.py:7; existing frozen dataclass
from aiohttp import web  # scope.py:10; existing resolver annotation
from navigator_auth.conf import AUTH_SESSION_OBJECT  # scope.py:11
import itertools  # test_request_scope.py:4
import pytest  # test_request_scope.py:6; root pyproject.toml dev dependency
from aiohttp.test_utils import make_mocked_request  # test_ui_surfaces_scope.py:17,63
from navigator_session.data import SessionData  # test_ui_surfaces_scope.py:18,78-87
from parrot.handlers.scope import (
    EMPTY_SCOPE, RequestScope, SessionScopeResolver, normalize_visibility, scope_grants,
)  # scope.py:22-36; test_request_scope.py:8-16
```

`scope_grants_read` is a new import from the same module only AFTER this task implements and exports it;
its declared signature is below. Do not treat it as an existing import during preflight.

### Existing Signatures to Use

| Symbol | Verified location and contract |
|---|---|
| `RequestScope` | `scope.py:39-62`: frozen dataclass, positional order `user_id, tenant, groups, is_superuser=False, may_author=True, may_administer=False, studio_enabled=True` |
| `SessionScopeResolver.resolve` | `scope.py:87`: `async def resolve(self, request: web.Request) -> RequestScope` |
| `normalize_visibility` | `scope.py:176`: `def normalize_visibility(value: Any) -> str`; unknown input becomes `private` |
| `scope_grants` | `scope.py:184`: `def scope_grants(*, tenant: str \| None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool` |
| `resolve_request_tenant` | `scope.py:150`: `async def resolve_request_tenant(app: Any, request: web.Request) -> str \| None`; preserve unchanged |
| `UserSession.__post_init__` | `packages/ai-parrot/src/parrot/auth/permission.py:52-62`: existing frozen-dataclass normalization pattern with `object.__setattr__`; reference only |

Paths abbreviated to `scope.py` above mean `packages/ai-parrot-server/src/parrot/handlers/scope.py`.
`EMPTY_SCOPE` is constructed at line 66 and aliased as `RequestScope.EMPTY` at line 67. Adding the default
must preserve that identity. Session construction uses `SessionData(data={AUTH_SESSION_OBJECT: userinfo})`
assigned to `request["NAV_SESSION"]`, as verified in `test_ui_surfaces_scope.py:76-105`.

### Does NOT Exist

- `RequestScope.tenants`, `RequestScope.__post_init__`, and `scope_grants_read` do not yet exist in the
  scope module; this task creates them.
- `resolve_request_tenants` does not exist and is explicitly deferred.
- A core request-session `TenantContext` is not implemented by this feature. The ontology type in
  `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:531` is unrelated.
- `MemoryRequestScope` in `packages/ai-parrot/src/parrot/memory/agent_memory/models.py:136` is a separate
  model; do not extend or substitute it.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/scope.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_request_scope.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#SessionScopeResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#normalize_visibility",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#scope_grants",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#resolve_request_tenant",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession.__post_init__"
  ]
}
```

## Implementation Notes

Keep the existing dataclass and imports; this task extends its established public contract. Do not filter
empty entries out of `programs_list` before computing `tenant`: `["", "a"]` must still give `tenant=None`,
and `[""]` must still give `tenant=""`. Only the new membership set drops empty strings. Do not strip or
case-normalize non-empty IDs. Validate every member before dropping empty strings so falsey non-strings
such as `0` still raise `TypeError` when passed directly to `tenants`.

No Delegation Contract is emitted: implementation branches and the new test bodies remain bounded work
for the normal executor, rather than a complete writer packet.

## Implementation Blueprint

### Steps (in order)

1. Recheck the anchors and preserve the original grant and tenant-resolver bodies — because existing
   planes must retain their authorization behavior.
2. Add the field, normalization and attribute documentation — because frozen instances must contain an
   immutable validated set while legacy positional construction continues to work.
3. Extend only the resolver's final return — because changing its earlier filtering changes write routing.
4. Append and export the read helper — because opt-in callers need a separate membership-first rule.
5. Add the eight tests and complete their cases below — because authentication boundaries and existing
   single-tenant behavior require independent regression coverage.
6. Run the task validation, format only changed Python files with black (120 columns), and run ruff on
   those files — because no dependency or broad refactor is needed. The index's cached contract supplies
   the unchanged consumer suites at feature validation time.

### `packages/ai-parrot-server/src/parrot/handlers/scope.py` (MODIFY)

```python
# AFTER `    studio_enabled: bool = True` at scope.py:62.
# occurrences: 1 (verified: grep -Fc '    studio_enabled: bool = True' scope.py)
    tenants: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        """Normalize membership and include the non-empty single tenant.

        Accept a non-string iterable of strings and store a frozenset; drop
        empty strings. Preserve the existing single tenant without changes.

        Raises:
            TypeError: Membership is str/bytes or contains a non-string.
        """
        # FILL IN: validation, normalization and object.__setattr__; AC 1-3.
        raise NotImplementedError

# Add an Attributes entry to RequestScope's existing docstring:
# tenants: Non-empty tenant memberships for opt-in reads; always includes a
#     non-empty tenant. Writes and partitions continue to use tenant.
# This is part of the class located by the unique field anchor above.

# REPLACE only the final return at scope.py:127:
# `        return RequestScope(user_id=user_id, tenant=tenant, groups=groups, is_superuser=is_superuser)`
# occurrences: 1 (verified: grep -Fc of the exact return line in scope.py)
        return RequestScope(
            user_id=user_id,
            tenant=tenant,
            groups=groups,
            is_superuser=is_superuser,
            tenants=frozenset(p for p in programs_list if p),
        )
# Extend resolve's docstring: all non-empty string programs populate tenants;
# single-tenant computation and early returns retain their existing behavior.

# AFTER `    "scope_grants",` at scope.py:35, inside __all__:
# occurrences: 1 (verified: grep -Fc '    "scope_grants",' scope.py)
    "scope_grants_read",

# APPEND AFTER the full scope_grants body at EOF, never inside or replacing it.
# Anchor at scope.py:184 (occurrences: 1; verified with grep -Fc):
# def scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:
def scope_grants_read(
    *, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope
) -> bool:
    """Pure multi-tenant READ grant rule; ignore ownership, never authorize writes.

    Deny None and tenants outside scope.tenants before checking privileges.
    Within the set, superusers bypass visibility; administrators bypass it
    only for scope.tenant. Otherwise grant tenant visibility or groups
    visibility with an intersection. Private and unknown levels deny.
    """
    # FILL IN: ordered membership/privilege/visibility branches; AC 6.
    raise NotImplementedError
```

**Why**: the exact field and function signatures come from the spec. The return adds one keyword without
changing single-tenant resolution. The new rule must check membership before superuser or administrator
privileges, and use `normalize_visibility` for the same default-deny visibility policy as the existing rule.
These are edit fragments, not a replacement file; preserve all surrounding definitions and imports.

### `packages/ai-parrot-server/tests/handlers/test_request_scope.py` (MODIFY)

Insert new tests after the complete function anchored by
`def test_scope_grants_scope_without_tenant_never_matches():` at line 71; occurrences: **1**, verified with
`grep -Fc`. Keep that function and the existing matrix unchanged. Add the verified imports near the
existing `import pytest` at line 6 (occurrences: **1**, verified by the file read), and add the newly
implemented `scope_grants_read` to the existing module import block.

```python
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.data import SessionData
from parrot.handlers.scope import scope_grants_read  # new symbol created above


def test_tenants_defaults_to_tenant() -> None:
    """Legacy construction derives memberships only from a non-empty tenant."""
    # FILL IN: t1, None and empty tenant, positional compatibility; AC 1-2.
    raise NotImplementedError


def test_tenants_always_contains_tenant() -> None:
    """An explicit membership set includes the non-empty write tenant."""
    # FILL IN: t1 plus t2, without changing tenant; AC 2.
    raise NotImplementedError


def test_tenants_normalized_and_validated() -> None:
    """Membership input becomes a frozenset and invalid elements fail closed."""
    # FILL IN: list/tuple/set/generator, duplicates/empty strings, str/bytes,
    # mixed and falsey non-string elements; AC 1-3; no input mutation.
    raise NotImplementedError


def test_empty_scope_has_no_tenants() -> None:
    """The shared empty scope has no read memberships."""
    assert EMPTY_SCOPE.tenants == frozenset()


async def test_session_resolver_fills_tenants() -> None:
    """Session memberships expand while single-tenant resolution stays stable."""
    # FILL IN: real SessionData on make_mocked_request, session key above;
    # one/two programs, malformed entries, empty string, duplicates, tuple,
    # malformed programs/userinfo and no session; AC 4-5.
    raise NotImplementedError


def test_scope_grants_read_matrix() -> None:
    """Membership is mandatory before privileges or visibility can grant."""
    # FILL IN: itertools.product matrix described below; AC 6.
    raise NotImplementedError


def test_scope_grants_read_administer_limited_to_single_tenant() -> None:
    """Administration does not extend to other members of the tenant set."""
    # FILL IN: private/unknown on t1 and t2, scope tenant t1 and None; AC 6.
    raise NotImplementedError


def test_scope_grants_unchanged_for_multi_program_scope() -> None:
    """The legacy rule still denies a scope without a single tenant."""
    # FILL IN: populated tenants with tenant=None and privilege flags; AC 7.
    raise NotImplementedError
```

**Why**: reuse the existing test file and real session-data pattern, avoiding new fixtures or production
helpers. Use contextual assertion messages in the loop-based matrix so failures identify the input case.
The test bodies are planning gaps; the completed implementation must contain no unfinished placeholders.

### FILL IN checklist

- [ ] Validate and normalize all membership elements; include only a non-empty string `tenant` (AC 1-3).
- [ ] Implement membership-first read authorization and local administration bypass (AC 6).
- [ ] Complete the eight test functions with the matrix and session cases below (AC 1-7).
- [ ] Finish docstrings, preserve unrelated code, and remove all blueprint placeholders (AC 8, 10).

## Acceptance Criteria

- [ ] AC 1: the new field is last, has the empty default, normalizes to frozenset, and preserves existing
  positional/keyword constructions and singleton aliases.
- [ ] AC 2 (owner clarified): every non-empty string `scope.tenant` belongs to `scope.tenants`; `tenant=None`
  and `tenant=""` add nothing, and `tenant` itself is never rewritten or derived from the set.
- [ ] AC 3: direct str/bytes collections and every non-string member raise `TypeError`; duplicates collapse
  and empty strings are omitted.
- [ ] AC 4-5: only the resolver's final return gains the new keyword; all non-empty string programs appear,
  original single-tenant behavior remains intact, and `EMPTY_SCOPE.tenants` is empty.
- [ ] AC 6: no record outside memberships is granted, including superusers; administrators bypass visibility
  only for the single tenant. Tenant visibility and intersecting groups grant; other ordinary reads deny.
- [ ] AC 7: `scope_grants`, `resolve_request_tenant`, and the existing matrix remain unchanged.
- [ ] AC 8, 10: only the two declared files change, without new public symbols beyond the spec.
- [ ] Task validation, black and ruff pass; feature validation runs the index's cached six-suite contract (AC 11).

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`

## Test Specification

Use the eight function names fixed by the spec and shown in the blueprint. For the read matrix, cover
record tenants `None`, `""`, `"outside"`, `"t1"`, `"t2"` against memberships `{t1,t2}`, all four visibility
inputs `private/tenant/groups/bogus`, both privilege flags, and overlapping/disjoint groups. Ordinary users
get tenant visibility or matching groups; superusers get any visibility only within membership;
administrators get the bypass only on the resolved single tenant. Also test empty memberships.

For resolver coverage, preserve these exact outputs: `["a"]` → tenant `a`, memberships `{a}`;
`["a","b"]` → tenant None, memberships `{a,b}`; `[""]` → tenant empty, memberships empty;
`["","a"]` → tenant None, memberships `{a}`; `["a","a"]` → tenant None, memberships `{a}`.
Mixed non-string values remain excluded. An invalid programs collection, absent session or invalid userinfo
returns empty memberships without weakening existing identity handling. Use no live services.

## Agent Instructions

1. Work in the FEAT-989 feature worktree provisioned by sdd-start, never directly on dev.
2. Read the spec and the explicit owner clarification in this task before verifying contracts.
3. Mark this task in progress in `sdd/tasks/index/request-scope-tenants.json` with `started_at`.
4. Use the shared environment with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`; never
   run `uv sync` in a worktree. Store validation logs under the main checkout's `artifacts/logs/FEAT-989/`.
5. Implement only declared targets, run the validation commands and commit only scoped code/test changes.
6. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the implementation HEAD.
   Let finalize own the Completion Note and active-to-completed move; commit its scoped SDD state.

## Completion Note

- Task: TASK-6216
- Feature: request-scope-tenants
- Implementation SHA: 771c6083382e5c6eaacd15dae077acd2a7ef2f18
- Closed at (UTC): 2026-12-08T01:56:29+00:00
- Fix commits: 771c6083382e5c6eaacd15dae077acd2a7ef2f18

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (kimi-k3 attempt 1 failed: model 404) · Duration: 287s · Tokens: n/a |
