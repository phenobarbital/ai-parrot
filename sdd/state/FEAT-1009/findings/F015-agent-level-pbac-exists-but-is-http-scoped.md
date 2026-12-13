---
id: F015
query_id: Q034
type: grep
intent: "User refinement: can an exposed agent (e.g. one with Workday access) be visible only to certain roles? Find the existing agent-level security policy and whether Roost discovery/serving applies it."
executed_at: 2026-12-11T02:20:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# F015 — Agent-level PBAC exists (roles → `agent:<name>`), but it is HTTP-scoped and Roost never consults it

## Summary

Role-based exposure of an agent already exists as PBAC on `ResourceType.AGENT`: the HTTP handlers
filter agent listings with `evaluator.filter_resources(ctx, AGENT, names, "agent:list")`, and bot
resolution goes through `enforce_agent_access(evaluator, bot_name, request)`. Both are tied to an
aiohttp request: `enforce_agent_access` returns without checking when `request is None`
("programmatic Python invocation — enforcement is HTTP-scoped"). Roost discovery
(`AgentRegistry.find_capability`, F003) and Roost serving (`_serve_wake`, F004) never call the
evaluator, so a role-restricted agent is listed to, and answers for, any user who reaches it through a
peer. A bridge from the Roost-carried identity to the evaluator exists: `to_eval_context(PermissionContext)`.

## Citations

- path: `packages/ai-parrot/src/parrot/auth/agent_guard.py`
  lines: 172-215
  symbol: `enforce_agent_access`
  excerpt: |
    async def enforce_agent_access(
        evaluator: object | None,
        bot_name: str,
        request: Optional[web.Request],
    ) -> None:
    ...
        if request is None:
            # Programmatic Python invocation — enforcement is HTTP-scoped.
            return

- path: `packages/ai-parrot-server/src/parrot/handlers/bots.py`
  lines: 693-712
  symbol: null
  excerpt: |
    result = evaluator.filter_resources(ctx, _ResourceType.AGENT, agent_names, "agent:list")
    ...
    except Exception as exc:  # pylint: disable=broad-except
        self.logger.warning("PBAC: filter_resources error, failing open: %s", exc)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 418-461
  symbol: `_check_pbac_agent_access`
  excerpt: |
    async def _check_pbac_agent_access(
    ...
        result = evaluator.check_access(
            ...
            resource_type=ResourceType.AGENT,

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 240-246
  symbol: `to_eval_context`
  excerpt: |
    def to_eval_context(context: "PermissionContext") -> "EvalContext":
        """Bridge a PermissionContext to a navigator-auth EvalContext.

- path: `packages/ai-parrot/src/parrot/auth/permission.py`
  lines: 88-153
  symbol: `PermissionContext`
  excerpt: |
    class PermissionContext:
    ...
        session: UserSession
    ...
        def roles(self) -> frozenset[str]:

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 923-923
  symbol: null
  excerpt: |
    await enforce_agent_access(self.registry.evaluator, name, request)

## Notes

- The evaluator is reachable from the registry (`self.registry.evaluator`, manager.py L923), the same
  object the Roost endpoint already holds as `registry` (F002).
- The HTTP listing path fails OPEN on an evaluator error (bots.py L712) and `enforce_agent_access`
  allows when PBAC is not initialised or no policy is registered for the agent ("bot is public").
  A peer-consultation path needs its own decision on those defaults.
- Without this check, FEAT-1009 would open a bypass: a user without the Workday role asks agent A,
  A's ontology policy allows consulting `hr.*`, and the Workday agent answers.
- `UserSession.roles` (permission.py L49) travels inside the `PermissionContext` that Roost stamps on
  every outbound message (F002), so both the discovery filter (caller side) and the serving check
  (receiver side) have the roles they need inside one trust domain.
