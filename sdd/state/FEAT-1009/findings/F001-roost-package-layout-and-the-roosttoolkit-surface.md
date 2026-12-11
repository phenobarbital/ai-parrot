---
id: F001
query_id: Q010,Q011
type: read
intent: "List the Roost package and read RoostToolkit: exact LLM-facing methods and signatures."
executed_at: 2026-12-11T01:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-001]
---

# F001 — Roost package layout and the RoostToolkit surface

## Summary

`parrot/roost/` is 19 modules / 3,292 lines; `toolkit.py` is 75 lines. `RoostToolkit(endpoint)` exposes
five LLM tools: `send`, `report`, `call_for_proposals`, `watch`, `find_agents`. `send` builds the receiver
as `AgentAddress(name=receiver)` — the carrier is never looked up, so it is always the default
`CarrierKind.IN_PROCESS`. `find_agents` returns `[]` when the endpoint has no registry and otherwise
delegates to `registry.find_capability(query, caller=endpoint.agent_name)`. The toolkit declares no
`access` metadata and takes no per-call authority argument.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/toolkit.py`
  lines: 14-19
  symbol: `RoostToolkit`
  excerpt: |
    class RoostToolkit(AbstractToolkit):
        """Talk to other agents of this trust domain. Never exposes the inter-agent grant."""

        def __init__(self, endpoint: RoostEndpoint, **kwargs: Any) -> None:
            self._endpoint = endpoint
            super().__init__(**kwargs)

- path: `packages/ai-parrot/src/parrot/roost/toolkit.py`
  lines: 21-45
  symbol: `RoostToolkit.send`
  excerpt: |
    async def send(
        self,
        performative: Literal["inform", "request", "query", "subscribe"],
        receiver: str,
        content: str,
        body: Optional[str] = None,
    ) -> dict:
    ...
        address = AgentAddress(name=receiver)
        if performative == "request":
            result = await self._endpoint.request(content, {}, receiver=address)

- path: `packages/ai-parrot/src/parrot/roost/toolkit.py`
  lines: 70-75
  symbol: `RoostToolkit.find_agents`
  excerpt: |
    async def find_agents(self, query: str) -> list[dict]:
        """Find agents that can answer by capability or keyword (no LLM involved)."""
        if self._endpoint.registry is None:
            return []
        matches = self._endpoint.registry.find_capability(query, caller=self._endpoint.agent_name)
        return [match.model_dump(mode="json") for match in matches]

- path: `packages/ai-parrot/src/parrot/roost/messages.py`
  lines: 42-47
  symbol: `AgentAddress`
  excerpt: |
    class AgentAddress(BaseModel):
        """Where an agent can be reached: registry name + carrier (+ room id / topic / host id)."""

        name: str
        carrier: CarrierKind = CarrierKind.IN_PROCESS
        endpoint: Optional[str] = None

- path: `packages/ai-parrot/src/parrot/roost/performatives.py`
  lines: 53-59
  symbol: `CarrierKind`
  excerpt: |
    class CarrierKind(str, Enum):
        """The four local carriers (spec L9 / G7)."""

        IN_PROCESS = "in_process"
        SAME_HOST = "same_host"
        NETWORK = "network"
        MATRIX = "matrix"

## Notes

- Other LLM tools on the toolkit: `report` (L47-54), `call_for_proposals` (L56-63), `watch` (L65-68).
- A `roost_query_only` guard is feasible on `send`: `performative` is a plain argument. `request`
  (`self._endpoint.request(content, {}, ...)`) runs a capability on the receiver.
- Because `send` never resolves the receiver's carrier, a `find_agents` hit with carrier
  `same_host` / `network` is not reachable through `send` unless both sides share an in-process
  carrier (see FC-005).
- Package modules: audit, blackboard, carriers/{base,bus,inprocess,shm}, codec, directory, endpoint
  (851 lines), gating, grant, messages, performatives, protocols, scoring, squawk_bridge, toolkit.
