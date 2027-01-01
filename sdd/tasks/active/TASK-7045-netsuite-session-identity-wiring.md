# TASK-7045: NetSuite MCP activation takes `user_id` from the authenticated session

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7043, TASK-7044, TASK-7038
**Assigned-to**: unassigned
**Discovered-from**: `issue:66b5174d493d`

---

## Context

Ledger `issue:66b5174d493d`: the `netsuite` catalog entry declares `user_id` as a required
parameter the client sends (`packages/ai-parrot/src/parrot/mcp/registry.py:249-254`), and both
activation paths forward it to the factory:

- `MCPHelperHandler.post` builds `factory_kwargs` from the request body
  (`packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:228`);
- `AgentTalk._restore_user_mcp_servers` builds them from the saved preference
  (`packages/ai-parrot-server/src/parrot/handlers/agent.py:2138-2154`).

Verified on `dev` with the real handlers and a mocked factory: a POST with `"user_id": "evil"`
called the factory with `user_id="evil"`, and a restore of a preference saved with
`"user_id": "someone-else"` called it with that value. After TASK-7044 the factory scopes the Vault
token storage by that value, so it must be the authenticated user.

Decision (deny by default): the client can no longer send `user_id`. The catalog stops declaring
it — POST already answers 400 for a parameter the descriptor does not declare
(`mcp_helper.py:214-215`) and restore already drops undeclared saved params
(`session_mcp.declared_params`, `agent.py:2139`) — and both paths set it from the authenticated
identity with `bind_session_identity` (added by TASK-7044).

Implements spec §3 Module 16.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · reuses `bind_session_identity` (TASK-7044, `packages/ai-parrot/src/parrot/mcp/registry.py`), the undeclared-parameter refusal (verified: `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:214`) and `declared_params` (verified: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:284`) · est. 6 LOC

- `registry.py`: remove the `user_id` `MCPServerParam` from the `netsuite` descriptor.
- `mcp_helper.py`: pass `factory_kwargs` through `bind_session_identity(req.server, ..., user_id)`.
- `agent.py`: same in `_restore_user_mcp_servers`, after the saved params were filtered.
- Update the two existing tests that send `user_id`; add one POST test pair and one restore test.

**NOT in scope**:
- The factory itself and `bind_session_identity` (TASK-7044).
- What is persisted: `params` in `UserMCPServerConfig` are still `non_secret_params`, which no
  longer contain `user_id`.
- Rewriting preferences saved earlier with a `user_id`: the value is ignored at restore (a WARNING
  "unsupported parameters ['user_id'] ... ignored" is logged by the existing code) and replaced.
- Any other change to POST, DELETE or restore.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `netsuite` descriptor no longer declares `user_id` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | POST binds the session identity |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Restore binds the session identity |
| `tests/mcp/test_netsuite_mcp.py` | MODIFY | `test_netsuite_params` expects no `user_id` |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | `_NETSUITE` fixture dict without `user_id` |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | Two POST tests |
| `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` | MODIFY | One restore test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.mcp.registry import bind_session_identity  # created by TASK-7044 in packages/ai-parrot/src/parrot/mcp/registry.py — confirm it exists before starting
# mcp_helper.py already has (lines 43-49):
from parrot.mcp.registry import (
    ActivateMCPServerRequest,
    MCPParamType,
    MCPServerRegistry,
    UserMCPServerConfig,
    get_factory_map,
)
# agent.py already has (line 69):
from ..mcp.registry import get_factory_map as _get_factory_map
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/registry.py
def bind_session_identity(slug: str, params: Dict[str, Any], user_id: str) -> Dict[str, Any]:  # TASK-7044 —
    #   returns {**params, "user_id": user_id} for "netsuite", `params` itself otherwise
# netsuite descriptor, lines 226-256; its third param (lines 249-254) is:
#             MCPServerParam(
#                 name="user_id",
#                 type=MCPParamType.STRING,
#                 required=True,
#                 description="User identifier for token storage scoping",
#             ),

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py — MCPHelperHandler.post (line 162)
#         user_id = _get_user_id_from_handler(self)                                   (line 184) — authenticated identity, a str
#         if set(req.params) - {p.name for p in desc.params}:
#             return self.error(f"Unsupported parameter for MCP server '{req.server}'.", status=400)   (lines 214-215)
#         factory_kwargs = {**non_secret_params, **secret_params}                     (line 228)
#         config = UserMCPServerConfig(..., params=non_secret_params, ...)            (lines 356-363)

# packages/ai-parrot-server/src/parrot/handlers/agent.py — AgentTalk._restore_user_mcp_servers (line 2007)
#         user_id = str(user_id)                                                      (line 2061)
#                 saved_params = {**config.params, **secret_params}                   (line 2138)
#                 factory_kwargs = session_mcp.declared_params(config.server_name, saved_params)   (line 2139)
#                 if dropped := sorted(set(saved_params) - set(factory_kwargs)):      (line 2140) ... warning, `continue` only for tool restrictions
#                 if not session_mcp.valid_account_id(config.server_name, factory_kwargs):   (line 2151)
#                 candidate = factory_fn(**factory_kwargs)                            (line 2154)

# packages/ai-parrot/tests/unit/test_mcp_helper_handler.py
async def _post_with_mock_factory(server: str, params: dict, session_data: dict | None = None):  # added by TASK-7043 —
    #   returns (response, vault_mock, saved_config_dict, factory_mock); session user is "test-user-42"
class TestMCPHelperHandlerPost:  # line 178
class TestMCPActiveHandlerGet:   # follows it

# packages/ai-parrot/tests/unit/test_mcp_restore_hook.py
_restore_fn  # line 44 — AgentTalk._restore_user_mcp_servers as an unbound coroutine function
def _make_self() -> MagicMock:  # line 57
def _make_session(user_id: str | None = "user-42") -> MagicMock:  # line 97
def _make_tool_manager() -> AsyncMock:  # line 105
def _make_sample_config(server_name="perplexity", vault_name="mcp_perplexity_test-agent", params=None) -> UserMCPServerConfig:  # line 112
class TestRestoreUserMCPServers:  # line 134 (decorated with @pytest.mark.skipif(not _IMPORT_OK, ...))
    async def test_restore_merges_vault_secret(self) -> None:  # line 255 — the pattern the new test copies
class TestRestoreHookImportFallback:  # line 343

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
_NETSUITE = {"client_id": "secret-client", "user_id": "user"}  # line 1466 — used by test_post_refuses_internal_destinations (1487-1488)

# tests/mcp/test_netsuite_mcp.py
    def test_netsuite_params(self):  # line 291 — ends with `assert "user_id" in param_names` (line 300)
```

### Does NOT Exist
- ~~`session_mcp.bind_session_identity`~~ — the helper lives in `parrot.mcp.registry`
- ~~`MCPServerParam(server_side=True)` / `MCPServerDescriptor.session_params`~~ — no such fields; the param is simply removed
- ~~`self.user_id` on `MCPHelperHandler`~~ — use the local `user_id` variable of `post`
- ~~`request_session.user_id` in restore~~ — use the local `user_id` variable (already resolved and converted to `str` at line 2061)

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
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/mcp/test_netsuite_mcp.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_restore_hook.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/registry.py#MCPServerRegistry",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers",
    "sym:packages/ai-parrot/tests/unit/test_mcp_helper_handler.py#TestMCPHelperHandlerPost",
    "sym:packages/ai-parrot/tests/unit/test_mcp_restore_hook.py#TestRestoreUserMCPServers"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- In POST, bind only `factory_kwargs`. `non_secret_params` (what is persisted) must NOT gain a
  `user_id` key.
- In restore, bind AFTER the `dropped` computation (lines 2140-2150), so the existing warning still
  reports a stale saved `user_id`; insert the new line directly above the `valid_account_id` check.
- Every other slug must reach its factory with exactly the same keywords as before
  (`bind_session_identity` returns the same dict object for them).
- Earlier tasks edited `mcp_helper.py`, `agent.py`, `registry.py` and three of the test files:
  re-read them first; the anchors below are unique strings, line numbers are from `dev` at spec time.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:274-294` — `valid_account_id` and `declared_params`, applied at the same two sites

---

## Implementation Blueprint

### Steps (in order)
1. Remove the `user_id` param from the `netsuite` descriptor — *why*: the client must not choose it.
2. Bind the identity in POST and in restore — *why*: the factory requires `user_id` (or a credential provider); without this step every NetSuite activation fails.
3. Update the two existing tests, add the three new ones — *why*: they pin the refusal and the binding.
4. Run the Validation Commands and `ruff check` on the seven files — *why*: the merge gate runs both.

### `packages/ai-parrot/src/parrot/mcp/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'name="user_id",' packages/ai-parrot/src/parrot/mcp/registry.py) — registry.py:250
# DELETE the six-line block that contains it (registry.py:249-254):
#             MCPServerParam(
#                 name="user_id",
#                 type=MCPParamType.STRING,
#                 required=True,
#                 description="User identifier for token storage scoping",
#             ),
# The netsuite `params=[...]` list keeps `account_id` and `client_id`.
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '    get_factory_map,' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py) — mcp_helper.py:48
# BEFORE — insert above `    get_factory_map,` inside the `from parrot.mcp.registry import (` block:
    bind_session_identity,

# occurrences: 1 (verified: grep -c -F 'factory_kwargs = {**non_secret_params, **secret_params}' same file) — mcp_helper.py:228
# REPLACE that line with:
        # Identity parameters come from the authenticated session, never from the request body.
        factory_kwargs = bind_session_identity(req.server, {**non_secret_params, **secret_params}, user_id)
```

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'from ..mcp.registry import get_factory_map as _get_factory_map' packages/ai-parrot-server/src/parrot/handlers/agent.py) — agent.py:69
# BEFORE — insert above that line:
from ..mcp.registry import bind_session_identity as _bind_session_identity

# occurrences: 1 (verified: grep -c -F 'if not session_mcp.valid_account_id(config.server_name, factory_kwargs):' same file) — agent.py:2151
# BEFORE — insert above that line (same indentation, 16 spaces):
                # A saved or client-chosen identity is never used: bind the authenticated one.
                factory_kwargs = _bind_session_identity(config.server_name, factory_kwargs, user_id)
```
**Why**: the alias with a leading underscore follows the two neighbouring imports
(`_get_factory_map`, `_MCPPersistenceService`), which tests patch by those names.

### `tests/mcp/test_netsuite_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'assert "user_id" in param_names' tests/mcp/test_netsuite_mcp.py) — line 300
# REPLACE it with:
        assert "user_id" not in param_names
# and change the docstring of that test (line 292) to:
        """Registry entry declares account_id and client_id; user_id comes from the session."""
```
The two `validate_params` tests below it (lines 312-330) pass `"user_id": "uid"` as an extra key;
`validate_params` ignores unknown keys, so they stay unchanged.

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '_NETSUITE = {"client_id": "secret-client", "user_id": "user"}' the file) — line 1466
# REPLACE it with:
_NETSUITE = {"client_id": "secret-client"}
```
**Why**: with `user_id` undeclared, a body carrying it is refused with 400 before the destination
check; the two `netsuite` cases of `test_post_refuses_internal_destinations` must keep reaching the
403 they assert. Leave the `netsuite` row of `test_restore_checks_saved_destinations` (around line
1553) as it is: a saved `user_id` is legal input there and is ignored.

### `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^class TestMCPActiveHandlerGet:' the file)
# BEFORE — insert above the comment banner that precedes `class TestMCPActiveHandlerGet:`, as the last
# methods of class TestMCPHelperHandlerPost (after the tests TASK-7043 added):

    @pytest.mark.asyncio
    async def test_post_netsuite_binds_session_user(self) -> None:
        """The factory receives the authenticated user; nothing of it is persisted."""
        response, _, saved, factory = await _post_with_mock_factory(
            "netsuite", {"account_id": "4984231", "client_id": "cid"}
        )
        assert response.status == 200
        assert factory.call_args.kwargs["user_id"] == "test-user-42"
        assert "user_id" not in saved["params"]

    @pytest.mark.asyncio
    async def test_post_netsuite_refuses_client_user_id(self) -> None:
        """A user_id in the request body is an unsupported parameter."""
        response, vault, saved, factory = await _post_with_mock_factory(
            "netsuite", {"account_id": "4984231", "client_id": "cid", "user_id": "someone-else"}
        )
        assert response.status == 400
        # FILL IN: assert no side effect happened — factory.assert_not_called(),
        #   vault.assert_not_awaited() and `saved == {}` — bounded by AC22
```

### `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^class TestRestoreHookImportFallback:' the file) — line 343
# BEFORE — insert above the comment banner "# Fallback tests when import is not available" that precedes
# that class, as the last method of class TestRestoreUserMCPServers (4-space method indentation):

    @pytest.mark.asyncio
    async def test_restore_netsuite_binds_session_user(self) -> None:
        """A saved user_id is ignored: the factory gets the authenticated user."""
        self_ = _make_self()
        tool_manager = _make_tool_manager()
        session = _make_session()  # user_id "user-42"
        config = _make_sample_config(
            server_name="netsuite",
            vault_name="mcp_netsuite_test-agent",
            params={"account_id": "4984231", "user_id": "someone-else"},
        )
        factory = MagicMock(return_value=SimpleNamespace(name="netsuite"))

        with (
            patch("parrot.handlers.agent._MCPPersistenceService") as mock_svc,
            patch("navigator_session.vault.config.load_master_keys", return_value={1: b"k" * 32}),
            patch(
                "parrot.handlers.agent.retrieve_vault_credential",
                new=AsyncMock(return_value={"client_id": "cid"}),
            ),
            patch("parrot.handlers.agent._get_factory_map", return_value={"netsuite": factory}),
        ):
            mock_svc.return_value.load_user_mcp_configs = AsyncMock(return_value=[config])
            await _restore_fn(self_, tool_manager=tool_manager, request_session=session, agent_name="a")

        factory.assert_called_once_with(account_id="4984231", client_id="cid", user_id="user-42")
        tool_manager.add_mcp_server.assert_called_once_with(factory.return_value)
```
**Why**: this set-up was run against `dev` while the task was written; today the factory is called
with `user_id="someone-else"`, which is the bug.

### FILL IN checklist
- [ ] `test_mcp_helper_handler.py::test_post_netsuite_refuses_client_user_id` — the three no-side-effect assertions; bounded by AC22

---

## Acceptance Criteria

Covers: AC22

- [ ] The `netsuite` catalog entry declares `account_id` and `client_id` only
- [ ] POST with a `user_id` in the body answers 400 and has no side effect
- [ ] POST and restore call the factory with the authenticated user's id, whatever the body or the saved preference holds
- [ ] `user_id` is not written to the persisted `params`
- [ ] Every other server's factory keywords are unchanged (existing tests of the four unit/integration files pass)
- [ ] `ruff check` is clean on the seven files

---

## Validation Commands

- `pytest tests/mcp/test_netsuite_mcp.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_registry.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`

---

## Test Specification

The blueprint blocks are the test specification: two new POST tests, one new restore test, two
edited existing tests. All five files of the Validation Commands must pass.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7043 and TASK-7044 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm `bind_session_identity` and `_post_with_mock_factory`
   exist (they come from TASK-7044 and TASK-7043) and every other signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7045 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
