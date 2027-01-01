# TASK-7043: WebSocket MCP `auth_config` and `headers` are secrets stored in Vault

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7042
**Assigned-to**: unassigned
**Discovered-from**: `issue:18e38d6d4e9b`

---

## Context

Ledger `issue:18e38d6d4e9b` has two halves:

1. **Already fixed** — restore forwarded persisted params to the factory unfiltered. `dev` now
   filters them with `session_mcp.declared_params`
   (`packages/ai-parrot-server/src/parrot/handlers/agent.py:2139`, commit `956b27b572`).
2. **Still present** — the `websocket` catalog entry declares `auth_config` and `headers` as
   `MCPParamType.STRING` (`packages/ai-parrot/src/parrot/mcp/registry.py:363-382`).
   `MCPHelperHandler.post` sends only `SECRET` params to Vault (`mcp_helper.py:217-225`), so a
   bearer token in `auth_config` is written in plaintext to the persisted preference. Verified on
   `dev`: a POST with `auth_config={"token": ...}` saved the token in `UserMCPServerConfig.params`
   and made no Vault call.

Marking both params `SECRET` routes them to Vault. Both are optional with default `None`, and
`validate_params` fills absent optional params with their default, so without a second change
every WebSocket activation — even one with no credentials — would write `{auth_config: None,
headers: None}` to Vault and start depending on Vault being available. POST therefore stops
sending `None`-valued secrets to Vault.

Implements spec §3 Module 14.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · single changes at existing sites (`registry.py:365`, `registry.py:375`, `mcp_helper.py:315-318`) · est. 5 LOC

- `registry.py`: type `auth_config` and `headers` of the `websocket` descriptor as `MCPParamType.SECRET`.
- `mcp_helper.py` (`MCPHelperHandler.post`): store in Vault only the secret params whose value is
  not `None`; create no Vault credential (and no `vault_credential_name`) when none remains. The
  factory still receives every param, `None` included, exactly as today.
- Tests in `test_mcp_registry.py` and `test_mcp_helper_handler.py`.

**NOT in scope**:
- Restore-side filtering (already done, see Context).
- Migrating preferences already saved with a plaintext `auth_config`: they keep working
  (`saved_params = {**config.params, **secret_params}`) and are rewritten on the next activation.
- `auth_type`, `url`, `name` stay `STRING`.
- The `netsuite` descriptor (TASK-7045).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `auth_config`, `headers` → `SECRET` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Vault write skips `None`-valued secrets |
| `packages/ai-parrot/tests/unit/test_mcp_registry.py` | MODIFY | One descriptor test |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | Helper `_post_with_mock_factory` + two POST tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.mcp.registry import MCPParamType, MCPServerRegistry, get_factory_map  # verified: registry.py:30, :393, :481
from parrot.handlers.mcp_helper import MCPHelperHandler  # verified: mcp_helper.py:143
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/registry.py
class MCPParamType(str, Enum):  # line 30 — STRING, INTEGER, BOOLEAN, SECRET
# websocket descriptor, lines 331-384:
#             MCPServerParam(
#                 name="auth_config",
#                 type=MCPParamType.STRING,      # line 365
#                 required=False,
#                 default=None,
#                 ...
#             MCPServerParam(
#                 name="headers",
#                 type=MCPParamType.STRING,      # line 375
#                 required=False,
#                 default=None,
class MCPServerRegistry:
    def get_server(self, name: str) -> Optional[MCPServerDescriptor]:  # line 415
    def validate_params(self, name: str, params: Dict[str, Any]) -> Dict[str, Any]:  # line 429 — absent optional params get their default (None)

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py — MCPHelperHandler.post (line 162)
#         secret_param_names: set[str] = {p.name for p in desc.params if p.type == MCPParamType.SECRET}   (lines 217-219)
#         secret_params: Dict[str, Any] = {k: v for k, v in validated_params.items() if k in secret_param_names}   (220-222)
#         non_secret_params: Dict[str, Any] = {...}                                                        (223-225)
#         factory_kwargs = {**non_secret_params, **secret_params}                                          (228)
#         ...
#         # Store secrets in Vault (only if there are any)                                                 (313)
#         vault_name: str | None = None                                                                    (314)
#         if secret_params:                                                                                (315)
#             vault_name = f"mcp_{req.server}_{agent_id}"                                                  (316)
#             try:                                                                                         (317)
#                 await store_vault_credential(user_id, vault_name, secret_params)                         (318)
#         ...
#         config = UserMCPServerConfig(..., params=non_secret_params, vault_credential_name=vault_name, active=True)   (356-363)

# packages/ai-parrot/tests/unit/test_mcp_helper_handler.py
def _make_mock_request(method="GET", match_info=None, body=None, session=None) -> MagicMock:  # line 24
def _make_handler(handler_cls, request, session_data=None) -> MagicMock:  # line 60 — session user_id is "test-user-42"
class TestMCPHelperHandlerPost:  # line 178
class TestMCPActiveHandlerGet:  # line 373

# packages/ai-parrot/tests/unit/test_mcp_registry.py
@pytest.fixture
def registry() -> MCPServerRegistry:  # line 17
class TestMCPServerRegistry:
    def test_websocket_required_params(self, registry: MCPServerRegistry) -> None:  # line 164
```

`MCPHelperHandler.post` calls `session_mcp.admit_destination` for the `websocket` slug, which
resolves the URL's host over DNS. Unit tests must patch it:
`patch("parrot.handlers.mcp_helper.session_mcp.admit_destination", new_callable=AsyncMock, return_value=True)`.

### Does NOT Exist
- ~~`MCPParamType.JSON` / `MCPParamType.DICT`~~ — only STRING, INTEGER, BOOLEAN, SECRET
- ~~`MCPServerParam.secret: bool`~~ — secrecy is `type == MCPParamType.SECRET`
- ~~`MCPHelperHandler._split_params()`~~ — the split is inline in `post`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/registry.py#MCPServerRegistry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot/tests/unit/test_mcp_registry.py#TestMCPServerRegistry",
    "sym:packages/ai-parrot/tests/unit/test_mcp_helper_handler.py#TestMCPHelperHandlerPost"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Do not change `secret_params` or `factory_kwargs`: the factory must keep receiving
  `auth_config=None` / `headers=None` when they are absent (an existing integration test asserts
  the exact factory call). Introduce a separate `vault_params` for the Vault write only.
- This also stops the Vault write for an optional secret that was not supplied on other servers
  (`fireflies`, `alphavantage` `api_key`), which is the intended, narrower behaviour.
- TASK-7042 edited the same two files before this task: re-read them, line numbers may have moved by
  a few lines; the anchors below are unique.

### References in Codebase
- `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py:226-264` — `test_post_separates_secret_params`, the pattern the new tests follow

---

## Implementation Blueprint

### Steps (in order)
1. Change the two descriptor types in `registry.py` — *why*: this is what routes the values to Vault.
2. Introduce `vault_params` in `mcp_helper.py` — *why*: keeps credential-less activations independent of Vault.
3. Add the registry test, the test helper and the two POST tests — *why*: pins both behaviours.
4. Run the Validation Commands and `ruff check` on the four files — *why*: the merge gate runs both.

### `packages/ai-parrot/src/parrot/mcp/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'name="auth_config",' packages/ai-parrot/src/parrot/mcp/registry.py) — registry.py:364
# The line directly below it (registry.py:365) `                type=MCPParamType.STRING,` becomes:
                type=MCPParamType.SECRET,

# occurrences: 1 (verified: grep -c -F 'name="headers",' packages/ai-parrot/src/parrot/mcp/registry.py) — registry.py:374
# The line directly below it (registry.py:375) `                type=MCPParamType.STRING,` becomes:
                type=MCPParamType.SECRET,
```
**Why**: `type=MCPParamType.STRING,` alone occurs many times in the file; always locate it through
the unique `name=` line above it.

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '        if secret_params:' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py) — mcp_helper.py:315
# REPLACE the line `        if secret_params:` with:
        # An optional secret that was not supplied arrives as None: it is not a credential to store.
        vault_params = {k: v for k, v in secret_params.items() if v is not None}
        if vault_params:

# occurrences: 1 (verified: grep -c -F 'await store_vault_credential(user_id, vault_name, secret_params)' same file) — mcp_helper.py:318
# REPLACE it with:
                await store_vault_credential(user_id, vault_name, vault_params)
```
After TASK-7034 the line between the two anchors reads
`vault_name = session_mcp.credential_name(req.server, agent_id, tenant)`; leave it as it is. For a
tenantless request that name is still `mcp_{server}_{agent_id}`, which is what the tests below expect.

**Why**: `vault_name` stays `None` when nothing is stored, so the persisted
`vault_credential_name` is `None` and restore does not look for a credential that was never written.

### `packages/ai-parrot/tests/unit/test_mcp_registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'def test_websocket_required_params(self, registry: MCPServerRegistry) -> None:' the file) — line 164
# AFTER — insert below the body of `test_websocket_required_params` (it ends at line 170), inside TestMCPServerRegistry:

    def test_websocket_credentials_are_secret(self, registry: MCPServerRegistry) -> None:
        """WebSocket auth_config and headers are secrets, so activation stores them in Vault."""
        desc = registry.get_server("websocket")
        assert desc is not None
        types = {p.name: p.type for p in desc.params}
        assert types["auth_config"] == MCPParamType.SECRET
        assert types["headers"] == MCPParamType.SECRET
        # FILL IN: assert "name", "url" and "auth_type" are still MCPParamType.STRING — bounded by AC20
```

### `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` (MODIFY)
```python
# 1) Module-level helper. occurrences: 1 (verified: grep -c '^# Tests: setup_mcp_helper_routes' the file) — line 84
# BEFORE — insert above the comment banner that introduces "Tests: setup_mcp_helper_routes" (lines 83-85):

async def _post_with_mock_factory(server: str, params: dict, session_data: dict | None = None):
    """POST an activation with a mocked factory, Vault, persistence and ToolManager.

    Returns ``(response, vault_mock, saved_config_dict, factory_mock)``.
    """
    req = _make_mock_request(method="POST", match_info={"agent_id": "a1"}, body={"server": server, "params": params})
    handler = _make_handler(MCPHelperHandler, req, session_data)
    saved: dict = {}

    async def mock_save(config):
        saved.update(config.model_dump())

    mock_config = MagicMock()
    mock_config.name = "activated"
    factory = MagicMock(return_value=mock_config)
    patched_map = dict(get_factory_map())
    patched_map[server] = factory
    with (
        patch("parrot.handlers.mcp_helper.store_vault_credential", new_callable=AsyncMock) as vault,
        patch("parrot.handlers.mcp_helper._get_tool_manager", new_callable=AsyncMock) as mock_tm,
        patch("parrot.handlers.mcp_helper._activation_scope", new_callable=AsyncMock, return_value=({}, "a1")),
        patch("parrot.handlers.mcp_helper.MCPPersistenceService") as mock_ps,
        patch("parrot.handlers.mcp_helper.get_factory_map", return_value=patched_map),
        patch("parrot.handlers.mcp_helper.session_mcp.admit_destination", new_callable=AsyncMock, return_value=True),
    ):
        tool_manager = AsyncMock()
        tool_manager.list_mcp_servers = MagicMock(return_value=[])
        tool_manager.add_mcp_server = AsyncMock(return_value=["tool1"])
        mock_tm.return_value = tool_manager
        mock_ps.return_value.save_user_mcp_config = AsyncMock(side_effect=mock_save)
        response = await MCPHelperHandler.post(handler)
    return response, vault, saved, factory

# 2) Tests. occurrences: 1 (verified: grep -c '^class TestMCPActiveHandlerGet:' the file) — line 373
# BEFORE — insert above the comment banner that precedes `class TestMCPActiveHandlerGet:`, as the last
# methods of class TestMCPHelperHandlerPost (4-space method indentation):

    @pytest.mark.asyncio
    async def test_post_websocket_credentials_go_to_vault(self) -> None:
        """auth_config and headers are stored in Vault and never in the persisted params."""
        params = {
            "name": "ws1",
            "url": "wss://public.example/mcp",
            "auth_type": "bearer",
            "auth_config": {"token": "tok-SIMULATED"},
        }
        response, vault, saved, factory = await _post_with_mock_factory("websocket", params)
        assert response.status == 200
        vault.assert_awaited_once_with("test-user-42", "mcp_websocket_a1", {"auth_config": {"token": "tok-SIMULATED"}})
        assert "auth_config" not in saved["params"] and "headers" not in saved["params"]
        assert saved["vault_credential_name"] == "mcp_websocket_a1"
        # FILL IN: assert the factory still received auth_config={"token": "tok-SIMULATED"} and
        #   headers=None (factory.call_args.kwargs) — bounded by AC20

    @pytest.mark.asyncio
    async def test_post_websocket_without_credentials_skips_vault(self) -> None:
        """No credential supplied: no Vault write and no credential name is persisted."""
        response, vault, saved, _ = await _post_with_mock_factory(
            "websocket", {"name": "ws1", "url": "wss://public.example/mcp"}
        )
        assert response.status == 200
        vault.assert_not_awaited()
        assert saved["vault_credential_name"] is None
```
**Why**: the helper's set-up was run against `dev` while this task was written (status 200 for the
websocket slug). Today the first test fails because the token is in `saved["params"]` and Vault is
never called, which is the bug. TASK-7045 reuses `_post_with_mock_factory`.

### FILL IN checklist
- [ ] `test_mcp_registry.py::test_websocket_credentials_are_secret` — the three STRING assertions; bounded by AC20
- [ ] `test_mcp_helper_handler.py::test_post_websocket_credentials_go_to_vault` — the factory-argument assertion; bounded by AC20

---

## Acceptance Criteria

Covers: AC20

- [ ] The `websocket` descriptor types `auth_config` and `headers` as `SECRET`
- [ ] A POST with `auth_config` stores it in Vault and persists neither it nor `headers` in `params`
- [ ] A POST without credentials makes no Vault call and persists `vault_credential_name=None`
- [ ] `ruff check` is clean on the four files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_mcp_registry.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`

---

## Test Specification

The blueprint blocks are the test specification. The integration file is run because it activates
`websocket`, `quic` and `perplexity` through the real POST handler and asserts exact Vault calls;
it must stay green without edits.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7042 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7043 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
