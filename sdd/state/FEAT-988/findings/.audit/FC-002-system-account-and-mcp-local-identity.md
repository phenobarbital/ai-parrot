---
id: FC-002
query_id: Q003, Q020
type: read
intent: "Request-less identity: what system_account offers, and how mcp-local builds a toolkit with or without a principal."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-002
---

# FC-002 — Two request-less identities exist: an env-declared system account, and a `parrot login` principal that `mcp-local` binds

## Summary

`SystemAccount` is an env-declared service principal (`PARROT_SYSTEM_ACCOUNT_ID/_TENANT/_ROLES`) that resolves to
a real `PermissionContext` or raises `SystemAccountNotProvisioned`; it exists because a falsy context makes the
DatasetManager guards fail open. `parrot mcp-local NAME` builds the toolkit from a section of
`.parrot/mcp-toolkits.yaml` and takes `--login-file` (`PARROT_LOGIN_FILE`): when a login exists the server binds
a Navigator principal (`build_cli_permission_context`); with no login it "keeps existing behavior" (anonymous);
an unusable login fails closed.

## Citations

- path: `packages/ai-parrot/src/parrot/auth/system_account.py`
  lines: 38-87
  symbol: `SystemAccount`
  excerpt: |
    account_id: str
    tenant_id: Optional[str] = None
    roles: frozenset[str] = Field(default_factory=frozenset)
    @classmethod
    def from_env(cls) -> Optional["SystemAccount"]: ...
    def to_permission_context(self, channel: str = "scheduler") -> PermissionContext: ...

- path: `packages/ai-parrot/src/parrot/auth/system_account.py`
  lines: 90-126
  symbol: `resolve_system_account_context`
  excerpt: |
    account = account or SystemAccount.from_env()
    if account is None:
        raise SystemAccountNotProvisioned(...)
    ctx = account.to_permission_context(channel=channel)

- path: `packages/ai-parrot/src/parrot/mcp/local_cli.py`
  lines: 269-359
  symbol: `mcp_local`
  excerpt: |
    @click.option("--login-file", "login_file", default=None, type=click.Path(path_type=Path),
        envvar="PARROT_LOGIN_FILE",
        help="parrot login file to bind the Navigator principal (default ~/.parrot/login.json).")
    ...
    server = create_toolkit_mcp_server(name, root, login_file=login_file, **overrides)

- path: `packages/ai-parrot/src/parrot/mcp/toolkit_server.py`
  lines: 124-146
  symbol: `_ToolkitStdioMCPServer._bind_identity`
  excerpt: |
    """Resolve the login principal + CLI broker once; no login keeps existing behavior.
    A login that exists but cannot be used ... fails closed"""
    from parrot.cli.principal import CliPrincipalResolver, build_cli_permission_context
    ...
    if record is None:
        return

## Notes

- Data-catalog meaning: **seam, and a correction to the brainstorm**. `mcp-local` is not always session-less:
  with `parrot login` it has a principal. The owner's rule (decision 7: no session → `public` entries only,
  `allow_uncataloged` as migration flag) applies to the *no-login* branch; a logged-in `mcp-local` can use the
  normal intersection rule, provided the CLI context carries the user's programs/groups (not verified —
  `parrot/cli/principal.py` was not read).
- `SystemAccount` has one `tenant_id` and roles only: no `programs`, no groups. For seeds and the schema plane it
  is the existing way to obtain a non-falsy context; "tenant declared in server configuration" for global
  templates can map to `PARROT_SYSTEM_ACCOUNT_TENANT` or to the toolkit's `programs`.
- The toolkit configuration for `mcp-local` comes from `.parrot/mcp-toolkits.yaml` (FEAT-570); that file is where
  `allow_uncataloged` and the catalog filter of a local server would live.
- [cross-lane: type=wiki_query, intent=what build_cli_permission_context puts in the context (programs, groups, tenant) — FEAT-773/777 CLI login]
