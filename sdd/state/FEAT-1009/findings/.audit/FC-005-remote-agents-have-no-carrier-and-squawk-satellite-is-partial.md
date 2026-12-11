---
id: FC-005
query_id: Q018,Q019,Q020
type: grep
intent: "Gap 5: can send/query reach a Locality.REMOTE entry, and what does the squawk satellite ship."
executed_at: 2026-12-11T01:27:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-005 — A REMOTE directory entry has no carrier; the squawk satellite lacks the modules the bridge loads

## Summary

`Locality.REMOTE` appears in the Roost package only in `directory.py` (the enum and `locality_of`);
no carrier, no branch of `_deliver_outbound` and no part of `RoostToolkit.send` handles it.
`CarrierKind` has four *local* members and no remote one. The only remote hook is
`find_and_mount` → `squawk_bridge.mount_capabilities`, which imports `parrot.squawk.client.toolkit.SquawkRemoteToolkit`.
The `ai-parrot-squawk` package exists but its `client/` holds only `received_ledger.py`; the
`schema/`, `transport/` and `security/` subpackages the bridge imports do not exist, so mounting,
the binary codec and token verification all degrade today.

## Citations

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

## Notes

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
