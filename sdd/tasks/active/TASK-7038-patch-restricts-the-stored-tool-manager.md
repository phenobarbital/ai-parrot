# TASK-7038: MCP PATCH applies the PBAC tool restriction to the manager it stores

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7037
**Assigned-to**: unassigned
**Discovered-from**: `issue:f17dfd98cedf`

---

## Context

Ledger `issue:f17dfd98cedf` (minor bug): in `AgentTalk._setup_agent_tools`, a PATCH that carries
`mcp_servers` builds its effective manager with `_request_mcp_tools`, which returns a **clone**.
`_restrict_configured_tools` removes the tools the caller's `tool:execute` grants deny from that
clone, but the PATCH commits the staged session value (`target[manager_key]`), which was never
restricted. A denied tool therefore stays in the manager stored in the session. Chat turns filter
again, so no execution through chat was found; the stored state is still wrong and anything else
that reads the stored manager sees the denied tool. Implements spec §3 Module 9.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · reuses `AgentTalk._restrict_configured_tools` (verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:3474`) · est. 5 LOC

- After restricting the effective manager, also restrict the manager staged for the commit when it
  is a different object.
- One integration test.

**NOT in scope**: `_filter_tools_for_user`; the chat-turn filter; the ordinary PATCH path without
`mcp_servers` (there the effective manager is the stored one and is already restricted in place).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_setup_agent_tools` restricts the staged manager |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | One new test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py:39
from parrot.tools.toolkit import AbstractToolkit  # verified: packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py:40
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:  # line 535 — removes denied tools in place
    async def _setup_agent_tools(self, agent, data, request_session) -> Union[web.Response, ToolManager, None]:  # line 1834
        # line 1845:         manager_key = f"{ref}_tool_manager"
        # line 1848:         target = request_session
        # line 1856:             target = SessionData(data={"user_id": user_id})      (only when the PATCH has mcp_servers)
        # line 1859:                 target[manager_key] = session_mcp.session_manager(target[manager_key], agent.tool_manager, clone=True)
        # line 1872:             stored = target.get(manager_key) if target is request_session and target is not None else None
        # line 1881:                 manager = base
        # line 1883:                     manager = await self._request_mcp_tools(...)        (returns a clone)
        # line 1892:                 await self._restrict_configured_tools(manager)
        # line 1893:                 if manager is not None:
        # line 1898:                 self._pending_mcp_changes = {k: target[k] for k in staged_keys if k in target}
    async def _restrict_configured_tools(self, tool_manager: Optional[ToolManager]) -> None:  # line 3474 — no-op unless a ToolManager

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
class Harness:
    self.denied: set[str]  # line 111 — authorize() raises web.HTTPForbidden for a resource_name in it (line 153)
DIRECT = {"mcp_servers": [WEATHER]}  # line 47
# lines 573-578 (inside test_preferences_and_oauth_survive) show a minimal toolkit:
#     class Calendar(AbstractToolkit):
#         """Stand-in for the OAuth provider's live toolkit."""
#         async def calendar_ping(self) -> str:
#             """Check a calendar connection."""
#             return "ok"
# ToolManager.register_toolkit(toolkit) registers its tools (used at handlers/agent.py:1971)
```

### Does NOT Exist
- ~~`ToolManager.restrict(...)` / `ToolManager.apply_pbac(...)`~~ — the restriction is `AgentTalk._restrict_configured_tools`
- ~~`self._pending_tool_manager`~~ — the staged manager is `target.get(manager_key)`
- ~~a second variable named `stored` for this purpose~~ — `stored` already exists (line 1872) with another meaning; name the new local `staged`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_restrict_configured_tools` may raise `web.HTTPException` (fail closed). It runs inside the
  existing `try`, so a failure keeps the previous session state exactly as the first call does.
- Do not restrict the agent's own shared manager (`agent.tool_manager`): only the session's staged
  manager.

---

## Implementation Blueprint

### Steps (in order)
1. Add the second restriction — *why*: what is committed must match what was authorized.
2. Add the test and run the Validation Command.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'await self._restrict_configured_tools(manager)' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# AFTER — insert below `                await self._restrict_configured_tools(manager)` (verified: agent.py:1892), same indentation
                # The manager staged for the session is another object when MCP servers were attached to a
                # clone: it must not keep a tool this caller may not execute.
                staged = target.get(manager_key) if target is not None else None
                if staged is not manager and staged is not agent.tool_manager:
                    await self._restrict_configured_tools(staged)
```
**Why**: `_restrict_configured_tools` ignores anything that is not a `ToolManager`, so `None` needs
no extra branch.

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# Append at the end of the file.
async def test_mcp_patch_stores_no_denied_tool(harness: Harness, session: SessionData) -> None:
    """The manager a PATCH with mcp_servers leaves in the session holds no tool the caller is denied.

    Regression for issue:f17dfd98cedf.
    """

    class Calendar(AbstractToolkit):
        """A session tool the caller is about to lose."""

        async def calendar_ping(self) -> str:
            """Check a calendar connection."""
            return "ok"

    warm = ToolManager(include_search_tool=False)
    warm.register_toolkit(Calendar())
    session["stable_tool_manager"] = warm
    harness.denied.add("calendar_ping")
    patch = await harness.handler("PATCH", DIRECT, session)
    response = await patch.patch()
    assert response.status == 200
    assert "calendar_ping" not in json.loads(response.body)["tools"]
    assert "calendar_ping" not in session["stable_tool_manager"].list_tools()
```
**Why**: the last assertion fails on dev (the stored clone keeps `calendar_ping`) and passes after
the fix; the one before it already passes and pins the response.

### FILL IN checklist
- [ ] none — if `register_toolkit` names the tool differently, use the name `warm.list_tools()` reports in both the deny set and the assertions; bounded by AC12

---

## Acceptance Criteria

Covers: AC12

- [ ] After a PATCH with `mcp_servers`, the stored session manager has no tool the caller's grants deny
- [ ] The whole integration file still passes
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`

---

## Test Specification

The test in the blueprint.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7037 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7038 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
