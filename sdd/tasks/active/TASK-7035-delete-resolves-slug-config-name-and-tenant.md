# TASK-7035: DELETE mcp-servers resolves the registry slug, the config name and the tenant

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7034
**Assigned-to**: unassigned
**Discovered-from**: `issue:2260e96b14e7`

---

## Context

Ledger `issue:2260e96b14e7` (major bug): `POST /{agent}/mcp-servers` registers the live client
under the name the factory produced (`mcp_config.name` — for `websocket` and `quic` a name the user
chose) but saves the preference and the Vault credential under the registry slug (`req.server`).
`DELETE /{agent}/mcp-servers/{server_name}` uses the path name for all three. So DELETE by slug
answers 200 and removes the preference while the client stays connected, and DELETE by config name
removes the client and leaves the preference, which restore brings back.

After TASK-7034 the credential name also depends on the tenant, and DELETE still deletes
`mcp_{server}_{agent}`. This task makes DELETE load the caller's saved record, match the path name
against both names, and act only on what the caller's current tenant activated. Implements spec §3
Module 6.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R7 · reuses `MCPPersistenceService.load_user_mcp_configs` (verified: `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py:121`), `session_mcp.activator_tenant` (verified: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:353`) and `UserMCPServerConfig.config_name` from TASK-7032. Nothing links a live client to its slug: Does NOT Exist `session_mcp.activator_slug` (query: `grep -rn "activator_slug" packages/`) · est. 45 LOC

- `session_mcp.py`: add `bind_activator_slug` / `activator_slug` next to the tenant pair.
- `MCPHelperHandler.post`: bind the slug on the live config and save `config_name=mcp_config.name`.
- `MCPServerItemHandler.delete`: resolve the tenant, load the record, remove the matching live
  client(s), deactivate the record and delete the credential the record names.
- Tests: integration cases for both names and for another tenant's record; update the three
  DELETE unit tests.

**NOT in scope**: an `agent:configure` gate on DELETE (not part of the issue; DELETE only removes
the caller's own session state and preference); the three `logger` calls of `delete()` that format
`exc` — keep their message strings verbatim, a later task of this feature redacts them; the
session activation descriptor (TASK-7036).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | `bind_activator_slug`, `activator_slug` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | POST binds the slug and saves `config_name`; DELETE rewritten |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | New DELETE tests; DELETE assertions of one existing test |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | `TestMCPServerItemHandlerDelete` mocks the loaded record |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported in packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py
from parrot.handlers import session_mcp  # verified: mcp_helper.py:35
from parrot.handlers.mcp_persistence import MCPPersistenceService  # verified: mcp_helper.py:36
from parrot.handlers.scope import get_scope_resolver  # verified: mcp_helper.py:38
from parrot.handlers.vault_utils import delete_vault_credential, store_vault_credential  # verified: mcp_helper.py:39-42
from parrot.mcp.registry import UserMCPServerConfig  # verified: mcp_helper.py:47
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
_ACTIVATOR_TENANT = "_activator_tenant"  # line 345
def bind_activator_tenant(config: MCPServerConfig, tenant: str | None) -> None:  # line 348 — setattr(config, _ACTIVATOR_TENANT, tenant)
def activator_tenant(config: MCPServerConfig) -> str | None:  # line 353 — getattr(config, _ACTIVATOR_TENANT, None)
def credential_name(server: str, agent_id: str, tenant: str | None) -> str:  # added by TASK-7034

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py
def _get_user_id_from_handler(handler: BaseView) -> str:  # line 62
async def _get_tool_manager(request: web.Request, agent_id: str) -> ToolManager:  # line 82
class MCPHelperHandler(BaseView):  # line 143
    async def post(self) -> web.Response:  # line 162
        # line 331:         session_mcp.bind_activator_tenant(mcp_config, tenant)
        # lines 356-363: the UserMCPServerConfig(...) saved after a successful connect (TASK-7034 added tenant=tenant)
class MCPActiveHandler(BaseView):  # line 396
    async def get(self) -> web.Response:  # line 403 — lines 415-421 show how a handler resolves the tenant:
        #     try:
        #         tenant = (await get_scope_resolver(self.request.app).resolve(self.request)).tenant
        #     except web.HTTPException:
        #         raise
        #     except Exception as exc:
        #         logger.warning("Scope resolution failed for MCP listing: %s", type(exc).__name__)
        #         return self.json_response({"message": "Scope resolution is unavailable."}, status=503)
class MCPServerItemHandler(BaseView):  # line 440
    async def delete(self) -> web.Response:  # line 447; current body lines 456-513

# packages/ai-parrot/src/parrot/tools/mcp_mixin.py  (ToolManager inherits these)
    async def remove_mcp_server(self, server_name: str) -> bool:  # line 363
    def list_mcp_servers(self) -> List[str]:  # line 453
    def get_mcp_config(self, server_name: str) -> Optional['MCPServerConfig']:  # line 472

# packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py
    async def load_user_mcp_configs(self, user_id: str, agent_id: str) -> List[UserMCPServerConfig]:  # line 121 — active records only
    async def remove_user_mcp_config(self, user_id: str, agent_id: str, server_name: str) -> bool:  # line 166 — server_name is the slug

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
async def _delete_server(harness, session, user=None) -> web.Response:  # line 1137 — DELETE .../mcp-servers/perplexity
async def _post_body(harness, session, server: str, params: dict[str, Any]) -> web.Response:  # line 1410
async def test_helper_post_delete_use_authenticated_identity(  # line 1153 — lines 1174-1177 assert the DELETE effects

# packages/ai-parrot/tests/unit/test_mcp_helper_handler.py
class TestMCPServerItemHandlerDelete:  # line 417 — test_delete_removes_from_toolmanager_and_db (432),
    # test_delete_also_removes_vault_credential (458), test_delete_returns_confirmation (480); each patches
    # "parrot.handlers.mcp_helper._get_tool_manager", "...MCPPersistenceService" and "...delete_vault_credential";
    # the mocked request resolves scope to tenant None (line 38)
```

### Does NOT Exist
- ~~`session_mcp.activator_slug` / `bind_activator_slug`~~ — created by this task
- ~~`MCPServerConfig.slug` / `MCPServerConfig.registry_name`~~ — a live config does not know its registry slug
- ~~`MCPPersistenceService.get_user_mcp_config(user, agent, server)`~~ — load the list and pick the record
- ~~`ToolManager.find_mcp_server(...)`~~ — iterate `list_mcp_servers()` and read `get_mcp_config(name)`
- ~~`self.request.tenant`~~ — resolve the tenant with `get_scope_resolver(self.request.app).resolve(self.request)`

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
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPServerItemHandler.delete",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#activator_tenant",
    "sym:packages/ai-parrot/tests/unit/test_mcp_helper_handler.py#TestMCPServerItemHandlerDelete"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The response shape stays `{"server": <path name>, "message": ..., "removed_from_db": <bool>}` with status 200,
  also when nothing matched.
- A live client is removed only when `session_mcp.activator_tenant(config) == tenant`; a record is
  deactivated only when `record.tenant == tenant`. Another tenant's server is left alone.
- The credential deleted is the one the record names (`record.vault_credential_name`), never a
  recomputed name.
- Keep the three existing log calls of `delete()` and their message strings
  (`"Failed to remove MCP server '%s' from ToolManager: %s"`, `"Failed to soft-delete MCP config for '%s': %s"`,
  `"Vault cleanup for '%s': %s"`) exactly as they are.
- A load failure must not stop the removal of the live client: log `type(exc).__name__` and go on
  with no record.

---

## Implementation Blueprint

### Steps (in order)
1. Add the slug pair to `session_mcp.py` — *why*: without a saved record (persistence failed at activation) the slug is the only link from `DELETE .../websocket` to a client named `user-server`.
2. POST: bind the slug and save `config_name` — *why*: DELETE by config name needs the record to say which slug it belongs to.
3. Rewrite `delete()` — *why*: one path name must reach the client, the record and the credential.
4. Update the unit tests and add the integration tests; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_ACTIVATOR_TENANT = "_activator_tenant"' packages/ai-parrot-server/src/parrot/handlers/session_mcp.py)
# AFTER — insert below the `activator_tenant` function (verified: session_mcp.py:353-355), two blank lines apart.
_ACTIVATOR_SLUG = "_activator_slug"


def bind_activator_slug(config: MCPServerConfig, slug: str) -> None:
    """Record the registry slug *config* was activated from; its own name may be one the user chose."""
    setattr(config, _ACTIVATOR_SLUG, slug)


def activator_slug(config: MCPServerConfig) -> str | None:
    """Return the registry slug *config* was activated from, or ``None`` when none was recorded."""
    return getattr(config, _ACTIVATOR_SLUG, None)
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'session_mcp.bind_activator_tenant(mcp_config, tenant)' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py)
# AFTER — insert below `        session_mcp.bind_activator_tenant(mcp_config, tenant)` (verified: mcp_helper.py:331)
        session_mcp.bind_activator_slug(mcp_config, req.server)
# AFTER — insert below `            tenant=tenant,` (added by TASK-7034 inside the UserMCPServerConfig(...) call near line 361)
            config_name=mcp_config.name,

# REPLACE the part of MCPServerItemHandler.delete between
#   `        server_name = self.request.match_info.get("server_name", "")` (verified: mcp_helper.py:462)
# and
#   `        logger.info(` of the "Deactivated MCP server" message (verified: mcp_helper.py:501)
# with:
        try:
            tenant = (await get_scope_resolver(self.request.app).resolve(self.request)).tenant
        except web.HTTPException:
            raise
        except Exception as exc:
            logger.warning("Scope resolution failed for MCP deactivation: %s", type(exc).__name__)
            return self.json_response({"message": "Scope resolution is unavailable."}, status=503)

        persistence = MCPPersistenceService()
        record = None
        try:
            saved = await persistence.load_user_mcp_configs(user_id, agent_id)
            # FILL IN: record = the first saved config with config.tenant == tenant whose server_name or
            #   config_name equals server_name — bounded by AC8
        except Exception as exc:
            logger.warning("Failed to load MCP config for '%s': %s", server_name, type(exc).__name__)
        slug = record.server_name if record is not None else server_name
        names = {server_name, slug}
        if record is not None and record.config_name:
            names.add(record.config_name)

        # Remove from session ToolManager (best-effort): only what this tenant activated.
        tool_manager = await _get_tool_manager(self.request, agent_id)
        for name in list(tool_manager.list_mcp_servers()):
            live = tool_manager.get_mcp_config(name)
            if session_mcp.activator_tenant(live) != tenant:
                continue
            if name not in names and session_mcp.activator_slug(live) != slug:
                continue
            try:
                await tool_manager.remove_mcp_server(name)
            except Exception as exc:
                logger.warning(
                    "Failed to remove MCP server '%s' from ToolManager: %s",
                    server_name,
                    exc,
                )

        removed = False
        if record is not None:
            # FILL IN: keep the two existing try/except blocks (soft-delete, then Vault cleanup) with their
            #   log calls unchanged, but call persistence.remove_user_mcp_config(user_id, agent_id, slug) and,
            #   only when record.vault_credential_name is set,
            #   delete_vault_credential(user_id, record.vault_credential_name) — bounded by AC8
            removed = False  # placeholder line: replaced by the two blocks described above
```
**Why this shape**: the record decides the slug; the slug and the record's `config_name` decide
which live clients go; the tenant check keeps another tenant's server and preference untouched.
Update the method docstring: it now also returns 503 when the scope cannot be resolved.

### `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestMCPServerItemHandlerDelete:' packages/ai-parrot/tests/unit/test_mcp_helper_handler.py)
# In the three DELETE tests that reach persistence (lines 432, 458, 480):
#   - mock_ps.return_value.load_user_mcp_configs = AsyncMock(return_value=[record]) with
#       record = UserMCPServerConfig(server_name="perplexity", agent_id="a1", user_id="test-user-42",
#                                    vault_credential_name="mcp_perplexity_a1")
#     (import UserMCPServerConfig from parrot.mcp.registry, line 17)
#   - replace the AsyncMock tool manager with a MagicMock whose list_mcp_servers() returns ["perplexity"],
#     whose get_mcp_config() returns SimpleNamespace() (already imported, line 4; no recorded tenant: matches tenant None) and
#     whose remove_mcp_server is an AsyncMock(return_value=True)
# FILL IN: apply that to each of the three tests; their existing assertions stay valid — bounded by AC8
```

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'delete_vault.assert_awaited_once_with("identity-user", "mcp_perplexity_bot")' <file>)
# 1. In test_helper_post_delete_use_authenticated_identity (line 1153): add
#       load_user_mcp_configs=AsyncMock(side_effect=lambda *_: [save.await_args.args[0]]),
#    to the SimpleNamespace that replaces MCPPersistenceService (lines 1164-1167), and replace line 1176 with:
    delete_vault.assert_awaited_once_with("identity-user", scoped)
# 2. Append at the end of the file:
@pytest.mark.parametrize("path_name", ["websocket", "user-server"])
async def test_delete_finds_client_preference_and_credential_by_either_name(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch, path_name: str
) -> None:
    """The registry slug and the config name both remove the client, the preference and the credential.

    Regression for issue:2260e96b14e7.
    """
    harness.tenant = None
    # FILL IN: activate with _post_body(harness, session, "websocket", {"name": "user-server",
    #   "url": "wss://public.example/mcp"}) using _external_stores plus a persistence double that also has
    #   load_user_mcp_configs (returning the saved record) and remove_user_mcp_config; patch
    #   mcp_helper.delete_vault_credential; send DELETE for path_name (copy _delete_server with
    #   match_info={"agent_id": "bot", "server_name": path_name}); assert status 200, the client's
    #   disconnect awaited once, remove_user_mcp_config awaited with ("user", "bot", "websocket") and
    #   session["stable_tool_manager"].list_mcp_servers() == [] — bounded by AC8


async def test_delete_leaves_another_tenants_server(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server activated under one tenant is neither disconnected nor deactivated from another."""
    # FILL IN: _http_factory + stores as above; POST under "tenant"; set harness.tenant = "other"; DELETE;
    #   assert status 200, '"removed_from_db": false' in the body (json.loads(...)["removed_from_db"] is False),
    #   the client's disconnect not awaited and remove_user_mcp_config not awaited — bounded by AC8
```

### FILL IN checklist
- [ ] `mcp_helper.py::MCPServerItemHandler.delete` — the record match; bounded by AC8
- [ ] `mcp_helper.py::MCPServerItemHandler.delete` — the soft-delete and Vault blocks under `if record is not None`; bounded by AC8
- [ ] `test_mcp_helper_handler.py` — the three DELETE tests; bounded by AC8
- [ ] the two new integration tests; bounded by AC8

---

## Acceptance Criteria

Covers: AC8, AC33

- [ ] DELETE by slug and DELETE by config name each disconnect the client, deactivate the record and delete the credential the record names
- [ ] Nothing of another tenant is removed and `removed_from_db` is `false` in that case
- [ ] The three log message strings of `delete()` listed in Key Constraints are unchanged
- [ ] `ruff check` is clean on the four files
- [ ] No public symbol, file or dependency is added beyond what "Files to Create / Modify" and the spec §3 Interface Skeletons list (AC33)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`

---

## Test Specification

See the blueprint. In the integration file the Harness transport double records every client in
`harness.clients`; `harness.clients[0].disconnect` is an `AsyncMock`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7034 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7035 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
