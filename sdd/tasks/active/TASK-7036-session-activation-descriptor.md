# TASK-7036: Servers activated by POST survive a session rebuilt from serialized data

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7035
**Assigned-to**: unassigned
**Discovered-from**: `issue:13bbb4f4df38`

---

## Context

Ledger `issue:13bbb4f4df38` (major bug): `POST /{agent}/mcp-servers` keeps the activated server only
in a live `ToolManager` stored in the Navigator session under `{ref}_tool_manager`. `SessionData`
keeps non-serializable objects in memory only, and `RedisStorage.load_session` rebuilds the session
from its persisted data, so on a deployment with Redis session storage the next request has no
server: chat turns run without its tools, `GET .../mcp-servers/active` lists nothing and DELETE
finds nothing. Only agents with `enable_mcp_restore = True` recover, because they reconnect every
saved preference on each request.

The fix follows what AgentTalk PATCH already does for its descriptors: POST also writes a small
**data-only activation descriptor** into the session, and a request whose session carries one
reconnects exactly those servers from the saved preference for the duration of the request, whether
or not the agent opted into restoring all preferences. A server that is still live in the session's
manager is not connected twice (the existing `reserved` set covers it). Implements spec §3 Module 7.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R7 · reuses `AgentTalk._restore_user_mcp_servers` (verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:2007`) and the session-document pattern of `write_servers` (verified: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:121`). Nothing records a POST activation as data: Does NOT Exist `session_mcp.read_activations` (query: `grep -rn "_mcp_activations\|read_activations" packages/`) · est. 70 LOC

- `session_mcp.py`: `activations_key`, `read_activations`, `record_activation`, `drop_activation`.
- `mcp_helper.py`: `_activation_scope`; POST records, DELETE drops, `MCPActiveHandler.get` lists.
- `agent.py`: `_restore_user_mcp_servers(only_names=...)`; `_request_mcp_tools` and the chat turn
  run the restore when the session carries activations.
- One integration test.

**NOT in scope**: making `enable_mcp_restore` the default; restoring preferences the current
session did not activate; persisting the live `ToolManager`; `GET .../mcp_servers` of AgentTalk
(it lists PATCH descriptors only); an ordinary PATCH without `mcp_servers` on an agent that did
not opt into restore (its tool summary does not include session activations).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Four activation-descriptor functions |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Record on POST, drop on DELETE, list on GET active |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Restore the session's activations per request |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | One new test |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | POST / GET active / DELETE unit tests patch `_activation_scope` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py (already imported)
import contextlib  # verified: mcp_helper.py:22
from navigator_session import get_session  # verified: mcp_helper.py:30
from parrot.handlers import session_mcp  # verified: mcp_helper.py:35
from parrot.tools.spec import agent_tooling_ref  # verified: mcp_helper.py:51
# packages/ai-parrot-server/src/parrot/handlers/agent.py uses `session_mcp.` and `agent_tooling_ref(` already (lines 1713, 1821)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
def write_servers(session: Any, key: str, updates: list[SessionServer] | None) -> None:  # line 121
    # reassigns the complete value (`session[key] = ...`) so Navigator's change tracking sees it
def inherited_names(manager: ToolManager | None) -> set[str]:  # line 453 — last function of the module

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py
async def _get_tool_manager(request: web.Request, agent_id: str) -> ToolManager:  # line 82; lines 92-103:
    #     request_session = None
    #     with contextlib.suppress(AttributeError):
    #         request_session = request.session or await get_session(request)
    #     ref = agent_id
    #     manager = request.app.get("bot_manager")
    #     if manager is not None:
    #         try:
    #             ref = agent_tooling_ref(await manager.get_bot(agent_id))
    #         except Exception:   # unknown agent: legacy name-based key
    #             ref = agent_id
    #     session_key = f"{ref}_tool_manager"
async def _is_mcp_server_permitted(request: web.Request, name: str) -> bool:  # line 122
class MCPHelperHandler.post  # line 162 — saves the preference at lines 364-372:
    #         try:
    #             await persistence.save_user_mcp_config(config)
    #         except Exception as exc:
    #             # Persistence failure is non-fatal — server is already active
    #             logger.warning(...)
class MCPActiveHandler.get  # line 403 — lines 412-425 build `servers` (live servers activated by the current tenant);
    #   `tenant` is resolved only inside `if servers:` today
class MCPServerItemHandler.delete  # line 447 — after TASK-7035 it has `tenant`, `slug` and `record` as locals

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _request_mcp_tools(self, stack, agent, request_session, base, configs, tenant, descriptors) -> ToolManager:  # line 1795
        # lines 1816-1831:
        #     if getattr(agent, "enable_mcp_restore", False):
        #         # A denied descriptor must still shadow a saved preference of the same name.
        #         reserved = session_mcp.inherited_names(getattr(agent, "tool_manager", None))
        #         reserved.update(entry.name for entry in descriptors)
        #         # A live session-owned server is not reconnected, even when it contributes no tools.
        #         ref = agent_tooling_ref(agent)
        #         owner = request_session.get(f"{ref}_tool_manager") if request_session is not None else None
        #         if isinstance(owner, ToolManager):
        #             reserved.update(owner.list_mcp_servers())
        #         scope = {"tenant": tenant, "reserved_names": reserved}
        #         await self._restore_user_mcp_servers(
        #             tool_manager=manager,
        #             request_session=request_session,
        #             agent_name=agent.name,
        #             **(scope if reserved or tenant is not None else {}),
        #         )
    async def _restore_user_mcp_servers(self, tool_manager, request_session, agent_name, *, tenant=None, reserved_names=None) -> None:  # line 2007
        # after TASK-7034 the filter near line 2091 reads:
        #     saved_configs = [
        #         config for config in saved_configs if config.server_name in allowed_names and config.tenant == tenant
        #     ]
    # chat turn, inside post() (lines 3108-3115):
    #         if mcp_owner and not is_user_bot and request_session:
    #             key = session_mcp.session_mcp_key(request_session, agent, mcp_owner, tenant)
    #             descriptors = session_mcp.read_servers(request_session, key)
    #             if descriptors or getattr(agent, "enable_mcp_restore", False):
    #                 configs = await self._authorized_mcp_servers(agent, descriptors, tenant, mcp_owner)
    #                 user_tool_manager = await self._request_mcp_tools(
    #                     turn_scope, agent, request_session, user_tool_manager, configs, tenant, descriptors
    #                 )

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
async def _turn(harness, session) -> list[str]:  # line 928 — one chat turn; returns the tool names it ran with
async def _active(harness, session) -> list[str]:  # line 1322 — GET .../mcp-servers/active
def _http_factory(monkeypatch) -> None:  # line 1106
def _external_stores(monkeypatch) -> tuple[AsyncMock, AsyncMock]:  # line 1115 — (vault, save)
async def _post_server(harness, session, user=None) -> web.Response:  # line 1124
# line 597 shows how the file models a session reloaded from storage:
#     cold = SessionData(data=json.loads(json.dumps(session.session_data())))
```

### Does NOT Exist
- ~~`session_mcp.read_activations` / `record_activation` / `drop_activation` / `activations_key`~~ — created by this task
- ~~`SessionData.persist()` / `request_session.save()`~~ — assign the key; Navigator's middleware saves a changed session
- ~~`AgentTalk._restore_user_mcp_servers(only_names=...)`~~ — the keyword is added by this task
- ~~`ToolManager.to_dict()` / a serializable ToolManager~~ — the manager is never persisted
- ~~`agent.enable_mcp_restore` as a per-session flag~~ — it is a class-level opt-in of the agent and is not changed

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
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPActiveHandler.get",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPServerItemHandler.delete",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._request_mcp_tools",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The descriptor holds data only: `[{"server": <slug>, "name": <live client name>, "tenant": <tenant or None>}, ...]`.
  No URL, no parameter, no secret.
- Always reassign the whole list (`session[key] = [...]`); never mutate it in place.
- `read_activations` returns `{}` for a missing session, a missing key or a value that is not a
  list of such dicts (treat a malformed value as a unit, like `read_servers` does).
- The descriptor grants nothing by itself: the restore still applies PBAC, the tenant filter of
  TASK-7034, the tenant policy and the destination check to each saved preference.
- Record the activation only after the preference was saved: without a saved preference there is
  nothing to reconnect from.
- `enable_mcp_restore = True` keeps its meaning (all saved preferences of the tenant).

---

## Implementation Blueprint

### Steps (in order)
1. Add the four functions to `session_mcp.py` — *why*: three handlers read or write the same document.
2. `mcp_helper.py`: add `_activation_scope`, then record / drop / list — *why*: POST is the only writer, DELETE the only remover.
3. `agent.py`: add `only_names`, then widen the two conditions — *why*: this is where a request reconnects.
4. Add the test; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` (MODIFY)
```python
# Append at the end of the module, after `inherited_names` (verified: session_mcp.py:453-459).
def activations_key(ref: str) -> str:
    """Session key of the data-only list of servers activated through ``POST /{agent}/mcp-servers``."""
    return f"{ref}_mcp_activations"


def read_activations(session: Any, ref: str, tenant: str | None) -> dict[str, str]:
    """Map registry slug to live client name for the servers *tenant* activated in this session.

    Returns an empty mapping for a missing session or key and for a malformed value.
    """
    # FILL IN: read session[activations_key(ref)] defensively (session may be None or lack the key);
    #   accept only a list of dicts whose "server" and "name" are str and whose "tenant" is str or None;
    #   return {entry["server"]: entry["name"] for the entries with entry["tenant"] == tenant} — bounded by AC9


def record_activation(session: Any, ref: str, slug: str, name: str, tenant: str | None) -> None:
    """Remember that *tenant* activated *slug* (live client *name*) in this session."""
    # FILL IN: keep the valid entries of other (slug, tenant) pairs, append
    #   {"server": slug, "name": name, "tenant": tenant}, and reassign session[activations_key(ref)] — bounded by AC9


def drop_activation(session: Any, ref: str, slug: str, tenant: str | None) -> None:
    """Forget *tenant*'s activation of *slug*; does nothing when there is none."""
    # FILL IN: reassign the list without the (slug, tenant) entry; do nothing for a None session — bounded by AC9
```

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def _is_mcp_server_permitted(request: web.Request, name: str) -> bool:' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py)
# BEFORE — insert above `async def _is_mcp_server_permitted(request: web.Request, name: str) -> bool:` (verified: mcp_helper.py:122)
async def _activation_scope(request: web.Request, agent_id: str) -> tuple[Any, str]:
    """Return the request's session (or ``None``) and the agent's tooling reference.

    The reference is resolved exactly as :func:`_get_tool_manager` does, so both use the same key prefix.
    """
    # FILL IN: the same lines as _get_tool_manager (mcp_helper.py:92-102), returning (request_session, ref) — bounded by AC9

# In MCPHelperHandler.post, inside the `try:` that saves the preference, directly below
# `            await persistence.save_user_mcp_config(config)` (occurrences: 1, verified: mcp_helper.py:365):
            request_session, ref = await _activation_scope(self.request, agent_id)
            if request_session is not None:
                session_mcp.record_activation(request_session, ref, req.server, mcp_config.name, tenant)

# In MCPActiveHandler.get: resolve `tenant` unconditionally (move the try/except of lines 415-421 out of
# `if servers:`), filter the live servers as today, then add the session's activations:
        request_session, ref = await _activation_scope(self.request, agent_id)
        for name in session_mcp.read_activations(request_session, ref, tenant).values():
            if name not in servers:
                servers.append(name)

# In MCPServerItemHandler.delete, after the live clients were removed (TASK-7035's loop):
        request_session, ref = await _activation_scope(self.request, agent_id)
        session_mcp.drop_activation(request_session, ref, slug, tenant)
```
**Why**: the listing shows the live client name in both storage modes, so a memory-backed session
(live manager present) and a rebuilt one answer the same.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'reserved_names: set\[str\] | None = None,' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# 1. _restore_user_mcp_servers: AFTER `        reserved_names: set[str] | None = None,` (verified: agent.py:2014) add
        only_names: set[str] | None = None,
#    document it in Args ("only_names: When given, restore only the saved preferences with these registry slugs.")
#    and, directly below the tenant filter TASK-7034 wrote near line 2091, add:
        if only_names is not None:
            saved_configs = [config for config in saved_configs if config.server_name in only_names]

# occurrences: 1 (verified: grep -c 'if getattr(agent, "enable_mcp_restore", False):' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# 2. _request_mcp_tools: REPLACE `        if getattr(agent, "enable_mcp_restore", False):` (verified: agent.py:1816) with
        restore_all = getattr(agent, "enable_mcp_restore", False)
        activated = session_mcp.read_activations(request_session, agent_tooling_ref(agent), tenant)
        if restore_all or activated:
#    and pass the restriction in the existing call (verified: agent.py:1826-1831) by adding one argument:
                only_names=None if restore_all else set(activated),

# occurrences: 1 (verified: grep -c 'if descriptors or getattr(agent, "enable_mcp_restore", False):' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# 3. chat turn: REPLACE `                if descriptors or getattr(agent, "enable_mcp_restore", False):` (verified: agent.py:3111) with
                activated = session_mcp.read_activations(request_session, agent_tooling_ref(agent), tenant)
                if descriptors or activated or getattr(agent, "enable_mcp_restore", False):
```
**Why**: the restore already owns PBAC, tenant, policy, destination and "already live" checks; the
descriptor only decides that it runs and for which slugs.

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# Append at the end of the file.
async def test_post_activation_survives_a_rebuilt_session(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session reloaded from its serialized data still serves, lists and removes the activated server.

    Regression for issue:13bbb4f4df38.
    """
    _http_factory(monkeypatch)
    _, save = _external_stores(monkeypatch)
    assert (await _post_server(harness, session)).status == 200
    record = save.await_args.args[0]
    monkeypatch.setattr(handlers._MCPPersistenceService, "load_user_mcp_configs", AsyncMock(return_value=[record]))
    monkeypatch.setattr("parrot.security.vault_utils.get_vault_keyring", lambda: object())
    monkeypatch.setattr(handlers, "retrieve_vault_credential", AsyncMock(return_value={"api_key": "sk-PRIVATE"}))
    monkeypatch.setattr(handlers, "_get_factory_map", mcp_helper.get_factory_map)
    cold = SessionData(data=json.loads(json.dumps(session.session_data())))
    assert "stable_tool_manager" not in cold and not getattr(harness.bot, "enable_mcp_restore", False)
    assert "mcp_perplexity_ping" in await _turn(harness, cold)
    assert await _active(harness, cold) == ["perplexity"]
    stranger = SessionData(data={SESSION_ID: uuid4().hex, SESSION_KEY: uuid4().hex, "user_id": "user"})
    assert "mcp_perplexity_ping" not in await _turn(harness, stranger)
    # FILL IN: DELETE through the real handler on `cold` (persistence double with load_user_mcp_configs
    #   returning [record] and remove_user_mcp_config, patched delete_vault_credential, as in TASK-7035's
    #   tests), then assert await _active(harness, cold) == [] and the next _turn on `cold` has no
    #   "mcp_perplexity_ping" — bounded by AC9
```
**Why**: rebuilding `SessionData` from `session_data()` is what `RedisStorage.load_session` does; it
needs no Redis server.

### `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` (MODIFY)
```python
# occurrences: 9 (verified: grep -c 'patch("parrot.handlers.mcp_helper._get_tool_manager", new_callable=AsyncMock)' packages/ai-parrot/tests/unit/test_mcp_helper_handler.py)
# FILL IN: these tests drive the handlers with a MagicMock request, on which the real _activation_scope
#   cannot read a Navigator session. In every `with (...)` block that patches
#   "parrot.handlers.mcp_helper._get_tool_manager" AND reaches the new code (successful POST, GET active,
#   DELETE), add
#       patch("parrot.handlers.mcp_helper._activation_scope", new_callable=AsyncMock, return_value=({}, "a1")),
#   Touch only the tests that fail without it; keep their assertions — bounded by AC9
```
**Why**: the unit file never had a real session; the integration test covers the descriptor itself.

### FILL IN checklist
- [ ] `session_mcp.py` — the three function bodies; bounded by AC9
- [ ] `test_mcp_helper_handler.py` — the `_activation_scope` patch where a test needs it; bounded by AC9
- [ ] `mcp_helper.py::_activation_scope`; bounded by AC9
- [ ] the DELETE half of the new test; bounded by AC9

---

## Acceptance Criteria

Covers: AC9, AC33

- [ ] A session rebuilt from `session_data()` serves the activated server on the next turn without `enable_mcp_restore`
- [ ] `GET .../mcp-servers/active` lists it and DELETE removes it from the descriptor
- [ ] A session that did not activate the server does not get it
- [ ] The whole integration file and both unit files still pass
- [ ] `ruff check` is clean on the four files
- [ ] No public symbol, file or dependency is added beyond what "Files to Create / Modify" and the spec §3 Interface Skeletons list (AC33)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`

---

## Test Specification

See the blueprint. If `json.dumps(session.session_data())` raises because a live object is part of
the data, build `cold` from the JSON-serializable items only; the point of the test is a session
without `stable_tool_manager` that still carries the activation descriptor.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7035 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7036 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
