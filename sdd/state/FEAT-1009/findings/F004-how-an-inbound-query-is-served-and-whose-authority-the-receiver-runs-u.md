---
id: F004
query_id: Q016,Q017
type: read
intent: "Gap 4: how an inbound query is served and under which PermissionContext."
executed_at: 2026-12-11T01:23:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-003, FC-005, FW-004]
---

# F004 — How an inbound `query` is served, and whose authority the receiver runs under

## Summary

`GatingDispatcher.dispatch` routes an inbound `REQUEST`/`QUERY` by the receiver's
`RoostAgentConfig.backing`: `"deterministic"` → `RUN_TOOL`, anything else (default `"llm_backed"`) →
`WAKE_LLM`. The tool path is fail-closed and runs under the caller's authority
(`squawk_bridge.resolve_authority(msg)` → `tool_manager.execute_tool(..., permission_context=authority)`).
The LLM path hands the raw message to the `wake` callback and does **not** bind the caller's
`PermissionContext` anywhere; the only production wake callback (`MatrixCrewAgentWrapper.handle_roost_wake`)
calls `agent.ask(prompt)` with no identity at all. With `wake=None` the query gets no reply.

`Locality.REMOTE` appears in the Roost package only in `directory.py` (the enum and `locality_of`);
no carrier, no branch of `_deliver_outbound` and no part of `RoostToolkit.send` handles it.
`CarrierKind` has four *local* members and no remote one. The only remote hook is
`find_and_mount` → `squawk_bridge.mount_capabilities`, which imports `parrot.squawk.client.toolkit.SquawkRemoteToolkit`.
The `ai-parrot-squawk` package exists but its `client/` holds only `received_ledger.py`; the
`schema/`, `transport/` and `security/` subpackages the bridge imports do not exist, so mounting,
the binary codec and token verification all degrade today.

Wiki page `file:packages/ai-parrot/src/parrot/roost/squawk_bridge.py` (score 0.01 on the orientation query, exact
id; file is 166 lines, tail read directly). It is the only Roost module that names the satellite
(`SQUAWK_MODULE = "parrot.squawk"`), probed lazily. The remote path it offers is `mount_capabilities()`: per
directory match it builds `SquawkRemoteToolkit(remote=match.agent_name, tool_manager=..., landing=None)` and calls
`catalog_mount(match.cap_id)` — i.e. it **registers remote capabilities as tools in the caller's `ToolManager`**;
it does not send a Roost `query` to a remote agent. Without the satellite it returns `[]` after one warning.
`resolve_authority(msg)` returns `msg.permission_context` unless an `auth_token` is present *and* the satellite's
`BiscuitVerifier` parses it; any verifier error falls back to the serialized context.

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

- path: `packages/ai-parrot/src/parrot/roost/directory.py`
  lines: 13-19
  symbol: `Locality`
  excerpt: |
    class Locality(IntEnum):
        """Relative location of a registered agent, ordered from nearest to farthest."""

        IN_PROCESS = 0
        SAME_HOST = 1
        SAME_NETWORK = 2
        REMOTE = 3

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 130-152
  symbol: `mount_capabilities`
  excerpt: |
    async def mount_capabilities(tool_manager: "ToolManager", matches: Sequence[CapabilityMatch]) -> list[str]:
        """Mount each matched satellite capability, degrading to an empty list when unavailable."""
        if not squawk_available():
            _warn_mount_unavailable()
            return []

        try:
            toolkit_module = importlib.import_module(f"{SQUAWK_MODULE}.client.toolkit")
            toolkit_class = toolkit_module.SquawkRemoteToolkit

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 25-25
  symbol: `SQUAWK_MODULE`
  excerpt: |
    SQUAWK_MODULE: Final[str] = "parrot.squawk"  # confirmed by the FEAT-746 spec (M0)

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 841-846
  symbol: `RoostEndpoint.find_and_mount`
  excerpt: |
    async def find_and_mount(self, query: str, *, limit: int = 5) -> list[str]:
        """Find granted capabilities and mount them when the optional satellite is available."""
        if self.registry is None:
            return []
        matches = self.registry.find_capability(query, caller=self.agent_name, limit=limit)
        return await squawk_bridge.mount_capabilities(self.tool_manager, matches)

- path: `packages/ai-parrot-squawk/src/parrot/squawk/client/received_ledger.py`
  lines: 1-1
  symbol: null
  excerpt: |
    (only module under client/ besides __init__.py; no toolkit.py)

- path: `packages/ai-parrot/src/parrot/roost/__init__.py`
  lines: 1-1
  symbol: null
  excerpt: |
    """Roost — local inter-agent sub-protocol over the Squawk envelope (FEAT-747).

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 1-30
  symbol: module docstring / `SQUAWK_MODULE`
  wiki_page_id: `file:packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  excerpt: |
    """The ONLY Roost module that names the Squawk satellite (FEAT-747 M11, resolved Q1).
    Every satellite import is inside a function body; without the satellite Roost degrades, never fails.
    """
    SQUAWK_MODULE: Final[str] = "parrot.squawk"  # confirmed by the FEAT-746 spec (M0)

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 122-127
  symbol: `_warn_mount_unavailable`
  excerpt: |
    logger.warning("Squawk satellite not installed — capability mount skipped (FEAT-747 Q1)")

- path: `wiki/mcp/roost/README.md`
  lines: 11-21
  symbol: "Roost vs Squawk"
  excerpt: |
    | Package | `ai-parrot-squawk` satellite (`parrot.squawk`) | core `parrot.roost` |
    Without the satellite Roost **degrades, it does not fail**: messages ride Roost's own
    `LocalEnvelope`, the bus uses `JsonEnvelopeCodec`, and `find_and_mount` returns `[]` with one warning per process.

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
- **Gap 5 (remote unverified): confirmed, and stronger than stated.** There is no end-to-end path
  from `RoostToolkit.send("query", <REMOTE agent>)` to a remote agent:
  1. `send` addresses `CarrierKind.IN_PROCESS` (FC-001); an in-process carrier has no subscriber for
     a remote name.
  2. No carrier speaks A2A or Squawk; `find_agents` still *lists* REMOTE matches by default
     (`include_remote=True`, FC-004), so the model can pick a target it cannot reach.
  3. `mount_capabilities` mounts a remote *capability as a tool* (the "B as a tool of A" pattern),
     not a Roost conversation, and passes every match to it, local ones included.
- Satellite contents (`packages/ai-parrot-squawk/src/parrot/squawk/`): `blobs/`, `client/`
  (`received_ledger.py`), `contract/`, `server/` (`ledger.py`, `promotion.py`, `render.py`),
  `config.py`, `telemetry.py`, `version.py`. Greps for `class SquawkRemoteToolkit`, `class BiscuitVerifier`,
  `class BusPayloadSerializer`, `class CallMessage` under `packages/ai-parrot-squawk/src`: zero hits.
  `squawk_available()` is nevertheless True when the satellite is installed (namespace resolves), so
  the bridge takes its `except (ImportError, AttributeError)` fallbacks rather than the early return.
- `resolve_authority` (L155-166) therefore always returns the serialized `msg.permission_context`
  today: a `PermissionContext` is trusted as sent, which is sound inside one trust domain only.
- Cross-network *local-domain* delivery does exist: `EventBusCarrier` (`carriers/bus.py` L21-24,
  `kind = CarrierKind.NETWORK`) and `SharedMemoryCarrier` (`carriers/shm.py`), but the toolkit cannot
  select them (FC-001).
- [cross-lane: type=git_log, intent=is the ai-parrot-squawk client/schema/transport/security work on an unmerged FEAT-746 branch?]
- Consequences for the request "locate remote agents and send them a request" (observations): (1) a remote
  capability mounted by `catalog_mount` lands as a tool on a `ToolManager`, which in an `OntologyAgent` turn would
  be a tool **outside** the YAML-declared bundle unless the factory mounts into a request-local manager and the
  grant names it — and `PolicyGuardedTool` rejects tools with a remote execution route (FW-002); (2) the trust
  model across domains is weak by default: with no token, or with a token that fails to verify, the receiver
  trusts the *serialized* `permission_context` the sender put on the wire.
- `mount_capabilities` passes `landing=None`; no `PermissionContext`/token argument is passed to
  `SquawkRemoteToolkit` here.
- [cross-lane: type=glob, intent=is packages/ai-parrot-squawk present in the workspace and does parrot.squawk.client.toolkit.SquawkRemoteToolkit.catalog_mount exist (plan Q020)]
- [cross-lane: type=grep, intent=what RoostEndpoint.send/query does when the receiver's directory entry is Locality.REMOTE (carrier selection) — plan Q019]
