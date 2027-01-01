# TASK-7037: MCP restore reports the servers it skipped, and a cancelled connect stops waiting

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7036
**Assigned-to**: unassigned
**Discovered-from**: `issue:4481d566aac4`

---

## Context

Ledger `issue:4481d566aac4` (minor bug) has two parts that are still present on dev:

1. `AgentTalk._restore_user_mcp_servers` swallows every per-server failure (missing credential,
   refused destination, failed connection) and the PATCH that triggered it answers 200 with no
   sign that a saved server is missing. The caller cannot tell "no saved servers" from "two saved
   servers, none connected".
2. `session_mcp.connect_server` shields the connect so a cancelled request cannot orphan a client,
   but on cancellation it then waits for the whole remote connect
   (`await asyncio.gather(pending, return_exceptions=True)`), however long the remote takes.

The third part of the issue ("a failed MCP scope resolution skips the stored servers") is already
fixed: `AgentTalk._mcp_scope` (`handlers/agent.py:1708`) raises 503/401 instead of skipping
(`233460587a`). Implements spec §3 Module 8.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · reuses `asyncio.wait` (standard library) and the existing PATCH summary dict (verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3576`) · est. 35 LOC

- `_restore_user_mcp_servers` records the registry slugs it was asked to restore and did not
  connect in `self._mcp_restore_skipped`.
- The PATCH tool-configuration response carries them as `mcp_skipped` when the list is not empty.
- `connect_server` waits at most `_CANCEL_GRACE_SECONDS` after a cancellation; a connect that
  finishes later is unregistered and disconnected by a done-callback.
- Two integration tests.

**NOT in scope**: changing the restore from best-effort to failing the PATCH; adding a field to
chat responses (a chat turn keeps logging one WARNING per skipped server); the reason of each skip
in the response (names only: reasons can quote remote text); `MCPClient.connect` itself.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Bounded wait and late release in `connect_server` |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_mcp_restore_skipped` in restore; `mcp_skipped` in the PATCH summary |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Two new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:9
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:27
from parrot.mcp.integration import MCPServerConfig, MCPToolProxy  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:23
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:  # line 358; body lines 364-369:
    #     pending = asyncio.create_task(manager.add_mcp_server(config))
    #     try:
    #         return await asyncio.shield(pending)
    #     except asyncio.CancelledError:
    #         await asyncio.gather(pending, return_exceptions=True)
    #         raise

# packages/ai-parrot/src/parrot/tools/mcp_mixin.py  (ToolManager)
    async def add_mcp_server(self, config, ...) -> List[str]:  # line 57 — registers the client only after connect()
    async def remove_mcp_server(self, server_name: str) -> bool:  # line 363 — unregisters the tools and disconnects the client

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _restore_user_mcp_servers(self, tool_manager, request_session, agent_name, *, tenant=None,
                                        reserved_names=None, only_names=None) -> None:  # line 2007 (only_names: TASK-7036)
        # line 2039:         if tool_manager is None:
        # line 2040:             return
        # line 2106:         for config in saved_configs:        <- the loop over the preferences that passed PBAC,
        #                                                          the reserved names, the tenant and only_names
        # line 2157:                 if candidate.name in occupied:     <- already connected under that name: not a skip
        # line 2170:                 tools = await session_mcp.connect_server(tool_manager, mcp_config)
        # line 2171:                 occupied.add(mcp_config.name)
    async def patch(self):  # line 3486 — tool-configuration branch, lines 3576-3583:
        #             summary: Dict[str, Any] = {
        #                 "agent": agent_name,
        #                 "message": "Tool configuration saved to session.",
        #                 "session_key": f"{agent_tooling_ref(agent)}_tool_manager",
        #             }
        #             if isinstance(tool_manager, ToolManager):
        #                 summary["tools"] = self._configured_tool_names
        #                 summary["tool_count"] = len(summary["tools"])

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
async def test_cancel_during_connect(harness, session, monkeypatch) -> None:  # line 608 — the pattern for a connect that blocks
#   (a transport whose `connect` awaits an asyncio.Event; PATCH DIRECT as a task; task.cancel())
class Harness:
    def transport(self, config, logger) -> SimpleNamespace:  # line 162 — every client is appended to harness.clients
```

### Does NOT Exist
- ~~`asyncio.timeout(...)` around the shielded task~~ — do not cancel `pending`: cancelling it mid-connect is what leaves an untracked client
- ~~`ToolManager.cancel_mcp_connect(...)`~~ — no such method; late cleanup is `remove_mcp_server(name)`
- ~~`AgentTalk._mcp_restore_skipped` on dev~~ — the attribute is created by this task; read it with `getattr(self, "_mcp_restore_skipped", None)`
- ~~a `warnings` / `errors` key in the PATCH summary~~ — the new key is exactly `mcp_skipped`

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
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#connect_server",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._restore_user_mcp_servers",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `mcp_skipped` holds registry slugs only, sorted and without duplicates. Never a reason, a URL or
  an exception text.
- A preference dropped before the loop (denied by PBAC, reserved name, other tenant, not in
  `only_names`) is not "skipped": the caller is not entitled to it or already has it.
- Inside the loop, every path that does not reach `connect_server` successfully counts as skipped,
  except `if candidate.name in occupied: continue` (the server is already connected).
- `self._mcp_restore_skipped` is reset to `[]` at the top of every call, before the first `return`.
- Never cancel the shielded connect task. After the grace period it keeps running; its
  done-callback removes the server it registered.
- Keep strong references to the late cleanup tasks (a module-level set) so they are not garbage
  collected mid-flight.

---

## Implementation Blueprint

### Steps (in order)
1. Change `connect_server` — *why*: independent of the handler; the existing `test_cancel_during_connect` must keep passing.
2. Record the skipped slugs in the restore and expose them in the PATCH summary — *why*: the 200 must say what is missing.
3. Add the two tests; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'await asyncio.gather(pending, return_exceptions=True)' packages/ai-parrot-server/src/parrot/handlers/session_mcp.py)
# 1. Directly above `async def connect_server(` add:
_CANCEL_GRACE_SECONDS = 5.0
_late_releases: set[asyncio.Task[Any]] = set()


def _release_late_server(manager: ToolManager, name: str, connecting: asyncio.Task[Any]) -> None:
    """Unregister a server whose connect finished after its cancelled request stopped waiting."""
    if connecting.cancelled() or connecting.exception() is not None:
        return
    release = connecting.get_loop().create_task(manager.remove_mcp_server(name))
    _late_releases.add(release)
    release.add_done_callback(_late_releases.discard)

# 2. REPLACE `        await asyncio.gather(pending, return_exceptions=True)` (verified: session_mcp.py:368) with:
        done, _ = await asyncio.wait({pending}, timeout=_CANCEL_GRACE_SECONDS)
        if not done:
            pending.add_done_callback(lambda task: _release_late_server(manager, config.name, task))
        elif not pending.cancelled():
            pending.exception()  # Mark a failure as retrieved; add_mcp_server already cleaned up after it.
```
Extend the docstring of `connect_server`: "A cancelled caller waits at most
``_CANCEL_GRACE_SECONDS``; a connect that finishes later is unregistered and disconnected."

**Why this shape**: within the grace period nothing changes (the request's own cleanup stack closes
the client it just registered). After it, the request is gone, so the callback is the only owner
left for the late client.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 3 (verified: grep -c 'if tool_manager is None:' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# The anchor is ambiguous (lines 979, 982, 2039): use the one inside _restore_user_mcp_servers, directly
# below its docstring (verified: agent.py:2039), and insert ABOVE it:
        self._mcp_restore_skipped: list[str] = []
# occurrences: 1 (verified: grep -c 'tools = await session_mcp.connect_server(tool_manager, mcp_config)' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# FILL IN: make the loop `for config in saved_configs:` (verified: agent.py:2106) leave in
#   self._mcp_restore_skipped the server_name of every config that did not reach a successful
#   connect_server (verified: agent.py:2170), except the `if candidate.name in occupied: continue` case.
#   The smallest change: before the loop set `skipped = [config.server_name for config in saved_configs]`,
#   call `skipped.remove(config.server_name)` right after `occupied.add(mcp_config.name)` (agent.py:2171) and
#   in the `candidate.name in occupied` branch, and assign `self._mcp_restore_skipped = skipped` after the
#   loop — bounded by AC10

# occurrences: 1 (verified: grep -c 'summary\["tool_count"\] = len(summary\["tools"\])' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# AFTER — insert below `                summary["tool_count"] = len(summary["tools"])` (verified: agent.py:3583),
# one indentation level out (same level as the `if isinstance(tool_manager, ToolManager):` line):
            skipped = getattr(self, "_mcp_restore_skipped", None)
            if skipped:
                summary["mcp_skipped"] = sorted(set(skipped))
```
Add to the restore docstring: "The registry slugs of saved servers that could not be connected are
left in ``self._mcp_restore_skipped``."

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# Append at the end of the file.
async def test_patch_reports_saved_servers_it_could_not_restore(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATCH that could not reconnect a saved server says which one.

    Regression for issue:4481d566aac4.
    """
    harness.bot.enable_mcp_restore = True
    saved = [
        UserMCPServerConfig(user_id="user", agent_id="bot", server_name=name, tenant=harness.tenant)
        for name in ("good", "broken")
    ]
    # FILL IN: restore doubles as in test_preference_without_descriptor_obeys_current_policy; factories
    #   {"good": lambda: MCPServerConfig(name="good", url=WEATHER["url"]), "broken": same with name="broken"};
    #   make only the "broken" transport fail (wrap harness.transport: when config.name == "broken" set
    #   transport.connect = AsyncMock(side_effect=RuntimeError("remote said SECRET"))); send
    #   PATCH {"mcp_servers": []}; assert status 200, json body["mcp_skipped"] == ["broken"] and
    #   b"SECRET" not in response.body — bounded by AC10


async def test_cancelled_connect_stops_waiting_and_releases_late_client(
    harness: Harness, session: SessionData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the grace period the request ends; the client that connects later is closed exactly once.

    Regression for issue:4481d566aac4.
    """
    monkeypatch.setattr(handlers.session_mcp, "_CANCEL_GRACE_SECONDS", 0.01)
    # FILL IN: same blocking transport as test_cancel_during_connect (line 608); start PATCH DIRECT as a task,
    #   wait for `started`, cancel it, and assert `await asyncio.wait_for(task, timeout=2)` raises
    #   CancelledError WHILE `release` is still unset; then release.set(), poll (at most 2 s, sleeping 0.01)
    #   until harness.clients[0].disconnect.await_count == 1, and assert it stays 1 and
    #   harness.storage.save_session was not awaited — bounded by AC11
```

### FILL IN checklist
- [ ] `agent.py::_restore_user_mcp_servers` — the skipped bookkeeping; bounded by AC10
- [ ] both new tests; bounded by AC10 and AC11

---

## Acceptance Criteria

Covers: AC10, AC11

- [ ] The PATCH response lists under `mcp_skipped` the slugs of saved servers that were not connected, and has no such key when none was skipped
- [ ] A cancelled request returns within the grace period; the late client is disconnected once
- [ ] `test_cancel_during_connect` passes unchanged
- [ ] `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` passes unchanged
- [ ] `ruff check` is clean on the three files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`

---

## Test Specification

See the blueprint. Both tests use the Harness transport double; no network and no Redis.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7036 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7037 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
