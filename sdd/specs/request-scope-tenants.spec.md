---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [multi-tenant, request-scope, authorization, handlers]
docs:
  policy: required
  pages: [wiki/server/handlers-and-manager.md]
  api_modules: [parrot.handlers.scope]
---

# Feature Specification: RequestScope.tenants — additive tenant set for multi-program callers

**Feature ID**: FEAT-989
**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`RequestScope` (`parrot/handlers/scope.py`) carries one tenant. The default `SessionScopeResolver` sets it only
when the session has exactly one program; a caller with several programs gets `tenant=None`, and
`scope_grants` then denies every record. That rule is deliberate (FEAT-535: `programs[0]` placed FieldSync
users in the wrong tenant) and is correct for the three jobs `scope.tenant` does today: write target, read
filter and partition key.

The Data Catalog (FEAT-988, `sdd/proposals/data-catalog.proposal.md`) needs a fourth thing: a read filter over
*every* tenant the caller belongs to. An internal analyst with three programs must see the catalog entries of
all three. Today nothing on the scope says which tenants those are.

### Goals

- G1. `RequestScope` carries `tenants: frozenset[str]`, the full set of tenants the caller belongs to, beside
  the existing `tenant`.
- G2. The default `SessionScopeResolver` fills `tenants` from every program in the session.
- G3. A pure read rule grants on membership in `scope.tenants`, for planes that opt in.
- G4. No existing consumer changes behaviour: `tenant`, `scope_grants`, `resolve_request_tenant`, UI surfaces,
  Agent Studio and metric definitions are untouched.
- G5. The relation to the FEAT-442 `TenantContext` plan is stated (§7, §8).

### Non-Goals (explicitly out of scope)

- Changing the type or the single-program rule of `RequestScope.tenant`.
- Moving UI surfaces, Agent Studio or metric definitions to multi-tenant reads. Each plane opts in with its
  own spec.
- The data catalog itself (FEAT-988).
- Replacing the crew resolver `handlers/crew/_tenancy.py` or building the FEAT-442 S1 `TenantContext`.
- Deferred: an "active tenant" request parameter on the scope — FEAT-988 owns it (its active-tenant rule
  narrows `scope.tenants`); it belongs here only if a second plane needs it.
- Deferred: a `resolve_request_tenants()` helper mirroring `resolve_request_tenant()` — callers read
  `(await get_scope_resolver(app).resolve(request)).tenants`; add the helper when two call sites repeat it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:695e8a2ab8f3414ab8b498e029bed14fd74b42390968e2144c3afb3d7cf8ada0 evaluation_digest=sha256:532c05586fede0f0d7329e38fa9928da63ebbe6ecb592576e146d3a52f27708d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One additive field and one additive function in `parrot/handlers/scope.py`.

- `RequestScope.tenants` is appended as the last dataclass field with an empty default, so every existing
  positional and keyword construction keeps working.
- Invariant, enforced in `__post_init__`: when `tenant` is not `None`, `tenant` is a member of `tenants`. A
  host `ScopeResolver` that never sets `tenants` therefore yields `tenants == {tenant}`, and a host with a
  URL-declared tenant keeps the behaviour it has today on any plane that opts in.
- `SessionScopeResolver` sets `tenants` to all non-empty string programs of the session. `tenant` keeps its
  rule: the single program, or `None`.
- `scope_grants_read` is the sibling of `scope_grants` for read filters. It matches the record tenant against
  `scope.tenants` instead of `scope.tenant`. `scope_grants` is not modified.

`tenant` answers "where does this caller write, and which partition is theirs". `tenants` answers "which
tenants may this caller read". The two are never interchangeable: a write path never picks a member of
`tenants`.

### Component Diagram

```
navigator-auth session["programs"]
        │
        ▼
SessionScopeResolver.resolve ──► RequestScope(tenant = the single program | None,
        ▲                                     tenants = every program)
host ScopeResolver ─────────────► RequestScope(tenant = T)  ── __post_init__ ──► tenants = {T}
                                              │
              ┌───────────────────────────────┴──────────────────────────┐
              ▼                                                          ▼
   scope_grants (unchanged, uses scope.tenant)          scope_grants_read (new, uses scope.tenants)
   UI surfaces · Agent Studio · metrics                 FEAT-988 data catalog (first consumer)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `RequestScope` | extends | new last field `tenants`, `__post_init__` invariant |
| `SessionScopeResolver.resolve` | modifies | passes `tenants=` on the final return only |
| `EMPTY_SCOPE` | unchanged | `tenant=None` gives `tenants == frozenset()` by default |
| `scope_grants` | unchanged | regression-tested by the existing matrix |
| `parrot.handlers.ui_surfaces_scope` (`SurfaceScope` alias) | unchanged | re-exports `RequestScope`; gains the field for free |
| host-installed `ScopeResolver` (FieldSync) | unchanged | `tenants` derived from `tenant` |

### Data Models

```python
@dataclass(frozen=True)
class RequestScope:
    user_id: str | None
    tenant: str | None
    groups: frozenset[str]
    is_superuser: bool = False
    may_author: bool = True
    may_administer: bool = False
    studio_enabled: bool = True
    tenants: frozenset[str] = frozenset()   # NEW — always contains `tenant` when it is not None
```

### New Public Interfaces

```python
def scope_grants_read(
    *, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope
) -> bool: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: tenant set on the scope | R7 | `RequestScope` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:40`; `SessionScopeResolver.resolve` already builds `programs_list` — verified: `scope.py:113`; `normalize_visibility` — verified: `scope.py:176`. Nothing carries the caller's tenant set: Does NOT Exist `RequestScope.tenants`, `scope_grants_read` (query: `grep -rn "scope_grants_read\|scope\.tenants\|tenants=" packages/ai-parrot-server/src/parrot/handlers/`) | G1, G2, G3, G4, AC 1–8 | 1 field, 1 `__post_init__`, 1 function, 1 changed return | ~35 |
| M2: wiki page update | R6 | `wiki/server/handlers-and-manager.md:42` already lists `parrot.handlers.scope` | G5, AC 9 | one paragraph | 0 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 2 · est. new LOC 35

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: tenant set on the scope | yes | field name, default, invariant, error type, function signature and truth table are fixed in the skeleton and §4 | — |
| M2: wiki page update | yes | page and content fixed in §10 | — |

### Module 1: Tenant set on the scope
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
- **Responsibility**: carry the caller's tenant set, fill it in the default resolver, and offer the
  membership-based read rule.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/scope.py  (modifies)
  @dataclass(frozen=True)
  class RequestScope:  # verified: scope.py:40
      """Caller identity + host-computed gates for one request.

      Attributes (added):
          tenants: Every tenant the caller belongs to; used ONLY by read filters that opt in
              (``scope_grants_read``). Always contains ``tenant`` when ``tenant`` is not ``None``.
              ``tenant`` stays the single write target / partition key and is never derived from it.
      """

      tenants: frozenset[str] = frozenset()  # appended after `studio_enabled` (scope.py:62)

      def __post_init__(self) -> None:
          """Normalize ``tenants`` and enforce ``tenant in tenants``.

          Accepts any non-string iterable of ``str`` and stores a ``frozenset`` (via
          ``object.__setattr__``; the dataclass is frozen). Empty strings are dropped. When
          ``tenant`` is a non-empty string it is added to the set.

          Raises:
              TypeError: ``tenants`` is a ``str``/``bytes`` (it would be split into characters) or
                  holds a non-``str`` element.
          """

  class SessionScopeResolver:  # verified: scope.py:78
      async def resolve(self, request: web.Request) -> RequestScope:  # verified: scope.py:87
          """Unchanged contract, plus: ``tenants`` is every non-empty ``str`` in the session's
          ``programs``. ``tenant`` keeps the exactly-one-program rule. The early returns (no session,
          no userinfo) are unchanged and yield an empty set."""

  def scope_grants_read(
      *, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope
  ) -> bool:
      """Pure multi-tenant READ grant rule; ignores ownership. Never use it to authorize a write.

      Returns ``False`` when ``tenant`` is ``None`` or not in ``scope.tenants``. Otherwise ``True``
      for a superuser; for ``may_administer`` only when ``tenant == scope.tenant`` (the host grants
      administration for its resolved tenant, not for the whole set); for ``tenant`` visibility; or
      for ``groups`` visibility with intersecting groups. ``private`` and unknown levels deny
      (``normalize_visibility``, verified: scope.py:176).
      """
  ```
  `scope_grants_read` is added to `__all__` (verified: `scope.py:22`).

### Module 2: Wiki page update
- **Path**: `wiki/server/handlers-and-manager.md`
- **Responsibility**: document `tenants`, the `tenant in tenants` invariant, `scope_grants_read`, and that
  write paths keep using `tenant`.
- **Depends on**: Module 1.
- **Interface Skeleton**: none (documentation).

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot-server/tests/handlers/test_request_scope.py` (existing file).

| Test | Module | Description |
|---|---|---|
| `test_tenants_defaults_to_tenant` | M1 | `RequestScope(user_id, tenant="t1", groups=...)` has `tenants == {"t1"}`; `tenant=None` gives an empty set |
| `test_tenants_always_contains_tenant` | M1 | `tenant="t1", tenants={"t2"}` gives `{"t1", "t2"}` |
| `test_tenants_normalized_and_validated` | M1 | a list becomes a `frozenset`; `""` is dropped; a `str` or a non-`str` element raises `TypeError` |
| `test_empty_scope_has_no_tenants` | M1 | `EMPTY_SCOPE.tenants == frozenset()` |
| `test_session_resolver_fills_tenants` | M1 | one program → `tenant="a"`, `tenants={"a"}`; two programs → `tenant is None`, `tenants={"a","b"}`; non-string and empty entries ignored; no session → empty |
| `test_scope_grants_read_matrix` | M1 | record tenant in/out of the set × visibility × superuser × administer × group overlap, per the docstring truth table |
| `test_scope_grants_read_administer_limited_to_single_tenant` | M1 | `may_administer` with `tenant=None` and two tenants does not bypass `private` |
| `test_scope_grants_unchanged_for_multi_program_scope` | M1 | `scope_grants` still denies when `scope.tenant is None`, even with a populated `tenants` |

### Integration Tests

| Test | Description |
|---|---|
| existing suites below | UI surfaces, Agent Studio and metric definitions pass unmodified (G4) |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_request_scope.py
- packages/ai-parrot-server/tests/handlers/test_ui_surfaces_scope.py
- packages/ai-parrot-server/tests/handlers/test_request_tenant_binding.py
- packages/ai-parrot-server/tests/handlers/test_metric_definitions_handler.py
- packages/ai-parrot-server/tests/studio/test_access.py
- packages/ai-parrot-server/tests/studio/test_base_scope.py
markers: none

### Test Data / Fixtures

The session-resolver test follows the session double already used in
`packages/ai-parrot-server/tests/handlers/test_ui_surfaces_scope.py`; no new fixture module.

---

## 5. Acceptance Criteria

- [ ] AC 1. `RequestScope` has a last field `tenants: frozenset[str]` defaulting to empty; every existing
      construction in the repository still works without edits.
- [ ] AC 2. For any scope, `tenant is None or tenant in tenants`.
- [ ] AC 3. `tenants` given as `str`/`bytes`, or holding a non-`str`, raises `TypeError`.
- [ ] AC 4. `SessionScopeResolver` returns all non-empty string programs in `tenants`; `tenant` is unchanged
      (single program or `None`).
- [ ] AC 5. `EMPTY_SCOPE.tenants` is empty.
- [ ] AC 6. `scope_grants_read` follows its docstring truth table, and denies when the record tenant is `None`.
- [ ] AC 7. `scope_grants` and `resolve_request_tenant` are byte-for-byte unchanged in behaviour; the existing
      `test_scope_grants_matrix` passes unmodified.
- [ ] AC 8. No file outside `handlers/scope.py`, its test file and the wiki page is modified.
- [ ] AC 9. `wiki/server/handlers-and-manager.md` documents the field, the invariant and the read rule
      (`parrot sdd techwiki check`).
- [ ] AC 10. No public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites.
- [ ] AC 11. The Validation Contract passes.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.handlers.scope import (  # verified: packages/ai-parrot-server/src/parrot/handlers/scope.py:22-36
    EMPTY_SCOPE, RequestScope, ScopeResolver, SessionScopeResolver,
    get_scope_resolver, normalize_visibility, resolve_request_tenant, scope_grants,
)
from navigator_auth.conf import AUTH_SESSION_OBJECT  # verified: scope.py:11
```

### Existing Class Signatures

```python
# packages/ai-parrot-server/src/parrot/handlers/scope.py
@dataclass(frozen=True)
class RequestScope:                      # line 40
    user_id: str | None
    tenant: str | None
    groups: frozenset[str]
    is_superuser: bool = False
    may_author: bool = True
    may_administer: bool = False
    studio_enabled: bool = True          # line 62 — last field today; no __post_init__ exists

EMPTY_SCOPE = RequestScope(user_id=None, tenant=None, groups=frozenset(), is_superuser=False)  # line 66
RequestScope.EMPTY = EMPTY_SCOPE         # line 67

class SessionScopeResolver:              # line 78
    async def resolve(self, request: web.Request) -> RequestScope:  # line 87
        # programs_list = [p for p in programs if isinstance(p, str)] ...   line 113
        # tenant = programs_list[0] if len(programs_list) == 1 else None    line 125
        # return RequestScope(user_id=user_id, tenant=tenant, groups=groups, is_superuser=is_superuser)  line 127

def normalize_visibility(value: Any) -> str:  # line 176
def scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:  # line 184
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `RequestScope.tenants` | `SessionScopeResolver.resolve` | keyword on the final return | `scope.py:127` |
| `scope_grants_read` | `normalize_visibility` | function call | `scope.py:176` |

### Does NOT Exist (Anti-Hallucination)

- ~~`RequestScope.tenants`~~, ~~`RequestScope.__post_init__`~~ — do not exist before this feature.
- ~~`scope_grants_read`~~, ~~`resolve_request_tenants`~~ — do not exist; the second is deferred and must not be added.
- ~~a core session `TenantContext`~~ — the only `TenantContext` class is the ontology model at
  `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:531`, unrelated to request scope. The FEAT-442 S1
  class is a plan in `sdd/proposals/saas-multi-tenant-flows.brainstorm.md:202`, not code.
- `MemoryRequestScope` (`packages/ai-parrot/src/parrot/memory/agent_memory/models.py:136`) is a different type;
  do not touch it.
- `RequestScope(` is constructed in `packages/*/src` only inside `handlers/scope.py`.

### Edit Sites (Blueprint Anchors)

Verified against: `dc8a4dca6a` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `    studio_enabled: bool = True` | `scope.py:62` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `        return RequestScope(user_id=user_id, tenant=tenant, groups=groups, is_superuser=is_superuser)` | `scope.py:127` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `def scope_grants(*, tenant: str \| None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:` | `scope.py:184` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `    "scope_grants",` | `scope.py:35` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_request_scope.py` | MODIFY | `def test_scope_grants_scope_without_tenant_never_matches():` | `test_request_scope.py:71` | 1 |
| `wiki/server/handlers-and-manager.md` | MODIFY | ``- [`parrot.handlers.scope`](ref:parrot.handlers.scope)`` (line start) | `handlers-and-manager.md:42` | 1 |

`scope_grants_read` is inserted AFTER the body of `scope_grants` (end of file); the `scope_grants` anchor only
locates it and the function itself is not edited.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- `__post_init__` on a frozen dataclass uses `object.__setattr__`, and rejects a `str` collection with
  `TypeError`, as `UserSession.__post_init__` does (`packages/ai-parrot/src/parrot/auth/permission.py:52-62`).
- Every value read from the session mapping is type-checked, never truth-checked (existing rule in
  `SessionScopeResolver`).

### Known Risks / Gotchas

- **Do not derive `tenant` from `tenants`.** Picking a member (for example the first) is the FEAT-366 FieldSync
  failure the single-program rule exists to prevent.
- **`scope_grants_read` is a read rule.** A handler that writes, or that runs something on behalf of one
  tenant, still needs `scope.tenant` or an explicit active tenant (FEAT-988 defines its own).
- **`may_administer` is not widened.** A host sets it for its resolved tenant; on a multi-tenant read it
  bypasses visibility only for records of `scope.tenant`.
- **Hosts with their own resolver** see `tenants == {tenant}` until they choose to pass a wider set.
- **Relation to FEAT-442 S1 (`TenantContext`)**: this feature feeds it and does not replace it. S1's planned
  `TenantContext` is one active tenant per request, deposited in a ContextVar by a per-route decorator, for the
  SaaS surface. `RequestScope.tenants` is the caller's membership set. When S1 is built, its resolver can check
  the URL-declared tenant against `scope.tenants`. Nothing here blocks or pre-empts S1, and the private crew
  resolver `handlers/crew/_tenancy.py` stays as it is.

### External Dependencies

None.

---

## Worktree Strategy

- **Isolation**: one feature worktree. With two small modules this may also be done as a single-task plain
  branch.
- **Module dependency graph**: M2 → M1 (the page documents M1's symbols).
- **Shared files**: none between modules.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none to merge first. FEAT-988 depends on this feature for multi-program
  callers only.

---

## Consequences

<!-- decision-audit: input_digest=sha256:695e8a2ab8f3414ab8b498e029bed14fd74b42390968e2144c3afb3d7cf8ada0 evaluation_digest=sha256:532c05586fede0f0d7329e38fa9928da63ebbe6ecb592576e146d3a52f27708d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/request-scope-tenants.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: authorization, handlers, multi-tenant, request-scope
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "authorization",
      "handlers",
      "multi-tenant",
      "request-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/request-scope-tenants.spec.md"
    }
  ],
  "evaluation_digest": "sha256:532c05586fede0f0d7329e38fa9928da63ebbe6ecb592576e146d3a52f27708d",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:695e8a2ab8f3414ab8b498e029bed14fd74b42390968e2144c3afb3d7cf8ada0",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Change the type of `tenant`, or add a set beside it? — *Resolved in the FEAT-988 proposal (F011, F019)*:
  add `tenants` beside `tenant`; no existing consumer is touched.
- [x] Does this replace or feed the FEAT-442 `TenantContext`? — *Resolved here*: it feeds it (§7).
- [x] Does `may_administer` bypass visibility across the whole set? — *Resolved here*: no, only for
  `scope.tenant`.
- [ ] Should a superuser read tenants outside `scope.tenants`? This spec says no (a superuser sees every record
  of the tenants in the set, as `scope_grants` does for one tenant). — *Owner: Jesus Lara*: agree with recommendation

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document for this slug; the feature is a prerequisite carved out of
> the FEAT-988 proposal, whose own research is in `sdd/state/FEAT-988/`).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/server/handlers-and-manager.md` — update: `RequestScope.tenants`, the `tenant in tenants` invariant,
    `scope_grants_read`, and the rule that writes keep using `tenant`.
- **API modules**:
  - `parrot.handlers.scope`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Jesus Lara | Initial draft |
