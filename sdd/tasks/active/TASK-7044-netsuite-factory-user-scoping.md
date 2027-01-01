# TASK-7044: NetSuite MCP factory — per-user token scope, no overwrite of the shared OAuth provider

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7040, TASK-7043
**Assigned-to**: unassigned
**Discovered-from**: `issue:f010a27ccadd`

---

## Context

Core half of ledger `issue:66b5174d493d` (the issue is cited by TASK-7045, which enforces the session
identity in the HTTP handlers), plus ledger `issue:f010a27ccadd`.

Verified on `dev` in `create_netsuite_mcp_server`
(`packages/ai-parrot/src/parrot/mcp/integration.py:858-933`):

1. `user_id` only selects delegated mode (`user_id is None`). It is never written to the config,
   so `HttpMCPSession._setup_oauth2` falls back to
   `user_id = getattr(self.config, "user_id", None) or "default"`
   (`packages/ai-parrot-server/src/parrot/mcp/transports/http.py:249`) and every user's NetSuite
   tokens are stored under the same `"default"` Vault scope.
2. The factory always calls `register_mcp_oauth2_provider(server_name=name, config=oauth2)`
   (line 932). The registry is a process-wide singleton keyed by `mcp:<name>`, and
   `OAuth2ProviderRegistry.register` overwrites, so one user's activation replaces the entry an
   operator or another user registered.

`issue:f010a27ccadd` asked for a `token_store` parameter on this factory because a test injected
it. That is obsolete: commit `8c758aa3c1` rewrote the test as `test_token_store_kwarg_removed`
(`tests/mcp/test_netsuite_mcp.py:222`), which asserts the factory **rejects** `token_store` with
`TypeError` — token storage moved to `VaultMCPTokenStorage`. This task keeps that contract and
records it; no `token_store` parameter is added.

This task also adds the small registry helper `bind_session_identity`, which TASK-7045 calls from
the HTTP handlers.

Implements spec §3 Module 15.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R7 · reuses `OAuth2ProviderRegistry.get` (verified: `packages/ai-parrot/src/parrot/auth/oauth2/registry.py:106`) and `MCPClientConfig.user_id` (verified: `packages/ai-parrot/src/parrot/mcp/client.py:236`). Nothing binds a catalog parameter to the session identity: Does NOT Exist `parrot.mcp.registry.bind_session_identity` (query: `grep -rn "bind_session_identity\|session_identity_params" packages/*/src`) · est. 18 LOC

- `create_netsuite_mcp_server`: when `user_id` is given, set `cfg.user_id = str(user_id)`; register
  the provider only in delegated mode or when `mcp:<name>` is not registered yet.
- `parrot/mcp/registry.py`: add `bind_session_identity(slug, params, user_id)`.
- Tests in `tests/mcp/test_netsuite_mcp.py`.

**NOT in scope**:
- The `netsuite` catalog descriptor and the HTTP handlers (TASK-7045).
- A `token_store` parameter (rejected by design, see Context).
- `create_oauth_mcp_server` and `create_netsuite_m2m_mcp_server`.
- `OAuth2ProviderRegistry` itself and `packages/ai-parrot/src/parrot/mcp/client.py`.
- Migrating tokens already stored under the `"default"` scope: affected users authorize again.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | `create_netsuite_mcp_server`: per-user scope, guarded registration |
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | New `bind_session_identity` |
| `tests/mcp/test_netsuite_mcp.py` | MODIFY | Factory and helper tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.auth.oauth2.registry import OAuth2ProviderRegistry  # verified: packages/ai-parrot/src/parrot/auth/oauth2/registry.py:69
from parrot.auth.oauth2.mcp_provider import register_mcp_oauth2_provider  # verified: packages/ai-parrot/src/parrot/auth/oauth2/mcp_provider.py:125 — imported LOCALLY inside the factory (integration.py:930) to avoid a circular import
from parrot.mcp.integration import create_netsuite_mcp_server  # verified: integration.py:858
from parrot.mcp.registry import MCPServerRegistry, get_factory_map  # verified: registry.py:393, :481
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/integration.py
def create_netsuite_mcp_server(
    *, account_id: str, client_id: str, user_id: Optional[str] = None, name: str = "netsuite",
    headers: Optional[Dict[str, Any]] = None, credential_provider: Optional[str] = None,
) -> MCPServerConfig:  # line 858 — keyword-only; NO **kwargs, so an unknown keyword raises TypeError
    #   if user_id is None and not credential_provider:
    #       raise ValueError("delegated MCP server requires credential_provider")      (lines 894-895)
    #   ...
    #   cfg = MCPServerConfig(name=name, transport="http", url=url, headers=..., auth_type="oauth2", oauth2=oauth2)   (918-925)
    #   if user_id is None:                                                             (926)
    #       cfg.inject_broker_credential = True                                         (927)
    #       cfg.credential_provider = credential_provider                               (928)
    #   # Register the provider so it can be discovered (local import avoids circular dep)   (929)
    #   from parrot.auth.oauth2.mcp_provider import register_mcp_oauth2_provider  # noqa: PLC0415   (930)
    #
    #   register_mcp_oauth2_provider(server_name=name, config=oauth2)                   (932)
    #   return cfg                                                                      (933)
def _is_delegated(config: Any) -> bool:  # line 92 — inject_broker_credential and user_id is None

# packages/ai-parrot/src/parrot/mcp/client.py
class MCPClientConfig:  # line 133 (dataclass; imported in integration.py as MCPServerConfig)
    user_id: Optional[str] = field(default=None)  # line 236 — scopes OAuth2 token storage
    inject_broker_credential: bool = False  # line 242

# packages/ai-parrot/src/parrot/auth/oauth2/registry.py
class OAuth2ProviderRegistry:  # line 69 — process-wide singleton
    @classmethod
    def _reset(cls) -> None:  # line 92 — tests only
    def register(self, provider: OAuth2Provider) -> None:  # line 96 — overwrites a duplicate provider_id
    def get(self, provider_id: str) -> Optional[OAuth2Provider]:  # line 106

# packages/ai-parrot/src/parrot/auth/oauth2/mcp_provider.py
class MCPOAuth2Provider(OAuth2Provider):  # line 36 — provider_id = f"mcp:{server_name}" (line 77); keeps the config in `_config` (line 81)
def register_mcp_oauth2_provider(server_name: str, config: MCPOAuth2Config, storage=None) -> MCPOAuth2Provider:  # line 125

# packages/ai-parrot/src/parrot/mcp/registry.py
from typing import Any, Dict, List, Optional  # line 20
def get_factory_map() -> Dict[str, Any]:  # line 481 — preceded by a three-line comment banner (lines 476-478)

# tests/mcp/test_netsuite_mcp.py
class TestCreateNetsuiteMcpServer:  # line 148
    def _make_cfg(self, **extra):  # line 151 — account_id="4984231", client_id="test-client", user_id="user@co.com"
    def test_provider_registered_in_oauth2_registry(self):  # line 213 — expects OAuth2ProviderRegistry().get("mcp:netsuite") is not None
    def test_token_store_kwarg_removed(self):  # line 222 — expects TypeError for token_store=
    def test_custom_name_overrides_default(self):  # line 245 — last test of the class; the "Registry Tests" banner follows at line 258-260
```

### Does NOT Exist
- ~~`create_netsuite_mcp_server(token_store=...)`~~ — rejected with `TypeError` by design; do NOT add the parameter
- ~~`parrot.mcp.registry.bind_session_identity`~~ — does not exist yet; this task creates it
- ~~`OAuth2ProviderRegistry.register_if_absent()` / `.has()` / `.unregister()`~~ — only `register`, `get`, `all`, `_reset`
- ~~`MCPOAuth2Provider.user_id`~~ — providers are not user-scoped
- ~~`MCPServerDescriptor.session_params`~~ — the descriptor has no such field; do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/mcp/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/mcp/test_netsuite_mcp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#create_netsuite_mcp_server",
    "sym:packages/ai-parrot/src/parrot/mcp/registry.py#get_factory_map",
    "sym:tests/mcp/test_netsuite_mcp.py#TestCreateNetsuiteMcpServer"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Registration rule (spec decision, deny by default): a call with `user_id` (a per-user activation)
  registers the provider only when `mcp:<name>` is free; it never replaces an existing entry. A
  delegated call (`user_id is None`, operator configuration) registers as before and may replace.
- Setting `cfg.user_id` does not make the config delegated: `_is_delegated` also requires
  `inject_broker_credential`, which stays `False` in per-user mode.
- Keep both imports local to the function (circular import, see `integration.py:23-25`).
- `bind_session_identity` returns a NEW dict for `netsuite` and the SAME object for every other
  slug; it never mutates its argument.
- The signature of `create_netsuite_mcp_server` does not change.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:274-281` — `valid_account_id`, the same "only netsuite" shape
- `packages/ai-parrot-server/src/parrot/mcp/transports/http.py:247-253` — where `config.user_id` scopes the Vault token storage

---

## Implementation Blueprint

### Steps (in order)
1. Edit the tail of `create_netsuite_mcp_server` — *why*: fixes the shared `"default"` token scope and the registry overwrite.
2. Add `bind_session_identity` to `registry.py` — *why*: TASK-7045 needs it to force the session identity.
3. Add the tests — *why*: both behaviours are security decisions.
4. Run the Validation Commands and `ruff check` on the three files — *why*: the merge gate runs both.

### `packages/ai-parrot/src/parrot/mcp/integration.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c -F 'register_mcp_oauth2_provider(server_name=name, config=oauth2)' the file)
#   — integration.py:842 (create_oauth_mcp_server, DO NOT TOUCH) and integration.py:932 (create_netsuite_mcp_server).
# Disambiguate by function: edit only inside `def create_netsuite_mcp_server(` (integration.py:858-933).
# REPLACE its last eight lines (integration.py:926-933), from `    if user_id is None:` to `    return cfg`, with:
    if user_id is None:
        cfg.inject_broker_credential = True
        cfg.credential_provider = credential_provider
    else:
        # Per-user activation: scope the Vault token storage to this user, never to "default".
        cfg.user_id = str(user_id)
    # Local imports avoid a circular dependency.
    from parrot.auth.oauth2.mcp_provider import register_mcp_oauth2_provider  # noqa: PLC0415
    from parrot.auth.oauth2.registry import OAuth2ProviderRegistry  # noqa: PLC0415

    # The registry is process-wide: a per-user activation never replaces an existing entry.
    if user_id is None or OAuth2ProviderRegistry().get(f"mcp:{name}") is None:
        register_mcp_oauth2_provider(server_name=name, config=oauth2)
    return cfg
```
Also update the docstring `Args:` entry for `user_id` to:
`user_id: Caller's user identifier. Scopes the Vault token storage of this connection; ``None`` selects delegated mode, which requires ``credential_provider``.`

**Why**: `http.py:249` already reads `config.user_id`; the factory just never set it.

### `packages/ai-parrot/src/parrot/mcp/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'def get_factory_map() -> Dict[str, Any]:' packages/ai-parrot/src/parrot/mcp/registry.py) — registry.py:481
# BEFORE — insert above the three-line comment banner "# Factory dispatch map — ..." (registry.py:476-478):

def bind_session_identity(slug: str, params: Dict[str, Any], user_id: str) -> Dict[str, Any]:
    """Set the identity parameters of *slug* from the authenticated session.

    The ``netsuite`` factory scopes its token storage by ``user_id``. That value must be the
    authenticated user, never a value from the request body or from a saved preference, so it is
    overwritten here. Other servers take no identity parameter.

    Args:
        slug: Registry slug of the server.
        params: Factory parameters. Not modified.
        user_id: The authenticated user's identifier.

    Returns:
        A new mapping with ``user_id`` set for ``netsuite``; *params* itself for any other slug.
    """
    if slug != "netsuite":
        return params
    return {**params, "user_id": user_id}
```
**Why**: one function shared by POST and restore keeps the rule in one place.

### `tests/mcp/test_netsuite_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'def test_custom_name_overrides_default(self):' tests/mcp/test_netsuite_mcp.py) — line 245
# AFTER — insert below the body of `test_custom_name_overrides_default` (it ends at line 255), still inside
# class TestCreateNetsuiteMcpServer and above the "Registry Tests" comment banner (lines 258-260):

    @pytest.fixture
    def clean_oauth_registry(self):
        """Start and end with an empty process-wide OAuth2 provider registry."""
        from parrot.auth.oauth2.registry import OAuth2ProviderRegistry

        OAuth2ProviderRegistry._reset()
        yield OAuth2ProviderRegistry()
        OAuth2ProviderRegistry._reset()

    def test_user_id_scopes_token_storage(self):
        """A per-user config carries the user id, so tokens are not stored under 'default'."""
        cfg = self._make_cfg()
        assert cfg.user_id == "user@co.com"
        assert cfg.inject_broker_credential is False

    def test_delegated_config_has_no_user_id(self):
        """Delegated mode keeps user_id unset."""
        from parrot.mcp.integration import create_netsuite_mcp_server

        cfg = create_netsuite_mcp_server(account_id="4984231", client_id="op-client", credential_provider="netsuite")
        assert cfg.user_id is None and cfg.inject_broker_credential is True

    def test_user_activation_keeps_registered_provider(self, clean_oauth_registry):
        """A per-user activation never replaces the provider already registered under the name."""
        from parrot.mcp.integration import create_netsuite_mcp_server

        create_netsuite_mcp_server(account_id="4984231", client_id="op-client", credential_provider="netsuite")
        operator = clean_oauth_registry.get("mcp:netsuite")
        assert operator is not None
        self._make_cfg()  # user_id="user@co.com", client_id="test-client"
        assert clean_oauth_registry.get("mcp:netsuite") is operator

    def test_first_user_activation_registers_provider(self, clean_oauth_registry):
        """With nothing registered, a per-user activation still registers the provider."""
        # FILL IN: call self._make_cfg() and assert clean_oauth_registry.get("mcp:netsuite") is not None;
        #   then call create_netsuite_mcp_server(account_id="4984231", client_id="op-client",
        #   credential_provider="netsuite") and assert the registered provider object CHANGED
        #   (delegated calls replace) — bounded by AC21
        raise NotImplementedError


class TestBindSessionIdentity:
    """Tests for parrot.mcp.registry.bind_session_identity."""

    def test_netsuite_user_id_is_overwritten(self):
        from parrot.mcp.registry import bind_session_identity

        params = {"account_id": "4984231", "user_id": "someone-else"}
        bound = bind_session_identity("netsuite", params, "alice")
        assert bound == {"account_id": "4984231", "user_id": "alice"}
        assert params["user_id"] == "someone-else"  # the argument is not modified

    def test_other_servers_are_untouched(self):
        from parrot.mcp.registry import bind_session_identity

        params = {"api_key": "k"}
        assert bind_session_identity("perplexity", params, "alice") is params
```
**Why**: `test_provider_registered_in_oauth2_registry` (line 213) and
`test_token_store_kwarg_removed` (line 222) stay as they are and must still pass: the first
because a per-user call registers when the name is free or already registered, the second because
the signature is unchanged. Replace the `raise NotImplementedError` line.

### FILL IN checklist
- [ ] `test_netsuite_mcp.py::test_first_user_activation_registers_provider` — the two-step assertion; bounded by AC21

---

## Acceptance Criteria

Covers: AC21, AC33

- [ ] A config built with `user_id` has `cfg.user_id == str(user_id)`; a delegated one has `None`
- [ ] A per-user call does not replace a provider already registered as `mcp:<name>`; a delegated call does
- [ ] `create_netsuite_mcp_server(token_store=...)` still raises `TypeError` (`test_token_store_kwarg_removed` passes unchanged)
- [ ] `bind_session_identity` overwrites `user_id` for `netsuite` only and never mutates its argument
- [ ] `ruff check` is clean on the three files
- [ ] The Completion Note records commit `8c758aa3c1` as the resolution of `issue:f010a27ccadd`
- [ ] No public symbol, file or dependency is added beyond what "Files to Create / Modify" and the spec §3 Interface Skeletons list (AC33)

---

## Validation Commands

- `pytest tests/mcp/test_netsuite_mcp.py -q`
- `pytest tests/mcp/test_factory_migration.py -q`
- `pytest packages/ai-parrot/tests/mcp/test_mcp_delegated_principal.py -q`

---

## Test Specification

The blueprint block is the test specification. `tests/mcp/` is at the repository root and is only
collected when the `mcp` SDK is importable; it is installed in the project venv (the file ran
green, 30 tests, when this task was written). If a test in `test_mcp_delegated_principal.py`
asserts `cfg.user_id is None`, it concerns delegated mode and must keep passing.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7040 and TASK-7043 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code
   (TASK-7040 edited `integration.py` and TASK-7043 edited `registry.py`: line numbers may have moved);
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7044 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
