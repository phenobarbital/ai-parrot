---
id: F003
query_id: Q014,Q015,Q026
type: read
intent: "AgentRegistry.find_capability, the Roost advert, Locality classification, and the grant/attenuation contract."
executed_at: 2026-12-11T01:25:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-004]
---

# F003 — Capability directory, locality and the grant model

## Summary

`AgentRegistry.find_capability(query, *, caller=None, limit=5, include_remote=True)` is an exact
lookup (capability id, glob, category or keyword) over the capability index; with a `caller` it keeps
only matches whose `cap_id` fnmatch-es one of that caller's `roost.grant.scopes` and returns `[]` when
the caller has no grant. Remote registry entries (`kind` `a2a`/`squawk`, added by `register_remote`)
are mirrored into the same index as `Locality.REMOTE`. `GrantPolicy.attenuate(requester, awardee)` is a
pure scope intersection used only by the Contract Net ACCEPT path.

## Citations

- path: `packages/ai-parrot/src/parrot/registry/registry.py`
  lines: 1676-1683
  symbol: `AgentRegistry.find_capability`
  excerpt: |
    def find_capability(
        self,
        query: str,
        *,
        caller: Optional[str] = None,
        limit: int = 5,
        include_remote: bool = True,
    ) -> List[CapabilityMatch]:

- path: `packages/ai-parrot/src/parrot/registry/registry.py`
  lines: 1722-1732
  symbol: `AgentRegistry.find_capability`
  excerpt: |
    if caller is not None:
        caller_metadata = self.get_metadata(caller)
        grant = caller_metadata.roost.grant if caller_metadata is not None and caller_metadata.roost else None
        scopes = grant.scopes if grant is not None else []
        if not scopes:
            return []
        matches = [match for match in matches if any(fnmatch.fnmatchcase(match.cap_id, scope) for scope in scopes)]

    if not include_remote:
        matches = [match for match in matches if match.locality != Locality.REMOTE]
    return rank(matches)[:limit]

- path: `packages/ai-parrot/src/parrot/registry/registry.py`
  lines: 1591-1620
  symbol: `AgentRegistry.register_remote`
  excerpt: |
    def register_remote(self, config: BotConfig) -> BotMetadata:
        """Register a kind != local entry (no factory); never instantiates anything.
    ...
        # Advertise the remote agent's Roost capabilities (Locality.REMOTE); replace any
        # previous mirror so re-registering a name never leaves stale capabilities behind.
        self._mirror_roost(config.name, metadata, replace=True)

- path: `packages/ai-parrot/src/parrot/roost/directory.py`
  lines: 56-75
  symbol: `locality_of`
  excerpt: |
    def locality_of(config: Optional[RoostAgentConfig], *, kind: str, local_host_id: Optional[str]) -> Locality:
    ...
        if kind in ("a2a", "squawk"):
            return Locality.REMOTE
        if config is None or config.carrier == CarrierKind.IN_PROCESS:
            return Locality.IN_PROCESS

- path: `packages/ai-parrot/src/parrot/roost/directory.py`
  lines: 28-40
  symbol: `RoostAgentConfig`
  excerpt: |
    class RoostAgentConfig(BaseModel):
        """What an agent advertises on its registry entry and how it is reached."""

        capabilities: list[str] = Field(default_factory=list)
        categories: list[str] = Field(default_factory=list)
        ...
        carrier: CarrierKind = CarrierKind.IN_PROCESS
        backing: Literal["deterministic", "llm_backed"] = "llm_backed"
        grant: Optional[InterAgentGrant] = None

- path: `packages/ai-parrot/src/parrot/roost/grant.py`
  lines: 39-56
  symbol: `GrantPolicy.attenuate`
  excerpt: |
    def attenuate(self, requester: Optional[InterAgentGrant], awardee: Optional[InterAgentGrant]) -> InterAgentGrant:
        """Scopes the awardee may use for an awarded task (intersection, AC-14).
    ...
        if requester is None or awardee is None:
            return InterAgentGrant(scopes=[])

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: 445-452
  symbol: `RoostEndpoint._record_award_grant`
  excerpt: |
    own = self.config.grant if self.config is not None else None
    self._awarded_grants[msg.conversation_id] = self.grant.attenuate(requester, own)

## Notes

- Source claims "discovery by capability, fail-closed without grant" and "a2a/squawk classified as
  REMOTE, ranking prefers nearest/cheapest": **confirmed** (`rank`, `directory.py` L78-87, sorts by
  `(locality, cost, -score)`).
- **Gap 2: confirmed.** `attenuate` has exactly one caller (`_record_award_grant`, on an inbound
  Contract Net `ACCEPT`); its result is consulted only in `_run_tool` (L364-369). No query/find path
  attenuates. `attenuate(requester, awardee)` takes two `InterAgentGrant`s, so a turn-level scope set
  derived from the granting `GraphPolicy.scope` could reuse it as `attenuate(turn_scopes, agent_grant)`.
- `find_capability` reads the caller's grant from the **registry entry** (`get_metadata(caller).roost.grant`),
  while `RoostEndpoint.query/request` read it from the endpoint's own `config` (FC-002). An agent whose
  endpoint config and registry advert differ gets inconsistent answers; an agent not registered under
  `agent_name` gets `[]` from `find_agents`.
- `_mirror_roost` (L1648-1675) calls `locality_of(roost, kind=kind, local_host_id=None)`, so
  `SAME_HOST` is never produced by the registry mirror (a `same_host` carrier always classifies as
  `SAME_NETWORK`).
- `BotMetadata.roost` (L92) and `BotConfig.roost` (L333) are the advert fields; `register(..., roost=)`
  at L616-673.
