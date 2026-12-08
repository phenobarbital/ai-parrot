---
id: FW-009
query_id: Q041
type: wiki_query
intent: "QuerySource-side PBAC: enforcement core and slug policies."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-009 — QuerySource has its own request-optional PBAC (`QS(principal=...)`), which is a silent no-op when no PBAC runtime is registered in the process

## Summary

QuerySource (FEAT-150, sibling repository) ships a PBAC evaluation core shared by its handlers, the describe
endpoints and in-process `QS`. `enforce_principal(principal, resource_type, resource_name, action, tenant=)`
evaluates a `QSPrincipal` without a request. When no PBAC runtime is registered it returns
`AccessDecision(allowed=True, pbac_enabled=False)` — one warning per process if `QS_PBAC_ENABLED` is set. When the
evaluator is missing, or the evaluator raises, it denies. A sessionless ("authz-form") principal is denied unless
`QS_PBAC_ALLOW_SESSIONLESS_AUTHZ` is on. QuerySource uses the navigator-auth `SLUG` resource type with
`slug:execute` / `slug:list`, and has a temporary `policies/slugs.yaml`.

## Citations

- wiki: `querysource::file:querysource/auth/enforcement.py` (Q041 score=0.46), `querysource::file:sdd/specs/pbac-request-credentials.spec.md` (score=0.24), `querysource::file:tests/integration/test_qs_principal_e2e.py` (score=0.51), `querysource::file:policies/slugs.yaml` (parent query score=0.58), `mem-073cac17d5e0`

- path: `querysource/auth/enforcement.py`
  symbol: `enforce_principal`
  excerpt: |
    PBAC off → allowed (debug log; one warning per process when QS_PBAC_ENABLED).
    Evaluator missing → QueryAccessDenied. Authz-form principal with PBAC active and
    QS_PBAC_ALLOW_SESSIONLESS_AUTHZ false → QueryAccessDenied; flag on → evaluated with
    user=None. Deny → QueryAccessDenied.

- path: `querysource/auth/enforcement.py`
  symbol: `resolve_evaluator`
  excerpt: |
    runtime = get_pbac_runtime()
    if runtime is None or runtime.guardian is None:
        return (False, None)

- path: `querysource/auth/enforcement.py`
  symbol: `build_eval_context`
  excerpt: |
    request None → EvalContext.from_userinfo(userinfo, user=, session=) when navigator-auth provides
    it, else EvalContext(request=_ServiceRequest(), ...).

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py`
  symbol: `QuerySlugSource`
  excerpt: |
    def __init__(self, slug, prefetch_schema_enabled=True, permanent_filter=None, *,
                 tenant=None, is_multiquery=False, multi_output=None, principal=None, definition=None)
    (from FEAT-880 finding F001, lines 56-130)

## Notes

- Paths under `querysource/` are in the QuerySource repository (wiki namespace `querysource`), not in ai-parrot.
- **Meaning for the data catalog — constraint and overlap.**
  - There are two PBAC layers for a slug: QuerySource's own (`SLUG` / `slug:execute`, by principal) and ai-parrot's
    (`source:read` on `query_slug:<tenant|public>:<slug>`, FW-003). `QuerySlugSource` already forwards a
    `principal`; `QuerysourceToolkit.execute_slug` builds `QS(slug=, conditions=, tenant=)` with no principal (seen
    by the parent), so QuerySource's layer does not run for toolkit calls.
  - QuerySource's layer cannot be the enforcement point for the hard cut: it is a no-op whenever the process has no
    PBAC runtime (an `mcp-local` server, a script). Decision 1's default-deny has to be enforced in ai-parrot's
    catalog adapter, with QuerySource's check as defence in depth by passing `principal=`.
  - `enforce_principal` is a working model for decision 7's session-less caller: a principal object distinct from a
    request, an explicit flag for sessionless authorization, and structured log fields per decision.
- QuerySource denials surface as `QueryAccessDenied`; the tenant routes answer 404 for every denial (memory
  `mem-073cac17d5e0`).
- [cross-lane: type=grep, intent=check whether QuerysourceToolkit or `_qs.py` ever passes `principal=` to QS/MultiQS, and how QuerySlugSource builds its principal from the PermissionContext]
