---
id: FC-003
query_id: Q016,Q017
type: read
intent: "Gap 4: how an inbound query is served and under which PermissionContext."
executed_at: 2026-12-11T01:23:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-003 — How an inbound `query` is served, and whose authority the receiver runs under

## Summary

`GatingDispatcher.dispatch` routes an inbound `REQUEST`/`QUERY` by the receiver's
`RoostAgentConfig.backing`: `"deterministic"` → `RUN_TOOL`, anything else (default `"llm_backed"`) →
`WAKE_LLM`. The tool path is fail-closed and runs under the caller's authority
(`squawk_bridge.resolve_authority(msg)` → `tool_manager.execute_tool(..., permission_context=authority)`).
The LLM path hands the raw message to the `wake` callback and does **not** bind the caller's
`PermissionContext` anywhere; the only production wake callback (`MatrixCrewAgentWrapper.handle_roost_wake`)
calls `agent.ask(prompt)` with no identity at all. With `wake=None` the query gets no reply.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/gating.py`
  lines: 123-128
  symbol: `GatingDispatcher.dispatch`
  excerpt: |
    if msg.performative in (Performative.REQUEST, Performative.QUERY):
        decision = (
            DispatchDecision.RUN_TOOL
            if self.config is not None and self.config.backing == "deterministic"
            else DispatchDecision.WAKE_LLM
        )

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 293-306
  symbol: `RoostEndpoint._serve_wake`
  excerpt: |
    async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None:
        """Wake the local agent for *msg*, deliver its reply, and charge the conversation budget."""
        if self.wake is not None:
            response = await self.wake(msg, dispatch)
            if response is not None:
                await self._send_reply(response)
                exhausted = self.engine.charge(msg.conversation_id, response.tokens)

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 349-381
  symbol: `RoostEndpoint._run_tool`
  excerpt: |
    authority = squawk_bridge.resolve_authority(msg)
    if authority is None:
        self.logger.warning("Roost refused an unauthenticated request on conversation %s", msg.conversation_id)
        await self._refuse(msg, "no caller authority on the message")
        return
    tool_name = self._advertised_tool(msg)
    ...
        result = await self.tool_manager.execute_tool(tool_name, content, permission_context=authority)

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 313-338
  symbol: `RoostEndpoint._advertised_tool`
  excerpt: |
    if msg.capability_filter is not None:
        wanted = msg.capability_filter.replace(".", "_")
    elif isinstance(msg.content, dict) and isinstance(msg.content.get("tool"), str):
        wanted = msg.content["tool"]
    else:
        return None

- path: `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py`
  lines: 236-299
  symbol: `handle_roost_wake`
  excerpt: |
    agent = await BotManager.get_bot(self._config.chatbot_id)
    if agent is None:
        raise RuntimeError(f"Agent '{self._config.chatbot_id}' not found in BotManager")
    prompt = f"A peer agent ({msg.sender.name}) asks you: {question}"
    response_obj = await asyncio.wait_for(agent.ask(prompt), timeout)
    return msg.reply(
        Performative.INFORM,
        content=self._response_text(response_obj),
        tokens=self._response_tokens(response_obj),
    )

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 155-166
  symbol: `resolve_authority`
  excerpt: |
    def resolve_authority(msg: RoostMessage) -> Any:
        """Prefer verified token authority, falling back to the serialized permission context."""
        if not msg.auth_token or not squawk_available():
            return msg.permission_context

## Notes

- **Gap 4 (receiver side unverified): confirmed for LLM-backed receivers, refuted for deterministic
  ones.** `resolve_authority` is called in exactly one place, `_run_tool` (L352). `_serve_wake` never
  calls it and never sets `_pctx_var`; `crew_wrapper.py` and `transport.py` contain no reference to
  `_pctx_var` or `permission_context` (grep, zero hits).
- Consequence for an OntologyAgent as *receiver*: its governed turn reads identity from the session
  (`ambient_permission_context`, spec L162). A wake callback that calls `ask()` without binding
  `msg.permission_context` gives the receiver no principal (deny) or, worse, the host's own.
- A `query` to a **deterministic** receiver cannot work: a directed `query` carries a free-form
  question and no `capability_filter`, so `_advertised_tool` returns `None` unless `content` is a dict
  with a `"tool"` key → `failure(POLICY, "capability not advertised")`. `RoostToolkit.send("query", ...)`
  passes `content` as `str`, so toolkit queries only work against `llm_backed` receivers with a `wake`.
- The wake path has no fail-closed check for a missing authority (the tool path does, L353-356).
- A reusable wake callback for a plain bot (bind `_pctx_var` from `resolve_authority(msg)`, call
  `ask`, report `tokens`) does not exist in core; the only one lives in the Matrix integration.
