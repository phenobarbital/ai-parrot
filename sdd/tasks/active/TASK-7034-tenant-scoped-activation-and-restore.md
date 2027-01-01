# TASK-7034: Bind saved MCP preferences and their Vault credentials to the activating tenant

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7031, TASK-7032, TASK-7033
**Assigned-to**: unassigned
**Discovered-from**: `issue:fcdf25acdf61`

---

## Context

Ledger `issue:fcdf25acdf61` (major vulnerability): a saved MCP preference and its Vault credential
`mcp_{server}_{agent}` are keyed by user, agent and server only. With `enable_mcp_restore`,
`AgentTalk._restore_user_mcp_servers` reconnects under tenant B a server the user activated under
tenant A whenever B's policy allows the destination, using A's credential. Activating the same
server under B also overwrites A's stored credential.

TASK-7032 added `UserMCPServerConfig.tenant`. This task writes it on activation, names the Vault
credential per tenant, and makes restore skip a preference whose tenant is not the request's.
Deny-by-default choice (spec §8): a record with `tenant is None` — a tenantless activation or a
record saved before this feature — is restored only for tenantless requests; a user working under
a tenant re-activates the server once. Implements spec §3 Module 5.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R7 · reuses `hashlib` (already imported, verified: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:10`) and `UserMCPServerConfig.tenant` from TASK-7032. Nothing names a tenant-scoped credential: Does NOT Exist `session_mcp.credential_name` (query: `grep -rn "def credential_name" packages/`) · est. 20 LOC

- Add `session_mcp.credential_name(server, agent_id, tenant)`.
- `MCPHelperHandler.post`: use it for the Vault name and save `tenant=tenant` on the preference.
- `AgentTalk._restore_user_mcp_servers`: keep only preferences whose `tenant` equals the `tenant` argument.
- Tests in the integration file; keep the existing restore tests meaningful by giving their records the harness tenant.

**NOT in scope**: `MCPServerItemHandler.delete` (TASK-7035 rewrites it, including which credential it
deletes); the store key; deleting the credential a previous activation under another tenant left
in the Vault (spec §7 Known Shortcuts); the order of Vault write and connect in POST.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | New `credential_name` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | POST: tenant-scoped Vault name, `tenant` on the saved preference |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Restore filters by tenant |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Two new tests, one changed assertion, `tenant=` on saved records |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import hashlib  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:10
from parrot.handlers import session_mcp  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:35
from parrot.mcp.registry import UserMCPServerConfig  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:47
# tests (already imported in the integration file)
from parrot.handlers import agent as handlers  # verified: test_agent_mcp_redis_session.py:24
from parrot.handlers import mcp_helper  # verified: test_agent_mcp_redis_session.py:26
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
def bind_activator_tenant(config: MCPServerConfig, tenant: str | None) -> None:  # line 348
def activator_tenant(config: MCPServerConfig) -> str | None:  # line 353
async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:  # line 358

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py — MCPHelperHandler.post (line 162)
#   line 269:             tenant = admitted.tenant_id          (the tenant admitted for this request; may be None)
#   line 314:         vault_name: str | None = None
#   line 315:         if secret_params:
#   line 316:             vault_name = f"mcp_{req.server}_{agent_id}"
#   line 318:                 await store_vault_credential(user_id, vault_name, secret_params)
#   lines 356-363:
#         config = UserMCPServerConfig(
#             server_name=req.server,
#             agent_id=agent_id,
#             user_id=user_id,
#             params=non_secret_params,
#             vault_credential_name=vault_name,
#             active=True,
#         )

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _restore_user_mcp_servers(  # line 2007
        self, tool_manager: Any, request_session: Any, agent_name: str, *,
        tenant: str | None = None, reserved_names: set[str] | None = None,
    ) -> None:
        # line 2091:         saved_configs = [config for config in saved_configs if config.server_name in allowed_names]
        # line 2120: reads the credential with retrieve_vault_credential(user_id, config.vault_credential_name)
        #            — the name stored on the record, so restore needs no change for the new name

# packages/ai-parrot/src/parrot/mcp/registry.py (after TASK-7032)
class UserMCPServerConfig(BaseModel):
    tenant: Optional[str] = None
    config_name: Optional[str] = None

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
class Harness:  # line 103 — self.tenant = "tenant" (line 112); scope() and authorize() both report it
def _http_factory(monkeypatch) -> None:  # line 1106 — registry slug "perplexity" becomes an HTTP server
def _external_stores(monkeypatch) -> tuple[AsyncMock, AsyncMock]:  # line 1115 — returns (vault, save)
async def _post_server(harness, session, user=None) -> web.Response:  # line 1124 — POST {"server": "perplexity", "params": {"api_key": "sk-PRIVATE"}}
async def test_helper_post_delete_use_authenticated_identity(  # line 1153
    # line 1172:     vault.assert_awaited_once_with("identity-user", "mcp_perplexity_bot", {"api_key": "sk-PRIVATE"})
async def test_preference_without_descriptor_obeys_current_policy(  # line 749 — the pattern for a restore test:
    #   harness.bot.enable_mcp_restore = True; patch handlers._MCPPersistenceService.load_user_mcp_configs,
    #   "parrot.security.vault_utils.get_vault_keyring" and handlers._get_factory_map; PATCH {"tools": []}; POST QUERY
```

### Does NOT Exist
- ~~`session_mcp.credential_name`~~ — created by this task
- ~~`parrot.handlers.vault_utils.vault_name_for(...)`~~ — no naming helper exists; the name was an inline f-string
- ~~`UserMCPServerConfig.tenant_id`~~ — the field is `tenant`
- ~~a `tenant` argument on `MCPPersistenceService.load_user_mcp_configs`~~ — it takes `(user_id, agent_id)`; filter in the handler
- ~~`admitted.tenant`~~ — the admitted context exposes `tenant_id` and `user_id`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers",
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#activator_tenant",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_helper_post_delete_use_authenticated_identity"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- A tenantless activation keeps the historical name `mcp_{server}_{agent_id}`, so existing
  tenantless credentials stay readable.
- The tenant goes into the name as a digest, never verbatim: tenant ids are not guaranteed to be
  safe inside a credential name.
- Restore compares with `==` against the `tenant` keyword it already receives; `None == None`
  keeps tenantless restore working.
- `_restore_user_mcp_servers` is also exercised by `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py`
  with no tenant and records without one: those tests must keep passing unchanged.

---

## Implementation Blueprint

### Steps (in order)
1. Add `credential_name` to `session_mcp.py` — *why*: POST (this task) and DELETE (TASK-7035) must build the same name.
2. Use it in POST and save the tenant — *why*: the record must say who may restore it.
3. Filter in restore — *why*: this is the check that stops cross-tenant reuse.
4. Update and add tests; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list\[str\]:' packages/ai-parrot-server/src/parrot/handlers/session_mcp.py)
# BEFORE — insert above `async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:`
# (verified: session_mcp.py:358), leaving two blank lines on each side.
def credential_name(server: str, agent_id: str, tenant: str | None) -> str:
    """Name the Vault entry holding a user's secrets for *server* on *agent_id*, one per activating tenant.

    Args:
        server: Registry slug of the server.
        agent_id: Agent the activation belongs to.
        tenant: Tenant admitted for the activation, or ``None`` for a tenantless one.

    Returns:
        ``mcp_{server}_{agent_id}`` without a tenant (the historical name), otherwise that name
        followed by ``_`` and the first 16 hex digits of the tenant's SHA-256.
    """
    name = f"mcp_{server}_{agent_id}"
    if tenant is None:
        return name
    return f"{name}_{hashlib.sha256(tenant.encode()).hexdigest()[:16]}"
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'vault_name = f"mcp_{req.server}_{agent_id}"' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py)
# REPLACE `            vault_name = f"mcp_{req.server}_{agent_id}"` (verified: mcp_helper.py:316) with:
            vault_name = session_mcp.credential_name(req.server, agent_id, tenant)
# occurrences: 1 (verified: grep -c 'vault_credential_name=vault_name,' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py)
# AFTER — insert below `            vault_credential_name=vault_name,` (verified: mcp_helper.py:361)
            tenant=tenant,
```
**Why**: `tenant` is already bound at line 269 from the admitted context, before either site.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'saved_configs = \[config for config in saved_configs if config.server_name in allowed_names\]' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# REPLACE `        saved_configs = [config for config in saved_configs if config.server_name in allowed_names]`
# (verified: agent.py:2091) with:
        # A preference is restored only under the tenant that activated it (None: tenantless only).
        saved_configs = [
            config for config in saved_configs if config.server_name in allowed_names and config.tenant == tenant
        ]
```
Also add one sentence to the `tenant:` entry of the method docstring: "Saved preferences activated
under another tenant are skipped."

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'vault.assert_awaited_once_with("identity-user", "mcp_perplexity_bot", {"api_key": "sk-PRIVATE"})' packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py)
# 1. REPLACE that line (verified: line 1172, in test_helper_post_delete_use_authenticated_identity) with:
    scoped = handlers.session_mcp.credential_name("perplexity", "bot", "tenant")
    vault.assert_awaited_once_with("identity-user", scoped, {"api_key": "sk-PRIVATE"})
    assert scoped != "mcp_perplexity_bot" and save.await_args.args[0].tenant == "tenant"
# 2. Give every saved record the harness tenant: each `UserMCPServerConfig(` construction in this file
#    (8 occurrences, verified: grep -c 'UserMCPServerConfig(' <file>; e.g. lines 587, 720, 755, 769, 1567,
#    1597, 1620) gets the extra keyword `tenant=harness.tenant`. In tests that set `harness.tenant = None`
#    first this is None and changes nothing.
# 3. Append at the end of the file:
@pytest.mark.parametrize("tenant", ["tenant", None])
async def test_post_names_the_credential_per_tenant(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, tenant: str | None
) -> None:
    """The saved preference records the activating tenant; only a tenantless one keeps the historical name.

    Regression for issue:fcdf25acdf61.
    """
    harness.tenant = tenant
    _http_factory(monkeypatch)
    vault, save = _external_stores(monkeypatch)
    assert (await _post_server(harness, session)).status == 200
    saved = save.await_args.args[0]
    assert saved.tenant == tenant
    assert saved.vault_credential_name == vault.await_args.args[1]
    assert (saved.vault_credential_name == "mcp_perplexity_bot") is (tenant is None)


@pytest.mark.parametrize(("recorded", "restored"), [("tenant", True), ("other", False), (None, False)])
async def test_restore_skips_preferences_of_another_tenant(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, recorded: str | None, restored: bool
) -> None:
    """A preference is reconnected only under the tenant that activated it.

    Regression for issue:fcdf25acdf61.
    """
    harness.bot.enable_mcp_restore = True
    saved = UserMCPServerConfig(user_id="user", agent_id="bot", server_name="saved", tenant=recorded)
    # FILL IN: install the restore doubles exactly as test_preference_without_descriptor_obeys_current_policy
    #   does (load_user_mcp_configs -> [saved], get_vault_keyring, _get_factory_map with
    #   {"saved": lambda: integration.MCPServerConfig(name="saved", url=WEATHER["url"])}), send
    #   PATCH {"tools": []} and POST QUERY, then assert
    #   ("mcp_saved_ping" in json.loads(response.body)["output"]) is restored — bounded by AC7
```
**Why**: the first edit pins the new name; the second keeps the older restore tests testing what
they meant to test (a record of the current tenant that policy still refuses) instead of passing
because the record is now skipped for its missing tenant.

### FILL IN checklist
- [ ] `test_restore_skips_preferences_of_another_tenant` — the restore doubles and the final assertion; bounded by AC7
- [ ] step 2 — if a test fails after adding `tenant=harness.tenant` because it deliberately models another tenant, keep that test's own value; bounded by AC7

---

## Acceptance Criteria

Covers: AC6, AC7, AC33

- [ ] POST saves `tenant` on the preference and uses `credential_name` for the Vault entry
- [ ] Restore connects only preferences whose `tenant` equals the request tenant
- [ ] `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` and `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` pass unchanged
- [ ] `ruff check` is clean on the four files
- [ ] No public symbol, file or dependency is added beyond what "Files to Create / Modify" and the spec §3 Interface Skeletons list (AC33)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`

---

## Test Specification

The two new tests and the changed assertion in the blueprint. The Harness default tenant is the
string `"tenant"`; `harness.tenant = None` models a tenantless caller.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7031, TASK-7032, TASK-7033 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7034 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
