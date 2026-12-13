---
id: F002
query_id: Q012
type: read
intent: "Read RoostEndpoint: constructor inputs, outbound authority stamping, query/request grant checks."
executed_at: 2026-12-11T01:21:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-002]
---

# F002 — RoostEndpoint: what it needs to be built, and how the outbound side is authorized

## Summary

A `RoostEndpoint` needs seven collaborators (`agent_name`, `config`, `engine`, `dispatcher`, `carriers`,
`tool_manager`, plus optional `wake`, `registry`, `working_memory`, `ledger`, `blackboard`, `grant`).
Outbound authority is confirmed: `_caller_authority()` returns the constructor override or the
request-scoped `parrot.auth.context._pctx_var`, and `send`/`request`/`query` stamp it on every message.
The outbound grant check is static and per-agent: `request` checks the capability id, but **`query`
checks the receiver's agent NAME** against `config.grant.scopes` — there is no capability in a query.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 74-92
  symbol: `RoostEndpoint.__init__`
  excerpt: |
    def __init__(
        self,
        *,
        agent_name: str,
        config: Optional[RoostAgentConfig],
        engine: ProtocolEngine,
        dispatcher: GatingDispatcher,
        carriers: Mapping[CarrierKind, Carrier],
        tool_manager: "ToolManager",
        blackboard: Optional[Blackboard] = None,

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 121-135
  symbol: `RoostEndpoint._caller_authority`
  excerpt: |
    def _caller_authority(self) -> tuple[Any, Optional[str]]:
    ...
        if self._permission_context is not None:
            return self._permission_context, self._auth_token
        from parrot.auth.context import _pctx_var

        return _pctx_var.get(), self._auth_token

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 619-628
  symbol: `RoostEndpoint.query`
  excerpt: |
    async def query(
        self,
        question: Any,
        *,
        receiver: AgentAddress,
        timeout: Optional[float] = None,
        expected_schema: Optional[dict] = None,
        hops: int = 0,
        trace_id: str | None = None,
        conversation_id: Optional[str] = None,
    ) -> Any:

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 652-653
  symbol: `RoostEndpoint.query`
  excerpt: |
    if not self.grant.allows(self.config, receiver.name):
        raise GrantDenied(receiver.name)

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 463-483
  symbol: `RoostEndpoint._deliver_outbound`
  excerpt: |
    by_carrier: dict[CarrierKind, list[AgentAddress]] = {}
    for receiver in msg.receivers:
        by_carrier.setdefault(receiver.carrier, []).append(receiver)
    ...
        carrier = self.carriers.get(carrier_kind)
        if carrier is None:
            raise Undeliverable(f"no carrier configured for {carrier_kind.value}")

- path: `packages/ai-parrot/tests/roost/test_endpoint.py`
  lines: 518-535
  symbol: `test_query_carries_the_caller_authority`
  excerpt: |
    async def test_query_carries_the_caller_authority() -> None:
        """A query opener is stamped with the caller authority exactly like a request."""
    ...
        assert sent.permission_context is CALLER_CTX

## Notes

- Source claim "RoostEndpoint stamps the PermissionContext of the current request": **confirmed**
  (hotfix `issue:59d1cb0c9814`, see docstring L313-338 of `_advertised_tool` for the same issue id).
- **Gap 2 (grant is static per agent, not per turn): confirmed.** `GrantPolicy.allows(self.config, ...)`
  reads only `RoostAgentConfig.grant`; nothing in `query`/`request` takes a turn-level scope.
- **New finding not in the source:** a `query` is granted by receiver *name*, a `request` by capability
  id, and `find_capability` filters by capability id (FC-004). A grant such as `["legal.*"]` therefore
  lets `find_agents` return an agent named `contracts-bot` that `send(query)` then denies; the scope
  list must also match agent names for `query` to pass. The proposed `roost_capabilities` guard must
  decide which of the two namespaces it constrains.
- `query` also accepts `timeout`, `expected_schema`, `hops`, `trace_id`, `conversation_id` — none is
  reachable from `RoostToolkit.send` (FC-001), so a toolkit-level query has no timeout and no
  `trace_id`.
- `find_and_mount` (L841-846) = `registry.find_capability(..., caller=self.agent_name, limit=limit)`
  then `squawk_bridge.mount_capabilities(self.tool_manager, matches)`.
