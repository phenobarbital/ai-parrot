---
id: FW-005
query_id: Q036, Q037
type: wiki_query
intent: "Why RequestScope has one tenant; multi-program decisions. Other multi-tenant work that the RequestScope change touches."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-005 — "One tenant, and only when the session has exactly one program" is a deliberate rule (FEAT-535/605); a second resolver uses `programs[0]`, and FEAT-442 plans a core `TenantContext`

## Summary

The single-tenant `RequestScope` is a recorded decision, not an omission: the UI-surfaces spec resolved
"`programs[0]` only when the session has exactly one program" because the `programs[0]` convention "was the
FEAT-366 failure in FieldSync", and it tells multi-program hosts to install their own `ScopeResolver`. Agent Studio
(FEAT-605) inherits the rule and answers 422 `tenant_required` on writes when `scope.tenant is None`. A second,
private resolver for the crew handlers (`handlers/crew/_tenancy.py`, FEAT-446) uses a different order —
`userinfo["tenant_id"]`, then `programs[0]` — and its docstring says the FEAT-442 program will replace it with a
core `TenantContext` plus a per-route decorator.

## Citations

- wiki: `file:sdd/specs/ui-surfaces-tenant-visibility.spec.md` (Q036 score=37.05), `file:sdd/specs/agentstudio-tenant-visibility.spec.md` (score=29.12 in the parent's query), `file:packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` (Q037 score=26.69), `file:sdd/proposals/saas-multi-tenant-flows.proposal.md` (score=35.60)

- path: `sdd/specs/ui-surfaces-tenant-visibility.spec.md`
  lines: 518
  symbol: `Open Questions`
  excerpt: |
    - [x] Default resolver tenant rule — *Resolved by design here*: `programs[0]` only when the session has
      exactly one program (the `programs[0]` convention was the FEAT-366 failure in FieldSync; hosts with URL
      tenants install their own resolver).

- path: `sdd/specs/ui-surfaces-tenant-visibility.spec.md`
  lines: 500
  symbol: `Known Risks`
  excerpt: |
    - **Default resolver and multi-program sessions**: `tenant=None` for >1 program by design; a host with
      URL-declared tenants MUST install a resolver or its users see owner-only lists.

- path: `sdd/specs/agentstudio-tenant-visibility.spec.md`
  lines: 257
  symbol: `route table`
  excerpt: |
    | resolver installed, `scope.tenant is None` (unprefixed mount, multi-programme user) | empty lists;
    addressed routes 404 | 422 `tenant_required` | 422 `tenant_required` | applied |

- path: `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py`
  symbol: `resolve_session_tenant`
  excerpt: |
    Resolution order:
        1. Explicit ``tenant_id`` claim in the userinfo session dict.
        2. ``programs[0]`` (the formdesigner heuristic, generalized).
    ...
    S1 (FEAT-442 program, resolved question U1) will supersede this helper with
    the core `TenantContext` + a per-route decorator

- path: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
  symbol: `SessionScopeResolver`
  excerpt: |
    tenant = programs_list[0] if len(programs_list) == 1 else None

## Notes

- **Meaning for the data catalog — decision reversed, with a reason to keep in view.** Owner decision 4 (a set of
  tenants) reverses the FEAT-535 rule for reads. The rule was written to stop a multi-program user from being
  silently placed in the wrong tenant. A tenant *set* is safe for filtering reads (intersection), but a write or an
  execution of a global template still needs one tenant: which of the caller's programs runs a `tenant NULL`
  template is not answered by the set. The proposal should keep `tenant` (single, may be `None`) and add the set
  beside it, so UI surfaces, Agent Studio and metrics keep their semantics.
- **Overlap.** Three tenant resolvers exist (`SessionScopeResolver`, `resolve_session_tenant`, and the planned
  FEAT-442 `TenantContext`). The "earlier, separate feature" for multi-tenant `RequestScope` collides with the
  FEAT-442 S1 plan; the proposal should name it and say whether it supersedes or feeds it.
- The crew resolver reads `userinfo["tenant_id"]`; `SessionScopeResolver` does not. `UserSession.tenant_id` also
  exists in `auth/permission.py` (cited by the FEAT-558 proposal, FW-004).
- A host-installed `ScopeResolver` is the existing extension point for hosts with URL-declared tenants (FieldSync);
  the catalog should resolve tenants through it instead of reading the session itself.
- [cross-lane: type=git_log, intent=state of the FEAT-442 S1 TenantContext work (merged, in flight, or not started)]
