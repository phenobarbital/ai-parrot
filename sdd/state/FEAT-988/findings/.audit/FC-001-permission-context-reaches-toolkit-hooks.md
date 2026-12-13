---
id: FC-001
query_id: Q001, Q002, Q023
type: read
intent: "How AbstractToolkit hands _permission_context to hooks; what identity PermissionContext / EvalContext carry."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-001
---

# FC-001 — The PermissionContext already reaches every toolkit `_pre_execute`; it carries one `tenant_id` and optional `programs`

## Summary

`ToolkitTool._execute` always calls `toolkit._pre_execute(name, **kwargs, _permission_context=pctx)`, with `pctx`
possibly `None`; `_post_execute` does not get it. `UserSession` has a single `tenant_id: str`; `groups` and
`programs` are read from `session.metadata` when the PDP userinfo is built. So the seam for the hard cut exists
(a `_pre_execute` override that denies on `pctx is None`), and multi-tenancy can already be expressed for PBAC
through `metadata["programs"]`, but nothing guarantees callers populate it.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/toolkit.py`
  lines: 144-207
  symbol: `ToolkitTool._execute`
  excerpt: |
    pctx = getattr(self, "_current_pctx", None)
    hook_kwargs = dict(kwargs)
    hook_kwargs["_permission_context"] = pctx
    await toolkit._pre_execute(self.name, **hook_kwargs)
    ...
    result = await toolkit._post_execute(self.name, result, **kwargs)

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 22-50
  symbol: `UserSession`
  excerpt: |
    user_id: str
    tenant_id: str
    roles: frozenset[str]
    metadata: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 219-237
  symbol: `permission_userinfo`
  excerpt: |
    return {
        "username": session.user_id, "user_id": session.user_id,
        "tenant_id": session.tenant_id,
        "groups": list(metadata.get("groups", [])),
        "roles": list(session.roles),
        "programs": list(metadata.get("programs", [])),
    }

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 240-274
  symbol: `to_eval_context`
  excerpt: |
    ctx = _EvalContext.__new__(_EvalContext)
    ctx.store = {}
    ctx.store["request"] = None
    ctx.store["user"] = session.user_id
    ctx.store["userinfo"] = userinfo

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 176-216
  symbol: `build_principal_context`
  excerpt: |
    return PermissionContext(
        session=UserSession(user_id=principal, tenant_id=tenant_id or principal, roles=roles or frozenset()),
        channel=channel,
    )

- path: `packages/ai-parrot/src/parrot/auth/eval_context.py`
  lines: 23-89
  symbol: `build_eval_context`
  excerpt: |
    userinfo = session.get(_AUTH_SESSION, {}) if hasattr(session, "get") else {}
    ...
    return EvalContext(request=request, user=user, userinfo=userinfo, session=session)

## Notes

- Data-catalog meaning: **seam**. The catalog gate belongs in `_pre_execute` of `DatabaseToolkit` and
  `QuerysourceToolkit`; the hook already receives the context and may raise before the bound method runs.
- `build_principal_context` defaults `tenant_id` to the principal id — a context built that way carries no real
  tenant and no `programs`; the catalog must treat that as "no tenant", not as a tenant named after the user.
- `to_eval_context` builds `EvalContext` with `__new__` (documented hack, pinned to navigator-auth 0.19.x in the
  comment); `build_eval_context` (HTTP path) is fail-open and returns `None` on any failure.
- Two identity shapes exist: `PermissionContext` (tool path) and `RequestScope` (HTTP path). A catalog resolver
  needs one neutral "caller scope" both can be converted to.
