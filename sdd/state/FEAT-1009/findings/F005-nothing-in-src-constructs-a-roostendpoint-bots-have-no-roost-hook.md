---
id: F005
query_id: Q013,Q023,Q024
type: grep
intent: "Gap 1: who constructs a RoostEndpoint outside tests; AgentTool's Roost path; bot-level Roost hooks."
executed_at: 2026-12-11T01:29:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-006]
---

# F005 — Nothing in `src` constructs a RoostEndpoint; bots have no Roost hook

## Summary

`grep "RoostEndpoint(" packages/ --include=*.py` excluding `tests/` returns **zero** hits. The Matrix
crew transport does not build endpoints either: it accepts a caller-supplied
`RoostEndpointFactory = Callable[[str, WakeCallback], RoostEndpoint]`. No file under
`parrot/bots/` references Roost; `RoostToolkit` is instantiated nowhere outside the Roost package and
tests. `AgentTool` takes the Roost path only when a `roost_caller` endpoint is supplied **and** the
wrapped agent object has a `roost_endpoint` attribute — an attribute nothing in `src` sets.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py`
  lines: 28-31
  symbol: `RoostEndpointFactory`
  excerpt: |
    #: Builds one agent's ``RoostEndpoint`` (FEAT-827). Called with the agent name and that agent's wake
    ...
    RoostEndpointFactory = Callable[[str, "WakeCallback"], "RoostEndpoint"]

- path: `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py`
  lines: 324-350
  symbol: `_start_roost_endpoint`
  excerpt: |
    if self._roost_endpoint_factory is None:
    ...
        endpoint = self._roost_endpoint_factory(agent_name, wrapper.handle_roost_wake)
    ...
    self._roost_endpoints[agent_name] = endpoint

- path: `packages/ai-parrot/src/parrot/tools/agent.py`
  lines: 179-183
  symbol: `AgentTool._execute`
  excerpt: |
    # FEAT-747: Roost query path — only when both caller and target endpoints exist
    roost_caller = kwargs.pop("_roost_caller", None) or getattr(self, "roost_caller", None)
    roost_target = getattr(self.agent, "roost_endpoint", None)
    if roost_caller is not None and roost_target is not None:
        return await self._execute_roost(roost_caller, roost_target, question)

- path: `packages/ai-parrot/src/parrot/tools/agent.py`
  lines: 305-331
  symbol: `AgentTool._execute_roost`
  excerpt: |
    pctx = getattr(self, "_current_pctx", None)
    token = _pctx_var.set(pctx) if pctx is not None else None
    try:
        answer = await caller.query(question, receiver=target.address())
    except RoostFailure as exc:
        return f"Error: {exc}"
    except GrantDenied as exc:
        return f"Error: grant denied: {exc}"
    finally:
        if token is not None:
            _pctx_var.reset(token)

- path: `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/swarm_toolkit.py`
  lines: 119-181
  symbol: `_ask_via_roost`
  excerpt: |
    pctx = _CALL_PCTX.get()
    token = _pctx_var.set(pctx) if pctx is not None else None
    conversation_id = uuid.uuid4().hex
    try:
        result = await self._endpoint.query(
            question,
            receiver=AgentAddress(name=agent),
            timeout=timeout,
            expected_schema=expected_schema,
            hops=ctx.current_hops.get(),
            conversation_id=conversation_id,

## Notes

- **Gap 1 (no bot mounts its endpoint): confirmed, and the source's exception is inaccurate** — the
  Matrix transport *starts and stops* endpoints but delegates construction to a factory passed by the
  application; the only code that calls `RoostEndpoint(...)` is in `packages/ai-parrot/tests/roost/`.
  There is no shared helper that assembles `ProtocolEngine` + `GatingDispatcher` + carriers +
  `ToolManager` into an endpoint for a bot.
- Two existing callers show the caller-side pattern a governed delegation tool should copy: bind the
  tool call's `PermissionContext` on `_pctx_var` for the duration of the query only, mint the
  `conversation_id` locally, pass `hops`, `timeout` and `expected_schema`, map `RoostFailure` codes and
  `GrantDenied` to a typed result (`_ask_via_roost` is the fuller one). `RoostToolkit.send` does none
  of this (FC-001).
- `AgentTool._execute_roost` stores the answer in working memory and returns the key, so it requires
  `caller.working_memory`.
- No `roost_endpoint` / `_roost` / `roost=` hook exists in `parrot/bots/`; the registry hits are the
  advert plumbing (`registry.py` L673, L1540, L1555, L1613, L1618, L1648).
